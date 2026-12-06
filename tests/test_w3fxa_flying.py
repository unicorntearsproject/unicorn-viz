"""effects-flying bug fixes from the 2026-11-26 effects audit (P2-5, P2-6,
P2-7, P2-8, P2-9) and the 2026-09-30 effects audit (E4).

Offscreen only (standalone GL context); skips where none can be created.
"""
from __future__ import annotations

import math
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


def _make(ctx, name: str, seed: int, w: int = W, h: int = H, cfg=None):
    rel = {
        'AsteroidRun': 'asteroid_run.py', 'BassHammer': 'bass_hammer.py',
        'CanyonRun': 'canyon_run.py', 'CloudSurfer': 'cloud_surfer.py',
        'NebulaDrift': 'nebula_drift.py', 'PortalFlight': 'portal_flight.py',
        'SpaceDance': 'space_dance.py', 'WarpDrive': 'warp_drive.py',
        'WingsuitDive': 'wingsuit_dive.py',
    }[name]
    cls = load_dropin_symbol(f'effects-flying/{rel}', name)
    with mock.patch.object(np.random, 'SeedSequence',
                           lambda *a, **k: types.SimpleNamespace(entropy=seed)):
        return cls(ctx, w, h, dict(cfg or {}))


def _fbo(ctx, w: int = W, h: int = H):
    return ctx.framebuffer([ctx.texture((w, h), 4)], ctx.depth_renderbuffer((w, h)))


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


def _spikes(steps: list[float]) -> float:
    """Worst one-frame spike: each step against the median of its +-5 neighbors."""
    s = np.asarray(steps)
    worst = 0.0
    for i in range(len(s)):
        nb = np.concatenate([s[max(0, i - 5):i], s[i + 1:i + 6]])
        worst = max(worst, float(s[i]) / max(float(np.median(nb)), 1e-6))
    return worst


def _run_steps(ctx, e, f, frames: int) -> list[float]:
    prev, steps = None, []
    for _ in range(frames):
        e.update(1 / 60, _steady(0.5))
        cur = _grab(ctx, e, f)
        if prev is not None:
            steps.append(_step(cur, prev))
        prev = cur
    return steps


# ── P2-5: Canyon Run stays inside the canyon ──────────────────────────────────

def test_canyon_run_ship_stays_between_the_walls(ctx) -> None:
    """Before: outside the walls (a flat rock-filled frame) on 2.7% of frames
    with moderate mids and 13.7% with loud ones."""
    e = _make(ctx, 'CanyonRun', seed=9, w=160, h=90)
    f = _fbo(ctx, 160, 90)
    outside = 0
    for _ in range(60 * 120):
        e.update(1 / 60, _steady(1.0))
        f.use()
        e.render()
        outside += not (e._tbl_wall[0, 0] < 0.0 < e._tbl_wall[0, 1])
    assert outside == 0
    e.destroy()


# ── P2-6: Nebula Drift ────────────────────────────────────────────────────────

def test_nebula_drift_wrap_does_not_replace_the_nebula(ctx) -> None:
    """Before: the % 100 wrap replaced the picture in one frame (81x a step)."""
    e = _make(ctx, 'NebulaDrift', seed=8)
    f = _fbo(ctx)
    e._drift = 99.98
    assert _spikes(_run_steps(ctx, e, f, 90)) < 4.0
    e.destroy()


def test_nebula_drift_stars_stay_in_frame(ctx) -> None:
    """Before: star y never wrapped; 0.6 of 7 stars left in frame at 10 min."""
    counts = []
    for seed in range(6):
        e = _make(ctx, 'NebulaDrift', seed=seed, w=64, h=36)
        for _ in range(60 * 600):
            e.update(1 / 60, _steady(0.5))
        counts.append(int((np.abs(e._stars[:, 1]) < 0.5).sum()))
        e.destroy()
    assert float(np.mean(counts)) >= 4.5


# ── P2-7 / P2-9: Space Dance ──────────────────────────────────────────────────

def test_space_dance_layers_do_not_pop(ctx) -> None:
    """Before: a layer vanished at full brightness every 3-4 s (211x a step)."""
    e = _make(ctx, 'SpaceDance', seed=8)
    f = _fbo(ctx)
    assert _spikes(_run_steps(ctx, e, f, 60 * 20)) < 4.0
    e.destroy()


# ── P2-8: Portal Flight stays under 3 flashes a second ────────────────────────

@pytest.mark.parametrize('speed', [2.0, 4.0])
def test_portal_flight_flash_rate_is_capped(ctx, speed) -> None:
    """Before: 3.9 flashes/s at speed 2 and 7.2 at speed 4."""
    e = _make(ctx, 'PortalFlight', seed=6, w=160, h=90, cfg={'speed': speed})
    f = _fbo(ctx, 160, 90)
    prev, onsets, secs = None, 0, 10
    for i in range(60 * secs):
        a = _steady(0.5)
        a.beat = 1.0 if i % 28 == 0 else 0.0
        e.update(1 / 60, a)
        m = float(_grab(ctx, e, f).mean())
        if prev is not None and m - prev > 20.0:
            onsets += 1
        prev = m
    assert onsets / secs < 3.0
    e.destroy()


# ── P2-9 / E4: wraps land on whole periods of what consumes them ──────────────

@pytest.mark.parametrize(('name', 'attr', 'period'), [
    ('WarpDrive', '_warp', 10240.0),
    ('AsteroidRun', '_travel', 5120.0 / 1.1),
    ('CanyonRun', '_travel', 512.0 / 2.6),
    ('WingsuitDive', '_travel', 512.0 / 2.6),
    ('SpaceDance', '_depth', 288.0),
])
def test_cpu_phase_wrap_is_seamless(ctx, name, attr, period) -> None:
    """The picture one wrap period apart is the picture, not a new one."""
    e = _make(ctx, name, seed=8)
    f = _fbo(ctx)
    for _ in range(10):
        e.update(1 / 60, _steady(0.5))

    def at(v: float) -> np.ndarray:
        setattr(e, attr, v)
        return _grab(ctx, e, f)

    step = _step(at(3.0), at(3.02))
    assert _step(at(3.0), at(3.0 + period)) < 0.25 * max(step, 0.04)
    e.destroy()


@pytest.mark.parametrize(('name', 'attr', 'below'), [
    ('WarpDrive', '_warp', 99.97),          # 12.4x before
    ('BassHammer', '_flight', 999.98),      # 6.8x before
    ('BassHammer', '_flight', 247.99),      # the shader's own mod(iFlight, 248)
])
def test_no_jump_at_the_old_cpu_wrap(ctx, name, attr, below) -> None:
    e = _make(ctx, name, seed=8)
    f = _fbo(ctx)
    setattr(e, attr, below)
    assert _spikes(_run_steps(ctx, e, f, 90)) < 4.0
    e.destroy()


def test_cloud_surfer_carve_and_altitude_do_not_jump(ctx) -> None:
    """The run is unwrapped on the CPU now; at the old 400 wrap the altitude
    (sin(run * 0.013)) jumped by up to 0.2."""
    e = _make(ctx, 'CloudSurfer', seed=8)
    e._run = 399.80     # the first update lands below 400, the second crosses it
    alts = []
    for _ in range(30):
        e.update(1 / 60, _steady(0.5))
        alts.append(e._alt)
    assert float(np.max(np.abs(np.diff(alts)))) < 0.01
    e.destroy()


def _time_step(ctx, e, f, t: float) -> float:
    e.time = t - 1 / 120
    a = _grab(ctx, e, f)
    e.time = t + 1 / 120
    return _step(a, _grab(ctx, e, f))


@pytest.mark.parametrize('name', ['AsteroidRun', 'CloudSurfer', 'NebulaDrift',
                                  'PortalFlight', 'WarpDrive'])
def test_no_jump_at_the_old_600_second_shader_wrap(ctx, name) -> None:
    """mod(iTime, 600) jumped these 24x-2100x a normal step."""
    e = _make(ctx, name, seed=5)
    f = _fbo(ctx)
    for _ in range(30):
        e.update(1 / 60, _steady(0.4))
    normal = float(np.median([_time_step(ctx, e, f, t)
                              for t in (1234.5, 2345.6, 3456.7, 4567.8)]))
    for t in (600.0, 1200.0):
        assert _time_step(ctx, e, f, t) < 3.0 * max(normal, 0.05)
    e.destroy()


def test_wingsuit_cloud_shadows_do_not_jump_at_600_s(ctx) -> None:
    e = _make(ctx, 'WingsuitDive', seed=5)
    f = _fbo(ctx)
    for _ in range(30):
        e.update(1 / 60, _steady(0.4))
    assert _time_step(ctx, e, f, 600.0) < 0.05
    e.destroy()


def test_bass_hammer_reduction_keeps_each_gate(ctx) -> None:
    """Whole gate cycles are folded into iGateBase, so the reduction itself is
    invisible: crossing a cycle boundary is an ordinary frame."""
    e = _make(ctx, 'BassHammer', seed=8)
    f = _fbo(ctx)
    cycle = 0.62 * 9.0

    def at(v: float) -> np.ndarray:
        e._flight = v
        return _grab(ctx, e, f)

    step = _step(at(cycle * 37 - 0.03), at(cycle * 37 - 0.01))
    assert _step(at(cycle * 37 - 0.01), at(cycle * 37 + 0.01)) < 2.0 * max(step, 0.05)
    assert math.isfinite(e._flight)
    e.destroy()
