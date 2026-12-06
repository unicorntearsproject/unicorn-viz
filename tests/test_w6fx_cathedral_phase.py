"""effects-immersive P2-1 remainder (2026-11-26 effects audit): Cathedral of Bass.

The flight term ``iTime * (1.2 + iSpeed)`` is kept continuous by core's
``apply_speed`` (SPEED_TIME_BIAS / SCALE = 1.2 / 1.0), but that rescales
``effect.time``, so the god rays, corridor twist and room shake -- which used
plain ``iTime`` -- stepped on every speed change.  They now run on ``iPhase``,
a clock integrated in ``update()`` at 1 s/s that the rescale leaves alone.
At a constant speed the phase equals ``self.time``, so the picture is what it
was (HEAD vs this change at a pinned seed: byte-identical frames).

Offscreen only (EGL); the GL tests skip when no context is available.
"""
from __future__ import annotations

import types

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData, apply_speed

W, H = 256, 144
DT = 1.0 / 60.0


def _cls():
    try:
        return load_dropin_symbol('effects-immersive/cathedral_of_bass.py',
                                  'CathedralOfBass')
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'effects-immersive unavailable: {exc}')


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


def _make(gl, monkeypatch, seed=1234):
    ctx, _ = gl
    monkeypatch.setattr(np.random, 'SeedSequence',
                        lambda *a, **k: types.SimpleNamespace(entropy=seed))
    try:
        return _cls()(ctx, W, H, {})
    finally:
        monkeypatch.undo()


def _frame(gl, fx, dt, audio) -> np.ndarray:
    ctx, fbo = gl
    fx.update(dt, audio)
    fbo.use()
    ctx.viewport = (0, 0, W, H)
    fbo.clear(0.0, 0.0, 0.0, 1.0)
    fx.render()
    return np.frombuffer(fbo.read(components=3), dtype=np.uint8).astype(np.int16)


def _audio() -> AudioData:
    audio = AudioData()
    # Treble lights the god rays and bass keeps the shake engaged, so every
    # term that used plain iTime is on screen.
    audio.bass_n, audio.mid_n, audio.treble_n = 0.6, 0.3, 0.8
    return audio


@pytest.mark.parametrize('start', [2.5, 0.5, 1.0])
def test_speed_change_does_not_step_the_picture(gl, monkeypatch, start):
    """Across a speed change with no time passing, the frame barely moves.

    Before the fix the rays, twist and shake jumped to an unrelated moment:
    the step was many times a normal frame's.  Now it is only float rounding
    of the (continuous) flight term.
    """
    fx = _make(gl, monkeypatch)
    try:
        audio = _audio()
        apply_speed(fx, start, continuous=False)
        a = _frame(gl, fx, DT, audio)
        b = _frame(gl, fx, DT, audio)
        normal = float(np.abs(b - a).mean())
        apply_speed(fx, start * 1.3)
        c = _frame(gl, fx, 0.0, audio)
        jump = float(np.abs(c - b).mean())
        assert normal > 0.5, 'static picture: the comparison would prove nothing'
        assert jump < 0.25 * normal, f'step {jump:.2f} vs normal frame {normal:.2f}'
    finally:
        fx.destroy()


def test_phase_runs_at_one_second_per_second_at_any_speed(gl, monkeypatch):
    """The phase ticks with dt alone and ignores apply_speed's time rescale,
    so at a constant speed the motion rate is what plain iTime gave."""
    fx = _make(gl, monkeypatch)
    try:
        assert fx._phase == fx.time
        audio = _audio()
        for speed in (1.0, 3.0, 0.2):
            apply_speed(fx, speed)
            before = fx._phase
            for _ in range(30):
                fx.update(DT, audio)
            assert fx._phase - before == pytest.approx(30 * DT, abs=1e-9)
    finally:
        fx.destroy()
