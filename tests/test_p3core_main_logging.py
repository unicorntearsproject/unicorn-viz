"""P3-45 (core audit 2026-11-25): early and worker-thread errors reach the log.

* A worker-thread crash went to stderr only; ``_install_exception_logging``
  now also sets ``threading.excepthook`` to log it.
* The runtime-store quarantine ERROR is logged while ``_apply_menu_logging``
  runs, before any handler exists; ``_EarlyRecords`` holds such records so
  ``main()`` can replay them once file logging is up.
"""
from __future__ import annotations

import logging
import sys
import threading
from types import SimpleNamespace

import pytest

import unicornviz.__main__ as main_mod


@pytest.fixture
def _restore_hooks():
    saved = (sys.excepthook, threading.excepthook)
    yield
    sys.excepthook, threading.excepthook = saved


def _hook_args(exc: BaseException) -> SimpleNamespace:
    return SimpleNamespace(exc_type=type(exc), exc_value=exc,
                           exc_traceback=exc.__traceback__,
                           thread=SimpleNamespace(name='remote-rx'))


def test_thread_exceptions_are_logged(_restore_hooks, caplog) -> None:
    main_mod._install_exception_logging()
    with caplog.at_level(logging.CRITICAL, logger='unicornviz.__main__'):
        threading.excepthook(_hook_args(ValueError('worker died')))
    rec = [r for r in caplog.records if 'remote-rx' in r.getMessage()]
    assert rec and rec[0].exc_info[1].args == ('worker died',)


def test_thread_system_exit_is_ignored(_restore_hooks, caplog) -> None:
    main_mod._install_exception_logging()
    with caplog.at_level(logging.DEBUG, logger='unicornviz.__main__'):
        threading.excepthook(_hook_args(SystemExit(0)))
    assert not caplog.records


def test_early_records_hold_a_quarantine_error(tmp_path) -> None:
    state = tmp_path / 'global_state.json'
    state.write_text('{not json', encoding='utf-8')
    cfg = SimpleNamespace(
        get=lambda section, key, default=None: str(state) if key == 'path' else default,
        set_override=lambda *_a: None)
    early = main_mod._EarlyRecords()
    root = logging.getLogger()
    root.addHandler(early)
    try:
        main_mod._apply_menu_logging(cfg, SimpleNamespace(log_level=None))
    finally:
        root.removeHandler(early)
    assert any(r.levelno == logging.ERROR and 'could not be loaded' in r.getMessage()
               for r in early.records)
