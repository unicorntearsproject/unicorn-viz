"""Regression test for training_daemon.py: audit 2026-11-25 P2-2.

On Ctrl+C / SIGTERM the daemon's handler raises SystemExit, which the wait
around the app swallowed; the app (in its own session, so it never got the
signal) kept running while the packager moved its corpus.  The daemon must
stop the app and wait for it before packaging.  No real process is started.
"""
from __future__ import annotations

import importlib.util
import signal
from pathlib import Path

import pytest

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / 'drop-ins' / 'training-kit-01' / 'tools' / 'training_daemon.py'
)
_PREV_HANDLERS = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
_SPEC = importlib.util.spec_from_file_location('w3tk_training_daemon', _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)
# Importing the daemon installs its process-wide signal handlers; give
# pytest its own back.
signal.signal(signal.SIGINT, _PREV_HANDLERS[0])
signal.signal(signal.SIGTERM, _PREV_HANDLERS[1])


class _FakeApp:
    """Stands in for the unicorn-viz Popen: the first wait() is interrupted."""

    def __init__(self, interrupt: type[BaseException] | None) -> None:
        self.pid = 4242
        self._interrupt = interrupt
        self.returncode: int | None = None
        self.calls: list[str] = []

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append('wait')
        if self._interrupt is not None:
            exc, self._interrupt = self._interrupt, None
            raise exc()
        self.returncode = -15 if 'terminate' in self.calls else 0
        return self.returncode

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.calls.append('terminate')

    def kill(self) -> None:
        self.calls.append('kill')


@pytest.mark.parametrize('interrupt', [SystemExit, KeyboardInterrupt])
def test_interrupted_wait_stops_the_app_before_returning(interrupt) -> None:
    app = _FakeApp(interrupt)

    _MOD._wait_for_app(app)

    assert 'terminate' in app.calls
    assert app.calls.index('terminate') < len(app.calls) - 1  # waited after terminate
    assert app.poll() is not None  # the app is gone before packaging starts


def test_normal_exit_does_not_terminate() -> None:
    app = _FakeApp(None)

    _MOD._wait_for_app(app)

    assert app.calls == ['wait']
    assert app.poll() == 0
