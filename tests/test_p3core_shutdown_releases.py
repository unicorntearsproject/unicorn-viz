"""P3-6 (core audit 2026-11-25): shutdown releases every GL object it owns.

``_shutdown_runtime`` never released the FBO pair, the blend program, the
auxiliary FBOs, the lazily built overlays (Now Spinning, dancing unicorn,
Rainbow Nova), the effects-browser preview or the off-screen pinned effect.
The on-screen pinned instance is ``_current_effect`` and must be destroyed
exactly once.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import unicornviz.app as app_mod
from unicornviz.app import App


class _Obj:
    def __init__(self, calls: list[str], name: str) -> None:
        self._calls, self._name = calls, name

    def destroy(self) -> None:
        self._calls.append(f'destroy {self._name}')

    def release(self) -> None:
        self._calls.append(f'release {self._name}')


@pytest.fixture(autouse=True)
def _fake_sdl(monkeypatch):
    noop = lambda *_a, **_k: None  # noqa: E731
    monkeypatch.setattr(app_mod, 'sdl2', SimpleNamespace(
        SDL_GL_DeleteContext=noop, SDL_DestroyWindow=noop, SDL_Quit=noop))


def _cold_app(calls: list[str]) -> App:
    app = App.__new__(App)
    app._shutdown_complete = False
    app._flush_profile_autosave = lambda *_a: None
    for attr in ('_recorder', '_streamer', '_auto_vj', '_grand_finale',
                 '_audio_manager', '_midi_manager', '_webcam_system',
                 '_gl_context', '_window', '_overlays', '_next_effect'):
        setattr(app, attr, None)
    app._subsystems = {}
    app._claimed_window_handlers = {}
    app._log_deleted_effects_summary = lambda: None
    app._release_readback_pbos = lambda: None
    app._end_splash_replay = lambda: None
    app._runtime_state = SimpleNamespace(save=lambda: None)
    app._release_fbo = lambda fbo: calls.append(f'release_fbo {fbo._name}')
    return app


def test_pinned_pair_overlays_and_aux_gl_objects_are_released() -> None:
    calls: list[str] = []
    app = _cold_app(calls)
    on_screen = _Obj(calls, 'pinned a')
    app._current_effect = on_screen
    app._pinned_pair = {'a': on_screen, 'b': _Obj(calls, 'pinned b')}
    app._now_spinning = _Obj(calls, 'now spinning')
    app._dancing_unicorn = _Obj(calls, 'dancing unicorn')
    app._rainbow_nova = _Obj(calls, 'rainbow nova')
    app._eb_thumb_effect = _Obj(calls, 'preview effect')
    app._eb_thumb_name = 'Plasma'
    for attr in ('_blend_vao', '_blend_vbo', '_blend_prog'):
        setattr(app, attr, _Obj(calls, attr))
    fbos = ('_fbo_a', '_fbo_b', '_mirror_composite_fbo', '_preview_fbo',
            '_eb_thumb_fbo', '_screen_copy_fbo')
    for attr in fbos:
        setattr(app, attr, _Obj(calls, attr))

    app._shutdown_runtime()

    assert calls.count('destroy pinned a') == 1          # once, as _current_effect
    assert 'destroy pinned b' in calls
    assert 'release now spinning' in calls
    for name in ('dancing unicorn', 'rainbow nova', 'preview effect'):
        assert f'destroy {name}' in calls
    for attr in ('_blend_vao', '_blend_vbo', '_blend_prog'):
        assert f'release {attr}' in calls
    for attr in fbos:
        assert f'release_fbo {attr}' in calls
        assert getattr(app, attr) is None
    assert app._pinned_pair is None
    assert app._now_spinning is None and app._rainbow_nova is None


def test_a_failing_overlay_release_does_not_stop_the_rest() -> None:
    calls: list[str] = []
    app = _cold_app(calls)
    app._current_effect = None

    class _Bad:
        def release(self) -> None:
            raise RuntimeError('dead context')

    app._now_spinning = _Bad()
    app._fbo_a = _Obj(calls, '_fbo_a')
    app._shutdown_runtime()
    assert 'release_fbo _fbo_a' in calls
