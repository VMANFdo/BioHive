-- BIO-HIVE database schema (SQLite; portable to PostgreSQL with minor type changes).
-- The database is the AUTHORITY for stock and task ownership. Zone caches and MQTT
-- messages are copies. Timestamps are ISO 8601 UTC text.
--
-- ID conventions
--   zone      A | B | C | D
--   aisle     <zone>-<nn>            e.g. C-04   (also the routing graph node)
--   rack      <aisle>-R<nn>          e.g. C-02-R03
--   shelf     <rack>-S<nn>           e.g. C-02-R03-S01
--   task      TASK-<n>   order ORD-<n>   worker W<n> (human) / R<n> (robot)

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------- layout (01)
CREATE TABLE IF NOT EXISTS zones (
    zone_id        TEXT PRIMARY KEY CHECK (zone_id IN ('A','B','C','D')),
    name           TEXT NOT NULL,
    neighbor_zones TEXT NOT NULL            -- comma separated, e.g. 'B,C'
);

CREATE TABLE IF NOT EXISTS locations (
    location_id TEXT PRIMARY KEY,
    zone_id     TEXT NOT NULL REFERENCES zones(zone_id),
    type        TEXT NOT NULL CHECK (type IN ('ZONE_HUB','AISLE','RACK','SHELF','PACKING','DOCK','CHARGING')),
    parent_id   TEXT REFERENCES locations(location_id),
    graph_node  TEXT NOT NULL,              -- routing node this location is reached from
    x           REAL NOT NULL DEFAULT 0,
    y           REAL NOT NULL DEFAULT 0,
    capacity    INTEGER NOT NULL DEFAULT 0, -- aisles: max units inside at once (e.g. 10)
    restricted  INTEGER NOT NULL DEFAULT 0 CHECK (restricted IN (0,1))
);
CREATE INDEX IF NOT EXISTS ix_locations_zone ON locations(zone_id, type);

CREATE TABLE IF NOT EXISTS location_edges (
    from_node  TEXT NOT NULL,
    to_node    TEXT NOT NULL,
    distance_m REAL NOT NULL CHECK (distance_m > 0),
    one_way    INTEGER NOT NULL DEFAULT 0 CHECK (one_way IN (0,1)),
    restricted INTEGER NOT NULL DEFAULT 0 CHECK (restricted IN (0,1)),
    PRIMARY KEY (from_node, to_node)
);

-- ------------------------------------------------------------- inventory (02)
CREATE TABLE IF NOT EXISTS products (
    sku          TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    weight_kg    REAL NOT NULL DEFAULT 1.0,
    reorder_min  INTEGER NOT NULL DEFAULT 10,   -- low-stock threshold
    handling     TEXT NOT NULL DEFAULT ''       -- comma separated capability flags
);

CREATE TABLE IF NOT EXISTS inventory (
    sku         TEXT NOT NULL REFERENCES products(sku),
    location_id TEXT NOT NULL REFERENCES locations(location_id),
    physical    INTEGER NOT NULL CHECK (physical >= 0),
    reserved    INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    picked      INTEGER NOT NULL DEFAULT 0 CHECK (picked >= 0),
    version     INTEGER NOT NULL DEFAULT 1,     -- optimistic concurrency
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (sku, location_id),
    CHECK (reserved <= physical)                -- available = physical - reserved >= 0
);

CREATE TABLE IF NOT EXISTS inventory_transactions (
    txn_id      TEXT PRIMARY KEY,
    txn_type    TEXT NOT NULL CHECK (txn_type IN ('RECEIVE','RESERVE','RELEASE','PICK','DISPATCH','MOVE','ADJUST')),
    sku         TEXT NOT NULL,
    location_id TEXT NOT NULL,
    quantity    INTEGER NOT NULL,
    order_id    TEXT,
    task_id     TEXT,
    actor       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_invtxn_sku ON inventory_transactions(sku, created_at);

-- ---------------------------------------------------------------- orders (03)
CREATE TABLE IF NOT EXISTS orders (
    order_id     TEXT PRIMARY KEY,
    priority     TEXT NOT NULL CHECK (priority IN ('LOW','NORMAL','HIGH','URGENT')),
    status       TEXT NOT NULL CHECK (status IN ('RECEIVED','VALIDATED','RESERVED','PLANNED','PICKING',
                 'PARTIALLY_PICKED','CONSOLIDATING','PACKING','READY_FOR_DISPATCH','DISPATCHED',
                 'CANCELLED','FAILED','REJECTED')),
    arrived_at   TEXT NOT NULL,
    due_at       TEXT,
    first_pick_at TEXT,
    completed_at TEXT,                          -- READY_FOR_DISPATCH time; used for the KPI
    dispatched_at TEXT
);

CREATE TABLE IF NOT EXISTS order_items (
    order_id   TEXT NOT NULL REFERENCES orders(order_id),
    sku        TEXT NOT NULL REFERENCES products(sku),
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    picked_qty INTEGER NOT NULL DEFAULT 0 CHECK (picked_qty >= 0),
    PRIMARY KEY (order_id, sku)
);

CREATE TABLE IF NOT EXISTS order_status_history (
    order_id   TEXT NOT NULL REFERENCES orders(order_id),
    status     TEXT NOT NULL,
    at         TEXT NOT NULL,
    reason     TEXT
);

-- ---------------------------------------------------------------- workers (04)
CREATE TABLE IF NOT EXISTS workers (
    worker_id     TEXT PRIMARY KEY,
    resource_type TEXT NOT NULL CHECK (resource_type IN ('HUMAN','AMR')),
    name          TEXT NOT NULL,
    home_zone     TEXT NOT NULL REFERENCES zones(zone_id),
    capabilities  TEXT NOT NULL,                -- comma separated Capability values
    shift_start   TEXT NOT NULL DEFAULT '08:00',
    shift_end     TEXT NOT NULL DEFAULT '17:00',
    speed_mps     REAL NOT NULL DEFAULT 1.2
);

CREATE TABLE IF NOT EXISTS worker_status (      -- ONE row per worker: latest position only
    worker_id      TEXT PRIMARY KEY REFERENCES workers(worker_id),
    zone_id        TEXT NOT NULL REFERENCES zones(zone_id),   -- current zone (changes on loan)
    status         TEXT NOT NULL CHECK (status IN ('AVAILABLE','ASSIGNED','IN_PROGRESS','PAUSED',
                   'BREAK','OFFLINE','UNAVAILABLE')),
    location_node  TEXT NOT NULL,
    workload       REAL NOT NULL DEFAULT 0 CHECK (workload BETWEEN 0 AND 1),
    active_task_id TEXT,
    battery        REAL,
    last_seen      TEXT NOT NULL
);

-- ------------------------------------------------------------------ tasks (10)
CREATE TABLE IF NOT EXISTS tasks (
    task_id        TEXT PRIMARY KEY,
    order_id       TEXT REFERENCES orders(order_id),
    task_type      TEXT NOT NULL CHECK (task_type IN ('PICKING','PACKING','REPLENISHMENT','CONSOLIDATION')),
    state          TEXT NOT NULL CHECK (state IN ('CREATED','AVAILABLE','ADVERTISED','BIDDING','RESERVED',
                   'ACCEPTED','IN_PROGRESS','COMPLETED','CANCELLED','FAILED')),
    priority       TEXT NOT NULL CHECK (priority IN ('LOW','NORMAL','HIGH','URGENT')),
    owner_zone     TEXT NOT NULL REFERENCES zones(zone_id),
    location_id    TEXT NOT NULL REFERENCES locations(location_id),
    graph_node     TEXT NOT NULL,
    sku            TEXT,
    quantity       INTEGER NOT NULL DEFAULT 1,
    required_caps  TEXT NOT NULL DEFAULT 'PICKING',
    est_duration_s INTEGER NOT NULL DEFAULT 60,
    deadline       TEXT,
    depends_on     TEXT,                        -- comma separated task_ids that must be COMPLETED first
    reassign_count INTEGER NOT NULL DEFAULT 0,
    version        INTEGER NOT NULL DEFAULT 1,  -- compare-and-set: UPDATE ... WHERE version = ?
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_tasks_state ON tasks(state, owner_zone);
CREATE INDEX IF NOT EXISTS ix_tasks_order ON tasks(order_id);

CREATE TABLE IF NOT EXISTS task_history (
    task_id    TEXT NOT NULL REFERENCES tasks(task_id),
    from_state TEXT,
    to_state   TEXT NOT NULL,
    actor      TEXT NOT NULL,
    reason     TEXT,
    at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_taskhist_task ON task_history(task_id, at);

CREATE TABLE IF NOT EXISTS task_bids (
    bid_id       TEXT PRIMARY KEY,
    task_id      TEXT NOT NULL REFERENCES tasks(task_id),
    bidder_zone  TEXT NOT NULL REFERENCES zones(zone_id),
    worker_id    TEXT NOT NULL REFERENCES workers(worker_id),
    score        REAL NOT NULL,
    d_cost       REAL NOT NULL,
    w_cost       REAL NOT NULL,
    c_cost       REAL NOT NULL,
    p_cost       REAL NOT NULL,
    eta_s        INTEGER NOT NULL,
    selected     INTEGER NOT NULL DEFAULT 0 CHECK (selected IN (0,1)),
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_bids_task ON task_bids(task_id);

CREATE TABLE IF NOT EXISTS task_assignments (
    reservation_id TEXT PRIMARY KEY,
    task_id        TEXT NOT NULL REFERENCES tasks(task_id),
    worker_id      TEXT NOT NULL REFERENCES workers(worker_id),
    owner_zone     TEXT NOT NULL REFERENCES zones(zone_id),
    lease_expires  TEXT NOT NULL,
    accepted_at    TEXT,
    released_at    TEXT,
    release_reason TEXT
);
-- Only ONE live reservation per task: this is what stops two workers owning a task.
CREATE UNIQUE INDEX IF NOT EXISTS ux_one_active_reservation
    ON task_assignments(task_id) WHERE released_at IS NULL;

-- ------------------------------------------------------- agents / signals (05, 06)
CREATE TABLE IF NOT EXISTS agent_status (
    agent_id       TEXT PRIMARY KEY,
    zone_id        TEXT REFERENCES zones(zone_id),
    state          TEXT NOT NULL CHECK (state IN ('ONLINE','DEGRADED','AUTONOMOUS','OFFLINE')),
    last_heartbeat TEXT NOT NULL,
    queue_depth    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS signals (
    signal_id    TEXT PRIMARY KEY,
    signal_type  TEXT NOT NULL,
    zone_id      TEXT NOT NULL REFERENCES zones(zone_id),
    aisle        TEXT,
    severity     TEXT NOT NULL CHECK (severity IN ('INFO','WARNING','CRITICAL')),
    value        REAL,
    activated_at TEXT NOT NULL,
    ttl_s        INTEGER NOT NULL,
    cleared_at   TEXT,
    active       INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);
CREATE INDEX IF NOT EXISTS ix_signals_active ON signals(active, zone_id);

-- -------------------------------------------------------- history / ops (12, 14, 21)
CREATE TABLE IF NOT EXISTS messages (           -- important messages only, not telemetry
    message_id     TEXT PRIMARY KEY,
    correlation_id TEXT,
    topic          TEXT NOT NULL,
    event          TEXT NOT NULL,
    sender         TEXT NOT NULL,
    at             TEXT NOT NULL,
    payload        TEXT NOT NULL                -- JSON
);
CREATE INDEX IF NOT EXISTS ix_messages_corr ON messages(correlation_id);

CREATE TABLE IF NOT EXISTS movements (          -- sampled history, one row per node visit
    worker_id TEXT NOT NULL,
    node      TEXT NOT NULL,
    at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    incident_id TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    subject     TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    action      TEXT
);

CREATE TABLE IF NOT EXISTS config (
    key     TEXT NOT NULL,
    scope   TEXT NOT NULL DEFAULT 'global',     -- 'global' or zone id
    value   TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (key, scope)
);

CREATE TABLE IF NOT EXISTS kpi_runs (
    run_id    TEXT NOT NULL,
    scenario  TEXT NOT NULL,
    mode      TEXT NOT NULL CHECK (mode IN ('BIOHIVE','BASELINE')),
    metric    TEXT NOT NULL,
    value     REAL NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (run_id, metric)
);

CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    actor     TEXT NOT NULL,
    action    TEXT NOT NULL,
    entity    TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    at        TEXT NOT NULL
);

-- ----------------------------------------------------------- handy views
CREATE VIEW IF NOT EXISTS v_available_stock AS
SELECT sku, location_id, physical, reserved, picked, physical - reserved AS available
FROM inventory;

CREATE VIEW IF NOT EXISTS v_zone_load AS
SELECT owner_zone AS zone_id,
       SUM(CASE WHEN state IN ('AVAILABLE','ADVERTISED','BIDDING') THEN 1 ELSE 0 END) AS pending_tasks,
       SUM(CASE WHEN state IN ('RESERVED','ACCEPTED','IN_PROGRESS') THEN 1 ELSE 0 END) AS active_tasks
FROM tasks GROUP BY owner_zone;
