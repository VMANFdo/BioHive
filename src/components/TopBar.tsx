import React from 'react';
import {
  Activity,
  Box,
  Layers,
  Pause,
  Play,
  RefreshCw,
  ScrollText,
  ShieldAlert,
} from 'lucide-react';
import type { SimulationSnapshot } from '../types/biohive';

export type WorkspaceTab = 'twin' | 'orders' | 'kpis' | 'events';

interface TopBarProps {
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
  snapshot: SimulationSnapshot | null;
  adapterMode: 'python-live' | 'preview-fallback';
  onToggleRun: () => void;
  onRetryLiveApi: () => void;
  onOpenConnectHelp: () => void;
}

const NAV_ITEMS: Array<{ id: WorkspaceTab; label: string; icon: React.ReactNode }> = [
  { id: 'twin', label: '3D Twin', icon: <Box className="w-3.5 h-3.5" /> },
  { id: 'orders', label: 'Orders & Tasks', icon: <Layers className="w-3.5 h-3.5" /> },
  { id: 'kpis', label: 'KPIs & Zones', icon: <Activity className="w-3.5 h-3.5" /> },
  { id: 'events', label: 'Event Log', icon: <ScrollText className="w-3.5 h-3.5" /> },
];

export const TopBar: React.FC<TopBarProps> = ({
  activeTab,
  onSelectTab,
  snapshot,
  adapterMode,
  onToggleRun,
  onRetryLiveApi,
  onOpenConnectHelp,
}) => {
  const running = Boolean(snapshot?.running);
  const activeStops = snapshot?.safety.active_stops.length ?? 0;
  const simTime = snapshot ? `${snapshot.sim_time.toFixed(1)}s` : '0.0s';

  return (
    <header className="h-14 shrink-0 bg-[#111923] border-b border-slate-400/15 px-4 flex items-center justify-between gap-4">
      {/* Left: Brand Identity */}
      <div className="flex items-center gap-3 shrink-0">
        <div className="w-7 h-7 rounded bg-amber-500 text-slate-950 flex items-center justify-center font-display font-bold text-sm">
          BH
        </div>
        <div className="leading-tight">
          <div className="font-display font-semibold text-sm text-white tracking-tight whitespace-nowrap">
            BIO-HIVE Digital Twin
          </div>
          <div className="text-[11px] text-slate-400 font-mono-tabular whitespace-nowrap">
            t={simTime} · {snapshot?.controller ?? 'BIOHIVE'} · {snapshot?.layout ?? 'star'}
          </div>
        </div>
      </div>

      {/* Center: Primary Workspace Navigation */}
      <nav className="flex items-center gap-1 bg-[#0B1117] p-1 rounded-md border border-slate-400/15">
        {NAV_ITEMS.map((item) => {
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelectTab(item.id)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium whitespace-nowrap shrink-0 transition-colors ${
                active
                  ? 'bg-[#172230] text-white border border-slate-400/20'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {item.icon}
              {item.label}
            </button>
          );
        })}
      </nav>

      {/* Right: Adapter Connection State & Primary Simulation CTA */}
      <div className="flex items-center gap-2.5 shrink-0">
        {activeStops > 0 && (
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-red-600/20 border border-red-500/40 text-red-300 text-xs font-medium whitespace-nowrap shrink-0">
            <ShieldAlert className="w-3.5 h-3.5" />
            {activeStops} Safety Hold
          </div>
        )}

        {adapterMode === 'preview-fallback' ? (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onOpenConnectHelp}
              className="text-xs text-amber-300 hover:text-amber-200 underline underline-offset-2 whitespace-nowrap shrink-0"
              title="Python FastAPI backend not reachable on /api/health; running in browser preview adapter"
            >
              Preview Adapter · Setup Live API
            </button>
            <button
              type="button"
              onClick={onRetryLiveApi}
              className="p-1.5 rounded border border-slate-400/20 text-slate-300 hover:text-white hover:bg-slate-800 transition-colors shrink-0"
              title="Retry connection to Python API (/api/health)"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          </div>
        ) : (
          <span className="text-xs text-emerald-400 font-medium whitespace-nowrap shrink-0">
            Live Python Sim
          </span>
        )}

        <button
          type="button"
          onClick={onToggleRun}
          className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded text-xs font-semibold whitespace-nowrap shrink-0 transition-colors ${
            running
              ? 'bg-slate-800 border border-slate-400/30 text-white hover:bg-slate-700'
              : 'bg-amber-500 text-slate-950 hover:bg-amber-400'
          }`}
        >
          {running ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
          {running ? 'Pause' : 'Start Sim'}
        </button>
      </div>
    </header>
  );
};
