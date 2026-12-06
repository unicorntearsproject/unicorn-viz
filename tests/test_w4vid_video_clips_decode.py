"""Video Clips decodes on workers, catches up, and keeps few clips open.

Regression tests for the video-clips audit 2026-11-27:

- P2-1: decode, color conversion and upload prep ran on the render thread,
  and a clip reaching its end seeked back to its first frame there too
  (worst frame 78 ms).  Now the render thread only uploads what a worker
  decoded, and the last frame stays on screen while the worker rewinds.
- P2-4: one frame was read per render, so a 60 fps clip at a 30 fps render
  rate played in slow motion.
- P2-2: every visited clip stayed open (about 66 MB and 31 threads each).

Hermetic: fake captures and textures, no GL, no real video files.
"""
from __future__ import annotations

import importlib.util
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip('cv2')

_DIR = Path(__file__).resolve().parents[1] / 'drop-ins' / 'video-clips-01'


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_vc = _load('video_clips_w4vid_under_test', 'video_clips.py')
_cl = _vc._loader_mod
_MAIN = threading.get_ident()


class _Cap:
    """A capture over ``frames`` frames that records which threads used it."""

    def __init__(self, frames: int = 600, pos: int = 0) -> None:
        self.frames = frames
        self.pos = pos
        self.threads: list[int] = []
        self.released = False

    def _touch(self) -> None:
        self.threads.append(threading.get_ident())

    def grab(self) -> bool:
        self._touch()
        if self.pos >= self.frames:
            return False
        self.pos += 1
        return True

    def read(self):
        self._touch()
        if self.pos >= self.frames:
            return False, None
        self.pos += 1
        return True, np.zeros((2, 4, 3), np.uint8)

    def set(self, _prop, value) -> bool:
        self._touch()
        self.pos = int(value)
        return True

    def release(self) -> None:
        self.released = True


class _Tex:
    def __init__(self) -> None:
        self.writes = 0
        self.released = False
        self.filter = None

    def write(self, _data) -> None:
        self.writes += 1

    def release(self) -> None:
        self.released = True


class _Loader:
    """Opens resolve at once; frame reads run on one real worker thread."""

    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.caps: list[_Cap] = []

    def open_clip(self, _path, frame_index):
        cap = _Cap(pos=frame_index + 1)
        self.caps.append(cap)
        fut: Future = Future()
        fut.set_result((cap, np.zeros((2, 4, 4), np.uint8), frame_index))
        return fut

    def collected(self, _fut) -> None:
        pass

    def abandon(self, fut) -> None:
        fut.result()[0].release()

    def read_frame(self, cap, target, count):
        return self.pool.submit(_cl.read_next, cap, target, count)

    def release(self, cap, after=None) -> None:
        if after is not None:
            after.result(timeout=5.0)
        cap.release()


def _effect(loader, n_clips: int = 1, frames: int = 600, fps: float = 30.0):
    eff = object.__new__(_vc.VideoClips)
    eff.time = 0.0
    eff.parameters = {'speed': 1.0, 'mix_time': 1.0, 'zoom': 1.0}
    eff._loader = loader
    eff.ctx = SimpleNamespace(texture=lambda size, comps, data=None: _Tex())
    eff._clips = [
        _vc._VideoClip(_cl.ClipMeta(path=Path(f'/clips/{i}.mp4'), name=str(i), fps=fps,
                                    frame_count=frames, size=(4, 2)))
        for i in range(n_clips)]
    eff._clip_order = list(range(n_clips))
    eff._order_pos = 0
    eff._probing = None
    eff._timer = eff._mix = eff._bass = eff._mid = eff._treble = 0.0
    eff._style_order = list(range(10))
    eff._style_index = 0
    eff._look, eff._motion_slot_a = 0.0, 0
    eff._zoom_phase, eff._palette_phase = [0.0, 0.0], 0.0
    eff.rng = np.random.default_rng(1)
    return eff


def _loaded(eff, clip, cap: _Cap, last: int) -> None:
    """Put *clip* in the state a finished background open leaves it in."""
    clip.cap, clip.texture, clip.loaded = cap, _Tex(), True
    clip.last_frame_index = last
    clip.index_offset = last - eff._clock_index(clip)


def _finish_read(clip) -> None:
    fut = getattr(clip, 'reading', None)
    if fut is not None:
        fut.result(timeout=5.0)


def test_loop_restart_is_read_on_a_worker_and_keeps_the_last_frame() -> None:
    loader = _Loader()
    eff = _effect(loader, frames=10)
    clip = eff._clips[0]
    cap = _Cap(frames=10, pos=10)              # the last frame (9) is on screen
    _loaded(eff, clip, cap, last=9)
    tex = clip.texture
    eff.time += 1.0 / 30.0                     # the clock wraps to frame 0

    eff._clip_frame_texture(clip)              # render frame 1: ask only
    assert tex.writes == 0                     # the last frame stays up
    _finish_read(clip)
    eff._clip_frame_texture(clip)              # render frame 2: upload

    assert _MAIN not in cap.threads            # no seek or read here
    assert tex.writes == 1 and clip.last_frame_index == 0 and cap.pos == 1


@pytest.mark.parametrize('render_fps', [30.0, 20.0])
def test_a_60fps_clip_keeps_its_speed_at_a_lower_render_rate(render_fps: float) -> None:
    loader = _Loader()
    eff = _effect(loader, frames=6000, fps=60.0)
    clip = eff._clips[0]
    cap = _Cap(frames=6000, pos=1)
    _loaded(eff, clip, cap, last=0)

    for _ in range(int(render_fps * 2)):       # two seconds of renders
        eff.time += 1.0 / render_fps
        eff._clip_frame_texture(clip)
        _finish_read(clip)
    eff._clip_frame_texture(clip)

    assert cap.pos >= 115                      # ~120 frames; was 60 at 30 fps
    assert _MAIN not in cap.threads


def test_cycling_a_large_group_keeps_at_most_three_clips_open() -> None:
    loader = _Loader()
    eff = _effect(loader, n_clips=20)
    textures: list[_Tex] = []
    real_texture = eff.ctx.texture

    def counting_texture(size, comps, data=None):
        tex = real_texture(size, comps, data)
        textures.append(tex)
        return tex

    eff.ctx.texture = counting_texture
    audio = SimpleNamespace(bass=0.0, mid=0.0, treble=0.0, beat=0.0)
    for _ in range(45):                        # every update is a clip change
        eff.update(1.0, audio)

    assert len(loader.caps) > 20               # the whole group came round
    assert sum(not c.released for c in loader.caps) <= 3
    assert sum(not t.released for t in textures) <= 3


def test_a_capture_mid_read_is_released_when_the_read_ends() -> None:
    loader = _cl.ClipLoader()
    try:
        cap, pending = _Cap(), Future()
        loader.release(cap, after=pending)
        assert cap.released is False           # still lent to the read
        pending.set_result((None, 0))
        assert cap.released is True
    finally:
        loader.close()


def test_read_next_returns_an_upload_ready_rgba_frame() -> None:
    frame, index = _cl.read_next(_Cap(frames=5, pos=0), 3, 3)

    assert index == 3 and frame.shape == (2, 4, 4) and frame.flags['C_CONTIGUOUS']
