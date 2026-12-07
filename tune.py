"""Offline tuning (component 27, layer 3; M1 guide 7.6, L4): Optuna TPE over a SUBSET of tunable keys.

    python tune.py                         # 60 trials, 8 processes, writes config/profiles/tuned-v1.json
    python tune.py --trials 20 --jobs 4 --seeds 5 --name tuned-quick

Trials are stored in results/tuning/<name>.db: run the same command again to resume a stopped run.

    python tune.py --report tuned-v1 --first-seed 1000 --seeds 30   # tuned vs default on evaluation seeds

Objective (lower is better), averaged over the tuning scenarios x tuning seeds:
    order_time_mean_s + 0.5 * order_time_p95_s * (1 - on_time_rate) + 2 * max(0, messages_per_task - 30)
A run with any invariant violation scores +inf: a broken rule is never "better".

Tuning seeds are 100+ and NEVER the evaluation seeds (1000+, run_eval.py). The tuned profile is then
reported on BOTH: here (tuning seeds) and with `run_eval.py --profile tuned-v1` (evaluation seeds).

Keys tuned (the guide's "six lambda and margin keys"): lambda_late, lambda_load, lambda_cap, lambda_batt,
advertise_min_gain_s, lookahead_s. advertise_margin_s itself is chosen online by the bandit (A4), so the
bandit is switched off during tuning and the tuned margin is used as its value; pass --keys all to tune
every tunable key (over-fits with 60 trials).
"""
from __future__ import annotations

import argparse
import json
import math
import statistics as st
import time
from multiprocessing import Pool
from pathlib import Path

import optuna

from biohive_contracts import PARAMS, Config
from biohive_sim.scenarios import SCENARIOS

TUNING_SEEDS = range(100, 110)          # never the evaluation seeds (1000+)
SCENARIOS_FOR_TUNING = ["workload-spike", "random-load", "congestion"]
SUBSET = ["lambda_late", "lambda_load", "lambda_cap", "lambda_batt", "advertise_min_gain_s", "lookahead_s",
          "advertise_margin_s"]
FIXED = {"bandit_enabled": False}       # tune the margin itself, not the bandit's starting point


def score(k: dict) -> float:
    if k["invariant_violations"]:
        return math.inf
    return k["order_time_mean_s"] + 0.5 * k["order_time_p95_s"] * (1 - k["on_time_rate"]) + 2 * max(0.0, k["messages_per_task"] - 30)


def run(job: tuple) -> float:
    sc, seed, ov = job
    return score(SCENARIOS[sc](seed=seed, config=Config(overrides=ov, profile="tuning")).kpis())


def evaluate(pool, ov: dict, seeds) -> float:
    vals = pool.map(run, [(sc, s, {**FIXED, **ov}) for sc in SCENARIOS_FOR_TUNING for s in seeds], chunksize=1)
    return math.inf if any(math.isinf(v) for v in vals) else st.mean(vals)


def report(pool, name: str, first: int, n: int) -> list[str]:
    """Objective per scenario, default vs the named profile, on seeds first..first+n-1 (Mann-Whitney U)."""
    from scipy import stats
    tuned = dict(json.loads((Path(__file__).parent / "config" / "profiles" / f"{name}.json").read_text())["overrides"])
    seeds = list(range(first, first + n))
    lines = [f"# tune.py --report {name}: objective (lower is better), seeds {first}..{first + n - 1}",
             f"{'scenario':<18}{'default':>18}{name:>18}{'change':>10}   MWU p"]
    allv = {"default": [], name: []}
    for sc in SCENARIOS_FOR_TUNING:
        d = pool.map(run, [(sc, s, dict(FIXED)) for s in seeds], chunksize=1)
        t = pool.map(run, [(sc, s, tuned) for s in seeds], chunksize=1)
        allv["default"] += d
        allv[name] += t
        p = stats.mannwhitneyu(d, t).pvalue if d != t else 1.0
        lines.append(f"{sc:<18}{st.mean(d):>18.3f}{st.mean(t):>18.3f}{(st.mean(t) / st.mean(d) - 1) * 100:>9.1f}%   {p:.3f}")
    d, t = allv["default"], allv[name]
    lines.append(f"{'all':<18}{st.mean(d):>18.3f}{st.mean(t):>18.3f}{(st.mean(t) / st.mean(d) - 1) * 100:>9.1f}%   "
                 f"{stats.mannwhitneyu(d, t).pvalue:.3f}")
    return lines


def suggest(trial: optuna.Trial, keys: list[str]) -> dict:
    ov = {}
    for k in keys:
        p = PARAMS[k]
        if isinstance(p.default, int) and not isinstance(p.default, bool):
            ov[k] = trial.suggest_int(k, int(p.low), int(p.high))
        else:
            ov[k] = trial.suggest_float(k, float(p.low), float(p.high))
    return ov


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=60)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--seeds", type=int, default=len(TUNING_SEEDS))
    ap.add_argument("--keys", default="subset", help="subset | all")
    ap.add_argument("--name", default="tuned-v1")
    ap.add_argument("--report", default=None, help="compare this profile with the default instead of tuning")
    ap.add_argument("--first-seed", type=int, default=TUNING_SEEDS[0], help="with --report")
    ap.add_argument("--out", default=None, help="with --report: also write the table to this file")
    ap.add_argument("--storage", default=None,
                    help="Optuna storage URL; default results/tuning/<name>.db, so a stopped run resumes where it left off")
    a = ap.parse_args()
    if a.report:
        with Pool(a.jobs) as pool:
            lines = report(pool, a.report, a.first_seed, a.seeds)
        print("\n".join(lines))
        if a.out:
            Path(a.out).write_text("\n".join(lines) + "\n")
        return
    keys = [k for k in (Config.tunable_keys() if a.keys == "all" else SUBSET)]
    assert all(PARAMS[k].tunable for k in keys)
    seeds = list(TUNING_SEEDS)[:a.seeds]
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    t0 = time.time()
    with Pool(a.jobs) as pool:
        default = evaluate(pool, {}, seeds)
        print(f"default profile: objective {default:.3f} on tuning seeds {seeds[0]}..{seeds[-1]}")

        def objective(trial: optuna.Trial) -> float:
            ov = suggest(trial, keys)
            if "congestion_recover" in ov and ov["congestion_recover"] >= ov["congestion_activate"] - 0.05:
                raise optuna.TrialPruned()                     # keep hysteresis
            if "workload_recover" in ov and ov["workload_recover"] >= ov["workload_spike"] - 0.05:
                raise optuna.TrialPruned()
            v = evaluate(pool, ov, seeds)
            print(f"trial {trial.number:3d}: {v:.3f}", flush=True)
            return v

        storage = a.storage
        if storage is None:
            db = Path(__file__).parent / "results" / "tuning" / f"{a.name}.db"
            db.parent.mkdir(parents=True, exist_ok=True)
            storage = f"sqlite:///{db}"
        study = optuna.create_study(study_name=a.name, storage=storage, load_if_exists=True, direction="minimize",
                                    sampler=optuna.samplers.TPESampler(seed=42))
        done = [t for t in study.trials if t.state.is_finished()]
        if not study.trials:
            study.enqueue_trial({k: PARAMS[k].default for k in keys})  # trial 0 = the default profile
        elif len(done) < len(study.trials):
            print(f"resuming: {len(done)} finished trials, {len(study.trials) - len(done)} unfinished ones ignored")
        study.optimize(objective, n_trials=max(0, a.trials - len(done)))
    best = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in study.best_params.items()}
    n_done = sum(t.state == optuna.trial.TrialState.COMPLETE for t in study.trials)
    out = {"profile": a.name, "overrides": {**FIXED, **best}, "keys": keys, "trials": n_done,
           "objective": "order_time_mean_s + 0.5*order_time_p95_s*(1-on_time_rate) + 2*max(0, messages_per_task-30)",
           "tuning_scenarios": SCENARIOS_FOR_TUNING, "tuning_seeds": [seeds[0], seeds[-1]],
           "best_value": round(study.best_value, 4), "default_value": round(default, 4),
           "minutes": round((time.time() - t0) / 60, 1)}
    path = Path(__file__).parent / "config" / "profiles" / f"{a.name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
