"""Move the two gate-side Araucarias onto the rear halls' terrace.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python scripts/align-heritage-conifers.py -- INPUT_FOLIAGE OUTPUT_FOLIAGE
"""

from argparse import ArgumentParser
from importlib import import_module
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector


# Blender metre coordinates with height factors estimated from IMG_8946.
TRANSPLANTS = {
    'Foliage_南洋杉_-1_0_0.001': ((-11.279, 4.55, 0), (-10.5, 32.4, 3.65), 1.17),
    'Foliage_南洋杉_0_0_0.001': ((11.279, 4.55, 0), (10.6, 30.3, 3.65), 1.37),
}


def transplant_front_tree(obj, source, target, height_scale):
    if not obj.matrix_world.is_identity:
        raise ValueError(f'Expected baked tree positions in {obj.name}')

    # The other trees in the same batch start beyond Y 13 m.
    vertices = {vertex.index for vertex in obj.data.vertices if vertex.co.y < 10.0}
    if len(vertices) != 2940:
        raise ValueError(f'Unexpected vertex count for the tree in {obj.name}: {len(vertices)}')
    for face in obj.data.polygons:
        count = sum(index in vertices for index in face.vertices)
        if count and count != len(face.vertices):
            raise ValueError(f'The tree boundary crosses a face in {obj.name}')

    offset = Vector(target) - Vector(source)
    for index in vertices:
        point = obj.data.vertices[index].co
        point.z = source[2] + (point.z-source[2])*height_scale
        point += offset
    obj.data.update()
    print(f'{obj.name}: {source} -> {target}; height factor {height_scale}; {len(vertices)} vertices', flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    if args.destination.exists() or args.destination.is_symlink():
        parser.error('Choose a new output path')

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    helpers = import_module('rotate-heritage-halls')
    graft = import_module('connect-heritage-gate').graft
    roots_editor = import_module('trim-west-campus')

    graph, binary = helpers.read_glb(args.source.read_bytes())
    roots = graph['scenes'][graph['scene']]['nodes']
    selected = {graph['nodes'][index]['name']: index for index in roots
                if graph['nodes'][index]['name'] in TRANSPLANTS}
    if selected.keys() != TRANSPLANTS.keys():
        raise ValueError('The source is missing the original two gate-side tree batches')

    with TemporaryDirectory(dir=args.destination.parent) as directory:
        source, result = Path(directory) / 'trees.glb', Path(directory) / 'transplanted.glb'
        source.write_bytes(helpers.write_glb(roots_editor.subset(graph, selected.values()), binary))
        bpy.context.window.scene = bpy.data.scenes.new('Gate Araucarias')
        bpy.ops.import_scene.gltf(filepath=str(source))
        bpy.context.view_layer.update()
        for name, placement in TRANSPLANTS.items():
            transplant_front_tree(bpy.context.scene.objects[name], *placement)
        bpy.ops.export_scene.gltf(
            filepath=str(result), use_active_scene=True, export_extras=True,
            export_animations=False, export_draco_mesh_compression_enable=True,
            export_draco_position_quantization=16,
        )
        roots_editor.remove_roots(graph, set(selected.values()))
        data = graft(helpers, helpers.write_glb(graph, binary), result.read_bytes())

    with args.destination.open('xb') as output:
        output.write(data)


if __name__ == '__main__':
    main()
