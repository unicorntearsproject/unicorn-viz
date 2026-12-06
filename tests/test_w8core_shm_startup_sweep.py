"""Startup sweep of dead helpers' shared memory (core audit 2026-11-25, P2-11).

A main process that crashed or was killed together with its audio helper
never saw the helper exit, so nothing unlinked that helper's segments and
they stayed in the RAM-backed /dev/shm until reboot.  At startup the app now
removes every ``uvro_<pid>_<hex12>`` segment whose pid is not running.

The logic tests run against a temporary directory standing in for /dev/shm.
The one real-/dev/shm test creates its own segments (one named after a pid
that has exited, one after this live process) and removes only those.
"""
from __future__ import annotations

import os
import subprocess
import sys
from multiprocessing import shared_memory
from pathlib import Path

import numpy as np
import pytest

from unicornviz import remote_objects as ro

_LINUX = sys.platform.startswith('linux')


def _dead_pid() -> int:
    """The pid of a child that has exited and been reaped."""
    child = subprocess.Popen([sys.executable, '-c', ''])  # noqa: S603
    child.wait()
    return child.pid


@pytest.fixture
def fake_shm(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(ro, '_SHM_DIR', str(tmp_path))
    monkeypatch.setattr(ro.sys, 'platform', 'linux')
    return tmp_path


def test_only_dead_pids_matching_our_exact_pattern_are_swept(
    monkeypatch: pytest.MonkeyPatch, fake_shm: Path,
) -> None:
    alive = {4242}
    monkeypatch.setattr(ro, '_pid_alive', lambda pid: pid in alive)
    swept = ['uvro_999_aaaaaaaaaaaa', 'uvro_31337_0123456789ab']
    kept = [
        'uvro_4242_bbbbbbbbbbbb',        # live pid
        'psm_1a2b3c4d',                  # Python's own default names
        'x_uvro_999_cccccccccccc',       # our prefix, not at the start
        'uvro_999_cccc',                 # wrong suffix length
        'uvro_999_CCCCCCCCCCCC',         # not our lower-case hex
        'uvro_999_cccccccccccc.bak',     # trailing text
        'uvro_0_cccccccccccc',           # pid 0 is never a helper
        'uvro_abc_cccccccccccc',         # not a pid
        'uvro__cccccccccccc',
        'sem.uvro_999_cccccccccccc',
    ]
    for name in swept + kept:
        (fake_shm / name).write_bytes(b'')
    assert ro.sweep_dead_segments() == 2
    assert sorted(p.name for p in fake_shm.iterdir()) == sorted(kept)


def test_no_shm_directory_is_a_no_op(
    monkeypatch: pytest.MonkeyPatch, fake_shm: Path,
) -> None:
    monkeypatch.setattr(ro, '_SHM_DIR', str(fake_shm / 'absent'))
    monkeypatch.setattr(ro, '_pid_alive', lambda pid: False)
    assert ro.sweep_dead_segments() == 0


@pytest.mark.parametrize('platform', ['win32', 'darwin'])
def test_other_platforms_do_not_sweep(
    monkeypatch: pytest.MonkeyPatch, fake_shm: Path, platform: str,
) -> None:
    monkeypatch.setattr(ro.sys, 'platform', platform)
    monkeypatch.setattr(ro, '_pid_alive', lambda pid: False)
    (fake_shm / 'uvro_999_aaaaaaaaaaaa').write_bytes(b'')
    assert ro.sweep_dead_segments() == 0
    assert (fake_shm / 'uvro_999_aaaaaaaaaaaa').exists()


def test_an_unremovable_segment_is_skipped(
    monkeypatch: pytest.MonkeyPatch, fake_shm: Path,
) -> None:
    monkeypatch.setattr(ro, '_pid_alive', lambda pid: False)
    for name in ('uvro_7_aaaaaaaaaaaa', 'uvro_7_bbbbbbbbbbbb'):
        (fake_shm / name).write_bytes(b'')
    real_unlink = os.unlink

    def _unlink(path: str) -> None:
        if path.endswith('aaaaaaaaaaaa'):
            raise PermissionError(path)
        real_unlink(path)

    monkeypatch.setattr(ro.os, 'unlink', _unlink)
    assert ro.sweep_dead_segments() == 1
    assert [p.name for p in fake_shm.iterdir()] == ['uvro_7_aaaaaaaaaaaa']


def test_pid_alive() -> None:
    assert ro._pid_alive(os.getpid())
    assert not ro._pid_alive(_dead_pid())


def test_segment_names_match_the_sweep_pattern() -> None:
    exporter = ro._ShmExporter()
    try:
        name, _, _ = exporter.share(np.zeros(16, dtype=np.uint8))
        match = ro._SHM_NAME_RE.fullmatch(name)
        assert match is not None and int(match.group(1)) == os.getpid()
    finally:
        exporter.close()


@pytest.mark.skipif(not (_LINUX and os.path.isdir('/dev/shm')),
                    reason='needs /dev/shm (Linux)')
def test_real_shm_dead_segment_removed_live_one_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dead = _dead_pid()
    token = os.urandom(6).hex()
    ours = {f'uvro_{dead}_{token}': False, f'uvro_{os.getpid()}_{token}': True}
    made: list[shared_memory.SharedMemory] = []
    try:
        # Only the names this test created count as ours: any other segment
        # in the real /dev/shm is reported alive, so the sweep never touches it.
        real_alive = ro._pid_alive
        monkeypatch.setattr(
            ro, '_pid_alive',
            lambda pid: real_alive(pid) if pid in (dead, os.getpid()) else True)
        for n in ours:
            made.append(shared_memory.SharedMemory(name=n, create=True, size=16,
                                                   track=False))
        assert ro.sweep_dead_segments() == 1
        for name, should_exist in ours.items():
            assert os.path.exists(f'/dev/shm/{name}') is should_exist
    finally:
        for shm in made:
            shm.close()
            if os.path.exists(f'/dev/shm/{shm.name}'):
                shm.unlink()
