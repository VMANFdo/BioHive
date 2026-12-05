# BIO-HIVE data contract (v2.0)

One shared definition of **what is stored** and **what is sent**. Every team member imports this package; nobody retypes a state name, topic, field name or config key.

```
biohive_contracts/
  enums.py          vocabulary: 11 task states, 8 worker statuses, agent modes, autonomy levels, 62 events
  models.py         one payload model per event; all times are SIM seconds
  envelope.py       wrapper v2: message / correlation / causation ids, sim_time, expires_at_sim
  topics.py         topic tree v2, addressed events, QoS 0/1, retain + TTL per event
  state_machine.py  legal task transitions incl. ON_HOLD; leased and waiting state sets
  config.py         ~60 parameters with defaults, bounds and tunable flags; profiles; per-zone overrides
  scoring.py        the shared cost function in seconds, response threshold, pressure field
```

## Send and receive (any component)

```python
from biohive_contracts import *

comp = CostComponents(t_travel=30, t_queue=0, t_cong=0, t_handle=20, load=0.1)
bid = TaskBid(bid_id="BID-A-1", task_id="TASK-501", bidder_zone=ZoneId.A, worker_id="W1",
              components=comp, bidder_cost_s=50.6, hold_until_sim=clock.now() + 3)
env = make_envelope(Event.TASK_BID, "zone-agent-A", bid, sim_time=clock.now(),
                    correlation_id="TASK-501", causation_id=advert_env.message_id)
topic, qos, retain = route(env, zone="C")        # bids are addressed to the OWNER zone
client.publish(topic, env.model_dump_json(), qos=qos, retain=retain)

# subscriber
env = Envelope.model_validate_json(msg.payload)  # validates envelope AND payload
if env.is_expired(clock.now()) or dedup.seen(env):
    return
bid = env.parsed()
cost, terms = cost_seconds(bid.components, Config(), clock.now(), deadline_sim)   # owner scores
```

## Rules

1. **One event = one payload model.** To add one: enum in `Event`, model in `models.py`, a row in `PAYLOAD_MODELS`, a topic rule in `topics.py`, an example in `export.py`. Then run `python export.py` and the tests.
2. **Unknown fields are rejected.**
3. **One clock.** Payload times are sim seconds. Expiry is checked against `clock.now()`.
4. **The database is the authority.** Change shared state only through the Ledger (`biohive_core.ledger`).
5. **Bidders send raw components; owners score.** Never compare a cost computed in another zone.
6. **Addressed events** (TASK_ADVERTISEMENT, TASK_BID, CONFIRM, DECLINE) need `route(env, zone=...)`.
7. **Safety and eligibility are not tunable** (`Param.tunable = False`).
8. **Do not change a contract alone.** Bump `SCHEMA_VERSION` for breaking changes.

## Default parameters

See `config.py` or `config/default.json` (generated). Key ones:

| Key | Default |
| --- | --- |
| lease_reserved_s / lease_active_s / lease_renew_s | 10 / 30 / 10 |
| bid_window_s / hold_extra_s / max_hops | 2 / 1 / 2 |
| T_ref_s, lambda_late / load / cap / batt | 60, 2.0 / 1.0 / 1.0 / 0.5 |
| congestion_activate / recover, min_signal_dwell_s, field_decay_k, quorum_sources | 0.85 / 0.60, 10, 0.05, 2 |
| workload_spike / recover, pending_spike | 0.80 / 0.65, 10 |
| advertise_margin_s, custody_timeout_s | 30, 30 |
| battery_min_for_task / opportunity_charge | 0.25 / 0.60 |

These are starting values, not validated figures.
