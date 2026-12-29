"""Rebuild the new science hall on the v31 footprints using the lake photos."""

import json
from math import cos, pi, sin
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.geometry import convex_hull_2d


SOURCE = '29 新科学馆'
COLLECTION = '12  湖畔 · 教学区与场馆'
MAIN_LEVELS = 4
STOREY = 3.38
PLATFORM = 2.25
BRIDGE_IDS = {628947549, 628947558}
LAKE_ID = 628947545
# Geographical easting and northing, before the atlas's horizontal rotation.
SITE_OFFSET = (-10.0, 11.0)
PALETTE = {
    'brick': ('红砖', '#9c6158', .82),
    'brick_dark': ('深红砖柱', '#84514b', .84),
    'mortar': ('砖缝', '#b4877b', .88),
    'stone': ('浅灰石基', '#9d9f98', .78),
    'cream': ('米白横带与檐底', '#dfd5bb', .72),
    'timber': ('檐底浅金木椽', '#b49465', .79),
    'window': ('深蓝灰玻璃', '#355568', .35),
    'frame': ('深色窗框与百叶', '#373733', .72),
    'roof': ('绿色琉璃坡屋面', '#346950', .52),
    'rib': ('琉璃瓦陇', '#4d7b58', .46),
    'ridge': ('深绿正脊', '#295241', .51),
    'path': ('花岗岩坡道', '#b2aea1', .84),
    'clock': ('钟面', '#efe5cb', .64),
}


def linear_rgb(hex_color):
    levels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    return tuple(value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in levels)


def materials():
    result = {}
    for key, (label, color, roughness) in PALETTE.items():
        name = f'新科学馆 · {label}'
        material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        rgba = (*linear_rgb(color), 1)
        material.diffuse_color = rgba
        material.use_nodes = True
        shader = material.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = rgba
        shader.inputs['Roughness'].default_value = roughness
        result[key] = material
    return result


class Mesh:
    def __init__(self):
        self.vertices = []
        self.faces = []
        self.surfaces = []

    def face(self, points, surface):
        start = len(self.vertices)
        self.vertices.extend(points)
        self.faces.append(tuple(range(start, len(self.vertices))))
        self.surfaces.append(surface)

    def prism(self, outline, bottom, top, surface):
        if isinstance(top, (float, int)):
            top = [top] * len(outline)
        if isinstance(bottom, (float, int)):
            bottom = [bottom] * len(outline)
        upper = [(p.x, p.y, z) for p, z in zip(outline, top)]
        lower = [(p.x, p.y, z) for p, z in zip(outline, bottom)]
        self.face(upper, surface)
        self.face(lower[::-1], surface)
        for index in range(len(outline)):
            next_index = (index + 1) % len(outline)
            self.face((lower[index], lower[next_index], upper[next_index], upper[index]), surface)

    def object(self, scene, suffix, transform, palette=None):
        name = f'{SOURCE} · {suffix}'
        data = bpy.data.meshes.new(name)
        data.from_pydata([transform @ Vector(p) for p in self.vertices], [], self.faces)
        data.update()
        if palette:
            keys = dict.fromkeys(self.surfaces)
            indices = {key: index for index, key in enumerate(keys)}
            for key in keys:
                data.materials.append(palette[key])
            for poly, surface in zip(data.polygons, self.surfaces):
                poly.material_index = indices[surface]
        ob = bpy.data.objects.new(name, data)
        ob['source_object'] = name
        ob['source_collection'] = COLLECTION
        ob['layout_source'] = '迁移包第31版 SCI_NEW / 兰溪湖实拍'
        scene.collection.objects.link(ob)
        return ob


class Frame:
    def __init__(self, ring):
        self.center = sum(ring, Vector((0, 0))) / len(ring)
        edges = [b - a for a, b in zip(ring, ring[1:] + ring[:1])]
        self.axis = max(edges, key=lambda edge: edge.length_squared).normalized()
        self.left = Vector((-self.axis.y, self.axis.x))
        uv = [self.local(point) for point in ring]
        self.length = max(u for u, _ in uv) - min(u for u, _ in uv)
        self.depth = max(v for _, v in uv) - min(v for _, v in uv)

    def local(self, point):
        relative = point - self.center
        return relative.dot(self.axis), relative.dot(self.left)

    def point(self, u, v):
        return self.center + self.axis * u + self.left * v

    def rect(self, length, depth):
        u, v = length / 2, depth / 2
        return [self.point(a, b) for a, b in ((-u, -v), (u, -v), (u, v), (-u, v))]


def closed_ring(points):
    if len(points) != 5 or points[0] != points[-1]:
        raise ValueError('SCI_NEW expects closed four-point footprints')
    return [Vector(point) for point in points[:-1]]


def survey(map_path, transform):
    shapes = json.loads(Path(map_path).read_text(encoding='utf-8-sig'))
    shift = Vector(SITE_OFFSET)
    science = {key: Frame([point+shift for point in closed_ring(points)])
               for key, layer, points in shapes if layer == 'SCI_NEW'}
    if science.keys() != {-259, -260, -261, -262, -263}:
        raise ValueError('Missing one of the five v31 science hall footprints')
    bridges = [[Vector(point) for point in points] for key, layer, points in shapes
               if key in BRIDGE_IDS and layer == 'BRIDGE']
    if len(bridges) != 2 or any(len(line) != 3 for line in bridges):
        raise ValueError('Missing Zhuangyuan Bridge approach survey')
    shore = next((points for key, layer, points in shapes if key == LAKE_ID and layer == 'WATER'), [])
    if len(shore) < 4 or shore[0] != shore[-1]:
        raise ValueError('Missing the closed Lanxi shoreline survey')
    ends = [(line[index], (line[index]-line[1]).normalized()) for line in bridges for index in (0, 2)]
    bridge_end, bridge_axis = max(ends, key=lambda end: (transform @ end[0].to_3d()).y)
    return science, bridges, bridge_end, bridge_axis, [Vector(point) for point in shore[:-1]]


def ring_edges(points):
    return zip(points, points[1:] + points[:1])


def inside_ring(point, edges):
    return sum((a.y > point.y) != (b.y > point.y)
               and point.x < a.x+(b.x-a.x)*(point.y-a.y)/(b.y-a.y) for a,b in edges) % 2 != 0


def segment_distance(a,b,c,d):
    def cross(left,right):
        return left.x*right.y-left.y*right.x

    def point_distance(point, start, end):
        direction = end-start
        along = max(0, min(1, (point-start).dot(direction)/direction.length_squared))
        return (point-start-along*direction).length

    ab, cd = b-a, d-c
    det = cross(ab,cd)
    if abs(det) > 1e-8 and 0 <= cross(c-a,cd)/det <= 1 and 0 <= cross(c-a,ab)/det <= 1:
        return 0.0
    return min(point_distance(a,c,d), point_distance(b,c,d), point_distance(c,a,b), point_distance(d,a,b))


def shore_gap(outline, shore):
    ground, water = list(ring_edges(outline)), list(ring_edges(shore))
    if inside_ring(outline[0], water) or inside_ring(shore[0], ground):
        return 0.0
    return min(segment_distance(a,b,c,d) for a,b in ground for c,d in water)


def beam(mesh, a, b, half_width, low, high, surface):
    delta = b - a
    if delta.length < .01:
        return
    side = Vector((-delta.y, delta.x)).normalized() * half_width
    mesh.prism([a-side, b-side, b+side, a+side], low, high, surface)


def facade(mesh, a, b, levels, skip=()):
    direction = (b - a).normalized()
    toward = Vector((direction.y, -direction.x))
    length = (b - a).length
    margin = min(.92, length / 12)
    bays = max(2, round((length - 2 * margin) / 3.2))
    bay = (length - 2 * margin) / bays

    def strip(start, end, depth, low, high, surface, thickness=.045):
        origin = a + toward * depth
        beam(mesh, origin+direction*start, origin+direction*end, thickness, low, high, surface)

    def active(start, end, floor):
        return floor > 0 or not any(start < high and end > low for low, high in skip)

    for floor in range(levels):
        base = PLATFORM + floor * STOREY
        for low, high in ((0, length),) if floor else complement(length, skip):
            strip(low, high, .03, base+.15, base+.32, 'stone' if floor == 0 else 'cream', .07)
            strip(low, high, .025, base+2.46, base+2.60, 'cream', .07)
            for level in (.58, .81, 1.04, 1.27, 1.50, 1.73, 1.96, 2.19, 2.88, 3.11):
                strip(low, high, .012, base+level, base+level+.008, 'mortar', .014)

        for index in range(bays):
            left = margin + index * bay + .18
            right = margin + (index + 1) * bay - .18
            if not active(left, right, floor):
                continue
            mid = (left + right) / 2
            strip(left-.09, right+.09, .075, base+.99, base+2.41, 'frame')
            strip(left, right, .13, base+1.06, base+2.37, 'window', .026)
            strip(left, right, .158, base+1.86, base+1.91, 'frame', .018)
            strip(mid-.028, mid+.028, .158, base+1.06, base+2.37, 'frame', .018)
            if (index == bays-1 or index == 0) and length > 26:
                for level in range(9):
                    z = base+.34+level*.31
                    strip(right+.05, right+.28, .11, z, z+.066, 'frame', .075)


def complement(length, gaps):
    cursor = 0
    for lo, hi in sorted(gaps):
        if lo > cursor:
            yield cursor, lo
        cursor = hi
    if cursor < length:
        yield cursor, length


def roof(mesh, frame, eave, rise=2.8, tower=False):
    u, v = frame.length / 2 + .74, frame.depth / 2 + .7

    def vertex(x, y, z):
        p = frame.point(x, y)
        return p.x, p.y, z

    def ring(x, y, z, lift=0):
        return [vertex(a, b, z+lift) for a, b in ((-x, -y), (x, -y), (x, y), (-x, y))]

    def shell(lower, upper, surface):
        for i in range(4):
            following = (i + 1) % 4
            mesh.face((lower[i], lower[following], upper[following], upper[i]), surface)

    mesh.prism(frame.rect(frame.length + 1.35, frame.depth + 1.23), eave-.33, eave, 'cream')
    lip = ring(u, v, eave+.14, .07)
    hip = ring(u - min(1.15, u*.24), v*.64, eave+rise*.43)
    shell(lip, hip, 'roof')
    ridge_x = u * (.11 if tower else .70)
    ridge_y = .105
    ridge_z = eave + rise
    ridge = ring(ridge_x, ridge_y, ridge_z)
    upper_eave = hip if tower else ring(ridge_x, v*.48, eave+rise*.57)
    if not tower:
        shell(hip, upper_eave, 'roof')
    for index in (0, 2):
        following = (index + 1) % 4
        mesh.face((upper_eave[index], upper_eave[following], ridge[following], ridge[index]), 'roof')
    # Light gable panels sit over the low hipped skirts of the xieshan roof.
    for index in (1, 3):
        sign = 1 if index == 1 else -1
        following = (index + 1) % 4
        mesh.face((upper_eave[index], upper_eave[following], ridge[following], ridge[index]), 'roof' if tower else 'cream')
        if not tower:
            a = frame.point(sign * (ridge_x+.05), 0)
            b = frame.point(sign * (ridge_x+.22), 0)
            beam(mesh, a, b, .8, eave+rise*.46, eave+rise*.57, 'frame')

    eave_x = u - min(1.15, u*.24)
    count = max(5, round(2 * u / .45))
    for side in (-1, 1):
        for index in range(1, count):
            fraction = 2 * index / count - 1
            p = (fraction * u, side * v, eave+.21)
            q = (fraction * eave_x, side * v*.64, eave+rise*.43)
            r = (fraction * ridge_x, side * ridge_y, ridge_z)
            middle = (fraction * ridge_x, side * v*.48, eave+rise*.57)
            points = (p, q, r) if tower else (p, q, middle, r)
            for start, end in zip(points, points[1:]):
                a = vertex(start[0]-.025, start[1], start[2]+.037)
                b = vertex(start[0]+.025, start[1], start[2]+.037)
                c = vertex(end[0]+.021, end[1], end[2]+.037)
                d = vertex(end[0]-.021, end[1], end[2]+.037)
                mesh.face((a, b, c, d) if side < 0 else (d, c, b, a), 'rib')
    beam(mesh, frame.point(-ridge_x-.12, 0), frame.point(ridge_x+.12, 0), .155, ridge_z, ridge_z+.19, 'ridge')


def wing(visible, collision, frame, levels, entrance=None):
    walls_top = PLATFORM + levels * STOREY
    length, depth = frame.length, frame.depth
    outline = frame.rect(length, depth)
    ground_segments = [(-length/2, length/2)]
    if entrance:
        u, width = entrance
        ground_segments = [(-length/2, u-width/2), (u+width/2, length/2)]
    for low, high in ground_segments:
        segment = [frame.point(u, v) for u, v in ((low, -depth/2), (high, -depth/2), (high, depth/2), (low, depth/2))]
        visible.prism(segment, -.36, PLATFORM+.39, 'stone')
        visible.prism(segment, PLATFORM+.39, PLATFORM+STOREY, 'brick')
        collision.prism(segment, -.36, PLATFORM+STOREY, 'brick')

    visible.prism(outline, PLATFORM+STOREY, walls_top, 'brick')
    collision.prism(outline, PLATFORM+STOREY, walls_top, 'brick')
    for index, a in enumerate(outline):
        skip = []
        if entrance and index in (0, 2):
            u, width = entrance
            mid = length/2 + (u if index == 0 else -u)
            skip = [(mid-width/2, mid+width/2)]
        facade(visible, a, outline[(index + 1) % 4], levels, skip=skip)
    if entrance:
        u, width = entrance
        for end in (-1, 1):
            for side in (-1, 1):
                x = u + end * (width/2+.26)
                y = side * (depth/2+.12)
                beam(visible, frame.point(x-.24, y), frame.point(x+.24, y), .32, PLATFORM, PLATFORM+STOREY, 'stone')
    roof(visible, frame, walls_top, rise=2.48 if levels == 3 else 2.92)


def clock_face(visible, a, b, top, has_window):
    axis = (b-a).normalized()
    normal = Vector((axis.y, -axis.x))
    half_width = (b-a).length / 2
    center = (a+b) * .5
    height = top - 2.65
    radius = min(1.37, half_width * .55)

    def point(x, z, depth):
        xy = center + axis*x + normal*depth
        return xy.x, xy.y, z

    def panel(left, right, low, high, depth, surface):
        visible.face([point(x, z, depth) for x, z in ((left, low), (right, low), (right, high), (left, high))], surface)

    def dial(size, depth, surface):
        visible.face([point(size*cos(angle), height+size*sin(angle), depth)
                      for angle in (2*pi*i/40 for i in range(40))], surface)

    def mark(inner, outer, angle, half, surface='frame'):
        c, s = cos(angle), sin(angle)
        visible.face([point(distance*c - width*s, height+distance*s + width*c, .125)
                      for distance, width in ((inner,-half), (outer,-half), (outer,half), (inner,half))], surface)

    border = radius + .17
    panel(-border, border, height-border, height+border, .060, 'cream')
    dial(radius, .076, 'frame')
    dial(radius-.04, .092, 'clock')
    dial(radius*.47, .105, 'timber')
    for hour in range(12):
        mark(radius*.72, radius*.88, 2*pi*hour/12, .029)
    mark(-.13, radius*.69, 1.94, .045)
    mark(-.10, radius*.51, 2.41, .053)

    upper, lower = top-4.77, PLATFORM+3.18
    band = .21
    for z in (lower-band, upper):
        panel(-half_width, half_width, z, z+band, .037, 'cream')
    glass = min(1.55, half_width*.65)
    for x in (-glass, glass):
        panel(x-band/2, x+band/2, PLATFORM+1.06, upper+band, .041, 'cream')
    if has_window:
        panel(-glass+.09, glass-.09, lower, upper, .052, 'frame')
        row_height = (upper-lower)/10
        col_width = (2*glass-.22)/4
        for row in range(10):
            for column in range(4):
                left = -glass+.11+column*col_width
                bottom = lower+row*row_height
                panel(left+.033, left+col_width-.033, bottom+.043, bottom+row_height-.043, .073, 'window')
        panel(-glass+.21, glass-.21, PLATFORM+1.06, lower-.55, .057, 'frame')


def clock_tower(visible, collision, frame, transform):
    top = PLATFORM + MAIN_LEVELS * STOREY + 1.55
    outline = frame.rect(frame.length, frame.depth)
    visible.prism(outline, -.36, PLATFORM+1.06, 'stone')
    visible.prism(outline, PLATFORM+1.06, top, 'brick')
    collision.prism(outline, -.36, top, 'brick')
    edges = list(zip(outline, outline[1:] + outline[:1]))
    centers = [transform @ ((a+b)*.5).to_3d() for a, b in edges]
    lake = min(range(4), key=lambda i: centers[i].y)
    entry = min(((lake-1)%4, (lake+1)%4), key=lambda i: centers[i].x)
    clock_face(visible, *edges[lake], top, has_window=False)
    clock_face(visible, *edges[entry], top, has_window=True)
    roof(visible, frame, top, rise=1.93, tower=True)
    for a, b in edges:
        delta = b-a
        outward = Vector((delta.y, -delta.x)).normalized()
        rafters = max(5, round(delta.length/.39))
        for i in range(rafters+1):
            foot = a.lerp(b, i/rafters)
            beam(visible, foot-outward*.05, foot+outward*.66, .06, top-.39, top-.26, 'timber')
    for corner in outline:
        direction = (corner-frame.center).normalized()
        tip = corner + direction*.96
        end = tip + direction*.15
        beam(visible, tip-direction*.33, tip, .085, [top+.15, top+.32, top+.32, top+.15],
             [top+.29, top+.47, top+.47, top+.29], 'ridge')
        beam(visible, tip, end, .074, top+.31, top+.58, 'ridge')


def approach(mesh, bridge_end, bridge_axis, entrance, through):
    # Extend the north bridge arm onto its raised bank, then turn toward the west portal.
    first = bridge_end + bridge_axis * 4.2
    points = [bridge_end, first, entrance, through]
    distance = sum((b-a).length for a, b in zip(points, points[1:3]))
    if distance < 10:
        raise ValueError('The science hall approach does not leave room for the bank slope')
    lengths = [0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + (b-a).length)
    heights = [min(1, length / distance)*PLATFORM for length in lengths]
    offsets = []
    for index, point in enumerate(points):
        previous = (point-points[index-1]).normalized() if index else (points[1]-point).normalized()
        following = (points[index+1]-point).normalized() if index < len(points)-1 else previous
        tangent = (previous + following).normalized()
        offset = Vector((-tangent.y, tangent.x)) * (1.20 / max(.5, tangent.dot(previous)))
        offsets.append(offset)
    slabs = []
    for index, (a, b) in enumerate(zip(points, points[1:])):
        low, high = heights[index], heights[index+1]
        slab = [a-offsets[index], b-offsets[index+1], b+offsets[index+1], a+offsets[index]]
        slabs.append(slab)
        mesh.prism(slab,
                   [low-.42, high-.42, high-.42, low-.42], [low, high, high, low], 'path')
    return slabs, points, heights


def court_footprint(frames, bridges):
    corners = [point for frame in frames.values() for point in frame.rect(frame.length, frame.depth)]
    court = [corners[i] for i in convex_hull_2d(corners)]
    center = sum(court, Vector((0, 0))) / len(court)
    for start, _, end in bridges:
        tangent = (end-start).normalized()
        normal = Vector((-tangent.y, tangent.x))
        if (center-start).dot(normal) < 0:
            normal = -normal
        kept = []
        for a, b in zip(court, court[1:]+court[:1]):
            da, db = ((point-start).dot(normal)-2.35 for point in (a, b))
            if da >= 0:
                kept.append(a)
            if da * db < 0:
                kept.append(a.lerp(b, da / (da-db)))
        court = kept
    if len(court) < 3:
        raise ValueError('Science hall site overlaps the surveyed bridge axes')
    if sum(a.x*b.y - a.y*b.x for a, b in zip(court, court[1:]+court[:1])) < 0:
        court.reverse()
    return court


def three(transform, point, height):
    loc = transform @ Vector((point.x, point.y, height))
    return [round(loc.x, 3), round(loc.z, 3), round(-loc.y, 3)]


def build_science(visible_scene, collision_scene, map_path, transform):
    """Add surveyed science hall approximation; return its Three.js landmark coordinates."""
    frames, bridges, bridge_end, bridge_axis, shore = survey(map_path, transform)
    west = frames[-261]
    u, v = west.local(bridge_end)
    side = 1 if v > 0 else -1
    door_u = max(-west.length*.27, min(west.length*.27, u))
    entrance = west.point(door_u, side*(west.depth/2+.34))
    through = west.point(door_u, -side*(west.depth/2+1.60))

    visible, collision, path, grounds = Mesh(), Mesh(), Mesh(), Mesh()
    wing(visible, collision, frames[-259], MAIN_LEVELS)
    wing(visible, collision, frames[-260], MAIN_LEVELS)
    wing(visible, collision, west, 3, entrance=(door_u, 3.7))
    wing(visible, collision, frames[-262], 3)
    clock_tower(visible, collision, frames[-263], transform)
    ramps, walk, heights = approach(path, bridge_end, bridge_axis, entrance, through)
    court = court_footprint(frames, bridges)
    court_clearance = shore_gap(court, shore)
    eave_clearance = min(shore_gap(frame.rect(frame.length+1.48, frame.depth+1.40), shore)
                         for frame in frames.values())
    path_clearance = min(shore_gap(slab, shore) for slab in ramps)
    if min(court_clearance,eave_clearance) < 3.0 or path_clearance < 1.0:
        raise ValueError('The science hall or its access ramp would encroach on the mapped lake shore')
    grounds.prism(court, -.36, PLATFORM-.04, 'path')

    palette = materials()
    visible.object(visible_scene, '红砖绿瓦馆舍', transform, palette)
    grounds.object(visible_scene, '场坪与中庭', transform, palette)
    grounds.object(collision_scene, '场坪碰撞', transform)
    collision.object(collision_scene, '馆舍碰撞', transform)
    path.object(visible_scene, '桥北岸接馆坡道', transform, palette)
    path.object(collision_scene, '桥北岸坡道碰撞', transform)

    at = Vector((-53.7, -13.5)) + Vector(SITE_OFFSET)
    camera = bridge_end + Vector((-11, -10)) + Vector(SITE_OFFSET)
    return {
        'name': SOURCE,
        'position': three(transform, at, PLATFORM),
        'camera_pos': three(transform, camera, 24),
        'camera_target': three(transform, at, 8),
        'entrance': three(transform, entrance, PLATFORM),
        'bridge_approach': three(transform, bridge_end, 0),
        'access_route': [three(transform, point, height) for point,height in zip(walk,heights)],
        'site_offset_east_north_m': list(SITE_OFFSET),
        'survey_shore_clearance_m': {'court': round(court_clearance, 3), 'eaves': round(eave_clearance, 3),
                                     'access_path': round(path_clearance, 3)},
        'source_footprints': [-259, -260, -261, -262, -263],
    }
