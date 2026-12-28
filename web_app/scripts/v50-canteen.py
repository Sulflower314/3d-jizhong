"""Model the connected canteens from the supplied footprints and facade photo."""

import importlib.util
import json
from math import ceil
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


CANTEENS = {55: (630760480,), 56: (630760479, 630760481)}
COLLECTION = '13  北区 · 教学与生活区'
GRADE = -.20
ENTRANCE = .28
FIRST_FLOOR_TOP = 3.85
PODIUM_TOP = 7.55
DORM_HEIGHT = 3.12
DORM_FLOORS = 3
PALETTE = {
    'brick': ('红砖外墙', '#a05f50', .82),
    'dark_brick': ('深红砖构件', '#884b40', .84),
    'cream': ('象牙白腰线', '#d9cdb5', .69),
    'stone': ('浅灰花岗石', '#aaa9a6', .85),
    'roof': ('绿瓦檐口与坡屋面', '#38604b', .68),
    'window': ('蓝灰玻璃', '#3a4e55', .37),
    'frame': ('浅灰窗框', '#b1b5af', .58),
    'rail': ('宿舍阳台栏杆', '#555851', .69),
    'letter': ('银灰餐厅字牌', '#b4b7b3', .62),
}


def source_geometry():
    spec = importlib.util.spec_from_file_location('canteen_geometry', Path(__file__).with_name('v50-science.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def edges(ring):
    return zip(ring, ring[1:] + ring[:1])


def ring_world(points, transform):
    if points[0] != points[-1]:
        raise ValueError('Expected a closed canteen footprint')
    ring = [(transform @ Vector((*point, 0))).to_2d() for point in points[:-1]]
    area = sum(a.x * b.y - a.y * b.x for a, b in edges(ring))
    return ring if area > 0 else list(reversed(ring))


def edge_key(a, b):
    return tuple(sorted(tuple(round(value, 4) for value in point) for point in (a, b)))


def front_edge(ring, outline_counts, direction=-1):
    candidates = []
    for a, b in edges(ring):
        delta = b - a
        normal = Vector((delta.y, -delta.x)).normalized()
        if direction * normal.x > .8 and outline_counts[edge_key(a, b)] == 1:
            candidates.append((delta.length, a, b))
    _, a, b = max(candidates, key=lambda edge: edge[0])
    return a, b


class Facade:
    def __init__(self, a, b, beam):
        self.a = a
        self.length = (b - a).length
        self.axis = (b - a).normalized()
        self.normal = Vector((self.axis.y, -self.axis.x))
        self.beam = beam

    def point(self, along, outward=0):
        return self.a + self.axis * along + self.normal * outward

    def strip(self, mesh, start, end, outward, low, high, key, radius=.055):
        self.beam(mesh, self.point(start, outward), self.point(end, outward), radius, low, high, key)

    def box(self, mesh, start, end, back, front, low, high, key):
        ring = [self.point(start, front), self.point(end, front), self.point(end, back), self.point(start, back)]
        mesh.prism(ring, low, high, key)

    def window(self, mesh, start, width, height, sill, outward=.02, mullions=4):
        end = start + width
        head = sill + height
        self.strip(mesh, start, end, outward, sill, head, 'window', .024)
        for z in (sill, sill + height*.60, head):
            self.strip(mesh, start, end, outward+.04, z-.025, z+.025, 'frame', .029)
        for panel in range(mullions+1):
            x = start + width*panel/mullions
            self.strip(mesh, x-.025, x+.025, outward+.048, sill, head, 'frame', .032)


def podium(visible, collision, ring, main_front, outline_counts, beam):
    for mesh in (visible, collision):
        mesh.prism(ring, GRADE-.16, ENTRANCE, 'stone')
        mesh.prism(ring, FIRST_FLOOR_TOP, PODIUM_TOP, 'brick')
    for a, b in edges(ring):
        if outline_counts[edge_key(a, b)] != 1:
            continue
        facade = Facade(a, b, beam)
        length = facade.length
        porch = edge_key(a, b) == edge_key(*main_front)
        for mesh in (visible, collision):
            facade.strip(mesh, 0, length, -2.10 if porch else -.09, ENTRANCE, FIRST_FLOOR_TOP, 'brick', .18)
        facade.strip(visible, 0, length, .04, FIRST_FLOOR_TOP-.12, FIRST_FLOOR_TOP+.09, 'cream', .10)
        facade.strip(visible, 0, length, .08, PODIUM_TOP-.16, PODIUM_TOP+.07, 'cream', .16)
        if length < 3:
            continue
        bays = max(1, round(length / 4.8))
        span = length / bays
        for bay in range(bays):
            width = span * .72
            u = (bay+.5)*span
            facade.window(visible, u-width/2, width, 2.15, 4.75)
            if porch:
                facade.window(visible, u-width/2, width, 2.30, ENTRANCE+.28, outward=-1.88)
        if porch:
            for index in range(bays+1):
                u = min(length-.28, max(.28, index*span))
                for mesh in (visible, collision):
                    facade.box(mesh, u-.20, u+.20, -.52, -.08, ENTRANCE, FIRST_FLOOR_TOP, 'stone')
            for mesh in (visible, collision):
                for u in (-.14, length+.14):
                    facade.box(mesh, u-.03, u+.03, -2.10, -.10, ENTRANCE, FIRST_FLOOR_TOP, 'brick')
        else:
            for bay in range(bays):
                width = span * .56
                u = (bay+.5)*span
                facade.window(visible, u-width/2, width, 1.58, 1.45)


def skirt(mesh, facade, depth, height):
    a, b = facade.point(0, .62), facade.point(facade.length, .62)
    c, d = facade.point(facade.length, -depth), facade.point(0, -depth)
    mesh.face([(p.x, p.y, height+z) for p, z in ((a, 0), (b, 0), (c, .43), (d, .43))], 'roof')


def dormitory(visible, collision, shell, start, end, inset, depth, levels):
    beam = shell.beam
    front = Facade(shell.point(start, -inset), shell.point(end, -inset), beam)
    length = front.length
    top = PODIUM_TOP + levels * DORM_HEIGHT
    for mesh in (visible, collision):
        front.box(mesh, 0, length, -depth, 0, PODIUM_TOP, top, 'brick')
    back = Facade(front.point(length, -depth), front.point(0, -depth), beam)
    for level in range(levels):
        z = PODIUM_TOP + level * DORM_HEIGHT
        front.box(visible, -.10, length+.10, -2.1, 1.55, z+.03, z+.20, 'cream')
        front.strip(visible, 0, length, 1.45, z+.28, z+.42, 'brick', .12)
        front.strip(visible, .18, length-.18, 1.47, z+.99, z+1.05, 'rail', .026)
        posts = max(6, ceil(length / .45))
        for post in range(posts+1):
            u = .18 + (length-.36)*post/posts
            front.strip(visible, u-.016, u+.016, 1.47, z+.43, z+1.01, 'rail', .026)
        bays = max(2, round(length / 3.55))
        span = length / bays
        for bay in range(bays):
            u = bay * span + .48
            for facade in (front, back):
                facade.window(visible, u, span*.43, 1.35, z+.94, mullions=2)
                facade.window(visible, u+span*.48, span*.22, 1.95, z+.25, mullions=1)
            front.strip(visible, bay*span+.04, bay*span+.33, .76, z+.20, z+DORM_HEIGHT-.09, 'dark_brick', .35)
        for a, b in ((front.point(0, -depth), front.point(0)), (front.point(length), front.point(length, -depth))):
            trim = Facade(a, b, beam)
            trim.strip(visible, -.06, trim.length+.06, .05, z+.03, z+.20, 'cream', .09)
    for facade in (front, back):
        facade.strip(visible, -.28, length+.28, .08, top-.06, top+.14, 'cream', .28)
        skirt(visible, facade, depth*.52, top+.13)
    front.box(visible, -.22, length+.22, -depth*.5-.18, -depth*.5+.18, top+.53, top+.72, 'roof')
    wing_start = length - min(3.65, length*.22)
    front.box(visible, wing_start, length+.25, -depth-.30, -.1, top-.22, top+1.15, 'dark_brick')
    front.box(visible, wing_start-.04, length+.29, -depth-.34, -.06, top+1.09, top+1.22, 'cream')


def landing(visible, collision, front, deep, broad):
    center = front.length / 2
    half_width = min(5.8 if broad else 2.4, front.length*.39)
    for mesh in (visible, collision):
        if broad:
            platform = [front.point(center+u, offset) for u, offset in (
                (-half_width-1.6, deep+5.0), (half_width+1.6, deep+5.0),
                (half_width+1.6, deep-.1), (-half_width-1.6, deep-.1),
            )]
            mesh.prism(platform, GRADE-.16, (GRADE, GRADE, GRADE+.06, GRADE+.06), 'stone')
        for step in range(3):
            reach = (3-step) * deep/3
            top = GRADE + (ENTRANCE-GRADE)*(step+1)/3
            front.box(mesh, center-half_width, center+half_width, -.15, reach, GRADE-.09, top, 'stone')
    for line in (-1, 1):
        u = center + line*(half_width+.18)
        front.box(visible, u-.16, u+.16, .0, deep*.96, GRADE, ENTRANCE+.08, 'stone')
    return front.point(center, deep+.60)


def colors(linear_rgb):
    result = {}
    for key, (label, color, roughness) in PALETTE.items():
        name = f'校园餐厅 · {label}'
        material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        rgba = (*linear_rgb(color), 1)
        material.diffuse_color = rgba
        material.use_nodes = True
        shader = material.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value = rgba
        shader.inputs['Roughness'].default_value = roughness
        result[key] = material
    return result


def object_from_mesh(scene, name, parts, palette=None):
    data = bpy.data.meshes.new(name)
    data.from_pydata(parts.vertices, [], parts.faces)
    data.update()
    if palette:
        surfaces = list(dict.fromkeys(parts.surfaces))
        for key in surfaces:
            data.materials.append(palette[key])
        indices = {key: index for index, key in enumerate(surfaces)}
        for face, surface in zip(data.polygons, parts.surfaces):
            face.material_index = indices[surface]
    obj = bpy.data.objects.new(name, data)
    obj['source_object'] = name
    obj['source_collection'] = COLLECTION
    scene.collection.objects.link(obj)
    return obj


def lettering(scene, name, facade, palette):
    font = next((font for font in bpy.data.fonts if font.packed_file and any(
        token in font.name.casefold() for token in ('cjk', 'song', 'hei', 'simsun', '思源', '宋', '楷'))), None)
    if font is None:
        fallback = Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
        if not fallback.is_file():
            raise ValueError('Export needs a CJK font to label the first canteen')
        font = bpy.data.fonts.load(str(fallback), check_existing=True)
    word = bpy.data.curves.new(name, 'FONT')
    word.font = font
    word.body = '第 一 餐 厅'
    word.align_x = word.align_y = 'CENTER'
    word.size = .80
    word.extrude = .009
    word.materials.append(palette['letter'])
    obj = bpy.data.objects.new(name, word)
    normal = Vector((*facade.normal, 0))
    up = Vector((0, 0, 1))
    center = facade.point(facade.length / 2, .125)
    obj.matrix_world = Matrix.Translation((*center, 4.28)) @ Matrix((up.cross(normal), up, normal)).transposed().to_4x4()
    obj['source_collection'] = COLLECTION
    obj['source_object'] = name
    scene.collection.objects.link(obj)


def three(point, height):
    return [round(point.x, 3), round(height, 3), round(-point.y, 3)]


def build_canteen(visible_scene, collision_scene, map_path, projected):
    """Add the connected dining podium and visible upper residences, then return its two landmarks."""
    source = source_geometry()
    footprint_ids = {shape for group in CANTEENS.values() for shape in group}
    shapes = {int(key): points for key, layer, points in json.loads(Path(map_path).read_text(encoding='utf-8-sig'))
              if layer == 'BUILDING' and key in footprint_ids}
    rings = {key: [ring_world(shapes[shape], projected) for shape in group] for key, group in CANTEENS.items()}
    counts = {}
    for group in rings.values():
        for ring in group:
            for a, b in edges(ring):
                edge = edge_key(a, b)
                counts[edge] = counts.get(edge, 0) + 1
    if not any(count > 1 for count in counts.values()):
        raise ValueError('The two dining-room polygons should meet along one boundary')
    palette = colors(source.linear_rgb)
    result = {}
    for number, group in rings.items():
        first = number == 56
        name = f'{number} 学生第{"一" if first else "二"}餐厅'
        visible, collision = source.Mesh(), source.Mesh()
        face = max((front_edge(ring, counts) for ring in group), key=lambda pair: (pair[1]-pair[0]).length)
        facade = Facade(*face, source.beam)
        for ring in group:
            podium(visible, collision, ring, face, counts, source.beam)
        skirt(visible, facade, .43, PODIUM_TOP+.02)
        if first:
            dormitory(visible, collision, facade, 4.00, facade.length-4.5, 5.25, 13.50, DORM_FLOORS)
            dormitory(visible, collision, facade, facade.length-19.00, facade.length-3.95, 17.50, 7.3, 3)
            lettering(visible_scene, name+' · 门头铭牌', facade, palette)
        foot = landing(visible, collision, facade, 3.45 if first else 1.05, first)
        object_from_mesh(visible_scene, name+' · 外立面', visible, palette)
        object_from_mesh(collision_scene, name+' · 建筑与步行碰撞', collision)
        center = sum(group[0], Vector((0, 0))) / len(group[0])
        shot = facade.point(facade.length*.35, 37 if first else 22)
        target = facade.point(facade.length*.50)
        if first:
            shot -= facade.axis * 21
        else:
            # The existing western residence blocks the second dining-room approach view.
            east = Facade(*front_edge(group[0], counts, direction=1), source.beam)
            shot = east.point(east.length*.52, 19.0)
            target = east.point(east.length*.50)
        result[str(number)] = {'name': name[3:], 'position': three(center, ENTRANCE),
                               'camera_pos': three(shot, 16 if first else 12),
                               'camera_target': three(target, 9 if first else 5),
                               'walk_pos': three(foot, GRADE), 'source_footprints': CANTEENS[number]}
    return result
