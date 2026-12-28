"""Build the round v31 planetarium from the photograph taken at the roundabout."""

import json
from math import ceil, cos, pi, sin
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


PLANETARIUM = 628947543
ROUNDABOUT = -285
NAME = '28 完美天象馆'
FLOOR = .23
SIDES = 96
PALETTE = {
    'brick': ('红砖', '9a4b40', .84),
    'mortar': ('红砖灰缝', 'aa6156', .93),
    'stone': ('灰色花岗石', 'a5a4a2', .76),
    'paving': ('门前砖铺', '977469', .88),
    'white': ('白色廊柱与层带', 'e4e1d9', .78),
    'warm': ('金棕檐椽', 'b47f42', .69),
    'soffit': ('暖木檐底', 'c49a56', .75),
    'wood': ('深红棕窗框', '714138', .66),
    'sign': ('棕红色匾底', '7c3e24', .71),
    'letter': ('浅金馆名', 'e6ba70', .60),
    'glass': ('馆门深蓝灰玻璃', '273742', .31),
    'glass_upper': ('上层蓝灰窗带', '54646d', .36),
    'tile': ('深绿釉瓦', '325949', .58),
    'rib': ('青绿瓦陇', '496b5d', .57),
    'rim': ('深绿瓦口', '274a42', .66),
    'finial': ('青黑宝顶', '2a4548', .53),
}


class Drum:
    def __init__(self, center, outward, radius):
        self.center = center
        self.outward = outward
        self.side = Vector((-outward.y, outward.x))
        self.scale = radius / 19.10

    def point(self, angle, radius, height):
        point = self.center + (self.outward*cos(angle) + self.side*sin(angle))*(radius*self.scale)
        return Vector((point.x, point.y, height))

    def front(self, x, radial, height):
        point = self.center + self.outward*(radial*self.scale) + self.side*x
        return Vector((point.x, point.y, height))

    def ring(self, radius, height=0, count=SIDES):
        return [self.point(2*pi*i/count, radius, height) for i in range(count)]


def materials(linear):
    result = {}
    for key, (name, hex_color, roughness) in PALETTE.items():
        material = bpy.data.materials.new(f'完美天象馆 · {name}')
        color = (*(linear(int(hex_color[i:i+2], 16)/255) for i in (0, 2, 4)), 1)
        material.diffuse_color = color
        material.use_nodes = True
        shader = material.node_tree.nodes['Principled BSDF']
        shader.inputs['Base Color'].default_value = color
        shader.inputs['Roughness'].default_value = roughness
        if key in ('glass', 'glass_upper', 'finial'):
            shader.inputs['Metallic'].default_value = .14
        result[key] = material
    return result


def shell(geometry, mesh, frame, profile, material, *, segments=SIDES):
    rings = [frame.ring(radius,height,segments) for radius,height in profile]
    for lower, upper in zip(rings,rings[1:]):
        for (a,b), (c,d) in zip(geometry.edges(lower),geometry.edges(upper)):
            mesh.face((a,b,d,c),material)


def box(mesh, frame, x, width, radial0, radial1, bottom, top, material):
    ring = [frame.front(u,v,0).to_2d() for u,v in (
        (x-width/2,radial0),(x-width/2,radial1),(x+width/2,radial1),(x+width/2,radial0),
    )]
    mesh.prism(ring,bottom,top,material)


def pane(mesh, frame, start, end, radius, bottom, top, surface):
    mesh.face((frame.point(start,radius,bottom),frame.point(end,radius,bottom),
               frame.point(end,radius,top),frame.point(start,radius,top)),surface)


def windows(geometry, mesh, frame, radius, lo, hi, count, *, opening=0, upper=False):
    glass = 'glass_upper' if upper else 'glass'
    step = 2*pi/count
    for i in range(count):
        middle = (i-count//2)*step
        a,b = middle-step/2, middle+step/2
        if abs(middle) < opening:
            continue
        # Narrow red pilasters and set-back glass create the broken lower window bands.
        inset = step*(.09 if upper else .14)
        pane(mesh,frame,a,b,radius-.09,lo,hi,'brick')
        start,end = a+inset,b-inset
        pane(mesh,frame,start,end,radius,lo+.12,hi-.12,glass)
        for angle in (start,end):
            geometry.tube(mesh,frame.point(angle,radius+.035,lo+.055),
                          frame.point(angle,radius+.035,hi-.055),.044,'wood',5)
        for z in (lo+.09,hi-.09) if upper else (lo+.09,lo+(hi-lo)*.66,hi-.09):
            geometry.tube(mesh,frame.point(start,radius+.028,z),
                          frame.point(end,radius+.028,z),.045,'wood',5)
        if not upper:
            for side in (-1,1):
                f0,f1 = sorted((middle+side*step*.39,middle+side*step*.48))
                for course in range(1,max(2,ceil((hi-lo)/.39))):
                    z = lo+course*.38
                    if z < hi-.06:
                        pane(mesh,frame,f0,f1,radius-.074,z,z+.016,'mortar')


def column(geometry, mesh, frame, angle, radius, bottom, top, width):
    for pad, lo, hi, material in (
        (width*1.21,bottom,bottom+.19,'stone'),
        (width,bottom+.15,top-.22,'white'),
        (width*1.23,top-.27,top,'white'),
    ):
        geometry.tube(mesh,frame.point(angle,radius,lo),frame.point(angle,radius,hi),pad,material,14)


def tiled_roof(geometry, mesh, frame, outer, inner, eave, rise, ribs):
    trim = [(outer-.75,eave-.52),(outer-.12,eave-.42),(outer,eave-.23),(outer-.08,eave-.025)]
    shell(geometry,mesh,frame,trim,'soffit')
    shell(geometry,mesh,frame,[(outer-.045,eave-.16),(outer+.025,eave-.055),(outer+.01,eave+.04)],'rim')
    for i in range(max(40,ribs//2)):
        angle = 2*pi*i/max(40,ribs//2)
        geometry.beam(mesh,frame.point(angle,outer-1.15,eave-.34),
                      frame.point(angle,outer-.12,eave-.25),.19,.17,'warm')

    steps = (0,.10,.22,.37,.54,.70,.86,1)
    surface = [(outer+(inner-outer)*t,eave+rise*t**1.45) for t in steps]
    shell(geometry,mesh,frame,surface,'tile')
    for i in range(ribs):
        angle = 2*pi*i/ribs
        for (ra,za),(rb,zb) in zip(surface,surface[1:]):
            if rb < 1.1 and i % 3:
                continue
            geometry.tube(mesh,frame.point(angle,ra,za+.035),frame.point(angle,rb,zb+.035),.074,'rib',5)
        lip = frame.point(angle,outer+.035,eave-.012)
        geometry.tube(mesh,lip,lip+Vector((0,0,.13)),.065,'rim',6)


def entry(visible_scene, geometry, visible, collision, frame, palette):
    jamb = 3.20
    box(visible,frame,0,7.25,16.18,17.20,4.18,6.30,'stone')
    box(visible,frame,0,7.60,16.32,17.38,6.15,6.43,'stone')
    for x in (-jamb,jamb):
        box(visible,frame,x,.53,16.24,17.17,FLOOR,4.24,'stone')
    box(visible,frame,0,4.87,17.18,17.33,4.83,5.85,'sign')
    box(visible,frame,0,5.91,16.30,16.57,FLOOR,4.17,'glass')
    for x in (-2.91,-1.44,0,1.44,2.91):
        box(visible,frame,x,.095,16.51,16.65,FLOOR,4.18,'wood')
    for z in (FLOOR+.09,1.12,3.37,4.12):
        box(visible,frame,0,5.94,16.50,16.62,z,z+.085,'wood')
    for x in (-.12,.12):
        geometry.tube(visible,frame.front(x,16.69,1.02),frame.front(x,16.69,1.41),.031,'letter',7)

    # The front of the facade opens onto a shallow terrace and then the campus path.
    for mesh in (visible,collision):
        box(mesh,frame,0,8.55,16.0,22.10,-.26,FLOOR,'paving')
        ramp = [frame.front(x,r,0).to_2d() for x,r in ((-4.27,22.10),(-4.27,27.30),(4.27,27.30),(4.27,22.10))]
        mesh.prism(ramp,-.30,[FLOOR,-.04,-.04,FLOOR],'paving')

    font = next((Path(path) for path in (
        '/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
        '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
    ) if Path(path).is_file()),None)
    if font is None:
        raise ValueError('Install a Chinese font for the planetarium sign')
    lettering = bpy.data.curves.new('完美天象馆 · 馆额字形','FONT')
    lettering.body = '完美天象馆'
    lettering.font = bpy.data.fonts.load(str(font),check_existing=True)
    lettering.align_x = 'CENTER'
    lettering.align_y = 'CENTER'
    lettering.size = 1.42
    lettering.space_character = 1.09
    lettering.extrude = .013
    lettering.materials.append(palette['letter'])
    obj = bpy.data.objects.new(f'{NAME} · 完美天象馆横匾',lettering)
    visible_scene.collection.objects.link(obj)
    side = frame.side.to_3d()
    up = Vector((0,0,1))
    normal = frame.outward.to_3d()
    obj.matrix_world = Matrix.Translation(frame.front(0,17.365,5.36)) @ Matrix((side,up,normal)).transposed().to_4x4()
    obj['source_object'] = obj.name
    obj['source_collection'] = '12  湖畔 · 教学区与场馆'


def surveyed_rings(map_path, projected):
    ids = {PLANETARIUM,ROUNDABOUT}
    features = {key: points for key,_,points in json.loads(Path(map_path).read_text(encoding='utf-8-sig')) if key in ids}
    if features.keys() != ids or any(len(ring)<12 or ring[0]!=ring[-1] for ring in features.values()):
        raise ValueError('Missing the v31 survey rings for the planetarium and adjoining roundabout')
    return {key: [(projected @ Vector((x,y,0))).to_2d() for x,y in ring[:-1]] for key,ring in features.items()}


def centroid(geometry, ring):
    measures = [((a+b),a.x*b.y-a.y*b.x) for a,b in geometry.edges(ring)]
    return sum((point*weight for point,weight in measures),Vector((0,0)))/(3*sum(weight for _,weight in measures))


def three(vector):
    return [round(vector.x,3),round(vector.z,3),round(-vector.y,3)]


def build_planetarium(visible_scene, collision_scene, map_path, projected, geometry):
    """Rebuild the three green roofs, circumferential windows and west-facing door."""
    plan = surveyed_rings(map_path,projected)
    site = plan[PLANETARIUM]
    center = centroid(geometry,site)
    viewpoint = centroid(geometry,plan[ROUNDABOUT])
    radius = sum((p-center).length for p in site)/len(site)
    outward = (viewpoint-center).normalized()
    frame = Drum(center,outward,radius)
    visible,collision = geometry.Mesh(),geometry.Mesh()
    palette = materials(geometry.linear)

    for mesh in (visible,collision):
        mesh.prism(site,-.34,FLOOR,'stone')
    # The existing terrain sits at about -0.09 m here. A low sloped apron
    # around the circular colonnade lets a visitor approach from any side.
    skirt = [center+(p-center)*1.048 for p in site]
    if geometry.signed_area(site) < 0:
        site,skirt = site[::-1],skirt[::-1]
    for mesh in (visible,collision):
        for (a,b),(c,d) in zip(geometry.edges(site),geometry.edges(skirt)):
            mesh.face((Vector((a.x,a.y,FLOOR)),Vector((c.x,c.y,-.09)),
                       Vector((d.x,d.y,-.09)),Vector((b.x,b.y,FLOOR))),'stone')

    # Three distinct belts under the eaves. The deep lower facade is red
    # brick with a light stone band. The high clerestory is almost all glass.
    for r,ground,ceiling,count,open_width,upper in (
        (16.47,FLOOR,6.93,40,.229,False),
        (14.35,9.13,11.56,44,0,False),
        (12.12,13.84,16.29,54,0,True),
    ):
        windows(geometry,visible,frame,r,ground,ceiling,count,opening=open_width,upper=upper)
    shell(geometry,visible,frame,[(16.54,3.36),(16.54,3.64)],'white')
    shell(geometry,visible,frame,[(16.58,6.82),(16.58,7.19)],'white')
    shell(geometry,visible,frame,[(14.39,8.78),(14.39,9.11)],'white')
    shell(geometry,visible,frame,[(14.39,11.53),(14.39,11.82)],'white')
    shell(geometry,visible,frame,[(12.27,13.38),(12.27,13.89)],'white')
    shell(geometry,visible,frame,[(12.27,16.24),(12.27,16.58)],'white')

    collision.prism([p.to_2d() for p in frame.ring(16.30,count=40)],FLOOR,7.30,'brick')
    for i in range(24):
        angle = (i+.5)*2*pi/24
        column(geometry,visible,frame,angle,17.65,FLOOR,7.10,.29)
        axis = frame.point(angle,17.65,FLOOR)
        geometry.tube(collision,axis,axis+Vector((0,0,6.88)),.30,'white',8)
    for r,ground,top,count in ((14.49,9.05,11.70,20),(12.22,13.87,16.44,16)):
        for i in range(count):
            column(geometry,visible,frame,(i+.5)*2*pi/count,r,ground,top,.23)

    for params in ((18.96,14.35,7.48,1.70,148),(16.55,12.13,11.95,1.58,136),(13.62,.73,16.73,8.17,120)):
        tiled_roof(geometry,visible,frame,*params)
    cap_profile = ((.73,24.83),(.76,25.08),(.61,25.32),(.45,25.57),(.59,25.83),(.69,26.22),
                   (.70,26.55),(.60,26.80),(.38,26.92),(.07,26.96))
    shell(geometry,visible,frame,cap_profile,'finial',segments=36)
    visible.polygon([p.to_2d() for p in frame.ring(.07,count=36)],26.96,'finial')
    entry(visible_scene,geometry,visible,collision,frame,palette)

    for scene, mesh, label, colors in (
        (visible_scene,visible,'三重瓦檐和环窗',palette),
        (collision_scene,collision,'场坪与柱廊碰撞',None),
    ):
        obj = mesh.object(scene,f'{NAME} · {label}',colors)
        obj['source_collection'] = '12  湖畔 · 教学区与场馆'
        obj['layout_source'] = '第31版 #28 轮廓与 #65 环岛，实拍 IMG_8757.JPG'

    return {
        'position': three(frame.front(0,0,FLOOR)),
        'camera_pos': three(Vector((viewpoint.x,viewpoint.y,3.35))),
        'camera_target': three(frame.front(0,2.4,11.15)),
        'walk_pos': three(frame.front(0,21.55,FLOOR+.015)),
        'entrance': three(frame.front(0,16.76,FLOOR)),
        'source_footprints': [PLANETARIUM,ROUNDABOUT],
    }
