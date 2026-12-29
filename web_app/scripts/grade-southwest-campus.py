"""Build southwest survey relief against the already-calibrated visible/physical GLBs.

blender -b --factory-startup --disable-autoexec --python-use-system-env \
  --python-exit-code 1 --python 补齐西南红线山坡.py -- \
  SOURCE_ASSETS OUTPUT_ASSETS MEASURED_MAP_JSON RED_LINE_JSON SCALED_ROADS_JSON APP_SCRIPTS
"""

from argparse import ArgumentParser
from collections import Counter
from importlib import import_module
import json
from math import ceil, floor
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from shapely import constrained_delaunay_triangles, prepare
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import nearest_points, split, unary_union


SPACING_M = 2.0
GROUND_PLANE_NAMES = {
    "校园轮廓 · 近似边界",
    "西北校区 · 山坡道路和场地碰撞",
    "14–61 第三饭堂及男生三区 · 山坡碰撞",
    "16–14 文科楼至第三饭堂 · 渐进山坡",
    "12–16 高三文理教学区 · 场坪和步道碰撞",
}
LINK_MESHES = {
    "O6 · 下层步道", "O6 · 坡脚林荫步道", "O6 · 山地球场步道", "O6 · 球场连接廊",
}
PROTECTED_SHAPES = {
    "ARTS", "BUILDING", "CANTEEN", "COURTS", "DORM", "HILL", "LOWER",
    "MUSEUM", "NEW", "PLAZA", "SCI_NEW", "SOCCER", "SPORT", "TENNIS",
    "UPPER", "WATER", "YEAR1", "YEAR2",
}
TERRAIN_COLORS = {
    "regular": ("西北地形草地", (.165,.244,.106)),
    "hill": ("高岸坡面", (.135,.194,.084)),
    "soil": ("山坡灰褐土", (.225,.205,.146)),
}
VISUAL_ASSET = Path("zones/academies_v50.glb")
PHYS_ASSET = Path("colliders/academies_v50_collider.glb")
VISUAL_NAME = "西南校区 · 红线等高坡地"
PHYS_NAME = "西南校区 · 红线等高坡地碰撞"


def source(obj):
    return obj.get("source_object", obj.name)


def load_json(path, encoding="utf-8"):
    return json.loads(path.read_text(encoding=encoding))


def parse_arguments():
    parser = ArgumentParser(description=__doc__)
    for name in ("assets", "output", "map", "red_line", "roads", "scripts"):
        parser.add_argument(name, type=Path)
    return parser.parse_args(sys.argv[sys.argv.index("--")+1:])


def to_survey_metres(landmarks, x, y):
    north_x, north_z = landmarks["world_bounds"]["north_direction"]
    east = x * (-north_z) - y * north_x
    north = x * north_x - y * north_z
    scale = landmarks["horizontal_scale"] * landmarks["map31_web_update"]["scale"]
    return east / scale + 31., north / scale + 170.4


def to_plan_metres(landmarks, east, north):
    north_x, north_z = landmarks["world_bounds"]["north_direction"]
    scale = landmarks["horizontal_scale"] * landmarks["map31_web_update"]["scale"]
    x = (east - 31.) * (-north_z) + (north - 170.4) * north_x
    y = -(east - 31.) * north_x - (north - 170.4) * north_z
    return x * scale, y * scale


def hill_region(landmarks, trace):
    campus = Polygon([(x,-z) for x,z in landmarks["world_bounds"]["campus_outline"]])
    ends = []
    for coordinate in (trace[0],trace[-1]):
        point = Point(coordinate)
        nearest = nearest_points(point, campus.boundary)[1]
        distance = point.distance(nearest)
        if distance < .001:
            raise ValueError("An endpoint already touches the boundary and requires an outward normal")
        ends.append((nearest.x+(nearest.x-point.x)*6./distance,
                     nearest.y+(nearest.y-point.y)*6./distance))
    line = LineString([ends[0], *trace, ends[1]])
    parts = split(campus,line).geoms
    if len(parts) != 2:
        raise ValueError("The surveyed campus is not separated into two sides by the red line")
    region, = (part for part in parts if part.covers(Point(-414.,334.)))
    return region, line


def line_buffer(waypoints, radius):
    return LineString(waypoints).buffer(radius, cap_style="round", join_style="round")


def map_guards(landmarks, args, region):
    road_zones = []
    for route in load_json(args.roads)["roads"].values():
        footprint = line_buffer(route["points"], route["width_m"]/2+1.05)
        if region.intersects(footprint):
            road_zones.append(footprint)
    for item in landmarks["landmarks"]:
        for route_type in ("slope_route","stair_route"):
            route = item.get(route_type, {}).get("route")
            if not isinstance(route,list) or not route or not isinstance(route[0],list):
                continue
            footprint = line_buffer([(x,-z) for x,_,z in route], 3.15 if route_type=="slope_route" else 2.15)
            if region.intersects(footprint):
                road_zones.append(footprint)
    pads = []
    for key, kind, coords in load_json(args.map, "utf-8-sig"):
        path = [to_plan_metres(landmarks, x,y) for x,y in coords]
        if kind in PROTECTED_SHAPES and len(path) >= 4:
            ring = Polygon(path).buffer(1.15)
            if region.intersects(ring):
                pads.append(ring)
        elif key in {628947538,628947521,628947537,1178248749,1315522581,1315522576}:
            corridor = line_buffer(path, 2.9 if key != 1178248749 else 2.5)
            if region.intersects(corridor):
                road_zones.append(corridor)
    # Treads and the lower exit plaza remain usable at their established elevations.
    road_zones.append(box(-369.,344.,-332.,361.2))
    return road_zones, pads


def terrain_sources(root, region):
    terrain, guards = [], []
    for path in (Path("colliders/campus_collider.glb"),PHYS_ASSET):
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(root/path))
        bpy.context.view_layer.update()
        for obj in set(bpy.data.objects)-before:
            label = source(obj)
            if obj.type != "MESH" or label not in GROUND_PLANE_NAMES | LINK_MESHES:
                continue
            vertices = [obj.matrix_world @ vertex.co for vertex in obj.data.vertices]
            x,y,_ = zip(*vertices)
            envelope = box(min(x), min(y), max(x), max(y))
            if not envelope.intersects(region):
                continue
            if label in GROUND_PLANE_NAMES:
                terrain.append((envelope.bounds,BVHTree.FromPolygons(vertices,[tuple(face.vertices) for face in obj.data.polygons])))
            else:
                for face in obj.data.polygons:
                    pad = Polygon([(vertices[i].x,vertices[i].y) for i in face.vertices]).buffer(.74)
                    if pad.area > .015 and pad.intersects(region):
                        guards.append(pad)
    return terrain, guards


def terrain_at(terrain, x,y):
    top = -.18
    for (xmin,ymin,xmax,ymax), tree in terrain:
        if xmin <= x <= xmax and ymin <= y <= ymax:
            result = tree.ray_cast(Vector((x,y,110.)),Vector((0.,0.,-1.)),130.)[0]
            if result is not None:
                top = max(result.z,top)
    return top


def smooth(value):
    value = max(0.,min(value,1.))
    return value*value*(3-2*value)


class Grade:
    def __init__(self, landmarks, dem, line, blocked, terrain):
        self.landmarks = landmarks
        self.dem = dem
        self.line = line
        self.blocked = blocked
        self.terrain = terrain
        self.cache = {}
        # DEM is in absolute elevations. The central 46 lake surface is the
        # local projection datum, while the confirmed canteen terrace is kept.
        self.datum = dem.elevation(-221.7,128.0)

    def __call__(self, x,y):
        key = (round(x,6),round(y,6))
        if key not in self.cache:
            point = Point(key)
            current = terrain_at(self.terrain, *key)
            absolute = self.dem.elevation(*to_survey_metres(self.landmarks, *key))
            desired = max(current, .76*(absolute-self.datum))
            # Approach the west side's rising contour without covering routes,
            # foundations or ball courts.
            west = self.line.distance(point)
            guard = self.blocked.distance(point)
            addition = min(
                14.5,
                (desired-current)*smooth(west/20.)*smooth(guard/12.),
                west*.54,
                guard*.50,
            )
            self.cache[key] = current, current+max(0.,addition)
        return self.cache[key]


def polygons(shape):
    if shape.geom_type == "Polygon":
        if not shape.is_empty:
            yield shape
    elif hasattr(shape,"geoms"):
        for section in shape.geoms:
            yield from polygons(section)


def build_faces(region, outline, grade):
    points,faces,colors = [],[],[]
    used = {}

    def vertex(x,y):
        x,y = round(x,5),round(y,5)
        key = (x,y)
        if key not in used:
            used[key] = len(points)
            points.append((x,y,grade(x,y)[1]))
        return used[key]

    x0,y0,x1,y1 = region.bounds
    steps_x=range(floor(x0/SPACING_M),ceil(x1/SPACING_M))
    steps_y=range(floor(y0/SPACING_M),ceil(y1/SPACING_M))
    prepare(region)
    for iy in steps_y:
        y=iy*SPACING_M
        for ix in steps_x:
            x=ix*SPACING_M
            tile=box(x,y,x+SPACING_M,y+SPACING_M)
            if not region.intersects(tile):
                continue
            if region.covers(tile):
                parts=[((x,y),(x+SPACING_M,y),(x+SPACING_M,y+SPACING_M)),
                       ((x,y),(x+SPACING_M,y+SPACING_M),(x,y+SPACING_M))]
            else:
                patch=tile.intersection(region)
                parts=[list(triangle.exterior.coords)[:-1] for shape in polygons(patch)
                       for triangle in constrained_delaunay_triangles(shape).geoms if triangle.area > 1e-7]
            for coordinates in parts:
                additions = [z - base for base,z in (grade(*point) for point in coordinates)]
                if max(additions) < .025:
                    continue
                tri = tuple(vertex(*point) for point in coordinates)
                if len(set(tri)) != 3:
                    continue
                a,b,c = (Vector(points[index]) for index in tri)
                normal = (b-a).cross(c-a)
                if normal.z < 0:
                    tri = tri[::-1]
                if normal.length < .000001:
                    continue
                color = "soil" if abs(normal.normalized().z)<.61 else ("hill" if min(a.z,b.z,c.z)>8. else "regular")
                faces.append(tri)
                colors.append(color)

    # Where the new hillside meets the exact campus cut, close its exposed soil
    # down to the original terrain. Internal road and yard edges taper to ground.
    edge_use=Counter(tuple(sorted((a,b))) for f in faces for a,b in zip(f, f[1:]+f[:1]))
    for (i,j),count in edge_use.items():
        if count!=1:
            continue
        a,b=points[i],points[j]
        segment=LineString((a[:2],b[:2]))
        if not outline.buffer(.008).covers(segment):
            continue
        aa,bb = [(p[0],p[1],grade(*p[:2])[0]-.03) for p in (a,b)]
        if max(a[2]-aa[2],b[2]-bb[2])<.12:
            continue
        outer_a=len(points)
        points.extend((aa,bb))
        faces.append((i,outer_a,outer_a+1,j))
        colors.append("soil")
    return points,faces,colors


def make_materials():
    result={}
    for role,(name,color) in TERRAIN_COLORS.items():
        if name in bpy.data.materials:
            bpy.data.materials[name].name=f'Reference {name}'
        mat=bpy.data.materials.new(name)
        mat.diffuse_color=(*color,1.)
        mat.use_nodes=True
        shader=mat.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = (*color,1.)
        shader.inputs['Roughness'].default_value = .93
        result[role]=mat
    return result


def export(path, name, points, faces, colors, materials):
    scene=bpy.data.scenes.new(name)
    bpy.context.window.scene=scene
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(points,[],faces)
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    obj["source_object"]=name
    obj["source_collection"]="11  校道、水系与地形"
    obj["layout_source"]="用户红线与第31版校园轮廓配准，约30米XYZ高程资料校核"
    if materials:
        keys=list(materials)
        for item in materials.values():
            mesh.materials.append(item)
        for face,key in zip(mesh.polygons,colors):
            face.material_index=keys.index(key)
            face.use_smooth=len(face.vertices)==3
    bpy.ops.export_scene.gltf(
        filepath=str(path),use_active_scene=True,export_extras=True,
        export_animations=False,export_materials="EXPORT" if materials else "NONE",
        export_draco_mesh_compression_enable=True,export_draco_position_quantization=18,
    )


def main():
    args=parse_arguments()
    sys.path.insert(0,str(args.scripts))
    upper=import_module("v50-upper-terrain")
    helpers=import_module("rotate-heritage-halls")
    apply=import_module("connect-heritage-gate").graft
    args.output.mkdir(exist_ok=False)
    landmarks=load_json(args.assets/"landmarks.json")
    trace=load_json(args.red_line)["blender_xy_m"]
    region,line=hill_region(landmarks,trace)
    dem=upper.HeightGrid(args.map.parent.parent/"地形"/"XYZ.csv",None)
    ground,linked_routes=terrain_sources(args.assets,region)
    walking,pads=map_guards(landmarks,args,region)
    blocked=unary_union([*walking,*pads,*linked_routes])
    grade=Grade(landmarks,dem,line,blocked,ground)
    area=region.difference(blocked)
    points,faces,colors=build_faces(area,region.boundary.difference(line.buffer(.02)),grade)
    print(f"SURVEY_HILL area={region.area:.2f} candidate_area={area.area:.2f} metres datum={grade.datum:.2f} vertices={len(points)} faces={len(faces)}",flush=True)
    for coords in ((-335.,329),(-336.,310),(-346.,288),(-360.,266),(-372.,254),
                   (-306.,539),(-301.,588),(-288.,630),(-405.6,321.9),(-276.5,322.2)):
        point=Point(coords)
        print("PROFILE",coords,region.covers(point),blocked.covers(point),tuple(round(v,3) for v in grade(*coords)),flush=True)
    for asset, name, mat in ((VISUAL_ASSET,VISUAL_NAME,make_materials()),(PHYS_ASSET,PHYS_NAME,None)):
        addon=args.output/(name+".glb")
        export(addon,name,points,faces,colors,mat)
        destination=args.output/asset
        destination.parent.mkdir(exist_ok=True)
        destination.write_bytes(apply(helpers,(args.assets/asset).read_bytes(),addon.read_bytes()))
    output= {
        "boundary_area_m2":round(region.area,3),
        "grid_spacing_m":SPACING_M,
        "dem_datum_m":round(grade.datum,3),
        "supplement_faces":len(faces),
        "protected_plan_area_m2":round(region.intersection(blocked).area,3),
        "world_xy": list(region.exterior.coords),
        "samples_m": [{ "x":x, "y":y, "existing":h, "raised":z } for (x,y),(h,z) in grade.cache.items() if z-h>.05],
    }
    (args.output/"西南坡补坡记录.json").write_text(json.dumps(output,ensure_ascii=False)+"\n")


if __name__=="__main__":
    main()
