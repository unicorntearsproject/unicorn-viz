"""P3-31 and P3-32 (core audit 2026-11-25): the remote receiver survives and signals.

P3-31: an exception while handling one event (a raising ``on_state``
callback, say) ended the receiver thread with ``alive`` still True, so calls
waited out their timeouts and the exit handlers never ran.  It is now logged
and the next event is handled.

P3-32: a helper that died before reporting ready held ``spawn()`` for its
whole 20 s timeout.  The receiver now sets the ready event on exit, with
``host.ready`` left empty so ``spawn()`` can tell the two apart.

``_receive`` runs synchronously here over a fake channel; no process is
started.
"""
from __future__ import annotations

import logging

import pytest

import unicornviz.remote_objects as ro


class _Evt:
    def __init__(self, messages: list) -> None:
        self._messages = list(messages)

    def recv(self):
        if not self._messages:
            raise EOFError
        return self._messages.pop(0)


class _Proc:
    pid = 999_999
    returncode = 0

    def wait(self, timeout=None) -> int:
        return 0


@pytest.fixture
def host(monkeypatch):
    monkeypatch.setattr(ro, '_loads', lambda data, *_a, **_k: data)
    monkeypatch.setattr(ro, 'sweep_helper_segments', lambda pid: 0)

    def _make(messages: list) -> ro.RemoteHost:
        h = ro.RemoteHost(_Proc(), object(), _Evt(messages))
        h._closing = True                    # no 'exited unexpectedly' noise
        return h
    return _make


def test_a_raising_state_callback_does_not_end_the_receiver(host, caplog) -> None:
    h = host([('state', {}, 1), ('reply', 7, True, 'ok')])
    pend = ro._Pending()
    h._pending[7] = pend

    def _boom(_deltas) -> None:
        raise RuntimeError('state callback failed')

    h.on_state = _boom
    with caplog.at_level(logging.WARNING, logger='unicornviz.remote_objects'):
        h._receive()
    assert pend.event.is_set() and pend.ok and pend.value == 'ok'
    assert any('state callback failed' in r.getMessage() for r in caplog.records)
    assert h.alive is False


def test_receiver_exit_before_ready_releases_spawn(host) -> None:
    h = host([])
    h._receive()
    assert h._ready.is_set()
    assert h.ready == ()                     # spawn() treats this as not ready


def test_a_ready_message_still_records_the_payload(host) -> None:
    h = host([('ready', ['a'], 123, 'gil')])
    h._receive()
    assert h.ready == (['a'], 123, 'gil')
