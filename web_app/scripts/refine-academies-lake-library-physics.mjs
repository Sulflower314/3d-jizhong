/**
 * 增量补建 academies_v50.glb 与 academies_v50_collider.glb：
 * 1. P1-1: 逸仙湖纪念木船（纪中号）+ 曲岸石栏 + 登船平台与封闭护栏碰撞 + 湖岸阻挡双切口（木船登船口 + 浣霞亭西岸桥口）
 * 2. P2-1: 物理楼主体（红砖白窗带、错层女儿墙、孔雀绿瓦梯间、天台上浮 0.06m 白色“1934”立体字）+ 建筑碰撞
 * 3. P2-2: 图书馆（弧形红楼）屋顶退台红墙、白色架空柱廊框架、双坡孔雀绿瓦连廊及楼梯塔侧轮廓强化
 *
 * 工程约束：
 * - 幂等执行：先按节点名移除本脚本历史产物，再写入新节点；
 * - 完整 glTF 2.0 全图可达性 GC，确保零孤儿/僵尸数据；
 * - 碰撞体严格仅导出 POSITION + indices（无 NORMAL / TEXCOORD）；
 * - 仅修改 academies_v50.glb 与 academies_v50_collider.glb，不产生任何 public/assets 下临时目录。
 *
 * 运行方式：
 *   node web_app/scripts/refine-academies-lake-library-physics.mjs
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const WEB_APP_DIR = path.resolve(__dirname, '..');
const ASSETS_DIR = path.join(WEB_APP_DIR, 'public/assets');
const VISUAL_GLB = path.join(ASSETS_DIR, 'zones/academies_v50.glb');
const COLLIDER_GLB = path.join(ASSETS_DIR, 'colliders/academies_v50_collider.glb');

// 新增节点名称常量（幂等替换）
const NODE_BOAT_VIS = '46 逸仙湖 · 纪中号木船与曲岸石栏';
const NODE_PHYSICS_VIS = '47 物理楼 · 红砖教学楼与屋顶1934';
const NODE_LIBRARY_ROOF_VIS = '06 图书馆 · 屋顶退台柱廊与绿瓦连廊';
const NODE_BOAT_COL = '46 逸仙湖 · 纪中号木船甲板与登船平台碰撞';
const NODE_PHYSICS_COL = '47 物理楼 · 建筑主体与入口平台碰撞';
const NODE_LAKE_COL_ORIG = '46 逸仙湖 · 岸线与校道碰撞';
const LAKE_CUT_VERSION = 1;
const BOAT_X = -214.45;
const BOAT_Z = -103.6;
const BOAT_YAW = -103 * Math.PI / 180;
const BOAT_COS = Math.cos(BOAT_YAW);
const BOAT_SIN = Math.sin(BOAT_YAW);
const PAVILION_APPROACH = [-252.5, -247, -190.5, -186.8];
// The original wall is under the extended pavilion platform, east of the bridge approach.
const PAVILION_PLATFORM = [-245.6, -244.6, -190.5, -186.8];

function boatLocal([x, , z]) {
  return [(x - BOAT_X) * BOAT_COS + (z - BOAT_Z) * BOAT_SIN,
    -(x - BOAT_X) * BOAT_SIN + (z - BOAT_Z) * BOAT_COS];
}

// ============================================================================
// 1. Draco 解码器与 GLB 读写 / 全图可达性 GC 工具
// ============================================================================

async function loadDracoDecoder() {
  const wrapperPath = path.join(WEB_APP_DIR, 'public/draco/draco_wasm_wrapper.js');
  const wrapperCode = fs.readFileSync(wrapperPath, 'utf8');
  const mod = { exports: {} };
  new Function('module', 'exports', 'require', '__filename', '__dirname', wrapperCode)(
    mod, mod.exports, require, wrapperPath, path.dirname(wrapperPath),
  );
  const DracoDecoderModule = mod.exports?.DracoDecoderModule ?? mod.exports;
  const wasmBinary = fs.readFileSync(path.join(WEB_APP_DIR, 'public/draco/draco_decoder.wasm'));
  return new Promise((resolve, reject) => {
    let settled = false;
    const done = (m) => { if (!settled && m) { settled = true; resolve(m); } };
    const maybe = DracoDecoderModule({ wasmBinary, onModuleLoaded: done });
    if (maybe && typeof maybe.then === 'function') maybe.then(done, reject);
  });
}

function parseGlb(filePath, buf = fs.readFileSync(filePath)) {
  if (buf.length < 28 || buf.readUInt32LE(0) !== 0x46546c67 ||
      buf.readUInt32LE(4) !== 2 || buf.readUInt32LE(8) !== buf.length) {
    throw new Error(`Invalid GLB header: ${filePath}`);
  }
  const jlen = buf.readUInt32LE(12);
  const binOff = 20 + jlen;
  if (jlen % 4 || binOff + 8 > buf.length || buf.readUInt32LE(16) !== 0x4e4f534a ||
      buf.readUInt32LE(binOff + 4) !== 0x004e4942) throw new Error(`Invalid GLB chunks: ${filePath}`);
  const doc = JSON.parse(buf.subarray(20, 20 + jlen).toString('utf8'));
  const blen = buf.readUInt32LE(binOff);
  const length = doc.buffers?.[0]?.byteLength;
  if (doc.buffers?.length !== 1 || blen % 4 || binOff + 8 + blen !== buf.length ||
      !Number.isInteger(length) || length < blen - 3 || length > blen) {
    throw new Error(`Invalid GLB BIN length: ${filePath}`);
  }
  const bin = buf.subarray(binOff + 8, binOff + 8 + length);
  return { doc, bin };
}

function writeGlb(doc, bin) {
  const jsonBuf = Buffer.from(JSON.stringify(doc), 'utf8');
  const jsonPad = (4 - (jsonBuf.length % 4)) % 4;
  const jsonPadded = jsonPad ? Buffer.concat([jsonBuf, Buffer.alloc(jsonPad, 0x20)]) : jsonBuf;

  const binPad = (4 - (bin.length % 4)) % 4;
  const binPadded = binPad ? Buffer.concat([bin, Buffer.alloc(binPad, 0x00)]) : bin;

  const totalLen = 12 + 8 + jsonPadded.length + 8 + binPadded.length;
  const out = Buffer.allocUnsafe(totalLen);
  out.writeUInt32LE(0x46546c67, 0);
  out.writeUInt32LE(2, 4);
  out.writeUInt32LE(totalLen, 8);
  out.writeUInt32LE(jsonPadded.length, 12);
  out.writeUInt32LE(0x4e4f534a, 16);
  jsonPadded.copy(out, 20);
  const binChunkOff = 20 + jsonPadded.length;
  out.writeUInt32LE(binPadded.length, binChunkOff);
  out.writeUInt32LE(0x004e4942, binChunkOff + 4);
  binPadded.copy(out, binChunkOff + 8);
  return out;
}

function mat4Identity() {
  return [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1];
}

function mat4Mul(a, b) {
  const out = new Array(16).fill(0);
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
      out[c * 4 + r] = s;
    }
  }
  return out;
}

function nodeLocalMatrix(node) {
  if (node.matrix) return node.matrix.slice();
  const t = node.translation || [0, 0, 0];
  const r = node.rotation || [0, 0, 0, 1];
  const s = node.scale || [1, 1, 1];
  const [x, y, z, w] = r;
  const x2 = x + x, y2 = y + y, z2 = z + z;
  const xx = x * x2, xy = x * y2, xz = x * z2;
  const yy = y * y2, yz = y * z2, zz = z * z2;
  const wx = w * x2, wy = w * y2, wz = w * z2;
  return [
    (1 - (yy + zz)) * s[0], (xy + wz) * s[0], (xz - wy) * s[0], 0,
    (xy - wz) * s[1], (1 - (xx + zz)) * s[1], (yz + wx) * s[1], 0,
    (xz + wy) * s[2], (yz - wx) * s[2], (1 - (xx + yy)) * s[2], 0,
    t[0], t[1], t[2], 1,
  ];
}

function transformPt(m, x, y, z) {
  return [
    m[0] * x + m[4] * y + m[8] * z + m[12],
    m[1] * x + m[5] * y + m[9] * z + m[13],
    m[2] * x + m[6] * y + m[10] * z + m[14],
  ];
}

function decodePrimitivePositionsIndices(draco, doc, bin, prim) {
  const ext = prim.extensions?.KHR_draco_mesh_compression;
  if (ext) {
    const bv = doc.bufferViews[ext.bufferView];
    const start = bv.byteOffset || 0;
    const raw = bin.subarray(start, start + bv.byteLength);
    const decoder = new draco.Decoder();
    const dbuf = new draco.DecoderBuffer();
    dbuf.Init(new Int8Array(raw.buffer, raw.byteOffset, raw.byteLength), raw.byteLength);
    const mesh = new draco.Mesh();
    const status = decoder.DecodeBufferToMesh(dbuf, mesh);
    if (!status.ok()) throw new Error(`Draco decode failed: ${status.error_msg()}`);
    const nv = mesh.num_points();
    const nf = mesh.num_faces();
    for (const [name, id] of Object.entries(ext.attributes)) {
      const attribute = decoder.GetAttributeByUniqueId(mesh, id);
      const accessor = doc.accessors[prim.attributes[name]];
      if (!attribute?.ptr || !accessor || accessor.count !== nv ||
          attribute.num_components() !== Number(accessor.type.at(-1))) {
        throw new Error(`Draco attribute mismatch: ${name}`);
      }
    }
    const posAttr = decoder.GetAttributeByUniqueId(mesh, ext.attributes.POSITION);
    const arr = new draco.DracoFloat32Array();
    if (!decoder.GetAttributeFloatForAllPoints(mesh, posAttr, arr) || arr.size() !== nv * 3) {
      throw new Error('Invalid Draco POSITION data');
    }
    const positions = new Float32Array(nv * 3);
    for (let i = 0; i < nv * 3; i++) positions[i] = arr.GetValue(i);
    const indices = new Uint32Array(nf * 3);
    const face = new draco.DracoInt32Array();
    for (let i = 0; i < nf; i++) {
      decoder.GetFaceFromMesh(mesh, i, face);
      indices[i * 3] = face.GetValue(0);
      indices[i * 3 + 1] = face.GetValue(1);
      indices[i * 3 + 2] = face.GetValue(2);
    }
    draco.destroy(face);
    draco.destroy(arr);
    draco.destroy(mesh);
    draco.destroy(dbuf);
    draco.destroy(decoder);
    return { positions, indices };
  }
  const accPos = doc.accessors[prim.attributes.POSITION];
  const bvPos = doc.bufferViews[accPos.bufferView];
  const offPos = (bvPos.byteOffset || 0) + (accPos.byteOffset || 0);
  const positions = new Float32Array(accPos.count * 3);
  const stride = bvPos.byteStride ?? 12;
  if (accPos.componentType !== 5126 || accPos.type !== 'VEC3' || accPos.sparse) {
    throw new Error('Unsupported raw POSITION accessor');
  }
  for (let i = 0; i < accPos.count; i++) {
    for (let k = 0; k < 3; k++) positions[i * 3 + k] = bin.readFloatLE(offPos + i * stride + k * 4);
  }
  let indices;
  if (prim.indices !== undefined) {
    const accIdx = doc.accessors[prim.indices];
    const bvIdx = doc.bufferViews[accIdx.bufferView];
    const offIdx = (bvIdx.byteOffset || 0) + (accIdx.byteOffset || 0);
    indices = new Uint32Array(accIdx.count);
    for (let i = 0; i < accIdx.count; i++) {
      if (accIdx.componentType === 5123) indices[i] = bin.readUInt16LE(offIdx + i * 2);
      else if (accIdx.componentType === 5125) indices[i] = bin.readUInt32LE(offIdx + i * 4);
      else indices[i] = bin.readUInt8(offIdx + i);
    }
  } else {
    indices = new Uint32Array(accPos.count);
    for (let i = 0; i < accPos.count; i++) indices[i] = i;
  }
  return { positions, indices };
}

/**
 * 全图可达性 GC：保留所有场景可达的 nodes/meshes/materials/textures/images/samplers/accessors/bufferViews，
 * 并重新紧缩 BIN 缓冲（4 字节对齐），杜绝孤儿僵尸数据。
 */
function compactGlb(doc, bin) {
  // Explicitly limit the remapper to the static Blender export schema used by these assets.
  if (doc.animations || doc.skins || doc.cameras || doc.extensions ||
      doc.extensionsUsed?.some((ext) => ext !== 'KHR_draco_mesh_compression') ||
      doc.meshes.some((mesh) => mesh.primitives.some((p) => p.targets))) {
    throw new Error('Unsupported GLB references for compaction');
  }

  const usedNodes = new Set();
  const usedMeshes = new Set();
  const usedMaterials = new Set();
  const usedTextures = new Set();
  const usedImages = new Set();
  const usedSamplers = new Set();
  const usedAccessors = new Set();
  const usedBufferViews = new Set();

  function markNode(ni) {
    if (usedNodes.has(ni)) return;
    usedNodes.add(ni);
    const n = doc.nodes[ni];
    if (n.mesh !== undefined) usedMeshes.add(n.mesh);
    for (const ch of n.children || []) markNode(ch);
  }
  for (const scene of doc.scenes) for (const r of scene.nodes ?? []) markNode(r);

  for (const mi of usedMeshes) {
    const m = doc.meshes[mi];
    for (const p of m.primitives || []) {
      if (p.material !== undefined) usedMaterials.add(p.material);
      if (p.indices !== undefined) usedAccessors.add(p.indices);
      for (const ai of Object.values(p.attributes || {})) usedAccessors.add(ai);
      const dracoExt = p.extensions?.KHR_draco_mesh_compression;
      if (dracoExt && dracoExt.bufferView !== undefined) usedBufferViews.add(dracoExt.bufferView);
    }
  }

  function markTexInfo(ti) {
    if (ti && ti.index !== undefined) usedTextures.add(ti.index);
  }
  for (const mati of usedMaterials) {
    const mat = doc.materials[mati];
    const pbr = mat.pbrMetallicRoughness || {};
    markTexInfo(pbr.baseColorTexture);
    markTexInfo(pbr.metallicRoughnessTexture);
    markTexInfo(mat.normalTexture);
    markTexInfo(mat.occlusionTexture);
    markTexInfo(mat.emissiveTexture);
  }
  for (const ti of usedTextures) {
    const tex = doc.textures[ti];
    if (tex.source !== undefined) usedImages.add(tex.source);
    if (tex.sampler !== undefined) usedSamplers.add(tex.sampler);
  }
  for (const ii of usedImages) {
    const img = doc.images[ii];
    if (img.bufferView !== undefined) usedBufferViews.add(img.bufferView);
  }
  for (const ai of usedAccessors) {
    const acc = doc.accessors[ai];
    if (acc.bufferView !== undefined) usedBufferViews.add(acc.bufferView);
    if (acc.sparse) {
      if (acc.sparse.indices?.bufferView !== undefined) usedBufferViews.add(acc.sparse.indices.bufferView);
      if (acc.sparse.values?.bufferView !== undefined) usedBufferViews.add(acc.sparse.values.bufferView);
    }
  }

  function remapArray(arr, usedSet) {
    const oldToNew = new Map();
    const out = [];
    if (!arr) return { out, oldToNew };
    for (let i = 0; i < arr.length; i++) {
      if (usedSet.has(i)) {
        oldToNew.set(i, out.length);
        out.push(structuredClone(arr[i]));
      }
    }
    return { out, oldToNew };
  }

  const bvMap = remapArray(doc.bufferViews, usedBufferViews);
  const accMap = remapArray(doc.accessors, usedAccessors);
  const sampMap = remapArray(doc.samplers, usedSamplers);
  const imgMap = remapArray(doc.images, usedImages);
  const texMap = remapArray(doc.textures, usedTextures);
  const matMap = remapArray(doc.materials, usedMaterials);
  const meshMap = remapArray(doc.meshes, usedMeshes);
  const nodeMap = remapArray(doc.nodes, usedNodes);

  // Rebuild compacted BIN
  const binChunks = [];
  let byteCursor = 0;
  for (let i = 0; i < bvMap.out.length; i++) {
    const bv = bvMap.out[i];
    const oldOff = bv.byteOffset || 0;
    const len = bv.byteLength;
    const pad = (4 - (byteCursor % 4)) % 4;
    if (pad) {
      binChunks.push(Buffer.alloc(pad));
      byteCursor += pad;
    }
    bv.buffer = 0;
    bv.byteOffset = byteCursor;
    binChunks.push(bin.subarray(oldOff, oldOff + len));
    byteCursor += len;
  }
  const newBin = Buffer.concat(binChunks);

  // Remap references
  for (const acc of accMap.out) {
    if (acc.bufferView !== undefined) acc.bufferView = bvMap.oldToNew.get(acc.bufferView);
    if (acc.sparse) {
      if (acc.sparse.indices?.bufferView !== undefined) acc.sparse.indices.bufferView = bvMap.oldToNew.get(acc.sparse.indices.bufferView);
      if (acc.sparse.values?.bufferView !== undefined) acc.sparse.values.bufferView = bvMap.oldToNew.get(acc.sparse.values.bufferView);
    }
  }
  for (const img of imgMap.out) {
    if (img.bufferView !== undefined) img.bufferView = bvMap.oldToNew.get(img.bufferView);
  }
  for (const tex of texMap.out) {
    if (tex.source !== undefined) tex.source = imgMap.oldToNew.get(tex.source);
    if (tex.sampler !== undefined) tex.sampler = sampMap.oldToNew.get(tex.sampler);
  }
  function remapTexInfo(ti) {
    if (ti && ti.index !== undefined) ti.index = texMap.oldToNew.get(ti.index);
  }
  for (const mat of matMap.out) {
    const pbr = mat.pbrMetallicRoughness || {};
    remapTexInfo(pbr.baseColorTexture);
    remapTexInfo(pbr.metallicRoughnessTexture);
    remapTexInfo(mat.normalTexture);
    remapTexInfo(mat.occlusionTexture);
    remapTexInfo(mat.emissiveTexture);
  }
  let anyDraco = false;
  for (const mesh of meshMap.out) {
    for (const p of mesh.primitives || []) {
      if (p.material !== undefined) p.material = matMap.oldToNew.get(p.material);
      if (p.indices !== undefined) p.indices = accMap.oldToNew.get(p.indices);
      for (const k of Object.keys(p.attributes || {})) {
        p.attributes[k] = accMap.oldToNew.get(p.attributes[k]);
      }
      const dracoExt = p.extensions?.KHR_draco_mesh_compression;
      if (dracoExt) {
        anyDraco = true;
        dracoExt.bufferView = bvMap.oldToNew.get(dracoExt.bufferView);
      }
    }
  }
  for (const n of nodeMap.out) {
    if (n.mesh !== undefined) n.mesh = meshMap.oldToNew.get(n.mesh);
    if (n.children) n.children = n.children.map((c) => nodeMap.oldToNew.get(c)).filter((c) => c !== undefined);
  }

  const newDoc = {
    asset: doc.asset || { version: '2.0' },
    scene: doc.scene ?? 0,
    scenes: doc.scenes.map((scene) => ({
      ...scene,
      ...(scene.nodes && { nodes: scene.nodes.map((r) => nodeMap.oldToNew.get(r)) }),
    })),
    nodes: nodeMap.out,
    meshes: meshMap.out,
    accessors: accMap.out,
    bufferViews: bvMap.out,
    buffers: [{ byteLength: newBin.length }],
  };
  if (matMap.out.length) newDoc.materials = matMap.out;
  if (texMap.out.length) newDoc.textures = texMap.out;
  if (imgMap.out.length) newDoc.images = imgMap.out;
  if (sampMap.out.length) newDoc.samplers = sampMap.out;
  if (anyDraco) {
    newDoc.extensionsUsed = ['KHR_draco_mesh_compression'];
    newDoc.extensionsRequired = ['KHR_draco_mesh_compression'];
  }
  return { doc: newDoc, bin: newBin };
}

function removeNodesByName(doc, nameSet) {
  const removeIdx = new Set();
  for (let i = 0; i < (doc.nodes || []).length; i++) {
    const n = doc.nodes[i];
    const src = n.extras?.source_object || n.name;
    if (nameSet.has(n.name) || nameSet.has(src)) removeIdx.add(i);
  }
  if (!removeIdx.size) return;
  for (const sc of doc.scenes || []) {
    if (sc.nodes) sc.nodes = sc.nodes.filter((ni) => !removeIdx.has(ni));
  }
  for (const n of doc.nodes || []) {
    if (n.children) n.children = n.children.filter((ni) => !removeIdx.has(ni));
  }
}

// ============================================================================
// 2. 轻量几何构建器（世界坐标 Three.js Y-up，自动计算平面法线）
// ============================================================================

class MeshBuilder {
  constructor() {
    /** @type {Map<string, {pos: number[], norm: number[], idx: number[]}>} */
    this.groups = new Map();
  }

  _g(matName) {
    let g = this.groups.get(matName);
    if (!g) {
      g = { pos: [], norm: [], idx: [] };
      this.groups.set(matName, g);
    }
    return g;
  }

  addTri(matName, p0, p1, p2) {
    const g = this._g(matName);
    const ux = p1[0] - p0[0], uy = p1[1] - p0[1], uz = p1[2] - p0[2];
    const vx = p2[0] - p0[0], vy = p2[1] - p0[1], vz = p2[2] - p0[2];
    let nx = uy * vz - uz * vy;
    let ny = uz * vx - ux * vz;
    let nz = ux * vy - uy * vx;
    const len = Math.hypot(nx, ny, nz);
    if (len < 1e-8) return;
    nx /= len; ny /= len; nz /= len;
    const base = g.pos.length / 3;
    g.pos.push(p0[0], p0[1], p0[2], p1[0], p1[1], p1[2], p2[0], p2[1], p2[2]);
    g.norm.push(nx, ny, nz, nx, ny, nz, nx, ny, nz);
    g.idx.push(base, base + 1, base + 2);
  }

  addQuad(matName, p0, p1, p2, p3) {
    this.addTri(matName, p0, p1, p2);
    this.addTri(matName, p0, p2, p3);
  }

  /** 添加一个任意局部坐标系的立方体，cx,cy,cz 为中心，ux/uz 为水平局部轴 */
  addBoxOriented(matName, cx, cy, cz, sx, sy, sz, cosA = 1, sinA = 0) {
    const hx = sx / 2, hy = sy / 2, hz = sz / 2;
    const pt = (lx, ly, lz) => [
      cx + lx * cosA - lz * sinA,
      cy + ly,
      cz + lx * sinA + lz * cosA,
    ];
    const v000 = pt(-hx, -hy, -hz), v100 = pt(hx, -hy, -hz);
    const v110 = pt(hx, hy, -hz), v010 = pt(-hx, hy, -hz);
    const v001 = pt(-hx, -hy, hz), v101 = pt(hx, -hy, hz);
    const v111 = pt(hx, hy, hz), v011 = pt(-hx, hy, hz);
    // +Z (front), -Z (back), +X (right), -X (left), +Y (top), -Y (bottom)
    this.addQuad(matName, v001, v101, v111, v011);
    this.addQuad(matName, v100, v000, v010, v110);
    this.addQuad(matName, v101, v100, v110, v111);
    this.addQuad(matName, v000, v001, v011, v010);
    this.addQuad(matName, v011, v111, v110, v010);
    this.addQuad(matName, v000, v100, v101, v001);
  }

  /** 沿 3D 线段 (a -> b) 生成矩形截面梁/栏杆，width 为水平宽，height 为垂直高 */
  addBeam(matName, a, b, width, height, cap = true) {
    const dx = b[0] - a[0], dz = b[2] - a[2];
    const hlen = Math.hypot(dx, dz);
    let rx = 1, rz = 0;
    if (hlen > 1e-6) {
      rx = -dz / hlen;
      rz = dx / hlen;
    }
    const hw = width / 2, hh = height / 2;
    const p = (pt, sw, sh) => [pt[0] + rx * sw, pt[1] + sh, pt[2] + rz * sw];
    const a0 = p(a, -hw, -hh), a1 = p(a, hw, -hh), a2 = p(a, hw, hh), a3 = p(a, -hw, hh);
    const b0 = p(b, -hw, -hh), b1 = p(b, hw, -hh), b2 = p(b, hw, hh), b3 = p(b, -hw, hh);
    this.addQuad(matName, a3, a2, b2, b3); // top
    this.addQuad(matName, a0, b0, b1, a1); // bottom
    this.addQuad(matName, a1, b1, b2, a2); // right
    this.addQuad(matName, b0, a0, a3, b3); // left
    if (cap) {
      this.addQuad(matName, a0, a1, a2, a3); // cap start
      this.addQuad(matName, b1, b0, b3, b2); // cap end
    }
  }

  triCount() {
    let total = 0;
    for (const g of this.groups.values()) total += g.idx.length / 3;
    return total;
  }
}

/** 将 MeshBuilder 附加为新节点到 GLB (doc, bin) */
function appendMeshNode(doc, bin, builder, nodeName, materialDefs, { isCollider = false, extras = {} } = {}) {
  const matNameToIdx = new Map();
  if (!isCollider) {
    doc.materials = doc.materials || [];
    for (let i = 0; i < doc.materials.length; i++) {
      if (doc.materials[i].name) matNameToIdx.set(doc.materials[i].name, i);
    }
    for (const [mName, def] of Object.entries(materialDefs || {})) {
      if (!matNameToIdx.has(mName)) {
        const idx = doc.materials.length;
        doc.materials.push({
          name: mName,
          doubleSided: true,
          pbrMetallicRoughness: {
            baseColorFactor: def.color,
            roughnessFactor: def.roughness ?? 0.8,
            metallicFactor: def.metallic ?? 0.0,
          },
        });
        matNameToIdx.set(mName, idx);
      }
    }
  }

  const binParts = [bin];
  let cursor = bin.length;
  function pushBufferView(buf, target) {
    const pad = (4 - (cursor % 4)) % 4;
    if (pad) {
      binParts.push(Buffer.alloc(pad));
      cursor += pad;
    }
    const bvIdx = doc.bufferViews.length;
    const bv = { buffer: 0, byteOffset: cursor, byteLength: buf.length };
    if (target) bv.target = target;
    doc.bufferViews.push(bv);
    binParts.push(buf);
    cursor += buf.length;
    return bvIdx;
  }

  const primitives = [];
  for (const [matName, g] of builder.groups.entries()) {
    if (!g.idx.length) continue;
    const vCount = g.pos.length / 3;
    const posArr = new Float32Array(g.pos);
    let minP = [Infinity, Infinity, Infinity], maxP = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < posArr.length; i += 3) {
      for (let k = 0; k < 3; k++) {
        if (posArr[i + k] < minP[k]) minP[k] = posArr[i + k];
        if (posArr[i + k] > maxP[k]) maxP[k] = posArr[i + k];
      }
    }
    const posBuf = Buffer.from(posArr.buffer, posArr.byteOffset, posArr.byteLength);
    const posBv = pushBufferView(posBuf, 34962);
    const posAcc = doc.accessors.length;
    doc.accessors.push({
      bufferView: posBv,
      componentType: 5126,
      count: vCount,
      type: 'VEC3',
      min: minP,
      max: maxP,
    });

    const attributes = { POSITION: posAcc };
    if (!isCollider) {
      const normArr = new Float32Array(g.norm);
      const normBuf = Buffer.from(normArr.buffer, normArr.byteOffset, normArr.byteLength);
      const normBv = pushBufferView(normBuf, 34962);
      const normAcc = doc.accessors.length;
      doc.accessors.push({
        bufferView: normBv,
        componentType: 5126,
        count: vCount,
        type: 'VEC3',
      });
      attributes.NORMAL = normAcc;
    }

    const useU32 = vCount > 65535;
    const idxArr = useU32 ? new Uint32Array(g.idx) : new Uint16Array(g.idx);
    const idxBuf = Buffer.from(idxArr.buffer, idxArr.byteOffset, idxArr.byteLength);
    const idxBv = pushBufferView(idxBuf, 34963);
    const idxAcc = doc.accessors.length;
    doc.accessors.push({
      bufferView: idxBv,
      componentType: useU32 ? 5125 : 5123,
      count: idxArr.length,
      type: 'SCALAR',
    });

    const prim = { attributes, indices: idxAcc };
    if (!isCollider) {
      const mi = matNameToIdx.get(matName);
      if (mi === undefined) throw new Error(`Unknown material: ${matName}`);
      prim.material = mi;
    }
    primitives.push(prim);
  }

  const meshIdx = doc.meshes.length;
  doc.meshes.push({ name: nodeName, primitives });

  const nodeIdx = doc.nodes.length;
  doc.nodes.push({
    name: nodeName,
    mesh: meshIdx,
    extras: {
      source_object: nodeName,
      source_collection: '12  湖畔 · 教学区与场馆',
      ...extras,
    },
  });
  const activeScene = doc.scenes[doc.scene ?? 0];
  activeScene.nodes = activeScene.nodes || [];
  activeScene.nodes.push(nodeIdx);

  const newBin = Buffer.concat(binParts);
  doc.buffers[0].byteLength = newBin.length;
  return newBin;
}

// ============================================================================
// 3. 任务 1：逸仙湖纪念木船（纪中号）+ 曲岸石栏 + 登船平台与湖岸碰撞切口
// ============================================================================

function buildYixianBoatAndRailings() {
  const vis = new MeshBuilder();
  const col = new MeshBuilder();

  // Follow the surveyed bay: the carved bow faces open water, the stern meets the plaza.
  const toWorld = (u, y, v) => [
    BOAT_X + u * BOAT_COS - v * BOAT_SIN,
    y,
    BOAT_Z + u * BOAT_SIN + v * BOAT_COS,
  ];
  const cosY = BOAT_COS, sinY = BOAT_SIN;

  const M_WOOD = '纪中号 · 原木暖棕';
  const M_DARK_WOOD = '纪中号 · 深棕龙骨木';
  const M_WHITE = '纪中号 · 船舷白栏';
  const M_GOLD = '纪中号 · 菱纹浅金木';
  const M_STONE = '纪中号 · 浅灰曲岸石栏';
  const M_DECK_STONE = '纪中号 · 驳岸石板';

  // 1) 以 11 个截面放样古风木船
  // 船长 15.6m (u in [-7.8, +7.8])，中段宽 4.4m，甲板高 0.80m，船舷中段 1.55m，船首翘至 2.35m，船尾接驳甲板高 0.98m
  const sections = [
    { u: -7.8, hw: 0.95, keelY: 0.55, chineY: 0.92, gunwaleY: 1.49, deckY: 0.98 },
    { u: -6.8, hw: 1.48, keelY: 0.24, chineY: 0.62, gunwaleY: 1.57, deckY: 0.92 },
    { u: -5.4, hw: 1.92, keelY: 0.12, chineY: 0.45, gunwaleY: 1.58, deckY: 0.86 },
    { u: -3.6, hw: 2.15, keelY: 0.08, chineY: 0.38, gunwaleY: 1.52, deckY: 0.80 },
    { u: -1.8, hw: 2.22, keelY: 0.08, chineY: 0.36, gunwaleY: 1.50, deckY: 0.80 },
    { u:  0.0, hw: 2.24, keelY: 0.08, chineY: 0.36, gunwaleY: 1.50, deckY: 0.80 },
    { u:  1.8, hw: 2.20, keelY: 0.08, chineY: 0.38, gunwaleY: 1.52, deckY: 0.80 },
    { u:  3.6, hw: 2.04, keelY: 0.10, chineY: 0.44, gunwaleY: 1.62, deckY: 0.84 },
    { u:  5.2, hw: 1.72, keelY: 0.20, chineY: 0.58, gunwaleY: 1.82, deckY: 0.98 },
    { u:  6.6, hw: 1.32, keelY: 0.44, chineY: 0.86, gunwaleY: 2.08, deckY: 1.20 },
    { u:  7.8, hw: 0.92, keelY: 0.88, chineY: 1.26, gunwaleY: 2.38, deckY: 1.52 },
  ];

  // 外船壳 & 内舷板放样
  for (let i = 0; i < sections.length - 1; i++) {
    const a = sections[i], b = sections[i + 1];
    const hwA_bot = a.hw * 0.58, hwB_bot = b.hw * 0.58;
    const hwA_chi = a.hw * 0.86, hwB_chi = b.hw * 0.86;
    const wallT = 0.14;

    for (const sgn of [-1, 1]) {
      const pA0 = toWorld(a.u, a.keelY, sgn * hwA_bot);
      const pB0 = toWorld(b.u, b.keelY, sgn * hwB_bot);
      const pA1 = toWorld(a.u, a.chineY, sgn * hwA_chi);
      const pB1 = toWorld(b.u, b.chineY, sgn * hwB_chi);
      const pA2 = toWorld(a.u, a.gunwaleY, sgn * a.hw);
      const pB2 = toWorld(b.u, b.gunwaleY, sgn * b.hw);
      // 外船板（下段深木 + 上段原木暖棕）
      if (sgn > 0) {
        vis.addQuad(M_DARK_WOOD, pA0, pB0, pB1, pA1);
        vis.addQuad(M_WOOD, pA1, pB1, pB2, pA2);
      } else {
        vis.addQuad(M_DARK_WOOD, pB0, pA0, pA1, pB1);
        vis.addQuad(M_WOOD, pB1, pA1, pA2, pB2);
      }
      const topA = a.gunwaleY;
      const topB = b.gunwaleY;
      const oA = toWorld(a.u, topA, sgn * a.hw);
      const oB = toWorld(b.u, topB, sgn * b.hw);
      const iA = toWorld(a.u, topA, sgn * (a.hw - wallT));
      const iB = toWorld(b.u, topB, sgn * (b.hw - wallT));
      const dA = toWorld(a.u, a.deckY, sgn * (a.hw - wallT));
      const dB = toWorld(b.u, b.deckY, sgn * (b.hw - wallT));
      if (sgn > 0) {
        vis.addQuad(M_DARK_WOOD, oA, oB, iB, iA);
        vis.addQuad(M_WOOD, iA, iB, dB, dA);
      } else {
        vis.addQuad(M_DARK_WOOD, oB, oA, iA, iB);
        vis.addQuad(M_WOOD, iB, iA, dA, dB);
      }
    }
    // 船底板
    vis.addQuad(
      M_DARK_WOOD,
      toWorld(a.u, a.keelY, -hwA_bot),
      toWorld(b.u, b.keelY, -hwB_bot),
      toWorld(b.u, b.keelY, hwB_bot),
      toWorld(a.u, a.keelY, hwA_bot),
    );
    // 甲板面
    const dA_L = toWorld(a.u, a.deckY, -(a.hw - 0.12));
    const dA_R = toWorld(a.u, a.deckY, (a.hw - 0.12));
    const dB_L = toWorld(b.u, b.deckY, -(b.hw - 0.12));
    const dB_R = toWorld(b.u, b.deckY, (b.hw - 0.12));
    vis.addQuad(M_WOOD, dA_L, dA_R, dB_R, dB_L);
    // 甲板可通行碰撞（中段和前后甲板均可走，坡度平缓）
    col.addQuad('col', dA_L, dA_R, dB_R, dB_L);
  }

  // 船尾封板 (u = -7.8) 与 船首封板 (u = +7.8)
  const stern = sections[0];
  vis.addQuad(
    M_WOOD,
    toWorld(stern.u, stern.keelY, -stern.hw * 0.58),
    toWorld(stern.u, stern.keelY, stern.hw * 0.58),
    toWorld(stern.u, stern.deckY, stern.hw - 0.12),
    toWorld(stern.u, stern.deckY, -stern.hw + 0.12),
  );
  const bow = sections[sections.length - 1];
  vis.addQuad(
    M_WOOD,
    toWorld(bow.u, bow.keelY, bow.hw * 0.58),
    toWorld(bow.u, bow.keelY, -bow.hw * 0.58),
    toWorld(bow.u, bow.gunwaleY, -bow.hw),
    toWorld(bow.u, bow.gunwaleY, bow.hw),
  );

  // 船首招牌装饰：双菱形立体浮雕（图 1 清晰特征）
  const bowPlateU = bow.u + 0.06;
  const bowMidY = (bow.chineY + bow.gunwaleY) * 0.5 + 0.08;
  // 横条边框
  vis.addBeam(M_GOLD, toWorld(bowPlateU, bowMidY + 0.24, -0.78), toWorld(bowPlateU, bowMidY + 0.24, 0.78), 0.06, 0.05);
  vis.addBeam(M_GOLD, toWorld(bowPlateU, bowMidY - 0.24, -0.78), toWorld(bowPlateU, bowMidY - 0.24, 0.78), 0.06, 0.05);
  // 双菱形（左菱形 v=-0.34，右菱形 v=+0.34）
  for (const dv of [-0.34, 0.34]) {
    const pTop = toWorld(bowPlateU + 0.03, bowMidY + 0.19, dv);
    const pBot = toWorld(bowPlateU + 0.03, bowMidY - 0.19, dv);
    const pL = toWorld(bowPlateU + 0.03, bowMidY, dv - 0.26);
    const pR = toWorld(bowPlateU + 0.03, bowMidY, dv + 0.26);
    vis.addQuad(M_GOLD, pTop, pR, pBot, pL);
    // 菱形内凹暗心
    const iTop = toWorld(bowPlateU + 0.055, bowMidY + 0.09, dv);
    const iBot = toWorld(bowPlateU + 0.055, bowMidY - 0.09, dv);
    const iL = toWorld(bowPlateU + 0.055, bowMidY, dv - 0.12);
    const iR = toWorld(bowPlateU + 0.055, bowMidY, dv + 0.12);
    vis.addQuad(M_DARK_WOOD, iTop, iR, iBot, iL);
  }

  // 船体下方 2 座水下支撑墩（深棕/石质，立入水底 -0.45m）
  for (const pu of [-3.4, 3.2]) {
    const c = toWorld(pu, -0.08, 0);
    vis.addBoxOriented(M_DARK_WOOD, c[0], c[1], c[2], 0.95, 0.78, 2.35, cosY, sinY);
  }
  // 船首下方龙骨立板（图 1 船首水面倒影处的纵板）
  const keelFin = toWorld(6.0, 0.15, 0);
  vis.addBoxOriented(M_DARK_WOOD, keelFin[0], keelFin[1], keelFin[2], 2.2, 0.95, 0.18, cosY, sinY);

  // 2) 船舷白色矮栏杆，船尾留登船口
  const railH = 0.62;
  for (const sgn of [-1, 1]) {
    for (let i = 0; i < sections.length - 1; i++) {
      const a = sections[i], b = sections[i + 1];
      const vA = sgn * (a.hw - 0.07), vB = sgn * (b.hw - 0.07);
      // 上下两道白色横杆
      vis.addBeam(M_WHITE, toWorld(a.u, a.gunwaleY + railH, vA), toWorld(b.u, b.gunwaleY + railH, vB), 0.07, 0.07, false);
      vis.addBeam(M_WHITE, toWorld(a.u, a.gunwaleY + railH * 0.48, vA), toWorld(b.u, b.gunwaleY + railH * 0.48, vB), 0.05, 0.05, false);
      // 立柱
      const postBot = toWorld(a.u, a.gunwaleY, vA);
      const postTop = toWorld(a.u, a.gunwaleY + railH + 0.04, vA);
      vis.addBoxOriented(M_WHITE, postBot[0], (postBot[1] + postTop[1]) / 2, postBot[2], 0.09, railH + 0.04, 0.09, cosY, sinY);
      // 船舷封闭护栏碰撞墙（防玩家掉入湖中）
      const cA0 = toWorld(a.u, a.deckY, vA), cB0 = toWorld(b.u, b.deckY, vB);
      const cA1 = toWorld(a.u, a.gunwaleY + 1.15, vA), cB1 = toWorld(b.u, b.gunwaleY + 1.15, vB);
      col.addQuad('col', cA0, cB0, cB1, cA1);
      col.addQuad('col', cB0, cA0, cA1, cB1);
    }
    const pStart = toWorld(stern.u, stern.gunwaleY + railH * 0.5, sgn * (stern.hw - 0.07));
    vis.addBoxOriented(M_WHITE, pStart[0], pStart[1], pStart[2], 0.09, railH + 0.04, 0.09, cosY, sinY);
    // 末端立柱
    const last = sections[sections.length - 1];
    const pEnd = toWorld(last.u, last.gunwaleY + railH * 0.5, sgn * (last.hw - 0.07));
    vis.addBoxOriented(M_WHITE, pEnd[0], pEnd[1], pEnd[2], 0.09, railH + 0.04, 0.09, cosY, sinY);
  }
  // 船首封闭栏杆与碰撞墙
  {
    const sec = bow;
    const vL = -(sec.hw - 0.07), vR = (sec.hw - 0.07);
    vis.addBeam(M_WHITE, toWorld(sec.u, sec.gunwaleY + railH, vL), toWorld(sec.u, sec.gunwaleY + railH, vR), 0.07, 0.07);
    vis.addBeam(M_WHITE, toWorld(sec.u, sec.gunwaleY + railH * 0.48, vL), toWorld(sec.u, sec.gunwaleY + railH * 0.48, vR), 0.05, 0.05);
    const cL0 = toWorld(sec.u, sec.deckY, vL), cR0 = toWorld(sec.u, sec.deckY, vR);
    const cL1 = toWorld(sec.u, sec.gunwaleY + 1.15, vL), cR1 = toWorld(sec.u, sec.gunwaleY + 1.15, vR);
    col.addQuad('col', cL0, cR0, cR1, cL1);
    col.addQuad('col', cR0, cL0, cL1, cR1);
  }

  // Keep the ramp above the lake at the shoreline, then meet the plaza-side terrain.
  // Each section is [longitudinal coordinate, deck height, half width].
  const ramp = [
    [-7.8, stern.deckY, stern.hw - 0.12],
    [-8.8, 0.78, 1.24],
    [-10.0, 0.54, 1.32],
    [-11.2, 0.31, 1.32],
    [-12.2, 0.09, 1.32],
    [-13.4, -0.14, 1.32],
  ];
  for (let i = 0; i < ramp.length - 1; i++) {
    const [u0, y0, w0] = ramp[i];
    const [u1, y1, w1] = ramp[i + 1];
    const a = toWorld(u0, y0, -w0), b = toWorld(u0, y0, w0);
    const c = toWorld(u1, y1, w1), d = toWorld(u1, y1, -w1);
    vis.addQuad(M_DECK_STONE, a, d, c, b);
    col.addQuad('col', a, d, c, b);
    for (const side of [-1, 1]) {
      const e = toWorld(u0, y0 - 0.28, side * w0);
      const f = toWorld(u1, y1 - 0.28, side * w1);
      const g = side < 0 ? a : b, h = side < 0 ? d : c;
      vis.addQuad(M_STONE, ...(side < 0 ? [g, h, f, e] : [h, g, e, f]));
      if (i === ramp.length - 2) continue;
      vis.addBeam(M_STONE, toWorld(u0, y0 + 0.72, side * w0), toWorld(u1, y1 + 0.72, side * w1), 0.12, 0.10);
      vis.addBeam(M_STONE, toWorld(u0, y0 + 0.34, side * w0), toWorld(u1, y1 + 0.34, side * w1), 0.08, 0.08);
      vis.addBoxOriented(M_STONE, h[0], h[1] + 0.36, h[2], 0.15, 0.76, 0.15, cosY, sinY);
      const top0 = toWorld(u0, y0 + 1.23, side * w0);
      const top1 = toWorld(u1, y1 + 1.23, side * w1);
      col.addQuad('col', g, h, top1, top0);
    }
  }

  // 4) 木船两侧弧形曲岸石栏（沿逸仙湖南岸曲线布置浅色矮柱石护栏）
  const railChains = [
    [
      [-226.20, -107.58], [-223.48, -107.62], [-220.94, -106.81],
      [-218.54, -105.42], [-217.25, -102.31], [-218.13, -99.65],
      [-219.32, -96.19], [-216.65, -95.24], [-213.94, -94.26],
    ],
    [
      [-211.15, -94.37], [-210.20, -98.39], [-208.86, -102.75],
      [-207.22, -107.06], [-205.94, -109.35], [-204.70, -110.52],
      [-201.77, -111.26], [-200.86, -113.50],
    ],
  ];
  for (const chain of railChains) {
    for (let i = 0; i < chain.length - 1; i++) {
      const a = chain[i], b = chain[i + 1];
      const segLen = Math.hypot(b[0] - a[0], b[1] - a[1]);
      // 石栏基座、柱头与连续顶栏。
      const endCap = i === 0 || i === chain.length - 2;
      vis.addBeam(M_STONE, [a[0], 0.28, a[1]], [b[0], 0.28, b[1]], 0.24, 0.22, endCap);
      vis.addBeam(M_STONE, [a[0], 0.96, a[1]], [b[0], 0.96, b[1]], 0.16, 0.11, endCap);
      const steps = Math.max(1, Math.round(segLen / 2.1));
      for (let k = 0; k <= steps; k++) {
        if (i > 0 && k === 0) continue;
        const t = k / steps;
        const px = a[0] + (b[0] - a[0]) * t;
        const pz = a[1] + (b[1] - a[1]) * t;
        vis.addBoxOriented(M_STONE, px, 0.60, pz, 0.18, 0.84, 0.18);
      }
    }
  }

  const entryStart = toWorld(-13.4, -0.12, 0);
  const deckWalk = toWorld(0, 0.82, 0);

  return {
    vis,
    col,
    materials: {
      [M_WOOD]: { color: [0.32, 0.165, 0.085, 1.0], roughness: 0.78, metallic: 0.0 },
      [M_DARK_WOOD]: { color: [0.14, 0.072, 0.036, 1.0], roughness: 0.84, metallic: 0.0 },
      [M_WHITE]: { color: [0.80, 0.79, 0.75, 1.0], roughness: 0.68, metallic: 0.0 },
      [M_GOLD]: { color: [0.58, 0.42, 0.20, 1.0], roughness: 0.62, metallic: 0.08 },
      [M_STONE]: { color: [0.64, 0.62, 0.56, 1.0], roughness: 0.84, metallic: 0.0 },
      [M_DECK_STONE]: { color: [0.44, 0.42, 0.37, 1.0], roughness: 0.86, metallic: 0.0 },
    },
    coords: {
      boat_position: [BOAT_X, 0.8, BOAT_Z],
      boat_deck_walk_pos: deckWalk.map((v) => +v.toFixed(3)),
      boat_boarding_walk_pos: entryStart.map((v) => +v.toFixed(3)),
    },
  };
}

// ============================================================================
// 4. 任务 2：物理楼主体补建 + 屋顶错层女儿墙 + 白色“1934”立体字样
// ============================================================================

function buildPhysicsBuilding() {
  const vis = new MeshBuilder();
  const col = new MeshBuilder();

  // 建筑长 35.0m、宽 14.6m，按现有北侧校道走向偏转 +11°。
  const cx = -165.0, cz = -107.5;
  const angle = 11 * Math.PI / 180;
  const cosA = Math.cos(angle), sinA = Math.sin(angle);

  const L = 35.0, W = 14.6;
  const plinthH = 0.45;
  const floorH = 3.60;
  const floors = 4;
  const roofY = plinthH + floors * floorH; // 14.85m

  // 复用图书馆同色系材质（保护调色板去重）+ 1 个纯浅白 1934 字片材质
  const M_BRICK = '图书馆 · 红砖主体';
  const M_DARK_BRICK = '图书馆 · 楼梯间暗红砖';
  const M_STONE = '图书馆 · 近水灰石基座';
  const M_WHITE = '图书馆 · 外挑白色平台';
  const M_FRAME = '图书馆 · 蓝灰钢窗框';
  const M_GLASS = '图书馆 · 深蓝横窗玻璃';
  const M_ROOF = '图书馆 · 浅灰平屋面';
  const M_TILE = '图书馆 · 塔楼青灰绿瓦';
  const M_RIDGE = '图书馆 · 塔楼深绿瓦脊';
  const M_1934 = '物理楼 · 屋顶白色1934';

  const box = (mat, lx, ly, lz, sx, sy, sz, addToCol = false) => {
    const wx = cx + lx * cosA - lz * sinA;
    const wz = cz + lx * sinA + lz * cosA;
    vis.addBoxOriented(mat, wx, ly, wz, sx, sy, sz, cosA, sinA);
    if (addToCol) col.addBoxOriented('col', wx, ly, wz, sx, sy, sz, cosA, sinA);
  };

  // 1) 基座（埋入 -0.40m 防悬空）+ 主体红砖体量
  box(M_STONE, 0, (-0.40 + plinthH) / 2, 0, L + 0.36, plinthH + 0.40, W + 0.36);
  box(M_BRICK, 0, (plinthH + roofY) / 2, 0, L, roofY - plinthH, W);
  // 建筑主体碰撞盒
  col.addBoxOriented('col', cx, (roofY - 0.40) / 2, cz, L + 0.2, roofY + 0.40, W + 0.2, cosA, sinA);

  // 屋顶浅灰平屋面盖板
  box(M_ROOF, 0, roofY + 0.02, 0, L - 0.4, 0.04, W - 0.4);

  // 2) 南北长立面（各 4 层白窗带 + 连续水平白色窗台/遮阳板 + 竖向窗棂）
  const bayCount = 9;
  const baySpan = (L - 2.2) / bayCount;
  for (const side of [-1, 1]) {
    const faceZ = side * (W / 2);
    for (let f = 0; f < floors; f++) {
      const fy = plinthH + f * floorH;
      // 连续白色水平窗台板与遮阳檐带（还原图 3 强横向红白节奏）
      box(M_WHITE, 0, fy + 0.92, faceZ + side * 0.14, L + 0.24, 0.16, 0.32);
      box(M_WHITE, 0, fy + 2.86, faceZ + side * 0.18, L + 0.28, 0.16, 0.40);
      // 连续深蓝玻璃横窗带
      box(M_GLASS, 0, fy + 1.89, faceZ + side * 0.04, L - 1.8, 1.78, 0.10);
      // 窗间红砖壁柱 & 细竖向钢窗框
      for (let b = 0; b <= bayCount; b++) {
        const bx = -L / 2 + 1.1 + b * baySpan;
        box(M_BRICK, bx, fy + 1.89, faceZ + side * 0.09, 0.42, 1.82, 0.20);
        if (b < bayCount) {
          const mx = bx + baySpan * 0.5;
          box(M_FRAME, mx, fy + 1.89, faceZ + side * 0.08, 0.08, 1.78, 0.10);
        }
      }
    }
    // 顶部白色檐口线脚
    box(M_WHITE, 0, roofY + 0.05, faceZ + side * 0.22, L + 0.50, 0.22, 0.48);
  }

  // 东西山墙立面（白色水平腰线 + 居中双联窗）
  for (const end of [-1, 1]) {
    const faceX = end * (L / 2);
    for (let f = 0; f < floors; f++) {
      const fy = plinthH + f * floorH;
      box(M_WHITE, faceX + end * 0.12, fy + 0.92, 0, 0.28, 0.16, W + 0.24);
      box(M_WHITE, faceX + end * 0.14, fy + 2.86, 0, 0.32, 0.16, W + 0.24);
      for (const wz of [-3.2, 3.2]) {
        box(M_GLASS, faceX + end * 0.04, fy + 1.89, wz, 0.10, 1.76, 3.2);
        box(M_FRAME, faceX + end * 0.08, fy + 1.89, wz, 0.10, 1.76, 0.08);
      }
    }
    box(M_WHITE, faceX + end * 0.20, roofY + 0.05, 0, 0.44, 0.22, W + 0.44);
  }

  // 北侧主入口门廊雨棚与两级入口平台（面向北侧校道 -Z 方向）
  box(M_WHITE, -1.2, plinthH + 3.10, -W / 2 - 1.05, 6.4, 0.28, 2.2);
  box(M_DARK_BRICK, -1.2 - 2.6, plinthH + 1.55, -W / 2 - 1.85, 0.48, 3.10, 0.48);
  box(M_DARK_BRICK, -1.2 + 2.6, plinthH + 1.55, -W / 2 - 1.85, 0.48, 3.10, 0.48);
  // 入口平台与缓坡，坡底接现有地面。
  box(M_STONE, -1.2, 0.225, -W / 2 - 0.95, 6.2, 0.45, 1.9, true);
  const entryPoint = (x, y, z) => [cx + x * cosA - z * sinA, y, cz + x * sinA + z * cosA];
  const entryA = entryPoint(-4.3, -0.15, -11.2), entryB = entryPoint(1.9, -0.15, -11.2);
  const entryC = entryPoint(1.9, 0.45, -9.2), entryD = entryPoint(-4.3, 0.45, -9.2);
  vis.addQuad(M_STONE, entryA, entryD, entryC, entryB);
  col.addQuad('col', entryA, entryD, entryC, entryB);
  const entryBase = (p) => [p[0], -0.24, p[2]];
  vis.addQuad(M_STONE, entryA, entryBase(entryA), entryBase(entryD), entryD);
  vis.addQuad(M_STONE, entryB, entryC, entryBase(entryC), entryBase(entryB));
  vis.addQuad(M_STONE, entryA, entryB, entryBase(entryB), entryBase(entryA));

  // 3) 屋顶错层女儿墙（四周红砖墙 + 白色压顶）
  const paraT = 0.36;
  for (const side of [-1, 1]) {
    const z = side * (W - paraT) / 2;
    for (const [start, end, height] of [[-L / 2, -6, 1.26], [-6, L / 2, 0.96]]) {
      box(M_BRICK, (start + end) / 2, roofY + height / 2, z, end - start, height, paraT);
      box(M_WHITE, (start + end) / 2, roofY + height + 0.06, z, end - start, 0.12, paraT + 0.16);
    }
  }
  for (const [side, height] of [[-1, 1.26], [1, 0.96]]) {
    const x = side * (L - paraT) / 2;
    box(M_BRICK, x, roofY + height / 2, 0, paraT, height, W - 2 * paraT);
    box(M_WHITE, x, roofY + height + 0.06, 0, paraT + 0.16, 0.12, W - 2 * paraT - 0.16);
  }

  // 4) 屋顶错层高起梯间 + 孔雀绿瓦小坡檐口（西端主梯间 + 北侧东段次梯间，复现图 3 错落屋顶）
  const buildPenthouse = (px, pz, pw, pd, ph) => {
    box(M_BRICK, px, roofY + ph / 2, pz, pw, ph, pd);
    box(M_WHITE, px, roofY + ph + 0.08, pz, pw + 0.34, 0.16, pd + 0.34);
    // 孔雀绿瓦双坡顶
    const eaveY = roofY + ph + 0.14;
    const ridgeY = eaveY + 0.85;
    const hw = pw / 2 + 0.36, hd = pd / 2 + 0.36;
    const pt = (lx, ly, lz) => [
      cx + (px + lx) * cosA - (pz + lz) * sinA,
      ly,
      cz + (px + lx) * sinA + (pz + lz) * cosA,
    ];
    // 南北双坡
    vis.addQuad(M_TILE, pt(-hw, eaveY, hd), pt(hw, eaveY, hd), pt(hw, ridgeY, 0), pt(-hw, ridgeY, 0));
    vis.addQuad(M_TILE, pt(hw, eaveY, -hd), pt(-hw, eaveY, -hd), pt(-hw, ridgeY, 0), pt(hw, ridgeY, 0));
    // 东西山墙三角
    vis.addTri(M_BRICK, pt(-hw + 0.25, eaveY, -hd + 0.25), pt(-hw + 0.25, eaveY, hd - 0.25), pt(-hw + 0.25, ridgeY, 0));
    vis.addTri(M_BRICK, pt(hw - 0.25, eaveY, hd - 0.25), pt(hw - 0.25, eaveY, -hd + 0.25), pt(hw - 0.25, ridgeY, 0));
    // 正脊
    vis.addBeam(M_RIDGE, pt(-hw, ridgeY + 0.04, 0), pt(hw, ridgeY + 0.04, 0), 0.18, 0.14);
  };
  buildPenthouse(-12.8, -1.8, 6.2, 6.4, 2.55);
  buildPenthouse(-11.2, 4.2, 4.4, 3.6, 1.85);

  // 5) 屋顶表面上浮 0.06m 铺设浅白色 “1934” 立体字片（天台东半段平坦区域，俯拍极清晰且零 Z-fighting）
  // 天台顶面 roofY + 0.04 = 14.89m，字片底面 yBase = 14.95m（净上浮 0.06m），厚 0.14m
  const textY = roofY + 0.04 + 0.06 + 0.07; // 中心高度 15.02m，底面 14.95m，顶面 15.09m
  const textT = 0.14;
  // 局部坐标：在 x in [-5.8, +14.2] (宽 20m), z in [-3.4, +3.4] 居中排布 "1934"
  // 字高 H = 5.4m (z: -2.7 .. +2.7)，单字宽 3.4m，笔画宽 sw = 0.78m
  const sw = 0.78;
  const charH = 5.4;
  const halfH = charH / 2;
  const strokes = [];
  const stroke = (x0, z0, x1, z1) => strokes.push([
    Math.min(x0, x1) - sw / 2, Math.max(x0, x1) + sw / 2,
    Math.min(z0, z1) - sw / 2, Math.max(z0, z1) + sw / 2,
  ]);
  const emitDigit = () => {
    const xs = [...new Set(strokes.flatMap((s) => s.slice(0, 2)))].sort((a, b) => a - b);
    const zs = [...new Set(strokes.flatMap((s) => s.slice(2)))].sort((a, b) => a - b);
    const cells = xs.slice(1).map((x, i) => zs.slice(1).map((z, j) =>
      strokes.some(([a, b, c, d]) => x <= b && xs[i] >= a && z <= d && zs[j] >= c)));
    const at = (x, y, z) => [cx + x * cosA - z * sinA, y, cz + x * sinA + z * cosA];
    // 相交笔画只生成一层表面，避免同高面闪烁。
    for (let i = 0; i < xs.length - 1; i++) {
      for (let j = 0; j < zs.length - 1; j++) {
        if (!cells[i][j]) continue;
        const corners = [[xs[i], zs[j]], [xs[i], zs[j + 1]], [xs[i + 1], zs[j + 1]], [xs[i + 1], zs[j]]];
        const top = corners.map(([x, z]) => at(x, textY + textT / 2, z));
        const bottom = corners.map(([x, z]) => at(x, textY - textT / 2, z));
        vis.addQuad(M_1934, ...top);
        vis.addQuad(M_1934, ...bottom.slice().reverse());
        const neighbors = [cells[i - 1]?.[j], cells[i][j + 1], cells[i + 1]?.[j], cells[i][j - 1]];
        for (let k = 0; k < 4; k++) {
          if (neighbors[k]) continue;
          const next = (k + 1) % 4;
          vis.addQuad(M_1934, top[next], top[k], bottom[k], bottom[next]);
        }
      }
    }
    strokes.length = 0;
  };

  // 数字 '1'（中心 x = -4.2）
  {
    const ox = -4.2;
    stroke(ox, -halfH, ox, halfH); // 主竖
    stroke(ox - 1.0, -halfH, ox, -halfH); // 顶左撇
    stroke(ox - 1.1, halfH, ox + 1.1, halfH); // 底横座
    emitDigit();
  }
  // 数字 '9'（中心 x = +0.6）
  {
    const ox = 0.6, hw = 1.45;
    stroke(ox - hw, -halfH, ox + hw, -halfH); // 顶横
    stroke(ox - hw, 0, ox + hw, 0); // 中横
    stroke(ox - hw, halfH, ox + hw, halfH); // 底横
    stroke(ox - hw, -halfH, ox - hw, 0); // 左上竖
    stroke(ox + hw, -halfH, ox + hw, halfH); // 右整竖
    emitDigit();
  }
  // 数字 '3'（中心 x = +5.6）
  {
    const ox = 5.6, hw = 1.45;
    stroke(ox - hw, -halfH, ox + hw, -halfH); // 顶横
    stroke(ox - hw * 0.7, 0, ox + hw, 0); // 中横
    stroke(ox - hw, halfH, ox + hw, halfH); // 底横
    stroke(ox + hw, -halfH, ox + hw, halfH); // 右整竖
    emitDigit();
  }
  // 数字 '4'（中心 x = +10.6）
  {
    const ox = 10.6, hw = 1.50;
    stroke(ox - hw, -halfH, ox - hw, 0.35); // 左上竖
    stroke(ox - hw, 0.35, ox + hw, 0.35); // 中横
    stroke(ox + hw * 0.55, -halfH, ox + hw * 0.55, halfH); // 右整竖
    emitDigit();
  }

  // 计算北侧入口合法地面 walk_pos
  const walkLocalX = -1.2, walkLocalZ = -10.04;
  const walkX = cx + walkLocalX * cosA - walkLocalZ * sinA;
  const walkZ = cz + walkLocalX * sinA + walkLocalZ * cosA;

  return {
    vis,
    col,
    materials: {
      [M_1934]: { color: [0.90, 0.90, 0.88, 1.0], roughness: 0.65, metallic: 0.0 },
    },
    coords: {
      physics_position: [cx, 0.45, cz],
      physics_walk_pos: [+walkX.toFixed(4), 0.218, +walkZ.toFixed(4)],
    },
  };
}

// ============================================================================
// 5. 任务 3：图书馆（弧形红楼）屋顶退台柱廊与绿瓦连廊
// ============================================================================

function buildLibraryRoofAdditions() {
  const vis = new MeshBuilder();

  // 全部 100% 复用现有图书馆材质，零新增材质
  const M_BRICK = '图书馆 · 红砖主体';
  const M_DARK_BRICK = '图书馆 · 楼梯间暗红砖';
  const M_WHITE = '图书馆 · 外挑白色平台';
  const M_FRAME = '图书馆 · 蓝灰钢窗框';
  const M_GLASS = '图书馆 · 深蓝横窗玻璃';
  const M_ROOF = '图书馆 · 浅灰平屋面';
  const M_TILE = '图书馆 · 塔楼青灰绿瓦';
  const M_RIDGE = '图书馆 · 塔楼深绿瓦脊';

  const roofY = 15.60;
  const setbackH = 3.15;
  const setbackTop = roofY + setbackH; // 18.75m

  // 实测现有图书馆平屋面临水弧形外缘顶点（由北向南：[5]..[17]）
  const lakeArc = [
    [-174.54, -188.27], // 0 (北端)
    [-174.47, -184.29], // 1
    [-174.86, -181.14], // 2
    [-175.87, -177.95], // 3
    [-177.88, -174.41], // 4
    [-180.13, -171.96], // 5
    [-183.07, -169.34], // 6
    [-185.87, -166.22], // 7
    [-188.04, -163.22], // 8
    [-189.68, -159.59], // 9
    [-191.00, -155.31], // 10
    [-191.66, -151.09], // 11
    [-191.36, -146.15], // 12 (南端近楼梯塔)
  ];

  // 计算每个弧点的向内法向（指向屋面东侧内部）
  function offsetPolyline(pts, dist) {
    const out = [];
    for (let i = 0; i < pts.length; i++) {
      const pPrev = pts[Math.max(0, i - 1)];
      const pNext = pts[Math.min(pts.length - 1, i + 1)];
      const tx = pNext[0] - pPrev[0], tz = pNext[1] - pPrev[1];
      const len = Math.hypot(tx, tz) || 1;
      // 弧线从北向南（+Z 方向），向东（+X 方向）的法向为 (tz/len, -tx/len)
      let nx = tz / len, nz = -tx / len;
      if (nx < 0) { nx = -nx; nz = -nz; }
      out.push([pts[i][0] + nx * dist, pts[i][1] + nz * dist]);
    }
    return out;
  }

  // 1) 弧形白色架空柱廊与屋顶框架（覆盖全弧段 0..12，向内缩进 2.4m 为柱列线，5.2m 为后檐线）
  const colFront = offsetPolyline(lakeArc, 2.4);
  const colBack = offsetPolyline(lakeArc, 6.2);

  for (let i = 0; i < lakeArc.length; i++) {
    const f = colFront[i], b = colBack[i];
    // 白色方柱（前排柱廊立柱）
    vis.addBoxOriented(M_WHITE, f[0], roofY + setbackH / 2, f[1], 0.42, setbackH, 0.42);
    // 顶部横向白色连梁（连接前柱与后檐）
    vis.addBeam(M_WHITE, [f[0], setbackTop - 0.14, f[1]], [b[0], setbackTop - 0.14, b[1]], 0.32, 0.34);
  }
  for (let i = 0; i < lakeArc.length - 1; i++) {
    const f0 = colFront[i], f1 = colFront[i + 1];
    const b0 = colBack[i], b1 = colBack[i + 1];
    // 连续弧形白色顶挑梁（前梁 + 后梁 + 矮栏杆横带）
    vis.addBeam(M_WHITE, [f0[0], setbackTop - 0.12, f0[1]], [f1[0], setbackTop - 0.12, f1[1]], 0.44, 0.38);
    vis.addBeam(M_WHITE, [b0[0], setbackTop - 0.12, b0[1]], [b1[0], setbackTop - 0.12, b1[1]], 0.36, 0.34);
    // 柱廊底部白色矮女儿墙
    vis.addBeam(M_WHITE, [f0[0], roofY + 0.50, f0[1]], [f1[0], roofY + 0.50, f1[1]], 0.22, 0.96);
  }

  // 2) 弧形屋面退台红砖主体（覆盖中南核心弧段 3..11，夹在 colFront 内退 1.1m 与 colBack 内退 1.8m 之间）
  const wallOuter = offsetPolyline(lakeArc.slice(3, 12), 3.6);
  const wallInner = offsetPolyline(lakeArc.slice(3, 12), 8.2);
  const nW = wallOuter.length;
  for (let i = 0; i < nW - 1; i++) {
    const o0 = wallOuter[i], o1 = wallOuter[i + 1];
    const i0 = wallInner[i], i1 = wallInner[i + 1];
    // 外立面红砖下墙 + 深蓝高窗带 + 上檐红砖墙
    vis.addQuad(M_BRICK, [o0[0], roofY, o0[1]], [o1[0], roofY, o1[1]], [o1[0], roofY + 1.05, o1[1]], [o0[0], roofY + 1.05, o0[1]]);
    vis.addQuad(M_GLASS, [o0[0], roofY + 1.05, o0[1]], [o1[0], roofY + 1.05, o1[1]], [o1[0], roofY + 2.45, o1[1]], [o0[0], roofY + 2.45, o0[1]]);
    vis.addQuad(M_BRICK, [o0[0], roofY + 2.45, o0[1]], [o1[0], roofY + 2.45, o1[1]], [o1[0], setbackTop, o1[1]], [o0[0], setbackTop, o0[1]]);
    // 内侧（东侧）红砖后墙
    vis.addQuad(M_BRICK, [i1[0], roofY, i1[1]], [i0[0], roofY, i0[1]], [i0[0], setbackTop, i0[1]], [i1[0], setbackTop, i1[1]]);
    // 退台平屋顶板 + 外挑白色檐口
    vis.addQuad(M_ROOF, [o0[0], setbackTop, o0[1]], [o1[0], setbackTop, o1[1]], [i1[0], setbackTop, i1[1]], [i0[0], setbackTop, i0[1]]);
    vis.addBeam(M_WHITE, [o0[0], setbackTop + 0.08, o0[1]], [o1[0], setbackTop + 0.08, o1[1]], 0.65, 0.22);
    // 竖向钢窗棂
    const mx = (o0[0] + o1[0]) * 0.5, mz = (o0[1] + o1[1]) * 0.5;
    vis.addBoxOriented(M_FRAME, mx, roofY + 1.75, mz, 0.10, 1.40, 0.10);
  }
  // 退台两端封墙
  vis.addQuad(M_BRICK, [wallInner[0][0], roofY, wallInner[0][1]], [wallOuter[0][0], roofY, wallOuter[0][1]], [wallOuter[0][0], setbackTop, wallOuter[0][1]], [wallInner[0][0], setbackTop, wallInner[0][1]]);
  vis.addQuad(M_BRICK, [wallOuter[nW - 1][0], roofY, wallOuter[nW - 1][1]], [wallInner[nW - 1][0], roofY, wallInner[nW - 1][1]], [wallInner[nW - 1][0], setbackTop, wallInner[nW - 1][1]], [wallOuter[nW - 1][0], setbackTop, wallOuter[nW - 1][1]]);

  // 3) 弧形主体与临水楼梯塔之间的双坡孔雀绿瓦连廊，搭接处略低于原瓦面。
  // 楼梯塔绿瓦屋顶实测东端脊点 (-190.84, 20.20, -142.74)，檐口 18.96m，轴线方向沿楼梯塔主轴向东延伸 9.2m
  // 塔楼轴向量: from (-204.70, -140.70) to (-190.84, -142.74) -> dx=+13.86, dz=-2.04 -> unit=(0.9893, -0.1456)
  // 横向（宽方向）unit=(-0.1456, -0.9893)，半宽 3.60m
  const axX = 0.9893, axZ = -0.1456;
  const perpX = 0.1456, perpZ = 0.9893;
  const gStartX = -190.90, gStartZ = -142.73; // 略微搭接原塔顶 0.1m 零缝隙
  const gLen = 9.4;
  const gHalfW = 3.62;
  const gEaveY = 18.925;
  const gRidgeY = 20.165;
  const gPt = (along, across, y) => [
    gStartX + axX * along + perpX * across,
    y,
    gStartZ + axZ * along + perpZ * across,
  ];
  // 连廊双坡青灰绿瓦屋面（北坡 + 南坡）
  vis.addQuad(M_TILE, gPt(0, 0, gRidgeY), gPt(gLen, 0, gRidgeY), gPt(gLen, -gHalfW, gEaveY), gPt(0, -gHalfW, gEaveY));
  vis.addQuad(M_TILE, gPt(gLen, 0, gRidgeY), gPt(0, 0, gRidgeY), gPt(0, gHalfW, gEaveY), gPt(gLen, gHalfW, gEaveY));
  for (let i = 1; i <= 6; i++) {
    const along = gLen * i / 7;
    for (const side of [-1, 1]) {
      vis.addBeam(M_RIDGE, gPt(along, side * gHalfW, gEaveY + 0.015),
        gPt(along, 0, gRidgeY + 0.015), 0.035, 0.035);
    }
  }
  // 瓦脊与白色封檐博风板
  vis.addBeam(M_RIDGE, gPt(-0.1, 0, gRidgeY + 0.03), gPt(gLen + 0.1, 0, gRidgeY + 0.03), 0.16, 0.14);
  vis.addBeam(M_WHITE, gPt(gLen, -gHalfW, gEaveY), gPt(gLen, 0, gRidgeY), 0.14, 0.14);
  vis.addBeam(M_WHITE, gPt(gLen, gHalfW, gEaveY), gPt(gLen, 0, gRidgeY), 0.14, 0.14);
  // 东端红砖山花三角
  vis.addTri(M_BRICK, gPt(gLen - 0.15, -gHalfW + 0.2, gEaveY), gPt(gLen - 0.15, gHalfW - 0.2, gEaveY), gPt(gLen - 0.15, 0, gRidgeY - 0.04));
  // 连廊两侧红砖立柱与白色檐梁（撑在屋面 15.60m 至檐口 18.96m）
  for (const sgn of [-1, 1]) {
    const across = sgn * (gHalfW - 0.38);
    vis.addBeam(M_WHITE, gPt(0.1, across, gEaveY - 0.14), gPt(gLen - 0.1, across, gEaveY - 0.14), 0.36, 0.32);
    for (const along of [1.2, 4.8, 8.6]) {
      const p = gPt(along, across, (roofY + gEaveY) / 2);
      vis.addBoxOriented(M_BRICK, p[0], p[1], p[2], 0.48, gEaveY - roofY, 0.48);
    }
    // 连廊侧窗框与半高红砖栏板
    vis.addQuad(
      M_BRICK,
      gPt(0.4, across, roofY), gPt(gLen - 0.4, across, roofY),
      gPt(gLen - 0.4, across, roofY + 1.15), gPt(0.4, across, roofY + 1.15),
    );
  }

  // 4) 强化屋面四周女儿墙压顶 & 楼梯塔侧面斜向楼梯跑段轮廓
  const eastAndEndEdges = [
    [[-189.43, -131.78], [-153.80, -137.07]],
    [[-153.80, -137.07], [-164.16, -202.12]],
    [[-164.16, -202.12], [-176.57, -200.15]],
    [[-176.57, -200.15], [-174.54, -188.27]],
  ];
  for (const [a, b] of eastAndEndEdges) {
    vis.addBeam(M_BRICK, [a[0], roofY + 0.69, a[1]], [b[0], roofY + 0.69, b[1]], 0.32, 0.28);
    vis.addBeam(M_WHITE, [a[0], roofY + 0.88, a[1]], [b[0], roofY + 0.88, b[1]], 0.42, 0.16);
  }
  // 临水楼梯塔南北两侧斜向室外楼梯跑段轮廓（5 层，每层 3.20m）
  for (let lv = 0; lv < 5; lv++) {
    const y0 = 0.32 + lv * 3.20 + 0.15;
    const y1 = y0 + 1.60;
    const y2 = y0 + 3.20;
    // 沿楼梯塔内侧靠近南北两面添加斜向混凝土梯板轮廓
    vis.addBeam(M_WHITE, gPt(-12.2, 2.85, y0), gPt(-5.4, 2.85, y1), 0.24, 0.28);
    vis.addBeam(M_WHITE, gPt(-5.4, -2.85, y1), gPt(-12.2, -2.85, y2), 0.24, 0.28);
    // 暗红砖中间平台梁
    vis.addBeam(M_DARK_BRICK, gPt(-5.0, -3.1, y1), gPt(-5.0, 3.1, y1), 0.42, 0.32);
  }

  return { vis };
}

// ============================================================================
// 6. 精确切开逸仙湖旧岸线阻挡碰撞（木船登船口 + 浣霞亭西岸桥口）
// ============================================================================

// Split along a plane in world or boat-local XZ, interpolating Y at the cut.
function splitPolygon(poly, distance) {
  const inside = [], outside = [];
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length];
    const da = distance(a), db = distance(b);
    (da >= 0 ? inside : outside).push(a);
    if ((da >= 0) !== (db >= 0)) {
      const t = da / (da - db);
      const p = a.map((value, axis) => value + t * (b[axis] - value));
      inside.push(p);
      outside.push(p);
    }
  }
  return { inside, outside };
}

function subtractOpening(triangle, project, [minX, maxX, minZ, maxZ]) {
  const planes = [
    (p) => project(p)[0] - minX, (p) => maxX - project(p)[0],
    (p) => project(p)[1] - minZ, (p) => maxZ - project(p)[1],
  ];
  const kept = [];
  let poly = triangle;
  for (const plane of planes) {
    const { inside, outside } = splitPolygon(poly, plane);
    if (outside.length >= 3) kept.push(outside);
    if (inside.length < 3) return { cut: false, kept: [triangle] };
    poly = inside;
  }
  // A boundary touch alone must not split an intact triangle.
  const a = poly[0];
  const hasArea = poly.slice(1, -1).some((b, i) => {
    const c = poly[i + 2];
    const [x, y, z] = b.map((n, k) => n - a[k]);
    const [u, v, w] = c.map((n, k) => n - a[k]);
    return Math.hypot(y * w - z * v, z * u - x * w, x * v - y * u) > 1e-8;
  });
  return hasArea ? { cut: true, kept } : { cut: false, kept: [triangle] };
}

function worldMeshes(doc) {
  const result = [];
  function visit(id, parent, parentId) {
    const node = doc.nodes[id];
    const matrix = mat4Mul(parent, nodeLocalMatrix(node));
    if (node.mesh !== undefined) result.push({ node, id, parentId, matrix });
    for (const child of node.children ?? []) visit(child, matrix, id);
  }
  for (const root of doc.scenes[doc.scene ?? 0].nodes ?? []) visit(root, mat4Identity(), null);
  return result;
}

function cutYixianLakeCollider(draco, doc, bin) {
  const target = worldMeshes(doc).find(({ node }) =>
    node.name === NODE_LAKE_COL_ORIG || node.extras?.source_object === NODE_LAKE_COL_ORIG);
  if (!target) throw new Error(`Missing collider: ${NODE_LAKE_COL_ORIG}`);
  const { node, id, parentId, matrix } = target;
  if (node.extras?.lakeCutVersion === LAKE_CUT_VERSION) return { bin, stats: node.extras.lakeCutStats };
  if (node.children?.length || doc.meshes[node.mesh].primitives.length !== 1) {
    throw new Error('Unexpected original lake collision layout');
  }
  const prim = doc.meshes[node.mesh].primitives[0];
  const { positions, indices } = decodePrimitivePositionsIndices(draco, doc, bin, prim);
  const points = [];
  for (let i = 0; i < positions.length; i += 3) {
    points.push(transformPt(matrix, positions[i], positions[i + 1], positions[i + 2]));
  }

  const stats = { original_tris: indices.length / 3, boat: 0, pavilion_approach: 0,
    pavilion_platform: 0, untouched_ground_tris: 0 };
  const xz = ([x, , z]) => [x, z];
  const openings = [
    ['boat', boatLocal, [-12.2, -8.8, -1.37, 1.37]],
    ['pavilion_approach', xz, PAVILION_APPROACH],
    ['pavilion_platform', xz, PAVILION_PLATFORM],
  ];
  const group = { pos: [], norm: [], idx: [] };
  const vertexIndex = new Map();
  function addPoint(p) {
    const point = p.map(Math.fround);
    const key = point.join(',');
    if (!vertexIndex.has(key)) {
      vertexIndex.set(key, group.pos.length / 3);
      group.pos.push(...point);
    }
    group.idx.push(vertexIndex.get(key));
  }

  for (let i = 0; i < indices.length; i += 3) {
    const tri = [points[indices[i]], points[indices[i + 1]], points[indices[i + 2]]];
    // The surveyed bank barrier is a beam with just two Y levels. Preserve
    // the path beams (including their sides) and all other ground triangles.
    const wall = tri.every(([, y]) => Math.abs(y - 0.608) < 0.012 || Math.abs(y + 0.181) < 0.012);
    let pieces = [tri];
    if (wall) {
      for (const [name, project, range] of openings) {
        const result = subtractOpening(tri, project, range);
        if (!result.cut) continue;
        stats[name]++;
        pieces = result.kept;
        break;
      }
    } else {
      stats.untouched_ground_tris++;
    }
    for (const piece of pieces) {
      for (let j = 1; j + 1 < piece.length; j++) {
        addPoint(piece[0]); addPoint(piece[j]); addPoint(piece[j + 1]);
      }
    }
  }
  if (!stats.boat || !(stats.pavilion_approach + stats.pavilion_platform)) {
    throw new Error('Both lake access points must intersect the original barrier');
  }

  const parent = parentId === null ? doc.scenes[doc.scene ?? 0] : doc.nodes[parentId];
  const children = parentId === null ? 'nodes' : 'children';
  parent[children] = parent[children].filter((child) => child !== id);
  stats.kept_tris = group.idx.length / 3;
  const builder = new MeshBuilder();
  builder.groups.set('col', group);
  return {
    bin: appendMeshNode(doc, bin, builder, NODE_LAKE_COL_ORIG, null, {
      isCollider: true,
      extras: { ...node.extras, lakeCutVersion: LAKE_CUT_VERSION, lakeCutStats: stats },
    }),
    stats,
  };
}

// Re-emit legacy collider primitives losslessly using only positions and indices.
// Dropping the glTF attribute references alone would leave normals/UVs in Draco.
function removeColliderShadingAttributes(draco, doc, bin) {
  const parts = [bin];
  let cursor = bin.length;
  function accessor(array, componentType, type, width, target) {
    const offset = Math.ceil(cursor / 4) * 4;
    if (offset !== cursor) parts.push(Buffer.alloc(offset - cursor));
    const bufferView = doc.bufferViews.length;
    const bytes = Buffer.from(array.buffer, array.byteOffset, array.byteLength);
    parts.push(bytes);
    cursor = offset + bytes.length;
    doc.bufferViews.push({ buffer: 0, byteOffset: offset, byteLength: bytes.length, target });
    const id = doc.accessors.length;
    const data = { bufferView, componentType, type, count: array.length / width };
    if (width === 3) {
      data.min = [Infinity, Infinity, Infinity];
      data.max = [-Infinity, -Infinity, -Infinity];
      for (let i = 0; i < array.length; i++) {
        const axis = i % 3;
        data.min[axis] = Math.min(data.min[axis], array[i]);
        data.max[axis] = Math.max(data.max[axis], array[i]);
      }
    }
    doc.accessors.push(data);
    return id;
  }

  for (const mesh of doc.meshes) for (const prim of mesh.primitives) {
    const dracoAttributes = prim.extensions?.KHR_draco_mesh_compression?.attributes;
    if (Object.keys(prim.attributes).length === 1 && prim.indices !== undefined &&
        (!dracoAttributes || Object.keys(dracoAttributes).length === 1)) continue;
    const { positions, indices } = decodePrimitivePositionsIndices(draco, doc, bin, prim);
    const useU32 = positions.length / 3 > 65536;
    prim.attributes = { POSITION: accessor(positions, 5126, 'VEC3', 3, 34962) };
    prim.indices = accessor(useU32 ? indices : Uint16Array.from(indices), useU32 ? 5125 : 5123, 'SCALAR', 1, 34963);
    delete prim.extensions;
  }
  return Buffer.concat(parts);
}

// ============================================================================
// 7. 主流程：生成、嫁接、全图 GC、落盘与自检
// ============================================================================

function triangleCount(doc) {
  return doc.meshes.reduce((sum, mesh) => sum + mesh.primitives.reduce((total, p) =>
    total + (doc.accessors[p.indices ?? p.attributes.POSITION].count / 3), 0), 0);
}

function nodeBounds(doc, name) {
  const node = doc.nodes.find((n) => n.name === name);
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const p of doc.meshes[node.mesh].primitives) {
    const bounds = doc.accessors[p.attributes.POSITION];
    for (let k = 0; k < 3; k++) {
      min[k] = Math.min(min[k], bounds.min[k]);
      max[k] = Math.max(max[k], bounds.max[k]);
    }
  }
  return { min, max };
}

function validateGlb(draco, file, buffer, isCollider) {
  const { doc, bin } = parseGlb(file, buffer);
  let cursor = 0;
  for (const view of doc.bufferViews) {
    const offset = view.byteOffset ?? 0;
    if (view.buffer !== 0 || offset !== Math.ceil(cursor / 4) * 4 ||
        view.byteLength < 1 || offset + view.byteLength > bin.length ||
        (view.byteStride !== undefined && view.byteStride % 4)) {
      throw new Error(`Invalid BIN bufferView in ${file}`);
    }
    cursor = offset + view.byteLength;
  }
  if (cursor !== bin.length) throw new Error(`Unreachable BIN data in ${file}`);
  for (const acc of doc.accessors) {
    if (acc.bufferView === undefined) continue;
    const view = doc.bufferViews[acc.bufferView];
    const component = { 5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4 }[acc.componentType];
    const width = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 }[acc.type];
    const step = view.byteStride ?? width * component;
    const at = acc.byteOffset ?? 0;
    if (!component || !width || acc.count < 1 || at % component || step < width * component ||
        at + step * (acc.count - 1) + width * component > view.byteLength ||
        (view.target === 34962 && (at % 4 || step % 4))) {
      throw new Error(`Invalid accessor in ${file}`);
    }
  }
  let primitives = 0, dracoPrimitives = 0;
  for (const mesh of doc.meshes) for (const prim of mesh.primitives) {
    if (isCollider && (Object.keys(prim.attributes).join() !== 'POSITION' ||
        prim.indices === undefined || prim.extensions)) {
      throw new Error(`Collider contains data beyond POSITION and indices: ${mesh.name}`);
    }
    const { positions, indices } = decodePrimitivePositionsIndices(draco, doc, bin, prim);
    if (positions.length !== doc.accessors[prim.attributes.POSITION].count * 3 ||
        indices.length % 3 || indices.length !== (doc.accessors[prim.indices]?.count ?? positions.length / 3) ||
        indices.some((i) => i >= positions.length / 3) || positions.some((v) => !Number.isFinite(v))) {
      throw new Error(`Invalid decoded geometry: ${mesh.name}`);
    }
    primitives++;
    if (prim.extensions?.KHR_draco_mesh_compression) dracoPrimitives++;
  }
  const compacted = compactGlb(doc, bin);
  if (!buffer.equals(writeGlb(compacted.doc, compacted.bin))) {
    throw new Error(`Full-graph compaction is not stable: ${file}`);
  }
  return { primitives, draco_primitives: dracoPrimitives };
}

async function main() {
  const draco = await loadDracoDecoder();
  const mode = process.argv[2];
  if (process.argv.length > 3 || (mode && !['--dry-run', '--check'].includes(mode))) {
    throw new Error('Usage: node refine-academies-lake-library-physics.mjs [--dry-run | --check]');
  }

  const originalVisual = fs.readFileSync(VISUAL_GLB);
  const originalCollider = fs.readFileSync(COLLIDER_GLB);
  const origVisSize = originalVisual.length;
  const origColSize = originalCollider.length;
  const visGlb = parseGlb(VISUAL_GLB, originalVisual);
  const colGlb = parseGlb(COLLIDER_GLB, originalCollider);
  const originalVisualTris = triangleCount(visGlb.doc);
  const originalColliderTris = triangleCount(colGlb.doc);

  // 幂等清理旧增量节点
  removeNodesByName(visGlb.doc, new Set([NODE_BOAT_VIS, NODE_PHYSICS_VIS, NODE_LIBRARY_ROOF_VIS]));
  removeNodesByName(colGlb.doc, new Set([NODE_BOAT_COL, NODE_PHYSICS_COL]));

  // 构建三大模块
  const boat = buildYixianBoatAndRailings();
  const physics = buildPhysicsBuilding();
  const libRoof = buildLibraryRoofAdditions();

  // 写入可视节点
  let vBin = visGlb.bin;
  vBin = appendMeshNode(visGlb.doc, vBin, boat.vis, NODE_BOAT_VIS, boat.materials, {
    extras: { layout_source: '实拍图1-4：逸仙湖南岸纪中号纪念木船与曲岸石栏' },
  });
  vBin = appendMeshNode(visGlb.doc, vBin, physics.vis, NODE_PHYSICS_VIS, physics.materials, {
    extras: { layout_source: '实拍图3-4：物理楼主体与天台白色1934立体字（避让北侧校道）' },
  });
  vBin = appendMeshNode(visGlb.doc, vBin, libRoof.vis, NODE_LIBRARY_ROOF_VIS, {}, {
    extras: { layout_source: '实拍图2-4：图书馆屋顶弧形退台柱廊与双坡绿瓦连廊' },
  });

  // 切开逸仙湖碰撞双缺口 + 写入新增碰撞节点
  const lakeCut = cutYixianLakeCollider(draco, colGlb.doc, colGlb.bin);
  let cBin = removeColliderShadingAttributes(draco, colGlb.doc, lakeCut.bin);
  cBin = appendMeshNode(colGlb.doc, cBin, boat.col, NODE_BOAT_COL, null, {
    isCollider: true,
    extras: { layout_source: '纪中号木船甲板与登船平台可通行碰撞（白名单零减面）' },
  });
  cBin = appendMeshNode(colGlb.doc, cBin, physics.col, NODE_PHYSICS_COL, null, {
    isCollider: true,
    extras: { layout_source: '物理楼建筑主体与北侧入口平台碰撞' },
  });

  // 全图可达性 GC 与 BIN 紧缩
  const visCompacted = compactGlb(visGlb.doc, vBin);
  const colCompacted = compactGlb(colGlb.doc, cBin);

  const visOutBuf = writeGlb(visCompacted.doc, visCompacted.bin);
  const colOutBuf = writeGlb(colCompacted.doc, colCompacted.bin);
  const validation = {
    visual: validateGlb(draco, VISUAL_GLB, visOutBuf, false),
    collider: validateGlb(draco, COLLIDER_GLB, colOutBuf, true),
  };
  const unchanged = originalVisual.equals(visOutBuf) && originalCollider.equals(colOutBuf);
  if (mode === '--check' && !unchanged) throw new Error('Regenerated GLBs differ from files on disk');
  if (!mode && !unchanged) {
    if (!fs.readFileSync(VISUAL_GLB).equals(originalVisual) || !fs.readFileSync(COLLIDER_GLB).equals(originalCollider)) {
      throw new Error('One of the source GLBs changed during generation');
    }
    try {
      fs.writeFileSync(VISUAL_GLB, visOutBuf);
      fs.writeFileSync(COLLIDER_GLB, colOutBuf);
    } catch (error) {
      fs.writeFileSync(VISUAL_GLB, originalVisual);
      fs.writeFileSync(COLLIDER_GLB, originalCollider);
      throw error;
    }
  }

  const report = {
    visual_glb: {
      before_bytes: origVisSize,
      after_bytes: visOutBuf.length,
      delta_bytes: visOutBuf.length - origVisSize,
      before_tris: originalVisualTris,
      after_tris: triangleCount(visCompacted.doc),
      nodes: visCompacted.doc.nodes.length,
      meshes: visCompacted.doc.meshes.length,
      materials: (visCompacted.doc.materials || []).length,
    },
    collider_glb: {
      before_bytes: origColSize,
      after_bytes: colOutBuf.length,
      delta_bytes: colOutBuf.length - origColSize,
      before_tris: originalColliderTris,
      after_tris: triangleCount(colCompacted.doc),
      nodes: colCompacted.doc.nodes.length,
      meshes: colCompacted.doc.meshes.length,
    },
    added_triangles: {
      boat_and_railings_vis: boat.vis.triCount(),
      physics_building_vis: physics.vis.triCount(),
      library_roof_vis: libRoof.vis.triCount(),
      total_vis: boat.vis.triCount() + physics.vis.triCount() + libRoof.vis.triCount(),
      boat_col: boat.col.triCount(),
      physics_col: physics.col.triCount(),
    },
    lake_collider_cut: lakeCut.stats,
    validation,
    byte_identical: unchanged,
    key_coordinates: {
      ...boat.coords,
      ...physics.coords,
      physics_bounds: nodeBounds(visCompacted.doc, NODE_PHYSICS_VIS),
    },
  };
  console.log(JSON.stringify(report, null, 2));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
