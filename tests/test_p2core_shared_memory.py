"""Shared-memory lifetime in remote_objects (core audit 2026-11-25, P2-11, P2-12).

* P2-11: segments were unlinked only by the helper's own clean exit, so a
  helper crash, SIGKILL or SIGTERM left them in the RAM-backed /dev/shm until
  reboot.  Segments are now named after their helper (the sweep is pending).
* P2-12: ``SharedMemory(track=False)`` is Python 3.13+; on 3.11/3.12 every
  array of SHM_MIN_BYTES or more raised TypeError.
"""
from __future__ import annotations

import importlib.util
import os
import sys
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
