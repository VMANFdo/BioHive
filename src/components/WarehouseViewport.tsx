import React, { useEffect, useRef, useState } from 'react';
import {
  Camera,
  Eye,
  EyeOff,
  AlertTriangle,
  Crosshair,
  ShieldAlert,
  Box,
} from 'lucide-react';
import {
  WarehouseSceneController,
  type CameraPreset,
  type PickResult,
} from '../scene/WarehouseScene';
import type { SimulationSnapshot, WarehouseLayout } from '../types/biohive';

interface WarehouseViewportProps {
  layout: WarehouseLayout | null;
  snapshot: SimulationSnapshot | null;
  selectedPick: PickResult | null;
  onPick: (pick: PickResult | null) => void;
  onQuickSafetyStopResource: (workerId: string) => void;
  onQuickToggleAisleBlock: (aisleId: string, blocked: boolean) => void;
}

const PRESETS: Array<{ id: CameraPreset; label: string }> = [
  { id: 'isometric', label: 'Iso' },
  { id: 'top', label: 'Top' },
  { id: 'zone-A', label: 'Zone A' },
  { id: 'zone-B', label: 'Zone B' },
  { id: 'zone-C', label: 'Zone C' },
  { id: 'zone-D', label: 'Zone D' },
  { id: 'pack', label: 'PACK-01' },
];

export const WarehouseViewport: React.FC<WarehouseViewportProps> = ({
  layout,
  snapshot,
  selectedPick,
  onPick,
  onQuickSafetyStopResource,
  onQuickToggleAisleBlock,
}) => {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const controllerRef = useRef<WarehouseSceneController | null>(null);
  const onPickRef = useRef(onPick);
  onPickRef.current = onPick;

  const [activePreset, setActivePreset] = useState<CameraPreset>('isometric');
  const [showRoutes, setShowRoutes] = useState(true);
  const [followSelected, setFollowSelected] = useState(false);
  const [contextLost, setContextLost] = useState(false);

  useEffect(() => {
    const el = mountRef.current;
    if (!el) return;

    const ctrl = new WarehouseSceneController(el, {
      onPick: (pick) => onPickRef.current(pick),
      onContextLost: (lost) => setContextLost(lost),
    });
    controllerRef.current = ctrl;

    return () => {
      ctrl.dispose();
      controllerRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (layout && controllerRef.current) {
      controllerRef.current.setLayout(layout);
    }
  }, [layout]);

  useEffect(() => {
    if (snapshot && controllerRef.current) {
      controllerRef.current.applySnapshot(snapshot);
    }
  }, [snapshot]);

  useEffect(() => {
    if (!controllerRef.current) return;
    const rid = selectedPick?.pickType === 'resource' ? selectedPick.id : null;
    if (!rid && followSelected) setFollowSelected(false);
    controllerRef.current.setSelectedResource(rid, Boolean(rid && followSelected));
  }, [selectedPick, followSelected]);

  useEffect(() => {
    controllerRef.current?.setShowRoutes(showRoutes);
  }, [showRoutes]);

  const handlePreset = (preset: CameraPreset) => {
    setActivePreset(preset);
    setFollowSelected(false);
    controllerRef.current?.setCameraPreset(preset);
  };

  const selectedResource =
    selectedPick?.pickType === 'resource'
      ? snapshot?.resources.find((r) => r.worker_id === selectedPick.id) ?? null
      : null;

  const selectedAisle =
    selectedPick?.pickType === 'aisle'
      ? snapshot?.aisles.find((a) => a.aisle_id === selectedPick.id) ?? null
      : null;

  const selectedRackLoc =
    selectedPick?.pickType === 'rack'
      ? layout?.locations.find((l) => l.location_id === selectedPick.id) ?? null
      : null;

  const selectedRackInventory =
    selectedPick?.pickType === 'rack' && snapshot
      ? snapshot.inventory.filter((inv) => inv.location_id === selectedPick.id)
      : [];

  return (
    <div className="relative flex-1 min-h-0 w-full bg-[#0B1117] overflow-hidden select-none">
      <div ref={mountRef} className="w-full h-full cursor-grab active:cursor-grabbing" />

      {/* Camera & Layer Toolbar (solid dark surface, zero backdrop-blur) */}
      <div className="absolute top-3 left-3 flex flex-wrap items-center gap-1.5 pointer-events-auto">
        <div className="flex items-center gap-1 bg-[#111923] border border-slate-400/20 rounded-md px-2 py-1 shadow-lg">
          <Camera className="w-3.5 h-3.5 text-slate-400 mr-1 shrink-0" />
          {PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => handlePreset(p.id)}
              className={`px-2 py-0.5 text-xs rounded whitespace-nowrap shrink-0 transition-colors ${
                activePreset === p.id
                  ? 'bg-amber-500 text-slate-950 font-semibold'
                  : 'text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={() => setShowRoutes((v) => !v)}
          className={`flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-md border whitespace-nowrap shrink-0 shadow-lg transition-colors ${
            showRoutes
              ? 'bg-[#172230] border-sky-500/40 text-sky-300'
              : 'bg-[#111923] border-slate-400/20 text-slate-400 hover:text-slate-200'
          }`}
        >
          {showRoutes ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
          Routes
        </button>

        {selectedResource && (
          <button
            type="button"
            onClick={() => setFollowSelected((v) => !v)}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 text-xs rounded-md border whitespace-nowrap shrink-0 shadow-lg transition-colors ${
              followSelected
                ? 'bg-amber-500 text-slate-950 border-amber-400 font-semibold'
                : 'bg-[#111923] border-slate-400/20 text-slate-200 hover:bg-slate-800'
            }`}
          >
            <Crosshair className="w-3.5 h-3.5" />
            Follow {selectedResource.worker_id}
          </button>
        )}
      </div>

      {/* Compact Floor Legend */}
      <div className="absolute bottom-3 left-3 bg-[#111923] border border-slate-400/20 rounded-md px-3 py-1.5 flex items-center gap-4 text-[11px] text-slate-300 shadow-lg pointer-events-none">
        <span className="flex items-center gap-1.5 whitespace-nowrap">
          <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500 inline-block" /> Human Worker
        </span>
        <span className="flex items-center gap-1.5 whitespace-nowrap">
          <span className="w-2.5 h-2.5 rounded-sm bg-sky-500 inline-block" /> AMR Rover
        </span>
        <span className="flex items-center gap-1.5 whitespace-nowrap">
          <span className="w-2.5 h-2.5 rounded-sm bg-amber-500 inline-block" /> Congested / Yield
        </span>
        <span className="flex items-center gap-1.5 whitespace-nowrap">
          <span className="w-2.5 h-2.5 rounded-sm bg-red-600 inline-block" /> Blocked / Safety Hold
        </span>
      </div>

      {/* Selected Entity Quick Callout */}
      {(selectedResource || selectedAisle || selectedRackLoc) && (
        <div className="absolute top-3 right-3 w-64 bg-[#111923] border border-slate-400/25 rounded-md p-3 shadow-xl pointer-events-auto">
          {selectedResource && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-xs text-slate-400 uppercase tracking-wider">
                    {selectedResource.resource_type} · Zone {selectedResource.zone}
                  </div>
                  <div className="font-display font-semibold text-sm text-white">
                    {selectedResource.worker_id}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onPick(null)}
                  className="text-xs text-slate-400 hover:text-white px-1.5 py-0.5"
                >
                  Close
                </button>
              </div>
              <div className="grid grid-cols-2 gap-1.5 text-xs">
                <div className="bg-[#0B1117] px-2 py-1 rounded border border-slate-400/10">
                  <div className="text-[10px] text-slate-400">Phase</div>
                  <div className="font-mono-tabular text-slate-200">{selectedResource.phase}</div>
                </div>
                <div className="bg-[#0B1117] px-2 py-1 rounded border border-slate-400/10">
                  <div className="text-[10px] text-slate-400">Node</div>
                  <div className="font-mono-tabular text-slate-200">{selectedResource.node}</div>
                </div>
                <div className="bg-[#0B1117] px-2 py-1 rounded border border-slate-400/10">
                  <div className="text-[10px] text-slate-400">Task</div>
                  <div className="font-mono-tabular text-amber-300 truncate">
                    {selectedResource.active_task_id ?? 'None'}
                  </div>
                </div>
                <div className="bg-[#0B1117] px-2 py-1 rounded border border-slate-400/10">
                  <div className="text-[10px] text-slate-400">
                    {selectedResource.battery !== null ? 'Battery' : 'Yields'}
                  </div>
                  <div className="font-mono-tabular text-slate-200">
                    {selectedResource.battery !== null
                      ? `${Math.round(selectedResource.battery * 100)}%`
                      : selectedResource.yields}
                  </div>
                </div>
              </div>
              {!selectedResource.safety_stopped && (
                <button
                  type="button"
                  onClick={() => onQuickSafetyStopResource(selectedResource.worker_id)}
                  className="w-full flex items-center justify-center gap-1.5 px-2.5 py-1.5 text-xs font-medium rounded bg-red-600/20 border border-red-500/40 text-red-300 hover:bg-red-600/30 transition-colors"
                >
                  <ShieldAlert className="w-3.5 h-3.5" />
                  Safety Stop {selectedResource.worker_id}
                </button>
              )}
            </div>
          )}

          {selectedAisle && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-xs text-slate-400 uppercase tracking-wider">
                    Aisle · Zone {selectedAisle.zone} {selectedAisle.narrow ? '· Narrow' : ''}
                  </div>
                  <div className="font-display font-semibold text-sm text-white">
                    {selectedAisle.aisle_id}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onPick(null)}
                  className="text-xs text-slate-400 hover:text-white px-1.5 py-0.5"
                >
                  Close
                </button>
              </div>
              <div className="grid grid-cols-2 gap-1.5 text-xs">
                <div className="bg-[#0B1117] px-2 py-1 rounded border border-slate-400/10">
                  <div className="text-[10px] text-slate-400">Occupancy</div>
                  <div className="font-mono-tabular text-slate-200">
                    {(selectedAisle.occupancy * 100).toFixed(0)}%
                  </div>
                </div>
                <div className="bg-[#0B1117] px-2 py-1 rounded border border-slate-400/10">
                  <div className="text-[10px] text-slate-400">Occupants</div>
                  <div className="font-mono-tabular text-slate-200 truncate">
                    {selectedAisle.occupants.length > 0
                      ? selectedAisle.occupants.join(', ')
                      : 'Empty'}
                  </div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => onQuickToggleAisleBlock(selectedAisle.aisle_id, selectedAisle.blocked)}
                className={`w-full px-2.5 py-1.5 text-xs font-medium rounded border transition-colors ${
                  selectedAisle.blocked
                    ? 'bg-emerald-600/20 border-emerald-500/40 text-emerald-300 hover:bg-emerald-600/30'
                    : 'bg-red-600/20 border-red-500/40 text-red-300 hover:bg-red-600/30'
                }`}
              >
                {selectedAisle.blocked ? `Unblock ${selectedAisle.aisle_id}` : `Block ${selectedAisle.aisle_id}`}
              </button>
            </div>
          )}

          {selectedRackLoc && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Box className="w-4 h-4 text-amber-400 shrink-0" />
                  <div>
                    <div className="text-xs text-slate-400 uppercase tracking-wider">
                      Rack · Zone {selectedRackLoc.zone_id}
                    </div>
                    <div className="font-display font-semibold text-sm text-white">
                      {selectedRackLoc.location_id}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onPick(null)}
                  className="text-xs text-slate-400 hover:text-white px-1.5 py-0.5"
                >
                  Close
                </button>
              </div>
              <div className="space-y-1 text-xs">
                {selectedRackInventory.length === 0 ? (
                  <div className="text-slate-400 bg-[#0B1117] px-2 py-1.5 rounded border border-slate-400/10">
                    Empty bin
                  </div>
                ) : (
                  selectedRackInventory.map((inv) => (
                    <div
                      key={`${inv.sku}-${inv.location_id}`}
                      className="flex items-center justify-between bg-[#0B1117] px-2 py-1 rounded border border-slate-400/10"
                    >
                      <span className="font-mono-tabular text-amber-300">{inv.sku}</span>
                      <span className="font-mono-tabular text-slate-200">
                        {inv.on_hand - inv.reserved} avail / {inv.on_hand} total
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* WebGL Context Lost Overlay */}
      {contextLost && (
        <div className="absolute inset-0 bg-[#0B1117]/95 flex flex-col items-center justify-center p-6 text-center z-20">
          <AlertTriangle className="w-8 h-8 text-amber-400 mb-2" />
          <h3 className="font-display font-semibold text-base text-white">
            3D WebGL Context Interrupted
          </h3>
          <p className="text-xs text-slate-400 max-w-sm mt-1">
            The browser paused GPU rendering. Telemetry and simulation controls remain active in the right rail.
          </p>
        </div>
      )}
    </div>
  );
};
