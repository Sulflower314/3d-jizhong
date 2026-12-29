"""Remove older trees inside the rebuilt courtyards, buildings and lake.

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


# Each O13 batch has an expected number of triangles to remove and exclusion
# circles (Blender X, Y, radius) around the measured stem centers. Only stems in
# the revised footprints are included. The union keeps overlapping crowns whole.
TREES = {
    'Foliage_榕荫_-1_-1_0': (154, ((-80.672, -92.977, 4.0),)),
    'Foliage_凤凰木_-1_-1_0': (154, ((-75.021, -92.205, 4.0),)),
    'Foliage_凤凰木_-3_-1_0': (152, ((-310.460, -124.330, 4.0),)),
    'Foliage_榕荫_-3_-1_0': (154, ((-298.700, -124.350, 4.0),)),
    'Foliage_凤凰木_-2_2_0': (304, ((-225.541, 293.732, 4.0), (-171.817, 350.272, 5.0))),
    'Foliage_榕荫_-2_2_0': (308, ((-262.053, 320.425, 4.0), (-177.301, 383.990, 4.0))),
    'Foliage_木棉_-2_2_0': (307, ((-230.118, 291.126, 4.0), (-250.253, 409.239, 4.0))),
    'Foliage_黄槐_-3_1_0': (154, ((-416.906, 247.058, 4.0),)),
    'Foliage_小叶榕_-3_1_0': (154, ((-405.936, 246.943, 4.0),)),
    'Foliage_榕荫_-3_1_0': (154, ((-401.111, 258.062, 4.0),)),
    'Foliage_木棉_-3_1_0': (307, ((-388.299, 257.434, 4.0), (-417.089, 235.485, 4.0))),
    'Foliage_小叶榕_-2_2_0': (308, ((-219.687, 395.652, 4.0), (-268.194, 346.362, 4.5))),
    'Foliage_香樟_-2_2_0': (153, ((-155.754, 390.323, 5.0),)),
    'Foliage_木麻黄_-2_2_0': (304, ((-169.516, 358.309, 4.0), (-166.765, 384.546, 5.5))),
    'Foliage_雪松_-2_2_0': (201, ((-222.134, 419.823, 4.0), (-165.482, 392.613, 4.0))),
    'Foliage_小叶榕_-1_1_0': (462, ((-97.784, 208.323, 4.0), (-56.586, 187.135, 4.0), (-90.773, 202.092, 4.0))),
    'Foliage_榕荫_-1_1_0': (154, ((-83.626, 193.755, 4.0),)),
    'Foliage_香樟_-3_2_0': (154, ((-377.132, 384.859, 4.0),)),
    'Foliage_南洋杉_-3_2_0': (101, ((-381.120, 379.752, 4.0),)),
    'Foliage_雪松_-3_3_0': (100, ((-369.942, 428.772, 4.0),)),
    'Foliage_木棉_-2_1_0': (923, (
        (-276.834, 206.779, 4.0), (-173.688, 151.334, 4.0),
        (-194.096, 185.340, 4.0), (-194.726, 174.345, 4.0),
        (-197.602, 155.499, 4.0), (-219.351, 145.749, 4.0),
    )),
    'Foliage_榕荫_-2_1_0': (616, (
        (-171.695, 140.523, 4.0), (-195.731, 192.166, 4.0),
        (-161.244, 153.562, 4.25), (-163.220, 164.375, 4.0),
    )),
    'Foliage_小叶榕_-2_1_0': (154, ((-207.150, 150.110, 4.0),)),
    'Foliage_香樟_-2_1_0': (461, (
        (-175.597, 162.158, 4.0), (-180.825, 173.668, 4.0), (-188.047, 160.987, 4.0),
    )),
    'Foliage_木麻黄_-2_1_0': (154, ((-204.465, 167.592, 4.0),)),
    'Foliage_木棉_-2_0_0': (307, ((-205.823, 124.767, 4.5), (-206.153, 118.161, 4.0))),
    'Foliage_小叶榕_-2_0_0': (308, ((-212.118, 109.540, 4.0), (-216.922, 135.124, 4.0))),
    'Foliage_榕荫_-2_0_0': (616, (
        (-198.084, 103.127, 4.0), (-213.352, 129.788, 4.0),
        (-211.542, 120.029, 4.25), (-198.884, 112.941, 5.5),
    )),
    'Foliage_黄槐_-2_0_0': (154, ((-223.335, 135.604, 5.5),)),
    'Foliage_南洋杉_-2_0_0': (100, ((-216.661, 128.724, 4.0),)),
}
DRACO = 'KHR_draco_mesh_compression'


def remove_trees(obj, expected_faces, circles):
    mesh = bmesh.new()
    try:
        mesh.from_mesh(obj.data)
        disks = [(x, y, radius ** 2) for x, y, radius in circles]
        inside = set()
        for vertex in mesh.verts:
            world = obj.matrix_world @ vertex.co
            if any((world.x - x) ** 2 + (world.y - y) ** 2 < r2 for x, y, r2 in disks):
                inside.add(vertex)
        selected = 0
        for face in mesh.faces:
            count = sum(vertex in inside for vertex in face.verts)
            if count == len(face.verts):
                selected += 1
            elif count:
                raise ValueError(f'Tree separation boundary crosses a triangle in {obj.name}')
        if selected != expected_faces or selected == len(mesh.faces):
            raise ValueError(f'Unexpected tree face count in {obj.name}: {selected}')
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
    for name, (expected_faces, circles) in TREES.items():
        remove_trees(objects[name], expected_faces, circles)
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
        expected_faces, circles = TREES[name]
        if old_faces - new_faces != expected_faces:
            raise ValueError(f'Triangle count changed unexpectedly in {name}')
        kept_trees = node['extras']['merged_from'] - len(circles)
        if kept_trees < 1:
            raise ValueError(f'No trees remaining in {name}')
        document['meshes'][node['mesh']] = replacement
        node['extras']['merged_from'] = kept_trees
        print(f'{name}: removed {len(circles)} trees and {expected_faces} triangles; kept {kept_trees} trees')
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
