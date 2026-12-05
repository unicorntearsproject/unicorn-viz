"""Video Clips must not open, probe or seek files on the render thread.

Regression tests for the video-clips audit 2026-11-27, P1-3: activation
stalled the frame about 300 ms and every clip change 150-200 ms because all
file work ran inside ``_init`` / ``update`` / ``render``.  Hermetic: no real
video, no GL context; the worker is driven through futures the test controls.
"""
from __future__ import annotations

import importlib.util
import sys
import threading
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

import numpy as np

_DIR = Path(__file__).resolve().parents[1] / 'drop-ins' / 'video-clips-01'


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_vc = _load('video_clips_loader_under_test', 'video_clips.py')
_cl = _vc._loader_mod


class _Cap:
    def __init__(self) -> None:
        self.released = False

    def release(self) -> None:
        self.released = True


class _ManualLoader:
    """Stands in for ClipLoader: hands out futures the test resolves."""

    def __init__(self) -> None:
        self.requests: list[tuple[Path, int, Future]] = []
        self.collected_futures: list[Future] = []

    def open_clip(self, path, frame_index):
        fut: Future = Future()
        self.requests.append((path, frame_index, fut))
        return fut

    def collected(self, fut) -> None:
        self.collected_futures.append(fut)


def _effect(loader, time_s: float = 2.0):
    eff = object.__new__(_vc.VideoClips)
    eff.time = time_s
    eff.parameters = {'speed': 1.0}
    eff._loader = loader
    eff.ctx = SimpleNamespace(
        texture=lambda size, comps, data: SimpleNamespace(size=size, filter=None))
    return eff


def _clip(fps: float = 30.0, frames: int = 300):
    meta = _cl.ClipMeta(path=Path('/clips/a.mp4'), name='a', fps=fps,
                        frame_count=frames, size=(4, 2))
    return _vc._VideoClip(meta)


def test_ensure_loaded_requests_a_background_open_and_does_not_block() -> None:
    loader = _ManualLoader()
    eff, clip = _effect(loader), _clip()

    eff._ensure_loaded(clip)                 # frame 1: request only
    eff._ensure_loaded(clip)                 # frame 2: still opening, no re-request

    assert len(loader.requests) == 1
    path, frame_index, _fut = loader.requests[0]
    assert path == Path('/clips/a.mp4') and frame_index == 60    # 2.0 s at 30 fps
    assert clip.loaded is False and clip.texture is None


def test_a_finished_open_is_adopted_without_a_second_seek() -> None:
    loader = _ManualLoader()
    eff, clip = _effect(loader), _clip()
    eff._ensure_loaded(clip)
    cap = _Cap()
    loader.requests[0][2].set_result((cap, np.zeros((2, 4, 3), np.uint8), 60))
    eff.time = 2.5                           # the clock moved on while it opened

    eff._ensure_loaded(clip)

    assert clip.loaded and clip.cap is cap and clip.texture.size == (4, 2)
    assert clip.last_frame_index == 60
    # Playback continues from the decoded frame: same index now, +1 next frame.
    assert (eff._clock_index(clip) + clip.index_offset) == 60
    assert loader.collected_futures == [loader.requests[0][2]]


def test_a_file_that_will_not_open_is_tried_once() -> None:
    loader = _ManualLoader()
    eff, clip = _effect(loader), _clip()
    eff._ensure_loaded(clip)
    loader.requests[0][2].set_exception(RuntimeError('failed to open /clips/a.mp4'))

    for _ in range(5):
        eff._ensure_loaded(clip)

    assert clip.failed and not clip.loaded
    assert len(loader.requests) == 1         # no retry storm, one per frame before


def test_close_releases_a_capture_that_finishes_after_the_effect_is_gone() -> None:
    gate, cap = threading.Event(), _Cap()

    def slow_open(_path, frame_index):
        gate.wait(timeout=5.0)
        return cap, None, frame_index

    loader = _cl.ClipLoader()
    fut = loader.open_clip(Path('/clips/a.mp4'), 0, slow_open)
    loader.close()                           # effect destroyed mid-open
    gate.set()
    fut.result(timeout=5.0)
    loader._pool.shutdown(wait=True)

    assert cap.released is True


def test_a_collected_capture_is_left_to_its_owner_on_close() -> None:
    cap = _Cap()
    loader = _cl.ClipLoader()
    fut = loader.open_clip(Path('/clips/a.mp4'), 0, lambda _p, i: (cap, None, i))
    fut.result(timeout=5.0)
    loader.collected(fut)
    loader.close()
    loader._pool.shutdown(wait=True)

    assert cap.released is False
