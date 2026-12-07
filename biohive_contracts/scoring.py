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


def batch_cost_seconds(legs: list[tuple[float, float, float]], deadlines: list, cfg: Mapping, now_sim: float = 0.0,
                       load: float = 0.0, cap_match: float = 1.0, battery_penalty: float = 0.0
                       ) -> tuple[float, dict[str, float], list[float]]:
    """Cost of a pick batch for one worker (07 F), with the SAME eight terms as cost_seconds().

    legs       per task in pick sequence: (travel_s to it, congestion_s on that leg, handle_s)
    deadlines  per task (None = no deadline)
    Lateness is summed over the tasks (each task finishes at its own time in the sequence).
    Returns (cost, terms, finish time of each task)."""
    t, finishes, late = now_sim, [], 0.0
    for (tr, cg, hd), dl in zip(legs, deadlines):
        t += tr + cg + hd
        finishes.append(t)
        if dl is not None:
            late += max(0.0, t - dl)
    terms = {
        "travel": sum(l[0] for l in legs),
        "queue": 0.0,
        "congestion": sum(l[1] for l in legs),
        "handle": sum(l[2] for l in legs),
        "late": cfg["lambda_late"] * late,
        "load": cfg["lambda_load"] * min(1.0, load) ** 2 * cfg["T_ref_s"],
        "capability": cfg["lambda_cap"] * (1.0 - cap_match) * cfg["T_ref_s"],
        "battery": cfg["lambda_batt"] * battery_penalty,
    }
    return round(sum(terms.values()), 6), terms, finishes


COST_TERMS = ("travel", "queue", "congestion", "handle", "late", "load", "capability", "battery")


# ---------------------------------------------------------------- response thresholds (07 E, shared by 05 and 26)
RESPONSE_N = 2


def stimulus(wait_s: float) -> float:
    """s_j grows with how long a task of type j has waited: one unit per waiting minute."""
    return max(0.0, wait_s) / 60.0


def self_select_probability(wait_s: float, theta: float, dt: float, rate: float, n: int = RESPONSE_N) -> float:
    """Chance that an idle worker claims the task during one tick of length dt."""
    return response_probability(stimulus(wait_s), theta, n) * dt * rate


def theta_after_work(theta: float, learn: float, theta_min: float) -> float:
    """Specialisation: doing type j lowers the threshold for j."""
    return max(theta_min, theta - learn)


def theta_after_idle(theta: float, forget: float, dt: float, theta_max: float) -> float:
    """Forgetting: thresholds rise slowly while the worker does other things."""
    return min(theta_max, theta + forget * dt)
