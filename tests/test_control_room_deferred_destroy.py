"""The Control Room window is never destroyed inside its own event handler.

Regression tests for the control-room audit 2026-11-27, P1-1: Shift+M with
the console focused, and Displays -> MOVE CONTROL ROOM HERE, both reached
``close_now()`` from inside ``on_sdl_event``, which the drop-in's own
docstring says must never happen (use-after-free on X11/Mutter).
"""
from __future__ import annotations

from types import SimpleNamespace

from unicornviz.app import App


class _ControlRoom:
    is_open = True

    def __init__(self) -> None:
        self.closed = 0

    def close_now(self) -> None:
        self.closed += 1


def _app():
    app = object.__new__(App)
    app._control_room = _ControlRoom()
    app.vj_api = SimpleNamespace(
        unregister_key_handler=lambda _n: None,
        unregister_subsystem=lambda _n: None,
    )
    app.rebind_main_gl_context = lambda: None
    app.set_runtime_state = lambda *_a, **_k: None
    app._event_window_id = lambda _event: 7
    created: list[int] = []

    def _create(cfg_override=None):
        created.append(1)
        app._control_room = _ControlRoom()
        return True, 'Control Room open'

    app._create_control_room = _create
    app._created = created
    return app


def _dispatch(app, handler) -> None:
    app._claimed_window_handlers = {7: lambda _event: handler()}
    assert app._dispatch_claimed_window_event(object()) is True


def test_toggle_from_inside_the_window_handler_is_deferred() -> None:
    app = _app()
    room = app._control_room
    results = []

    _dispatch(app, lambda: results.append(app.toggle_control_room()))

    assert room.closed == 0 and app._control_room is room       # still alive
    assert results == [(False, 'Control Room closing')]
    app._service_control_room_pending()                          # after the poll
    assert room.closed == 1 and app._control_room is None
    app._service_control_room_pending()                          # runs once
    assert room.closed == 1


def test_move_from_inside_the_window_handler_is_deferred() -> None:
    app = _app()
    room = app._control_room

    _dispatch(app, lambda: app.set_control_room_display(1))

    assert room.closed == 0 and app._created == []
    app._service_control_room_pending()
    assert room.closed == 1 and app._created == [1]
    assert app._control_room is not room


def test_toggle_outside_a_handler_still_closes_at_once() -> None:
    app = _app()
    room = app._control_room

    assert app.toggle_control_room() == (False, 'Control Room closed')
    assert room.closed == 1 and app._control_room is None


def test_the_flag_is_cleared_when_the_handler_raises() -> None:
    app = _app()

    def boom():
        raise RuntimeError('handler failed')

    _dispatch(app, boom)
    assert app._in_claimed_window_event is False
