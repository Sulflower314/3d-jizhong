"""Rebuild the photographed Qingling Hall front in the calibrated gym shell.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
 --python refine-qingling-gym-facade.py -- SOURCE_ASSETS OUTPUT_ASSETS SCRIPTS
"""

from argparse import ArgumentParser
from hashlib import sha256
from importlib import import_module
import json
from math import cos, radians, sin
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils import Matrix, Vector

MODERN = Path("zones/zone_02_campus_modern.glb")
COLLIDER = Path("colliders/campus_collider.glb")
OLD = "O6 · 宋庆龄体育馆（庆龄堂）"
FACADE = "33 庆龄堂 · 朝广场正立面"
STAIRCASE = "33 庆龄堂 · 正门三道石阶"
BRICK = "O6 · 砖红"
STONE = "O6 · 米白"
EAVE = "O6 · 浅青绿"
SHADE = "O6 · 铁青"
GLASS = "运动区 · 茶灰窗玻璃"
BLUE_GLASS = "O6 · 灰蓝玻璃"
TREAD = "O5 · 花岗岩 · 浅灰"
RISER = "O6 · 基石"
LIGHT = "花岗岩 · 浅米"
APRON = "运动区 · 浅灰铺地"
BOARD = "新校 · 赭石"
SIGN = "运动区 · 乳白瓦当"
STEP_COUNT = 18
STEP_WIDTH = 43.8
LANDING_START = 25.0
LANDING_END = 29.65
TOP_HEIGHT = 2.79
STEP_DEPTH = .48
GROUND_ON_APPROACH = -.03
ANGLE = radians(1.51)


class Frame:
    def __init__(self, center):
        self.center = Vector(center)
        self.U = Vector((cos(ANGLE),sin(ANGLE)))
        self.V = Vector((-sin(ANGLE),cos(ANGLE)))

    def xy(self,u,v):
        return self.center + u*self.U + v*self.V

    def point(self,u,v,z):
        return (*self.xy(u,v), z)

    def local(self,point):
        d = point.xy-self.center
        return (d.dot(self.U), d.dot(self.V), point.z)


class Mesh:
    def __init__(self,frame):
        self.frame=frame
        self.vertices=[]
        self.faces=[]
        self.materials=[]

    def face(self, corners, material):
        start=len(self.vertices)
        self.vertices.extend(self.frame.point(*point) for point in corners)
        self.faces.append(tuple(range(start,start+len(corners))))
        self.materials.append(material)

    def loft(self, path, material):
        a,b=path
        self.face(a[::-1],material)
        self.face(b,material)
        for i in range(4):
            j=(i+1)%4
            self.face((a[i],a[j],b[j],b[i]),material)

    def box(self,u0,u1,v0,v1,z0,z1,material):
        rings=[[(u0,v0,z),(u1,v0,z),(u1,v1,z),(u0,v1,z)] for z in (z0,z1)]
        self.loft(rings,material)

    def ramp(self,u0,u1,v0,v1,z0,z1,thickness,material):
        rings=[
            [(u0,v0,z0-t),(u1,v0,z1-t),(u1,v1,z1-t),(u0,v1,z0-t)]
            for t in (thickness,0.0)
        ]
        self.loft(rings,material)

    def object(self,scene,name,layout,*,physical=False):
        geometry=bpy.data.meshes.new(name)
        geometry.from_pydata(self.vertices,[],self.faces)
        if not physical:
            slots={}
            for name_in_palette in dict.fromkeys(self.materials):
                slots[name_in_palette] = len(geometry.materials)
                geometry.materials.append(bpy.data.materials.get(name_in_palette) or
                                          bpy.data.materials.new(name_in_palette))
            for f,mat in zip(geometry.polygons,self.materials):
                f.material_index=slots[mat]
        geometry.update()
        obj=layout.new_object(scene,name,geometry)
        obj["layout_source"]="用户提供的庆龄堂前广场视角实拍"
        return obj


def prune_generic_front(obj,frame):
    source = obj.data
    mesh=bmesh.new()
    try:
        mesh.from_mesh(source)
        def from_front(v):
            u,w,z=frame.local(v.co)
            return u > 24.35 and abs(w) < 29.57 and z < 14.745
        obsolete=[f for f in mesh.faces if all(from_front(v) for v in f.verts)]
        if not obsolete:
            raise ValueError(f"No generic front bays were found in {obj.name}")
        bmesh.ops.delete(mesh,geom=obsolete,context="FACES_ONLY")
        mesh.to_mesh(source)
        source.update()
        print("GYM_FRONT_REMOVE",obj.get("source_object",obj.name),len(obsolete),flush=True)
    finally:
        mesh.free()


def geometry_stairs(frame, *,physical):
    stone=Mesh(frame)
    half=STEP_WIDTH/2
    foot=LANDING_END+STEP_COUNT*STEP_DEPTH
    stone.box(LANDING_START,LANDING_END,-half,half,-.24,TOP_HEIGHT,TREAD)
    rise=(TOP_HEIGHT-GROUND_ON_APPROACH)/STEP_COUNT
    for i in range(STEP_COUNT):
        a=LANDING_END+i*STEP_DEPTH
        z=TOP_HEIGHT-i*rise
        b=a+STEP_DEPTH
        stone.face(((a,-half,z),(b,-half,z),(b,half,z),(a,half,z)),TREAD)
        stone.face(((b,-half,z-rise),(b,half,z-rise),(b,half,z),(b,-half,z)),RISER)
        for edge,sign in ((-half,-1),(half,1)):
            wall=((a,edge,-.24),(b,edge,-.24),(b,edge,z),(a,edge,z))
            stone.face(wall if sign<0 else wall[::-1],RISER)
        if not physical:
            stone.box(b-.032,b,-half,half,z-.025,z+.006,APRON)

    stone.ramp(foot,44.0,-half-1.02,half+1.02,GROUND_ON_APPROACH,-.061,.145,APRON)
    for lane in (-6.8,6.8):
        stone.ramp(LANDING_END-.03,foot+.015,lane-.95,lane+.95,TOP_HEIGHT+.195,
                   GROUND_ON_APPROACH+.190,.25,LIGHT)
        if not physical:
            for w in (lane-.82,lane+.82):
                stone.ramp(LANDING_END-.031,foot+.015,w-.032,w+.032,TOP_HEIGHT+.216,
                           GROUND_ON_APPROACH+.211,.032,STONE)

    # The outside parapets are tall enough to read as the flanking stone rails.
    for side in (-1,1):
        values=sorted((side*half,side*(half+.59)))
        stone.ramp(LANDING_END-.55,foot+.08,*values,TOP_HEIGHT+.67,GROUND_ON_APPROACH+.70,.64,LIGHT)
        if not physical:
            stone.ramp(LANDING_END-.55,foot+.081,values[0]-.045,values[1]+.045,
                       TOP_HEIGHT+.76,GROUND_ON_APPROACH+.79,.13,STONE)
    return stone


def front_portico(frame, *,physical):
    front=Mesh(frame)
    front.box(25.13,26.04,-17.62,17.62,TOP_HEIGHT,6.75,SHADE)
    front.box(25.24,29.02,-17.7,17.7,7.90,11.47,BRICK)
    front.box(25.17,26.17,-25.45,25.45,11.44,12.67,BRICK)
    front.box(25.17,26.17,-25.45,25.45,12.66,14.65,SHADE)
    front.box(27.67,29.125,-29.78,29.78,14.73,15.02,SHADE)

    for side in (-1,1):
        v0,v1=sorted((side*17.60,side*25.44))
        front.box(25.13,26.22,v0,v1,.22,11.43,BRICK)
        front.box(25.095,26.27,v0,v1,.20,TOP_HEIGHT,LIGHT)

    for p in (-16.97,-11.8,-6.4,0,6.4,11.8,16.97):
        front.box(26.15,27.05,p-.28,p+.28,TOP_HEIGHT,6.90,STONE)
        for mm,h in ((.33,6.82),(.33,2.79)):
            front.box(26.15,27.11,p-mm,p+mm,h,h+.22,STONE)
        front.ramp(26.46,29.02,p-.29,p+.29,6.56,8.02,.33,STONE)

    if not physical:
        front.box(28.91,29.13,-29.78,29.78,15.01,15.26,EAVE)
        # The photograph sees the shallow front roof sheet face nearly broad-on.
        # Keep its bottom corners on the measured original eave instead of
        # extending the already surveyed hall footprint.
        front.face(((29.132,-29.75,15.24),(29.132,29.75,15.24),
                    (28.032,28.78,16.82),(28.032,-28.78,16.82)),EAVE)
        front.box(27.9,29.08,-17.76,17.76,11.45,11.55,STONE)
        front.box(26.05,26.18,-17.55,17.55,5.77,5.88,STONE)
        front.box(26.05,26.16,-17.55,17.55,5.03,5.13,STONE)

        for j in range(16):
            w=-16.1+2.15*j
            for x0,x1,z0,z1 in ((26.049,26.079,TOP_HEIGHT+.10,5.72), (26.18,26.212,11.54,12.12)):
                front.box(x0,x1,w-.88,w+.88,z0,z1,GLASS)
            front.box(26.08,26.135,w-.015,w+.015,TOP_HEIGHT+.09,5.71,STONE)
        for side in (-1,1):
            w=side*23.32
            front.box(26.221,26.268,w-.47,w+.47,TOP_HEIGHT+.34,10.89,BLUE_GLASS)
            for z in (4.2,5.3,6.4,7.5,8.6,9.7):
                front.box(26.27,26.285,w-.47,w+.47,z,z+.035,SHADE)
        front.box(26.22,26.305,-21.72,-19.63,4.81,10.91,BOARD)
    return front


def add_facade_text(scene, frame, layout):
    font_path=Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc")
    if not font_path.is_file():
        return
    font=bpy.data.fonts.load(str(font_path),check_existing=True)
    palette=bpy.data.materials.get(SIGN) or bpy.data.materials.new(SIGN)
    local_axes=Matrix((
        (frame.V.x,frame.V.y,0),
        (0,0,1),
        (frame.U.x,frame.U.y,0),
    )).transposed().to_4x4()
    for index,ch in enumerate("体育馆"):
        label=f"33 庆龄堂 · 题字 {ch}"
        text=bpy.data.curves.new(label,"FONT")
        text.body=ch
        text.font=font
        text.align_x="CENTER"
        text.align_y="CENTER"
        text.size=1.46
        text.extrude=.014
        text.materials.append(palette)
        obj=bpy.data.objects.new(label,text)
        scene.collection.objects.link(obj)
        obj.matrix_world=Matrix.Translation(frame.point(26.31,-20.67,9.83-1.64*index)) @ local_axes
        obj["source_object"]=label
    bpy.context.view_layer.update()


def replace(src, helper, layout, graft, frame, temp, *,physical):
    document,binary=helper.read_glb(src.read_bytes())
    labels={OLD} if physical else {OLD,OLD+" · 细部"}
    roots={i for i in layout.nodes_in_scene(document) if layout.source(document,i) in labels}
    if len(roots)!=len(labels):
        raise ValueError("Expected the original gym meshes in the calibrated scene")
    label="gym-collision" if physical else "gym-visual"
    scene,group=layout.embedded_meshes(helper,document,binary,roots,temp/f"{label}-in.glb")
    for obj in group:
        prune_generic_front(obj,frame)
    if not physical:
        palette={m["name"] for m in document["materials"]}
        required={BRICK,STONE,EAVE,SHADE,GLASS,BLUE_GLASS,TREAD,RISER,LIGHT,APRON,BOARD,SIGN}
        if required-palette:
            raise ValueError(f"Missing available facade finishes: {required-palette}")
        layout.existing_palette(scene,palette,required)
        add_facade_text(scene,frame,layout)
    front_portico(frame,physical=physical).object(scene,FACADE,layout,physical=physical)
    geometry_stairs(frame,physical=physical).object(scene,STAIRCASE,layout,physical=physical)
    replacement=layout.export_scene(scene,temp/f"{label}-out.glb",physical=physical)
    layout.deactivate(document,roots)
    return graft(helper,helper.write_glb(document,binary),replacement)


def update_landmark(meta,frame,landmark):
    def both(key,p):
        x,y,level=p
        landmark[key]=[round(x,4),round(level,4),round(-y,4)]
        landmark["blender_"+key]=[round(x,4),round(y,4),round(level,4)]
    both("camera_pos",frame.point(74.5,-.4,2.14))
    both("camera_target",frame.point(25.93,0,9.05))
    both("walk_pos",frame.point(41.3,1.2,-.045))
    landmark["description"]="宋庆龄体育馆正门朝向庆龄广场。通长浅绿屋檐下为红砖门檐和内凹玻璃门厅，三路宽石阶由两道浅色斜饰带分开。"
    meta["local_revision"]["qingling_gym_front"]={
        "source":"用户提供的庆龄堂前广场视角实拍",
        "front_direction_xz":[round(frame.U.x,6),round(-frame.U.y,6)],
        "stair_count":STEP_COUNT,
        "packed_stair_width_m":STEP_WIDTH,
        "approximate_landing_elevation_m":TOP_HEIGHT,
    }


def main():
    parser=ArgumentParser(description=__doc__)
    for item in ("source","destination","scripts"):
        parser.add_argument(item,type=Path)
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    for p in (Path(__file__).resolve().parent,Path(__file__).resolve().parent.parent,args.scripts.resolve()):
        sys.path.insert(0,str(p))
    layout=import_module("relocate-qingling-square")
    helper=import_module("rotate-heritage-halls")
    graft=import_module("connect-heritage-gate").graft
    meta=json.loads((args.source/"landmarks.json").read_text(encoding="utf-8"))
    gym,=[m for m in meta["landmarks"] if m["id"]=="qingling_gym"]
    x,_,z=gym["position"]
    frame=Frame((x,-z))
    with TemporaryDirectory(dir=args.destination.parent) as handle:
        for path,physical in ((MODERN,False),(COLLIDER,True)):
            content=replace(args.source/path,helper,layout,graft,frame,Path(handle),physical=physical)
            output=args.destination/path
            output.parent.mkdir(parents=True,exist_ok=True)
            with output.open("xb") as stream:
                stream.write(content)
            stats=meta["export_stats"].get(path.name)
            if stats is not None:
                stats.update(bytes=len(content),size_mb=round(len(content)/1048576,3),
                             size_mb_decimal=round(len(content)/1000000,3),sha256=sha256(content).hexdigest())
    update_landmark(meta,frame,gym)
    with (args.destination/"landmarks.json").open("x",encoding="utf-8") as stream:
        json.dump(meta,stream,ensure_ascii=False,indent=2)
        stream.write("\n")
    print("GYM_FRONT_READY",tuple(frame.U),STEP_COUNT,STEP_WIDTH,flush=True)


if __name__=="__main__":
    main()
