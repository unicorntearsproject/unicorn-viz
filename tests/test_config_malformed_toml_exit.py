"""P2-3 (audit 2026-11-25): a malformed config file exits cleanly, not with a traceback.

``Config`` was built outside any ``try`` before logging existed, so a TOML
syntax error (the classic one: a Windows path in double quotes) reached the
terminal as a raw ``TOMLDecodeError`` traceback, and under ``pythonw`` the app
simply did not start.  Startup now prints one line naming the file, line and
column and exits 2; it never falls back to defaults and never touches the file.
A scalar where a table belongs (``window = 5``) is a validation error, not an
``AttributeError`` from inside the validator.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from unicornviz import __main__ as main_module
from unicornviz.config import Config, ConfigFileError, ConfigValidationError

_BAD = b'[demo]\nmode = "sequential"\ndirectory = "C:\\Users\\me"\n'


def _write(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / 'bad.toml'
    path.write_bytes(data)
    return path


def test_config_names_the_file_line_and_column(tmp_path: Path) -> None:
    path = _write(tmp_path, _BAD)
    with pytest.raises(ConfigFileError) as info:
        Config(path)
    msg = str(info.value)
    assert str(path.resolve()) in msg
    assert 'line 3, column' in msg
    assert '\n' not in msg
    assert isinstance(info.value, ConfigValidationError)    # still a ValueError family


def test_main_exits_2_with_one_line_and_leaves_the_file_alone(tmp_path, monkeypatch, capsys) -> None:
    path = _write(tmp_path, _BAD)
    monkeypatch.setattr(sys, 'argv', ['unicorn-viz', '--config', str(path)])

    def _no_app(*_a, **_k):          # must never be reached
        raise AssertionError('startup went past a malformed config')
    monkeypatch.setattr(main_module, '_setup_logging', _no_app)

    with pytest.raises(SystemExit) as info:
        main_module.main()
    assert info.value.code == 2
    err = capsys.readouterr().err
    assert 'Traceback' not in err
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1, err
    assert str(path.resolve()) in lines[0] and 'line 3, column' in lines[0]
    assert path.read_bytes() == _BAD


def test_a_scalar_where_a_table_belongs_is_a_validation_error(tmp_path: Path) -> None:
    cfg = Config(_write(tmp_path, b'window = 5\n'))
    with pytest.raises(ConfigValidationError) as info:
        cfg.validate()
    assert 'window must be a table/object' in str(info.value)
