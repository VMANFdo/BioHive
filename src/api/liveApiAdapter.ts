import type {
  ControllerMode,
  SafetyScope,
  SimulationSnapshot,
  WarehouseLayout,
} from '../types/biohive';
import type { ResetInput, SimAdapter, SubmitOrderInput } from './simAdapter';

async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore parse failure
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export class LiveApiAdapter implements SimAdapter {
  readonly mode = 'python-live' as const;
  private ws: WebSocket | null = null;
  private reconnectTimer: number | null = null;
  private disposed = false;
  private onLayoutCb?: (layout: WarehouseLayout) => void;
  private onSnapshotCb?: (snap: SimulationSnapshot) => void;
  private onStatusCb?: (connected: boolean, detail?: string) => void;

  async probe(): Promise<boolean> {
    try {
      const controller = new AbortController();
      const t = window.setTimeout(() => controller.abort(), 1400);
      const res = await fetch('/api/health', { signal: controller.signal });
      window.clearTimeout(t);
      if (!res.ok) return false;
      const data = await res.json();
      return Boolean(data?.ok);
    } catch {
      return false;
    }
  }

  async connect(
    onLayout: (layout: WarehouseLayout) => void,
    onSnapshot: (snap: SimulationSnapshot) => void,
    onStatus: (connected: boolean, detail?: string) => void
  ): Promise<void> {
    this.disposed = false;
    this.onLayoutCb = onLayout;
    this.onSnapshotCb = onSnapshot;
    this.onStatusCb = onStatus;

    const [layout, snapshot] = await Promise.all([
      apiJson<WarehouseLayout>('/api/layout'),
      apiJson<SimulationSnapshot>('/api/snapshot'),
    ]);
    onLayout(layout);
    onSnapshot(snapshot);
    onStatus(true, 'Live Python Simulation');
    this.openSocket();
  }

  private openSocket(): void {
    if (this.disposed) return;
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${proto}//${window.location.host}/ws/sim`;
    const ws = new WebSocket(wsUrl);
    this.ws = ws;

    ws.onopen = () => {
      this.onStatusCb?.(true, 'Live Python WebSocket');
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg?.type === 'layout' && msg.data) {
          this.onLayoutCb?.(msg.data as WarehouseLayout);
        } else if (msg?.type === 'snapshot' && msg.data) {
          this.onSnapshotCb?.(msg.data as SimulationSnapshot);
        }
      } catch {
        // ignore malformed frames
      }
    };

    ws.onclose = () => {
      if (this.disposed) return;
      this.onStatusCb?.(false, 'Reconnecting WebSocket');
      if (this.reconnectTimer !== null) window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = window.setTimeout(() => {
        if (!this.disposed) this.openSocket();
      }, 1500);
    };
  }

  disconnect(): void {
    this.disposed = true;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }

  start(): Promise<SimulationSnapshot> {
    return apiJson<SimulationSnapshot>('/api/sim/start', { method: 'POST' });
  }

  pause(): Promise<SimulationSnapshot> {
    return apiJson<SimulationSnapshot>('/api/sim/pause', { method: 'POST' });
  }

  resume(): Promise<SimulationSnapshot> {
    return apiJson<SimulationSnapshot>('/api/sim/resume', { method: 'POST' });
  }

  step(dt = 1.0): Promise<SimulationSnapshot> {
    return apiJson<SimulationSnapshot>('/api/sim/step', {
      method: 'POST',
      body: JSON.stringify({ dt }),
    });
  }

  async reset(opts: ResetInput): Promise<{ layout: WarehouseLayout; snapshot: SimulationSnapshot }> {
    const snapshot = await apiJson<SimulationSnapshot>('/api/sim/reset', {
      method: 'POST',
      body: JSON.stringify(opts),
    });
    const layout = await apiJson<WarehouseLayout>('/api/layout');
    return { layout, snapshot };
  }

  setSpeed(speed: number): Promise<SimulationSnapshot> {
    return apiJson<SimulationSnapshot>('/api/sim/speed', {
      method: 'POST',
      body: JSON.stringify({ speed }),
    });
  }

  submitOrder(input: SubmitOrderInput): Promise<{ ok: boolean; reason: string; snapshot: SimulationSnapshot }> {
    return apiJson('/api/sim/orders', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  }

  submitRandomOrder(): Promise<{ ok: boolean; reason: string; snapshot: SimulationSnapshot }> {
    return apiJson('/api/sim/orders/random', { method: 'POST' });
  }

  async cancelOrder(orderId: string): Promise<SimulationSnapshot> {
    const res = await apiJson<{ snapshot: SimulationSnapshot }>(`/api/sim/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: 'POST',
    });
    return res.snapshot;
  }

  async launchScenario(
    scenario: string,
    opts?: { seed?: number; controller?: ControllerMode }
  ): Promise<{ layout: WarehouseLayout; snapshot: SimulationSnapshot }> {
    const snapshot = await apiJson<SimulationSnapshot>('/api/sim/scenario', {
      method: 'POST',
      body: JSON.stringify({ scenario, seed: opts?.seed, controller: opts?.controller, auto_start: true }),
    });
    const layout = await apiJson<WarehouseLayout>('/api/layout');
    return { layout, snapshot };
  }

  async command(command: string, params: Record<string, unknown> = {}): Promise<SimulationSnapshot> {
    const res = await apiJson<{ snapshot: SimulationSnapshot }>('/api/sim/command', {
      method: 'POST',
      body: JSON.stringify({ command, params }),
    });
    return res.snapshot;
  }

  async safetyStop(scope: SafetyScope, target: string | null, reason: string): Promise<SimulationSnapshot> {
    const res = await apiJson<{ snapshot: SimulationSnapshot }>('/api/sim/safety-stop', {
      method: 'POST',
      body: JSON.stringify({ scope, target, reason }),
    });
    return res.snapshot;
  }

  async safetyClear(stopId?: string): Promise<SimulationSnapshot> {
    const res = await apiJson<{ snapshot: SimulationSnapshot }>('/api/sim/safety-clear', {
      method: 'POST',
      body: JSON.stringify({ stop_id: stopId }),
    });
    return res.snapshot;
  }
}
