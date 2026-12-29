#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中山纪念中学 3D 校园漫游 · zone_02_campus_modern 实拍对照增量优化脚本。

覆盖优化方案：
  - P1-2: 浣霞亭（34号地标）临水石基座、地面圆形纹样、红柱柱础、绿瓦翘角、连岸短石桥与可步行入亭碰撞
  - P1-3: 庆龄广场中央多层圆形花坛、靠湖几何造型绿篱、白色人物群雕+深色基座、主旗杆石座 + 修复国旗夜间自发光
  - P1-4: 旧科学馆（43号地标）屋顶金属天文台半球穹顶 + 圆柱底座 + 观测缝
  - P2-3: 庆龄堂入口深色钢桁架挑棚与广场宽大踏步衔接 + 大泳池西侧红白阶梯看台、明渠、跨渠桥段、围栏立柱 + 主泳池防跌落碰撞补漏
  - P2-4: 知难堂、旧科学馆、西侧教学楼、中山广场西楼屋顶女儿墙压顶、梯间与遮阳构架

铁律保障：
  - 仅增量修改 web_app/public/assets/zones/zone_02_campus_modern.glb 与 web_app/public/assets/colliders/campus_collider.glb
  - 全图可达性 GC（含 KHR_draco_mesh_compression.bufferView），紧缩 BIN 无孤儿垃圾数据
  - 碰撞体严格仅含 POSITION + indices（零 NORMAL / 零 TEXCOORD），可通行碰撞节点命名命中白名单
  - 幂等可重复执行：每次运行先移除本脚本生成的同名旧节点再重新生成
"""

from __future__ import annotations

import json
import math
import struct
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = PROJECT_ROOT / "web_app" / "public" / "assets"
MODERN_GLB = ASSETS_DIR / "zones" / "zone_02_campus_modern.glb"
COLLIDER_GLB = ASSETS_DIR / "colliders" / "campus_collider.glb"

LAYOUT_TAG = "2026实拍对照优化_modern_v1"

# ---------------------------------------------------------------------------
# GLB 读写与全图可达性 GC 工具
# ---------------------------------------------------------------------------

def read_glb(path: Path) -> Tuple[dict, bytes]:
    data = path.read_bytes()
    magic, version, length, json_len, json_type = struct.unpack_from("<4sIII4s", data, 0)
    if (magic, version, json_type) != (b"glTF", 2, b"JSON"):
        raise ValueError(f"Invalid GLB header: {path}")
    doc = json.loads(data[20 : 20 + json_len].decode("utf-8"))
    bin_off = 20 + json_len
    bin_len, bin_type = struct.unpack_from("<I4s", data, bin_off)
    if bin_type != b"BIN\0":
        raise ValueError(f"Invalid BIN chunk: {path}")
    bin_data = data[bin_off + 8 : bin_off + 8 + bin_len]
    return doc, bin_data


def write_glb(doc: dict, bin_data: bytes) -> bytes:
    pad_bin = (-len(bin_data)) % 4
    if pad_bin:
        bin_data = bin_data + (b"\x00" * pad_bin)
    if doc.get("buffers"):
        doc["buffers"][0]["byteLength"] = len(bin_data)
    json_bytes = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    pad_json = (-len(json_bytes)) % 4
    if pad_json:
        json_bytes += b" " * pad_json
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
    header = struct.pack("<4sIII4s", b"glTF", 2, total, len(json_bytes), b"JSON")
    bin_hdr = struct.pack("<I4s", len(bin_data), b"BIN\0")
    return header + json_bytes + bin_hdr + bin_data


def gc_glb(doc: dict, bin_data: bytes) -> Tuple[dict, bytes, dict]:
    """全图可达性 GC：仅保留从活动场景可达的 nodes/meshes/materials/accessors/bufferViews 并紧缩 BIN。"""
    before = {
        "nodes": len(doc.get("nodes", [])),
        "meshes": len(doc.get("meshes", [])),
        "materials": len(doc.get("materials", [])),
        "accessors": len(doc.get("accessors", [])),
        "bufferViews": len(doc.get("bufferViews", [])),
        "bin_bytes": len(bin_data),
    }

    scene_idx = doc.get("scene", 0)
    scenes = doc.get("scenes", [])
    old_nodes = doc.get("nodes", [])
    old_meshes = doc.get("meshes", [])
    old_materials = doc.get("materials", [])
    old_accessors = doc.get("accessors", [])
    old_bvs = doc.get("bufferViews", [])
    old_textures = doc.get("textures", [])
    old_images = doc.get("images", [])
    old_samplers = doc.get("samplers", [])

    used_nodes = set()

    def visit_node(ni: int):
        if ni in used_nodes:
            return
        used_nodes.add(ni)
        for ci in old_nodes[ni].get("children", []):
            visit_node(ci)

    for r in scenes[scene_idx].get("nodes", []):
        visit_node(r)

    used_meshes = set()
    for ni in used_nodes:
        mi = old_nodes[ni].get("mesh")
        if mi is not None:
            used_meshes.add(mi)

    used_materials = set()
    used_accessors = set()
    used_bvs = set()

    for mi in used_meshes:
        for p in old_meshes[mi].get("primitives", []):
            if "material" in p:
                used_materials.add(p["material"])
            if "indices" in p:
                used_accessors.add(p["indices"])
            for acc_i in p.get("attributes", {}).values():
                used_accessors.add(acc_i)
            for tgt in p.get("targets", []):
                for acc_i in tgt.values():
                    used_accessors.add(acc_i)
            draco = p.get("extensions", {}).get("KHR_draco_mesh_compression")
            if draco and "bufferView" in draco:
                used_bvs.add(draco["bufferView"])

    used_textures = set()

    def collect_tex(obj):
        if isinstance(obj, dict):
            if "index" in obj and isinstance(obj["index"], int) and set(obj.keys()) <= {"index", "texCoord", "scale", "strength", "extensions"}:
                used_textures.add(obj["index"])
            for v in obj.values():
                collect_tex(v)
        elif isinstance(obj, list):
            for v in obj:
                collect_tex(v)

    for mat_i in used_materials:
        collect_tex(old_materials[mat_i])

    used_images = set()
    used_samplers = set()
    for ti in used_textures:
        tex = old_textures[ti]
        if "source" in tex:
            used_images.add(tex["source"])
        if "sampler" in tex:
            used_samplers.add(tex["sampler"])

    for ii in used_images:
        img = old_images[ii]
        if "bufferView" in img:
            used_bvs.add(img["bufferView"])

    for ai in used_accessors:
        acc = old_accessors[ai]
        if "bufferView" in acc:
            used_bvs.add(acc["bufferView"])
        sparse = acc.get("sparse")
        if sparse:
            if "indices" in sparse and "bufferView" in sparse["indices"]:
                used_bvs.add(sparse["indices"]["bufferView"])
            if "values" in sparse and "bufferView" in sparse["values"]:
                used_bvs.add(sparse["values"]["bufferView"])

    # Build remapping tables (preserve original order)
    node_map = {old: new for new, old in enumerate(sorted(used_nodes))}
    mesh_map = {old: new for new, old in enumerate(sorted(used_meshes))}
    mat_map = {old: new for new, old in enumerate(sorted(used_materials))}
    acc_map = {old: new for new, old in enumerate(sorted(used_accessors))}
    bv_map = {old: new for new, old in enumerate(sorted(used_bvs))}
    tex_map = {old: new for new, old in enumerate(sorted(used_textures))}
    img_map = {old: new for new, old in enumerate(sorted(used_images))}
    smp_map = {old: new for new, old in enumerate(sorted(used_samplers))}

    # Rebuild compact BIN
    new_bin = bytearray()
    new_bvs = []
    for old_i in sorted(used_bvs):
        bv = dict(old_bvs[old_i])
        off = bv.get("byteOffset", 0)
        ln = bv["byteLength"]
        pad = (-len(new_bin)) % 4
        if pad:
            new_bin.extend(b"\x00" * pad)
        bv["byteOffset"] = len(new_bin)
        bv["buffer"] = 0
        new_bin.extend(bin_data[off : off + ln])
        new_bvs.append(bv)
    pad = (-len(new_bin)) % 4
    if pad:
        new_bin.extend(b"\x00" * pad)

    new_accs = []
    for old_i in sorted(used_accessors):
        acc = json.loads(json.dumps(old_accessors[old_i]))
        if "bufferView" in acc:
            acc["bufferView"] = bv_map[acc["bufferView"]]
        if "sparse" in acc:
            if "indices" in acc["sparse"] and "bufferView" in acc["sparse"]["indices"]:
                acc["sparse"]["indices"]["bufferView"] = bv_map[acc["sparse"]["indices"]["bufferView"]]
            if "values" in acc["sparse"] and "bufferView" in acc["sparse"]["values"]:
                acc["sparse"]["values"]["bufferView"] = bv_map[acc["sparse"]["values"]["bufferView"]]
        new_accs.append(acc)

    def remap_tex(obj):
        if isinstance(obj, dict):
            if "index" in obj and isinstance(obj["index"], int) and set(obj.keys()) <= {"index", "texCoord", "scale", "strength", "extensions"}:
                obj["index"] = tex_map[obj["index"]]
            for v in obj.values():
                remap_tex(v)
        elif isinstance(obj, list):
            for v in obj:
                remap_tex(v)

    new_mats = []
    for old_i in sorted(used_materials):
        mat = json.loads(json.dumps(old_materials[old_i]))
        remap_tex(mat)
        new_mats.append(mat)

    new_meshes = []
    for old_i in sorted(used_meshes):
        mesh = json.loads(json.dumps(old_meshes[old_i]))
        for p in mesh.get("primitives", []):
            if "material" in p:
                p["material"] = mat_map[p["material"]]
            if "indices" in p:
                p["indices"] = acc_map[p["indices"]]
            for k, v in list(p.get("attributes", {}).items()):
                p["attributes"][k] = acc_map[v]
            for tgt in p.get("targets", []):
                for k, v in list(tgt.items()):
                    tgt[k] = acc_map[v]
            draco = p.get("extensions", {}).get("KHR_draco_mesh_compression")
            if draco and "bufferView" in draco:
                draco["bufferView"] = bv_map[draco["bufferView"]]
        new_meshes.append(mesh)

    new_nodes = []
    for old_i in sorted(used_nodes):
        node = json.loads(json.dumps(old_nodes[old_i]))
        if "mesh" in node:
            node["mesh"] = mesh_map[node["mesh"]]
        if "children" in node:
            node["children"] = [node_map[c] for c in node["children"] if c in node_map]
        new_nodes.append(node)

    new_doc = json.loads(json.dumps(doc))
    new_doc["nodes"] = new_nodes
    new_doc["meshes"] = new_meshes
    if new_mats:
        new_doc["materials"] = new_mats
    elif "materials" in new_doc:
        del new_doc["materials"]
    new_doc["accessors"] = new_accs
    new_doc["bufferViews"] = new_bvs
    new_doc["buffers"] = [{"byteLength": len(new_bin)}]
    new_doc["scenes"] = [{
        **scenes[scene_idx],
        "nodes": [node_map[r] for r in scenes[scene_idx].get("nodes", []) if r in node_map],
    }]
    new_doc["scene"] = 0

    if used_textures:
        new_doc["textures"] = []
        for old_i in sorted(used_textures):
            t = dict(old_textures[old_i])
            if "source" in t:
                t["source"] = img_map[t["source"]]
            if "sampler" in t:
                t["sampler"] = smp_map[t["sampler"]]
            new_doc["textures"].append(t)
    elif "textures" in new_doc:
        del new_doc["textures"]

    if used_images:
        new_doc["images"] = []
        for old_i in sorted(used_images):
            im = dict(old_images[old_i])
            if "bufferView" in im:
                im["bufferView"] = bv_map[im["bufferView"]]
            new_doc["images"].append(im)
    elif "images" in new_doc:
        del new_doc["images"]

    if used_samplers:
        new_doc["samplers"] = [dict(old_samplers[i]) for i in sorted(used_samplers)]
    elif "samplers" in new_doc:
        del new_doc["samplers"]

    after = {
        "nodes": len(new_nodes),
        "meshes": len(new_meshes),
        "materials": len(new_mats),
        "accessors": len(new_accs),
        "bufferViews": len(new_bvs),
        "bin_bytes": len(new_bin),
    }
    return new_doc, bytes(new_bin), {"before": before, "after": after}


# ---------------------------------------------------------------------------
# 纯 Python 3D 几何构建器（Three.js 右手系：X 东，Y 上，Z 南）
# ---------------------------------------------------------------------------

class MeshBuilder:
    """按材质分桶构建平直着色三角网，输出标准 glTF 2.0 primitives。"""

    def __init__(self, *, collider: bool = False):
        self.collider = collider
        self.buckets: Dict[str, List[Tuple[np.ndarray, np.ndarray, np.ndarray]]] = defaultdict(list)

    def tri(self, a: Sequence[float], b: Sequence[float], c: Sequence[float], mat: str = ""):
        va = np.asarray(a, dtype=np.float32)
        vb = np.asarray(b, dtype=np.float32)
        vc = np.asarray(c, dtype=np.float32)
        key = "" if self.collider else mat
        self.buckets[key].append((va, vb, vc))

    def quad(self, a, b, c, d, mat: str = ""):
        self.tri(a, b, c, mat)
        self.tri(a, c, d, mat)

    def poly(self, pts: Sequence[Sequence[float]], mat: str = "", flip: bool = False):
        if len(pts) < 3:
            return
        if flip:
            pts = list(reversed(pts))
        p0 = pts[0]
        for i in range(1, len(pts) - 1):
            self.tri(p0, pts[i], pts[i + 1], mat)

    def box(self, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, mat: str = ""):
        if x0 > x1:
            x0, x1 = x1, x0
        if y0 > y1:
            y0, y1 = y1, y0
        if z0 > z1:
            z0, z1 = z1, z0
        # 8 corners
        p000 = (x0, y0, z0)
        p100 = (x1, y0, z0)
        p101 = (x1, y0, z1)
        p001 = (x0, y0, z1)
        p010 = (x0, y1, z0)
        p110 = (x1, y1, z0)
        p111 = (x1, y1, z1)
        p011 = (x0, y1, z1)
        # +Y top, -Y bottom, +X, -X, +Z, -Z (CCW outward)
        self.quad(p010, p011, p111, p110, mat)  # +Y
        self.quad(p000, p100, p101, p001, mat)  # -Y
        self.quad(p100, p110, p111, p101, mat)  # +X
        self.quad(p001, p011, p010, p000, mat)  # -X
        self.quad(p001, p101, p111, p011, mat)  # +Z
        self.quad(p100, p000, p010, p110, mat)  # -Z

    def prism_xz(
        self,
        ring_xz: Sequence[Tuple[float, float]],
        y0: float,
        y1: float,
        mat: str = "",
        cap_top: bool = True,
        cap_bottom: bool = True,
        side_mat: Optional[str] = None,
    ):
        """将 2D (x, z) 多边形从 y0 挤出到 y1。自动确保 CCW 朝上法线。"""
        # Signed area in (x, -z) so outward normals point cleanly
        pts = list(ring_xz)
        area = 0.0
        for i in range(len(pts)):
            x0, z0 = pts[i]
            x1, z1 = pts[(i + 1) % len(pts)]
            area += x0 * (-z1) - x1 * (-z0)
        if area < 0:
            pts.reverse()
        smat = side_mat if side_mat is not None else mat
        bot = [(x, y0, z) for x, z in pts]
        top = [(x, y1, z) for x, z in pts]
        if cap_top:
            self.poly(top, mat, flip=False)
        if cap_bottom:
            self.poly(bot, mat, flip=True)
        n = len(pts)
        for i in range(n):
            j = (i + 1) % n
            self.quad(bot[i], bot[j], top[j], top[i], smat)

    def cylinder(
        self,
        cx: float,
        cz: float,
        r_bot: float,
        r_top: float,
        y0: float,
        y1: float,
        segs: int,
        mat: str = "",
        cap_top: bool = True,
        cap_bottom: bool = True,
        angle_offset: float = 0.0,
    ):
        bot = []
        top = []
        for i in range(segs):
            a = angle_offset + 2.0 * math.pi * i / segs
            ca, sa = math.cos(a), math.sin(a)
            bot.append((cx + r_bot * ca, y0, cz - r_bot * sa))
            top.append((cx + r_top * ca, y1, cz - r_top * sa))
        for i in range(segs):
            j = (i + 1) % segs
            self.quad(bot[i], bot[j], top[j], top[i], mat)
        if cap_top and r_top > 1e-4:
            self.poly(top, mat, flip=False)
        if cap_bottom and r_bot > 1e-4:
            self.poly(bot, mat, flip=True)

    def ring_disc(
        self,
        cx: float,
        cz: float,
        r_in: float,
        r_out: float,
        y0: float,
        y1: float,
        segs: int,
        mat: str = "",
        angle_offset: float = 0.0,
    ):
        """环形平台/花坛（带内外壁与顶底面）。"""
        for i in range(segs):
            a0 = angle_offset + 2.0 * math.pi * i / segs
            a1 = angle_offset + 2.0 * math.pi * (i + 1) / segs
            c0, s0 = math.cos(a0), math.sin(a0)
            c1, s1 = math.cos(a1), math.sin(a1)
            ob0 = (cx + r_out * c0, y0, cz - r_out * s0)
            ob1 = (cx + r_out * c1, y0, cz - r_out * s1)
            ot0 = (cx + r_out * c0, y1, cz - r_out * s0)
            ot1 = (cx + r_out * c1, y1, cz - r_out * s1)
            ib0 = (cx + r_in * c0, y0, cz - r_in * s0)
            ib1 = (cx + r_in * c1, y0, cz - r_in * s1)
            it0 = (cx + r_in * c0, y1, cz - r_in * s0)
            it1 = (cx + r_in * c1, y1, cz - r_in * s1)
            # top
            self.quad(it0, ot0, ot1, it1, mat)
            # outer wall
            self.quad(ob0, ob1, ot1, ot0, mat)
            # inner wall
            if r_in > 1e-4:
                self.quad(ib1, ib0, it0, it1, mat)

    def beam(self, p0: Sequence[float], p1: Sequence[float], width: float, height: float, mat: str = ""):
        """沿 p0->p1 空间线段生成矩形截面杆件（用于桁架、栏杆、构架）。"""
        a = np.asarray(p0, dtype=np.float64)
        b = np.asarray(p1, dtype=np.float64)
        d = b - a
        L = np.linalg.norm(d)
        if L < 1e-5:
            return
        u = d / L
        up = np.array([0.0, 1.0, 0.0]) if abs(u[1]) < 0.95 else np.array([1.0, 0.0, 0.0])
        side = np.cross(u, up)
        side /= np.linalg.norm(side)
        perp = np.cross(side, u)
        hw, hh = width * 0.5, height * 0.5
        s = side * hw
        h = perp * hh
        r0 = [a - s - h, a + s - h, a + s + h, a - s + h]
        r1 = [b - s - h, b + s - h, b + s + h, b - s + h]
        self.quad(r0[3], r0[2], r0[1], r0[0], mat)
        self.quad(r1[0], r1[1], r1[2], r1[3], mat)
        for i in range(4):
            j = (i + 1) % 4
            self.quad(r0[i], r0[j], r1[j], r1[i], mat)

    def ramp_x(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
        z1: float,
        thickness: float,
        mat: str = "",
    ):
        """沿 X 方向从 (x0,y0) 升至 (x1,y1) 的斜坡板（宽 z0..z1）。"""
        t00 = (x0, y0, z0)
        t01 = (x0, y0, z1)
        t11 = (x1, y1, z1)
        t10 = (x1, y1, z0)
        b00 = (x0, y0 - thickness, z0)
        b01 = (x0, y0 - thickness, z1)
        b11 = (x1, y1 - thickness, z1)
        b10 = (x1, y1 - thickness, z0)
        self.quad(t00, t01, t11, t10, mat)  # top
        self.quad(b00, b10, b11, b01, mat)  # bottom
        self.quad(b01, b11, t11, t01, mat)  # +Z
        self.quad(b10, b00, t00, t10, mat)  # -Z
        self.quad(b10, b11, t11, t10, mat)  # +X
        self.quad(b01, b00, t00, t01, mat)  # -X

    def tri_count(self) -> int:
        return sum(len(v) for v in self.buckets.values())


def ensure_material(doc: dict, name: str, spec: Optional[dict] = None) -> int:
    mats = doc.setdefault("materials", [])
    for i, m in enumerate(mats):
        if m.get("name") == name:
            return i
    if spec is None:
        raise KeyError(f"Material not found and no spec provided: {name}")
    new_mat = {"name": name, **spec}
    mats.append(new_mat)
    return len(mats) - 1


def append_mesh_node(
    doc: dict,
    bin_buf: bytearray,
    name: str,
    builder: MeshBuilder,
    collection: str = "12  湖畔 · 教学区与场馆",
) -> int:
    """将 MeshBuilder 写入 glTF JSON 与 BIN，并挂入活动场景根节点。"""
    primitives = []
    for mat_name, tris in builder.buckets.items():
        if not tris:
            continue
        n_tris = len(tris)
        n_verts = n_tris * 3
        positions = np.empty((n_verts, 3), dtype=np.float32)
        normals = None if builder.collider else np.empty((n_verts, 3), dtype=np.float32)
        for ti, (a, b, c) in enumerate(tris):
            idx = ti * 3
            positions[idx] = a
            positions[idx + 1] = b
            positions[idx + 2] = c
            if normals is not None:
                n = np.cross(b - a, c - a)
                nl = float(np.linalg.norm(n))
                if nl > 1e-8:
                    n = n / nl
                else:
                    n = np.array([0.0, 1.0, 0.0], dtype=np.float32)
                normals[idx] = n
                normals[idx + 1] = n
                normals[idx + 2] = n

        use_u16 = n_verts < 65535
        indices = np.arange(n_verts, dtype=np.uint16 if use_u16 else np.uint32)

        def push_bv(raw: bytes, target: int) -> int:
            pad = (-len(bin_buf)) % 4
            if pad:
                bin_buf.extend(b"\x00" * pad)
            off = len(bin_buf)
            bin_buf.extend(raw)
            bv_idx = len(doc["bufferViews"])
            doc["bufferViews"].append({
                "buffer": 0,
                "byteOffset": off,
                "byteLength": len(raw),
                "target": target,
            })
            return bv_idx

        pos_bv = push_bv(positions.tobytes(), 34962)
        pos_acc = len(doc["accessors"])
        doc["accessors"].append({
            "bufferView": pos_bv,
            "componentType": 5126,
            "count": n_verts,
            "type": "VEC3",
            "min": [float(v) for v in positions.min(axis=0)],
            "max": [float(v) for v in positions.max(axis=0)],
        })

        attrs = {"POSITION": pos_acc}
        if normals is not None:
            nrm_bv = push_bv(normals.tobytes(), 34962)
            nrm_acc = len(doc["accessors"])
            doc["accessors"].append({
                "bufferView": nrm_bv,
                "componentType": 5126,
                "count": n_verts,
                "type": "VEC3",
            })
            attrs["NORMAL"] = nrm_acc

        idx_bv = push_bv(indices.tobytes(), 34963)
        idx_acc = len(doc["accessors"])
        doc["accessors"].append({
            "bufferView": idx_bv,
            "componentType": 5123 if use_u16 else 5125,
            "count": n_verts,
            "type": "SCALAR",
        })

        prim = {"attributes": attrs, "indices": idx_acc, "mode": 4}
        if not builder.collider:
            prim["material"] = ensure_material(doc, mat_name)
        primitives.append(prim)

    mesh_idx = len(doc["meshes"])
    doc["meshes"].append({"name": name, "primitives": primitives})
    node_idx = len(doc["nodes"])
    doc["nodes"].append({
        "name": name,
        "mesh": mesh_idx,
        "extras": {
            "source_object": name,
            "source_collection": collection,
            "layout_source": LAYOUT_TAG,
        },
    })
    scene_idx = doc.get("scene", 0)
    doc["scenes"][scene_idx]["nodes"].append(node_idx)
    return node_idx


def remove_previous_generated_nodes(doc: dict, names: set[str]):
    """幂等清理：移除上次脚本添加的同名节点或带相同 LAYOUT_TAG 的节点。"""
    scene_idx = doc.get("scene", 0)
    nodes = doc.get("nodes", [])
    remove_ids = set()
    for i, n in enumerate(nodes):
        src = n.get("extras", {}).get("source_object", n.get("name", ""))
        tag = n.get("extras", {}).get("layout_source", "")
        if src in names or tag == LAYOUT_TAG:
            remove_ids.add(i)
    if not remove_ids:
        return
    doc["scenes"][scene_idx]["nodes"] = [
        r for r in doc["scenes"][scene_idx].get("nodes", []) if r not in remove_ids
    ]
    for n in nodes:
        if "children" in n:
            n["children"] = [c for c in n["children"] if c not in remove_ids]


# ---------------------------------------------------------------------------
# 任务 1：浣霞亭（34 号地标）细化 + 连岸短石桥 + 可步行入亭碰撞
# ---------------------------------------------------------------------------

def cut_pavilion_entrance(path: Path, doc: dict, bin_buf: bytearray, *, collider: bool):
    """在校准后的坐标中局部切开旧石栏，保留台面、立柱和其余护栏。"""
    source = "O6 · 浣霞亭"
    node_id, = (i for i, n in enumerate(doc["nodes"])
                if n.get("extras", {}).get("source_object") == source)
    node = doc["nodes"][node_id]
    if node["extras"].get("west_bridge_opening") == 1:
        return

    parent_id, = (i for i, n in enumerate(doc["nodes"]) if node_id in n.get("children", ()))
    parent = doc["nodes"][parent_id]
    roots = doc["scenes"][doc.get("scene", 0)]["nodes"]
    if (parent_id not in roots or "scale" in node
            or any(key in n for n in (parent, node) for key in ("matrix", "rotation"))):
        raise ValueError("Unexpected legacy pavilion transform")
    scale = np.array(parent["scale"])
    offset = np.array(node["translation"]) * scale + np.array(parent["translation"])
    mesh = doc["meshes"][node["mesh"]]
    primitive = mesh["primitives"][0]
    material = "" if collider else doc["materials"][primitive["material"]]["name"]
    decoder = """
        import { decodePrimitive, loadDracoDecoder, readGlb } from './optimize-web-assets.mjs';
        const { gltf, bin } = readGlb(process.argv[1]);
        const mesh = gltf.meshes[Number(process.argv[2])];
        const { positions, indices } = decodePrimitive(await loadDracoDecoder(),
            gltf, bin, mesh.primitives[0]);
        process.stdout.write(JSON.stringify([[...positions], [...indices]]));
    """
    raw = subprocess.check_output(
        ["node", "--input-type=module", "-e", decoder, str(path), str(node["mesh"])],
        cwd=Path(__file__).resolve().parent,
    )
    positions, indices = json.loads(raw)
    vertices = np.asarray(positions).reshape(-1, 3) * scale + offset
    faces = vertices[np.asarray(indices).reshape(-1, 3)]
    low = np.array([-248.0, 0.94, -190.20])
    high = np.array([-243.14, 2.75, -187.10])
    result = MeshBuilder(collider=collider)

    def split(poly, axis, plane, sign):
        inside, outside = [], []
        for a, b in zip(poly, poly[1:] + poly[:1]):
            da, db = (a[axis] - plane) * sign, (b[axis] - plane) * sign
            (inside if da >= 0 else outside).append(a)
            if (da >= 0) != (db >= 0):
                crossing = a + (b - a) * (da / (da - db))
                inside.append(crossing)
                outside.append(crossing)
        return inside, outside

    def emit(poly):
        for i in range(1, len(poly) - 1):
            a, b, c = poly[0], poly[i], poly[i + 1]
            if np.linalg.norm(np.cross(b - a, c - a)) > 1e-8:
                result.tri((a - offset) / scale, (b - offset) / scale, (c - offset) / scale, material)

    cut = 0
    for face in faces:
        if np.any(face.max(axis=0) < low) or np.any(face.min(axis=0) > high):
            emit(list(face))
            continue
        inside = list(face)
        for axis in range(3):
            for plane, sign in ((low[axis], 1), (high[axis], -1)):
                if len(inside) < 3:
                    break
                inside, outside = split(inside, axis, plane, sign)
                emit(outside)
        cut += len(inside) >= 3
    if cut == 0:
        raise ValueError(f"No west pavilion railing faces found in {path}")
    replacement = append_mesh_node(doc, bin_buf, source, result)
    mesh["primitives"][0] = doc["meshes"][doc["nodes"][replacement]["mesh"]]["primitives"][0]
    roots.remove(replacement)
    node["extras"]["west_bridge_opening"] = 1
    print(f"  {path.name}: clipped {cut} legacy pavilion faces at the west entrance")


def build_huanxia_pavilion() -> Tuple[MeshBuilder, MeshBuilder, MeshBuilder]:
    cx, cz = -243.14, -188.65
    deck_y = 0.94  # 与原 O6 · 基石顶面(0.93)平滑衔接

    vis_pav = MeshBuilder(collider=False)
    vis_bridge = MeshBuilder(collider=False)
    col = MeshBuilder(collider=True)

    # 1. 临水六角石台外扩基座（延伸至水下 -0.45m，顶面 0.62m，形成临水石驳岸台基）
    vis_pav.cylinder(cx, cz, 5.45, 5.30, -0.45, 0.58, 6, "O6 · 基石", cap_top=True, cap_bottom=False, angle_offset=math.pi / 6)
    vis_pav.ring_disc(cx, cz, 4.75, 5.35, 0.58, 0.68, 6, "O6 · 花岗岩", angle_offset=math.pi / 6)

    # 2. 水亭地面圆形双环拼花纹样（略高于原台面 0.93，避免 Z-fighting）
    vis_pav.cylinder(cx, cz, 3.45, 3.45, 0.932, 0.960, 18, "花岗岩 · 浅米", cap_top=True, cap_bottom=False)
    vis_pav.ring_disc(cx, cz, 2.25, 2.85, 0.960, 0.972, 18, "O6 · 青石")
    vis_pav.cylinder(cx, cz, 1.35, 1.35, 0.960, 0.975, 16, "花岗岩 · 踏步", cap_top=True, cap_bottom=False)

    # 3. 六根红柱柱础鼓墩 + 亭顶六角绿琉璃瓦翘角翼脊
    for i in range(6):
        ang = math.pi / 6 + i * (math.pi / 3)
        ca, sa = math.cos(ang), math.sin(ang)
        # 柱础鼓墩 (r = 3.88m)
        px, pz = cx + 3.88 * ca, cz - 3.88 * sa
        vis_pav.cylinder(px, pz, 0.34, 0.28, 0.93, 1.18, 8, "O6 · 米白", cap_top=True, cap_bottom=False)
        # 屋檐翘角翼脊 (从 r=4.60, y=4.58 向上优雅翘起至 r=5.65, y=4.98)
        e0 = (cx + 4.55 * ca, 4.58, cz - 4.55 * sa)
        e1 = (cx + 5.62 * ca, 4.98, cz - 5.62 * sa)
        vis_pav.beam(e0, e1, 0.28, 0.16, "O6 · 翠瓦")
        vis_pav.beam((e0[0], e0[1] + 0.10, e0[2]), (e1[0], e1[1] + 0.12, e1[2]), 0.14, 0.12, "O6 · 瓦脊")
        # 翘角金尖
        e2 = (cx + 5.76 * ca, 5.10, cz - 5.76 * sa)
        vis_pav.beam(e1, e2, 0.10, 0.10, "O6 · 鎏金")

    # 4. 临水亭台五面低矮石栏杆（避开西侧桥口 Z in [-190.1, -187.2], X < cx - 3.5）
    hex_r = 4.92
    hex_pts = []
    for i in range(6):
        a = math.pi / 6 + i * (math.pi / 3)
        hex_pts.append((cx + hex_r * math.cos(a), cz - hex_r * math.sin(a)))
    for i in range(6):
        p0 = hex_pts[i]
        p1 = hex_pts[(i + 1) % 6]
        mx = 0.5 * (p0[0] + p1[0])
        mz = 0.5 * (p0[1] + p1[1])
        # 西侧石栏只在桥的宽度内留口，封住两侧临水缺口。
        if mx < cx - 3.5 and abs(mz - cz) < 2.5:
            for px, pz in (p0, p1):
                edge_z = cz + math.copysign(1.22, pz - cz)
                vis_pav.beam((px, 1.56, pz), (px, 1.56, edge_z), 0.16, 0.12, "O6 · 米白")
                vis_pav.beam((px, 1.18, pz), (px, 1.18, edge_z), 0.12, 0.34, "O6 · 花岗岩")
                col.beam((px, 1.45, pz), (px, 1.45, edge_z), 0.24, 1.10)
            continue
        vis_pav.beam((p0[0], 1.56, p0[1]), (p1[0], 1.56, p1[1]), 0.16, 0.12, "O6 · 米白")
        vis_pav.beam((p0[0], 1.18, p0[1]), (p1[0], 1.18, p1[1]), 0.12, 0.34, "O6 · 花岗岩")
        # 望柱
        vis_pav.box(p0[0] - 0.12, p0[0] + 0.12, 0.93, 1.72, p0[1] - 0.12, p0[1] + 0.12, "O6 · 米白")
        # 对应防掉水碰撞围栏
        col.beam((p0[0], 1.45, p0[1]), (p1[0], 1.45, p1[1]), 0.24, 1.10)

    # 5. 连岸短石桥（连接西岸校道 X=-251.4, Y=0.12 至亭台西侧 X=-247.4, Y=0.94，宽 2.6m）
    bx0, bx1 = -251.40, -247.40
    bz0, bz1 = cz - 1.30, cz + 1.30  # [-189.95, -187.35]
    y_road, y_deck = 0.12, deck_y

    # 桥体主梁（可视缓坡底板）
    vis_bridge.ramp_x(bx0, bx1, y_road, y_deck, bz0, bz1, 0.28, "O6 · 基石")
    # 5 级宽大花岗岩石阶（每级高 0.164m <= 0.32m）
    n_steps = 5
    step_dx = (bx1 - bx0) / n_steps
    step_dy = (y_deck - y_road) / n_steps
    for s in range(n_steps):
        sx0 = bx0 + s * step_dx
        sx1 = sx0 + step_dx + 0.04
        sy1 = y_road + (s + 1) * step_dy
        sy0 = max(y_road - 0.05, sy1 - step_dy - 0.08)
        vis_bridge.box(sx0, sx1, sy0, sy1, bz0 + 0.14, bz1 - 0.14, "花岗岩 · 踏步")
    # 桥头衔接亭台的水平石平台
    vis_bridge.box(bx1 - 0.15, -246.40, y_deck - 0.22, y_deck + 0.015, bz0 + 0.08, bz1 - 0.08, "花岗岩 · 浅米")
    # 水下双石桥墩
    for px in (-250.1, -248.6):
        vis_bridge.box(px - 0.22, px + 0.22, -0.50, y_road + 0.35, bz0 + 0.18, bz1 - 0.18, "O6 · 基石")
    # 桥两侧石栏杆与望柱
    for side_z in (bz0 + 0.08, bz1 - 0.08):
        vis_bridge.beam((bx0, y_road + 0.78, side_z), (bx1, y_deck + 0.78, side_z), 0.14, 0.10, "O6 · 米白")
        vis_bridge.beam((bx0, y_road + 0.42, side_z), (bx1, y_deck + 0.42, side_z), 0.10, 0.28, "O6 · 花岗岩")
        for t in (0.0, 0.5, 1.0):
            px = bx0 + t * (bx1 - bx0)
            py = y_road + t * (y_deck - y_road)
            vis_bridge.box(px - 0.11, px + 0.11, py - 0.05, py + 0.90, side_z - 0.11, side_z + 0.11, "O6 · 米白")
        # 桥侧防掉水碰撞栏杆
        col.beam((bx0, y_road + 0.65, side_z), (bx1, y_deck + 0.65, side_z), 0.22, 1.25)

    # 6. 可通行碰撞面：光滑连续斜坡桥面 + 亭台圆形平台
    col.ramp_x(bx0 - 0.25, bx1 + 0.15, y_road - 0.02, y_deck + 0.015, bz0, bz1, 0.25)
    col.cylinder(cx, cz, 4.78, 4.78, 0.65, y_deck + 0.015, 12, cap_top=True, cap_bottom=False)

    return vis_pav, vis_bridge, col


# ---------------------------------------------------------------------------
# 任务 2：庆龄广场花坛、造型绿篱、白色群雕 + 主旗杆石座（+ 非自发光国旗修复）
# ---------------------------------------------------------------------------

def build_qingling_square() -> Tuple[MeshBuilder, MeshBuilder]:
    vis = MeshBuilder(collider=False)
    col = MeshBuilder(collider=True)

    # 1. 广场中央 3 层圆形绿篱花坛 (center: -215.73, -62.71, Y base ~ 0.24)
    pcx, pcz = -215.73, -62.71
    # 外圈花岗岩坛沿 (r=4.65..5.25, y=0.22..0.58)
    vis.ring_disc(pcx, pcz, 4.65, 5.25, 0.22, 0.58, 18, "花岗岩 · 浅米")
    # 第一层低绿篱环 (r=3.85..4.70, y=0.45..0.92)
    vis.ring_disc(pcx, pcz, 3.85, 4.70, 0.45, 0.92, 18, "绿篱 · 冬青")
    # 第二层中绿篱环 (r=3.15..3.90, y=0.65..1.20)
    vis.ring_disc(pcx, pcz, 3.15, 3.90, 0.65, 1.20, 18, "草地 · 新绿")
    # 顶层红花点缀环 (围绕原有中心水钵外沿 r=2.60..3.18, y=1.08..1.32)
    vis.ring_disc(pcx, pcz, 2.60, 3.18, 1.08, 1.32, 18, "O6 · 砖红")
    # 花坛外圈简模碰撞（防穿入花坛）
    col.ring_disc(pcx, pcz, 4.60, 5.25, 0.20, 0.95, 12)

    # 2. 靠湖草坪几何造型绿篱 (X=-225.5, Z=-80.0, 避开 X in [-217.5,-214.2] 接路口)
    hx, hz = -225.5, -80.2
    # 椭圆形草坪微地形台
    oval_pts = [
        (hx + 5.2 * math.cos(2 * math.pi * i / 16), hz - 3.6 * math.sin(2 * math.pi * i / 16))
        for i in range(16)
    ]
    vis.prism_xz(oval_pts, 0.05, 0.26, "草地 · 新绿", cap_bottom=False)
    # 外环造型绿篱 (16边形环)
    vis.ring_disc(hx, hz, 2.95, 3.75, 0.24, 0.78, 16, "绿篱 · 冬青")
    # 内圈四叶/十字几何绿篱块
    for ang in (0.0, math.pi / 2, math.pi, 1.5 * math.pi):
        lx = hx + 1.65 * math.cos(ang)
        lz = hz - 1.65 * math.sin(ang)
        vis.cylinder(lx, lz, 0.85, 0.78, 0.24, 0.86, 8, "绿篱 · 冬青", cap_bottom=False)
    # 中心圆形花心
    vis.cylinder(hx, hz, 0.72, 0.68, 0.24, 0.96, 10, "草地 · 新绿", cap_bottom=False)

    # 3. 广场侧深色基座 + 白色人物群雕简模剪影 (X=-225.5, Z=-74.6)
    sx, sz = -225.5, -74.6
    # 深色阶梯基座
    vis.box(sx - 2.15, sx + 2.15, 0.14, 0.36, sz - 1.05, sz + 1.05, "O6 · 花岗岩")
    vis.box(sx - 1.85, sx + 1.85, 0.36, 1.08, sz - 0.78, sz + 0.78, "O6 · 铁青")
    vis.box(sx - 1.92, sx + 1.92, 1.08, 1.16, sz - 0.84, sz + 0.84, "O6 · 花岗岩")
    # 5 尊错落白色人物群雕剪影（躯干 + 肩 + 头 + 造型底座）
    figures = [
        (-1.20, 0.05, 1.38, 0.34),
        (-0.58, -0.10, 1.62, 0.38),
        (0.00, 0.08, 1.88, 0.42),   # 居中主雕像最高
        (0.62, -0.06, 1.58, 0.38),
        (1.22, 0.06, 1.34, 0.34),
    ]
    base_y = 1.16
    for dx, dz, h, w in figures:
        fx, fz = sx + dx, sz + dz
        # 下身衣褶梯形柱
        vis.cylinder(fx, fz, w * 0.62, w * 0.44, base_y, base_y + h * 0.56, 6, "汉白玉 · 栏板", cap_bottom=False)
        # 上身肩胸
        vis.box(fx - w * 0.52, fx + w * 0.52, base_y + h * 0.54, base_y + h * 0.82, fz - w * 0.32, fz + w * 0.32, "O6 · 象牙白")
        # 头部六棱柱
        vis.cylinder(fx, fz, w * 0.25, w * 0.22, base_y + h * 0.82, base_y + h, 6, "汉白玉 · 栏板", cap_bottom=False)
    # 群雕碰撞盒
    col.box(sx - 2.15, sx + 2.15, 0.10, 2.80, sz - 1.05, sz + 1.05)

    # 4. 主旗杆根部二层石质旗台基座 (匹配现有 庆龄广场 · 三面旗 X=-207.4, Z=-71.7)
    fx, fz = -207.41, -71.71
    vis.box(fx - 2.35, fx + 2.35, 0.05, 0.28, fz - 0.85, fz + 0.85, "花岗岩 · 浅米")
    vis.box(fx - 2.05, fx + 2.05, 0.28, 0.52, fz - 0.58, fz + 0.58, "汉白玉 · 栏板")
    col.box(fx - 2.35, fx + 2.35, 0.05, 0.55, fz - 0.85, fz + 0.85)

    return vis, col


# ---------------------------------------------------------------------------
# 任务 3：旧科学馆（43 号地标）屋顶金属天文台穹顶
# ---------------------------------------------------------------------------

def build_old_science_observatory() -> MeshBuilder:
    vis = MeshBuilder(collider=False)
    # 旧科学馆 [2] 科学馆: X:[-188.6, -129.3], Z:[-49.4, -27.4], roof Y ~ 19.09
    # 穹顶位于西端屋顶 (面对庆龄广场左上角，与图 1/2/4 构图一致)
    ox, oz = -179.8, -37.8
    roof_y = 19.05

    # 1. 屋顶方形红砖承台 + 白色压顶
    vis.box(ox - 4.0, ox + 4.0, roof_y - 0.20, roof_y + 1.55, oz - 4.0, oz + 4.0, "新校 · 赤陶砖")
    vis.box(ox - 4.18, ox + 4.18, roof_y + 1.55, roof_y + 1.80, oz - 4.18, oz + 4.18, "汉白玉 · 栏板")

    # 2. 16 段圆柱形观测室鼓座 + 旋转金属滑轨环
    drum_y0 = roof_y + 1.80
    drum_y1 = drum_y0 + 2.15
    vis.cylinder(ox, oz, 3.25, 3.25, drum_y0, drum_y1, 16, "新校 · 暖灰墙", cap_bottom=False)
    vis.cylinder(ox, oz, 3.38, 3.38, drum_y1 - 0.16, drum_y1 + 0.10, 16, "银铝 · 灯具", cap_bottom=False)

    # 3. 16 经 × 7 纬金属半球穹顶（浅香槟金属质感）
    dome_y = drum_y1 + 0.05
    R = 3.28
    n_lon = 16
    n_lat = 7
    rings = []
    for li in range(n_lat + 1):
        phi = (math.pi * 0.5) * (li / n_lat)
        y = dome_y + R * math.sin(phi)
        r = R * math.cos(phi)
        ring = []
        for si in range(n_lon):
            th = 2.0 * math.pi * si / n_lon
            ring.append((ox + r * math.cos(th), y, oz - r * math.sin(th)))
        rings.append(ring)

    for li in range(n_lat):
        r0 = rings[li]
        r1 = rings[li + 1]
        for si in range(n_lon):
            sj = (si + 1) % n_lon
            if li == n_lat - 1:
                vis.tri(r0[si], r0[sj], r1[0], "天文台 · 香槟金属")
            else:
                vis.quad(r0[si], r0[sj], r1[sj], r1[si], "天文台 · 香槟金属")

    # 4. 穹顶观测缝凹槽与双侧金属滑轨隆起（朝西南方向）
    slit_ang = math.radians(-125.0)
    dx, dz = math.cos(slit_ang), -math.sin(slit_ang)
    px, pz = -dz, dx  # 垂直方向
    slit_pts_l, slit_pts_r, slit_pts_c = [], [], []
    for k in range(6):
        phi = math.radians(8.0 + k * 15.5)
        r_out = R + 0.14
        r_in = R + 0.03
        base = np.array([ox + r_out * math.cos(phi) * dx, dome_y + r_out * math.sin(phi), oz + r_out * math.cos(phi) * dz])
        mid = np.array([ox + r_in * math.cos(phi) * dx, dome_y + r_in * math.sin(phi), oz + r_in * math.cos(phi) * dz])
        off = np.array([px, 0.0, pz]) * 0.42
        slit_pts_l.append(base - off)
        slit_pts_r.append(base + off)
        slit_pts_c.append(mid)
    for k in range(5):
        vis.beam(slit_pts_l[k], slit_pts_l[k + 1], 0.16, 0.16, "天文台 · 香槟金属")
        vis.beam(slit_pts_r[k], slit_pts_r[k + 1], 0.16, 0.16, "天文台 · 香槟金属")
        vis.beam(slit_pts_c[k], slit_pts_c[k + 1], 0.56, 0.08, "O11 · 剧场石墨灰铝板")

    return vis


# ---------------------------------------------------------------------------
# 任务 4：庆龄堂入口钢桁架挑棚 + 双泳池看台/明渠/围栏 + 主泳池防跌落碰撞补漏
# ---------------------------------------------------------------------------

def build_gym_and_pool() -> Tuple[MeshBuilder, MeshBuilder, MeshBuilder, MeshBuilder]:
    vis_gym = MeshBuilder(collider=False)
    vis_pool = MeshBuilder(collider=False)
    col_pool_guard = MeshBuilder(collider=True)
    col_pool_walk = MeshBuilder(collider=True)

    # --- A. 庆龄堂正面深色钢桁架挑棚 + 广场侧宽大踏步衔接 ---
    # 现有正立面 X:[-269.23, -263.74], Z:[-91.93, -32.35], 檐口 Y ~ 15.0..16.8
    # 挑棚沿 +X 方向挑出至 X = -257.8, Z in [-86.0, -38.0], Y in [13.2, 15.6]
    gx0, gx1 = -264.2, -257.8
    gz0, gz1 = -85.8, -38.2
    gy_bot, gy_top = 13.35, 15.25

    # 上下主弦钢梁（前后两道）
    for x_beam in (gx0 + 0.4, gx1):
        vis_gym.beam((x_beam, gy_bot, gz0), (x_beam, gy_bot, gz1), 0.28, 0.28, "O11 · 剧场石墨灰铝板")
        vis_gym.beam((x_beam, gy_top, gz0), (x_beam, gy_top, gz1), 0.30, 0.30, "O11 · 剧场石墨灰铝板")
    # 顶部浅灰/浅青绿雨棚薄板
    vis_gym.box(gx0, gx1 + 0.35, gy_top + 0.12, gy_top + 0.34, gz0 - 0.3, gz1 + 0.3, "O6 · 铁青")
    vis_gym.box(gx0 + 0.15, gx1 + 0.20, gy_top + 0.34, gy_top + 0.44, gz0 - 0.15, gz1 + 0.15, "O6 · 浅青绿")
    # 前排空间桁架竖杆 + 交叉斜腹杆 (12 跨)
    n_bays = 12
    dz_bay = (gz1 - gz0) / n_bays
    for i in range(n_bays + 1):
        z = gz0 + i * dz_bay
        # 前立面竖杆
        vis_gym.beam((gx1, gy_bot, z), (gx1, gy_top, z), 0.16, 0.16, "O11 · 剧场石墨灰铝板")
        # 悬挑横梁（每跨一根，连接馆体与前缘）
        vis_gym.beam((gx0, gy_top, z), (gx1, gy_top, z), 0.18, 0.22, "O11 · 剧场石墨灰铝板")
        vis_gym.beam((gx0, gy_bot, z), (gx1, gy_bot, z), 0.16, 0.18, "O11 · 剧场石墨灰铝板")
        # 隔跨加下斜撑连接正立面
        if i % 2 == 0:
            vis_gym.beam((gx0 - 0.2, gy_bot - 2.6, z), (gx1 - 0.4, gy_bot, z), 0.18, 0.18, "O6 · 铁青")
        # 前立面人字/交替斜腹杆
        if i < n_bays:
            z_next = z + dz_bay
            if i % 2 == 0:
                vis_gym.beam((gx1, gy_bot, z), (gx1, gy_top, z_next), 0.13, 0.13, "O11 · 剧场石墨灰铝板")
            else:
                vis_gym.beam((gx1, gy_top, z), (gx1, gy_bot, z_next), 0.13, 0.13, "O11 · 剧场石墨灰铝板")

    # 广场侧宽大引导踏步衔接（接现有三道石阶前缘 X=-249.06, Z in [-85.47, -39.49]）
    vis_gym.box(-249.30, -248.10, -0.14, 0.12, -85.20, -39.80, "运动区 · 浅灰铺地")
    vis_gym.box(-248.10, -247.10, -0.14, 0.02, -85.20, -39.80, "花岗岩 · 踏步")
    col_pool_walk.ramp_x(-249.30, -247.00, 0.12, -0.04, -85.20, -39.80, 0.20)

    # --- B. 大泳池西侧红白分层阶梯式看台 ---
    # 现有大泳池西岸 X=-306.5，西侧附房 X:[-319.05, -311.40], Y:[-0.18, 3.78], Z:[-162.21, -109.29]
    # 看台布置于 X in [-314.6, -307.6], Z in [-161.2, -110.8]，5 层自东向西逐级抬升
    sz0, sz1 = -161.2, -110.8
    n_tiers = 5
    tx_east = -307.6
    tier_dx = 1.35
    tier_dy = 0.72
    base_ty = 0.36
    # 看台底部红砖基座墙
    vis_pool.box(tx_east - n_tiers * tier_dx, tx_east, base_ty - 0.10, base_ty + 0.45, sz0, sz1, "O6 · 砖红")
    for k in range(n_tiers):
        x_r = tx_east - k * tier_dx
        x_l = x_r - tier_dx
        y_top = base_ty + (k + 1) * tier_dy
        y_bot = base_ty + k * tier_dy
        # 红砖踢面立墙
        vis_pool.box(x_l, x_r, y_bot, y_top - 0.12, sz0, sz1, "O6 · 砖红")
        # 白色看台踏面与座椅板
        vis_pool.box(x_l - 0.06, x_r + 0.05, y_top - 0.12, y_top, sz0 - 0.05, sz1 + 0.05, "O6 · 米白")
    # 看台后墙矮女儿墙与扶手栏杆
    back_x = tx_east - n_tiers * tier_dx
    top_y = base_ty + n_tiers * tier_dy
    vis_pool.box(back_x - 0.28, back_x, base_ty, top_y + 0.85, sz0, sz1, "O6 · 砖红")
    vis_pool.box(back_x - 0.34, back_x + 0.06, top_y + 0.85, top_y + 0.98, sz0 - 0.05, sz1 + 0.05, "O6 · 米白")
    # 3 条纵向白阶梯过道 + 两侧端墙
    for aisle_z in (-152.0, -136.0, -120.0):
        vis_pool.ramp_x(back_x, tx_east, top_y + 0.04, base_ty + 0.10, aisle_z - 0.85, aisle_z + 0.85, 0.16, "花岗岩 · 浅米")
    # 看台碰撞（光滑斜坡，命中白名单“看台”）
    col_pool_walk.ramp_x(back_x, tx_east, top_y, base_ty, sz0, sz1, 0.40)

    # --- C. 泳池与湖畔校道之间的明渠及跨渠道路段 ---
    # 泳池场地东缘 X=-259.90，西岸校道约 X=-251.5
    # 明渠中心 X=-257.2，宽 2.6m (X in [-258.5, -255.9]), Z in [-165.8, -106.5]
    cx0, cx1 = -258.50, -255.90
    cz0, cz1 = -165.80, -106.50
    # 渠底与渠壁
    vis_pool.box(cx0, cx1, -0.52, -0.30, cz0, cz1, "O6 · 青石")
    vis_pool.box(cx0 - 0.35, cx0, -0.40, 0.40, cz0, cz1, "O6 · 花岗岩")
    vis_pool.box(cx1, cx1 + 0.35, -0.40, 0.40, cz0, cz1, "O6 · 花岗岩")
    # 渠顶浅米压顶石
    vis_pool.box(cx0 - 0.40, cx0 + 0.04, 0.40, 0.48, cz0, cz1, "花岗岩 · 浅米")
    vis_pool.box(cx1 - 0.04, cx1 + 0.40, 0.40, 0.48, cz0, cz1, "花岗岩 · 浅米")

    # 两段跨渠平桥道路段（南侧接主入口 Z in [-112.5, -107.0]，中北侧通道 Z in [-143.0, -138.0]）
    bridges_z = [(-112.5, -107.0), (-143.0, -138.0)]
    for bz0, bz1 in bridges_z:
        vis_pool.box(cx0 - 1.4, cx1 + 2.2, 0.12, 0.38, bz0, bz1, "花岗岩 · 踏步")
        vis_pool.box(cx0 - 1.4, cx1 + 2.2, 0.38, 0.46, bz0, bz0 + 0.22, "O6 · 米白")
        vis_pool.box(cx0 - 1.4, cx1 + 2.2, 0.38, 0.46, bz1 - 0.22, bz1, "O6 · 米白")
        col_pool_walk.box(cx0 - 1.4, cx1 + 2.2, 0.05, 0.38, bz0, bz1)

    # 明渠非桥段安全碰撞阻挡（防止掉进明渠）
    canal_segs = [(-165.8, -143.0), (-138.0, -112.5)]
    for seg0, seg1 in canal_segs:
        col_pool_guard.box(cx0 - 0.35, cx1 + 0.35, 0.0, 1.25, seg0, seg1)

    # --- D. 泳池区白色围栏立柱与横杆 ---
    # 沿东缘 X=-260.3 (Z in [-165.2, -107.2], 留出跨渠桥口) 与北缘 Z=-165.4 (X in [-312, -260.3])
    fence_y0, fence_y1 = 0.36, 1.56
    for seg0, seg1 in [(-165.2, -143.2), (-137.8, -112.7)]:
        fx = -260.35
        vis_pool.beam((fx, fence_y1, seg0), (fx, fence_y1, seg1), 0.07, 0.07, "O6 · 象牙白")
        vis_pool.beam((fx, 0.96, seg0), (fx, 0.96, seg1), 0.05, 0.05, "O6 · 象牙白")
        n_posts = max(2, int((seg1 - seg0) / 3.8) + 1)
        for pi in range(n_posts):
            pz = seg0 + pi * (seg1 - seg0) / (n_posts - 1)
            vis_pool.box(fx - 0.06, fx + 0.06, fence_y0, fence_y1 + 0.06, pz - 0.06, pz + 0.06, "O6 · 象牙白")
    # 北缘围栏（避开北侧附房连接步道 X in [-298.6, -294.4]）
    for sx0, sx1 in [(-312.0, -298.8), (-294.2, -260.35)]:
        fz = -165.45
        vis_pool.beam((sx0, fence_y1, fz), (sx1, fence_y1, fz), 0.07, 0.07, "O6 · 象牙白")
        vis_pool.beam((sx0, 0.96, fz), (sx1, 0.96, fz), 0.05, 0.05, "O6 · 象牙白")
        n_posts = max(2, int((sx1 - sx0) / 4.2) + 1)
        for pi in range(n_posts):
            px = sx0 + pi * (sx1 - sx0) / (n_posts - 1)
            vis_pool.box(px - 0.06, px + 0.06, fence_y0, fence_y1 + 0.06, fz - 0.06, fz + 0.06, "O6 · 象牙白")

    # --- E. 主泳池与小泳池防跌落碰撞补漏（双保险：池沿连续阻挡 + 池底兜底碰撞面） ---
    # 主泳池水面范围: X:[-306.13, -280.76], Z:[-161.15, -111.36], 水面 Y=0.43
    mp_x0, mp_x1 = -306.35, -280.55
    mp_z0, mp_z1 = -161.35, -111.15
    # 1. 四周池沿连续低矮阻挡（高于角色 0.32m 跨阶上限，防止步行误跌入池）
    col_pool_guard.box(mp_x0 - 0.25, mp_x0 + 0.05, 0.20, 1.55, mp_z0, mp_z1)
    col_pool_guard.box(mp_x1 - 0.05, mp_x1 + 0.25, 0.20, 1.55, mp_z0, mp_z1)
    col_pool_guard.box(mp_x0, mp_x1, 0.20, 1.55, mp_z0 - 0.25, mp_z0 + 0.05)
    col_pool_guard.box(mp_x0, mp_x1, 0.20, 1.55, mp_z1 - 0.05, mp_z1 + 0.25)
    # 2. 主泳池兜底碰撞面（Y=0.32，彻底消除穿透掉入 -0.124m 地形的缺口）
    col_pool_walk.box(mp_x0, mp_x1, 0.10, 0.34, mp_z0, mp_z1)

    # 小泳池水面范围: X:[-277.23, -262.31], Z:[-132.81, -112.49], 水面 Y=0.22
    sp_x0, sp_x1 = -277.35, -262.20
    sp_z0, sp_z1 = -132.95, -112.35
    col_pool_guard.box(sp_x0 - 0.22, sp_x0 + 0.04, 0.10, 1.45, sp_z0, sp_z1)
    col_pool_guard.box(sp_x1 - 0.04, sp_x1 + 0.22, 0.10, 1.45, sp_z0, sp_z1)
    col_pool_guard.box(sp_x0, sp_x1, 0.10, 1.45, sp_z0 - 0.22, sp_z0 + 0.04)
    col_pool_guard.box(sp_x0, sp_x1, 0.10, 1.45, sp_z1 - 0.04, sp_z1 + 0.22)
    col_pool_walk.box(sp_x0, sp_x1, 0.02, 0.20, sp_z0, sp_z1)

    return vis_gym, vis_pool, col_pool_guard, col_pool_walk


# ---------------------------------------------------------------------------
# 任务 5：高频红楼屋面防“纸盒化”（知难堂、旧科学馆、西侧教学楼、中山广场西楼）
# ---------------------------------------------------------------------------

def add_roof_detail(
    vis: MeshBuilder,
    x0: float,
    x1: float,
    z0: float,
    z1: float,
    roof_y: float,
    *,
    penthouses: Sequence[Tuple[float, float, float, float, float]],
    pergola: Optional[Tuple[float, float, float, float, float]] = None,
    parapet_h: float = 0.72,
):
    """为单栋红楼屋面补厚女儿墙压顶 + 屋顶梯间 + 长条遮阳构架。"""
    t = 0.42  # 女儿墙厚
    # 四边女儿墙 + 白色压顶
    # 北/南边 (沿 X)
    for z_edge in (z0 + t * 0.5, z1 - t * 0.5):
        vis.box(x0, x1, roof_y, roof_y + parapet_h, z_edge - t * 0.5, z_edge + t * 0.5, "新校 · 赤陶砖")
        vis.box(x0 - 0.08, x1 + 0.08, roof_y + parapet_h, roof_y + parapet_h + 0.16, z_edge - t * 0.65, z_edge + t * 0.65, "汉白玉 · 栏板")
    # 西/东边 (沿 Z)
    for x_edge in (x0 + t * 0.5, x1 - t * 0.5):
        vis.box(x_edge - t * 0.5, x_edge + t * 0.5, roof_y, roof_y + parapet_h, z0 + t, z1 - t, "新校 · 赤陶砖")
        vis.box(x_edge - t * 0.65, x_edge + t * 0.65, roof_y + parapet_h, roof_y + parapet_h + 0.16, z0 + t - 0.08, z1 - t + 0.08, "汉白玉 · 栏板")

    # 屋顶楼梯间/设备间
    for px, pz, pw, pd, ph in penthouses:
        vis.box(px - pw * 0.5, px + pw * 0.5, roof_y, roof_y + ph, pz - pd * 0.5, pz + pd * 0.5, "新校 · 暖灰墙")
        vis.box(px - pw * 0.5 - 0.22, px + pw * 0.5 + 0.22, roof_y + ph, roof_y + ph + 0.22, pz - pd * 0.5 - 0.22, pz + pd * 0.5 + 0.22, "新校 · 青瓷瓦")

    # 屋顶白色长条遮阳构架（架空柱 + 双纵梁 + 若干横格栅）
    if pergola is not None:
        gx0, gx1, gz0, gz1, gh = pergola
        gy = roof_y + gh
        along_x = (gx1 - gx0) >= (gz1 - gz0)
        if along_x:
            n_cols = 4
            for i in range(n_cols):
                cx = gx0 + i * (gx1 - gx0) / (n_cols - 1)
                vis.box(cx - 0.14, cx + 0.14, roof_y, gy, gz0, gz0 + 0.28, "汉白玉 · 栏板")
                vis.box(cx - 0.14, cx + 0.14, roof_y, gy, gz1 - 0.28, gz1, "汉白玉 · 栏板")
            vis.box(gx0, gx1, gy, gy + 0.24, gz0, gz0 + 0.28, "汉白玉 · 栏板")
            vis.box(gx0, gx1, gy, gy + 0.24, gz1 - 0.28, gz1, "汉白玉 · 栏板")
            n_slats = 7
            for j in range(n_slats):
                sx = gx0 + 0.4 + j * (gx1 - gx0 - 0.8) / (n_slats - 1)
                vis.box(sx - 0.10, sx + 0.10, gy + 0.08, gy + 0.28, gz0 - 0.25, gz1 + 0.25, "O6 · 米白")
        else:
            n_cols = 4
            for i in range(n_cols):
                cz = gz0 + i * (gz1 - gz0) / (n_cols - 1)
                vis.box(gx0, gx0 + 0.28, roof_y, gy, cz - 0.14, cz + 0.14, "汉白玉 · 栏板")
                vis.box(gx1 - 0.28, gx1, roof_y, gy, cz - 0.14, cz + 0.14, "汉白玉 · 栏板")
            vis.box(gx0, gx0 + 0.28, gy, gy + 0.24, gz0, gz1, "汉白玉 · 栏板")
            vis.box(gx1 - 0.28, gx1, gy, gy + 0.24, gz0, gz1, "汉白玉 · 栏板")
            n_slats = 7
            for j in range(n_slats):
                sz = gz0 + 0.4 + j * (gz1 - gz0 - 0.8) / (n_slats - 1)
                vis.box(gx0 - 0.25, gx1 + 0.25, gy + 0.08, gy + 0.28, sz - 0.10, sz + 0.10, "O6 · 米白")


def build_red_building_roofs() -> MeshBuilder:
    vis = MeshBuilder(collider=False)

    # 1. 知难堂 ([1] 初静堂): X:[-234.6, -194.8], Z:[-35.3, -15.6], roof Y=18.95
    add_roof_detail(
        vis, -234.4, -195.0, -35.1, -15.8, 18.95,
        penthouses=[
            (-229.0, -25.4, 5.2, 4.6, 2.35),
            (-200.4, -25.4, 5.2, 4.6, 2.35),
        ],
        pergola=(-223.5, -206.0, -29.2, -21.6, 2.45),
    )

    # 2. 旧科学馆 ([2] 科学馆): X:[-188.5, -129.3], Z:[-49.3, -27.5], roof Y=19.10
    # 注意西端 X=-179.8 已有天文台穹顶，此处在东端补梯间、中段补遮阳构架
    add_roof_detail(
        vis, -188.3, -129.5, -49.1, -27.7, 19.10,
        penthouses=[
            (-136.5, -38.4, 6.0, 5.0, 2.45),
        ],
        pergola=(-168.0, -145.0, -42.5, -34.5, 2.40),
    )

    # 3. 西侧教学楼 ([48] 西侧教学楼): X:[-112.0, -93.4], Z:[-108.8, -59.4], roof Y=18.70
    add_roof_detail(
        vis, -111.8, -93.6, -108.6, -59.6, 18.70,
        penthouses=[
            (-102.7, -101.5, 5.2, 5.0, 2.35),
            (-102.7, -66.5, 5.2, 5.0, 2.35),
        ],
        pergola=(-106.5, -98.9, -92.5, -75.5, 2.35),
    )

    # 4. 中山广场西楼 ([3] 中山广场西楼): X:[-115.8, -65.3], Z:[-49.5, -33.0], roof Y=14.68
    add_roof_detail(
        vis, -115.6, -65.5, -49.3, -33.2, 14.68,
        penthouses=[
            (-90.5, -41.2, 6.2, 4.8, 2.30),
        ],
        pergola=(-110.0, -96.5, -44.2, -38.2, 2.25),
    )

    return vis


# ---------------------------------------------------------------------------
# 修复国旗夜间异常发光（替换 庆龄广场 · 三面旗 的 宫灯 · 朱砂 为独立非自发光材质）
# ---------------------------------------------------------------------------

def fix_flag_night_emissive(doc: dict) -> bool:
    flag_mat_idx = ensure_material(doc, "国旗 · 朱红", {
        "pbrMetallicRoughness": {
            "baseColorFactor": [0.76, 0.028, 0.016, 1.0],
            "metallicFactor": 0.0,
            "roughnessFactor": 0.58,
        },
        "doubleSided": True,
    })
    fixed = False
    for node in doc.get("nodes", []):
        src = node.get("extras", {}).get("source_object", node.get("name", ""))
        if src == "庆龄广场 · 三面旗" and "mesh" in node:
            mesh = doc["meshes"][node["mesh"]]
            for p in mesh.get("primitives", []):
                mi = p.get("material")
                if mi is not None and doc["materials"][mi].get("name") == "宫灯 · 朱砂":
                    p["material"] = flag_mat_idx
                    fixed = True
    return fixed


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

GENERATED_MODERN_NODES = {
    "34 浣霞亭 · 临水基座与纹样",
    "34 浣霞亭 · 连岸石桥",
    "32 庆龄广场 · 花坛绿篱与群雕",
    "43 旧科学馆 · 屋顶天文台穹顶",
    "33 庆龄堂 · 入口钢桁架挑棚与衔接踏步",
    "57 主泳池 · 西侧看台明渠与围栏",
    "高频红楼 · 屋面女儿墙与构架",
}

GENERATED_COLLIDER_NODES = {
    "34 浣霞亭 · 连岸石桥与亭台平台碰撞",
    "32 庆龄广场 · 花坛与群雕基座碰撞",
    "57 主泳池 · 池边围栏与明渠阻挡碰撞",
    "57 主泳池 · 看台跨渠桥与池底平台碰撞",
}


def main():
    print("=== 1. Loading source GLBs ===")
    modern_orig_bytes = MODERN_GLB.stat().st_size
    collider_orig_bytes = COLLIDER_GLB.stat().st_size
    m_doc, m_bin = read_glb(MODERN_GLB)
    c_doc, c_bin = read_glb(COLLIDER_GLB)

    # 先清理同名旧增量节点（支持幂等重跑）
    remove_previous_generated_nodes(m_doc, GENERATED_MODERN_NODES)
    remove_previous_generated_nodes(c_doc, GENERATED_COLLIDER_NODES)

    # 确保自定义新材质存在（浅香槟金属质感用于天文台穹顶）
    ensure_material(m_doc, "天文台 · 香槟金属", {
        "pbrMetallicRoughness": {
            "baseColorFactor": [0.80, 0.75, 0.66, 1.0],
            "metallicFactor": 0.65,
            "roughnessFactor": 0.34,
        },
        "doubleSided": True,
    })

    # 修复主旗杆红旗夜间自发光
    flag_fixed = fix_flag_night_emissive(m_doc)
    print(f"Flag emissive fix applied: {flag_fixed}")

    # 构建五大任务几何
    vis_pav, vis_bridge, col_pav = build_huanxia_pavilion()
    vis_plaza, col_plaza = build_qingling_square()
    vis_obs = build_old_science_observatory()
    vis_gym, vis_pool, col_pool_guard, col_pool_walk = build_gym_and_pool()
    vis_roofs = build_red_building_roofs()

    tri_report = {
        "P1-2 浣霞亭(基座+纹样+翘角+石桥)": vis_pav.tri_count() + vis_bridge.tri_count(),
        "P1-3 庆龄广场(花坛+绿篱+群雕+旗台)": vis_plaza.tri_count(),
        "P1-4 旧科学馆天文台穹顶": vis_obs.tri_count(),
        "P2-3 庆龄堂挑棚+双泳池看台/明渠/围栏": vis_gym.tri_count() + vis_pool.tri_count(),
        "P2-4 高频红楼屋面女儿墙与构架": vis_roofs.tri_count(),
    }
    print("\n=== 2. Visual triangle counts ===")
    total_vis_tris = 0
    for k, v in tri_report.items():
        print(f"  {k}: {v} tris")
        total_vis_tris += v
    print(f"  TOTAL NEW VISUAL TRIS: {total_vis_tris}")

    col_report = {
        "34 浣霞亭 · 连岸石桥与亭台平台碰撞": col_pav.tri_count(),
        "32 庆龄广场 · 花坛与群雕基座碰撞": col_plaza.tri_count(),
        "57 主泳池 · 池边围栏与明渠阻挡碰撞": col_pool_guard.tri_count(),
        "57 主泳池 · 看台跨渠桥与池底平台碰撞": col_pool_walk.tri_count(),
    }
    print("\n=== 3. Collider triangle counts ===")
    for k, v in col_report.items():
        print(f"  {k}: {v} tris")

    # 挂载新节点
    m_buf = bytearray(m_bin)
    cut_pavilion_entrance(MODERN_GLB, m_doc, m_buf, collider=False)
    append_mesh_node(m_doc, m_buf, "34 浣霞亭 · 临水基座与纹样", vis_pav)
    append_mesh_node(m_doc, m_buf, "34 浣霞亭 · 连岸石桥", vis_bridge)
    append_mesh_node(m_doc, m_buf, "32 庆龄广场 · 花坛绿篱与群雕", vis_plaza)
    append_mesh_node(m_doc, m_buf, "43 旧科学馆 · 屋顶天文台穹顶", vis_obs)
    append_mesh_node(m_doc, m_buf, "33 庆龄堂 · 入口钢桁架挑棚与衔接踏步", vis_gym)
    append_mesh_node(m_doc, m_buf, "57 主泳池 · 西侧看台明渠与围栏", vis_pool)
    append_mesh_node(m_doc, m_buf, "高频红楼 · 屋面女儿墙与构架", vis_roofs)

    c_buf = bytearray(c_bin)
    cut_pavilion_entrance(COLLIDER_GLB, c_doc, c_buf, collider=True)
    append_mesh_node(c_doc, c_buf, "34 浣霞亭 · 连岸石桥与亭台平台碰撞", col_pav)
    append_mesh_node(c_doc, c_buf, "32 庆龄广场 · 花坛与群雕基座碰撞", col_plaza)
    append_mesh_node(c_doc, c_buf, "57 主泳池 · 池边围栏与明渠阻挡碰撞", col_pool_guard)
    append_mesh_node(c_doc, c_buf, "57 主泳池 · 看台跨渠桥与池底平台碰撞", col_pool_walk)

    # 全图可达性 GC + 写盘
    print("\n=== 4. Running full-graph reachability GC ===")
    m_doc_gc, m_bin_gc, m_gc_stats = gc_glb(m_doc, bytes(m_buf))
    c_doc_gc, c_bin_gc, c_gc_stats = gc_glb(c_doc, bytes(c_buf))

    m_out = write_glb(m_doc_gc, m_bin_gc)
    c_out = write_glb(c_doc_gc, c_bin_gc)

    MODERN_GLB.write_bytes(m_out)
    COLLIDER_GLB.write_bytes(c_out)

    print(f"  zone_02_campus_modern.glb: {modern_orig_bytes:,} B -> {len(m_out):,} B ({(len(m_out)-modern_orig_bytes)/1024:+.1f} KiB)")
    print(f"    GC stats: {m_gc_stats['before']} -> {m_gc_stats['after']}")
    print(f"  campus_collider.glb:       {collider_orig_bytes:,} B -> {len(c_out):,} B ({(len(c_out)-collider_orig_bytes)/1024:+.1f} KiB)")
    print(f"    GC stats: {c_gc_stats['before']} -> {c_gc_stats['after']}")


if __name__ == "__main__":
    main()
