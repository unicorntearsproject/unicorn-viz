"""effects-games bug fixes from the 2026-11-26 effects audit and the 2026-09-30
effects audit (P2-11, P2-12, P2-13, P2-14, P2-9; E3, E6).

Each test renders offscreen in a standalone GL context (no window) and skips
cleanly where none can be created.  Effects take their randomness from
``np.random.SeedSequence``, which is pinned per test so runs are repeatable.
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


def _make(ctx, rel: str, name: str, seed: int, w: int = W, h: int = H, cfg=None):
    cls = load_dropin_symbol(rel, name)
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


# ── P2-11: Super Mario's backdrop scrolls ─────────────────────────────────────

def test_super_mario_backdrop_scrolls_and_does_not_snap(ctx) -> None:
    """Before: frames whole tiles apart were bit-identical and the backdrop
    snapped back one tile at every tile boundary (4.7 vs 1.4 within a tile)."""
    e = _make(ctx, 'effects-games/super_mario.py', 'SuperMario', seed=1)
    f = _fbo(ctx)
    # A flat, empty world, so only the backdrop can differ between frames.
    e._bass = e._mid = e._treble = e._beat = e._punch = 0.0
    e._band[:] = 0
    e._tbl_band[:] = 0
    e._parts[:] = 0
    e._coins[:] = 0
    e._blocks, e._enemies, e._pipes = [], [], []
    e._ground = lambda tile: 2.0
    n = 90.0 * 3 + 20.0          # mid-biome: no crossfade, no flagpole

    def at(cam: float) -> np.ndarray:
        e._cam = cam
        e._hero_x = cam + e._CAM_LEAD
        return _grab(ctx, e, f)

    a = at(n + 0.5)
    assert _step(a, at(n + 1.5)) > 1.0
    assert _step(a, at(n + 7.5)) > 1.0
    within = _step(at(n + 0.90), at(n + 0.95))
    across = _step(at(n + 0.97), at(n + 1.02))
    assert across < within * 1.6
    e.destroy()


# ── P2-12: Mario Kart's sun and hills do not teleport once a lap ──────────────

def test_mario_kart_sky_is_continuous_across_the_heading_wrap(ctx) -> None:
    """Before: 21.2 per frame across the +-pi heading wrap against 0.36."""
    e = _make(ctx, 'effects-games/mario_kart.py', 'MarioKart', seed=3)
    f = _fbo(ctx)
    a = AudioData()
    sky = slice(int(H * 0.6), None)       # rows read bottom-up: the top band
    prev = _grab(ctx, e, f)[sky]
    normal, wraps = [], []
    for _ in range(60 * 35):              # a lap is ~31 s in silence
        h0 = e._heading
        e.update(1 / 60, a)
        cur = _grab(ctx, e, f)[sky]
        (wraps if abs(e._heading - h0) > 3.0 else normal).append(_step(cur, prev))
        prev = cur
    assert wraps, 'the run never crossed the heading wrap'
    assert max(wraps) < 4.0 * float(np.median(normal))
    e.destroy()


# ── P2-13: Breakout does not lock into a closed orbit ─────────────────────────

def test_breakout_keeps_hitting_bricks_under_constant_audio(ctx) -> None:
    """Seed 11 with constant audio went 1,492 s without a hit before the fix."""
    e = _make(ctx, 'effects-games/breakout.py', 'Breakout', seed=11)
    a = AudioData()
    last = t = worst = 0.0
    bricks = float(e._brick_state.sum())
    for _ in range(60 * 60 * 30):
        e.update(1 / 60, a)
        t += 1 / 60
        s = float(e._brick_state.sum())
        if s != bricks:
            worst, last, bricks = max(worst, t - last), t, s
    worst = max(worst, t - last)
    assert worst < 300.0
    e.destroy()


# ── E3 / P2-14: time x audio phases (Class A) ─────────────────────────────────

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


@pytest.mark.parametrize(('rel', 'name'), [
    ('effects-games/breakout.py', 'Breakout'),             # 5.2x before
    ('effects-games/missile_command.py', 'MissileCommand'),  # 11x before
])
def test_audio_wobble_does_not_scramble_late_in_the_clock(ctx, rel, name) -> None:
    """t * (k + audio) made the same wobble far more violent at t = 6000."""
    early = _wobble_step(ctx, rel, name, 0.0)
    late = _wobble_step(ctx, rel, name, 6000.0)
    assert late < early * 1.3


def test_galaga_warp_stars_hold_still_for_a_small_bass_change(ctx) -> None:
    """Before, the warp stars sat at t * (k + 0.35 * bass) * scale: at t = 6000
    a 0.01 bass change moved every star by hundreds of cells."""
    e = _make(ctx, 'effects-games/galaga.py', 'Galaga', seed=7)
    f = _fbo(ctx)
    for _ in range(10):
        e.update(1 / 60, _steady(0.5))
    e.time = 6000.0

    def at(bass: float) -> np.ndarray:
        e._bass = bass
        return _grab(ctx, e, f)

    base = at(0.50)
    assert _step(base, at(0.51)) < 0.25
    e.destroy()


def test_joust_wings_beat_at_a_sane_rate_late_in_the_clock(ctx) -> None:
    """Before: 21.7 wing flips a second in silence, 30.7 with music, at t=5000."""
    e = _make(ctx, 'effects-games/joust.py', 'Joust', seed=4)
    e.time = 5000.0
    r = np.random.default_rng(1)
    flips, prev = 0, None
    for _ in range(600):
        a = AudioData()
        a.bass_n = 0.6 + float(r.uniform(-0.1, 0.1))
        a.mid_n = 0.5 + float(r.uniform(-0.1, 0.1))
        e.update(1 / 60, a)
        w = e._player.wing
        if prev is not None and (w > 0) != (prev > 0):
            flips += 1
        prev = w
    # 5 + 8 (fresh flap) + 3 * mid rad/s tops out near 5 sign changes a second.
    assert flips / 10.0 < 6.0
    e.destroy()


@pytest.mark.parametrize(('rel', 'name', 'phase'), [
    ('breakout.py', 'Breakout', lambda e: e._phase),
    ('joust.py', 'Joust', lambda e: e._player.wing_ph),
    ('galaga.py', 'Galaga', lambda e: e._warp),
    ('missile_command.py', 'MissileCommand', lambda e: e._hue_drift),
])
def test_integrated_phases_skip_a_non_finite_audio_frame(ctx, rel, name, phase) -> None:
    """An integrated phase must not carry one NaN frame forever.

    (Breakout's and Joust's simulations themselves still take NaN audio into
    their state; that predates these phases and is not covered here.)
    """
    e = _make(ctx, f'effects-games/{rel}', name, seed=2)
    bad = _steady(0.5)
    bad.bass_n = bad.mid_n = bad.treble_n = float('nan')
    e.update(1 / 60, bad)
    for _ in range(5):
        e.update(1 / 60, _steady(0.5))
    assert np.isfinite(phase(e)).all()
    e.destroy()


# ── E6: Frogger draws every log it simulates ──────────────────────────────────

def test_frogger_draws_every_simulated_log(ctx) -> None:
    """Before: 41 of 200 activations simulated more logs than the shader drew."""
    f = _fbo(ctx, 160, 90)
    hidden = 0
    for seed in range(60):
        e = _make(ctx, 'effects-games/frogger.py', 'Frogger', seed=seed, w=160, h=90)
        e.update(1 / 60, _steady())
        f.use()
        e.render()
        hidden += len(e._logs) > int((e._tbl_log[:, 2] > 0).sum())
        e.destroy()
    assert hidden == 0


# ── P2-9: shader-time wraps ───────────────────────────────────────────────────

def _time_step(ctx, e, f, t: float) -> float:
    e.time = t - 1 / 120
    a = _grab(ctx, e, f)
    e.time = t + 1 / 120
    return _step(a, _grab(ctx, e, f))


@pytest.mark.parametrize(('rel', 'name'), [
    ('effects-games/frogger.py', 'Frogger'),    # 19.7x at 600 s before
    ('effects-games/qbert.py', 'QBert'),        # 31.9x at 600 s before
])
def test_no_jump_at_the_old_600_second_wrap(ctx, rel, name) -> None:
    e = _make(ctx, rel, name, seed=5)
    f = _fbo(ctx)
    for _ in range(30):
        e.update(1 / 60, _steady(0.4))
    normal = float(np.median([_time_step(ctx, e, f, t)
                              for t in (1234.5, 2345.6, 3456.7, 4567.8)]))
    for t in (600.0, 1200.0):
        assert _time_step(ctx, e, f, t) < 3.0 * max(normal, 0.05)
    e.destroy()


def test_frogger_new_time_reduction_is_seamless(ctx) -> None:
    """iTime is reduced mod 10*pi; the swell must repeat there exactly."""
    e = _make(ctx, 'effects-games/frogger.py', 'Frogger', seed=5)
    f = _fbo(ctx)
    e.update(1 / 60, _steady(0.4))
    normal = _time_step(ctx, e, f, 1234.5)
    assert _time_step(ctx, e, f, 10.0 * math.pi * 7) < 3.0 * max(normal, 0.05)
    e.destroy()
