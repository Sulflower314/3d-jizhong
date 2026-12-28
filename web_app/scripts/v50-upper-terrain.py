"""Regrade the canteen and dormitory hillside from the supplied elevation grid."""

from bisect import bisect_right
import csv
import json
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.geometry import convex_hull_2d


UPPER_GRADE = 31.82
LANDMARK_LIFT = 28.10
PLATEAU = UPPER_GRADE-.025  # The retained paving supplies the visible top surface.
FOOT = -.43
COLLECTION = '13  北区 · 教学与生活区'
SURVEY_IDS = {-2, -4, -1, 630760512}


def read_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as file:
        return list(csv.DictReader(file))


class HeightGrid:
    def __init__(self, path, invert):
        rows = read_rows(path)
        self.samples = {(float(r['East_m']), float(r['North_m'])): float(r['Elevation_m']) for r in rows}
        self.east = sorted({x for x, _ in self.samples})
        self.north = sorted({y for _, y in self.samples})
        self.invert = invert
        if len(self.samples) != len(rows) or len(self.samples) != len(self.east)*len(self.north):
            raise ValueError('The supplied elevation grid is not rectangular')

    def elevation(self, east, north):
        a = min(max(bisect_right(self.east, east)-1, 0), len(self.east)-2)
        b = min(max(bisect_right(self.north, north)-1, 0), len(self.north)-2)
        x0, x1 = self.east[a:a+2]
        y0, y1 = self.north[b:b+2]
        u, v = (east-x0)/(x1-x0), (north-y0)/(y1-y0)
        if not (0 <= u <= 1 and 0 <= v <= 1):
            raise ValueError('The hillside extends beyond the supplied elevation grid')
        return ((1-v)*((1-u)*self.samples[x0,y0]+u*self.samples[x1,y0])
                +v*((1-u)*self.samples[x0,y1]+u*self.samples[x1,y1]))

    def atlas_elevation(self, point):
        source = self.invert @ point.to_3d()
        return self.elevation(source.x, source.y)


def rect(x0, x1, y0, y1):
    return [Vector((x0,y0)), Vector((x1,y0)), Vector((x1,y1)), Vector((x0,y1))]


def hull(points):
    return [points[i] for i in convex_hull_2d(points)]


def distance_to_outline(point, outline):
    distance = float('inf')
    inside = False
    for a, b in zip(outline, outline[1:]+outline[:1]):
        vector = b-a
        t = min(1, max(0, (point-a).dot(vector)/vector.length_squared))
        distance = min(distance, (point-(a+vector*t)).length)
        if (a.y > point.y) != (b.y > point.y):
            inside ^= point.x < a.x+(b.x-a.x)*(point.y-a.y)/(b.y-a.y)
    return -distance if inside else distance


def blend(value, low, high):
    value = min(1, max(0, (value-low)/(high-low)))
    return value*value*(3-2*value)


def surveyed_sites(map_path, projected):
    sites = {key: [(projected @ Vector((x,y,0))).to_2d() for x,y in points[:-1]]
             for key, _, points in json.loads(map_path.read_text(encoding='utf-8-sig')) if key in SURVEY_IDS}
    if sites.keys() != SURVEY_IDS:
        raise ValueError('Missing the canteen, upper plaza or dormitory footprints')
    return sites


def plateau_outlines(sites):
    # In addition to the v31 outlines, preserve the real contact edges of the
    # already detailed O13 dorms and the path sections exported with their roots.
    return (
        hull(sites[-2]+sites[-4]+rect(-390.1,-353.8,284.7,307.3)+rect(-388.3,-338.28,303.8,351.84)),
        hull(sites[-1]+rect(-378.2,-341.1,351.7,368.3)+rect(-370.8,-349.8,367.0,397.0)),
        hull(sites[630760512]+rect(-394.7,-342.10,418.4,469.7)+rect(-388.5,-349.75,391.0,426.4)),
        hull(rect(-341.2,-306.8,370.3,405.7)+rect(-350.2,-339.8,382.3,387.7)),
    )


def terrain_materials():
    materials = {}
    for key, (label, color) in {
        'lawn': ('台地草地', (.124,.183,.088)),
        'slope': ('山坡草地', (.101,.146,.068)),
        'verge': ('草坡碎石', (.148,.151,.094)),
        'rock': ('陡坡岩土', (.211,.188,.139)),
    }.items():
        material = bpy.data.materials.new(f'第三饭堂山坡 · {label}')
        material.diffuse_color = (*color,1)
        material.use_nodes = True
        shader = material.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = (*color,1)
        shader.inputs['Roughness'].default_value = .93
        materials[key] = material
    return materials


def join_surface(obj, *, smooth):
    editable = bmesh.new()
    editable.from_mesh(obj.data)
    bmesh.ops.remove_doubles(editable, verts=list(editable.verts), dist=.0001)
    if smooth:
        for face in editable.faces:
            face.smooth = True
    editable.to_mesh(obj.data)
    editable.free()


def build_upper_terrain(visible_scene, collision_scene, map_path, projected, geometry):
    """Add the calibrated hillside, leaving the separate #62 stair alignment clear."""
    map_path = Path(map_path)
    source = map_path.parent.parent/'地形'/'XYZ.csv'
    grid = HeightGrid(source, projected.inverted())
    references = {}
    for row in read_rows(map_path.parent/'地标对照.csv'):
        key = row['编号']
        if key in {'12', '13', '14', '59', '60', '61'}:
            east, north = (float(row[name]) for name in ('向东米', '向北米'))
            references[key] = round(grid.elevation(east,north), 3)
    datum = references['14']
    outlines = plateau_outlines(surveyed_sites(map_path, projected))
    # At the three terrain seams, the old level paths and facilities still have
    # their own bridges and floors. The new slope must end behind those edges.
    low_sites = (
        (rect(-450.7,-413.7,259.6,356.4),5.5),  # Tennis court at the west toe
        (rect(-338.0,-300.8,336.8,361.2),4.0),  # Lower wooded lane
        (rect(-340.65,-319.75,415.7,456.3),2.9),  # Retained staff residence
    )

    def height(point):
        distance = min(distance_to_outline(point, ring) for ring in outlines)
        # Original contours shape the ground between the graded platforms and the toe.
        raw = grid.atlas_elevation(point)
        relief = min(12, max(-9, (raw-datum)*.77))
        spread = min(47, max(18, 30+relief*.65))
        shoulder = 1-blend(distance,.25,spread)
        bump = blend(distance,0,9)*(1-blend(distance,18,spread))
        elevation = shoulder*(PLATEAU-FOOT)+relief*bump
        for ring, fade in low_sites:
            elevation *= blend(distance_to_outline(point, ring),0,fade)
        # The descending flights occupy the east side of the plaza wall. Keep
        # open air over the run, including the upper landing's short overlap.
        stair_span = blend(point.y,312,318.2)*(1-blend(point.y,333.8,338))
        elevation *= 1-stair_span*blend(point.x,-341.10,-340.18)
        margin = min(point.x+450,-272-point.x,point.y-233,512-point.y)
        return FOOT+max(0,elevation)*blend(margin,0,12)

    def points(start,end,special):
        return sorted(set(range(start,end+1,2)).union(special))

    east = points(-450,-272,(-413.7,-388.3,-341.10,-340.18,-338.28,-337.0,-306.8))
    north = points(233,513,(303.8,312,318.2,320.6,323.15,333.8,336.8,338,351.84,361.2,405.7,415.7,456.3))
    rows = [[Vector((x,y,height(Vector((x,y))))) for x in east] for y in north]
    mesh = geometry.Mesh()
    for first, last in zip(rows,rows[1:]):
        for index, a in enumerate(first[:-1]):
            b,c,d = first[index+1], last[index+1], last[index]
            if max(a.z,b.z,c.z,d.z) <= FOOT+.012:
                continue
            for one, two, three in ((a,b,c),(a,c,d)):
                slope = (two-one).cross(three-one).normalized().z
                if slope < .40:
                    material = 'rock'
                elif slope < .66:
                    material = 'verge'
                else:
                    material = 'lawn' if min(one.z,two.z,three.z) >= 30 else 'slope'
                mesh.face((one,two,three),material)
    visible = mesh.object(visible_scene, '14–61 第三饭堂及男生三区 · 山坡台地', terrain_materials())
    collision = mesh.object(collision_scene, '14–61 第三饭堂及男生三区 · 山坡碰撞')
    join_surface(visible,smooth=True)
    join_surface(collision,smooth=False)
    for obj in (visible,collision):
        obj['source_collection'] = COLLECTION
        obj['layout_source'] = '第31版确认图与随附 XYZ.csv 格网，以用户确认的最小高差校正上层台地'
    return {
        'landmark_lift_m': LANDMARK_LIFT,
        'upper_grade_m': UPPER_GRADE,
        'source_footprints': sorted(SURVEY_IDS),
        'terrain_reference': '03_模型参考/地形/XYZ.csv（随附 10 米等高线，约 30 米高程格网）',
        'reference_elevation_m': references,
        'model_ground_samples_m': {
            'third_canteen': round(height(Vector((-376.26,298.58))),3),
            'upper_plaza': round(height(Vector((-367.75,327.84))),3),
            'stair_entrance': round(height(Vector((-341.12,322.45))),3),
        },
    }
