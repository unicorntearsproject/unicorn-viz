"""Recording finalize and odd-size fixes (core audit 2026-11-25, P2-5, P2-7).

* P2-5: ffmpeg's ``+faststart`` pass rewrites the file in place, so its size
  stays constant for the whole pass.  ``_await_finalize`` treated that as a
  stall, sent SIGINT after the stall timeout and then killed ffmpeg mid-write.
* P2-7: libx264 with ``-pix_fmt yuv420p`` exits at once on an odd window side
  (1281x721), so the operator only ever saw "RECORDING FAILED".
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

import unicornviz.recording as rec_mod
from unicornviz.config import Config
from unicornviz.recording import Recorder


@pytest.fixture(autouse=True)
def _no_real_ffmpeg_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rec_mod, '_probe_hw_encoder', lambda _p: None)
    monkeypatch.setattr(rec_mod, '_probe_software_video', lambda _p: 'libx264')
    monkeypatch.setattr(rec_mod, '_probe_audio_codec', lambda _p, preferred: preferred)


def _recorder(width: int = 64, height: int = 48) -> Recorder:
    rec = Recorder(Config(Path('tests') / '_missing_config_for_tests.toml'), width, height)
    rec._capture_audio = False
    return rec


class _InPlaceRewrite:
    """ffmpeg rewriting ``path`` in place: constant size, moving mtime."""

    def __init__(self, path: Path, ticks_to_finish: int) -> None:
        self._path = path
        self._left = ticks_to_finish
        self._mtime_ns = 1_000_000_000
        self.signals: list[object] = []
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        if self._left <= 0:
            return 0
        self._left -= 1
        # Set the mtime explicitly: a real write would, but the filesystem's
        # timestamp granularity must not decide the test.
        self._mtime_ns += 1_000_000
        os.utime(self._path, ns=(self._mtime_ns, self._mtime_ns))
        time.sleep(0.01)  # progress is measured against the real clock
        raise subprocess.TimeoutExpired('ffmpeg', timeout or 0.0)

    def send_signal(self, sig: object) -> None:
        self.signals.append(sig)

    def kill(self) -> None:
        self.killed = True
        self._left = 0


def test_in_place_rewrite_is_progress_not_a_stall(tmp_path: Path) -> None:
    out = tmp_path / 'set.mp4'
    out.write_bytes(b'\x00' * 4096)
    rec = _recorder()
    rec._FINALIZE_STALL_TIMEOUT_S = 0.05
    rec._FINALIZE_MAX_WAIT_S = 30.0
    proc = _InPlaceRewrite(out, ticks_to_finish=40)  # ~0.4 s, 8x the stall limit
    assert rec._await_finalize(proc, out) == 0
    assert out.stat().st_size == 4096
    assert proc.signals == [], 'a rewriting encoder must not be signalled'
    assert proc.killed is False


def test_untouched_file_still_escalates(tmp_path: Path) -> None:
    out = tmp_path / 'set.mp4'
    out.write_bytes(b'\x00' * 4096)
    rec = _recorder()
    rec._FINALIZE_STALL_TIMEOUT_S = 0.05
    rec._FINALIZE_MAX_WAIT_S = 2.0

    class _Wedged(_InPlaceRewrite):
        def wait(self, timeout: float | None = None) -> int:
            if self._left <= 0:
                return 0
            time.sleep(0.01)
            raise subprocess.TimeoutExpired('ffmpeg', timeout or 0.0)

    proc = _Wedged(out, ticks_to_finish=10_000_000)
    rec._await_finalize(proc, out)
    assert proc.signals, 'a wedged encoder should be asked to stop first'
    assert proc.killed is True


def _vf(cmd: list[str]) -> str:
    return cmd[cmd.index('-vf') + 1]


@pytest.mark.parametrize(
    ('size', 'crop'),
    [((1281, 721), 'crop=1280:720:0:0'), ((1280, 721), 'crop=1280:720:0:0'),
     ((1281, 720), 'crop=1280:720:0:0')],
)
def test_odd_window_side_is_cropped_to_even(size: tuple[int, int], crop: str) -> None:
    cmd = _recorder(*size)._build_command(Path('out.mp4'))
    assert _vf(cmd) == f'vflip,{crop}'
    # The input is still read at the real window size.
    assert cmd[cmd.index('-video_size') + 1] == f'{size[0]}x{size[1]}'


def test_even_window_has_no_crop() -> None:
    assert _vf(_recorder(1280, 720)._build_command(Path('out.mp4'))) == 'vflip'


def test_crop_precedes_hardware_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        rec_mod, '_probe_hw_encoder',
        lambda _p: ('h264_vaapi', ['-vaapi_device', '/dev/dri/renderD128'],
                    'format=nv12,hwupload', '-qp'))
    rec = _recorder(1281, 721)
    rec._codec = 'auto'
    assert _vf(rec._build_command(Path('out.mp4'))) == (
        'vflip,crop=1280:720:0:0,format=nv12,hwupload'
    )
