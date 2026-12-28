"""Build the measured pond and the photographed garden frontage in atlas coordinates."""

import json
from math import ceil, cos, exp, pi, sin, sqrt
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon


GARDEN_POND = 628947546
STUDY = 1312371956
BASE_HEIGHT = .26
WATER_HEIGHT = .09
NAME = '20 书香园'
PALETTE = {
    'red_wall': ('月洞门朱墙', '#a03848', .88),
    'plinth': ('墙脚灰石', '#8e9189', .84),
    'cream': ('浅色檐口', '#e9dbbe', .75),
    'stone': ('白石桥和栏杆', '#d4d0c2', .80),
    'path': ('庭院浅灰石板', '#a9a99d', .90),
    'porch': ('朱漆圆柱', '#9f3834', .72),
    'beam': ('青蓝彩梁', '#214a4e', .78),
    'detail': ('檐枋浅金', '#c9a773', .79),
    'dark_wood': ('深色花栏', '#4a352a', .77),
    'study_frame': ('香山书房深色窗框', '#343d3a', .63),
    'study_glass': ('香山书房封窗玻璃', '#688d98', .26),
    'roof': ('青绿琉璃瓦', '#356650', .53),
    'tile': ('青绿瓦陇', '#4d7d64', .53),
    'ridge': ('深绿正脊', '#234e41', .58),
    'bronze': ('庭院塑像', '#555048', .80),
    'sandstone': ('书香园题字石', '#b18b53', .88),
    'inscription': ('景石题字', '#344b53', .72),
    'soil': ('花坛草地', '#567045', .97),
    'flowers': ('入口花带', '#a74655', .94),
    'water': ('书香园池水', '#406963', .29),
}


def signed_area(ring):
    return sum(a.x * b.y - a.y * b.x for a, b in zip(ring, ring[1:] + ring[:1]))


def linear(srgb):
    return srgb / 12.92 if srgb <= .04045 else ((srgb + .055) / 1.055) ** 2.4


def build_materials():
    materials = {}
    for key, (label, color, roughness) in PALETTE.items():
        rgb = [linear(int(color[offset:offset + 2], 16) / 255) for offset in (1, 3, 5)]
        material = bpy.data.materials.new(f'书香园 · {label}')
        material.diffuse_color = (*rgb, 1)
        material.use_nodes = True
        shader = material.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = (*rgb, 1)
        shader.inputs['Roughness'].default_value = roughness
        if key == 'study_glass':
            material.surface_render_method = 'BLENDED'
            shader.inputs['Alpha'].default_value = .73
            shader.inputs['Metallic'].default_value = .13
        materials[key] = material
    return materials


class Mesh:
    def __init__(self):
        self.vertices, self.faces, self.materials = [], [], []

    def face(self, points, material):
        points = [Vector(point) for point in points]
        if len(points) < 3 or (points[1] - points[0]).cross(points[2] - points[0]).length < 1e-7:
            return
        base = len(self.vertices)
        self.vertices.extend(points)
        self.faces.append(tuple(range(base, base + len(points))))
        self.materials.append(material)

    def polygon(self, points, z, material):
        if signed_area(points) < 0:
            points = points[::-1]
        loop = [Vector((point.x, point.y, z)) for point in points]
        for tri in tessellate_polygon([loop]):
            if isinstance(tri[0], int):
                tri = [loop[index] for index in tri]
            if (tri[1] - tri[0]).cross(tri[2] - tri[0]).z < 0:
                tri = tri[::-1]
            self.face(tri, material)

    def prism(self, points, lower, upper, material):
        if signed_area(points) < 0:
            points = points[::-1]
            if not isinstance(upper, (int, float)):
                upper = upper[::-1]
            if not isinstance(lower, (int, float)):
                lower = lower[::-1]
        if isinstance(lower, (int, float)):
            lower = [lower] * len(points)
        if isinstance(upper, (int, float)):
            upper = [upper] * len(points)
        low = [(p.x, p.y, z) for p, z in zip(points, lower)]
        high = [(p.x, p.y, z) for p, z in zip(points, upper)]
        self.face(high, material)
        self.face(low[::-1], material)
        for i in range(len(points)):
            j = (i + 1) % len(points)
            self.face([low[i], low[j], high[j], high[i]], material)

    def extrusion(self, frame, section, back, front, material):
        near = [frame.point(x, front, z) for x, z in section]
        far = [frame.point(x, back, z) for x, z in section]
        self.face(near[::-1], material)
        self.face(far, material)
        for i in range(len(section)):
            j = (i + 1) % len(section)
            self.face([near[i], near[j], far[j], far[i]], material)

    def object(self, scene, name, palette=None):
        data = bpy.data.meshes.new(name)
        data.from_pydata(self.vertices, [], self.faces)
        data.update()
        if palette:
            keys = list(dict.fromkeys(self.materials))
            indices = {key: i for i, key in enumerate(keys)}
            for key in keys:
                data.materials.append(palette[key])
            for poly, key in zip(data.polygons, self.materials):
                poly.material_index = indices[key]
        obj = bpy.data.objects.new(name, data)
        obj['source_object'] = name
        obj['source_collection'] = '12  湖畔 · 教学区与场馆'
        obj['layout_source'] = '第31版地图与用户书香园现场照片'
        scene.collection.objects.link(obj)
        return obj


class Frame:
    def __init__(self, center, front):
        self.center = Vector(center).to_2d()
        self.front = Vector(front).to_2d().normalized()
        self.right = Vector((self.front.y, -self.front.x))

    def point(self, x, y, z=0):
        loc = self.center + self.right * x + self.front * y
        return Vector((loc.x, loc.y, z))

    def offset(self, x, y):
        return Frame(self.point(x, y), self.front)

    def rect(self, x, y, width, depth):
        return [self.point(x+a*width/2, y+b*depth/2).to_2d()
                for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


def edges(points):
    return zip(points, points[1:] + points[:1])


def tube(mesh, a, b, radius, material, sides=9):
    a, b = Vector(a), Vector(b)
    direction = b - a
    if direction.length <= 1e-6:
        return
    axis = direction.normalized()
    normal = axis.cross(Vector((0, 0, 1)))
    if normal.length < .01:
        normal = axis.cross(Vector((1, 0, 0)))
    normal.normalize()
    tangent = axis.cross(normal)
    offsets = [(normal*cos(i*2*pi/sides) + tangent*sin(i*2*pi/sides))*radius for i in range(sides)]
    first, second = [a + delta for delta in offsets], [b + delta for delta in offsets]
    mesh.face(first[::-1], material)
    mesh.face(second, material)
    for i in range(sides):
        j = (i + 1) % sides
        mesh.face([first[i], first[j], second[j], second[i]], material)


def beam(mesh, a, b, width, height, material):
    a, b = Vector(a), Vector(b)
    lateral = (b - a).to_2d()
    if lateral.length <= 1e-6:
        return
    lateral = Vector((-lateral.y, lateral.x)).normalized() * width/2
    mesh.prism([a.to_2d()-lateral, b.to_2d()-lateral, b.to_2d()+lateral, a.to_2d()+lateral],
               [a.z-height, b.z-height, b.z-height, a.z-height],
               [a.z, b.z, b.z, a.z], material)


def curved_gate(visible, collision, frame):
    radius = 1.78
    circular_center = BASE_HEIGHT + 1.61
    half_span = 5.6
    floor = BASE_HEIGHT - .07
    opening_foot = sqrt(radius**2 - (floor - circular_center)**2)
    head = lambda x: BASE_HEIGHT + 2.55 + 1.58 * exp(-((x / 2.78) ** 2)) + .13 * (x / half_span) ** 6
    samples = sorted({-half_span, -radius, -opening_foot, opening_foot, radius, half_span}
                     | {round(i*.175, 6) for i in range(-32, 33)})
    upper = lambda x: circular_center + sqrt(max(0, radius**2-x*x))
    lower = lambda x: max(floor, circular_center - sqrt(max(0, radius**2-x*x)))
    for a, b in zip(samples, samples[1:]):
        mid = (a + b) / 2
        if abs(mid) >= radius:
            bands = [(floor, floor)]
        else:
            bands = [(upper(a), upper(b))]
        for low_a, low_b in bands:
            outline = [(a, low_a), (b, low_b), (b, head(b)), (a, head(a))]
            visible.extrusion(frame, outline, -.22, .21, 'red_wall')
            collision.extrusion(frame, outline, -.22, .21, 'plinth')
        if opening_foot < abs(mid) < radius:
            outline = [(a, floor), (b, floor), (b, lower(b)), (a, lower(a))]
            visible.extrusion(frame, outline, -.22, .21, 'red_wall')
            collision.extrusion(frame, outline, -.22, .21, 'plinth')

        for y0, y1 in ((-.48, -.18), (-.18, .18), (.18, .48)):
            curve = [(a, head(a)+.10), (b, head(b)+.10), (b, head(b)+.24), (a, head(a)+.24)]
            shade = 'roof' if abs(y0) != .18 else 'tile'
            visible.extrusion(frame, curve, y0, y1, shade)
        cream = [(a, head(a)-.03), (b, head(b)-.03), (b, head(b)+.103), (a, head(a)+.103)]
        visible.extrusion(frame, cream, -.32, .32, 'cream')
        tube(visible, frame.point(a, .02, head(a)+.27), frame.point(b, .02, head(b)+.27),
             .10, 'ridge', 7)
        high = head(mid)+.23
        tube(visible, frame.point(mid, -.50, high-.035), frame.point(mid, .50, high-.035),
             .065, 'tile', 7)

    for i in range(52):
        p, q = [pi * 2 * j / 52 for j in (i, i+1)]
        ring = [(r*cos(theta), circular_center+r*sin(theta))
                for r,theta in ((radius-.035,p), (radius+.16,p), (radius+.16,q), (radius-.035,q))]
        if max(z for _, z in ring) < floor:
            continue
        ring = [(x, max(z, floor)) for x,z in ring]
        visible.extrusion(frame, ring, -.27, .28, 'cream')

    for x in (-half_span + .35, half_span - .35):
        visible.prism(frame.rect(x, 0, .6, .58), floor, BASE_HEIGHT+.24, 'plinth')
    for x in (-4.2, 4.2):
        visible.prism(frame.rect(x, .28, .22, .21), BASE_HEIGHT+1.75, BASE_HEIGHT+2.12, 'dark_wood')


def roof(visible, frame, width, depth, eave, height):
    a, b = width/2, depth/2
    end = a*.79

    def lap(u, t, sign):
        x = u * (a*(1-t) + end*t)
        y = sign * (b*(1-t) + .06*t)
        lift = .28 * abs(u)**7
        z = eave + height*(.54*t+.46*t*t) + lift*(1-t)
        return frame.point(x, y, z)

    stations = (0, .18, .37, .56, .75, 1)
    columns = [i/12 for i in range(-12, 13)]
    for sign in (-1, 1):
        for u,v in zip(columns, columns[1:]):
            for lo,hi in zip(stations, stations[1:]):
                face = [lap(u, lo, sign),lap(v, lo, sign),lap(v, hi, sign),lap(u, hi, sign)]
                visible.face(face[::-1 if sign > 0 else 1], 'roof')
            tube(visible, lap(u,0,sign), lap(v,0,sign), .054, 'ridge', 7)
        for i in range(-ceil(a/.21), ceil(a/.21)+1):
            u = i / ceil(a/.21)
            for lo,hi in zip(stations, stations[1:]):
                start,end_point = lap(u,lo,sign),lap(u,hi,sign)
                start.z += .018
                end_point.z += .018
                tube(visible, start, end_point, .029, 'tile', 5)
    for u in (-1, 1):
        for lo, hi in zip(stations, stations[1:]):
            face = [lap(u,lo,-1),lap(u,lo,1),lap(u,hi,1),lap(u,hi,-1)]
            visible.face(face[::1 if u > 0 else -1], 'roof')
            for sign in (-1, 1):
                tube(visible, lap(u,lo,sign), lap(u,hi,sign), .095, 'ridge', 7)
    tube(visible, frame.point(-end-.16,0,eave+height+.04), frame.point(end+.16,0,eave+height+.04),
         .11,'ridge',9)
    for sign in (-1,1):
        tip = frame.point(sign*(end+.22),0,eave+height+.12)
        tube(visible, frame.point(sign*(end-.20),0,eave+height+.04),tip,.13,'tile',7)


def pavilion(visible, collision, frame, width, depth, *, terrace=BASE_HEIGHT+.52, railing=False):
    deck = frame.rect(0,0,width,depth)
    visible.prism(deck, terrace-.31, terrace, 'stone')
    collision.prism(deck, terrace-.31, terrace, 'stone')
    for x in (-width*.38, -width*.13, width*.13, width*.38):
        for y in (-depth*.34, depth*.34):
            visible.prism(frame.rect(x,y,.57,.57), terrace, terrace+.31, 'plinth')
            visible.prism(frame.rect(x,y,.48,.48), terrace+.31, terrace+.44, 'stone')
            tube(visible,frame.point(x,y,terrace+.44),frame.point(x,y,terrace+3.05),.17,'porch',12)
            collision.prism(frame.rect(x,y,.32,.32), terrace, terrace+3.05, 'porch')
            visible.prism(frame.rect(x,y,.5,.44),terrace+2.88,terrace+3.08,'detail')
    for y in (-depth*.38, depth*.38):
        visible.prism(frame.rect(0,y,width*.87,.27),terrace+2.92,terrace+3.35,'beam')
        visible.prism(frame.rect(0,y,width*.87,.29),terrace+3.28,terrace+3.39,'cream')
        for i in range(-4,5):
            x=i*width*.09
            tube(visible,frame.point(x-.13,y,terrace+3.02),frame.point(x+.14,y,terrace+3.21),
                 .026,'detail',6)
    visible.prism(frame.rect(0,0,width+.3,depth+.36),terrace+3.35,terrace+3.55,'cream')
    roof(visible,frame,width+.68,depth+.77,terrace+3.52,1.36 if width > 6 else 1.07)
    if railing:
        for side in (-1,1):
            a,b = (frame.point(side*(width*.46),offset*(depth*.47),terrace) for offset in (-1,1))
            fence_edge(visible,collision,a,b,wood=True)
        a,b = (frame.point(offset*(width*.44),-depth*.46,terrace) for offset in (-1,1))
        fence_edge(visible,collision,a,b,wood=True)


def fence_edge(visible, collision, a, b, *, wood=False):
    width = .16 if wood else .19
    material = 'dark_wood' if wood else 'stone'
    height = .92 if wood else 1.0
    up = Vector((0,0,1))
    span = (b-a).length
    segments = max(1, ceil(span / (1.35 if wood else 1.9)))
    beam(collision,a+up*height,b+up*height,.12,height,material)
    beam(visible,a+up*height,b+up*height,width,.123,material)
    beam(visible,a+up*.23,b+up*.23,width,.12,material)
    for i in range(segments+1):
        p = a.lerp(b,i/segments)
        tube(visible,p,p+up*(height+.045),width,material,4)
    for i in range(segments):
        lo=a.lerp(b,(i+.13)/segments)
        hi=a.lerp(b,(i+.87)/segments)
        if wood:
            tube(visible,lo+up*.23,hi+up*.80,.031,material,6)
            tube(visible,lo+up*.80,hi+up*.23,.031,material,6)
        else:
            mid=(lo+hi)/2
            tube(visible,mid+up*.17,mid+up*.89,.047,material,6)


def ring_shape(center, radii, count):
    return [Vector((center.x+radii[0]*cos(i*2*pi/count),center.y+radii[1]*sin(i*2*pi/count)))
            for i in range(count)]


def statue(visible, collision, frame, z):
    for width,depth,lo,hi,mat in ((2.05,1.58,z,z+.24,'stone'),(1.79,1.31,z+.24,z+.39,'plinth'),
                                 (1.42,1.06,z+.39,z+.51,'sandstone')):
        visible.prism(frame.rect(0,0,width,depth),lo,hi,mat)
    collision.prism(frame.rect(0,0,1.68,1.23),z,z+.51,'stone')
    layers = [(0,.49,.39),(.20,.50,.38),(.60,.38,.27),(1.10,.32,.23),
              (1.34,.25,.20),(1.49,.14,.13),(1.61,.185,.155),(1.80,.142,.136),(1.86,.077,.107)]
    rings = [[frame.point(rx*cos(i*2*pi/12),ry*sin(i*2*pi/12),z+.5+h) for i in range(12)]
             for h,rx,ry in layers]
    visible.face(rings[0][::-1], 'bronze')
    for low,high in zip(rings,rings[1:]):
        for i in range(12):
            j=(i+1)%12
            visible.face([low[i],low[j],high[j],high[i]],'bronze')
    visible.face(rings[-1], 'bronze')
    for side in (-1,1):
        tube(visible,frame.point(side*.27, .03,z+1.87),frame.point(side*.13,.23,z+1.4),
             .14,'bronze',8)
    visible.prism(frame.rect(0,.58,.66,.40),z+.52,z+.56,'cream')


def stone_sign(visible, collision, frame):
    center = frame.center
    flower_ring = ring_shape(center,(2.55,1.55),24)
    visible.polygon(flower_ring, BASE_HEIGHT+.05,'soil')
    for i in range(24):
        theta = i*2*pi/24
        foot = frame.point(2.03*cos(theta),1.15*sin(theta),BASE_HEIGHT+.055)
        tube(visible,foot,foot+Vector((0,0,.13+.06*(i%3))),.072,'flowers',5)
    for lo,hi in edges(flower_ring):
        beam(visible,lo.to_3d()+Vector((0,0,BASE_HEIGHT+.16)),
             hi.to_3d()+Vector((0,0,BASE_HEIGHT+.16)),.16,.155,'stone')

    outline=[(-1.42,-.58),(-.89,-.84),(.35,-.72),(1.21,-.70),(1.47,-.29),(1.32,.49),
             (.50,.72),(-.64,.69),(-1.31,.47)]
    rings=[[frame.point(x*scale,y*scale-.16*level,BASE_HEIGHT+level)
            for x,y in outline] for scale,level in ((1,0),(.92,.53),(.68,1.1),(.36,1.32))]
    for low,high in zip(rings,rings[1:]):
        for i in range(len(outline)):
            j=(i+1)%len(outline)
            visible.face([low[i],low[j],high[j],high[i]],'sandstone')
    visible.face(rings[-1], 'sandstone')
    collision.prism(frame.rect(0,0,2.2,1.19),BASE_HEIGHT,BASE_HEIGHT+.96,'sandstone')


def add_sign_letters(scene, frame, palette):
    font = next((font for font in bpy.data.fonts if font.packed_file and any(
        candidate in font.name.casefold() for candidate in ('song','hei','cjk','simsun','思源','宋','楷')
    )), None)
    if font is None:
        fallback = Path('/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc')
        if not fallback.exists():
            return
        font = bpy.data.fonts.load(str(fallback), check_existing=True)
    text = bpy.data.curves.new('书香园题字', 'FONT')
    text.body, text.font, text.size = '书香园', font, .43
    text.align_x, text.align_y = 'CENTER', 'CENTER'
    text.extrude = .002
    text.materials.append(palette['inscription'])
    label = bpy.data.objects.new('书香园 · 景石题字',text)
    scene.collection.objects.link(label)
    right = -frame.right.to_3d()
    up = (Vector((0,0,1)) - frame.front.to_3d() * .47).normalized()
    normal = right.cross(up)
    orientation = Matrix((right, up, normal)).transposed()
    label.matrix_world = Matrix.Translation(frame.point(0,.56,BASE_HEIGHT+.69)) @ orientation.to_4x4()


def pond_and_bridge(visible, collision, pond):
    visible.polygon(pond, WATER_HEIGHT,'water')
    for a,b in edges(pond):
        if (a-b).length < .18:
            continue
        beam(visible,a.to_3d()+Vector((0,0,WATER_HEIGHT+.03)),
             b.to_3d()+Vector((0,0,WATER_HEIGHT+.03)),.27,.38,'plinth')

    # The low white bridge crosses the neck on the west half of the surveyed pond.
    x = -309.4
    y_hits = [a.y+(b.y-a.y)*(x-a.x)/(b.x-a.x) for a,b in edges(pond)
              if min(a.x,b.x) <= x < max(a.x,b.x)]
    y_hits.sort()
    if len(y_hits) < 2:
        raise ValueError('The garden pond does not cross the stone bridge section')
    bank_a,bank_b = y_hits[0],y_hits[-1]
    center = Vector((x,(bank_a+bank_b)/2))
    span=max(7.0,bank_b-bank_a+2.6)
    bridge=Frame(center,(0,1))
    sections = 20
    half_w=1.49
    rise=1.21
    heights=[]
    for i in range(sections+1):
        s=i/sections
        yy=(s-.5)*span
        heights.append((yy, BASE_HEIGHT+.065+rise*sin(pi*s)**1.45))
    for index,(a,b) in enumerate(zip(heights,heights[1:])):
        y1,h1=a
        y2,h2=b
        shape=[bridge.point(x,y).to_2d() for x,y in ((-half_w,y1),(half_w,y1),(half_w,y2),(-half_w,y2))]
        deck=[h1,h1,h2,h2]
        arch=[min(h-.24,WATER_HEIGHT-.16 + rise*sin(pi*(j/sections))**.70)
              for h,j in ((h1,index),(h1,index),(h2,index+1),(h2,index+1))]
        visible.prism(shape,arch,deck,'stone')
        collision.prism(shape,arch,deck,'stone')
        for x_pos in (-half_w,half_w):
            near,far=bridge.point(x_pos,y1,h1),bridge.point(x_pos,y2,h2)
            beam(visible,near+Vector((0,0,.88)),far+Vector((0,0,.88)),.18,.14,'stone')
            beam(collision,near+Vector((0,0,.88)),far+Vector((0,0,.88)),.09,.88,'stone')
            tube(visible,near,near+Vector((0,0,.9)),.091 if index%2==0 else .050,'stone',6)
    for yy,h in (heights[0],heights[-1]):
        for xx in (-half_w,half_w):
            tube(visible,bridge.point(xx,yy,h),bridge.point(xx,yy,h+1.05),.15,'stone',6)
    return bridge.center, span


def glazed_wall(visible, collision, a, b, floor, *, entrance):
    span = (b-a).length
    axis = (b-a).normalized()
    up = Vector((0, 0, 1))
    sill, head = floor+.48, floor+2.70
    bays = max(1, ceil(span/1.75))
    step = span/bays

    def point(distance, height):
        return (a+axis*distance).to_3d() + up*height

    beam(visible, point(0, floor), point(span, floor), .25, floor+.25, 'plinth')
    beam(visible, point(0, floor+3.05), point(span, floor+3.05), .23, .35, 'cream')
    beam(collision, point(0, floor+3.05), point(span, floor+3.05), .19, 3.68, 'plinth')

    door_bay = bays//2 if entrance else -1
    for index in range(bays+1):
        at = index*step
        beam(visible, point(at-.046, head), point(at+.046, head), .14, head-floor, 'study_frame')
    for index in range(bays):
        start, end = index*step, (index+1)*step
        bottom = floor if index == door_bay else sill
        visible.face((point(start, bottom), point(end, bottom), point(end, head), point(start, head)), 'study_glass')
        if index == door_bay:
            center = (start+end)/2
            beam(visible, point(center-.035, head), point(center+.035, head), .11, head-bottom, 'study_frame')
        else:
            beam(visible, point(start, sill), point(end, sill), .23, sill-floor+.20, 'plinth')
            beam(visible, point(start, sill+1.04), point(end, sill+1.04), .11, .054, 'study_frame')


def study_building(visible, collision, footprint):
    if signed_area(footprint) < 0:
        footprint = footprint[::-1]
    center=sum(footprint,Vector((0,0)))/len(footprint)
    main=max((b-a for a,b in edges(footprint)),key=lambda axis: axis.length_squared).normalized()
    front=Vector((-main.y,main.x))
    if front.y<0:
        front=-front
    frame=Frame(center,front)
    floor = BASE_HEIGHT+.18
    ceiling = floor+3.04
    visible.polygon(footprint, floor, 'stone')
    visible.polygon(footprint, ceiling, 'cream')
    sides = list(edges(footprint))
    approach = frame.point(12,3).to_2d()
    door_side = min((i for i, (a,b) in enumerate(sides) if (b-a).length >= 4),
                    key=lambda i: (sum(sides[i], Vector((0,0)))/2-approach).length_squared)
    for index, (a,b) in enumerate(sides):
        glazed_wall(visible, collision, a, b, floor, entrance=index == door_side)

    # The two glazed wings keep separate tiled roofs above the surveyed perimeter.
    local = [((p-center).dot(frame.right), (p-center).dot(frame.front)) for p in footprint]
    for half in (-1, 1):
        wing = [(x,y) for x,y in local if (y-.75)*half >= 0]
        x_min, x_max = min(x for x,_ in wing), max(x for x,_ in wing)
        y_min, y_max = min(y for _,y in wing), max(y for _,y in wing)
        middle = frame.offset((x_min+x_max)/2, (y_min+y_max)/2)
        roof(visible, middle, x_max-x_min+.76, y_max-y_min+.80, ceiling+.03, 1.12)
    return frame


def build_garden(visible_scene, collision_scene, map_path, projected, grade_one_front=None):
    """Build garden exterior and simple shared walkable/collision geometry."""
    shapes = {key: [(projected @ Vector((x,y,0))).to_2d() for x,y in points]
              for key, _, points in json.loads(Path(map_path).read_text(encoding='utf-8-sig'))
              if key in {GARDEN_POND, STUDY}}
    if shapes.keys() != {GARDEN_POND, STUDY}:
        raise ValueError('Missing the two garden plan outlines')
    pond,study=(shapes[key][:-1] for key in (GARDEN_POND,STUDY))

    north_plaza=Vector((grade_one_front or {}).get('position',(-263.964,-139.206,.61))).to_2d()
    site=Vector((-271.4,-190.5))
    entrance=Frame(site,north_plaza-site)
    visible, collision=Mesh(), Mesh()
    # Broad approach, low podium, then three steps inside the moon gate.
    outer=entrance.rect(0,3.7,13.1,7.4)
    visible.prism(outer,-.24,BASE_HEIGHT,'path')
    collision.prism(outer,-.24,BASE_HEIGHT,'path')
    court=entrance.rect(0,-7.24,11.3,9.9)
    visible.prism(court,-.25,BASE_HEIGHT+.51,'path')
    collision.prism(court,-.25,BASE_HEIGHT+.51,'path')
    for i in range(3):
        yy=-.60-i*.68
        z=BASE_HEIGHT+.17*(i+1)
        slabs=entrance.rect(0,yy,7.72,.75)
        visible.prism(slabs,-.15,z,'stone')
        collision.prism(slabs,-.15,z,'stone')
    visible.prism(entrance.rect(0,-.017,6.4,.64),-.26,BASE_HEIGHT,'stone')
    collision.prism(entrance.rect(0,-.017,6.4,.64),-.26,BASE_HEIGHT,'stone')
    curved_gate(visible,collision,entrance)
    sign=entrance.offset(-2.92,3.73)
    stone_sign(visible,collision,sign)
    statue(visible,collision,entrance.offset(0,-6.53),BASE_HEIGHT+.51)
    pavilion(visible,collision,entrance.offset(0,-11.25),11.1,4.45)
    water_pavilion=entrance.offset(-9.20,-12.15)
    pavilion(visible,collision,water_pavilion,5.4,5.1,railing=True)
    pavilion(visible,collision,entrance.offset(8.1,-11.75),4.55,4.1)
    # Horizontal connections between the court and two smaller pavilions.
    for x,width in ((-6.62,5.20),(6.65,4.65)):
        spur=entrance.rect(x,-11.8,width,2.05)
        visible.prism(spur,BASE_HEIGHT+.13,BASE_HEIGHT+.53,'path')
        collision.prism(spur,BASE_HEIGHT+.13,BASE_HEIGHT+.53,'path')
    for x in (-5.4,5.4):
        a,b=(entrance.point(x,y,BASE_HEIGHT+.51) for y in (-2.84,-9.45))
        fence_edge(visible,collision,a,b)

    bridge,span=pond_and_bridge(visible,collision,pond)
    # Link both banks and the reading room using the approximate original near-lake grade.
    for a,b,width in (
        (entrance.point(0,7.2,BASE_HEIGHT),Vector((-261.0,-179.5,-.11)),3.10),
        (entrance.point(-6.1,6.1,BASE_HEIGHT),Vector((-286,-188,BASE_HEIGHT)),2.25),
        (Vector((-286,-188,BASE_HEIGHT)),Vector((-309.4,bridge.y+span*.5-.12,BASE_HEIGHT)),2.05),
        (Vector((-309.4,bridge.y-span*.5+.12,BASE_HEIGHT)),Vector((-308,-220.5,BASE_HEIGHT)),1.95),
        (Vector((-308,-220.5,BASE_HEIGHT)),Vector((-293,-228.8,BASE_HEIGHT)),1.75),
        (Vector((-270,-236.8,BASE_HEIGHT)),Vector((-264,-231.8,BASE_HEIGHT)),2.30),
    ):
        beam(visible,a,b,width,.42,'path')
        beam(collision,a,b,width,.42,'path')
    study_frame=study_building(visible,collision,study)
    palette=build_materials()
    visible.object(visible_scene,NAME+' · 月洞门、拱桥与书房',palette)
    collision.object(collision_scene,NAME+' · 地面与构件碰撞')
    add_sign_letters(visible_scene,sign,palette)

    def to_three(point):
        return [round(point.x,3),round(point.z,3),round(-point.y,3)]

    def site_pose(frame, center, camera, walk):
        return {'position':to_three(frame.point(*center)), 'camera_pos':to_three(frame.point(*camera)),
                'camera_target':to_three(frame.point(center[0],center[1],center[2]+1.35)),
                'walk_pos':to_three(frame.point(*walk))}

    return {
        'source_footprints': [GARDEN_POND, STUDY],
        'high_one_overlook': to_three((north_plaza + Vector((7,-2))).to_3d()+Vector((0,0,11.5))),
        'garden': site_pose(entrance,(0,-4.8,BASE_HEIGHT+.51),(0,11.8,8.9),(1.5,1.0,BASE_HEIGHT+.16)),
        'study': site_pose(study_frame,(0,0,BASE_HEIGHT+.18),(17,13,12.7),(12,3,BASE_HEIGHT+.30)),
        'pavilion': site_pose(water_pavilion,(0,0,BASE_HEIGHT+.52),(0,9,6.8),(0,1.7,BASE_HEIGHT+.71)),
    }
