"""Core audio effects: an audio level change speeds motion up, never jumps it.

Core audit 2026-11-25 P2-22 (09-30 P2-8, "Class A"): shader terms like
``iTime * (k + iBass * c)`` move the phase by ``iTime * c * delta``, and
``self.time`` starts anywhere in 0-10,000 s, so a 0.01 change in a level
moved the pattern by tens of cycles: the nebula, rain, swirl, pulse and
beat sweeps teleported on every level change.  The phases are now
integrated on the CPU in ``update()`` and passed as uniforms.

Rendered headless (standalone EGL, skipped without one) with a seeded
effect, at a small time step so normal motion per frame is small, then
one frame with a small change in the signal that drives the phase.
"""
from __future__ import annotations

import types

import numpy as np
import pytest

from unicornviz.effects.audio_spectrogram import AudioSpectrogram
from unicornviz.effects.audio_spectrum import AudioSpectrum
from unicornviz.effects.audio_tracks import AudioTracks
from unicornviz.effects.audio_waveforms import AudioWaveforms
from unicornviz.effects.base import AudioData

W, H = 320, 180
DT = 1.0 / 600.0       # normal motion per frame stays well under a pixel or two
WARMUP = 30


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


def _audio(**levels: float) -> AudioData:
    a = AudioData()
    for name in ('bass', 'mid', 'treble', 'bass_n', 'mid_n', 'treble_n'):
        setattr(a, name, 0.3)
    a.fft[:] = 0.3
    a.bands[:] = 0.3
    for name, value in levels.items():
        setattr(a, name, value)
    return a


def _make(gl, cls, monkeypatch):
    ctx, _ = gl
    monkeypatch.setattr(np.random, 'SeedSequence',
                        lambda *a, **k: types.SimpleNamespace(entropy=1234))
    fx = cls(ctx, W, H, {})
    monkeypatch.undo()
    # A beat may pick a new palette; that is a deliberate cut, not the bug.
    fx._choose_style = lambda: None
    return fx


def _draw(gl, fx) -> np.ndarray:
    ctx, fbo = gl
    fbo.use()
    ctx.viewport = (0, 0, W, H)
    fbo.clear(0.0, 0.0, 0.0, 1.0)
    fx.render()
    return np.frombuffer(fbo.read(components=3), dtype=np.uint8).astype(np.int16)


def _step_ratio(gl, fx, steady: AudioData, changed: AudioData) -> float:
    """Frame step across the change, relative to a steady frame step."""
    prev = None
    for _ in range(WARMUP):
        fx.update(DT, steady)
        prev = _draw(gl, fx)
    steps = []
    for _ in range(4):
        fx.update(DT, steady)
        cur = _draw(gl, fx)
        steps.append(float(np.abs(cur - prev).mean()))
        prev = cur
    fx.update(DT, changed)
    jump = float(np.abs(_draw(gl, fx) - prev).mean())
    return jump / max(float(np.mean(steps)), 1e-3)


@pytest.mark.parametrize(('cls', 'signal'), [
    (AudioSpectrum, 'bass'),           # nebula drift and rain heads
    (AudioWaveforms, 'mid_n'),         # backdrop swirl and wave pulse
])
def test_a_small_level_change_does_not_jump_the_picture(gl, cls, signal,
                                                        monkeypatch) -> None:
    fx = _make(gl, cls, monkeypatch)
    try:
        ratio = _step_ratio(gl, fx, _audio(**{signal: 0.30}), _audio(**{signal: 0.31}))
    finally:
        fx.destroy()
    # Measured: about 1-1.6x after the fix, 13-18x before.
    assert ratio < 4.0, f'{cls.__name__}: step across a 0.01 change is {ratio:.1f}x normal'


def _sweep_layer(gl, fx) -> np.ndarray:
    """The beat-sweep layer alone: the frame minus the same frame unbeaten."""
    beat = fx._beat
    lit = _draw(gl, fx)
    fx._beat = 0.0
    dark = _draw(gl, fx)
    fx._beat = beat
    return lit - dark


@pytest.mark.parametrize('cls', [AudioTracks, AudioSpectrogram])
def test_the_beat_sweep_moves_on_as_the_beat_decays(gl, cls, monkeypatch) -> None:
    """Held beat, then one frame of decay: the sweep must not teleport."""
    fx = _make(gl, cls, monkeypatch)
    try:
        held = _audio(beat=1.0)
        for _ in range(WARMUP):
            fx.update(DT, held)
        layers = []
        for _ in range(4):
            fx.update(DT, held)
            layers.append(_sweep_layer(gl, fx))
        fx.update(DT, _audio(beat=0.0))          # beat decays by DT * rate
        after = _sweep_layer(gl, fx)
    finally:
        fx.destroy()
    assert float(np.abs(layers[-1]).mean()) > 0.5, 'sweep layer should be visible'
    steady = float(np.mean([np.abs(b - a).mean() for a, b in zip(layers, layers[1:])]))
    ratio = float(np.abs(after - layers[-1]).mean()) / max(steady, 1e-3)
    # Measured: about 1.0-1.1x after the fix, 2.9-3.9x before.
    assert ratio < 1.8, f'{cls.__name__}: sweep layer step on decay is {ratio:.1f}x normal'
