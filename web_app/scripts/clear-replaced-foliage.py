"""Remove older trees inside the rebuilt courtyards and hall footprints.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python scripts/clear-replaced-foliage.py -- input.glb output.glb
"""

from argparse import ArgumentParser
from copy import deepcopy
import importlib.util
from pathlib import Path
from struct import pack
import sys
from tempfile import TemporaryDirectory

import bmesh
import bpy


# Blender X/Y stem centers, with complete tree triangle counts in the O13 export.
# The first two stems lie in the v50 grade one courtyard. The rest are inside
# the v31 senior hall outlines. The other foliage batches remain byte-identical.
TREES = {
    'Foliage_凤凰木_-3_-1_0': (-310.46, -124.33, 152),
    'Foliage_榕荫_-3_-1_0': (-298.70, -124.35, 154),
    'Foliage_凤凰木_-2_2_0': (-225.541, 293.732, 152),
    'Foliage_榕荫_-2_2_0': (-262.053, 320.425, 154),
    'Foliage_木棉_-2_2_0': (-230.118, 291.126, 154),
    'Foliage_木棉_-2_1_0': (-276.834, 206.779, 154),
}
RADIUS_SQUARED = 16
DRACO = 'KHR_draco_mesh_compression'


def remove_tree(obj, x, y, expected_faces):
    mesh = bmesh.new()
    try:
        mesh.from_mesh(obj.data)
        inside = set()
        for vertex in mesh.verts:
            world = obj.matrix_world @ vertex.co
            if (world.x - x) ** 2 + (world.y - y) ** 2 < RADIUS_SQUARED:
                inside.add(vertex)
        selected = []
        for face in mesh.faces:
            count = sum(vertex in inside for vertex in face.verts)
            if count == len(face.verts):
                selected.append(face)
            elif count:
                raise ValueError(f'Tree separation boundary crosses a triangle in {obj.name}')
        if len(selected) != expected_faces or len(selected) == len(mesh.faces):
            raise ValueError(f'Unexpected tree face count in {obj.name}: {len(selected)}')
        bmesh.ops.delete(mesh, geom=list(inside), context='VERTS')
        mesh.to_mesh(obj.data)
        obj.data.update()
    finally:
        mesh.free()


def rebuild_batches(helpers, document, binary, node_indices, temporary):
    subset = deepcopy(document)
    subset['nodes'] = [subset['nodes'][index] for index in node_indices.values()]
    subset['scenes'] = [{'nodes': list(range(len(subset['nodes'])))}]
    subset['scene'] = 0
    source, cleaned = temporary / 'source.glb', temporary / 'cleaned.glb'
    source.write_bytes(helpers.write_glb(subset, binary))

    bpy.context.window.scene = bpy.data.scenes.new('Foliage inside rebuilt footprints')
    bpy.ops.import_scene.gltf(filepath=str(source))
    objects = {obj.name: obj for obj in bpy.context.scene.objects if obj.type == 'MESH'}
    if objects.keys() != TREES.keys():
        raise ValueError(f'Could not isolate the identified tree batches: {list(objects)}')
    for name, (x, y, count) in TREES.items():
        remove_tree(objects[name], x, y, count)
    bpy.ops.export_scene.gltf(
        filepath=str(cleaned), export_format='GLB', use_active_scene=True,
        export_cameras=False, export_lights=False, export_animations=False,
        export_draco_mesh_compression_enable=True, export_draco_position_quantization=16,
    )
    return helpers.read_glb(cleaned.read_bytes())


def replace_batches(document, binary, node_indices, rebuilt, payload):
    # The GLB helper returns the BIN chunk including its eight-byte header.
    binary, payload = binary[8:], payload[8:]
    rebuilt_nodes = {node['name']: node for node in rebuilt['nodes']}
    material_indices = {material['name']: index for index, material in enumerate(document['materials'])}
    view_start = len(document['bufferViews'])
    accessor_start = len(document['accessors'])
    if len(document['buffers']) != 1 or len(rebuilt['buffers']) != 1:
        raise ValueError('Expected one embedded buffer in both foliage GLBs')
    for view in rebuilt['bufferViews']:
        document['bufferViews'].append({**view, 'byteOffset': len(binary) + view.get('byteOffset', 0)})
    for accessor in rebuilt['accessors']:
        accessor = deepcopy(accessor)
        if 'bufferView' in accessor:
            accessor['bufferView'] += view_start
        document['accessors'].append(accessor)

    for name, index in node_indices.items():
        node = document['nodes'][index]
        source = rebuilt_nodes[name]
        transform_keys = {'matrix', 'translation', 'rotation', 'scale'}
        if transform_keys & (node.keys() | source.keys()):
            raise ValueError(f'Expected baked positions for {name}')
        replacement = deepcopy(rebuilt['meshes'][source['mesh']])
        for primitive in replacement['primitives']:
            primitive['indices'] += accessor_start
            primitive['attributes'] = {key: value + accessor_start for key, value in primitive['attributes'].items()}
            primitive['extensions'][DRACO]['bufferView'] += view_start
            material = rebuilt['materials'][primitive['material']]['name']
            primitive['material'] = material_indices[material]
        original = document['meshes'][node['mesh']]
        old_faces = sum(document['accessors'][item['indices']]['count'] // 3 for item in original['primitives'])
        new_faces = sum(document['accessors'][item['indices']]['count'] // 3 for item in replacement['primitives'])
        if old_faces - new_faces != TREES[name][2]:
            raise ValueError(f'Triangle count changed unexpectedly in {name}')
        document['meshes'][node['mesh']] = replacement
        node['extras']['merged_from'] -= 1
        print(f'{name}: {old_faces} → {new_faces} triangles')
    length = len(binary) + len(payload)
    document['buffers'][0]['byteLength'] = length
    return pack('<I4s', length, b'BIN\0') + binary + payload


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    if args.output.exists() or args.output.is_symlink():
        parser.error('Choose a new output path')
    spec = importlib.util.spec_from_file_location('heritage_glb', Path(__file__).with_name('rotate-heritage-halls.py'))
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    document, binary = helpers.read_glb(args.source.read_bytes())
    active = document['scenes'][document['scene']]['nodes']
    indices = {document['nodes'][index]['name']: index for index in active if document['nodes'][index].get('name') in TREES}
    if indices.keys() != TREES.keys():
        raise ValueError('Expected the original foliage batches in the source scene')

    with TemporaryDirectory(dir=args.output.parent) as path:
        rebuilt, payload = rebuild_batches(helpers, document, binary, indices, Path(path))
    result = replace_batches(document, binary, indices, rebuilt, payload)
    with args.output.open('xb') as file:
        file.write(helpers.write_glb(document, result))


if __name__ == '__main__':
    main()
