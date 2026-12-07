import React, { useState } from 'react';
import {
  AlertOctagon,
  Bot,
  Layers,
  ShieldCheck,
  User,
  XCircle,
} from 'lucide-react';
import type { PickResult } from '../scene/WarehouseScene';
import type { ResourceSnapshot, SimulationSnapshot } from '../types/biohive';

type RailTab = 'kpis' | 'zones' | 'resources' | 'orders' | 'safety';

interface TelemetryRailProps {
  snapshot: SimulationSnapshot | null;
  selectedPick: PickResult | null;
  onSelectResource: (workerId: string) => void;
  onCancelOrder: (orderId: string) => void;
  onToggleWorkerAvailability: (worker: ResourceSnapshot) => void;
  onSafetyStopResource: (workerId: string) => void;
  onSafetyClear: (stopId?: string) => void;
}

function fmtNum(val: number | null | undefined, suffix = '', decimals = 1): string {
  if (val === null || val === undefined || Number.isNaN(val)) return 'N/A';
  return `${val.toFixed(decimals)}${suffix}`;
}

function fmtPct(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return 'N/A';
  return `${(val * 100).toFixed(0)}%`;
}

const RAIL_TABS: Array<{ id: RailTab; label: string }> = [
  { id: 'kpis', label: 'KPIs' },
  { id: 'zones', label: 'Zones' },
  { id: 'resources', label: 'Fleet' },
  { id: 'orders', label: 'Orders' },
  { id: 'safety', label: 'Safety' },
];

export const TelemetryRail: React.FC<TelemetryRailProps> = ({
  snapshot,
  selectedPick,
  onSelectResource,
  onCancelOrder,
  onToggleWorkerAvailability,
  onSafetyStopResource,
  onSafetyClear,
}) => {
  const [tab, setTab] = useState<RailTab>('kpis');

  const kpis = snapshot?.kpis;
  const selectedWorkerId = selectedPick?.pickType === 'resource' ? selectedPick.id : null;

  return (
    <aside className="w-full lg:w-[360px] shrink-0 bg-[#111923] border-t lg:border-t-0 lg:border-l border-slate-400/15 flex flex-col min-h-0">
      {/* Rail Tabs */}
      <div className="flex items-center border-b border-slate-400/15 px-2 pt-2 gap-1 shrink-0 overflow-x-auto">
        {RAIL_TABS.map((t) => {
          const active = tab === t.id;
          const stopCount = t.id === 'safety' ? snapshot?.safety.active_stops.length ?? 0 : 0;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`px-2.5 py-2 text-xs font-medium whitespace-nowrap shrink-0 border-b-2 transition-colors ${
                active
                  ? 'border-amber-500 text-white'
                  : 'border-transparent text-slate-400 hover:text-slate-200'
              }`}
            >
              {t.label}
              {stopCount > 0 && (
                <span className="ml-1.5 text-[10px] font-mono-tabular text-red-400">
                  ({stopCount})
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Rail Body */}
      <div className="flex-1 overflow-y-auto p-3 space-y-3 min-h-0">
        {!snapshot ? (
          <div className="text-xs text-slate-400 py-8 text-center">
            Connecting to simulation telemetry...
          </div>
        ) : (
          <>
            {tab === 'kpis' && kpis && (
              <div className="space-y-3">
                {/* System Integrity Bar */}
                <div className="bg-[#0B1117] border border-slate-400/15 rounded-md p-2.5 grid grid-cols-3 gap-2 text-xs">
                  <div>
                    <div className="text-[10px] text-slate-400 uppercase tracking-wider">Coord</div>
                    <div
                      className={`font-mono-tabular font-medium ${
                        snapshot.coordinator.alive ? 'text-emerald-400' : 'text-amber-400'
                      }`}
                    >
                      {snapshot.coordinator.alive ? 'ONLINE' : 'OFFLINE'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-400 uppercase tracking-wider">Ledger</div>
                    <div
                      className={`font-mono-tabular font-medium ${
                        snapshot.ledger_available ? 'text-emerald-400' : 'text-red-400'
                      }`}
                    >
                      {snapshot.ledger_available ? 'ONLINE' : 'DOWN'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-400 uppercase tracking-wider">Bus</div>
                    <div
                      className={`font-mono-tabular font-medium ${
                        snapshot.bus.down ? 'text-red-400' : 'text-emerald-400'
                      }`}
                    >
                      {snapshot.bus.down ? 'DOWN' : `${Math.round(snapshot.bus.loss * 100)}% loss`}
                    </div>
                  </div>
                </div>

                {/* Authoritative KPI Grid */}
                <div className="grid grid-cols-2 gap-2">
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">Orders Ready</div>
                    <div className="font-mono-tabular text-lg font-semibold text-white mt-0.5">
                      {kpis.orders_ready} <span className="text-xs text-slate-400">/ {kpis.orders}</span>
                    </div>
                  </div>
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">Tasks Completed</div>
                    <div className="font-mono-tabular text-lg font-semibold text-white mt-0.5">
                      {kpis.tasks_completed}
                    </div>
                  </div>
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">Mean Order Time</div>
                    <div className="font-mono-tabular text-base font-semibold text-amber-300 mt-0.5">
                      {fmtNum(kpis.order_time_mean_s, 's')}
                    </div>
                  </div>
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">On-Time Rate</div>
                    <div className="font-mono-tabular text-base font-semibold text-emerald-400 mt-0.5">
                      {fmtPct(kpis.on_time_rate)}
                    </div>
                  </div>
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">Fleet Utilization</div>
                    <div className="font-mono-tabular text-base font-semibold text-sky-300 mt-0.5">
                      {fmtPct(kpis.utilization_mean)}
                    </div>
                  </div>
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">Autonomy Share</div>
                    <div className="font-mono-tabular text-base font-semibold text-slate-200 mt-0.5">
                      {fmtPct(kpis.autonomy_share)}
                    </div>
                  </div>
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">Cross-Zone Loans</div>
                    <div className="font-mono-tabular text-base font-semibold text-slate-200 mt-0.5">
                      {kpis.loans}
                    </div>
                  </div>
                  <div className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5">
                    <div className="text-[11px] text-slate-400">Narrow Yields</div>
                    <div className="font-mono-tabular text-base font-semibold text-slate-200 mt-0.5">
                      {kpis.yields}
                    </div>
                  </div>
                </div>

                {/* Movement & Safety Summary */}
                <div className="bg-[#0B1117] border border-slate-400/15 rounded-md p-2.5 space-y-1.5 text-xs">
                  <div className="flex items-center justify-between text-slate-300">
                    <span>Invariant Violations</span>
                    <span
                      className={`font-mono-tabular font-semibold ${
                        kpis.invariant_violations > 0 ? 'text-red-400' : 'text-emerald-400'
                      }`}
                    >
                      {kpis.invariant_violations}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-slate-300">
                    <span>Narrow-Aisle Conflicts</span>
                    <span className="font-mono-tabular text-amber-300">
                      {snapshot.movement.conflicts_detected}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-slate-300">
                    <span>Deadlocks Resolved</span>
                    <span className="font-mono-tabular text-sky-300">
                      {snapshot.movement.deadlocks_resolved}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-slate-300">
                    <span>Msgs / Task</span>
                    <span className="font-mono-tabular text-slate-200">
                      {fmtNum(kpis.messages_per_task)}
                    </span>
                  </div>
                </div>

                {/* Recent Protocol Events Preview */}
                <div>
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                    Recent Protocol Messages
                  </div>
                  <div className="space-y-1">
                    {snapshot.events.slice(0, 6).map((ev) => (
                      <div
                        key={ev.message_id}
                        className="bg-[#0B1117] border border-slate-400/10 rounded px-2 py-1.5 text-[11px] flex items-center justify-between gap-2"
                      >
                        <span className="font-mono-tabular text-amber-300 truncate">{ev.event}</span>
                        <span className="font-mono-tabular text-slate-500 shrink-0">
                          {ev.sim_time.toFixed(1)}s
                        </span>
                      </div>
                    ))}
                    {snapshot.events.length === 0 && (
                      <div className="text-xs text-slate-500 py-2">
                        Submit an order or start a scenario to observe bus activity.
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}

            {tab === 'zones' && (
              <div className="space-y-2.5">
                {snapshot.zones.map((z) => {
                  const zoneColor =
                    z.mode === 'NORMAL'
                      ? 'text-emerald-400'
                      : z.mode === 'OFFLINE'
                        ? 'text-red-400'
                        : 'text-amber-400';
                  return (
                    <div
                      key={z.zone_id}
                      className="bg-[#172230] border border-slate-400/15 rounded-md p-3 space-y-2"
                    >
                      <div className="flex items-center justify-between">
                        <div className="font-display font-semibold text-sm text-white">
                          Zone {z.zone_id}
                        </div>
                        <div className={`font-mono-tabular text-xs font-semibold ${zoneColor}`}>
                          {z.mode}
                        </div>
                      </div>
                      <div className="grid grid-cols-3 gap-2 text-xs">
                        <div>
                          <div className="text-[10px] text-slate-400">Load Now</div>
                          <div className="font-mono-tabular text-slate-100">
                            {(z.load_now * 100).toFixed(0)}%
                          </div>
                        </div>
                        <div>
                          <div className="text-[10px] text-slate-400">Pending / Active</div>
                          <div className="font-mono-tabular text-slate-100">
                            {z.pending_tasks} / {z.active_tasks}
                          </div>
                        </div>
                        <div>
                          <div className="text-[10px] text-slate-400">Idle Fleet</div>
                          <div className="font-mono-tabular text-slate-100">{z.idle_workers}</div>
                        </div>
                      </div>
                      {z.active_signals.length > 0 && (
                        <div className="text-[11px] text-amber-300 font-mono-tabular">
                          Congestion signals: {z.active_signals.join(', ')}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {tab === 'resources' && (
              <div className="space-y-2">
                {snapshot.resources.map((r) => {
                  const selected = r.worker_id === selectedWorkerId;
                  return (
                    <div
                      key={r.worker_id}
                      onClick={() => onSelectResource(r.worker_id)}
                      className={`rounded-md p-2.5 border cursor-pointer transition-colors ${
                        selected
                          ? 'bg-[#172230] border-amber-500/60'
                          : 'bg-[#0B1117] border-slate-400/15 hover:border-slate-400/35'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          {r.resource_type === 'AMR' ? (
                            <Bot className="w-4 h-4 text-sky-400 shrink-0" />
                          ) : (
                            <User className="w-4 h-4 text-emerald-400 shrink-0" />
                          )}
                          <span className="font-display font-semibold text-xs text-white">
                            {r.worker_id}
                          </span>
                          <span className="text-[11px] font-mono-tabular text-slate-400">
                            Z{r.zone} · {r.node}
                          </span>
                        </div>
                        <span
                          className={`text-[11px] font-mono-tabular ${
                            r.safety_stopped
                              ? 'text-red-400'
                              : !r.alive
                                ? 'text-slate-500'
                                : r.yielding
                                  ? 'text-amber-300'
                                  : 'text-slate-300'
                          }`}
                        >
                          {r.safety_stopped ? 'SAFETY_STOP' : !r.alive ? 'OFFLINE' : r.phase}
                        </span>
                      </div>

                      <div className="mt-1.5 flex items-center justify-between text-[11px] text-slate-400">
                        <span className="font-mono-tabular truncate">
                          {r.active_task_id ? `Task ${r.active_task_id}` : 'Idle'}
                        </span>
                        <div
                          className="flex items-center gap-1.5 shrink-0"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <button
                            type="button"
                            onClick={() => onToggleWorkerAvailability(r)}
                            className="px-1.5 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px]"
                          >
                            {r.alive ? 'Offline' : 'Restore'}
                          </button>
                          {!r.safety_stopped && (
                            <button
                              type="button"
                              onClick={() => onSafetyStopResource(r.worker_id)}
                              className="px-1.5 py-0.5 rounded bg-red-600/20 hover:bg-red-600/35 text-red-300 text-[10px]"
                            >
                              Stop
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {tab === 'orders' && (
              <div className="space-y-2.5">
                {snapshot.orders.length === 0 ? (
                  <div className="text-xs text-slate-400 py-6 text-center">
                    No active orders yet. Use the Order dock below to create one.
                  </div>
                ) : (
                  snapshot.orders.map((o) => {
                    const pct =
                      o.total_tasks > 0 ? Math.round((o.completed_tasks / o.total_tasks) * 100) : 0;
                    const canCancel =
                      o.status !== 'READY_FOR_DISPATCH' &&
                      o.status !== 'CANCELLED' &&
                      o.status !== 'REJECTED';
                    return (
                      <div
                        key={o.order_id}
                        className="bg-[#172230] border border-slate-400/15 rounded-md p-2.5 space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5">
                            <Layers className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                            <span className="font-mono-tabular text-xs font-semibold text-white">
                              {o.order_id}
                            </span>
                            <span className="text-[10px] font-mono-tabular text-slate-400">
                              {o.priority}
                            </span>
                          </div>
                          <span
                            className={`text-[10px] font-mono-tabular font-medium ${
                              o.status === 'READY_FOR_DISPATCH'
                                ? 'text-emerald-400'
                                : o.status === 'REJECTED' || o.status === 'CANCELLED'
                                  ? 'text-red-400'
                                  : 'text-sky-300'
                            }`}
                          >
                            {o.status}
                          </span>
                        </div>
                        <div className="w-full h-1.5 bg-[#0B1117] rounded overflow-hidden">
                          <div
                            className="h-full bg-amber-500 transition-all"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        <div className="flex items-center justify-between text-[11px] text-slate-400">
                          <span className="font-mono-tabular">
                            {o.completed_tasks}/{o.total_tasks} tasks
                          </span>
                          {canCancel && (
                            <button
                              type="button"
                              onClick={() => onCancelOrder(o.order_id)}
                              className="flex items-center gap-1 text-red-300 hover:text-red-200 text-[11px]"
                            >
                              <XCircle className="w-3 h-3" /> Cancel
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            )}

            {tab === 'safety' && (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Active Safety Holds
                  </span>
                  {snapshot.safety.active_stops.length > 0 && (
                    <button
                      type="button"
                      onClick={() => onSafetyClear()}
                      className="flex items-center gap-1 px-2 py-1 rounded bg-emerald-600/20 border border-emerald-500/40 text-emerald-300 hover:bg-emerald-600/30 text-[11px] font-medium"
                    >
                      <ShieldCheck className="w-3.5 h-3.5" /> Clear All
                    </button>
                  )}
                </div>

                {snapshot.safety.active_stops.length === 0 ? (
                  <div className="bg-[#0B1117] border border-slate-400/15 rounded-md p-3 text-xs text-slate-400 flex items-center gap-2">
                    <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0" />
                    No active safety stops. Independent layer armed.
                  </div>
                ) : (
                  snapshot.safety.active_stops.map((s) => (
                    <div
                      key={s.stop_id}
                      className="bg-red-950/30 border border-red-500/40 rounded-md p-2.5 space-y-1.5"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-mono-tabular text-xs font-semibold text-red-300 flex items-center gap-1.5">
                          <AlertOctagon className="w-3.5 h-3.5" />
                          {s.scope} {s.target ? `· ${s.target}` : ''}
                        </span>
                        <button
                          type="button"
                          onClick={() => onSafetyClear(s.stop_id)}
                          className="px-2 py-0.5 rounded bg-emerald-600/25 border border-emerald-500/40 text-emerald-200 text-[11px]"
                        >
                          Clear
                        </button>
                      </div>
                      <div className="text-[11px] text-slate-300">{s.reason}</div>
                      <div className="text-[10px] font-mono-tabular text-slate-400">
                        Held tasks: {s.held_tasks.length} · Frozen movers: {s.frozen_workers.length}
                      </div>
                    </div>
                  ))
                )}

                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                    Safety & Movement Alerts
                  </div>
                  <div className="space-y-1.5">
                    {snapshot.movement.recent_alerts.slice(0, 6).map((a) => (
                      <div
                        key={a.alert_id}
                        className="bg-[#0B1117] border border-slate-400/15 rounded px-2.5 py-1.5 text-[11px]"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-mono-tabular text-amber-300">
                            {a.kind} · {a.node}
                          </span>
                          <span className="font-mono-tabular text-slate-500">
                            {a.sim_time.toFixed(1)}s
                          </span>
                        </div>
                        <div className="text-slate-400 font-mono-tabular mt-0.5">
                          {a.worker_ids.join(' ↔ ')}
                        </div>
                      </div>
                    ))}
                    {snapshot.safety.incidents.slice(-5).reverse().map((inc, idx) => (
                      <div
                        key={`${inc.stop_id}-${inc.kind}-${idx}`}
                        className="bg-[#0B1117] border border-slate-400/15 rounded px-2.5 py-1.5 text-[11px]"
                      >
                        <div className="flex items-center justify-between">
                          <span
                            className={`font-mono-tabular ${
                              inc.kind === 'SAFETY_STOP' ? 'text-red-300' : 'text-emerald-300'
                            }`}
                          >
                            {inc.kind} · {inc.scope} {inc.target ?? ''}
                          </span>
                          <span className="font-mono-tabular text-slate-500">
                            {inc.sim_time.toFixed(1)}s
                          </span>
                        </div>
                        <div className="text-slate-400 truncate">{inc.reason}</div>
                      </div>
                    ))}
                    {snapshot.movement.recent_alerts.length === 0 &&
                      snapshot.safety.incidents.length === 0 && (
                        <div className="text-xs text-slate-500 py-2">
                          No safety or narrow-aisle conflict alerts recorded.
                        </div>
                      )}
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  );
};
