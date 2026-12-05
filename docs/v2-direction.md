# v2.0 contract (unmerged)

Source: branch `updated_data_models_and_contracts`, commit `1d87198`. This is not what `dev` runs.
On that branch the tests, `export.py` and the demo fail on import, and its README refers to a Ledger
module (`biohive_core.ledger`) that the branch does not contain.

## Main changes

| Area | v1 (`dev`) | v2.0 |
| --- | --- | --- |
| Events | 40 | 62 |
| Shared state | Agents write the database with compare-and-set | Changes go through a Ledger with idempotent commands |
| Time | Wall-clock timestamps | One simulated clock; expiry in sim seconds |
| Score | Weighted 0..1 terms | Cost in seconds; bidders send raw components, the task owner scores |
| Task states | 10 | 11, adding `ON_HOLD` for safety stops |
| Leases | Reservation lease, 10 s | 10 s reserved, 30 s active, renewed every 10 s |
| Agent states | `AgentState` | Modes: normal, autonomous, degraded, custody, offline |
| Cooperation | Advertise and bid | Adds bid holds, awards, declines and worker loans |
| Control levels | None | L0 zone to L4 safety layer or human |
| Configuration | `config` table seeded from `seed.py` | `config.py` with defaults, bounds and tunable flags |
| Explanation | Score terms in bids | A decision record for each choice |

Details are in that branch's `biohive_contracts/README.md` and `how_it_works.md`:

```bash
git show origin/updated_data_models_and_contracts:contracts_data_models/biohive_contracts/how_it_works.md
```

## Needed before merging

- `export.py`, tests, `schema.sql`, `seed.py` and the simulator that match v2.0
- The Ledger module
- The migration note its code mentions (`MIGRATION_v1_to_v2.md`), if it exists
- Resolved conflicts with `dev`, then update of the documents in this folder
