"""Run with Blender 5.3.1 on the migration package's v50 .blend.

blender -b --factory-startup --disable-autoexec <v50.blend> \
  --python-exit-code 1 --python scripts/export-v50-academies.py -- <output-directory> <地图形体.json>
"""

import importlib.util
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector
from mathutils.geometry import convex_hull_2d
import numpy as np


def scene_with_prefix(prefix):
    return next(scene for scene in bpy.data.scenes if scene.name.startswith(prefix))


def load_export_module(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f'{name}.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def select_scene(scene):
    bpy.context.window.scene = scene
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


def survey_transform():
    # V31 East/North at the gate and main hall, in the existing atlas's Blender axes.
    east_delta, north_delta = -59.5, 54.7
    scale = 75.5 / math.hypot(east_delta, north_delta)
    angle = math.pi / 2 - math.atan2(north_delta, east_delta)
    horizontal = Matrix.Diagonal((scale, scale, 1, 1))
    return Matrix.Rotation(angle, 4, 'Z') @ horizontal @ Matrix.Translation((-31.0, -170.4, 0.24))


def campus_survey(shapes, projected, scene):
    boundary = next(points for key,kind,points in shapes if key==628857219 and kind=='CAMPUS')
    boundary = [projected @ Vector((x,y,0)) for x,y in boundary]
    north = (projected.to_3x3() @ Vector((0,1,0))).normalized()
    extent = [obj.matrix_world @ Vector(corner) for obj in scene.objects
              if obj.type=='MESH' for corner in obj.bound_box]
    return {
        'boundary': [[round(point.x,3),round(-point.y,3)] for point in boundary],
        'north': [round(north.x,6),round(-north.y,6)],
        'min': [min(p.x for p in extent),min(p.z for p in extent),-max(p.y for p in extent)],
        'max': [max(p.x for p in extent),max(p.z for p in extent),-min(p.y for p in extent)],
    }


def model_to_survey(source, reference):
    # Scene 06 uses a footprint alignment of the same source roof mesh.
    source_points = [source.matrix_world @ vertex.co for vertex in source.data.vertices]
    reference_points = [reference.matrix_world @ vertex.co for vertex in reference.data.vertices]
    if len(source_points) != len(reference_points):
        raise ValueError('Scene 02 and 06 roof references have different vertex counts')
    row = np.array([[p.x, p.y, 1] for p in source_points])
    target = np.array([[p.x, p.y] for p in reference_points])
    fit, *_ = np.linalg.lstsq(row, target, rcond=None)
    if np.max(np.linalg.norm(row @ fit - target, axis=1)) > 0.02:
        raise ValueError('Saved map roof does not match a single planar transform')
    return Matrix(((fit[0, 0], fit[1, 0], 0, fit[2, 0]),
                   (fit[0, 1], fit[1, 1], 0, fit[2, 1]),
                   (0, 0, 1, 0), (0, 0, 0, 1)))


def planar_center(objects, matrix):
    corners = [matrix @ obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    return Vector([(min(c[axis] for c in corners) + max(c[axis] for c in corners)) / 2 for axis in range(2)] + [0])


def copy_geometry(stage, objects, transform, *, collider=False):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    copies = []
    for obj in objects:
        if obj.type not in {'MESH', 'CURVE', 'FONT'} or obj.hide_render:
            continue
        if collider and (obj.type != 'MESH' or any(name in obj.name for name in (
            '庭树','灌木','矮树','花池栽植','窗栏','玻璃','栏杆横杆','栏杆竖杆','装饰','文字','标注','水面','椅',
        ))):
            continue
        evaluated = obj.evaluated_get(depsgraph)
        geometry = bpy.data.meshes.new_from_object(evaluated, depsgraph=depsgraph)
        if not geometry.polygons:
            bpy.data.meshes.remove(geometry)
            continue
        geometry.transform(transform @ evaluated.matrix_world)
        if collider:
            geometry.materials.clear()
        copy = bpy.data.objects.new(obj.name, geometry)
        stage.collection.objects.link(copy)
        copies.append(copy)
    return copies


def join_building(scene, copies, name):
    if not copies:
        raise ValueError(f'No exported geometry for {name}')
    select_scene(scene)
    bpy.ops.object.select_all(action='DESELECT')
    for obj in copies:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = copies[0]
    bpy.ops.object.join()
    joined = bpy.context.object
    joined.name = name
    joined['source_object'] = name
    joined['source_collection'] = '12  湖畔 · 教学区与场馆'
    points = [Vector(c) for c in joined.bound_box]
    return {'name': name, 'polygons': len(joined.data.polygons), 'bounds': [
        [round(fn(point[axis] for point in points), 3) for axis in range(3)] for fn in (min, max)
    ]}


def ground_pad(scene, outlines, transform, name, material=None):
    points = [(transform @ Vector((x, y, 0))).to_2d() for path in outlines for x, y in path]
    hull = [points[index] for index in convex_hull_2d(points)]
    center = sum(hull, Vector((0, 0))) / len(hull)
    inner = [point + (point - center).normalized() * 0.6 for point in hull]
    outer = [point + (point - center).normalized() * 2.4 for point in hull]
    count = len(hull)
    vertices = [(v.x, v.y, 0.22) for v in inner] + [(v.x, v.y, -0.5) for v in outer]
    signed_area = sum(a.x * b.y - a.y * b.x for a, b in zip(inner, inner[1:] + inner[:1]))
    top = list(range(count)) if signed_area > 0 else list(reversed(range(count)))
    sides = [(b, a, count + a, count + b) for a, b in zip(top, top[1:] + top[:1])]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], [top, *sides])
    mesh.update()
    if material:
        mesh.materials.append(material)
    pad = bpy.data.objects.new(name, mesh)
    pad['source_object'] = name
    pad['source_collection'] = '12  湖畔 · 教学区与场馆'
    scene.collection.objects.link(pad)


def export_scene(scene, path, *, collider=False):
    if path.exists():
        raise FileExistsError(path)
    select_scene(scene)
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format='GLB', use_active_scene=True, export_extras=True,
        export_cameras=False, export_lights=False, export_yup=True, export_animations=False,
        export_materials='NONE' if collider else 'EXPORT', export_draco_mesh_compression_enable=True,
        export_draco_position_quantization=16,
    )
    if not path.is_file():
        raise RuntimeError(f'GLB was not written: {path}')


def main():
    raw_args = sys.argv[sys.argv.index('--') + 1:]
    allow_legacy_overwrite = '--allow-legacy-overwrite' in raw_args
    args = [a for a in raw_args if a != '--allow-legacy-overwrite']
    output = Path(args[0]).resolve()
    map_path = Path(args[1]).resolve()
    load_export_module('v50-northwest-dorms').guard_against_overwrite(
        output, allow_legacy_overwrite=allow_legacy_overwrite,
    )
    survey_shapes = json.loads(map_path.read_text(encoding='utf-8'))
    output.mkdir(parents=True, exist_ok=True)
    sandbox = scene_with_prefix('02')
    map_scene = scene_with_prefix('06')
    visible = bpy.data.scenes.new('Campus v50 academies for web')
    collision = bpy.data.scenes.new('Campus v50 academy colliders')
    projected = survey_transform()

    select_scene(sandbox)
    comp = [sandbox.objects[name] for name in (
        '新综合教学楼 · 五层示意独立组', '综合楼 · 过廊接板',
    )]
    select_scene(map_scene)
    courtyard_trees = {'定位 · 19 高一 · 庭树0-0', '定位 · 19 高一 · 庭树1-0'}
    map_grade_one = [obj for obj in map_scene.collection.children['19 · 高一学堂'].all_objects
                     if obj.name not in courtyard_trees]
    map_grade_two = list(map_scene.collection.children['定位 · 22 高二 · 按标注定位'].all_objects)
    if not any('通风花窗' in ob.name or '通风砖' in ob.name for ob in map_grade_one):
        raise ValueError('Missing the v50 ventilation-window geometry from the saved location scene')

    local_to_map = model_to_survey(sandbox.objects['19 高一 · 北楼'], map_scene.objects['定位 · 19 高一 · 北楼'])
    entrance = load_export_module('academy-entrance')
    corrected_grade_one, grade_one_front = entrance.prepare_grade_one(map_scene, map_grade_one, projected)
    corrected_grade_two, grade_two_transform, grade_two_front = entrance.prepare_grade_two(
        map_scene, map_grade_one, map_grade_two, survey_shapes, projected,
    )
    garden = load_export_module('v50-garden')
    middle_stairs = load_export_module('v50-grade-two-stairs')
    corrected_grade_two, grade_two_stairs = middle_stairs.build_middle_stairs(
        visible, collision, corrected_grade_two, grade_two_transform, grade_two_front['forward'], garden,
    )
    select_scene(sandbox)
    estimated_center = Vector((-117.9, -227.8, 0))
    comp_center = planar_center(comp, local_to_map)
    comp_to_atlas = projected @ Matrix.Translation(estimated_center - comp_center) @ local_to_map
    groups = (
        (map_scene, corrected_grade_one, projected, '19 高一学堂 · v50', 'YEAR1'),
        (map_scene, corrected_grade_two, grade_two_transform, '22 高二学堂 · v34', 'YEAR2'),
        (sandbox, comp, comp_to_atlas, '66 新综合教学楼 · 五层示意', 'NEW'),
    )
    paving = bpy.data.materials.new('v31 · 学堂铺地')
    paving.diffuse_color = (0.37, 0.35, 0.29, 1)
    metadata = {'render': [], 'collision': [], 'grade_one_front': grade_one_front, 'grade_two_front': grade_two_front}
    metadata['grade_two_middle_stairs'] = grade_two_stairs
    for source_scene, objects, transform, name, layer in groups:
        select_scene(source_scene)
        meshes = copy_geometry(visible, objects, transform)
        colliders = copy_geometry(collision, objects, transform, collider=True)
        print(f'{name}: {len(meshes)} render parts, {len(colliders)} collision parts', flush=True)
        metadata['render'].append(join_building(visible, meshes, name))
        metadata['collision'].append(join_building(collision, colliders, name))
        outlines = [points for _, shape, points in survey_shapes if shape == layer]
        ground_pad(visible, outlines, projected, name + ' · 场坪', paving)
        ground_pad(collision, outlines, projected, name + ' · 场坪')

    lanxi = load_export_module('v50-lanxi')
    grade_two_colliders = [obj for obj in collision.objects if obj.get('source_object') == '22 高二学堂 · v34']
    lanxi.build_lanxi(
        visible, map_path, projected, water_level=-0.10, collision_scene=collision,
        year2_geometry=grade_two_colliders,
    )
    science = load_export_module('v50-science')
    metadata['science'] = science.build_science(visible, collision, map_path, projected)
    metadata['garden'] = garden.build_garden(visible, collision, map_path, projected, grade_one_front=grade_one_front)
    senior = load_export_module('v50-senior-halls')
    senior.build_senior_halls(visible, collision, map_path, projected, garden)
    terrain = load_export_module('v50-senior-terrain')
    metadata['senior_terrain'] = terrain.build_senior_terrain(visible, collision, map_path, projected, garden)
    upper_terrain = load_export_module('v50-upper-terrain')
    sys.modules[upper_terrain.__name__] = upper_terrain
    metadata['upper_terrain'] = upper_terrain.build_upper_terrain(visible, collision, map_path, projected, garden)
    canteen = load_export_module('v50-canteen')
    metadata['canteen'] = canteen.build_canteen(visible, collision, map_path, projected)
    library = load_export_module('v50-library')
    metadata['library'] = library.build_library(visible, collision, map_path, projected, garden)
    yixian_lake = load_export_module('v50-yixian-lake')
    metadata['yixian_lake'] = yixian_lake.build_yixian_lake(visible, collision, map_path, projected, garden)
    tennis_stairs = load_export_module('v50-tennis-stairs')
    metadata['tennis_stairs'] = tennis_stairs.build_tennis_stairs(visible, collision, map_path, projected, garden)
    art_hall = load_export_module('v50-old-art-hall')
    metadata['old_art_hall'] = art_hall.build_old_art_hall(visible, collision, map_path, projected, garden)
    planetarium = load_export_module('v50-planetarium')
    metadata['planetarium'] = planetarium.build_planetarium(visible, collision, map_path, projected, garden)
    northwest = load_export_module('v50-northwest-terrain')
    metadata['northwest_terrain'] = northwest.build_northwest_terrain(
        visible, collision, map_path, projected, garden,
    )
    dorms = load_export_module('v50-northwest-dorms')
    metadata['northwest_dorms'] = dorms.build_northwest_dorms(
        visible, collision, map_path, projected, garden, northwest.load_northwest_grade(map_path,projected),
        allow_legacy_overwrite=allow_legacy_overwrite, output_dir=output,
    )
    arts_canteen = load_export_module('v50-arts-canteen-slope')
    metadata['arts_canteen_slope'] = arts_canteen.build_arts_canteen_slope(
        visible, collision, map_path, projected, garden,
    )
    select_scene(visible)
    metadata['campus_survey'] = campus_survey(survey_shapes,projected,visible)
    finishes = load_export_module('academy-materials')
    metadata['recovered_materials'] = finishes.prepare_academy_materials(visible)
    export_scene(visible, output / 'academies_v50.glb')
    export_scene(collision, output / 'academies_v50_collider.glb', collider=True)
    (output / 'academies-v50-export.json').write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
