"""Independent reopen verifier for N1 frozen deliverables.

Usage (fresh process, loading the .blend before running this script):
    D:/Blender/blender.exe --background blender_pipeline/frozen/v0.1_terrain.blend \
        --python-exit-code 1 --python blender_pipeline/qa/verify_n1.py
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

import bpy
import bmesh

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from blender_pipeline.utils.elevation import (  # noqa: E402
    bridge_deck_z,
    get_elevation,
    validate_axis_profile,
)

BLEND_PATH = PROJECT_ROOT / "blender_pipeline" / "frozen" / "v0.1_terrain.blend"
SHA_PATH = PROJECT_ROOT / "blender_pipeline" / "frozen" / "v0.1_terrain.sha256.json"
GRID_PATH = PROJECT_ROOT / "data" / "elevation_grid.json"
PREVIEW_PATH = PROJECT_ROOT / "blender_pipeline" / "renders" / "n1_terrain_preview.png"

EXPECTED_TERRAIN_SLOTS = [
    "Mat_Granite_Axis",
    "Mat_Stair_Granite",
    "Mat_Campus_Lawn",
    "Mat_Sports_Pad",
    "Mat_Modern_Ground",
    "Mat_Mountain_Green",
    "Mat_Riverbed",
]

# Baseline hashes recorded before N1 edits (N0 red-line protection).
N0_PROTECTED_SHA256 = {
    "data/campus_coords.json": "3109073f38b69c634ce57a547fb6fc60387187211ecfc1c448ca7eb307600d91",
    "data/evidence_index.json": "c171ff7ce0586b2b6cc6156c6915c9c4b50273cbc1c6cb40749ad60e05663ed6",
    "data/tree_slots.json": "07b1cb012e00392de8f52cd8d46579e6ee2acd1bf3ca70418f17ea28f4ff784a",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def independent_topology(obj) -> dict:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.index_update()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold or len(e.link_faces) != 2)
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    degenerate = sum(1 for f in bm.faces if f.calc_area() < 1e-6)
    min_area = min((f.calc_area() for f in bm.faces), default=0.0)
    result = {
        "vertices": len(bm.verts),
        "faces": len(bm.faces),
        "non_manifold_edges": non_manifold,
        "boundary_edges": boundary,
        "degenerate_faces": degenerate,
        "min_face_area": min_area,
        "modifiers": len(obj.modifiers),
    }
    bm.free()
    result["ok"] = (
        non_manifold == 0
        and boundary == 0
        and degenerate == 0
        and result["modifiers"] == 0
    )
    return result


def raycast_down(obj, x: float, y: float, z_start: float = 200.0):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    eval_obj = obj.evaluated_get(depsgraph)
    inv = obj.matrix_world.inverted()
    from mathutils import Vector
    origin = inv @ Vector((x, y, z_start))
    direction = (inv.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()
    hit, loc, normal, _idx = eval_obj.ray_cast(origin, direction)
    if not hit:
        return None
    return (obj.matrix_world @ loc).z


def verify() -> dict:
    failures = []

    def check(cond: bool, label: str):
        if not cond:
            failures.append(label)

    check(BLEND_PATH.exists(), "blend file exists")
    loaded_path = Path(bpy.data.filepath).resolve()
    check(loaded_path == BLEND_PATH.resolve(), f"opened blend path {loaded_path} == {BLEND_PATH}")
    check(SHA_PATH.exists(), "sha256 json exists")
    meta = json.loads(SHA_PATH.read_text(encoding="utf-8"))
    disk_sha = sha256_file(BLEND_PATH)
    check(disk_sha == meta["sha256"], "blend sha256 matches frozen sha256 json")

    for rel, expected_hash in N0_PROTECTED_SHA256.items():
        check(sha256_file(PROJECT_ROOT / rel) == expected_hash, f"N0 protected file unchanged: {rel}")
    tree_data = json.loads((PROJECT_ROOT / "data" / "tree_slots.json").read_text(encoding="utf-8"))
    check(tree_data.get("trees") == [], "tree_slots.json trees remains []")
    check(tree_data.get("no_solid_collider_for_foliage") is True, "no_solid_collider_for_foliage true")

    # Deliverable files and PNG resolution from IHDR.
    for p in (GRID_PATH, PREVIEW_PATH):
        check(p.exists() and p.stat().st_size > 0, f"{p.name} exists and non-empty")
    if PREVIEW_PATH.exists():
        header = PREVIEW_PATH.read_bytes()[:24]
        w, h = struct.unpack(">II", header[16:24])
        check((w, h) == (1280, 720), f"preview resolution 1280x720 (got {(w, h)})")

    coll = bpy.data.collections.get("z01_terrain_paving")
    check(coll is not None, "collection z01_terrain_paving exists")
    names = {o.name for o in coll.objects} if coll else set()
    check({"Terrain_Master", "Lanxi_Water", "Lanxi_Bridge"} <= names, f"required objects in collection: {names}")
    check(len(list(bpy.data.collections)) == len({c.name for c in bpy.data.collections}), "no duplicate collection names")

    # No buildings or trees placed in N1.
    extra_mesh_objs = [
        o.name for o in bpy.data.objects
        if o.type == "MESH" and o.name not in ("Terrain_Master", "Lanxi_Water", "Lanxi_Bridge")
    ]
    check(extra_mesh_objs == [], f"no extra mesh objects (buildings/trees/overlays): {extra_mesh_objs}")

    topo = {}
    for name in ("Terrain_Master", "Lanxi_Water", "Lanxi_Bridge"):
        obj = bpy.data.objects.get(name)
        check(obj is not None and obj.type == "MESH", f"{name} mesh object exists")
        if obj is not None:
            t = independent_topology(obj)
            topo[name] = t
            check(t["ok"], f"{name} 0 non-manifold / 0 degenerate / no modifiers: {t}")
            if name in meta.get("objects", {}):
                check(meta["objects"][name]["vertices"] == t["vertices"], f"{name} vertex count matches metadata")
                check(meta["objects"][name]["faces"] == t["faces"], f"{name} face count matches metadata")

    terrain = bpy.data.objects.get("Terrain_Master")
    slots = [s.material.name if s.material else None for s in terrain.material_slots] if terrain else []
    check(slots == EXPECTED_TERRAIN_SLOTS, f"Terrain_Master 7 material slots exact: {slots}")
    if terrain:
        used_indices = {p.material_index for p in terrain.data.polygons}
        check(used_indices == set(range(7)), f"all 7 terrain material slots used: {used_indices}")

    bpy.context.view_layer.update()
    ray_checks = []
    if terrain:
        sample_xy = [
            (0.0, -40.0), (-20.0, -21.5), (30.0, -18.0), (-60.0, -10.0),
            (0.0, -4.0), (0.0, 0.0), (25.0, 5.0), (-20.0, 30.0), (0.0, 30.0),
            (0.0, 70.0), (-30.0, 70.0), (0.0, 120.0), (20.0, 125.0),
            (-136.0, 81.0), (-120.0, 40.0), (-150.0, 150.0), (92.0, 30.0), (150.0, 80.0),
            (0.0, 150.0), (10.0, 180.0), (-40.0, 200.0),
        ]
        for x, y in sample_xy:
            hit_z = raycast_down(terrain, x, y)
            expected_z = get_elevation(x, y)
            diff = abs(hit_z - expected_z) if hit_z is not None else 999.0
            ray_checks.append({"x": x, "y": y, "mesh_z": hit_z, "function_z": expected_z, "abs_diff": diff})
            check(hit_z is not None and diff < 0.06, f"raycast vs get_elevation ({x},{y}): mesh={hit_z} fn={expected_z}")

    bridge = bpy.data.objects.get("Lanxi_Bridge")
    if bridge:
        for y in (-35.0 + 1e-4, -32.0, -28.0, -21.5, -15.0, -11.0, -8.0 - 1e-4):
            hit_z = raycast_down(bridge, 0.0, y)
            expected_z = bridge_deck_z(y)
            diff = abs(hit_z - expected_z) if hit_z is not None else 999.0
            check(hit_z is not None and diff < 0.01, f"bridge deck raycast y={y}: mesh={hit_z} fn={expected_z}")
        # Bridge south abutment bottom is well below Z=0 riverbank ground.
        min_end_z = min(v.co.z for v in bridge.data.vertices if abs(v.co.y - (-35.0)) < 1e-4)
        check(min_end_z < -3.0, f"bridge south abutment embedded below bank (min z {min_end_z})")

    axis = validate_axis_profile(0.0, -30.0, 130.0, 0.5)
    check(axis["ok"], f"axis X=0 0.5m sample continuity + riser validation: {axis}")

    grid = json.loads(GRID_PATH.read_text(encoding="utf-8"))
    check(grid["boundary_check"]["passed"] is True, "elevation_grid boundary_check passed")
    check(len(grid["grid_z"]) == grid["ny"] and all(len(r) == grid["nx"] for r in grid["grid_z"]), "grid dimensions match nx*ny")

    summary = {
        "ok": not failures,
        "failures": failures,
        "topology": topo,
        "raycast_samples": len(ray_checks),
        "max_raycast_diff_m": max((r["abs_diff"] for r in ray_checks), default=None),
        "axis_profile": {
            "ok": axis["ok"],
            "sample_count": axis["sample_count"],
            "max_non_stair_delta_m": axis["non_stair_max_delta_m"],
            "max_measured_riser_m": axis["max_measured_riser_m"],
            "risers_checked": axis["riser_count_checked"],
        },
        "blend_sha256": disk_sha,
    }
    print("[N1_VERIFY] " + json.dumps(summary, ensure_ascii=False))
    if failures:
        raise RuntimeError("N1 verification failed: " + "; ".join(failures))
    return summary


if __name__ == "__main__":
    try:
        verify()
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
