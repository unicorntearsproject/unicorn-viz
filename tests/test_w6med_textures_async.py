"""Texture Showcase decodes a new group off the render thread (audit 2026-11-27, P2-3).

0.9.2 cached decoded images, but the first activation of a group still
decoded every image on the calling (render) thread: about 490 ms for the
shipped group.  0.9.3 decodes on a background thread and draws black until
the job finishes; ``update()`` then uploads on the render thread.

Decode threads are held with ``threading.Event`` gates, never sleeps.  The GL
test renders offscreen through EGL and skips when no context can be created.
"""
from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from unicornviz.effects.base import AudioData

_SRC = (Path(__file__).resolve().parents[1] / 'drop-ins' / 'textures-01'
        / 'texture_showcase.py')
_W, _H = 160, 90


def _load_module():
    spec = importlib.util.spec_from_file_location('w6med_texture_showcase', _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


tx = _load_module()


class _Tex:
    def __init__(self, size, comps, data):
        self.size, self.components, self.data = size, comps, data
        self.filter = None
        self.released = False

    def build_mipmaps(self) -> None:
        pass

    def release(self) -> None:
        self.released = True


class _FakeGL:
    """Just enough of a moderngl context; records which thread uploads."""

    class _Obj:
        def release(self) -> None:
            pass

    def __init__(self) -> None:
        self.upload_threads: list[threading.Thread] = []

    def program(self, **_kw):
        return self._Obj()

    def buffer(self, *_a, **_kw):
        return self._Obj()

    def vertex_array(self, *_a, **_kw):
        return self._Obj()

    def texture(self, size, comps, data=None):
        self.upload_threads.append(threading.current_thread())
        return _Tex(size, comps, data)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for i in range(4):
        Image.new('RGB', (24 + i, 16), (200, 40 * i, 90)).save(tmp_path / f'{i}.png')
    monkeypatch.setattr(tx.TextureShowcase, '_texture_dirs', lambda self: [tmp_path])
    monkeypatch.setattr(tx, '_DECODED', type(tx._DECODED)())
    return tmp_path


@pytest.fixture
def gated_open(monkeypatch):
    """Patch ``Image.open``: record the calling thread, block until ``gate`` is set."""
    gate = threading.Event()
    threads: list[threading.Thread] = []
    real_open = Image.open

    def _open(fp, *a, **kw):
        threads.append(threading.current_thread())
        assert gate.wait(30), 'test never released the decode gate'
        return real_open(fp, *a, **kw)

    monkeypatch.setattr(tx.Image, 'open', _open)
    yield gate, threads
    gate.set()   # never leave a decode thread parked


def test_first_activation_does_not_decode_on_the_calling_thread(folder, gated_open):
    gate, threads = gated_open
    gl = _FakeGL()
    e = tx.TextureShowcase(gl, 320, 180, {})
    try:
        job = e._pending
        assert job is not None, 'first activation decoded synchronously'
        # Black placeholder while the decode is held: one RGB pixel of zeros.
        assert len(e._textures) == 1
        assert e._textures[0].size == (1, 1) and e._textures[0].data == bytes(3)
        e.update(1 / 60, AudioData())          # not ready: still the placeholder
        assert len(e._textures) == 1
        gate.set()
        assert job.event.wait(30)
        e.update(1 / 60, AudioData())
        assert e._pending is None
        assert len(e._textures) == 4
        assert threads and threading.main_thread() not in threads
        # GL uploads stay on the render (calling) thread.
        assert set(gl.upload_threads) == {threading.main_thread()}
    finally:
        e.destroy()


def test_two_quick_activations_share_one_decode_thread(folder, gated_open):
    gate, threads = gated_open
    a = tx.TextureShowcase(_FakeGL(), 320, 180, {})
    b = tx.TextureShowcase(_FakeGL(), 320, 180, {})
    try:
        assert a._pending is not None and a._pending is b._pending
        gate.set()
        assert a._pending.event.wait(30)
        a.update(1 / 60, AudioData())
        b.update(1 / 60, AudioData())
        assert len(a._textures) == len(b._textures) == 4
        assert len(threads) == 4, f'{len(threads)} decodes for 4 files'
        assert len(set(threads)) == 1
    finally:
        a.destroy()
        b.destroy()


def test_cached_group_installs_at_once(folder):
    first = tx.TextureShowcase(_FakeGL(), 320, 180, {})
    assert first._pending.event.wait(30)
    first.update(0.0, AudioData())
    first.destroy()
    second = tx.TextureShowcase(_FakeGL(), 320, 180, {})
    try:
        assert second._pending is None
        assert len(second._textures) == 4
    finally:
        second.destroy()


def test_renders_black_until_ready(folder, gated_open):
    gate, _threads = gated_open
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # no EGL / no GPU in this environment
        pytest.skip(f'no offscreen GL context: {exc}')
    fbo = ctx.simple_framebuffer((_W, _H), components=4)
    e = tx.TextureShowcase(ctx, _W, _H, {})

    def grab() -> np.ndarray:
        fbo.use()
        ctx.viewport = (0, 0, _W, _H)
        ctx.clear(0.3, 0.6, 0.9, 1.0)   # not black: the effect must draw black
        e.render()
        return np.frombuffer(fbo.read(components=3), np.uint8)

    try:
        loud = AudioData()
        loud.bass = loud.mid = loud.treble = 1.0
        for _ in range(3):
            e.update(1 / 60, loud)
            assert int(grab().max()) == 0, 'not black while decoding'
        gate.set()
        assert e._pending.event.wait(30)
        e.update(1 / 60, AudioData())
        assert int(grab().max()) > 100, 'textures never appeared'
    finally:
        e.destroy()
        fbo.release()
        ctx.release()
