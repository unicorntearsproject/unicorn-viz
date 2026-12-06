"""Texture Showcase picture and cost regressions (audit 2026-11-27, P2-1..P2-3).

P2-1: the wipe ran backwards (the *next* texture was on screen at the start
of a cycle and every advance was a hard cut).  P2-2: textures were stretched
to the screen shape (``cover_uv`` was never called).  P2-3: every activation
decoded the whole group again (about 510 ms).

The GL tests render offscreen through EGL and skip when no context can be
created; no window is opened.  The decode test needs no GL at all.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from unicornviz.effects.base import AudioData

_SRC = (Path(__file__).resolve().parents[1] / 'drop-ins' / 'textures-01'
        / 'texture_showcase.py')
_W, _H = 320, 180


def _load_module():
    spec = importlib.util.spec_from_file_location('w4show_texture_showcase', _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


tx = _load_module()


@pytest.fixture(scope='module')
def gl():
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # no EGL / no GPU in this environment
        pytest.skip(f'no offscreen GL context: {exc}')
    fbo = ctx.simple_framebuffer((_W, _H), components=4)
    yield ctx, fbo
    fbo.release()
    ctx.release()


def _grab(ctx, fbo, effect) -> np.ndarray:
    fbo.use()
    ctx.viewport = (0, 0, _W, _H)
    ctx.clear(0.0, 0.0, 0.0, 1.0)
    effect.render()
    raw = fbo.read(components=3)
    return np.frombuffer(raw, np.uint8).reshape(_H, _W, 3).astype(int)


def _effect(monkeypatch, folder: Path, config: dict):
    monkeypatch.setattr(tx.TextureShowcase, '_texture_dirs', lambda self: [folder])
    return config


def _ready(effect) -> None:
    """Wait for a first activation's background decode and install it (0.9.3)."""
    job = effect._pending
    if job is not None:
        assert job.event.wait(30), 'background decode never finished'
        effect.update(0.0, AudioData())


_COLORS = {'red': (255, 0, 0), 'green': (0, 255, 0), 'blue': (0, 0, 255)}


def _dominant(frame: np.ndarray) -> tuple[int, float]:
    """Channel index that dominates the frame and its share of the light."""
    mean = frame[20:-20, 20:-20].reshape(-1, 3).mean(0)
    return int(np.argmax(mean)), float(mean.max() / max(1.0, mean.sum()))


def test_wipe_runs_from_current_to_next_without_cuts(gl, tmp_path, monkeypatch):
    ctx, fbo = gl
    for i, (name, rgb) in enumerate(_COLORS.items()):
        Image.new('RGB', (64, 64), rgb).save(tmp_path / f'{i}_{name}.png')
    _effect(monkeypatch, tmp_path, {})
    e = tx.TextureShowcase(ctx, _W, _H, {'mix_time': 2.0})
    _ready(e)
    channel = {id(t): None for t in e._textures}
    try:
        # Texture slot -> its color channel, read back from the GL texture.
        for t in e._textures:
            px = np.frombuffer(t.read(level=0), np.uint8)[:3]
            channel[id(t)] = int(np.argmax(px))
        audio = AudioData()
        e.update(1 / 600, audio)
        cur = channel[id(e._textures[e._current])]
        nxt = channel[id(e._textures[e._next])]
        ch, share = _dominant(_grab(ctx, fbo, e))
        assert (ch, share > 0.95) == (cur, True), 'cycle start must show current'
        while e._mix < 0.995:
            e.update(1 / 600, audio)
        before = _grab(ctx, fbo, e)
        ch, share = _dominant(before)
        assert (ch, share > 0.95) == (nxt, True), 'cycle end must show next'
        e.update(1 / 60, audio)  # crosses the cycle boundary and advances
        assert e._mix < 0.1
        assert channel[id(e._textures[e._current])] == nxt
        after = _grab(ctx, fbo, e)
        diff = np.abs(after - before).mean()
        assert diff < 8.0, f'hard cut at the cycle boundary (mean diff {diff:.1f})'
    finally:
        e.destroy()


def test_square_texture_is_not_stretched(gl, tmp_path, monkeypatch):
    ctx, fbo = gl
    img = np.zeros((256, 256, 3), np.uint8)
    yy, xx = np.mgrid[0:256, 0:256]
    img[((xx - 128) ** 2 + (yy - 128) ** 2) < 60 ** 2] = 255
    Image.fromarray(img).save(tmp_path / 'circle.png')
    _effect(monkeypatch, tmp_path, {})
    e = tx.TextureShowcase(ctx, _W, _H, {})
    _ready(e)
    try:
        assert 'iResolution' in e._prog, 'iResolution unused: aspect is ignored'
        e.time = 0.0
        e.update(1 / 60, AudioData())
        mask = _grab(ctx, fbo, e)[..., 0] > 128
        ys, xs = np.nonzero(mask)
        w = xs.max() - xs.min()
        h = ys.max() - ys.min()
        assert 0.9 < w / h < 1.1, f'circle drawn {w} x {h} px'
    finally:
        e.destroy()


class _FakeTex:
    def __init__(self, size, comps):
        self.size, self.components = size, comps
        self.filter = None

    def build_mipmaps(self) -> None:
        pass

    def release(self) -> None:
        pass


class _FakeGL:
    """Just enough of a moderngl context for ``_init`` / ``destroy``."""

    class _Obj:
        def release(self) -> None:
            pass

    def program(self, **_kw):
        return self._Obj()

    def buffer(self, *_a, **_kw):
        return self._Obj()

    def vertex_array(self, *_a, **_kw):
        return self._Obj()

    def texture(self, size, comps, data=None):
        return _FakeTex(size, comps)


def test_second_activation_decodes_no_image_files(tmp_path, monkeypatch):
    for i in range(4):
        Image.new('RGB', (32 + i, 16), (i * 40, 10, 200)).save(tmp_path / f'{i}.png')
    _effect(monkeypatch, tmp_path, {})
    opened: list[object] = []
    real_open = Image.open

    def counting_open(fp, *a, **kw):
        opened.append(fp)
        return real_open(fp, *a, **kw)

    monkeypatch.setattr(tx.Image, 'open', counting_open)
    first = tx.TextureShowcase(_FakeGL(), _W, _H, {})
    _ready(first)
    assert len(first._textures) == 4
    first.destroy()
    n_first = len(opened)
    assert n_first == 4
    second = tx.TextureShowcase(_FakeGL(), _W, _H, {})
    assert len(second._textures) == 4
    second.destroy()
    assert len(opened) == n_first, 'second activation decoded the group again'


def test_decode_cache_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(tx, '_DECODE_CACHE_MAX_BYTES', 3 * 64 * 64 * 4)
    monkeypatch.setattr(tx, '_DECODED', type(tx._DECODED)())
    for i in range(5):
        p = tmp_path / f'{i}.png'
        Image.new('RGB', (64, 64), (i * 50, 0, 0)).save(p)
        size, data = tx.decode_rgba(p)
        assert size == (64, 64) and len(data) == 64 * 64 * 4
    assert len(tx._DECODED) == 3
    assert sum(len(d) for _s, d in tx._DECODED.values()) <= 3 * 64 * 64 * 4
