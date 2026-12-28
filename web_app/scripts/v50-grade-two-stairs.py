"""Fit the middle teaching row's open-well staircase to its saved storeys."""

from math import ceil

from mathutils import Matrix, Vector
from mathutils.geometry import convex_hull_2d


GRADE_TWO = '定位 · 22 高二 · '
UP = Vector((0, 0, 1))
WIDTH = 1.78
STAIR_DEPTH = 6.20
STAIR_SPAN = 5.85
WALK_WIDTH = 3.50
RISERS_PER_FLIGHT = 5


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
    geometry.tube(visible, a+up, b+up, .047, 'iron')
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
    lateral = Vector((-axis.y,axis.x,0))*(WIDTH/2-.082)
    for side in (-1,1):
        safety_rail(visible,collision,geometry,start+lateral*side,finish+lateral*side)


def build_loop(visible, collision, geometry, box, bottom, top):
    x0,x1,y0,y1 = box
    centers = ((x1-WIDTH/2,y1-WIDTH/2),(x0+WIDTH/2,y1-WIDTH/2),
               (x0+WIDTH/2,y0+WIDTH/2),(x1-WIDTH/2,y0+WIDTH/2), (x1-WIDTH/2,y1-WIDTH/2))
    climb = (top-bottom)/4
    route = [point(*centers[0],bottom)]
    for i,(start_xy,end_xy) in enumerate(zip(centers,centers[1:])):
        p = point(*start_xy,bottom+i*climb)
        q = point(*end_xy,bottom+(i+1)*climb)
        axis = (q-p).to_2d().normalized().to_3d()
        start, finish = p+axis*WIDTH/2,q-axis*WIDTH/2
        stair_flight(visible,collision,geometry,start,finish)
        route.extend((start,finish,q))

        deck = (q-Vector((WIDTH/2,0,0)),q+Vector((WIDTH/2,0,0)))
        for mesh in (visible,collision):
            slab_between(mesh,*deck,WIDTH,.27,'stone')
        if i < 3:
            dx = -.5 if i in (0,1) else .5
            dy = .5 if i == 0 else -.5
            edge = WIDTH/2-.082
            corner = q+Vector((2*dx*edge,2*dy*edge,0))
            safety_rail(visible,collision,geometry,corner,corner+Vector((-2*dx*edge,0,0)))
            safety_rail(visible,collision,geometry,corner,corner+Vector((0,-2*dy*edge,0)))
    return route


def floor_guards(visible, collision, geometry, box, level):
    x0,x1,y0,y1 = box
    inset = .073
    # Leave both edges of the front-right landing open to the connected floors.
    pairs = (((x0+inset,y0),(x0+inset,y1)), ((x0,y0+inset),(x1,y0+inset)),
             ((x1-inset,y0),(x1-inset,y1-WIDTH+.04)), ((x0,y1-inset),(x1-WIDTH+.04,y1-inset)))
    for a,b in pairs:
        safety_rail(visible,collision,geometry,point(*a,level),point(*b,level))


def to_atlas(mesh, view):
    mesh.vertices = [view @ p for p in mesh.vertices]


def build_middle_stairs(visible_scene, collision_scene, objects, transform, forward, geometry):
    """Replace the upper landing slabs and insert the independent render and collision stairs."""
    ahead = Vector(forward)
    view = Matrix((ahead,UP.cross(ahead),UP)).transposed().to_4x4()
    source_to_local = view.inverted() @ transform
    by_name = {obj.name:obj for obj in objects}
    floors = [by_name[f'{GRADE_TWO}靠前排 · {level}层中央过道'] for level in (1,2,3)]
    plans = [floor_outline(obj, source_to_local) for obj in floors]
    outline = plans[0][0]
    xs = sorted(p.x for p in outline)
    ys = sorted(p.y for p in outline)
    center_x = (xs[1]+xs[2])/2
    right = min(ys[-2:])  # Camera looking inward from the bridge, facing -ahead.
    y1 = right-WALK_WIDTH
    box = center_x-STAIR_DEPTH/2,center_x+STAIR_DEPTH/2,y1-STAIR_SPAN,y1
    x0,x1,y0,y1 = box
    if min(x0-xs[1],xs[2]-x1,y0-ys[1]) < .45:
        raise ValueError('The surveyed central bay is too small for the proposed open well')
    visible, collision = geometry.Mesh(),geometry.Mesh()
    for outline, bottom, top in plans[1:]:
        for part in floor_around_well(outline,*box):
            if len(part) < 3:
                raise ValueError('An upper corridor failed to wrap the stairwell')
            for mesh in (visible,collision):
                mesh.prism(part,bottom,top,'stone')
        floor_guards(visible,collision,geometry,box,top)
    levels = [top for _,_,top in plans]
    routes = [build_loop(visible,collision,geometry,box,low,high) for low,high in zip(levels,levels[1:])]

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
    entries = [three(point(x1-WIDTH/2,right-WALK_WIDTH/2,height)) for height in levels]
    return [obj for obj in objects if obj not in floors[1:]], {
        'position': three(point(center_x,(y0+y1)/2,levels[1])),
        'camera_pos': three(point(x1+.75,right-.66,levels[1]+1.58)),
        'camera_target': three(point(center_x,(y0+y1)/2,levels[1]+.75)),
        'walk_pos': entries[0],
        'storey_levels_m': [round(z,3) for z in levels],
        'right_lane_width_m': WALK_WIDTH,
        'width_m': WIDTH,
        'well_m': [round(STAIR_DEPTH-2*WIDTH,3),round(STAIR_SPAN-2*WIDTH,3)],
        'risers_per_storey': RISERS_PER_FLIGHT*4,
        'flights_per_storey': 4,
        'right_lane': right_lane,
        'entries': entries,
        'routes': [[three(p) for p in route] for route in routes],
    }
