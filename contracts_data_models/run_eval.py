"""Evaluation runner (spec §16): scenarios x controllers x seeds, with 95 % confidence intervals.

    python run_eval.py                                  # workload-spike + random-load, 4 controllers, 10 seeds
    python run_eval.py --seeds 30 --scenarios workload-spike random-load coordinator-failure
    python run_eval.py --ablations                      # BIO-HIVE with one mechanism off at a time
    python run_eval.py --csv results.csv

Mann-Whitney U compares each controller with BIOHIVE on order completion time.
Use separate seeds for tuning and for evaluation (spec §16.6); this script uses seeds 1000+.
"""
from __future__ import annotations

import argparse
import csv
import math
import statistics as st
import subprocess
import uuid

from scipy import stats

from biohive_contracts import Config, Controller
from biohive_sim.scenarios import SCENARIOS

METRICS = ["order_time_mean_s", "order_time_p95_s", "on_time_rate", "allocation_latency_mean_s", "messages_per_task",
           "autonomy_share", "zone_load_cv", "utilization_mean", "invariant_violations"]

ABLATIONS = {
    "full": {},
    "no_congestion_routing": {"congestion_edge_penalty": 0.0},
    "no_load_spreading": {"lambda_load": 0.0},
    "no_lateness_term": {"lambda_late": 0.0},
    "slow_field": {"field_decay_k": 0.01},
}


def ci95(xs: list[float]) -> tuple[float, float]:
    xs = [x for x in xs if not math.isnan(x)]
    if len(xs) < 2:
        return (xs[0] if xs else float("nan"), 0.0)
    m, s = st.mean(xs), st.stdev(xs)
    return m, stats.t.ppf(0.975, len(xs) - 1) * s / math.sqrt(len(xs))


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL).decode().strip()
    except Exception:
        return "unknown"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", nargs="+", default=["workload-spike", "random-load"])
    ap.add_argument("--controllers", nargs="+", default=[c.value for c in Controller])
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--ablations", action="store_true")
    ap.add_argument("--csv", default=None)
    a = ap.parse_args()

    runs = []
    variants = [(c, "full", {}) for c in a.controllers]
    if a.ablations:
        variants = [("BIOHIVE", name, ov) for name, ov in ABLATIONS.items()]
    commit = git_commit()
    for sc in a.scenarios:
        for ctl, variant, ov in variants:
            for s in range(1000, 1000 + a.seeds):
                sim = SCENARIOS[sc](seed=s, controller=ctl, config=Config(overrides=ov, profile=variant))
                k = sim.kpis()
                runs.append({"run_id": uuid.uuid4().hex[:8], "scenario": sc, "controller": ctl, "variant": variant,
                             "seed": s, "mode": "A", "commit": commit, **k})
            print(f"done {sc} {ctl} {variant}")

    print()
    for sc in a.scenarios:
        print(f"== {sc} ({a.seeds} seeds, mean +/- 95% CI)")
        head = f"{'controller/variant':<28}" + "".join(f"{m[:18]:>22}" for m in METRICS)
        print(head)
        ref = [r["order_time_mean_s"] for r in runs if r["scenario"] == sc and r["controller"] == "BIOHIVE" and r["variant"] == "full"]
        for ctl, variant, _ in variants:
            rows = [r for r in runs if r["scenario"] == sc and r["controller"] == ctl and r["variant"] == variant]
            cells = []
            for m in METRICS:
                mean, h = ci95([float(r[m]) for r in rows])
                cells.append(f"{mean:>13.3f} +/-{h:<6.3f}")
            label = ctl if variant == "full" else f"{ctl}/{variant}"
            line = f"{label:<28}" + "".join(f"{c:>22}" for c in cells)
            xs = [r["order_time_mean_s"] for r in rows]
            if ref and (ctl != "BIOHIVE" or variant != "full") and len(xs) > 1:
                try:
                    p = stats.mannwhitneyu(ref, xs).pvalue
                    line += f"   MWU p={p:.3f} vs BIOHIVE"
                except ValueError:
                    pass
            print(line)
        print()

    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(runs[0]))
            w.writeheader()
            w.writerows(runs)
        print(f"wrote {len(runs)} runs to {a.csv}")


if __name__ == "__main__":
    main()
