"""effects-rollercoast regressions from the 2026-11-26 effects audit.

- P2-2: every ride failed to construct at any non-default ``march_steps``
  (the shader's table uniforms were hard-coded to the default size).
- P2-9: the shader clock wrapped at 300 s and Mine Train's rock scroll at
  100, neither a period of what consumes them, so the picture jumped.
- P2-4: Corkscrew rolled about the world Z axis, not the direction of travel,
  so its first inversion snapped or failed to complete a turn.

Offscreen only (EGL); the GL tests skip when no context is available.
"""
from __future__ import annotations

import types

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData

RIDES = [
    ('first_drop.py', 'FirstDrop'),
    ('corkscrew.py', 'Corkscrew'),
    ('coaster_cam.py', 'CoasterCam'),
    ('log_flume.py', 'LogFlume'),
    ('mine_train.py', 'MineTrain'),
    ('night_coaster.py', 'NightCoaster'),
]
W, H = 320, 180


def _ride(file: str, name: str):
    try:
        return load_dropin_symbol(f'effects-rollercoast/{file}', name)
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'effects-rollercoast unavailable: {exc}')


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


def _make(gl, cls, monkeypatch, cfg=None, seed=4242):
    ctx, _ = gl
    monkeypatch.setattr(np.random, 'SeedSequence',
                        lambda *a, **k: types.SimpleNamespace(entropy=seed))
    try:
        return cls(ctx, W, H, dict(cfg or {}))
    finally:
        monkeypatch.undo()


def _frame(gl, fx, dt=1.0 / 60.0):
    ctx, fbo = gl
    fx.update(dt, AudioData())
    fbo.use()
    ctx.viewport = (0, 0, W, H)
    fbo.clear(0.0, 0.0, 0.0, 1.0)
    fx.render()
    return np.frombuffer(fbo.read(components=3), dtype=np.uint8).astype(np.int16)


@pytest.mark.parametrize('steps', [12, 24, 96])
@pytest.mark.parametrize(('file', 'name'), RIDES)
def test_ride_constructs_and_renders_at_any_march_steps(gl, monkeypatch, file, name, steps):
    ctx, _ = gl
    fx = _make(gl, _ride(file, name), monkeypatch, {'march_steps': steps})
    try:
        assert fx._steps == steps
        img = _frame(gl, fx)
        assert ctx.error == 'GL_NO_ERROR'
        assert img.max() > 0
    finally:
        fx.destroy()


def _step_ratio(gl, fx, attr: str, boundary: float, per_frame: float) -> float:
    """Frame step across ``boundary`` of ``attr`` over a normal frame step."""
    for _ in range(5):
        _frame(gl, fx)
    setattr(fx, attr, boundary + 0.5)
    prev = _frame(gl, fx)
    normal = []
    for _ in range(3):
        cur = _frame(gl, fx)
        normal.append(float(np.abs(cur - prev).mean()))
        prev = cur
    setattr(fx, attr, boundary - 1.5 * per_frame)
    a = _frame(gl, fx)          # just before the boundary
    b = _frame(gl, fx)          # just after
    return float(np.abs(b - a).mean()) / max(float(np.mean(normal)), 1e-3)


#: Before the fix the step across the 300 s clock wrap was 2.2-3.9x a normal
#: step; continuous motion measures about 0.8-1.2x.
MAX_RATIO = 1.6


@pytest.mark.parametrize('boundary', [3000.0, 1000.0 * np.pi])
@pytest.mark.parametrize(('file', 'name'), RIDES)
def test_ride_clock_wrap_does_not_jump(gl, monkeypatch, file, name, boundary):
    fx = _make(gl, _ride(file, name), monkeypatch)
    try:
        ratio = _step_ratio(gl, fx, 'time', boundary, 1.0 / 60.0)
    finally:
        fx.destroy()
    assert ratio < MAX_RATIO, f'{name} at t={boundary:.1f}: {ratio:.1f}x a normal step'


def test_log_flume_second_clock_wrap_does_not_jump(gl, monkeypatch):
    fx = _make(gl, _ride('log_flume.py', 'LogFlume'), monkeypatch)
    try:
        ratio = _step_ratio(gl, fx, 'time', 5120.0, 1.0 / 60.0)
    finally:
        fx.destroy()
    assert ratio < MAX_RATIO


def test_mine_train_rock_scroll_wrap_does_not_jump(gl, monkeypatch):
    cls = _ride('mine_train.py', 'MineTrain')
    wrap = float(load_dropin_symbol('effects-rollercoast/mine_train.py', 'FLOW_WRAP'))
    # Both rock-noise offsets land on the hash period (512 cells) at the wrap.
    for rate in (0.9, 2.7):
        assert (rate * wrap / 512.0) == pytest.approx(round(rate * wrap / 512.0), abs=1e-9)
    fx = _make(gl, cls, monkeypatch)
    try:
        for _ in range(5):
            _frame(gl, fx)
        # Measure the scroll rate, then cross the wrap between two frames.
        f0 = fx._flow
        _frame(gl, fx)
        per_frame = (fx._flow - f0) % wrap
        assert per_frame > 0.0
        fx._flow = wrap * 0.5
        prev = _frame(gl, fx)
        normal = []
        for _ in range(3):
            cur = _frame(gl, fx)
            normal.append(float(np.abs(cur - prev).mean()))
            prev = cur
        fx._flow = wrap - 1.5 * per_frame
        a = _frame(gl, fx)
        assert fx._flow > wrap * 0.5          # not wrapped yet
        b = _frame(gl, fx)
        assert fx._flow < wrap * 0.5          # wrapped between a and b
        ratio = float(np.abs(b - a).mean()) / max(float(np.mean(normal)), 1e-3)
    finally:
        fx.destroy()
    assert ratio < MAX_RATIO


# --------------------------------------------- Corkscrew roll (CPU, no GL)

def _corkscrew_module():
    try:
        return load_dropin_symbol('effects-rollercoast/corkscrew.py', 'track_frame').__globals__
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'effects-rollercoast unavailable: {exc}')


def test_corkscrew_first_inversion_is_a_full_smooth_roll():
    """Over 300 track seeds the rails turn once about the direction of travel.

    Before the fix 21 % of seeds netted under half a turn and the median peak
    roll rate was 0.74 rad/m (p90 3.6) against a designed ~0.08.
    """
    m = _corkscrew_module()
    unit, track_point, track_frame = m['_unit'], m['track_point'], m['track_frame']
    circuit = m['CIRCUIT']
    s = np.linspace(0.32 * circuit, 0.56 * circuit, 2000)
    for seed in np.linspace(0.0, 1.0, 300, endpoint=False):
        lat, _ = track_frame(s, seed)
        tan = unit(track_point(s + 1.5, seed) - track_point(s - 1.5, seed))
        lat0 = unit(np.cross(tan, np.array([0.0, 1.0, 0.0])))
        nrm0 = np.cross(lat0, tan)
        ang = np.unwrap(np.arctan2((lat * nrm0).sum(-1), (lat * lat0).sum(-1)))
        turns = abs(ang[-1] - ang[0]) / (2.0 * np.pi)
        peak = float(np.abs(np.diff(ang) / np.diff(s)).max())
        assert 0.9 < turns < 1.15, f'seed {seed:.3f}: {turns:.2f} turns'
        assert peak < 0.15, f'seed {seed:.3f}: peak roll rate {peak:.2f} rad/m'


def test_corkscrew_camera_rolls_with_the_rails(gl, monkeypatch):
    """The camera's up vector stays perpendicular to its forward vector."""
    fx = _make(gl, _ride('corkscrew.py', 'Corkscrew'), monkeypatch)
    try:
        circuit = 900.0
        for u in np.linspace(0.36, 0.52, 40):
            fx._travel = u * circuit
            fx._build_march()
            fx._upload_march()
            fwd = np.array(fx._prog['iCamFwd'].value)
            up = np.array(fx._prog['iCamUp'].value)
            right = np.array(fx._prog['iCamRight'].value)
            assert abs(float(fwd @ up)) < 1e-3
            assert abs(float(right @ up)) < 1e-3
            assert np.linalg.norm(up) == pytest.approx(1.0, abs=1e-3)
    finally:
        fx.destroy()
