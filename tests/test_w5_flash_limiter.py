"""One shared 3 Hz budget for full-frame flashes (photosensitivity).

Unicorn Tears capped its own beat flash at 3 Hz and beat-flash-01's governor
capped the strobe at 3 Hz, but nothing counted them together: with both on,
6 Hz beats produced up to 6 full-frame flashes a second.  Core now owns one
``FullFrameFlashLimiter`` (``vj_api.request_full_frame_flash()``); Unicorn
Tears asks it first and keeps its local cap only when there is no app.

Fake clocks only: the limiter runs on frame time the test advances; the
effect uses a permissive fake GL context.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import pytest

from unicornviz.app import App
from unicornviz.config import Config
from unicornviz.effects.base import AudioData
from unicornviz.flash_limiter import FULL_FRAME_FLASH_MAX_HZ, FullFrameFlashLimiter
from unicornviz.vj_api import VJApi

_UT = Path(__file__).resolve().parents[1] / 'drop-ins' / 'unicorn-tears-01' / 'unicorn_tears.py'
_DT = 1.0 / 60.0


@pytest.fixture(autouse=True)
def _no_running_app(monkeypatch: pytest.MonkeyPatch) -> None:
    # VJApi.current() is process-wide; an App built by an earlier test must
    # not leak its limiter into this one.
    monkeypatch.setattr(VJApi, '_current', None)


def _grants_per_frame(limiter: FullFrameFlashLimiter, seconds: float) -> int:
    granted = 0
    for _ in range(round(seconds / _DT)):
        granted += limiter.request()
        limiter.advance(_DT)
    return granted


def test_ceiling_is_three_per_second_of_frame_time() -> None:
    assert FULL_FRAME_FLASH_MAX_HZ == 3.0
    assert _grants_per_frame(FullFrameFlashLimiter(), 3.0) == 9


def test_cannot_be_built_faster_than_the_ceiling() -> None:
    assert FullFrameFlashLimiter(max_hz=10.0).min_interval == pytest.approx(1 / 3)
    assert FullFrameFlashLimiter(max_hz=math.nan).min_interval == pytest.approx(1 / 3)
    assert FullFrameFlashLimiter(max_hz=1.0).min_interval == pytest.approx(1.0)


def test_bad_dt_does_not_move_the_clock() -> None:
    limiter = FullFrameFlashLimiter()
    assert limiter.request() is True
    for bad in (-5.0, math.nan, 0.0):
        limiter.advance(bad)
    assert limiter.request() is False
    assert limiter.counts == (1, 1)


def _load_unicorn_tears():
    if not _UT.is_file():
        pytest.skip('unicorn-tears-01 drop-in not checked out')
    spec = importlib.util.spec_from_file_location('_w5_unicorn_tears', _UT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['_w5_unicorn_tears'] = mod
    spec.loader.exec_module(mod)
    return mod


class _Obj:
    def release(self) -> None:
        pass


class _FakeGL:
    def program(self, **_kw):
        return _Obj()

    def buffer(self, *_a, **_kw):
        return _Obj()

    def vertex_array(self, *_a, **_kw):
        return _Obj()

    def texture(self, *_a, **_kw):
        return _Obj()


def _run_show(app: App | None, seconds: float = 3.0, beat_hz: float = 6.0) -> tuple[int, int]:
    """Unicorn Tears plus a strobe that asks the shared budget on each beat.

    Returns (effect flash onsets, strobe flashes granted).
    """
    effect = _load_unicorn_tears().UnicornTears(_FakeGL(), 320, 180, {})
    audio = AudioData()
    period = round(60 / beat_hz)
    onsets = strobes = 0
    prev = effect._beat
    for i in range(round(seconds * 60)):
        beat = i % period == 0
        audio.beat = 1.0 if beat else 0.0
        effect.update(_DT, audio)
        if effect._beat > prev + 0.5:
            onsets += 1
        prev = effect._beat
        if beat and app is not None and app.vj_api.request_full_frame_flash():
            strobes += 1
        if app is not None:
            app.flash_limiter.advance(_DT)       # what App.run does each frame
    effect.destroy()
    return onsets, strobes


def test_effect_and_strobe_share_one_three_hz_budget() -> None:
    app = App(Config(Path('tests') / '_missing_config_for_tests.toml'))
    onsets, strobes = _run_show(app)
    assert onsets + strobes <= 9, (onsets, strobes)   # 3 s at 3 Hz
    assert onsets > 0                                  # the effect still flashes


def test_effect_keeps_its_local_cap_without_an_app() -> None:
    onsets, _ = _run_show(None)
    assert onsets == 9
