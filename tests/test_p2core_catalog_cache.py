"""List-browser modals must not rescan the catalog on every read
(core audit 2026-11-25, P2-19).

``CatalogBrowser.filtered()`` and the per-category stats were recomputed about
30 times a frame while the ProjectM manager was open: ~20 ms a frame at
10,000 presets.  Entries here count their own reads, so a rescan is visible.
"""
from __future__ import annotations

from typing import Any

from unicornviz.catalog_browser import ALL_CATEGORIES, CatalogBrowser


class _Entry(dict):
    reads = 0

    def get(self, key: Any, default: Any = None) -> Any:
        _Entry.reads += 1
        return super().get(key, default)


def _entries(n: int = 50) -> list[dict[str, Any]]:
    return [
        _Entry(display_name=f'Preset {i}', category_key=f'cat{i % 5}',
               pack_name='pack', tags=['t'], enabled=bool(i % 2), path=f'/p/{i}')
        for i in range(n)
    ]


def test_repeated_reads_do_not_rescan() -> None:
    b = CatalogBrowser()
    b.set_entries(_entries())
    first = b.filtered()
    b.category_stats('cat1')
    _Entry.reads = 0
    for _ in range(30):
        assert b.filtered() == first
        assert b.selected_entry() is first[0]
        b.category_stats('cat1')
    assert _Entry.reads == 0


def test_cache_follows_category_query_and_entries() -> None:
    b = CatalogBrowser()
    b.set_entries(_entries())
    assert len(b.filtered()) == 50
    b.set_category_index(b.categories().index('cat1'))
    assert len(b.filtered()) == 10
    assert b.category_stats('cat1') == (10, 10)
    b.set_search_query('preset 1')         # cat1 is 1, 6, 11, 16, ...
    assert [e['display_name'] for e in b.filtered()] == [
        'Preset 1', 'Preset 11', 'Preset 16']
    assert b.category_stats('cat1') == (3, 10)
    b.set_entries(_entries(10))
    assert len(b.filtered()) == 1           # only Preset 1 is left in cat1
    assert b.category_stats('cat1') == (1, 2)
    b.clear_search_query()
    b.set_category_index(0)
    assert b.selected_category() == ALL_CATEGORIES
    assert len(b.filtered()) == 10


def test_changing_the_returned_list_does_not_change_the_cache() -> None:
    b = CatalogBrowser()
    b.set_entries(_entries())
    rows = b.filtered()
    rows.clear()
    assert len(b.filtered()) == 50


class _U:
    value = 0


class _Obj:
    size = 1 << 20

    def write(self, *_a) -> None:
        pass

    def render(self, *_a, **_k) -> None:
        pass

    def release(self) -> None:
        pass

    def use(self, location: int = 0) -> None:
        pass

    def __getitem__(self, _k) -> _U:
        return _U()


class _Ctx:
    def program(self, **_k) -> _Obj:
        return _Obj()

    def buffer(self, *_a, **_k) -> _Obj:
        return _Obj()

    def vertex_array(self, *_a) -> _Obj:
        return _Obj()

    def texture(self, *_a, **_k) -> _Obj:
        return _Obj()

    def enable(self, *_a) -> None:
        pass


def test_projectm_enabled_counts_are_cached_until_new_entries() -> None:
    from unicornviz import overlays as ov

    o = ov.Overlays(_Ctx(), 1280, 720)
    o.set_projectm_manager_entries(_entries(), '/p/3')
    assert o._projectm_category_stats('cat1') == (5, 10)
    assert o._projectm_category_stats(ALL_CATEGORIES) == (25, 50)
    _Entry.reads = 0
    for _ in range(30):
        o._projectm_category_stats('cat1')
        o._projectm_category_stats(ALL_CATEGORIES)
    assert _Entry.reads == 0
    fresh = _entries(10)
    for e in fresh:
        e['enabled'] = True
    o.set_projectm_manager_entries(fresh, '/p/3')
    assert o._projectm_category_stats('cat1') == (2, 2)
