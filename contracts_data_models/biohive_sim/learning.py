"""Learning and prediction helpers (component 27 + spec §10.1, §10.2 layer 2).

EstimatorStore  running mean / variance (Welford) per key, e.g. handling time per worker x SKU class.
                Agents read predictions from it; Resource Agents feed it real outcomes.
Ewma            arrivals-per-minute forecast for a zone.
EpsilonGreedy   bounded online choice among a few config values (advertise margin bandit).
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Optional, Sequence

from biohive_core.db import Db


@dataclass
class Stat:
    mean: float
    m2: float = 0.0
    n: int = 0

    @property
    def std(self) -> float:
        return math.sqrt(self.m2 / (self.n - 1)) if self.n > 1 else 0.0


class EstimatorStore:
    def __init__(self, db: Optional[Db] = None):
        self.db = db
        self._s: dict[str, Stat] = {}

    def predict(self, key: str, default: float) -> float:
        s = self._s.get(key)
        return s.mean if s and s.n else default

    def update(self, key: str, x: float) -> None:
        s = self._s.setdefault(key, Stat(mean=x, n=0))
        s.n += 1
        d = x - s.mean
        s.mean += d / s.n
        s.m2 += d * (x - s.mean)

    def flush(self) -> None:
        if not self.db:
            return
        for k, s in self._s.items():
            if self.db.rowcount("UPDATE estimators SET mean = ?, m2 = ?, n = ? WHERE est_key = ?", (s.mean, s.m2, s.n, k)) == 0:
                self.db.execute("INSERT INTO estimators VALUES (?,?,?,?)", (k, s.mean, s.m2, s.n))

    def stat(self, key: str) -> Optional[Stat]:
        return self._s.get(key)


@dataclass
class Ewma:
    alpha: float
    value: float = 0.0
    started: bool = False
    _count: int = 0

    def add_event(self) -> None:
        self._count += 1

    def close_bucket(self) -> float:
        """Call once per bucket (e.g. per minute): value <- a*count + (1-a)*value."""
        x, self._count = self._count, 0
        self.value = x if not self.started else self.alpha * x + (1 - self.alpha) * self.value
        self.started = True
        return self.value


@dataclass
class EpsilonGreedy:
    arms: Sequence[float]
    epsilon: float
    rng: random.Random
    totals: dict = field(default_factory=dict)
    counts: dict = field(default_factory=dict)
    current: Optional[float] = None

    def choose(self) -> float:
        if self.current is None or self.rng.random() < self.epsilon or not self.counts:
            self.current = self.rng.choice(list(self.arms))
        else:
            self.current = max(self.arms, key=lambda a: self.totals.get(a, 0.0) / max(1, self.counts.get(a, 0)))
        return self.current

    def reward(self, arm: float, r: float) -> None:
        self.totals[arm] = self.totals.get(arm, 0.0) + r
        self.counts[arm] = self.counts.get(arm, 0) + 1
