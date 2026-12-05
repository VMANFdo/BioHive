"""Shared cost function (spec v2.0 §6/07 B). Lower is better; the unit is SECONDS.

Every zone and the B2 baseline call the same function, so a bid from Zone A and a bid from
Zone D are judged on the same scale. Bidders send raw CostComponents; the OWNER calls
cost_seconds() with its own config.

    Cost = T_travel + T_queue + T_cong + T_handle
         + lambda_late * max(0, finish - deadline)
         + lambda_load * load^2 * T_ref
         + lambda_cap  * (1 - cap_match) * T_ref
         + lambda_batt * battery_penalty
"""
from __future__ import annotations

import math
from typing import Mapping, Optional

from .models import CostComponents


def cost_seconds(c: CostComponents, cfg: Mapping, now_sim: float = 0.0,
                 deadline_sim: Optional[float] = None) -> tuple[float, dict[str, float]]:
    base = c.t_travel + c.t_queue + c.t_cong + c.t_handle
    finish = now_sim + base
    late = max(0.0, finish - deadline_sim) if deadline_sim is not None else 0.0
    terms = {
        "travel": c.t_travel,
        "queue": c.t_queue,
        "congestion": c.t_cong,
        "handle": c.t_handle,
        "late": cfg["lambda_late"] * late,
        "load": cfg["lambda_load"] * c.load ** 2 * cfg["T_ref_s"],
        "capability": cfg["lambda_cap"] * (1.0 - c.cap_match) * cfg["T_ref_s"],
        "battery": cfg["lambda_batt"] * c.battery_penalty,
    }
    return round(sum(terms.values()), 6), terms


def predicted_finish(c: CostComponents, now_sim: float) -> float:
    return now_sim + c.t_travel + c.t_queue + c.t_cong + c.t_handle


def response_probability(stimulus: float, threshold: float, n: int = 2) -> float:
    """Response-threshold model (spec 6/07 E): P = s^n / (s^n + theta^n)."""
    if stimulus <= 0:
        return 0.0
    if threshold <= 0:
        return 1.0
    sn, tn = stimulus ** n, threshold ** n
    return sn / (sn + tn)


def field_update(phi: float, dt: float, k: float, deposit: float = 0.0) -> float:
    """Decaying pressure field (spec 6/06 A): phi(t+dt) = phi(t) * e^(-k dt) + deposits."""
    return phi * math.exp(-k * dt) + deposit
