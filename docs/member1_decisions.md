# Member 1 – design decisions

One entry per decision: **what** was decided and **why**. The ids (R1, Z3, …) match the Member 1 Implementation Guide. Changes to other members' code (handshakes, guide §10) are marked **[M2]**, **[M3]** or **[M4]** so the owners can review them.

Results are in `results/` (see `results/README.md`), with a summary at the end of this file.

## General

| # | Decision | Reason |
| --- | --- | --- |
| G1 | Simulations use **in-memory SQLite** by default. `Simulation(db_path=...)` keeps a file; PostgreSQL is unchanged. | The disk on the development machine was nearly full, and a temp file per run leaked space. In-memory runs are also faster. |
| G2 | Every number that steers behaviour is a config key (guide §6). New keys include `status_change_delta`, `forecast_write_s`, `snapshot_s`, `exclude_decline_s`, `escalate_retry_s`, `wait_target_s`, `field_w_delay`, `field_w_yield`, `signal_source_window_s`, `low_stock_hysteresis`, `stock_check_s`, `amr_speed_mps`, `yield_occupancy`, `yield_wait_s`, `forecast_model`, `forecast_bin_s`, `season_*`, `est_min_n`, `eta_overhead_min_n`, `est_flush_s`, `theta_audit_delta`, `layout`. | Definition of done item 1. Only `lookahead_s`, `advertise_min_gain_s` and the v2.0 keys are tunable; no safety or eligibility key is (test `test_no_safety_or_eligibility_key_is_tunable`). |
| G3 | Behaviour changes are judged against `results/baseline_day1*.txt`, saved before any change. The R2 refactor was checked with a golden trace (bus log and decisions) on 7 scenarios: identical. | Guide §2.2 and R2. |
| G4 | Same seed gives the same run: `test_same_seed_same_run` now also compares every decision record, and compares KPIs as JSON so that NaN equals NaN. | The bandit, batching and tie-breaks add new choices; all of them use seeded RNGs (`zlib.crc32`, never `hash()`) and sorted iteration. |

## Agent Runtime (25)

| # | Decision | Reason |
| --- | --- | --- |
| R1 | `_on_wire` parses and **queues** only events that have a handler; `drain_inbox()` runs at the start of `tick()`. Past `inbox_high_water`, the order is: SAFETY_*, AWARD, CONFIRM, DECLINE, TASK_PROGRESS, LEASE_* first; QoS 0 events dropped (`stats["dropped_backpressure"]`); latest-value state (WORKER_STATUS, ZONE_STATUS, FORECAST_UPDATE) coalesced per topic. | As specified. Coalescing state is safe because it is retained and latest-wins. The cost is up to one tick (1 s) of extra latency per message, which we accept. |
| R3 | Snapshot every `snapshot_s` (30 s) into `agent_snapshots`: beliefs plus fields, active signals, open ads, holds, exclusions, escalations, custody, worker beliefs, bandit state and loans. Only the two newest snapshots per agent are kept. On `recover()`: load the snapshot, then reconcile (open negotiations → `no_bids`, holds kept only if the ledger still has them, loans re-read from the ledger), then re-subscribe so retained messages are delivered again. | The database wins (guide R3). Re-subscribing is how a restarted MQTT client gets retained state back. Keeping two rows bounds the table in long runs. |
| R3b | On a crash, `SignalEngine.reset()` keeps the signal-id counter, and decision ids keep counting. | Signal and decision ids are primary keys; a restarted process must not reuse them. |
| R4 | New `decision_records.outcome` JSON column, filled by `Agent.outcome()` through `DecisionLog.record_outcome`. ADVERTISE → `bids`, `bidders`, `won_by`, `winner`. SIGNAL → `active_s`, `cleared_sim`. ASSIGN / AWARD / PREEMPT → `actual_finish_sim`. **[M3 schema, M4 kpis]** | KPIs `ads_with_bid_share` and `signal_duration_mean_s`. |
| R5 | The BeliefStore is strict: every key must start with a prefix in `BELIEF_PREFIXES` (`worker:`, `field:`, `zone:`, `forecast:`, `hb:`, plus `signal:`, `stock:`, `param:`). Neighbour forecasts and heartbeats are now beliefs. | A wrong key raises at once instead of silently creating a belief nobody reads. The three extra prefixes are needed by S4, S5 and A4. |

## Zone Agent (05)

| # | Decision | Reason |
| --- | --- | --- |
| Z1 | A zone does not bid while a spike is active, while `load_60 ≥ workload_spike`, or while `load_now > zone_load_max`. It records a BID decision with `chosen = None` and the reason (`silent: …`). Above `zone_load_max` it advertises without waiting for predicted lateness. | Guide Z1. The silent decision makes the self-protection visible in the decision log. |
| Z2 | On ARBITRATION_DECISION about one of my escalated tasks: if my zone is ranked first, keep the task (ESCALATE decision "keep"); otherwise re-advertise at radius 3 to the ranked zones in ranking order. The message's `hops` field is capped at 2 (contract bound). An escalated task may escalate again after `escalate_retry_s`. | Guide Z2. The retry avoids a task waiting forever when the re-advertisement also gets no bids. |
| Z3 | URGENT pre-emption happens only when no **idle** eligible worker exists. The victim is the cheapest local worker whose live task is RESERVED or ACCEPTED (never IN_PROGRESS), LOW or NORMAL, not batched, not queued, with no queued task behind it, and not pre-empted in the last `preempt_cooldown_s`. The order of steps is `ledger.preempt` → `reserve_task` → AWARD, recorded as a PREEMPT decision. The resource drops its current task when an AWARD arrives **and** the ledger says the task is no longer its own. **[M2 resource, M3 `preempt`]** | Busy workers queued by look-ahead are not "idle", so URGENT work would otherwise wait behind a queue. The ledger check prevents a resource from dropping work because of a stale or duplicated AWARD. |
| Z4 | ZONE_STATUS / FORECAST_UPDATE are sent at 1 Hz, **and** at once when the load moves by more than `status_change_delta` or the mode changes. A `forecasts` row is written every `forecast_write_s`. | Guide Z4. |
| Z5 | `AVG_TRAVEL_S`, the hard-coded 30 s grace and other constants were replaced by `avg_travel_default_s`, `self_select_grace_s` and `handle_default_s`, and by learned means where they exist. | Guide Z5. |
| Z6 | `tests/test_zone_recovery.py` crashes zone C for 20 s during an open advertisement, while holding a neighbour's worker, while in custody (B and D silent, so C is D's custodian), and while a CONFIRM is in flight. | Guide Z6. Each test checks no invariant violations, no contract errors, no task with two owners, and that every order finishes. |
| Z7 | Resources resend CONFIRM every 2 s while their task is still RESERVED for them. **[M2]** | A CONFIRM can be lost (zone crash, message loss) or refused because a queued task was not yet active. Without a resend, the 10 s RESERVED lease would expire. |

## Signalling (06)

| # | Decision | Reason |
| --- | --- | --- |
| S1 | Three independent evidence kinds per aisle: **occupancy** (sensor), **delay** (own tasks in the aisle waiting longer than `wait_target_s`, or picking longer than estimate + `T_ref_s`) and **yield** (MOVEMENT_ALERT kind=YIELD). The field target is `occupancy + 0.3·delay + 0.3·yield`. `sources` = kinds with a deposit in the last 30 s. The resource agent waits `yield_wait_s` before entering an aisle at ≥ `yield_occupancy` and publishes the YIELD alert. **[M2 hook]** | Delays and yields alone stay at or below 0.6, below `congestion_activate` (0.85), so they confirm occupancy but cannot fake congestion on their own. |
| S2 | Zone CRITICAL needs `quorum_sources` independent sources, counted as (congested aisles) + (1 if WORKLOAD_SPIKE is active). It clears under the same dwell rule. | Guide S2. Tested: one aisle never raises it; one aisle plus a spike does; two aisles do. |
| S3 | Active signals are re-published every `min(6·signal_refresh_s, ttl_s/2)` with the **same** `signal_id` and a new message id. Tests count distinct signal ids, not messages. | Guide S3. A subscriber that joins at minute 4 of a 5-minute congestion still gets the retained copy (tested). |
| S4 | LOW_STOCK is evaluated per SKU, summed over the zone's racks (`ledger.zone_stock`) every `stock_check_s`. It is raised when available < `reorder_min` or cover < `replen_critical_cover_min`, and cleared with `signal = RECOVERY` at 1.5 × `reorder_min`. Demand per minute is learned from this zone's completed picks. **[M3 `zone_stock`]** | Guide S4. The short-pick scenario alone does not cross `reorder_min` (75 units at D-01-R02), so the test drains stock directly. |
| S5 | Relevance = the share of planned routes (active tasks from the worker's position, plus the top 5 waiting tasks from the hub) that touch the aisle. Relevance 0 → recorded as "ignored: relevance 0" and not used for routing. When pricing a **bid** for a neighbour's task, all live neighbour signals are used. | The task is in the neighbour's zone, so its aisles matter for that price. In the star layout no own route crosses a neighbour aisle, so local relevance is always 0. That is a property of the layout, and is why the loops layout exists. |
| S6 | `signals_mode = "threshold"` is the **naive** alternative: the raw level compared against one threshold (`congestion_activate`), with no decay, no hysteresis and no dwell. | With hysteresis and dwell kept, both modes gave 2 activations under the S7 noise. The spec §16.4 ablation compares the pressure field with a plain threshold signal, so the plain version drops all three. |
| S7 | `noisy-congestion`: the occupancy of C-04 and C-02 follows a mean-reverting random walk (0.80 ± 0.15, clipped to 0.65–0.95). **[M2 scenario]** | Guide S7. |

## Allocation (07)

| # | Decision | Reason |
| --- | --- | --- |
| A1 | Look-ahead candidates are busy local workers whose remaining work (`WorkerStatusMsg.queue_s`, reported by the resource) is ≤ `lookahead_s`, with no queued task, not batched, and whose live task is still theirs in the ledger. Travel is from the live task's node, `t_queue = remaining`, and the commit is `ledger.reserve_next`. For **every** candidate, `load = (remaining + this task's effort) / horizon`. Bids and window closing use idle workers only. **[M2 resource reports `queue_s` and `queued_task_id`, handles queued AWARDs; M3 `reserve_next`]** | Guide §7.1. Load as "after taking this task" gives the load term a value for idle workers too, so `lambda_load` matters (the `no_load_spreading` ablation now changes results, tested). A queued worker cannot keep a hold, so it does not bid. |
| A1b | When batching is on and the waiting picking backlog exceeds the zone's workforce, look-ahead is skipped for picking tasks. | With look-ahead always on, 91 of 107 assignments in multi-line load were queued, so no worker was ever idle when a backlog existed and no batch could form. A backlog larger than the workforce is better served by batches than by one-deep queues. |
| A2 | Batches are formed only when waiting picking tasks outnumber idle workers. Batch size is capped at `ceil(waiting / idle)` (and `batch_max_tasks`). A task joins a batch only if the route gain is > 0 and no stop is predicted later than deadline − margin. The worker is chosen by `batch_cost_seconds` (the same eight terms) on a nearest-neighbour + 2-opt route from the worker's position. The commit is `reserve_batch` (all or nothing). There is one AWARD and one ASSIGN record per task; the resource confirms the later stops at once and renews their leases. **[M2 resource, M3 `reserve_batch`]** | The size cap: without it, one worker received all six tasks while two others stayed idle (the coordinator-failure test failed). The lateness test uses the same margin as the advertise rule, so batching never makes a task "predicted late" that cooperation could have saved (workload-spike: 62.3 s vs 72 s without the margin check). In the star layout, only stops in the **same aisle** give a route gain; with the loops layout neighbouring aisles batch too. |
| A3 | Per-neighbour statistics are learned at every window close: estimator `bid:<zone>` is 1/0 per advertisement sent, and `bidcost:<zone>` is the owner-scored bid cost. p(bid) is Laplace-smoothed, (k+1)/(n+2). A neighbour that is spiking or forecast overloaded counts as p = 0. A late task is advertised only if p(any bid) ≥ `advertise_min_p_bid` and the expected gain > `advertise_min_gain_s`. Exception: no local capacity. Each suppression is recorded once per task. | Guide §7.3. The prior of ½ lets a zone advertise before it has any statistics. |
| A4 | The ε-greedy bandit chooses `advertise_margin_s` from {15, 30, 60} every `bandit_period_s`. Reward = on-time share − `bandit_msg_weight` × messages per completed task, counting own advertisements, bids, awards, BID_LOSTs and loan offers. Periods with no completions and no messages are not rewarded. Unvisited arms score +∞, so each arm is tried once. Each change → an ADAPT decision record plus an audit row. | An idle period says nothing about the margin. Without optimistic values, the first arm drawn tends to win by default. |
| A5 | `help_given` = neighbour tasks won by my workers (counted from AWARDs on the resource command topics); `help_received` = own tasks awarded to a neighbour's worker. Both are published in ZONE_STATUS (optional fields). **[M4]** | Guide A5. |
| A6 | Every ASSIGN / AWARD / PREEMPT / BID record carries the top 5 options with all eight cost terms, plus every removed candidate and the constraint that removed it. | Guide A6 (tested). |
| A7 | `exclude[task][worker] = until`: `now + exclude_decline_s` after a DECLINE, and ∞ after LEASE_EXPIRED or WORKER_OFFLINE. Entries are dropped when the task completes or is no longer owned. After a DECLINE of a bid award, the owner awards the runner-up bid from the same window (kept for `lease_reserved_s + hold_extra_s`) without advertising again. | Guide A7 and the `test_contract_net` "DECLINE → next-best" case. The ledger does not require a live hold for `reserve_task`, so the runner-up can still be reserved under CAS. |
| A8 | The stimulus, the response probability, `theta_after_work` and `theta_after_idle` live in `scoring.py` and are used by the resource agent. The SELF_SELECT record shows the stimulus, θ and p. | Guide A8: one definition for both sides. |

## State machine (10)

| # | Decision | Reason |
| --- | --- | --- |
| SM1 | `ARROW_DOC` documents every arrow; `python -m biohive_contracts.state_machine --markdown` prints the spec table. A test checks that the table and `TRANSITIONS` describe the same 33 arrows. | One source of truth. |
| SM2 | Queued and batched reservations add **no** new state: a queued task is RESERVED with `queued_after` set and no lease; batch members are RESERVED with the same `batch_id`. New invariants: queued ⇒ RESERVED with no lease; at most one queued task per worker; queued only behind live work; one worker per batch; one live non-queued task per worker (batch-aware). **[M3]** | Keeps the v2.0 state machine (and its tests) unchanged. The 1,500-example property run, extended with `reserve_next`, `reserve_batch`, `preempt`, `release`, `start_loan` and `end_loan`, passes. |

## Learning (27)

| # | Decision | Reason |
| --- | --- | --- |
| L1 | Estimators are flushed to the `estimators` table every `est_flush_s` and at `Simulation.finish()`. `Simulation(est_path=...)` saves them to an SQLite file, and with `est_warm_start = true` the next run loads them. An ETA overhead estimator `overhead:<zone>` (actual finish − cost-model finish) corrects predictions once it has `eta_overhead_min_n` (10) observations. | Without the overhead term, predictions miss the accept delay, yields and queueing, so warm start had nothing to improve (MAE 2.70 → 2.79 on one seed). With a minimum of 2 observations, cold runs got worse (3.39 → 3.88); with 10, cold runs are unchanged and warm runs improve on all four seeds tried (e.g. 3.45 → 2.33). |
| L2 | On arrival, the resource sends TASK_PROGRESS `phase = "TRAVEL"` with `from_node` and the measured `duration_s`. The owner zone learns `edge:<from>:<to>` and `travel:<zone>`. Zero-length legs (already at the aisle) are skipped. `travel:<zone>` replaces `AVG_TRAVEL_S` in zone load and in `predicted_local_finish`. **[M2, M4 contract: optional fields]** | Zero-length legs pulled the zone mean down (e.g. 8.9 s instead of about 16 s). |
| L3 | Zone load uses a fluid queue over **per-bin** arrivals: `backlog(k+1) = max(0, backlog + arrivals(k)·effort − n·bin)`. `load_60` = backlog at 60 s ÷ (n·H); `load_300` = **peak** backlog over the horizon ÷ (n·H). Arrivals come from a seasonal term (autocorrelation over 10 s bins, period ≤ 600 s, correlation ≥ 0.5) or else the EWMA. The v2.0 linear formula is still computed (`forecast_mae_60_linear`), and `forecast_model = "linear"` switches back to it. | The peak, not the end value, is what matters for loans and arbitration ranking. The seasonal term is what makes a wave predictable (L6). |
| L4 | `tune.py` uses Optuna TPE (seed 42) with 60 trials, run on a process pool, with tuning seeds 100–109 and scenarios workload-spike, random-load and congestion. The objective is exactly the guide's, and +∞ on any invariant violation. Tuned keys: the four λ, `advertise_margin_s`, `advertise_min_gain_s` and `lookahead_s`; the bandit is off during tuning and in the tuned profile. Trial 0 is the default profile. Trials are stored in `results/tuning/<name>.db`, so a stopped run resumes when the same command is run again. | Guide §7.6: tune a subset. The bandit is turned off because it would otherwise override the tuned `advertise_margin_s`. |
| L5 | One shared `ChangeRegistry` per simulation (unique audit ids) writes every bandit change (BANDIT), threshold move ≥ `theta_audit_delta` (THRESHOLD) and `reset_profile()` (RESET) to `audit_logs`. | Guide L5: data for the dashboard's parameter-drift view. |
| L6 | Pre-emptive loan protocol (guide §7.3). Every `loan_check_s`, a zone with `load_300 < loan_offer_below` and ≥ 2 idle home workers offers its idle worker nearest to the neighbour's hub (ASSISTANCE_OFFER, `preemptive = true`) to the neighbour with the highest `load_300 > loan_request_above`. The borrower accepts (ASSISTANCE_REQUEST with `request_id` = offer id) if `backlog/n − backlog/(n+1)` > the worker's travel time. The lender then calls `ledger.start_loan` → WORKER_LOANED, and the resource walks to the borrower's hub and reports that zone. The loan ends after `loan_max_s`, or once the borrower's `load_300 < loan_offer_below` and the worker is idle (`end_loan` → WORKER_RETURNED). **[M2 resource, M3 `start_loan`/`end_loan`]** | As specified. A task taken by a pre-emptively loaned worker in the borrower zone creates no second loan row (ledger `accept`). |
| L6b | `predictable-wave` scenario: 4 waves of 30 orders into zone C, every 300 s, within 15 s, plus light load elsewhere. **[M2 scenario]** | With 20 orders per wave, C's forecast peak (`load_300` ≈ 0.72) never exceeded `loan_request_above` (0.9). 30 orders exceed what C clears alone in one period. |

## Layout (with M2)

| # | Decision | Reason |
| --- | --- | --- |
| LY1 | `layout = "loops"` (`seed.py --layout=loops`): a 6 m cross-aisle joins aisle n and n+1 at the far end; aisle 2 is entered from the hub only and aisle 3 is left towards the hub only. The scenario `congestion-loops` uses it. **[M2]** | Guide §11: in the star layout congestion changes costs but never routes. |

## MQTT bus (with M4)

| # | Decision | Reason |
| --- | --- | --- |
| MQ1 | `MqttBus` keeps a local cache of retained messages. Subscriptions use MQTT 5 retain-as-published, so retained publishes from other processes are cached too. When a local agent subscribes to a pattern this client already holds, the matching unexpired retained messages are delivered to that agent alone. **[M4]** | R3 recovery re-subscribes to get the retained state back. The broker only sends retained messages on a **new** subscription, so a zone recovering on the same client got nothing over MQTT. `test_recovered_agent_gets_retained_state_published_while_it_was_down` fails without this change. |
| MQ2 | `test_mqtt.py` drains the agent inbox before checking, and runs workload-spike and zone-failure over the broker. | Since R1, messages are handled in `tick()`, not on arrival. Over MQTT only invariants and outcomes are checked, because network timing is not deterministic. |

## Contract changes (reviewed with M4; no breaking change, `SCHEMA_VERSION` unchanged)

- `Award`: `lease_expires_sim` is now optional; new `queued`, `batch_id`, `batch_task_ids`.
- `TaskReserved`: `lease_expires_sim` is now optional; new `queued`, `batch_id`.
- `TaskProgress`: phase `TRAVEL`; new `from_node`, `duration_s`.
- `WorkerStatusMsg`: new `queued_task_id`.
- `ZoneStatus`: new `help_given`, `help_received`.
- `DecisionType`: new `PREEMPT`, `ADAPT`.
- `AssistanceRequest`: reused as the reply to a pre-emptive offer, with `request_id` = offer id.

`python export.py` was re-run and `test_contracts.py` covers the new fields.

## Audit against the guide (checked item by item)

Every checklist item in guide §13 was checked against its acceptance test in §4 and §10. Changes made by the audit:

| # | Finding | Change |
| --- | --- | --- |
| AU1 | Four replies had no `causation_id` (guide §12): AWARD after a bid, BID_LOST, TASK_COMPLETED and CONFIRM **[M2]**. | Each now names the message it answers (TASK_BID, TASK_BID, TASK_PROGRESS and AWARD). KPIs are identical on 18 reference runs. |
| AU2 | `end_loan` did not undo the zone change that `start_loan` makes; telemetry fixed it about 1 s later. **[M3]** | An idle worker's `zone_id` goes back to its home zone in the same transaction. |
| AU3 | Hard-coded numbers left (rule 10): a 2-opt pass cap of 5 in two helpers, the yield evidence gain of 2, and the stock-belief half-life of 60 s. | Now `two_opt_max_passes`, `field_yield_gain` and `stock_belief_half_life_s`. Results are identical. |
| AU4 | Acceptance tests missing for §10.1 (`reserve_next`, `reserve_batch`, `preempt`, loans, `zone_stock`), Z4, A7, L2 and A2. | Added: 5 ledger tests (SQLite, and PostgreSQL when available) and 4 scenario tests. |
| AU5 | `optuna>=3.0` in `requirements.txt`; the guide asks for 3.5. | Changed to `optuna>=3.5`. |

Acceptance criteria that are met only in part, and why:

- **S4.** The guide expects the short-pick scenario to raise LOW_STOCK at D-01-R02. With the v2 seed, D-01-R02 holds 75 units against `reorder_min` 20, and a short pick adjusts stock only by the missing part of one line (at most 3 units), so no short pick can cross the minimum. LOW_STOCK is tested by draining stock in a running simulation instead.
- **L6.** Loans do arrive before the wave, and order time falls by 0.8 s (p=0.017, 30 seeds). But zone C's mean wait does not measurably fall: 25.58 vs 25.62 s. The contract net already brings about 9 helpers from A, B and D within 10–17 s of each wave; the pre-emptive loans add 1–2. A minimum loan duration (tested at 0, 120 and 300 s on 12 seeds) did not help, so it was not added.
- **A3.** The guide measures the drop in advertisements on random-load, but random-load now produces no advertisements in either variant. The drop is shown on random-load-multiline instead: 2.39 → 0.62 ads per task, on-time rate unchanged.
- **A2.** The −15 % travel per unit holds on average (−19.5 % over 30 seeds, −22 % over seeds 1–3 in the test), but not on every seed (seed 2: −13 %).
- **L2.** random-load lasts only about 250 s, so "after 10 minutes" is measured on a 150-order run (about 15 minutes). The ETA error falls in 7 of 8 seeds, from 3.14 to 2.61 s.

## Honest findings (details in `results/`)

The summary of the evaluation is in `results/README.md`, with the reasons where a mechanism showed no effect (spec §16.7). Main points (30 seeds):

- Every mechanism changes the results in at least one scenario. BIO-HIVE now beats B1 and B2 in the zone-C spike (59.8 s vs 63.3–63.7 s).
- **Negatives:**
  - Congestion routing slightly hurts on the loops layout. Simulated congestion costs only a 2 s yield, which is less than the detour (an M2 world-model limit).
  - Batching hurts in coordinator-failure (75.3 vs 73.1 s).
  - `lambda_load` has no measurable effect.
  - Pre-emptive loans give only −0.8 s (p=0.017).
- **Tuning:** tuned-v1 improves the objective by 1.6 % on the evaluation seeds (1.4 % on the tuning seeds). The whole gain is in the spike scenario (−3.9 %, p<0.001), bought with more advertisements and travel.
