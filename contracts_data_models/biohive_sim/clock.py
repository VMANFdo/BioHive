"""One clock (rule 13). Every agent asks the clock; nothing calls datetime.now() for decisions.

SimClock is the discrete clock of mode A: a 10-minute scenario runs in a second and every run
with the same seed is identical. Mode B would use a scaled real-time clock with the same
interface (now / advance / elapsed).
"""
from __future__ import annotations


class SimClock:
    def __init__(self, start: float = 0.0):
        self._now = float(start)
        self.start = float(start)

    def now(self) -> float:
        """Simulated seconds since scenario start."""
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds

    def elapsed(self) -> float:
        return self._now - self.start
