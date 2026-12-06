"""Effect-pack error paths and dead data (audit 2026-11-26 P3-4/22/31/34).

- Night Parade (P3-4) and Plasma (P3-31) raised ``AttributeError`` when
  rendered before their first ``update()``; core always updates first, so
  this was latent.  Offscreen only (EGL); skips without a context.
- ANSI Viewer (P3-22) leaked the previous art texture when a file failed to
  load.  Hermetic: no GL, a stub context and parser.
- America 250 (P3-34) listed "Grand Finale", a controller, as a ping-pong
  friend; every friend must name a registered effect.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from unicornviz.dropins import load_dropin_symbol

W, H = 160, 90


def _load(path: str, name: str):
    try:
        return load_dropin_symbol(path, name)
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'{path} unavailable: {exc}')


@pytest.fixture(scope='module')
def gl():
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'no headless EGL context: {exc}')
    fbo = ctx.framebuffer([ctx.texture((W, H), 4)])
    yield ctx, fbo
    fbo.release()
    ctx.release()


@pytest.mark.parametrize(('path', 'name'), [
    ('effects-ukiyo-e/night_parade.py', 'NightParade'),
    ('effects-psychedelic/plasma.py', 'Plasma'),
])
def test_render_before_first_update_does_not_raise(gl, path, name):
    cls = _load(path, name)
    ctx, fbo = gl
    fx = cls(ctx, W, H, {})
    try:
        fbo.use()
        ctx.viewport = (0, 0, W, H)
        fx.render()
        assert ctx.error == 'GL_NO_ERROR'
    finally:
        fx.destroy()


class _Tex:
    def __init__(self, label: str) -> None:
        self.label = label
        self.released = False

    def release(self) -> None:
        self.released = True


class _Ctx:
    def texture(self, *_a, **_k) -> _Tex:
        return _Tex('fallback')


class _BadParser:
    def parse(self, _raw: bytes):
        raise ValueError('corrupt art')


def _viewer(tmp_path: Path, parser) -> object:
    cls = _load('effects-retro/ansi_viewer.py', 'ANSIViewer')
    art = tmp_path / 'x.ans'
    art.write_bytes(b'\x1b[0mhello')
    v = cls.__new__(cls)
    v.ctx = _Ctx()
    v._files = [art]
    v._file_idx = 0
    v._parser = parser
    v._font_atlas = object()
    v._scroll = 0.5
    return v


def test_ansi_viewer_failed_load_releases_previous_texture(tmp_path):
    v = _viewer(tmp_path, _BadParser())
    old = _Tex('old')
    v._ansi_tex = old
    v._load_current()
    assert old.released
    assert v._ansi_tex.label == 'fallback'
    assert not v._ansi_tex.released
    assert v._title == 'Error: x.ans'


def test_ansi_viewer_failed_texture_build_releases_old_once(tmp_path, monkeypatch):
    class _Canvas:
        width = height = 1

    class _OkParser:
        def parse(self, _raw: bytes):
            return _Canvas()

    v = _viewer(tmp_path, _OkParser())
    mod = sys.modules[type(v).__module__]

    def _boom(*_a, **_k):
        raise RuntimeError('texture upload failed')

    monkeypatch.setattr(mod, 'canvas_to_texture', _boom)
    calls = []
    old = _Tex('old')
    old.release = lambda: calls.append('old')
    v._ansi_tex = old
    v._load_current()
    assert calls == ['old']
    assert v._ansi_tex.label == 'fallback'


def test_ansi_viewer_successful_load_swaps_texture(tmp_path, monkeypatch):
    class _Canvas:
        width = height = 1
        _sauce = {'title': 'Art'}

    class _OkParser:
        def parse(self, _raw: bytes):
            return _Canvas()

    v = _viewer(tmp_path, _OkParser())
    mod = sys.modules[type(v).__module__]
    monkeypatch.setattr(mod, 'canvas_to_texture', lambda *_a: _Tex('new'))
    old = _Tex('old')
    v._ansi_tex = old
    v._load_current()
    assert old.released
    assert v._ansi_tex.label == 'new'
    assert v._title == 'Art'
    assert v._scroll == 0.0


def test_america_250_friends_are_registered_effects():
    cls = _load('effects-holiday/america_250.py', 'America250')
    from unicornviz.effects.registry import get_effects

    names = {fx.NAME for fx in get_effects()}
    missing = [f for f in cls.PING_PONG_FRIENDS if f not in names]
    assert not missing, missing
