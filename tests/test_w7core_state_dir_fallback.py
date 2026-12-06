"""Read-only install prefix: state, recordings, screenshots (A-P2-13 remainder).

Tools audit 2026-11-25 A-P2-13: rpm/deb installs (``/opt/unicorn-viz``) and
all-users Windows installs are not writable by a normal user.  Logs already
fell back to a per-user folder; ``runtime/`` state and the recording and
screenshot folders still resolved under APP_ROOT.  They now use the same
per-user base (``paths.user_state_dir``) only when APP_ROOT cannot be
written.  The read-only prefix is a scratch directory with mode 0555.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from unicornviz import __main__ as main_module
from unicornviz import paths
from unicornviz.recording import Recorder
from unicornviz.runtime_state import RuntimeStateStore


@pytest.fixture
def state_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    state = tmp_path / 'state'
    monkeypatch.setenv('XDG_STATE_HOME', str(state))
    monkeypatch.setattr(sys, 'platform', 'linux')
    return state / 'unicorn-viz'


@pytest.fixture
def read_only_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state_home: Path):
    if os.name != 'posix' or os.geteuid() == 0:
        pytest.skip('needs POSIX permissions and a non-root user')
    prefix = tmp_path / 'opt-unicorn-viz'
    prefix.mkdir()
    prefix.chmod(0o555)
    monkeypatch.setattr(paths, 'APP_ROOT', prefix)
    yield prefix, state_home
    prefix.chmod(0o755)


@pytest.fixture
def writable_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state_home: Path):
    root = tmp_path / 'checkout'
    root.mkdir()
    monkeypatch.setattr(paths, 'APP_ROOT', root)
    return root, state_home


def test_writable_root_resolves_exactly_as_before(writable_root) -> None:
    root, state = writable_root
    for rel in ('runtime/global_state.json', 'runtime/presets.json'):
        assert paths.resolve_writable_path(rel) == paths.resolve_path(rel) == root / rel
    for rel in ('recordings', 'screenshots'):
        assert paths.resolve_writable_path(rel, is_dir=True) == root / rel
    assert not (root / 'runtime').exists()   # resolving creates nothing
    assert not state.exists()


def test_writable_root_store_writes_under_app_root(writable_root) -> None:
    root, state = writable_root
    store = RuntimeStateStore('runtime/global_state.json')
    store.set('probe', 1)
    store.save()
    assert store.path == root / 'runtime' / 'global_state.json'
    assert store.path.is_file()
    assert not state.exists()


def test_read_only_root_state_falls_back_to_user_dir(read_only_root) -> None:
    prefix, state = read_only_root
    store = RuntimeStateStore('runtime/global_state.json')
    store.set('probe', 1)
    store.save()
    assert store.path == state / 'runtime' / 'global_state.json'
    assert store.path.is_file()
    assert not (prefix / 'runtime').exists()


def test_read_only_root_media_folders_fall_back(read_only_root) -> None:
    _prefix, state = read_only_root
    assert paths.resolve_writable_path('screenshots', is_dir=True) == state / 'screenshots'
    rec = Recorder.__new__(Recorder)
    rec.set_directory('recordings')
    assert rec._directory == state / 'recordings'  # noqa: SLF001


def test_absolute_paths_are_never_redirected(read_only_root) -> None:
    prefix, _state = read_only_root
    target = prefix / 'runtime' / 'global_state.json'
    assert paths.resolve_writable_path(target) == target


def test_read_only_existing_file_in_writable_dir_falls_back(writable_root) -> None:
    if os.name != 'posix' or os.geteuid() == 0:
        pytest.skip('needs POSIX permissions and a non-root user')
    root, state = writable_root
    shipped = root / 'runtime' / 'presets.json'
    shipped.parent.mkdir()
    shipped.write_text('{}', encoding='utf-8')
    shipped.chmod(0o444)
    try:
        resolved = paths.resolve_writable_path('runtime/presets.json')
        assert resolved == state / 'runtime' / 'presets.json'
        assert shipped.read_text(encoding='utf-8') == '{}'   # not moved or migrated
    finally:
        shipped.chmod(0o644)


def test_logs_share_the_same_per_user_base(state_home: Path) -> None:
    assert paths.user_state_dir() == state_home
    assert main_module._user_log_dir() == state_home / 'logs'  # noqa: SLF001
