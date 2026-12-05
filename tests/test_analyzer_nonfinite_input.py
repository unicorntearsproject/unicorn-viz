"""P2-4 (audit 2026-11-25): one NaN/Inf sample poisoned the analyzer for good.

A non-finite sample made ``energy`` NaN, so the ``energy <= 1e-5`` gates never
fired and ``_smoothed *= 0.75; += spectrum`` carried NaN forever: ``fft`` all
NaN (uploaded to shaders), bass/mid/treble stuck at 0.0, and the flux fields
feeding the Auto VJ detector NaN.  ``process()`` now zeroes non-finite samples
on entry, so the very next clean block is finite again.
"""
from __future__ import annotations

import numpy as np
import pytest

from unicornviz.audio.analyzer import Analyzer
from unicornviz.effects.base import AudioData

RATE = 48000
BLOCK = 1024
_FLUX_FIELDS = ('spectral_flux', 'bass_flux', 'mid_flux', 'complex_onset_flux')


def _block(i: int) -> np.ndarray:
    """Bass + treble tone with a kick-like level pulse every 4th block."""
    t = (np.arange(BLOCK) + i * BLOCK) / RATE
    amp = 0.6 if i % 4 == 0 else 0.15
    return (amp * np.sin(2 * np.pi * 80.0 * t)
            + 0.1 * np.sin(2 * np.pi * 1000.0 * t)
            + 0.05 * np.sin(2 * np.pi * 6000.0 * t)).astype(np.float32)


def _side(i: int) -> np.ndarray:
    return (0.5 * _block(i)).astype(np.float32)


def _scalar_fields(data: AudioData) -> dict[str, float]:
    return {
        name: float(getattr(data, name))
        for name in AudioData.__slots__
        if isinstance(getattr(data, name), (int, float))
    }


def _run(bad_value: float, bad_in_side: bool) -> tuple[Analyzer, AudioData, list]:
    an = Analyzer()
    out = AudioData()
    t = 0.0
    i = 0
    for _ in range(40):                     # warm up on clean audio
        an.process(_block(i), t=t, out=out, side=_side(i))
        i += 1
        t += BLOCK / RATE
    bad = _block(i)
    bad[500] = bad_value
    side = _side(i)
    if bad_in_side:
        side[300] = bad_value
    an.process(bad, t=t, out=out, side=side)
    i += 1
    t += BLOCK / RATE
    history = []
    for _ in range(40):
        an.process(_block(i), t=t, out=out, side=_side(i))
        history.append((np.array(out.fft, copy=True), _scalar_fields(out)))
        i += 1
        t += BLOCK / RATE
    return an, out, history


@pytest.mark.parametrize('bad_value', [np.nan, np.inf, -np.inf])
@pytest.mark.parametrize('bad_in_side', [False, True])
def test_one_bad_sample_does_not_poison_later_blocks(bad_value, bad_in_side):
    an, out, history = _run(bad_value, bad_in_side)

    # The very first clean block after the bad one is already finite.
    first_fft, first_scalars = history[0]
    assert np.isfinite(first_fft).all()
    assert all(np.isfinite(v) for v in first_scalars.values()), first_scalars

    for fft, scalars in history:
        assert np.isfinite(fft).all()
        bad = {k: v for k, v in scalars.items() if not np.isfinite(v)}
        assert not bad, bad
    assert np.isfinite(an._smoothed).all()
    assert np.isfinite(out.bands).all()

    # Not stuck: levels are live and move with the pulsing input.
    for name in ('bass', 'mid', 'treble'):
        values = [s[name] for _, s in history]
        assert max(values) > 0.0, name
    assert len({round(s['bass'], 6) for _, s in history}) > 1
    for name in _FLUX_FIELDS:
        values = [s[name] for _, s in history]
        assert max(values) > 0.0, name
    assert float(np.max(history[-1][0])) > 0.0

