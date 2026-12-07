import type {
  AisleSnapshot,
  BusEventRecord,
  ControllerMode,
  InventoryRecord,
  LayoutMode,
  LocationEdge,
  LocationNode,
  MovementAlertRecord,
  OrderSnapshot,
  ProductInfo,
  ResourceSnapshot,
  SafetyIncident,
  SafetyScope,
  SafetyStopRecord,
  SimulationSnapshot,
  TaskSnapshot,
  WarehouseLayout,
  ZoneId,
  ZoneSnapshot,
} from '../types/biohive';
import type { ResetInput, SimAdapter, SubmitOrderInput } from './simAdapter';

const HUB_XY: Record<ZoneId, [number, number]> = {
  A: [0, 0],
  B: [40, 0],
  C: [0, 40],
  D: [40, 40],
};
const PACK_XY: [number, number] = [20, 20];
const ZONE_NEIGHBORS: Record<ZoneId, ZoneId[]> = {
  A: ['B', 'C'],
  B: ['A', 'D'],
  C: ['A', 'D'],
  D: ['B', 'C'],
};

const PRODUCTS: ProductInfo[] = [
  { sku: 'SKU-101', name: 'Bearing set', weight_kg: 2.0, sku_class: 'STD', reorder_min: 15 },
  { sku: 'SKU-205', name: 'Hydraulic valve', weight_kg: 3.5, sku_class: 'HEAVY', reorder_min: 8 },
  { sku: 'SKU-310', name: 'Cable drum', weight_kg: 5.0, sku_class: 'HEAVY', reorder_min: 20 },
  { sku: 'SKU-120', name: 'Fastener pack', weight_kg: 0.5, sku_class: 'SMALL', reorder_min: 30 },
  { sku: 'SKU-230', name: 'Safety gloves', weight_kg: 0.3, sku_class: 'SMALL', reorder_min: 25 },
  { sku: 'SKU-340', name: 'LED panel', weight_kg: 1.8, sku_class: 'STD', reorder_min: 10 },
  { sku: 'SKU-450', name: 'Control board', weight_kg: 0.4, sku_class: 'SMALL', reorder_min: 12 },
  { sku: 'SKU-560', name: 'Pallet strap', weight_kg: 0.2, sku_class: 'SMALL', reorder_min: 40 },
];

const SEED_INVENTORY: Array<[string, string, number]> = [
  ['SKU-101', 'A-01-R01', 50],
  ['SKU-101', 'B-01-R02', 30],
  ['SKU-205', 'C-02-R03', 20],
  ['SKU-205', 'D-02-R01', 15],
  ['SKU-310', 'D-01-R02', 75],
  ['SKU-310', 'C-03-R02', 40],
  ['SKU-120', 'B-02-R01', 120],
  ['SKU-120', 'A-02-R03', 60],
  ['SKU-230', 'B-03-R02', 90],
  ['SKU-230', 'C-01-R01', 50],
  ['SKU-340', 'C-04-R01', 40],
  ['SKU-340', 'A-03-R01', 25],
  ['SKU-450', 'D-03-R03', 60],
  ['SKU-450', 'B-04-R03', 30],
  ['SKU-560', 'A-04-R02', 200],
  ['SKU-560', 'D-04-R01', 100],
];

const SCENARIOS = [
  'cancellation',
  'congestion',
  'congestion-loops',
  'coordinator-failure',
  'database-down',
  'happy',
  'lease-expiry',
  'message-loss',
  'noisy-congestion',
  'predictable-wave',
  'random-load',
  'random-load-multiline',
  'short-pick',
  'stock-conflict',
  'urgent-preemption',
  'worker-failure',
  'workload-spike',
  'zone-failure',
];

function buildSeedLayout(layoutMode: LayoutMode): WarehouseLayout {
  const zones = (['A', 'B', 'C', 'D'] as ZoneId[]).map((z) => ({
    zone_id: z,
    name: `Zone ${z}`,
    neighbors: ZONE_NEIGHBORS[z].join(','),
  }));

  const locations: LocationNode[] = [
    { location_id: 'PACK-01', zone_id: 'B', type: 'PACKING', parent_id: null, graph_node: 'PACK-01', x: PACK_XY[0], y: PACK_XY[1], capacity: 0, restricted: 0, passing_node: null },
    { location_id: 'STAGING-01', zone_id: 'B', type: 'STAGING', parent_id: null, graph_node: 'PACK-01', x: PACK_XY[0], y: PACK_XY[1], capacity: 0, restricted: 0, passing_node: null },
    { location_id: 'QUAR-01', zone_id: 'B', type: 'QUARANTINE', parent_id: null, graph_node: 'PACK-01', x: PACK_XY[0], y: PACK_XY[1], capacity: 0, restricted: 0, passing_node: null },
  ];

  const edges: LocationEdge[] = [];
  const loops = layoutMode === 'loops';

  for (const z of ['A', 'B', 'C', 'D'] as ZoneId[]) {
    const [hx, hy] = HUB_XY[z];
    const hub = `${z}-HUB`;
    locations.push({ location_id: hub, zone_id: z, type: 'ZONE_HUB', parent_id: null, graph_node: hub, x: hx, y: hy, capacity: 0, restricted: 0, passing_node: null });
    locations.push({ location_id: `${z}-CHG`, zone_id: z, type: 'CHARGING', parent_id: hub, graph_node: hub, x: hx, y: hy, capacity: 0, restricted: 0, passing_node: null });
    edges.push({ from_node: hub, to_node: 'PACK-01', distance_m: 28, width_m: 3, narrow: 0, one_way: 0, restricted: 0, allowed_types: 'HUMAN,AMR' });
    edges.push({ from_node: 'PACK-01', to_node: hub, distance_m: 28, width_m: 3, narrow: 0, one_way: 0, restricted: 0, allowed_types: 'HUMAN,AMR' });

    for (let n = 1; n <= 4; n++) {
      const aisle = `${z}-0${n}`;
      const ax = hx + 6 * n;
      const ay = hy + (z === 'A' || z === 'B' ? 5 : -5);
      const narrow = n === 4 ? 1 : 0;
      locations.push({ location_id: aisle, zone_id: z, type: 'AISLE', parent_id: hub, graph_node: aisle, x: ax, y: ay, capacity: 10, restricted: 0, passing_node: `${aisle}-P` });
      locations.push({ location_id: `${aisle}-P`, zone_id: z, type: 'PASSING', parent_id: aisle, graph_node: aisle, x: ax, y: ay, capacity: 0, restricted: 0, passing_node: null });
      const dist = 8 + 4 * n;
      const oneIn = loops && n === 2;
      const oneOut = loops && n === 3;
      if (!oneOut) edges.push({ from_node: hub, to_node: aisle, distance_m: dist, width_m: narrow ? 1.2 : 2.0, narrow, one_way: oneIn ? 1 : 0, restricted: 0, allowed_types: 'HUMAN,AMR' });
      if (!oneIn) edges.push({ from_node: aisle, to_node: hub, distance_m: dist, width_m: narrow ? 1.2 : 2.0, narrow, one_way: oneOut ? 1 : 0, restricted: 0, allowed_types: 'HUMAN,AMR' });
      if (loops && n < 4) {
        const nxt = `${z}-0${n + 1}`;
        edges.push({ from_node: aisle, to_node: nxt, distance_m: 6, width_m: 2, narrow: 0, one_way: 0, restricted: 0, allowed_types: 'HUMAN,AMR' });
        edges.push({ from_node: nxt, to_node: aisle, distance_m: 6, width_m: 2, narrow: 0, one_way: 0, restricted: 0, allowed_types: 'HUMAN,AMR' });
      }
      for (let r = 1; r <= 3; r++) {
        locations.push({ location_id: `${aisle}-R0${r}`, zone_id: z, type: 'RACK', parent_id: aisle, graph_node: aisle, x: ax, y: ay + r, capacity: 0, restricted: 0, passing_node: null });
      }
    }

    for (const nb of ZONE_NEIGHBORS[z]) {
      edges.push({ from_node: hub, to_node: `${nb}-HUB`, distance_m: 40, width_m: 3, narrow: 0, one_way: 0, restricted: 0, allowed_types: 'HUMAN,AMR' });
    }
  }

  return {
    layout: layoutMode,
    zones,
    locations,
    edges,
    products: PRODUCTS,
    inventory: SEED_INVENTORY.map(([sku, location_id, on_hand]) => ({ sku, location_id, on_hand, reserved: 0 })),
    scenarios: SCENARIOS,
    controllers: ['BIOHIVE', 'B1_GREEDY', 'B2_OPTIMIZER', 'B3_NO_COOP'],
  };
}

interface InternalTask extends TaskSnapshot {
  pick_s_left: number;
  hold_return_state?: string | null;
}

export class PreviewAdapter implements SimAdapter {
  readonly mode = 'preview-fallback' as const;
  private timer: number | null = null;
  private onLayoutCb?: (l: WarehouseLayout) => void;
  private onSnapshotCb?: (s: SimulationSnapshot) => void;

  private layoutData!: WarehouseLayout;
  private nodeXY = new Map<string, [number, number]>();
  private simTime = 0;
  private running = false;
  private speed = 1;
  private seed = 7;
  private controller: ControllerMode = 'BIOHIVE';
  private layoutMode: LayoutMode = 'star';
  private activeScenario: string | null = null;
  private coordinatorAlive = true;
  private ledgerAvailable = true;
  private disconnectedZones = new Set<ZoneId>();
  private busDown = false;
  private busLoss = 0;
  private busDelay = 0;
  private resources: ResourceSnapshot[] = [];
  private resourceEdgeProgress = new Map<string, number>();
  private aisles = new Map<string, AisleSnapshot>();
  private orders: OrderSnapshot[] = [];
  private tasks: InternalTask[] = [];
  private inventory: InventoryRecord[] = [];
  private events: BusEventRecord[] = [];
  private stops: SafetyStopRecord[] = [];
  private incidents: SafetyIncident[] = [];
  private alerts: MovementAlertRecord[] = [];
  private conflictsDetected = 0;
  private deadlocksResolved = 0;
  private adCount = 0;
  private bidCount = 0;
  private loanCount = 0;
  private taskSeq = 500;
  private orderSeq = 2000;
  private msgSeq = 0;
  private stopSeq = 0;
  private scheduled: Array<{ at: number; fn: () => void }> = [];

  constructor() {
    this.initState(7, 'BIOHIVE', 'star');
  }

  private initState(seed: number, controller: ControllerMode, layoutMode: LayoutMode): void {
    this.seed = seed;
    this.controller = controller;
    this.layoutMode = layoutMode;
    this.layoutData = buildSeedLayout(layoutMode);
    this.nodeXY.clear();
    for (const loc of this.layoutData.locations) {
      this.nodeXY.set(loc.location_id, [loc.x, loc.y]);
    }
    this.simTime = 0;
    this.running = false;
    this.activeScenario = null;
    this.coordinatorAlive = true;
    this.ledgerAvailable = true;
    this.disconnectedZones.clear();
    this.busDown = false;
    this.busLoss = 0;
    this.busDelay = 0;
    this.orders = [];
    this.tasks = [];
    this.events = [];
    this.stops = [];
    this.incidents = [];
    this.alerts = [];
    this.conflictsDetected = 0;
    this.deadlocksResolved = 0;
    this.adCount = 0;
    this.bidCount = 0;
    this.loanCount = 0;
    this.taskSeq = 500;
    this.orderSeq = 2000;
    this.scheduled = [];
    this.inventory = this.layoutData.inventory.map((i) => ({ ...i }));

    this.aisles.clear();
    for (const loc of this.layoutData.locations) {
      if (loc.type === 'AISLE') {
        this.aisles.set(loc.location_id, {
          aisle_id: loc.location_id,
          zone: loc.zone_id,
          occupancy: 0,
          capacity: loc.capacity,
          occupants: [],
          forced_occupancy: null,
          congested: false,
          blocked: false,
          narrow: loc.location_id.endsWith('-04'),
          reserved_by: null,
          safety_stopped: false,
        });
      }
    }

    const res: ResourceSnapshot[] = [];
    let wid = 0;
    let rid = 0;
    for (const z of ['A', 'B', 'C', 'D'] as ZoneId[]) {
      const [hx, hy] = HUB_XY[z];
      for (let i = 0; i < 3; i++) {
        wid++;
        res.push({
          worker_id: `W${wid}`,
          resource_type: 'HUMAN',
          home_zone: z,
          zone: z,
          status: 'AVAILABLE',
          phase: 'IDLE',
          alive: true,
          node: `${z}-HUB`,
          next_node: null,
          edge_progress: 0,
          x: hx,
          y: hy,
          target_node: null,
          path: [`${z}-HUB`],
          active_task_id: null,
          queued_task_id: null,
          batch_id: null,
          battery: null,
          load: 0,
          speed_mps: 1.2,
          dist_m: 0,
          busy_s: 0,
          yields: 0,
          safety_stopped: false,
          yielding: false,
        });
      }
      if (z === 'A' || z === 'C') {
        for (let r = 0; r < 2; r++) {
          rid++;
          res.push({
            worker_id: `R${rid}`,
            resource_type: 'AMR',
            home_zone: z,
            zone: z,
            status: 'AVAILABLE',
            phase: 'IDLE',
            alive: true,
            node: `${z}-HUB`,
            next_node: null,
            edge_progress: 0,
            x: hx,
            y: hy,
            target_node: null,
            path: [`${z}-HUB`],
            active_task_id: null,
            queued_task_id: null,
            batch_id: null,
            battery: 0.9,
            load: 0,
            speed_mps: 1.5,
            dist_m: 0,
            busy_s: 0,
            yields: 0,
            safety_stopped: false,
            yielding: false,
          });
        }
      }
    }
    this.resources = res;
    this.resourceEdgeProgress.clear();
  }

  private pushEvent(event: string, topic: string, sender: string, payload: Record<string, unknown>, correlation_id: string | null = null): void {
    this.msgSeq++;
    this.events.unshift({
      message_id: `MSG-${String(this.msgSeq).padStart(5, '0')}`,
      sim_time: Number(this.simTime.toFixed(2)),
      event,
      topic,
      sender,
      correlation_id,
      dropped: this.busDown,
      payload,
    });
    if (this.events.length > 80) this.events.length = 80;
  }

  private shortestPath(from: string, to: string): string[] {
    if (from === to) return [from];
    const dist = new Map<string, number>([[from, 0]]);
    const prev = new Map<string, string>();
    const unvisited = new Set<string>(this.layoutData.locations.map((l) => l.graph_node));

    while (unvisited.size > 0) {
      let cur: string | null = null;
      let best = Infinity;
      for (const n of unvisited) {
        const d = dist.get(n) ?? Infinity;
        if (d < best) {
          best = d;
          cur = n;
        }
      }
      if (!cur || best === Infinity || cur === to) break;
      unvisited.delete(cur);

      for (const e of this.layoutData.edges) {
        if (e.from_node !== cur) continue;
        const aisle = this.aisles.get(e.to_node);
        if (aisle?.blocked && e.to_node !== to) continue;
        const penalty = aisle?.congested ? 1.8 : 1.0;
        const alt = best + e.distance_m * penalty;
        if (alt < (dist.get(e.to_node) ?? Infinity)) {
          dist.set(e.to_node, alt);
          prev.set(e.to_node, cur);
        }
      }
    }

    const path: string[] = [];
    let u: string | undefined = to;
    while (u) {
      path.unshift(u);
      if (u === from) break;
      u = prev.get(u);
    }
    return path[0] === from ? path : [from];
  }

  private edgeLength(a: string, b: string): number {
    return this.layoutData.edges.find((e) => e.from_node === a && e.to_node === b)?.distance_m ?? 12;
  }

  private isWorkerFrozen(wid: string): boolean {
    const r = this.resources.find((x) => x.worker_id === wid);
    for (const s of this.stops) {
      if (!s.active) continue;
      if (s.scope === 'ALL') return true;
      if (s.scope === 'RESOURCE' && s.target === wid) return true;
      if (s.scope === 'ZONE' && r && s.target === r.zone) return true;
      if (s.scope === 'AISLE' && r && s.target && (r.node === s.target || r.next_node === s.target)) return true;
    }
    return false;
  }

  private tickOnce(dt: number): void {
    this.simTime += dt;
    const due = this.scheduled.filter((s) => s.at <= this.simTime + 1e-6);
    if (due.length > 0) {
      this.scheduled = this.scheduled.filter((s) => s.at > this.simTime + 1e-6);
      due.forEach((d) => d.fn());
    }

    // Allocate AVAILABLE tasks
    if (this.ledgerAvailable) {
      const availableTasks = this.tasks.filter((t) => t.state === 'AVAILABLE');
      for (const task of availableTasks) {
        if (this.disconnectedZones.has(task.owner_zone)) continue;
        const local = this.resources.filter((r) => r.alive && r.status === 'AVAILABLE' && r.zone === task.owner_zone && !this.isWorkerFrozen(r.worker_id));
        let chosen = local[0];
        if (!chosen && this.controller !== 'B3_NO_COOP') {
          this.adCount++;
          this.pushEvent('TASK_ADVERTISEMENT', `biohive/zones/${task.owner_zone}/advertisements`, `zone-agent-${task.owner_zone}`, { task_id: task.task_id, origin_zone: task.owner_zone, location: task.graph_node }, task.task_id);
          const remote = this.resources.filter((r) => r.alive && r.status === 'AVAILABLE' && !this.isWorkerFrozen(r.worker_id));
          if (remote.length > 0) {
            chosen = remote[0];
            this.bidCount++;
            this.loanCount++;
            this.pushEvent('TASK_BID', `biohive/zones/${task.owner_zone}/bids`, `zone-agent-${chosen.zone}`, { task_id: task.task_id, worker_id: chosen.worker_id, bidder_zone: chosen.zone }, task.task_id);
            this.pushEvent('WORKER_LOANED', `biohive/zones/${task.owner_zone}/assistance`, 'ledger', { worker_id: chosen.worker_id, from_zone: chosen.home_zone, to_zone: task.owner_zone, task_id: task.task_id }, task.task_id);
          }
        }
        if (chosen) {
          task.state = 'ACCEPTED';
          task.assigned_worker = chosen.worker_id;
          task.updated_sim = this.simTime;
          chosen.status = 'ASSIGNED';
          chosen.phase = 'TRAVEL';
          chosen.zone = task.owner_zone;
          chosen.active_task_id = task.task_id;
          chosen.target_node = task.graph_node;
          chosen.path = this.shortestPath(chosen.node, task.graph_node);
          chosen.next_node = chosen.path[1] ?? null;
          this.resourceEdgeProgress.set(chosen.worker_id, 0);
          this.pushEvent('AWARD', `biohive/resources/${chosen.worker_id}/commands`, `zone-agent-${task.owner_zone}`, { task_id: task.task_id, worker_id: chosen.worker_id }, task.task_id);
        }
      }
    }

    // Move resources
    for (const r of this.resources) {
      r.safety_stopped = this.isWorkerFrozen(r.worker_id);
      if (!r.alive || r.safety_stopped) continue;
      r.yielding = false;

      if (r.active_task_id) r.busy_s += dt;
      const task = r.active_task_id ? this.tasks.find((t) => t.task_id === r.active_task_id) : undefined;
      if (task && task.state === 'ON_HOLD') continue;

      if ((r.phase === 'TRAVEL' || r.phase === 'RETURN') && r.path.length > 1) {
        const cur = r.path[0];
        const nxt = r.path[1];
        const aisle = this.aisles.get(nxt);
        if (aisle?.blocked && nxt !== r.target_node && r.target_node) {
          r.path = this.shortestPath(r.node, r.target_node);
          r.next_node = r.path[1] ?? null;
          continue;
        }
        if (aisle?.narrow && aisle.occupants.some((o) => o !== r.worker_id)) {
          r.yielding = true;
          r.yields++;
          this.conflictsDetected++;
          this.alerts.unshift({
            event: 'MOVEMENT_ALERT',
            alert_id: `MOV-${String(this.conflictsDetected).padStart(5, '0')}`,
            node: nxt,
            worker_ids: [r.worker_id, aisle.occupants[0]],
            kind: 'CONFLICT',
            severity: 'WARNING',
            sim_time: this.simTime,
          });
          continue;
        }

        const edgeLen = this.edgeLength(cur, nxt);
        let prog = (this.resourceEdgeProgress.get(r.worker_id) ?? 0) + r.speed_mps * dt;
        r.dist_m += r.speed_mps * dt;
        if (r.battery !== null) r.battery = Math.max(0.15, r.battery - r.speed_mps * dt * 0.0005);

        if (prog >= edgeLen) {
          prog = 0;
          r.path.shift();
          r.node = nxt;
          r.next_node = r.path[1] ?? null;
          const [nx, ny] = this.nodeXY.get(nxt) ?? [r.x, r.y];
          r.x = nx;
          r.y = ny;
          for (const a of this.aisles.values()) {
            a.occupants = a.occupants.filter((w) => w !== r.worker_id);
          }
          const entered = this.aisles.get(nxt);
          if (entered) entered.occupants.push(r.worker_id);
        } else {
          const [x1, y1] = this.nodeXY.get(cur) ?? [r.x, r.y];
          const [x2, y2] = this.nodeXY.get(nxt) ?? [x1, y1];
          const f = Math.min(1, prog / edgeLen);
          r.x = x1 + (x2 - x1) * f;
          r.y = y1 + (y2 - y1) * f;
        }
        r.edge_progress = prog;
        this.resourceEdgeProgress.set(r.worker_id, prog);

        if (r.path.length <= 1) {
          if (r.phase === 'TRAVEL' && task) {
            r.phase = 'PICK';
            r.status = 'IN_PROGRESS';
            task.state = 'IN_PROGRESS';
            task.updated_sim = this.simTime;
            const ord = this.orders.find((o) => o.order_id === task.order_id);
            if (ord && ord.status === 'PLANNED') ord.status = 'PICKING';
          } else {
            r.phase = 'IDLE';
            r.status = 'AVAILABLE';
            r.target_node = null;
          }
        }
      } else if (r.phase === 'PICK' && task) {
        task.pick_s_left -= dt;
        if (task.pick_s_left <= 0 && this.ledgerAvailable) {
          task.state = 'COMPLETED';
          task.picked_qty = task.quantity;
          task.remaining_qty = 0;
          task.updated_sim = this.simTime;
          this.pushEvent('TASK_COMPLETED', `biohive/zones/${task.owner_zone}/tasks`, `zone-agent-${task.owner_zone}`, { task_id: task.task_id, worker_id: r.worker_id }, task.order_id);

          if (task.order_id) {
            const ordTasks = this.tasks.filter((t) => t.order_id === task.order_id);
            const ord = this.orders.find((o) => o.order_id === task.order_id);
            if (ord) {
              ord.completed_tasks = ordTasks.filter((t) => t.state === 'COMPLETED').length;
              if (ord.completed_tasks === ord.total_tasks) {
                ord.status = 'READY_FOR_DISPATCH';
                ord.ready_sim = this.simTime;
                this.pushEvent('FULFILMENT_COMPLETE', 'biohive/global/orders', 'core-services', { order_id: ord.order_id }, ord.order_id);
              }
            }
          }

          r.active_task_id = null;
          r.status = 'AVAILABLE';
          r.zone = r.home_zone;
          r.target_node = `${r.home_zone}-HUB`;
          r.path = this.shortestPath(r.node, r.target_node);
          r.next_node = r.path[1] ?? null;
          r.phase = r.path.length > 1 ? 'RETURN' : 'IDLE';
        }
      }
      r.load = r.active_task_id ? 0.55 : 0;
    }

    // Update aisle congestion metrics
    for (const a of this.aisles.values()) {
      a.occupancy = Math.max(a.forced_occupancy ?? 0, a.occupants.length / Math.max(1, a.capacity));
      a.congested = a.occupancy >= 0.75;
      a.safety_stopped = this.stops.some((s) => s.active && s.scope === 'AISLE' && s.target === a.aisle_id);
    }
  }

  private buildSnapshot(): SimulationSnapshot {
    const doneOrders = this.orders.filter((o) => o.ready_sim !== null);
    const meanTime = doneOrders.length > 0
      ? doneOrders.reduce((acc, o) => acc + ((o.ready_sim ?? 0) - o.arrival_sim), 0) / doneOrders.length
      : null;
    const completedTasks = this.tasks.filter((t) => t.state === 'COMPLETED').length;
    const horizon = Math.max(1, this.simTime);
    const utilMean = this.resources.reduce((acc, r) => acc + r.busy_s / horizon, 0) / this.resources.length;
    const pickedUnits = this.tasks.filter((t) => t.state === 'COMPLETED').reduce((a, t) => a + t.quantity, 0);
    const totalDist = this.resources.reduce((a, r) => a + r.dist_m, 0);

    const zones: ZoneSnapshot[] = (['A', 'B', 'C', 'D'] as ZoneId[]).map((zid) => {
      const pending = this.tasks.filter((t) => t.owner_zone === zid && t.state === 'AVAILABLE').length;
      const active = this.tasks.filter((t) => t.owner_zone === zid && ['ACCEPTED', 'IN_PROGRESS', 'ON_HOLD'].includes(t.state)).length;
      const idle = this.resources.filter((r) => r.zone === zid && !r.active_task_id).length;
      const sigs = Array.from(this.aisles.values())
        .filter((a) => a.zone === zid && a.congested)
        .map((a) => a.aisle_id);
      return {
        zone_id: zid,
        mode: this.disconnectedZones.has(zid) ? 'OFFLINE' : !this.coordinatorAlive ? 'AUTONOMOUS' : !this.ledgerAvailable ? 'DEGRADED' : 'NORMAL',
        alive: !this.disconnectedZones.has(zid),
        load_now: Number(Math.min(2, (pending + active) * 0.25).toFixed(3)),
        load_60: Number(Math.min(2, (pending + active) * 0.2).toFixed(3)),
        load_300: Number(Math.min(2, (pending + active) * 0.12).toFixed(3)),
        pending_tasks: pending,
        active_tasks: active,
        idle_workers: idle,
        active_signals: sigs,
        loans_out: 0,
        help_given: 0,
        custody_of: [],
      };
    });

    return {
      adapter: 'preview-fallback',
      sim_time: Number(this.simTime.toFixed(2)),
      running: this.running,
      speed: this.speed,
      seed: this.seed,
      controller: this.controller,
      layout: this.layoutMode,
      active_scenario: this.activeScenario,
      coordinator: {
        alive: this.coordinatorAlive,
        mode: this.coordinatorAlive ? 'NORMAL' : 'OFFLINE',
      },
      ledger_available: this.ledgerAvailable,
      bus: { down: this.busDown, loss: this.busLoss, delay_s: this.busDelay },
      kpis: {
        orders: this.orders.length,
        orders_ready: doneOrders.length,
        order_time_mean_s: meanTime !== null ? Number(meanTime.toFixed(2)) : null,
        order_time_p50_s: meanTime !== null ? Number(meanTime.toFixed(2)) : null,
        order_time_p95_s: meanTime !== null ? Number(meanTime.toFixed(2)) : null,
        on_time_rate: doneOrders.length > 0 ? 1.0 : null,
        allocation_latency_mean_s: completedTasks > 0 ? 1.0 : null,
        tasks_completed: completedTasks,
        messages_per_task: completedTasks > 0 ? Number((this.events.length / completedTasks).toFixed(2)) : null,
        autonomy_share: 1.0,
        eta_mae_s: null,
        utilization_mean: Number(utilMean.toFixed(4)),
        zone_load_cv: 0,
        advertisements: this.adCount,
        bids: this.bidCount,
        loans: this.loanCount,
        lease_expiries: 0,
        invariant_violations: 0,
        contract_errors: 0,
        travel_m_per_unit: pickedUnits > 0 ? Number((totalDist / pickedUnits).toFixed(2)) : null,
        batches: 0,
        preemptions: 0,
        help_given: this.loanCount,
        yields: this.resources.reduce((a, r) => a + r.yields, 0),
      },
      zones,
      resources: this.resources.map((r) => ({ ...r, path: [...r.path] })),
      aisles: Array.from(this.aisles.values()).map((a) => ({ ...a, occupants: [...a.occupants] })),
      orders: this.orders.map((o) => ({ ...o })),
      tasks: this.tasks.map((t) => ({ ...t })),
      inventory: this.inventory.map((i) => ({ ...i })),
      safety: {
        active_stops: this.stops.filter((s) => s.active),
        history: [...this.stops],
        incidents: this.incidents.slice(-30),
      },
      movement: {
        narrow_aisles: ['A-04', 'B-04', 'C-04', 'D-04'],
        slot_reservations: {},
        yielding_workers: this.resources.filter((r) => r.yielding).map((r) => r.worker_id),
        conflicts_detected: this.conflictsDetected,
        deadlocks_resolved: this.deadlocksResolved,
        recent_alerts: this.alerts.slice(0, 20),
      },
      events: [...this.events],
      recent_decisions: [],
    };
  }

  private emit(): SimulationSnapshot {
    const snap = this.buildSnapshot();
    this.onSnapshotCb?.(snap);
    return snap;
  }

  private restartLoop(): void {
    if (this.timer !== null) window.clearInterval(this.timer);
    const ms = Math.max(60, Math.round(500 / this.speed));
    this.timer = window.setInterval(() => {
      if (this.running) {
        this.tickOnce(1.0);
        this.emit();
      }
    }, ms);
  }

  async connect(
    onLayout: (l: WarehouseLayout) => void,
    onSnapshot: (s: SimulationSnapshot) => void,
    onStatus: (c: boolean, d?: string) => void
  ): Promise<void> {
    this.onLayoutCb = onLayout;
    this.onSnapshotCb = onSnapshot;
    onLayout(this.layoutData);
    onSnapshot(this.buildSnapshot());
    onStatus(false, 'Preview Adapter (Python API Offline)');
    this.restartLoop();
  }

  disconnect(): void {
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
  }

  async start(): Promise<SimulationSnapshot> {
    this.running = true;
    return this.emit();
  }

  async pause(): Promise<SimulationSnapshot> {
    this.running = false;
    return this.emit();
  }

  async resume(): Promise<SimulationSnapshot> {
    this.running = true;
    return this.emit();
  }

  async step(dt = 1.0): Promise<SimulationSnapshot> {
    this.tickOnce(dt);
    return this.emit();
  }

  async reset(opts: ResetInput): Promise<{ layout: WarehouseLayout; snapshot: SimulationSnapshot }> {
    this.initState(opts.seed ?? this.seed, opts.controller ?? this.controller, opts.layout ?? this.layoutMode);
    this.onLayoutCb?.(this.layoutData);
    return { layout: this.layoutData, snapshot: this.emit() };
  }

  async setSpeed(speed: number): Promise<SimulationSnapshot> {
    this.speed = Math.max(0.25, Math.min(16, speed));
    this.restartLoop();
    return this.emit();
  }

  async submitOrder(input: SubmitOrderInput): Promise<{ ok: boolean; reason: string; snapshot: SimulationSnapshot }> {
    const orderId = input.order_id || `ORD-${++this.orderSeq}`;
    const createdTasks: InternalTask[] = [];
    for (const line of input.lines) {
      const inv = this.inventory.find((i) => i.sku === line.sku && i.on_hand - i.reserved >= line.quantity);
      if (!inv) {
        this.orders.unshift({
          order_id: orderId,
          priority: input.priority,
          status: 'REJECTED',
          arrival_sim: this.simTime,
          due_sim: this.simTime + 300,
          ready_sim: null,
          reason: `INSUFFICIENT_STOCK: ${line.sku}`,
          total_tasks: 0,
          completed_tasks: 0,
        });
        this.pushEvent('ORDER_REJECTED', 'biohive/global/orders', 'core-services', { order_id: orderId, reason: `INSUFFICIENT_STOCK: ${line.sku}` }, orderId);
        return { ok: false, reason: `INSUFFICIENT_STOCK: ${line.sku}`, snapshot: this.emit() };
      }
      inv.reserved += line.quantity;
      const loc = this.layoutData.locations.find((l) => l.location_id === inv.location_id)!;
      const tid = `TASK-${++this.taskSeq}`;
      createdTasks.push({
        task_id: tid,
        order_id: orderId,
        task_type: 'PICKING',
        state: 'AVAILABLE',
        priority: input.priority,
        owner_zone: loc.zone_id,
        location_id: loc.location_id,
        graph_node: loc.graph_node,
        sku: line.sku,
        quantity: line.quantity,
        remaining_qty: line.quantity,
        picked_qty: 0,
        assigned_worker: null,
        batch_id: null,
        queued_after: null,
        updated_sim: this.simTime,
        pick_s_left: 6,
      });
    }
    this.tasks.unshift(...createdTasks);
    this.orders.unshift({
      order_id: orderId,
      priority: input.priority,
      status: 'PLANNED',
      arrival_sim: this.simTime,
      due_sim: this.simTime + (input.due_in_s ?? 300),
      ready_sim: null,
      reason: null,
      total_tasks: createdTasks.length,
      completed_tasks: 0,
    });
    this.pushEvent('ORDER_ACCEPTED', 'biohive/global/orders', 'core-services', { order_id: orderId, lines: input.lines.length }, orderId);
    return { ok: true, reason: 'RESERVED', snapshot: this.emit() };
  }

  async submitRandomOrder(): Promise<{ ok: boolean; reason: string; snapshot: SimulationSnapshot }> {
    const sku = PRODUCTS[Math.floor(Math.random() * PRODUCTS.length)].sku;
    return this.submitOrder({ lines: [{ sku, quantity: 1 + (this.orderSeq % 2) }], priority: 'NORMAL' });
  }

  async cancelOrder(orderId: string): Promise<SimulationSnapshot> {
    const ord = this.orders.find((o) => o.order_id === orderId);
    if (ord) {
      ord.status = 'CANCELLED';
      for (const t of this.tasks) {
        if (t.order_id === orderId && t.state !== 'COMPLETED') t.state = 'CANCELLED';
      }
      this.pushEvent('ORDER_CANCELLED', 'biohive/global/orders', 'core-services', { order_id: orderId }, orderId);
    }
    return this.emit();
  }

  async launchScenario(
    scenario: string,
    opts?: { seed?: number; controller?: ControllerMode }
  ): Promise<{ layout: WarehouseLayout; snapshot: SimulationSnapshot }> {
    const layoutMode: LayoutMode = scenario === 'congestion-loops' ? 'loops' : this.layoutMode;
    this.initState(opts?.seed ?? this.seed, opts?.controller ?? this.controller, layoutMode);
    this.activeScenario = scenario;

    if (scenario === 'happy' || scenario === 'worker-failure' || scenario === 'database-down' || scenario === 'cancellation' || scenario === 'short-pick') {
      await this.submitOrder({ order_id: 'ORD-1024', lines: [{ sku: 'SKU-101', quantity: 2 }, { sku: 'SKU-205', quantity: 1 }, { sku: 'SKU-310', quantity: 3 }], priority: 'HIGH' });
    } else if (scenario === 'workload-spike') {
      for (let i = 0; i < 6; i++) {
        await this.submitOrder({ order_id: `ORD-${3000 + i}`, lines: [{ sku: ['SKU-205', 'SKU-310', 'SKU-340', 'SKU-230'][i % 4], quantity: 1 }], priority: 'NORMAL' });
      }
    } else if (scenario === 'congestion' || scenario === 'congestion-loops') {
      const targetAisle = scenario === 'congestion-loops' ? 'C-02' : 'C-04';
      const a = this.aisles.get(targetAisle);
      if (a) a.forced_occupancy = 0.95;
      await this.submitOrder({ order_id: 'ORD-3100', lines: [{ sku: 'SKU-340', quantity: 2 }], priority: 'NORMAL' });
    } else {
      await this.submitOrder({ order_id: 'ORD-2001', lines: [{ sku: 'SKU-101', quantity: 2 }, { sku: 'SKU-340', quantity: 1 }], priority: 'HIGH' });
    }
    this.running = true;
    this.onLayoutCb?.(this.layoutData);
    return { layout: this.layoutData, snapshot: this.emit() };
  }

  async command(command: string, params: Record<string, unknown> = {}): Promise<SimulationSnapshot> {
    if (command === 'BLOCK_AISLE') {
      const a = this.aisles.get(String(params.aisle));
      if (a) a.blocked = true;
    } else if (command === 'UNBLOCK_AISLE') {
      const a = this.aisles.get(String(params.aisle));
      if (a) a.blocked = false;
    } else if (command === 'FORCE_CONGESTION') {
      const a = this.aisles.get(String(params.aisle));
      if (a) a.forced_occupancy = Number(params.occupancy ?? 0.95);
    } else if (command === 'CLEAR_CONGESTION') {
      const a = this.aisles.get(String(params.aisle));
      if (a) a.forced_occupancy = null;
    } else if (command === 'MAKE_UNAVAILABLE') {
      const r = this.resources.find((x) => x.worker_id === String(params.worker_id));
      if (r) {
        r.alive = false;
        r.status = 'UNAVAILABLE';
      }
    } else if (command === 'RESTORE') {
      const r = this.resources.find((x) => x.worker_id === String(params.worker_id));
      if (r) {
        r.alive = true;
        r.status = 'AVAILABLE';
      }
    } else if (command === 'DISCONNECT_COORDINATOR') {
      this.coordinatorAlive = false;
    } else if (command === 'DISCONNECT_ZONE') {
      this.disconnectedZones.add(String(params.zone) as ZoneId);
    } else if (command === 'RECONNECT') {
      if (params.zone) this.disconnectedZones.delete(String(params.zone) as ZoneId);
      else this.coordinatorAlive = true;
    } else if (command === 'DATABASE_DOWN') {
      this.ledgerAvailable = false;
    } else if (command === 'DATABASE_UP') {
      this.ledgerAvailable = true;
    }
    this.pushEvent('SIM_COMMAND', 'biohive/sim', 'dashboard', { command, params });
    return this.emit();
  }

  async safetyStop(scope: SafetyScope, target: string | null, reason: string): Promise<SimulationSnapshot> {
    const stopId = `STOP-${String(++this.stopSeq).padStart(4, '0')}`;
    const frozen: string[] = [];
    const held: string[] = [];
    if (scope === 'AISLE' && target) {
      const a = this.aisles.get(target);
      if (a) a.blocked = true;
    }
    for (const r of this.resources) {
      const match =
        scope === 'ALL' ||
        (scope === 'ZONE' && r.zone === target) ||
        (scope === 'RESOURCE' && r.worker_id === target) ||
        (scope === 'AISLE' && (r.node === target || r.next_node === target));
      if (match) {
        frozen.push(r.worker_id);
        r.safety_stopped = true;
        if (r.active_task_id) {
          const t = this.tasks.find((x) => x.task_id === r.active_task_id);
          if (t && (t.state === 'ACCEPTED' || t.state === 'IN_PROGRESS')) {
            t.hold_return_state = t.state;
            t.state = 'ON_HOLD';
            held.push(t.task_id);
          }
        }
      }
    }
    this.stops.push({
      stop_id: stopId,
      scope,
      target,
      reason,
      sim_time: this.simTime,
      held_tasks: held,
      frozen_workers: frozen,
      active: true,
      cleared_sim: null,
    });
    this.incidents.push({ kind: 'SAFETY_STOP', stop_id: stopId, scope, target, reason, held_tasks: held, frozen_workers: frozen, sim_time: this.simTime });
    this.pushEvent('SAFETY_STOP', 'biohive/safety', 'safety-layer', { scope, target, reason });
    return this.emit();
  }

  async safetyClear(stopId?: string): Promise<SimulationSnapshot> {
    for (const s of this.stops) {
      if (!s.active) continue;
      if (stopId && s.stop_id !== stopId) continue;
      s.active = false;
      s.cleared_sim = this.simTime;
      if (s.scope === 'AISLE' && s.target) {
        const a = this.aisles.get(s.target);
        if (a) a.blocked = false;
      }
      for (const tid of s.held_tasks) {
        const t = this.tasks.find((x) => x.task_id === tid);
        if (t && t.state === 'ON_HOLD') t.state = t.hold_return_state || 'IN_PROGRESS';
      }
      this.incidents.push({ kind: 'SAFETY_CLEAR', stop_id: s.stop_id, scope: s.scope, target: s.target, reason: 'HAZARD_CLEARED', sim_time: this.simTime });
      this.pushEvent('SAFETY_CLEAR', 'biohive/safety', 'safety-layer', { scope: s.scope, target: s.target, reason: 'HAZARD_CLEARED' });
    }
    for (const r of this.resources) r.safety_stopped = this.isWorkerFrozen(r.worker_id);
    return this.emit();
  }
}
