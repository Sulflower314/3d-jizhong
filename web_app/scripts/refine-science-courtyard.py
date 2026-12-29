"""Rebuild the science courtyard in the two calibrated academy GLBs.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python web_app/scripts/refine-science-courtyard.py
"""

from collections import Counter, defaultdict
from importlib import import_module
import json
from math import atan2, ceil, cos, degrees, pi, sin, tau
from pathlib import Path
from random import Random
from statistics import median
from struct import pack
import sys
from uuid import uuid4

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
glb = import_module('rotate-heritage-halls')
layout = import_module('relocate-qingling-square')
graft = import_module('connect-heritage-gate').graft
linear_rgb = import_module('v50-science').linear_rgb

ASSETS = SCRIPTS.parent / 'public' / 'assets'
RENDER = ASSETS / 'zones' / 'academies_v50.glb'
COLLIDER = ASSETS / 'colliders' / 'academies_v50_collider.glb'
PREFIX = '29 新科学馆 · '
LANDSCAPE = PREFIX + '中庭景观'
OBSTACLES = PREFIX + '中庭碰撞'
HALL = PREFIX + '红砖绿瓦馆舍'
UP = Vector((0, 0, 1))
BRICK = '新科学馆 · 红砖'
BLANK_BRICK = {BRICK, '新科学馆 · 砖缝'}
PLAYER_RADIUS = .30


class Surface:
    def __init__(self, obj, material=None):
        self.vertices = [v.co.copy() for v in obj.data.vertices]
        self.faces = [tuple(p.vertices) for p in obj.data.polygons
                      if material is None or obj.data.materials[p.material_index].name == material]
        self.tree = BVHTree.FromPolygons(self.vertices, self.faces, all_triangles=True)
        self.materials = [obj.data.materials[p.material_index].name
                          for p in obj.data.polygons] if material is None and obj.data.materials else []

    def cast(self, xy, z, direction, length):
        return self.tree.ray_cast(Vector((*xy, z)), direction, length)

    def floor(self, xy):
        point, _, _, _ = self.cast(xy, 30, -UP, 40)
        return point.z if point is not None else None

    def occupied(self, xy, low=3, high=14):
        return self.cast(xy, high, -UP, high-low)[0] is not None


def crossing(n, offset, m, other_offset):
    det = n.x*m.y - n.y*m.x
    if abs(det) < .8:
        raise ValueError('Expected two transverse courtyard walls')
    return Vector(((offset*m.y-n.y*other_offset)/det, (n.x*other_offset-offset*m.x)/det))


class Wall:
    def __init__(self, name, normal, origin):
        self.name = name
        self.inward = normal
        self.origin = origin
        self.along = Vector((normal.y, -normal.x))

    def xy(self, along, inset=0):
        return self.origin + along*self.along + inset*self.inward

    def distance(self, xy):
        return (xy-self.origin).dot(self.inward)

    def profile(self, surface, along, z):
        point, _, index, _ = surface.cast(self.xy(along, 2.5), z, -self.inward.to_3d(), 3.3)
        if point is None:
            return None, None
        return self.distance(point.to_2d()), surface.materials[index] if surface.materials else None


class Court:
    def __init__(self, hall, visible, brick):
        vertices = visible.vertices
        seed = Vector(tuple((max(v[i] for v in vertices)+min(v[i] for v in vertices))/2 for i in (0, 1)))
        if visible.occupied(seed):
            raise ValueError('Science hall bounding-box centre is covered within z=3..14')

        # Derive an initial grid angle from the larger vertical brick faces.
        angles = Counter()
        for face in brick.faces:
            a, b, c = (vertices[i] for i in face)
            cross = (b-a).cross(c-a)
            if cross.length > 2 and abs(cross.normalized().z) < .01 and min(a.z,b.z,c.z) < 14 and max(a.z,b.z,c.z) > 3:
                angle = (atan2(cross.y, cross.x) + pi/4) % (pi/2) - pi/4
                angles[round(degrees(angle), 1)] += cross.length/2
        angle = angles.most_common(1)[0][0] * pi/180
        east = Vector((cos(angle), sin(angle)))
        north = Vector((-east.y, east.x))

        # Scan the 2D occupied footprint at half-metre intervals. Multiple
        # horizontal sections through z=3..14 then recover the actual planes,
        # resolving the portal, projections and gaps the grid may straddle.
        coarse = {}
        directions = {'E': east, 'W': -east, 'N': north, 'S': -north}
        for name, direction in directions.items():
            for i in range(1, 101):
                if visible.occupied(seed + i*.5*direction):
                    coarse[name] = i*.5
                    break
            else:
                raise ValueError(f'No occupied courtyard side to the {name}')
        planes = {}
        for name, direction in directions.items():
            names = ('S', 'N') if name in ('E', 'W') else ('E', 'W')
            tangent = Vector((-direction.y, direction.x))
            if tangent.dot(directions[names[1]]) < 0:
                tangent = -tangent
            lo, hi = -coarse[names[0]]*.69, coarse[names[1]]*.69
            hits = defaultdict(list)
            for i in range(41):
                origin = seed + tangent*(lo+(hi-lo)*i/40)
                for z in (3.34, 5.38, 6.42, 8.46, 10.18, 11.84):
                    point, normal, _, distance = brick.cast(origin, z, direction.to_3d(), 55)
                    if point is None or normal.to_2d().dot(direction) > -.96 or abs(distance-coarse[name]) > 4:
                        continue
                    inward = normal.to_2d().normalized()
                    offset = (point.to_2d()-seed).dot(inward)
                    key = (round(degrees(atan2(inward.y, inward.x)), 1), round(offset, 1))
                    hits[key].append((inward, offset))
            if not hits:
                raise ValueError(f'No structural brick plane found on side {name}')
            cluster = max(hits.values(), key=len)
            if len(cluster) < 40:
                raise ValueError(f'Insufficient samples on side {name}: {len(cluster)}')
            inward = sum((n for n, _ in cluster), Vector((0, 0))).normalized()
            planes[name] = (inward, median(d for _, d in cluster))

        self.corners = [seed+crossing(*planes[a], *planes[b]) for a, b in
                        (('W','S'), ('E','S'), ('E','N'), ('W','N'))]
        self.center = sum(self.corners, Vector((0, 0)))/4
        self.east = (self.corners[2]-self.corners[3]).normalized()
        self.north = Vector((-self.east.y, self.east.x))
        self.walls = {name: Wall(name, normal, self.center +
                                (offset-(self.center-seed).dot(normal))*normal)
                      for name, (normal, offset) in planes.items()}
        self.length = ((self.corners[1]-self.corners[0]).length +
                       (self.corners[2]-self.corners[3]).length)/2
        self.width = ((self.corners[2]-self.corners[1]).length +
                      (self.corners[3]-self.corners[0]).length)/2
        self.angle = degrees(atan2(self.east.y, self.east.x))
        self.report = {
            'center_xy': list(self.center), 'mean_wall_spans_m': [self.length, self.width],
            'east_angle_deg': self.angle, 'inner_wall_corners_xy': [list(p) for p in self.corners],
        }
        if not (hall.name == HALL and 35 < self.length < 65 and 15 < self.width < 32):
            raise ValueError(f'Unexpected courtyard footprint: {self.report}')

    def xy(self, x, y):
        return self.center + x*self.east + y*self.north

    def local(self, xy):
        relative = xy-self.center
        return relative.dot(self.east), relative.dot(self.north)

    def garden_limits(self, hall):
        # Find a centred rectangle with generous clearance from the real
        # oblique sides and any occupied pockets in the full height sample.
        x, y = self.length/2-2, self.width/2-1.8
        while any(wall.distance(self.xy(a*x,b*y)) < 1.55
                  for wall in self.walls.values() for a in (-1,1) for b in (-1,1)):
            x -= .15
            y -= .15
            if x < 16 or y < 6:
                raise ValueError('No room for a clear perimeter path')
        for i in range(ceil(4*x)+1):
            for j in range(ceil(4*y)+1):
                if hall.occupied(self.xy(-x+2*x*i/ceil(4*x),-y+2*y*j/ceil(4*y))):
                    raise ValueError('A courtyard projection crosses the garden rectangle')
        return x, y


class Mesh:
    def __init__(self):
        self.vertices = []
        self.faces = []
        self.finishes = []
        self.smooth = []

    def rings(self, rows, finish, *, caps=True, smooth=False):
        start = len(self.vertices)
        width = len(rows[0])
        self.vertices.extend(tuple(v) for row in rows for v in row)
        if caps:
            self.face(tuple(start+k for k in reversed(range(width))), finish)
        for j in range(len(rows)-1):
            a = start+j*width
            for k in range(width):
                nxt = (k+1) % width
                self.face((a+k, a+nxt, a+width+nxt, a+width+k), finish, smooth)
        if caps:
            a = start+(len(rows)-1)*width
            self.face(tuple(a+k for k in range(width)), finish)

    def face(self, indices, finish, smooth=False):
        self.faces.append(indices)
        self.finishes.append(finish)
        self.smooth.append(smooth)

    def panel(self, points, finish):
        start = len(self.vertices)
        self.vertices.extend(points)
        self.face(tuple(range(start,len(self.vertices))), finish)

    def box(self, frame, x0, x1, y0, y1, z0, z1, finish, *, chamfer=0):
        self.rings([[(*frame(a,b), z) for a,b in
                     ((x0+i,y0+i),(x1-i,y0+i),(x1-i,y1-i),(x0+i,y1-i))]
                    for i,z in ([(0,z0),(0,z1-chamfer),(chamfer,z1)] if chamfer else [(0,z0),(0,z1)])],
                   finish)

    def rod(self, a, b, radius, finish, *, tip=None, sides=8):
        a, b = Vector(a), Vector(b)
        axis = (b-a).normalized()
        side = axis.cross(UP if abs(axis.z) < .9 else Vector((1,0,0))).normalized()
        other = axis.cross(side)
        offsets = [cos(tau*i/sides)*side+sin(tau*i/sides)*other for i in range(sides)]
        self.rings([[p+r*direction for direction in offsets]
                    for p,r in ((a,radius),(b,tip if tip is not None else radius))], finish, smooth=True)

    def append(self, mesh):
        start = len(self.vertices)
        self.vertices.extend(mesh.vertices)
        self.faces.extend(tuple(start+i for i in face) for face in mesh.faces)
        self.finishes.extend(mesh.finishes)
        self.smooth.extend(mesh.smooth)

    def tree(self):
        return BVHTree.FromPolygons([Vector(p) for p in self.vertices], self.faces)

    def object(self, scene, name, palette, report):
        data = bpy.data.meshes.new(name)
        data.from_pydata(self.vertices, [], self.faces)
        data.update()
        if palette:
            finishes = {key: i for i,key in enumerate(dict.fromkeys(self.finishes))}
            for key in finishes:
                data.materials.append(palette[key])
            for poly, finish, smooth in zip(data.polygons, self.finishes, self.smooth):
                poly.material_index = finishes[finish]
                poly.use_smooth = smooth
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        obj['source_object'] = name
        obj['source_collection'] = '12  湖畔 · 教学区与场馆'
        obj['layout_source'] = '中庭实拍与馆舍网格采样'
        obj['courtyard_layout'] = json.dumps(report, ensure_ascii=False)
        data.calc_loop_triangles()
        return len(data.loop_triangles)


FINISHES = {
    'joint': ('石缝', '817e73', .92, 0),
    'tile0': ('暖灰石板', 'b4b0a5', .89, 0),
    'tile1': ('浅灰石板', 'c5c1b5', .87, 0),
    'tile2': ('银灰石板', 'b9b9b2', .90, 0),
    'tile3': ('深灰石板', 'a5a59b', .89, 0),
    'tile4': ('细纹石板', 'bebbb0', .88, 0),
    'granite': ('黑花岗岩', '292a2a', .42, .04),
    'steel': ('拉丝不锈钢', 'd7e0e3', .22, .85),
    'link': ('金属连杆', 'b1bdc2', .28, .82),
    'bronze': ('灰青铜徽章', '676460', .57, .69),
    'relief': ('灰青铜浮雕', '9b9589', .49, .65),
    'rim': ('浅灰石压顶', 'bab7ab', .84, 0),
    'stone': ('浅灰石墙身', 'a8a59c', .89, 0),
    'loam': ('深褐种植土', '5f5140', .99, 0),
    'grass0': ('草面暗绿', '606638', .99, 0),
    'grass1': ('草面橄榄绿', '6c7243', .99, 0),
    'grass2': ('草面浅绿', '737b48', .98, 0),
    'hedge0': ('绿篱暗叶', '354524', .94, 0),
    'hedge1': ('绿篱绿叶', '45582b', .94, 0),
    'hedge2': ('绿篱嫩叶', '526334', .93, 0),
    'leaf0': ('乔灌木暗叶', '344923', .94, 0),
    'leaf1': ('乔灌木绿叶', '506935', .91, 0),
    'leaf2': ('乔灌木嫩叶', '677b3e', .90, 0),
    'bark': ('枝干', '6e5c49', .94, 0),
    'rose0': ('深红月季', 'a32033', .79, 0),
    'rose1': ('鲜红月季', 'ce283e', .77, 0),
    'brick': ('外廊红砖', '9c6158', .83, 0),
    'reveal': ('方窗砖侧缘', '744945', .89, 0),
    'shadow': ('方窗暗部', '292728', .95, 0),
    'beam': ('外廊浅灰梁带', 'c7c2b7', .83, 0),
    'rail': ('栏杆深灰钢', '343737', .60, .48),
}


def materials():
    palette = {}
    for key, (label, color, roughness, metallic) in FINISHES.items():
        name = f'新科学馆中庭 · {label}'
        if any(ch in name for ch in '水湖波溪池'):
            raise ValueError(f'Material matches the water surface classifier: {name}')
        mat = bpy.data.materials.new(name)
        rgba = (*linear_rgb(f'#{color}'), 1)
        mat.diffuse_color = rgba
        mat.use_nodes = True
        shader = mat.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = rgba
        shader.inputs['Metallic'].default_value = metallic
        shader.inputs['Roughness'].default_value = roughness
        palette[key] = mat
    return palette


def slabs(mesh, frame, rect, z, rng, plaza=False):
    x0,x1,y0,y1 = rect
    mesh.box(frame,x0,x1,y0,y1,z-.037,z-.012,'joint')
    rows = ceil((y1-y0)/(.76 if plaza else .92))
    cols = max(1, round((x1-x0)/(1.05 if plaza else 1.48)))
    for row in range(rows):
        v0, v1 = (y0+(y1-y0)*i/rows for i in (row,row+1))
        midpoints = [(x0 + (x1-x0)*(i+(.27 if row%2 else 0))/cols + rng.uniform(-.07,.07))
                     for i in range(1,cols)]
        edges = [x0,*midpoints,x1]
        for a,b in zip(edges,edges[1:]):
            h = z+rng.uniform(-.003,.003)
            mesh.panel([(*frame(u,v),h) for u,v in
                        ((a+.009,v0+.009),(b-.009,v0+.009),(b-.009,v1-.009),(a+.009,v1-.009))],
                       f'tile{rng.choices(range(5),weights=(4,2,3,1,5))[0]}')


def sculpture(mesh, collision, xy, z):
    mesh.box(xy,-.46,.46,-.46,.46,z,z+1.38,'granite',chamfer=.014)
    collision.box(xy,-.46,.46,-.46,.46,z-.035,z+1.38,'granite')
    disk = [(0,.346),(.011,.36),(.129,.36),(.14,.343)]
    mesh.rings([[(*xy(r*cos(tau*i/40),r*sin(tau*i/40)), z+1.38+h) for i in range(40)]
                for h,r in disk], 'steel')
    # Inset, slightly irregular horizontal medallion with two sculpted profiles.
    medal_z = z+1.065
    medal = [(0,.94),(.009,1),(.021,.96)]
    mesh.rings([[(*xy(.245*r*cos(tau*i/32),-.458-depth), medal_z+.157*r*sin(tau*i/32))
                for i in range(32)] for depth,r in medal], 'bronze', smooth=True)
    profile = [(-.080,-.107),(.074,-.107),(.084,-.080),(.039,-.046),
               (.039,-.022),(.064,-.005),(.054,.011),(.086,.030),(.065,.045),
               (.054,.073),(.027,.102),(-.023,.104),(-.058,.081),(-.070,.039),
               (-.054,.003),(-.044,-.038),(-.076,-.060)]
    for center,scale_x,scale_z in ((-.097,.84,.91),(.095,.88,1.03)):
        mesh.rings([[(*xy(center+x*scale_x*r,-.479-depth),medal_z+h*scale_z*r) for x,h in profile]
                    for depth,r in ((0,1),(.013,.90),(.021,.73))], 'relief', smooth=True)

    bottom = z+1.52
    phase = .40
    for side in (0,pi):
        rows = []
        for i in range(97):
            t = i/96
            angle = phase+side+2.5*tau*t
            height = bottom+.025+2.75*t
            radius = .395 + .025*sin(pi*t)
            rows.append([(*xy((radius+dr)*cos(angle),(radius+dr)*sin(angle)),height+dz)
                         for dr,dz in ((-.075,.024),(.075,.007),(.075,-.024),(-.075,-.007))])
        mesh.rings(rows,'steel',smooth=False)
    for i in range(1,25):
        t = i/25
        angle = phase+2.5*tau*t
        r, h = .395+.025*sin(pi*t), bottom+.025+2.75*t
        x,y = r*cos(angle),r*sin(angle)
        mesh.rod((*xy(-x,-y),h),(*xy(x,y),h),.019,'steel' if i%4==0 else 'link')
    for sign in (-1,1):
        mesh.rod((*xy(sign*.277*cos(phase),sign*.277*sin(phase)),bottom-.008),
                 (*xy(sign*.382*cos(phase+ .08),sign*.382*sin(phase+ .08)),bottom+.047),
                 .033,'steel',sides=10)


def hedge(mesh, frame, a, b, z, rng):
    a,b = Vector(a),Vector(b)
    tangent = (b-a).normalized()
    # Profile runs from turf to a softly trimmed, 0.35 m wide crown.
    side = Vector((tangent.y,-tangent.x))
    profile = [(-.12,0),(.12,0),(.175,.25),(.133,.399),(-.133,.399),(-.175,.25)]
    count = ceil((b-a).length/.91)
    start = len(mesh.vertices)
    for i in range(count+1):
        p = a.lerp(b,i/count)
        wave = rng.uniform(-.015,.015)
        for w,h in profile:
            q = p + side*w*(1+wave*3)
            mesh.vertices.append((*frame(*q),z+h+wave*h/.4))
    n = len(profile)
    for i in range(count):
        for j in range(n):
            k = (j+1)%n
            mesh.face((start+i*n+k,start+i*n+j,start+(i+1)*n+j,start+(i+1)*n+k),
                      f'hedge{rng.choice((0,0,1) if j in (0,1,5) else (0,1,1,2,2))}')
    mesh.face(tuple(start+k for k in range(n)),'hedge0')
    mesh.face(tuple(start+count*n+k for k in reversed(range(n))),'hedge0')


def crown(mesh, center, r, h, rng, finish):
    x,y,z = center
    angle = rng.uniform(0,tau)
    n = 5
    start = len(mesh.vertices)
    for phase,scale,height in ((0,.89,-.26),(.36,.86,.27)):
        mesh.vertices.extend((x+r*scale*cos(angle+tau*(i+phase)/n)*rng.uniform(.86,1.15),
                              y+r*scale*sin(angle+tau*(i+phase)/n)*rng.uniform(.86,1.15),
                              z+h*(height+rng.uniform(-.08,.08))) for i in range(n))
    mesh.vertices.extend(((x-r*.13,y-r*.06,z-h*.57),(x+r*.18,y+r*.14,z+h*.62)))
    for i in range(n):
        a,b = start+i,start+(i+1)%n
        mesh.face((start+2*n,b,a),'leaf0')
        mesh.face((a,b,b+n,a+n),finish)
        mesh.face((a+n,b+n,start+2*n+1),rng.choice((finish,finish,'leaf2')))


def tree(mesh, xy, z, height, spread, rng):
    trunk = Vector((*xy,z))
    fork = trunk + Vector((.10,-.11,height*.45))
    top = trunk + Vector((.23,.16,height*.86))
    mesh.rod(trunk,fork,.064,'bark',tip=.043,sides=7)
    mesh.rod(fork,top,.044,'bark',tip=.017,sides=7)
    for i in range(6):
        angle = i*tau/6+rng.uniform(-.16,.16)
        r = spread*rng.uniform(.60,.97)
        tip = trunk + Vector((r*cos(angle),r*sin(angle),height*rng.uniform(.67,.91)))
        branch = fork.lerp(top,rng.random()*.58)
        mid = branch.lerp(tip,.58)+Vector((0,0,-.11))
        mesh.rod(branch,mid,.027,'bark',tip=.017,sides=6)
        mesh.rod(mid,tip,.017,'bark',tip=.006,sides=6)
        for j in range(3):
            position = mid.lerp(tip,.40+.26*j)
            position += Vector((rng.uniform(-.23,.23),rng.uniform(-.23,.23),rng.uniform(.02,.25)))
            crown(mesh,position,rng.uniform(.27,.49),rng.uniform(.38,.64),rng,
                  rng.choice(('leaf0','leaf1','leaf1','leaf2')))
    crown(mesh,top+Vector((0,0,.32)),.52,.59,rng,'leaf2')


def shrub(mesh, xy, z, rng, roses=False):
    start = Vector((*xy,z))
    crown(mesh,start+UP*.24,.31,.56,rng,'leaf0')
    count = 6 if roses else 4
    for i in range(count):
        angle = i*tau/count + rng.uniform(-.18,.18)
        r = rng.uniform(.19,.45)
        tip = start+Vector((r*cos(angle),r*sin(angle),rng.uniform(.39,.73)))
        if not roses or i%2 == 0:
            crown(mesh,start.lerp(tip,.74),rng.uniform(.17,.27),.33,rng,'leaf1')
        if roses:
            mesh.rod(start.lerp(tip,.50),tip,.012,'bark',tip=.007,sides=3)
            for petal in range(5):
                a = petal*tau/5+angle
                center = tip+Vector((.045*cos(a),.045*sin(a),.018))
                points = [tuple(tip)]
                for step in (-.9,-.4,.25,.85):
                    points.append(tuple(center+Vector((.042*cos(a+step),.042*sin(a+step),.022))))
                mesh.panel(points,'rose0' if petal%3==0 else 'rose1')


def garden(mesh, court, x, y, ground, paving, rng):
    inner_x, inner_y = x-1.65, y-1.48
    a,b = 3.12,1.69
    for rect,plaza in [
        ((-x,-inner_x,-y,y),False), ((inner_x,x,-y,y),False),
        ((-inner_x,inner_x,-y,-inner_y),False), ((-inner_x,inner_x,inner_y,y),False),
        ((-inner_x,-a,-b,b),False), ((a,inner_x,-b,b),False),
        ((-a,a,-inner_y,-3.12),False), ((-a,a,3.12,inner_y),False),
        ((-a,a,-3.12,3.12),True),
    ]:
        slabs(mesh,court.xy,rect,paving,rng,plaza)
    turf = ground+.049
    for sx,sy in ((-1,-1),(1,-1),(-1,1),(1,1)):
        lo,hi = sorted((sx*(a+.035),sx*(inner_x-.035)))
        bot,top = sorted((sy*(b+.035),sy*(inner_y-.035)))
        mesh.box(court.xy,lo,hi,bot,top,ground-.008,turf-.006,'loam')
        nx,ny = ceil((hi-lo)/1.3),ceil((top-bot)/1.05)
        points = [[(*court.xy(lo+(hi-lo)*i/nx+(rng.uniform(-.16,.16) if 0<i<nx else 0),
                              bot+(top-bot)*j/ny+(rng.uniform(-.14,.14) if 0<j<ny else 0)),
                    turf+rng.uniform(-.004,.004)) for j in range(ny+1)] for i in range(nx+1)]
        for i in range(nx):
            for j in range(ny):
                mesh.panel([points[i][j],points[i+1][j],points[i+1][j+1],points[i][j+1]],
                           rng.choice(('grass0','grass1','grass1','grass2')))
        corners = [(lo+.18,bot+.18),(hi-.18,bot+.18),(hi-.18,top-.18),(lo+.18,top-.18)]
        for p,q in zip(corners,corners[1:]+corners[:1]):
            hedge(mesh,court.xy,p,q,turf,rng)
        bed_w,bed_d = hi-lo,top-bot
        for i in range(7):
            px = lo+bed_w*(.09+.134*i)
            py = bot+bed_d*rng.choice((.27,.51,.72))
            shrub(mesh,court.xy(px,py),turf,rng,roses=i in (0,3))
        if (sx,sy) != (-1,-1):
            px = sx*(a+.31*bed_w)
            py = sy*(b+.53*bed_d)
            tree(mesh,court.xy(px,py),turf,3.13 if sy>0 else 2.7,min(1.28,bed_d*.30),rng)


def backed_span(wall, court, hall, heights, margin):
    # Work only on continuous wall frontage. Outlying hits through the
    # corners and faces deeper inside a portal cannot extend a run.
    end = (court.length if wall.name in ('N','S') else court.width)/2
    samples = [(-end+.20*i) for i in range(int(2*end/.20)+1)]
    runs = []
    current = []
    for along in samples:
        supported = all(depth is not None and -.075 <= depth < .24
                        for depth,_ in (wall.profile(hall,along,z) for z in heights))
        if supported:
            current.append(along)
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    longest = max(runs,key=len,default=[])
    if len(longest) < 25:
        raise ValueError(f'No clear continuous frontage for {wall.name}')
    return longest[0]+margin,longest[-1]-margin


def facade(mesh, collision, court, hall, ground, first_floor):
    storey = first_floor-(ground+.041)
    grade = ground+.041
    wall = court.walls['N']
    start,end = backed_span(wall,court,hall,(grade+.91,grade+2.83,grade+5.90),.65)
    count = round((end-start)/1.7)
    vents = 0
    for floor in range(3):
        for sill in (.41,2.72):
            for i in range(count):
                x = start+(i+.5)*(end-start)/count
                if i%9 in (0,1,7,8):
                    continue
                z = grade+floor*storey+sill
                hits = [wall.profile(hall,x+dx,z+dz)
                        for dx in (-.31,0,.31) for dz in (.006,.245,.49)]
                if any(finish not in BLANK_BRICK or not -.02 < depth < .08 for depth,finish in hits):
                    continue
                # Clear the narrow mortar strips between sampled heights.
                back = max(.037,max(depth for depth,_ in hits)+.012)
                # The external brick reveal gives the dark opening depth while
                # retaining the original wall and the neighbouring window bays.
                border = ((-.31,0),(.31,0),(.31,.50),(-.31,.50))
                hole = ((-.241,.033),(.241,.033),(.241,.462),(-.241,.462))
                for j in range(4):
                    k = (j+1)%4
                    def point(p,depth):
                        return (*wall.xy(x+p[0],depth),z+p[1])
                    mesh.panel([point(border[k],back+.097),point(border[j],back+.097),
                                point(hole[j],back+.097),point(hole[k],back+.097)],'brick')
                    mesh.panel([point(hole[k],back+.097),point(hole[j],back+.097),
                                point(hole[j],back+.003),point(hole[k],back+.003)],'reveal')
                    mesh.panel([point(border[j],back+.097),point(border[k],back+.097),
                                point(border[k],back),point(border[j],back)],'brick')
                mesh.panel([point(p,back+.003) for p in reversed(hole)],'shadow')
                vents += 1
    galleries = {}
    gallery_piers = {}
    for name in ('E','W'):
        wall = court.walls[name]
        lo,hi = backed_span(wall,court,hall,(grade+.53,grade+2.88,grade+5.68,grade+8.58),.34)
        # Line up the front piers with the gaps between existing window bays.
        bays = round((hi-lo)/3.35)
        stations = []
        for i in range(bays+1):
            nominal = lo+(hi-lo)*i/bays
            offsets = [0] if i in (0,bays) else [j*.08 for j in range(-11,12)]
            def score(dx):
                hits = [wall.profile(hall,nominal+dx+w,grade+f*storey+1.41)
                        for w in (-.19,0,.19) for f in (0,1,2)]
                return (sum(finish not in BLANK_BRICK for _,finish in hits),abs(dx))
            stations.append(nominal+min(offsets,key=score))
        for along in stations:
            mesh.box(wall.xy,along-.21,along+.21,.70,1.12,ground,ground+.31,'stone')
            mesh.box(wall.xy,along-.19,along+.19,.72,1.10,ground+.31,
                     grade+3*storey-.47,'brick')
            collision.box(wall.xy,along-.21,along+.21,.70,1.12,ground-.01,
                          grade+3*storey-.47,'brick')
        for floor in (1,2,3):
            h = grade+floor*storey
            bottom,top = (h-.35,h-.04) if floor<3 else (h-.58,h-.42)
            mesh.box(wall.xy,lo-.20,hi+.20,.14,1.14,bottom,top,'beam')
            mesh.box(wall.xy,lo-.20,hi+.20,.95,1.17,top-.045,top+.023,'rim')
            blocks = ceil((hi-lo)/.58)
            for i in range(1,blocks):
                along = lo+i*(hi-lo)/blocks
                if all(abs(along-p) > .25 for p in stations):
                    mesh.panel([(*wall.xy(x,1.146),z) for x,z in
                                ((along+.064,bottom+.063),(along-.064,bottom+.063),
                                 (along-.064,bottom+.16),(along+.064,bottom+.16))],'stone')
            if floor == 3:
                continue
            for a,b in zip(stations,stations[1:]):
                a,b = a+.20,b-.20
                mesh.box(wall.xy,a,b,.937,.999,top+.83,top+.886,'rail')
                mesh.box(wall.xy,a,b,.951,.985,top+.09,top+.117,'rail')
                count = ceil((b-a)/.165)
                for i in range(1,count):
                    k = a+(b-a)*i/count
                    mesh.panel([(*wall.xy(x,.968),z) for x,z in
                                ((k+.012,top+.115),(k-.012,top+.115),
                                 (k-.012,top+.842),(k+.012,top+.842))],'rail')
                    mesh.panel([(*wall.xy(k,y),z) for y,z in
                                ((.954,top+.115),(.982,top+.115),
                                 (.982,top+.842),(.954,top+.842))],'rail')
        galleries[name] = [round(lo,3),round(hi,3)]
        gallery_piers[name] = len(stations)
    if vents < 30:
        raise ValueError(f'Only {vents} square-window positions are clear')
    return {
        'square_vents': vents,
        'gallery_wall_spans_m': galleries,
        'gallery_pier_counts': gallery_piers,
    }


def seat_walls(mesh, collision, court, hall, ground, galleries, route):
    count = 0
    for name,wall in court.walls.items():
        if name in galleries:
            lo,hi = galleries[name]
            # Fit short benches under the side galleries, stopping before
            # either corner and leaving the arcade open between sections.
            intervals = [(lo+.55,lo+2.95),(hi-2.95,hi-.55)]
            inset = .205
        else:
            lo,hi = backed_span(wall,court,hall,(ground+.16,ground+.46,ground+.65),.92)
            intervals = [(lo,-3.65),(3.65,hi)]
            inset = .185
        near_route = []
        for a,b in zip(route,route[1:]):
            for i in range(ceil((b-a).length/.10)+1):
                pos = a.lerp(b,i/ceil((b-a).length/.10))
                if abs(wall.distance(pos)-inset-.225) < .80:
                    near_route.append((pos-wall.origin).dot(wall.along))
        if near_route:
            low,high = min(near_route)-.68,max(near_route)+.68
            intervals = [(p,q) for a,b in intervals
                         for p,q in ((a,min(b,low)),(max(a,high),b)) if q-p >= 1]
        for a,b in intervals:
            if b-a < 1:
                continue
            depth = .45
            mesh.box(wall.xy,a,b,inset+.018,inset+depth-.018,ground-.009,ground+.474,'stone')
            collision.box(wall.xy,a,b,inset,inset+depth,ground-.01,ground+.55,'stone')
            segments = ceil((b-a)/1.32)
            for i in range(segments):
                start,stop = (a+(b-a)*j/segments for j in (i,i+1))
                mesh.box(wall.xy,start+.006,stop-.006,inset,inset+depth,
                         ground+.467,ground+.55,'rim',chamfer=.012)
            count += 1
    return count


def portal_route(court, ramp, garden_x):
    height = max(v.z for v in ramp.vertices)
    upper = {tuple(v) for v in ramp.vertices if abs(v.z-height) < .004}
    farthest = sorted(upper,key=lambda v:court.local(Vector(v[:2]))[0],reverse=True)
    inside = (Vector(farthest[0][:2])+Vector(farthest[1][:2]))/2
    outside = (Vector(farthest[-1][:2])+Vector(farthest[-2][:2]))/2
    _,y = court.local(inside)
    via = court.xy(-garden_x+.63,y)
    centre_walk = court.xy(-garden_x+.63,0)
    return [outside,inside,via,centre_walk,court.xy(-1.7,0)],height


def verify_route(route, height, hall, ground, ramp, obstacles):
    for a,b in zip(route,route[1:]):
        count = ceil((b-a).length/.12)
        side = (b-a).normalized()
        side = Vector((-side.y,side.x))*(PLAYER_RADIUS+.07)
        for i in range(count+1):
            p = a.lerp(b,i/count)
            for pos in (p,p-side,p+side):
                levels = [z for z in (ground.floor(pos),ramp.floor(pos)) if z is not None]
                if not levels or abs(max(levels)-height) > .13:
                    raise ValueError(f'Portal route is off the upper ramp or ground at {pos[:]}')
                low = max(levels)+.06
                if hall.occupied(pos,low,low+1.67) or obstacles.ray_cast(Vector((*pos,low)),UP,1.67)[0] is not None:
                    raise ValueError(f'Portal route intersects collision geometry at {pos[:]}')


TABLES = ('nodes','meshes','accessors','bufferViews','materials')
APPEND_INFO = 'science_courtyard_append'


def chunk(payload):
    return pack('<I4s',len(payload),b'BIN\0')+payload


def _collect_texture_indices(obj, out):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, dict) and 'index' in value and isinstance(value['index'], int) and 'texture' in key.lower():
                out.add(value['index'])
            else:
                _collect_texture_indices(value, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_texture_indices(item, out)


def _remap_texture_indices(obj, tex_map):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, dict) and 'index' in value and isinstance(value['index'], int) and 'texture' in key.lower():
                value['index'] = tex_map[value['index']]
            else:
                _remap_texture_indices(value, tex_map)
    elif isinstance(obj, list):
        for item in obj:
            _remap_texture_indices(item, tex_map)


def compact_glb(document, binary):
    if any(key in document for key in ('skins', 'animations')):
        raise ValueError('Cannot compact a GLB containing skins or animations')

    used_meshes = set()
    used_cameras = set()
    for node in document.get('nodes', []):
        if 'mesh' in node:
            used_meshes.add(node['mesh'])
        if 'camera' in node:
            used_cameras.add(node['camera'])

    used_materials = set()
    used_accessors = set()
    used_views = set()
    meshes = document.get('meshes', [])
    for mi in used_meshes:
        for prim in meshes[mi].get('primitives', []):
            if 'material' in prim:
                used_materials.add(prim['material'])
            if 'indices' in prim:
                used_accessors.add(prim['indices'])
            for attrs in [prim.get('attributes', {}), *prim.get('targets', [])]:
                for ai in attrs.values():
                    used_accessors.add(ai)
            draco = prim.get('extensions', {}).get('KHR_draco_mesh_compression')
            if draco and 'bufferView' in draco:
                used_views.add(draco['bufferView'])

    used_textures = set()
    materials_list = document.get('materials', [])
    for mi in used_materials:
        _collect_texture_indices(materials_list[mi], used_textures)

    used_images = set()
    used_samplers = set()
    textures = document.get('textures', [])
    for ti in used_textures:
        tex = textures[ti]
        if 'source' in tex:
            used_images.add(tex['source'])
        if 'sampler' in tex:
            used_samplers.add(tex['sampler'])

    images = document.get('images', [])
    for ii in used_images:
        if 'bufferView' in images[ii]:
            used_views.add(images[ii]['bufferView'])

    accessors = document.get('accessors', [])
    for ai in used_accessors:
        acc = accessors[ai]
        if 'bufferView' in acc:
            used_views.add(acc['bufferView'])
        sparse = acc.get('sparse')
        if sparse:
            for part in ('indices', 'values'):
                if 'bufferView' in sparse.get(part, {}):
                    used_views.add(sparse[part]['bufferView'])

    def rebuild_table(key, used):
        if key not in document:
            return {}
        kept = sorted(used)
        mapping = {old: new for new, old in enumerate(kept)}
        if kept:
            document[key] = [document[key][old] for old in kept]
        else:
            del document[key]
        return mapping

    mesh_map = rebuild_table('meshes', used_meshes)
    cam_map = rebuild_table('cameras', used_cameras)
    mat_map = rebuild_table('materials', used_materials)
    tex_map = rebuild_table('textures', used_textures)
    img_map = rebuild_table('images', used_images)
    samp_map = rebuild_table('samplers', used_samplers)
    acc_map = rebuild_table('accessors', used_accessors)
    view_map = rebuild_table('bufferViews', used_views)

    for node in document.get('nodes', []):
        if 'mesh' in node:
            node['mesh'] = mesh_map[node['mesh']]
        if 'camera' in node:
            node['camera'] = cam_map[node['camera']]
    for mesh in document.get('meshes', []):
        for prim in mesh.get('primitives', []):
            if 'material' in prim:
                prim['material'] = mat_map[prim['material']]
            if 'indices' in prim:
                prim['indices'] = acc_map[prim['indices']]
            for attrs in [prim.get('attributes', {}), *prim.get('targets', [])]:
                for attr, ai in attrs.items():
                    attrs[attr] = acc_map[ai]
            draco = prim.get('extensions', {}).get('KHR_draco_mesh_compression')
            if draco and 'bufferView' in draco:
                draco['bufferView'] = view_map[draco['bufferView']]
    for mat in document.get('materials', []):
        _remap_texture_indices(mat, tex_map)
    for tex in document.get('textures', []):
        if 'source' in tex:
            tex['source'] = img_map[tex['source']]
        if 'sampler' in tex:
            tex['sampler'] = samp_map[tex['sampler']]
    for img in document.get('images', []):
        if 'bufferView' in img:
            img['bufferView'] = view_map[img['bufferView']]
    for acc in document.get('accessors', []):
        if 'bufferView' in acc:
            acc['bufferView'] = view_map[acc['bufferView']]
        sparse = acc.get('sparse')
        if sparse:
            for part in ('indices', 'values'):
                if 'bufferView' in sparse.get(part, {}):
                    sparse[part]['bufferView'] = view_map[sparse[part]['bufferView']]

    raw = binary[8:]
    chunks = []
    cursor = 0
    for view in document.get('bufferViews', []):
        offset = view.get('byteOffset', 0)
        length = view['byteLength']
        slice_bytes = raw[offset:offset + length]
        view['byteOffset'] = cursor
        chunks.append(slice_bytes)
        pad = (-length) % 4
        if pad:
            chunks.append(b'\0' * pad)
        cursor += length + pad
    payload = b''.join(chunks)
    document['buffers'][0]['byteLength'] = len(payload)
    return chunk(payload)


def remove_old(document, binary, name):
    previous = [i for i, n in enumerate(document.get('nodes', []))
                if n.get('name') == name or n.get('extras', {}).get('source_object') == name]
    if not previous:
        return binary
    if any(key in document for key in ('skins', 'animations')):
        raise ValueError('Cannot safely remove courtyard nodes from a GLB with skins or animations')

    # Collect target nodes and any nested children so removal works regardless of
    # node ordering or prior Blender re-exports.
    removed = set(previous)
    stack = list(previous)
    nodes = document['nodes']
    while stack:
        idx = stack.pop()
        for child in nodes[idx].get('children', []):
            if child not in removed:
                removed.add(child)
                stack.append(child)

    kept_nodes = [i for i in range(len(nodes)) if i not in removed]
    node_map = {old: new for new, old in enumerate(kept_nodes)}
    document['nodes'] = [nodes[old] for old in kept_nodes]
    for scene in document.get('scenes', []):
        if 'nodes' in scene:
            scene['nodes'] = [node_map[i] for i in scene['nodes'] if i in node_map]
    for node in document['nodes']:
        if 'children' in node:
            node['children'] = [node_map[i] for i in node['children'] if i in node_map]
            if not node['children']:
                del node['children']

    return compact_glb(document, binary)


def source_meshes(document, binary, names, path):
    wanted = {i for i in layout.nodes_in_scene(document) if layout.source(document,i) in names}
    if len(wanted) != len(names):
        raise ValueError(f'Missing science hall nodes: {names}')
    _, objects = layout.embedded_meshes(glb,document,binary,wanted,path)
    return {obj['source_object']:obj for obj in objects}


def supplemental_glb(mesh, name, report, path, collision):
    scene = bpy.data.scenes.new(name)
    bpy.context.window.scene = scene
    triangles = mesh.object(scene,name,None if collision else materials(),report)
    status = bpy.ops.export_scene.gltf(filepath=str(path), export_format='GLB', use_active_scene=True,
                                       export_yup=True, export_extras=True, export_materials='NONE' if collision else 'EXPORT',
                                       export_animations=False, export_cameras=False, export_lights=False,
                                       export_draco_mesh_compression_enable=True,
                                       export_draco_mesh_compression_level=6, export_draco_position_quantization=16)
    if 'FINISHED' not in status:
        raise RuntimeError(f'Could not export {name}')
    data = path.read_bytes()
    doc,_ = glb.read_glb(data)
    primitives = doc['meshes'][0]['primitives']
    if (len(doc['nodes']) != 1 or doc['nodes'][0]['name'] != name or
            doc['nodes'][0]['extras']['source_object'] != name or
            not all('KHR_draco_mesh_compression' in p.get('extensions',{}) for p in primitives) or
            sum(doc['accessors'][p['indices']]['count']//3 for p in primitives) != triangles):
        raise ValueError(f'Unexpected export contents for {name}')
    return data,triangles


def add_supplement(document, binary, data):
    addon,_ = glb.read_glb(data)
    original_mat = {mat['name'] for mat in document.get('materials',[])}
    new_mat = addon.get('materials',[])
    if original_mat.intersection(m['name'] for m in new_mat):
        raise ValueError('The new materials must belong exclusively to the courtyard')
    sizes = {key:len(document.get(key,[])) for key in TABLES}
    if new_mat:
        document.setdefault('materials',[]).extend(new_mat)
    result,binary_out = glb.read_glb(graft(glb,glb.write_glb(document,binary),data))
    result['nodes'][-1]['extras'][APPEND_INFO] = {
        'counts': sizes, 'ends': {key:len(result.get(key,[])) for key in TABLES},
        'binary_bytes': len(binary)-8, 'binary_end': len(binary_out)-8,
    }
    return glb.write_glb(result,binary_out)


def check_clearance(mesh, hall, label):
    overlaps = mesh.tree().overlap(hall.tree)
    if overlaps:
        face = mesh.faces[overlaps[0][0]]
        raise ValueError(f'{label} overlaps {len(overlaps)} existing triangles near {mesh.vertices[face[0]]}')


def build(originals, temp):
    render_name = PREFIX+'场坪与中庭'
    ground_name = PREFIX+'场坪碰撞'
    approach_name = PREFIX+'桥北岸坡道碰撞'
    building_name = PREFIX+'馆舍碰撞'
    render_doc,render_bin = glb.read_glb(originals[RENDER])
    collision_doc,collision_bin = glb.read_glb(originals[COLLIDER])
    render_bin = remove_old(render_doc,render_bin,LANDSCAPE)
    collision_bin = remove_old(collision_doc,collision_bin,OBSTACLES)
    render = source_meshes(render_doc,render_bin,{HALL,render_name},temp/'render-source.glb')
    physical = source_meshes(collision_doc,collision_bin,
                             {ground_name,approach_name,building_name},temp/'collider-source.glb')
    hall = Surface(render[HALL])
    court = Court(render[HALL],hall,Surface(render[HALL],BRICK))
    ground = Surface(physical[ground_name])
    rendered_ground = Surface(render[render_name])
    building = Surface(physical[building_name])
    ramp = Surface(physical[approach_name])
    grade = rendered_ground.floor(court.center)
    if grade is None or abs(grade-2.45) > .025 or abs(ground.floor(court.center)-grade) > .005:
        raise ValueError('Unexpected courtyard floor elevation')
    first_floor = min(v.z for v in building.vertices if grade+2.6 < v.z < grade+4.4)
    paving = grade+.035
    x,y = court.garden_limits(hall)
    landscape, formal, collision = Mesh(),Mesh(),Mesh()
    rng = Random(29)
    garden(landscape,court,x,y,grade,paving,rng)
    sculpture(landscape,collision,court.xy,paving)
    facade_report = facade(formal,collision,court,hall,grade,first_floor)
    route, height = portal_route(court,ramp,x)
    wall_count = seat_walls(landscape,collision,court,hall,grade,facade_report['gallery_wall_spans_m'],route)
    check_clearance(landscape,hall,'Landscape')
    check_clearance(formal,hall,'Facade detail')
    check_clearance(collision,building,'New collisions')
    verify_route(route,height,building,ground,ramp,collision.tree())
    landscape.append(formal)
    court.report.update({
        'ground_z': grade, 'sculpture_base_xyz': [*court.center,paving],
        'sculpture_tip_z': paving+1.52+2.799,
        'portal_to_plaza_xyz': [[*p,height] for p in route], 'seat_wall_count': wall_count, **facade_report,
    })
    visual, nf = supplemental_glb(landscape,LANDSCAPE,court.report,temp/'visual.glb',False)
    physical, nc = supplemental_glb(collision,OBSTACLES,court.report,temp/'physical.glb',True)
    if nf+nc > 20000:
        raise ValueError(f'Courtyard is over budget: {nf} render + {nc} collider triangles')
    print('COURTYARD',json.dumps(court.report,ensure_ascii=False),flush=True)
    print(f'FACES {LANDSCAPE}: {nf}; {OBSTACLES}: {nc}; total {nf+nc}',flush=True)
    return {
        RENDER: add_supplement(render_doc,render_bin,visual),
        COLLIDER: add_supplement(collision_doc,collision_bin,physical),
    }


def main():
    paths = (RENDER,COLLIDER)
    originals = {path:path.read_bytes() for path in paths}
    temp = SCRIPTS.parent.parent / f'.science-courtyard-{uuid4().hex}'
    temp.mkdir()
    try:
        updated = build(originals,temp)
        staged = {}
        for path in paths:
            staged[path] = temp/path.name
            staged[path].write_bytes(updated[path])
            glb.read_glb(staged[path].read_bytes())
        if any(path.read_bytes() != originals[path] for path in paths):
            raise RuntimeError('An academy GLB changed during the build')
        installed = []
        try:
            for path in paths:
                if updated[path] != originals[path]:
                    staged[path].replace(path)
                    installed.append(path)
        except OSError:
            for path in installed:
                staged[path].write_bytes(originals[path])
                staged[path].replace(path)
            raise
        for path in paths:
            print(f'SIZE {path.name}: {len(originals[path])} -> {len(updated[path])} bytes',flush=True)
    finally:
        for path in temp.iterdir():
            path.unlink()
        temp.rmdir()


if __name__ == '__main__':
    main()
