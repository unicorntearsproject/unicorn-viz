"""Core tells drop-ins which MIDI input was picked (audit 2026-11-27 P2-7).

midi-controllers-01 uses the hook to release the APC it claimed over USB when
"no device" is chosen.  Everything here is a fake: no MIDI port is opened.
"""
from __future__ import annotations

from types import SimpleNamespace

from unicornviz.app import App


class _Midi:
    active_port_label = 'Fake Port'
    port_name = 'Fake Port'

    def __init__(self) -> None:
        self.reopened: list[str] = []

    def reopen(self, port_name: str) -> bool:
        self.reopened.append(port_name)
        return True


class _Sub:
    def __init__(self) -> None:
        self.picked: list[str] = []

    def on_midi_device_selected(self, port_name: str) -> None:
        self.picked.append(port_name)


class _Raises:
    def on_midi_device_selected(self, port_name: str) -> None:
        raise RuntimeError('boom')


def _app(subsystems: dict) -> SimpleNamespace:
    return SimpleNamespace(_midi_manager=_Midi(), _subsystems=subsystems)


def test_no_device_reaches_every_subsystem_hook() -> None:
    sub = _Sub()
    app = _app({'plain': object(), 'midi_ctrl': sub})
    assert App.select_midi_device(app, '') == 'MIDI: disabled'
    assert sub.picked == ['']
    assert app._midi_manager.reopened == ['']


def test_a_named_device_reaches_the_hook_too() -> None:
    sub = _Sub()
    assert App.select_midi_device(_app({'midi_ctrl': sub}), 'APC') == 'MIDI: Fake Port'
    assert sub.picked == ['APC']


def test_a_raising_hook_does_not_stop_the_others() -> None:
    sub = _Sub()
    app = _app({'bad': _Raises(), 'midi_ctrl': sub})
    assert App.select_midi_device(app, '') == 'MIDI: disabled'
    assert sub.picked == ['']
