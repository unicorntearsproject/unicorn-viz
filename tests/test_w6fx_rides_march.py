"""effects-rollercoast P2-3 (2026-11-26 effects audit): the march build.

Every ride sampled its circuit with allocating numpy work (``_build_march``)
inside ``render()``, against the rule that render() does not allocate in the
hot path.  The build now runs at the end of ``update()`` and render() only
uploads the preallocated tables (``_upload_march``).  The picture must not
change: a frame drawn from the update-time build equals one drawn with the
build redone right before the draw, which is what render() used to do.
(The cross-version check, HEAD vs this change at a pinned seed and time,
was byte-identical for all six rides; that comparison lives with the audit
fix notes, not here, because it needs the old source.)

Offscreen only (EGL); the GL tests skip when no context is available.
"""
from __future__ import annotations

import types

import numpy as np
import pytest

from unicornviz.dropins import load_dropin_symbol
from unicornviz.effects.base import AudioData

RIDES = [
    ('first_drop.py', 'FirstDrop'),
    ('corkscrew.py', 'Corkscrew'),
    ('coaster_cam.py', 'CoasterCam'),
    ('log_flume.py', 'LogFlume'),
    ('mine_train.py', 'MineTrain'),
    ('night_coaster.py', 'NightCoaster'),
]
W, H = 256, 144


def _ride(file: str, name: str):
    try:
        return load_dropin_symbol(f'effects-rollercoast/{file}', name)
    except Exception as exc:  # pragma: no cover - drop-in absent
        pytest.skip(f'effects-rollercoast unavailable: {exc}')


@pytest.fixture(scope='module')
def gl():
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'no headless EGL context: {exc}')
    fbo = ctx.framebuffer([ctx.texture((W, H), 4)], ctx.depth_renderbuffer((W, H)))
    yield ctx, fbo
    fbo.release()
    ctx.release()


def _make(gl, cls, monkeypatch, seed=777):
    ctx, _ = gl
    monkeypatch.setattr(np.random, 'SeedSequence',
                        lambda *a, **k: types.SimpleNamespace(entropy=seed))
    try:
        return cls(ctx, W, H, {})
    finally:
        monkeypatch.undo()


def _audio(i: int) -> AudioData:
    audio = AudioData()
    audio.bass_n, audio.mid_n, audio.treble_n = 0.4, 0.3, 0.2
    audio.beat = 1.0 if i % 20 == 0 else 0.0
    return audio


def _draw(gl, fx) -> np.ndarray:
    ctx, fbo = gl
    fbo.use()
    ctx.viewport = (0, 0, W, H)
    fbo.clear(0.0, 0.0, 0.0, 1.0)
    fx.render()
    return np.frombuffer(fbo.read(components=3), dtype=np.uint8).copy()


@pytest.mark.parametrize(('file', 'name'), RIDES)
def test_render_does_not_build_the_march(gl, monkeypatch, file, name):
    """render() only uploads; the numpy build happens in update()."""
    fx = _make(gl, _ride(file, name), monkeypatch)
    try:
        calls = []
        real = fx._build_march
        fx._build_march = lambda: (calls.append('build'), real())
        fx.update(1.0 / 60.0, _audio(0))
        assert calls == ['build']

        def _forbidden():
            raise AssertionError('render() called _build_march')

        fx._build_march = _forbidden
        _draw(gl, fx)
    finally:
        fx.destroy()


@pytest.mark.parametrize(('file', 'name'), RIDES)
def test_update_time_build_draws_the_same_picture(gl, monkeypatch, file, name):
    """Building in update() draws exactly what building at render time did."""
    fx = _make(gl, _ride(file, name), monkeypatch)
    try:
        for i in range(40):
            fx.update(1.0 / 60.0, _audio(i))
        drawn = _draw(gl, fx)
        assert drawn.std() > 1.0, 'blank frame: the comparison would prove nothing'
        # The old order: the same state, built immediately before the draw.
        fx._build_march()
        fx._upload_march()
        np.testing.assert_array_equal(_draw(gl, fx), drawn)
    finally:
        fx.destroy()


@pytest.mark.parametrize(('file', 'name'), RIDES)
def test_render_uses_the_latest_update(gl, monkeypatch, file, name):
    """A frame reflects the travel of the update just before it, not an
    older one: the table is rebuilt on every update."""
    fx = _make(gl, _ride(file, name), monkeypatch)
    try:
        fx.update(1.0 / 60.0, _audio(1))
        first = _draw(gl, fx)
        fx._travel += 40.0
        fx.update(0.0, _audio(1))
        assert not np.array_equal(_draw(gl, fx), first)
    finally:
        fx.destroy()
