"""Fit the middle teaching row's open-well staircase to its saved storeys."""

from math import ceil

from mathutils import Matrix, Vector
from mathutils.geometry import convex_hull_2d


GRADE_TWO = '定位 · 22 高二 · '
UP = Vector((0, 0, 1))
WIDTH = 2.30
STAIR_DEPTH = 7.00
STAIR_SPAN = 6.72
WALK_WIDTH = 3.50
RISERS_PER_FLIGHT = 7
RAIL_INSET = .082
HANDRAIL_RADIUS = .047


def classroom_door_face(obj, transform, forward):
    vertices = [(transform @ obj.matrix_world @ v.co).to_2d() for v in obj.data.vertices]
    outline = [vertices[i] for i in convex_hull_2d(vertices)]
    front = sorted(outline,key=lambda p:p.dot(forward.to_2d()))[-2:]
    return (front[0]+front[1]).to_3d()/2


def floor_outline(obj, source_to_local):
    vertices = [source_to_local @ obj.matrix_world @ vertex.co for vertex in obj.data.vertices]
    high = max(p.z for p in vertices)
    upper = [p.to_2d() for p in vertices if abs(p.z-high) < .001]
    outline = [upper[index] for index in convex_hull_2d(upper)]
    if len(outline) != 4:
        raise ValueError(f'Expected a rectangular landing in {obj.name}')
    return outline, min(p.z for p in vertices), high


def clip(points, axis, limit, side):
    output = []
    for a,b in zip(points, points[1:] + points[:1]):
        da, db = side*(a[axis]-limit), side*(b[axis]-limit)
        if (da >= 0) != (db >= 0):
            output.append(a.lerp(b, da/(da-db)))
        if db >= 0:
            output.append(b)
    return output


def floor_around_well(outline, x0, x1, y0, y1):
    middle = clip(clip(outline, 0, x0, 1), 0, x1, -1)
    return (clip(outline, 0, x0, -1), clip(outline, 0, x1, 1),
            clip(middle, 1, y0, -1), clip(middle, 1, y1, 1))


def rectangle(a, b, half_width):
    offset = (b-a).to_2d().normalized()
    cross = Vector((-offset.y, offset.x))*half_width
    return [a.to_2d()-cross,b.to_2d()-cross,b.to_2d()+cross,a.to_2d()+cross]


def slab_between(mesh, a, b, width, depth, key):
    outline = rectangle(a,b,width/2)
    top = [a.z,b.z,b.z,a.z]
    mesh.prism(outline,[z-depth for z in top],top,key)


def safety_rail(visible, collision, geometry, a, b):
    up = UP*1.06
    geometry.tube(visible, a+up, b+up, HANDRAIL_RADIUS, 'iron')
    count = max(2, ceil((a-b).length/.21))
    for i in range(count+1):
        point = a.lerp(b,i/count)
        geometry.tube(visible, point+UP*.04, point+up, .016 if i not in (0,count) else .031, 'iron', sides=6)
    # A continuous narrow guard keeps the walking capsule clear of the well.
    slab_between(collision,a+up,b+up,.066,1.06,'iron')


def point(x,y,z):
    return Vector((x,y,z))


def stair_flight(visible, collision, geometry, start, finish):
    rise = (finish.z-start.z)/RISERS_PER_FLIGHT
    for i in range(RISERS_PER_FLIGHT):
        a = start.lerp(finish,i/RISERS_PER_FLIGHT)
        b = start.lerp(finish,(i+1)/RISERS_PER_FLIGHT)
        a.z = b.z = start.z+(i+1)*rise
        slab_between(visible,a,b,WIDTH,.29,'stone')
    # The same rise is continuous in the physics mesh, avoiding autostep jams.
    slab_between(collision,start,finish,WIDTH,.27,'stone')
    axis = (finish-start).to_2d().normalized()
    lateral = Vector((-axis.y,axis.x,0))*(WIDTH/2-RAIL_INSET)
    for side in (-1,1):
        safety_rail(visible,collision,geometry,start+lateral*side,finish+lateral*side)


def build_three_flights(visible, collision, geometry, box, bottom, top):
    x0,x1,y0,y1 = box
    centers = ((x0+WIDTH/2,y1-WIDTH/2),(x0+WIDTH/2,y0+WIDTH/2),
               (x1-WIDTH/2,y0+WIDTH/2),(x1-WIDTH/2,y1-WIDTH/2))
    climb = (top-bottom)/3
    route = [point(*centers[0],bottom)]
    for i,(start_xy,end_xy) in enumerate(zip(centers,centers[1:])):
        p = point(*start_xy,bottom+i*climb)
        q = point(*end_xy,bottom+(i+1)*climb)
        axis = (q-p).to_2d().normalized().to_3d()
        start, finish = p+axis*WIDTH/2,q-axis*WIDTH/2
        stair_flight(visible,collision,geometry,start,finish)
        route.extend((start,finish,q))

        if i < 2:
            deck = (q-Vector((WIDTH/2,0,0)),q+Vector((WIDTH/2,0,0)))
            for mesh in (visible,collision):
                slab_between(mesh,*deck,WIDTH,.27,'stone')
            dx = -1 if i == 0 else 1
            edge = WIDTH/2-RAIL_INSET
            corner = q+Vector((dx*edge,-edge,0))
            safety_rail(visible,collision,geometry,corner,corner+Vector((-2*dx*edge,0,0)))
            safety_rail(visible,collision,geometry,corner,corner+Vector((0,2*edge,0)))
    return route


def floor_guards(visible, collision, geometry, box, level):
    x0,x1,y0,y1 = box
    inset = RAIL_INSET
    landing_edge = y1-WIDTH
    pairs = (((x0+inset,y0),(x0+inset,landing_edge)), ((x0,y0+inset),(x1,y0+inset)),
             ((x1-inset,y0),(x1-inset,landing_edge)),
             ((x0+WIDTH,landing_edge+inset),(x1-WIDTH,landing_edge+inset)))
    for a,b in pairs:
        safety_rail(visible,collision,geometry,point(*a,level),point(*b,level))


def to_atlas(mesh, view):
    mesh.vertices = [view @ p for p in mesh.vertices]


def build_middle_stairs(visible_scene, collision_scene, objects, transform, forward, geometry):
    """Replace the upper landing slabs and insert the independent render and collision stairs."""
    by_name = {obj.name:obj for obj in objects}
    door_faces = [[classroom_door_face(by_name[f'{GRADE_TWO}靠前排 · {level}层教室{room} · 门楣'],
                                      transform,Vector(forward))
                   for room in (2,3)] for level in (1,2,3)]
    across = (door_faces[0][1]-door_faces[0][0]).normalized()
    toward_doors = across.cross(UP)
    view = Matrix((toward_doors,across,UP)).transposed().to_4x4()
    site_to_local = view.inverted()
    source_to_local = site_to_local @ transform
    face_x = [[(site_to_local @ door).x for door in doors] for doors in door_faces]
    door_x = sum(face_x[0])/2
    if any(abs(x-door_x)>.025 for storey in face_x for x in storey):
        raise ValueError('The middle row classroom doorway faces do not share an alignment')

    floors = [by_name[f'{GRADE_TWO}靠前排 · {level}层中央过道'] for level in (1,2,3)]
    plans = [floor_outline(obj, source_to_local) for obj in floors]
    outline = plans[0][0]
    xs = sorted(p.x for p in outline)
    ys = sorted(p.y for p in outline)
    right = min(ys[-2:])  # Camera looking inward from the bridge, facing -ahead.
    y1 = right-WALK_WIDTH
    # The front guard meets the classroom-door line at the floor's front edge.
    # The landing opens onto the clear right-side corridor.
    x1 = door_x+RAIL_INSET
    box = x1-STAIR_DEPTH,x1,y1-STAIR_SPAN,y1
    x0,x1,y0,y1 = box
    center_x = (x0+x1)/2
    if min(x0-xs[1],y0-ys[1]) < .45 or x1 > xs[-1]+.12:
        raise ValueError('The surveyed central bay is too small for the proposed open well')
    visible, collision = geometry.Mesh(),geometry.Mesh()
    for outline, bottom, top in plans[1:]:
        parts = [part for part in floor_around_well(outline,x0,x1,y0,y1-WIDTH)
                 if len(part)>=3 and abs(geometry.signed_area(part))>.001]
        if len(parts)<3:
            raise ValueError('An upper corridor failed to wrap the stairwell')
        for part in parts:
            for mesh in (visible,collision):
                mesh.prism(part,bottom,top,'stone')
        floor_guards(visible,collision,geometry,box,top)
    levels = [top for _,_,top in plans]
    routes = [build_three_flights(visible,collision,geometry,box,low,high)
              for low,high in zip(levels,levels[1:])]

    rail = next(obj.data.materials[0] for obj in objects if '前部左纵向走廊扶手' in obj.name)
    palette = {'stone': floors[0].data.materials[0], 'iron': rail}
    for mesh in (visible,collision):
        to_atlas(mesh,view)
    render = visible.object(visible_scene, '22 高二学堂 · 中排回字楼梯与护栏', palette)
    collider = collision.object(collision_scene, '22 高二学堂 · 中排楼梯与楼板碰撞')
    for obj in (render,collider):
        obj['layout_source'] = '高二学堂 v34 中排原楼板与用户确认的左楼梯、右侧过道'

    def three(local):
        p = view @ local
        return [round(p.x, 3),round(p.z, 3),round(-p.y, 3)]

    right_lane = [[three(point(x,right-WALK_WIDTH/2,height)) for x in (xs[1]+.25,xs[2]-.25)]
                  for height in levels]
    entries = [three(point(x0+WIDTH/2,right-WALK_WIDTH/2,height)) for height in levels]
    exits = [three(point(x1-WIDTH/2,right-WALK_WIDTH/2,height)) for height in levels]
    crossing = [[three(point(x,y1-WIDTH/2,height)) for x in (x0+WIDTH/2,x1-WIDTH/2)]
                for height in levels]
    return [obj for obj in objects if obj not in floors[1:]], {
        'position': three(point(center_x,(y0+y1)/2,levels[1])),
        'camera_pos': three(point(x1+.35,right-.66,levels[1]+1.58)),
        'camera_target': three(point(center_x,(y0+y1)/2,levels[1]+.75)),
        'walk_pos': entries[0],
        'storey_levels_m': [round(z,3) for z in levels],
        'right_lane_width_m': WALK_WIDTH,
        'width_m': WIDTH,
        'handrail_clear_width_m': round(WIDTH-2*(RAIL_INSET+HANDRAIL_RADIUS),3),
        'door_alignment': {
            'classroom_door_faces': [[three(point(x,(site_to_local @ p).y,z)) for x,p in zip(faces,doors)]
                                     for faces,doors,z in zip(face_x,door_faces,levels)],
            'front_guard_lines': [[three(point(door_x,y,z)) for y in (y0,y1-WIDTH)]
                                  for z in levels[1:]],
        },
        'well_m': [round(STAIR_DEPTH-2*WIDTH,3),round(STAIR_SPAN-2*WIDTH,3)],
        'risers_per_storey': RISERS_PER_FLIGHT*3,
        'flights_per_storey': 3,
        'level_crossing': crossing,
        'right_lane': right_lane,
        'entries': entries,
        'exits': exits,
        'routes': [[three(p) for p in route] for route in routes],
    }
