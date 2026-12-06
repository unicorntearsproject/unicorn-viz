"""Audio source switches and helper recovery stay off the render thread.

Core audit 2026-11-25 P2-8: a source switch (reader join, stream close,
PortAudio open; or a waited helper call with a 300 s ceiling) ran on the
render thread, and so did the in-process restart after the audio helper
died.  That restart also came back with the boot profile in the analyzer
(09-30 P3-3) and the boot-time source, saved over the session's choice.

Everything here uses fakes gated by events: no audio device, no helper
process, no sleeps on the success path.
"""
from __future__ import annotations

import threading
from unittest.mock import patch

from unicornviz.audio import capture as capture_mod
from unicornviz.audio.capture import AudioCapture
from unicornviz.audio.jobs import AudioJobs
from unicornviz.config import Config

_WAIT = 5.0          # generous ceiling; only reached when a test fails


# -- AudioJobs ---------------------------------------------------------------

def test_jobs_run_in_order_and_report_results() -> None:
    jobs = AudioJobs()
    gate = threading.Event()
    order: list[str] = []

    def first() -> str:
        gate.wait(_WAIT)
        order.append('first')
        return 'one'

    jobs.submit('recover', first)
    jobs.submit('source', lambda: order.append('second') or 'two', label='B')
    assert jobs.busy()
    gate.set()
    assert jobs.wait_idle(_WAIT)
    assert order == ['first', 'second']
    done = jobs.drain()
    assert [(r.kind, r.value, r.label) for r in done] == [
        ('recover', 'one', ''), ('source', 'two', 'B')]
    assert jobs.drain() == []


def test_a_queued_switch_is_replaced_by_the_newest() -> None:
    """Three quick picks while a switch is running open one stream, not three."""
    jobs = AudioJobs()
    gate = threading.Event()
    ran: list[int] = []
    jobs.submit('recover', lambda: gate.wait(_WAIT))
    for n in (1, 2, 3):
        jobs.submit('source', lambda n=n: ran.append(n))
    gate.set()
    assert jobs.wait_idle(_WAIT)
    assert ran == [3]


def test_a_failing_job_is_reported_and_the_worker_continues() -> None:
    jobs = AudioJobs()

    def boom() -> None:
        raise RuntimeError('open failed')

    jobs.submit('source', boom)
    assert jobs.wait_idle(_WAIT)
    jobs.submit('recover', lambda: 'ok')
    assert jobs.wait_idle(_WAIT)
    done = jobs.drain()
    assert isinstance(done[0].error, RuntimeError)
    assert done[1].value == 'ok' and done[1].error is None


# -- App wiring ----------------------------------------------------------------

class _Overlays:
    def __init__(self) -> None:
        self.flashes: list[str] = []

    def flash_message(self, msg: str, duration: float) -> None:
        self.flashes.append(msg)


class _BlockingManager:
    """The AudioManager surface App uses; device calls wait for ``gate``."""

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.calls: list[tuple] = []

    def list_sources(self) -> list[str]:
        return ['Speakers Monitor', 'Line In']

    def source_is_output_flags(self) -> list[bool]:
        return [True, True]

    def select_source(self, index: int) -> str:
        self.calls.append(('select', index))
        self.gate.wait(_WAIT)
        return self.list_sources()[index]

    def cycle_source(self, delta: int) -> str:
        self.calls.append(('cycle', delta))
        self.gate.wait(_WAIT)
        return 'Line In'

    def get_profile_key(self) -> str:
        return 'dubstep'

    def set_profile(self, name: str) -> None:
        self.calls.append(('profile', name))

    def start(self, timeout_s: float | None = None) -> None:
        self.calls.append(('start', timeout_s))
        self.gate.wait(_WAIT)


def _app(manager):
    from unicornviz.app import App  # noqa: PLC0415
    app = App.__new__(App)
    app.cfg = Config()
    app._audio_manager = manager
    app._audio_host = None
    app._audio_host_died = False
    app._audio_source_rows = []
    app._audio_source_dividers = set()
    app._overlays = _Overlays()
    app._boot_profile = 'full'
    return app


def _returns_while_blocked(fn) -> tuple[bool, list]:
    """Run ``fn`` on a thread; True if it returned within the ceiling."""
    out: list = []
    t = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    t.start()
    t.join(_WAIT / 2)
    return not t.is_alive(), out


def test_select_returns_before_the_device_switch_finishes() -> None:
    manager = _BlockingManager()
    app = _app(manager)
    try:
        # Rows sort alphabetically: row 0 is candidate 1, "Line In".
        returned, out = _returns_while_blocked(lambda: app.select_audio_source(0))
        assert returned, 'select_audio_source blocked on the device switch'
        assert out == ['Audio source: switching to Line In...']
    finally:
        manager.gate.set()
    assert app._audio_jobs.wait_idle(_WAIT)
    assert manager.calls == [('select', 1)]
    app._tick_audio_process()                         # the frame loop's report
    assert app._overlays.flashes == ['Audio source: Line In']


def test_cycle_returns_before_the_device_switch_finishes() -> None:
    manager = _BlockingManager()
    app = _app(manager)
    try:
        returned, out = _returns_while_blocked(lambda: app.cycle_audio_source(1))
        assert returned, 'cycle_audio_source blocked on the device switch'
        assert out == ['Audio source: switching...']
    finally:
        manager.gate.set()
    assert app._audio_jobs.wait_idle(_WAIT)
    app._tick_audio_process()
    assert app._overlays.flashes == ['Audio source: Line In']


class _DeadHost:
    """Enough of a RemoteHost for detach_shadows: nothing registered."""

    class registry:  # noqa: N801 - mimics the attribute
        @staticmethod
        def items():
            return []


def test_helper_recovery_restarts_off_the_render_thread_with_session_profile() -> None:
    manager = _BlockingManager()
    app = _app(manager)
    app._audio_host = _DeadHost()
    app._audio_host_died = True
    try:
        returned, _ = _returns_while_blocked(app._tick_audio_process)
        assert returned, 'helper recovery blocked the frame loop on start()'
        assert app._audio_host is None
    finally:
        manager.gate.set()
    assert app._audio_jobs.wait_idle(_WAIT)
    kinds = [c[0] for c in manager.calls]
    # The session's profile reaches the local analyzer before capture restarts.
    assert kinds == ['profile', 'start']
    assert manager.calls[0] == ('profile', 'dubstep')


# -- Capture reloads the session's source choice -------------------------------

class _Store:
    def __init__(self, data) -> None:
        self.data = dict(data)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value) -> None:
        self.data[key] = value


def test_capture_start_reopens_the_sessions_source_not_the_boot_one() -> None:
    both = ['name:dev0', 'name:dev1']
    store = _Store({'audio': {'selected_source_key': 'name:dev0',
                              'viable_source_keys': both}})
    cap = AudioCapture(state_store=store)
    # The session (in the helper) picked dev1; the relay persisted it.
    store.data['audio'] = {'selected_source_key': 'name:dev1', 'viable_source_keys': both}
    opened: list = []
    cap._source_key_for_device = lambda d: f'name:dev{d}'
    cap.source_is_output_flags = lambda: [True, True]
    cap._open_stream = opened.append
    with patch.object(capture_mod, '_SD_AVAILABLE', True), \
            patch.object(capture_mod, '_candidate_monitor_devices', lambda *a, **k: [0, 1]):
        cap.start()
    assert opened == [1]
    assert store.data['audio']['selected_source_key'] == 'name:dev1'
