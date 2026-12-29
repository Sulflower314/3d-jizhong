"""Clip the calibrated terrain and paths to the confirmed campus outline."""

from argparse import ArgumentParser
from collections import defaultdict
from importlib import import_module
import json
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils import Vector
from shapely import LineString, MultiPoint, Point, Polygon, constrained_delaunay_triangles, get_parts, prepare


SURFACES = (
    "校园轮廓 · 近似边界",
    "校舍基面与广场",
    "校道 · 园路衔接",
    "O6 · 南门校道",
    "O6 · 学堂南园步道",
    "O6 · 两馆林荫步道",
    "14–61 第三饭堂及男生三区 · 山坡",
)
LEGACY = (
    "O6 · 初中学堂", "O6 · 高二学堂（新综合楼）", "O6 · 新综合楼 · 西翼",
    "西园 · 湖亭",
)
EDGE_SURFACES = (
    "66 新综合教学楼 · 五层示意 · 场坪",
    "校内道路 · 第31版及高德核对",
    "林荫车位 · 透水铺地与限位挡",
)
PARKED_CARS = ("林荫车位 · 轿车", "林荫车位 · 旅行车")
TREE_BATCH = re.compile(r"^Foliage_")


def mesh_name(obj):
    return obj.get("source_object", obj.name)


def polygon_parts(geometry, kind):
    if geometry.geom_type == kind:
        if not geometry.is_empty:
            yield geometry
    elif geometry.geom_type in ("Multi" + kind, "GeometryCollection"):
        for part in get_parts(geometry):
            yield from polygon_parts(part, kind)


def cut_plane(points, direction, threshold, sign):
    result = []
    if not points:
        return result
    for a, b in zip(points, points[1:] + points[:1]):
        da, db = (a.dot(direction) - threshold) * sign, (b.dot(direction) - threshold) * sign
        if da >= 0:
            result.append(a)
        if (da < 0) != (db < 0):
            result.append(a.lerp(b, da / (da - db)))
    return result


def clip_vertical(points, region):
    a, b = max(((a, b) for a in points for b in points),
               key=lambda pair: (pair[0].xy - pair[1].xy).length_squared)
    if (a.xy - b.xy).length_squared < 1e-10:
        return [points] if region.covers(Point(a.xy)) else []
    direction = (b - a).xy.normalized().to_3d()
    segments = region.intersection(LineString([a.xy, b.xy]))
    result = []
    for segment in polygon_parts(segments, "LineString"):
        values = [Vector((*point, 0)).dot(direction) for point in segment.coords]
        slab = cut_plane(points, direction, min(values), 1)
        clipped = cut_plane(slab, direction, max(values), -1)
        result.extend([clipped[0], first, second]
                      for first, second in zip(clipped[1:], clipped[2:]))
    return result


def clip_triangle(points, region):
    a, b, c = points
    edge1, edge2 = b - a, c - a
    determinant = edge1.x * edge2.y - edge1.y * edge2.x
    if abs(determinant) < 1e-7:
        return clip_vertical(points, region)

    projected = Polygon([item.xy for item in points])
    if region.covers(projected):
        return [points]
    if not region.intersects(projected):
        return []

    def height(x, y):
        dx, dy = x - a.x, y - a.y
        u = (dx * edge2.y - dy * edge2.x) / determinant
        v = (edge1.x * dy - edge1.y * dx) / determinant
        return Vector((x, y, a.z + u * edge1.z + v * edge2.z))

    faces = []
    for part in polygon_parts(region.intersection(projected), "Polygon"):
        polygons = [part] if not part.interiors and len(part.exterior.coords) == 4 else list(
            get_parts(constrained_delaunay_triangles(part))
        )
        for fragment in polygons:
            face = [height(x, y) for x, y in list(fragment.exterior.coords)[:-1]]
            orientation = (face[1] - face[0]).cross(face[2] - face[0]).z
            faces.append(face if orientation * determinant >= 0 else face[::-1])
    return faces


def trim_surface(obj, region):
    source = obj.data
    source.calc_loop_triangles()
    world = [obj.matrix_world @ vertex.co for vertex in source.vertices]
    if source.uv_layers or source.color_attributes:
        raise ValueError(f"Unexpected mapped terrain material on {mesh_name(obj)}")

    # Use the same cut in the render and collider layers, interpolating only the
    # elevation at newly created vertices on the survey boundary.
    vertices, faces, styles = [], [], []
    lookup = {}
    for triangle in source.loop_triangles:
        points = [world[index] for index in triangle.vertices]
        for part in clip_triangle(points, region):
            face = []
            for point in part:
                key = tuple(round(value, 6) for value in point)
                if key not in lookup:
                    lookup[key] = len(vertices)
                    vertices.append(point)
                face.append(lookup[key])
            if len(set(face)) == 3:
                faces.append(face)
                styles.append((triangle.material_index, source.polygons[triangle.polygon_index].use_smooth))
    mesh = bpy.data.meshes.new(f"Trimmed {obj.name}")
    mesh.from_pydata(vertices, [], faces)
    for material in source.materials:
        mesh.materials.append(material)
    for polygon, (style, smooth) in zip(mesh.polygons, styles):
        polygon.material_index = style
        polygon.use_smooth = smooth
    mesh.update()
    return mesh


def trim_tree_batch(obj, region):
    mesh = bmesh.new()
    try:
        mesh.from_mesh(obj.data)
        mesh.transform(obj.matrix_world)
        bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=.004)
        remaining = set(mesh.verts)
        parts, stems = [], []
        bark = {i for i, material in enumerate(obj.data.materials) if "树皮" in material.name}
        while remaining:
            seed = remaining.pop()
            component, stack = [seed], [seed]
            while stack:
                vertex = stack.pop()
                for edge in vertex.link_edges:
                    adjacent = edge.other_vert(vertex)
                    if adjacent in remaining:
                        remaining.remove(adjacent)
                        stack.append(adjacent)
                        component.append(adjacent)
            center = sum((vertex.co for vertex in component), Vector()) / len(component)
            parts.append((component, center))
            trunk = [v.co for v in component if any(face.material_index in bark for face in v.link_faces)]
            if len(trunk) < 3:
                continue
            low_x, low_y, low_z = (min(v[i] for v in trunk) for i in range(3))
            width = max(max(v.x for v in trunk) - low_x, max(v.y for v in trunk) - low_y)
            height = max(v.z for v in trunk) - low_z
            if width < 1.6 and (low_z < .35 or height > 4):
                bottom = [v for v in trunk if v.z < low_z + .28]
                candidate = sum(bottom, Vector()) / len(bottom)
                stems.append(candidate)

        # Export batches contain disconnected branch pieces. Group nearby bark
        # fragments first so a crown follows its stem across the boundary.
        roots = []
        for stem in sorted(stems, key=lambda stem: stem.z):
            if all((stem.xy - root.xy).length > 1.4 for root in roots):
                roots.append(stem)
        outside = sum(not region.covers(Point(stem.xy)) for stem in roots)
        discarded, fragments = [], 0
        for component, center in parts:
            nearby = min(roots, key=lambda root: (center.xy - root.xy).length_squared, default=None)
            if nearby is not None and (center.xy - nearby.xy).length_squared < 52:
                if not region.covers(Point(nearby.xy)):
                    discarded.extend(component)
            elif all(not region.covers(Point(v.co.xy)) for v in component):
                discarded.extend(component)
                fragments += 1
        if not discarded:
            return None, outside, fragments
        bmesh.ops.delete(mesh, geom=discarded, context="VERTS")
        result = bpy.data.meshes.new(f"Trimmed {obj.name}")
        for material in obj.data.materials:
            result.materials.append(material)
        mesh.to_mesh(result)
        return result, outside, fragments
    finally:
        mesh.free()


def in_bounds(obj, region):
    corners = [(obj.matrix_world @ Vector(point)).xy for point in obj.bound_box]
    return region.covers(MultiPoint(corners).convex_hull)


def scene_nodes(document):
    nodes = document["nodes"]
    parents = {}

    def attach(index, parent):
        parents[nodes[index]["name"]] = (index, parent)
        for child in nodes[index].get("children", ()):
            attach(child, index)

    for index in document["scenes"][document["scene"]]["nodes"]:
        attach(index, None)
    return parents


def drop_node(document, entry):
    index, parent = entry
    parent_list = (document["scenes"][document["scene"]]["nodes"] if parent is None
                   else document["nodes"][parent]["children"])
    parent_list.remove(index)


def prune_inactive_nodes(document):
    nodes = document["nodes"]
    active = set()
    pending = [index for scene in document["scenes"] for index in scene.get("nodes", ())]
    while pending:
        index = pending.pop()
        if index not in active:
            active.add(index)
            pending.extend(nodes[index].get("children", ()))
    if len(active) == len(nodes):
        return False
    kept = sorted(active)
    remap = {old: new for new, old in enumerate(kept)}
    document["nodes"] = [nodes[old] for old in kept]
    for node in document["nodes"]:
        if "children" in node:
            node["children"] = [remap[index] for index in node["children"]]
    for scene in document["scenes"]:
        scene["nodes"] = [remap[index] for index in scene.get("nodes", ())]
    return True


def modify_glb(path, region, helpers, graft, temporary, *, collision, finish=False):
    raw = path.read_bytes()
    document, binary = helpers.read_glb(raw)
    pruned = prune_inactive_nodes(document)
    if pruned:
        raw = helpers.write_glb(document, binary)
        active_input = temporary / path.name
        active_input.write_bytes(raw)
    else:
        active_input = path
    accessible = scene_nodes(document)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(active_input))
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    supplement = bpy.data.collections.new("Campus survey boundary")
    scene.collection.children.link(supplement)
    palette = {}
    changes = defaultdict(int)
    for obj in tuple(scene.objects):
        if obj.type != "MESH":
            continue
        name = mesh_name(obj)
        if not finish and name.startswith(LEGACY):
            drop_node(document, accessible[obj.name])
            changes["legacy_objects"] += 1
            continue
        surface = name.startswith(EDGE_SURFACES if finish else SURFACES)
        tree = not finish and TREE_BATCH.match(name)
        if finish and name.startswith(PARKED_CARS) and not in_bounds(obj, region):
            drop_node(document, accessible[obj.name])
            changes["outside_parked_cars"] += 1
            continue
        if (not surface and not tree) or in_bounds(obj, region):
            continue
        if tree:
            mesh, removed, fragments = trim_tree_batch(obj, region)
            if mesh is None:
                continue
            changes["outside_tree_roots"] += removed
            changes["detached_outside_foliage"] += fragments
        else:
            mesh = trim_surface(obj, region)
            changes["surfaces"] += 1
        drop_node(document, accessible[obj.name])
        if not mesh.polygons:
            continue
        for slot, material in enumerate(mesh.materials):
            if material not in palette:
                original = material.name
                material.name = f"Imported {original}"
                palette[material] = bpy.data.materials.new(original)
            mesh.materials[slot] = palette[material]
        replacement = bpy.data.objects.new(f"Campus trim {obj.name}", mesh)
        replacement["source_object"] = name
        if "source_collection" in obj:
            replacement["source_collection"] = obj["source_collection"]
        supplement.objects.link(replacement)
        print("CLIPPED", path.name, name, len(obj.data.polygons), len(mesh.polygons), flush=True)

    if not changes:
        return raw, changes, document
    prune_inactive_nodes(document)
    result = helpers.write_glb(document, binary)
    if supplement.objects:
        for obj in scene.objects:
            obj.select_set(supplement.objects.get(obj.name) is not None)
        addon = temporary / "clipped.glb"
        bpy.ops.export_scene.gltf(
            filepath=str(addon), use_selection=True, use_active_scene=True, export_extras=True,
            export_animations=False, export_materials="NONE" if collision else "EXPORT",
            export_draco_mesh_compression_enable=True, export_draco_position_quantization=18,
        )
        result = graft(helpers, result, addon.read_bytes())
    return result, changes, helpers.read_glb(result)[0]


def active_meshes(document):
    nodes = document["nodes"]
    queue = list(document["scenes"][document["scene"]]["nodes"])
    meshes = []
    while queue:
        node = nodes[queue.pop()]
        queue.extend(node.get("children", ()))
        if "mesh" in node:
            meshes.append(node["mesh"])
    return meshes


def update_stats(stats, name, data, document):
    if name not in stats:
        return
    from hashlib import sha256

    meshes = active_meshes(document)
    faces = sum(document["accessors"][p["indices"]]["count"] // 3
                for index in meshes for p in document["meshes"][index]["primitives"]
                if p.get("mode", 4) == 4)
    stats[name].update(objects=len(meshes), faces=faces, bytes=len(data),
                       size_mb=round(len(data) / 1048576, 3),
                       size_mb_decimal=round(len(data) / 1000000, 3), sha256=sha256(data).hexdigest())


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def clip_contours(source, output, region):
    contours = json.loads(source.read_text(encoding="utf-8"))
    pieces = []
    for contour in contours["contours"]:
        line = LineString([(x, -z) for x, z in contour["points"]])
        for piece in polygon_parts(region.intersection(line), "LineString"):
            points = [[round(x, 4), round(-y, 4)] for x, y in piece.coords]
            pieces.append({**contour, "points": points})
    contours["contours"] = pieces
    write_json(output, contours)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--outline", type=Path, help="A confirmed replacement outline in world X/Z metres")
    parser.add_argument("--finish-edge", action="store_true", help="Clip plazas and roads near the revised boundary")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    helpers = import_module("rotate-heritage-halls")
    graft = import_module("connect-heritage-gate").graft
    args.output.mkdir(parents=True, exist_ok=False)
    meta = json.loads((args.source / "landmarks.json").read_text(encoding="utf-8"))
    bounds = meta["world_bounds"]
    if args.outline:
        bounds["campus_outline"] = json.loads(args.outline.read_text(encoding="utf-8"))
    outline = bounds["campus_outline"]
    region = Polygon([(x, -z) for x, z in outline])
    if not region.is_valid:
        raise ValueError("The confirmed survey outline must be a valid polygon")
    prepare(region)
    report = {}
    for group in ("zones", "colliders"):
        destination = args.output / group
        destination.mkdir()
        for path in sorted((args.source / group).glob("*.glb")):
            with TemporaryDirectory(dir=args.output) as directory:
                raw, changes, document = modify_glb(
                    path, region, helpers, graft, Path(directory), collision=group == "colliders",
                    finish=args.finish_edge,
                )
            (destination / path.name).write_bytes(raw)
            report[path.name] = changes
            update_stats(meta["export_stats"], path.name, raw, document)
    meta["world_bounds"]["note"] = "场地地形和校道裁至第31版确认边界，保留远景背景。"
    if args.finish_edge:
        meta["local_revision"]["confirmed_boundary"]["edge_details"] = report
    else:
        meta["local_revision"]["confirmed_boundary"] = {
            "reference": ("第31版定位底图及用户手绘西南边界" if args.outline
                          else "第31版定位底图校界 628857219"),
            "area_m2": round(region.area),
            "updates": report,
        }
    write_json(args.output / "landmarks.json", meta)
    contours = args.source / "terrain_contours.json"
    if args.finish_edge:
        shutil.copy2(contours, args.output / contours.name)
    else:
        clip_contours(contours, args.output / contours.name, region)
    for path in args.source.glob("*.json"):
        if path.name not in {"landmarks.json", "terrain_contours.json"}:
            shutil.copy2(path, args.output / path.name)
    print("BOUNDARY_REPORT", json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
