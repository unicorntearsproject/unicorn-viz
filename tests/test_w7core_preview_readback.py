"""Subsystem preview read back at panel size (audit 2026-11-27 P2-10).

Core used to read the preview 960 wide (or hand over the full-size frame
the streaming/recording tap had read) and leave the shrink to the Control
Room's raster thread.  It now fits the canvas into the box the consumer
publishes (``preview_frame_size``) and reads only that.  The pure sizing
and routing tests run on a bare App; the readback test needs an offscreen
EGL context and skips without one.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from unicornviz.app import App

W, H = 3840, 2163


def _app(**subsystems) -> App:
    app = App.__new__(App)
    app._width, app._height = W, H
    app._preview_max_width = 960
    app._subsystems = dict(subsystems)
    app._frame_capture_bytes = None
    return app


def _consumer(box, needs=True):
    return SimpleNamespace(needs_frame_bytes=needs, preview_frame_size=box)


def test_no_box_keeps_the_historical_size() -> None:
    assert _app()._preview_target_size() == (960, 541)
    assert _app(a=SimpleNamespace(needs_frame_bytes=True))._preview_target_size() == (960, 541)


def test_box_fits_the_canvas_like_the_consumer_does() -> None:
    assert _app(cr=_consumer((790, 444)))._preview_target_size() == (788, 444)
    assert _app(cr=_consumer((400, 400)))._preview_target_size() == (400, 225)


def test_largest_fit_wins_and_the_width_cap_still_applies() -> None:
    app = _app(a=_consumer((300, 200)), b=_consumer((600, 600)))
    assert app._preview_target_size() == (600, 337)
    assert _app(a=_consumer((2000, 2000)))._preview_target_size() == (960, 541)


@pytest.mark.parametrize('box', [None, (0, 100), ('x', 1), (5,), 'oops'])
def test_bad_or_idle_boxes_are_ignored(box) -> None:
    assert _app(a=_consumer(box))._preview_target_size() == (960, 541)
    assert _app(a=_consumer((300, 200), needs=False))._preview_target_size() == (960, 541)


def test_full_size_stream_frame_is_not_handed_to_a_small_panel() -> None:
    app = _app(cr=_consumer((790, 444)))
    calls: list[str] = []

    def fake_read():
        calls.append('read')
        return b'\x01' * (788 * 444 * 3), 788, 444

    app._read_preview_frame = fake_read
    app._capture_subsystem_preview(b'\x00' * (W * H * 3))
    assert calls == ['read']
    _frame, fw, fh, _c = app.get_frame_capture()
    assert (fw, fh) == (788, 444)


def test_stream_frame_reused_when_it_already_is_the_preview_size() -> None:
    app = _app(cr=_consumer((W, H)))
    app._preview_max_width = W
    app._read_preview_frame = lambda: pytest.fail('should reuse the tap frame')
    full = b'\x02' * (W * H * 3)
    app._capture_subsystem_preview(full)
    assert app.get_frame_capture()[1:3] == (W, H)


def _egl_ctx():
    moderngl = pytest.importorskip('moderngl')
    try:
        return moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # no EGL on this host
        pytest.skip(f'no offscreen EGL context: {exc}')


class _Ctx:
    """A standalone context has no screen; stand one in, delegate the rest."""

    def __init__(self, real) -> None:
        object.__setattr__(self, '_real', real)
        object.__setattr__(self, 'screen', real.framebuffer(
            color_attachments=[real.texture((W, H), 4)]))

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __setattr__(self, name, value) -> None:
        setattr(self._real, name, value)


def test_readback_is_panel_sized_upright_and_area_averaged() -> None:
    ctx = _egl_ctx()
    app = _app(cr=_consumer((790, 444)))
    app._ctx = _Ctx(ctx)
    app._display_mode = 'mirror_all'
    app._mirror_rects = [(0, 0, W, H)]
    app._screen_copy_fbo = None
    app._preview_fbo = None
    app._build_present_pipeline()
    # GL row 0 is the bottom: bottom half 1-px black/white stripes (the
    # worst case for a single bilinear tap), top half solid blue.
    canvas = np.zeros((H, W, 4), dtype=np.uint8)
    canvas[: H // 2, ::2, :3] = 255
    canvas[H // 2:, :, 2] = 255
    canvas[..., 3] = 255
    tex = ctx.texture((W, H), 4, canvas.tobytes())
    app._fbo_a = ctx.framebuffer(color_attachments=[tex])
    try:
        data, fw, fh = app._read_preview_frame()
        assert (fw, fh) == (788, 444)
        assert len(data) == fw * fh * 3
        img = np.frombuffer(data, dtype=np.uint8).reshape(fh, fw, 3).astype(int)
        # Orientation kept: first rows (bottom) are the stripes, last rows blue.
        assert img[-5:, :, 2].min() > 240 and img[-5:, :, 0].max() < 15
        # Stripes average to mid-grey instead of aliasing to black or white.
        stripes = img[5: fh // 2 - 5, :, 0]
        assert abs(stripes.mean() - 127.5) < 10
        assert stripes.std() < 20
        assert tex.filter == (ctx.LINEAR, ctx.LINEAR)
    finally:
        ctx.release()
