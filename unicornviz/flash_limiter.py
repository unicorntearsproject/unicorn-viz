"""Shared ceiling for full-frame flashes (photosensitivity safety).

Why: several parts of the show can flash the whole frame on a beat
(beat-flash-01's strobe, the Unicorn Tears effect).  Each capped itself at
3 Hz, the WCAG 2.x / ITU-R BT.1702 general-flash threshold, but they were not
counted together, so with two of them on the combined rate could pass 3 Hz.
One ``FullFrameFlashLimiter`` owned by the App is the single budget: every
full-frame flash asks it first and fires only when granted.

Reaching it: ``vj_api.request_full_frame_flash()`` -- controllers through
the ``vj_api`` they are handed, effects through ``VJApi.current()``.  With
no running app (tests, offscreen renders) or an older core without the
method, callers keep a local 3 Hz cap as the fallback.

Clock: frame time.  The App advances the limiter by each frame's ``dt``
(the same capped ``dt`` effects animate with), so the ceiling holds in shown
frames even across a stall, and tests drive it without a wall clock.  Not
thread-safe: main render thread only, like the effects that call it.

Example::

    limiter = FullFrameFlashLimiter()
    limiter.advance(dt)            # once per frame, by the App
    if limiter.request():          # before starting a full-frame flash
        start_flash()
"""

from __future__ import annotations

#: Absolute ceiling, flashes per second.  A limiter may be built slower,
#: never faster.
FULL_FRAME_FLASH_MAX_HZ = 3.0

# Lets a request at exactly the minimum interval through despite float drift
# in summed frame times (60 fps frames do not sum to 1/3 s exactly).
_TOLERANCE_S = 1e-6


class FullFrameFlashLimiter:
    """Grants at most ``max_hz`` full-frame flashes per second of frame time."""

    __slots__ = ('_min_interval', '_now', '_last_grant', '_granted', '_denied')

    def __init__(self, max_hz: float = FULL_FRAME_FLASH_MAX_HZ) -> None:
        hz = min(float(max_hz), FULL_FRAME_FLASH_MAX_HZ)
        if not hz > 0.0:
            hz = FULL_FRAME_FLASH_MAX_HZ
        self._min_interval = 1.0 / hz
        self._now = 0.0
        self._last_grant: float | None = None
        self._granted = 0
        self._denied = 0

    @property
    def min_interval(self) -> float:
        """Shortest gap between two granted flashes, in seconds."""
        return self._min_interval

    @property
    def counts(self) -> tuple[int, int]:
        """``(granted, denied)`` requests since construction."""
        return self._granted, self._denied

    def advance(self, dt: float) -> None:
        """Advance frame time by ``dt`` seconds (negative or NaN is ignored)."""
        dt = float(dt)
        if dt > 0.0:
            self._now += dt

    def request(self) -> bool:
        """Ask to start a full-frame flash now; True means go ahead.

        A grant is counted against the shared budget immediately, so call
        this only when the flash will actually be shown.
        """
        last = self._last_grant
        if last is not None and self._now - last < self._min_interval - _TOLERANCE_S:
            self._denied += 1
            return False
        self._last_grant = self._now
        self._granted += 1
        return True
