"""Blocking audio-device work, run off the render thread one job at a time.

Why: a source switch stops the reader (up to 3 s), closes the stream (up to
3 s) and opens PortAudio, which has hung for minutes when OBS held
PipeWire's JACK shim (2026-09-14).  With capture in the audio process the
same call is a waited round trip with a 300 s ceiling.  Run from a key
press or the Control Room that froze the picture (core audit 2026-11-25
P2-8).  Restarting capture after the audio helper dies had the same cost.

How: :class:`AudioJobs` keeps an ordered queue keyed by job kind.  Submitting
a kind that is already queued (not yet running) replaces it, so three quick
source picks open one stream, not three.  A single daemon worker drains the
queue and exits when it is empty; jobs therefore never overlap, which the
capture layer requires (its open path is not reentrant).  Results are
collected by :meth:`drain` on the render thread, which shows them.

Usage::

    jobs = AudioJobs()
    jobs.submit('source', lambda: manager.select_source(3), label='Monitor')
    ...per frame:
    for result in jobs.drain():
        show(result)
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AudioJobResult:
    """One finished job: ``error`` is None on success, else what it raised."""

    kind: str
    label: str
    value: Any = None
    error: BaseException | None = None


class AudioJobs:
    """Serial background runner for blocking audio-device calls.

    Thread-safety: :meth:`submit`, :meth:`busy`, :meth:`drain` and
    :meth:`wait_idle` may be called from any thread.  Each job runs on the
    worker thread with no lock held.
    """

    def __init__(self, thread_name: str = 'uv-audio-jobs') -> None:
        self._thread_name = thread_name
        self._cond = threading.Condition()
        self._queue: dict[str, tuple[Callable[[], Any], str]] = {}
        self._running: str | None = None
        self._worker: threading.Thread | None = None
        self._done: list[AudioJobResult] = []

    def submit(self, kind: str, fn: Callable[[], Any], label: str = '') -> None:
        """Queue ``fn``; a queued job of the same ``kind`` is replaced."""
        with self._cond:
            self._queue.pop(kind, None)        # re-insert: keeps arrival order
            self._queue[kind] = (fn, label)
            if self._worker is None:
                self._worker = threading.Thread(target=self._run,
                                                name=self._thread_name, daemon=True)
                self._worker.start()

    def busy(self, kind: str | None = None) -> bool:
        """Whether a job (of ``kind``, or any) is queued or running."""
        with self._cond:
            if kind is None:
                return self._running is not None or bool(self._queue)
            return self._running == kind or kind in self._queue

    def drain(self) -> list[AudioJobResult]:
        """Return and forget the results finished since the last call."""
        with self._cond:
            done, self._done = self._done, []
        return done

    def wait_idle(self, timeout_s: float) -> bool:
        """Block until nothing is queued or running; False on timeout."""
        with self._cond:
            return self._cond.wait_for(
                lambda: self._running is None and not self._queue, timeout_s)

    def _run(self) -> None:
        while True:
            with self._cond:
                if not self._queue:
                    self._worker = None
                    self._cond.notify_all()
                    return
                kind = next(iter(self._queue))
                fn, label = self._queue.pop(kind)
                self._running = kind
            try:
                result = AudioJobResult(kind, label, value=fn())
            except Exception as exc:
                log.warning('Audio job %s failed: %s', kind, exc)
                result = AudioJobResult(kind, label, error=exc)
            with self._cond:
                self._running = None
                self._done.append(result)
                self._cond.notify_all()
