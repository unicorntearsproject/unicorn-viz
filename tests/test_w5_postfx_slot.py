"""Regression: VJApi.set_postfx_slot reports failure for out-of-range slots.

The post-FX controller answers a non-positive slot with
``'Post FX: use Ctrl+Alt+1..10'`` (ten slots), but the old check matched the
literal ``'use ctrl+alt+1..9'``, so a negative slot was reported as fired.
"""

from __future__ import annotations

from pathlib import Path

from unicornviz.app import App
from unicornviz.config import Config


class _FakePostFx:
    """Mimics postfx-01's trigger_slot contract (status text + active_slot)."""

    SLOT_MAP = tuple((n, f'S{n}', n != 7) for n in range(1, 11))

    def __init__(self) -> None:
        self.active_slot = 0

    def is_active(self) -> bool:
        return self.active_slot > 0

    def select_slot(self, slot: int) -> str:
        if slot <= 0:
            return 'Post FX: use Ctrl+Alt+1..10'
        if slot > 10:
            return f'Post FX: invalid slot {slot}'
        if slot == 7:
            return f'Post FX {slot}: S7 (coming soon)'
        self.active_slot = slot
        return f'Post FX {slot}: S{slot}'


class _FakePostFxNoActiveSlot(_FakePostFx):
    """Older controller shape without an ``active_slot`` field."""

    def __getattribute__(self, name: str):  # noqa: ANN204 - test double
        if name == 'active_slot':
            raise AttributeError(name)
        return super().__getattribute__(name)

    def select_slot(self, slot: int) -> str:
        if slot <= 0:
            return 'Post FX: use Ctrl+Alt+1..10'
        return f'Post FX {slot}: S{slot}'


def _app(controller: object) -> App:
    app = App(Config(Path('tests') / '_missing_config_for_tests.toml'))
    app._postfx_controller = controller
    return app


def test_negative_slot_reports_failure() -> None:
    app = _app(_FakePostFx())
    assert app.vj_api.set_postfx_slot(-1) is False


def test_valid_unknown_and_unimplemented_slots() -> None:
    app = _app(_FakePostFx())
    assert app.vj_api.set_postfx_slot(3) is True
    assert app.vj_api.set_postfx_slot(11) is False
    assert app.vj_api.set_postfx_slot(7) is False
    # The earlier slot is still active; the failed hit must not read as fired.
    assert app.vj_api.set_postfx_slot(-2) is False


def test_message_fallback_matches_real_range_hint() -> None:
    app = _app(_FakePostFxNoActiveSlot())
    assert app.vj_api.set_postfx_slot(-1) is False
    assert app.vj_api.set_postfx_slot(4) is True
