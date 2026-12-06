"""
AudioManager — owns AudioCapture + Analyzer, exposes get_audio_data().
Also manages MIDI (stub for now, full impl in Phase 6).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import TYPE_CHECKING

import numpy as np

from unicornviz.effects.base import AudioData, copy_audio_data
from unicornviz.audio.capture import AudioCapture
from unicornviz.audio.analyzer import Analyzer, OnsetEvent  # noqa: F401 (OnsetEvent re-exported)
from unicornviz.audio.profiles import AudioProfile, get_profile, list_profiles
from unicornviz.config import Config
from unicornviz.fault_guard import FailureThrottle, error_key

if TYPE_CHECKING:
    from unicornviz.runtime_state import RuntimeStateStore

log = logging.getLogger(__name__)

#: Onset events kept for a consumer that has fallen behind (~10 s of dense
#: onsets); older ones are dropped rather than queued without bound.
_ONSET_LOG_LEN = 512


#: Consecutive analysis failures after which the analyzer's tables are rebuilt once.
ANALYSIS_RESET_AFTER = 20
#: Pause after a failed iteration, so a persistent fault cannot spin the thread.
_ANALYSIS_ERROR_BACKOFF_S = 0.05


class AudioManager:
    def __init__(
        self,
        cfg: Config,
        state_store: RuntimeStateStore | None = None,
    ) -> None:
        device_hint = cfg.get("audio", "device", default="")
        fft_bands = cfg.get("audio", "fft_bands", default=512)
        # Before any AudioData() gets constructed below (or by App, if it
        # hasn't already done the same from this same config value) -- see
        # AudioData.configure_fft_bins's docstring.
        AudioData.configure_fft_bins(fft_bands)
        # 10.0, matching the documented default in docs/configuration.md --
        # the code had drifted to 2.0, so the ring held a fifth of what the
        # reference promised. It is a rolling PCM ring, so the only cost is
        # memory (~1.9 MB at 48kHz mono) and the only effect of it being
        # short is that consumers asking for a longer look-back silently get
        # less than they asked for.
        buffer_seconds = cfg.get("audio", "buffer_seconds", default=10.0)
        latency = cfg.get("audio", "latency", default="low")
        prefer_default_input = bool(
            cfg.get('audio', 'prefer_default_input', default=False)
        )
        fallback_rms_threshold = float(
            cfg.get('audio', 'fallback_rms_threshold', default=0.0015)
        )
        fallback_silence_seconds = float(
            cfg.get('audio', 'fallback_silence_seconds', default=6.0)
        )
        fallback_cooldown_seconds = float(
            cfg.get('audio', 'fallback_cooldown_seconds', default=8.0)
        )
        auto_fallback_enabled = bool(
            cfg.get('audio', 'auto_fallback_enabled', default=True)
        )
        # Silence gate thresholds (RMS).  Anything below ``silence_rms_floor``
        # is treated as no input; ``silence_rms_span`` is the RMS range above
        # the floor over which the spectrum scales 0 → 1.  Defaults are tuned
        # for PipeWire so monitor noise / ambient hum stays gated out.
        silence_floor = float(cfg.get("audio", "silence_rms_floor", default=0.0060))
        silence_span = float(cfg.get("audio", "silence_rms_span", default=0.045))
        # "reactivity" controls how strongly visuals respond to audio features.
        # Keep legacy "gain" as fallback for backward compatibility.
        self._reactivity = float(
            cfg.get("audio", "reactivity", default=cfg.get("audio", "gain", default=1.0))
        )
        self._reactivity = max(0.1, min(5.0, self._reactivity))
        self._reactivity_default = self._reactivity
        
        # Audio profile selection. Defaults to "house" (2026-08-06, reverted
        # from a brief "generic" default -- see config.py's DEFAULT_CONFIG
        # comment for why "generic" didn't hold up: it's enabled=False in
        # PROFILES on purpose, a loose/uninformative catch-all never meant
        # to be a real starting analyzer profile, and its weak targets were
        # a noticeably worse start for training sessions specifically).
        self._profile_key = str(cfg.get("audio", "profile", default="house"))
        self._profile = get_profile(self._profile_key)
        
        self._capture = AudioCapture(
            device_hint=device_hint,
            buffer_seconds=buffer_seconds,
            latency=latency,
            prefer_default_input=prefer_default_input,
            fallback_rms_threshold=fallback_rms_threshold,
            fallback_silence_seconds=fallback_silence_seconds,
            fallback_cooldown_seconds=fallback_cooldown_seconds,
            auto_fallback_enabled=auto_fallback_enabled,
            block_size=max(64, min(8192, int(cfg.get('audio', 'blocksize', default=1024)))),
            state_store=state_store,
        )
        self._analyzer = Analyzer(
            fft_bands=fft_bands,
            profile=self._profile,
            silence_rms_floor=silence_floor,
            silence_rms_span=silence_span,
        )
        self._last_data = AudioData()
        self._last_data_raw = AudioData()
        # P1 — dedicated analysis thread (uv-audio-analyzer).
        #
        # The analyzer owns its own daemon thread so numpy FFT computation
        # never runs on the main render thread and can never hold the GIL
        # at the same time as the audio capture deadline.
        #
        # Double-buffer design:
        #   _back_buf  — analysis thread writes here
        #   _front_buf — latest published snapshot; main thread copies from here
        # The thread swaps them atomically under _analysis_lock after each block.
        # Main thread holds the lock only for the duration of the copy (~2 KB).
        self._front_buf: AudioData = AudioData()
        self._back_buf: AudioData = AudioData()
        self._analysis_lock: threading.Lock = threading.Lock()
        self._analysis_stop: threading.Event = threading.Event()
        self._analysis_thread: threading.Thread | None = None
        #: Exceptions contained by the analysis loop (P1-5); a rising count with
        #: frozen audio data is how a wedged analyzer shows up.
        self.analysis_error_count = 0
        self._analysis_throttle = FailureThrottle(30.0)
        # The timed startup worker, kept only while a capture open is still
        # in flight after start() gave up waiting on it.  stop() must not
        # tear PortAudio down underneath it (see stop()).
        self._start_worker: threading.Thread | None = None
        # Onset events as an append-only log of (seq, event): the analysis
        # thread appends, drain_onsets() returns what its cursor has not seen
        # yet.  A log rather than a drained list so the same state can be
        # streamed to a consumer in another process (see audio/process.py).
        self._onset_log: deque[tuple[int, OnsetEvent]] = deque(maxlen=_ONSET_LOG_LEN)
        self._onset_total: int = 0
        self._onset_cursor: int = 0
        # Staging buffer for audio_snapshot() (preallocated, reused).
        self._snap_buf: AudioData = AudioData()
        # Audio timestamp of the last published block.  Written under
        # _analysis_lock by the analysis thread; read by get_audio_time() on the
        # main thread.  Keeping it here avoids reading analyzer internal state
        # across thread boundaries without a lock.
        self._published_audio_time: float = 0.0
        # Whether start() has completed. A never-started manager (mixer-only
        # boot profile) still answers get_audio_data() with its pre-allocated
        # silent buffers, but must not run the capture fallback prober.
        self._started: bool = False

        # ------------------------------------------------------------------
        # Zero-frame probe (2026-08-09).
        #
        # A live session showed the spectrum-analyzer effect drawing flat bars
        # while the beat tracker still reported a plausible BPM, and the Auto
        # VJ decision log confirmed it: 1,266 of 2,637 audio-carrying rows had
        # bass/mid/treble/energy all exactly zero, interleaved with healthy
        # rows rather than arriving in one contiguous dropout.
        #
        # Two hypotheses produce that signature and need opposite fixes:
        #
        #   (a) GATE      — the input really did fall below the analyzer's
        #                   silence floor, so process() zeroed the spectrum on
        #                   purpose.  A tuning problem.
        #   (b) ANOMALY   — a loud block was analyzed and a fresh snapshot was
        #                   published, yet the buffer handed to consumers is
        #                   still zero.  A publish/copy defect.
        #
        # The discriminator is the *input RMS of the block that produced the
        # zero snapshot*, which only the analysis thread knows.  So the publish
        # side records it alongside a monotonically increasing publish counter,
        # and the reader side classifies each zero frame against it.
        #
        # Cost when audio is healthy: three float comparisons per frame.
        self._publish_seq: int = 0
        self._publish_block_seq: int = -1
        self._publish_rms: float = 0.0
        self._zero_probe_last_publish: int = -1
        self._zero_frames: int = 0
        self._zero_gated: int = 0
        self._zero_anomalous: int = 0
        self._zero_repeat: int = 0
        self._zero_rms_peak: float = 0.0
        self._zero_gate_rms_peak: float = 0.0
        self._frames_read: int = 0
        self._zero_probe_next_report_t: float = 0.0
        self._zero_probe_first_anomaly_logged: bool = False
        self._zero_probe_reported_anomalies: int = 0

    @staticmethod
    def _copy_audio_into(source: AudioData, target: AudioData) -> None:
        """Copy all fields from source into target in-place (no allocation).

        2026-08-09: delegates to the shared copy_audio_data() -- this method
        used to hand-write its own field list, which is exactly how
        vocal_hnr/vocal_fmr went silently missing here for a while (see
        docs/adr/vj-system.md, auto-vj-01, "Vocal-Presence Core Bug") and
        then a second, independent copy list (App._fill_audio_scratch) was
        found with the identical gap the same day. One shared list now.
        """
        copy_audio_data(source, target)

    def start(self, timeout_s: float | None = None) -> None:
        """Start audio capture and require an active capture source.

        If ``timeout_s`` is provided and positive, capture startup runs in a
        short-lived daemon thread so startup can fail fast instead of hanging
        indefinitely in native audio backends.
        """

        log.debug('AudioManager: starting capture')

        # A previous timed attempt may still be inside Pa_OpenStream (the
        # 2026-09-14 abort: OBS held PipeWire's JACK shim busy, the open
        # outlived the 4 s budget, and the retry opened a second stream on
        # top of it).  PortAudio's open path is not reentrant, so wait for
        # that worker rather than racing it; if it is still stuck, this
        # attempt fails the same way the first did.
        stale = self._start_worker
        if stale is not None and stale.is_alive():
            stale.join(timeout=float(timeout_s) if timeout_s else 1.0)
            if stale.is_alive():
                raise TimeoutError(
                    'Audio capture startup still in flight from a previous attempt'
                )
        self._start_worker = None

        if timeout_s is None or timeout_s <= 0:
            self._capture.start()
        elif self._capture.active:
            # The stale worker finished late and the capture is live -- do
            # not open it a second time.
            log.info('AudioManager: capture became active after a timed-out attempt')
        else:
            start_exc: Exception | None = None

            def _start_capture() -> None:
                nonlocal start_exc
                try:
                    self._capture.start()
                except Exception as exc:  # pragma: no cover - defensive only
                    start_exc = exc

            worker = threading.Thread(
                target=_start_capture,
                name='uv-audio-start',
                daemon=True,
            )
            worker.start()
            worker.join(timeout=float(timeout_s))
            if worker.is_alive():
                self._start_worker = worker
                raise TimeoutError(
                    f'Audio capture startup timed out after {float(timeout_s):.2f}s'
                )
            if start_exc is not None:
                raise RuntimeError(f'Audio capture startup failed: {start_exc}') from start_exc

        if not self._capture.active:
            raise RuntimeError('Audio capture did not become active')

        log.info(
            'AudioManager: capture active (source=%s)',
            self._capture.current_source_label(),
        )

        # Start the dedicated analysis thread now that capture is live.
        self._analysis_stop.clear()
        self._analysis_thread = threading.Thread(
            target=self._analysis_worker,
            name='uv-audio-analyzer',
            daemon=True,
        )
        self._analysis_thread.start()
        self._started = True
        log.info('AudioManager: analysis thread started')

    def stop(self) -> None:
        # Final zero-frame verdict, so a session always ends with the counts on
        # record even if it ran for less than one reporting interval.
        self.log_zero_frame_summary()
        # Signal the analysis thread and unblock its wait immediately.
        self._analysis_stop.set()
        self._capture.signal_new_block()
        if self._analysis_thread is not None:
            self._analysis_thread.join(timeout=2.0)
            if self._analysis_thread.is_alive():
                log.warning('AudioManager: analysis thread did not exit within 2.0s')
            self._analysis_thread = None
        self._capture.stop()
        # Pa_Terminate() must be called after all streams are closed and before
        # Python's GC runs.  Without it the PortAudio ALSA host-API thread can
        # still be inside PaAlsaStream_WaitForFrames() when cffi callback objects
        # are collected, causing SIGSEGV.  The import is guarded so the no-audio
        # path is unaffected.
        #
        # The call is ``_terminate``: sounddevice has no public ``terminate``.
        # This used to call ``terminate()``, which raised AttributeError into
        # the except below every single time, so the deliberate teardown
        # never ran at all.  Python's own atexit then invoked it during
        # interpreter shutdown instead.
        #
        # Terminating with a stream still open is worse than not terminating:
        # PortAudio's JACK host API asserts and aborts the process
        # (``pa_jack.c:869: Terminate: Assertion 'err == 0' failed``).  That
        # is exactly what happened after a close timed out, so when the
        # capture reports an unclean close this skips Pa_Terminate *and*
        # unregisters sounddevice's atexit hook, leaving the OS to reclaim
        # the device rather than aborting on the way out.
        #
        # The same abort fires when the *open* is still in flight: a timed
        # start() that gave up on its worker left that worker inside
        # Pa_OpenStream, and the startup retry path calls stop() right
        # after.  Terminating then is the 2026-09-14 crash.  So a live start
        # worker gets a short grace period and, if it is still stuck,
        # counts as unclean.
        start_in_flight = False
        worker = self._start_worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=2.0)
            start_in_flight = worker.is_alive()
        try:
            import atexit  # noqa: PLC0415

            import sounddevice as _sd  # noqa: PLC0415
            if start_in_flight:
                atexit.unregister(_sd._terminate)  # noqa: SLF001
                log.warning(
                    'AudioManager: capture open still in flight; skipping '
                    'PortAudio teardown to avoid a host-API abort'
                )
            elif self._capture.closed_cleanly:
                _sd._terminate()  # noqa: SLF001
                log.debug('AudioManager: PortAudio terminated cleanly')
            else:
                atexit.unregister(_sd._terminate)  # noqa: SLF001
                log.warning(
                    'AudioManager: audio stream did not close cleanly; skipping '
                    'PortAudio teardown to avoid a host-API abort on exit'
                )
        except Exception as exc:
            log.debug('AudioManager: PortAudio teardown skipped: %s', exc)

    def _analysis_worker(self) -> None:
        """Daemon thread: process audio blocks as they arrive from AudioCapture.

        Calls ``Analyzer.process()`` (which releases the GIL during numpy FFT)
        into the back buffer, then swaps front↔back under the analysis lock so
        the main thread always reads a consistent, fully-written snapshot.
        Onset events are collected under the same lock and drained by the main
        thread via ``drain_onsets()``.
        """
        last_seq: int = -1
        streak = 0
        reset_done = False
        log.debug('AudioManager: analysis thread running')
        while not self._analysis_stop.is_set():
            try:
                last_seq = self._analysis_iteration(last_seq)
                streak = 0
                reset_done = False
            except Exception as exc:                  # noqa: BLE001 - this thread must not die
                # P1-5: any exception used to end this thread, freezing every
                # audio-reactive value for the rest of the session with no sign.
                self.analysis_error_count += 1
                streak += 1
                log_now, suppressed = self._analysis_throttle.should_log(error_key(exc))
                if log_now:
                    log.error('AudioManager: analysis error (continuing): %s%s', exc,
                              f' ({suppressed} more suppressed)' if suppressed else '',
                              exc_info=exc if not suppressed else None)
                if streak >= ANALYSIS_RESET_AFTER and not reset_done:
                    reset_done = True                 # once per streak
                    try:
                        self._analyzer.set_profile(self._profile)
                        log.warning('AudioManager: analyzer reset after %d consecutive errors', streak)
                    except Exception as exc2:         # noqa: BLE001
                        log.error('AudioManager: analyzer reset failed: %s', exc2)
                self._analysis_stop.wait(_ANALYSIS_ERROR_BACKOFF_S)
        log.debug('AudioManager: analysis thread exited')

    def _analysis_iteration(self, last_seq: int) -> int:
        """One pass of the analysis loop; returns the new last-seen block sequence."""
        # The silence fallback prober ticks here, on this thread, not on
        # the render thread: a device switch that stalls (2026-09-22) now
        # stalls analysis for a moment instead of freezing the frame.
        # Cheap when idle -- the probe itself runs on a worker thread.
        self._capture.maybe_fallback()
        # Wait for a new block; releases the GIL for up to timeout_s.
        if not self._capture.wait_for_new_block(timeout_s=0.5):
            return last_seq  # timeout -- check stop flag and loop
        if self._analysis_stop.is_set():
            return last_seq
        block, side_block, new_seq = self._capture.get_block_pair_if_new(last_seq)
        if block is None:
            return last_seq
        last_seq = new_seq
        # 2026-08-14: sync the analyzer to the real capture rate every
        # frame -- a cheap early-return no-op when unchanged, but keeps
        # a mid-session device/fallback switch to a differently-rated
        # device from silently going stale. See Analyzer.set_sample_rate.
        self._analyzer.set_sample_rate(self._capture.sample_rate)
        # Heavy work: numpy FFT releases the GIL -> render thread runs freely.
        self._analyzer.process(block, out=self._back_buf, side=side_block)
        onsets = self._analyzer.drain_onsets()
        audio_t = self._analyzer.last_audio_time
        # Input level of the block that produced this snapshot.  Read here,
        # on the thread that owns the analyzer, so the reader-side probe
        # never touches analyzer internals across a thread boundary.
        block_rms = self._analyzer.last_raw_rms
        # Atomic publish: swap buffers, accumulate onsets, update timestamp.
        with self._analysis_lock:
            self._front_buf, self._back_buf = self._back_buf, self._front_buf
            self._published_audio_time = audio_t
            self._publish_seq += 1
            self._publish_block_seq = new_seq
            self._publish_rms = block_rms
            for event in onsets:
                self._onset_total += 1
                self._onset_log.append((self._onset_total, event))
        return last_seq

    def get_reactivity(self) -> float:
        """Return current global audio reactivity multiplier."""
        return float(self._reactivity)

    def get_profile_name(self) -> str:
        """Return the active audio profile display name."""
        return str(self._profile.name)

    def get_profile_key(self) -> str:
        """Return the active audio profile key."""
        return str(self._profile_key)

    def set_reactivity(self, value: float) -> float:
        """Set current global reactivity, clamped to a safe range."""
        self._reactivity = max(0.1, min(5.0, float(value)))
        return float(self._reactivity)

    def reset_reactivity(self) -> float:
        """Reset current reactivity to the config-defined default."""
        self._reactivity = float(self._reactivity_default)
        return float(self._reactivity)

    def get_source_label(self) -> str:
        """Return a user-facing label for the active audio input source."""
        return self._capture.current_source_label()

    @property
    def sample_rate(self) -> int:
        """Return the active capture stream's actual sample rate (Hz).

        Detected at runtime from the device/PipeWire (48000 fallback) --
        see AudioCapture._sample_rate. Consumers computing a frequency axis
        from FFT bin indices (e.g. spectral centroid) must derive Nyquist
        from this rather than assuming a fixed sample rate, since real
        devices/streams vary.
        """
        return self._capture.sample_rate

    def set_claimed_device_names(self, names: set[str]) -> None:
        """Forward exclusively-held audio devices to the capture layer."""
        self._capture.set_claimed_device_names(names)

    def source_is_output_flags(self) -> list[bool]:
        """Per-source: True for an output being monitored, False for an input."""
        return self._capture.source_is_output_flags()

    def list_sources(self) -> list[str]:
        """Return candidate capture sources for selector UI."""
        return self._capture.source_labels()

    def get_source_index(self) -> int:
        """Return currently selected source index in candidate list."""
        return self._capture.current_source_index()

    def select_source(self, index: int) -> str:
        """Select capture source by candidate index and return active label."""
        return self._capture.select_source(index)

    def cycle_source(self, delta: int) -> str:
        """Cycle to another capture source and return active source label."""
        return self._capture.cycle_source(delta)

    def source_viable_flags(self) -> list[bool]:
        """Return viable-tag flags for each listed audio source."""
        return self._capture.source_viable_flags()

    def toggle_source_viable(self, index: int) -> tuple[bool, str]:
        """Toggle viability tag for a source index; returns (enabled, message)."""
        return self._capture.toggle_source_viable(index)

    def get_raw_input_rms(self) -> float:
        """Return the last raw input RMS measured by the analyzer.

        Useful for HUD diagnostics: distinguishes true silence (value ~ 0)
        from a quiet-but-live source (small but non-zero value).
        """
        return self._analyzer.last_raw_rms

    def get_xrun_count(self) -> int:
        """Return the cumulative capture input-overflow count since stream open.

        A value of 0 means no xruns since the stream was last opened.  Each
        non-zero increment indicates one missed audio period (potential static).
        Surfaces in the TAB HUD for operator diagnostics.
        """
        return int(self._capture.xrun_count)
    
    def get_profile(self) -> AudioProfile:
        """Return the current audio profile."""
        return self._profile

    def get_profile_bpm_range(self) -> tuple[int, int]:
        """Return the preferred BPM range for the active analyzer profile."""
        return self._profile.preferred_bpm_range()

    def get_profile_hud_label(self) -> str:
        """Return a compact user-facing profile label for HUD display."""
        return f'{self._profile.name} ({self._profile.hud_bpm_range_label()})'

    def get_audio_time(self) -> float:
        """Return the audio timestamp of the latest processed block.

        Reads from the lock-protected published value so there is no data race
        with the analysis thread writing ``last_audio_time`` concurrently.
        """
        with self._analysis_lock:
            return float(self._published_audio_time)
    
    def set_profile(self, name: str) -> AudioProfile:
        """Switch to a named audio profile and update analyzer."""
        profile = get_profile(name)
        self._profile_key = name
        self._profile = profile
        # Acquire lock so the analysis thread doesn't process a block mid-switch.
        with self._analysis_lock:
            self._analyzer.set_profile(profile)
        lo, hi = profile.preferred_bpm_range()
        log.info(
            'Audio profile changed to: %s [%d-%d BPM, prior mu=%.0f sigma=%.2f]',
            profile.name,
            lo,
            hi,
            float(profile.bpm_prior_mu),
            float(profile.bpm_prior_sigma),
        )
        return profile
    
    def list_profiles(self) -> list[str]:
        """Return list of available profile names."""
        return list_profiles()

    def get_audio_data(self) -> AudioData:
        """Called every frame from the main loop.

        Copies the latest published analysis snapshot into ``_last_data`` and
        ``_last_data_raw``, then applies the global reactivity multiplier to
        ``_last_data``.  The copy is guarded by ``_analysis_lock`` so we always
        read a fully-written buffer; the lock is released before any arithmetic.
        No FFT or numpy work happens on the main thread.
        """
        snap, publish_seq, publish_block_seq, publish_rms = self.audio_snapshot()
        self._copy_audio_into(snap, self._last_data_raw)
        self._copy_audio_into(snap, self._last_data)
        self._observe_zero_frame(publish_seq, publish_block_seq, publish_rms)
        # Apply reactivity outside the lock — no shared state involved.
        if self._reactivity != 1.0:
            r = self._reactivity
            self._last_data.bass   = min(1.0, self._last_data.bass   * r)
            self._last_data.mid    = min(1.0, self._last_data.mid    * r)
            self._last_data.treble = min(1.0, self._last_data.treble * r)
            np.multiply(self._last_data.fft, r, out=self._last_data.fft)
            np.clip(self._last_data.fft, 0.0, 1.0, out=self._last_data.fft)
        return self._last_data

    def audio_snapshot(self) -> tuple[AudioData, int, int, float]:
        """The latest published analysis frame and its publish bookkeeping:
        ``(data, publish_seq, block_seq, block_rms)``.

        Copied under the analysis lock (~2 KB) into a reused staging buffer,
        so the counters and the buffer they describe are always the same
        generation.  When the analysis runs in the audio process this is what
        that process publishes every tick (see audio/process.py).
        """
        with self._analysis_lock:
            self._copy_audio_into(self._front_buf, self._snap_buf)
            return (self._snap_buf, self._publish_seq, self._publish_block_seq,
                    self._publish_rms)

    def _observe_zero_frame(
        self,
        publish_seq: int,
        publish_block_seq: int,
        publish_rms: float,
    ) -> None:
        """Classify an all-zero published snapshot and log a rate-limited summary.

        Called once per ``get_audio_data()`` with the publish bookkeeping read
        under the same lock as the snapshot copy, so the counter and the buffer
        it describes are guaranteed to be the same generation.

        A zero frame is sorted into one of three buckets:

        ``repeat``    the reader outran the analysis thread and re-read a
                      snapshot it already saw.  Expected at 60 fps against
                      ~47 blocks/s and not a fault on its own.
        ``gate``      the block's input RMS was at or below the analyzer's
                      silence floor, so the spectrum was zeroed deliberately.
        ``anomaly``   a fresh snapshot, produced from a block whose RMS was
                      above the floor, is nonetheless all zero.  This is the
                      publish/copy defect and the only bucket that indicates
                      a bug in this module.

        See the probe rationale in ``__init__``.
        """
        self._frames_read += 1
        raw = self._last_data_raw
        if raw.bass != 0.0 or raw.mid != 0.0 or raw.treble != 0.0:
            return

        self._zero_frames += 1
        fresh = publish_seq != self._zero_probe_last_publish
        self._zero_probe_last_publish = publish_seq
        floor = self._analyzer.silence_rms_floor

        if not fresh:
            self._zero_repeat += 1
        elif publish_rms <= floor:
            self._zero_gated += 1
            # How close the gated blocks got to the floor separates two very
            # different situations that otherwise log identically: a peak near
            # zero means there was no signal at all, while a peak just under
            # the floor means real audio is being clipped and the floor is the
            # thing that needs changing.
            self._zero_gate_rms_peak = max(self._zero_gate_rms_peak, publish_rms)
        else:
            self._zero_anomalous += 1
            self._zero_rms_peak = max(self._zero_rms_peak, publish_rms)
            # The first anomaly is the whole point of the probe — log it
            # immediately and in full rather than waiting for the next
            # periodic summary, which may be up to 30s away.
            if not self._zero_probe_first_anomaly_logged:
                self._zero_probe_first_anomaly_logged = True
                log.warning(
                    'Audio zero-frame ANOMALY: fresh snapshot (publish=%d '
                    'block=%d) is all-zero but its input rms=%.5f is above the '
                    'silence floor %.5f — the gate did not do this',
                    publish_seq,
                    publish_block_seq,
                    publish_rms,
                    floor,
                )

        now = time.monotonic()
        if self._zero_probe_next_report_t == 0.0:
            self._zero_probe_next_report_t = now + 30.0
            return
        if now < self._zero_probe_next_report_t:
            return
        self._zero_probe_next_report_t = now + 30.0
        # A pause, a track change, or a quiet intro all park the counters at a
        # constant value.  Re-reporting an unchanged tally every 30s for eight
        # hours is noise, so the periodic line only fires when a *new* anomaly
        # has appeared since the last one.  The tally still lands once at
        # stop(), and the first anomaly already logged immediately above.
        if self._zero_anomalous == self._zero_probe_reported_anomalies:
            return
        self._zero_probe_reported_anomalies = self._zero_anomalous
        self.log_zero_frame_summary()

    def log_zero_frame_summary(self) -> None:
        """Log cumulative zero-frame counts, with a verdict when one is clear."""
        if self._zero_frames == 0:
            return
        share = 100.0 * self._zero_frames / max(1, self._frames_read)
        if self._zero_anomalous > 0:
            verdict = (
                f'PUBLISH DEFECT — {self._zero_anomalous} fresh zero snapshots '
                f'from blocks up to rms {self._zero_rms_peak:.5f}'
            )
        elif self._zero_gated > 0:
            floor = self._analyzer.silence_rms_floor
            nearness = self._zero_gate_rms_peak / floor if floor > 0.0 else 0.0
            reading = (
                'loudest gated block reached %.0f%% of the floor — real audio '
                'may be getting clipped' % (100.0 * nearness)
                if nearness >= 0.5
                else 'loudest gated block was only %.0f%% of the floor — no '
                     'signal, not a threshold problem' % (100.0 * nearness)
            )
            verdict = (
                f'SILENCE GATE — {self._zero_gated} zero snapshots, all from '
                f'blocks at or below the floor {floor:.5f}; '
                f'peak gated rms {self._zero_gate_rms_peak:.5f}, {reading}'
            )
        else:
            verdict = 'reader outran the analysis thread only; no fresh zeros'
        # Only an anomaly is a fault. Gated silence is the correct, expected
        # behaviour whenever nothing is playing -- a deliberately paused rig
        # sits at ~100% gated frames, and shouting WARNING about that buries
        # the one line that matters.
        emit = log.warning if self._zero_anomalous > 0 else log.debug
        emit(
            'Audio zero-frame probe: %d/%d frames zero (%.1f%%) '
            '[gate=%d anomaly=%d repeat=%d] — %s',
            self._zero_frames,
            self._frames_read,
            share,
            self._zero_gated,
            self._zero_anomalous,
            self._zero_repeat,
            verdict,
        )

    def get_audio_data_raw(self) -> AudioData:
        """Return latest unscaled analyzer snapshot for detection/telemetry."""
        return self._last_data_raw

    def get_recent_pcm_window(self, duration_s: float = 10.0) -> tuple[np.ndarray, int] | None:
        """Return a recent mono PCM window and its sample rate for stream analysis."""

        if not self._capture.active:
            return None
        sample_rate = int(self._capture.sample_rate)
        block_size = max(1, int(self._capture.block_size))
        blocks = max(1, int(np.ceil(max(0.5, float(duration_s)) * sample_rate / block_size)))
        pcm = self._capture.get_history(blocks)
        if pcm.size == 0:
            return None
        return pcm.astype(np.float32, copy=False), sample_rate

    # ------------------------------------------------------------------
    # P1 / P3 — onset stream forwarding
    # ------------------------------------------------------------------

    def drain_onsets(self) -> list[OnsetEvent]:
        """Return the onset events this consumer has not seen yet, in order.

        Thread-safe: the log is copied in one step (the analysis thread, or
        the audio process's state stream, may be appending), and the cursor
        advances to the newest event returned.  Events older than the log's
        length are gone if the consumer fell that far behind.
        """
        with self._analysis_lock:
            entries = list(self._onset_log)
            cursor = self._onset_cursor
            fresh = [(seq, ev) for seq, ev in entries if seq > cursor]
            if fresh:
                self._onset_cursor = fresh[-1][0]
        return [ev for _, ev in fresh]

    def set_expected_bpm(self, bpm: float, confidence: float) -> None:
        """Forward a BPM estimate to the analyzer to tune its refractory gate.

        Called by the auto-vj director after each BeatTracker update.  Acquires
        ``_analysis_lock`` so the analyzer's refractory-window state is not
        mutated while the analysis thread is mid-process() reading the same
        fields.
        """
        with self._analysis_lock:
            self._analyzer.set_expected_bpm(bpm, confidence)

    @property
    def refractory_s(self) -> float:
        """The analyzer's active BPM-derived onset refractory, in seconds.

        ``0.0`` while no confident BPM estimate feeds it (see
        :meth:`Analyzer.refractory_s`).  Auto VJ logs this as
        ``analyzer_refractory_s``; before it existed here the drop-in's
        ``getattr(manager, 'refractory_s', 0.0)`` always read the default
        (Auto VJ audit 2026-09-30 AV-8).  In the audio process it is a
        derived value the helper publishes (``MANAGER_DERIVE``).
        """
        return self._analyzer.refractory_s
