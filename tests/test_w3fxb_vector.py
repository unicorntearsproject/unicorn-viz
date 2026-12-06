"""effects-vector regressions from the 2026-09-30 / 2026-11-26 effects audits.

- P2-10: 3D Cube and Vector multiplied a transposed projection by row-major
  model matrices: half the cube's corners fell behind the camera (no cube),
  and a third of Vector's wire vertices did.
- E3 / P2-14: Vector's racer beads and Laser Tunnel's rings multiplied the
  ever-growing clock by a per-frame audio value, so they scrambled under music.
- E2 / P3-15: Vector's sparkle hash collapsed in float32.
- E4 / P3-25: Disco Ball wrapped its spin and camera phases at 1000.

Offscreen only (EGL); the GL tests skip when no context is available.
"""
from __future__ import annotations

import math
import types

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData

W, H = 320, 180


def _sym(file: str, name: str):
    try:
        return load_dropin_symbol(f'effects-vector/{file}', name)
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'effects-vector unavailable: {exc}')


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


def _make(gl, cls, monkeypatch, cfg=None, seed=99):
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


class _Recorder:
    """Stands in for an effect's program, recording uniform matrix uploads."""

    def __init__(self, prog) -> None:
        self._prog = prog
        self.mats: list[np.ndarray] = []
        self.scales: list[float] = []

    def __getitem__(self, key):
        real = self._prog[key]
        rec = self

        class _U:
            def write(self, data: bytes) -> None:
                if key == 'uMVP':
                    # GL reads column-major: this is the matrix GL applies.
                    rec.mats.append(np.frombuffer(data, dtype='f4').reshape(4, 4).T)
                real.write(data)

            @property
            def value(self):
                return real.value

            @value.setter
            def value(self, v) -> None:
                if key == 'uScale':
                    rec.scales.append(float(v))
                real.value = v

        return _U()

    def __getattr__(self, name):
        return getattr(self._prog, name)


_CUBE_CORNERS = np.array([[x, y, z, 1.0] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])


def test_cube_is_in_front_of_the_camera_and_on_screen(gl, monkeypatch):
    fx = _make(gl, _sym('cube_3d.py', 'Cube3D'), monkeypatch)
    rec = _Recorder(fx._prog)
    fx._prog = rec
    rng = np.random.default_rng(3)
    try:
        fx.update(1 / 60, AudioData())
        cover, masks = [], []
        for _ in range(40):
            fx._rx, fx._ry = rng.uniform(0.0, math.tau, 2)
            img = _render(gl, fx)
            clip = _CUBE_CORNERS @ rec.mats[-1].T
            assert (clip[:, 3] > 0.0).all(), 'cube corner behind the camera'
            ndc = clip[:, :3] / clip[:, 3:4]
            # Sized to fill the frame: a corner turned toward the camera
            # projects to at most f * sqrt(3) / (4.5 - sqrt(3)) ~ 1.72.
            assert (np.abs(ndc[:, :2]) < 1.8).all(), 'cube corner far off screen'
            centre = np.array([0.0, 0.0, 0.0, 1.0]) @ rec.mats[-1].T
            assert np.abs(centre[:2] / centre[3]).max() < 1e-3, 'cube not centred'
            lit = img.max(-1) > 8
            cover.append(lit.mean())
            masks.append(lit)
    finally:
        fx._prog = rec._prog
        fx.destroy()
    cover = np.array(cover)
    # Before the fix: 1.4 % to 100 % of the frame; a solid cube is steady.
    assert cover.min() > 0.2 and cover.max() < 0.7, cover
    # The silhouette turns with the cube.
    assert np.mean(masks[0] ^ masks[1]) > 0.01


def test_vector_wireframes_are_in_front_of_the_camera(gl, monkeypatch):
    shapes = _sym('vector.py', '_SHAPES')
    fx = _make(gl, _sym('vector.py', 'Vector'), monkeypatch)
    rec = _Recorder(fx._prog)
    fx._prog = rec
    try:
        for _ in range(30):
            fx.update(1 / 60, AudioData())
            rec.mats.clear()
            rec.scales.clear()
            _render(gl, fx)
            assert len(rec.mats) == len(shapes)
            for (fn, _col, _s), mat, scale in zip(shapes, rec.mats, rec.scales):
                edges = fn().reshape(-1, 3) * scale
                pts = np.hstack([edges, np.ones((len(edges), 1))])
                w = (pts @ mat.T)[:, 3]
                assert (w > 0.1).all(), 'wire vertex behind the camera'
    finally:
        fx._prog = rec._prog
        fx.destroy()


def _wobble(i: int) -> AudioData:
    a = AudioData()
    a.bass_n = 0.5 + (0.01 if i % 2 else -0.01)
    a.mid_n = 0.4 + (0.01 if i % 3 else -0.01)
    a.treble_n = 0.3
    return a


def test_vector_racers_run_smoothly_under_wobbling_bass(gl, monkeypatch):
    fx = _make(gl, _sym('vector.py', 'Vector'), monkeypatch)
    try:
        # Not a round number: at t = 5000 a 0.02 bass swing moves the old
        # time-multiplied phase by exactly 40 laps, which hides the scramble.
        fx.time = 5003.7
        prev = None
        for i in range(60):
            fx.update(1 / 60, _wobble(i))
            _render(gl, fx)
            pos = float(fx._prog['uRacerPos'].value)
            if prev is not None:
                d = abs(pos - prev)
                d = min(d, 1.0 - d)
                # Fastest bead rate is < 1 lap/s: under 0.02 laps a frame.
                assert d < 0.02, f'racer moved {d:.3f} laps in one frame'
            prev = pos
    finally:
        fx.destroy()


def test_vector_sparkle_hash_is_bounded():
    src = _sym('vector.py', '_FRAG')
    body = src.split('float hash(vec2 p) {', 1)[1].split('}', 1)[0]
    assert 'mod(p, 512.0)' in body


def _mean_step(gl, fx, audio_fn, n=8):
    prev = None
    steps = []
    for i in range(n):
        fx.update(1 / 60, audio_fn(i))
        img = _render(gl, fx).astype(np.int16)
        if prev is not None:
            steps.append(float(np.abs(img - prev).mean()))
        prev = img
    return float(np.mean(steps))


def test_laser_tunnel_does_not_scramble_under_wobbling_audio(gl, monkeypatch):
    """A +-0.01 audio wobble must not change the per-frame step much.

    Before the fix a 0.01 bass change at t = 6,000 gave a frame step of 12.6
    against 2.2 with steady audio.
    """
    cls = _sym('laser_tunnel.py', 'LaserTunnel')
    steady = _make(gl, cls, monkeypatch, {'warp_enabled': False})
    wobbly = _make(gl, cls, monkeypatch, {'warp_enabled': False})
    try:
        for fx in (steady, wobbly):
            fx.time = 6000.0
        s = _mean_step(gl, steady, lambda i: _wobble(0))
        w = _mean_step(gl, wobbly, _wobble)
    finally:
        steady.destroy()
        wobbly.destroy()
    assert w < 1.5 * s, f'wobbling audio step {w:.2f} vs steady {s:.2f}'


def test_laser_tunnel_phases_survive_non_finite_audio(gl, monkeypatch):
    fx = _make(gl, _sym('laser_tunnel.py', 'LaserTunnel'), monkeypatch)
    try:
        bad = AudioData()
        bad.bass_n = float('inf')
        bad.mid_n = float('nan')
        fx.update(1 / 60, bad)
        fx.update(1 / 60, AudioData())
        assert math.isfinite(fx._flight) and math.isfinite(fx._hue_phase)
    finally:
        fx.destroy()


def _cross_ratio(gl, fx, attr: str, boundary: float) -> float:
    for _ in range(5):
        fx.update(1 / 60, AudioData())
    setattr(fx, attr, boundary * 0.5)
    v0 = getattr(fx, attr)
    fx.update(1 / 60, AudioData())
    prev = _render(gl, fx).astype(np.int16)
    adv = getattr(fx, attr) - v0
    steps = []
    for _ in range(3):
        fx.update(1 / 60, AudioData())
        cur = _render(gl, fx).astype(np.int16)
        steps.append(float(np.abs(cur - prev).mean()))
        prev = cur
    setattr(fx, attr, boundary - 1.5 * adv)
    fx.update(1 / 60, AudioData())
    a = _render(gl, fx).astype(np.int16)
    fx.update(1 / 60, AudioData())
    b = _render(gl, fx).astype(np.int16)
    return float(np.abs(b - a).mean()) / max(float(np.mean(steps)), 1e-3)


@pytest.mark.parametrize('attr', ['_spin', '_cam'])
@pytest.mark.parametrize('boundary', [1000.0, 200.0 * math.pi])
def test_disco_ball_phase_wraps_do_not_jump(gl, monkeypatch, attr, boundary):
    """Before the fix the 1000 wraps jumped 3.3-3.5x a normal frame step."""
    fx = _make(gl, _sym('disco_ball.py', 'DiscoBall'), monkeypatch)
    try:
        ratio = _cross_ratio(gl, fx, attr, boundary)
    finally:
        fx.destroy()
    assert ratio < 1.6, f'{attr} at {boundary:.1f}: {ratio:.1f}x'
