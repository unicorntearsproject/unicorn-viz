"""An unplugged APC must not spin the USB reader, and must come back on replug.

Regression tests for the midi-controllers audit 2026-11-27, P1-1 (the reader
looped flat out on "no device": 1.6 M calls in half a second) and P1-2
(nothing ever reopened the controller).  Hermetic and clock-free: libusb is
faked and the reader's waits are counted instead of slept.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_APC = Path(__file__).resolve().parent.parent / 'drop-ins' / 'midi-controllers-01' / 'apc_leds.py'
_NO_DEVICE = -4
_TIMEOUT = -7
_IO_ERROR = -1


@pytest.fixture(scope='module')
def apc():
    spec = importlib.util.spec_from_file_location('_test_apc_leds_reconnect', _APC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['_test_apc_leds_reconnect'] = mod
    spec.loader.exec_module(mod)
    return mod


class _FakeLibusb:
    def __init__(self, read_rcs, open_results=()) -> None:
        self.read_rcs = list(read_rcs)      # last one repeats
        self.open_results = list(open_results)
        self.transfers = 0
        self.opens = 0
        self.closed: list[int] = []
        self.claimed: list[int] = []

    def libusb_bulk_transfer(self, dev, ep, buf, length, xferred, timeout_ms):
        self.transfers += 1
        return self.read_rcs.pop(0) if len(self.read_rcs) > 1 else self.read_rcs[0]

    def libusb_open_device_with_vid_pid(self, ctx, vid, pid):
        self.opens += 1
        return self.open_results.pop(0) if self.open_results else 0

    def libusb_set_auto_detach_kernel_driver(self, dev, on): return 0

    def libusb_claim_interface(self, dev, iface):
        self.claimed.append(dev)
        return 0

    def libusb_release_interface(self, dev, iface): return 0
    def libusb_close(self, dev): self.closed.append(dev)
    def libusb_exit(self, ctx): return None
    def libusb_strerror(self, rc): return b'No such device' if rc == _NO_DEVICE else b'error'


class _CountedWaits:
    """Stands in for the reader's stop event: records waits, never sleeps,
    and stops the loop after ``limit`` of them."""

    def __init__(self, io, limit: int) -> None:
        self._io = io
        self._limit = limit
        self.waits: list[float] = []

    def wait(self, timeout: float) -> bool:
        self.waits.append(timeout)
        if len(self.waits) >= self._limit:
            self._io._running = False
            return True
        return False

    def set(self) -> None: ...
    def clear(self) -> None: ...


def _io(apc, monkeypatch, lib, wait_limit):
    monkeypatch.setattr(apc, '_load_libusb', lambda: lib)
    io = apc._LibUsbIO()
    io._ctx, io._dev = 7, 1                 # "open" without touching hardware
    io._running = True
    io._stop_evt = _CountedWaits(io, wait_limit)
    return io


def test_no_device_stops_the_transfers_instead_of_spinning(apc, monkeypatch):
    lib = _FakeLibusb([_NO_DEVICE])
    io = _io(apc, monkeypatch, lib, wait_limit=5)

    io._read_loop()

    assert lib.transfers == 1               # one failed read, then lost
    assert io.lost and io.available and io.paused
    assert io._stop_evt.waits == [io._RECONNECT_INTERVAL_S] * 5
    assert lib.opens == 4                   # one attempt per interval
    assert lib.closed == [1]                # the dead handle is closed once


def test_other_read_errors_are_paced_then_treated_as_lost(apc, monkeypatch):
    lib = _FakeLibusb([_IO_ERROR])
    limit = apc._LibUsbIO._READ_ERRORS_BEFORE_LOST
    io = _io(apc, monkeypatch, lib, wait_limit=limit)

    io._read_loop()

    assert lib.transfers == limit           # bounded: one per backoff wait
    assert io._stop_evt.waits[:limit - 1] == [io._READ_ERROR_BACKOFF_S] * (limit - 1)
    assert io.lost


def test_poll_timeouts_are_not_errors(apc, monkeypatch):
    lib = _FakeLibusb([_TIMEOUT] * 50 + [_NO_DEVICE])
    io = _io(apc, monkeypatch, lib, wait_limit=1)

    io._read_loop()

    assert lib.transfers == 51
    assert io._stop_evt.waits == [io._RECONNECT_INTERVAL_S]   # no backoff waits


def test_replug_reopens_claims_and_requests_a_repaint(apc, monkeypatch):
    # read fails -> lost; first reopen finds nothing; second finds handle 2,
    # after which reads time out normally until the loop is stopped.
    lib = _FakeLibusb([_NO_DEVICE, _TIMEOUT, _TIMEOUT, _NO_DEVICE], open_results=[0, 2])
    io = _io(apc, monkeypatch, lib, wait_limit=3)

    io._read_loop()

    assert lib.closed == [1]
    assert lib.claimed == [2]
    assert io._dev == 2
    assert io.consume_repaint_request() is True


def test_led_pushes_are_dropped_while_lost(apc, monkeypatch):
    lib = _FakeLibusb([_NO_DEVICE])
    io = _io(apc, monkeypatch, lib, wait_limit=1)
    io._lost = True

    assert io.write(bytes([0x90, 1, 5])) is True
    io.drain()

    assert io._writer is None               # nothing queued, no thread started
    assert lib.transfers == 0


def test_a_write_that_finds_no_device_marks_it_lost(apc, monkeypatch):
    lib = _FakeLibusb([_NO_DEVICE])
    io = _io(apc, monkeypatch, lib, wait_limit=1)

    with io._dev_lock:
        io._transfer(lib, bytes([0x09, 0x90, 1, 5]))

    assert io.lost
    assert io._timeouts_in_a_row == 0       # not counted as a timeout outage
