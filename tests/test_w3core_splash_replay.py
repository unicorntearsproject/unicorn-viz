"""Splash replay (hotkey U) runs inside the frame loop (core audit P2-18).

``Splash.run()`` is its own blocking loop.  Used for the replay it froze the
show for the splash's length: no MIDI, no subsystem updates, and every SDL
event polled and dropped, the mixer and Control Room windows included.  The
replay now draws one splash frame per main-loop frame.  Fakes only: no GL,
no window.
"""
from __future__ import annotations

import pytest

from unicornviz import splash as splash_mod
from unicornviz.splash import _FADE_IN, _STATIC_PHASE, Splash


class _FakeSplash:
    instances: list[_FakeSplash] = []

    def __init__(self, *args, **kwargs) -> None:
        self.kwargs = kwargs
        self.frames: list[float] = []
        self.destroyed = 0
        self.ran = False
        _FakeSplash.instances.append(self)

    def run(self, window) -> bool:            # the old blocking path
        self.ran = True
        return False

    def render_frame(self, elapsed: float) -> bool:
        self.frames.append(elapsed)
        return len(self.frames) >= 3

    def destroy(self) -> None:
        self.destroyed += 1


@pytest.fixture
def app(monkeypatch):
    from unicornviz.app import App  # noqa: PLC0415
    _FakeSplash.instances = []
    monkeypatch.setattr(splash_mod, 'Splash', _FakeSplash)
    a = App.__new__(App)
    a._splash_config = {'path': 'images/x.png', 'duration_audio': 4.0,
                        'duration_silent': 4.0, 'audio_manager': None}
    a._last_splash_replay_t = -1e9
    a._splash_replay = None
    a._ctx = object()
    a._window = object()
    a._splash_render_target = lambda: (640, 360, None)
    return a


def test_replay_does_not_block_in_its_own_loop(app) -> None:
    app.show_splash()
    (fake,) = _FakeSplash.instances
    assert not fake.ran, 'show_splash ran the blocking splash loop'
    assert app._splash_replay is not None and app._splash_replay[0] is fake


def test_the_frame_loop_draws_it_until_it_finishes(app) -> None:
    app.show_splash()
    (fake,) = _FakeSplash.instances
    for _ in range(5):
        app._render_splash_replay()
    assert len(fake.frames) == 3                 # finished on the third frame
    assert fake.frames == sorted(fake.frames)
    assert fake.destroyed == 1 and app._splash_replay is None


def test_a_new_replay_releases_the_running_one(app) -> None:
    app.show_splash()
    app._last_splash_replay_t = -1e9            # past the cooldown
    app.show_splash()
    first, second = _FakeSplash.instances
    assert first.destroyed == 1 and second.destroyed == 0
    assert app._splash_replay[0] is second


def test_bass_comes_from_the_frames_audio_not_a_second_read(app) -> None:
    class _Audio:
        bass = 0.7
    app._audio = _Audio()
    app.show_splash()
    (fake,) = _FakeSplash.instances
    assert fake.kwargs['bass_supplier']() == pytest.approx(0.7)


def test_shutdown_release_is_safe_with_and_without_a_replay(app) -> None:
    app._end_splash_replay()                     # nothing running
    app.show_splash()
    app._end_splash_replay()
    assert _FakeSplash.instances[0].destroyed == 1


# -- Splash.render_frame keeps the startup curve -------------------------------

def _bare_splash() -> tuple[Splash, list]:
    s = Splash.__new__(Splash)
    s._duration = 4.0
    s._done = False
    s._bass_supplier = lambda: 0.5
    s._pulse = 0.0
    s._peak_audio = 0.0
    s._animate = True
    calls: list = []
    s._render = lambda *args: calls.append(args)
    return s, calls


def test_render_frame_follows_the_fade_and_phase_curve() -> None:
    s, calls = _bare_splash()
    assert s.render_frame(_FADE_IN / 2) is False
    assert calls[-1] == pytest.approx((0.5, 0.0, 0.0, 0.0))       # static, fading in
    assert s.render_frame(_STATIC_PHASE + 0.5) is False
    alpha, pulse, hue, mix = calls[-1]
    assert alpha == 1.0 and mix == 1.0 and pulse > 0.0
    assert hue == pytest.approx((_STATIC_PHASE + 0.5) * 1.5)
    assert s.render_frame(4.0) is True
    assert calls[-1][0] == 0.0                                      # no pop at the end
    assert s.had_audio
