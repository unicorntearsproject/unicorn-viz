"""ProjectM manager snapshot rows are built once per filter change (P2-19).

Core audit 2026-11-25 P2-19: with the manager open, ``modal_snapshot()``
(read by the Control Room every tick) rebuilt one dict per filtered preset,
4-5 ms a tick at 10,000 presets.  The rows are now cached on the browser's
filtered generation; the snapshot format must not change.  Bare
``Overlays`` via ``__new__``; no GL.
"""
from __future__ import annotations

from unicornviz.catalog_browser import CatalogBrowser
from unicornviz.overlays import Overlays


class _CountingEntry(dict):
    """A preset row that counts reads, to see which ticks rebuild rows."""

    reads = 0

    def get(self, key, default=None):
        type(self).reads += 1
        return super().get(key, default)


def _entries(n: int) -> list[dict]:
    return [_CountingEntry(display_name=f'Preset {i:05d}', pack_name=f'pack{i % 3}',
                           path=f'/presets/p{i}.milk', enabled=bool(i % 2),
                           category_key=f'cat{i % 4}')
            for i in range(n)]


def _overlays(entries: list[dict]) -> Overlays:
    ov = Overlays.__new__(Overlays)
    ov._show_projectm_manager = True
    ov._projectm_browser = CatalogBrowser()
    ov._projectm_browser.set_entries(entries)
    return ov


def test_snapshot_format_is_unchanged() -> None:
    ov = _overlays(_entries(5))
    snap = ov.modal_snapshot()
    assert snap['type'] == 'projectm_manager'
    assert snap['entries'][2] == {'display_name': 'Preset 00002', 'pack_name': 'pack2',
                                  'path': '/presets/p2.milk', 'enabled': False}
    assert len(snap['entries']) == 5
    assert snap['selected_name'] == 'Preset 00000'


def test_rows_are_not_rebuilt_on_an_unchanged_tick() -> None:
    ov = _overlays(_entries(2_000))
    ov.modal_snapshot()                                   # builds the rows
    _CountingEntry.reads = 0
    for _ in range(5):
        ov.modal_snapshot()
    # Only the selected row's three fields are read per tick.
    assert _CountingEntry.reads <= 5 * 3


def test_rows_follow_search_category_and_catalog_changes() -> None:
    ov = _overlays(_entries(40))
    assert len(ov.modal_snapshot()['entries']) == 40
    ov._projectm_browser.set_search_query('Preset 0001')
    assert [e['display_name'] for e in ov.modal_snapshot()['entries']] == [
        f'Preset {i:05d}' for i in range(10, 20)]
    ov._projectm_browser.clear_search_query()
    ov._projectm_browser.set_category_index(1)            # 'cat0'
    assert len(ov.modal_snapshot()['entries']) == 10
    ov._projectm_browser.set_entries(_entries(8))
    assert len(ov.modal_snapshot()['entries']) == 2


def test_a_consumer_editing_the_list_does_not_touch_the_cache() -> None:
    ov = _overlays(_entries(6))
    ov.modal_snapshot()['entries'].clear()
    assert len(ov.modal_snapshot()['entries']) == 6
