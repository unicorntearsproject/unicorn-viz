"""Recording support for Unicorn Viz.

This module manages a simple ffmpeg subprocess that accepts raw RGB frames
from the app and writes H.264 MP4 output. V1 records video only.

Frame writes are decoupled from the render loop.  ``write_frame()`` only
publishes the newest frame into a slot and returns; a dedicated writer
thread (``uv-rec-writer``) paces that slot out to ffmpeg's stdin at a
**constant** rate, duplicating the last frame when the render loop falls
behind.  This is what keeps a recording playing back at real-time speed
and in sync with its live audio track even when the app is rendering well
below the target rate.

A second thread (``uv-rec-stderr``) drains ffmpeg's stderr, both so a full
pipe buffer cannot stall the encoder and so failures can be reported with
ffmpeg's own explanation attached.
"""
from __future__ import annotations

import logging
import re
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from unicornviz.audio.pactl import run_pactl
from unicornviz.config import Config
from unicornviz.paths import resolve_writable_path

log = logging.getLogger(__name__)


def _send_graceful_stop(process: subprocess.Popen) -> None:
    """Ask ffmpeg to finalize its output, portably.

    ``send_signal(SIGINT)`` raises ValueError on Windows Popen objects —
    which previously aborted the stop path, orphaning ffmpeg with an
    unfinalized (unplayable) MP4. Windows uses CTRL_BREAK_EVENT, which
    requires the process to have been started with CREATE_NEW_PROCESS_GROUP.
    """
    if sys.platform == 'win32':
        process.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        process.send_signal(signal.SIGINT)


#: Hardware H.264 encoders, best-first.  Each entry is
#: ``(codec, pre_input_args, filter_suffix, quality_flag)``:
#:
#: * ``pre_input_args`` must appear before any ``-i`` (VA-API opens its
#:   device there);
#: * ``filter_suffix`` is appended to the video filter chain, since VA-API
#:   encodes from GPU surfaces and needs the frame uploaded first;
#: * ``quality_flag`` replaces ``-crf``, which is an x264 concept the
#:   hardware encoders reject.
_HW_ENCODERS: tuple[tuple[str, list[str], str, str], ...] = (
    ('h264_nvenc', [], '', '-cq'),
    ('h264_vaapi', ['-vaapi_device', '{device}'], 'format=nv12,hwupload', '-qp'),
    ('h264_qsv', [], '', '-global_quality'),
)

#: Probe result, cached for the process.  ``False`` means "probed, none work".
_hw_encoder_cache: tuple[str, list[str], str, str] | None | bool = None
# Serializes the probe so a recording started while the startup prewarm is
# still running waits for that result instead of launching a second ffmpeg.
_hw_probe_lock = threading.Lock()


def prewarm_hw_encoder_probe(ffmpeg_path: str) -> threading.Thread:
    """Run the hardware-encoder probe on a daemon thread at startup.

    The probe encodes one test frame per candidate with a 20 s ceiling
    each; done lazily it landed on the main thread the moment the operator
    hit record.  Started at boot it is finished long before that.

    Only worth it when a recording is going to start on its own
    (``auto_record``): the probes compete with the visualizer for the GPU,
    and on an Intel iGPU under Windows they held the display at ~1 fps for
    the first 40 s of every session, which read as "the screen keeps going
    black" (2026-09-09 beta logs). Otherwise the probe waits for the first
    record press, where a one-off hitch is expected.
    """
    t = threading.Thread(
        target=_probe_hw_encoder, args=(ffmpeg_path,),
        name='uv-hw-encoder-probe', daemon=True,
    )
    t.start()
    return t


def _render_device() -> str:
    """First DRM render node, used as the VA-API device."""
    nodes = sorted(Path('/dev/dri').glob('renderD*')) if Path('/dev/dri').is_dir() else []
    return str(nodes[0]) if nodes else '/dev/dri/renderD128'


def _probe_hw_encoder(ffmpeg_path: str) -> tuple[str, list[str], str, str] | None:
    """Return the first hardware encoder that actually encodes, or None.

    Being *built* into ffmpeg says nothing about whether it runs here: a
    driver may be missing, or -- on Fedora -- present but built without the
    patent-encumbered encoders, which reports 'No usable encoding profile
    found' only when you try.  So each candidate is asked to encode a real
    frame, and the answer is cached for the process.
    """
    global _hw_encoder_cache
    if _hw_encoder_cache is not None:
        return _hw_encoder_cache or None
    with _hw_probe_lock:
        if _hw_encoder_cache is not None:      # the prewarm finished while we waited
            return _hw_encoder_cache or None
        return _probe_hw_encoder_locked(ffmpeg_path)


def _hw_encoder_candidates() -> tuple[tuple[str, list[str], str, str], ...]:
    """Candidates worth an ffmpeg launch on this platform.

    Every probe is a real encode on the same GPU the visualizer is drawing
    with, and on an Intel iGPU under Windows each one held the display for
    15-20 s at ~1 fps (2026-09-09 beta logs). VA-API is a Linux API, so it is
    never tried on Windows or macOS; the others fail fast when their driver
    is absent.
    """
    if sys.platform.startswith('win'):
        # Intel QSV is the hardware path for the Windows end-user target;
        # NVENC stays because it answers in ~1 s without an NVIDIA driver and
        # is the win for NVIDIA boxes. VA-API (libva over Direct3D 12 in the
        # full ffmpeg builds) spent 17 s enumerating displays before failing.
        return tuple(c for c in _HW_ENCODERS if c[0] in ('h264_nvenc', 'h264_qsv'))
    if sys.platform.startswith('darwin'):
        return tuple(c for c in _HW_ENCODERS if c[0] != 'h264_vaapi')
    return _HW_ENCODERS


def _probe_timeout_s() -> float:
    """Ceiling per candidate encode.

    On Windows the whole probe runs while the visualizer is starved of the
    GPU (the driver serializes the fullscreen GL window behind the probe's
    video device), so a hung candidate must be cut short: 6 s, versus 20 s
    elsewhere where a working encode simply shares the GPU.
    """
    return 6.0 if sys.platform.startswith('win') else 20.0


def _probe_hw_encoder_locked(ffmpeg_path: str) -> tuple[str, list[str], str, str] | None:
    global _hw_encoder_cache
    device = _render_device()
    for codec, pre_input, filt, quality in _hw_encoder_candidates():
        pre = [a.format(device=device) for a in pre_input]
        cmd = [
            ffmpeg_path, '-hide_banner', '-loglevel', 'error', '-y',
            *pre,
            '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=30:duration=1',
        ]
        if filt:
            cmd += ['-vf', filt]
        cmd += ['-c:v', codec, '-f', 'null', '-']
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=_probe_timeout_s())
        except Exception as exc:
            log.debug('Recording: %s probe failed to run: %s', codec, exc)
            continue
        if proc.returncode == 0:
            log.info('Recording: hardware encoder available: %s', codec)
            _hw_encoder_cache = (codec, pre, filt, quality)
            return _hw_encoder_cache
        detail = (proc.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
        log.debug('Recording: %s unavailable (%s)', codec,
                  detail[0] if detail else f'exit {proc.returncode}')

    log.info('Recording: no working hardware encoder; using a software encoder')
    _hw_encoder_cache = False
    return None


#: Software video encoders for ``codec = "auto"``, best-first, as
#: ``(codec, quality_flag)``.  Which of them exists depends on the ffmpeg
#: build: Fedora's own ``ffmpeg-free`` ships no libx264 (patents), only the
#: full ffmpeg from RPM Fusion does; Cisco's libopenh264 is the H.264 encoder
#: Fedora can ship, and ``mpeg4`` (MPEG-4 Part 2) is compiled into every
#: ffmpeg, so a recording is always possible.  Each is *probed* with a real
#: encode: being listed by ``ffmpeg -encoders`` proves nothing (Fedora's
#: libopenh264 is listed even when the Cisco library is not installed).
#:
#: Quality flags differ per encoder: ``-crf`` is libx264's, libopenh264 takes
#: a bitrate, mpeg4 a 1-31 qscale.
_SW_VIDEO_ENCODERS: tuple[tuple[str, str], ...] = (
    ('libx264', '-crf'),
    ('libopenh264', '-b:v'),
    ('mpeg4', '-q:v'),
)
_SW_H264 = ('libx264', 'libopenh264')
_SW_VIDEO_CODECS = tuple(c for c, _ in _SW_VIDEO_ENCODERS)
_HW_NAMES = tuple(e[0] for e in _HW_ENCODERS)
#: Audio encoders tried when the configured one (``aac`` by default) is not
#: usable, all valid in mp4 and mkv: ffmpeg's native aac is normally there,
#: libopus / libmp3lame depend on the build, ac3 is always compiled in.
_AUDIO_FALLBACKS: tuple[str, ...] = ('aac', 'libopus', 'libmp3lame', 'ac3')

#: ``(ffmpeg_path) -> chosen codec or None`` for the software probes.
_sw_video_cache: dict[str, str | None] = {}
_sw_audio_cache: dict[str, str | None] = {}
_sw_probe_lock = threading.Lock()


class NoVideoEncoderError(RuntimeError):
    """No video encoder of this ffmpeg could encode a test frame."""


def _quality_flag_for(codec: str) -> str:
    for name, flag in _SW_VIDEO_ENCODERS:
        if name == codec:
            return flag
    return '-crf'


def _bitrate_for(width: int, height: int, fps: int, crf: int) -> int:
    """Bits per second for an encoder that wants a bitrate, from the CRF setting.

    About 0.07 bits per pixel at CRF 23, doubling every 6 CRF steps toward
    higher quality (the same slope x264 uses), clamped to a sane range.
    """
    bpp = 0.07 * 2 ** ((23 - crf) / 6.0)
    return int(min(60_000_000, max(500_000, width * height * fps * bpp)))


def _qscale_for(crf: int) -> int:
    """mpeg4 qscale (1 best .. 31 worst) for a CRF-style number."""
    return int(min(31, max(1, round(crf / 6))))


def _quality_args(codec: str, flag: str, crf: int, width: int, height: int,
                  fps: int) -> list[str]:
    if flag == '-b:v':
        return ['-b:v', str(_bitrate_for(width, height, fps, crf))]
    if flag == '-q:v':
        return ['-q:v', str(_qscale_for(crf))]
    return [flag, str(crf)]


def _encodes(cmd: list[str]) -> tuple[bool, str]:
    """Run one probe encode; ``(worked, first line of ffmpeg's complaint)``."""
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=_probe_timeout_s())
    except Exception as exc:
        return False, f'could not run: {exc}'
    if proc.returncode == 0:
        return True, ''
    detail = (proc.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
    return False, detail[0] if detail else f'exit {proc.returncode}'


def _probe_software_video(ffmpeg_path: str) -> str | None:
    """First software video encoder that really encodes, cached per ffmpeg."""
    if ffmpeg_path in _sw_video_cache:
        return _sw_video_cache[ffmpeg_path]
    with _sw_probe_lock:
        if ffmpeg_path in _sw_video_cache:
            return _sw_video_cache[ffmpeg_path]
        chosen: str | None = None
        for codec, flag in _SW_VIDEO_ENCODERS:
            cmd = [ffmpeg_path, '-hide_banner', '-loglevel', 'error', '-y',
                   '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=30:duration=0.3',
                   '-pix_fmt', 'yuv420p', '-frames:v', '3', '-c:v', codec,
                   *_quality_args(codec, flag, 23, 320, 240, 30), '-f', 'null', '-']
            ok, why = _encodes(cmd)
            if ok:
                chosen = codec
                break
            log.debug('Recording: software encoder %s unavailable (%s)', codec, why)
        if chosen is None:
            log.error('Recording: this ffmpeg (%s) cannot encode video at all', ffmpeg_path)
        elif chosen not in _SW_H264:
            log.warning(
                'Recording: this ffmpeg has no working H.264 encoder (libx264, '
                'libopenh264). On Fedora install the full ffmpeg from RPM Fusion '
                '(sudo dnf swap ffmpeg-free ffmpeg --allowerasing) or enable the '
                'Cisco openh264 repository. Recording MPEG-4 Part 2 instead, which '
                'plays everywhere but is larger than H.264.')
        elif chosen != _SW_VIDEO_ENCODERS[0][0]:
            log.warning('Recording: libx264 is not available in this ffmpeg; using %s '
                        '(a bitrate-controlled H.264 encoder)', chosen)
        else:
            log.info('Recording: software encoder available: %s', chosen)
        _sw_video_cache[ffmpeg_path] = chosen
        return chosen


def _probe_audio_codec(ffmpeg_path: str, preferred: str) -> str | None:
    """``preferred`` if it encodes, else the first of the fallbacks that does."""
    key = f'{ffmpeg_path}|{preferred}'
    if key in _sw_audio_cache:
        return _sw_audio_cache[key]
    with _sw_probe_lock:
        if key in _sw_audio_cache:
            return _sw_audio_cache[key]
        chosen: str | None = None
        for codec in (preferred, *[c for c in _AUDIO_FALLBACKS if c != preferred]):
            cmd = [ffmpeg_path, '-hide_banner', '-loglevel', 'error', '-y',
                   '-f', 'lavfi', '-i', 'sine=frequency=440:duration=0.2',
                   '-c:a', codec, '-b:a', '64k', '-f', 'null', '-']
            ok, why = _encodes(cmd)
            if ok:
                chosen = codec
                break
            log.debug('Recording: audio encoder %s unavailable (%s)', codec, why)
        if chosen is None:
            log.warning('Recording: no working audio encoder in this ffmpeg; '
                        'recording video only')
        elif chosen != preferred:
            log.warning('Recording: audio encoder %s is not available in this ffmpeg; '
                        'using %s', preferred, chosen)
        _sw_audio_cache[key] = chosen
        return chosen


class Recorder:
    """Manage an ffmpeg subprocess for recording raw RGB frames to disk."""

    def __init__(self, cfg: Config, width: int, height: int) -> None:
        self._enabled = bool(cfg.get('recording', 'enabled', default=True))
        self._auto_record = bool(cfg.get('recording', 'auto_record', default=False))
        self._directory = resolve_writable_path(
            cfg.get('recording', 'directory', default='recordings'), is_dir=True)
        self._ffmpeg_path = str(cfg.get('recording', 'ffmpeg_path', default='ffmpeg'))
        self._container = str(cfg.get('recording', 'container', default='mp4'))
        self._fps = int(cfg.get('recording', 'fps', default=60))
        self._codec = str(cfg.get('recording', 'codec', default='auto'))
        self._preset = str(cfg.get('recording', 'preset', default='veryfast'))
        self._crf = int(cfg.get('recording', 'crf', default=18))
        self._pixel_format = str(cfg.get('recording', 'pixel_format', default='yuv420p'))
        self._capture_audio = bool(cfg.get('recording', 'capture_audio', default=True))
        self._audio_input_format = str(cfg.get('recording', 'audio_input_format', default='pulse'))
        self._audio_input_device = str(cfg.get('recording', 'audio_input_device', default='')).strip()
        self._audio_codec = str(cfg.get('recording', 'audio_codec', default='aac'))
        self._audio_bitrate = str(cfg.get('recording', 'audio_bitrate', default='192k'))
        self._filename_prefix = str(cfg.get('recording', 'filename_prefix', default='unicornviz'))
        self._show_indicator = bool(cfg.get('recording', 'show_indicator', default=True))
        self._width = width
        self._height = height
        self._process: subprocess.Popen[bytes] | None = None
        self._current_path: Path | None = None
        self._started_at: float = 0.0
        self._resolved_audio_input: tuple[str, str] | None = None
        # Set by the app from the analyzer's active source, see
        # set_audio_source_hint().
        self._source_hint: str = ''
        # Encoder actually selected at spawn (see _resolve_encoder).
        self._active_codec: str = ''
        self._retrying_software: bool = False
        self._last_error: str = ''
        # Async writer state.  The render thread publishes into a single
        # latest-frame slot; a daemon thread paces that slot out to ffmpeg's
        # stdin at a constant rate (see _frame_writer_worker).
        self._frame_lock = threading.Lock()
        self._latest_frame: bytes | None = None
        self._writer_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._stderr_tail: deque[str] = deque(maxlen=20)
        self._finalizers: list[threading.Thread] = []
        self._finalizing_paths: set[Path] = set()
        self._finalizer_lock = threading.Lock()
        self._lingering_writer: threading.Thread | None = None
        self._recording_stopping: bool = False
        # Wallclock pacing state, all owned by the writer thread.
        self._pacing_start: float = 0.0
        self._frames_written: int = 0
        self._frames_duplicated: int = 0
        self._frames_dropped: int = 0
        # Set by the writer thread when ffmpeg dies mid-recording; consumed
        # once by the app loop so the operator sees the failure instead of a
        # lit REC indicator silently dropping every frame.
        self._write_failed: bool = False
        self._failure_reported: bool = False
        # Ceiling on how many duplicate frames one catch-up burst may emit,
        # so a long render stall cannot make the writer flood ffmpeg with a
        # multi-second wall of frames it then has to encode all at once.
        self._max_catch_up_frames: int = max(1, self._fps)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def auto_record(self) -> bool:
        return self._auto_record

    @property
    def show_indicator(self) -> bool:
        return self._show_indicator

    @property
    def active_codec(self) -> str:
        """Encoder chosen for the current/most recent recording."""
        return self._active_codec or self._codec

    @property
    def target_fps(self) -> int:
        """Constant frame rate the output is muxed at.

        The app caps its frame-tap readback at this rate: frames rendered
        beyond it would be paced straight back out again, so reading them
        off the GPU is pure cost.
        """
        return self._fps

    @property
    def is_recording(self) -> bool:
        """True only while ffmpeg is genuinely alive and accepting frames.

        ``poll()`` matters: ffmpeg exiting on its own (bad audio device,
        disk full, unsupported encoder) used to leave this True forever, so
        the REC indicator stayed lit over a dead encoder while every frame
        was dropped on the floor.
        """
        proc = self._process
        return (
            proc is not None
            and proc.stdin is not None
            and proc.poll() is None
            and not self._write_failed
        )

    @property
    def has_failed(self) -> bool:
        """True when the writer thread hit a fatal ffmpeg write failure."""
        return self._write_failed

    def consume_failure(self) -> str | None:
        """Return the failure message once after a writer-thread death.

        Subsequent calls return None until the next failure; lets the app
        loop flash exactly one operator-facing notice per incident.
        """
        if self._write_failed and not self._failure_reported:
            self._failure_reported = True
            return self._last_error or 'recording writer failed'
        return None

    @property
    def current_path(self) -> Path | None:
        return self._current_path

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def elapsed_seconds(self) -> float:
        if not self.is_recording or self._started_at == 0.0:
            return 0.0
        return max(0.0, time.monotonic() - self._started_at)

    @property
    def resolved_audio_input(self) -> tuple[str, str] | None:
        return self._resolved_audio_input

    def _build_output_path(self) -> Path:
        self._directory.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        path = self._directory / f'{self._filename_prefix}_{ts}.{self._container}'
        n = 1
        # A segment still being finalized (a resize rotated the recording within
        # the same second) or any existing file must never be reused.
        while path.exists() or path in self._finalizing_paths:
            n += 1
            path = self._directory / f'{self._filename_prefix}_{ts}_{n}.{self._container}'
        return path

    def _pactl(self, *args: str) -> str | None:
        """Cached pactl query (unicornviz.audio.pactl); None when unavailable.

        Recording starts on the main thread; the three queries behind source
        resolution are answered from the shared cache, refreshed in the
        background every few seconds, instead of three fresh spawns.
        """
        return run_pactl(*args)

    def _pulse_sink_states(self) -> list[tuple[str, str]]:
        """Return ``(sink_name, state)`` for every sink, newest pactl format.

        ``pactl list short sinks`` emits tab-separated columns ending in the
        run state (RUNNING / IDLE / SUSPENDED).  Only the name and the state
        are load-bearing here, so the middle columns are ignored rather than
        parsed positionally — they differ between PulseAudio and PipeWire.
        """
        out = self._pactl('list', 'short', 'sinks')
        if not out:
            return []
        rows: list[tuple[str, str]] = []
        for line in out.splitlines():
            parts = [p.strip() for p in line.split('\t') if p.strip()]
            if len(parts) >= 3:
                rows.append((parts[1], parts[-1].upper()))
        return rows

    def _pulse_default_sink(self) -> str:
        """Return the server's default sink name, or '' when unknown."""
        out = self._pactl('info')
        if not out:
            return ''
        for line in out.splitlines():
            if line.startswith('Default Sink:'):
                return line.split(':', 1)[1].strip()
        return ''

    # Config-editor-tweakable settings: attribute name and inclusive range.
    # Everything here is read at spawn time, so a change lands on the next
    # recording rather than mutating one already in flight.
    TWEAKABLES: dict[str, tuple[str, float, float]] = {
        'fps': ('_fps', 15.0, 120.0),
        'crf': ('_crf', 0.0, 51.0),
        'capture_audio': ('_capture_audio', 0.0, 1.0),
        'auto_record': ('_auto_record', 0.0, 1.0),
        'show_indicator': ('_show_indicator', 0.0, 1.0),
    }

    def apply_setting(self, key: str, value: float) -> None:
        """Apply a config-editor tweakable to this recorder.

        Applies to the *next* recording: ffmpeg is configured entirely at
        spawn time, so changing frame rate or quality mid-encode is not
        something the format can express.
        """
        spec = self.TWEAKABLES.get(key)
        if spec is None:
            return
        attr, low, high = spec
        clamped = max(low, min(high, float(value)))
        current = getattr(self, attr)
        setattr(self, attr, type(current)(clamped) if isinstance(current, bool)
                else (int(clamped) if isinstance(current, int) else clamped))
        if key == 'fps':
            self._max_catch_up_frames = max(1, self._fps)

    def set_directory(self, path: str) -> None:
        """Folder the *next* recording is written to (config editor)."""
        self._directory = resolve_writable_path(str(path).strip() or 'recordings', is_dir=True)

    def set_pulse_source_name(self, name: str) -> None:
        """Pin the ffmpeg audio device, or clear it to resume auto-detection."""
        self._audio_input_device = (name or '').strip()

    def available_audio_sources(self) -> list[tuple[str, str]]:
        """Return selectable ``(pulse_source_name, human_label)`` monitors.

        Used by the config editor's source picker so the operator can pin the
        output their set actually plays through instead of relying on
        detection.
        """
        out = self._pactl('list', 'sinks')
        if not out:
            return []
        sources: list[tuple[str, str]] = []
        name = ''
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith('Name:'):
                name = stripped.split(':', 1)[1].strip()
            elif stripped.startswith('Description:') and name:
                desc = stripped.split(':', 1)[1].strip()
                sources.append((f'{name}.monitor', desc))
                name = ''
        return sources

    def set_audio_source_hint(self, label: str | None) -> None:
        """Tell the recorder which audio source is driving the visuals.

        The app passes the analyzer's current source label here before
        starting.  Whatever the visualizer is listening to *is* the show
        audio by definition, which makes it a far better answer than any
        guess based on which output happens to look busy.
        """
        self._source_hint = (label or '').strip()

    def _sink_name_for_description(self, description: str) -> str:
        """Map a human-readable device description to a pulse sink name.

        sounddevice reports PipeWire endpoints by their *description*
        ('DDJ-REV1 Analog Surround 4.0') while ffmpeg needs the sink *name*
        ('alsa_output.usb-AlphaTheta_...analog-surround-40').  pactl is the
        only thing that knows both, so it does the translation.
        """
        out = self._pactl('list', 'sinks')
        if not out:
            return ''
        current_name = ''
        wanted = description.strip().lower()
        for line in out.splitlines():
            stripped = line.strip()
            if stripped.startswith('Name:'):
                current_name = stripped.split(':', 1)[1].strip()
            elif stripped.startswith('Description:'):
                if stripped.split(':', 1)[1].strip().lower() == wanted:
                    return current_name
        return ''

    def _resolve_pulse_source(self) -> str:
        """Resolve the Pulse/PipeWire source that actually carries the show.

        The previous implementation always took the **default sink's**
        monitor.  That is wrong for the setup this project exists to serve:
        when the set plays out of a DJ controller (or any non-default
        output), the default sink is idle and its monitor records digital
        silence — a recording with a valid, entirely empty audio stream.

        Resolution order:

        1. an explicit ``[recording] audio_input_device``;
        2. the source the **visualizer is analyzing** — the recording then
           always contains the audio that produced the visuals;
        3. the monitor of a sink that is **actually playing** (RUNNING),
           preferring the default sink when several are;
        4. the default sink's monitor, with a warning that it is idle;
        5. ``'default'`` when pactl is unavailable at all.
        """
        if self._audio_input_device:
            log.info(
                'Recording audio: using configured device %s',
                self._audio_input_device,
            )
            return self._audio_input_device

        hint = self._source_hint
        if hint and hint not in ('disabled', 'inactive', 'default input'):
            # The analyzer may already be on a monitor source; if the label
            # names a sink we know, capture that sink's monitor directly.
            sink = self._sink_name_for_description(hint)
            if sink:
                log.info(
                    'Recording audio: following the visualizer source "%s" -> %s',
                    hint,
                    sink,
                )
                return f'{sink}.monitor'
            log.debug(
                'Recording audio: visualizer source "%s" does not name a known '
                'output; falling back to output-state detection.',
                hint,
            )

        sinks = self._pulse_sink_states()
        default_sink = self._pulse_default_sink()
        running = [name for name, state in sinks if state == 'RUNNING']
        log.debug(
            'Recording audio source scan: default=%s sinks=%s',
            default_sink or '<unknown>',
            sinks or '<none>',
        )

        if running:
            chosen = default_sink if default_sink in running else running[0]
            if len(running) > 1:
                log.info(
                    'Recording audio: %d outputs are playing (%s); capturing %s. '
                    'Set [recording] audio_input_device to pin a specific one.',
                    len(running),
                    ', '.join(running),
                    chosen,
                )
            else:
                log.info('Recording audio: capturing the active output %s', chosen)
            return f'{chosen}.monitor'

        if default_sink:
            log.warning(
                'Recording audio: nothing is playing right now, so falling back '
                'to the default output monitor (%s). If the set plays through a '
                'different device the recording will be SILENT — set '
                '[recording] audio_input_device to that device.',
                default_sink,
            )
            return f'{default_sink}.monitor'

        log.warning(
            'Recording audio: could not query pactl; using the Pulse "default" '
            'source, which is normally a microphone rather than the show audio.'
        )
        return 'default'

    def _resolve_windows_dshow_device(self) -> str | None:
        """Enumerate DirectShow audio devices; pick a loopback-style source.

        Only loopback-class devices (Stereo Mix / virtual cables) are
        accepted — falling back to a microphone would silently record room
        noise instead of the show audio.
        """
        try:
            proc = subprocess.run(
                [self._ffmpeg_path, '-hide_banner', '-list_devices', 'true',
                 '-f', 'dshow', '-i', 'dummy'],
                capture_output=True,
                text=True,
                timeout=10.0,
            )
            listing = (proc.stderr or '') + (proc.stdout or '')
        except Exception as exc:
            log.warning('Recording: dshow device enumeration failed: %s', exc)
            return None
        devices = re.findall(r'"([^"]+)"\s*\(audio\)', listing)
        for pattern in ('stereo mix', 'loopback', 'virtual-audio-capturer',
                        'cable output', 'what u hear'):
            for name in devices:
                if pattern in name.lower():
                    return name
        return None

    def _resolve_audio_input(self) -> tuple[str, str] | None:
        """Return the ffmpeg audio input (format, device), or None to skip audio.

        On Windows the Linux default 'pulse' is remapped to DirectShow with
        loopback-device discovery; when no loopback device exists the
        recording proceeds video-only (with an operator-facing warning)
        instead of failing to spawn ffmpeg at all.
        """
        input_format = self._audio_input_format.lower()
        if sys.platform == 'win32' and input_format in ('pulse', 'dshow', 'auto', ''):
            device = self._audio_input_device
            if device and not device.startswith(('audio=', 'video=')):
                device = f'audio={device}'
            if not device:
                found = self._resolve_windows_dshow_device()
                if found is None:
                    log.warning(
                        'Recording: no loopback audio device found — enable '
                        '"Stereo Mix" or install a virtual audio cable, or set '
                        '[recording] audio_input_device. Recording video-only.'
                    )
                    return None
                device = f'audio={found}'
            return 'dshow', device
        if input_format == 'pulse':
            return 'pulse', self._resolve_pulse_source()
        return input_format, self._audio_input_device or 'default'

    def _resolve_encoder(self) -> tuple[str, list[str], str, str]:
        """Return ``(codec, pre_input, filter_suffix, quality_flag)`` to use.

        ``codec = "auto"`` probes for a working hardware encoder, then walks
        the software chain (libx264, libopenh264, mpeg4) with real test
        encodes, because the ffmpeg on a stock Fedora box has no libx264 and
        often no usable VA-API H.264 encoder.  Raises
        :class:`NoVideoEncoderError` when nothing encodes.  A named codec is
        used as given, with its own quality flag.
        """
        name = self._codec.strip()
        if name.lower() == 'auto':
            hw = _probe_hw_encoder(self._ffmpeg_path)
            if hw is not None:
                return hw
            sw = _probe_software_video(self._ffmpeg_path)
            if sw is None:
                raise NoVideoEncoderError(
                    f'no video encoder of {self._ffmpeg_path} could encode a test frame')
            return sw, [], '', _quality_flag_for(sw)
        for entry in _HW_ENCODERS:
            if entry[0] == name:                 # a pinned hardware encoder keeps its device setup
                device = _render_device()
                return entry[0], [a.format(device=device) for a in entry[1]], entry[2], entry[3]
        return name, [], '', _quality_flag_for(name)

    def _resolve_audio_codec(self) -> str | None:
        """The audio encoder to use, or None when none works.

        The configured codec (``aac`` by default) is probed and, if this
        ffmpeg lacks it, replaced by the first working fallback.
        """
        return _probe_audio_codec(self._ffmpeg_path, self._audio_codec)

    def _build_command(self, output_path: Path) -> list[str]:
        codec, pre_input, filter_suffix, quality_flag = self._resolve_encoder()
        self._active_codec = codec
        audio_codec = self._resolve_audio_codec() if self._capture_audio else None
        command = [
            self._ffmpeg_path,
            '-y',
            *pre_input,
            '-loglevel',
            'error',
            '-nostdin',
            '-f',
            'rawvideo',
            '-pix_fmt',
            'rgb24',
            '-video_size',
            f'{self._width}x{self._height}',
            '-framerate',
            str(self._fps),
            # The writer thread paces frames to exactly this rate, so the
            # declared framerate and the real arrival rate agree.
            '-thread_queue_size',
            '64',
            '-i',
            '-',
        ]
        self._resolved_audio_input = (
            self._resolve_audio_input() if audio_codec is not None else None
        )
        if self._resolved_audio_input is not None:
            audio_format, audio_device = self._resolved_audio_input
            command += [
                # A live capture cannot be back-pressured: if the muxer is
                # busy when samples arrive they are simply lost, which shows
                # up as audio dropouts.  A deep input queue absorbs that.
                '-thread_queue_size',
                '1024',
                '-f',
                audio_format,
                '-i',
                audio_device,
            ]
        # Map explicitly rather than relying on ffmpeg's automatic stream
        # selection, so a device that exposes several streams cannot quietly
        # change which one gets recorded.
        command += ['-map', '0:v:0']
        if self._resolved_audio_input is not None:
            command += ['-map', '1:a:0']
        # GL reads back bottom-up; flip once here rather than on the CPU.
        # Hardware encoders append their own upload step to this chain.
        vfilter = 'vflip'
        if self._width % 2 or self._height % 2:
            # 4:2:0 needs even sides: libx264 exits at once on 1281x721
            # (core audit 2026-11-25, P2-7).  Drop the odd column/row.
            vfilter += f',crop={self._width // 2 * 2}:{self._height // 2 * 2}:0:0'
        vfilter += f',{filter_suffix}' if filter_suffix else ''
        command += ['-vf', vfilter, '-c:v', codec]
        if codec == 'libx264':
            # -preset is an x264 concept; hardware encoders name their own
            # speed controls differently and reject it.
            command += ['-preset', self._preset]
        command += _quality_args(codec, quality_flag, self._crf,
                                 self._width, self._height, self._fps)
        if not filter_suffix:
            # A GPU-surface pipeline sets its own output format; forcing one
            # here would insert a download and undo the point of the thing.
            command += ['-pix_fmt', self._pixel_format]
        command += ['-movflags', '+faststart']
        if self._resolved_audio_input is not None:
            command += [
                '-c:a',
                audio_codec,
                '-b:a',
                self._audio_bitrate,
                '-shortest',
            ]
        else:
            command.append('-an')
        log.info('Recording encoders: video %s (%s), audio %s', codec,
                 'hardware' if filter_suffix or codec in _HW_NAMES else 'software',
                 audio_codec if self._resolved_audio_input is not None else 'none')
        command.append(str(output_path))
        return command

    def start(self) -> bool:
        """Start a new recording session."""
        if not self._enabled:
            self._last_error = 'Recording disabled'
            return False
        if self.is_recording:
            return True
        lingering = self._lingering_writer
        if lingering is not None and lingering.is_alive():
            # The previous recording's writer is stuck on a stalled encoder; its
            # finalizer will kill it.  Two writers sharing the pacing state
            # would corrupt both, so wait briefly and otherwise refuse.
            lingering.join(timeout=min(self._WRITER_JOIN_TIMEOUT_S, 0.5))
            if lingering.is_alive():
                self._last_error = 'Previous recording is still finishing; try again in a moment'
                log.warning(self._last_error)
                return False
        self._lingering_writer = None

        output_path = self._build_output_path()
        try:
            command = self._build_command(output_path)
        except NoVideoEncoderError as exc:
            self._last_error = ('Recording unavailable: this ffmpeg has no usable video '
                                'encoder (install the full ffmpeg, e.g. from RPM Fusion)')
            log.error('%s (%s)', self._last_error, exc)
            return False
        log.debug(
            'Recording start requested: size=%dx%d fps=%d codec=%s preset=%s crf=%d audio=%s output=%s',
            self._width,
            self._height,
            self._fps,
            self._codec,
            self._preset,
            self._crf,
            self._capture_audio,
            output_path,
        )
        log.debug('Recording command: %s', ' '.join(command))
        try:
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                # Captured, not discarded: this is the only channel that ever
                # says *why* a recording failed.  _stderr_reader_worker must
                # drain it or a full pipe buffer will stall ffmpeg.
                stderr=subprocess.PIPE,
                # New process group so the Windows graceful-stop path
                # (CTRL_BREAK_EVENT in _send_graceful_stop) can target ffmpeg.
                creationflags=(
                    subprocess.CREATE_NEW_PROCESS_GROUP
                    if sys.platform == 'win32' else 0
                ),
            )
            self._current_path = output_path
            self._started_at = time.monotonic()
            self._last_error = ''
            # Start the async writer thread.
            self._recording_stopping = False
            self._write_failed = False
            self._failure_reported = False
            self._latest_frame = None
            self._stderr_tail = deque(maxlen=20)       # per recording: an old finalizer keeps its own
            self._frames_written = 0
            self._frames_duplicated = 0
            self._frames_dropped = 0
            # Pace from process spawn rather than from the first frame: the
            # audio input starts recording the moment ffmpeg comes up, so
            # anchoring video to the same instant keeps the two aligned.
            self._pacing_start = time.monotonic()
            self._stderr_thread = threading.Thread(
                target=self._stderr_reader_worker,
                args=(self._process, self._stderr_tail),
                name='uv-rec-stderr',
                daemon=True,
            )
            self._stderr_thread.start()
            self._writer_thread = threading.Thread(
                target=self._frame_writer_worker,
                args=(self._process, self._stderr_tail),
                name='uv-rec-writer',
                daemon=True,
            )
            self._writer_thread.start()
            if self._resolved_audio_input is not None:
                log.info(
                    'Recording audio source: %s (%s)',
                    self._resolved_audio_input[1],
                    self._resolved_audio_input[0],
                )
            log.info('Recording started: %s', output_path)
            return True
        except FileNotFoundError:
            self._last_error = f'ffmpeg not found: {self._ffmpeg_path}'
            self._process = None
            self._current_path = None
            log.error(self._last_error)
            return False
        except Exception as exc:
            self._last_error = f'Recording start failed: {exc}'
            self._process = None
            self._current_path = None
            log.error(self._last_error)
            return self._retry_in_software()

    def _stderr_reader_worker(self, proc: Any = None, tail: deque[str] | None = None) -> None:
        """Daemon thread: drain ffmpeg's stderr so it can never block.

        A piped stderr that nobody reads fills its kernel buffer and wedges
        ffmpeg mid-encode, so this thread is mandatory, not diagnostic
        garnish.  ffmpeg runs at ``-loglevel error``, so anything arriving
        here is a real problem and is logged as such — previously all of it
        went to DEVNULL, which is why a failed recording never explained
        itself.
        """
        proc = proc if proc is not None else self._process
        tail = tail if tail is not None else self._stderr_tail
        if proc is None or proc.stderr is None:
            return
        try:
            for raw in proc.stderr:
                line = raw.decode('utf-8', 'replace').strip()
                if not line:
                    continue
                tail.append(line)
                log.warning('ffmpeg: %s', line)
        except Exception as exc:
            log.debug('Recording stderr reader exited: %s', exc)

    def _retry_in_software(self) -> bool:
        """Fall back to a software encoder once when a hardware encoder failed to spawn.

        The probe encodes a real frame, so a hardware encoder that gets this
        far usually works -- but a driver can still refuse the actual
        resolution or run out of surfaces.  A recording that silently does
        not happen is the worst outcome, so give up the acceleration rather
        than the recording.  Guarded so the retry cannot recurse.
        """
        global _hw_encoder_cache
        if self._active_codec in ('', *_SW_VIDEO_CODECS) or self._retrying_software:
            return False
        log.warning(
            'Recording: %s failed to start; retrying with a software encoder',
            self._active_codec,
        )
        _hw_encoder_cache = False  # do not re-pick it this session
        self._retrying_software = True
        try:
            return self.start()
        finally:
            self._retrying_software = False

    #: How long ffmpeg may go without touching the output file before it is
    #: considered wedged rather than working.  Finalizing is I/O, not
    #: computation, so a healthy encoder always keeps the file moving.
    _FINALIZE_STALL_TIMEOUT_S = 20.0
    #: Absolute ceiling, however much progress it appears to be making.
    _FINALIZE_MAX_WAIT_S = 600.0

    def _await_finalize(
        self,
        process: subprocess.Popen[bytes],
        output_path: Path | None,
    ) -> int:
        """Wait for ffmpeg to finish writing, escalating only when stuck.

        ``-movflags +faststart`` moves the index to the front of the file,
        which means **rewriting the whole thing** once recording stops.  A
        long set is many gigabytes, so that pass legitimately takes tens of
        seconds -- far longer than the fixed 10s+10s budget this used to
        allow before sending SIGKILL, which would destroy the very file it
        was trying to close.

        So progress is what is measured, not elapsed time: as long as the
        output file keeps changing (its size or, during the in-place
        rewrite, its modification time), ffmpeg is working and is left
        alone.
        Escalation happens only when it goes quiet.
        """
        deadline = time.monotonic() + self._FINALIZE_MAX_WAIT_S
        last_size = -1
        last_mtime_ns = -1
        last_progress = time.monotonic()
        escalated = False
        announced = False

        while True:
            try:
                return_code = process.wait(timeout=0.5)
                if announced:
                    log.info('Recording: finalize complete')
                return return_code
            except subprocess.TimeoutExpired:
                pass

            size = -1
            mtime_ns = -1
            if output_path is not None:
                try:
                    st = output_path.stat()
                    size, mtime_ns = st.st_size, st.st_mtime_ns
                except OSError:
                    size = mtime_ns = -1
            now = time.monotonic()
            # The +faststart pass rewrites the file in place: its size stays
            # constant while every write still moves the mtime, so either one
            # changing is progress (core audit 2026-11-25, P2-5).
            if size != last_size or mtime_ns != last_mtime_ns:
                last_size = size
                last_mtime_ns = mtime_ns
                last_progress = now
                if not announced and now - (deadline - self._FINALIZE_MAX_WAIT_S) > 2.0:
                    log.info(
                        'Recording: finalizing %s (%.1f GB) — rewriting the index, '
                        'this can take a moment',
                        output_path.name if output_path else '?',
                        max(0, size) / 1073741824.0,
                    )
                    announced = True
                continue

            stalled = now - last_progress
            if stalled >= self._FINALIZE_STALL_TIMEOUT_S and not escalated:
                escalated = True
                last_progress = now
                log.warning(
                    'Recording: no output progress for %.0fs; asking ffmpeg to '
                    'finalize gracefully', stalled,
                )
                _send_graceful_stop(process)
            elif stalled >= self._FINALIZE_STALL_TIMEOUT_S and escalated:
                log.warning(
                    'Recording: ffmpeg wedged with no output progress — killing '
                    '(output may be unplayable)'
                )
                process.kill()
                return process.wait(timeout=5.0)

            if now >= deadline:
                log.warning(
                    'Recording: finalize exceeded %.0fs — killing',
                    self._FINALIZE_MAX_WAIT_S,
                )
                process.kill()
                return process.wait(timeout=5.0)

    def _frame_writer_worker(self, proc: Any = None, tail: deque[str] | None = None) -> None:
        """Daemon thread: pace the latest frame out to ffmpeg at constant rate.

        The output is muxed as **constant** frame rate, so the number of
        frames handed to ffmpeg has to match elapsed wallclock — not the
        number of frames the app happened to render.  The render loop is
        variable-rate by nature (heavy scene, preset compile, 4K mirror), and
        writing one frame per rendered frame while telling ffmpeg the stream
        was 60 fps produced video that played back fast and drifted out of
        sync with the real-time audio track.

        So: each tick, work out how many frames *should* exist by now,
        duplicate the newest frame to fill any gap, and skip ahead rather
        than flood if the deficit is absurd.  Duplicates cost almost nothing
        in the encoded file (empty P-frames) and keep audio aligned.
        """
        interval = 1.0 / float(self._fps)
        last_written: bytes | None = None
        # Bound to the process (and stderr tail) of the recording it was started
        # for, so a stopped recording's writer can never touch the next one's.
        bound = proc if proc is not None else self._process
        err_tail = tail if tail is not None else self._stderr_tail
        while not self._recording_stopping:
            proc = bound
            if proc is None or proc.stdin is None:
                break
            if proc.poll() is not None:
                tail = '; '.join(err_tail) or f'exit code {proc.returncode}'
                self._last_error = f'ffmpeg exited during recording: {tail}'
                self._write_failed = True
                log.error(self._last_error)
                break

            with self._frame_lock:
                frame = self._latest_frame
            if frame is None:
                # No frame has been rendered yet; hold the pacing clock so
                # the first frame back-fills the startup gap and the video
                # timeline still lines up with the audio.
                time.sleep(min(interval, 0.005))
                continue

            now = time.monotonic()
            due = int((now - self._pacing_start) / interval) + 1
            deficit = due - self._frames_written
            if deficit <= 0:
                time.sleep(min(interval, 0.002))
                continue
            if deficit > self._max_catch_up_frames:
                skipped = deficit - self._max_catch_up_frames
                self._frames_written += skipped
                self._frames_dropped += skipped
                deficit = self._max_catch_up_frames
                log.debug('Recording pacing fell %d frames behind; resynced', skipped)

            try:
                for _ in range(deficit):
                    proc.stdin.write(frame)
                    self._frames_written += 1
                    if frame is last_written:
                        self._frames_duplicated += 1
                    last_written = frame
            except (BrokenPipeError, OSError) as exc:
                if not self._recording_stopping:
                    tail = '; '.join(err_tail)
                    self._last_error = (
                        f'Recording write failed: {exc}'
                        + (f' ({tail})' if tail else '')
                    )
                    self._write_failed = True
                    log.error(self._last_error)
                break
        log.info(
            'Recording frames: %d written (%d duplicated to hold %d fps, %d skipped)',
            self._frames_written,
            self._frames_duplicated,
            self._fps,
            self._frames_dropped,
        )

    def write_frame(self, rgb_bytes: bytes) -> bool:
        """Publish a raw RGB frame as the newest available (non-blocking).

        Only the most recent frame matters: the writer thread paces output
        on its own clock, so an extra frame rendered inside one tick would
        be discarded anyway.  Returns False when recording is not active.
        """
        if not self.is_recording or self._recording_stopping:
            return False
        with self._frame_lock:
            self._latest_frame = rgb_bytes
        return True

    #: Longest the finalizer waits for the writer thread to leave on its own
    #: before treating it as stuck inside ``stdin.write()``.
    _WRITER_JOIN_TIMEOUT_S = 5.0
    #: Longest ``stdin.close()`` may take before the encoder is killed.
    _STDIN_CLOSE_TIMEOUT_S = 3.0

    @property
    def is_finalizing(self) -> bool:
        """True while a stopped recording is still being finished in the background."""
        with self._finalizer_lock:
            return any(t.is_alive() for t in self._finalizers)

    @property
    def finalizing_paths(self) -> list[Path]:
        with self._finalizer_lock:
            return sorted(self._finalizing_paths)

    @property
    def size(self) -> tuple[int, int]:
        """The frame size the next (or current) recording is configured for."""
        return (self._width, self._height)

    def resize(self, width: int, height: int) -> bool:
        """Set the frame size for the next recording; True if it changed.

        The recorder used to keep the size it was built with, so a recording
        restarted after a window resize was configured for the old geometry
        while the new frames arrived at the new one.  Not allowed mid-recording
        (ffmpeg's input size is fixed at spawn).
        """
        if self._process is not None:
            return False
        width, height = int(width), int(height)
        if (width, height) == (self._width, self._height) or width <= 0 or height <= 0:
            return False
        self._width, self._height = width, height
        return True

    def stop(self) -> Path | None:
        """Stop the current recording and return the output path, if any.

        Returns at once: the writer join, the stdin close and ffmpeg's
        ``+faststart`` rewrite (tens of seconds for a long set) run on a
        finalizer thread, never on the caller's (the render thread's).  A new
        recording may start immediately; it gets its own file name.  Use
        :meth:`wait_finalized` (or :meth:`shutdown`) to wait for the file.
        """
        process = self._process
        output_path = self._current_path
        if process is None:
            return output_path
        log.debug('Stopping recording: %s', output_path)
        self._recording_stopping = True
        writer = self._writer_thread
        stderr_thread = self._stderr_thread
        stderr_tail = self._stderr_tail
        self._latest_frame = None
        self._writer_thread = None
        self._stderr_thread = None
        self._process = None
        self._current_path = None
        self._started_at = 0.0
        if writer is not None and writer.is_alive():
            self._lingering_writer = writer       # start() must not overlap it
        job = threading.Thread(
            target=self._finalize, name='uv-rec-finalize', daemon=True,
            args=(process, output_path, writer, stderr_thread, stderr_tail))
        with self._finalizer_lock:
            self._finalizers = [t for t in self._finalizers if t.is_alive()]
            self._finalizers.append(job)
            if output_path is not None:
                self._finalizing_paths.add(output_path)
        job.start()
        return output_path

    def _close_stdin_bounded(self, process: subprocess.Popen[bytes]) -> None:
        """Close ffmpeg's stdin without ever hanging on it.

        ``close()`` flushes into the pipe and needs the BufferedWriter lock, so
        it blocks when the encoder stopped reading.  It runs on a helper thread;
        if it is not done in ``_STDIN_CLOSE_TIMEOUT_S`` the encoder is killed,
        which breaks the pipe and lets it return.
        """
        stdin = process.stdin
        if stdin is None:
            return
        closer = threading.Thread(target=lambda: self._swallow(stdin.close),
                                  name='uv-rec-close', daemon=True)
        closer.start()
        closer.join(timeout=self._STDIN_CLOSE_TIMEOUT_S)
        if closer.is_alive():
            log.warning('Recording: closing ffmpeg stdin blocked for %.1fs; killing the encoder',
                        self._STDIN_CLOSE_TIMEOUT_S)
            self._swallow(process.kill)
            closer.join(timeout=2.0)

    @staticmethod
    def _swallow(fn) -> None:
        try:
            fn()
        except Exception as exc:                 # noqa: BLE001 - teardown must finish
            log.debug('Recording teardown step failed: %s', exc)

    def _finalize(self, process: subprocess.Popen[bytes], output_path: Path | None,
                  writer: threading.Thread | None, stderr_thread: threading.Thread | None,
                  stderr_tail: deque[str]) -> None:
        """Finish a stopped recording off the render thread (P1-2 / P1-3)."""
        try:
            if writer is not None:
                writer.join(timeout=self._WRITER_JOIN_TIMEOUT_S)
                if writer.is_alive():
                    # Stuck inside stdin.write() against an encoder that stopped
                    # reading, holding the lock close() needs: kill BEFORE
                    # touching stdin, which breaks the pipe and frees the writer.
                    log.warning('Recording writer thread did not exit within %.1fs; '
                                'killing the encoder (the file may be unplayable)',
                                self._WRITER_JOIN_TIMEOUT_S)
                    self._swallow(process.kill)
                    writer.join(timeout=2.0)
                if self._lingering_writer is writer and not writer.is_alive():
                    self._lingering_writer = None
            self._close_stdin_bounded(process)
            return_code = self._await_finalize(process, output_path)
            if stderr_thread is not None:
                stderr_thread.join(timeout=2.0)
            if return_code != 0:
                tail = '; '.join(stderr_tail)
                self._last_error = (
                    f'Recording exited with code {return_code}'
                    + (f': {tail}' if tail else '')
                )
                log.warning(self._last_error)
            elif output_path is not None:
                log.info('Recording saved: %s', output_path)
        except Exception as exc:                 # noqa: BLE001
            self._last_error = f'Recording stop failed: {exc}'
            log.warning(self._last_error)
        finally:
            with self._finalizer_lock:
                if output_path is not None:
                    self._finalizing_paths.discard(output_path)

    def wait_finalized(self, timeout_s: float | None = None) -> bool:
        """Wait for every background finalization; True when none is left."""
        end = None if timeout_s is None else time.monotonic() + timeout_s
        while True:
            with self._finalizer_lock:
                pending = [t for t in self._finalizers if t.is_alive()]
            if not pending:
                return True
            left = None if end is None else end - time.monotonic()
            if left is not None and left <= 0:
                return False
            pending[0].join(timeout=left)

    def shutdown(self, timeout_s: float = 60.0) -> None:
        """App exit: stop, then give the file time to finish (bounded)."""
        self.stop()
        if not self.wait_finalized(timeout_s):
            log.warning('Recording: still finalizing after %.0fs at exit; ffmpeg '
                        'continues on its own', timeout_s)
