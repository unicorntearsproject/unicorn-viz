"""P2-2 (audit 2026-11-25): ``[demo] transition_duration = 0`` crashed the first transition.

The value was stored uncast and unchecked, and every frame of a transition
divided by it: ``ZeroDivisionError`` in the unguarded ``_render`` on the first
effect change.  Zero or less (and NaN) now means an instant cut.
"""
from __future__ import annotations

import math
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from unicornviz.app import App
from unicornviz.config import Config


class _Effect:
    NAME = 'fake'

    def __init__(self) -> None:
        self.destroyed = 0

    def destroy(self) -> None:
        self.destroyed += 1


def _app(duration: float) -> App:
    return App(Config(
        Path('tests') / '_missing_config_for_tests.toml',
        overrides={'demo': {'transition_duration': duration}},
    ))


@pytest.mark.parametrize('duration', [0, 0.0, -1.5, math.nan])
def test_zero_or_negative_duration_is_an_instant_cut(duration) -> None:
    app = _app(duration)
    app._transition_t = 0.0
    app._advance_transition(1 / 60, 0.0)
    assert app._transition_t == 1.0


def test_a_positive_duration_still_fades_over_time() -> None:
    app = _app(2.0)
    app._transition_t = 0.0
    app._advance_transition(0.5, 0.0)
    assert app._transition_t == pytest.approx(0.25)
    app._advance_transition(0.5, 1.0)              # audio impact speeds it up 45 %
    assert app._transition_t == pytest.approx(0.25 + 0.25 * 1.45)


def test_the_first_frame_of_a_zero_length_transition_cuts_without_crashing() -> None:
    app = _app(0.0)
    old, new = _Effect(), _Effect()
    app._current_effect, app._next_effect = old, new
    app._transition_t = 0.0
    app._ctx = MagicMock()                         # no GL: draws go nowhere
    app._render_effect_to_current_target = lambda *_a, **_k: None
    app._render(1 / 60)                            # raised ZeroDivisionError
    assert app._current_effect is new and app._next_effect is None
    assert old.destroyed == 1
