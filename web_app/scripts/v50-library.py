"""Build the unitary library from the v31 footprint and the lakefront reference."""

import json
from math import ceil
from pathlib import Path

import bpy
from mathutils import Vector


LIBRARY_ID = 630760443
PLINTH = .32
STOREY = 3.82
LEVELS = 4
TOWER_STOREY = 3.20
PALETTE = {
    'brick': ('红砖主体', 'a84c40', .80),
    'dark_brick': ('楼梯间暗红砖', '753930', .88),
    'joint': ('砖缝', 'b76555', .91),
    'stone': ('近水灰石基座', '93948c', .85),
    'concrete': ('外挑白色平台', 'dfdcd0', .74),
    'shadow': ('阳台内侧', '51443e', .88),
    'frame': ('蓝灰钢窗框', '39454b', .60),
    'louver': ('浅灰水平遮阳百叶', 'c8cbc3', .67),
    'glass': ('深蓝横窗玻璃', '456977', .32),
    'rail': ('深色细密金属栏杆', '2b3132', .56),
    'roof': ('浅灰平屋面', '8c8f86', .91),
    'tower_roof': ('塔楼青灰绿瓦', '526658', .73),
    'tower_ridges': ('塔楼深绿瓦脊', '414e45', .68),
    'paving': ('图书馆陆侧铺地', 'b4aea0', .89),
}


def build_materials(linear):
    palette = {}
    for key, (label, hex_color, roughness) in PALETTE.items():
        name = f'图书馆 · {label}'
        material = bpy.data.materials.new(name)
        rgba = (*(linear(int(hex_color[i:i+2],16)/255) for i in (0,2,4)),1)
        material.diffuse_color = rgba
        material.use_nodes = True
        shader = material.node_tree.nodes['Principled BSDF']
        shader.inputs['Base Color'].default_value = rgba
        shader.inputs['Roughness'].default_value = roughness
        if key in ('frame','louver','rail'):
            shader.inputs['Metallic'].default_value = .17
        palette[key] = material
    return palette


def points_on_plan(map_path, projected):
    survey = json.loads(Path(map_path).read_text(encoding='utf-8-sig'))
    footprint = next(points for key, _, points in survey if key == LIBRARY_ID)
    if len(footprint) != 22 or footprint[0] != footprint[-1]:
        raise ValueError('Unexpected survey ring for the lakefront library')
    return [(projected @ Vector((x,y,0))).to_2d() for x,y in footprint[:-1]]


def xyz(point, height):
    return Vector((point.x,point.y,height))


def face_strip(geometry, mesh, a, b, start, end, offset, top, thickness, height, key):
    axis = (b-a).normalized()
    normal = Vector((axis.y,-axis.x))
    origin = a+normal*offset
    geometry.beam(mesh,xyz(origin+axis*start,top),xyz(origin+axis*end,top),thickness,height,key)


def mass(geometry, mesh, footprint, bottom, top, surface, *, cap=None):
    shell = footprint if geometry.signed_area(footprint) > 0 else footprint[::-1]
    mesh.polygon(shell,top,cap or surface)
    for a,b in geometry.edges(shell):
        mesh.face((xyz(a,bottom),xyz(b,bottom),xyz(b,top),xyz(a,top)),surface)


def fenestration(geometry, mesh, a,b, level, *, lakeside):
    span = (b-a).length
    if span < 2.05:
        return
    height = PLINTH + level*STOREY
    count = max(1,round(span/(3.85 if lakeside else 4.05)))
    pitch = span/count
    for i in range(count):
        middle = (i+.5)*pitch
        half = pitch*(.467 if lakeside else .385)
        left,right = middle-half,middle+half
        for lo,hi,offset,top,depth,h,key in (
            (left-.045,right+.045,.025,height+2.81,.10,1.81,'frame'),
            (left,right,.086,height+2.74,.042,1.64,'glass'),
            (left-.06,right+.06,.127,height+2.82,.16,.082,'concrete'),
            (left-.065,right+.065,.105,height+1.09,.24,.095,'concrete'),
        ):
            face_strip(geometry,mesh,a,b,lo,hi,offset,top,depth,h,key)
        bars = max(2,ceil((right-left)/.78))
        for j in range(1,bars):
            u = left+(right-left)*j/bars
            face_strip(geometry,mesh,a,b,u-.021,u+.021,.123,height+2.76,.055,1.62,'frame')
        if lakeside:
            for slat in range(7):
                hip = height+2.73-slat*.126
                face_strip(geometry,mesh,a,b,left+.023,right-.023,.155,hip,.105,.054,'louver')


def facade(geometry, mesh, ring):
    roof = PLINTH+LEVELS*STOREY
    for a,b in geometry.edges(ring):
        length = (b-a).length
        ground_out = Vector(((b-a).y,-(b-a).x)).normalized()
        lakeside = ground_out.x < -.27
        face_strip(geometry,mesh,a,b,0,length,.005,.40,.14,.88,'stone')
        face_strip(geometry,mesh,a,b,0,length,.075,roof+.08,.28,.18,'concrete')
        face_strip(geometry,mesh,a,b,0,length,.035,roof+.51,.18,.43,'brick')
        face_strip(geometry,mesh,a,b,0,length,.065,roof+.57,.25,.08,'concrete')
        for floor_index in range(LEVELS):
            fenestration(geometry,mesh,a,b,floor_index,lakeside=lakeside)
        if lakeside:
            # The red fins create the deep shadows below the parapet in the photo.
            ribs = max(2, int(length/.85))
            for i in range(ribs):
                step = length*(i+.45)/ribs
                face_strip(geometry,mesh,a,b,step-.08,step+.08,.10,roof-.05,.24,.54,'brick')


def lift_tower(geometry, mesh, tower):
    base_a, a, b, base_b = tower
    near = (a+b)/2
    back = (base_a+base_b)/2
    outward = (near-back).normalized()
    side = (b-a).normalized()
    width = (a-b).length
    depth = (near-back).length

    def at(u,v,height):
        return xyz(near+side*u+outward*v,height)

    def outline(half_width, start, stop):
        return [at(u,v,0).to_2d() for u,v in ((-half_width,start),(half_width,start),(half_width,stop),(-half_width,stop))]

    def box(u,v,w,d,lo,hi,key):
        poly = [at(x,y,0).to_2d() for x,y in ((u-w/2,v-d/2),(u+w/2,v-d/2),(u+w/2,v+d/2),(u-w/2,v+d/2))]
        mesh.prism(poly,lo,hi,key)

    half = width/2
    top = PLINTH + 5*TOWER_STOREY + 2.64
    mass(geometry,mesh,tower,-.40,PLINTH+.21,'stone')
    box(0,-depth+.5,width-.32,1.08,PLINTH,top,'dark_brick')
    for u in (-half+.46,half-.46):
        box(u,-.60,.70,1.22,PLINTH,top,'brick')
        box(u,-depth*.52,.59,.65,PLINTH,top,'dark_brick')
    for level in range(6):
        height = PLINTH+TOWER_STOREY*level
        projecting = level == 0 or level >= 3
        lip = .42 if projecting else -.10
        balcony_half = half+.19 if projecting else half-.17
        mesh.prism(outline(balcony_half,-depth+.41,lip),height-.18,height+.15,
                   'concrete' if projecting else 'brick')
        box(0,-depth*.48,width-1.34,depth*.72,height+.16,height+.22,'shadow')
        # Open steel guardrail across the lake face and around the returns.
        edge, rail_front = balcony_half-.05,lip-.055
        strips = ((-edge,rail_front,edge,rail_front),(-edge,-2.72,-edge,rail_front),(edge,rail_front,edge,-2.72))
        for u1,v1,u2,v2 in strips:
            start,end = at(u1,v1,height+.15),at(u2,v2,height+.15)
            count = max(2,ceil((end-start).length/.115))
            for k in range(count+1):
                toe = start.lerp(end,k/count)
                geometry.tube(mesh,toe,toe+Vector((0,0,.93)),.013,'rail',5)
            for rail_height in (.19,.90):
                offset = Vector((0,0,rail_height))
                geometry.tube(mesh,start+offset,end+offset,.024,'rail',6)
    box(0,-.55,width-.45,1.06,top-1.28,top,'brick')
    eave, rise = top, 1.24
    for end in (-depth+.15,.03):
        gable = (at(-half+.16,end,eave-.01),at(half-.16,end,eave-.01),at(0,end,eave+rise-.04))
        mesh.face(gable[::-1] if end>0 else gable,'brick')
    roof_depth, roof_front = -depth-.11,.24
    for direction in (-1,1):
        outer = (half+.10)*direction
        face = (at(outer,roof_depth,eave),at(outer,roof_front,eave),
                at(0,roof_front,eave+rise),at(0,roof_depth,eave+rise))
        mesh.face(face if direction>0 else face[::-1],'tower_roof')
        count = ceil((roof_front-roof_depth)/.27)
        for index in range(count+1):
            y = roof_depth + (roof_front-roof_depth)*index/count
            geometry.tube(mesh,at(outer,y,eave+.015),at(0,y,eave+rise+.017),.022,'tower_ridges',5)
        for y in (roof_depth,roof_front):
            geometry.tube(mesh,at(outer,y,eave),at(0,y,eave+rise),.067,'concrete',7)
    geometry.tube(mesh,at(0,roof_depth-.04,eave+rise),at(0,roof_front+.04,eave+rise),.058,'tower_ridges',8)


def land_entry(geometry, visible, collision, a,b):
    center = a.lerp(b,.41)
    axis = (b-a).normalized()
    out = Vector((axis.y,-axis.x))
    width = 1.95

    def point(along, depth):
        return center+axis*along+out*depth

    front = [point(-width,0),point(-width,1.55),point(width,1.55),point(width,0)]
    ramp = [point(-width,1.55),point(-width,3.6),point(width,3.6),point(width,1.55)]
    for mesh in (visible,collision):
        mesh.prism(front,-.39,PLINTH,'paving')
        mesh.prism(ramp,-.39,[PLINTH,-.02,-.02,PLINTH],'paving')
    face_strip(geometry,visible,a,b,(center-a).length-1.48,(center-a).length+1.48,.21,PLINTH+2.54,.23,2.46,'frame')
    face_strip(geometry,visible,a,b,(center-a).length-1.33,(center-a).length+1.33,.355,PLINTH+2.41,.07,2.34,'glass')
    return center+out*1.18


def build_library(visible_scene, collision_scene, map_path, projected, geometry):
    """Return a Three.js pose for the finished #06 library."""
    ring = points_on_plan(map_path,projected)
    # The four short edges outline the projecting stair tower; the reading rooms
    # wrap behind it in one building with a single continuous flat roofline.
    tower = [ring[i] for i in (4,5,6,8)]
    body = ring[:5]+ring[8:]
    CCW = body if geometry.signed_area(body)>0 else body[::-1]
    visible, collision = geometry.Mesh(),geometry.Mesh()
    height = PLINTH+LEVELS*STOREY
    mass(geometry,visible,body,-.43,height,'brick',cap='roof')
    facade(geometry,visible,CCW)
    lift_tower(geometry,visible,tower)
    collision.prism(ring,-.43,height,'brick')
    a,b = sorted((ring[1],ring[2]),key=lambda p: p.y)
    walk = land_entry(geometry,visible,collision,a,b)
    palette = build_materials(geometry.linear)
    for scene,mesh,name,materials in (
        (visible_scene,visible,'06 图书馆 · 连续阅览楼与临水楼梯塔',palette),
        (collision_scene,collision,'06 图书馆 · 建筑与入口场坪碰撞',None),
    ):
        obj = mesh.object(scene,name,materials)
        obj['source_collection'] = '12  湖畔 · 教学区与场馆'
        obj['layout_source'] = '第31版确认图 #06；泳池外道路望图书馆实拍 7326'
    return {
        'position': [-162.226,PLINTH,-148.166],
        'camera_pos': [-245.0,22.8,-151.0],
        'camera_target': [-169.0,8.6,-153.0],
        'walk_pos': [round(walk.x,3),PLINTH+0.02,round(-walk.y,3)],
        'source_footprints': [LIBRARY_ID],
    }
