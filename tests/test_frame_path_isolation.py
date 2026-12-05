"""A raise from a drop-in on the frame path must not end the show.

Regression tests for core audit 2026-11-25 P1-1 (perf-logging toggle) and
P1-2 (post-FX chain, screen burst, overlay pass, context menu, middle click,
resize fan-out and the hosted mixer frame were all unguarded).
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

from unicornviz.app import App


class _Boom(Exception):
    pass


def _raise(*_a, **_k):
    raise _Boom('drop-in failure')


def _cold_app() -> App:
    app = object.__new__(App)
    app._normalized = 0

    def _normalize() -> None:
        app._normalized += 1

    app._normalize_gl_render_state = _normalize
    return app


def test_perf_flag_is_latched_once_per_frame() -> None:
    """The menu row flips the attribute mid-frame; every perf block in the
    loop must read the per-frame local, not the attribute."""
    loop = inspect.getsource(App.run).split('while self._running:', 1)[1]
    assert loop.count('self._perf_frames_enabled') == 1
    assert 'perf_on = self._perf_frames_enabled' in loop


def test_post_chain_skips_a_raising_pass_and_runs_the_rest() -> None:
    app = _cold_app()
    applied: list[str] = []
    blits: list[tuple[int, int]] = []
    bad = SimpleNamespace(apply=_raise)
    good = SimpleNamespace(apply=lambda *_a: applied.append('good'))
    app._audio = None
    app._fbo_a = SimpleNamespace(color_attachments=['tex'])
    app._fbo_b = object()
    app._render_width, app._render_height = 640, 360
    app._active_post_chain = lambda: [bad, good]
    app._blit_fbo_b_to_fbo_a = lambda w, h: blits.append((w, h))

    app._apply_post_chain(0.016)

    assert applied == ['good']
    assert blits == [(640, 360)]          # the failed pass was not copied back
    assert app._normalized == 1


def test_screen_burst_transform_falls_back_to_identity() -> None:
    app = _cold_app()
    app._burst_controller = SimpleNamespace(transform=_raise)
    assert app._burst_transform() == (1.0, 0.0)


def test_overlay_pass_contains_a_raising_renderer() -> None:
    app = _cold_app()
    app._render_overlay_pass(SimpleNamespace(render=_raise), 0.016)
    assert app._normalized == 1


def test_context_menu_action_contains_a_raising_hotkey_handler() -> None:
    app = _cold_app()
    app._overlays = SimpleNamespace(context_menu_entries=[{'sym': 97, 'mod': 0}])
    app._hotkeys = SimpleNamespace(handle=_raise)
    app._activate_context_menu_entry(0)
    assert app._event_guard.failures == 1


def test_middle_click_handler_is_guarded_in_the_event_loop() -> None:
    assert "self._event_guard.call('middle click', self._on_middle_click)" in (
        inspect.getsource(App.run)
    )
    app = _cold_app()
    flashed: list[str] = []
    app._postfx_controller = None
    app._overlays = SimpleNamespace(flash_message=lambda msg, _s: flashed.append(msg))
    app.toggle_auto_vj = lambda: 'AUTO VJ  ON'
    app._on_middle_click()
    assert flashed == ['AUTO VJ  ON']


def test_resize_part_contains_a_raising_drop_in() -> None:
    app = _cold_app()
    app._resize_part('webcam', SimpleNamespace(resize=_raise), 800, 600)
    app._resize_part('absent', None, 800, 600)
    assert app._event_guard.failures == 1


def test_hosted_mixer_frame_raise_is_contained() -> None:
    app = _cold_app()
    app._boot_profile = 'mixer'
    app._dj_mixer = SimpleNamespace(hosted_frame=_raise)
    app._present_hosted_mixer()
    assert app._call_guard.failures == 1
