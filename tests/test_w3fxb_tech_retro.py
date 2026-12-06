"""effects-tech / effects-retro regressions (and the pack-wide hash bound).

- 2026-11-26 P2-17: Hacker Terminal 2.0 never drew a glyph (atlas size
  mismatch, fallback solid white).
- P2-18: Tron Grid flew its camera through its own cubes.
- P2-15: Fractal Zoom pixelated from float32 for the last third of a voyage.
- 2026-09-30 E2: sin / fract hashes collapse in float32 past inputs of a few
  hundred; the fix is ``mod(p, 512.0)`` inside the hash.
- E3: Hacker Terminal and Cyber War multiplied the clock by audio levels.
- E4 / P2-9 / P2-14: Van Gogh's canvas wrap popped and its stars jumped on
  every flow retarget.

Offscreen only (EGL); the GL tests skip when no context is available.
"""
from __future__ import annotations

import sys
import types

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData

W, H = 480, 270


def _sym(path: str, name: str):
    try:
        return load_dropin_symbol(path, name)
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'{path} unavailable: {exc}')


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


def _make(gl, cls, monkeypatch, cfg=None, seed=17):
    monkeypatch.setattr(np.random, 'SeedSequence',
                        lambda *a, **k: types.SimpleNamespace(entropy=seed))
    try:
        return cls(gl[0], W, H, dict(cfg or {}))
    finally:
        monkeypatch.undo()


def _render(gl, fx):
    ctx, fbo = gl
    fbo.use()
    ctx.viewport = (0, 0, W, H)
    fbo.clear(0.0, 0.0, 0.0, 1.0)
    fx.render()
    return np.frombuffer(fbo.read(components=3), dtype=np.uint8).reshape(H, W, 3)


# ------------------------------------------------------------------ hashes

#: (drop-in file, shader constant, hash signature)
HASHES = [
    ('effects-vector/vector.py', '_FRAG', 'float hash(vec2 p) {'),
    ('effects-tech/hacker_terminal.py', '_FRAG', 'float hash(vec2 p) {'),
    ('effects-tech/hacker_terminal_v2.py', '_FRAG', 'float hash(vec2 p) {'),
    ('effects-tech/threat_matrix.py', '_FRAG', 'float hash21(vec2 p) {'),
    ('effects-tech/reactor_breach.py', '_FRAG', 'float hash21(vec2 p) {'),
    ('effects-retro/van_gogh.py', '_FRAG', 'float hash(vec2 p) {'),
    ('effects-retro/dali.py', '_FRAG', 'float hash(vec2 p) {'),
]

_PROBE = """
#version 330
uniform float iSeed;
uniform vec2 iOffset;
out vec4 fragColor;
{fn}
void main() {{
    fragColor = vec4({name}(floor(gl_FragCoord.xy) + iOffset), 0.0, 0.0, 1.0);
}}
"""


@pytest.mark.parametrize('offset', [80_000.0, 80_300.0])
@pytest.mark.parametrize(('path', 'const', 'sig'), HASHES)
def test_hash_keeps_its_entropy_at_large_inputs(gl, path, const, sig, offset):
    """Distinct values over a 256x256 cell grid at an input offset near 80,000.

    Unbounded, these hashes give 1-26 distinct values there on Mesa (audit
    2026-09-30 E2 table); bounded inside with mod(p, 512.0), thousands.
    """
    ctx, _ = gl
    src = _sym(path, const)
    start = src.index(sig)
    fn = src[start:src.index('\n}', start) + 2]
    name = sig.split()[1].split('(')[0]
    prog = ctx.program(
        vertex_shader='#version 330\nin vec2 in_vert;\nvoid main(){gl_Position=vec4(in_vert,0.0,1.0);}',
        fragment_shader=_PROBE.format(fn=fn, name=name))
    vbo = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype='f4').tobytes())
    vao = ctx.vertex_array(prog, [(vbo, '2f', 'in_vert')])
    tex = ctx.texture((256, 256), 4, dtype='f4')
    fbo = ctx.framebuffer([tex])
    try:
        if prog.get('iSeed', None) is not None:
            prog['iSeed'].value = 0.37
        prog['iOffset'].value = (offset, offset)
        fbo.use()
        ctx.viewport = (0, 0, 256, 256)
        vao.render(5)  # TRIANGLE_STRIP
        vals = np.frombuffer(fbo.read(components=4, dtype='f4'), dtype='f4')[::4]
    finally:
        for obj in (fbo, tex, vao, vbo, prog):
            obj.release()
    assert len(np.unique(vals)) > 3000, f'{path}: {len(np.unique(vals))} distinct values'


# --------------------------------------------------------- Hacker Terminal 2

def test_hacker_terminal_2_draws_glyphs(gl, monkeypatch):
    """Before the fix every cell was solid white: ~100 % of the text area lit."""
    fx = _make(gl, _sym('effects-tech/hacker_terminal_v2.py', 'HackerTerminal2'), monkeypatch)
    try:
        fx.update(1 / 60, AudioData())
        img = _render(gl, fx)
    finally:
        fx.destroy()
    lit = (img.max(-1) > 60).mean()
    assert 0.02 < lit < 0.4, f'lit fraction {lit:.3f}'
    # Glyph strokes: many short horizontal on/off runs, not solid cells.
    on = img.max(-1) > 60
    per_row = np.count_nonzero(on[:, 1:] != on[:, :-1]) / H
    assert per_row > 10, f'{per_row:.1f} on/off transitions per row'


# ------------------------------------------------------------------ Tron Grid

_TRON_PROBE = """
uniform float iProbeT0;
uniform float iProbeStep;
void main() {
    float t = iProbeT0 + (floor(gl_FragCoord.y) * 4096.0 + floor(gl_FragCoord.x)) * iProbeStep;
    fragColor = vec4(sceneDist(cameraPos(t, iBeat * 0.04)), 0.0, 0.0, 1.0);
}
"""


def test_tron_grid_camera_never_enters_a_cube(gl):
    """Over 5,000 s of flight (worst-case beat size) the camera stays outside.

    Probes the effect's own sceneDist() at its own cameraPos(); before the fix
    the camera sat inside a cube for a few percent of its flight.
    """
    ctx, _ = gl
    src = _sym('effects-tech/tron_grid.py', '_FRAG')
    src = src.replace('void main()', 'void effectMain()') + _TRON_PROBE
    prog = ctx.program(
        vertex_shader='#version 330\nin vec2 in_vert;\nvoid main(){gl_Position=vec4(in_vert,0.0,1.0);}',
        fragment_shader=src)
    vbo = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype='f4').tobytes())
    vao = ctx.vertex_array(prog, [(vbo, '2f', 'in_vert')])
    tex = ctx.texture((4096, 64), 4, dtype='f4')
    fbo = ctx.framebuffer([tex])
    try:
        prog['iBeat'].value = 1.0
        prog['iProbeT0'].value = 0.0
        prog['iProbeStep'].value = 5000.0 / (4096 * 64)
        fbo.use()
        ctx.viewport = (0, 0, 4096, 64)
        vao.render(5)
        dist = np.frombuffer(fbo.read(components=4, dtype='f4'), dtype='f4')[::4]
    finally:
        for obj in (fbo, tex, vao, vbo, prog):
            obj.release()
    assert dist.min() > 0.5, f'camera came within {dist.min():.3f} of a cube'


# ------------------------------------------------------------- Class A (E3)

def _wobble(i: int) -> AudioData:
    a = AudioData()
    a.bass_n = 0.5 + (0.01 if i % 2 else -0.01)
    a.mid_n = 0.4 + (0.01 if i % 3 else -0.01)
    a.treble_n = 0.3 + (0.01 if i % 2 else -0.01)
    return a


def _mean_step(gl, fx, audio_fn, n=8):
    prev, steps = None, []
    for i in range(n):
        fx.update(1 / 60, audio_fn(i))
        img = _render(gl, fx).astype(np.int16)
        if prev is not None:
            steps.append(float(np.abs(img - prev).mean()))
        prev = img
    return float(np.mean(steps))


@pytest.mark.parametrize(('path', 'name'), [
    ('effects-tech/hacker_terminal.py', 'HackerTerminal'),
    ('effects-tech/cyber_war.py', 'CyberWar'),
])
def test_audio_wobble_does_not_scramble(gl, monkeypatch, path, name):
    cls = _sym(path, name)
    steady = _make(gl, cls, monkeypatch)
    wobbly = _make(gl, cls, monkeypatch)
    try:
        for fx in (steady, wobbly):
            fx.time = 6003.7
        s = _mean_step(gl, steady, lambda i: _wobble(0))
        w = _mean_step(gl, wobbly, _wobble)
    finally:
        steady.destroy()
        wobbly.destroy()
    # Before the fix: Hacker Terminal 1.36x, Cyber War well over 1.5x.
    assert w < 1.15 * s + 0.05, f'{name}: wobbling step {w:.3f} vs steady {s:.3f}'


# ------------------------------------------------------------------ Van Gogh

def _cross_ratio(gl, fx, boundary: float) -> float:
    for _ in range(5):
        fx.update(1 / 60, AudioData())
    fx.time = boundary + 0.5
    fx.update(1 / 60, AudioData())
    prev = _render(gl, fx).astype(np.int16)
    steps = []
    for _ in range(3):
        fx.update(1 / 60, AudioData())
        cur = _render(gl, fx).astype(np.int16)
        steps.append(float(np.abs(cur - prev).mean()))
        prev = cur
    fx.time = boundary - 1.5 / 60
    fx.update(1 / 60, AudioData())
    a = _render(gl, fx).astype(np.int16)
    fx.update(1 / 60, AudioData())
    b = _render(gl, fx).astype(np.int16)
    return float(np.abs(b - a).mean()) / max(float(np.mean(steps)), 1e-3)


@pytest.mark.parametrize('boundary', [1024.0 / 1.1, 5120.0 / 1.1])
def test_van_gogh_canvas_wrap_does_not_jump(gl, monkeypatch, boundary):
    """At speed 1 the canvas clock is iTime * 1.1.  Before: 3.8x at 1024."""
    fx = _make(gl, _sym('effects-retro/van_gogh.py', 'VanGogh'), monkeypatch)
    try:
        ratio = _cross_ratio(gl, fx, boundary)
    finally:
        fx.destroy()
    assert ratio < 1.6, f'{ratio:.1f}x a normal step'


def test_van_gogh_stars_move_smoothly_through_a_flow_retarget(gl, monkeypatch):
    fx = _make(gl, _sym('effects-retro/van_gogh.py', 'VanGogh'), monkeypatch)
    try:
        fx.time = 6003.7
        fx.update(1 / 60, AudioData())
        _render(gl, fx)
        before = float(fx._prog['iStarDrift'].value)
        fx._flow = min(1.0, fx._flow + 0.3)      # what a retarget blends toward
        fx._target_flow = fx._flow
        fx.update(1 / 60, AudioData())
        _render(gl, fx)
        after = float(fx._prog['iStarDrift'].value)
    finally:
        fx.destroy()
    step = (after - before) % 128.0
    assert step < 0.05, f'star field moved {step:.2f} in one frame'


# --------------------------------------------------------------- Fractal Zoom

def _block_width(img: np.ndarray) -> float:
    runs = []
    for y in range(0, H, 9):
        r = img[y].astype(np.int16)
        bright = r.min(-1) > 120                  # escaped pixels, not the nebula
        pair = bright[1:] & bright[:-1]
        if pair.sum() < 30:
            continue
        same = np.all(r[1:] == r[:-1], axis=-1) & pair
        runs.append(pair.sum() / max(pair.sum() - same.sum(), 1))
    return float(np.mean(runs))


def test_fractal_zoom_stays_sharp_at_depth(gl, monkeypatch):
    """Before: 38 px blocks at zoom 3.2e6 at 1080p (about 9 px at this size)."""
    fx = _make(gl, _sym('effects-retro/fractal_zoom.py', 'FractalZoom'), monkeypatch, seed=31)
    try:
        fx.update(1 / 60, AudioData())
        fx._cx, fx._cy = -0.74543, 0.11301
        fx._drift_x = fx._drift_y = fx._target_drift_x = fx._target_drift_y = 0.0
        fx._zoom_ceiling = 1e9
        fx._zoom = 1e3
        fx._build_reference()
        assert not fx._perturb               # shallow: the original float32 loop
        fx._zoom = 3.2e6
        fx._build_reference()
        assert fx._perturb
        width = _block_width(_render(gl, fx))
    finally:
        fx.destroy()
    assert width < 1.6, f'mean block width {width:.1f} px'
