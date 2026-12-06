"""Candy Frame drawn into a render-scale buffer lines up with the picture.

In mirror mode (and whenever a late overlay forces it) ``App`` draws the
Candy Frame into the render-size buffer while the controller's
``iResolution`` stays at the window size.  The question (follow-up to the
2026-11-27 candy-frame audit P2-4) was whether the frame then misses the
picture's edge at render scale below 1.  It does not: the shader places the
frame in uv space as ``inset / window`` and ``content_viewport()`` scales the
same window-pixel inset into the target, so both land on the same target
column.  This offscreen test pins that, so a later "fix" that feeds the
render size into ``iResolution`` (which would double the inset at scale 0.5)
fails here.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_PATH = (Path(__file__).resolve().parents[1] / 'drop-ins' / 'candy-frame-01'
         / 'candy_frame_controller.py')
if not _PATH.is_file():
    pytest.skip('candy-frame-01 drop-in not checked out', allow_module_level=True)

moderngl = pytest.importorskip('moderngl')


def _load():
    spec = importlib.util.spec_from_file_location('_w5_candy_frame', _PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['_w5_candy_frame'] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def ctx():
    try:
        c = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # noqa: BLE001 - no GPU/EGL here: skip
        pytest.skip(f'no EGL context: {exc}')
    yield c
    c.release()


@pytest.mark.parametrize('scale', [0.5, 0.75])
def test_frame_inner_edge_meets_content_viewport_at_render_scale(ctx, scale: float) -> None:
    win_w, win_h = 800, 600
    rt_w, rt_h = int(win_w * scale), int(win_h * scale)
    mod = _load()
    frame = mod.CandyFrameController(
        ctx, win_w, win_h, {'inset_px': 76.0, 'start_enabled': True, 'seed': 1})
    frame.update(1 / 60, 0.0, 0.0, 0.0, 0.0)
    frame._pack_params = {}  # classic look, no drip that reaches inside
    scene = np.full((rt_h, rt_w, 3), 128, dtype=np.uint8)
    tex = ctx.texture((rt_w, rt_h), 3, scene.tobytes())
    fbo = ctx.framebuffer(color_attachments=[ctx.texture((rt_w, rt_h), 3)])
    try:
        fbo.use()
        ctx.viewport = (0, 0, rt_w, rt_h)          # what _frame_candy_frame sets
        frame.render(tex)
        out = np.frombuffer(fbo.read(components=3), dtype=np.uint8).reshape(rt_h, rt_w, 3)
        row = out[rt_h // 2].astype(int)
        untouched = np.all(np.abs(row - 128) <= 1, axis=1)
        first_inside = int(np.argmax(untouched))   # frame -> picture, left edge
        last_inside = rt_w - 1 - int(np.argmax(untouched[::-1]))
        x, _y, w, _h = frame.content_viewport(rt_w, rt_h)
        assert abs(first_inside - x) <= 2, (first_inside, x)
        assert abs((last_inside + 1) - (x + w)) <= 2, (last_inside, x + w)
    finally:
        fbo.release()
        tex.release()
        frame.destroy()
