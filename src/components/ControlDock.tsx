import React, { useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  FastForward,
  PackagePlus,
  Pause,
  Play,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Shuffle,
  StepForward,
  Zap,
} from 'lucide-react';
import type {
  ControllerMode,
  LayoutMode,
  PriorityLevel,
  SafetyScope,
  SimulationSnapshot,
  WarehouseLayout,
} from '../types/biohive';
import type { ResetInput, SubmitOrderInput } from '../api/simAdapter';

interface ControlDockProps {
  layout: WarehouseLayout | null;
  snapshot: SimulationSnapshot | null;
  onToggleRun: () => void;
  onStep: () => void;
  onReset: (opts: ResetInput) => void;
  onSetSpeed: (speed: number) => void;
  onSubmitOrder: (input: SubmitOrderInput) => void;
  onSubmitRandomOrder: () => void;
  onLaunchScenario: (scenario: string, opts?: { controller?: ControllerMode }) => void;
  onCommand: (command: string, params?: Record<string, unknown>) => void;
  onSafetyStop: (scope: SafetyScope, target: string | null, reason: string) => void;
  onSafetyClear: () => void;
}

type DrawerMode = 'none' | 'orders' | 'scenarios' | 'faults';

const SPEEDS = [0.5, 1, 2, 4, 8];

export const ControlDock: React.FC<ControlDockProps> = ({
  layout,
  snapshot,
  onToggleRun,
  onStep,
  onReset,
  onSetSpeed,
  onSubmitOrder,
  onSubmitRandomOrder,
  onLaunchScenario,
  onCommand,
  onSafetyStop,
  onSafetyClear,
}) => {
  const [drawer, setDrawer] = useState<DrawerMode>('none');
  const [sku, setSku] = useState('SKU-101');
  const [qty, setQty] = useState(2);
  const [priority, setPriority] = useState<PriorityLevel>('HIGH');
  const [selectedScenario, setSelectedScenario] = useState('happy');
  const [selectedController, setSelectedController] = useState<ControllerMode>('BIOHIVE');
  const [selectedLayout, setSelectedLayout] = useState<LayoutMode>('star');
  const [faultAisle, setFaultAisle] = useState('C-04');
  const [faultZone, setFaultZone] = useState('B');
  const [safetyScope, setSafetyScope] = useState<SafetyScope>('ALL');
  const [safetyTarget, setSafetyTarget] = useState('A');

  const running = Boolean(snapshot?.running);
  const speed = snapshot?.speed ?? 1;
  const products = layout?.products ?? [];
  const scenarios = layout?.scenarios ?? ['happy', 'congestion', 'worker-failure', 'database-down'];
  const aisles = snapshot?.aisles ?? [];
  const activeStops = snapshot?.safety.active_stops.length ?? 0;

  const toggleDrawer = (next: DrawerMode) => {
    setDrawer((cur) => (cur === next ? 'none' : next));
  };

  return (
    <div className="shrink-0 bg-[#111923] border-t border-slate-400/15">
      {/* Expandable Drawer */}
      {drawer !== 'none' && (
        <div className="border-b border-slate-400/15 bg-[#0B1117] px-4 py-3">
          {drawer === 'orders' && (
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Product SKU
                </label>
                <select
                  value={sku}
                  onChange={(e) => setSku(e.target.value)}
                  className="bg-[#172230] border border-slate-400/20 rounded px-2.5 py-1.5 text-xs text-white"
                >
                  {products.map((p) => (
                    <option key={p.sku} value={p.sku}>
                      {p.sku} · {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Qty
                </label>
                <input
                  type="number"
                  min={1}
                  max={25}
                  value={qty}
                  onChange={(e) => setQty(Math.max(1, Number(e.target.value) || 1))}
                  className="w-16 bg-[#172230] border border-slate-400/20 rounded px-2 py-1.5 text-xs font-mono-tabular text-white"
                />
              </div>
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Priority
                </label>
                <select
                  value={priority}
                  onChange={(e) => setPriority(e.target.value as PriorityLevel)}
                  className="bg-[#172230] border border-slate-400/20 rounded px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="LOW">LOW</option>
                  <option value="NORMAL">NORMAL</option>
                  <option value="HIGH">HIGH</option>
                  <option value="URGENT">URGENT</option>
                </select>
              </div>
              <button
                type="button"
                onClick={() =>
                  onSubmitOrder({
                    lines: [{ sku, quantity: qty }],
                    priority,
                  })
                }
                className="px-3 py-1.5 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-xs whitespace-nowrap shrink-0"
              >
                Submit Order
              </button>
              <button
                type="button"
                onClick={() =>
                  onSubmitOrder({
                    lines: [
                      { sku: 'SKU-101', quantity: 2 },
                      { sku: 'SKU-205', quantity: 1 },
                      { sku: 'SKU-310', quantity: 3 },
                    ],
                    priority: 'HIGH',
                  })
                }
                className="px-3 py-1.5 rounded bg-[#172230] border border-slate-400/20 hover:bg-slate-800 text-slate-200 text-xs whitespace-nowrap shrink-0"
              >
                Multi-Zone Demo Wave (3 SKUs)
              </button>
              <button
                type="button"
                onClick={onSubmitRandomOrder}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-[#172230] border border-slate-400/20 hover:bg-slate-800 text-slate-200 text-xs whitespace-nowrap shrink-0"
              >
                <Shuffle className="w-3.5 h-3.5" /> Random Order
              </button>
            </div>
          )}

          {drawer === 'scenarios' && (
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Scenario Runner
                </label>
                <select
                  value={selectedScenario}
                  onChange={(e) => setSelectedScenario(e.target.value)}
                  className="bg-[#172230] border border-slate-400/20 rounded px-2.5 py-1.5 text-xs text-white"
                >
                  {scenarios.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Controller
                </label>
                <select
                  value={selectedController}
                  onChange={(e) => setSelectedController(e.target.value as ControllerMode)}
                  className="bg-[#172230] border border-slate-400/20 rounded px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="BIOHIVE">BIOHIVE (Coop)</option>
                  <option value="B1_GREEDY">B1_GREEDY</option>
                  <option value="B2_OPTIMIZER">B2_OPTIMIZER</option>
                  <option value="B3_NO_COOP">B3_NO_COOP</option>
                </select>
              </div>
              <div>
                <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                  Topology
                </label>
                <select
                  value={selectedLayout}
                  onChange={(e) => setSelectedLayout(e.target.value as LayoutMode)}
                  className="bg-[#172230] border border-slate-400/20 rounded px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="star">star</option>
                  <option value="loops">loops</option>
                </select>
              </div>
              <button
                type="button"
                onClick={() => onLaunchScenario(selectedScenario, { controller: selectedController })}
                className="px-3 py-1.5 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-xs whitespace-nowrap shrink-0"
              >
                Launch Scenario
              </button>
              <button
                type="button"
                onClick={() => onReset({ controller: selectedController, layout: selectedLayout })}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-[#172230] border border-slate-400/20 hover:bg-slate-800 text-slate-200 text-xs whitespace-nowrap shrink-0"
              >
                <RotateCcw className="w-3.5 h-3.5" /> Apply Topology & Reset
              </button>
            </div>
          )}

          {drawer === 'faults' && (
            <div className="flex flex-wrap items-end gap-4">
              {/* Aisle Blocking / Congestion */}
              <div className="flex items-end gap-1.5">
                <div>
                  <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                    Aisle Fault
                  </label>
                  <select
                    value={faultAisle}
                    onChange={(e) => setFaultAisle(e.target.value)}
                    className="bg-[#172230] border border-slate-400/20 rounded px-2 py-1.5 text-xs font-mono-tabular text-white"
                  >
                    {aisles.map((a) => (
                      <option key={a.aisle_id} value={a.aisle_id}>
                        {a.aisle_id} {a.narrow ? '(Narrow)' : ''}
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  type="button"
                  onClick={() => onCommand('BLOCK_AISLE', { aisle: faultAisle })}
                  className="px-2.5 py-1.5 rounded bg-red-600/20 border border-red-500/40 text-red-300 hover:bg-red-600/30 text-xs whitespace-nowrap"
                >
                  Block
                </button>
                <button
                  type="button"
                  onClick={() => onCommand('UNBLOCK_AISLE', { aisle: faultAisle })}
                  className="px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 text-slate-200 hover:bg-slate-800 text-xs whitespace-nowrap"
                >
                  Unblock
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onCommand('FORCE_CONGESTION', { aisle: faultAisle, occupancy: 0.95 })
                  }
                  className="px-2.5 py-1.5 rounded bg-amber-600/20 border border-amber-500/40 text-amber-300 hover:bg-amber-600/30 text-xs whitespace-nowrap"
                >
                  Congest
                </button>
                <button
                  type="button"
                  onClick={() => onCommand('CLEAR_CONGESTION', { aisle: faultAisle })}
                  className="px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 text-slate-200 hover:bg-slate-800 text-xs whitespace-nowrap"
                >
                  Clear
                </button>
              </div>

              {/* Coordinator, Zone & DB Faults */}
              <div className="flex items-end gap-1.5">
                <div>
                  <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                    Zone / Infra
                  </label>
                  <select
                    value={faultZone}
                    onChange={(e) => setFaultZone(e.target.value)}
                    className="bg-[#172230] border border-slate-400/20 rounded px-2 py-1.5 text-xs font-mono-tabular text-white"
                  >
                    <option value="A">Zone A</option>
                    <option value="B">Zone B</option>
                    <option value="C">Zone C</option>
                    <option value="D">Zone D</option>
                  </select>
                </div>
                <button
                  type="button"
                  onClick={() => onCommand('DISCONNECT_ZONE', { zone: faultZone })}
                  className="px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 text-slate-200 hover:bg-slate-800 text-xs whitespace-nowrap"
                >
                  Drop Zone
                </button>
                <button
                  type="button"
                  onClick={() => onCommand('RECONNECT', { zone: faultZone })}
                  className="px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 text-emerald-300 hover:bg-slate-800 text-xs whitespace-nowrap"
                >
                  Restore Zone
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onCommand(
                      snapshot?.coordinator.alive ? 'DISCONNECT_COORDINATOR' : 'RECONNECT',
                      {}
                    )
                  }
                  className="px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 text-amber-300 hover:bg-slate-800 text-xs whitespace-nowrap"
                >
                  {snapshot?.coordinator.alive ? 'Drop Coord' : 'Restore Coord'}
                </button>
                <button
                  type="button"
                  onClick={() =>
                    onCommand(snapshot?.ledger_available ? 'DATABASE_DOWN' : 'DATABASE_UP', {})
                  }
                  className="px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 text-sky-300 hover:bg-slate-800 text-xs whitespace-nowrap"
                >
                  {snapshot?.ledger_available ? 'Drop Ledger' : 'Restore Ledger'}
                </button>
              </div>

              {/* Independent Safety Stop Controls */}
              <div className="flex items-end gap-1.5">
                <div>
                  <label className="block text-[10px] uppercase tracking-wider text-slate-400 mb-1">
                    Safety Scope
                  </label>
                  <select
                    value={safetyScope}
                    onChange={(e) => setSafetyScope(e.target.value as SafetyScope)}
                    className="bg-[#172230] border border-slate-400/20 rounded px-2 py-1.5 text-xs text-white"
                  >
                    <option value="ALL">ALL</option>
                    <option value="ZONE">ZONE</option>
                    <option value="AISLE">AISLE</option>
                  </select>
                </div>
                {safetyScope !== 'ALL' && (
                  <input
                    type="text"
                    value={safetyTarget}
                    onChange={(e) => setSafetyTarget(e.target.value)}
                    placeholder={safetyScope === 'ZONE' ? 'A' : 'C-04'}
                    className="w-16 bg-[#172230] border border-slate-400/20 rounded px-2 py-1.5 text-xs font-mono-tabular text-white"
                  />
                )}
                <button
                  type="button"
                  onClick={() =>
                    onSafetyStop(
                      safetyScope,
                      safetyScope === 'ALL' ? null : safetyTarget,
                      'OPERATOR_SAFETY_OVERRIDE'
                    )
                  }
                  className="flex items-center gap-1 px-2.5 py-1.5 rounded bg-red-600 text-white hover:bg-red-500 font-semibold text-xs whitespace-nowrap"
                >
                  <ShieldAlert className="w-3.5 h-3.5" /> Emergency Stop
                </button>
                {activeStops > 0 && (
                  <button
                    type="button"
                    onClick={onSafetyClear}
                    className="flex items-center gap-1 px-2.5 py-1.5 rounded bg-emerald-600 text-white hover:bg-emerald-500 font-semibold text-xs whitespace-nowrap"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" /> Clear Stops
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Primary Transport & Action Strip */}
      <div className="px-4 py-2 flex flex-wrap items-center justify-between gap-3">
        {/* Left: Playback & Speed */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onToggleRun}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-[#172230] border border-slate-400/25 hover:bg-slate-800 text-white text-xs font-medium whitespace-nowrap shrink-0"
          >
            {running ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            {running ? 'Pause' : 'Play'}
          </button>

          <button
            type="button"
            onClick={onStep}
            disabled={running}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 hover:bg-slate-800 disabled:opacity-40 text-slate-200 text-xs whitespace-nowrap shrink-0"
          >
            <StepForward className="w-3.5 h-3.5" /> +1s
          </button>

          <button
            type="button"
            onClick={() => onReset({})}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 hover:bg-slate-800 text-slate-200 text-xs whitespace-nowrap shrink-0"
          >
            <RotateCcw className="w-3.5 h-3.5" /> Reset
          </button>

          <div className="flex items-center gap-1 bg-[#0B1117] border border-slate-400/15 rounded px-1.5 py-0.5">
            <FastForward className="w-3 h-3 text-slate-400 mr-0.5 shrink-0" />
            {SPEEDS.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => onSetSpeed(s)}
                className={`px-1.5 py-0.5 text-[11px] font-mono-tabular rounded whitespace-nowrap shrink-0 ${
                  Math.abs(speed - s) < 0.05
                    ? 'bg-amber-500 text-slate-950 font-semibold'
                    : 'text-slate-400 hover:text-white'
                }`}
              >
                {s}x
              </button>
            ))}
          </div>
        </div>

        {/* Right: Quick Triggers & Expandable Drawers */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onSubmitRandomOrder}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded bg-[#172230] border border-slate-400/20 hover:bg-slate-800 text-amber-300 text-xs font-medium whitespace-nowrap shrink-0"
          >
            <PackagePlus className="w-3.5 h-3.5" /> Quick Order
          </button>

          <button
            type="button"
            onClick={() => toggleDrawer('orders')}
            className={`flex items-center gap-1 px-2.5 py-1.5 rounded border text-xs whitespace-nowrap shrink-0 ${
              drawer === 'orders'
                ? 'bg-amber-500/20 border-amber-500/50 text-amber-200'
                : 'bg-[#172230] border-slate-400/20 text-slate-200 hover:bg-slate-800'
            }`}
          >
            Order Builder
            {drawer === 'orders' ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronUp className="w-3.5 h-3.5" />
            )}
          </button>

          <button
            type="button"
            onClick={() => toggleDrawer('scenarios')}
            className={`flex items-center gap-1 px-2.5 py-1.5 rounded border text-xs whitespace-nowrap shrink-0 ${
              drawer === 'scenarios'
                ? 'bg-amber-500/20 border-amber-500/50 text-amber-200'
                : 'bg-[#172230] border-slate-400/20 text-slate-200 hover:bg-slate-800'
            }`}
          >
            Scenarios
            {drawer === 'scenarios' ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronUp className="w-3.5 h-3.5" />
            )}
          </button>

          <button
            type="button"
            onClick={() => toggleDrawer('faults')}
            className={`flex items-center gap-1 px-2.5 py-1.5 rounded border text-xs whitespace-nowrap shrink-0 ${
              drawer === 'faults'
                ? 'bg-red-500/20 border-red-500/50 text-red-200'
                : 'bg-[#172230] border-slate-400/20 text-slate-200 hover:bg-slate-800'
            }`}
          >
            <Zap className="w-3.5 h-3.5" /> Faults & Safety
            {drawer === 'faults' ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronUp className="w-3.5 h-3.5" />
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
