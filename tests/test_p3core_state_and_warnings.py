"""P3-7 and P3-14 (core audit 2026-11-25).

P3-7: one non-numeric slot key in a hand-edited runtime-state file raised out
of ``App.__init__``; a malformed rebind did the same in
``_load_hotkey_overrides``.  Bad entries are now skipped with a warning.

P3-14: per-frame failure sites logged a warning every frame.  They now go
through ``unicornviz.app._warn_throttled``: the first is logged, repeats are suppressed
for 30 s and then reported with a count.
"""
from __future__ import annotations

import logging

from unicornviz.app import App, _slot_map_from_state, _warn_throttled


class _State:
    def __init__(self, data: dict) -> None:
        self.data = dict(data)
        self.saves = 0

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value) -> None:
        self.data[key] = value

    def save(self) -> None:
        self.saves += 1


def test_slot_map_skips_non_numeric_keys(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger='unicornviz.app'):
        out = _slot_map_from_state({'3': 'Plasma', 'x': 'Fire', '7': 'Tunnel'},
                                   'hotkey pin')
    assert out == {3: 'Plasma', 7: 'Tunnel'}
    assert any("'x'" in r.getMessage() for r in caplog.records)


def test_slot_map_accepts_none() -> None:
    assert _slot_map_from_state(None, 'favorite') == {}


def test_malformed_rebind_is_skipped_not_raised(caplog) -> None:
    app = App.__new__(App)
    app._runtime_state = _State({'hotkeys.overrides': {
        'next_effect': [1073741903, 0],
        'prev_effect': ['oops', 0],
    }})
    with caplog.at_level(logging.WARNING, logger='unicornviz.app'):
        out = app._load_hotkey_overrides()
    assert out == {'next_effect': (1073741903, 0)}
    assert any('prev_effect' in r.getMessage() for r in caplog.records)


def test_warn_throttled_logs_once_per_window(monkeypatch, caplog) -> None:
    import unicornviz.fault_guard as fg
    now = [1000.0]
    monkeypatch.setattr(fg.time, 'monotonic', lambda: now[0])
    app = App.__new__(App)
    err = RuntimeError('boom')
    with caplog.at_level(logging.WARNING, logger='unicornviz.app'):
        for _ in range(60):
            _warn_throttled(app, 'LyricsController update', err)
        now[0] += 31.0
        _warn_throttled(app, 'LyricsController update', err)
    msgs = [r.getMessage() for r in caplog.records]
    assert msgs == ['LyricsController update failed: boom',
                    'LyricsController update failed: boom (59 more suppressed)']


def test_failing_subsystem_update_is_logged_once(monkeypatch, caplog) -> None:
    import unicornviz.fault_guard as fg
    monkeypatch.setattr(fg.time, 'monotonic', lambda: 5.0)

    class _Bad:
        def update(self, *_a) -> None:
            raise ValueError('bad frame')

    app = App.__new__(App)
    app._subsystems = {'mixer': _Bad()}
    app._audio = None
    with caplog.at_level(logging.WARNING, logger='unicornviz.app'):
        for _ in range(10):
            app._update_subsystems(0.016, False)
    assert [r.getMessage() for r in caplog.records] == [
        'mixer subsystem update failed: bad frame']
