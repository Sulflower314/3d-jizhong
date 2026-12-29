/**
 * P3 foliage source update. Run from any directory with Node.js:
 *   node web_app/scripts/upgrade-feature-foliage.mjs [--check]
 * Only the foliage source GLB is written. Draco is loaded from the repository.
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const publicDir = path.join(scriptDir, '../public');
const target = path.join(publicDir, 'assets/zones/zone_03_foliage.glb');
const DRACO = 'KHR_draco_mesh_compression';
const PREFIX = 'P3 Feature Foliage / ';
const BARK_DARK = '594132';
const BARK_LIGHT = '927558';
const GREEN_DARK = '4a7c43';
const GREEN_MID = '609047';
const GREEN_LIGHT = '7da74f';

// World X, ground Y, Z. Plaza bases follow the paving and its raised center strip.
const plazaZ = [-71.11, -68.31, -65.51, -62.71, -59.91, -57.11, -54.31];
const palms = [
  ...[-228.34, -203.14].flatMap((x, side) =>
    plazaZ.map((z, i) => [x, [.09, .12, .12, side ? .25 : .23, .12, .12, .09][i], z])),
  [-235, -.17, -108], [-225, -.17, -102], [-209, .13, -100.6],
  [-198.8, -.18, -114], [-196, -.19, -131.9], [-186.5, -.19, -176],
];
// Last coordinate is the direction in which the crown leans (radians in XZ).
const willows = [
  [-231, -.17, -105.4, -1.3], [-223, -.17, -103.9, -1.9],
  [-204, -.17, -107.6, -2.2], [-199, -.18, -122, 3.05],
  [-249, .12, -181, .12], [-248, -.17, -197.5, .22], [-242, -.16, -204, .85],
  [-192, -.19, -154, 3.05], [-190, -.19, -166, 3.19], [-190, -.16, -189, 3.15],
];

// One measured disk per whole tree. A cut crossing any triangle is an error.
// [world X, Z, radius, expected face count]
const oldTrees = new Map([
  ['Foliage_凤凰木_-1_0_0', [[-148.19, -107.11, 3.76, 152]]],
  ['Foliage_凤凰木_-2_1_0', [[-194.79, -155.40, 5.02, 154]]],
  ['Foliage_小叶榕_-2_0_0', [[-213.12, -48.60, 3.29, 154]]],
  ['Foliage_木棉_-1_0_0', [[-140.21, -98.28, 3.22, 154]]],
  ['Foliage_木棉_-2_0_0', [[-177, -99.29, 3.24, 154]]],
  ['Foliage_黄槐_-2_0_0', [[-174.08, -115.52, 4.09, 154]]],
  ['Foliage_榕荫_-2_0_0', [
    [-156.08, -115.84, 3.66, 154], [-166.11, -106.73, 4.10, 154],
    [-158.37, -97.93, 3.50, 154],
  ]],
]);
const clearances = [
  ['plaza', -233.74, -197.72, -75.22, -50.21],
  ['boat landing', -220.2, -210, -106.5, -93],
  ['pavilion bridge', -252.5, -247, -190.5, -186.8],
  ['physics building', -184.5, -145.5, -119.5, -96.0],
];

function check(condition, message) {
  if (!condition) throw new Error(message);
}

function parse(bytes) {
  check(bytes.readUInt32LE(0) === 0x46546c67 && bytes.readUInt32LE(4) === 2 &&
    bytes.readUInt32LE(8) === bytes.length && bytes.toString('ascii', 16, 20) === 'JSON',
  'Expected a GLB 2.0 header');
  const end = 20 + bytes.readUInt32LE(12);
  const bin = bytes.subarray(end + 8);
  check(bytes.toString('ascii', end + 4, end + 8) === 'BIN\0' &&
    bytes.readUInt32LE(end) === bin.length, 'Expected one embedded BIN chunk');
  const doc = JSON.parse(bytes.toString('utf8', 20, end));
  check(doc.buffers.length === 1 && !doc.buffers[0].uri &&
    bin.length - doc.buffers[0].byteLength >= 0 && bin.length - doc.buffers[0].byteLength < 4,
  'Unexpected buffer layout');
  return { doc, bin };
}

function serialize(doc, bin) {
  const json = Buffer.from(JSON.stringify(doc));
  const paddedJsonLength = Math.ceil(json.length / 4) * 4;
  const header = Buffer.alloc(20);
  header.write('glTF');
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(28 + paddedJsonLength + bin.length, 8);
  header.writeUInt32LE(paddedJsonLength, 12);
  header.write('JSON', 16);
  const binHeader = Buffer.alloc(8);
  binHeader.writeUInt32LE(bin.length);
  binHeader.write('BIN', 4);
  return Buffer.concat([header, json, Buffer.alloc(paddedJsonLength - json.length, 32), binHeader, bin]);
}

async function loadDraco() {
  const filename = path.join(publicDir, 'draco/draco_wasm_wrapper.js');
  const module = { exports: {} };
  new Function('module', 'exports', 'require', '__filename', '__dirname',
    fs.readFileSync(filename, 'utf8'))(
    module, module.exports, createRequire(import.meta.url), filename, path.dirname(filename));
  const factory = module.exports.DracoDecoderModule ?? module.exports;
  const wasmBinary = fs.readFileSync(path.join(publicDir, 'draco/draco_decoder.wasm'));
  return new Promise((resolve, reject) => {
    const result = factory({ wasmBinary, onModuleLoaded: resolve });
    if (typeof result?.then === 'function') result.then(resolve, reject);
  });
}

function decodeDraco(draco, doc, bin, primitive) {
  const ext = primitive.extensions[DRACO];
  const view = doc.bufferViews[ext.bufferView];
  const offset = view.byteOffset ?? 0;
  const decoder = new draco.Decoder();
  const mesh = new draco.Mesh();
  const values = new draco.DracoFloat32Array();
  const face = new draco.DracoInt32Array();
  let status;
  try {
    const bytes = bin.subarray(offset, offset + view.byteLength);
    status = decoder.DecodeArrayToMesh(bytes, bytes.length, mesh);
    check(status.ok(), 'Failed to decode original foliage');
    const attributes = {};
    for (const [name, id] of Object.entries(ext.attributes)) {
      const accessor = doc.accessors[primitive.attributes[name]];
      check(accessor.componentType === 5126 && accessor.type === 'VEC3' &&
        accessor.count === mesh.num_points(), 'Unexpected original vertex layout');
      const attribute = decoder.GetAttributeByUniqueId(mesh, id);
      check(decoder.GetAttributeFloatForAllPoints(mesh, attribute, values), 'Draco attribute decode failed');
      attributes[name] = Float32Array.from({ length: accessor.count * 3 }, (_, i) => values.GetValue(i));
    }
    const indices = [];
    for (let i = 0; i < mesh.num_faces(); i++) {
      decoder.GetFaceFromMesh(mesh, i, face);
      indices.push(face.GetValue(0), face.GetValue(1), face.GetValue(2));
    }
    check(indices.length === doc.accessors[primitive.indices].count, 'Draco index count mismatch');
    return { attributes, indices };
  } finally {
    if (status) draco.destroy(status);
    draco.destroy(face);
    draco.destroy(values);
    draco.destroy(mesh);
    draco.destroy(decoder);
  }
}

function decodePlain(doc, readView, primitive) {
  const attributes = {};
  for (const [name, id] of Object.entries(primitive.attributes)) {
    const a = doc.accessors[id];
    const bytes = readView(a.bufferView);
    check(a.componentType === 5126 && a.type === 'VEC3' && !a.byteOffset &&
      doc.bufferViews[a.bufferView].byteStride === 12, 'Unexpected plain vertex layout');
    attributes[name] = Float32Array.from({ length: a.count * 3 }, (_, i) => bytes.readFloatLE(i * 4));
  }
  const a = doc.accessors[primitive.indices];
  const bytes = readView(a.bufferView);
  check(a.componentType === 5123 && !a.byteOffset, 'Unexpected plain index layout');
  const indices = Array.from({ length: a.count }, (_, i) => bytes.readUInt16LE(i * 2));
  return { attributes, indices };
}

function addPrimitive(doc, addView, material, { attributes, indices }) {
  const map = {};
  for (const [name, data] of Object.entries(attributes)) {
    const bytes = Buffer.alloc(data.length * 4);
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < data.length; i++) {
      const value = Math.fround(data[i]);
      bytes.writeFloatLE(value, i * 4);
      min[i % 3] = Math.min(min[i % 3], value);
      max[i % 3] = Math.max(max[i % 3], value);
    }
    map[name] = doc.accessors.push({
      bufferView: addView(bytes, { target: 34962, byteStride: 12 }),
      componentType: 5126, count: data.length / 3, type: 'VEC3',
      ...(name === 'POSITION' ? { min, max } : {}),
    }) - 1;
  }
  const bytes = Buffer.alloc(indices.length * 2);
  indices.forEach((index, i) => bytes.writeUInt16LE(index, i * 2));
  const accessor = doc.accessors.push({
    bufferView: addView(bytes, { target: 34963 }), componentType: 5123,
    count: indices.length, type: 'SCALAR',
  }) - 1;
  return { attributes: map, indices: accessor, material, mode: 4 };
}

function retainedFaces({ attributes, indices }, keep) {
  const lookup = new Map();
  const kept = Object.fromEntries(Object.keys(attributes).map(name => [name, []]));
  const filtered = [];
  for (let i = 0; i < indices.length; i += 3) {
    const face = indices.slice(i, i + 3);
    if (!keep(face)) continue;
    for (const index of face) {
      if (!lookup.has(index)) {
        lookup.set(index, lookup.size);
        for (const [name, data] of Object.entries(attributes)) {
          kept[name].push(...data.slice(index * 3, index * 3 + 3));
        }
      }
      filtered.push(lookup.get(index));
    }
  }
  return { attributes: kept, indices: filtered };
}

const overlap = (minX, maxX, minZ, maxZ, [, x0, x1, z0, z1]) =>
  maxX >= x0 && minX <= x1 && maxZ >= z0 && minZ <= z1;

// XZ triangle/rectangle intersection, including a crown edge crossing a footprint.
function intersects(points, rect) {
  const [, x0, x1, z0, z1] = rect;
  if (!overlap(Math.min(...points.map(p => p[0])), Math.max(...points.map(p => p[0])),
    Math.min(...points.map(p => p[1])), Math.max(...points.map(p => p[1])), rect)) return false;
  const corners = [[x0, z0], [x0, z1], [x1, z0], [x1, z1]];
  return points.every(([x, z], i) => {
    const [nx, nz] = points[(i + 1) % 3];
    const project = ([px, pz]) => (nz - z) * px - (nx - x) * pz;
    const a = points.map(project);
    const b = corners.map(project);
    return Math.max(...a) >= Math.min(...b) && Math.max(...b) >= Math.min(...a);
  });
}

function cleanOldTrees(doc, bin, draco, readView, addView) {
  const counted = new Set();
  let removedTrees = 0;
  let removedFaces = 0;
  const visit = (ids, [sx, sy, sz]) => {
    for (const id of ids) {
      const node = doc.nodes[id];
      if (node.name?.startsWith(PREFIX)) continue;
      check(!node.translation && !node.rotation && !node.matrix, 'Unexpected foliage transform');
      if (node.children) {
        const [x, y, z] = node.scale ?? [1, 1, 1];
        visit(node.children, [sx * x, sy * y, sz * z]);
      }
      if (node.mesh === undefined || !node.name?.startsWith('Foliage_')) continue;
      check(!node.scale && sy > 0 && sx > 0 && sz > 0, 'Unexpected tree transform');
      const disks = oldTrees.get(node.name) ?? [];
      if (disks.length) counted.add(node.name);
      const cuts = disks.map(() => 0);
      const mesh = doc.meshes[node.mesh];
      mesh.primitives = mesh.primitives.flatMap(primitive => {
        const a = doc.accessors[primitive.attributes.POSITION];
        const bounds = [a.min[0] * sx, a.max[0] * sx, a.min[2] * sz, a.max[2] * sz];
        const areas = clearances.filter(rect => overlap(...bounds, rect));
        if (!disks.some(([x, z, r]) => overlap(...bounds, ['', x-r, x+r, z-r, z+r])) &&
          !areas.length) return [primitive];
        const decoded = primitive.extensions?.[DRACO] ?
          decodeDraco(draco, doc, bin, primitive) : decodePlain(doc, readView, primitive);
        const { POSITION: positions } = decoded.attributes;
        const kept = retainedFaces(decoded, face => {
          const points = face.map(i => [positions[i * 3] * sx, positions[i * 3 + 2] * sz]);
          for (const [i, [x, z, radius]] of disks.entries()) {
            const inside = points.filter(([px, pz]) => (px - x) ** 2 + (pz - z) ** 2 < radius ** 2).length;
            if (!inside) continue;
            check(inside === 3, `Removal disk crosses a face in ${node.name} [${x}, ${z}]`);
            cuts[i]++;
            return false;
          }
          const blocked = areas.find(rect => intersects(points, rect));
          check(!blocked, `Unlisted tree geometry overlaps ${blocked?.[0]} in ${node.name}: ${JSON.stringify(points)}`);
          return true;
        });
        if (kept.indices.length === decoded.indices.length) return [primitive];
        return kept.indices.length ? [addPrimitive(doc, addView, primitive.material, kept)] : [];
      });
      let removedFromBatch = 0;
      for (const [i, count] of cuts.entries()) {
        check(count === 0 || count === disks[i][3], `Unexpected tree face count in ${node.name}: ${count}`);
        if (count) {
          removedFromBatch++;
          removedFaces += count;
        }
      }
      if (removedFromBatch) {
        node.extras.merged_from -= removedFromBatch;
        check(node.extras.merged_from > 0, `Expected surviving trees in ${node.name}`);
        removedTrees += removedFromBatch;
      }
    }
  };
  visit(doc.scenes[doc.scene].nodes, [1, 1, 1]);
  check(counted.size === oldTrees.size, 'Original foliage batches have changed');
  return { removedTrees, removedFaces };
}

function triangle(groups, material, a, b, c) {
  const u = b.map((v, i) => v - a[i]);
  const v = c.map((w, i) => w - a[i]);
  const cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
  const length = Math.hypot(...cross);
  check(length > 1e-5, 'Degenerate feature-tree face');
  const normal = cross.map(x => x / length);
  if (!groups.has(material)) groups.set(material, { attributes: { POSITION: [], NORMAL: [] }, indices: [] });
  const { indices, attributes: { POSITION, NORMAL } } = groups.get(material);
  const first = POSITION.length / 3;
  POSITION.push(...a, ...b, ...c);
  NORMAL.push(...normal, ...normal, ...normal);
  indices.push(first, first + 1, first + 2);
}

function quad(groups, material, a, b, c, d) {
  triangle(groups, material, a, b, c);
  triangle(groups, material, a, c, d);
}

function ring(x, y, z, rx, rz, sides, angle = 0) {
  return Array.from({ length: sides }, (_, i) => {
    const a = angle + i * 2 * Math.PI / sides;
    return [x + rx * Math.cos(a), y, z + rz * Math.sin(a)];
  });
}

function joinRings(groups, material, lower, upper) {
  for (let i = 0; i < lower.length; i++) {
    const j = (i + 1) % lower.length;
    quad(groups, material, lower[i], upper[i], upper[j], lower[j]);
  }
}

function trunk(groups, height, radius, leanX, leanZ, bark, collar) {
  const bottom = ring(0, 0, 0, radius, radius, 6);
  const mid = ring(leanX * .33, height * .84, leanZ * .33, radius * .78, radius * .78, 6);
  const top = ring(leanX, height, leanZ, radius * .56, radius * .56, 6);
  joinRings(groups, bark, bottom, mid);
  joinRings(groups, collar, mid, top);
  for (let i = 1; i < 5; i++) {
    triangle(groups, bark, bottom[0], bottom[i], bottom[i + 1]);
    triangle(groups, collar, top[0], top[i + 1], top[i]);
  }
}

function palm(i) {
  const groups = new Map();
  const height = 8.9 + (i * 17 % 11) * .18 - (i >= 14 ? 1.1 : 0);
  trunk(groups, height, .20 + (i % 3) * .018, .07, -.04, BARK_LIGHT, BARK_DARK);
  for (let j = 0; j < 7; j++) {
    const angle = i * 1.21 + j * 2 * Math.PI / 7;
    const length = 1.88 + ((i + 2 * j) % 5) * .09;
    const rise = .74 + (j % 3) * .22;
    const reach = (d, y, w) =>
      [.07 + d * Math.cos(angle) - w * Math.sin(angle), height + y,
        -.04 + d * Math.sin(angle) + w * Math.cos(angle)];
    const row = (t, y, w) =>
      [reach(t * length, y - .11, w), reach(t * length, y, 0), reach(t * length, y - .11, -w)];
    const rows = [row(.23, rise * .73, .26), row(.49, rise, .42), row(.74, rise * .64, .27)];
    const upper = j % 3 ? GREEN_MID : GREEN_LIGHT;
    for (let k = 0; k < 2; k++) {
      const shade = k ? upper : GREEN_DARK;
      triangle(groups, shade, reach(0, -.05, 0), rows[0][k], rows[0][k + 1]);
      for (let n = 0; n < 2; n++) {
        quad(groups, shade, rows[n][k], rows[n + 1][k], rows[n + 1][k + 1], rows[n][k + 1]);
      }
      triangle(groups, shade, rows[2][k], reach(length, -.46 - (j % 3) * .2, 0), rows[2][k + 1]);
    }
  }
  return groups;
}

function willow(i, heading) {
  const groups = new Map();
  const height = 4.6 + (i * 7 % 9) * .16;
  const leanX = .66 * Math.cos(heading);
  const leanZ = .66 * Math.sin(heading);
  trunk(groups, height, .29 + (i % 3) * .021, leanX, leanZ, BARK_DARK, BARK_DARK);
  for (let j = 0; j < 4; j++) {
    const angle = heading + j * Math.PI / 2 + (i % 3) * .13;
    const dx = Math.cos(angle), dz = Math.sin(angle);
    const width = 1.06 + (j + i) % 4 * .11;
    const top = [leanX + dx * .44, height + 1.35 - j * .17, leanZ + dz * .44];
    const upper = ring(leanX + dx * .92, height + .64 - j * .14, leanZ + dz * .92,
      width, width * .91, 7, angle);
    const lower = ring(leanX + dx * 1.44, height - .88 - j * .21, leanZ + dz * 1.44,
      width * .74, width * .62, 7, angle);
    const tip = [leanX + dx * 1.78, height - 2.78 - j * .20, leanZ + dz * 1.78];
    const color = j % 2 ? GREEN_MID : GREEN_LIGHT;
    joinRings(groups, color, lower, upper);
    for (let k = 0; k < 7; k++) {
      const l = (k + 1) % 7;
      triangle(groups, GREEN_LIGHT, upper[k], top, upper[l]);
      triangle(groups, color, lower[k], lower[l], tip);
    }
  }
  return groups;
}

function appendFeatures(doc, addView) {
  const specs = [
    ...palms.map((point, i) => ['royal-palm', point, palm(i), 90, 120]),
    ...willows.map((point, i) => ['weeping-willow', point, willow(i, point[3]), 100, 150]),
  ];
  const approvedMaterials = new Map();
  for (const [type, colors] of [['树皮', [BARK_DARK, BARK_LIGHT]],
    ['枝叶', [GREEN_DARK, GREEN_MID, GREEN_LIGHT]]]) {
    for (const color of colors) {
      const name = `绿植 · ${type} · ${color}`;
      const index = doc.materials.findIndex(m => m.name === name);
      const material = doc.materials[index];
      check(material && material.doubleSided && (material.alphaMode ?? 'OPAQUE') === 'OPAQUE' &&
        !JSON.stringify(material).includes('Texture'), `Unsuitable source material: ${name}`);
      approvedMaterials.set(color, index);
    }
  }
  let palmFaces = 0;
  let willowFaces = 0;
  for (const [i, [species, point, groups, min, max]] of specs.entries()) {
    const name = `${PREFIX}${species}-${i + 1}`;
    const faces = [...groups.values()].reduce((sum, group) => sum + group.indices.length / 3, 0);
    check(faces >= min && faces <= max, `Unexpected feature-tree face count for ${name}`);
    if (species === 'royal-palm') palmFaces += faces;
    else willowFaces += faces;
    const primitives = [...groups.entries()].map(([color, group]) =>
      addPrimitive(doc, addView, approvedMaterials.get(color), group));
    const mesh = doc.meshes.push({ name, primitives }) - 1;
    const index = doc.nodes.push({ name, mesh, translation: point.slice(0, 3) }) - 1;
    doc.scenes[doc.scene].nodes.push(index);
  }
  check(palmFaces + willowFaces <= 4000, 'P3 triangle budget exceeded');
  return { palms: palms.length, willows: willows.length, palmFaces, willowFaces };
}

// This source uses only static meshes and Draco. Reject additional reference types
// before rewriting indices, so GC never silently drops unsupported dependencies.
function compact(doc, readView) {
  const allowed = new Set(['asset', 'scene', 'scenes', 'nodes', 'meshes', 'materials',
    'accessors', 'bufferViews', 'buffers', 'extensionsUsed', 'extensionsRequired']);
  check(Object.keys(doc).every(key => allowed.has(key)) &&
    [doc.extensionsUsed, doc.extensionsRequired].every(list => list.every(ext => ext === DRACO)) &&
    doc.materials.every(m => !JSON.stringify(m).includes('Texture') && !m.extensions) &&
    doc.accessors.every(a => !a.sparse && !a.extensions) &&
    doc.bufferViews.every(v => v.buffer === 0 && !v.extensions) &&
    doc.nodes.every(n => !n.extensions && !n.skin && n.camera === undefined) &&
    doc.meshes.every(m => !m.extensions && m.primitives.every(p =>
      p.mode === 4 && !p.targets && Object.keys(p.extensions ?? {}).every(ext => ext === DRACO))),
  'Unexpected references in source GLB');

  const tables = ['nodes', 'meshes', 'materials', 'accessors', 'bufferViews'];
  const reachable = Object.fromEntries(tables.map(key => [key, new Set()]));
  function mark(key, i, visit = () => {}) {
    check(Number.isInteger(i) && doc[key][i], `Invalid ${key} reference: ${i}`);
    if (reachable[key].has(i)) return;
    reachable[key].add(i);
    visit(doc[key][i]);
  }
  const markView = index => mark('bufferViews', index);
  const markAccessor = index => mark('accessors', index, a => {
    if (a.bufferView !== undefined) markView(a.bufferView);
  });
  const markNode = index => mark('nodes', index, node => {
    for (const child of node.children ?? []) markNode(child);
    if (node.mesh === undefined) return;
    mark('meshes', node.mesh, mesh => {
      for (const primitive of mesh.primitives) {
        mark('materials', primitive.material);
        markAccessor(primitive.indices);
        Object.values(primitive.attributes).forEach(markAccessor);
        if (primitive.extensions?.[DRACO]) markView(primitive.extensions[DRACO].bufferView);
      }
    });
  });
  for (const scene of doc.scenes) (scene.nodes ?? []).forEach(markNode);

  const remap = {};
  const chunks = [];
  let offset = 0;
  for (const key of tables) {
    remap[key] = new Map();
    doc[key] = doc[key].flatMap((value, i) => {
      if (!reachable[key].has(i)) return [];
      remap[key].set(i, remap[key].size);
      if (key === 'bufferViews') {
        const bytes = readView(i, value);
        check(bytes.length === value.byteLength, `Truncated bufferView ${i}`);
        value.byteOffset = offset;
        const padding = (4 - bytes.length % 4) % 4;
        chunks.push(bytes, Buffer.alloc(padding));
        offset += bytes.length + padding;
      }
      return [value];
    });
  }
  const { nodes, meshes, materials, accessors, bufferViews } = remap;
  for (const scene of doc.scenes) {
    if (scene.nodes) scene.nodes = scene.nodes.map(id => nodes.get(id));
  }
  for (const node of doc.nodes) {
    if (node.children) node.children = node.children.map(id => nodes.get(id));
    if (node.mesh !== undefined) node.mesh = meshes.get(node.mesh);
  }
  for (const mesh of doc.meshes) {
    for (const p of mesh.primitives) {
      p.material = materials.get(p.material);
      p.indices = accessors.get(p.indices);
      p.attributes = Object.fromEntries(Object.entries(p.attributes).map(([name, id]) =>
        [name, accessors.get(id)]));
      const draco = p.extensions?.[DRACO];
      if (draco) draco.bufferView = bufferViews.get(draco.bufferView);
    }
  }
  for (const a of doc.accessors) {
    if (a.bufferView !== undefined) a.bufferView = bufferViews.get(a.bufferView);
  }
  doc.buffers[0].byteLength = offset;
  return Buffer.concat(chunks, offset);
}

function triangleCount(doc) {
  return doc.meshes.reduce((sum, mesh) => sum + mesh.primitives.reduce((count, p) =>
    count + doc.accessors[p.indices].count / 3, 0), 0);
}

function update(bytes, draco) {
  const { doc, bin } = parse(bytes);
  const initialTriangles = triangleCount(doc);
  const materials = JSON.stringify(doc.materials);
  const extraViews = new Map();
  const readView = (index, view = doc.bufferViews[index]) =>
    extraViews.get(index) ?? bin.subarray(view.byteOffset ?? 0, (view.byteOffset ?? 0) + view.byteLength);
  const addView = (data, properties) => {
    const index = doc.bufferViews.push({ buffer: 0, byteLength: data.length, ...properties }) - 1;
    extraViews.set(index, data);
    return index;
  };
  let removedFeatureFaces = 0;
  for (const scene of doc.scenes) {
    if (!scene.nodes) continue;
    scene.nodes = scene.nodes.filter(id => {
      const node = doc.nodes[id];
      if (!node.name?.startsWith(PREFIX)) return true;
      removedFeatureFaces += doc.meshes[node.mesh].primitives.reduce((n, p) =>
        n + doc.accessors[p.indices].count / 3, 0);
      return false;
    });
  }
  const cleanup = cleanOldTrees(doc, bin, draco, readView, addView);
  const features = appendFeatures(doc, addView);
  const beforeGc = [doc.nodes.length, doc.meshes.length, doc.accessors.length, doc.bufferViews.length];
  const packed = compact(doc, readView);
  const afterGc = [doc.nodes.length, doc.meshes.length, doc.accessors.length, doc.bufferViews.length];
  check(JSON.stringify(doc.materials) === materials, 'Existing foliage materials changed');
  const finalTriangles = triangleCount(doc);
  check(finalTriangles === initialTriangles - removedFeatureFaces - cleanup.removedFaces +
    features.palmFaces + features.willowFaces, 'Triangle accounting mismatch');
  check(packed.length % 4 === 0 && doc.bufferViews.every(v => v.byteOffset % 4 === 0 &&
    (!v.byteStride || v.byteStride % 4 === 0)), 'Unaligned BIN or vertex stride');
  const result = serialize(doc, packed);
  // Repack the serialized result to check for unreachable tables and dead BIN ranges.
  const parsed = parse(result);
  const repacked = compact(parsed.doc, (_i, view) =>
    parsed.bin.subarray(view.byteOffset, view.byteOffset + view.byteLength));
  check(serialize(parsed.doc, repacked).equals(result), 'Serialized GLB is not fully compact');
  return {
    result, initialTriangles, finalTriangles, ...cleanup, ...features,
    materialCount: doc.materials.length,
    gc: Object.fromEntries(['nodes', 'meshes', 'accessors', 'bufferViews'].map((key, i) =>
      [key, beforeGc[i] - afterGc[i]])),
    binBefore: bin.length, binAfter: packed.length,
  };
}

const args = process.argv.slice(2);
check(args.length === 0 || (args.length === 1 && args[0] === '--check'),
  'Usage: node upgrade-feature-foliage.mjs [--check]');
const input = fs.readFileSync(target);
const draco = await loadDraco();
const { result, ...stats } = update(input, draco);
const rerun = update(result, draco);
check(rerun.result.equals(result) && rerun.removedTrees === 0, 'P3 update is not byte-idempotent');
const changed = !result.equals(input);

if (args.length && changed) throw new Error('Source differs from the verified P3 update');
if (changed) {
  const temp = path.join(scriptDir, `.feature-foliage-${process.pid}.glb.tmp`);
  fs.writeFileSync(temp, result, { flag: 'wx' });
  try {
    check(fs.readFileSync(target).equals(input), 'Source changed during update');
    fs.renameSync(temp, target);
  } finally {
    if (fs.existsSync(temp)) fs.unlinkSync(temp);
  }
}
console.log(JSON.stringify({
  ...stats, bytesBefore: input.length, bytesAfter: result.length,
  clearances: clearances.map(([name]) => name), idempotent: true, changed,
}, null, 2));
