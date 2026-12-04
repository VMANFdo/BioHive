
"""Simulated time. Nothing in the simulator calls datetime.now(): everything asks the clock,
so a 5-minute scenario runs in milliseconds and every run is repeatable."""

from datetime import datetime, timedelta, timezone

class SimClock:
    def __init__(self, start:datetime | None = None):
        self.start = start or datetime(2026, 12, 3, 9, 0, 0, tzinfo=timezone.utc)
        self._now = self.start

    def now(self) -> datetime:
        return self._now

    def advance(self,seconds:float)-> None:
        self._now += timedelta(seconds=seconds)

    def elapsed(self) -> float:
        return (self._now - self.start).total_seconds()

    
