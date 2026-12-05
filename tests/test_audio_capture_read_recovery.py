"""P1-4 (audit 2026-11-25): one failed ``stream.read()`` killed capture for good.

The reader thread set ``_active = False`` and exited, and every recovery path
(``select_source``, ``cycle_source``, the silence auto-fallback) refused to act
on an inactive capture.  Now the analysis thread's ``maybe_fallback()`` tick
reopens the current source with a bounded back-off, and operator switches
reopen from the inactive state.

Hermetic: ``sounddevice`` is replaced by an in-memory fake, the back-off runs
on an injected clock, and no real device is ever opened.
"""
from __future__ import annotations

import logging
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from unicornviz.audio import capture as capture_mod
from unicornviz.audio.capture import AudioCapture

_DEVICES = [
    {'name': f'Monitor of Sink {c}', 'max_input_channels': 2,
     'default_samplerate': 48000.0, 'hostapi': 0}
    for c in 'ABC'
]


class _FakeStream:
    """In-memory InputStream: idle until told to deliver a block or fail."""

    def __init__(self, sd: _FakeSd, **kwargs) -> None:
        self.device = kwargs.get('device')
        self.blocksize = int(kwargs.get('blocksize', 1024))
        self.fail = False
        self.pending = 0
        self._sd = sd

    def start(self) -> None:
        if self._sd.fail_start:
            raise RuntimeError('PortAudioError: device unavailable')

    def abort(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass

    @property
    def read_available(self) -> int:
        return self.blocksize if (self.fail or self.pending) else 0

    def read(self, frames: int):
        if self.fail:
            raise RuntimeError('PortAudioError: stream lost')
        self.pending -= 1
        return np.full((frames, 2), 0.5, dtype=np.float32), False


class _FakeSd:
    """Stands in for the ``sounddevice`` module; records every stream it opens."""

    def __init__(self) -> None:
        self.streams: list[_FakeStream] = []
        self.fail_start = False
        self.lock = threading.Lock()

    def InputStream(self, **kwargs) -> _FakeStream:  # noqa: N802 - mirrors sounddevice
        stream = _FakeStream(self, **kwargs)
        with self.lock:
            self.streams.append(stream)
        return stream

    def query_devices(self, device=None, kind=None):
        if device is None and kind is None:
            return _DEVICES
        return _DEVICES[0] if device is None else _DEVICES[device]

    def query_hostapis(self):
        return [{'name': 'PulseAudio'}]


@pytest.fixture
def fake_sd(monkeypatch) -> _FakeSd:
    sd = _FakeSd()
    monkeypatch.setattr(capture_mod, 'sd', SimpleNamespace(
        InputStream=sd.InputStream, query_devices=sd.query_devices,
        query_hostapis=sd.query_hostapis))
    monkeypatch.setattr(capture_mod, '_SD_AVAILABLE', True)
    monkeypatch.setattr(capture_mod, '_pulse_sink_descriptions', lambda: set())
    monkeypatch.setattr(capture_mod, '_WARMUP_DURATION', 0.0)
    monkeypatch.setattr(
        capture_mod, '_candidate_monitor_devices',
        lambda hint, prefer_default_input=False: [0, 1, 2])
    return sd


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _started(clock: _Clock | None = None) -> AudioCapture:
    kwargs = {} if clock is None else {'recovery_clock': clock}
    cap = AudioCapture(auto_fallback_enabled=False, **kwargs)
    cap.start()
    assert cap.active
    return cap


def _kill_current_stream(cap: AudioCapture, sd: _FakeSd) -> None:
    """Make the live stream's next read raise and wait for the reader to exit."""
    reader = cap._reader_thread
    sd.streams[-1].fail = True
    reader.join(timeout=2.0)
    assert not reader.is_alive()
    assert not cap.active


def _delivers_a_block(cap: AudioCapture, sd: _FakeSd) -> bool:
    seq = cap.block_seq
    sd.streams[-1].pending = 1
    cap.wait_for_new_block(timeout_s=2.0)
    return cap.block_seq > seq


def test_read_failure_reopens_after_the_backoff(fake_sd, caplog):
    clock = _Clock()
    cap = _started(clock)
    try:
        caplog.set_level(logging.DEBUG, logger='unicornviz.audio.capture')
        caplog.clear()
        _kill_current_stream(cap, fake_sd)
        opened = len(fake_sd.streams)

        cap.maybe_fallback()                 # back-off not elapsed yet
        clock.now += 0.99
        cap.maybe_fallback()
        assert not cap.active and len(fake_sd.streams) == opened

        clock.now += 0.01                    # 1.0 s after the failure
        cap.maybe_fallback()
        assert cap.active
        assert len(fake_sd.streams) == opened + 1
        assert fake_sd.streams[-1].device == 0   # same source as before
        assert _delivers_a_block(cap, fake_sd)

        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        recovered = [r for r in caplog.records
                     if r.levelno == logging.INFO and 'recovered' in r.getMessage()]
        assert len(warnings) == 1 and 'read() failed' in warnings[0].getMessage()
        assert len(recovered) == 1
    finally:
        cap.stop()


def test_failed_reopens_back_off_doubling_to_the_cap(fake_sd, caplog):
    clock = _Clock()
    cap = _started(clock)
    try:
        _kill_current_stream(cap, fake_sd)
        fake_sd.fail_start = True
        caplog.set_level(logging.DEBUG, logger='unicornviz.audio.capture')
        caplog.clear()
        attempts_at: list[float] = []
        start = clock.now
        opened = len(fake_sd.streams)
        # Tick every 0.25 s for 60 s of fake time, as the analysis thread would.
        for _ in range(240):
            clock.now += 0.25
            cap.maybe_fallback()
            if len(fake_sd.streams) > opened:
                opened = len(fake_sd.streams)
                attempts_at.append(round(clock.now - start, 2))
        assert attempts_at[:6] == [1.0, 3.0, 7.0, 15.0, 25.0, 35.0]
        assert not cap.active
        # Failed attempts stay below WARNING: no log line per attempt.
        assert not [r for r in caplog.records if r.levelno >= logging.INFO]

        fake_sd.fail_start = False
        clock.now += 10.0
        cap.maybe_fallback()
        assert cap.active
        assert _delivers_a_block(cap, fake_sd)
    finally:
        cap.stop()


def test_select_source_reopens_from_the_inactive_state(fake_sd):
    cap = _started()
    try:
        _kill_current_stream(cap, fake_sd)
        label = cap.select_source(1)
        assert cap.active and label != 'inactive'
        assert cap.current_source_index() == 1
        assert fake_sd.streams[-1].device == 1
        assert _delivers_a_block(cap, fake_sd)
    finally:
        cap.stop()


def test_select_current_source_reopens_it_when_inactive(fake_sd):
    cap = _started()
    try:
        _kill_current_stream(cap, fake_sd)
        cap.select_source(0)
        assert cap.active
        assert fake_sd.streams[-1].device == 0
    finally:
        cap.stop()


def test_cycle_source_reopens_from_the_inactive_state(fake_sd):
    cap = _started()
    try:
        _kill_current_stream(cap, fake_sd)
        label = cap.cycle_source(1)
        assert cap.active and label != 'inactive'
        assert cap.current_source_index() == 1
        assert _delivers_a_block(cap, fake_sd)
    finally:
        cap.stop()


def test_no_reopen_after_a_deliberate_stop(fake_sd):
    cap = _started()
    _kill_current_stream(cap, fake_sd)
    cap.stop()
    opened = len(fake_sd.streams)
    cap._recover_at = 0.0                  # back-off long elapsed
    cap.maybe_fallback()
    assert cap.select_source(1) == 'inactive'
    assert not cap.active and len(fake_sd.streams) == opened
