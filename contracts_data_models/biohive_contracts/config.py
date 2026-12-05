"""Configuration keys, defaults, bounds and tunable flags (spec v2.0 §15, component 19).

All values are STARTING POINTS for tuning, not validated figures. All durations are sim seconds.

    cfg = Config()                       # default profile
    cfg = Config(overrides={"bid_window_s": 3})
    cfg["lease_active_s"]                # 30.0
    cfg.for_zone("C")["workload_spike"]  # per-zone override if set, else global
    cfg.tunable_keys()                   # what Optuna (component 27) may search

Learning never changes safety parameters or eligibility rules (rule 14): those keys are not tunable.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional


@dataclass(frozen=True)
class Param:
    default: Any
    tunable: bool = False
    low: Optional[float] = None
    high: Optional[float] = None
    note: str = ""


PARAMS: dict[str, Param] = {
    # ---- timing
    "tick_s": Param(1.0, note="decision tick"),
    "heartbeat_s": Param(5.0),
    "offline_after_missed": Param(3),
    "lease_reserved_s": Param(10.0),
    "lease_active_s": Param(30.0, note="ACCEPTED / IN_PROGRESS lease"),
    "lease_renew_s": Param(10.0),
    "bid_window_s": Param(2.0, True, 1.0, 5.0),
    "hold_extra_s": Param(1.0, note="hold_until = window end + this"),
    "zone_status_s": Param(1.0, note="ZONE_STATUS / FORECAST_UPDATE rate"),
    # ---- cooperation (07)
    "max_open_bids_per_worker": Param(1),
    "max_hops": Param(2),
    "max_ads_per_tick": Param(5, True, 1, 10),
    "reassign_limit": Param(3),
    "advertise_margin_s": Param(30.0, True, 0.0, 120.0, "advertise if predicted finish > deadline - margin"),
    "advertise_margins_bandit": Param((15.0, 30.0, 60.0), note="bandit arms (online layer 2)"),
    "bandit_epsilon": Param(0.1),
    "loan_max_s": Param(600.0),
    "loan_offer_below": Param(0.5, True, 0.2, 0.8),
    "loan_request_above": Param(0.9, True, 0.6, 1.5),
    # ---- cost function in seconds (07 B)
    "T_ref_s": Param(60.0),
    "lambda_late": Param(2.0, True, 0.0, 10.0),
    "lambda_load": Param(1.0, True, 0.0, 5.0),
    "lambda_cap": Param(1.0, True, 0.0, 5.0),
    "lambda_batt": Param(0.5, True, 0.0, 5.0),
    # ---- signals (06)
    "congestion_activate": Param(0.85, True, 0.6, 0.95),
    "congestion_recover": Param(0.60, True, 0.3, 0.8),
    "workload_spike": Param(0.80, True, 0.5, 1.2),
    "workload_recover": Param(0.65, True, 0.3, 1.0),
    "pending_spike": Param(10, True, 3, 30),
    "zone_load_max": Param(1.2, note="refuse new work above"),
    "min_signal_dwell_s": Param(10.0),
    "signal_refresh_s": Param(5.0),
    "field_decay_k": Param(0.05, True, 0.01, 0.3, "per second"),
    "quorum_sources": Param(2),
    "signal_ttl_s": Param(60.0),
    "zone_load_horizon_s": Param(300.0),
    # ---- movement (08)
    "route_alpha": Param(1.0, True, 0.5, 2.0),
    "route_beta": Param(1.0, True, 0.0, 5.0),
    "route_gamma": Param(2.0, True, 0.0, 10.0),
    "congestion_edge_penalty": Param(1.5, True, 0.0, 5.0, "edge weight x (1 + penalty) when congested"),
    "reservation_horizon_s": Param(20.0),
    "replan_threshold": Param(0.15, True, 0.05, 0.5),
    "deadlock_backoff_s": Param(3.0),
    "stop_escalate_s": Param(10.0),
    # ---- recovery (12)
    "custody_timeout_s": Param(30.0),
    "inbox_high_water": Param(500),
    # ---- resources (26)
    "battery_min_for_task": Param(0.25),
    "battery_opportunity_charge": Param(0.60),
    "battery_drain_per_m": Param(0.0005),
    "battery_charge_per_s": Param(0.005),
    "human_accept_delay_s": Param(1.0),
    "worker_speed_mps": Param(1.2),
    # ---- batching (07 F)
    "batch_max_deadline_spread_s": Param(120.0, True, 30.0, 600.0),
    "tote_capacity_units": Param(20),
    # ---- prediction and learning (10, 27)
    "forecast_alpha": Param(0.3, True, 0.05, 0.9),
    "theta_learn": Param(0.1),
    "theta_forget": Param(0.01),
    "theta_min": Param(0.1),
    "theta_max": Param(1.0),
    "replen_critical_cover_min": Param(15.0),
    # ---- distributed mode
    "distributed_max_speed": Param(10.0),
}


class Config:
    def __init__(self, overrides: Optional[dict] = None, zone_overrides: Optional[dict] = None,
                 profile: str = "default", version: int = 1):
        unknown = set(overrides or {}) - set(PARAMS)
        if unknown:
            raise KeyError(f"unknown config keys: {sorted(unknown)}")
        self.profile, self.version = profile, version
        self._v = {k: p.default for k, p in PARAMS.items()}
        self._v.update(overrides or {})
        self._zone = {z: dict(v) for z, v in (zone_overrides or {}).items()}

    def __getitem__(self, key: str) -> Any:
        return self._v[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self._v.get(key, default)

    def set(self, key: str, value: Any, scope: str = "global") -> None:
        if key not in PARAMS:
            raise KeyError(key)
        p = PARAMS[key]
        if p.low is not None and isinstance(value, (int, float)) and not (p.low <= value <= p.high):
            raise ValueError(f"{key}={value} outside bounds [{p.low}, {p.high}]")
        if scope == "global":
            self._v[key] = value
        else:
            self._zone.setdefault(scope, {})[key] = value
        self.version += 1

    def for_zone(self, zone: str) -> dict:
        return {**self._v, **self._zone.get(str(zone), {})}

    def as_dict(self) -> dict:
        return dict(self._v)

    @staticmethod
    def tunable_keys() -> list[str]:
        return [k for k, p in PARAMS.items() if p.tunable]

    def rows(self) -> Iterable[tuple]:
        """(key, scope, value, profile, version, low, high) rows for the config table."""
        for k, v in self._v.items():
            p = PARAMS[k]
            yield (k, "global", repr(v), self.profile, self.version, p.low, p.high)
        for z, kv in self._zone.items():
            for k, v in kv.items():
                p = PARAMS[k]
                yield (k, z, repr(v), self.profile, self.version, p.low, p.high)
