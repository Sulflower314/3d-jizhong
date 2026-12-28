"""Build the stepped main walk between the tennis court and Zhuangyuan Bridge."""

import json
from math import ceil
from pathlib import Path

import bpy
from mathutils import Vector


TENNIS_PATH = 628947552
MAIN_PATH = 628947534
NORTH_PLAZA = 628947556
BRIDGE_APPROACH = 628947557
TENNIS = -904
START_GRADE = .025
UPPER_GRADE = 1.62
LOWER_GRADE = .22
FLIGHTS = (4, 4)
TREAD = .54
BOTTOM = -.49
PALETTE = {
    'paving': ('浅灰花岗石铺装', 'c3bfb1', .86),
    'joint': ('石板接缝', '9f9b90', .91),
    'step': ('浅灰条石踏面', 'c2c0b7', .81),
    'nose': ('踏步浅色缘', 'ddd9cd', .78),
    'curb': ('侧边短石墙', 'b2b0a5', .87),
    'grass': ('道路侧坡草地', '7e905b', .96),
}


def get_geometry(path, projected):
    ids = {TENNIS_PATH, MAIN_PATH, NORTH_PLAZA, BRIDGE_APPROACH, TENNIS}
    shapes = {key: [(projected @ Vector((x,y,0))).to_2d() for x,y in points]
              for key, _, points in json.loads(Path(path).read_text(encoding='utf-8-sig'))
              if key in ids}
    if shapes.keys() != ids:
        raise ValueError('Missing the tennis court, main walk or bridge approach')
    return shapes


def make_materials(linear):
    out = {}
    for key,(label,hex_color,roughness) in PALETTE.items():
        material = bpy.data.materials.new(f'网球场主路 · {label}')
        rgb = tuple(linear(int(hex_color[i:i+2],16)/255) for i in (0,2,4))
        material.diffuse_color = (*rgb,1)
        material.use_nodes = True
        shader = material.node_tree.nodes['Principled BSDF']
        shader.inputs['Base Color'].default_value = (*rgb,1)
        shader.inputs['Roughness'].default_value = roughness
        out[key] = material
    return out


def build_tennis_stairs(visible_scene, collision_scene, map_path, projected, geometry):
    """Build the pictured stone stairway and return the placed path metadata."""
    shapes = get_geometry(map_path,projected)
    junction = shapes[MAIN_PATH][9]
    if not any((point-junction).length < .06 for point in shapes[TENNIS_PATH]):
        raise ValueError('The tennis and main paths do not meet at the expected junction')
    apron = shapes[BRIDGE_APPROACH][0]
    origin = junction + Vector((-.28,0))
    axis = (apron-origin).normalized()
    transverse = Vector((-axis.y,axis.x))
    visible, collision = geometry.Mesh(),geometry.Mesh()

    def point(distance, across, height):
        xy = origin+axis*distance+transverse*across
        return Vector((xy.x,xy.y,height))

    def deck(mesh, start, end, width_a, width_b, upper, lower, surface):
        xy = [point(station,offset,0).to_2d() for station,offset in
              ((start,-width_a/2),(end,-width_b/2),(end,width_b/2),(start,width_a/2))]
        mesh.prism(xy,BOTTOM,[upper,lower,lower,upper],surface)

    def verge(start, end, width_a, width_b, upper, lower, spread_a, spread_b):
        for side in (-1,1):
            inner_a = point(start,side*width_a/2,upper-.014)
            inner_b = point(end,side*width_b/2,lower-.014)
            outer_a = point(start,side*(width_a/2+spread_a),-.13)
            outer_b = point(end,side*(width_b/2+spread_b),-.13)
            face = (inner_a,outer_a,outer_b,inner_b) if side < 0 else (inner_b,outer_b,outer_a,inner_a)
            for mesh in (visible,collision):
                mesh.face(face,'grass')

    def pavement(start, end, width_a, width_b, upper, lower, *, shoulders=.85):
        for mesh in (visible,collision):
            deck(mesh,start,end,width_a,width_b,upper,lower,'paving')
        verge(start,end,width_a,width_b,upper,lower,shoulders,shoulders)
        tiles = ceil((end-start)/1.38)
        for index in range(1,tiles):
            fraction = index/tiles
            distance = start+(end-start)*fraction
            width = width_a+(width_b-width_a)*fraction
            edge = upper+(lower-upper)*fraction+.004
            visible.face((point(distance-.009,-width/2,edge),point(distance+.009,-width/2,edge),
                          point(distance+.009,width/2,edge),point(distance-.009,width/2,edge)),'joint')
        if width_a == width_b:
            for offset in range(-ceil(width_a/2)+1,ceil(width_a/2)):
                visible.face((point(start,offset-.008,upper+.004),point(end,offset-.008,lower+.004),
                              point(end,offset+.008,lower+.004),point(start,offset+.008,upper+.004)),'joint')

    # The route is first a broad upper plaza, then two dropped flights. The
    # exact riser count is an estimate from the photos and the local contour drop.
    pavement(-7,4,7.25,10.5,START_GRADE,START_GRADE+.07)
    pavement(4,21,10.5,10.5,START_GRADE+.07,UPPER_GRADE)
    pavement(21,27.2,10.5,10.5,UPPER_GRADE,UPPER_GRADE)

    height, current = UPPER_GRADE,27.2
    rising_parts = [point(current,0,height)]
    riser = (UPPER_GRADE-LOWER_GRADE)/sum(FLIGHTS)
    for flight,count in enumerate(FLIGHTS):
        span = count*TREAD
        foot = current+span
        for index in range(count):
            distance = current+index*TREAD
            tread_z = height-(index+1)*riser
            deck(visible,distance,distance+TREAD,10.5,10.5,tread_z,tread_z,'step')
            visible.face((point(distance,-5.25,tread_z+.005),point(distance+.062,-5.25,tread_z+.005),
                          point(distance+.062,5.25,tread_z+.005),point(distance,5.25,tread_z+.005)),'nose')
        lower = height-count*riser
        deck(collision,current,foot,10.5,10.5,height,lower,'step')
        verge(current,foot,10.5,10.5,height,lower,1.25,1.25)
        rising_parts.append(point(foot,0,lower))
        if flight < len(FLIGHTS)-1:
            pavement(foot,foot+3.6,10.5,10.5,lower,lower,shoulders=1.25)
            foot += 3.6
            rising_parts.append(point(foot,0,lower))
        current, height = foot, lower

    pavement(current,46.3,10.5,8.8,LOWER_GRADE,.15)
    end = (apron-origin).dot(axis)
    pavement(46.3,end,8.8,5.6,.15,.123)

    materials = make_materials(geometry.linear)
    for scene,mesh,name,palette in (
        (visible_scene,visible,'17–58 主路 · 网球场下行石阶与广场',materials),
        (collision_scene,collision,'17–58 主路 · 台阶和广场碰撞',None),
    ):
        obj = mesh.object(scene,name,palette)
        obj['source_collection'] = '12  湖畔 · 教学区与场馆'
        obj['layout_source'] = '第31版确认图，IMG_8864 主路实拍，7311 状元桥反向实拍'

    def three(p):
        return [round(p.x,3),round(p.z,3),round(-p.y,3)]

    return {
        'position': three(point(31.4,0,.92)),
        'camera_pos': three(point(8,-11.0,19)),
        'camera_target': three(point(37.0,0,2.8)),
        'walk_pos': three(point(24,0,UPPER_GRADE)),
        'bridge_approach_end': three(point(end,0,.123)),
        'route': [three(p) for p in rising_parts],
        'riser_count': sum(FLIGHTS),
        'max_riser_m': round(riser,3),
        'flight_count': len(FLIGHTS),
        'upper_to_lower_m': round(UPPER_GRADE-LOWER_GRADE,3),
        'source_footprints': [TENNIS_PATH,MAIN_PATH,NORTH_PLAZA,BRIDGE_APPROACH,TENNIS],
    }
