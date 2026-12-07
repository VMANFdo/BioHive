import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import type { SimulationSnapshot, WarehouseLayout } from '../types/biohive';
import { createMoverModel, updateMoverVisualState, type MoverHandle } from './moverModels';
import { createContactShadowTexture } from './textures';
import { backendToWorld, buildWarehouseScene, type BuiltWarehouse } from './warehouseBuilder';

export type CameraPreset = 'isometric' | 'top' | 'zone-A' | 'zone-B' | 'zone-C' | 'zone-D' | 'pack';

const CAMERA_PRESETS: Record<CameraPreset, { pos: [number, number, number]; target: [number, number, number] }> = {
  isometric: { pos: [0, 44, 46], target: [0, 0, 0] },
  top: { pos: [0, 62, 0.1], target: [0, 0, 0] },
  'zone-A': { pos: [-22, 19, -2], target: [-20, 0, -16] },
  'zone-B': { pos: [20, 19, -2], target: [20, 0, -16] },
  'zone-C': { pos: [-22, 19, 32], target: [-20, 0, 16] },
  'zone-D': { pos: [20, 19, 32], target: [20, 0, 16] },
  pack: { pos: [-12, 16, 14], target: [-12, 0, 0] },
};

function detectSoftwareWebGL(): boolean {
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl2');
    if (!gl) return true;
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    const param = ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER;
    const gpu = String(gl.getParameter(param));
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    return /SwiftShader|llvmpipe|softpipe|Software|Basic Render/i.test(gpu);
  } catch {
    return true;
  }
}

export interface PickResult {
  pickType: 'resource' | 'rack' | 'aisle';
  id: string;
}

const _vTmp = new THREE.Vector3();

export class WarehouseSceneController {
  private container: HTMLElement;
  private renderer: THREE.WebGLRenderer;
  private scene: THREE.Scene;
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private isSoftwareGl: boolean;
  private clock = new THREE.Clock();
  private frameId = 0;
  private disposed = false;

  private builtWarehouse: BuiltWarehouse | null = null;
  private movers = new Map<string, MoverHandle>();
  private routeLinesGroup = new THREE.Group();
  private shadowTex: THREE.CanvasTexture;
  private nodeXY = new Map<string, [number, number]>();

  private selectedResourceId: string | null = null;
  private showAllRoutes = true;
  private followSelected = false;
  private cameraGoalPos: THREE.Vector3 | null = null;
  private cameraGoalTarget: THREE.Vector3 | null = null;

  private raycaster = new THREE.Raycaster();
  private mouse = new THREE.Vector2();
  private pointerDownPos = { x: 0, y: 0 };
  private onPick?: (pick: PickResult | null) => void;
  private onContextLost?: (lost: boolean) => void;

  private resizeObserver: ResizeObserver;

  constructor(
    container: HTMLElement,
    callbacks: {
      onPick?: (pick: PickResult | null) => void;
      onContextLost?: (lost: boolean) => void;
    }
  ) {
    this.container = container;
    this.onPick = callbacks.onPick;
    this.onContextLost = callbacks.onContextLost;
    this.isSoftwareGl = detectSoftwareWebGL();

    this.renderer = new THREE.WebGLRenderer({
      antialias: !this.isSoftwareGl,
      powerPreference: 'high-performance',
    });
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.1;
    this.renderer.setPixelRatio(this.isSoftwareGl ? 1 : Math.min(window.devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = !this.isSoftwareGl;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;

    const w = Math.max(1, container.clientWidth);
    const h = Math.max(1, container.clientHeight);
    this.renderer.setSize(w, h);
    container.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x0b1117);
    this.scene.fog = new THREE.FogExp2(0x0b1117, 0.0055);

    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    pmrem.dispose();

    this.camera = new THREE.PerspectiveCamera(44, w / h, 0.5, 320);
    this.camera.position.set(...CAMERA_PRESETS.isometric.pos);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = !this.isSoftwareGl;
    this.controls.dampingFactor = 0.07;
    this.controls.maxPolarAngle = Math.PI / 2.08;
    this.controls.minDistance = 8;
    this.controls.maxDistance = 120;
    this.controls.addEventListener('start', () => {
      this.cameraGoalPos = null;
      this.cameraGoalTarget = null;
      this.followSelected = false;
    });

    // 3-point studio lighting rig
    const hemi = new THREE.HemisphereLight(0x93c5fd, 0x1e293b, 0.85);
    this.scene.add(hemi);

    const key = new THREE.DirectionalLight(0xfff1d6, 1.55);
    key.position.set(28, 46, 26);
    key.castShadow = !this.isSoftwareGl;
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.camera.left = -45;
    key.shadow.camera.right = 45;
    key.shadow.camera.top = 35;
    key.shadow.camera.bottom = -35;
    key.shadow.camera.near = 5;
    key.shadow.camera.far = 120;
    key.shadow.bias = -0.0005;
    key.shadow.normalBias = 0.02;
    this.scene.add(key);

    const rim = new THREE.DirectionalLight(0x38bdf8, 0.5);
    rim.position.set(-34, 24, -30);
    this.scene.add(rim);

    this.scene.add(this.routeLinesGroup);
    this.shadowTex = createContactShadowTexture();
    this.raycaster.layers.set(1);

    this.renderer.domElement.addEventListener('pointerdown', this.handlePointerDown);
    this.renderer.domElement.addEventListener('pointerup', this.handlePointerUp);
    this.renderer.domElement.addEventListener('webglcontextlost', this.handleContextLost);
    this.renderer.domElement.addEventListener('webglcontextrestored', this.handleContextRestored);

    this.resizeObserver = new ResizeObserver(() => this.handleResize());
    this.resizeObserver.observe(container);

    if (!this.isSoftwareGl) {
      this.renderer.compile(this.scene, this.camera);
    }
    this.startLoop();
  }

  private handleContextLost = (e: Event): void => {
    e.preventDefault();
    this.onContextLost?.(true);
  };

  private handleContextRestored = (): void => {
    this.onContextLost?.(false);
  };

  private handlePointerDown = (e: PointerEvent): void => {
    this.pointerDownPos = { x: e.clientX, y: e.clientY };
  };

  private handlePointerUp = (e: PointerEvent): void => {
    const dx = e.clientX - this.pointerDownPos.x;
    const dy = e.clientY - this.pointerDownPos.y;
    if (dx * dx + dy * dy > 25) return; // drag orbit/pan, not click

    const rect = this.renderer.domElement.getBoundingClientRect();
    this.mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    this.mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.mouse, this.camera);

    const targets: THREE.Object3D[] = [];
    if (this.builtWarehouse) targets.push(...this.builtWarehouse.clickables);
    for (const m of this.movers.values()) targets.push(m.root);

    const hits = this.raycaster.intersectObjects(targets, true);
    if (hits.length > 0) {
      const ud = hits[0].object.userData as { pickType?: PickResult['pickType']; id?: string };
      if (ud.pickType && ud.id) {
        this.onPick?.({ pickType: ud.pickType, id: ud.id });
        return;
      }
    }
    this.onPick?.(null);
  };

  private handleResize(): void {
    if (this.disposed) return;
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }

  public setLayout(layout: WarehouseLayout): void {
    this.nodeXY.clear();
    for (const loc of layout.locations) {
      this.nodeXY.set(loc.location_id, [loc.x, loc.y]);
    }
    if (this.builtWarehouse) {
      this.scene.remove(this.builtWarehouse.group);
      this.builtWarehouse.dispose();
      this.builtWarehouse = null;
    }
    this.builtWarehouse = buildWarehouseScene(
      layout,
      this.renderer.capabilities.getMaxAnisotropy(),
      !this.isSoftwareGl
    );
    this.scene.add(this.builtWarehouse.group);
  }

  public setSelectedResource(workerId: string | null, follow = false): void {
    this.selectedResourceId = workerId;
    this.followSelected = follow && Boolean(workerId);
    for (const [wid, m] of this.movers.entries()) {
      m.selectionRing.visible = wid === workerId;
    }
  }

  public setShowRoutes(show: boolean): void {
    this.showAllRoutes = show;
    this.routeLinesGroup.visible = show;
  }

  public setCameraPreset(preset: CameraPreset): void {
    const cfg = CAMERA_PRESETS[preset];
    this.followSelected = false;
    this.cameraGoalPos = new THREE.Vector3(...cfg.pos);
    this.cameraGoalTarget = new THREE.Vector3(...cfg.target);
  }

  public applySnapshot(snap: SimulationSnapshot): void {
    // 1. Update resources
    const seen = new Set<string>();
    for (const r of snap.resources) {
      seen.add(r.worker_id);
      let handle = this.movers.get(r.worker_id);
      if (!handle) {
        handle = createMoverModel(r, this.shadowTex, !this.isSoftwareGl);
        backendToWorld(r.x, r.y, handle.root.position);
        handle.targetPos.copy(handle.root.position);
        this.movers.set(r.worker_id, handle);
        this.scene.add(handle.root);
      }

      backendToWorld(r.x, r.y, handle.targetPos);
      const dx = handle.targetPos.x - handle.root.position.x;
      const dz = handle.targetPos.z - handle.root.position.z;
      if (dx * dx + dz * dz > 0.0025) {
        handle.targetYaw = Math.atan2(dx, dz);
      }
      handle.selectionRing.visible = r.worker_id === this.selectedResourceId;
      updateMoverVisualState(handle, r);
    }

    for (const [wid, handle] of this.movers.entries()) {
      if (!seen.has(wid)) {
        this.scene.remove(handle.root);
        handle.dispose();
        this.movers.delete(wid);
      }
    }

    // 2. Update aisle floor states & hazard barriers
    if (this.builtWarehouse) {
      for (const a of snap.aisles) {
        const av = this.builtWarehouse.aisleVisuals.get(a.aisle_id);
        if (!av) continue;
        av.barrierGroup.visible = a.blocked || a.safety_stopped;
        if (a.blocked || a.safety_stopped) {
          av.stripMat.color.setHex(0x7f1d1d);
          av.stripMat.emissive.setHex(0xdc2626);
          av.stripMat.emissiveIntensity = 0.55;
        } else if (a.congested) {
          av.stripMat.color.setHex(0x78350f);
          av.stripMat.emissive.setHex(0xf59e0b);
          av.stripMat.emissiveIntensity = 0.45;
        } else if (a.reserved_by) {
          av.stripMat.color.setHex(0x0c4a6e);
          av.stripMat.emissive.setHex(0x0ea5e9);
          av.stripMat.emissiveIntensity = 0.35;
        } else {
          av.stripMat.color.setHex(a.narrow ? 0x334155 : 0x1e293b);
          av.stripMat.emissive.setHex(0x000000);
          av.stripMat.emissiveIntensity = 0.0;
        }
      }
    }

    // 3. Rebuild active route polylines
    this.rebuildRouteLines(snap);
  }

  private rebuildRouteLines(snap: SimulationSnapshot): void {
    while (this.routeLinesGroup.children.length > 0) {
      const child = this.routeLinesGroup.children[0] as THREE.Line;
      this.routeLinesGroup.remove(child);
      child.geometry.dispose();
      (child.material as THREE.Material).dispose();
    }
    if (!this.showAllRoutes && !this.selectedResourceId) return;

    for (const r of snap.resources) {
      if (r.path.length < 2) continue;
      const isSelected = r.worker_id === this.selectedResourceId;
      if (!this.showAllRoutes && !isSelected) continue;

      const pts: THREE.Vector3[] = [];
      pts.push(backendToWorld(r.x, r.y).setY(0.14));
      for (let i = 1; i < r.path.length; i++) {
        const xy = this.nodeXY.get(r.path[i]);
        if (xy) pts.push(backendToWorld(xy[0], xy[1]).setY(0.14));
      }
      if (pts.length < 2) continue;

      const geo = new THREE.BufferGeometry().setFromPoints(pts);
      const color = r.safety_stopped
        ? 0xdc2626
        : isSelected
          ? 0xf59e0b
          : r.resource_type === 'AMR'
            ? 0x0ea5e9
            : 0x34d399;
      const mat = new THREE.LineBasicMaterial({
        color,
        transparent: true,
        opacity: isSelected ? 0.95 : 0.48,
      });
      this.routeLinesGroup.add(new THREE.Line(geo, mat));
    }
  }

  private afterDraw(cb: () => void): void {
    const gl = this.renderer.getContext() as WebGL2RenderingContext;
    const sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
    gl.flush();
    const poll = () => {
      if (this.disposed) return;
      const state = sync && gl.getSyncParameter(sync, gl.SYNC_STATUS);
      if (state === gl.UNSIGNALED) {
        this.frameId = window.setTimeout(poll, 5);
      } else {
        if (sync) gl.deleteSync(sync);
        this.frameId = window.setTimeout(cb, 80);
      }
    };
    this.frameId = window.setTimeout(poll, 5);
  }

  private startLoop(): void {
    const tick = () => {
      if (this.disposed) return;
      const dt = Math.min(0.1, this.clock.getDelta());

      // Smoothly interpolate all movers toward latest authoritative backend snapshot positions
      for (const m of this.movers.values()) {
        m.root.position.x = THREE.MathUtils.damp(m.root.position.x, m.targetPos.x, 7.5, dt);
        m.root.position.z = THREE.MathUtils.damp(m.root.position.z, m.targetPos.z, 7.5, dt);

        let diff = m.targetYaw - m.currentYaw;
        while (diff > Math.PI) diff -= Math.PI * 2;
        while (diff < -Math.PI) diff += Math.PI * 2;
        m.currentYaw += diff * (1 - Math.exp(-10 * dt));
        m.bodyGroup.rotation.y = m.currentYaw;
      }

      if (this.followSelected && this.selectedResourceId) {
        const m = this.movers.get(this.selectedResourceId);
        if (m) {
          _vTmp.copy(m.root.position);
          this.controls.target.x = THREE.MathUtils.damp(this.controls.target.x, _vTmp.x, 6, dt);
          this.controls.target.z = THREE.MathUtils.damp(this.controls.target.z, _vTmp.z, 6, dt);
        }
      } else if (this.cameraGoalPos && this.cameraGoalTarget) {
        this.camera.position.x = THREE.MathUtils.damp(this.camera.position.x, this.cameraGoalPos.x, 6, dt);
        this.camera.position.y = THREE.MathUtils.damp(this.camera.position.y, this.cameraGoalPos.y, 6, dt);
        this.camera.position.z = THREE.MathUtils.damp(this.camera.position.z, this.cameraGoalPos.z, 6, dt);
        this.controls.target.x = THREE.MathUtils.damp(this.controls.target.x, this.cameraGoalTarget.x, 6, dt);
        this.controls.target.y = THREE.MathUtils.damp(this.controls.target.y, this.cameraGoalTarget.y, 6, dt);
        this.controls.target.z = THREE.MathUtils.damp(this.controls.target.z, this.cameraGoalTarget.z, 6, dt);

        if (this.camera.position.distanceToSquared(this.cameraGoalPos) < 0.04) {
          this.cameraGoalPos = null;
          this.cameraGoalTarget = null;
        }
      }

      this.controls.update();
      this.renderer.render(this.scene, this.camera);

      if (this.isSoftwareGl) {
        this.afterDraw(tick);
      } else {
        this.frameId = requestAnimationFrame(tick);
      }
    };

    if (this.isSoftwareGl) {
      this.afterDraw(tick);
    } else {
      this.frameId = requestAnimationFrame(tick);
    }
  }

  public dispose(): void {
    this.disposed = true;
    cancelAnimationFrame(this.frameId);
    clearTimeout(this.frameId);
    this.resizeObserver.disconnect();
    this.renderer.domElement.removeEventListener('pointerdown', this.handlePointerDown);
    this.renderer.domElement.removeEventListener('pointerup', this.handlePointerUp);
    this.renderer.domElement.removeEventListener('webglcontextlost', this.handleContextLost);
    this.renderer.domElement.removeEventListener('webglcontextrestored', this.handleContextRestored);

    for (const m of this.movers.values()) m.dispose();
    this.movers.clear();
    if (this.builtWarehouse) this.builtWarehouse.dispose();
    this.shadowTex.dispose();
    this.controls.dispose();
    this.renderer.dispose();
    if (this.renderer.domElement.parentElement === this.container) {
      this.container.removeChild(this.renderer.domElement);
    }
  }
}
