import React, { useCallback, useEffect, useRef, useState } from 'react';
import { LiveApiAdapter } from './api/liveApiAdapter';
import { PreviewAdapter } from './api/previewAdapter';
import type { ResetInput, SimAdapter, SubmitOrderInput } from './api/simAdapter';
import { ControlDock } from './components/ControlDock';
import {
  ConnectHelpModal,
  EventsWorkspaceView,
  KpisWorkspaceView,
  OrdersWorkspaceView,
} from './components/FullWorkspaceViews';
import { TelemetryRail } from './components/TelemetryRail';
import { TopBar, type WorkspaceTab } from './components/TopBar';
import { WarehouseViewport } from './components/WarehouseViewport';
import type { PickResult } from './scene/WarehouseScene';
import type {
  ControllerMode,
  ResourceSnapshot,
  SafetyScope,
  SimulationSnapshot,
  WarehouseLayout,
} from './types/biohive';

export const App: React.FC = () => {
  const adapterRef = useRef<SimAdapter | null>(null);
  const [adapterMode, setAdapterMode] = useState<'python-live' | 'preview-fallback'>('preview-fallback');
  const [layout, setLayout] = useState<WarehouseLayout | null>(null);
  const [snapshot, setSnapshot] = useState<SimulationSnapshot | null>(null);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('twin');
  const [selectedPick, setSelectedPick] = useState<PickResult | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [connectHelpOpen, setConnectHelpOpen] = useState(false);

  const connectBestAdapter = useCallback(async () => {
    adapterRef.current?.disconnect();
    const live = new LiveApiAdapter();
    const ok = await live.probe();
    const chosen: SimAdapter = ok ? live : new PreviewAdapter();
    adapterRef.current = chosen;
    setAdapterMode(chosen.mode);
    await chosen.connect(
      (l) => setLayout(l),
      (s) => setSnapshot(s),
      () => {
        // connection state tracked via adapterMode
      }
    );
  }, []);

  useEffect(() => {
    void connectBestAdapter();
    return () => {
      adapterRef.current?.disconnect();
    };
  }, [connectBestAdapter]);

  const runAction = useCallback(async (fn: (a: SimAdapter) => Promise<void>) => {
    const adapter = adapterRef.current;
    if (!adapter) return;
    try {
      setErrorBanner(null);
      await fn(adapter);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Simulation command failed');
    }
  }, []);

  const handleToggleRun = useCallback(() => {
    void runAction(async (a) => {
      const snap = snapshot?.running
        ? await a.pause()
        : snapshot && snapshot.sim_time > 0
          ? await a.resume()
          : await a.start();
      setSnapshot(snap);
    });
  }, [runAction, snapshot]);

  const handleStep = useCallback(() => {
    void runAction(async (a) => setSnapshot(await a.step(1.0)));
  }, [runAction]);

  const handleReset = useCallback(
    (opts: ResetInput) => {
      void runAction(async (a) => {
        const res = await a.reset(opts);
        setLayout(res.layout);
        setSnapshot(res.snapshot);
        setSelectedPick(null);
      });
    },
    [runAction]
  );

  const handleSetSpeed = useCallback(
    (speed: number) => {
      void runAction(async (a) => setSnapshot(await a.setSpeed(speed)));
    },
    [runAction]
  );

  const handleSubmitOrder = useCallback(
    (input: SubmitOrderInput) => {
      void runAction(async (a) => {
        const res = await a.submitOrder(input);
        setSnapshot(res.snapshot);
        if (!res.ok) setErrorBanner(`Order rejected: ${res.reason}`);
      });
    },
    [runAction]
  );

  const handleSubmitRandomOrder = useCallback(() => {
    void runAction(async (a) => {
      const res = await a.submitRandomOrder();
      setSnapshot(res.snapshot);
      if (!res.ok) setErrorBanner(`Order rejected: ${res.reason}`);
    });
  }, [runAction]);

  const handleCancelOrder = useCallback(
    (orderId: string) => {
      void runAction(async (a) => setSnapshot(await a.cancelOrder(orderId)));
    },
    [runAction]
  );

  const handleLaunchScenario = useCallback(
    (scenario: string, opts?: { controller?: ControllerMode }) => {
      void runAction(async (a) => {
        const res = await a.launchScenario(scenario, opts);
        setLayout(res.layout);
        setSnapshot(res.snapshot);
        setSelectedPick(null);
      });
    },
    [runAction]
  );

  const handleCommand = useCallback(
    (command: string, params: Record<string, unknown> = {}) => {
      void runAction(async (a) => setSnapshot(await a.command(command, params)));
    },
    [runAction]
  );

  const handleSafetyStop = useCallback(
    (scope: SafetyScope, target: string | null, reason: string) => {
      void runAction(async (a) => setSnapshot(await a.safetyStop(scope, target, reason)));
    },
    [runAction]
  );

  const handleSafetyClear = useCallback(
    (stopId?: string) => {
      void runAction(async (a) => setSnapshot(await a.safetyClear(stopId)));
    },
    [runAction]
  );

  const handleToggleWorkerAvailability = useCallback(
    (worker: ResourceSnapshot) => {
      handleCommand(worker.alive ? 'MAKE_UNAVAILABLE' : 'RESTORE', {
        worker_id: worker.worker_id,
      });
    },
    [handleCommand]
  );

  const handleQuickToggleAisleBlock = useCallback(
    (aisleId: string, blocked: boolean) => {
      handleCommand(blocked ? 'UNBLOCK_AISLE' : 'BLOCK_AISLE', { aisle: aisleId });
    },
    [handleCommand]
  );

  return (
    <div className="h-screen w-screen flex flex-col bg-[#0B1117] text-slate-100 overflow-hidden">
      <TopBar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        snapshot={snapshot}
        adapterMode={adapterMode}
        onToggleRun={handleToggleRun}
        onRetryLiveApi={() => void connectBestAdapter()}
        onOpenConnectHelp={() => setConnectHelpOpen(true)}
      />

      {errorBanner && (
        <div className="shrink-0 bg-red-950/60 border-b border-red-500/40 px-4 py-1.5 flex items-center justify-between text-xs text-red-200">
          <span>{errorBanner}</span>
          <button
            type="button"
            onClick={() => setErrorBanner(null)}
            className="text-red-300 hover:text-white underline"
          >
            Dismiss
          </button>
        </div>
      )}

      <main className="flex-1 flex flex-col lg:flex-row min-h-0 overflow-hidden">
        {activeTab === 'twin' && (
          <WarehouseViewport
            layout={layout}
            snapshot={snapshot}
            selectedPick={selectedPick}
            onPick={setSelectedPick}
            onQuickSafetyStopResource={(wid) =>
              handleSafetyStop('RESOURCE', wid, 'OPERATOR_RESOURCE_STOP')
            }
            onQuickToggleAisleBlock={handleQuickToggleAisleBlock}
          />
        )}
        {activeTab === 'orders' && (
          <OrdersWorkspaceView snapshot={snapshot} onCancelOrder={handleCancelOrder} />
        )}
        {activeTab === 'kpis' && <KpisWorkspaceView snapshot={snapshot} />}
        {activeTab === 'events' && <EventsWorkspaceView snapshot={snapshot} />}

        <TelemetryRail
          snapshot={snapshot}
          selectedPick={selectedPick}
          onSelectResource={(wid) => setSelectedPick({ pickType: 'resource', id: wid })}
          onCancelOrder={handleCancelOrder}
          onToggleWorkerAvailability={handleToggleWorkerAvailability}
          onSafetyStopResource={(wid) =>
            handleSafetyStop('RESOURCE', wid, 'OPERATOR_RESOURCE_STOP')
          }
          onSafetyClear={handleSafetyClear}
        />
      </main>

      <ControlDock
        layout={layout}
        snapshot={snapshot}
        onToggleRun={handleToggleRun}
        onStep={handleStep}
        onReset={handleReset}
        onSetSpeed={handleSetSpeed}
        onSubmitOrder={handleSubmitOrder}
        onSubmitRandomOrder={handleSubmitRandomOrder}
        onLaunchScenario={handleLaunchScenario}
        onCommand={handleCommand}
        onSafetyStop={handleSafetyStop}
        onSafetyClear={() => handleSafetyClear()}
      />

      <ConnectHelpModal
        open={connectHelpOpen}
        onClose={() => setConnectHelpOpen(false)}
        onRetry={() => void connectBestAdapter()}
      />
    </div>
  );
};

export default App;
