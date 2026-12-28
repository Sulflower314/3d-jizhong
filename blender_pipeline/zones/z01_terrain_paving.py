"""N1 authoritative single-layer terrain and functional paving zone.

Builds one continuous shared-edge, zero-overlap terrain/paving mesh
(``Terrain_Master``) with 7 material slots, plus ``Lanxi_Water`` and the solid
arch bridge ``Lanxi_Bridge``. Run directly with Blender to export the elevation
grid, render the preview and freeze ``v0.1_terrain.blend``.
"""

from __future__ import annotations

import hashlib
import json
import sys
import traceback
from pathlib import Path

import bpy
import bmesh

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from blender_pipeline.utils.elevation import (  # noqa: E402
    BRIDGE_HALF_WIDTH,
    MESH_RISER_RUN_M,
    PROJECT_ROOT as ELEV_ROOT,
    WATER_Z,
    build_mesh_x_cols,
    build_mesh_y_rows,
    bridge_deck_z,
    bridge_soffit_z,
    export_elevation_grid,
    terrain_surface_z,
    valley_ground_z,
    validate_axis_profile,
)

ZONE_COLLECTION_NAME = "z01_terrain_paving"
FROZEN_DIR = PROJECT_ROOT / "blender_pipeline" / "frozen"
BLEND_PATH = FROZEN_DIR / "v0.1_terrain.blend"
SHA_PATH = FROZEN_DIR / "v0.1_terrain.sha256.json"
PREVIEW_PATH = PROJECT_ROOT / "blender_pipeline" / "renders" / "n1_terrain_preview.png"
GRID_PATH = PROJECT_ROOT / "data" / "elevation_grid.json"

TERRAIN_BASE_BOTTOM_Z = -6.0

# Exact 7 material slots required on Terrain_Master, in slot order.
TERRAIN_MATERIAL_SPECS = (
    ("Mat_Granite_Axis", "#B2AEA5", 0.62),     # 0 中轴花岗岩大道与广场
    ("Mat_Stair_Granite", "#8E8B83", 0.68),    # 1 石阶
    ("Mat_Campus_Lawn", "#467334", 0.90),      # 2 校园草坪
    ("Mat_Sports_Pad", "#9A5242", 0.86),       # 3 西侧运动场基底
    ("Mat_Modern_Ground", "#C5C8CB", 0.78),    # 4 东侧教学区铺装
    ("Mat_Mountain_Green", "#2E5C34", 0.92),   # 5 寿屏山绿坡
    ("Mat_Riverbed", "#6F6856", 0.88),         # 6 兰溪河床
)

MAT_RIVERBED_SLOT = 6
MAT_LAWN_SLOT = 2


def _srgb_channel_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _hex_to_rgba(hex_color: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (
        _srgb_channel_to_linear(r),
        _srgb_channel_to_linear(g),
        _srgb_channel_to_linear(b),
        alpha,
    )


def ensure_material(name: str, hex_color: str, roughness: float, alpha: float = 1.0, transmission: float = 0.0):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    rgba = _hex_to_rgba(hex_color, alpha)
    mat.diffuse_color = rgba
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = roughness
        if "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = alpha
        if "Transmission Weight" in bsdf.inputs:
            bsdf.inputs["Transmission Weight"].default_value = transmission
    if alpha < 1.0:
        if hasattr(mat, "surface_render_method"):
            options = {e.identifier for e in mat.bl_rna.properties["surface_render_method"].enum_items}
            if "BLENDED" in options:
                mat.surface_render_method = "BLENDED"
            elif "DITHERED" in options:
                mat.surface_render_method = "DITHERED"
        mat.use_backface_culling = False
    return mat


def terrain_material_index(cx: float, cy: float) -> int:
    # South Lanxi river valley and banks.
    if cy < -8.0:
        return MAT_RIVERBED_SLOT if valley_ground_z(cy) < -0.62 else MAT_LAWN_SLOT

    # Mountain slope (with the west sports flat pad extending to Y=170).
    if cy >= 132.0:
        if -190.0 <= cx <= -86.0 and cy < 170.0:
            return 3  # Mat_Sports_Pad
        return 5  # Mat_Mountain_Green

    # Ceremonial stairs on the central passage (uninterrupted full-width bands).
    in_stair_band = (8.0 <= cy < 13.0) or (46.0 <= cy < 56.0) or (88.0 <= cy < 98.0)
    if in_stair_band and abs(cx) <= 24.0:
        return 1  # Mat_Stair_Granite

    # Flat west sports pad (Z=2.0 m for Y>=18) sized around the reference track
    # footprint, and flat east modern platform (Z=2.0 m).
    if -190.0 <= cx <= -86.0 and 18.0 <= cy < 170.0:
        return 3  # Mat_Sports_Pad
    if cx >= 64.0 and cy < 132.0:
        return 4  # Mat_Modern_Ground

    # Granite central axis avenue and landing plazas (material assignment only,
    # all part of the single shared-edge surface; kept clear of stair bands).
    is_axis_avenue = abs(cx) <= 9.0
    is_gate_plaza = abs(cx) <= 22.0 and -8.0 <= cy <= 7.0
    is_statue_plaza = abs(cx) <= 12.0 and 20.0 <= cy <= 36.0
    is_hall_forecourt = abs(cx) <= 18.0 and 104.0 <= cy <= 132.0
    if is_axis_avenue or is_gate_plaza or is_statue_plaza or is_hall_forecourt:
        return 0  # Mat_Granite_Axis

    return MAT_LAWN_SLOT


def _closed_grid_solid_geometry(xs, ys, top_z_fn, bottom_z_fn, top_mat_fn=None, default_mat=0):
    """Build closed 2-manifold (top + bottom + perimeter skirt) quad geometry."""
    nx, ny = len(xs), len(ys)
    n_top = nx * ny
    verts = []
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            verts.append((float(x), float(y), float(top_z_fn(i, j))))
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            verts.append((float(x), float(y), float(bottom_z_fn(i, j))))

    faces = []
    face_mats = []
    for j in range(ny - 1):
        for i in range(nx - 1):
            v00 = j * nx + i
            v10 = j * nx + i + 1
            v11 = (j + 1) * nx + i + 1
            v01 = (j + 1) * nx + i
            faces.append((v00, v10, v11, v01))
            cx = 0.5 * (xs[i] + xs[i + 1])
            cy = 0.5 * (ys[j] + ys[j + 1])
            face_mats.append(int(top_mat_fn(cx, cy) if top_mat_fn is not None else default_mat))

            b00 = n_top + v00
            b10 = n_top + v10
            b11 = n_top + v11
            b01 = n_top + v01
            faces.append((b00, b01, b11, b10))
            face_mats.append(default_mat)

    # South and north skirts.
    for i in range(nx - 1):
        t0, t1 = i, i + 1
        b0, b1 = n_top + i, n_top + i + 1
        faces.append((t0, b0, b1, t1))
        face_mats.append(default_mat)
        jn = ny - 1
        tn0, tn1 = jn * nx + i, jn * nx + i + 1
        bn0, bn1 = n_top + tn0, n_top + tn1
        faces.append((tn1, bn1, bn0, tn0))
        face_mats.append(default_mat)

    # West and east skirts.
    for j in range(ny - 1):
        tw0, tw1 = j * nx, (j + 1) * nx
        bw0, bw1 = n_top + tw0, n_top + tw1
        faces.append((tw1, tw0, bw0, bw1))
        face_mats.append(default_mat)
        te0, te1 = j * nx + nx - 1, (j + 1) * nx + nx - 1
        be0, be1 = n_top + te0, n_top + te1
        faces.append((te0, te1, be1, be0))
        face_mats.append(default_mat)

    return verts, faces, face_mats


def _mesh_object_from_geometry(name, geometry, materials, collection):
    verts, faces, face_mats = geometry
    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    for mat in materials:
        mesh.materials.append(mat)
    for poly, mi in zip(mesh.polygons, face_mats):
        poly.material_index = mi

    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def check_mesh_topology(obj) -> dict:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold or len(e.link_faces) != 2)
    boundary_edges = sum(1 for e in bm.edges if e.is_boundary)
    degenerate = sum(1 for f in bm.faces if f.calc_area() < 1e-6)
    tiny_edges = sum(1 for e in bm.edges if e.calc_length() < 1e-7)
    min_area = min(f.calc_area() for f in bm.faces) if bm.faces else 0.0
    face_count = len(bm.faces)
    vert_count = len(bm.verts)
    bm.free()

    # Confirm single-layer XY tiling on Terrain_Master: projected area of
    # upward-facing top polygons must equal domain area and their count must
    # match the single top grid (no stacked patches).
    single_layer_ok = None
    projected_xy_area = None
    top_grid_face_count = obj.get("top_grid_face_count", None)
    if obj.name == "Terrain_Master":
        nx, ny = int(obj["grid_nx"]), int(obj["grid_ny"])
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.verts.index_update()
        projected_xy_area = 0.0
        up_faces = 0
        for f in bm.faces:
            if all(v.index < nx * ny for v in f.verts):
                up_faces += 1
                projected_xy_area += abs(f.normal.z) * f.calc_area()
        bm.free()
        expected_area = 440.0 * 270.0  # X in [-220, 220], Y in [-50, 220]
        single_layer_ok = (up_faces == (nx - 1) * (ny - 1) == top_grid_face_count) and abs(projected_xy_area - expected_area) < 1.0

    result = {
        "non_manifold_edges": non_manifold,
        "boundary_edges": boundary_edges,
        "degenerate_faces_lt_1e-6": degenerate,
        "zero_length_edges": tiny_edges,
        "min_face_area_m2": min_area,
        "vertex_count": vert_count,
        "face_count": face_count,
        "single_layer_xy_ok": single_layer_ok,
    }
    result["passed"] = (
        non_manifold == 0
        and boundary_edges == 0
        and degenerate == 0
        and tiny_edges == 0
        and single_layer_ok is not False
    )
    return result


def _cleanup_previous_zone() -> None:
    for coll in list(bpy.data.collections):
        if coll.name.startswith("z01_"):
            for obj in list(coll.all_objects):
                bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.collections.remove(coll)
    for obj in list(bpy.data.objects):
        if obj.name in ("Terrain_Master", "Lanxi_Water", "Lanxi_Bridge") or obj.name.startswith("z01_"):
            bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    managed_mat_names = {spec[0] for spec in TERRAIN_MATERIAL_SPECS} | {"Mat_Lanxi_Water"}
    for mat in list(bpy.data.materials):
        if mat.users == 0 and (mat.name in managed_mat_names or mat.name.split(".")[0] in managed_mat_names):
            bpy.data.materials.remove(mat)


def build_zone(scene=None) -> dict:
    """Idempotent builder for collection ``z01_terrain_paving``."""
    if scene is None:
        scene = bpy.context.scene
    _cleanup_previous_zone()

    coll = bpy.data.collections.new(ZONE_COLLECTION_NAME)
    scene.collection.children.link(coll)

    terrain_mats = [ensure_material(name, hx, rough) for name, hx, rough in TERRAIN_MATERIAL_SPECS]
    water_mat = ensure_material("Mat_Lanxi_Water", "#3B8EA5", 0.14, alpha=0.76, transmission=0.25)

    # 1. Terrain_Master: single shared-edge top heightfield with deep closed base.
    xs = build_mesh_x_cols()
    row_pairs = build_mesh_y_rows(riser_run=MESH_RISER_RUN_M)
    ys = [r[0] for r in row_pairs]
    overrides = [r[1] for r in row_pairs]
    nx, ny = len(xs), len(ys)

    def terrain_top(i, j):
        return terrain_surface_z(xs[i], ys[j], overrides[j])

    def terrain_bottom(_i, _j):
        return TERRAIN_BASE_BOTTOM_Z

    terrain_geom = _closed_grid_solid_geometry(xs, ys, terrain_top, terrain_bottom, terrain_material_index, MAT_LAWN_SLOT)
    terrain_obj = _mesh_object_from_geometry("Terrain_Master", terrain_geom, terrain_mats, coll)
    terrain_obj["single_layer"] = True
    terrain_obj["grid_nx"] = nx
    terrain_obj["grid_ny"] = ny
    terrain_obj["top_grid_face_count"] = (nx - 1) * (ny - 1)
    terrain_obj["mesh_riser_run_m"] = MESH_RISER_RUN_M
    terrain_obj["base_bottom_z_m"] = TERRAIN_BASE_BOTTOM_Z

    # 2. Lanxi_Water: closed thin water volume at Z=-0.6 m, buried edges under banks.
    water_xs = [-216.0 + 8.0 * k for k in range(55)]
    water_ys = [-34.0 + 2.0 * k for k in range(13)]  # [-34, -10], shorelines near -32.5 / -10.5

    def water_top(_i, _j):
        return WATER_Z

    def water_bottom(_i, _j):
        return -2.3

    water_geom = _closed_grid_solid_geometry(water_xs, water_ys, water_top, water_bottom, None, 0)
    water_obj = _mesh_object_from_geometry("Lanxi_Water", water_geom, [water_mat], coll)

    # 3. Lanxi_Bridge: solid arch body + two solid parapets, abutments buried to -3.2 m.
    body_xs = [-BRIDGE_HALF_WIDTH + 1.0 * i for i in range(13)]  # -6..6 inclusive
    bridge_ys = [-35.0 + 0.5 * j for j in range(55)]  # -35..-8 inclusive

    body_geom = _closed_grid_solid_geometry(
        body_xs,
        bridge_ys,
        lambda _i, j: bridge_deck_z(bridge_ys[j]),
        lambda _i, j: bridge_soffit_z(bridge_ys[j]),
        None,
        0,
    )
    west_parapet_geom = _closed_grid_solid_geometry(
        [-6.0, -5.5, -5.0],
        bridge_ys,
        lambda _i, j: bridge_deck_z(bridge_ys[j]) + 1.05,
        lambda _i, j: bridge_deck_z(bridge_ys[j]) - 0.25,
        None,
        1,
    )
    east_parapet_geom = _closed_grid_solid_geometry(
        [5.0, 5.5, 6.0],
        bridge_ys,
        lambda _i, j: bridge_deck_z(bridge_ys[j]) + 1.05,
        lambda _i, j: bridge_deck_z(bridge_ys[j]) - 0.25,
        None,
        1,
    )
    b_verts, b_faces, b_mats = body_geom
    w_verts, w_faces, w_mats = west_parapet_geom
    e_verts, e_faces, e_mats = east_parapet_geom
    offset_w = len(b_verts)
    offset_e = offset_w + len(w_verts)
    merged_geom = (
        list(b_verts) + list(w_verts) + list(e_verts),
        list(b_faces) + [tuple(v + offset_w for v in f) for f in w_faces] + [tuple(v + offset_e for v in f) for f in e_faces],
        list(b_mats) + list(w_mats) + list(e_mats),
    )
    bridge_mats = [terrain_mats[1], terrain_mats[0]]  # Mat_Stair_Granite body, Mat_Granite_Axis parapets
    bridge_obj = _mesh_object_from_geometry("Lanxi_Bridge", merged_geom, bridge_mats, coll)
    bridge_obj["bridge_half_width_m"] = BRIDGE_HALF_WIDTH
    bridge_obj["arch_crest_m"] = 0.65
    bridge_obj["abutment_embed_soffit_z_m"] = bridge_soffit_z(-35.0)

    return {
        "collection": coll,
        "terrain": terrain_obj,
        "water": water_obj,
        "bridge": bridge_obj,
    }


def freeze_and_verify_scene(scene) -> dict:
    from blender_pipeline.qa.render_n1_preview import render_preview

    built = scene.objects
    for required in ("Terrain_Master", "Lanxi_Water", "Lanxi_Bridge"):
        if required not in built:
            raise RuntimeError(f"Missing required object {required}")
    coll = bpy.data.collections.get(ZONE_COLLECTION_NAME)
    if coll is None or {o.name for o in coll.objects} != {"Terrain_Master", "Lanxi_Water", "Lanxi_Bridge"}:
        raise RuntimeError("z01_terrain_paving collection membership mismatch")

    # Verify every material slot on Terrain_Master is populated and non-empty.
    terrain_obj = built["Terrain_Master"]
    slot_names = [s.material.name if s.material else None for s in terrain_obj.material_slots]
    expected_slots = [s[0] for s in TERRAIN_MATERIAL_SPECS]
    if slot_names != expected_slots:
        raise RuntimeError(f"Terrain material slots mismatch: {slot_names}")

    topology = {
        name: check_mesh_topology(built[name])
        for name in ("Terrain_Master", "Lanxi_Water", "Lanxi_Bridge")
    }
    for name, rep in topology.items():
        if not rep["passed"]:
            raise RuntimeError(f"Topology check failed for {name}: {rep}")

    axis_report = validate_axis_profile()
    if not axis_report["ok"]:
        raise RuntimeError(f"Axis profile check failed: {axis_report}")

    grid_out = export_elevation_grid(GRID_PATH)
    render_preview(scene, PREVIEW_PATH, resolution=(1280, 720))

    FROZEN_DIR.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH).replace("\\", "/"), compress=True)

    sha256 = hashlib.sha256(BLEND_PATH.read_bytes()).hexdigest()
    objects_stats = {
        name: {
            "vertices": len(built[name].data.vertices),
            "faces": len(built[name].data.polygons),
            "material_slots": [s.material.name for s in built[name].material_slots if s.material],
        }
        for name in ("Terrain_Master", "Lanxi_Water", "Lanxi_Bridge")
    }
    total_vertices = sum(v["vertices"] for v in objects_stats.values())
    total_faces = sum(v["faces"] for v in objects_stats.values())
    meta = {
        "schema_version": "0.1.0",
        "node": "N1",
        "blend_file": "blender_pipeline/frozen/v0.1_terrain.blend",
        "sha256": sha256,
        "file_size_bytes": BLEND_PATH.stat().st_size,
        "vertex_count": total_vertices,
        "face_count": total_faces,
        "vertices": total_vertices,
        "faces": total_faces,
        "material_count": len(bpy.data.materials),
        "terrain_material_count": len(expected_slots),
        "materials": sorted(m.name for m in bpy.data.materials),
        "objects": objects_stats,
        "topology_check": topology,
        "axis_profile_check": axis_report,
        "elevation_grid_file": str(grid_out.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "preview_file": "blender_pipeline/renders/n1_terrain_preview.png",
    }
    with SHA_PATH.open("w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    return meta


def main() -> None:
    # Clean default startup objects (Cube/Light/Camera) without touching other zones.
    for obj in list(bpy.data.objects):
        if obj.name in ("Cube", "Camera", "Light"):
            bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    build_zone(scene)
    # Purge startup/unused materials so scene material_count reflects N1 assets.
    for mat in list(bpy.data.materials):
        if mat.users == 0:
            bpy.data.materials.remove(mat)
    meta = freeze_and_verify_scene(scene)
    print(f"[N1] BUILD_OK blend={BLEND_PATH} sha256={meta['sha256']} verts={meta['vertex_count']} faces={meta['face_count']}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
