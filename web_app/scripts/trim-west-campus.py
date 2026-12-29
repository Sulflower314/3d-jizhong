"""Trim legacy west grounds to the v31 outline while retaining the other campus meshes.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python scripts/trim-west-campus.py -- SOURCE_ASSETS OUTPUT_ASSETS MAP_JSON
"""

from argparse import ArgumentParser
from copy import deepcopy
from importlib import import_module
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils import Matrix, Vector


SOUTH = 55.0
SURVEY_START = 110.0
NORTH = 472.0
EDGE_MARGIN = 2.0
GROUND = {
    '校园轮廓 · 近似边界',
    '校道 · 车道与浅色路肩',
    '庆龄广场及庭园',
    '校园路网 · 路缘石与行人过街线',
}
OLD_LAMPS = {10, 11, 12, 13, 95, *range(104, 120), 121, 122, *range(124, 128)}
TREE_BATCH = re.compile(r'^Foliage_.+_-(?:3|4|5)_[0-3]_0$')
# A single old tree stands in the newly confirmed walking path.
SLOPE_TREE = {'Foliage_黄槐_-3_1_0': Vector((-304.6,207.8))}
COLLIDER = Path('colliders/campus_collider.glb')
LAYERS = [Path(f'zones/{name}.glb') for name in
          ('zone_01_heritage_core', 'zone_02_campus_modern', 'zone_03_foliage')] + [COLLIDER]


def west_limit(map_path, project):
    shapes = json.loads(map_path.read_text(encoding='utf-8-sig'))
    ring = next(points for key, kind, points in shapes if key == 628857219 and kind == 'CAMPUS')
    assert ring[0] == ring[-1], 'The survey boundary must be closed'
    world = [project @ Vector((x, y, 0)) for x, y in ring]
    edges = [(left, right) for left, right in zip(world, world[1:]) if left.y != right.y]

    def x_at(y):
        return min(left.x+(right.x-left.x)*(y-left.y)/(right.y-left.y)
                   for left, right in edges if min(left.y,right.y) <= y <= max(left.y,right.y)) - EDGE_MARGIN

    rows = sorted({SURVEY_START, NORTH, *(point.y for point in world if SURVEY_START < point.y < NORTH)})
    # Taper into the retained southern ground, so the end of the crop has no
    # transverse cut across the next area.
    start_x = x_at(SOUTH)-135.0
    limits = []
    for step in range(12):
        t = step/12
        y = SOUTH+(SURVEY_START-SOUTH)*t
        progress = t*t*(3-2*t)
        limits.append((y,start_x+(x_at(y)-start_x)*progress))
    for y in rows:
        limits.append((y, x_at(y)))
        # Vertices on the far side should not split straight west-side mesh strips.
        while len(limits) >= 3:
            (a,x), (b,m), (c,z) = limits[-3:]
            if abs(x+(z-x)*(b-a)/(c-a)-m) >= .001:
                break
            del limits[-2]
    return limits


def inside(x, y, limits):
    return not any(lo <= y <= hi and x < west+(east-west)*(y-lo)/(hi-lo)
                   for (lo,west),(hi,east) in zip(limits,limits[1:]))


def cut(mesh, point, inward):
    if mesh.faces:
        bmesh.ops.bisect_plane(mesh, geom=[*mesh.verts, *mesh.edges, *mesh.faces],
                              dist=.00002, plane_co=point, plane_no=inward,
                              clear_inner=True, clear_outer=False)


def trim_surface(original, limits):
    result = bmesh.new()
    bands = [(None,SOUTH,None), (NORTH,None,None)]
    bands.extend((lo,hi,(x,(next_x-x)/(hi-lo)))
                 for (lo,x),(hi,next_x) in zip(limits,limits[1:]))
    ys = [v.co.y for v in original.verts]
    for low, high, west in bands:
        if (low is not None and max(ys)<low) or (high is not None and min(ys)>high):
            continue
        part = original.copy()
        if low is not None:
            cut(part,(0,low,0),(0,1,0))
        if high is not None:
            cut(part,(0,high,0),(0,-1,0))
        if west:
            x,slope = west
            cut(part,(x,low,0),(1,-slope,0))
        if part.faces:
            piece = bpy.data.meshes.new('West trim strip')
            part.to_mesh(piece)
            result.from_mesh(piece)
            bpy.data.meshes.remove(piece)
        part.free()
    return result


def trim_trees(mesh, limits, slope_root):
    bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=.006)
    unseen = set(mesh.verts)
    discard = []
    while unseen:
        seed = unseen.pop()
        component, stack = [seed], [seed]
        while stack:
            vertex = stack.pop()
            for edge in vertex.link_edges:
                other = edge.other_vert(vertex)
                if other in unseen:
                    unseen.remove(other)
                    stack.append(other)
                    component.append(other)
        min_height = min(v.co.z for v in component)
        base = [v.co for v in component if v.co.z < min_height+.28]
        root = sum(base,Vector((0,0,0)))/len(base)
        obstructs_slope = slope_root is not None and (root.to_2d()-slope_root).length<3.6
        if obstructs_slope or not inside(root.x,root.y,limits):
            discard.extend(component)
    if discard:
        bmesh.ops.delete(mesh,geom=discard,context='VERTS')
    return mesh


def subset(graph, indices):
    result = deepcopy(graph)
    result['nodes'] = [result['nodes'][index] for index in indices]
    result['scenes'] = [{'nodes':list(range(len(indices)))}]
    result['scene'] = 0
    return result


def remove_roots(graph, removed):
    kept = [index for index in range(len(graph['nodes'])) if index not in removed]
    indices = {index: new for new,index in enumerate(kept)}
    graph['nodes'] = [graph['nodes'][index] for index in kept]
    for scene in graph['scenes']:
        if 'nodes' in scene:
            scene['nodes'] = [indices[index] for index in scene['nodes'] if index in indices]


def rebuild(graph, binary, selected, limits, helpers, temp, collision):
    incoming, outgoing = temp/'west-in.glb', temp/'west-out.glb'
    incoming.write_bytes(helpers.write_glb(subset(graph,selected),binary))
    original_names = {material['name'] for material in graph.get('materials',[])}
    for material in bpy.data.materials:
        if material.name in original_names:
            material.name = f'Previous {material.name}'
    scene = bpy.data.scenes.new('West campus clipped geometry')
    bpy.context.window.scene = scene
    bpy.ops.import_scene.gltf(filepath=str(incoming))
    bpy.context.view_layer.update()
    palette = {}
    for obj in tuple(scene.objects):
        mesh = obj.data.copy()
        obj.data = mesh
        mesh.transform(obj.matrix_world)
        obj.matrix_world = Matrix.Identity(4)
        old_size = len(mesh.polygons)
        working = bmesh.new()
        working.from_mesh(mesh)
        trimmed = (trim_trees(working,limits,SLOPE_TREE.get(obj.name))
                   if TREE_BATCH.match(obj.name) else trim_surface(working,limits))
        trimmed.to_mesh(mesh)
        if trimmed != working:
            trimmed.free()
        working.free()
        print('WEST_CLIP',obj.name,old_size,len(mesh.polygons),flush=True)
        if not mesh.polygons:
            bpy.data.objects.remove(obj,do_unlink=True)
            continue
        for slot,material in enumerate(mesh.materials):
            if material not in palette:
                name = material.name
                assert name in original_names, name
                material.name = f'Imported {name}'
                palette[material] = bpy.data.materials.new(name)
            mesh.materials[slot] = palette[material]
    if not scene.objects:
        return None
    bpy.ops.export_scene.gltf(filepath=str(outgoing),use_active_scene=True,export_extras=True,
                              export_materials='NONE' if collision else 'EXPORT',
                              export_animations=False,export_draco_mesh_compression_enable=True,
                              export_draco_position_quantization=16)
    return outgoing.read_bytes()


def edit(path, original, limits, helpers, graft, temp):
    graph,binary = helpers.read_glb(original)
    drop = set()
    cut_nodes = []
    for index,node in enumerate(graph['nodes']):
        label = node.get('extras',{}).get('source_object',node['name'])
        lamp = label.removeprefix('校道 · 弧臂路灯.')
        if label=='北园 · 休憩亭' or (lamp.isdecimal() and int(lamp) in OLD_LAMPS):
            print('WEST_DROP',label,flush=True)
            drop.add(index)
        elif label in GROUND or TREE_BATCH.match(node['name']):
            cut_nodes.append(index)
    addon = rebuild(graph,binary,cut_nodes,limits,helpers,temp,path==COLLIDER) if cut_nodes else None
    remove_roots(graph,drop|set(cut_nodes))
    clipped = helpers.write_glb(graph,binary)
    return graft(helpers,clipped,addon) if addon else clipped


def main():
    parser = ArgumentParser(description=__doc__)
    for argument in ('source','destination','map'):
        parser.add_argument(argument,type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    helpers = import_module('rotate-heritage-halls')
    graft = import_module('connect-heritage-gate').graft
    project = import_module('export-v50-academies').survey_transform()
    limits = west_limit(args.map,project)
    for path in LAYERS:
        output = args.destination/path
        output.parent.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=args.destination) as temporary:
            result = edit(path,(args.source/path).read_bytes(),limits,helpers,graft,Path(temporary))
        with output.open('xb') as stream:
            stream.write(result)


if __name__=='__main__':
    main()
