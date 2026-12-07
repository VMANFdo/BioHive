import * as THREE from 'three';
import type { WarehouseLayout, ZoneId } from '../types/biohive';
import { createFloorGridTexture, createLabelSprite } from './textures';

export const WORLD_OFFSET_X = 32;
export const WORLD_OFFSET_Z = 20;

export function backendToWorld(x: number, y: number, out = new THREE.Vector3()): THREE.Vector3 {
  return out.set(x - WORLD_OFFSET_X, 0, y - WORLD_OFFSET_Z);
}

const ZONE_PAD_COLORS: Record<ZoneId, number> = {
  A: 0x162436,
  B: 0x152724,
  C: 0x262118,
  D: 0x1c1e33,
};

const ZONE_ACCENT_HEX: Record<ZoneId, string> = {
  A: '#38bdf8',
  B: '#34d399',
  C: '#f59e0b',
  D: '#818cf8',
};

export interface AisleVisualHandle {
  aisleId: string;
  stripMesh: THREE.Mesh;
  stripMat: THREE.MeshStandardMaterial;
  barrierGroup: THREE.Group;
}

export interface BuiltWarehouse {
  group: THREE.Group;
  aisleVisuals: Map<string, AisleVisualHandle>;
  clickables: THREE.Object3D[];
  dispose: () => void;
}

export function buildWarehouseScene(
  layout: WarehouseLayout,
  maxAnisotropy: number,
  shadowsEnabled: boolean
): BuiltWarehouse {
  const group = new THREE.Group();
  const geometries: THREE.BufferGeometry[] = [];
  const materials: THREE.Material[] = [];
  const textures: THREE.Texture[] = [];
  const clickables: THREE.Object3D[] = [];
  const aisleVisuals = new Map<string, AisleVisualHandle>();

  const trackGeo = <T extends THREE.BufferGeometry>(g: T): T => {
    geometries.push(g);
    return g;
  };
  const trackMat = <T extends THREE.Material>(m: T): T => {
    materials.push(m);
    return m;
  };

  // 1. Concrete Floor Slab
  const floorTex = createFloorGridTexture(maxAnisotropy);
  textures.push(floorTex);
  const floorGeo = trackGeo(new THREE.PlaneGeometry(110, 80));
  const floorMat = trackMat(
    new THREE.MeshStandardMaterial({
      map: floorTex,
      roughness: 0.88,
      metalness: 0.08,
    })
  );
  const floor = new THREE.Mesh(floorGeo, floorMat);
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(0, -0.02, 0);
  floor.receiveShadow = shadowsEnabled;
  group.add(floor);

  // 2. Four Zone Floor Pads (A, B, C, D)
  const zoneCenters: Record<ZoneId, [number, number, number, number]> = {
    A: [12, 4, 30, 14],
    B: [52, 4, 30, 14],
    C: [12, 36, 30, 14],
    D: [52, 36, 30, 14],
  };

  for (const zid of ['A', 'B', 'C', 'D'] as ZoneId[]) {
    const [cx, cy, w, d] = zoneCenters[zid];
    const p = backendToWorld(cx, cy);
    const padGeo = trackGeo(new THREE.BoxGeometry(w, 0.04, d));
    const padMat = trackMat(
      new THREE.MeshStandardMaterial({
        color: ZONE_PAD_COLORS[zid],
        roughness: 0.82,
        metalness: 0.12,
        polygonOffset: true,
        polygonOffsetFactor: -1,
      })
    );
    const pad = new THREE.Mesh(padGeo, padMat);
    pad.position.set(p.x, 0.0, p.z);
    pad.receiveShadow = shadowsEnabled;
    group.add(pad);

    // Subtle zone border outline
    const edges = trackGeo(new THREE.EdgesGeometry(padGeo));
    const lineMat = trackMat(
      new THREE.LineBasicMaterial({ color: ZONE_ACCENT_HEX[zid], transparent: true, opacity: 0.4 })
    );
    const border = new THREE.LineSegments(edges, lineMat);
    border.position.copy(pad.position);
    border.position.y = 0.025;
    group.add(border);
  }

  // 3. Graph Edges (floor transport guide lanes)
  const locMap = new Map(layout.locations.map((l) => [l.location_id, l]));
  const seenEdges = new Set<string>();
  const edgePts: number[] = [];
  const loopEdgePts: number[] = [];

  for (const edge of layout.edges) {
    const a = locMap.get(edge.from_node);
    const b = locMap.get(edge.to_node);
    if (!a || !b) continue;
    const key = [edge.from_node, edge.to_node].sort().join('--');
    if (seenEdges.has(key) && !edge.one_way) continue;
    seenEdges.add(key);

    const p1 = backendToWorld(a.x, a.y);
    const p2 = backendToWorld(b.x, b.y);
    const isCrossAisle = a.type === 'AISLE' && b.type === 'AISLE';
    const target = isCrossAisle ? loopEdgePts : edgePts;
    target.push(p1.x, 0.035, p1.z, p2.x, 0.035, p2.z);
  }

  if (edgePts.length > 0) {
    const g = trackGeo(new THREE.BufferGeometry());
    g.setAttribute('position', new THREE.Float32BufferAttribute(edgePts, 3));
    const m = trackMat(new THREE.LineBasicMaterial({ color: 0x334155, transparent: true, opacity: 0.75 }));
    group.add(new THREE.LineSegments(g, m));
  }
  if (loopEdgePts.length > 0) {
    const g = trackGeo(new THREE.BufferGeometry());
    g.setAttribute('position', new THREE.Float32BufferAttribute(loopEdgePts, 3));
    const m = trackMat(new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.65 }));
    group.add(new THREE.LineSegments(g, m));
  }

  // 4. Central Packing / Staging / Quarantine Station (PACK-01)
  const packLoc = locMap.get('PACK-01');
  if (packLoc) {
    const pp = backendToWorld(packLoc.x, packLoc.y);
    const packGroup = new THREE.Group();
    packGroup.position.set(pp.x, 0, pp.z);

    // Raised staging deck
    const deck = new THREE.Mesh(
      trackGeo(new THREE.BoxGeometry(6.8, 0.14, 5.2)),
      trackMat(new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.6, metalness: 0.35 }))
    );
    deck.position.y = 0.07;
    deck.receiveShadow = shadowsEnabled;
    packGroup.add(deck);

    // Conveyor bench & roller top
    const bench = new THREE.Mesh(
      trackGeo(new THREE.BoxGeometry(4.2, 0.65, 1.3)),
      trackMat(new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.45, metalness: 0.65 }))
    );
    bench.position.set(0, 0.46, -0.8);
    bench.castShadow = shadowsEnabled;
    packGroup.add(bench);

    const rollerMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x94a3b8, roughness: 0.25, metalness: 0.85 }));
    const rollerGeo = trackGeo(new THREE.CylinderGeometry(0.08, 0.08, 1.1, 10));
    for (let i = -3; i <= 3; i++) {
      const roller = new THREE.Mesh(rollerGeo, rollerMat);
      roller.rotation.x = Math.PI / 2;
      roller.position.set(i * 0.55, 0.82, -0.8);
      packGroup.add(roller);
    }

    // Overhead scanner gantry arch
    const gantryMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.35, metalness: 0.6 }));
    const postGeo = trackGeo(new THREE.BoxGeometry(0.16, 2.2, 0.16));
    for (const sx of [-1.8, 1.8]) {
      const post = new THREE.Mesh(postGeo, gantryMat);
      post.position.set(sx, 1.1, -0.8);
      post.castShadow = shadowsEnabled;
      packGroup.add(post);
    }
    const beam = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(3.8, 0.18, 0.22)), gantryMat);
    beam.position.set(0, 2.2, -0.8);
    packGroup.add(beam);

    // Quarantine & staging pallets
    const palletMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.7, metalness: 0.2 }));
    for (const [px, pz] of [
      [-1.7, 1.2],
      [0.0, 1.2],
      [1.7, 1.2],
    ]) {
      const pal = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(1.1, 0.16, 1.1)), palletMat);
      pal.position.set(px, 0.22, pz);
      packGroup.add(pal);
    }

    const packLabel = createLabelSprite('PACK-01', 'STAGING · QUAR', '#f59e0b', 1.15);
    packLabel.position.set(0, 3.1, 0);
    packGroup.add(packLabel);
    group.add(packGroup);
  }

  // 5. Zone Hubs & Charging Pads (A-HUB..D-HUB)
  for (const zid of ['A', 'B', 'C', 'D'] as ZoneId[]) {
    const hub = locMap.get(`${zid}-HUB`);
    if (!hub) continue;
    const hp = backendToWorld(hub.x, hub.y);
    const hubGroup = new THREE.Group();
    hubGroup.position.set(hp.x, 0, hp.z);

    const pad = new THREE.Mesh(
      trackGeo(new THREE.CylinderGeometry(2.2, 2.35, 0.12, 24)),
      trackMat(new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.55, metalness: 0.4 }))
    );
    pad.position.y = 0.06;
    pad.receiveShadow = shadowsEnabled;
    hubGroup.add(pad);

    const ring = new THREE.Mesh(
      trackGeo(new THREE.RingGeometry(1.75, 1.98, 28)),
      trackMat(new THREE.MeshBasicMaterial({ color: ZONE_ACCENT_HEX[zid], side: THREE.DoubleSide }))
    );
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.13;
    hubGroup.add(ring);

    // AMR charging pedestal next to hub
    const chgBase = new THREE.Mesh(
      trackGeo(new THREE.BoxGeometry(0.65, 1.15, 0.35)),
      trackMat(new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.4, metalness: 0.7 }))
    );
    chgBase.position.set(-1.6, 0.58, -1.2);
    chgBase.castShadow = shadowsEnabled;
    hubGroup.add(chgBase);

    const chgLed = new THREE.Mesh(
      trackGeo(new THREE.BoxGeometry(0.42, 0.14, 0.38)),
      trackMat(new THREE.MeshStandardMaterial({ color: 0x0ea5e9, emissive: 0x0284c7, emissiveIntensity: 0.8 }))
    );
    chgLed.position.set(-1.6, 1.0, -1.2);
    hubGroup.add(chgLed);

    const hubLabel = createLabelSprite(`Zone ${zid}`, `${zid}-HUB · ${zid}-CHG`, ZONE_ACCENT_HEX[zid], 1.05);
    hubLabel.position.set(0, 2.5, 0);
    hubGroup.add(hubLabel);

    group.add(hubGroup);
  }

  // 6. Aisles (status floor strips + narrow markers + safety barriers)
  const coneGeo = trackGeo(new THREE.ConeGeometry(0.22, 0.55, 10));
  const coneMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xef4444, emissive: 0x991b1b, emissiveIntensity: 0.6, roughness: 0.4 }));
  const barGeo = trackGeo(new THREE.BoxGeometry(2.4, 0.12, 0.12));
  const barMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.35, metalness: 0.3 }));

  for (const loc of layout.locations) {
    if (loc.type !== 'AISLE') continue;
    const ap = backendToWorld(loc.x, loc.y);
    const isNarrow = loc.location_id.endsWith('-04');

    const stripMat = trackMat(
      new THREE.MeshStandardMaterial({
        color: isNarrow ? 0x334155 : 0x1e293b,
        emissive: 0x000000,
        emissiveIntensity: 0.0,
        roughness: 0.7,
        metalness: 0.2,
      })
    );
    const strip = new THREE.Mesh(trackGeo(new THREE.BoxGeometry(isNarrow ? 1.5 : 2.2, 0.04, 4.6)), stripMat);
    strip.position.set(ap.x, 0.025, ap.z + (loc.zone_id === 'A' || loc.zone_id === 'B' ? 1.5 : 1.5));
    strip.receiveShadow = shadowsEnabled;
    strip.userData = { pickType: 'aisle', id: loc.location_id };
    strip.layers.enable(1);
    clickables.push(strip);
    group.add(strip);

    // Hazard barrier group (toggled visible when blocked / safety stopped)
    const barrierGroup = new THREE.Group();
    barrierGroup.position.set(ap.x, 0, ap.z);
    for (const sx of [-0.8, 0.8]) {
      const cone = new THREE.Mesh(coneGeo, coneMat);
      cone.position.set(sx, 0.28, 0);
      barrierGroup.add(cone);
    }
    const bar = new THREE.Mesh(barGeo, barMat);
    bar.position.set(0, 0.45, 0);
    barrierGroup.add(bar);
    barrierGroup.visible = false;
    group.add(barrierGroup);

    aisleVisuals.set(loc.location_id, {
      aisleId: loc.location_id,
      stripMesh: strip,
      stripMat,
      barrierGroup,
    });
  }

  // 7. 48 Multi-Part Storage Racks (Instanced uprights, beams, and SKU totes)
  const racks = layout.locations.filter((l) => l.type === 'RACK');
  const rackCount = racks.length;

  const uprightGeo = trackGeo(new THREE.BoxGeometry(0.1, 2.7, 0.1));
  const uprightMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x3b82f6, roughness: 0.45, metalness: 0.65 }));
  const beamGeo = trackGeo(new THREE.BoxGeometry(1.75, 0.08, 0.85));
  const beamMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xd97706, roughness: 0.5, metalness: 0.4 }));
  const toteGeo = trackGeo(new THREE.BoxGeometry(0.55, 0.38, 0.55));
  const toteMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.6, metalness: 0.1 }));

  const uprightInst = new THREE.InstancedMesh(uprightGeo, uprightMat, rackCount * 4);
  const beamInst = new THREE.InstancedMesh(beamGeo, beamMat, rackCount * 3);
  const toteInst = new THREE.InstancedMesh(toteGeo, toteMat, rackCount * 4);
  uprightInst.castShadow = shadowsEnabled;
  beamInst.castShadow = shadowsEnabled;
  toteInst.castShadow = shadowsEnabled;

  const dummy = new THREE.Object3D();
  const invSet = new Set(layout.inventory.map((i) => i.location_id));
  const color = new THREE.Color();
  let uIdx = 0;
  let bIdx = 0;
  let tIdx = 0;

  const clickProxyGeo = trackGeo(new THREE.BoxGeometry(1.8, 2.6, 0.9));
  const clickProxyMat = trackMat(new THREE.MeshBasicMaterial({ visible: false }));

  for (const rack of racks) {
    const rp = backendToWorld(rack.x, rack.y);
    const hasStock = invSet.has(rack.location_id);

    // 4 steel uprights
    for (const [ox, oz] of [
      [-0.82, -0.38],
      [0.82, -0.38],
      [-0.82, 0.38],
      [0.82, 0.38],
    ]) {
      dummy.position.set(rp.x + ox, 1.35, rp.z + oz);
      dummy.rotation.set(0, 0, 0);
      dummy.scale.set(1, 1, 1);
      dummy.updateMatrix();
      uprightInst.setMatrixAt(uIdx++, dummy.matrix);
    }

    // 3 shelf beam levels
    for (const sy of [0.35, 1.25, 2.15]) {
      dummy.position.set(rp.x, sy, rp.z);
      dummy.updateMatrix();
      beamInst.setMatrixAt(bIdx++, dummy.matrix);
    }

    // 4 SKU pallets/totes per rack
    const toteSlots: Array<[number, number, number]> = [
      [-0.4, 0.58, 0],
      [0.4, 0.58, 0],
      [-0.4, 1.48, 0],
      [0.4, 2.38, 0],
    ];
    for (let k = 0; k < toteSlots.length; k++) {
      const [tx, ty, tz] = toteSlots[k];
      dummy.position.set(rp.x + tx, ty, rp.z + tz);
      dummy.scale.set(hasStock ? 1 : 0.72, hasStock ? 1 : 0.72, hasStock ? 1 : 0.72);
      dummy.updateMatrix();
      toteInst.setMatrixAt(tIdx, dummy.matrix);
      color.setHex(hasStock ? (k % 2 === 0 ? 0x60a5fa : 0xfbbf24) : 0x475569);
      toteInst.setColorAt(tIdx, color);
      tIdx++;
    }

    // Clickable invisible raycast proxy on layer 1
    const proxy = new THREE.Mesh(clickProxyGeo, clickProxyMat);
    proxy.position.set(rp.x, 1.3, rp.z);
    proxy.userData = { pickType: 'rack', id: rack.location_id };
    proxy.layers.set(1);
    clickables.push(proxy);
    group.add(proxy);
  }

  uprightInst.instanceMatrix.needsUpdate = true;
  beamInst.instanceMatrix.needsUpdate = true;
  toteInst.instanceMatrix.needsUpdate = true;
  if (toteInst.instanceColor) toteInst.instanceColor.needsUpdate = true;
  uprightInst.computeBoundingSphere();
  beamInst.computeBoundingSphere();
  toteInst.computeBoundingSphere();

  group.add(uprightInst, beamInst, toteInst);

  return {
    group,
    aisleVisuals,
    clickables,
    dispose: () => {
      geometries.forEach((g) => g.dispose());
      materials.forEach((m) => m.dispose());
      textures.forEach((t) => t.dispose());
    },
  };
}
