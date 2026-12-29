"""Add the mapped small pool and give the dual-pool site the gym frontage width.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
 --python complete-swimming-complex.py -- SOURCE_ASSETS OUTPUT_ASSETS SURVEY_MAP SCRIPTS
Run after the v31 survey calibration. The original large pool and entry ramp stay put.
"""

from argparse import ArgumentParser
from hashlib import sha256
from importlib import import_module
import json
from math import cos, sin, tau
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

MODERN = Path("zones/zone_02_campus_modern.glb")
COLLIDER = Path("colliders/campus_collider.glb")
FOLIAGE = Path("zones/zone_03_foliage.glb")
MAIN = 628947572
SMALL = 630760446
GYM = 628947571
NORTH_WING = 630760447
DECK_TOP = 0.364
DECK_FACE = "花岗岩 · 浅米"
SLAB_GRID = "花岗岩 · 踏步"
WATER = "泳池 · 日光水纹"
TILE = "泳道 · 瓷白"
GRASS = "校园 · 草木"
DECK = "57 主泳池 · 大小泳池共用场地"
SMALL_POOL = "57 主泳池 · 相邻小泳池"
POOL_MESH = "游泳池 · 出发台与仰泳旗"
ORIGINAL_COLLISION = "游泳池 · 池岸碰撞"
WING_MATERIALS = ("新校 · 暖灰墙", "O11 · 剧场石墨灰铝板", "运动区 · 茶灰窗玻璃")
NORTH_NAME = "57 主泳池 · 北端单层附房"
WEST_NAME = "57 主泳池 · 西侧单层附房"
LINK = "57 主泳池 · 北侧附房连接步道"

# Existing trees whose stems or crowns would pierce the two low roofs.
# Move the intact tree components onto the nearby grass verges.
TREES = {
    "Foliage_木棉_-3_0_0": ((-22.870,-7.874),(-30.65,-8.00),4.25),
    "Foliage_木麻黄_-3_0_0": ((-24.923,3.793),(-30.65,3.80),4.25),
    "Foliage_香樟_-3_0_0": ((-21.249,14.672),(-30.65,14.60),4.25),
    "Foliage_小叶榕_-3_1_0": ((-20.149,27.981),(-30.65,27.80),4.25),
    "Foliage_小叶榕_-2_1_0": ((2.058,43.541),(20.0,43.70),4.25),
    "Foliage_榕荫_-3_1_0": ((-9.705,49.295),(-9.7,58.00),4.25),
    "Foliage_香樟_-3_1_0": ((-14.920,38.606),(-27.2,39.00),4.25),
}
TREE_PITS = ((21.885, 17.370, 1.42),)
WEST_RING = tuple(map(Vector, [(-25.03,-26.2), (-25.03,26.1), (-18.53,26.1), (-18.53,-26.2)]))


def measured_site(reference, landmarks):
    map_rows = json.loads(reference.read_text(encoding="utf-8-sig"))
    project = import_module("export-v50-academies").survey_transform()
    scale = landmarks["horizontal_scale"]
    rings = {oid: [scale * (project @ Vector((east, north, 0))).to_2d()
                   for east, north in xy[:-1]]
             for oid, kind, xy in map_rows if oid in (GYM, MAIN, SMALL, NORTH_WING)}
    for key in (GYM, MAIN, SMALL, NORTH_WING):
        if len(rings.get(key, ())) != 4:
            raise ValueError(f"Unexpected v31 footprint {key}")
    big_center = sum(rings[MAIN], Vector((0, 0))) / 4
    frontage = rings[GYM][1] - rings[GYM][0]
    u = frontage.normalized()
    v = Vector((-u.y, u.x))
    local = {key: [Vector(((point-big_center).dot(u), (point-big_center).dot(v))) for point in ring]
             for key, ring in rings.items()}
    right = max(point.x for point in local[SMALL]) + 2.30
    left = right - frontage.length
    bottom = min(point.y for point in local[MAIN]) - 4.70
    top = max(point.y for point in local[MAIN]) + 4.50
    outside = [Vector((x,y)) for x,y in
               [(left,bottom),(right,bottom),(right,top),(left,top)]]
    holes = [local[MAIN], local[SMALL]]
    for x,y,radius in TREE_PITS:
        holes.append([Vector((x + radius*cos(tau*i/12),y + radius*sin(tau*i/12)))
                      for i in range(12)])
    return local, outside, holes, big_center, u, v, frontage.length


def oriented(ring):
    cross = sum(a.cross(b) for a,b in zip(ring, ring[1:] + ring[:1]))
    return ring if cross > 0 else ring[::-1]


def inside(point, ring):
    crossings = 0
    for a,b in zip(ring, ring[1:]+ring[:1]):
        if (a.y > point.y) != (b.y > point.y):
            crossings += point.x < a.x + (point.y-a.y)*(b.x-a.x)/(b.y-a.y)
    return crossings % 2 == 1


def surface(outside, holes):
    points, edges = [], []
    for ring in [outside, *holes]:
        offset = len(points)
        points.extend(ring)
        edges.extend((offset+i, offset+(i+1)%len(ring)) for i in range(len(ring)))
    vertices, _, faces, *_ = delaunay_2d_cdt(points, edges, [], 1, 1e-6, False)
    keep = []
    for f in faces:
        corners = [vertices[index] for index in f]
        center = sum(corners, Vector((0, 0))) / len(corners)
        if inside(center, outside) and not any(inside(center, h) for h in holes):
            ab, ac = corners[1]-corners[0], corners[2]-corners[0]
            if ab.cross(ac) < 0:
                f = f[::-1]
            keep.append(f)

    def area(ring):
        return abs(sum(a.cross(b) for a, b in zip(ring, ring[1:]+ring[:1]))) / 2

    expected = area(outside)-sum(area(hole) for hole in holes)
    actual = sum(area([vertices[index] for index in f]) for f in keep)
    if abs(actual-expected) > .025:
        raise ValueError(f"Swimming-site paving area changed unexpectedly: {actual} != {expected}")
    print("POOL_SITE_PAVING", round(actual,2), "m^2",len(keep),"triangles", flush=True)
    return vertices, keep


class Geometry:
    def __init__(self, center, u, v):
        self.center, self.u, self.v = center, u, v
        self.verts, self.faces, self.materials = [], [], []

    def point(self, local, z):
        pos = self.center + self.u*local.x + self.v*local.y
        return (pos.x,pos.y,z)

    def add(self, local, faces, z, material):
        offset = len(self.verts)
        self.verts.extend(self.point(p,z) for p in local)
        self.faces.extend(tuple(offset+i for i in f) for f in faces)
        self.materials.extend(material for _ in faces)

    def slab(self, local, height, material):
        self.add(oriented(local), [tuple(range(len(local)))], height, material)

    def walls(self, local, low, high, material, *, inward=False):
        ring = oriented(local)
        offset = len(self.verts)
        self.verts.extend(self.point(p,z) for z in (low,high) for p in ring)
        count = len(ring)
        for i in range(count):
            j = (i+1)%count
            f = (offset+i,offset+j,offset+count+j,offset+count+i)
            self.faces.append(f[::-1] if inward else f)
            self.materials.append(material)

    def object(self, scene, name, layout, *, physical=False):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.verts, [], self.faces)
        if not physical:
            indices = {}
            for material in dict.fromkeys(self.materials):
                indices[material] = len(mesh.materials)
                material_obj = bpy.data.materials.get(material)
                mesh.materials.append(material_obj or bpy.data.materials.new(material))
            for face, material in zip(mesh.polygons,self.materials):
                face.material_index = indices[material]
        mesh.update()
        obj = layout.new_object(scene,name,mesh)
        obj["layout_source"] = "第31版泳池定位图及用户确认的庆龄堂同宽地块"
        return obj


def deck_geometry(outside, holes, center, u, v, *, physical):
    geom = Geometry(center,u,v)
    points, faces = surface(outside, holes)
    geom.add(points, faces, DECK_TOP, DECK_FACE)
    geom.walls(outside, -.215, DECK_TOP, DECK_FACE)
    for pit in holes[2:]:
        geom.slab(pit, 0.316, GRASS)
        geom.walls(pit, 0.316, DECK_TOP, DECK_FACE, inward=True)
    if physical:
        geom.walls(holes[1], -.20, DECK_TOP, TILE, inward=True)
        geom.slab(holes[1], -.20, TILE)
    return geom


def small_pool(hole, center, u, v):
    geom = Geometry(center,u,v)
    geom.walls(hole,-.20,DECK_TOP,TILE,inward=True)
    geom.slab(hole,-.20,TILE)
    geom.slab(hole,0.22,WATER)
    return geom


def add_single_storey(scene, name, footprint, center,u,v,layout, *, physical=False):
    geom = Geometry(center,u,v)
    plan = oriented(list(footprint))
    # Both rectangles have their long direction on the first edge in roof space.
    if (plan[1]-plan[0]).length < (plan[2]-plan[1]).length:
        plan = plan[1:] + plan[:1]
    wall,roof,glass = WING_MATERIALS
    floor = DECK_TOP if name == WEST_NAME else 0.09
    wall_top = floor + 2.96
    geom.walls(plan,-.18,wall_top,wall)
    mass_center = sum(plan,Vector((0,0)))/4
    eaves = [p+0.25*(p-mass_center).normalized() for p in plan]
    ridge = [(eaves[0]+eaves[3])/2, (eaves[1]+eaves[2])/2]
    offset = len(geom.verts)
    geom.verts.extend(geom.point(p, wall_top + .12) for p in eaves)
    geom.verts.extend(geom.point(p, wall_top + .46) for p in ridge)
    for f in ((0,1,5,4),(4,5,2,3),(0,4,3),(1,2,5)):
        geom.faces.append(tuple(offset+i for i in f))
        geom.materials.append(roof)
    geom.slab(eaves,wall_top+.106,roof)
    if not physical:
        # Bands of simple windows indicate the one storey on the side facing water.
        edge = max(range(4), key=lambda i: (
            ((plan[i]+plan[(i+1)%4])/2).x if name == WEST_NAME
            else -((plan[i]+plan[(i+1)%4])/2).y))
        a,b = plan[edge],plan[(edge+1)%4]
        tangent = (b-a).normalized()
        normal = Vector((tangent.y,-tangent.x))
        width = (b-a).length
        bays = max(3,round(width/3.8))
        for k in range(bays):
            m = a+(b-a)*((k+.5)/bays)+normal*.014
            left,right = m-tangent*.72,m+tangent*.72
            offset = len(geom.verts)
            for point,z in ((left,floor+.92),(right,floor+.92),(right,floor+2.18),(left,floor+2.18)):
                geom.verts.append(geom.point(point,z))
            geom.faces.append(tuple(range(offset,offset+4)))
            geom.materials.append(glass)
    geom.object(scene,name,layout,physical=physical)


def add_north_link(scene, outside, north, center,u,v,layout, *, physical=False):
    geom = Geometry(center,u,v)
    lower = max(p.y for p in outside) - .025
    # The building's frontage runs diagonally; intersect it at each walkway side.
    south = sorted(north,key=lambda p:p.y)[:2]
    a,b = sorted(south,key=lambda p:p.x)
    north_edge = lambda x: a.y+(b.y-a.y)*(x-a.x)/(b.x-a.x)
    x0,x1 = -4.2,-.6
    geom.verts = [geom.point(Vector((x,y)),z) for x,y,z in
                  [(x0,lower,DECK_TOP),(x1,lower,DECK_TOP),
                   (x1,north_edge(x1)-.013,.09),(x0,north_edge(x0)-.013,.09)]]
    geom.faces = [(0,1,2,3)]
    geom.materials = [DECK_FACE]
    geom.object(scene,LINK,layout,physical=physical)


def move_trees(src, helpers, graft, layout, center,u,v,temp):
    doc, binary = helpers.read_glb(src.read_bytes())
    indices = {i for i in layout.nodes_in_scene(doc) if layout.source(doc,i) in TREES}
    if len(indices) != len(TREES):
        raise ValueError("Expected all measured pool-side tree batches")
    scene, objects = layout.embedded_meshes(helpers,doc,binary,indices,temp/"trees-in.glb")
    for obj in objects:
        original,target,radius = TREES[obj.get("source_object",obj.name)]
        x0,y0=original
        cx,cy=target
        root = center + u*x0 + v*y0
        delta = (u*(cx-x0) + v*(cy-y0)).to_3d()
        mesh = obj.data
        selected = {vert.index for vert in mesh.vertices if (vert.co.xy-root).length < radius}
        membership = [sum(i in selected for i in f.vertices) for f in mesh.polygons]
        changed = sum(count == len(f.vertices) for count,f in zip(membership,mesh.polygons))
        if not 100 <= changed <= 210 or any(0 < count < len(f.vertices) for count,f in zip(membership,mesh.polygons)):
            raise ValueError(f"Pool-side tree batch not isolated: {obj.name}, {changed} complete faces")
        for index in selected:
            mesh.vertices[index].co += delta
        mesh.update()
        print("POOL_SITE_TREE",obj.name,"moved",changed,"faces",flush=True)
    layout.existing_palette(scene,{m["name"] for m in doc["materials"]})
    addon=layout.export_scene(scene,temp/"trees-out.glb")
    layout.deactivate(doc,indices)
    return graft(helpers,helpers.write_glb(doc,binary),addon)


def discard_old_deck(obj,center,u,v):
    mesh = obj.data
    # The old pale granite parts and the brick/glass one-room canopy were
    # fabricated as a single group. Keep starting blocks and pool equipment.
    work = bmesh.new()
    try:
        work.from_mesh(mesh)
        selected = []
        for f in work.faces:
            name = mesh.materials[f.material_index].name
            in_canopy = all(vert.co.z>2.8 for vert in f.verts)
            if (name in (DECK_FACE,SLAB_GRID,"新校 · 赤陶砖","新校 · 湖光")
                    or (name == "汉白玉 · 栏板" and in_canopy)):
                selected.append(f)
        if len(selected)!=1242:
            raise ValueError(f"Unexpected surface and canopy count: {len(selected)}")
        bmesh.ops.delete(work, geom=selected, context="FACES_ONLY")
        work.to_mesh(mesh)
        mesh.update()
    finally:
        work.free()
    print("POOL_REPLACE",len(selected),"old slab, grout and undersized side canopy faces",flush=True)


def update_metadata(landmarks, outside, holes, center,u,v,width,north):
    pool, = [item for item in landmarks["landmarks"] if item["id"] == "main_swimming_pool"]
    pool["description"] = "第31版校园定位图的主泳池和相邻小泳池，共用池岸宽58.3米，与庆龄堂正面等宽。主池北端和西侧均有单层附房，南侧缓坡连接校内步道。"
    pool["survey"]["footprints"] = [MAIN,SMALL]
    pool["survey"]["site_width_m"] = round(width,3)
    helper = Geometry(center,u,v)
    landmarks["local_revision"]["swimming_complex"] = {
        "site_width_m": round(width,3),
        "reference_gym": GYM,
        "north_service_wing": NORTH_WING,
        "single_storey_wings": [
            {"name": label, "floors": 1, "ring_xz": [[round(x,4),round(-y,4)] for x,y,z in
            (helper.point(point,0) for point in [*ring,ring[0]])]}
            for label,ring in ((NORTH_NAME,north),(WEST_NAME,list(WEST_RING)))
        ],
        "site_frontage_axis_xz": [round(u.x,6),round(-u.y,6)],
        "site_ring_xz": [[round(x,4),round(-y,4)] for x,y,z in
                         (helper.point(point,DECK_TOP) for point in [*outside,outside[0]])],
        "smaller_pool_ring_xz": [[round(x,4),round(-y,4)] for x,y,z in
                                 (helper.point(point,0.22) for point in [*holes[1],holes[1][0]])],
    }


def main():
    parser = ArgumentParser(description=__doc__)
    for argument in ("source","destination","survey","scripts"):
        parser.add_argument(argument,type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    tool_path = Path(__file__).resolve().parent
    for folder in (tool_path,tool_path.parent,args.scripts.resolve()):
        sys.path.insert(0,str(folder))
    layout = import_module("relocate-qingling-square")
    helpers = import_module("rotate-heritage-halls")
    graft = import_module("connect-heritage-gate").graft
    metadata = json.loads((args.source/"landmarks.json").read_text(encoding="utf-8"))
    rings,outside,holes,center,u,v,width = measured_site(args.survey,metadata)
    north=rings[NORTH_WING]
    update_metadata(metadata,outside,holes,center,u,v,width,north)

    with TemporaryDirectory(dir=args.destination.parent) as handle:
        temp = Path(handle)
        doc, binary = helpers.read_glb((args.source/MODERN).read_bytes())
        index, = [i for i in layout.nodes_in_scene(doc) if layout.source(doc,i) == POOL_MESH]
        scene, (main_pool,) = layout.embedded_meshes(helpers,doc,binary,{index},temp/"pool-in.glb")
        discard_old_deck(main_pool,center,u,v)
        names = {entry["name"] for entry in doc["materials"]}
        layout.existing_palette(scene,names,(DECK_FACE,GRASS,TILE,WATER,*WING_MATERIALS))
        deck_geometry(outside,holes,center,u,v,physical=False).object(scene,DECK,layout)
        small_pool(holes[1],center,u,v).object(scene,SMALL_POOL,layout)
        add_single_storey(scene,NORTH_NAME,north,center,u,v,layout)
        add_single_storey(scene,WEST_NAME,WEST_RING,center,u,v,layout)
        add_north_link(scene,outside,north,center,u,v,layout)
        replacement = layout.export_scene(scene,temp/"pool-out.glb")
        layout.deactivate(doc,{index})
        modern = graft(helpers,helpers.write_glb(doc,binary),replacement)

        physical = bpy.data.scenes.new("Swimming complex collision")
        deck_geometry(outside,holes,center,u,v,physical=True).object(physical,DECK,layout,physical=True)
        add_single_storey(physical,NORTH_NAME,north,center,u,v,layout,physical=True)
        add_single_storey(physical,WEST_NAME,WEST_RING,center,u,v,layout,physical=True)
        add_north_link(physical,outside,north,center,u,v,layout,physical=True)
        addition = layout.export_scene(physical,temp/"precise-collision.glb",physical=True)
        doc, binary = helpers.read_glb((args.source/COLLIDER).read_bytes())
        index, = [i for i in layout.nodes_in_scene(doc) if layout.source(doc,i) == ORIGINAL_COLLISION]
        layout.deactivate(doc,{index})
        collider = graft(helpers,helpers.write_glb(doc,binary),addition)

        foliage=move_trees(args.source/FOLIAGE,helpers,graft,layout,center,u,v,temp)
        for path, content in ((MODERN,modern),(COLLIDER,collider),(FOLIAGE,foliage)):
            out = args.destination/path
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("xb") as stream:
                stream.write(content)
            stats = metadata["export_stats"].get(path.name)
            if stats is not None:
                stats.update(bytes=len(content),size_mb=round(len(content)/1048576,3),
                             size_mb_decimal=round(len(content)/1000000,3),sha256=sha256(content).hexdigest())
        with (args.destination/"landmarks.json").open("x",encoding="utf-8") as stream:
            json.dump(metadata,stream,ensure_ascii=False,indent=2)
            stream.write("\n")
    print("POOL_SITE_WIDTH",round(width,5),"m",flush=True)


if __name__ == "__main__":
    main()
