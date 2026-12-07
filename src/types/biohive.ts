export type ZoneId = 'A' | 'B' | 'C' | 'D';
export type ControllerMode = 'BIOHIVE' | 'B1_GREEDY' | 'B2_OPTIMIZER' | 'B3_NO_COOP';
export type LayoutMode = 'star' | 'loops';
export type PriorityLevel = 'LOW' | 'NORMAL' | 'HIGH' | 'URGENT';
export type SafetyScope = 'ALL' | 'ZONE' | 'AISLE' | 'RESOURCE';

export interface ZoneLayout {
  zone_id: ZoneId;
  name: string;
  neighbors: string;
}

export interface LocationNode {
  location_id: string;
  zone_id: ZoneId;
  type:
    | 'ZONE_HUB'
    | 'AISLE'
    | 'RACK'
    | 'SHELF'
    | 'PACKING'
    | 'DOCK'
    | 'CHARGING'
    | 'TOTE'
    | 'STAGING'
    | 'QUARANTINE'
    | 'PASSING';
  parent_id: string | null;
  graph_node: string;
  x: number;
  y: number;
  capacity: number;
  restricted: number;
  passing_node: string | null;
}

export interface LocationEdge {
  from_node: string;
  to_node: string;
  distance_m: number;
  width_m: number;
  narrow: number;
  one_way: number;
  restricted: number;
  allowed_types: string;
}

export interface ProductInfo {
  sku: string;
  name: string;
  weight_kg: number;
  sku_class: string;
  reorder_min: number;
}

export interface InventoryRecord {
  sku: string;
  location_id: string;
  on_hand: number;
  reserved: number;
}

export interface WarehouseLayout {
  layout: LayoutMode;
  zones: ZoneLayout[];
  locations: LocationNode[];
  edges: LocationEdge[];
  products: ProductInfo[];
  inventory: InventoryRecord[];
  scenarios: string[];
  controllers: ControllerMode[];
}

export interface ResourceSnapshot {
  worker_id: string;
  resource_type: 'HUMAN' | 'AMR';
  home_zone: ZoneId;
  zone: ZoneId;
  status: string;
  phase: string;
  alive: boolean;
  node: string;
  next_node: string | null;
  edge_progress: number;
  x: number;
  y: number;
  target_node: string | null;
  path: string[];
  active_task_id: string | null;
  queued_task_id: string | null;
  batch_id: string | null;
  battery: number | null;
  load: number;
  speed_mps: number;
  dist_m: number;
  busy_s: number;
  yields: number;
  safety_stopped: boolean;
  yielding: boolean;
}

export interface AisleSnapshot {
  aisle_id: string;
  zone: ZoneId;
  occupancy: number;
  capacity: number;
  occupants: string[];
  forced_occupancy: number | null;
  congested: boolean;
  blocked: boolean;
  narrow: boolean;
  reserved_by: string | null;
  safety_stopped: boolean;
}

export interface ZoneSnapshot {
  zone_id: ZoneId;
  mode: string;
  alive: boolean;
  load_now: number;
  load_60: number;
  load_300: number;
  pending_tasks: number;
  active_tasks: number;
  idle_workers: number;
  active_signals: string[];
  loans_out: number;
  help_given: number;
  custody_of: string[];
}

export interface OrderSnapshot {
  order_id: string;
  priority: PriorityLevel;
  status: string;
  arrival_sim: number;
  due_sim: number | null;
  ready_sim: number | null;
  reason: string | null;
  total_tasks: number;
  completed_tasks: number;
}

export interface TaskSnapshot {
  task_id: string;
  order_id: string | null;
  task_type: string;
  state: string;
  priority: PriorityLevel;
  owner_zone: ZoneId;
  location_id: string;
  graph_node: string;
  sku: string | null;
  quantity: number;
  remaining_qty: number;
  picked_qty: number;
  assigned_worker: string | null;
  batch_id: string | null;
  queued_after: string | null;
  updated_sim: number;
}

export interface SafetyStopRecord {
  stop_id: string;
  scope: SafetyScope;
  target: string | null;
  reason: string;
  sim_time: number;
  held_tasks: string[];
  frozen_workers: string[];
  active: boolean;
  cleared_sim: number | null;
}

export interface SafetyIncident {
  kind: 'SAFETY_STOP' | 'SAFETY_CLEAR';
  stop_id: string;
  scope: SafetyScope;
  target: string | null;
  reason: string;
  held_tasks?: string[];
  frozen_workers?: string[];
  sim_time: number;
}

export interface MovementAlertRecord {
  event: string;
  alert_id: string;
  node: string;
  worker_ids: string[];
  kind: string;
  severity: string;
  sim_time: number;
}

export interface BusEventRecord {
  message_id: string;
  sim_time: number;
  event: string;
  topic: string;
  sender: string;
  correlation_id: string | null;
  dropped: boolean;
  payload: Record<string, unknown>;
}

export interface DecisionRecord {
  decision_id: string;
  agent: string;
  sim_time: number;
  type: string;
  subject: string;
  level: string;
  chosen?: string | null;
  reason: string;
  predicted_finish_sim?: number | null;
}

export interface KpiSnapshot {
  orders: number;
  orders_ready: number;
  order_time_mean_s: number | null;
  order_time_p50_s: number | null;
  order_time_p95_s: number | null;
  on_time_rate: number | null;
  allocation_latency_mean_s: number | null;
  tasks_completed: number;
  messages_per_task: number | null;
  autonomy_share: number | null;
  eta_mae_s: number | null;
  utilization_mean: number;
  zone_load_cv: number;
  advertisements: number;
  bids: number;
  loans: number;
  lease_expiries: number;
  invariant_violations: number;
  contract_errors: number;
  travel_m_per_unit: number | null;
  batches: number;
  preemptions: number;
  help_given: number;
  yields: number;
  [key: string]: number | null | undefined;
}

export interface SimulationSnapshot {
  adapter: 'python-live' | 'preview-fallback';
  sim_time: number;
  running: boolean;
  speed: number;
  seed: number;
  controller: ControllerMode;
  layout: LayoutMode;
  active_scenario: string | null;
  coordinator: {
    alive: boolean;
    mode: string;
  };
  ledger_available: boolean;
  bus: {
    down: boolean;
    loss: number;
    delay_s: number;
  };
  kpis: KpiSnapshot;
  zones: ZoneSnapshot[];
  resources: ResourceSnapshot[];
  aisles: AisleSnapshot[];
  orders: OrderSnapshot[];
  tasks: TaskSnapshot[];
  inventory: InventoryRecord[];
  safety: {
    active_stops: SafetyStopRecord[];
    history: SafetyStopRecord[];
    incidents: SafetyIncident[];
  };
  movement: {
    narrow_aisles: string[];
    slot_reservations: Record<string, string>;
    yielding_workers: string[];
    conflicts_detected: number;
    deadlocks_resolved: number;
    recent_alerts: MovementAlertRecord[];
  };
  events: BusEventRecord[];
  recent_decisions: DecisionRecord[];
}
