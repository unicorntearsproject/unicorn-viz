"""Regression for tools audit 2026-11-25 A-P2-13: read-only installs start.

rpm/deb installs put APP_ROOT at ``/opt/unicorn-viz`` and an all-users
Windows install under Program Files; a normal user cannot create
``APP_ROOT/logs`` there, and ``_setup_logging`` raised ``PermissionError`` at
startup.  Logs (and the faulthandler file) now fall back to a per-user state
directory.  The "read-only prefix" is a scratch directory with mode 0555.
"""

from __future__ import annotations

import faulthandler
import logging
import os
import sys
from pathlib import Path

import pytest

from unicornviz import __main__ as main_module


class _StubCfg:
    def __init__(self, logs_dir: Path) -> None:
        self._logs_dir = logs_dir

    def get(self, *keys, default=None):
        if keys == ('logging', 'level'):
            return 'INFO'
        if keys == ('logging', 'directory'):
            return str(self._logs_dir)
        return default


@pytest.fixture
def read_only_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if sys.platform == 'win32' or os.geteuid() == 0:
        pytest.skip('needs POSIX permissions and a non-root user')
    prefix = tmp_path / 'opt-unicorn-viz'
    prefix.mkdir()
    prefix.chmod(0o555)
    state = tmp_path / 'state'
    monkeypatch.setenv('XDG_STATE_HOME', str(state))
    monkeypatch.setattr(sys, 'platform', 'linux')
    yield prefix, state / 'unicorn-viz' / 'logs'
    prefix.chmod(0o755)


def test_setup_logging_falls_back_to_user_state_dir(read_only_prefix) -> None:
    prefix, fallback = read_only_prefix
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    try:
        main_module._setup_logging(_StubCfg(prefix / 'logs'))
        files = [h.baseFilename for h in root.handlers if isinstance(h, logging.FileHandler)]
        assert len(files) == 1
        assert Path(files[0]).parent == fallback
        assert not (prefix / 'logs').exists()
    finally:
        for h in root.handlers:
            if isinstance(h, logging.FileHandler):
                h.close()
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])


def test_faulthandler_file_falls_back_too(read_only_prefix) -> None:
    prefix, fallback = read_only_prefix
    faulthandler.disable()
    main_module._faulthandler_file = None  # noqa: SLF001
    try:
        main_module._install_faulthandler(_StubCfg(prefix / 'logs'))
        assert Path(main_module._faulthandler_file.name).parent == fallback
    finally:
        fh = main_module._faulthandler_file
        faulthandler.disable()
        main_module._faulthandler_file = None  # noqa: SLF001
        if fh is not None:
            fh.close()


def test_writable_configured_dir_still_wins(tmp_path: Path) -> None:
    logs = tmp_path / 'logs'
    assert main_module._resolve_log_dir(_StubCfg(logs)) == logs
    assert logs.is_dir()
