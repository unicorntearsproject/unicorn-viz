"""effects-ukiyo-e wrap pops (audits 2026-09-30 E4, 2026-11-26 P2-9).

Each effect wrapped a phase (wind / current at 100, march at 64, shader clock
at 600 s) that feeds noise and hashes with no common period, so the picture
jumped at the wrap -- and Floating World's wind and Night Parade's march also
jumped crossing zero when running backwards.  Measured here as the frame step
across each old boundary over a normal frame step.

Offscreen only (EGL); the GL tests skip when no context is available.
"""
from __future__ import annotations

import types

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData

W, H = 480, 270


@pytest.fixture(scope='module')
def gl():
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'no headless EGL context: {exc}')
    fbo = ctx.framebuffer([ctx.texture((W, H), 4)], ctx.depth_renderbuffer((W, H)))
    yield ctx, fbo
    fbo.release()
    ctx.release()


def _frame(gl, fx):
    ctx, fbo = gl
    fx.update(1.0 / 60.0, AudioData())
    fbo.use()
    ctx.viewport = (0, 0, W, H)
    fbo.clear(0.0, 0.0, 0.0, 1.0)
    fx.render()
    return np.frombuffer(fbo.read(components=3), dtype=np.uint8).astype(np.int16)


#: (file, class, attribute, old boundary); before the fix: 13.2x, 12.3x,
#: 2.4x, 7.5x, 1.3x, 1.4x, 1.7x.  After: 0.7-1.1x.
CASES = [
    ('floating_world.py', 'FloatingWorld', '_wind', 100.0),
    ('floating_world.py', 'FloatingWorld', '_wind', 0.0),
    ('onden_watermill.py', 'OndenWatermill', '_current', 100.0),
    ('raijin_drums.py', 'RaijinDrums', 'time', 3000.0),
    ('night_parade.py', 'NightParade', '_march', 64.0),
    ('night_parade.py', 'NightParade', '_march', 0.0),
    ('night_parade.py', 'NightParade', 'time', 3000.0),
]


@pytest.mark.parametrize(('file', 'name', 'attr', 'boundary'), CASES)
def test_phase_boundary_does_not_jump(gl, monkeypatch, file, name, attr, boundary):
    try:
        cls = load_dropin_symbol(f'effects-ukiyo-e/{file}', name)
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'effects-ukiyo-e unavailable: {exc}')
    monkeypatch.setattr(np.random, 'SeedSequence',
                        lambda *a, **k: types.SimpleNamespace(entropy=777))
    fx = cls(gl[0], W, H, {})
    monkeypatch.undo()
    try:
        for _ in range(10):
            _frame(gl, fx)
        setattr(fx, attr, boundary * 0.5)
        v0 = getattr(fx, attr)
        prev = _frame(gl, fx)
        adv = getattr(fx, attr) - v0
        assert adv != 0.0
        normal = []
        for _ in range(3):
            cur = _frame(gl, fx)
            normal.append(float(np.abs(cur - prev).mean()))
            prev = cur
        # Land the boundary between the next two frames, whichever way it runs.
        setattr(fx, attr, boundary - 1.5 * adv)
        a = _frame(gl, fx)
        b = _frame(gl, fx)
        ratio = float(np.abs(b - a).mean()) / max(float(np.mean(normal)), 1e-3)
    finally:
        fx.destroy()
    assert ratio < 1.25, f'{name}.{attr} across {boundary}: {ratio:.1f}x a normal step'
