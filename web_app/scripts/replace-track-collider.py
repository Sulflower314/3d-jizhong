"""Replace a legacy running-track collider with matching visual mesh primitives."""

from copy import deepcopy
from struct import pack, unpack_from


TRACK = "田径场 · 塑胶场地与径赛八道"
DRACO = "KHR_draco_mesh_compression"
TRANSFORMS = ("matrix", "translation", "rotation", "scale")


def track_node(document):
    nodes = document["nodes"]
    matches = [
        index for index, node in enumerate(nodes)
        if node.get("extras", {}).get("source_object") == TRACK
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one track mesh, found {len(matches)}")
    index = matches[0]
    if "mesh" not in nodes[index]:
        raise ValueError("Track node has no mesh")
    transforms = []
    while True:
        node = nodes[index]
        transforms.append({key: node[key] for key in TRANSFORMS if key in node})
        parents = [i for i, candidate in enumerate(nodes) if index in candidate.get("children", ())]
        if not parents:
            if index not in document["scenes"][document["scene"]]["nodes"]:
                raise ValueError("Track mesh is outside the active scene")
            break
        if len(parents) != 1:
            raise ValueError("Track mesh has more than one parent")
        index = parents[0]
    return nodes[matches[0]], transforms


def binary_payload(document, chunk):
    if len(document["buffers"]) != 1 or "uri" in document["buffers"][0]:
        raise ValueError("Track export must have a single embedded GLB buffer")
    length, chunk_type = unpack_from("<I4s", chunk)
    logical_length = document["buffers"][0]["byteLength"]
    if chunk_type != b"BIN\0" or length != len(chunk) - 8 or not 0 <= length - logical_length < 4:
        raise ValueError("Unexpected GLB binary layout")
    return chunk[8:8 + logical_length]


def add_track_data(source, target, source_binary, target_binary, primitives):
    copied = []
    for primitive in primitives:
        if primitive.get("mode", 4) != 4 or "indices" not in primitive:
            raise ValueError("Expected indexed triangles for the running track")
        draco = primitive["extensions"][DRACO]
        view = deepcopy(source["bufferViews"][draco["bufferView"]])
        if view.get("buffer", 0) != 0:
            raise ValueError("Draco stream refers to an unexpected buffer")
        offset = view.get("byteOffset", 0)
        end = offset + view["byteLength"]
        if not 0 <= offset < end <= len(source_binary):
            raise ValueError("Draco stream exceeds the input buffer")
        target_binary.extend(b"\0" * (-len(target_binary) % 4))
        view["byteOffset"] = len(target_binary)
        target_binary.extend(source_binary[offset:end])
        next_view = len(target["bufferViews"])
        target["bufferViews"].append(view)

        accessors = []
        for in_index in (primitive["attributes"]["POSITION"], primitive["indices"]):
            accessor = deepcopy(source["accessors"][in_index])
            if {"bufferView", "sparse"} & accessor.keys():
                raise ValueError("Expected accessors backed only by Draco")
            accessors.append(len(target["accessors"]))
            target["accessors"].append(accessor)
        copied.append({
            "mode": 4,
            "indices": accessors[1],
            "attributes": {"POSITION": accessors[0]},
            "extensions": {
                DRACO: {"bufferView": next_view, "attributes": {"POSITION": draco["attributes"]["POSITION"]}},
            },
        })
    return copied


def replace_track_collider(visual_glb, collider_glb, glb):
    visual, visual_chunk = glb.read_glb(visual_glb)
    physical, physical_chunk = glb.read_glb(collider_glb)
    visual_node, visual_transforms = track_node(visual)
    physical_node, physical_transforms = track_node(physical)
    if visual_transforms != physical_transforms:
        raise ValueError("Visual and physical track nodes must share the same coordinate transforms")
    if DRACO not in physical.get("extensionsRequired", ()):
        raise ValueError("Collider export does not require the Draco extension")
    collider_mesh = physical["meshes"][physical_node["mesh"]]
    if sum(node.get("mesh") == physical_node["mesh"] for node in physical["nodes"]) != 1:
        raise ValueError("Old collider mesh is not exclusive to the running track")

    source_binary = binary_payload(visual, visual_chunk)
    old_binary = binary_payload(physical, physical_chunk)
    target_binary = bytearray(old_binary)
    collider_mesh["primitives"] = add_track_data(
        visual, physical, source_binary, target_binary, visual["meshes"][visual_node["mesh"]]["primitives"],
    )
    physical["buffers"][0]["byteLength"] = len(target_binary)
    target_binary.extend(b"\0" * (-len(target_binary) % 4))
    return glb.write_glb(physical, pack("<I4s", len(target_binary), b"BIN\0") + target_binary)
