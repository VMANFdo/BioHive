import React from 'react';
import { XCircle, Terminal, RefreshCw, X } from 'lucide-react';
import type { SimulationSnapshot } from '../types/biohive';

function fmt(val: number | null | undefined, suffix = '', dec = 2): string {
  if (val === null || val === undefined || Number.isNaN(val)) return 'N/A';
  return `${val.toFixed(dec)}${suffix}`;
}

export const OrdersWorkspaceView: React.FC<{
  snapshot: SimulationSnapshot | null;
  onCancelOrder: (orderId: string) => void;
}> = ({ snapshot, onCancelOrder }) => {
  if (!snapshot) return null;

  return (
    <div className="flex-1 overflow-y-auto p-5 space-y-6 bg-[#0B1117]">
      <section>
        <h2 className="font-display font-semibold text-base text-white mb-3">
          Orders ({snapshot.orders.length})
        </h2>
        <div className="bg-[#111923] border border-slate-400/15 rounded-md overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-400/15 text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-3 py-2.5">Order ID</th>
                <th className="px-3 py-2.5">Priority</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Progress</th>
                <th className="px-3 py-2.5">Arrival</th>
                <th className="px-3 py-2.5">Ready</th>
                <th className="px-3 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {snapshot.orders.map((o) => {
                const canCancel =
                  o.status !== 'READY_FOR_DISPATCH' &&
                  o.status !== 'CANCELLED' &&
                  o.status !== 'REJECTED';
                return (
                  <tr key={o.order_id} className="hover:bg-[#172230]/50">
                    <td className="px-3 py-2 font-mono-tabular text-white font-medium">
                      {o.order_id}
                    </td>
                    <td className="px-3 py-2 font-mono-tabular text-amber-300">{o.priority}</td>
                    <td className="px-3 py-2 font-mono-tabular text-slate-200">{o.status}</td>
                    <td className="px-3 py-2 font-mono-tabular text-slate-300">
                      {o.completed_tasks}/{o.total_tasks}
                    </td>
                    <td className="px-3 py-2 font-mono-tabular text-slate-400">
                      {o.arrival_sim.toFixed(1)}s
                    </td>
                    <td className="px-3 py-2 font-mono-tabular text-slate-400">
                      {o.ready_sim !== null ? `${o.ready_sim.toFixed(1)}s` : '—'}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {canCancel && (
                        <button
                          type="button"
                          onClick={() => onCancelOrder(o.order_id)}
                          className="inline-flex items-center gap-1 text-red-300 hover:text-red-200"
                        >
                          <XCircle className="w-3.5 h-3.5" /> Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
              {snapshot.orders.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-3 py-8 text-center text-slate-500">
                    No orders in the ledger yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <h2 className="font-display font-semibold text-base text-white mb-3">
          Task State Machine ({snapshot.tasks.length})
        </h2>
        <div className="bg-[#111923] border border-slate-400/15 rounded-md overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-400/15 text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-3 py-2.5">Task ID</th>
                <th className="px-3 py-2.5">Order</th>
                <th className="px-3 py-2.5">State</th>
                <th className="px-3 py-2.5">Zone</th>
                <th className="px-3 py-2.5">Location</th>
                <th className="px-3 py-2.5">SKU × Qty</th>
                <th className="px-3 py-2.5">Assigned</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {snapshot.tasks.map((t) => (
                <tr key={t.task_id} className="hover:bg-[#172230]/50">
                  <td className="px-3 py-2 font-mono-tabular text-white">{t.task_id}</td>
                  <td className="px-3 py-2 font-mono-tabular text-slate-400">{t.order_id ?? '—'}</td>
                  <td className="px-3 py-2 font-mono-tabular text-sky-300">{t.state}</td>
                  <td className="px-3 py-2 font-mono-tabular text-slate-300">Z{t.owner_zone}</td>
                  <td className="px-3 py-2 font-mono-tabular text-slate-300">{t.location_id}</td>
                  <td className="px-3 py-2 font-mono-tabular text-slate-200">
                    {t.sku ?? '—'} × {t.quantity}
                  </td>
                  <td className="px-3 py-2 font-mono-tabular text-amber-300">
                    {t.assigned_worker ?? 'Unassigned'}
                  </td>
                </tr>
              ))}
              {snapshot.tasks.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-3 py-8 text-center text-slate-500">
                    No tasks generated yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};

export const KpisWorkspaceView: React.FC<{ snapshot: SimulationSnapshot | null }> = ({
  snapshot,
}) => {
  if (!snapshot) return null;
  const k = snapshot.kpis;
  const cards: Array<{ label: string; value: string }> = [
    { label: 'Orders Ready / Total', value: `${k.orders_ready} / ${k.orders}` },
    { label: 'Tasks Completed', value: String(k.tasks_completed) },
    { label: 'Order Mean Time', value: fmt(k.order_time_mean_s, 's') },
    { label: 'Order p95 Time', value: fmt(k.order_time_p95_s, 's') },
    { label: 'Allocation Latency', value: fmt(k.allocation_latency_mean_s, 's') },
    { label: 'On-Time Rate', value: k.on_time_rate !== null ? `${(k.on_time_rate * 100).toFixed(0)}%` : 'N/A' },
    { label: 'Utilization Mean', value: `${(k.utilization_mean * 100).toFixed(1)}%` },
    { label: 'Zone Load CV', value: fmt(k.zone_load_cv, '', 3) },
    { label: 'Travel m / Unit', value: fmt(k.travel_m_per_unit, 'm') },
    { label: 'Advertisements / Bids', value: `${k.advertisements} / ${k.bids}` },
    { label: 'Cross-Zone Loans', value: String(k.loans) },
    { label: 'Invariant Violations', value: String(k.invariant_violations) },
  ];

  return (
    <div className="flex-1 overflow-y-auto p-5 space-y-6 bg-[#0B1117]">
      <section>
        <h2 className="font-display font-semibold text-base text-white mb-3">
          Authoritative KPI Ledger (`kpis.py`)
        </h2>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {cards.map((c) => (
            <div
              key={c.label}
              className="bg-[#111923] border border-slate-400/15 rounded-md p-3.5"
            >
              <div className="text-xs text-slate-400">{c.label}</div>
              <div className="font-mono-tabular text-xl font-semibold text-white mt-1">
                {c.value}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 className="font-display font-semibold text-base text-white mb-3">
          Zone Operating Modes & Loads
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3">
          {snapshot.zones.map((z) => (
            <div
              key={z.zone_id}
              className="bg-[#111923] border border-slate-400/15 rounded-md p-4 space-y-2"
            >
              <div className="flex items-center justify-between">
                <span className="font-display font-semibold text-base text-white">
                  Zone {z.zone_id}
                </span>
                <span className="font-mono-tabular text-xs text-amber-300">{z.mode}</span>
              </div>
              <div className="grid grid-cols-3 gap-2 text-xs pt-1">
                <div>
                  <div className="text-slate-400 text-[10px]">Now</div>
                  <div className="font-mono-tabular text-slate-100">{(z.load_now * 100).toFixed(0)}%</div>
                </div>
                <div>
                  <div className="text-slate-400 text-[10px]">60s</div>
                  <div className="font-mono-tabular text-slate-100">{(z.load_60 * 100).toFixed(0)}%</div>
                </div>
                <div>
                  <div className="text-slate-400 text-[10px]">300s</div>
                  <div className="font-mono-tabular text-slate-100">{(z.load_300 * 100).toFixed(0)}%</div>
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};

export const EventsWorkspaceView: React.FC<{ snapshot: SimulationSnapshot | null }> = ({
  snapshot,
}) => {
  if (!snapshot) return null;

  return (
    <div className="flex-1 overflow-y-auto p-5 space-y-6 bg-[#0B1117]">
      <section>
        <h2 className="font-display font-semibold text-base text-white mb-3">
          Message Bus & Safety Timeline ({snapshot.events.length})
        </h2>
        <div className="bg-[#111923] border border-slate-400/15 rounded-md overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-400/15 text-slate-400 uppercase tracking-wider text-[10px]">
              <tr>
                <th className="px-3 py-2.5">Sim t</th>
                <th className="px-3 py-2.5">Event</th>
                <th className="px-3 py-2.5">Sender</th>
                <th className="px-3 py-2.5">Topic</th>
                <th className="px-3 py-2.5">Payload</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {snapshot.events.map((ev) => (
                <tr key={ev.message_id} className="hover:bg-[#172230]/50">
                  <td className="px-3 py-2 font-mono-tabular text-slate-400 whitespace-nowrap">
                    {ev.sim_time.toFixed(2)}s
                  </td>
                  <td className="px-3 py-2 font-mono-tabular text-amber-300 whitespace-nowrap">
                    {ev.event}
                  </td>
                  <td className="px-3 py-2 font-mono-tabular text-slate-300 whitespace-nowrap">
                    {ev.sender}
                  </td>
                  <td className="px-3 py-2 font-mono-tabular text-slate-400 whitespace-nowrap">
                    {ev.topic}
                  </td>
                  <td className="px-3 py-2 font-mono-tabular text-slate-300 truncate max-w-md">
                    {JSON.stringify(ev.payload)}
                  </td>
                </tr>
              ))}
              {snapshot.events.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-3 py-8 text-center text-slate-500">
                    No bus events recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};

export const ConnectHelpModal: React.FC<{
  open: boolean;
  onClose: () => void;
  onRetry: () => void;
}> = ({ open, onClose, onRetry }) => {
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4">
      <div className="w-full max-w-lg bg-[#111923] border border-slate-400/25 rounded-lg p-5 space-y-4 shadow-2xl">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Terminal className="w-4 h-4 text-amber-400" />
            <h3 className="font-display font-semibold text-base text-white">
              Connect Live Python BioHive Simulation
            </h3>
          </div>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
        <p className="text-xs text-slate-300 leading-relaxed">
          The dashboard is currently running on the browser <span className="text-amber-300 font-medium">Preview Adapter</span> because the Python FastAPI server (<code className="font-mono-tabular text-slate-200">/api/health</code>) is not reachable on port 8000 in this Node-only container.
        </p>
        <div className="bg-[#0B1117] border border-slate-400/15 rounded p-3 font-mono-tabular text-xs text-emerald-300 space-y-1">
          <div>pip install -r requirements.txt -r api/requirements.txt</div>
          <div>uvicorn api.server:app --host 127.0.0.1 --port 8000</div>
        </div>
        <div className="flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-1.5 rounded border border-slate-400/20 text-xs text-slate-300 hover:text-white"
          >
            Stay in Preview
          </button>
          <button
            type="button"
            onClick={() => {
              onRetry();
              onClose();
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-amber-500 hover:bg-amber-400 text-slate-950 font-semibold text-xs"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Retry Python API
          </button>
        </div>
      </div>
    </div>
  );
};
