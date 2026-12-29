"""Build the Lanxi Lake and Zhuangyuan Bridge from the migration survey lines."""

import json
from math import atan2, ceil, isfinite
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon


LAKE_ID = 628947545
BRIDGE_IDS = (628947549, 628947558)
HALF_WIDTH = 2.0
SOURCE_COLLECTION = "12  湖畔 · 教学区与场馆"


def cross(a, b):
    return a.x * b.y - a.y * b.x


def pairs(points):
    return zip(points, points[1:] + points[:1])


def left(axis):
    return Vector((-axis.y, axis.x))


def convex_hull(points):
    ordered = list(map(Vector, sorted(set(map(tuple, points)))))

    def chain(vertices):
        hull = []
        for p in vertices:
            while len(hull) > 1 and cross(hull[-1] - hull[-2], p - hull[-1]) <= 1e-6:
                hull.pop()
            hull.append(p)
        return hull[:-1]

    hull = chain(ordered) + chain(reversed(ordered))
    if len(hull) < 3:
        raise ValueError('The YEAR2 footprints lack an area')
    return hull


def segments(map_path):
    expected = {LAKE_ID: 'WATER', **dict.fromkeys(BRIDGE_IDS, 'BRIDGE')}
    found = {}
    year2 = []
    for key, kind, points in json.loads(Path(map_path).read_text(encoding='utf-8-sig')):
        if kind == 'YEAR2':
            year2.extend(points)
        if key not in expected:
            continue
        if kind != expected[key] or key in found or any(len(p) != 2 or not all(map(isfinite, p)) for p in points):
            raise ValueError(f'Invalid survey feature {key}')
        found[key] = [Vector(point) for point in points]
    if found.keys() != expected.keys():
        raise ValueError(f'Missing survey features {expected.keys() - found.keys()}')

    lake = found[LAKE_ID]
    if len(lake) < 4 or lake[0] != lake[-1]:
        raise ValueError('The Lanxi Lake shoreline must be a closed polygon')
    lake = lake[:-1]
    if sum(cross(a, b) for a, b in pairs(lake)) < 0:
        lake.reverse()

    bridges = [found[key] for key in BRIDGE_IDS]
    if any(len(line) != 3 for line in bridges) or bridges[0][1] != bridges[1][1]:
        raise ValueError('The two bridge lines must share their center point')
    center = bridges[0][1]
    arms = [end - center for line in bridges for end in (line[0], line[-1])]
    arms.sort(key=lambda arm: atan2(arm.y, arm.x))
    return lake, center, arms, convex_hull(year2)


class MeshParts:
    def __init__(self):
        self.vertices = []
        self.faces = []
        self.materials = []

    def prism(self, points, heights, thickness, material=0):
        if len(points) != len(heights):
            raise ValueError('Point and height counts differ')
        if sum(cross(a, b) for a, b in pairs(points)) <= 0:
            raise ValueError('Expected counterclockwise footprint')
        start = len(self.vertices)
        for depth in (0, thickness):
            self.vertices.extend((p.x, p.y, z - depth) for p, z in zip(points, heights))
        top = list(range(start, start + len(points)))
        bottom = [i + len(points) for i in top]
        self.faces.extend([top, bottom[::-1], *[(a, c, d, b) for (a, b), (c, d) in zip(pairs(top), pairs(bottom))]])
        self.materials.extend([material] * (2 + len(points)))

    def beam(self, a, b, half_width, top_a, top_b, thickness, material=0):
        offset = left((b - a).normalized()) * half_width
        points = [a - offset, b - offset, b + offset, a + offset]
        self.prism(points, [top_a, top_b, top_b, top_a], thickness, material)

    def make_object(self, collection, name, transform, materials=()):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([transform @ Vector(vertex) for vertex in self.vertices], [], self.faces)
        mesh.update()
        mesh.validate(verbose=False)
        for material in materials:
            mesh.materials.append(material)
        if materials:
            for polygon, material_index in zip(mesh.polygons, self.materials):
                polygon.material_index = material_index
        obj = bpy.data.objects.new(name, mesh)
        obj['source_object'] = name
        obj['source_collection'] = SOURCE_COLLECTION
        collection.objects.link(obj)
        return obj


def water_surface(shore, level):
    surface = MeshParts()
    surface.vertices = [(p.x, p.y, level) for p in shore]
    points = [Vector(vertex) for vertex in surface.vertices]
    index = {tuple(p): i for i, p in enumerate(points)}
    for triangle in tessellate_polygon([points]):
        indices = [p if isinstance(p, int) else index[tuple(p)] for p in triangle]
        a, b, c = (shore[i] for i in indices)
        surface.faces.append(indices if cross(b - a, c - a) > 0 else indices[::-1])
        surface.materials.append(0)
    if len(surface.faces) != len(shore) - 2:
        raise ValueError('Lanxi Lake triangulation did not cover the entire survey polygon')
    return surface


def crossing(center, arm, shore):
    hits = []
    for a, b in pairs(shore):
        direction = b - a
        divisor = cross(arm, direction)
        if abs(divisor) < 1e-7:
            continue
        along = cross(a - center, direction) / divisor
        side = cross(a - center, arm) / divisor
        if 0 < along < 1 and 0 <= side <= 1:
            hits.append(along * arm.length)
    if not hits:
        raise ValueError('A surveyed bridge arm does not cross the lake bank')
    return max(hits)


def clip_interval(a, b, low, high):
    if abs(b - a) < 1e-7:
        return (0, 1) if low <= a <= high else (1, 0)
    starts, ends = sorted(((low - a) / (b - a), (high - a) / (b - a)))
    return max(starts, 0), min(ends, 1)


def shore_intervals(a, b, center, approaches):
    relative_a, relative_b = a - center, b - center
    openings = []
    for axis, distance in approaches:
        side = left(axis)
        start, end = clip_interval(relative_a.dot(axis), relative_b.dot(axis), distance - 3.5, distance + 3.5)
        lo, hi = clip_interval(relative_a.dot(side), relative_b.dot(side), -HALF_WIDTH - 0.4, HALF_WIDTH + 0.4)
        if max(start, lo) < min(end, hi):
            openings.append((max(start, lo), min(end, hi)))
    cursor = 0
    for lo, hi in sorted(openings):
        if cursor < lo:
            yield cursor, lo
        cursor = max(cursor, hi)
    if cursor < 1:
        yield cursor, 1


def partition_polygon(points, origin, inward, buffer):
    inside, outside = [], []

    def append_unique(vertices, point):
        if not vertices or (point - vertices[-1]).length_squared > 1e-10:
            vertices.append(point)

    for a, b in pairs(points):
        first = (a - origin).dot(inward) + buffer
        second = (b - origin).dot(inward) + buffer
        if (first >= 0) != (second >= 0):
            intersection = a.lerp(b, first / (first - second))
            append_unique(inside, intersection)
            append_unique(outside, intersection)
        append_unique(inside if second >= 0 else outside, b)
    for polygon in (inside, outside):
        if len(polygon) > 1 and (polygon[0] - polygon[-1]).length_squared <= 1e-10:
            polygon.pop()
    return inside, outside


def outside_school(strip, school_edges, buffer):
    # Successive half-plane differences partition the part outside the convex plot.
    if any(all((point - origin).dot(inward) < -buffer for point in strip) for origin, inward in school_edges):
        yield strip
        return
    inside = strip
    for origin, inward in school_edges:
        if len(inside) < 3:
            break
        inside, outside = partition_polygon(inside, origin, inward, buffer)
        if len(outside) >= 3 and sum(cross(a, b) for a, b in pairs(outside)) > 0.0002:
            yield outside


def stone_bank(shore, center, approaches, water_level, school_hull, school_buffer):
    parts = MeshParts()
    offsets = []
    school_edges = [(a, left((b - a).normalized())) for a, b in pairs(school_hull)]
    for i, current in enumerate(shore):
        previous = (current - shore[i - 1]).normalized()
        next_axis = (shore[(i + 1) % len(shore)] - current).normalized()
        offset = -(left(previous) + left(next_axis)) * (0.36 / max(1 + previous.dot(next_axis), 0.24))
        if offset.length > 0.8:
            offset.length = 0.8
        offsets.append(offset)

    for i, (a, b) in enumerate(pairs(shore)):
        outer_a, outer_b = a + offsets[i], b + offsets[(i + 1) % len(shore)]
        for start, end in shore_intervals(a, b, center, approaches):
            if (end - start) * (b - a).length < 0.015:
                continue
            strip = [a.lerp(b, end), a.lerp(b, start), outer_a.lerp(outer_b, start), outer_a.lerp(outer_b, end)]
            for section in outside_school(strip, school_edges, school_buffer):
                parts.prism(section, [water_level + 0.12] * len(section), 0.52)
    return parts


def central_corner(center, axis, following):
    edge = left(axis) * HALF_WIDTH
    next_edge = -left(following) * HALF_WIDTH
    return center + edge + axis * (cross(next_edge - edge, following) / cross(axis, following))


def bridge_parts(shore, center, arms, water_level, deck_level):
    deck = MeshParts()
    rails = MeshParts()
    rail_colliders = MeshParts()
    axes = [arm.normalized() for arm in arms]
    corners = [central_corner(center, axis, following) for axis, following in pairs(axes)]
    deck.prism(corners, [deck_level] * len(corners), 0.25)
    approaches = []

    for index, (arm, axis) in enumerate(zip(arms, axes)):
        distance = crossing(center, arm, shore)
        approaches.append((axis, distance))
        ramp = min(arm.length - 6.0, distance - 1.0)
        shore_deck = deck_level * (arm.length - distance) / (arm.length - ramp)
        if shore_deck < water_level + 0.035:
            raise ValueError('A bridge ramp would dip below the visible water at the bank')
        side = left(axis) * HALF_WIDTH
        sections = [(corners[index - 1], corners[index], deck_level),
                    (center + axis * ramp - side, center + axis * ramp + side, deck_level),
                    (center + arm - side, center + arm + side, 0.0)]

        for section, (a, b) in enumerate(zip(sections, sections[1:])):
            low_a, high_a, top_a = a
            low_b, high_b, top_b = b
            deck.prism([low_a, low_b, high_b, high_a], [top_a, top_b, top_b, top_a], 0.25, section)
            for p, q in ((low_a, low_b), (high_a, high_b)):
                rail_colliders.beam(p, q, 0.065, top_a + 1.02, top_b + 1.02, 1.02)
                for elevation in (0.48, 0.98):
                    rails.beam(p, q, 0.065, top_a + elevation, top_b + elevation, 0.11)
                posts = ceil((q - p).length / 2.7)
                for step in range(posts + (section == len(sections) - 2)):
                    t = step / posts
                    point = p.lerp(q, t)
                    height = top_a + (top_b - top_a) * t
                    rails.beam(point - axis * 0.065, point + axis * 0.065, 0.065, height + 1.02, height + 1.02, 1.02)

    return approaches, deck, rails, rail_colliders


def material(name, color, roughness):
    result = bpy.data.materials.get(name)
    if result is None:
        result = bpy.data.materials.new(name)
        result.diffuse_color = (*color, 1)
        result.use_nodes = True
        surface = result.node_tree.nodes.get('Principled BSDF')
        surface.inputs['Base Color'].default_value = (*color, 1)
        surface.inputs['Roughness'].default_value = roughness
    return result


def build_lanxi(
    scene, map_path, map_to_world, *, water_level=0.14, deck_level=0.75,
    collision_scene=None, year2_buffer=1.5, year2_geometry=(),
):
    """Return lists of render and collision objects created in the supplied scenes."""
    transform = Matrix(map_to_world)
    if len(transform) != 4 or len(transform[0]) != 4 or transform.to_3x3().determinant() <= 0:
        raise ValueError('Expected an orientation-preserving 4 × 4 survey matrix')
    if not isfinite(year2_buffer) or year2_buffer < 0:
        raise ValueError('Expected a nonnegative YEAR2 buffer in survey meters')
    shore, center, arms, school_hull = segments(map_path)
    if year2_geometry:
        # Columns and plinths can protrude beyond the three surveyed roof outlines.
        # Refine the clipping boundary with already positioned near-ground mesh points.
        world_to_map = transform.inverted()
        school_points = list(school_hull)
        for mesh in year2_geometry:
            world_to_survey = world_to_map @ mesh.matrix_world
            survey_points = (world_to_survey @ vertex.co for vertex in mesh.data.vertices)
            school_points.extend(Vector((p.x, p.y)) for p in survey_points if p.z <= water_level + 0.75)
        school_hull = convex_hull(school_points)
    approaches, deck, rails, rail_colliders = bridge_parts(shore, center, arms, water_level, deck_level)
    water = water_surface(shore, water_level)
    bank = stone_bank(shore, center, approaches, water_level, school_hull, year2_buffer)

    visible_collection = bpy.data.collections.new('v31 · 兰溪湖与状元桥')
    scene.collection.children.link(visible_collection)
    collision_collection = bpy.data.collections.new('v31 · 状元桥与石岸碰撞')
    (collision_scene or scene).collection.children.link(collision_collection)

    water_color = material('v31 · 兰溪湖水', (0.036, 0.244, 0.277), 0.32)
    rock = material('v31 · 灰花岗岩', (0.42, 0.44, 0.41), 0.83)
    timber = material('v31 · 桥面木板', (0.355, 0.125, 0.048), 0.78)
    railing = material('v31 · 实木栏杆', (0.147, 0.048, 0.021), 0.76)
    visible = [
        water.make_object(visible_collection, 'v31 · 兰溪湖水', transform, [water_color]),
        bank.make_object(visible_collection, 'v31 · 兰溪石岸', transform, [rock]),
        deck.make_object(visible_collection, 'v31 · 状元桥桥面与缓坡', transform, [timber, rock]),
        rails.make_object(visible_collection, 'v31 · 状元桥栏杆', transform, [railing]),
    ]
    collision = [
        bank.make_object(collision_collection, 'v31 · 兰溪石岸碰撞', transform),
        deck.make_object(collision_collection, 'v31 · 状元桥桥面碰撞', transform),
        rail_colliders.make_object(collision_collection, 'v31 · 状元桥栏杆碰撞', transform),
    ]
    return visible, collision
