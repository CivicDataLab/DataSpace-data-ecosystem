"""
Keeps the uploader inside DataSpace's limits, across every upload on this server:

  - at most `posts_per_hour` POSTs in any rolling hour (DataSpace allows 1,000 per IP per
    hour and counts reads too; we stay under, default 900, until the server's IP is exempted);
  - at least 1.1 seconds between two new datasets (two datasets created in the same second
    get the same slug on DataSpace's main branch, and the second fails).

The record of recent calls lives in the ledger (CallLog), so the limits hold across runs and
across processes: every upload, `cds progress` and `cds ledger rebuild` share it.
"""

import time
from collections.abc import Callable
from typing import Protocol

import structlog

logger = structlog.get_logger(__name__)

HOUR = 3600.0
MIN_SECONDS_BETWEEN_CREATES = 1.1
MIN_WAIT_SECONDS = 0.1  # a call exactly an hour old still counts; wait past it


class CallLog(Protocol):
    def count_since(self, kind: str, since: float) -> int: ...
    def oldest_since(self, kind: str, since: float) -> float | None: ...
    def latest(self, kind: str) -> float | None: ...
    def add(self, kind: str, at: float) -> None: ...


class MemoryCallLog:
    def __init__(self) -> None:
        self.calls: list[tuple[str, float]] = []

    def count_since(self, kind: str, since: float) -> int:
        return sum(1 for k, at in self.calls if k == kind and at >= since)

    def oldest_since(self, kind: str, since: float) -> float | None:
        return min((at for k, at in self.calls if k == kind and at >= since), default=None)

    def latest(self, kind: str) -> float | None:
        return max((at for k, at in self.calls if k == kind), default=None)

    def add(self, kind: str, at: float) -> None:
        self.calls.append((kind, at))


class UploadPacer:
    def __init__(
        self,
        calls: CallLog,
        posts_per_hour: int,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._calls = calls
        self._limit = posts_per_hour
        self._clock = clock
        self._sleep = sleep

    def before_post(self) -> None:
        """
        Waits, if needed, until one more POST fits in the rolling hour; then counts it. The
        budget is checked again after every wait, because another process sharing the call
        log (an upload beside `cds progress` or `cds ledger rebuild`) may have used the room.
        """
        while True:
            now = self._clock()
            if self._calls.count_since("post", now - HOUR) < self._limit:
                break
            oldest = self._calls.oldest_since("post", now - HOUR) or now
            wait = max(oldest + HOUR - now, MIN_WAIT_SECONDS)
            logger.info("pausing to stay under DataSpace's hourly limit", seconds=round(wait))
            self._sleep(wait)
        self._calls.add("post", self._clock())

    def before_create(self) -> None:
        """Waits until the last new dataset was created at least 1.1 seconds ago."""
        latest = self._calls.latest("create")
        if latest is not None:
            gap = self._clock() - latest
            if gap < MIN_SECONDS_BETWEEN_CREATES:
                self._sleep(MIN_SECONDS_BETWEEN_CREATES - gap)
        self._calls.add("create", self._clock())
