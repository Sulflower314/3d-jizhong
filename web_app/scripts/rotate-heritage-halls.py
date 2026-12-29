"""Undo the four heritage halls' original quarter-turn in the pinned Web export."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack_from


HERITAGE = Path("zones/zone_01_heritage_core.glb")
COLLIDER = Path("colliders/campus_collider.glb")
BASELINES = {
    HERITAGE: {"7dbfa6abbe916729546685210089cee5a9d3364e08351db899292a993c546dbe"},
    COLLIDER: {
        "b8228a1480bb50548222f5c7ee7bb1944e5ab7f6903cc9c7649d8b8303945d4b",  # O12
        "0e77bd8bf5787bd4ffccf623fcf12d13a5c46d0e8b4a67cb75c2b8425dba97b4",  # O13
    },
}
# Center X/Z and the first source-object number for each hall's six lanterns.
HALLS = {
    "皓东堂": (-28, -11.2, 0),
    "寿屏堂": (28, -11.2, 18),
    "鹤龄堂": (-28, -42, 6),
    "哲生堂": (28, -42, 24),
}
# Align the +5.00 m hall brick face to the main gate piers at Blender Y -1.94 m.
GATE_HALL_FORWARD_M = 6.94
# Footprint intersections with the aligned front on the supplied campus map.
GATE_HALL_SPANS = {"皓东堂": (-42.087, -17.230), "寿屏堂": (18.091, 44.964)}
LANTERN = "檐廊 · 六棱铜吊灯"
BENCH_MOVES = {"庭园 · 休息椅.002": 0.66, "庭园 · 休息椅.007": -0.66}


def gate_hall_fit(hall):
    left, right = GATE_HALL_SPANS[hall]
    scale = (right - left) / 28.06
    return scale, (left + right) / 2 - scale * HALLS[hall][0]


def read_glb(data):
    magic, version, size, json_size, chunk = unpack_from("<4sIII4s", data)
    if (magic, version, size, chunk) != (b"glTF", 2, len(data), b"JSON"):
        raise ValueError("Invalid glTF 2.0 header")
    binary = data[20 + json_size :]
    byte_count, chunk = unpack_from("<I4s", binary)
    if chunk != b"BIN\0" or byte_count != len(binary) - 8:
        raise ValueError("Expected exactly one binary chunk")
    return json.loads(data[20 : 20 + json_size]), binary


def write_glb(scene, binary):
    document = json.dumps(scene, separators=(",", ":")).encode("ascii")
    document += b" " * (-len(document) % 4)
    return pack("<4sIII4s", b"glTF", 2, 20 + len(document) + len(binary), len(document), b"JSON") + document + binary


def undo_quarter_turn(x, z):
    # Column-major T(center) * R_y(-pi/2) * T(-center), with Y unchanged.
    return [0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0, x + z, 0, z - x, 1]


def transformed_point(matrix, point):
    return [sum(matrix[row + 4 * axis] * coord for axis, coord in enumerate((*point, 1))) for row in range(3)]


def validate_turn(matrix, center):
    basis = [matrix[index : index + 3] for index in (0, 4, 8)]
    gram = [[sum(a * b for a, b in zip(left, right)) for right in basis] for left in basis]
    a, b, c = basis
    cross = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    if gram != [[1, 0, 0], [0, 1, 0], [0, 0, 1]] or sum(x * y for x, y in zip(cross, c)) != 1:
        raise ValueError("Expected a proper rigid rotation")
    if any(abs(a - b) > 1e-9 for a, b in zip(transformed_point(matrix, center), center)):
        raise ValueError("Hall center moved")


def set_root_transform(scene, node_index, key, value):
    node = scene["nodes"][node_index]
    if node_index not in scene["scenes"][scene["scene"]]["nodes"] or node.keys() & {"matrix", "rotation", "translation", "scale"}:
        raise ValueError(f"Expected untransformed scene root {node['name']}")
    node[key] = value


def modify_scene(scene, relative_path):
    sources = {node["extras"]["source_object"]: index for index, node in enumerate(scene["nodes"])}
    if len(sources) != len(scene["nodes"]):
        raise ValueError("Expected unique source object names")

    changes = {}
    for name, (x, z, first_lantern) in HALLS.items():
        parts = [index for source, index in sources.items() if source.startswith(f"{name} · ")]
        if len(parts) != (7 if relative_path == HERITAGE else 1):
            raise ValueError(f"Unexpected part count for {name}: {len(parts)}")
        if relative_path == HERITAGE:
            for number in range(first_lantern, first_lantern + 6):
                source = f"{LANTERN}.{number:03d}" if number else LANTERN
                parts.append(sources[source])

        matrix = undo_quarter_turn(x, z)
        validate_turn(matrix, (x, 0, z))
        for index in parts:
            set_root_transform(scene, index, "matrix", matrix)
            changes[index] = "matrix"

    if relative_path == HERITAGE:
        for source, offset in BENCH_MOVES.items():
            index = sources[source]
            set_root_transform(scene, index, "translation", [offset, 0, 0])
            changes[index] = "translation"
    return changes


def add_transforms(data, relative_path):
    digest = sha256(data).hexdigest()
    if digest not in BASELINES[relative_path]:
        raise ValueError(f"Unexpected baseline for {relative_path} (SHA-256 {digest})")
    scene, binary = read_glb(data)
    changes = modify_scene(scene, relative_path)
    result = write_glb(scene, binary)
    original, original_binary = read_glb(data)
    revised, revised_binary = read_glb(result)
    for index, key in changes.items():
        revised["nodes"][index].pop(key)
    if original != revised or original_binary != revised_binary:
        raise ValueError("Unexpected changes outside the selected root transforms")
    return result, len(changes)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source-assets", type=Path, required=True, help="Original Web export's assets directory")
    parser.add_argument("--output-assets", type=Path, required=True, help="Separate assets directory to receive the two GLBs")
    args = parser.parse_args()
    if args.source_assets.resolve() == args.output_assets.resolve():
        parser.error("Choose a separate output directory")

    pending = []
    for relative_path in BASELINES:
        output = args.output_assets / relative_path
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        result, count = add_transforms((args.source_assets / relative_path).read_bytes(), relative_path)
        pending.append((output, result, count))
    for output, data, count in pending:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write(data)
        print(f"{output}: {len(data)} bytes; {count} transformed mesh nodes")


if __name__ == "__main__":
    main()
