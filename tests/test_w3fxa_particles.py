"""effects-particles bug fixes from the 2026-11-26 effects audit (P2-16, P2-19)
and the 2026-09-30 effects audit (E3, Starfield).

Offscreen only (standalone GL context); skips where none can be created.
"""
from __future__ import annotations

import types
from unittest import mock

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData


@pytest.fixture(scope='module')
def ctx():
    moderngl = pytest.importorskip('moderngl')
    try:
        c = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # no headless GL here
        pytest.skip(f'no headless GL context: {exc}')
    yield c
    c.release()


def _make(ctx, rel: str, name: str, seed: int, w: int = 480, h: int = 270, cfg=None):
    cls = load_dropin_symbol(rel, name)
    with mock.patch.object(np.random, 'SeedSequence',
                           lambda *a, **k: types.SimpleNamespace(entropy=seed)):
        return cls(ctx, w, h, dict(cfg or {}))


def _steady(level: float = 0.5) -> AudioData:
    a = AudioData()
    a.bass = a.mid = a.treble = level
    a.bass_n = a.mid_n = a.treble_n = level
    return a


# ── P2-16: Particle Storm keeps its particles distinct ────────────────────────

def test_particle_storm_seeds_do_not_collapse(ctx) -> None:
    """Before: 150,000 particles fell to 52 distinct seeds after 60 s (24 at
    120 s); the storm thinned to a few dozen dots."""
    e = _make(ctx, 'effects-particles/particle_storm.py', 'ParticleStorm', seed=2)
    for _ in range(60 * 30):
        e.update(1 / 30, _steady(0.5))
    last = e._vbo_a if e._ping else e._vbo_b       # the buffer written last
    seeds = np.frombuffer(last.read(), dtype=np.float32).reshape(-1, 7)[:, 5]
    assert len(np.unique(seeds)) > 0.9 * e._n
    e.destroy()


# ── P2-19: Fireworks draws into the caller's viewport ─────────────────────────

def test_fireworks_respects_the_caller_viewport(ctx) -> None:
    """Before: it forced a window-size viewport, drawing over the whole target
    (388,800 px outside a 480x270 rect here) and leaving it set."""
    e = _make(ctx, 'effects-particles/fireworks.py', 'Fireworks', seed=4, w=960, h=540)
    fbo = ctx.framebuffer([ctx.texture((960, 540), 4)])
    vp = (100, 50, 480, 270)
    for i in range(60):
        a = _steady(0.6)
        a.beat = 1.0 if i % 20 == 0 else 0.0
        e.update(1 / 60, a)
        fbo.use()
        fbo.clear(0.0, 1.0, 0.0, 1.0)
        ctx.viewport = vp
        e.render()
    assert tuple(ctx.viewport) == vp
    img = np.frombuffer(fbo.read(components=3), dtype=np.uint8).reshape(540, 960, 3)
    green = (img[..., 0] == 0) & (img[..., 1] == 255) & (img[..., 2] == 0)
    outside = np.ones((540, 960), bool)
    outside[vp[1]:vp[1] + vp[3], vp[0]:vp[0] + vp[2]] = False
    assert not (~green & outside).any()
    assert (~green)[~outside].all()
    # The trail buffers follow the viewport's size.
    assert e._tex_a.size == (vp[2], vp[3])
    e.destroy()
    fbo.release()


# ── E3: Starfield's music rays do not scramble late in the clock ──────────────

def test_starfield_rays_hold_still_for_a_small_audio_change(ctx) -> None:
    """Before, the spokes and flutter sat at t * (k + audio): at t = 6000 a
    0.01 change in bass or treble swung every ray."""
    e = _make(ctx, 'effects-particles/starfield.py', 'Starfield', seed=7)
    fbo = ctx.framebuffer([ctx.texture((480, 270), 4)])
    for _ in range(10):
        e.update(1 / 60, _steady(0.5))
    e._ray_energy = 1.0
    e.time = 6000.0

    def at(level: float) -> np.ndarray:
        e._bass = e._treble = level
        fbo.use()
        ctx.viewport = (0, 0, 480, 270)
        fbo.clear(0.0, 0.0, 0.0, 1.0)
        e.render()
        return np.frombuffer(fbo.read(components=3), dtype=np.uint8).astype(np.float32)

    assert float(np.abs(at(0.50) - at(0.51)).mean()) < 0.3
    e.destroy()
    fbo.release()


def test_starfield_ray_phase_skips_a_non_finite_audio_frame(ctx) -> None:
    e = _make(ctx, 'effects-particles/starfield.py', 'Starfield', seed=7)
    bad = _steady(0.5)
    bad.bass_n = float('inf')
    e.update(1 / 60, bad)
    for _ in range(5):
        e.update(1 / 60, _steady(0.5))
    assert np.isfinite(e._ray_phase).all()
    e.destroy()
