import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { PhysicsWorld, PLAYER_CENTER_TO_FEET } from '../src/engine/PhysicsWorld.ts';
import { readGlb } from './optimize-web-assets.mjs';

const assets = fileURLToPath(new URL('../public/assets/', import.meta.url));
const readJson = rel => JSON.parse(fs.readFileSync(path.join(assets, rel), 'utf8'));
const manifest = readJson('assets-manifest.json');
const fileEntries = [
  manifest.palette,
  { ...manifest.heightfield, bytes: manifest.heightfield.gridSize ** 2 * 2 },
  manifest.macroShell, ...manifest.tiles,
  { url: manifest.collider.glbUrl, bytes: manifest.collider.bytes },
  manifest.landmarks, manifest.contours, manifest.minimap,
  { url: manifest.minimap.fallbackUrl },
];
if (manifest.collider.snapshotUrl) {
  fileEntries.push({ url: manifest.collider.snapshotUrl, bytes: manifest.collider.snapshotBytes });
}
const landmarks = readJson(manifest.landmarks.url).landmarks;
const sourceLandmarks = new Map(readJson('landmarks.json').landmarks.map(lm => [lm.id, lm]));
const glbPath = path.join(assets, manifest.collider.glbUrl);
const physics = await PhysicsWorld.create();
const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
const bytes = fs.readFileSync(glbPath);
const { scene } = await loader.parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length), '');
const colliderTriangles = await physics.addStaticTrimeshesAsync(scene);
test.after(() => physics.dispose());

test('manifest files, declared byte counts, content hashes and asset directories', () => {
  for (const { url, bytes } of fileEntries) {
    const data = fs.readFileSync(path.join(assets, url));
    assert.ok(data.length, url);
    if (bytes !== undefined) assert.equal(data.length, bytes, url);
    const hash = /\.([0-9a-f]{8})\.[^.]+$/.exec(url)?.[1];
    if (hash) assert.equal(createHash('sha256').update(data).digest('hex').slice(0, 8), hash, url);
  }
  const directories = fs.readdirSync(assets, { recursive: true, withFileTypes: true })
    .filter(entry => entry.isDirectory())
    .map(entry => path.relative(assets, path.join(entry.parentPath, entry.name)).replaceAll('\\', '/'));
  assert.deepEqual(directories.sort(), ['colliders', 'optimized', 'optimized/tiles', 'zones']);
  console.log(`Verified ${fileEntries.length} manifest files and directories`);
});

test('macro shell triangle count and five independent water materials', () => {
  const { gltf } = readGlb(path.join(assets, manifest.macroShell.url));
  const triangles = gltf.meshes.flatMap(mesh => mesh.primitives)
    .reduce((sum, prim) => sum + gltf.accessors[prim.indices].count / 3, 0);
  assert.equal(triangles, manifest.macroShell.triangles);
  const water = gltf.nodes.filter(node => node.name?.startsWith('water_')).map(node => {
    const [primitive, ...extra] = gltf.meshes[node.mesh].primitives;
    assert.equal(extra.length, 0);
    assert.ok(!Object.hasOwn(primitive.attributes, '_MAT_ID'));
    return gltf.materials[primitive.material].name;
  });
  assert.deepEqual(water.sort(), [
    '46 · 逸仙湖水面', '心境湖水面', 'v31 · 兰溪湖水', '书香园 · 书香园池水', '泳池 · 日光水纹',
  ].sort());
});

test('optimized collision geometry uses only indexed positions', () => {
  const { gltf } = readGlb(glbPath);
  let triangles = 0;
  for (const mesh of gltf.meshes) {
    for (const prim of mesh.primitives) {
      assert.deepEqual(Object.keys(prim.attributes), ['POSITION']);
      assert.ok(Number.isInteger(prim.indices));
      triangles += gltf.accessors[prim.indices].count / 3;
    }
  }
  assert.equal(colliderTriangles, triangles);
});

test('every landmark has a ground walk position and standing clearance', () => {
  const ids = new Set();
  const problems = [];
  for (const landmark of landmarks) {
    assert.ok(!ids.has(landmark.id), landmark.id);
    ids.add(landmark.id);
    for (const key of ['position', 'camera_pos', 'camera_target', 'walk_pos']) {
      const value = landmark[key];
      assert.ok(value?.length === 3 && value.every(Number.isFinite), `${landmark.id} ${key}`);
    }
    assert.ok(fs.existsSync(path.join(assets, '..', landmark.zone_asset)), landmark.id);
    const [x, y, z] = landmark.walk_pos;
    assert.deepEqual(sourceLandmarks.get(landmark.id)?.walk_pos, landmark.walk_pos, landmark.id);
    const ground = physics.findSafeGround(x, z, y + 0.45);
    if (!ground || Math.hypot(x - ground.x, z - ground.z) > 0.01 || Math.abs(y - ground.y) > 0.25) {
      problems.push({ id: landmark.id, walk: landmark.walk_pos, ground });
    }
  }
  for (const [id, position, walk, zoneAsset] of [
    ['huanxia_pavilion', null, [-243.14, 0.96, -188.65], 'zone_02_campus_modern.glb'],
    ['jizhong_boat', [-214.45, 0.80, -103.60], [-214.45, 0.82, -103.60], 'academies_v50.glb'],
    ['physics_building', [-165.00, 0.45, -107.50], [-164.2622, 0.218, -117.5845], 'academies_v50.glb'],
  ]) {
    const landmark = sourceLandmarks.get(id);
    if (position) assert.deepEqual(landmark.position, position, id);
    assert.deepEqual(landmark.walk_pos, walk, id);
    assert.equal(landmark.zone_asset, `assets/zones/${zoneAsset}`, id);
  }
  assert.deepEqual(problems, []);
});

const dt = 1 / 60;
const speed = 4.4;

function walkFrom([x, y, z], run) {
  const { body, collider } = physics.createPlayerBody(x, y + PLAYER_CENTER_TO_FEET + 0.025, z);
  const controller = physics.createCharacterController();
  let grounded = false;
  let velocityY = 0;
  let minFeet = Infinity;

  function step(dx, dz) {
    velocityY = grounded ? -2 : Math.max(velocityY - 18 * dt, -40);
    controller.computeColliderMovement(collider, { x: dx, y: velocityY * dt, z: dz },
      undefined, undefined, other => other.handle !== collider.handle);
    const movement = controller.computedMovement();
    const p = body.translation();
    const next = { x: p.x + movement.x, y: p.y + movement.y, z: p.z + movement.z };
    body.setTranslation(next, true);
    body.setNextKinematicTranslation(next);
    grounded = controller.computedGrounded();
    if (grounded && velocityY < 0) velocityY = 0;
    physics.world.step();
    minFeet = Math.min(minFeet, next.y - PLAYER_CENTER_TO_FEET);
  }

  function push(dx, dz, frames) {
    for (let frame = 0; frame < frames; frame++) step(dx * speed * dt, dz * speed * dt);
    return body.translation();
  }

  function reach(tx, tz) {
    for (let frame = 0; frame < 480; frame++) {
      const point = body.translation();
      const dx = tx - point.x;
      const dz = tz - point.z;
      const distance = Math.hypot(dx, dz);
      if (distance < 0.08) return point;
      const stride = Math.min(speed * dt, distance);
      step(dx * stride / distance, dz * stride / distance);
    }
    assert.fail(`Could not reach [${tx}, ${tz}] from [${x}, ${y}, ${z}]: ${JSON.stringify(body.translation())}`);
  }

  try {
    push(0, 0, 12);
    run({ push, reach, minFeet: () => minFeet });
  } finally {
    physics.removeCharacterController(controller);
  }
}

function assertFeet(point, height) {
  assert.ok(Math.abs(point.y - PLAYER_CENTER_TO_FEET - height) < 0.10, JSON.stringify(point));
}

const boatHeading = -103 * Math.PI / 180;
const boatLocalX = Math.cos(boatHeading);
const boatLocalZ = Math.sin(boatHeading);
const boatPoint = (u, v = 0) => [-214.45 + u * boatLocalX - v * boatLocalZ,
  -103.60 + u * boatLocalZ + v * boatLocalX];

test('north shore to Jizhong boat deck and both gunwales', () => {
  const [x, z] = boatPoint(-13.4);
  const y = physics.raycastGroundY(x, z, 0.30);
  assert.ok(y !== null && y > -0.25);
  for (const side of [-1, 1]) {
    walkFrom([x, y, z], ({ reach, push, minFeet }) => {
      assertFeet(reach(-214.45, -103.60), 0.82);
      const end = push(-boatLocalZ * side, boatLocalX * side, 120);
      const drift = Math.hypot(end.x + 214.45, end.z + 103.60);
      assert.ok(drift > 0.6 && drift < 2.5, JSON.stringify(end));
      assertFeet(end, 0.82);
      assert.ok(minFeet() >= -0.18);
    });
  }
});

test('west road across the bridge to Huanxia Pavilion, with edge protection', () => {
  for (const side of [-1, 1]) {
    walkFrom([-251.4, 0.14, -188.65], ({ reach, push, minFeet }) => {
      assertFeet(reach(-243.14, -188.65), 0.96);
      const end = push(0, side, 150);
      const drift = Math.abs(end.z + 188.65);
      assert.ok(drift > 2.5 && drift < 5.1, JSON.stringify(end));
      assertFeet(end, 0.96);
      assert.ok(minFeet() >= 0);
    });
  }
});

test('main pool fence prevents walking below the water surface', () => {
  const x = -279.4;
  const z = -135;
  const y = physics.raycastGroundY(x, z, 1.8);
  assert.ok(y !== null && y > -0.124);
  walkFrom([x, y, z], ({ push, minFeet }) => {
    const end = push(-1, 0, 120);
    assert.ok(end.x > -280.55 && end.x < x - 0.25, JSON.stringify(end));
    assert.ok(minFeet() > -0.124);
  });
});

test('physics building north road and approach to entrance with solid facade', () => {
  const angle = 11 * Math.PI / 180;
  const point = (x, z) => [-165 + x * Math.cos(angle) - z * Math.sin(angle),
    -107.5 + x * Math.sin(angle) + z * Math.cos(angle)];
  const [x, z] = point(-5, -12.8);
  const y = physics.raycastGroundY(x, z, 1.0);
  assert.ok(y !== null && y > -0.6);
  walkFrom([x, y, z], ({ reach, push }) => {
    reach(...point(1.0, -12.8));
    reach(...point(-1.2, -11.4));
    assertFeet(reach(-164.2622, -117.5845), 0.218);
    const end = push(-Math.sin(angle), Math.cos(angle), 140);
    const localZ = -(end.x + 165) * Math.sin(angle) + (end.z + 107.5) * Math.cos(angle);
    assert.ok(localZ > -9.2 && localZ < -7.3, JSON.stringify(end));
  });
});
