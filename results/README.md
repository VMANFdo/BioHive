# Member 1 evaluation results

The tables in this folder were produced by `bash results/run_member1_eval.sh`. It runs on evaluation seeds 1000–1029; tuning seeds 100–109 are used only where stated. Each cell is the mean ± 95 % CI over 30 seeds. "p" is a Mann-Whitney U test on mean order time against full BIO-HIVE. **No run had an invariant violation.**

| File | What it compares |
| --- | --- |
| `baseline_day1.txt`, `baseline_day1_ablations.txt` | The system **before** Member 1's work (5 seeds), kept for comparison |
| `controllers.txt` | BIO-HIVE vs B1 greedy, B2 Hungarian, B3 no cooperation |
| `ablations.txt` | BIO-HIVE with one mechanism switched off at a time, on 8 scenarios |
| `tuned-v1_tuning_seeds.txt`, `tuned-v1_eval_seeds.txt` | Tuning objective, default vs the Optuna profile |
| `tuned-v1_controllers.txt` | Full KPI table with the tuned profile |
| `tuning/` | Optuna study (`tuned-v1.db`) and its log; the profile itself is `config/profiles/tuned-v1.json` |

The same warning as in the main README applies. This is a toy world: 16 resources, 4 zones, and handling times of 20 s ± 20 %. The numbers compare mechanisms with each other; they say nothing about real warehouses.

## 1. Controllers (`controllers.txt`)

| Scenario | BIO-HIVE | B1 greedy | B2 Hungarian | B3 no coop | Day-1 BIO-HIVE (5 seeds) |
| --- | --- | --- | --- | --- | --- |
| workload-spike, mean order time | **59.8 ± 0.5 s** | 63.7 ± 0.2 (p<0.001) | 63.3 ± 0.3 (p<0.001) | 67.7 ± 0.5, on time 0.93 | 63.2 |
| random-load | **47.6 ± 3.2 s** | 71.0 ± 7.9 | 62.2 ± 4.7 | 47.6 (identical) | 49.5 |
| coordinator-failure | 75.3 ± 0.4 s | 76.0 ± 0.3 | **72.6 ± 0.3** (p<0.001) | 75.3 (identical) | – |

- In the zone-C spike, BIO-HIVE is now **faster than both central baselines** (before Member 1's work it only matched them). It also travels far less per unit picked: 28 m vs 71 m. Batching and the self-protecting contract net account for most of this (see the ablations).
- In coordinator-failure, B2 (an optimal assignment with the same cost function) is still 3.6 % faster. BIO-HIVE's batching hurts in this scenario (see §2).
- B3 is identical to BIO-HIVE wherever no zone advertises: random-load, coordinator-failure, and most scenarios below. Light load creates no reason to cooperate.
- BIO-HIVE's autonomy share in workload-spike rose from 0.93 to 1.0. The spike is now handled by two advertisements plus loans, with no escalation to the coordinator.

## 2. Ablations (`ablations.txt`): what each mechanism buys

| Mechanism switched off | Where it matters | Effect of switching it **off** (vs full) |
| --- | --- | --- |
| Batching (A2) | workload-spike | order time 59.8 → **63.8 s** (p<0.001); travel per unit 28 → 54 m; ads per task 0.4 → 1.5 |
| | random-load-multiline | 112 → 119 s (p=0.27, n.s.); travel per unit 11.1 → 13.8 m (−20 % with batching); zone-C wait 32 → 49 s |
| | coordinator-failure | **75.3 → 73.1 s: batching hurts here** (p<0.001) |
| Look-ahead / queued reservations (A1) | congestion-loops | 43.6 → **52.9 s** (p<0.001); p95 55 → 97 s |
| | random-load | 47.6 → 51.0 s (p=0.03) |
| | random-load-multiline | URGENT order 65 → 102 s; on time 1.0 → 0.989 |
| URGENT pre-emption (Z3) | urgent-preemption | URGENT order 41 → **87 s**, on-time rate 1.0 → 0.83 |
| | random-load-multiline | URGENT order 65 → 84 s |
| Pre-emptive loans (L6) | predictable-wave | 75.8 → **76.7 s** (p=0.017); ads per task 3.05 → 3.44; travel per unit 52 → 56 m |
| Online margin bandit (A4) | workload-spike | 59.8 → 60.9 s (p=0.007) |
| Expected-gain advertising (A3) and margin, `no_prediction` | random-load-multiline | ads per task 0.62 → **2.39**; messages per task 25.4 → 29.3; order time 112 → 116 s (n.s.) |
| Field signals vs naive threshold (S6) | noisy-congestion | congestion activations 1.7 → **129**; messages per task 35.6 → 53.6; same order time |
| Cooperation (B3) | workload-spike / predictable-wave | 59.8 → 67.7 s / 75.8 → 91.8 s, on time 1.0 → 0.93 / 0.999 → 0.964 |
| Load-spreading term (`lambda_load = 0`) | all | no significant effect (best p=0.32) |
| Congestion routing (`congestion_edge_penalty = 0`) | congestion-loops | **43.6 → 42.7 s: routing around congestion hurts slightly** (p=0.007) |

### Findings reported as they are (spec §16.7)

1. **Congestion routing does not pay off in this world.** In the simulator, a congested aisle costs a mover only one `yield_wait_s` pause (2 s) when it enters. The detour through the cross-aisles is longer than that. Avoiding the aisle can only help once the world model slows movers in a crowded aisle (an M2 change). The signal itself still works: one activation per congestion episode, and no flapping under noise.
2. **Batching hurts in coordinator-failure.** The likely reason (not yet traced run by run): with the coordinator down, there is a backlog that the zones' own workers could clear in parallel. Batching gives several of those tasks to one worker, so the last order in the batch waits longer. Without batching, the zones advertise a little (0.13 ads per task) and finish 2.2 s sooner. The `ceil(waiting / idle)` cap limits the damage but does not remove it. Batching only when the route gain exceeds the extra lateness of the last stop would be the next step.
3. **Pre-emptive loans give a small but significant gain.** Over 3 seeds during development the effect looked like zero; over 30 seeds it is −0.8 s (p=0.017), with fewer advertisements and less travel. The reactive contract net already brings help within one bid window (2 s), so a loan sent ahead of time can save little more than that.
4. **Several mechanisms are never triggered in some scenarios**, and those rows are identical to full BIO-HIVE. Examples are pre-emption without URGENT orders, loans without a forecast peak, and every congestion mechanism on the star layout. This is expected, not a wiring fault. Each mechanism has at least one scenario where switching it off changes the result.
5. **The load-spreading term does nothing measurable.** Probably because look-ahead puts a busy worker's remaining work into `t_queue`, which already makes that worker cost more, so `lambda_load` adds only a small second penalty on top.

## 3. Tuned profile (`tuned-v1_*.txt`)

Optuna TPE ran 60 trials on tuning seeds 100–109, over the scenarios workload-spike, random-load and congestion, with the bandit off.

Tuned values: `lambda_late` 2.73, `lambda_load` 2.24, `lambda_cap` 2.27, `lambda_batt` 4.72, `advertise_min_gain_s` 34.1, `lookahead_s` 50.8, `advertise_margin_s` 54.7.

| Objective (lower is better) | Default (bandit off) | tuned-v1 | Change | p |
| --- | --- | --- | --- | --- |
| Tuning seeds 100–109, all three scenarios | 57.20 | 56.42 | −1.4 % | 0.44 |
| **Evaluation seeds 1000–1029**, all three | 57.13 | 56.21 | −1.6 % | 0.10 |
| – workload-spike | 60.86 | 58.50 | **−3.9 %** | <0.001 |
| – random-load | 47.62 | 47.23 | −0.8 % | 0.91 |
| – congestion | 62.92 | 62.92 | 0 % | 1.0 |

- **The gain carries over to unseen seeds** (−1.6 % vs −1.4 % on the tuning seeds), so the profile is not overfitted to the tuning seeds. All of the gain is in the spike scenario; the others do not change.
- The tuned profile also beats the default **with** the bandit on in the spike: mean order time 58.4 vs 59.8 s, p95 79.4 vs 84.2 s. The cost is more cooperation: ads per task 0.67 vs 0.40, messages per task 30.0 vs 28.5, and travel per unit 37 vs 28 m (`tuned-v1_controllers.txt`). A larger advertise margin makes the zone ask for help earlier.
- coordinator-failure does not change with the tuned profile (it was not a tuning scenario, and nothing is advertised there).

## 4. Forecast and ETA quality

- **Queue forecast vs the v2.0 linear formula:** MAE of `load_60` is lower for the queue model in both scenarios the test checks, random-load and predictable-wave (e.g. 0.04 vs 0.09 on predictable-wave, seed 1; `test_queue_forecast_beats_the_linear_formula`).
- **Warm start (L1):** with estimators loaded from a previous run, the ETA error of the first five tasks drops in every seed tried during development (e.g. 3.45 → 2.33 s; `test_warm_start_lowers_eta_error`).
- **ETA MAE over a whole run:** 2.9–3.4 s (`eta_mae_s` in `controllers.txt`).
