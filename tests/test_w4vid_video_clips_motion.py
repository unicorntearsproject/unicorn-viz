"""Video Clips: no picture jump at a clip change (audit 2026-11-27, P2-3).

The incoming clip fades in under slot B's pan and zoom, then at the change
moved to slot A and instantly took slot A's: a jump of up to 72 px at 1080p
on every clip change, with the vignette stepping on the same frame.  With the
same still image in every slot, the frame across a change must now differ no
more than an ordinary frame-to-frame step.

Offscreen only (standalone EGL context); skips where none can be created.
No video files: clip textures are filled directly and no capture is open.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

moderngl = pytest.importorskip('moderngl')

_DIR = Path(__file__).resolve().parents[1] / 'drop-ins' / 'video-clips-01'
W, H = 320, 180


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope='module')
def ctx():
    try:
        c = moderngl.create_standalone_context(require=330, backend='egl')
    except Exception as exc:  # noqa: BLE001 - any failure means no GL here
        pytest.skip(f'no headless GL context: {exc}')
    yield c
    c.release()


def _still_image() -> np.ndarray:
    """Smooth diagonal stripes, so a shift shows up but sub-pixel drift does not."""
    yy, xx = np.mgrid[0:90, 0:160].astype(np.float32)
    v = 0.5 + 0.5 * np.sin((xx * 0.9 + yy * 0.6) * 0.35)
    img = np.zeros((90, 160, 4), dtype=np.uint8)
    img[..., 0] = (v * 255).astype(np.uint8)
    img[..., 1] = ((1.0 - v) * 200).astype(np.uint8)
    img[..., 2] = 128
    img[..., 3] = 255
    return img


def test_a_clip_change_does_not_move_the_picture(ctx, tmp_path: Path) -> None:
    vc = _load('video_clips_w4vid_motion', 'video_clips.py')
    fbo = ctx.framebuffer([ctx.texture((W, H), 4)])
    fbo.use()
    ctx.viewport = (0, 0, W, H)
    eff = vc.VideoClips(ctx, W, H, {'video_dir': str(tmp_path), 'mix_time': 1.0})
    img = _still_image()
    try:
        for i in range(3):
            meta = vc._loader_mod.ClipMeta(path=tmp_path / f'{i}.mp4', name=str(i), fps=30.0,
                                           frame_count=300, size=(160, 90))
            clip = vc._VideoClip(meta)
            clip.texture = ctx.texture((160, 90), 4, img)
            clip.loaded, clip.last_frame_index = True, 0
            eff._clips.append(clip)
        eff._clip_order, eff._order_pos = [0, 1, 2], 0
        eff._style_order, eff._style_index = list(range(10)), 0
        audio = SimpleNamespace(bass=0.3, mid=0.2, treble=0.4, beat=0.0)

        def frame() -> np.ndarray:
            fbo.clear()
            eff.render()
            return np.frombuffer(fbo.read(components=3), np.uint8).reshape(H, W, 3).astype(int)

        steps: list[float] = []
        prev = frame()
        changed_at = None
        for _ in range(70):
            pos = eff._order_pos
            eff.update(1.0 / 60.0, audio)
            cur = frame()
            diff = float(np.abs(cur - prev).mean())
            if eff._order_pos != pos:
                changed_at = diff
            else:
                steps.append(diff)
            prev = cur

        assert changed_at is not None, 'no clip change happened'
        normal = float(np.median(steps))
        assert changed_at <= 3.0 * normal + 0.5, (
            f'clip change moved the picture: {changed_at:.2f}/255 vs a normal step of {normal:.2f}')
    finally:
        eff.destroy()
        fbo.release()
