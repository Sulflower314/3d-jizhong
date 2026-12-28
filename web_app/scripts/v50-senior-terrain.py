"""Grade the senior teaching courts and paths against the v31 plan outlines."""

import json
from math import cos, pi, sin
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.geometry import convex_hull_2d


SCIENCE_SITE = 630760451
ARTS_WINGS = {-905, -906, -907, -908}
NORTH_LANE = 1312371949
STAIR_SURVEY = -5
SCIENCE_GRADE = 1.62
ARTS_GRADE = .22
TERRAIN_EDGE = -.52
UPPER_GRADE = 31.82
LOWER_LANDING = .214
STAIR_FLIGHT_COUNT = 8
STAIR_RISERS_PER_FLIGHT = 22
COLLECTION = '13  北区 · 教学与生活区'


def site_data(path, transform):
    keys = {SCIENCE_SITE, NORTH_LANE, STAIR_SURVEY, *ARTS_WINGS}
    shapes = {
        key: [(transform @ Vector((x, y, 0))).to_2d() for x, y in points]
        for key, _, points in json.loads(Path(path).read_text(encoding='utf-8-sig'))
        if key in keys
    }
    if shapes.keys() != keys:
        raise ValueError('Missing a v31 senior teaching area outline or route')
    return shapes


def top(point, height):
    return Vector((point[0], point[1], height))


def deck(mesh, points, height, apron, verge):
    points = list({tuple(point): point for point in points}.values())
    indices = convex_hull_2d(points)
    hull = [points[index] for index in indices]
    center = sum(hull, Vector((0, 0))) / len(hull)
    directions = [(point - center).normalized() for point in hull]
    inner = [point + direction * apron for point, direction in zip(hull, directions)]
    outer = [point + direction * verge for point, direction in zip(inner, directions)]
    mesh.polygon(inner, height, 'court')
    for i, point in enumerate(outer):
        following = (i + 1) % len(outer)
        mesh.face((top(point, TERRAIN_EDGE), top(outer[following], TERRAIN_EDGE),
                   top(inner[following], height), top(inner[i], height)), 'grass')


def grading_line(mesh, stations, width, verge):
    """Sweep a graded paved strip with sloped grass shoulders along a walk route."""
    axes = [(b - a).to_2d().normalized() for a, b in zip(stations, stations[1:])]
    sections = []
    for index, point in enumerate(stations):
        entering = axes[max(0, index - 1)]
        leaving = axes[min(index, len(axes) - 1)]
        direction = (entering + leaving).normalized()
        lateral = Vector((-direction.y, direction.x)) / max(.6, direction.dot(entering))
        offsets = (width / 2 + verge, width / 2, -width / 2, -width / 2 - verge)
        heights = (TERRAIN_EDGE, point.z, point.z, TERRAIN_EDGE)
        sections.append([top(point.to_2d() + lateral * offset, height) for offset, height in zip(offsets, heights)])
    for start, end in zip(sections, sections[1:]):
        for i, material in enumerate(('grass', 'walk', 'grass')):
            mesh.face((start[i], start[i+1], end[i+1], end[i]), material)


def terrain_materials():
    values = {
        'grass': ('文理楼坡地草坪', (.105, .161, .079)),
        'court': ('文理楼浅灰场坪', (.34, .32, .28)),
        'walk': ('文理楼间铺装', (.40, .38, .33)),
        'stairs': ('广场下行楼梯浅灰石阶', (.42, .40, .36)),
        'rail': ('广场下行楼梯灰色护栏', (.16, .19, .19)),
        'pebble': ('文科楼庭院暖灰卵石', (.29, .22, .15)),
        'pebble_edge': ('文科楼庭院深色卵石线', (.091, .104, .110)),
        'furniture': ('文科楼庭院深灰石桌凳', (.16, .18, .18)),
    }
    palette = {}
    for key, (name, rgb) in values.items():
        material = bpy.data.materials.new(name)
        material.diffuse_color = (*rgb, 1)
        material.use_nodes = True
        shader = material.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = (*rgb, 1)
        shader.inputs['Roughness'].default_value = .94
        palette[key] = material
    return palette


def add_arts_court(geometry, visible, collision, shapes):
    rings = [shapes[key][:-1] for key in sorted(ARTS_WINGS,reverse=True)]
    outline = [point for ring in rings for point in ring]
    center = sum(outline,Vector((0,0)))/len(outline)
    wing = min((b-a for a,b in geometry.edges(rings[0])),key=lambda edge:edge.length)
    frame = geometry.Frame(center,wing if wing.y>0 else -wing)
    half_span = min(max(abs((point-center).dot(axis)) for point in outline)
                    for axis in (frame.right,frame.front))-wing.length
    reach = min(8.0,half_span-1.15)
    if reach<4.1:
        raise ValueError('Insufficient width for the photographic arts courtyard paving')

    ground = ARTS_GRADE-.018
    pattern_z = ground+.013
    for angle in (pi/4,3*pi/4,5*pi/4,7*pi/4):
        radial = Vector((cos(angle),sin(angle)))
        cross = Vector((-radial.y,radial.x))

        def spoke(t, offset, z):
            curve = radial*(2.13+(reach-2.13)*t)+cross*(.58*sin(pi*t)+offset)
            return frame.point(curve.x,curve.y,z)

        for i in range(24):
            t,u = i/24,(i+1)/24
            for material,width,z in (('pebble_edge',.39,pattern_z),('pebble',.30,pattern_z+.003)):
                visible.face((spoke(t,-width,z),spoke(u,-width,z),
                              spoke(u,width,z),spoke(t,width,z)),material)

    for inner,outer,material in ((.62,1.11,'pebble'),(1.11,1.56,'pebble_edge'),
                                 (1.56,2.02,'pebble'),(2.02,2.14,'pebble_edge')):
        for i in range(64):
            a,b = i*2*pi/64,(i+1)*2*pi/64
            visible.face([frame.point(radius*cos(t),radius*sin(t),pattern_z+.006)
                          for radius,t in ((inner,a),(outer,a),(outer,b),(inner,b))],material)

    def stone_piece(x,y,profile):
        rings = [[frame.point(x+radius*cos(i*2*pi/24),y+radius*sin(i*2*pi/24),ground+height)
                  for i in range(24)] for radius,height in profile]
        for low,high in zip(rings,rings[1:]):
            for i in range(24):
                j = (i+1)%24
                visible.face((low[i],low[j],high[j],high[i]),'furniture')
        visible.polygon([p.to_2d() for p in rings[-1]],rings[-1][0].z,'furniture')
        radius,height = profile[-1]
        collision.prism(frame.rect(x,y,radius*1.76,radius*1.76),ground,ground+height,'furniture')

    table = (3.75,2.35)
    stone_piece(*table,((.36,0),(.34,.12),(.16,.31),(.16,.59),(.73,.63),(.73,.72)))
    for dx,dy in ((1.18,0),(0,1.13),(0,-1.13)):
        stone_piece(table[0]+dx,table[1]+dy,
                    ((.24,0),(.22,.12),(.15,.24),(.27,.32),(.27,.39)))
    return {
        'table': frame.point(*table,ground+.72),
        'camera_pos': frame.point(-4.5,-8.4,3.4),
        'camera_target': frame.point(1.25,5.4,4.1),
        'walk_pos': frame.point(-4.1,-7.7,ground),
    }


def build_upper_stairs(visible_scene, collision_scene, survey, geometry, palette):
    # Follow the arrow's endpoints via the old plaza opening. Consecutive runs
    # switch back at different elevations without covering the paths underneath.
    start = survey[0] + Vector((-.55, -6.14))
    end = survey[-1]
    first_x, last_x = start.x + 3.80, end.x - 2.17
    width, tread_depth, landing_depth = 3.10, .34, 2.50
    south = start.y + .70
    north = south + STAIR_RISERS_PER_FLIGHT*tread_depth
    spacing = (last_x-first_x)/(STAIR_FLIGHT_COUNT-1)
    risers = STAIR_FLIGHT_COUNT*STAIR_RISERS_PER_FLIGHT
    rise = (UPPER_GRADE-LOWER_LANDING)/risers
    if spacing <= width or not 0 < rise <= .18:
        raise ValueError('The switchback stairs do not fit the site and step dimensions')

    visible, collision = geometry.Mesh(), geometry.Mesh()

    def slab(left, right, a, b, height, *, steps=False):
        low, high = sorted((a, b))
        outline = [Vector(p) for p in ((left, low), (right, low), (right, high), (left, high))]
        visible.prism(outline, height-.37, height, 'stairs')
        if not steps:
            collision.prism(outline, height-.37, height, 'stairs')

    def flight_collision(left, right, enter, leave, upper, lower):
        # A capsule needs more clearance than the narrow treads give the
        # character controller on ascent. Follow the nosings with one slope.
        outline = [Vector(p) for p in ((left, enter), (right, enter), (right, leave), (left, leave))]
        grades = [upper, upper, lower, lower]
        collision.prism(outline, [height-.37 for height in grades], grades, 'stairs')

    def rail(a, b):
        handrail = Vector((0, 0, 1.06))
        geometry.tube(visible, a+handrail, b+handrail, .052, 'rail')
        geometry.tube(collision, a+handrail, b+handrail, .060, 'rail', sides=6)
        bays = max(1, round((a-b).length/1.38))
        for i in range(bays+1):
            foot = a.lerp(b, i/bays)
            geometry.tube(visible, foot-Vector((0, 0, .17)), foot+handrail, .048, 'rail', sides=8)

    def landing_piers(left, right, y, height):
        for x in (left+.25, right-.25):
            geometry.beam(visible, Vector((x-.26, y, height-.20)), Vector((x+.26, y, height-.20)),
                          .52, height-TERRAIN_EDGE, 'stairs')
            geometry.beam(collision, Vector((x-.23, y, height-.21)), Vector((x+.23, y, height-.21)),
                          .46, height-TERRAIN_EDGE, 'stairs')

    slab(start.x-.12, first_x+width/2, south-landing_depth, south, UPPER_GRADE-.006)
    rail(Vector((start.x-.04, south-landing_depth+.10, UPPER_GRADE)),
         Vector((first_x+width/2-.10, south-landing_depth+.10, UPPER_GRADE)))
    route = [top(start, UPPER_GRADE), Vector((first_x, start.y, UPPER_GRADE))]
    for flight in range(STAIR_FLIGHT_COUNT):
        center = first_x + flight*spacing
        left, right = center-width/2, center+width/2
        travels_north = flight % 2 == 0
        enter, leave = (south, north) if travels_north else (north, south)
        direction = 1 if travels_north else -1
        upper = UPPER_GRADE - flight*STAIR_RISERS_PER_FLIGHT*rise
        lower = upper - STAIR_RISERS_PER_FLIGHT*rise
        route.extend([Vector((center, enter, upper)), Vector((center, leave, lower))])
        for step in range(STAIR_RISERS_PER_FLIGHT):
            a = enter + step*direction*tread_depth
            b = a + direction*tread_depth
            slab(left, right, a, b, upper-(step+1)*rise, steps=True)
        flight_collision(left, right, enter, leave, upper, lower)
        for x in (left+.11, right-.11):
            rail(Vector((x, enter, upper)), Vector((x, leave, lower)))
        if flight == STAIR_FLIGHT_COUNT-1:
            slab(left, end.x+.55, south-landing_depth, south, LOWER_LANDING)
            break

        landing_end = leave+direction*landing_depth
        outer = right+spacing
        slab(left, outer, leave, landing_end, lower)
        guard_edge = landing_end-direction*.10
        for x in (left+.11, outer-.11):
            rail(Vector((x, leave, lower)), Vector((x, guard_edge, lower)))
        rail(Vector((left+.11, guard_edge, lower)), Vector((outer-.11, guard_edge, lower)))
        landing_piers(left, outer, landing_end-direction*.30, lower)
        midpoint = leave+direction*landing_depth/2
        route.extend([Vector((center, midpoint, lower)), Vector((center+spacing, midpoint, lower))])

    route.extend([Vector((last_x, end.y, LOWER_LANDING)), top(end, LOWER_LANDING)])
    for obj in (visible.object(visible_scene, '62 广场下行楼梯 · 石阶和护栏', palette),
                collision.object(collision_scene, '62 广场下行楼梯 · 步行碰撞')):
        obj['source_collection'] = COLLECTION
        obj['layout_source'] = '第31版确认图 · 62号下行方向与用户确认的上层、理科楼地面高差'

    run = sum((b-a).to_2d().length for a, b in zip(route, route[1:]))
    target = route[len(route)//2]
    return {
        'position': [round(target.x, 3), round(target.z, 3), round(-target.y, 3)],
        'start': [round(start.x, 3), UPPER_GRADE, round(-start.y, 3)],
        'end': [round(end.x, 3), LOWER_LANDING, round(-end.y, 3)],
        'run_m': round(run, 3),
        'rise_m': round(UPPER_GRADE-LOWER_LANDING, 3),
        'risers': risers,
        'flight_count': STAIR_FLIGHT_COUNT,
        'tread_depth_m': tread_depth,
        'intermediate_landings': STAIR_FLIGHT_COUNT-1,
        'route': [[round(p.x, 3), round(p.z, 3), round(-p.y, 3)] for p in route],
    }


def build_senior_terrain(visible_scene, collision_scene, map_path, projected, geometry):
    """Connect the two building pads and the existing lower stair approach."""
    shapes = site_data(map_path, projected)
    science = shapes[SCIENCE_SITE][:-1]
    arts = [point for key in sorted(ARTS_WINGS) for point in shapes[key][:-1]]
    north_wing = shapes[-907][:-1]
    arts_gate = sum(sorted(north_wing, key=lambda point: point.y)[-2:], Vector((0, 0))) / 2
    science_west = min(point.x for point in science)
    science_mouth = Vector((science_west + 4.1, (science[11].y + science[12].y) / 2))
    stair_foot = shapes[STAIR_SURVEY][-1]
    lane = min(shapes[NORTH_LANE], key=lambda point: point.x)

    court_route = (
        top(arts_gate, ARTS_GRADE-.03),
        top(arts_gate + Vector((0, 5.6)), ARTS_GRADE-.025),
        top((-284.8, 267.5), .61),
        top((-288.6, 285.0), 1.23),
        top((-288.7, science_mouth.y-3.0), SCIENCE_GRADE-.04),
        top(science_mouth, SCIENCE_GRADE-.034),
    )
    stair_route = (
        top(stair_foot + Vector((-1.1, .18)), LOWER_LANDING-.004),
        top(stair_foot, LOWER_LANDING-.002),
        top((-301.7, 321.2), .40),
        top((-294.3, 314.0), .92),
        top((-290.7, science_mouth.y+4.1), SCIENCE_GRADE-.13),
        top((-285.6, science_mouth.y-2.3), SCIENCE_GRADE-.05),
    )
    lane_route = (
        top(lane + Vector((-1.0, -.18)), -.174),
        top(lane + Vector((0, -2.8)), .218),
        top((-291.0, 327.0), .30),
        top((-294.5, 320.0), .48),
        top((-294.0, 314.5), .89),
    )

    mesh = geometry.Mesh()
    deck(mesh, science, SCIENCE_GRADE-.025, 1.35, 4.7)
    deck(mesh, arts, ARTS_GRADE-.018, 1.18, 2.7)
    grading_line(mesh, court_route, 4.2, 4.0)
    grading_line(mesh, stair_route, 4.0, 3.9)
    grading_line(mesh, lane_route, 3.5, 3.5)
    palette = terrain_materials()
    visible = mesh.object(visible_scene, '12–16 高三文理教学区 · 场坪和步道', palette)
    collider = mesh.object(collision_scene, '12–16 高三文理教学区 · 场坪和步道碰撞')
    for obj in (visible, collider):
        obj['source_collection'] = COLLECTION
        obj['layout_source'] = '第31版地图 · 12号理科楼、16号文科楼、62号下行楼梯与等高线走势'
    furnishings, furniture_collision = geometry.Mesh(), geometry.Mesh()
    court = add_arts_court(geometry,furnishings,furniture_collision,shapes)
    courtyard = furnishings.object(visible_scene,'16 高三文科楼 · 卵石庭院与石桌凳',palette)
    courtyard_collider = furniture_collision.object(collision_scene,'16 高三文科楼 · 石桌凳碰撞')
    for obj in (courtyard,courtyard_collider):
        obj['source_collection'] = COLLECTION
        obj['layout_source'] = '第31版文科楼院区与用户提供的庭院实拍，铺装与桌凳按照片估算'

    def three(point):
        return [round(point.x, 3), round(point.z, 3), round(-point.y, 3)]

    return {
        'science_grade_m': SCIENCE_GRADE,
        'arts_grade_m': ARTS_GRADE,
        'courtyard': {key:three(point) for key,point in court.items()},
        'court_route': [three(point) for point in court_route],
        'stair_route': [three(point) for point in stair_route],
        'north_lane_route': [three(point) for point in lane_route],
        'source_footprints': [SCIENCE_SITE, *sorted(ARTS_WINGS), STAIR_SURVEY, NORTH_LANE],
        'stairs': build_upper_stairs(visible_scene, collision_scene, shapes[STAIR_SURVEY], geometry, palette),
    }
