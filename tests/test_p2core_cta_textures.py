"""Custom CTAs must not leak textures (core audit 2026-11-25, P2-17).

``trigger_custom()`` set ``_textures = None`` without releasing them, and the
release in ``_ensure_resources`` only runs over a non-None list: every custom
CTA leaked one 1600x340 RGBA texture (2.2 MB), the first also the three
default slots.  A fake GL context counts live textures; no window is opened.
"""
from __future__ import annotations

import pytest

pytest.importorskip('PIL')

from unicornviz.cta_overlay import _CTA_SLOTS, CTAOverlay  # noqa: E402
from unicornviz.fonts import find_font_path  # noqa: E402


class _Tex:
    live = 0

    def __init__(self, size) -> None:
        _Tex.live += 1
        self.size = size
        self.released = False

    def release(self) -> None:
        assert not self.released, 'released twice'
        self.released = True
        _Tex.live -= 1

    def use(self, location: int = 0) -> None:
        pass


class _Uniform:
    value = 0


class _Obj:
    def write(self, *_args) -> None:
        pass

    def render(self, *_args, **_kwargs) -> None:
        pass

    def release(self) -> None:
        pass

    def __getitem__(self, _key) -> _Uniform:
        return _Uniform()


class _Ctx:
    def program(self, **_kwargs) -> _Obj:
        return _Obj()

    def buffer(self, **_kwargs) -> _Obj:
        return _Obj()

    def vertex_array(self, *_args) -> _Obj:
        return _Obj()

    def texture(self, size, _comps, data=None) -> _Tex:
        return _Tex(size)

    def enable(self, *_args) -> None:
        pass


def _render(cta: CTAOverlay, ctx: _Ctx) -> None:
    cta.render(0.016, ctx, lambda *_a: None, 1920, 1080)


@pytest.fixture(autouse=True)
def _reset_count() -> None:
    _Tex.live = 0


def test_custom_ctas_release_the_previous_textures() -> None:
    cta = CTAOverlay(find_font_path(), list(_CTA_SLOTS), 4.5)
    ctx = _Ctx()
    cta.trigger()
    _render(cta, ctx)
    assert _Tex.live == len(_CTA_SLOTS)
    for i in range(20):
        cta.trigger_custom(f'Follow us #{i}', '', 2.0)
        _render(cta, ctx)
        assert _Tex.live == 1, f'{_Tex.live} live textures after custom CTA {i}'
    cta.destroy()
    assert _Tex.live == 0


def test_a_custom_cta_still_shows_its_own_text() -> None:
    cta = CTAOverlay(find_font_path(), list(_CTA_SLOTS), 4.5)
    ctx = _Ctx()
    cta.trigger_custom('First', '', 2.0)
    _render(cta, ctx)
    first = cta._textures[0]
    cta.trigger_custom('First', '', 2.0)      # same text: rebuilt, old one freed
    _render(cta, ctx)
    assert first.released
    assert cta._textures[0] is not first
    assert cta._slots == [('First', '')]
