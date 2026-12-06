"""P3-15 and P3-27 (core audit 2026-11-25): cross-thread readers snapshot first.

``VJApi.operator_panels()`` / ``operator_pages()`` and
``NowPlayingHub._evaluate_active()`` run on the Control Room thread while the
main thread may register into the same dicts.  Iterating the live dict raised
``RuntimeError: dictionary changed size during iteration``.  Each test
mutates the dict from inside the iteration, deterministically standing in for
the other thread.
"""
from __future__ import annotations

from unicornviz.now_playing import NowPlayingHub
from unicornviz.vj_api import VJApi


class _Panel:
    """Reading ``page`` registers another panel, as a writer thread would."""

    def __init__(self, table: dict, name: str, priority: int = 0) -> None:
        self._table, self.name, self.priority = table, name, priority

    @property
    def page(self) -> str:
        self._table.setdefault(f'{self.name}-late', _Plain(f'{self.name}-late'))
        return 'main'


class _Plain:
    def __init__(self, name: str) -> None:
        self.name, self.priority, self.page, self.title = name, 0, 'main', name


def _api() -> VJApi:
    api = VJApi.__new__(VJApi)
    api._operator_panels = {}
    api._operator_pages = {}
    return api


def test_operator_panels_survive_a_concurrent_register() -> None:
    api = _api()
    api._operator_panels['a'] = _Panel(api._operator_panels, 'a')
    panels = api.operator_panels(page='main')
    assert [p.name for p in panels] == ['a']


def test_operator_pages_survive_a_concurrent_register() -> None:
    api = _api()

    class _Page(_Plain):
        @property
        def name(self) -> str:
            api._operator_pages.setdefault('late', _Plain('late'))
            return self._name

        @name.setter
        def name(self, value: str) -> None:
            self._name = value

    api._operator_pages['p'] = _Page('p')
    assert [p.name for p in api.operator_pages()] == ['p']


def test_now_playing_survives_a_register_during_evaluation() -> None:
    hub = NowPlayingHub()

    def _snap() -> dict:
        hub.register('late', lambda: {'is_playing': False}, priority=1)
        return {'is_playing': True, 'title': 't'}

    hub.register('first', _snap, priority=5)
    active = hub.active()
    assert active is not None and active[0] == 'first'
