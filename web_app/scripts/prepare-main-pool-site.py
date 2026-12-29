"""Prepare a surveyed main-pool surround, south ramp and selectively cleared foliage.

Run against the flat campus assets before the final planar survey transform.
"""

from argparse import ArgumentParser
import importlib.util
import json
from math import cos, radians, sin
from pathlib import Path
from struct import pack
import sys
from tempfile import TemporaryDirectory

from mathutils import Vector


TREES = {
    "Foliage_凤凰木_-2_1_0": (152, ((-274.196, 141.005, 4.0),)),
    "Foliage_榕荫_-2_1_0": (154, ((-263.208, 141.928, 3.5),)),
    "Foliage_木麻黄_-2_0_0": (154, ((-277.846, 135.503, 4.0),)),
    "Foliage_榕荫_-3_0_0": (154, ((-285.159, 140.077, 3.25),)),
}
POOL_GROUP = "游泳池 · 池岸碰撞"
APPROACH = "57 主泳池 · 南侧接路缓坡"
CALIBRATION = Path(__file__).with_name("data") / "campus-survey-calibration.json"
POOL_CORRECTION = next(
    entry for entry in json.loads(CALIBRATION.read_text(encoding="utf-8"))["corrections"]
    if entry.get("landmark") == "main_swimming_pool"
)


def load_script(folder, name):
    spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def facing_up(left, north, right, south):
    points = [left, north, right, south]
    normal = (Vector(north) - Vector(left)).cross(Vector(right) - Vector(left))
    return points if normal.y > 0 else points[::-1]


def ground_quad(x0, x1, z0, z1, y):
    return facing_up((x0, y, z0), (x0, y, z1), (x1, y, z1), (x1, y, z0))


def pool_surround():
    # Use the limits of the original 0.36 m stone deck. The central pool opening
    # remains passable down to the existing ground and does not acquire a water collider.
    x0, x1, z0, z1 = -366.5, -329.5, -93.5, -34.5
    water_x0, water_x1, water_z0, water_z1 = -360.58, -335.42, -89.0, -39.0
    y = 0.361
    return [
        ground_quad(x0, water_x0, z0, z1, y),
        ground_quad(water_x1, x1, z0, z1, y),
        ground_quad(water_x0, water_x1, z0, water_z0, y),
        ground_quad(water_x0, water_x1, water_z1, z1, y),
    ]


def projected(x, z):
    sx, sz = POOL_CORRECTION["scale_xz"]
    source_x, source_z = POOL_CORRECTION["before_xz"]
    center_x, center_z = POOL_CORRECTION["after_xz"]
    theta = radians(POOL_CORRECTION["yaw_deg"])
    dx, dz = (x - source_x) * sx, (z - source_z) * sz
    return center_x + dx * cos(theta) + dz * sin(theta), center_z - dx * sin(theta) + dz * cos(theta)


def pool_approach():
    # The original east side of the deck has a break beyond the final railing
    # opening. Land directly on that strip and overlap the survey road at the toe.
    z_on_deck = -34.69
    deck_ends = [projected(x, z_on_deck) for x in (-334.43, -331.53)]
    road_z = -89.05
    bottom = -0.027
    top = 0.364
    a = (deck_ends[0][0], bottom, road_z)
    b = (deck_ends[0][0], top, deck_ends[0][1])
    c = (deck_ends[1][0], top, deck_ends[1][1])
    d = (deck_ends[1][0], bottom, road_z)
    return [facing_up(a, b, c, d)]


def add_view(document, payload, value, usage):
    payload.extend(b"\0" * (-len(payload) % 4))
    index = len(document["bufferViews"])
    document["bufferViews"].append({
        "buffer": 0, "byteOffset": len(payload), "byteLength": len(value), "target": usage,
    })
    payload.extend(value)
    return index


def add_accessor(document, payload, value, usage, descriptor):
    index = len(document["accessors"])
    view = add_view(document, payload, value, usage)
    document["accessors"].append({"bufferView": view, **descriptor})
    return index


def vector_buffer(vectors):
    return b"".join(pack("<fff", *point) for point in vectors)


def add_mesh(document, payload, name, quads, material=None):
    positions, normals, indices = [], [], []
    for quad in quads:
        start = len(positions)
        positions.extend(quad)
        a, b, c, _ = map(Vector, quad)
        normal = (b - a).cross(c - a).normalized()
        normals.extend([normal] * 4)
        indices.extend(start + i for i in (0, 1, 2, 0, 2, 3))

    vertices = len(positions)
    attributes = {"POSITION": add_accessor(document, payload, vector_buffer(positions), 34962, {
        "componentType": 5126, "count": vertices, "type": "VEC3",
        "min": [min(v[i] for v in positions) for i in range(3)],
        "max": [max(v[i] for v in positions) for i in range(3)],
    })}
    if material is not None:
        attributes["NORMAL"] = add_accessor(document, payload, vector_buffer(normals), 34962, {
            "componentType": 5126, "count": vertices, "type": "VEC3",
        })
    index_accessor = add_accessor(document, payload, pack(f"<{len(indices)}H", *indices), 34963, {
        "componentType": 5123, "count": len(indices), "type": "SCALAR",
    })
    primitive = {"attributes": attributes, "indices": index_accessor, "mode": 4}
    if material is not None:
        primitive["material"] = material

    node_index = len(document["nodes"])
    mesh_index = len(document["meshes"])
    extras = {"source_object": name, "source_collection": "14  体育区 · 运动场与天象馆"}
    if material is None:
        extras["collider_kind"] = "real_structure"
    document["meshes"].append({"name": name, "primitives": [primitive]})
    document["nodes"].append({"name": name, "mesh": mesh_index, "extras": extras})
    document["scenes"][document["scene"]]["nodes"].append(node_index)


def with_pool_geometry(helpers, source, output, *, physical):
    document, binary = helpers.read_glb(source.read_bytes())
    buffer, = document["buffers"]
    if "uri" in buffer:
        raise ValueError("Expected a local embedded GLB buffer")
    payload = bytearray(binary[8:8 + buffer["byteLength"]])
    approach = pool_approach()
    if physical:
        add_mesh(document, payload, POOL_GROUP, pool_surround())
        add_mesh(document, payload, APPROACH, approach)
    else:
        material, = [i for i, entry in enumerate(document["materials"]) if entry["name"] == "花岗岩 · 踏步"]
        add_mesh(document, payload, APPROACH, approach, material)
    buffer["byteLength"] = len(payload)
    payload.extend(b"\0" * (-len(payload) % 4))
    with output.open("xb") as file:
        file.write(helpers.write_glb(document, pack("<I4s", len(payload), b"BIN\0") + payload))


def clear_pool_trees(helpers, clear, source, output):
    document, binary = helpers.read_glb(source.read_bytes())
    indices = {
        document["nodes"][index]["name"]: index
        for index in document["scenes"][document["scene"]]["nodes"]
        if document["nodes"][index].get("name") in TREES
    }
    if indices.keys() != TREES.keys():
        raise ValueError("Expected the identified tree batches in the input")
    clear.TREES = TREES
    with TemporaryDirectory(dir=output.parent) as scratch:
        rebuilt, payload = clear.rebuild_batches(helpers, document, binary, indices, Path(scratch))
    result = clear.replace_batches(document, binary, indices, rebuilt, payload)
    with output.open("xb") as file:
        file.write(helpers.write_glb(document, result))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source_assets", type=Path)
    parser.add_argument("output_assets", type=Path)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).parent)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    helpers = load_script(args.scripts, "rotate-heritage-halls")
    clear = load_script(args.scripts, "clear-replaced-foliage")
    out = args.output_assets
    (out / "zones").mkdir(parents=True, exist_ok=False)
    (out / "colliders").mkdir()
    source = args.source_assets
    foliage = Path("zones/zone_03_foliage.glb")
    clear_pool_trees(helpers, clear, source / foliage, out / foliage)
    zone = Path("zones/zone_02_campus_modern.glb")
    collision = Path("colliders/campus_collider.glb")
    with_pool_geometry(helpers, source / zone, out / zone, physical=False)
    with_pool_geometry(helpers, source / collision, out / collision, physical=True)
    print(f"Prepared visual, collision and foliage candidates in {out}", flush=True)


if __name__ == "__main__":
    main()
