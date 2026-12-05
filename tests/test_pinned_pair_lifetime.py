"""Pinned ping-pong effects: nothing leaks and nothing is destroyed twice.

Regression tests for core audit 2026-11-25, P1-3: ``cut_to_pinned`` replaced
the on-screen effect and any transition target without destroying them, and a
pinned effect that crashed stayed in the pair, was shown again, and was
destroyed a second time by ``unpin_effect_pair``.
"""
from __future__ import annotations

from unicornviz.app import App


class _Effect:
    def __init__(self, name: str) -> None:
        self.name = name
        self.destroyed = 0

    def destroy(self) -> None:
        self.destroyed += 1


def _app(current=None, nxt=None):
    app = object.__new__(App)
    app._current_effect = current
    app._next_effect = nxt
    app._pinned_pair = None
    app._invert_colors = False
    app._transition_t = 0.4
    app._effect_crash_recover = False
    app._effect_crash_counts = {}
    app._effect_blocklist = set()
    return app


def test_entering_ping_pong_destroys_the_effects_it_replaces() -> None:
    on_screen, incoming = _Effect('old'), _Effect('transition target')
    a, b = _Effect('a'), _Effect('b')
    app = _app(on_screen, incoming)
    app._pinned_pair = {'a': a, 'b': b}

    assert app.cut_to_pinned('a') is True

    assert (on_screen.destroyed, incoming.destroyed) == (1, 1)
    assert app._current_effect is a and app._next_effect is None


def test_swapping_between_the_pinned_pair_destroys_nothing() -> None:
    a, b = _Effect('a'), _Effect('b')
    app = _app(a)
    app._pinned_pair = {'a': a, 'b': b}

    for which in ('b', 'a', 'b', 'a'):
        assert app.cut_to_pinned(which) is True

    assert (a.destroyed, b.destroyed) == (0, 0)


def test_a_crashed_pinned_effect_leaves_the_pair_and_dies_once() -> None:
    a, b = _Effect('a'), _Effect('b')
    app = _app(a)
    app._pinned_pair = {'a': a, 'b': b}

    try:
        raise RuntimeError('render failed')
    except RuntimeError:
        app._handle_effect_crash(a, 'render')

    assert app._pinned_pair is None
    assert app.cut_to_pinned('a') is False        # caller falls back to a switch
    app.unpin_effect_pair()
    assert a.destroyed == 1
    assert b.destroyed == 1                       # off screen, no other owner


def test_the_surviving_pinned_effect_stays_on_screen_when_its_partner_crashes() -> None:
    a, b = _Effect('a'), _Effect('b')
    app = _app(a)                                 # a is on screen
    app._pinned_pair = {'a': a, 'b': b}

    try:
        raise RuntimeError('update failed')
    except RuntimeError:
        app._handle_effect_crash(b, 'update')

    assert app._current_effect is a and a.destroyed == 0
    assert b.destroyed == 1
