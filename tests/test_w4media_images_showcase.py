"""images-01 Image Showcase fixes from the 2026-11-27 media and images audit.

* P2-12: past the 128-image cap whole folder groups were never loaded, and an
  activation that picked one showed a mix of other folders.
* P2-13: EXIF orientation was ignored, so phone photos showed sideways.
* P2-14: without preload, the first activation decoded every image on the
  render thread (~290 ms per 12-megapixel photo).
* P2-15: an empty folder rendered full-screen magenta, cached for the life of
  the process, so images added later never showed.
* P2-16: the picture jumped at every slide change (the incoming slide took the
  outgoing slot's pan and zoom).
* P2-17: ``max_image_edge`` was documented under ``[images]``, a section the
  code never reads.
* P3-25: two quick ``prefetch_async()`` calls started two decode threads.

Tiny synthetic images in pytest temp dirs only.  GL tests use an offscreen
EGL context and skip where none can be created.
"""
from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

import numpy as np
import pytest

from unicornviz.effects.base import AudioData

Image = pytest.importorskip('PIL.Image')

_DROPIN = Path(__file__).resolve().parents[1] / 'drop-ins' / 'images-01'


@pytest.fixture
def mod():
    """A fresh copy of the module, so its module-lifetime caches start empty."""
    spec = importlib.util.spec_from_file_location(
        'w4media_image_showcase', _DROPIN / 'image_showcase.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope='module')
def ctx():
    moderngl = pytest.importorskip('moderngl')
    try:
        c = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # no headless GL here
        pytest.skip(f'no headless GL context: {exc}')
    yield c
    c.release()


def _png(path: Path, color=(200, 80, 40), size=(8, 8)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, color).save(path)


def _join_prefetch() -> None:
    for t in threading.enumerate():
        if t.name == 'img-prefetch':
            t.join(30.0)
            assert not t.is_alive()


def _quiet() -> AudioData:
    return AudioData()


# -- P2-12: every folder group keeps images past the cap ---------------------------

class _Groups:
    """Just what _set_group_order reads."""

    def __init__(self, paths: list[str], seed: int) -> None:
        self._paths = paths
        self._textures = [None] * len(paths)
        self.rng = np.random.default_rng(seed)


def test_every_folder_is_reachable_and_shown_alone_past_the_cap(mod, tmp_path) -> None:
    for folder in 'abc':
        for i in range(100):
            _png(tmp_path / folder / f'{folder}{i:03d}.png')
    mod.ImageShowcase.prefetch_async({'image_dir': str(tmp_path)})
    _join_prefetch()
    key = str(tmp_path.resolve())
    paths = [p for _b, _s, p in mod._IMAGE_DECODED_CACHE[key]]
    assert len(paths) == 128
    per_folder = {f: sum(Path(p).parent.name == f for p in paths) for f in 'abc'}
    assert min(per_folder.values()) >= 42, per_folder

    shown = set()
    for seed in range(40):
        g = _Groups(paths, seed)
        mod.ImageShowcase._set_group_order(g, tmp_path)
        folders = {Path(paths[i]).parent.name for i in g._group_order}
        assert len(folders) == 1, folders           # one folder per activation
        shown |= folders
    assert shown == {'a', 'b', 'c'}


# -- P2-13: EXIF orientation ---------------------------------------------------------

def test_exif_rotated_photo_decodes_upright(mod, tmp_path) -> None:
    stored = Image.new('RGB', (40, 20), (0, 0, 255))
    stored.paste((255, 0, 0), (0, 0, 20, 20))       # left half red as stored
    exif = Image.Exif()
    exif[0x0112] = 6                                 # display rotated 90 deg CW
    path = tmp_path / 'phone.jpg'
    stored.save(path, exif=exif, quality=95)

    img = mod._decode_capped(path)
    assert img.size == (20, 40)                      # portrait, as displayed
    shown = img.transpose(Image.FLIP_TOP_BOTTOM)     # undo the GL flip
    top = shown.getpixel((10, 2))
    bottom = shown.getpixel((10, 37))
    assert top[0] > 200 and top[2] < 60, top         # stored left is on top
    assert bottom[2] > 200 and bottom[0] < 60, bottom


# -- P3-25: one decode thread per folder --------------------------------------------

def test_back_to_back_prefetches_start_one_thread(mod, tmp_path, monkeypatch) -> None:
    _png(tmp_path / 'x.png')
    started: list[str] = []
    gate = threading.Event()
    real_thread = mod.threading.Thread

    def counting_thread(*a, **kw):
        started.append(kw.get('name', ''))
        target = kw['target']

        def gated():
            gate.wait(10.0)
            target()
        kw['target'] = gated
        return real_thread(*a, **kw)

    monkeypatch.setattr(mod.threading, 'Thread', counting_thread)
    cfg = {'image_dir': str(tmp_path)}
    mod.ImageShowcase.prefetch_async(cfg)
    mod.ImageShowcase.prefetch_async(cfg)
    gate.set()
    _join_prefetch()
    assert started == ['img-prefetch']


# -- P2-17: the documented section is the one the code reads -----------------------

def test_max_image_edge_is_documented_where_the_code_reads_it(mod) -> None:
    """Core hands the effect its ``[effects.ImageShowcase]`` table (as config
    and to prefetch_async / warm_cache); that is where the key works."""
    assert mod._image_edge_cap({'max_image_edge': 512}) == 512
    assert '[effects.ImageShowcase] max_image_edge' in mod._image_edge_cap.__doc__
    readme = (_DROPIN / 'README.md').read_text(encoding='utf-8')
    block = readme.split('```toml', 1)[1].split('```', 1)[0]
    assert block.lstrip().startswith('[effects.ImageShowcase]')
    assert 'max_image_edge' in block


# -- GL: first activation, empty folder, slide-change continuity -------------------

def _effect(mod, ctx, cfg, w=96, h=64):
    return mod.ImageShowcase(ctx, w, h, dict(cfg))


def _frame(ctx, effect, w=96, h=64) -> np.ndarray:
    fbo = ctx.simple_framebuffer((w, h), components=3)
    fbo.use()
    fbo.clear(0.0, 0.0, 0.0)
    effect.render()
    out = np.frombuffer(fbo.read(components=3), dtype=np.uint8).reshape(h, w, 3)
    fbo.release()
    return out.astype(np.int16)


def test_first_activation_does_not_decode_on_the_render_thread(
        mod, ctx, tmp_path, monkeypatch) -> None:
    for i in range(3):
        _png(tmp_path / f'p{i}.png', (60 * i, 120, 200))
    calls: list[str] = []
    real = mod._decode_capped

    def recording(path, edge=2048):
        calls.append(threading.current_thread().name)
        return real(path, edge)
    monkeypatch.setattr(mod, '_decode_capped', recording)

    e = _effect(mod, ctx, {'image_dir': str(tmp_path)})
    main = threading.current_thread().name
    assert main not in calls                          # _init decoded nothing here
    _join_prefetch()
    e.update(1 / 60, _quiet())                        # the pack lands
    assert len(e._textures) == 3
    assert main not in calls
    e.destroy()


def test_empty_folder_renders_black_and_picks_up_new_images(mod, ctx, tmp_path) -> None:
    e = _effect(mod, ctx, {'image_dir': str(tmp_path)})
    _join_prefetch()
    e.update(1 / 60, _quiet())
    px = _frame(ctx, e)[32, 48]
    assert px.max() < 8, px                           # black, not magenta
    e.destroy()

    _png(tmp_path / 'new.png', (250, 250, 250), size=(16, 16))
    e2 = _effect(mod, ctx, {'image_dir': str(tmp_path)})   # next activation
    _join_prefetch()
    e2.update(1 / 60, _quiet())
    assert e2._paths and Path(e2._paths[0]).name == 'new.png'
    assert _frame(ctx, e2)[32, 48].max() > 100
    e2.destroy()


def test_slide_change_does_not_jump_the_picture(mod, ctx, tmp_path) -> None:
    """The same still in every slot: the frame across a slide change must not
    differ from its neighbor much more than any ordinary frame does."""
    rng = np.random.default_rng(3)
    yy, xx = np.mgrid[0:128, 0:128]
    base = np.stack([(xx * 2) % 256, (yy * 2) % 256, (xx + yy) % 256], -1)
    still = Image.fromarray((base + rng.integers(0, 40, base.shape)).clip(0, 255)
                            .astype(np.uint8))
    for i in range(3):
        still.save(tmp_path / f's{i}.png')
    mod.ImageShowcase.prefetch_async({'image_dir': str(tmp_path)})
    _join_prefetch()
    e = _effect(mod, ctx, {'image_dir': str(tmp_path), 'mix_time': 1.0},
                w=160, h=120)
    assert len(e._textures) == 3
    dt = 1 / 30
    prev = _frame(ctx, e, 160, 120)
    steps: list[float] = []
    changes: list[int] = []
    for n in range(95):                               # about three slide changes
        before = e._order_pos
        e.update(dt, _quiet())
        if e._order_pos != before:
            changes.append(n)
        cur = _frame(ctx, e, 160, 120)
        steps.append(float(np.abs(cur - prev).mean()))
        prev = cur
    assert len(changes) >= 2
    ordinary = [s for n, s in enumerate(steps) if n not in changes]
    at_change = [steps[n] for n in changes]
    limit = max(3.0, 2.5 * max(ordinary))
    assert max(at_change) <= limit, (at_change, max(ordinary))
    e.destroy()
