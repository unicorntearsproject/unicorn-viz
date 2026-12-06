"""P2-1 (audit 2026-11-25): a quit before the main loop aborted the teardown.

``_keystroke_logger`` was first assigned deep inside ``run()``, but teardown
read it outside a guarded step.  Esc on the splash, a failed required audio
start, a bad ``[midi] cc_map`` key or "No effects found" all quit before that
point: ``AttributeError`` with ``_shutdown_complete`` already true, so the
audio/MIDI stop, the runtime-state save and the GL/SDL teardown never ran (and
in ``__main__`` the error replaced the original exception).

Also covered: a Ctrl+C (``KeyboardInterrupt``) landing inside one teardown
step skips only that step; the runtime-state save and SDL teardown still run.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import unicornviz.app as app_mod
from unicornviz.app import App
from unicornviz.config import Config


@pytest.fixture
def sdl(monkeypatch):
    calls: list[str] = []

    def f(name):
        return lambda *_a, **_k: calls.append(name)
    monkeypatch.setattr(app_mod, 'sdl2', SimpleNamespace(
        SDL_GL_DeleteContext=f('GL context'), SDL_DestroyWindow=f('window'), SDL_Quit=f('SDL')))
    return calls


class _Stopper:
    def __init__(self, log: list[str], name: str, exc: BaseException | None = None) -> None:
        self._log, self._name, self._exc = log, name, exc

    def stop(self) -> None:
        self._log.append(self._name)
        if self._exc is not None:
            raise self._exc


def _real_app(log: list[str]) -> App:
    """A real, freshly constructed App (no window, GL, audio or MIDI opened)."""
    app = App(Config(Path('tests') / '_missing_config_for_tests.toml'))
    app._audio_manager = _Stopper(log, 'audio manager')
    app._midi_manager = _Stopper(log, 'MIDI manager')
    app._runtime_state.save = lambda: log.append('runtime state save')
    return app


def test_quitting_before_the_main_loop_runs_the_whole_teardown(sdl) -> None:
    log: list[str] = []
    app = _real_app(log)
    app._quit_during_startup(None)               # Esc on the splash: must not raise
    assert log == ['audio manager', 'MIDI manager', 'runtime state save']
    assert sdl[-1] == 'SDL'
    app.ensure_shutdown()                        # __main__'s finally: a no-op now
    assert log.count('runtime state save') == 1


def test_ensure_shutdown_after_an_early_run_failure_saves_state(sdl) -> None:
    log: list[str] = []
    app = _real_app(log)
    app.ensure_shutdown()                        # run() raised before the main loop
    assert 'runtime state save' in log and sdl[-1] == 'SDL'


def test_ctrl_c_inside_a_teardown_step_skips_only_that_step(sdl, caplog) -> None:
    import logging
    log: list[str] = []
    app = _real_app(log)
    app._keystroke_logger = None                 # as after run(): isolate this case from P2-1
    app._audio_manager = _Stopper(log, 'audio manager', KeyboardInterrupt())
    with caplog.at_level(logging.WARNING, logger='unicornviz.app'):
        app.ensure_shutdown()                    # must not raise KeyboardInterrupt
    assert log == ['audio manager', 'MIDI manager', 'runtime state save']
    assert sdl[-1] == 'SDL'
    assert any('audio manager interrupted' in r.getMessage() for r in caplog.records)
