"""Auto-fallback reaches every viable source (core audit 2026-11-25, P2-9).

* The fallback only ever probed the first viable candidate after the current
  one, because the index moved only on a successful switch: with
  [silent (current), silent, playing] the playing source was never tried.
* Silence was counted in blocks received, so a stream that delivers nothing
  at all was never silent and fallback never started.

No device is opened: the stream, the probe and the open are fakes.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

import unicornviz.audio.capture as capture_mod
from unicornviz.audio.capture import AudioCapture


class _FakeSD:
    @staticmethod
    def query_devices(device=None, kind=None):
        if kind == 'input':
            return {'name': 'default-input'}
        return {'name': f'device-{device}'}


def _capture(tmp_path: Path, devices: list[int]) -> AudioCapture:
    c = AudioCapture(
        auto_fallback_enabled=True,
        fallback_silence_seconds=0.25,
        fallback_cooldown_seconds=0.0,
    )
    c._active = True
    c._stream = object()
    c._candidate_devices = list(devices)
    c._candidate_index = 0
    c._viable_source_keys = {c._source_key_for_device(d) for d in devices}
    c._state_path = tmp_path / 'audio-source-state.json'
    c._sample_rate = 48000
    c._stream_opened_time = time.time() - 10.0
    c._close_stream_safely = lambda *_args, **_kwargs: None
    c._save_source_state = lambda: None
    return c


def _tick(c: AudioCapture) -> None:
    """One frame of fallback work, with the probe finished before the next."""
    c.maybe_fallback()
    t = c._probe_thread
    if t is not None:
        t.join(timeout=5.0)
    c._last_fallback_time = 0.0          # the cooldown is not under test


def test_a_silent_second_source_does_not_hide_a_playing_third(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(capture_mod, 'sd', _FakeSD())
    c = _capture(tmp_path, [1, 2, 3])
    c._silent_blocks = 99999
    probed: list[int] = []

    def _probe(device):
        probed.append(device)
        return {2: 0.0, 3: 0.5}.get(device, 0.0)

    opened: list[int] = []

    def _open(device):
        opened.append(device)
        c._stream = object()
        c._active = True

    c._probe_source_rms = _probe
    c._open_stream = _open
    for _ in range(6):
        _tick(c)
        if opened:
            break
    assert probed[:2] == [2, 3]
    assert opened == [3]
    assert c._candidate_index == 2


def test_probes_wrap_around_and_skip_the_current_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(capture_mod, 'sd', _FakeSD())
    c = _capture(tmp_path, [1, 2, 3])
    c._candidate_index = 1
    c._silent_blocks = 99999
    probed: list[int] = []
    c._probe_source_rms = lambda device: (probed.append(device), 0.0)[1]
    for _ in range(4):
        _tick(c)
    assert probed == [3, 1, 3, 1]
    assert c._candidate_index == 1


def test_a_stream_that_delivers_nothing_counts_as_silent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(capture_mod, 'sd', _FakeSD())
    c = _capture(tmp_path, [1, 2])
    c._silent_blocks = 0                     # no block has arrived at all
    c._last_sound_time = time.time() - 5.0   # ... for five seconds
    probed: list[int] = []
    c._probe_source_rms = lambda device: (probed.append(device), 0.0)[1]
    _tick(c)
    assert probed == [2]


def test_recent_sound_holds_off_the_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(capture_mod, 'sd', _FakeSD())
    c = _capture(tmp_path, [1, 2])
    c._silent_blocks = 0
    c._last_sound_time = time.time()
    probed: list[int] = []
    c._probe_source_rms = lambda device: (probed.append(device), 0.0)[1]
    _tick(c)
    assert probed == []


def test_an_inactive_capture_is_not_called_silent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(capture_mod, 'sd', _FakeSD())
    c = _capture(tmp_path, [1, 2])
    c._active = False
    c._silent_blocks = 0
    c._last_sound_time = time.time() - 60.0
    probed: list[int] = []
    c._probe_source_rms = lambda device: (probed.append(device), 0.0)[1]
    _tick(c)
    assert probed == []
