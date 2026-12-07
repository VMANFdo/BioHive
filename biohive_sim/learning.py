"""Learning and prediction (component 27, spec §10.1 and §10.2 layer 2).

EstimatorStore   running mean / variance (Welford) per key: handling time per worker x task type,
                 travel time per leg (edge:<from>:<to>), mean task effort per zone, bid statistics.
                 flush() writes the estimators table; save()/load() copy it to / from an SQLite
                 file so a later run can warm-start (L1).
Ewma             arrivals-per-minute forecast for a zone.
ArrivalForecast  arrivals per time bin with an optional SEASONAL term: when arrivals repeat with
                 a period (autocorrelation above season_min_corr), the next horizon is predicted
                 from one period ago (needed for pre-emptive loans, 10.1).
queue_forecast   fluid queue model of zone load (spec 7.4 of the M1 guide, L3).
EpsilonGreedy    bounded online choice among a few config values (advertise-margin bandit, A4).
ChangeRegistry   every online parameter change, with old / new value and reason, in audit_logs (L5).
"""
from __future__ import annotations

import itertools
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

    def predict(self, key: str, default: float, min_n: int = 1) -> float:
        s = self._s.get(key)
        return s.mean if s and s.n >= max(1, min_n) else default

    def update(self, key: str, x: float) -> None:
        s = self._s.setdefault(key, Stat(mean=x, n=0))
        s.n += 1
        d = x - s.mean
        s.mean += d / s.n
        s.m2 += d * (x - s.mean)

    def stat(self, key: str) -> Optional[Stat]:
        return self._s.get(key)

    def keys(self, prefix: str = "") -> list[str]:
        return sorted(k for k in self._s if k.startswith(prefix))

    def __len__(self) -> int:
        return len(self._s)

    # ------------------------------------------------------------ persistence (L1)
    def flush(self, db: Optional[Db] = None) -> int:
        db = db or self.db
        if not db:
            return 0
        with db.tx():
            for k, s in sorted(self._s.items()):
                if db.rowcount("UPDATE estimators SET mean = ?, m2 = ?, n = ? WHERE est_key = ?", (s.mean, s.m2, s.n, k)) == 0:
                    db.execute("INSERT INTO estimators VALUES (?,?,?,?)", (k, s.mean, s.m2, s.n))
        return len(self._s)

    def load_from_db(self, db: Db) -> int:
        n = 0
        for r in db.all("SELECT est_key, mean, m2, n FROM estimators ORDER BY est_key"):
            self._s[r["est_key"]] = Stat(mean=r["mean"], m2=r["m2"], n=r["n"])
            n += 1
        return n

    def save(self, path: str) -> int:
        """Write every estimator to an SQLite file (created if missing)."""
        db = Db.sqlite(path)
        db.execute("CREATE TABLE IF NOT EXISTS estimators (est_key TEXT PRIMARY KEY, mean DOUBLE PRECISION NOT NULL, "
                   "m2 DOUBLE PRECISION NOT NULL DEFAULT 0, n INTEGER NOT NULL DEFAULT 0)")
        try:
            return self.flush(db)
        finally:
            db.close()

    def load(self, path: str) -> int:
        """Warm start: read estimators saved by an earlier run. Missing file = cold start (0)."""
        import os
        if not os.path.exists(path):
            return 0
        db = Db.sqlite(path)
        try:
            return self.load_from_db(db)
        finally:
            db.close()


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


class ArrivalForecast:
    """Arrivals per bin of bin_s seconds, kept for 2 x max_period. predict(horizon) returns the
    expected arrivals in each future bin: seasonal (one period ago) when the history shows a clear
    period, otherwise the EWMA rate."""

    def __init__(self, bin_s: float, max_period_s: float, min_corr: float, alpha: float):
        self.bin_s, self.min_corr = bin_s, min_corr
        self.max_lag = max(2, int(round(max_period_s / bin_s)))
        self.keep = 2 * self.max_lag + 1
        self.bins: list[int] = []            # closed bins, oldest first
        self.current = 0
        self.ewma = Ewma(alpha)
        self._minute = 0.0
        self._t = 0.0
        self.period_bins: Optional[int] = None
        self.corr = 0.0

    def add_event(self, n: int = 1) -> None:
        self.current += n
        for _ in range(n):
            self.ewma.add_event()

    def advance(self, dt: float) -> None:
        self._t += dt
        self._minute += dt
        if self._minute >= 60:
            self._minute = 0.0
            self.ewma.close_bucket()
        while self._t >= self.bin_s:
            self._t -= self.bin_s
            self.bins.append(self.current)
            self.current = 0
            if len(self.bins) > self.keep:
                self.bins.pop(0)
            self._detect()

    def _detect(self) -> None:
        """Pick the lag with the largest autocorrelation, if it is strong and seen at least twice."""
        x = self.bins
        n = len(x)
        self.period_bins, self.corr = None, 0.0
        if n < 6 or sum(x) < 4:
            return
        mean = sum(x) / n
        var = sum((v - mean) ** 2 for v in x)
        if var <= 0:
            return
        best, best_lag = 0.0, None
        for lag in range(3, min(self.max_lag, n // 2) + 1):
            c = sum((x[i] - mean) * (x[i - lag] - mean) for i in range(lag, n)) / var
            if c > best + 1e-9:
                best, best_lag = c, lag
        if best_lag is not None and best >= self.min_corr:
            self.period_bins, self.corr = best_lag, best

    @property
    def rate_per_s(self) -> float:
        return self.ewma.value / 60.0

    def predict(self, horizon_s: float) -> list[float]:
        k = max(1, int(math.ceil(horizon_s / self.bin_s)))
        if self.period_bins:
            p, n = self.period_bins, len(self.bins)
            # bin j in the future (j = 0 is the bin now filling) happened p bins earlier
            out = []
            for j in range(k):
                idx = n - p + j
                while idx >= n:
                    idx -= p
                out.append(float(self.bins[idx]) if 0 <= idx < n else self.rate_per_s * self.bin_s)
            out[0] = max(0.0, out[0] - self.current)       # part of this bin has arrived already
            return out
        return [self.rate_per_s * self.bin_s] * k

    @property
    def seasonal(self) -> bool:
        return self.period_bins is not None


def queue_forecast(work_now_s: float, arrivals: Sequence[float], effort_s: float, workers: int, bin_s: float,
                   horizon_s: float) -> tuple[list[float], float]:
    """Fluid queue (L3): backlog in work-seconds per future bin, served by `workers` in parallel.

        backlog(k+1) = max(0, backlog(k) + arrivals(k) * effort - workers * bin)

    Returns (backlog after each bin, normaliser n * horizon) so load = backlog / normaliser."""
    n = max(1, workers)
    b, out = work_now_s, []
    for a in arrivals:
        b = max(0.0, b + a * effort_s - n * bin_s)
        out.append(b)
    return out, n * horizon_s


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
            self.current = max(self.arms, key=lambda a: (self.value(a), -list(self.arms).index(a)))
        return self.current

    def value(self, arm: float) -> float:
        n = self.counts.get(arm, 0)
        return self.totals.get(arm, 0.0) / n if n else float("inf")     # optimistic: try every arm once

    def reward(self, arm: float, r: float) -> None:
        self.totals[arm] = self.totals.get(arm, 0.0) + r
        self.counts[arm] = self.counts.get(arm, 0) + 1

    def reset(self) -> None:
        self.totals.clear()
        self.counts.clear()
        self.current = None

    def state(self) -> dict:
        return {"totals": {str(k): v for k, v in self.totals.items()}, "counts": {str(k): v for k, v in self.counts.items()},
                "current": self.current}

    def load_state(self, d: dict) -> None:
        self.totals = {float(k): v for k, v in d.get("totals", {}).items()}
        self.counts = {float(k): v for k, v in d.get("counts", {}).items()}
        self.current = d.get("current")


class ChangeRegistry:
    """Online-adaptation registry (27): every parameter change made during a run, in audit_logs.
    action = BANDIT | THRESHOLD | RESET; entity = the config key (and scope)."""

    def __init__(self, db: Optional[Db] = None):
        self.db = db
        self.rows: list[dict] = []
        self._n = itertools.count(1)

    def record(self, actor: str, entity: str, old, new, now: float, action: str = "ADAPT") -> dict:
        row = {"audit_id": f"AUD-{next(self._n):06d}", "actor": actor, "action": action, "entity": entity,
               "old_value": None if old is None else str(old), "new_value": None if new is None else str(new),
               "sim_time": now}
        self.rows.append(row)
        if self.db is not None:
            self.db.execute("INSERT INTO audit_logs VALUES (?,?,?,?,?,?,?)", tuple(row.values()))
        return row

    def changes(self, entity_prefix: str = "") -> list[dict]:
        return [r for r in self.rows if r["entity"].startswith(entity_prefix)]
