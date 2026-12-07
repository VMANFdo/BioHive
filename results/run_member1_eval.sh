#!/usr/bin/env bash
# Regenerates every Member 1 results table in results/ (guide section 11). Each step is skipped when its
# output file already exists, so the script can be re-run after an interruption. Delete a file to redo it.
#   bash results/run_member1_eval.sh            (from the biohive_v2 folder; about 1 hour on 8 cores)
set -u
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
JOBS=${JOBS:-8}
step() {   # step <output file> <command...>
    local out=$1; shift
    if [ -s "$out" ]; then echo "skip $out (exists)"; return; fi
    echo "start $out $(date +%T)"
    "$@" --out "$out.tmp" > /dev/null && mv "$out.tmp" "$out" && echo "done  $out $(date +%T)" || echo "FAILED $out"
}

# 1. BIO-HIVE vs the three baselines (spec section 16), evaluation seeds 1000..1029
step results/controllers.txt $PY run_eval.py --seeds 30 --member1 --jobs $JOBS \
    --scenarios workload-spike random-load coordinator-failure

# 2. Ablations: one mechanism off at a time, on the scenarios built to exercise each one
step results/ablations.txt $PY run_eval.py --ablations --seeds 30 --jobs $JOBS \
    --scenarios workload-spike random-load congestion-loops predictable-wave coordinator-failure \
                random-load-multiline noisy-congestion urgent-preemption

# 3. Tuned profile vs default: tuning objective on the tuning seeds and on the evaluation seeds
step results/tuned-v1_tuning_seeds.txt $PY tune.py --report tuned-v1 --first-seed 100 --seeds 10 --jobs $JOBS
step results/tuned-v1_eval_seeds.txt $PY tune.py --report tuned-v1 --first-seed 1000 --seeds 30 --jobs $JOBS

# 4. Tuned profile on the full KPI table (evaluation seeds)
step results/tuned-v1_controllers.txt $PY run_eval.py --profile tuned-v1 --seeds 30 --member1 --jobs $JOBS \
    --controllers BIOHIVE --scenarios workload-spike random-load coordinator-failure

echo "all steps finished $(date +%T)"
