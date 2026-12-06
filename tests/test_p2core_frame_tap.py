"""FrameTap rate cap must not alias against the display (core audit 2026-11-25, P2-6).

The cap stamped ``last = now`` on every delivery, so with the cap equal to the
refresh rate any frame arriving a hair early missed its slot: about 40 of 60
frames a second reached a 60 fps recording on a 60 Hz display.
"""
from __future__ import annotations

import numpy as np
import pytest

from unicornviz.frame_tap import FrameTap


def _delivered_fps(render_hz: float, cap: float, jitter_ms: float,
                   secs: float = 20.0, seed: int = 1) -> float:
    rng = np.random.default_rng(seed)
    tap = FrameTap()
    t = 0.0
    n = 0
    while t < secs:
        tap.sync('recording', True, max_fps=cap)
        due = tap.begin_frame(t)
        if due:
            tap.commit(due, t)
            n += 1
        t += 1.0 / render_hz + rng.normal(0.0, jitter_ms / 1000.0)
    return n / secs


@pytest.mark.parametrize('jitter_ms', [0.3, 1.0])
def test_cap_equal_to_refresh_delivers_every_frame(jitter_ms: float) -> None:
    assert _delivered_fps(60.0, 60.0, jitter_ms) >= 59.5


@pytest.mark.parametrize('render_hz', [75.0, 120.0, 144.0])
def test_faster_display_is_held_to_the_cap(render_hz: float) -> None:
    fps = _delivered_fps(render_hz, 60.0, 0.3)
    assert 59.0 <= fps <= 60.5


def test_a_stall_does_not_cause_a_catch_up_burst() -> None:
    tap = FrameTap()
    tap.sync('recording', True, max_fps=60.0)
    t = 0.0
    for _ in range(10):
        tap.commit(tap.begin_frame(t), t)
        t += 1.0 / 60.0
    t += 1.0  # a one-second hitch
    tap.commit(tap.begin_frame(t), t)
    # The next frame a quarter interval later is not due: the schedule
    # restarted at the hitch instead of owing 60 frames.
    assert tap.begin_frame(t + 0.25 / 60.0) == frozenset()
