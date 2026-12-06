"""P2-4 follow-up (audit 2026-11-25): bad analyzer input is sanitized and reported.

``tests/test_analyzer_nonfinite_input.py`` covers NaN/Inf samples.  Two gaps
remained: a *finite* sample near the float32 maximum still overflowed the
squares downstream and left analyzer state non-finite for good, and a bad block
was repaired silently, so a misbehaving capture device left no trace in the
log.  The entry check now also catches overflow-sized samples, and the repair
logs a warning at most once per interval of audio time, with a count.
"""
from __future__ import annotations

import logging
from collections import deque

import numpy as np
import pytest

from unicornviz.audio import analyzer as analyzer_mod
from unicornviz.audio.analyzer import Analyzer
from unicornviz.effects.base import AudioData

RATE = 48000
BLOCK = 1024
DT = BLOCK / RATE


def _block(i: int) -> np.ndarray:
    t = (np.arange(BLOCK) + i * BLOCK) / RATE
    return (0.3 * np.sin(2 * np.pi * 80.0 * t)
            + 0.05 * np.sin(2 * np.pi * 3000.0 * t)).astype(np.float32)


# Uninitialized (np.empty) scratch, overwritten before every read: not state.
_SCRATCH = {'_fft_buf', '_windowed_buf'}


def _nonfinite_state(an: Analyzer) -> list[str]:
    """Names of analyzer attributes holding a non-finite float anywhere."""
    bad = []
    for name, value in vars(an).items():
        if name in _SCRATCH:
            continue
        if isinstance(value, (float, np.floating)) and not np.isfinite(value):
            bad.append(name)
        elif isinstance(value, np.ndarray) and value.dtype.kind in 'fc' \
                and not np.isfinite(value).all():
            bad.append(name)
        elif isinstance(value, (deque, list)) and value \
                and isinstance(value[0], (float, np.floating)) \
                and not np.isfinite(np.asarray(value, dtype=float)).all():
            bad.append(name)
    return bad


@pytest.mark.parametrize('huge', [3.0e38, -3.0e38, 1.0e25])
def test_an_overflow_sized_sample_leaves_no_state_non_finite(huge: float, caplog) -> None:
    an, out, t = Analyzer(), AudioData(), 0.0
    for i in range(40):
        an.process(_block(i), t=t, out=out)
        t += DT
    bad = _block(40)
    bad[500] = huge
    side = bad.copy()
    with caplog.at_level(logging.WARNING, logger=analyzer_mod.__name__):
        an.process(bad, t=t, out=out, side=side)
    t += DT
    for i in range(41, 400):
        an.process(_block(i), t=t, out=out, side=(0.5 * _block(i)).astype(np.float32))
        t += DT
    assert _nonfinite_state(an) == []
    assert np.isfinite(out.fft).all()
    assert any('NaN, Inf or out-of-range' in r.getMessage() for r in caplog.records)


def test_the_bad_input_warning_is_rate_limited_and_counts_blocks(caplog) -> None:
    an, out = Analyzer(), AudioData()
    interval = analyzer_mod._BAD_INPUT_LOG_INTERVAL_S
    t = 0.0
    n_first = int(interval / DT) - 5           # all inside the first interval
    with caplog.at_level(logging.WARNING, logger=analyzer_mod.__name__):
        for i in range(n_first):
            b = _block(i)
            b[7] = np.nan
            an.process(b, t=t, out=out)
            t += DT
        warnings = [r for r in caplog.records if 'NaN, Inf' in r.getMessage()]
        assert len(warnings) == 1
        assert warnings[0].args[0] == 1         # the first bad block reports at once
        t = interval + 1.0                      # past the interval
        b = _block(0)
        b[7] = np.inf
        an.process(b, t=t, out=out)
    warnings = [r for r in caplog.records if 'NaN, Inf' in r.getMessage()]
    assert len(warnings) == 2
    assert warnings[1].args[0] == n_first      # the suppressed ones plus this one


def test_clean_audio_logs_nothing_and_the_callers_block_is_untouched(caplog) -> None:
    an, out = Analyzer(), AudioData()
    with caplog.at_level(logging.WARNING, logger=analyzer_mod.__name__):
        for i in range(50):
            an.process(_block(i), t=i * DT, out=out)
        bad = _block(50)
        bad[3] = np.nan
        bad[4] = 3.0e38
        before = bad.copy()
        an.process(bad, t=50 * DT, out=out)
        assert sum('NaN, Inf' in r.getMessage() for r in caplog.records) == 1
    np.testing.assert_array_equal(bad, before)  # NaN == NaN under this helper
