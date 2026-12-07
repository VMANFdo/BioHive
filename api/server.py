"""FastAPI & WebSocket server exposing the authoritative BIO-HIVE Python simulation."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from biohive_contracts import Controller, Priority

from .sim_runtime import TwinSimulationRuntime

runtime = TwinSimulationRuntime(seed=7, controller=Controller.BIOHIVE.value, layout="star")


class ConnectionManager:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, message: dict) -> None:
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


ws_manager = ConnectionManager()


async def _sim_loop() -> None:
    while True:
        if runtime.running:
            snap = runtime.step(1.0)
            await ws_manager.broadcast({"type": "snapshot", "data": snap})
            sleep_s = max(0.05, min(1.0, 0.5 / runtime.speed))
            await asyncio.sleep(sleep_s)
        else:
            await asyncio.sleep(0.15)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_sim_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="BIO-HIVE Digital Twin API", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ResetRequest(BaseModel):
    seed: Optional[int] = None
    controller: Optional[str] = None
    layout: Optional[str] = None


class SpeedRequest(BaseModel):
    speed: float = Field(gt=0, le=16.0)


class StepRequest(BaseModel):
    dt: float = Field(default=1.0, gt=0, le=10.0)


class OrderLineReq(BaseModel):
    sku: str
    quantity: int = Field(gt=0)


class SubmitOrderRequest(BaseModel):
    order_id: Optional[str] = None
    lines: list[OrderLineReq]
    priority: str = Priority.NORMAL.value
    prefer_zones: Optional[list[str]] = None
    due_in_s: Optional[float] = None


class ScenarioRequest(BaseModel):
    scenario: str
    seed: Optional[int] = None
    controller: Optional[str] = None
    auto_start: bool = True


class CommandRequest(BaseModel):
    command: str
    params: dict[str, Any] = Field(default_factory=dict)


class SafetyStopRequest(BaseModel):
    scope: str = "ALL"
    target: Optional[str] = None
    reason: str = "OPERATOR_SAFETY_STOP"


class SafetyClearRequest(BaseModel):
    stop_id: Optional[str] = None
    scope: Optional[str] = None
    target: Optional[str] = None
    reason: str = "HAZARD_CLEARED"


async def _publish(snap: dict) -> dict:
    await ws_manager.broadcast({"type": "snapshot", "data": snap})
    return snap


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "adapter": "python-live", "sim_time": runtime.sim.clock.now(), "running": runtime.running}


@app.get("/api/layout")
def get_layout() -> dict:
    return runtime.layout_payload()


@app.get("/api/snapshot")
def get_snapshot() -> dict:
    return runtime.snapshot()


@app.post("/api/sim/start")
async def start_sim() -> dict:
    return await _publish(runtime.start())


@app.post("/api/sim/pause")
async def pause_sim() -> dict:
    return await _publish(runtime.pause())


@app.post("/api/sim/resume")
async def resume_sim() -> dict:
    return await _publish(runtime.resume())


@app.post("/api/sim/reset")
async def reset_sim(req: ResetRequest) -> dict:
    snap = runtime.reset(seed=req.seed, controller=req.controller, layout=req.layout)
    await ws_manager.broadcast({"type": "layout", "data": runtime.layout_payload()})
    return await _publish(snap)


@app.post("/api/sim/step")
async def step_sim(req: StepRequest) -> dict:
    return await _publish(runtime.step(req.dt))


@app.post("/api/sim/speed")
async def speed_sim(req: SpeedRequest) -> dict:
    return await _publish(runtime.set_speed(req.speed))


@app.post("/api/sim/orders")
async def create_order(req: SubmitOrderRequest) -> dict:
    res = runtime.submit_order(
        req.order_id,
        [(l.sku, l.quantity) for l in req.lines],
        priority=req.priority,
        prefer_zones=req.prefer_zones,
        due_in_s=req.due_in_s,
    )
    await ws_manager.broadcast({"type": "snapshot", "data": res["snapshot"]})
    return res


@app.post("/api/sim/orders/random")
async def create_random_order() -> dict:
    res = runtime.submit_random_order()
    await ws_manager.broadcast({"type": "snapshot", "data": res["snapshot"]})
    return res


@app.post("/api/sim/orders/{order_id}/cancel")
async def cancel_order(order_id: str) -> dict:
    try:
        res = runtime.cancel_order(order_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await ws_manager.broadcast({"type": "snapshot", "data": res["snapshot"]})
    return res


@app.post("/api/sim/scenario")
async def run_scenario(req: ScenarioRequest) -> dict:
    try:
        snap = runtime.launch_scenario(req.scenario, seed=req.seed, controller=req.controller, auto_start=req.auto_start)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await ws_manager.broadcast({"type": "layout", "data": runtime.layout_payload()})
    return await _publish(snap)


@app.post("/api/sim/command")
async def run_command(req: CommandRequest) -> dict:
    try:
        res = runtime.command(req.command, req.params)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await ws_manager.broadcast({"type": "snapshot", "data": res["snapshot"]})
    return res


@app.post("/api/sim/safety-stop")
async def safety_stop(req: SafetyStopRequest) -> dict:
    res = runtime.command("SAFETY_STOP", {"scope": req.scope, "target": req.target, "reason": req.reason})
    await ws_manager.broadcast({"type": "snapshot", "data": res["snapshot"]})
    return res


@app.post("/api/sim/safety-clear")
async def safety_clear(req: SafetyClearRequest) -> dict:
    res = runtime.command("SAFETY_CLEAR", {
        "stop_id": req.stop_id,
        "scope": req.scope,
        "target": req.target,
        "reason": req.reason,
    })
    await ws_manager.broadcast({"type": "snapshot", "data": res["snapshot"]})
    return res


@app.websocket("/ws/sim")
async def sim_websocket(ws: WebSocket) -> None:
    await ws_manager.connect(ws)
    try:
        await ws.send_json({"type": "layout", "data": runtime.layout_payload()})
        await ws.send_json({"type": "snapshot", "data": runtime.snapshot()})
        while True:
            msg = await ws.receive_text()
            if msg == "snapshot":
                await ws.send_json({"type": "snapshot", "data": runtime.snapshot()})
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)
    except Exception:
        ws_manager.disconnect(ws)
