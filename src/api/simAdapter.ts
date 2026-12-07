import type {
  ControllerMode,
  LayoutMode,
  PriorityLevel,
  SafetyScope,
  SimulationSnapshot,
  WarehouseLayout,
} from '../types/biohive';

export interface SubmitOrderInput {
  order_id?: string;
  lines: Array<{ sku: string; quantity: number }>;
  priority: PriorityLevel;
  prefer_zones?: string[];
  due_in_s?: number;
}

export interface ResetInput {
  seed?: number;
  controller?: ControllerMode;
  layout?: LayoutMode;
}

export interface SimAdapter {
  readonly mode: 'python-live' | 'preview-fallback';
  connect(
    onLayout: (layout: WarehouseLayout) => void,
    onSnapshot: (snap: SimulationSnapshot) => void,
    onStatus: (connected: boolean, detail?: string) => void
  ): Promise<void>;
  disconnect(): void;
  start(): Promise<SimulationSnapshot>;
  pause(): Promise<SimulationSnapshot>;
  resume(): Promise<SimulationSnapshot>;
  step(dt?: number): Promise<SimulationSnapshot>;
  reset(opts: ResetInput): Promise<{ layout: WarehouseLayout; snapshot: SimulationSnapshot }>;
  setSpeed(speed: number): Promise<SimulationSnapshot>;
  submitOrder(input: SubmitOrderInput): Promise<{ ok: boolean; reason: string; snapshot: SimulationSnapshot }>;
  submitRandomOrder(): Promise<{ ok: boolean; reason: string; snapshot: SimulationSnapshot }>;
  cancelOrder(orderId: string): Promise<SimulationSnapshot>;
  launchScenario(
    scenario: string,
    opts?: { seed?: number; controller?: ControllerMode }
  ): Promise<{ layout: WarehouseLayout; snapshot: SimulationSnapshot }>;
  command(command: string, params?: Record<string, unknown>): Promise<SimulationSnapshot>;
  safetyStop(scope: SafetyScope, target: string | null, reason: string): Promise<SimulationSnapshot>;
  safetyClear(stopId?: string): Promise<SimulationSnapshot>;
}
