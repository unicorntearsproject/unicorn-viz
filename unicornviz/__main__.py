"""
Entry point for both ``python -m unicornviz`` and the
``unicorn-viz`` console-script installed by pyproject.toml.

SDL2 driver selection (Wayland vs X11) happens in app.py before
``import sdl2`` so the environment variable is set before SDL loads.
"""
from __future__ import annotations

import os

# OpenBLAS starts one worker per logical core the moment numpy loads, and
# those workers busy-wait for a while after every BLAS call.  Nothing in
# this process does a matrix product big enough to need them; what they
# do is steal cores from the audio, render and mixer-analysis threads
# (found by the mixer seat, 2026-09-16, as CPU held by idle BLAS threads).
# One thread each, set before the first numpy import anywhere in the
# process.  setdefault: an operator who exports their own value keeps it.
# The Demucs subprocess in dj-mixer-01 sets its own thread counts and is
# not affected.
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

import argparse
import faulthandler
import logging
import shutil
import sys
import threading
from datetime import datetime
from pathlib import Path

from unicornviz.stall_watchdog import StallWatchdog
from unicornviz.config import Config, ConfigValidationError
from unicornviz.dropins import register_dropin_config_validators
from unicornviz.paths import APP_ROOT, resolve_path, user_state_dir
from unicornviz.remote_objects import watch_gil_warnings

# Kept open for the process lifetime so faulthandler can still write to it
# from the signal handler after a native crash (segfault, etc.).
_faulthandler_file: object | None = None

# Modules the interpreter re-enabled the GIL for (free-threaded builds only);
# filled by remote_objects.watch_gil_warnings() and reported once after the
# startup imports (see _log_interpreter_status).
_GIL_FORCED_BY: list[str] = []


def _log_interpreter_status() -> None:
    """One line per process: interpreter build, and whether the GIL is really off.

    The main process is expected to have the GIL on, on a free-threaded
    build, until moderngl, glcontext and python-rtmidi ship ``cp314t``
    wheels that declare support (plan W1): INFO for that known set, WARNING
    for any other module (for example ``cv2`` once the webcam loads).  The
    audio helper logs its own line from remote_objects.
    """
    from unicornviz.remote_objects import (  # noqa: PLC0415
        MAIN_EXPECTED_GIL_MODULES,
        gil_status,
    )
    log = logging.getLogger('unicornviz.startup')
    unexpected = [m for m in _GIL_FORCED_BY if m not in MAIN_EXPECTED_GIL_MODULES]
    line = gil_status(_GIL_FORCED_BY)
    if unexpected:
        log.warning('Interpreter: %s -- GIL turned on by %s, which is not in the '
                    'known set (%s)', line, ', '.join(unexpected),
                    ', '.join(sorted(MAIN_EXPECTED_GIL_MODULES)))
    else:
        log.info('Interpreter: %s', line)


class _LogBandFilter(logging.Filter):
    """Filter records by a coarse log band while always allowing errors.

    Bands:
      - DEBUG: allow DEBUG/INFO/WARNING and errors
      - INFO:  allow INFO and errors (suppress DEBUG/WARNING)
      - WARN:  allow WARNING and errors (suppress DEBUG/INFO)
    """

    def __init__(self, band: str) -> None:
        super().__init__()
        self._band = band

    def filter(self, record: logging.LogRecord) -> bool:
        # Hard errors always show.
        if record.levelno >= logging.ERROR:
            return True

        if self._band == 'DEBUG':
            return record.levelno in (logging.DEBUG, logging.INFO, logging.WARNING)
        if self._band == 'INFO':
            return record.levelno in (logging.INFO, logging.WARNING)
        if self._band == 'WARN':
            return record.levelno == logging.WARNING
        # Fallback: default logging behavior.
        return True


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='unicorn-viz',
        description='Fullscreen demoscene visualizer with audio-reactive GPU effects, ANSI art, and MIDI control.',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument('--config', default=str(APP_ROOT / 'config.toml'), help='Path to TOML config file.')
    parser.add_argument('--self-test', action='store_true', help='Headless install check: verify APP_ROOT, bundled assets, and core dependencies, then exit (0 = OK). Opens no window or audio device.')

    display = parser.add_argument_group('display')
    display.add_argument('--width', type=int, help='Window width in pixels.')
    display.add_argument('--height', type=int, help='Window height in pixels.')
    display.add_argument('--title', help='Window title.')
    display.add_argument('--display-index', type=int, help='SDL display index / monitor to target at startup and for fullscreen.')
    display.add_argument('--display-mode', choices=['single', 'span_all', 'mirror_all'], help='Display layout mode: target one display, span across all displays, or mirror the output on all displays.')
    fullscreen = display.add_mutually_exclusive_group()
    fullscreen.add_argument('--fullscreen', action='store_true', help='Start fullscreen.')
    fullscreen.add_argument('--windowed', action='store_true', help='Start windowed.')

    display.add_argument(
        '--fps-limit', type=int, metavar='FPS',
        help='Render frame cap; 0 follows the display vsync. Locks to the '
             'nearest whole division of the refresh rate (default 30).',
    )

    demo = parser.add_argument_group('playlist / transitions')
    demo.add_argument('--mode', choices=['sequential', 'random'], help='Playlist mode.')
    demo.add_argument('--effect-duration', type=float, help='Seconds per effect in auto-play mode.')
    demo.add_argument(
        '--transition',
        choices=[
            'crossfade', 'smoothfade', 'scanwipe', 'scanwipe_x', 'scanwipe_y',
            'dissolve', 'zoomblend', 'radialwipe', 'lumawipe', 'stripewipe',
            'anglesweep', 'glitchsoft', 'prismsplit', 'radial', 'cut',
            'shuffle', 'random',
        ],
        help='Transition type or shuffled/randomized transitions.',
    )
    demo.add_argument('--transition-duration', type=float, help='Transition duration in seconds.')
    demo.add_argument('--start-effect', help='Display NAME or class name of starting effect.')
    demo.add_argument('--sequence',
                      help='Comma-separated playlist sequence of effect class names.')

    audio = parser.add_argument_group('audio / midi')
    audio.add_argument('--audio-device', help='Audio device name substring.')
    audio.add_argument('--reactivity', type=float, help='Audio reactivity multiplier.')
    audio.add_argument('--latency', choices=['low', 'medium', 'high'], help='Audio stream latency preference.')
    audio.add_argument('--midi-device', help='MIDI device name substring; empty disables MIDI.')

    recording = parser.add_argument_group('recording')
    record_toggle = recording.add_mutually_exclusive_group()
    record_toggle.add_argument('--record', action='store_true', help='Automatically start recording after startup.')
    record_toggle.add_argument('--no-record', action='store_true', help='Disable automatic recording on startup.')
    audio_toggle = recording.add_mutually_exclusive_group()
    audio_toggle.add_argument('--record-audio', action='store_true', help='Enable audio recording/muxing when recording video.')
    audio_toggle.add_argument('--no-record-audio', action='store_true', help='Disable audio recording/muxing.')
    recording.add_argument('--record-dir', help='Directory for saved recordings.')
    recording.add_argument('--record-fps', type=int, help='Recording output FPS.')
    recording.add_argument('--record-crf', type=int, help='Recording video quality CRF value.')
    recording.add_argument(
        '--record-codec',
        help="Recording video codec. 'auto' probes for a working hardware "
             "encoder (NVENC/VA-API/QSV), then software libx264, libopenh264 "
             "and mpeg4, whichever this ffmpeg can really encode; or name "
             "one explicitly, e.g. libx264, h264_vaapi, h264_nvenc.",
    )
    recording.add_argument('--ffmpeg-path', help='Path to the ffmpeg executable.')
    recording.add_argument('--record-audio-device', help='Pulse/PipeWire audio input device/source name for recording.')

    profile = parser.add_argument_group('boot profile')
    profile.add_argument(
        '--mixer', action='store_true',
        help='Boot straight into the DJ mixer console (mixer-only profile: '
             'no splash, no audio capture, no visual effects/drop-ins). '
             'Overrides [dj_mixer] mixer_only = false.',
    )

    training = parser.add_argument_group(
        'headless training sources',
        'Unattended run sources. Each of these records Auto VJ training '
        'data by default (decision log plus the live and sequence corpora); '
        'pass --no-training to suppress it.',
    )
    training.add_argument('--dj-mixer-source', action='store_true', help='Force-enable dj-mixer-01 and arm headless AutoPlay for this run. Records Auto VJ training data unless --no-training.')
    training.add_argument('--dj-mixer-autoplay-mode', choices=['autoload', 'cut', 'crossfade', 'smart'], help='AutoPlay mode to arm when --dj-mixer-source is set (default: cut).')
    training.add_argument(
        '--dj-mixer-set', metavar='NAME',
        help='Saved mixer set to play in headless autoplay (case-insensitive). '
             'Without it the browser stays on the whole library, which makes a '
             'training run unrepeatable.',
    )
    training.add_argument(
        '--dj-mixer-start-delay', type=float, metavar='SECONDS',
        help='Seconds to wait after boot before the first track starts '
             '(default 3.0), so audio, recording and both deck loads settle.',
    )
    training_toggle = training.add_mutually_exclusive_group()
    training_toggle.add_argument(
        '--training', action='store_true',
        help='Record Auto VJ training data: decision log plus the live and '
             'sequence corpora. Implied by any headless source flag above, so '
             'it is only needed to capture training data on an interactive run.',
    )
    training_toggle.add_argument(
        '--no-training', action='store_true',
        help='Do not record Auto VJ training data, even on a headless run '
             '(which otherwise enables it automatically).',
    )
    training.add_argument('--dj-mixer-music-dir', help='Override [dj_mixer] music_dir for this run.')
    training.add_argument('--dj-mixer-output-device', help='Override [dj_mixer] output_device for this run. Defaults to --audio-device if not given (the same sink used for capture).')
    training.add_argument('--media-source', action='store_true', help='Force-enable media-01 and auto-play for this run. Records Auto VJ training data unless --no-training.')
    training.add_argument('--media-dir', help='Override [media] media_dir for this run.')
    training.add_argument(
        '--media-favorites', action='store_true',
        help="Boot media-01 into the named playlist 'favorites' (not the "
             'separate hearted-tracks favorites set), unshuffled, playing '
             'once through with no repeat -- a deterministic, repeatable '
             'training run instead of the shuffled full library.',
    )

    logging_group = parser.add_argument_group('logging')
    logging_group.add_argument('--log-level', choices=['DEBUG', 'INFO', 'WARN', 'WARNING', 'ERROR', 'CRITICAL', 'NONE'], help='Console/file log level; NONE disables all logging.')

    return parser


def _build_overrides(args: argparse.Namespace) -> dict:
    overrides: dict = {}

    def put(section: str, key: str, value) -> None:
        if value is None:
            return
        overrides.setdefault(section, {})[key] = value

    put('window', 'width', args.width)
    put('window', 'height', args.height)
    put('window', 'title', args.title)
    put('window', 'display_index', args.display_index)
    put('window', 'display_mode', args.display_mode)
    if args.fullscreen:
        put('window', 'fullscreen', True)
    elif args.windowed:
        put('window', 'fullscreen', False)

    put('demo', 'mode', args.mode)
    put('demo', 'effect_duration', args.effect_duration)
    put('demo', 'transition', args.transition)
    put('demo', 'transition_duration', args.transition_duration)
    put('playlist', 'start_effect', args.start_effect)
    if args.sequence is not None:
        seq = [item.strip() for item in args.sequence.split(',') if item.strip()]
        put('playlist', 'sequence', seq)

    put('audio', 'device', args.audio_device)
    put('audio', 'reactivity', args.reactivity)
    put('audio', 'latency', args.latency)
    put('midi', 'device', args.midi_device)
    if args.record:
        put('recording', 'auto_record', True)
    elif args.no_record:
        put('recording', 'auto_record', False)
    if args.record_audio:
        put('recording', 'capture_audio', True)
    elif args.no_record_audio:
        put('recording', 'capture_audio', False)
    put('recording', 'directory', args.record_dir)
    put('recording', 'fps', args.record_fps)
    put('recording', 'crf', args.record_crf)
    put('recording', 'codec', args.record_codec)
    put('recording', 'ffmpeg_path', args.ffmpeg_path)
    put('recording', 'audio_input_device', args.record_audio_device)

    if args.dj_mixer_source:
        put('dj_mixer', 'enabled', True)
        put('dj_mixer', 'start_enabled', True)
        put('dj_mixer', 'autoplay_boot_mode', args.dj_mixer_autoplay_mode or 'cut')
        put('dj_mixer', 'output_device', args.dj_mixer_output_device or args.audio_device)
        put('dj_mixer', 'music_dir', args.dj_mixer_music_dir)
        # A headless source implies a headless run: the whole point of
        # --dj-mixer-source/--media-source is nobody is at the keyboard, so
        # the set ending must also end the process (see
        # docs/planning/headless-auto-exit-plan-2026-08-07.md) -- no extra
        # flag or config.toml edit required to opt in.
        put('auto_vj', 'auto_exit_after_finale', True)
    if args.media_source:
        put('media', 'enabled', True)
        put('media', 'auto_play', True)
        put('media', 'media_dir', args.media_dir)
        put('auto_vj', 'auto_exit_after_finale', True)
    if args.media_favorites:
        # 'favorites' is a named playlist in the playlists store, not the
        # separate hearted-tracks favorites set -- see
        # MediaController._maybe_boot_playlist(). shuffle/repeat overrides
        # here are per-run only, never written back to config.toml.
        put('media', 'boot_playlist', 'favorites')
        put('media', 'shuffle', False)
        put('media', 'repeat', 'off')

    put('dj_mixer', 'autoplay_boot_set', args.dj_mixer_set)
    put('dj_mixer', 'autoplay_boot_delay_s', args.dj_mixer_start_delay)

    # A headless source is a training run by definition -- that is what the
    # flag group is for -- so capture is on unless explicitly refused.  It
    # used to require a separate opt-in, and the failure was silent: the run
    # looked healthy and produced no training data at all, which is only
    # discoverable after the set is over and unrepeatable.
    headless_run = bool(args.dj_mixer_source or args.media_source)
    if (args.training or headless_run) and not args.no_training:
        # All three streams together: a decision log without the corpora
        # cannot be scored, and a corpus without decisions cannot be
        # explained.  Partial capture is what makes a run unusable later.
        put('auto_vj', 'log_decisions', True)
        put('auto_vj', 'live_training_enabled', True)
        put('auto_vj', 'sequence_training_enabled', True)

    if args.mixer:
        put('dj_mixer', 'mixer_only', True)

    put('render', 'fps_limit', args.fps_limit)
    put('logging', 'level', args.log_level)
    return overrides


class _EarlyRecords(logging.Handler):
    """Hold records logged before :func:`_setup_logging` has run.

    :func:`_apply_menu_logging` opens the runtime store, which may quarantine
    an unreadable file and log an ERROR about it.  With no handler installed
    yet that line reached only stderr, never the log file (audit 2026-11-25,
    P3-45); ``main()`` replays these records once file logging exists.
    """

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _apply_menu_logging(cfg: Config, args: argparse.Namespace) -> None:
    """Lay the config menu's Logging-tab choices over config.toml.

    Logging starts here, before App and its runtime store exist, so the
    remembered choices (App._RUNTIME_CONFIG_OVERRIDES, logging_*) are read
    directly.  A ``--log-level`` flag still wins for its run.
    """
    try:
        from unicornviz.runtime_state import RuntimeStateStore  # noqa: PLC0415
        store = RuntimeStateStore(str(cfg.get('runtime_state', 'path',
                                              default='runtime/global_state.json')))
    except Exception:
        return
    for key, caster in (('level', str), ('directory', str), ('faulthandler', bool),
                        ('stall_dump_s', float)):
        if key == 'level' and getattr(args, 'log_level', None):
            continue
        stored = store.get(f'logging_{key}', None)
        if stored is None or (caster is str and not str(stored).strip()):
            continue
        if caster is not str and isinstance(stored, str):
            continue
        try:
            cfg.set_override('logging', key, caster(stored.strip() if caster is str else stored))
        except (TypeError, ValueError):
            continue


def _user_log_dir() -> Path:
    """Per-user log directory for installs whose APP_ROOT is read-only.

    Linux/BSD: ``$XDG_STATE_HOME/unicorn-viz/logs`` (default
    ``~/.local/state``); Windows: ``%LOCALAPPDATA%\\UnicornViz\\logs``;
    macOS: ``~/Library/Logs/UnicornViz``.  The base folder is
    :func:`unicornviz.paths.user_state_dir`, shared with runtime state,
    recordings and screenshots.
    """
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Logs' / 'UnicornViz'
    return user_state_dir() / 'logs'


def _resolve_log_dir(cfg: Config) -> Path:
    """Return a writable log directory, creating it.

    ``[logging] directory`` (default ``logs`` under APP_ROOT) wins when it can
    be created and written.  An rpm/deb (``/opt/unicorn-viz``) or an
    all-users Windows install points APP_ROOT at a prefix a normal user
    cannot write, which used to abort startup with ``PermissionError``
    (tools audit 2026-11-25 A-P2-13); those fall back to ``_user_log_dir()``.
    """
    preferred = resolve_path(cfg.get('logging', 'directory', default='logs'))
    try:
        preferred.mkdir(parents=True, exist_ok=True)
        if os.access(preferred, os.W_OK):
            return preferred
    except OSError:
        pass
    fallback = _user_log_dir()
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _setup_logging(cfg: Config) -> None:
    level_name = str(cfg.get('logging', 'level', default='INFO')).upper()
    if level_name == 'WARNING':
        level_name = 'WARN'
    
    # Silence all logging if NONE is selected.
    if level_name == 'NONE':
        root = logging.getLogger()
        root.handlers.clear()
        root.setLevel(logging.CRITICAL + 1)
        return
    
    if level_name in ('ERROR', 'CRITICAL'):
        # Keep explicit high-severity modes meaningful.
        level = getattr(logging, level_name, logging.ERROR)
        band_filter: logging.Filter | None = None
    elif level_name in ('DEBUG', 'INFO', 'WARN'):
        level = logging.DEBUG
        band_filter = _LogBandFilter(level_name)
    else:
        level = logging.DEBUG
        band_filter = _LogBandFilter('INFO')
    log_dir = _resolve_log_dir(cfg)
    log_path = log_dir / f"unicornviz_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

    formatter = logging.Formatter('%(levelname)s [%(name)s] %(message)s')
    # The file gets wall-clock stamps; the console stays terse.  Reports come
    # in as "around 19:50 the volume dipped", and without a stamp there is no
    # way to line that up against the log at all.
    file_formatter = logging.Formatter(
        '%(asctime)s %(levelname)s [%(name)s] %(message)s',
        datefmt='%H:%M:%S')

    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(formatter)
    if band_filter is not None:
        console.addFilter(band_filter)

    file_handler = logging.FileHandler(log_path, encoding='utf-8')
    file_handler.setLevel(level)
    file_handler.setFormatter(file_formatter)
    if band_filter is not None:
        file_handler.addFilter(band_filter)

    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(level)
    root.addHandler(console)
    root.addHandler(file_handler)
    logging.getLogger(__name__).info('Logging to %s', log_path)


def _install_gl_debug_env(cfg: Config) -> None:
    """Enable verbose Mesa/EGL driver debug output when logging is DEBUG.

    Must run before the GL context is created (so, before anything imports
    ``sdl2``/``moderngl``) since Mesa reads these at driver-load time —
    mirrors the existing ``SDL_VIDEODRIVER`` pattern in ``app.py``. This
    output goes straight to the process's raw stderr, not through Python's
    ``logging`` module, so it will not appear in the log file; redirect
    stderr yourself if you need it captured (e.g. ``... 2>&1 | tee out.log``).
    """
    level_name = str(cfg.get('logging', 'level', default='INFO')).upper()
    if level_name != 'DEBUG':
        return
    os.environ.setdefault('MESA_DEBUG', '1')
    os.environ.setdefault('LIBGL_DEBUG', 'verbose')
    os.environ.setdefault('EGL_LOG_LEVEL', 'debug')
    logging.getLogger(__name__).info(
        'GL driver debug output enabled (MESA_DEBUG=1 LIBGL_DEBUG=verbose '
        'EGL_LOG_LEVEL=debug) — written to stderr, not the log file; '
        'redirect stderr if you need it captured.'
    )


def _install_faulthandler(cfg: Config) -> None:
    """Dump a Python-level traceback on native crashes (segfaults, etc.).

    A native crash kills the process before ``logging`` can run, so a hard
    Mesa/EGL/ALSA-level crash otherwise leaves no trace beyond the log file
    stopping mid-line. ``faulthandler`` writes from the low-level signal
    handler instead, which survives that. Mirrors the ``[logging] level``
    convention used elsewhere (e.g. the deleted-effects log): a real file
    under the logs directory when logging is enabled, stderr otherwise.
    """
    global _faulthandler_file
    level_name = str(cfg.get('logging', 'level', default='INFO')).upper()
    # [logging] faulthandler = false keeps the crash handler (it costs
    # nothing and prints to stderr) but never creates a file -- the release
    # switch for rigs that do not want a logs/ directory filling up.
    want_file = bool(cfg.get('logging', 'faulthandler', default=True))
    if level_name == 'NONE' or not want_file:
        faulthandler.enable()
        return
    log_dir = _resolve_log_dir(cfg)
    path = log_dir / f"faulthandler_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    _faulthandler_file = open(path, 'w', encoding='utf-8')  # noqa: SIM115 - kept open for process lifetime
    faulthandler.enable(file=_faulthandler_file)


def _install_stall_watchdog(cfg: Config, app: object) -> StallWatchdog | None:
    """Arm a main-loop stall dump on *app*; ``[logging] stall_dump_s = 0`` disables.

    A hang leaves the same zero-byte faulthandler file a clean run does, so a
    force-quit after a freeze was indistinguishable from a normal exit.  The
    watchdog writes an all-thread dump into that file if the render loop
    stops ticking for ``stall_dump_s`` seconds.  Falls back to stderr when
    no faulthandler file was opened (``level = "NONE"`` or file disabled).
    """
    try:
        timeout_s = float(cfg.get('logging', 'stall_dump_s', default=5.0) or 0.0)
    except (TypeError, ValueError):
        timeout_s = 5.0
    if timeout_s <= 0.0:
        return None
    wd = StallWatchdog(file=_faulthandler_file, timeout_s=timeout_s)
    app.stall_watchdog = wd  # type: ignore[attr-defined]
    return wd


def _cleanup_faulthandler(watchdog: StallWatchdog | None = None) -> None:
    """Retire the per-run faulthandler file; delete it if nothing was written.

    Every run opened a fresh ``faulthandler_<stamp>.log`` and left it behind
    empty, so a logs/ directory accumulated one zero-byte file per launch.
    A clean exit now removes the file it did not use.  A file with content
    -- a native-crash dump or a stall dump -- is kept.  The handler itself
    stays enabled on stderr so a crash during interpreter teardown (the
    PortAudio/JACK abort at exit was one) is still reported somewhere.
    """
    global _faulthandler_file
    if watchdog is not None:
        watchdog.stop()
    fh = _faulthandler_file
    if fh is None:
        return
    _faulthandler_file = None
    try:
        faulthandler.enable()          # re-point at stderr before closing
    except Exception:
        pass
    path = Path(fh.name)
    try:
        fh.close()
    except Exception:
        pass
    try:
        if path.is_file() and path.stat().st_size == 0:
            path.unlink()
    except OSError as exc:
        logging.getLogger(__name__).debug('faulthandler cleanup skipped: %s', exc)


def _install_exception_logging() -> None:
    """Log uncaught exceptions so crash tracebacks are persisted in log files."""

    def _log_uncaught_exception(exc_type, exc_value, exc_traceback) -> None:
        # Keep Ctrl+C behavior clean.
        if issubclass(exc_type, KeyboardInterrupt):
            return
        logging.getLogger(__name__).critical(
            'Uncaught exception',
            exc_info=(exc_type, exc_value, exc_traceback),
        )

    sys.excepthook = _log_uncaught_exception

    def _log_uncaught_thread_exception(hook_args: threading.ExceptHookArgs) -> None:
        # A worker-thread crash used to reach stderr only (audit 2026-11-25,
        # P3-45).  SystemExit is ignored, as the default hook does.
        if hook_args.exc_type is SystemExit:
            return
        thread = hook_args.thread
        logging.getLogger(__name__).critical(
            'Uncaught exception in thread %s',
            thread.name if thread is not None else '?',
            exc_info=(hook_args.exc_type, hook_args.exc_value, hook_args.exc_traceback),
        )

    threading.excepthook = _log_uncaught_thread_exception


_SELF_TEST_MODULES: tuple[tuple[str, str], ...] = (
    ('moderngl', 'OpenGL'),
    ('sdl2', 'SDL2 window/input'),
    ('numpy', 'numerics'),
    ('scipy', 'signal processing'),
    ('sounddevice', 'audio capture'),
    ('rtmidi', 'MIDI'),
    ('PIL', 'images'),
    ('psutil', 'system monitor'),
    ('soundfile', 'audio files'),
)
# Modules whose absence is reported as a warning, never a failure: only
# drop-ins use them and each guards the import and disables itself.  cv2
# (webcam-01, video-clips-01) has no wheel for free-threaded 3.14 and lags
# on Windows, so a clean free-threaded install lacks it (plan W1).
_SELF_TEST_OPTIONAL: tuple[tuple[str, str], ...] = (
    ('cv2', 'camera / OpenCV: the webcam and video-clips features stay off without it'),
)
_SELF_TEST_ASSETS: tuple[str, ...] = (
    'assets/fonts/font8x16.bin',
    'assets/fonts/ui-font.ttf',
    'assets/icons/unicorn-viz.png',
    'assets/ansi',
)


def _self_test() -> int:
    """Headless install check used by installers and CI smoke tests.

    Verifies what ``--help`` cannot: that ``APP_ROOT`` points at a tree that
    actually contains the runtime assets, and that the core native dependencies
    import inside this interpreter.  Opens no window and no audio device.
    Returns the process exit code (0 = everything passed).
    """
    import importlib

    from unicornviz import __version__, paths

    failures = 0
    root = paths.APP_ROOT
    source = 'UNICORNVIZ_APP_ROOT' if os.environ.get('UNICORNVIZ_APP_ROOT') else 'package location'
    print(f'unicorn-viz {__version__} self-test')
    print(f'  interpreter: {sys.executable}')
    print(f'  APP_ROOT:    {root}  (from {source})')
    for rel in _SELF_TEST_ASSETS:
        present = (root / rel).exists()
        failures += not present
        print(f'  [{"ok" if present else "MISSING"}] {rel}')
    for module, role in _SELF_TEST_MODULES:
        try:
            importlib.import_module(module)
        except Exception as exc:  # any import failure is a broken install
            failures += 1
            print(f'  [FAIL] import {module} ({role}): {exc}')
        else:
            print(f'  [ok]   import {module} ({role})')
    for module, role in _SELF_TEST_OPTIONAL:
        try:
            importlib.import_module(module)
        except Exception as exc:  # optional: warn, never fail
            print(f'  [!!]   optional import {module} unavailable ({role}): {exc}')
        else:
            print(f'  [ok]   import {module} (optional: {role.split(":")[0]})')
    # Shipped drop-ins: report each one's declared extra dependencies. A missing
    # dependency does not fail the self-test (the drop-in degrades to disabled),
    # but it is exactly what a beta tester needs to see.
    cfg_path = root / 'config.toml'
    if cfg_path.is_file():
        print(f'  [ok]   config.toml present ({cfg_path})')
    elif (root / 'config.toml.toml').is_file():
        print('  [!!]   config.toml.toml found (Notepad added .toml); it is renamed to config.toml on the next launch')
    else:
        print('  [..]   no config.toml yet; created from config.dist.toml on first launch')
    dropins_dir = root / 'drop-ins'
    if dropins_dir.is_dir():
        from importlib.metadata import PackageNotFoundError, distribution

        for dropin in sorted(p for p in dropins_dir.iterdir() if p.is_dir()):
            reqs = dropin / 'requirements.txt'
            missing: list[str] = []
            if reqs.is_file():
                for raw in reqs.read_text(encoding='utf-8').splitlines():
                    name = raw.split('#', 1)[0].strip()
                    if not name:
                        continue
                    for sep in ('==', '>=', '<=', '~=', '!=', '<', '>', '[', ';'):
                        name = name.split(sep, 1)[0]
                    try:
                        distribution(name.strip())
                    except PackageNotFoundError:
                        missing.append(name.strip())
            status = 'ok' if not missing else f'deps missing: {", ".join(missing)}'
            print(f'  [{"ok" if not missing else "!!"}]   drop-in {dropin.name} ({status})')
    print('self-test: OK' if failures == 0 else f'self-test: FAILED ({failures} problem(s))')
    return 0 if failures == 0 else 1


def _seed_config(path: Path) -> None:
    """Create ``config.toml`` from the shipped template on a fresh install.

    The portable bundles ship ``config.dist.toml`` next to the app but nothing
    turned it into ``config.toml`` (the Linux installer does that; a zip
    cannot). A missing file is silently all-defaults, which is how a tester
    ended up with no config at all. Also catches the classic Windows slip of
    a file saved as ``config.toml.toml`` (Notepad appending the extension):
    that one is renamed into place when no real config exists, else warned
    about, because it would otherwise be ignored without a trace.
    """
    log = logging.getLogger(__name__)
    if path.name != 'config.toml':
        return                                  # explicit --config: leave alone
    doubled = path.with_name('config.toml.toml')
    if path.exists():
        if doubled.exists():
            log.warning('Both %s and %s exist; only %s is read', path.name,
                        doubled.name, path.name)
        return
    try:
        if doubled.exists():
            doubled.rename(path)
            log.warning('Renamed %s to %s (it was being ignored)', doubled.name, path.name)
            return
        dist = path.with_name('config.dist.toml')
        if dist.is_file():
            shutil.copyfile(dist, path)
            log.info('Created %s from %s (edit it freely)', path.name, dist.name)
    except OSError as exc:
        log.warning('Could not create %s: %s', path, exc)


def main() -> None:
    """Create and run the main application."""
    parser = _build_parser()
    args = parser.parse_args()
    if args.self_test:
        raise SystemExit(_self_test())
    _seed_config(Path(args.config))
    try:
        # A malformed file raises ConfigFileError: one line naming the file,
        # line and column, then exit 2 -- never a traceback, never defaults.
        cfg = Config(args.config, overrides=_build_overrides(args))
        register_dropin_config_validators()
        cfg.validate()
    except ConfigValidationError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc
    early = _EarlyRecords()
    logging.getLogger().addHandler(early)
    try:
        _apply_menu_logging(cfg, args)
    finally:
        logging.getLogger().removeHandler(early)
    _setup_logging(cfg)
    for record in early.records:
        logging.getLogger(record.name).handle(record)
    _install_gl_debug_env(cfg)
    _install_faulthandler(cfg)
    _install_exception_logging()
    watch_gil_warnings(_GIL_FORCED_BY)
    from unicornviz.app import App
    app = App(cfg)
    _log_interpreter_status()           # after the startup imports, incl. moderngl
    watchdog = _install_stall_watchdog(cfg, app)
    try:
        try:
            app.run()
        finally:
            # Teardown must run even when run() raises: audio/MIDI/recorder
            # threads and SDL are otherwise left dangling on a crash.
            app.ensure_shutdown()
            _cleanup_faulthandler(watchdog)
    except RuntimeError as exc:
        if 'audio startup failed' in str(exc).lower() or 'audio capture' in str(exc).lower():
            print(
                '\n'
                '  unicorn-viz could not start: audio capture failed.\n'
                '\n'
                '  Possible fixes:\n'
                '    - Check that PipeWire / PulseAudio is running:  systemctl --user status pipewire\n'
                '    - Restart the audio session:                     systemctl --user restart pipewire wireplumber\n'
                '    - Set a specific device in config.toml:          [audio] device = "Built-in Audio Analog Stereo"\n'
                '    - Allow degraded (no-audio) startup:             [audio] require_startup = false\n'
                f'\n  Detail: {exc}\n',
                file=__import__("sys").stderr,
            )
            raise SystemExit(1) from exc
        raise


def main_mixer() -> None:
    """`unicorn-mix` entrypoint: boot the mixer-only profile.

    A branded identity for the same binary — equivalent to
    `unicorn-viz --mixer`; every other CLI flag still applies.
    """
    if '--mixer' not in sys.argv[1:]:
        sys.argv.insert(1, '--mixer')
    main()


if __name__ == "__main__":
    main()
