"""The flash/modal gate follows the open console, not the config flag.

Regression test for the control-room audit 2026-11-27, P2-8: with
``[control_room] enabled = false`` and the console opened by Shift+M, the
gate stayed closed and console activity appeared on the audience output.
"""
from __future__ import annotations

from types import SimpleNamespace

from unicornviz.app import App


class _Cfg:
    def get(self, *_a: object, default: object = None, **_k: object) -> object:
        return {'enabled': False}


def _app(control_room: object) -> SimpleNamespace:
    return SimpleNamespace(cfg=_Cfg(), _control_room=control_room)


def test_gate_is_open_when_the_console_is_open_even_if_not_enabled() -> None:
    app = _app(SimpleNamespace(is_open=True))
    assert App.control_room_flash_gate_active(app) is True


def test_gate_is_closed_when_the_console_is_closed_or_absent() -> None:
    assert App.control_room_flash_gate_active(_app(SimpleNamespace(is_open=False))) is False
    assert App.control_room_flash_gate_active(_app(None)) is False
