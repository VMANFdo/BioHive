import * as THREE from 'three';
import type { ResourceSnapshot, ZoneId } from '../types/biohive';
import { createLabelSprite } from './textures';

const ZONE_VEST_HEX: Record<ZoneId, number> = {
  A: 0x0284c7,
  B: 0x059669,
  C: 0xd97706,
  D: 0x6366f1,
};

export interface MoverHandle {
  workerId: string;
  resourceType: 'HUMAN' | 'AMR';
  root: THREE.Group;
  bodyGroup: THREE.Group;
  ledMat: THREE.MeshStandardMaterial;
  toteMesh: THREE.Mesh;
  selectionRing: THREE.Mesh;
  labelSprite: THREE.Sprite;
  targetPos: THREE.Vector3;
  targetYaw: number;
  currentYaw: number;
  dispose: () => void;
}

export function createMoverModel(
  res: ResourceSnapshot,
  shadowTex: THREE.CanvasTexture,
  shadowsEnabled: boolean
): MoverHandle {
  const root = new THREE.Group();
  const bodyGroup = new THREE.Group();
  root.add(bodyGroup);

  const geos: THREE.BufferGeometry[] = [];
  const mats: THREE.Material[] = [];
  const trackG = <T extends THREE.BufferGeometry>(g: T): T => {
    geos.push(g);
    return g;
  };
  const trackM = <T extends THREE.Material>(m: T): T => {
    mats.push(m);
    return m;
  };

  // Contact shadow disc grounded at y = 0.02
  const shadowMat = trackM(
    new THREE.MeshBasicMaterial({
      map: shadowTex,
      transparent: true,
      depthWrite: false,
      opacity: 0.55,
    })
  );
  const shadowDisc = new THREE.Mesh(trackG(new THREE.PlaneGeometry(1.45, 1.45)), shadowMat);
  shadowDisc.rotation.x = -Math.PI / 2;
  shadowDisc.position.y = 0.02;
  root.add(shadowDisc);

  // Selection ring on floor
  const selMat = trackM(
    new THREE.MeshBasicMaterial({
      color: 0xf59e0b,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.9,
    })
  );
  const selectionRing = new THREE.Mesh(trackG(new THREE.RingGeometry(0.68, 0.85, 28)), selMat);
  selectionRing.rotation.x = -Math.PI / 2;
  selectionRing.position.y = 0.04;
  selectionRing.visible = false;
  root.add(selectionRing);

  const ledMat = trackM(
    new THREE.MeshStandardMaterial({
      color: 0x22c55e,
      emissive: 0x16a34a,
      emissiveIntensity: 0.85,
      roughness: 0.25,
    })
  );

  let toteMesh: THREE.Mesh;

  if (res.resource_type === 'AMR') {
    // 7-part procedural AMR chassis
    const chassis = new THREE.Mesh(
      trackG(new THREE.BoxGeometry(0.95, 0.24, 1.15)),
      trackM(new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.35, metalness: 0.72 }))
    );
    chassis.position.y = 0.18;
    chassis.castShadow = shadowsEnabled;
    bodyGroup.add(chassis);

    const deck = new THREE.Mesh(
      trackG(new THREE.BoxGeometry(0.84, 0.06, 1.02)),
      trackM(new THREE.MeshStandardMaterial({ color: 0x0ea5e9, roughness: 0.3, metalness: 0.5 }))
    );
    deck.position.y = 0.33;
    bodyGroup.add(deck);

    // 4 drive wheels
    const wheelGeo = trackG(new THREE.CylinderGeometry(0.11, 0.11, 0.08, 14));
    const wheelMat = trackM(new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.8, metalness: 0.2 }));
    for (const [wx, wz] of [
      [-0.48, -0.36],
      [0.48, -0.36],
      [-0.48, 0.36],
      [0.48, 0.36],
    ]) {
      const w = new THREE.Mesh(wheelGeo, wheelMat);
      w.rotation.z = Math.PI / 2;
      w.position.set(wx, 0.11, wz);
      bodyGroup.add(w);
    }

    // LiDAR turret dome on front
    const lidar = new THREE.Mesh(
      trackG(new THREE.CylinderGeometry(0.13, 0.15, 0.14, 16)),
      trackM(new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.15, metalness: 0.9 }))
    );
    lidar.position.set(0, 0.43, 0.38);
    bodyGroup.add(lidar);

    // Front status LED bar
    const ledBar = new THREE.Mesh(trackG(new THREE.BoxGeometry(0.72, 0.06, 0.07)), ledMat);
    ledBar.position.set(0, 0.24, 0.58);
    bodyGroup.add(ledBar);

    // Carried pick tote
    toteMesh = new THREE.Mesh(
      trackG(new THREE.BoxGeometry(0.58, 0.34, 0.62)),
      trackM(new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.55, metalness: 0.1 }))
    );
    toteMesh.position.set(0, 0.53, -0.08);
    toteMesh.castShadow = shadowsEnabled;
    toteMesh.visible = false;
    bodyGroup.add(toteMesh);
  } else {
    // 8-part articulated human worker silhouette
    const vestColor = ZONE_VEST_HEX[res.home_zone];
    const legGeo = trackG(new THREE.CylinderGeometry(0.085, 0.075, 0.68, 10));
    const legMat = trackM(new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.85 }));
    for (const lx of [-0.12, 0.12]) {
      const leg = new THREE.Mesh(legGeo, legMat);
      leg.position.set(lx, 0.34, 0);
      leg.castShadow = shadowsEnabled;
      bodyGroup.add(leg);
    }

    // Safety vest torso
    const torso = new THREE.Mesh(
      trackG(new THREE.BoxGeometry(0.42, 0.58, 0.26)),
      trackM(new THREE.MeshStandardMaterial({ color: vestColor, roughness: 0.65, metalness: 0.05 }))
    );
    torso.position.set(0, 0.96, 0);
    torso.castShadow = shadowsEnabled;
    bodyGroup.add(torso);

    // High-vis shoulder stripe
    const stripe = new THREE.Mesh(
      trackG(new THREE.BoxGeometry(0.44, 0.1, 0.28)),
      trackM(new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.4 }))
    );
    stripe.position.set(0, 0.92, 0);
    bodyGroup.add(stripe);

    // Head + helmet
    const head = new THREE.Mesh(
      trackG(new THREE.SphereGeometry(0.15, 14, 12)),
      trackM(new THREE.MeshStandardMaterial({ color: 0xe2c7b0, roughness: 0.7 }))
    );
    head.position.set(0, 1.42, 0);
    head.castShadow = shadowsEnabled;
    bodyGroup.add(head);

    const helmet = new THREE.Mesh(
      trackG(new THREE.SphereGeometry(0.165, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.55)),
      trackM(new THREE.MeshStandardMaterial({ color: 0xf8fafc, roughness: 0.3, metalness: 0.2 }))
    );
    helmet.position.set(0, 1.44, 0);
    bodyGroup.add(helmet);

    // Status beacon collar
    const collar = new THREE.Mesh(trackG(new THREE.TorusGeometry(0.2, 0.035, 8, 18)), ledMat);
    collar.rotation.x = Math.PI / 2;
    collar.position.set(0, 1.26, 0);
    bodyGroup.add(collar);

    // Hand-carried pick tote
    toteMesh = new THREE.Mesh(
      trackG(new THREE.BoxGeometry(0.42, 0.26, 0.36)),
      trackM(new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.5, metalness: 0.1 }))
    );
    toteMesh.position.set(0, 0.85, 0.3);
    toteMesh.visible = false;
    bodyGroup.add(toteMesh);
  }

  // Clickable proxy box on layer 1
  const hitProxy = new THREE.Mesh(
    trackG(new THREE.BoxGeometry(1.1, 1.8, 1.1)),
    trackM(new THREE.MeshBasicMaterial({ visible: false }))
  );
  hitProxy.position.y = 0.9;
  hitProxy.userData = { pickType: 'resource', id: res.worker_id };
  hitProxy.layers.set(1);
  root.add(hitProxy);

  const accent = res.resource_type === 'AMR' ? '#0ea5e9' : '#e2e8f0';
  const labelSprite = createLabelSprite(res.worker_id, res.resource_type, accent, 0.78);
  labelSprite.position.set(0, res.resource_type === 'AMR' ? 1.25 : 2.15, 0);
  root.add(labelSprite);

  return {
    workerId: res.worker_id,
    resourceType: res.resource_type,
    root,
    bodyGroup,
    ledMat,
    toteMesh,
    selectionRing,
    labelSprite,
    targetPos: new THREE.Vector3(),
    targetYaw: 0,
    currentYaw: 0,
    dispose: () => {
      geos.forEach((g) => g.dispose());
      mats.forEach((m) => m.dispose());
      if (labelSprite.material.map) labelSprite.material.map.dispose();
      labelSprite.material.dispose();
    },
  };
}

export function updateMoverVisualState(handle: MoverHandle, res: ResourceSnapshot): void {
  handle.toteMesh.visible = Boolean(res.active_task_id && (res.phase === 'PICK' || res.phase === 'RETURN'));

  if (res.safety_stopped) {
    handle.ledMat.color.setHex(0xdc2626);
    handle.ledMat.emissive.setHex(0xef4444);
    handle.ledMat.emissiveIntensity = 1.4;
  } else if (!res.alive || res.status === 'UNAVAILABLE' || res.status === 'OFFLINE') {
    handle.ledMat.color.setHex(0x64748b);
    handle.ledMat.emissive.setHex(0x1e293b);
    handle.ledMat.emissiveIntensity = 0.2;
  } else if (res.yielding) {
    handle.ledMat.color.setHex(0xf59e0b);
    handle.ledMat.emissive.setHex(0xd97706);
    handle.ledMat.emissiveIntensity = 1.2;
  } else if (res.phase === 'PICK' || res.status === 'IN_PROGRESS') {
    handle.ledMat.color.setHex(0x38bdf8);
    handle.ledMat.emissive.setHex(0x0284c7);
    handle.ledMat.emissiveIntensity = 1.0;
  } else if (res.active_task_id) {
    handle.ledMat.color.setHex(0xfbbf24);
    handle.ledMat.emissive.setHex(0xd97706);
    handle.ledMat.emissiveIntensity = 0.85;
  } else {
    handle.ledMat.color.setHex(0x22c55e);
    handle.ledMat.emissive.setHex(0x16a34a);
    handle.ledMat.emissiveIntensity = 0.7;
  }
}
