"""Move the original Qingling Square paving to the confirmed v31 plaza site.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python relocate-qingling-square.py -- SOURCE_ASSETS OUTPUT_ASSETS SURVEY_MAP SCRIPTS
Use calibrated GLBs. Outputs only the changed GLBs and the relocated landmark JSON.
"""

from argparse import ArgumentParser
from copy import deepcopy
from importlib import import_module
import json
from math import atan2
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils import Matrix, Vector

MODERN = Path("zones/zone_02_campus_modern.glb")
TREES = Path("zones/zone_03_foliage.glb")
COLLIDER = Path("colliders/campus_collider.glb")
PLAZA_ID = 630760517
PLAZA = "庆龄广场 · 环形铺装与喷泉"
REMAINDER = "庭园 · 操场南圆形步道"
FLAGS = "庆龄广场 · 三面旗"
APPROACH = "庆龄广场 · 接湖畔校道路口"
COLLISION = "庆龄广场 · 铺装及喷泉碰撞"
WATER = "湖面 · 松石"
STONE_PAVING = "步道 · 细砂岩"
TREE_BATCH = "Foliage_榕荫_-2_0_0"
TREE_BEFORE = Vector((-210.58, 54.72))
TREE_AFTER = Vector((-201.0, 46.3))
TREE_RADIUS = 4.3
ORIGINAL_CENTER = Vector((-246.0, 6.0, 0.0))


def nodes_in_scene(document):
    def descend(index):
        yield index
        for node in document["nodes"][index].get("children", ()):
            yield from descend(node)

    active = document["scenes"][document["scene"]]["nodes"]
    return [index for root in active for index in descend(root)]


def source(document, index):
    node = document["nodes"][index]
    return node.get("extras", {}).get("source_object", node["name"])


def deactivate(document, indices):
    # Preserve original mesh and material indices and update scene-tree indices.
    kept = [index for index in range(len(document["nodes"])) if index not in indices]
    mapping = {old: new for new, old in enumerate(kept)}
    document["nodes"] = [document["nodes"][index] for index in kept]
    for node in document["nodes"]:
        if "children" in node:
            node["children"] = [mapping[i] for i in node["children"] if i in mapping]
    for scene in document["scenes"]:
        scene["nodes"] = [mapping[i] for i in scene.get("nodes", []) if i in mapping]


def isolate(document, indices):
    """Keep ancestors so Blender imports the calibrated world transforms."""
    isolated = deepcopy(document)
    active = isolated["scenes"][isolated["scene"]]
    kept = set()

    def select(index):
        node = isolated["nodes"][index]
        children = [child for child in node.get("children", []) if select(child)]
        if index in indices and node.get("children"):
            raise ValueError("Expected the selected objects to be mesh leaves")
        if index in indices or children:
            kept.add(index)
            return True
        return False

    for index in active["nodes"]:
        select(index)
    deactivate(isolated, set(range(len(isolated["nodes"]))) - kept)
    return isolated


def project_plaza(map_file, metadata):
    map_rows = json.loads(map_file.read_text(encoding="utf-8-sig"))
    ring, = [rows for osm_id, kind, rows in map_rows if osm_id == PLAZA_ID and kind == "PLAZA"]
    if not (len(ring) == 5 and ring[0] == ring[-1]):
        raise ValueError("Expected the v31 Qingling Square rectangle")
    project = import_module("export-v50-academies").survey_transform()
    scale = metadata["horizontal_scale"]
    projected = [scale * (project @ Vector((east, north, 0))).to_2d() for east, north in ring[:-1]]
    center = sum(projected, Vector((0, 0))) / len(projected)
    # Leave room for the surveyed lake-side route along the square's north edge.
    motif_center = Vector((center.x, center.y - 0.85, -0.08))
    width = 36
    angle = atan2(*(projected[1] - projected[0]).yx)
    footprint_scale = width / (49 * scale)
    transform = (Matrix.Translation(motif_center) @ Matrix.Rotation(angle, 4, "Z")
                 @ Matrix.Diagonal((footprint_scale, footprint_scale, 1, 1))
                 @ Matrix.Translation(-scale * ORIGINAL_CENTER))
    return projected, center, motif_center, transform


def embedded_meshes(helpers, document, binary, wanted, path):
    bpy.context.window.scene = bpy.data.scenes.new(path.stem)
    path.write_bytes(helpers.write_glb(isolate(document, wanted), binary))
    material_names = {material["name"] for material in document.get("materials", [])}
    for material in bpy.data.materials:
        if material.name in material_names:
            material.name = f"Previous {material.name}"
    bpy.ops.import_scene.gltf(filepath=str(path))
    bpy.context.view_layer.update()
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if len(meshes) != len(wanted):
        raise ValueError("Unexpected mesh count in isolated import")
    for obj in meshes:
        world = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = Matrix.Identity(4)
        obj.data.transform(world)
    for obj in tuple(bpy.context.scene.objects):
        if obj.type != "MESH":
            bpy.data.objects.remove(obj, do_unlink=True)
    return bpy.context.scene, meshes


def new_object(scene, name, mesh):
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj["source_object"] = name
    obj["source_collection"] = "12  湖畔 · 教学区与场馆"
    obj["layout_source"] = "第31版确认图 32号庆龄广场"
    return obj


def remove_verts(mesh, select):
    work = bmesh.new()
    try:
        work.from_mesh(mesh)
        deleted = [vertex for vertex in work.verts if select(vertex.co)]
        bmesh.ops.delete(work, geom=deleted, context="VERTS")
        work.to_mesh(mesh)
        mesh.update()
    finally:
        work.free()


def selected_motif(point):
    # The batch also contains two separate legacy park ellipses. This box sits
    # entirely in the gaps between components and touches no retained triangle.
    return -302 < point.x < -230 and -20 < point.y < 30


def separate_motif(source_mesh):
    moved = source_mesh.copy()
    original_count = len(source_mesh.polygons)
    for face in source_mesh.polygons:
        membership = [selected_motif(source_mesh.vertices[i].co) for i in face.vertices]
        if any(membership) and not all(membership):
            raise ValueError("The motif separation boundary crosses a polygon")
    remove_verts(moved, lambda vertex: not selected_motif(vertex))
    remove_verts(source_mesh, selected_motif)
    if not (len(moved.polygons) and len(moved.polygons) + len(source_mesh.polygons) == original_count):
        raise ValueError("The original garden geometry was not cleanly split")
    print("PLAZA_SPLIT", original_count, "moved", len(moved.polygons), "retained", len(source_mesh.polygons))
    return moved


def existing_palette(scene, names, extra=()):
    # The graft helper resolves materials by name and preserves the original
    # GLB definitions. Stand-ins prevent exporting duplicate image textures.
    used = {material for obj in scene.objects if obj.type == "MESH" for material in obj.data.materials}
    original = {material: material.name for material in used}
    if set(original.values()) - names:
        raise ValueError("The imported material names do not match the source GLB")
    for material in used:
        material.name = f"Imported {material.name}"
    palette = {name: bpy.data.materials.new(name) for name in set(original.values()).union(extra)}
    for obj in scene.objects:
        for index, material in enumerate(obj.data.materials):
            obj.data.materials[index] = palette[original[material]]
    return palette


def ramp_geometry(center):
    """Connect the old sandstone pattern's north cross arm to the existing road."""
    # The surveyed east-west road occupies about y=77.4 to y=82 at x=-216.
    x = center.x - 0.1
    return [(x - 1.08, center.y + 11.7, 0.25),
            (x + 1.08, center.y + 11.7, 0.25),
            (x + 1.6, 78.0, -0.021),
            (x - 1.6, 78.0, -0.021)]


def build_ramp(scene, geometry, material=None):
    mesh = bpy.data.meshes.new(APPROACH)
    mesh.from_pydata(geometry, [], [(0, 1, 2, 3)])
    mesh.update()
    if material is not None:
        mesh.materials.append(material)
    new_object(scene, APPROACH, mesh)


def export_scene(scene, dest, physical=False):
    bpy.context.window.scene = scene
    bpy.ops.export_scene.gltf(filepath=str(dest), export_format="GLB", use_active_scene=True,
                              export_extras=True, export_materials="NONE" if physical else "EXPORT",
                              export_animations=False, export_cameras=False, export_lights=False,
                              export_draco_mesh_compression_enable=True,
                              export_draco_position_quantization=16)
    return dest.read_bytes()


def visual_plaza(src, helpers, graft, center, transform, temp):
    document, binary = helpers.read_glb(src.read_bytes())
    pattern, = [i for i in nodes_in_scene(document) if source(document, i) == "庆龄广场及庭园"]
    flags, = [i for i in nodes_in_scene(document) if source(document, i) == "广场 · 旗杆"]
    scene, geometry = embedded_meshes(helpers, document, binary, {pattern, flags}, temp / "motif-in.glb")
    other, = [obj for obj in geometry if obj.get("source_object") == "庆龄广场及庭园"]
    flags_object, = [obj for obj in geometry if obj.get("source_object") == "广场 · 旗杆"]
    pattern_mesh = separate_motif(other.data)
    other.name = other["source_object"] = REMAINDER
    flags_object.name = flags_object["source_object"] = FLAGS
    flags_object.data.transform(transform)
    pattern_mesh.transform(transform)
    new_object(scene, PLAZA, pattern_mesh)
    physical_mesh = pattern_mesh.copy()

    # The fountain water is decorative, while the stone surround has collision.
    water_slots = {i for i, material in enumerate(physical_mesh.materials) if material.name == WATER}
    physical = bmesh.new()
    try:
        physical.from_mesh(physical_mesh)
        bmesh.ops.delete(physical,
                        geom=[f for f in physical.faces if f.material_index in water_slots],
                        context="FACES_ONLY")
        physical.to_mesh(physical_mesh)
    finally:
        physical.free()
    physical_mesh.materials.clear()

    palette = existing_palette(scene, {material["name"] for material in document["materials"]}, [STONE_PAVING])
    build_ramp(scene, ramp_geometry(center), palette[STONE_PAVING])
    supplement = export_scene(scene, temp / "motif-out.glb")
    deactivate(document, {pattern, flags})
    return graft(helpers, helpers.write_glb(document, binary), supplement), physical_mesh


def physical_plaza(src, helpers, graft, center, pattern_mesh, temp):
    scene = bpy.data.scenes.new("Qingling Square collision")
    new_object(scene, COLLISION, pattern_mesh)
    build_ramp(scene, ramp_geometry(center))
    addon = export_scene(scene, temp / "collision-out.glb", physical=True)
    return graft(helpers, src.read_bytes(), addon)


def move_tree(src, helpers, graft, temp):
    document, binary = helpers.read_glb(src.read_bytes())
    batch, = [i for i in nodes_in_scene(document) if source(document, i) == TREE_BATCH]
    scene, (obj,) = embedded_meshes(helpers, document, binary, {batch}, temp / "tree-in.glb")
    mesh = obj.data
    moved = {v.index for v in mesh.vertices if (v.co.to_2d() - TREE_BEFORE).length < TREE_RADIUS}
    membership = [sum(i in moved for i in face.vertices) for face in mesh.polygons]
    moved_faces = sum(count == len(face.vertices) for count, face in zip(membership, mesh.polygons))
    if moved_faces != 154 or any(0 < count < len(f.vertices) for count, f in zip(membership, mesh.polygons)):
        raise ValueError(f"Tree isolation changed: {moved_faces} faces")
    delta = (TREE_AFTER - TREE_BEFORE).to_3d()
    for index in moved:
        mesh.vertices[index].co += delta
    mesh.update()
    existing_palette(scene, {material["name"] for material in document["materials"]})
    supplement = export_scene(scene, temp / "tree-out.glb")
    deactivate(document, {batch})
    print("PLAZA_TREE", tuple(TREE_BEFORE), "->", tuple(TREE_AFTER), "faces", moved_faces)
    return graft(helpers, helpers.write_glb(document, binary), supplement)


def update_landmark(metadata, map_center, motif_center, projected):
    point, = [item for item in metadata["landmarks"] if item["id"] == "qingling_square"]
    x, y, _ = motif_center
    poses = {
        "position": (x, 0.249, -y),
        "walk_pos": (x, 0.249, -(y + 10.4)),
        "camera_target": (x, 0.85, -y),
        "camera_pos": (x + 19.0, 26.0, -(y - 16.0)),
    }
    for key, (x, height, z) in poses.items():
        point[key] = [round(value, 4) for value in (x, height, z)]
        point["blender_" + key] = [round(value, 4) for value in (x, -z, height)]
    point.pop("verification", None)
    point["survey"] = {"id": 32, "match": "第31版确认图 · 庆龄广场", "map_version": 31,
                       "projected_xy": [round(value, 4) for value in map_center],
                       "offset_m": round((motif_center.to_2d() - map_center).length, 3),
                       "footprints": [PLAZA_ID]}
    point["description"] = "知难堂前的庆龄广场。原有环形铺装、十字图案、喷泉与旗杆集中在庆龄堂、逸仙湖与旧科学馆之间，北侧步道连接湖畔校道。"
    metadata["local_revision"]["qingling_square"] = {
        "footprint_v31": [tuple(round(value, 4) for value in corner) for corner in projected],
        "motif_center_blender": [round(value, 4) for value in motif_center.to_2d()],
        "motif_width_m": 36,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("source", "destination", "survey", "scripts"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    sys.path.insert(0, str(args.scripts.resolve()))
    helpers = import_module("rotate-heritage-halls")
    graft = import_module("connect-heritage-gate").graft
    landmarks = json.loads((args.source / "landmarks.json").read_text(encoding="utf-8"))
    if "horizontal_scale" not in landmarks:
        raise ValueError("Calibrate the campus before relocating Qingling Square")
    footprint, survey_center, center, transform = project_plaza(args.survey, landmarks)
    with TemporaryDirectory(dir=args.destination.parent) as work:
        temp = Path(work)
        render, physical = visual_plaza(args.source / MODERN, helpers, graft, center, transform, temp)
        assets = {
            MODERN: render,
            COLLIDER: physical_plaza(args.source / COLLIDER, helpers, graft, center, physical, temp),
            TREES: move_tree(args.source / TREES, helpers, graft, temp),
        }
        for key, blob in assets.items():
            out = args.destination / key
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as stream:
                stream.write(blob)
            stats = landmarks["export_stats"].get(key.name)
            if stats is not None:
                from hashlib import sha256
                stats.update(bytes=len(blob), size_mb=round(len(blob) / 1048576, 3),
                             size_mb_decimal=round(len(blob) / 1000000, 3), sha256=sha256(blob).hexdigest())
        update_landmark(landmarks, survey_center, center, footprint)
        with (args.destination / "landmarks.json").open("x", encoding="utf-8") as stream:
            json.dump(landmarks, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    print("PLAZA_DESTINATION", tuple(center), "SURVEY_CENTER", tuple(survey_center), flush=True)


if __name__ == "__main__":
    main()
