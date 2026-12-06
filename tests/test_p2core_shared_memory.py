"""Shared-memory lifetime in remote_objects (core audit 2026-11-25, P2-11, P2-12).

* P2-11: segments were unlinked only by the helper's own clean exit, so a
  helper crash, SIGKILL or SIGTERM left them in the RAM-backed /dev/shm until
  reboot.  Segments are named after their helper, and the main process
  unlinks a helper's segments once it sees that helper exit.
* P2-12: ``SharedMemory(track=False)`` is Python 3.13+; on 3.11/3.12 every
  array of SHM_MIN_BYTES or more raised TypeError.
"""
from __future__ import annotations

import importlib.util
import os
import signal
import sys
import time
from multiprocessing import resource_tracker, shared_memory
from pathlib import Path

import numpy as np
import pytest

from unicornviz import remote_objects as ro

_FACTORY = Path(__file__).resolve().parent / 'fixtures' / 'remote_toy.py'
_spec = importlib.util.spec_from_file_location('_remote_toy_fixture', _FACTORY)
if _spec.name in sys.modules:
    remote_toy = sys.modules[_spec.name]
else:
    remote_toy = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = remote_toy
    _spec.loader.exec_module(remote_toy)


def _until(pred, timeout: float = 5.0) -> bool:
    """Bounded wait for the helper process (it runs on its own clock)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.005)
    return False


@pytest.mark.skipif(not os.path.isdir('/dev/shm'), reason='needs /dev/shm (Linux)')
def test_a_killed_helper_leaves_no_segments_behind() -> None:
    host = ro.RemoteHost.spawn(str(_FACTORY), 'build', module_name=_spec.name)
    try:
        a = remote_toy.Player()
        ro.attach_shadows(host, {'a': a}, {remote_toy.Player: remote_toy.POLICY})
        n = (ro.SHM_MIN_BYTES // 4) * 3
        assert a.load(n) == 'loaded'
        assert _until(lambda: a.samples.size == n)
        names = list(host.importer._cache)
        assert names, 'the array should have arrived through shared memory'
        assert all(os.path.exists(f'/dev/shm/{name}') for name in names)
        os.kill(host.proc.pid, signal.SIGKILL)       # the helper this test spawned
        host._rx.join(5.0)                           # it sweeps once the helper is reaped
        assert not host._rx.is_alive()
        left = [name for name in names if os.path.exists(f'/dev/shm/{name}')]
        assert left == [], f'segments left in /dev/shm: {left}'
        assert float(a.samples[-1]) == n - 1    # our mapping outlives the unlink
    finally:
        host.close()


def test_sweep_touches_only_that_helpers_segments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ro, '_SHM_DIR', str(tmp_path))
    names = ('uvro_123_aaaaaaaaaaaa', 'uvro_123_0123456789ab', 'uvro_1234_cccccccccccc',
             'psm_dd', 'x_uvro_123_eeeeeeeeeeee', 'uvro_123_short', 'uvro_123_ffffffffffff.x')
    for name in names:
        (tmp_path / name).write_bytes(b'')
    assert ro.sweep_helper_segments(123) == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(names[2:])


def test_sweep_without_a_shm_directory_is_a_no_op(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ro, '_SHM_DIR', str(tmp_path / 'absent'))
    assert ro.sweep_helper_segments(123) == 0


@pytest.fixture
def python_311_shared_memory(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """SharedMemory as Python 3.11/3.12 has it: no ``track`` argument."""
    real = shared_memory.SharedMemory

    def _no_track(*args, **kwargs):
        if 'track' in kwargs:
            raise TypeError("__init__() got an unexpected keyword argument 'track'")
        return real(*args, **kwargs)

    unregistered: list[str] = []
    real_unregister = resource_tracker.unregister

    def _unregister(name: str, rtype: str) -> None:
        unregistered.append(name)
        real_unregister(name, rtype)

    monkeypatch.setattr(shared_memory, 'SharedMemory', _no_track)
    monkeypatch.setattr(resource_tracker, 'unregister', _unregister)
    monkeypatch.setattr(ro, '_SHM_HAS_TRACK', False)
    return unregistered


@pytest.mark.skipif(os.name != 'posix', reason='the resource tracker is POSIX-only')
def test_publishing_a_large_array_works_without_track(
    python_311_shared_memory: list[str],
) -> None:
    exporter = ro._ShmExporter()
    try:
        name, shape, dtype = exporter.share(np.arange(ro.SHM_MIN_BYTES // 4, dtype=np.float32))
        # Kept out of the tracker, or it would unlink the segment at our exit.
        assert python_311_shared_memory == [f'/{name}']
        arr = ro._ShmImporter().attach(name, shape, dtype)
        assert python_311_shared_memory == [f'/{name}', f'/{name}']
        assert float(arr[-1]) == ro.SHM_MIN_BYTES // 4 - 1
        del arr
    finally:
        exporter.close()


def test_helper_segments_carry_the_helper_pid() -> None:
    exporter = ro._ShmExporter()
    try:
        name, _, _ = exporter.share(np.zeros(16, dtype=np.uint8))
        assert name.startswith(f'uvro_{os.getpid()}_')
    finally:
        exporter.close()
