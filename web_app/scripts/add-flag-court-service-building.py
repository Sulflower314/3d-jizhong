"""Add the single-floor equipment and toilet building indicated beside the flag courts."""

from argparse import ArgumentParser
from importlib import import_module
import json
from math import ceil
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Matrix, Vector
from shapely.geometry import Polygon, box


VISUAL = Path("zones/academies_v50.glb")
PHYSICAL = Path("colliders/academies_v50_collider.glb")
VISUAL_GROUND = "西北校区 · 按图地形和心境湖岸"
PHYSICAL_GROUND = "西北校区 · 山坡道路和场地碰撞"
NAME = "升旗台篮球场 · 器材室与卫生间"
LANDMARK = "flag_court_service_building"
FLOOR = 10.85
COURT = 4.395
APRON = 6.10
STAIR_END = 16.60
STAIR_WIDTH = 2.24
STAIR_CENTER = 1.25
STEPS_PER_FLIGHT = 18
LANDING = 1.20
PALETTE = {
    "brick": "新科学馆 · 红砖",
    "line": "新科学馆 · 米白横带与檐底",
    "stone": "新科学馆 · 浅灰石基",
    "pave": "新科学馆 · 花岗岩坡道",
    "roof": "新科学馆 · 绿色琉璃坡屋面",
    "tiles": "新科学馆 · 琉璃瓦陇",
    "ridge": "新科学馆 · 深绿正脊",
    "metal": "新科学馆 · 深色窗框与百叶",
    "glass": "新科学馆 · 深蓝灰玻璃",
}


def arguments():
    parser = ArgumentParser(description=__doc__)
    for name in ("assets", "output", "site", "scripts"):
        parser.add_argument(name, type=Path)
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1:])


def to_xz(point):
    return [round(float(point.x), 5), round(float(-point.y), 5)]


def to_three(point):
    return [round(float(point.x), 5), round(float(point.z), 5), round(float(-point.y), 5)]


def block(mesh, frame, x0, x1, y0, y1, z0, z1, material):
    ring = frame.rect((x0+x1)/2, (y0+y1)/2, x1-x0, y1-y0)
    mesh.prism(ring, z0, z1, material)


def slab_shapes(frame, length, width):
    pad_front = APRON+.027
    pad = frame.rect(0, (pad_front-(width/2+.60))/2, length+1.4, pad_front+width/2+.60)
    steps = frame.rect(STAIR_CENTER, (APRON+STAIR_END)/2,
                       STAIR_WIDTH+.22, STAIR_END-APRON+.03)
    return pad, steps


def add_structure(geometry, frame, length, width, visible):
    structure, details = geometry.Mesh(), geometry.Mesh()
    lx, wy = length/2, width/2
    pad, _ = slab_shapes(frame, length, width)
    structure.prism(pad, 8.64, FLOOR, "pave")
    plinth, eaves, ridge = FLOOR+.28, FLOOR+3.20, FLOOR+4.29
    front = (wy-.235, wy)
    block(structure, frame, -lx, lx, -wy, wy, FLOOR, plinth, "stone")
    block(structure, frame, -lx, lx, -wy, -wy+.235, plinth, eaves, "brick")
    for endpoint, direction in ((-lx, 1), (lx, -1)):
        a,b = sorted((endpoint, endpoint+.235*direction))
        block(structure, frame, a,b,-wy+.235, wy-.235, plinth,eaves,"brick")
        gable = [frame.point(endpoint, position, level)
                 for position, level in ((-wy,eaves),(wy,eaves),(0,ridge))]
        structure.face(gable[::-1] if endpoint<0 else gable,"brick")

    openings = [(-9.4, 2.60, "器材室"), (STAIR_CENTER, 1.62, "卫生间"), (9.8, 1.62, "卫生间")]
    cursor = -lx
    for x, width, room in openings:
        left, right = x-width/2, x+width/2
        block(structure, frame, cursor,left,*front,plinth,eaves,"brick")
        block(structure, frame, left,right,*front,FLOOR+2.29,eaves,"brick")
        block(structure, frame, left,right,wy-.14,wy-.08,FLOOR+.07,FLOOR+2.29,"metal")
        if visible:
            block(details, frame, left-.06,left+.10,wy-.05,wy+.05,FLOOR+.07,FLOOR+2.31,"line")
            block(details, frame, right-.10,right+.06,wy-.05,wy+.05,FLOOR+.07,FLOOR+2.31,"line")
            block(details, frame, left,right,wy-.06,wy+.06,FLOOR+2.21,FLOOR+2.36,"line")
            block(details, frame, x-.018,x+.018,wy-.10,wy-.07,FLOOR+.1,FLOOR+2.22,"stone")
            for k in range(6):
                alt = FLOOR + 1.75 + .061*k
                block(details, frame, left+.19,right-.19,wy-.079,wy-.05,alt,alt+.025,"glass")
            for side in (-1,1):
                handle = x+side*.115
                block(details, frame, handle-.022,handle+.022,wy-.07,wy-.018,FLOOR+1.0,FLOOR+1.12,"line")
        cursor = right
    block(structure, frame, cursor,lx,*front,plinth,eaves,"brick")

    overhang=.42
    for side in (-1,1):
        roof_points = [frame.point(x,y,h) for x,y,h in [
            (-lx-overhang,0,ridge),(lx+overhang,0,ridge),
            (lx+overhang,side*(wy+overhang),eaves),(-lx-overhang,side*(wy+overhang),eaves)]]
        if (roof_points[1]-roof_points[0]).cross(roof_points[2]-roof_points[0]).z<0:
            roof_points.reverse()
        structure.face(roof_points, "roof")
        if visible:
            edge = side*(wy+overhang)
            y0,y1 = sorted((edge-.065*side,edge+.045*side))
            block(details, frame, -lx-overhang,lx+overhang,y0,y1,eaves-.10,eaves+.02,"line")
            count = ceil((length+2*overhang)/.36)
            for i in range(count):
                x = -lx-overhang+.065+i*(length+2*overhang-.13)/(count-1)
                geometry.tube(details,frame.point(x,0,ridge+.025),
                              frame.point(x,edge,eaves+.025),.037,"tiles",5)
    if visible:
        geometry.tube(details,frame.point(-lx-.45,0,ridge+.052),
                      frame.point(lx+.45,0,ridge+.052),.077,"ridge",7)
        for x in (-12,-5,4.25,12.25):
            block(details, frame, x-.70,x+.70,-wy-.029,-wy-.016,FLOOR+1.87,FLOOR+2.33,"metal")
            block(details, frame, x-.63,x+.63,-wy-.033,-wy-.031,FLOOR+1.93,FLOOR+2.26,"glass")
    return structure, details, openings


def front_stair(geometry, frame, decorative):
    stairs, rails = geometry.Mesh(), geometry.Mesh()
    steps = 2*STEPS_PER_FLIGHT
    depth = (STAIR_END-APRON-LANDING)/steps
    rise = (FLOOR-COURT)/steps
    left,right=STAIR_CENTER-STAIR_WIDTH/2,STAIR_CENTER+STAIR_WIDTH/2
    place = APRON
    level = FLOOR
    trace = [(place,level)]
    for index in range(steps):
        level -= rise
        block(stairs, frame, left-.11,right+.11,place-.016,place+depth+.016,COURT-.16,level,"pave")
        place += depth
        if index == STEPS_PER_FLIGHT-1:
            trace.append((place,level))
            block(stairs, frame, left-.11,right+.11,place-.016,place+LANDING+.016,COURT-.16,level,"pave")
            place += LANDING
            trace.append((place,level))
    trace.append((place,level))
    for x in (left-.045,right+.045):
        for (a,h0),(b,h1) in zip(trace,trace[1:]):
            bottom,top = frame.point(x,a,h0+.96),frame.point(x,b,h1+.96)
            geometry.tube(rails, bottom,top,.043 if decorative else .082,"metal",8)
            posts=ceil((b-a)/1.17)
            for i in range(posts+1):
                center = bottom.lerp(top,i/posts)
                geometry.tube(rails,center,center-Vector((0,0,.99)),.042 if decorative else .07,"metal",7)
    return stairs, rails


def make_sign(scene, frame, x, text, width_wall, palette):
    name = NAME + " · " + text + f" {int(x)}"
    font_path = Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf")
    if not font_path.is_file():
        return
    data = bpy.data.curves.new(name, "FONT")
    data.font = bpy.data.fonts.load(str(font_path), check_existing=True)
    data.body, data.align_x, data.align_y = text, "CENTER", "CENTER"
    data.size = .255
    data.extrude = .004
    data.materials.append(palette["line"])
    plaque = bpy.data.objects.new(name, data)
    scene.collection.objects.link(plaque)
    surface = frame.point(x,width_wall/2+.065,FLOOR+2.64)
    right, front = -frame.right, frame.front
    transform = Matrix(((right.x,0,front.x),(right.y,0,front.y),(0,1,0))).to_4x4()
    transform.translation = surface
    plaque.matrix_world = transform
    plaque["source_object"] = name
    bpy.ops.object.select_all(action="DESELECT")
    plaque.select_set(True)
    bpy.context.view_layer.objects.active = plaque
    bpy.ops.object.convert(target="MESH")


def alter_asset(scene_path, helpers, clip, geometry, exporter, graft, frame, length, width, temp, collision):
    document, binary = helpers.read_glb(scene_path.read_bytes())
    clip.prune_inactive_nodes(document)
    expected = PHYSICAL_GROUND if collision else VISUAL_GROUND
    access = clip.scene_nodes(document)
    target, = [name for name,(i,_) in access.items()
               if document["nodes"][i].get("extras",{}).get("source_object",name) == expected]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    active_glb = temp / "service-in.glb"
    active_glb.write_bytes(helpers.write_glb(document,binary))
    bpy.ops.import_scene.gltf(filepath=str(active_glb))
    bpy.context.view_layer.update()
    previous = bpy.data.objects[target]
    pad, steps = slab_shapes(frame,length,width)
    removal = Polygon(pad).union(Polygon(steps)).buffer(.012)
    region = box(-2500,-2500,2500,2500).difference(removal)
    changed_ground = clip.trim_surface(previous, region)
    assert changed_ground.polygons and len(changed_ground.polygons) != len(previous.data.polygons)
    ref_materials = [material.name for material in changed_ground.materials]
    for obj in tuple(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for item in tuple(bpy.data.materials):
        if item.users:
            item.name = "Old " + item.name
        else:
            bpy.data.materials.remove(item)
    replacement = bpy.data.objects.new(expected,changed_ground)
    replacement["source_object"] = expected
    scene.collection.objects.link(replacement)
    palette = None if collision else {key:bpy.data.materials.new(name) for key,name in PALETTE.items()}
    if not collision:
        for index, name in enumerate(ref_materials):
            changed_ground.materials[index] = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    structure, details, openings = add_structure(geometry,frame,length,width,not collision)
    stairs, rails = front_stair(geometry,frame,not collision)
    parts = [(structure, "楼体和场坪"),(stairs, "球场边石阶"),(rails, "楼梯扶手")]
    if not collision:
        parts.append((details,"门窗及屋瓦"))
    for mesh, caption in parts:
        label = NAME + " · " + caption
        item = mesh.object(scene,label,palette)
        item["source_collection"] = "13  北区 · 教学与生活区"
        item["layout_source"] = "用户手绘红框 · 第31版底图配准"
    if not collision:
        for x, _, label in openings:
            plaque_mesh = geometry.Mesh()
            block(plaque_mesh,frame,x-.43,x+.43,width/2+.005,width/2+.054,
                  FLOOR+2.48,FLOOR+2.80,"metal")
            plaque_mesh.object(scene,NAME+f" · 标牌 {int(x)}",palette)
            make_sign(scene,frame,x,label,width,palette)
    supplement = temp / ("service-collider.glb" if collision else "service-visible.glb")
    exporter.export_scene(scene,supplement,collider=collision)
    clip.drop_node(document,(access[target]))
    clip.prune_inactive_nodes(document)
    # The ground name is the same, but all existing meshes outside the work
    # polygon stay in the parent GLB with their original geometry and materials.
    packed = graft(helpers,helpers.write_glb(document,binary),supplement.read_bytes())
    print("SERVICE_ASSET",scene_path.name,"new ground triangles",len(changed_ground.polygons),flush=True)
    return packed


def integrate_metadata(document,frame,length,width):
    if any(item["id"] == LANDMARK for item in document["landmarks"]):
        raise ValueError("The service building is already in the candidate")
    current = frame.point(0,0,FLOOR+1.43)
    item = {
        "id":LANDMARK,
        "name":"升旗台球场器材室与卫生间",
        "category":"sports",
        "zone":"zone_02_campus_modern",
        "zone_asset":"assets/zones/academies_v50.glb",
        "position":to_three(current),
        "walk_pos":to_three(frame.point(STAIR_CENTER,5.3,FLOOR)),
        "camera_pos":to_three(frame.point(23,22,FLOOR+21)),
        "camera_target":to_three(current),
        "description":"升旗台篮球场东北侧的单层配套用房。临球场设器材室与卫生间，前坪经两段石阶连接球场边。",
        "survey":{"match":"用户手绘红框","map_version":31},
    }
    document["landmarks"].append(item)
    document["local_revision"]["flag_court_service"] = {
        "outline_xz": [to_xz(c) for c in frame.rect(0,0,length,width)],
        "floor_height_m":FLOOR,"length_m":length,"width_m":width,
    }


def main():
    args=arguments()
    sys.path.insert(0,str(args.scripts.resolve()))
    helpers=import_module("rotate-heritage-halls")
    geometry=import_module("v50-garden")
    exporter=import_module("export-v50-academies")
    graft=import_module("connect-heritage-gate").graft
    clip=import_module("clip-campus-boundary")
    site=json.loads(args.site.read_text(encoding="utf-8"))
    origin=site["position_xz_m"]
    front=site["court_front_xz"]
    frame=geometry.Frame(Vector((origin[0],-origin[1])),Vector((front[0],-front[1])))
    length,width = site["length_m"],site["width_m"]
    if abs(frame.right.dot(Vector((site["parallel_axis_xz"][0],-site["parallel_axis_xz"][1])))) < .999:
        raise ValueError("The service building is not parallel to the court")
    metadata=json.loads((args.assets/"landmarks.json").read_text(encoding="utf-8"))
    integrate_metadata(metadata,frame,length,width)
    args.output.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=args.output) as scratch:
        for relative,collision in ((VISUAL,False),(PHYSICAL,True)):
            patched = alter_asset(args.assets/relative,helpers,clip,geometry,exporter,graft,
                                  frame,length,width,Path(scratch),collision)
            dest=args.output/relative
            dest.parent.mkdir(exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(patched)
            clip.update_stats(metadata["export_stats"],relative.name,patched,helpers.read_glb(patched)[0])
    clip.write_json(args.output/"landmarks.json",metadata)
    print("SERVICE",to_three(frame.point(0,0,FLOOR)),length,width,flush=True)


if __name__ == "__main__":
    main()
