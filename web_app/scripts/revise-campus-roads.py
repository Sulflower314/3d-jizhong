"""Rebuild surveyed campus roads on the current terrain with Blender and Shapely 2.1.

Run with Blender's Python environment, with Shapely installed there or on its
PYTHONPATH (the latter needs --python-use-system-env).
"""

from argparse import ArgumentParser
from importlib import import_module
import json
from math import hypot
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from shapely import constrained_delaunay_triangles, get_parts, segmentize, union_all
from shapely.geometry import LineString, Polygon
from shapely.prepared import prep


HERITAGE = Path('zones/zone_01_heritage_core.glb')
MODERN = Path('zones/zone_02_campus_modern.glb')
ACADEMY_COLLIDER = Path('colliders/academies_v50_collider.glb')
ACADEMY = Path('zones/academies_v50.glb')
COLLIDER = Path('colliders/campus_collider.glb')
GROUND = (
    '校园轮廓 ·', '三重台地 ·', '中山广场 · 分缝', '校舍基面与广场',
    '12–16 高三文理教学区 · 场坪', '14–61 第三饭堂及男生三区 · 山坡',
    '16–14 文科楼至第三饭堂 ·', '17–58 主路 ·',
    '29 新科学馆 · 桥北岸坡道', '46 逸仙湖 · 岸线', '62 广场下行楼梯 · 步行',
    'v31 · 状元桥桥面', '西北校区 · 山坡道路和场地',
    'O6 · 艺术馆陆地广场', 'O6 · 两馆林荫步道', 'O6 · 下层步道',
    'O6 · 坡脚林荫步道', 'O6 · 男生三区上层广场', 'O6 · 学堂南园步道', 'O6 · 南门校道',
    '20 书香园 · 地面与构件', 'O6 · 跨湾人行石桥', 'O6 · 球场连接廊',
    '29 新科学馆 · 桥北岸接馆坡道', '46 逸仙湖 · 驳岸与西岸校道',
    '62 广场下行楼梯 · 石阶', '西北校区 · 按图地形', '西北校区 · 定图道路',
)
PROTECTED = (
    '16–14 文科楼至第三饭堂 · 弯坡步道', '17–58 主路 ·',
    '29 新科学馆 · 桥北岸坡道', '62 广场下行楼梯 · 步行', 'v31 · 状元桥桥面',
    '46 逸仙湖 · 岸线', '20 书香园 · 地面与构件', 'O6 · 跨湾人行石桥', 'O6 · 球场连接廊',
    '中山广场 · 分缝',
)
LEGACY = {'校道 · 车道与浅色路肩', '校园路网 · 路缘石与行人过街线'}
ENTRY_LIGHT = re.compile(r'^校道 · 弧臂路灯(?:\.\d{3})?$')
SURFACES = {'main':'校道 · 铅灰', 'walk':'步道 · 细砂岩'}


def label(node):
    return node.get('extras',{}).get('source_object',node['name'])


def roots(graph):
    return graph['scenes'][graph['scene']]['nodes']


def activate(name):
    scene = bpy.data.scenes.new(name)
    bpy.context.window.scene = scene
    return scene


def route_data(paths, transform, config):
    surfaces = {name:[] for name in SURFACES}
    routes = {}
    for spec in config['roads']:
        if 'map_id' in spec:
            points = paths[spec['map_id']]
            if 'vertices' in spec:
                start,end = spec['vertices']
                points = points[start:end+1]
            points = [tuple((transform @ Vector((x,y,0))).xy) for x,y in points]
        else:
            points = spec['points']
        center = LineString(points)
        if center.length <= .05:
            raise ValueError(f'Road has no usable centerline: {spec["id"]}')
        width = spec['width']
        surfaces[spec['surface']].append(center.buffer(width/2,quad_segs=5))
        routes[spec['id']] = {'points':list(center.coords),'length_m':round(center.length,2),'width_m':width}
        if 'source' in spec:
            routes[spec['id']]['source'] = spec['source']
    return {key:union_all(parts) for key,parts in surfaces.items()}, routes


def world_mesh(obj):
    obj.data.calc_loop_triangles()
    return [obj.matrix_world@v.co for v in obj.data.vertices], obj.data.loop_triangles


def planar(points):
    return Polygon([(p.x,p.y) for p in points])


def triangles(shape, edge=None):
    for polygon in get_parts(shape):
        if isinstance(polygon,Polygon) and polygon.area>.000001:
            sample = segmentize(polygon,edge) if edge else polygon
            for tri in get_parts(constrained_delaunay_triangles(sample)):
                yield list(tri.exterior.coords)[:3]


def terrain_triangles(shape):
    # Bound interior edges too, so the road follows small rises between vertices.
    for seed in triangles(shape,1.6):
        pending = [seed]
        while pending:
            points = pending.pop()
            sides = [(hypot(points[i][0]-points[j][0],points[i][1]-points[j][1]),i,j)
                     for i,j in ((0,1),(1,2),(2,0))]
            length,i,j = max(sides)
            if length <= 2.1:
                yield points
                continue
            a,b,c = points[i],points[j],points[3-i-j]
            middle = ((a[0]+b[0])/2,(a[1]+b[1])/2)
            pending.extend(((a,middle,c),(middle,b,c)))


def load_subset(graph, binary, nodes, reader, editor, directory, name):
    path = directory/name
    path.write_bytes(reader.write_glb(editor.subset(graph,nodes),binary))
    bpy.ops.import_scene.gltf(filepath=str(path))
    bpy.context.view_layer.update()


def read_ground(files, reader, editor, temp, bounds, *, protected):
    scene = activate('Ground for the revised campus roads')
    vertices, faces, reserved = [], [], []
    for index,path in enumerate(files):
        graph, payload = reader.read_glb(path.read_bytes())
        selected = [i for i in roots(graph)
                    if label(graph['nodes'][i]).startswith(GROUND)
                    and not label(graph['nodes'][i]).endswith(' · 细部')]
        before = set(scene.objects)
        load_subset(graph,payload,selected,reader,editor,temp,f'ground-{protected}-{index}.glb')
        for obj in set(scene.objects)-before:
            points, tri = world_mesh(obj)
            offset = len(vertices)
            vertices.extend(points)
            is_reserved = protected and obj.get('source_object',obj.name).startswith(PROTECTED)
            for face in tri:
                a,b,c = (points[i] for i in face.vertices)
                normal = (b-a).cross(c-a)
                if normal.z <= max(.00001,.20*normal.length):
                    continue
                faces.append(tuple(i+offset for i in face.vertices))
                if is_reserved:
                    poly = planar((a,b,c))
                    if bounds.intersects(poly):
                        reserved.append(poly)
    return BVHTree.FromPolygons(vertices,faces,all_triangles=True), union_all(reserved)


def ground_height(ground,point):
    hit,*_ = ground.ray_cast(Vector((*point,125)),Vector((0,0,-1)),140)
    return hit.z if hit is not None else None


def roadbed(geometry, terrain, campus, extensions):
    bed = geometry.Mesh()
    for extension in extensions:
        start,end = (Vector(extension[key]) for key in ('from','to'))
        axis = (end-start).normalized()
        side = Vector((-axis.y,axis.x))
        end += axis*extension.get('overrun_m',1.8)
        start_z = extension.get('start_level',ground_height(terrain,start))
        if start_z is None:
            raise ValueError(f'Roadbed does not start on existing ground: {extension["from"]}')
        end_z = extension.get('end_level',ground_height(terrain,end))
        if end_z is None:
            raise ValueError(f'Roadbed needs the elevation of its far endpoint: {extension["to"]}')
        half = extension['width']/2
        corners = [start-side*half,end-side*half,end+side*half,start+side*half]
        if not campus.covers(Polygon(corners)):
            raise ValueError('Roadbed extends beyond the surveyed campus')
        bed.prism(corners,min(-.50,start_z-.22,end_z-.22),[start_z,end_z,end_z,start_z],'edge')
    return bed


def pave(geometry, surfaces, ground, visible_ground, bed):
    road = geometry.Mesh()
    covered = {}
    dropped = {'unsupported':0.,'cliff':0.}
    cache = {}
    added_ground = BVHTree.FromPolygons(bed.vertices,bed.faces) if bed.faces else None
    for material,area in surfaces.items():
        covered[material] = 0.
        for points in terrain_triangles(area):
            heights = []
            for x,y in points:
                key = (round(x,4),round(y,4))
                if key not in cache:
                    # The legacy visual grass and its collision pad use
                    # different heights. Pave over the higher of the two.
                    heights_here = [ground_height(layer,(x,y)) for layer in (ground,visible_ground)]
                    if added_ground:
                        heights_here.append(ground_height(added_ground,(x,y)))
                    cache[key] = max((z for z in heights_here if z is not None),default=None)
                heights.append(cache[key])
            polygon = Polygon(points)
            if None in heights:
                dropped['unsupported'] += polygon.area
                continue
            if any(abs(heights[i]-heights[j]) > max(.34,.53*hypot(
                   points[i][0]-points[j][0],points[i][1]-points[j][1]))
                   for i,j in ((0,1),(1,2),(2,0))):
                dropped['cliff'] += polygon.area
                continue
            surface = [(x,y,z+.045) for (x,y),z in zip(points,heights)]
            road.face(surface if polygon.exterior.is_ccw else surface[::-1],material)
            covered[material] += polygon.area
    if not road.faces:
        raise ValueError('No roads touch the intended ground')
    return road, covered, dropped


def remove_legacy(graph,editor,relative):
    nodes = graph['nodes']
    paving = {i for i in roots(graph) if label(nodes[i]) in LEGACY}
    lights = {i for i in roots(graph) if ENTRY_LIGHT.fullmatch(label(nodes[i]))}
    if len(paving)!=1:
        raise ValueError(f'Unexpected legacy road roots in {relative}: {len(paving)}')
    editor.remove_roots(graph,paving|lights)
    print('REMOVED_LEGACY_ROAD_NODES',relative,len(paving),len(lights),flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('source','destination','map','configuration','report'):
        parser.add_argument(name,type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    sys.path.insert(0,str(Path(__file__).parent))
    reader = import_module('rotate-heritage-halls')
    fit = import_module('export-v50-academies')
    editor = import_module('trim-west-campus')
    geometry = import_module('v50-garden')
    graft = import_module('connect-heritage-gate').graft

    config = json.loads(args.configuration.read_text())
    rows = json.loads(args.map.read_text(encoding='utf-8-sig'))
    transform = fit.survey_transform()
    surfaces,routes = route_data({i:coords for i,_,coords in rows},transform,config)

    def map_polygon(points):
        return Polygon([tuple((transform@Vector((x,y,0))).xy) for x,y in points]).buffer(0)

    campus = next(map_polygon(coords) for _,kind,coords in rows if kind=='CAMPUS').buffer(.3)
    water = union_all([map_polygon(coords) for _,kind,coords in rows if kind=='WATER']).buffer(.24)
    plan = union_all(list(surfaces.values()))
    args.destination.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=args.destination) as scratch:
        temp = Path(scratch)
        bounds = prep(plan.envelope)
        ground,reserved = read_ground([args.source/p for p in (COLLIDER,ACADEMY_COLLIDER)],
                                      reader,editor,temp,bounds,protected=True)
        visual_ground,_ = read_ground([args.source/p for p in (HERITAGE,MODERN,ACADEMY)],
                                      reader,editor,temp,bounds,protected=False)
        safe = campus.difference(water).difference(reserved.buffer(.045))
        surfaces['main'] = surfaces['main'].intersection(safe)
        surfaces['walk'] = surfaces['walk'].intersection(safe).difference(surfaces['main'])
        bed = roadbed(geometry,ground,campus,config.get('roadbeds',[]))
        path_model,coverage,skipped = pave(geometry,surfaces,ground,visual_ground,bed)
        for relative in (HERITAGE,MODERN,COLLIDER):
            graph,binary = reader.read_glb((args.source/relative).read_bytes())
            remove_legacy(graph,editor,relative)
            collision = relative==COLLIDER
            result = reader.write_glb(graph,binary)
            if relative != MODERN:
                stage = activate(f'Surveyed campus roads in {relative.stem}')
                colors = None
                if not collision:
                    # Export named placeholders. Grafting points them at the
                    # original materials without copying textures.
                    for material in bpy.data.materials:
                        if material.name in SURFACES.values():
                            material.name = f'Ground sampling {material.name}'
                    colors = {key:bpy.data.materials.new(name) for key,name in SURFACES.items()}
                obj = path_model.object(stage,'校内道路 · 第31版及高德核对',colors)
                obj['source_collection'] = '11  校道、水系与地形'
                obj['layout_source'] = '第31版校内道路、高德截图和用户标注的定向图'
                if bed.faces:
                    edge = {'edge':colors['walk']} if colors else None
                    bed.object(stage,'校内道路 · 局部路基',edge)
                patch = temp/f'{relative.stem}-patch.glb'
                fit.export_scene(stage,patch,collider=collision)
                result = graft(reader,result,patch.read_bytes())
            output = args.destination/relative
            output.parent.mkdir(parents=True,exist_ok=True)
            with output.open('xb') as stream:
                stream.write(result)
    report = {'roads':routes,
              'paved_area_m2':{k:round(v,2) for k,v in coverage.items()},
              'unbuilt_area_m2':{k:round(v,2) for k,v in skipped.items()}}
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print('ROAD_BUILD_REPORT',report['paved_area_m2'],report['unbuilt_area_m2'],flush=True)


if __name__=='__main__':
    main()
