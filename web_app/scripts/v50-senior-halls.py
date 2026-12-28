"""Build the senior teaching halls from the confirmed v31 footprints."""

import json
from math import ceil
from pathlib import Path

import bpy
from mathutils import Vector


SCIENCE_ID = 630760451
ARTS_IDS = (-905, -906, -907, -908)
SCIENCE_GRADE = 1.62
ARTS_GRADE = .22
STOREY = 3.55
PALETTE = {
    'brick': ('红砖', '#a46756', .84),
    'shade': ('走廊背砖', '#72564b', .86),
    'cream': ('浅色层带', '#ddd0b9', .78),
    'stone': ('灰石墙脚', '#928d80', .86),
    'glass': ('蓝灰格窗', '#405e6b', .36),
    'metal': ('深灰栏杆与窗框', '#454d47', .64),
    'roof': ('青绿屋瓦', '#32614e', .59),
    'tile': ('青绿瓦陇', '#43715a', .56),
}


def make_materials(linear):
    result = {}
    for key, (name, color, roughness) in PALETTE.items():
        material = bpy.data.materials.new(f'高三教学区 · {name}')
        rgba = (*(linear(int(color[i:i+2], 16)/255) for i in (1,3,5)), 1)
        material.diffuse_color = rgba
        material.use_nodes = True
        shader = material.node_tree.nodes['Principled BSDF']
        shader.inputs['Base Color'].default_value = rgba
        shader.inputs['Roughness'].default_value = roughness
        result[key] = material
    return result


def at(point, height):
    return Vector((point.x, point.y, height))


def normal(a,b):
    axis = (b-a).normalized()
    return Vector((axis.y, -axis.x))


def offset_ring(ring, offset):
    result = []
    for i, point in enumerate(ring):
        before = normal(ring[i-1], point)
        after = normal(point, ring[(i+1)%len(ring)])
        result.append(point+(before+after)*offset/(1+before.dot(after)))
    return result


def perimeter_roof(geometry, mesh, ring, eaves):
    outer = offset_ring(ring, .42)
    inner = offset_ring(ring, -1.22)
    for i, (a,b) in enumerate(geometry.edges(outer)):
        c,d = inner[i],inner[(i+1)%len(inner)]
        mesh.face((at(a,eaves),at(b,eaves),at(d,eaves+.80),at(c,eaves+.80)), 'roof')
        count = max(1, ceil((b-a).length/.38))
        for index in range(1,count):
            t = index/count
            geometry.beam(mesh, at(a.lerp(b,t),eaves+.028), at(c.lerp(d,t),eaves+.828), .04, .035, 'tile')
    return inner


def wall(geometry, mesh, a,b,grade,levels, *, corridor=False, portal=False):
    length = (b-a).length
    axis = (b-a).normalized()
    out = normal(a,b)
    count = max(1, round(length/3.20))

    def strip(lo,hi,depth,top,width,height,surface):
        if hi-lo > .002:
            geometry.beam(mesh, at(a+axis*lo+out*depth,top), at(a+axis*hi+out*depth,top), width,height,surface)

    for level in range(levels):
        floor = grade+level*STOREY
        spans = ((0,length),)
        if portal and level == 0:
            spans = ((0,length/2-1.60),(length/2+1.60,length))
        open_corridor = corridor and level > 0
        strip(0,length,0,floor+STOREY+.02,.44,.26,'cream')
        for lo,hi in spans:
            strip(lo,hi,-1.29 if open_corridor else 0,floor+STOREY,.30,STOREY,'shade' if open_corridor else 'brick')
            strip(lo,hi,.01,floor+.21,.40,.37,'stone' if level == 0 else 'cream')
            if open_corridor:
                strip(lo,hi,0,floor+.92,.23,.73,'cream')
                strip(lo,hi,.07,floor+1.08,.06,.048,'metal')
        for index in range(count):
            center = length*(index+.5)/count
            if open_corridor:
                post = length*index/count
                strip(max(0,post-.24),post+.24,.01,floor+STOREY,.38,STOREY,'brick')
                continue
            lo,hi = center-.98,center+.98
            if not any(lo > start and hi < end for start,end in spans):
                continue
            strip(lo,hi,.17,floor+2.59,.05,1.56,'metal')
            strip(lo+.06,hi-.06,.206,floor+2.53,.03,1.44,'glass')
            strip(center-.027,center+.027,.239,floor+2.53,.03,1.44,'metal')
            strip(lo,hi,.239,floor+1.99,.03,.047,'metal')


def science_hall(geometry, mesh, collision, ring):
    grade = SCIENCE_GRADE
    top = grade+4*STOREY
    for a,b in geometry.edges(ring):
        recessed = -277 < (a.x+b.x)/2 < -244 and 288.25 < (a.y+b.y)/2 < 310.40
        wall(geometry,mesh,a,b,grade,4,corridor=recessed)
        mesh.face((at(a,grade-.50),at(b,grade-.50),at(b,grade+.10),at(a,grade+.10)), 'stone')
    collision.prism(ring,grade-.44,top,'brick')
    mesh.polygon(perimeter_roof(geometry,mesh,ring,top+.13),top+.93,'roof')


def arts_hall(geometry, mesh, collision, parts):
    grade = ARTS_GRADE
    top = grade+3*STOREY
    center = sum((p for ring in parts for p in ring), Vector((0,0)))/16
    short_edge = min((b-a for a,b in geometry.edges(parts[0])),key=lambda edge: edge.length)
    frame = geometry.Frame(center, short_edge if short_edge.y > 0 else -short_edge)
    offsets = [p-center for ring in parts for p in ring]
    width = max(abs(p.dot(frame.right)) for p in offsets)
    depth = max(abs(p.dot(frame.front)) for p in offsets)
    wing = short_edge.length
    outer = frame.rect(0,0,2*width,2*depth)
    inside = frame.rect(0,0,2*(width-wing),2*(depth-wing))[::-1]
    for loop in (outer, inside):
        for a,b in geometry.edges(loop):
            north_wall = abs((b-a).dot(frame.front)) < .01 and ((a+b)/2-center).dot(frame.front) > 0
            wall(geometry,mesh,a,b,grade,3,corridor=loop is inside,portal=north_wall)
        perimeter_roof(geometry,mesh,loop,top+.13)

    def block(x,y,w,d,floor):
        rectangle = frame.rect(x,y,w,d)
        collision.prism(rectangle,floor,top,'brick')
        mesh.polygon(rectangle,top+.855,'roof')

    block(0,-depth+wing/2,2*width,wing,grade-.40)
    for side in (-1,1):
        block(side*(width-wing/2),0,wing,2*(depth-wing),grade-.40)
        block(side*(width+1.60)/2,depth-wing/2,width-1.60,wing,grade-.40)
    block(0,depth-wing/2,3.20,wing,grade+2.84)


def build_senior_halls(visible_scene, collision_scene, map_path, transform, geometry):
    wanted = {SCIENCE_ID,*ARTS_IDS}
    rings = {}
    for key, _, points in json.loads(Path(map_path).read_text(encoding='utf-8-sig')):
        if key in wanted:
            if points[0] != points[-1]:
                raise ValueError(f'Open teaching hall footprint {key}')
            ring = [(transform @ Vector((x,y,0))).to_2d() for x,y in points[:-1]]
            rings[key] = ring if geometry.signed_area(ring) > 0 else ring[::-1]
    if rings.keys() != wanted:
        raise ValueError('The map is missing a senior hall footprint')
    palette = make_materials(geometry.linear)
    for name, draw, footprint in (('12 高三理科楼',science_hall,rings[SCIENCE_ID]),
                                  ('16 高三文科楼',arts_hall,[rings[i] for i in ARTS_IDS])):
        mesh, collision = geometry.Mesh(),geometry.Mesh()
        draw(geometry,mesh,collision,footprint)
        for scene, label, data, materials in ((visible_scene,'建筑',mesh,palette),
                                               (collision_scene,'建筑碰撞',collision,None)):
            obj = data.object(scene, f'{name} · {label}', materials)
            obj['source_collection'] = '13  北区 · 教学与生活区'
            obj['layout_source'] = '第31版确认定位图与 v50 确认定位场景'
