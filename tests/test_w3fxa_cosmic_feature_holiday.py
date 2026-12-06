"""effects-cosmic, effects-feature and effects-holiday bug fixes from the
2026-09-30 effects audit (E2 hash collapse, E3 time x audio, E4 wraps) and the
2026-11-26 effects audit (P2-9).

Offscreen only (standalone GL context); skips where none can be created.
"""
from __future__ import annotations

import re
import types
from unittest import mock

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData

W, H = 480, 270


@pytest.fixture(scope='module')
def ctx():
    moderngl = pytest.importorskip('moderngl')
    try:
        c = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # no headless GL here
        pytest.skip(f'no headless GL context: {exc}')
    yield c
    c.release()


def _make(ctx, rel: str, name: str, seed: int, w: int = W, h: int = H):
    cls = load_dropin_symbol(rel, name)
    with mock.patch.object(np.random, 'SeedSequence',
                           lambda *a, **k: types.SimpleNamespace(entropy=seed)):
        return cls(ctx, w, h, {})


def _fbo(ctx, w: int = W, h: int = H):
    return ctx.framebuffer([ctx.texture((w, h), 4)])


def _grab(ctx, effect, fbo) -> np.ndarray:
    fbo.use()
    ctx.viewport = (0, 0, fbo.width, fbo.height)
    fbo.clear(0.0, 0.0, 0.0, 1.0)
    effect.render()
    raw = np.frombuffer(fbo.read(components=3), dtype=np.uint8)
    return raw.reshape(fbo.height, fbo.width, 3).astype(np.float32)


def _steady(level: float = 0.5) -> AudioData:
    a = AudioData()
    a.bass = a.mid = a.treble = level
    a.bass_n = a.mid_n = a.treble_n = level
    return a


def _step(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a - b).mean())


# ── E2: the hashes keep their entropy at large inputs ─────────────────────────

def _hash_source(rel: str, fn: str) -> str:
    """The effect's own GLSL hash function, read from its fragment shader."""
    frag = load_dropin_symbol(rel, '_FRAG')
    m = re.search(r'float ' + fn + r'\(vec2 p\) \{.*?\n\}', frag, re.S)
    assert m, f'{fn}() not found in {rel}'
    return m.group(0)


def _hash_stats(ctx, src: str, fn: str, offset: float) -> tuple[int, float]:
    """Distinct values and the share above 0.992 over a 256x256 integer grid."""
    prog = ctx.program(
        vertex_shader='#version 330\nin vec2 in_vert;\n'
                      'void main() { gl_Position = vec4(in_vert, 0.0, 1.0); }',
        fragment_shader='#version 330\nuniform float off;\nout vec4 o;\n' + src
                        + f'\nvoid main() {{ o = vec4({fn}(floor(gl_FragCoord.xy) + off)); }}')
    vbo = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype='f4'))
    vao = ctx.vertex_array(prog, [(vbo, '2f', 'in_vert')])
    fbo = ctx.framebuffer([ctx.texture((256, 256), 1, dtype='f4')])
    fbo.use()
    ctx.viewport = (0, 0, 256, 256)
    prog['off'].value = offset
    vao.render(5)   # TRIANGLE_STRIP
    v = np.frombuffer(fbo.read(components=1, dtype='f4'), dtype='f4')
    for obj in (fbo, vao, vbo, prog):
        obj.release()
    return len(np.unique(v)), float((v > 0.992).mean())


@pytest.mark.parametrize(('rel', 'fn'), [
    ('effects-feature/hexy_stars.py', 'hash21'),   # 57 values at 300 before
    ('effects-cosmic/cosmos.py', 'hash'),           # 4 at 15,600 before
    ('effects-cosmic/wavey_gravy.py', 'hash'),      # 26 at 3,000 before
    ('effects-holiday/america_250.py', 'hash'),     # 27 at 9,000 before
])
@pytest.mark.parametrize('offset', [0.0, 300.0, 3000.0, 20000.0, 90000.0])
def test_hash_keeps_its_entropy_at_large_inputs(ctx, rel, fn, offset) -> None:
    distinct, gate = _hash_stats(ctx, _hash_source(rel, fn), fn, offset)
    assert distinct > 2000
    assert 0.004 < gate < 0.012          # a sparkle gate at 0.992 still opens


# ── P2-9 / E4: wraps ──────────────────────────────────────────────────────────

def test_cosmos_nebula_does_not_jump_at_the_old_1024_wrap(ctx) -> None:
    """Before: mod(t, 1024) replaced the nebula in one frame (16.9x a step)."""
    e = _make(ctx, 'effects-cosmic/cosmos.py', 'Cosmos', seed=5)
    f = _fbo(ctx)
    e.update(1 / 60, _steady(0.4))

    def step(t: float) -> float:
        e.time = t - 1 / 120
        a = _grab(ctx, e, f)
        e.time = t + 1 / 120
        return _step(a, _grab(ctx, e, f))

    normal = float(np.median([step(t) for t in (1234.5, 2345.6, 3456.7)]))
    assert step(1024.0) < 3.0 * normal
    assert step(2048.0) < 3.0 * normal
    e.destroy()


def test_sun_ship_formation_does_not_jump_at_the_old_mid_phase_wrap(ctx) -> None:
    """Before: the % 1000 wrap jumped the formation 14.7x a normal step."""
    e = _make(ctx, 'effects-cosmic/sun_ship_3000.py', 'SunShip3000', seed=8)
    f = _fbo(ctx)
    for _ in range(10):
        e.update(1 / 60, _steady(0.5))
    e._mid_phase = 999.9
    prev, steps = None, []
    for _ in range(40):                  # ~0.009 a frame: crosses 1000 mid-run
        e.update(1 / 60, _steady(0.5))
        cur = _grab(ctx, e, f)
        if prev is not None:
            steps.append(_step(cur, prev))
        prev = cur
    assert max(steps) < 3.0 * float(np.median(steps)) + 0.05
    e.destroy()


# ── E3: time x audio (Class A) ────────────────────────────────────────────────

def _audio_sensitivity(ctx, rel: str, name: str, setter) -> float:
    """Frame difference from a 0.01 audio change at t = 6000, state frozen."""
    e = _make(ctx, rel, name, seed=7)
    f = _fbo(ctx)
    for _ in range(30):
        e.update(1 / 60, _steady(0.5))
    e.time = 6000.0
    setter(e, 0.50)
    a = _grab(ctx, e, f)
    setter(e, 0.51)
    b = _grab(ctx, e, f)
    e.destroy()
    return _step(a, b)


def _wobble_step(ctx, rel: str, name: str, t0: float) -> float:
    """Mean frame step with audio wobbling +-0.03 around 0.5, from time t0."""
    e = _make(ctx, rel, name, seed=10)
    f = _fbo(ctx)
    e.time = t0
    r = np.random.default_rng(3)
    prev, steps = None, []
    for i in range(90):
        a = _steady(0.5)
        for k in ('bass', 'mid', 'treble'):
            v = 0.5 + float(r.uniform(-0.03, 0.03))
            setattr(a, k, v)
            setattr(a, k + '_n', v)
        e.update(1 / 60, a)
        cur = _grab(ctx, e, f)
        if prev is not None and i > 30:
            steps.append(_step(cur, prev))
        prev = cur
    e.destroy()
    return float(np.mean(steps))


def test_metaballs_wobble_is_no_worse_late_in_the_clock(ctx) -> None:
    """Before, palette and sparkle sat at iTime * (k + audio): the same wobble
    moved the picture about 4x as much at t = 6000 as at t = 0."""
    rel = 'effects-feature/metaballs.py'
    assert _wobble_step(ctx, rel, 'Metaballs', 6000.0) < 1.3 * _wobble_step(ctx, rel, 'Metaballs', 0.0)


def test_rainbow_trance_holds_for_a_small_energy_change(ctx) -> None:
    """Before, the whole clock was iTime * (k + energy): 5x scrambles."""
    def set_energy(e, v: float) -> None:
        e._energy = v
        e._mid = e._treble = v
    d = _audio_sensitivity(ctx, 'effects-feature/rainbow_trance.py', 'RainbowTrance', set_energy)
    assert d < 2.0


@pytest.mark.parametrize(('rel', 'name', 'phase'), [
    ('effects-feature/metaballs.py', 'Metaballs', lambda e: (e._pal_phase, e._spark_phase)),
    ('effects-feature/rainbow_trance.py', 'RainbowTrance', lambda e: e._clock),
])
def test_integrated_phases_skip_a_non_finite_audio_frame(ctx, rel, name, phase) -> None:
    e = _make(ctx, rel, name, seed=2)
    bad = _steady(0.5)
    bad.mid_n = bad.treble_n = float('inf')
    e.update(1 / 60, bad)
    for _ in range(5):
        e.update(1 / 60, _steady(0.5))
    assert np.isfinite(np.asarray(phase(e), dtype=float)).all()
    e.destroy()
