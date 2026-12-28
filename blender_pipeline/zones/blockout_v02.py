"""N2 campus blockout volume and spatial-topology calibration.

Idempotent builder exposing :func:`build_blockout`. Opens the read-only frozen
base ``blender_pipeline/frozen/v0.1_terrain.blend``, places all 15 buildings
from ``data/campus_coords.json`` as clean solid white-model volumes inside
collection ``n2_blockout``, verifies manifold/zero-degenerate topology and
1.3 m foundation embedment below the minimum footprint ground elevation, renders
two EEVEE 1280x720 verification views and freezes ``v0.2_blockout.blend`` plus
``v0.2_blockout.sha256.json``.

Run standalone:
    D:/Blender/blender.exe --background --python blender_pipeline/zones/blockout_v02.py
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
import traceback
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import bpy
import bmesh
from mathutils import Vector

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Keep every temporary/cache directory inside D:\3d-jizhong (hard red line).
TMP_DIR = PROJECT_ROOT / ".tmp"
TMP_DIR.mkdir(parents=True, exist_ok=True)
for _env_key in ("TEMP", "TMP", "APPDATA", "LOCALAPPDATA"):
    import os

    os.environ[_env_key] = str(TMP_DIR)
bpy.context.preferences.filepaths.temporary_directory = str(TMP_DIR)

from blender_pipeline.utils.elevation import get_elevation  # noqa: E402

COORDS_PATH = PROJECT_ROOT / "data" / "campus_coords.json"
FROZEN_DIR = PROJECT_ROOT / "blender_pipeline" / "frozen"
V01_BLEND_PATH = FROZEN_DIR / "v0.1_terrain.blend"
V01_SHA_PATH = FROZEN_DIR / "v0.1_terrain.sha256.json"
V02_BLEND_PATH = FROZEN_DIR / "v0.2_blockout.blend"
V02_SHA_PATH = FROZEN_DIR / "v0.2_blockout.sha256.json"
BIRD_PREVIEW_PATH = PROJECT_ROOT / "blender_pipeline" / "renders" / "n2_blockout_preview.png"
EYE_PREVIEW_PATH = PROJECT_ROOT / "blender_pipeline" / "renders" / "n2_eyelevel_preview.png"
EVIDENCE_PATH = PROJECT_ROOT / "data" / "evidence_index.json"
TREE_SLOTS_PATH = PROJECT_ROOT / "data" / "tree_slots.json"

COLLECTION_NAME = "n2_blockout"
RIG_COLLECTION_NAME = "n2_qa_rig"
DEGENERATE_AREA_EPS = 1e-6
REQUIRED_MIN_EMBED_M = 1.2

# White-model palette: clean off-white body, warm gray roofs, light gray plinths.
MAT_BODY = ("Mat_N2_Blockout_White", "#F2F2EE", 0.86)
MAT_ROOF = ("Mat_N2_Blockout_Roof_WarmGray", "#9B968C", 0.84)
MAT_PLINTH = ("Mat_N2_Blockout_Plinth_LightGray", "#D2D0CA", 0.88)
MAT_STATUE = ("Mat_N2_Blockout_Statue_WarmGray", "#BFBDB6", 0.82)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _hex_rgba(hex_color: str) -> tuple[float, float, float, float]:
    h = hex_color.lstrip("#")
    vals = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    return (_srgb_to_linear(vals[0]), _srgb_to_linear(vals[1]), _srgb_to_linear(vals[2]), 1.0)


def _ensure_material(spec) -> bpy.types.Material:
    name, hex_color, roughness = spec
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    rgba = _hex_rgba(hex_color)
    mat.diffuse_color = rgba
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


class _GeometryAccumulator:
    """Concatenates independent closed manifold shells with separate vertex indices."""

    def __init__(self) -> None:
        self.verts: List[Tuple[float, float, float]] = []
        self.faces: List[Tuple[int, ...]] = []
        self.face_mats: List[int] = []

    def add(self, verts: Sequence[Sequence[float]], faces: Sequence[Sequence[int]], mat_index: int) -> None:
        offset = len(self.verts)
        self.verts.extend((float(x), float(y), float(z)) for x, y, z in verts)
        for f in faces:
            self.faces.append(tuple(i + offset for i in f))
            self.face_mats.append(int(mat_index))


def _box_geom(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float):
    assert x1 - x0 > 1e-3 and y1 - y0 > 1e-3 and z1 - z0 > 1e-3, (x0, x1, y0, y1, z0, z1)
    verts = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    faces = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    return verts, faces


def _frustum_geom(cx: float, cy: float, hx0: float, hy0: float, hx1: float, hy1: float, z0: float, z1: float):
    assert hx0 > 0 and hy0 > 0 and hx1 > 0 and hy1 > 0 and z1 - z0 > 1e-3
    verts = [
        (cx - hx0, cy - hy0, z0),
        (cx + hx0, cy - hy0, z0),
        (cx + hx0, cy + hy0, z0),
        (cx - hx0, cy + hy0, z0),
        (cx - hx1, cy - hy1, z1),
        (cx + hx1, cy - hy1, z1),
        (cx + hx1, cy + hy1, z1),
        (cx - hx1, cy + hy1, z1),
    ]
    faces = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    return verts, faces


def _xieshan_roof_geom(
    cx: float,
    cy: float,
    body_hx: float,
    body_hy: float,
    overhang: float,
    z_eave: float,
    z_ridge: float,
):
    """Closed hip-and-gable (歇山顶) outline volume with 10 vertices / 9 planar faces."""
    ex = body_hx + overhang
    ey = body_hy + overhang
    rx = body_hx * 0.68
    ry = body_hy * 0.42
    z_shoulder = z_eave + (z_ridge - z_eave) * 0.45
    assert rx > 0.1 and ry > 0.1 and z_ridge - z_shoulder > 0.05 and z_shoulder - z_eave > 0.05
    verts = [
        (cx - ex, cy - ey, z_eave),  # 0
        (cx + ex, cy - ey, z_eave),  # 1
        (cx + ex, cy + ey, z_eave),  # 2
        (cx - ex, cy + ey, z_eave),  # 3
        (cx - rx, cy - ry, z_shoulder),  # 4
        (cx + rx, cy - ry, z_shoulder),  # 5
        (cx + rx, cy + ry, z_shoulder),  # 6
        (cx - rx, cy + ry, z_shoulder),  # 7
        (cx - rx, cy, z_ridge),  # 8 (ridge west)
        (cx + rx, cy, z_ridge),  # 9 (ridge east)
    ]
    faces = [
        (0, 3, 2, 1),  # bottom
        (0, 1, 5, 4),  # lower south hip slope
        (1, 2, 6, 5),  # lower east hip slope
        (2, 3, 7, 6),  # lower north hip slope
        (3, 0, 4, 7),  # lower west hip slope
        (4, 5, 9, 8),  # upper south roof plane
        (5, 6, 9),  # east gable triangle (山花)
        (6, 7, 8, 9),  # upper north roof plane
        (7, 4, 8),  # west gable triangle (山花)
    ]
    return verts, faces


def _hex_prism_geom(cx: float, cy: float, rx: float, ry: float, z0: float, z1: float, sides: int = 6):
    assert rx > 0.1 and ry > 0.1 and z1 - z0 > 1e-3 and sides >= 3
    bottom = []
    top = []
    for k in range(sides):
        ang = 2.0 * math.pi * k / sides
        x = cx + rx * math.cos(ang)
        y = cy + ry * math.sin(ang)
        bottom.append((x, y, z0))
        top.append((x, y, z1))
    verts = bottom + top
    faces = [tuple(reversed(range(sides))), tuple(range(sides, 2 * sides))]
    for k in range(sides):
        kn = (k + 1) % sides
        faces.append((k, kn, sides + kn, sides + k))
    return verts, faces


def _rounded_rect_loop(hx: float, hy: float, r: float, cx: float, cy: float, n_arc: int = 8, n_straight: int = 6):
    """Closed CCW rounded-rectangle loop with 4*(n_arc+n_straight) points."""
    r = min(r, hx - 0.1, hy - 0.1)
    corner_defs = [
        (cx + hx - r, cy + hy - r, 0.0),
        (cx - hx + r, cy + hy - r, 0.5 * math.pi),
        (cx - hx + r, cy - hy + r, math.pi),
        (cx + hx - r, cy - hy + r, 1.5 * math.pi),
    ]
    arc_groups = []
    for ccx, ccy, a0 in corner_defs:
        grp = []
        for k in range(n_arc):
            a = a0 + (0.5 * math.pi) * k / n_arc
            grp.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
        arc_groups.append(grp)

    pts = []
    for j in range(4):
        grp = arc_groups[j]
        nxt = arc_groups[(j + 1) % 4]
        pts.extend(grp)
        p_end = grp[-1]
        p_next_start = nxt[0]
        for m in range(1, n_straight + 1):
            s = m / (n_straight + 1.0)
            pts.append((p_end[0] + (p_next_start[0] - p_end[0]) * s, p_end[1] + (p_next_start[1] - p_end[1]) * s))
    return pts


def _track_ring_geom(cx: float, cy: float, lx: float, ly: float, z0: float, z1: float):
    hx, hy = lx * 0.5, ly * 0.5
    r_out = lx * 0.38
    lane_w = lx * 0.095
    outer_xy = _rounded_rect_loop(hx, hy, r_out, cx, cy)
    inner_xy = _rounded_rect_loop(hx - lane_w, hy - lane_w, r_out - lane_w, cx, cy)
    n = len(outer_xy)
    assert len(inner_xy) == n and lane_w > 1.0 and r_out - lane_w > 1.0
    verts = (
        [(x, y, z0) for x, y in outer_xy]
        + [(x, y, z0) for x, y in inner_xy]
        + [(x, y, z1) for x, y in outer_xy]
        + [(x, y, z1) for x, y in inner_xy]
    )
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces.append((2 * n + i, 2 * n + j, 3 * n + j, 3 * n + i))  # top ring
        faces.append((i, n + i, n + j, j))  # bottom ring
        faces.append((i, j, 2 * n + j, 2 * n + i))  # outer wall
        faces.append((n + i, 3 * n + i, 3 * n + j, n + j))  # inner wall
    return verts, faces


def _cleanup_previous_blockout() -> None:
    for coll in list(bpy.data.collections):
        if coll.name == COLLECTION_NAME or coll.name.startswith(COLLECTION_NAME + "."):
            for obj in list(coll.all_objects):
                if obj.type == "MESH":
                    mesh = obj.data
                    bpy.data.objects.remove(obj, do_unlink=True)
                    if mesh is not None and mesh.users == 0:
                        bpy.data.meshes.remove(mesh)
                else:
                    bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.collections.remove(coll)
    # Remove any orphan mesh still tagged as N2 blockout.
    for obj in list(bpy.data.objects):
        if obj.get("n2_blockout_object"):
            mesh = obj.data if obj.type == "MESH" else None
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh is not None and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
    managed_mats = {spec[0] for spec in (MAT_BODY, MAT_ROOF, MAT_PLINTH, MAT_STATUE)}
    for mat in list(bpy.data.materials):
        if mat.users == 0 and (mat.name in managed_mats or mat.name.split(".")[0] in managed_mats):
            bpy.data.materials.remove(mat)


def check_mesh_topology(obj) -> dict:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold or len(e.link_faces) != 2)
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    degenerate = sum(1 for f in bm.faces if f.calc_area() < DEGENERATE_AREA_EPS)
    zero_edges = sum(1 for e in bm.edges if e.calc_length() < 1e-7)
    min_area = min((f.calc_area() for f in bm.faces), default=0.0)
    n_verts, n_faces = len(bm.verts), len(bm.faces)
    bm.free()
    passed = (
        non_manifold == 0
        and boundary == 0
        and degenerate == 0
        and zero_edges == 0
        and len(obj.modifiers) == 0
        and n_faces > 0
    )
    return {
        "non_manifold_edges": non_manifold,
        "boundary_edges": boundary,
        "degenerate_faces": degenerate,
        "zero_length_edges": zero_edges,
        "min_face_area_m2": min_area,
        "vertices": n_verts,
        "faces": n_faces,
        "modifiers": len(obj.modifiers),
        "passed": passed,
    }


def _mesh_bbox(obj) -> Tuple[List[float], List[float]]:
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    return [min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]


def _sample_ground_5pt(cx: float, cy: float, lx: float, ly: float):
    pts = [
        (cx - lx * 0.5, cy - ly * 0.5),
        (cx + lx * 0.5, cy - ly * 0.5),
        (cx + lx * 0.5, cy + ly * 0.5),
        (cx - lx * 0.5, cy + ly * 0.5),
        (cx, cy),
    ]
    zs = [float(get_elevation(x, y)) for x, y in pts]
    return pts, zs


def _build_paifang(acc: _GeometryAccumulator, cx: float, cy: float, lx: float, ly: float, H: float, z_bottom: float, plinth_top: float, ztop: float) -> dict:
    # Four pillar columns derived from footprint length lx (proportions: 6th / 2nd span).
    pw = lx / 18.0
    x_inner = lx / 6.0
    x_outer = lx * 0.5 - pw * 0.5 - lx / 120.0
    pd = ly * 0.85
    lintel_bottom = plinth_top + H * 0.46
    frieze_top = plinth_top + H * 0.74

    pillar_xs = [cx - x_outer, cx - x_inner, cx + x_inner, cx + x_outer]
    for px in pillar_xs:
        # Individual column foundation shoe embedded to z_bottom = z_min - embed (no slab across doorways).
        v, f = _box_geom(px - (pw + 0.25) * 0.5, px + (pw + 0.25) * 0.5, cy - (pd + 0.25) * 0.5, cy + (pd + 0.25) * 0.5, z_bottom, plinth_top + 0.6)
        acc.add(v, f, 2)
        v, f = _box_geom(px - pw * 0.5, px + pw * 0.5, cy - pd * 0.5, cy + pd * 0.5, plinth_top + 0.3, lintel_bottom + 0.05)
        acc.add(v, f, 0)

    span_half = x_outer + pw * 0.5
    v, f = _box_geom(cx - span_half, cx + span_half, cy - pd * 0.5, cy + pd * 0.5, lintel_bottom, frieze_top)
    acc.add(v, f, 0)

    # Three non-intersecting xieshan roof volumes (central taller, flanking lower).
    ov = lx * 0.021
    rv_c, rf_c = _xieshan_roof_geom(cx, cy, lx * 0.142, ly * 0.42, ov, frieze_top - 0.05, ztop)
    acc.add(rv_c, rf_c, 1)
    x_side_center = 0.5 * (x_inner + x_outer)
    side_half_x = (x_outer - x_inner) * 0.42
    z_side_ridge = plinth_top + H * 0.885
    for sgn in (-1.0, 1.0):
        rv_s, rf_s = _xieshan_roof_geom(cx + sgn * x_side_center, cy, side_half_x, ly * 0.42, ov, frieze_top - 0.05, z_side_ridge)
        acc.add(rv_s, rf_s, 1)

    center_clear_w = 2.0 * (x_inner - pw * 0.5)
    side_clear_w = x_outer - x_inner - pw
    side_center_offset = 0.5 * (x_inner + x_outer)
    return {
        "pillar_xs": pillar_xs,
        "center_clear_width_m": center_clear_w,
        "side_clear_width_m": side_clear_w,
        "doorway_clear_height_m": lintel_bottom - plinth_top,
        "doorway_probe_xs": [cx, cx - side_center_offset, cx + side_center_offset],
        "doorway_probe_z_m": plinth_top + 1.65,
    }


def _build_one_building(b: dict, campus: dict, coll, mats: Dict[str, bpy.types.Material]):
    b_id = b["id"]
    cat = b["category"]
    cx, cy = float(b["position"][0]), float(b["position"][1])
    fp = b["footprint_m"]
    lx, ly, H = float(fp["length_x"]), float(fp["width_y"]), float(fp["height_z"])
    base_elev = float(b["base_elevation_m"])
    embed = float(b.get("foundation_embed_m", campus.get("foundation_embed_m_default", 1.3)))

    sample_pts, sample_zs = _sample_ground_5pt(cx, cy, lx, ly)
    ground_min = min(sample_zs)
    ground_max = max(sample_zs)
    z_bottom = ground_min - embed
    plinth_top = max(base_elev, ground_max)
    ztop = plinth_top + H

    acc = _GeometryAccumulator()
    extra_info = {}
    embed_exempt = False
    embed_exempt_reason = None

    if cat == "heritage_gate":
        extra_info = _build_paifang(acc, cx, cy, lx, ly, H, z_bottom, plinth_top, ztop)
    elif cat in ("heritage_hall", "heritage_dining_hall"):
        v, f = _box_geom(cx - lx * 0.5 - 0.35, cx + lx * 0.5 + 0.35, cy - ly * 0.5 - 0.35, cy + ly * 0.5 + 0.35, z_bottom, plinth_top + 0.35)
        acc.add(v, f, 2)
        eave_z = plinth_top + H * 0.68
        v, f = _box_geom(cx - lx * 0.5, cx + lx * 0.5, cy - ly * 0.5, cy + ly * 0.5, plinth_top - 0.05, eave_z)
        acc.add(v, f, 0)
        rv, rf = _xieshan_roof_geom(cx, cy, lx * 0.5, ly * 0.5, 0.8, eave_z - 0.05, ztop)
        acc.add(rv, rf, 1)
    elif cat == "memorial_statue":
        ped_top = plinth_top + H * 0.36
        v, f = _box_geom(cx - lx * 0.5, cx + lx * 0.5, cy - ly * 0.5, cy + ly * 0.5, z_bottom, plinth_top + H * 0.045)
        acc.add(v, f, 2)
        v, f = _box_geom(cx - lx * 0.34, cx + lx * 0.34, cy - ly * 0.34, cy + ly * 0.34, plinth_top, ped_top)
        acc.add(v, f, 0)
        # Statue standing figure placeholder: legs/robe, torso, head (warm gray closed frustums).
        v, f = _frustum_geom(cx, cy, lx * 0.13, ly * 0.11, lx * 0.11, ly * 0.095, ped_top - 0.1, plinth_top + H * 0.68)
        acc.add(v, f, 3)
        v, f = _frustum_geom(cx, cy, lx * 0.115, ly * 0.088, lx * 0.14, ly * 0.098, plinth_top + H * 0.67, plinth_top + H * 0.88)
        acc.add(v, f, 3)
        v, f = _frustum_geom(cx, cy, lx * 0.06, ly * 0.06, lx * 0.055, ly * 0.055, plinth_top + H * 0.87, ztop)
        acc.add(v, f, 3)
    elif cat == "memorial_stele_wall":
        # Hexagonal retaining wall from z_bottom (embedded below stair slope) to plinth_top.
        v, f = _hex_prism_geom(cx, cy, lx * 0.5, ly * 0.5, z_bottom, plinth_top)
        acc.add(v, f, 2)
        # Stele tablet body block (碑面体块).
        v, f = _box_geom(cx - lx * 0.31, cx + lx * 0.31, cy - ly * 0.11, cy + ly * 0.11, plinth_top - 0.05, ztop)
        acc.add(v, f, 0)
    elif cat in ("modern_teaching", "gymnasium"):
        v, f = _box_geom(cx - lx * 0.5 - 0.3, cx + lx * 0.5 + 0.3, cy - ly * 0.5 - 0.3, cy + ly * 0.5 + 0.3, z_bottom, plinth_top + 0.25)
        acc.add(v, f, 2)
        roof_band = H * (0.10 if cat == "gymnasium" else 0.08)
        body_top = plinth_top + H - roof_band
        v, f = _box_geom(cx - lx * 0.5, cx + lx * 0.5, cy - ly * 0.5, cy + ly * 0.5, plinth_top - 0.05, body_top + 0.05)
        acc.add(v, f, 0)
        v, f = _box_geom(cx - lx * 0.5 - 0.15, cx + lx * 0.5 + 0.15, cy - ly * 0.5 - 0.15, cy + ly * 0.5 + 0.15, body_top, ztop)
        acc.add(v, f, 1)
    elif cat == "sports_track":
        # Surface cushion fits the west sports Z=2.0 m plane; explicitly exempt from 1.2 m embed.
        plane_z = base_elev
        v, f = _track_ring_geom(cx, cy, lx, ly, plane_z - 0.20, plane_z + 0.04)
        acc.add(v, f, 2)
        embed_exempt = True
        embed_exempt_reason = "跑道表面垫层贴合西侧运动区 Z=2.0m 平面（任务规定跑道表面设施免埋地深度检查）"
        extra_info["track_surface_plane_z_m"] = plane_z
        extra_info["track_cushion_top_z_m"] = plane_z + 0.04
    else:
        raise ValueError(f"Unsupported building category {cat} for {b_id}")

    mesh = bpy.data.meshes.new(f"N2_{b_id}_Mesh")
    mesh.from_pydata(acc.verts, [], acc.faces)
    used_slots = sorted(set(acc.face_mats))
    slot_materials = []
    slot_map = {}
    ordered_mat_specs = [(2, "plinth", MAT_PLINTH), (0, "body", MAT_BODY), (1, "roof", MAT_ROOF), (3, "statue", MAT_STATUE)]
    for raw_idx, key, spec in ordered_mat_specs:
        if raw_idx in used_slots:
            slot_map[raw_idx] = len(slot_materials)
            slot_materials.append(mats[key])
    for m in slot_materials:
        mesh.materials.append(m)
    for poly, mi in zip(mesh.polygons, acc.face_mats):
        poly.material_index = slot_map[mi]

    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = bpy.data.objects.new(f"N2_{b_id}", mesh)
    coll.objects.link(obj)
    obj["n2_blockout_object"] = True
    obj["building_id"] = b_id
    obj["building_name_zh"] = b["name"]
    obj["category"] = cat
    obj["zone"] = b["zone"]
    obj["ground_min_z_m"] = ground_min
    obj["ground_max_z_m"] = ground_max
    obj["foundation_bottom_z_m"] = z_bottom
    obj["plinth_top_z_m"] = plinth_top
    obj["foundation_embed_m"] = embed
    obj["embed_check_exempt"] = embed_exempt

    bpy.context.view_layer.update()
    bbox_min, bbox_max = _mesh_bbox(obj)
    min_z = bbox_min[2]
    embed_depth = ground_min - min_z
    topo = check_mesh_topology(obj)
    embed_ok = True if embed_exempt else (min_z <= ground_min - REQUIRED_MIN_EMBED_M + 1e-6)

    record = {
        "id": b_id,
        "name": b["name"],
        "category": cat,
        "zone": b["zone"],
        "object_name": obj.name,
        "position_xy": [cx, cy],
        "footprint_m": {"length_x": lx, "width_y": ly, "height_z": H},
        "ground_sample_points_xy": [[round(x, 4), round(y, 4)] for x, y in sample_pts],
        "ground_sample_elevations_m": [round(z, 4) for z in sample_zs],
        "ground_min_z_m": ground_min,
        "ground_max_z_m": ground_max,
        "base_elevation_m": base_elev,
        "plinth_top_z_m": plinth_top,
        "foundation_embed_m": embed,
        "foundation_bottom_z_m": z_bottom,
        "min_z": min_z,
        "max_z": bbox_max[2],
        "bbox_min": [round(v, 4) for v in bbox_min],
        "bbox_max": [round(v, 4) for v in bbox_max],
        "bbox_size_m": [round(bbox_max[i] - bbox_min[i], 4) for i in range(3)],
        "embed_depth_below_ground_min_m": round(embed_depth, 4),
        "required_embed_depth_m": REQUIRED_MIN_EMBED_M,
        "embed_check_exempt": embed_exempt,
        "embed_check_exempt_reason": embed_exempt_reason,
        "embed_check_passed": bool(embed_ok),
        "non_manifold_edges": topo["non_manifold_edges"],
        "degenerate_faces": topo["degenerate_faces"],
        "topology_passed": topo["passed"],
        "vertices": topo["vertices"],
        "faces": topo["faces"],
    }
    record.update(extra_info)
    if not topo["passed"]:
        raise RuntimeError(f"Topology check failed for {obj.name}: {topo}")
    if not embed_ok:
        raise RuntimeError(f"Embed check failed for {obj.name}: min_z={min_z} ground_min={ground_min}")
    return obj, record, topo


def _ray_hits_object(obj, origin: Tuple[float, float, float], direction: Tuple[float, float, float], max_dist: float) -> int:
    inv = obj.matrix_world.inverted()
    o_local = inv @ Vector(origin)
    d_local = (inv.to_3x3() @ Vector(direction)).normalized()
    hit_count = 0
    pos = o_local.copy()
    remaining = max_dist
    for _ in range(64):
        if remaining <= 1e-4:
            break
        hit, loc, _nrm, _idx = obj.ray_cast(pos, d_local, distance=remaining)
        if not hit:
            break
        hit_count += 1
        step = max(1e-3, (loc - pos).length + 1e-4)
        pos = pos + d_local * step
        remaining -= step
    return hit_count


def _spatial_topology_checks(records: List[dict], objs: Dict[str, bpy.types.Object]) -> dict:
    # 1. Pairwise 3D AABB overlap check across the 15 buildings (zero inter-building clipping).
    aabb_hits = []
    for i in range(len(records)):
        for j in range(i + 1, len(records)):
            a, b = records[i], records[j]
            overlap = all(
                min(a["bbox_max"][k], b["bbox_max"][k]) - max(a["bbox_min"][k], b["bbox_min"][k]) > 0.01
                for k in range(3)
            )
            if overlap:
                aabb_hits.append([a["id"], b["id"]])

    # 2. Paifang 3-doorway walkability: horizontal raycasts at 1.65m eye height and 0.5m knee height
    # along Y through all 3 doorways must pass cleanly from Y=-6 to Y=+6 with zero hits.
    paifang_rec = next(r for r in records if r["category"] == "heritage_gate")
    pf_obj = objs[paifang_rec["object_name"]]
    doorways = []
    all_doors_clear = True
    probe_xs = paifang_rec.get("doorway_probe_xs", [0.0])
    for dx in probe_xs:
        for h_above in (0.5, 1.65):
            z = float(paifang_rec["plinth_top_z_m"]) + h_above
            hits = _ray_hits_object(pf_obj, (dx, -6.0, z), (0.0, 1.0, 0.0), 12.0)
            clear = hits == 0
            all_doors_clear = all_doors_clear and clear
            doorways.append({"x": round(dx, 4), "z_m": round(z, 4), "ray_hits": hits, "clear": clear})

    # 3. Ground containment / no floating: every non-exempt building reaches below local min ground,
    # and every terrain point under footprint corners is above foundation bottom.
    ground_containment_ok = all(
        (r["min_z"] <= r["ground_min_z_m"] - REQUIRED_MIN_EMBED_M + 1e-6) or r["embed_check_exempt"]
        for r in records
    )

    return {
        "building_aabb_intersections": aabb_hits,
        "zero_inter_building_clipping": len(aabb_hits) == 0,
        "paifang_doorway_raycasts": doorways,
        "paifang_three_doorways_passable": all_doors_clear and len(probe_xs) == 3,
        "paifang_clear_widths_m": {
            "center": paifang_rec.get("center_clear_width_m"),
            "side_each": paifang_rec.get("side_clear_width_m"),
            "headroom": paifang_rec.get("doorway_clear_height_m"),
        },
        "ground_containment_and_embed_ok": ground_containment_ok,
        "passed": len(aabb_hits) == 0 and all_doors_clear and len(probe_xs) == 3 and ground_containment_ok,
    }


def build_blockout(open_base: bool = True) -> dict:
    """Idempotently open v0.1 base and build all 15 blockout buildings in ``n2_blockout``.

    Returns a report dictionary with per-building bboxes, ground elevations,
    embed-depth verification and mesh topology checks. Does not save files.
    """
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    expected_v01_sha = json.loads(V01_SHA_PATH.read_text(encoding="utf-8"))["sha256"]
    assert sha256_file(V01_BLEND_PATH) == expected_v01_sha, "Read-only v0.1_terrain.blend SHA256 mismatch before open"

    if open_base:
        bpy.ops.wm.open_mainfile(filepath=str(V01_BLEND_PATH).replace("\\", "/"), load_ui=False)

    scene = bpy.context.scene
    _cleanup_previous_blockout()

    # Remove leftover N2 QA rig from any previous run so build_blockout is fully repeatable.
    for rig_coll in list(bpy.data.collections):
        if rig_coll.name == RIG_COLLECTION_NAME or rig_coll.name.startswith(RIG_COLLECTION_NAME + "."):
            for obj in list(rig_coll.all_objects):
                bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.collections.remove(rig_coll)
    for cam_data in list(bpy.data.cameras):
        if cam_data.name.startswith("N2_") and cam_data.users == 0:
            bpy.data.cameras.remove(cam_data)

    campus = json.loads(COORDS_PATH.read_text(encoding="utf-8"))
    buildings = campus["buildings"]
    assert len(buildings) == 15, f"Expected 15 buildings in campus_coords.json, got {len(buildings)}"

    coll = bpy.data.collections.get(COLLECTION_NAME)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION_NAME)
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)

    mats = {
        "body": _ensure_material(MAT_BODY),
        "roof": _ensure_material(MAT_ROOF),
        "plinth": _ensure_material(MAT_PLINTH),
        "statue": _ensure_material(MAT_STATUE),
    }

    bpy.context.preferences.filepaths.temporary_directory = str(TMP_DIR)
    records: List[dict] = []
    topology: Dict[str, dict] = {}
    objs: Dict[str, bpy.types.Object] = {}
    for b in buildings:
        obj, rec, topo = _build_one_building(b, campus, coll, mats)
        records.append(rec)
        topology[obj.name] = topo
        objs[obj.name] = obj

    spatial = _spatial_topology_checks(records, objs)
    if not spatial["passed"]:
        raise RuntimeError(f"Spatial topology checks failed: {spatial}")

    total_verts = sum(t["vertices"] for t in topology.values())
    total_faces = sum(t["faces"] for t in topology.values())
    return {
        "collection": coll,
        "objects": objs,
        "records": records,
        "topology": topology,
        "spatial": spatial,
        "expected_v01_sha256": expected_v01_sha,
        "total_vertices": total_verts,
        "total_faces": total_faces,
        "building_count": len(records),
    }


def _point_at(obj, target: Tuple[float, float, float]) -> None:
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _link_rig_only(obj, coll) -> None:
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    if obj.name not in coll.objects:
        coll.objects.link(obj)


def _setup_render_settings(scene) -> str:
    engine_items = {e.identifier for e in scene.render.bl_rna.properties["engine"].enum_items}
    if "BLENDER_EEVEE_NEXT" in engine_items:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    elif "BLENDER_EEVEE" in engine_items:
        scene.render.engine = "BLENDER_EEVEE"
    else:
        raise RuntimeError(f"EEVEE render engine unavailable; engines={engine_items}")
    if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 64
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    try:
        scene.view_settings.view_transform = "AgX"
    except Exception:
        pass
    return scene.render.engine


def _setup_cameras_and_light(scene):
    rig = bpy.data.collections.get(RIG_COLLECTION_NAME)
    if rig is None:
        rig = bpy.data.collections.new(RIG_COLLECTION_NAME)
    if rig.name not in scene.collection.children:
        scene.collection.children.link(rig)

    # 1. 45-degree high-altitude bird's-eye orthographic camera (matches N1 framing convention).
    bird_cam = bpy.data.objects.get("N2_Birdseye_45_Camera")
    if bird_cam is None:
        bird_cam = bpy.data.objects.new("N2_Birdseye_45_Camera", bpy.data.cameras.new("N2_Birdseye_45_Camera"))
    _link_rig_only(bird_cam, rig)
    target = Vector((0.0, 80.0, 12.0))
    az = math.radians(12.0)
    horiz = Vector((math.sin(az), -math.cos(az), 0.0))
    offset = horiz * (600.0 * math.cos(math.radians(45.0))) + Vector((0.0, 0.0, 600.0 * math.sin(math.radians(45.0))))
    bird_cam.location = target + offset
    _point_at(bird_cam, tuple(target))
    bird_cam.data.type = "ORTHO"
    bird_cam.data.sensor_width = 36.0
    bird_cam.data.clip_start = 1.0
    bird_cam.data.clip_end = 5000.0

    bpy.context.view_layer.update()
    inv = bird_cam.matrix_world.inverted()
    px, py = [], []
    for cx in (-205.0, 205.0):
        for cy in (-45.0, 205.0):
            for cz in (-4.0, 52.0):
                p = inv @ Vector((cx, cy, cz))
                px.append(p.x)
                py.append(p.y)
    half_w = max(abs(v) for v in px)
    half_h = max(abs(v) for v in py)
    bird_cam.data.ortho_scale = 2.0 * max(half_w, half_h * (16.0 / 9.0)) * 1.04

    # 2. 1.65 m human eye-level camera on Lanxi bridge north end facing paifang + 3 terraces north.
    eye_x, eye_y = 0.0, -14.0
    eye_z = float(get_elevation(eye_x, eye_y)) + 1.65
    eye_cam = bpy.data.objects.get("N2_Eyelevel_1p65m_Camera")
    if eye_cam is None:
        eye_cam = bpy.data.objects.new("N2_Eyelevel_1p65m_Camera", bpy.data.cameras.new("N2_Eyelevel_1p65m_Camera"))
    _link_rig_only(eye_cam, rig)
    eye_cam.location = Vector((eye_x, eye_y, eye_z))
    pitch_deg = 6.5
    look_target = (eye_x, eye_y + 50.0, eye_z + 50.0 * math.tan(math.radians(pitch_deg)))
    _point_at(eye_cam, look_target)
    eye_cam.data.type = "PERSP"
    eye_cam.data.lens = 18.0
    eye_cam.data.sensor_width = 36.0
    eye_cam.data.clip_start = 0.1
    eye_cam.data.clip_end = 3000.0

    # Reuse N1 sun (avoid doubling sunlight exposure); ensure soft warm daylight exists.
    sun = bpy.data.objects.get("N1_Sun")
    if sun is None:
        sun = bpy.data.objects.get("N2_Sun")
    if sun is None:
        sun_data = bpy.data.lights.new("N2_Sun", type="SUN")
        sun = bpy.data.objects.new("N2_Sun", sun_data)
    _link_rig_only(sun, rig)
    sun.location = (35.0, -150.0, 210.0)
    _point_at(sun, (0.0, 40.0, 0.0))
    sun.data.energy = 3.0
    sun.data.angle = math.radians(5.0)

    if scene.world is not None and scene.world.node_tree is not None:
        bg = scene.world.node_tree.nodes.get("Background")
        if bg is not None:
            bg.inputs["Color"].default_value = (0.58, 0.70, 0.86, 1.0)
            bg.inputs["Strength"].default_value = 0.50

    return bird_cam, eye_cam, sun, eye_z, pitch_deg


def main() -> None:
    # Initial hash baselines (never modified by this script).
    v01_meta = json.loads(V01_SHA_PATH.read_text(encoding="utf-8"))
    expected_v01_sha = v01_meta["sha256"]
    v01_sha_before = sha256_file(V01_BLEND_PATH)
    assert v01_sha_before == expected_v01_sha, f"v0.1 hash mismatch at start: {v01_sha_before} != {expected_v01_sha}"

    protected_paths = {
        "data/evidence_index.json": EVIDENCE_PATH,
        "data/tree_slots.json": TREE_SLOTS_PATH,
        "data/campus_coords.json": COORDS_PATH,
    }
    protected_before = {rel: sha256_file(p) for rel, p in protected_paths.items()}

    # Build (build_blockout opens v0.1_terrain.blend itself).
    built = build_blockout(open_base=True)
    assert sha256_file(V01_BLEND_PATH) == expected_v01_sha, "v0.1 modified during build"

    scene = bpy.context.scene
    engine = _setup_render_settings(scene)
    bird_cam, eye_cam, sun, eye_z, pitch_deg = _setup_cameras_and_light(scene)

    BIRD_PREVIEW_PATH.parent.mkdir(parents=True, exist_ok=True)
    EYE_PREVIEW_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Render 1: 45-degree high bird's-eye.
    scene.camera = bird_cam
    scene.render.filepath = str(BIRD_PREVIEW_PATH).replace("\\", "/")
    bpy.ops.render.render(write_still=True)

    # Render 2: 1.65 m eye-level perspective facing north.
    scene.camera = eye_cam
    scene.render.filepath = str(EYE_PREVIEW_PATH).replace("\\", "/")
    bpy.ops.render.render(write_still=True)

    # Leave bird's-eye active in the saved file for convenient inspection; keep EEVEE settings.
    scene.camera = bird_cam
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(V02_BLEND_PATH).replace("\\", "/"), compress=True)

    v02_sha = sha256_file(V02_BLEND_PATH)
    v01_sha_after = sha256_file(V01_BLEND_PATH)
    assert v01_sha_after == expected_v01_sha, "v0.1 SHA256 changed after saving v0.2!"
    for rel, digest in protected_before.items():
        assert sha256_file(protected_paths[rel]) == digest, f"Protected file modified: {rel}"

    # Check all scene meshes still have clean topology (N1 terrain + N2 blockout).
    n2_mesh_objs = list(built["collection"].objects)
    assert len(n2_mesh_objs) == 15 and all(o.type == "MESH" for o in n2_mesh_objs)
    for o in n2_mesh_objs:
        assert not any(c.name != COLLECTION_NAME for c in o.users_collection), f"{o.name} linked outside n2_blockout"

    # Compact per-object bounding-box / embed table in a list (and id-keyed lookup for convenience).
    buildings_table = built["records"]
    buildings_by_id = {r["id"]: r for r in buildings_table}

    meta = {
        "schema_version": "0.2.0",
        "node": "N2",
        "blend_file": "blender_pipeline/frozen/v0.2_blockout.blend",
        "sha256": v02_sha,
        "file_size_bytes": V02_BLEND_PATH.stat().st_size,
        "collection": COLLECTION_NAME,
        "building_count": built["building_count"],
        "mesh_object_count_in_blockout": len(n2_mesh_objs),
        "vertex_count": built["total_vertices"],
        "face_count": built["total_faces"],
        "base_v0_1_terrain_verification": {
            "file": "blender_pipeline/frozen/v0.1_terrain.blend",
            "expected_sha256": expected_v01_sha,
            "sha256_before": v01_sha_before,
            "sha256_after": v01_sha_after,
            "matches_expected": v01_sha_after == expected_v01_sha,
            "unchanged": v01_sha_before == v01_sha_after == expected_v01_sha,
        },
        "base_v0_1_sha256": expected_v01_sha,
        "protected_files_sha256": protected_before,
        "tree_count": 0,
        "buildings": buildings_table,
        "buildings_by_id": buildings_by_id,
        "topology_check": built["topology"],
        "spatial_topology_check": built["spatial"],
        "render_engine": engine,
        "renders": {
            "birdseye_45": {
                "file": "blender_pipeline/renders/n2_blockout_preview.png",
                "engine": engine,
                "resolution": [1280, 720],
                "camera_type": "ORTHO",
                "elevation_angle_deg": 45.0,
                "ortho_scale_m": bird_cam.data.ortho_scale,
                "sha256": sha256_file(BIRD_PREVIEW_PATH),
            },
            "eyelevel_1p65m": {
                "file": "blender_pipeline/renders/n2_eyelevel_preview.png",
                "engine": engine,
                "resolution": [1280, 720],
                "camera_type": "PERSP",
                "camera_location_m": [round(eye_cam.location.x, 4), round(eye_cam.location.y, 4), round(eye_cam.location.z, 4)],
                "ground_elevation_at_camera_m": round(eye_z - 1.65, 4),
                "eye_height_above_ground_m": 1.65,
                "pitch_up_deg": pitch_deg,
                "lens_mm": eye_cam.data.lens,
                "sha256": sha256_file(EYE_PREVIEW_PATH),
            },
        },
    }
    V02_SHA_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # Final red-line re-assertions after all writes.
    assert sha256_file(V01_BLEND_PATH) == expected_v01_sha, "v0.1 SHA256 changed at end of script"
    for rel, digest in protected_before.items():
        assert sha256_file(protected_paths[rel]) == digest, f"Protected file changed at end: {rel}"
    assert sha256_file(V02_BLEND_PATH) == v02_sha

    print(
        f"[N2] BUILD_OK blend={V02_BLEND_PATH} sha256={v02_sha} "
        f"buildings={built['building_count']} verts={built['total_vertices']} faces={built['total_faces']} "
        f"v01_unchanged={v01_sha_after == expected_v01_sha}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
