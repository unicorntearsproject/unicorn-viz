"""Subsystems that opt in keep ticking while a manager modal is open.

Regression test for the dj-mixer audit 2026-11-26, C-P2-12: the whole
subsystem loop was skipped under a manager modal, so the mixer's auto-play
stopped mixing while the ProjectM manager was on screen.
"""
from __future__ import annotations

from types import SimpleNamespace

from unicornviz.app import App


class _Sub:
    def __init__(self, while_modal: bool = False, boom: bool = False) -> None:
        if while_modal:
            self.update_while_modal = True
        self.calls = 0
        self._boom = boom

    def update(self, dt: float, audio: object) -> None:
        self.calls += 1
        if self._boom:
            raise RuntimeError('boom')


def _app(**subs: _Sub) -> SimpleNamespace:
    return SimpleNamespace(_subsystems=dict(subs), _audio=None)


def test_only_opted_in_subsystems_tick_under_a_modal() -> None:
    mixer, other = _Sub(while_modal=True), _Sub()
    App._update_subsystems(_app(mixer=mixer, other=other), 0.016, True)
    assert (mixer.calls, other.calls) == (1, 0)


def test_everything_ticks_without_a_modal() -> None:
    mixer, other = _Sub(while_modal=True), _Sub()
    App._update_subsystems(_app(mixer=mixer, other=other), 0.016, False)
    assert (mixer.calls, other.calls) == (1, 1)


def test_one_failing_subsystem_does_not_stop_the_rest() -> None:
    bad, good = _Sub(boom=True), _Sub()
    App._update_subsystems(_app(bad=bad, good=good), 0.016, False)
    assert (bad.calls, good.calls) == (1, 1)


def test_the_mixer_controller_opts_in() -> None:
    from pathlib import Path
    src = Path(__file__).parent.parent / 'drop-ins' / 'dj-mixer-01' / 'dj_mixer_controller.py'
    assert '    update_while_modal = True' in src.read_text(encoding='utf-8')
