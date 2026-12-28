"""Trace the library's lake and its west-bank path from the v31 survey."""

import json
from pathlib import Path

import bpy
from mathutils import Vector


WATER = 630760445
WEST_PATH = 628947534
WATER_HEIGHT = .20
COLLECTION = '12  湖畔 · 教学区与场馆'


def outlines(path, transform):
    result = {key: [(transform @ Vector((x,y,0))).to_2d() for x,y in points]
              for key, _, points in json.loads(Path(path).read_text(encoding='utf-8-sig'))
              if key in (WATER,WEST_PATH)}
    if result.keys() != {WATER,WEST_PATH} or result[WATER][0] != result[WATER][-1]:
        raise ValueError('Missing the surveyed Yixian Lake or west-bank path')
    return result[WATER][:-1], result[WEST_PATH]


def palette():
    result = {}
    for key, name, color, roughness in (
        ('water','逸仙湖水面',(.075,.158,.111),.32),
        ('retaining','图书馆石驳岸',(.28,.27,.23),.84),
        ('bank','草坡',(.15,.22,.086),.97),
        ('path','西岸浅灰校道',(.33,.32,.27),.86),
    ):
        material = bpy.data.materials.new(f'46 · {name}')
        material.diffuse_color = (*color,1)
        material.use_nodes = True
        shader = material.node_tree.nodes['Principled BSDF']
        shader.inputs['Base Color'].default_value = (*color,1)
        shader.inputs['Roughness'].default_value = roughness
        result[key] = material
    return result


def point(xy, height):
    return Vector((xy.x,xy.y,height))


def normals(ring):
    directions = [(b-a).normalized() for a,b in zip(ring,ring[1:]+ring[:1])]
    outside = [Vector((axis.y,-axis.x)) for axis in directions]
    return [(a+b)/max(1+a.dot(b),.38) for a,b in zip(outside[-1:]+outside[:-1],outside)]


def route_section(route, start, end):
    points = []
    for a,b in zip(route,route[1:]):
        if b.y <= start or a.y >= end or b.y <= a.y:
            continue
        enter = a.lerp(b,max(0,(start-a.y)/(b.y-a.y)))
        leave = a.lerp(b,min(1,(end-a.y)/(b.y-a.y)))
        if not points:
            points.append(enter)
        points.append(leave)
    return points


def build_yixian_lake(visible_scene, collision_scene, map_path, projected, geometry):
    ring, west = outlines(map_path,projected)
    if geometry.signed_area(ring) < 0:
        ring.reverse()
    shore_normals = normals(ring)
    water, bank, collision = geometry.Mesh(),geometry.Mesh(),geometry.Mesh()
    water.polygon(ring,WATER_HEIGHT,'water')
    for i,(a,b) in enumerate(geometry.edges(ring)):
        out_a,out_b = shore_normals[i],shore_normals[(i+1)%len(ring)]
        built_edge = (a.x+b.x)/2 > -195 and (a.y+b.y)/2 > 122
        rim = .35 if built_edge else .49
        lip = [a+out_a*.13,b+out_b*.13]
        grass = [a+out_a*rim,b+out_b*rim]
        bank.face((point(a,.06),point(b,.06),point(lip[1],.26),point(lip[0],.26)),'retaining')
        bank.face((point(lip[0],.26),point(lip[1],.26),point(grass[1],.19),point(grass[0],.19)),
                  'retaining' if built_edge else 'bank')
        bank.face((point(grass[0],.19),point(grass[1],.19),point(b+out_b*(rim+.74),-.33),point(a+out_a*(rim+.74),-.33)),'bank')
        # The water isn't a walking surface. Stop the player at the bank edge.
        geometry.beam(collision,point(a,.61),point(b,.61),.15,.79,'retaining')

    route = route_section(west,84,198)
    for a,b in zip(route,route[1:]):
        for mesh in (bank,collision):
            geometry.beam(mesh,point(a,.12),point(b,.12),3.2,.42,'path')

    materials = palette()
    for scene, mesh, name, surface in (
        (visible_scene,water,'46 逸仙湖 · 水面',materials),
        (visible_scene,bank,'46 逸仙湖 · 驳岸与西岸校道',materials),
        (collision_scene,collision,'46 逸仙湖 · 岸线与校道碰撞',None),
    ):
        obj = mesh.object(scene,name,surface)
        obj['source_collection'] = COLLECTION
        obj['layout_source'] = '第31版确认定位图，逸仙湖与图书馆相接'
    return {
        'position': [-200.268,WATER_HEIGHT,-145.931],
        'camera_pos': [-254.0,28.0,-115.6],
        'camera_target': [-196.0,3.0,-145.9],
        'walk_pos': [-230.5,.17,-150.0],
        'source_footprints': [WATER,WEST_PATH],
    }
