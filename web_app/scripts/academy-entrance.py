"""Place the v50 Grade Two school frontage on the Zhuangyuan Bridge approach."""

import math
import re
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector


GRADE_ONE = '定位 · 19 高一 · '
GRADE_TWO = '定位 · 22 高二 · '
ROW_ROOFS = ('西南排绿瓦坡顶', '靠前排绿瓦坡顶', '前排大堂和办公室绿瓦坡顶')
SIDE_PAIRS = (('东南', '左'), ('西北', '右'))
Z_UP = Vector((0.0, 0.0, 1.0))
STAIR_RISERS = 3
STAIR_GOING = 1.52 / STAIR_RISERS


def named(objects, prefixes):
    return [obj for name, obj in objects.items() if name.startswith(prefixes)]


def footprint_center(points):
    corners = [Vector(point) for point in points]
    if corners[0] == corners[-1]:
        corners.pop()
    return sum(corners, Vector((0.0, 0.0))) / len(corners)


def atlas_point(transform, point):
    return transform @ Vector((point[0], point[1], 0.0))


def horizontal(point):
    return Vector((point.x, point.y, 0.0))


def basis(forward):
    across = Z_UP.cross(forward)
    return Matrix((forward, across, Z_UP)).transposed().to_4x4()


def bounds(objects, transform):
    if not objects:
        raise ValueError('An expected academy component group is empty')
    points = [transform @ obj.matrix_world @ vertex.co for obj in objects for vertex in obj.data.vertices]
    if not points:
        raise ValueError('An expected academy component group has no mesh geometry')
    return tuple(Vector(tuple(operation(point[axis] for point in points) for axis in range(3)))
                 for operation in (min, max))


def bridge_approach(shapes, projected, center):
    lines = {key: points for key, kind, points in shapes if kind == 'BRIDGE' and key in (628947549, 628947558)}
    if len(lines) != 2 or any(len(line) != 3 for line in lines.values()):
        raise ValueError('Expected both Zhuangyuan Bridge survey lines')
    first, second = lines.values()
    if first[1] != second[1]:
        raise ValueError('The survey lines disagree on the bridge center')
    center_point = atlas_point(projected, first[1])
    endpoints = [atlas_point(projected, end) for line in lines.values() for end in (line[0], line[-1])]
    south_end = min(endpoints, key=lambda point: (point.xy - center.xy).length)
    return center_point, south_end


def row_alignment(two, shapes, projected):
    roof_bounds = [bounds([two[name]], projected) for name in ROW_ROOFS]
    source = [(low + high) / 2.0 for low, high in roof_bounds]
    source_axis = horizontal(source[-1] - source[0]).normalized()
    surveyed = [atlas_point(projected, footprint_center(points)) for _, kind, points in shapes if kind == 'YEAR2']
    if len(surveyed) != 3:
        raise ValueError('Expected exactly three Grade Two survey footprints')
    center = sum(surveyed, Vector((0.0, 0.0, 0.0))) / len(surveyed)
    bridge, approach = bridge_approach(shapes, projected, center)
    towards_bridge = horizontal(approach - center).normalized()
    surveyed.sort(key=lambda point: point.dot(towards_bridge))
    target_axis = horizontal(surveyed[-1] - surveyed[0]).normalized()
    source_center = horizontal(sum(source, Vector((0.0, 0.0, 0.0))) / len(source))
    target_center = horizontal(center)
    from_distances = [(point - source_center).dot(source_axis) for point in source]
    to_distances = [(point - target_center).dot(target_axis) for point in surveyed]
    scale = sum(a * b for a, b in zip(from_distances, to_distances)) / sum(a * a for a in from_distances)
    if not 0.8 < scale < 1.2 or target_axis.dot(towards_bridge) < 0.9:
        raise ValueError('Academy alignment no longer matches the surveyed rows and bridge approach')
    alignment = (Matrix.Translation(target_center) @ basis(target_axis)
                 @ Matrix.Diagonal((scale, 1.0, 1.0, 1.0))
                 @ basis(source_axis).inverted() @ Matrix.Translation(-source_center))
    return alignment, source_axis, target_axis, surveyed, source, bridge, approach


def source_template_frame(one, projected):
    low, high = bounds([one['正门木匾']], projected)
    door = (low + high) / 2.0
    rows = [bounds([one[name]], projected) for name in ('北楼', '中楼', '南楼')]
    center = sum((a + b for a, b in rows), Vector((0.0, 0.0, 0.0))) / (2 * len(rows))
    return basis(horizontal(door - center).normalized())


def blend_height(height, source, target):
    for index in range(len(source) - 1):
        if height <= source[index + 1] or index == len(source) - 2:
            ratio = (height - source[index]) / (source[index + 1] - source[index])
            return target[index] + ratio * (target[index + 1] - target[index])
    raise AssertionError('Invalid academy height bands')


def fitted_component(source, dest, one_frame, two_frame, projected, *, frontage=False, passage=False, center_y=None):
    template_to_local = one_frame.inverted() @ projected
    source_low, source_high = bounds(source, template_to_local)
    target_low, target_high = bounds(dest, two_frame.inverted() @ projected)
    span = source_high - source_low
    target_span = target_high - target_low
    if any(value <= 0 for value in span) or any(value <= 0 for value in target_span):
        raise ValueError('An academy module does not have a valid footprint and height')
    scale_x = 1.0 if frontage else target_span.x / span.x
    scale_y = target_span.y / span.y
    y0 = target_low.y if center_y is None else center_y - target_span.y / 2
    x0 = target_high.x + 0.06 - span.x if frontage else target_low.x
    old_top = 7.74
    if passage:
        old_levels = (source_low.z, 0.73, 4.20, source_high.z)
        new_levels = (target_low.z, 0.59, 4.14, target_high.z)
    elif not frontage and source_high.z > old_top and target_high.z > 7.61:
        # Keep adjacent corridor levels aligned. Only the taller template roof compresses appreciably.
        old_levels = (source_low.z, 3.90, old_top, source_high.z)
        new_levels = (target_low.z, 3.92, 7.61, target_high.z)
    else:
        old_levels = (source_low.z, source_high.z)
        new_levels = (target_low.z, target_high.z)

    def template_vertex(point):
        local = template_to_local @ point
        height = blend_height(local.z, old_levels, new_levels)
        fitted = Vector((x0 + (local.x - source_low.x) * scale_x,
                         y0 + (local.y - source_low.y) * scale_y, height))
        return two_frame @ fitted

    return template_vertex


def copy_template(collection, objects, transform, raw_point, label):
    completed = []
    for obj in objects:
        mesh = obj.data.copy()
        mesh.transform(obj.matrix_world)
        for vertex in mesh.vertices:
            vertex.co = raw_point @ transform(vertex.co)
        mesh.update()
        clone = bpy.data.objects.new(f'{GRADE_TWO}{label} · {obj.name.removeprefix(GRADE_ONE)}', mesh)
        collection.objects.link(clone)
        completed.append(clone)
    return completed


def only_portal_faces(collection, source, to_local, limits):
    geometry = source.data.copy()
    editable = bmesh.new()
    editable.from_mesh(geometry)
    lateral = to_local @ source.matrix_world
    low, high = limits
    bmesh.ops.delete(editable, geom=[face for face in editable.faces
                                   if not low <= (lateral @ face.calc_center_median()).y <= high], context='FACES')
    editable.to_mesh(geometry)
    editable.free()
    obj = bpy.data.objects.new(f'{GRADE_TWO}门廊墙芯参考', geometry)
    obj.matrix_world = source.matrix_world.copy()
    collection.objects.link(obj)
    return obj


def trim_windows(collection, windows, frame, projected, stone, metal):
    local_matrix = frame.inverted() @ projected
    back_to_source = projected.inverted() @ frame
    vertices = []
    faces = []
    indices = []
    for window in windows:
        low, high = bounds([window], local_matrix)
        width, height = high.y - low.y, high.z - low.z
        if not (0.55 <= width <= 5.0 and 0.6 <= height <= 4.0):
            continue
        # Follow each saved window opening instead of scaling one facade across different rooms.
        face = high.x + 0.075
        sill = min(0.13, height * 0.09)
        shapes = [(low.y - 0.10, high.y + 0.10, low.z - sill, low.z, 0, 0.15),
                  (low.y - 0.085, high.y + 0.085, high.z, high.z + sill * 0.72, 0, 0.12)]
        for fraction in (1/3, 2/3):
            mullion = low.y + width * fraction
            shapes.append((mullion - 0.026, mullion + 0.026, low.z, high.z, 1, 0.025))
        for v0, v1, z0, z1, material, depth in shapes:
            offset = len(vertices)
            corners = ((v0, z0), (v1, z0), (v1, z1), (v0, z1))
            vertices.extend(back_to_source @ Vector((x, side, height))
                            for x in (face, face + depth) for side, height in corners)
            for panel in ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
                faces.append(tuple(offset + index for index in panel))
                indices.append(material)
    if not faces:
        raise ValueError('No Grade Two office windows could be trimmed')
    name = f'{GRADE_TWO}办公翼 · 石窗台和窗框装饰'
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(stone)
    mesh.materials.append(metal)
    for poly, material in zip(mesh.polygons, indices):
        poly.material_index = material
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def entrance_walkway(name, collection, centers, half_width, material, to_source):
    normals = [Z_UP.cross(horizontal(finish - start).normalized()) for start, finish in zip(centers, centers[1:])]
    joins = [normals[0], *((before + after) / (1 + before.dot(after)) for before, after in zip(normals, normals[1:])), normals[-1]]
    outline = [point + side * half_width * normal for point, normal in zip(centers, joins) for side in (-1, 1)]
    vertices = [to_source @ (point - Z_UP * depth) for depth in (0.0, 0.13) for point in outline]
    width = len(outline)
    faces = []
    for i in range(0, width - 2, 2):
        faces.extend(((i, i + 2, i + 3, i + 1), (width + i + 1, width + i + 3, width + i + 2, width + i),
                      (i, width + i, width + i + 2, i + 2), (i + 1, i + 3, width + i + 3, width + i + 1)))
    faces.extend(((1, width + 1, width, 0), (width - 2, 2 * width - 2, 2 * width - 1, width - 1)))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    if material:
        mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def entrance_stairs(name, collection, entry, forward, ground, half_width, material, to_source, *, going=STAIR_GOING):
    rise = (entry.z - ground) / STAIR_RISERS
    if not 0 < rise < 0.32:
        raise ValueError(f'{STAIR_RISERS} risers cannot connect the entrance and paving at {name}')
    walk = [(-0.9, entry.z)]
    for index in range(1, STAIR_RISERS + 1):
        run = index * going
        walk.extend(((run, entry.z - (index - 1) * rise), (run, entry.z - index * rise)))
    profile = [*walk, (walk[-1][0], ground - 0.14), (walk[0][0], ground - 0.14)]
    width = len(profile)
    across = Z_UP.cross(forward)
    vertices = [to_source @ (horizontal(entry + run * forward + side * half_width * across) + height * Z_UP)
                for side in (-1, 1) for run, height in profile]
    faces = [tuple(reversed(range(width))), tuple(range(width, 2 * width))]
    for index in range(width):
        next_index = (index + 1) % width
        faces.append((index, next_index, width + next_index, width + index))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    if material:
        mesh.materials.append(material)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    foot = horizontal(entry + STAIR_RISERS * going * forward) + ground * Z_UP
    return obj, foot, [entry.z - index * rise for index in range(STAIR_RISERS)]


def grade_one_facade_without_steps(source, plaque, frame, projected, collection, ground):
    """Remove only the three old stair solids baked into the front-window mesh."""
    to_local = frame.inverted() @ projected
    low, high = bounds([plaque], to_local)
    door = (low + high) / 2.0
    mesh = source.data.copy()
    editable = bmesh.new()
    editable.from_mesh(mesh)
    geometry = to_local @ source.matrix_world
    seeds = []
    for face in editable.faces:
        material = mesh.materials[face.material_index]
        if material is None or '浅灰花岗岩' not in material.name:
            continue
        points = [geometry @ vertex.co for vertex in face.verts]
        z_values = [point.z for point in points]
        lateral = [point.y for point in points]
        center = geometry @ face.calc_center_median()
        if (max(z_values) - min(z_values) < 0.002 and ground + 0.08 < center.z < ground + 0.6
                and max(lateral) - min(lateral) > 8.0 and abs(center.y - door.y) < 0.7
                and abs(center.x - door.x) < 2.8):
            seeds.append((face, points, material))
    if len(seeds) != 3:
        editable.free()
        raise ValueError('Expected three separate granite treads in the saved Grade One facade')

    stair_faces = set()
    pending = [face for face, _, _ in seeds]
    while pending:
        face = pending.pop()
        if face in stair_faces:
            continue
        stair_faces.add(face)
        pending.extend(adjacent for edge in face.edges for adjacent in edge.link_faces if adjacent not in stair_faces)
    if len(stair_faces) != 18:
        editable.free()
        raise ValueError('The old Grade One treads share geometry with the facade')

    footprint = [point for _, points, _ in seeds for point in points]
    heights = [max(point.z for point in points) for _, points, _ in seeds]
    highest = seeds[heights.index(max(heights))][1]
    start = min(point.x for point in highest)
    finish = max(point.x for point in footprint)
    edge_a = min(point.y for point in footprint)
    edge_b = max(point.y for point in footprint)
    entry = frame @ Vector((start, (edge_a + edge_b) / 2.0, max(heights)))
    bmesh.ops.delete(editable, geom=list(stair_faces), context='FACES')
    editable.to_mesh(mesh)
    editable.free()
    obj = bpy.data.objects.new(f'{GRADE_ONE}灰石门廊与窗组 · 已移除旧踏步', mesh)
    obj.matrix_world = source.matrix_world.copy()
    collection.objects.link(obj)
    return obj, entry, (edge_b - edge_a) / 2.0, (finish - start) / STAIR_RISERS, seeds[0][2]


def prepare_grade_one(scene, grade_one_objects, projected):
    """Rebuild the saved Grade One entrance with the agreed stone risers."""
    one = {obj.name.removeprefix(GRADE_ONE): obj for obj in grade_one_objects
           if obj.name.startswith(GRADE_ONE) and obj.type == 'MESH'}
    frame = source_template_frame(one, projected)
    outward = frame.to_3x3() @ Vector((1.0, 0.0, 0.0))
    collection = bpy.data.collections.new('高一 · 正门三级台阶')
    scene.collection.children.link(collection)
    source = one['灰石门廊和正面窗组']
    ground = 0.22  # Top of the surveyed academy apron in the web scene.
    facade, entry, half_width, going, material = grade_one_facade_without_steps(
        source, one['正门木匾'], frame, projected, collection, ground,
    )
    stairs, foot, heights = entrance_stairs(
        f'{GRADE_ONE}正门灰石三级台阶', collection, entry, outward, ground,
        half_width, material, projected.inverted(), going=going,
    )
    apron_end = horizontal(foot + outward * 3.65) - 0.17 * Z_UP
    apron = entrance_walkway(
        f'{GRADE_ONE}正门石板接地缓坡', collection, (foot - outward * 0.08, foot + outward * 0.72, apron_end),
        half_width, material, projected.inverted(),
    )
    bpy.context.view_layer.update()
    entrance = {'position': tuple(entry), 'forward': tuple(outward), 'stair_foot': tuple(foot),
                'stair_tread_heights_m': heights, 'apron_end': tuple(apron_end)}
    return [obj for obj in grade_one_objects if obj != source] + [facade, stairs, apron], entrance


def lettering(collection, center, forward, to_source, material):
    font = next((font for font in bpy.data.fonts if font.packed_file and any(
        name in font.name.casefold() for name in ('cjk', 'song', 'hei', 'simsun', '思源', '宋', '楷')
    )), None)
    if font is None:
        path = Path('/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc')
        if not path.exists():
            raise ValueError('No bundled CJK font available for the Grade Two entrance')
        font = bpy.data.fonts.load(str(path), check_existing=True)
    text = bpy.data.curves.new('高二学堂 · 正门匾额文字', 'FONT')
    text.body = '高二学堂'
    text.font = font
    text.align_x = 'CENTER'
    text.align_y = 'CENTER'
    text.size = 0.41
    text.extrude = 0.01
    if material:
        text.materials.append(material)
    obj = bpy.data.objects.new(f'{GRADE_TWO}正门匾额文字', text)
    across = Z_UP.cross(forward)
    facing = Matrix((across, Z_UP, forward)).transposed().to_4x4()
    obj.matrix_world = to_source @ Matrix.Translation(center) @ facing
    collection.objects.link(obj)
    return obj


def lobby_mesh(collection, objects, name, to_layout, reshape):
    return copy_template(collection, objects, lambda point: reshape(to_layout @ point), to_layout.inverted(), name)


def lobby_boxes(collection, name, to_source, boxes):
    vertices, faces, materials = [], [], []
    for low, high, material in boxes:
        offset = len(vertices)
        x0,y0,z0 = low
        x1,y1,z1 = high
        vertices.extend(to_source @ Vector((x,y,z)) for z in (z0,z1)
                        for x,y in ((x0,y0),(x1,y0),(x1,y1),(x0,y1)))
        faces.extend(tuple(offset+i for i in face) for face in
                     ((3,2,1,0), (4,5,6,7), (0,1,5,4), (1,2,6,5), (2,3,7,6), (3,0,4,7)))
        materials.extend([material]*6)
    name = f'{GRADE_TWO}{name}'
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    slots = {material: i for i, material in enumerate(dict.fromkeys(materials))}
    for material in slots:
        mesh.materials.append(material)
    for face, material in zip(mesh.polygons, materials):
        face.material_index = slots[material]
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def center_front_lobby(collection, two, transform, axis, center_y):
    """Center the lobby and skylight link, with rooms in front of a second-floor gallery."""
    view = basis(axis)
    layout = view.inverted() @ transform
    raw = layout.inverted()
    lobby = [two[f'前排 · {level}层中央大堂楼板'] for level in (1, 2)]
    low, high = bounds(lobby, layout)
    room_floors = [two[f'前排 · 2层办公室{index} · 楼板'] for index in (1, 2)]
    row_low, row_high = bounds(room_floors, layout)
    original_y = (low.y+high.y)/2
    floor = high.z
    rear = low.x-.11
    partition = rear+3.41
    front = high.x-2.32
    stone = lobby[-1].data.materials[0]
    brick = two['前排 · 2层办公室1 · 外墙窗台'].data.materials[0]
    iron = two['前部二层采光顶连廊扶手'].data.materials[0]
    glass = two['前排 · 2层办公室1 · 玻璃窗'].data.materials[0]
    z0 = floor-.22
    top = floor+3.35

    def lateral(point):
        if point.y < low.y:
            weight = (point.y-row_low.y) / (low.y-row_low.y)
        elif point.y > high.y:
            weight = (row_high.y-point.y) / (row_high.y-high.y)
        else:
            weight = 1.0
        point.y += max(0, min(1, weight))*(center_y-original_y)
        return point

    def shortened(source):
        minimum, _ = bounds(source, layout)
        blend_end = front-.68
        move = partition-minimum.x

        def reshape(point):
            ratio = (blend_end-point.x)/(blend_end-minimum.x)
            point.x += max(0, min(1, ratio))*move
            return lateral(point)

        return reshape

    replaced = set()
    rebuilt = []
    for level in (1,2):
        for index in (1,2):
            room = named(two, (f'前排 · {level}层办公室{index} · ',))
            reshape = shortened(room) if level == 2 else lateral
            rebuilt.extend(lobby_mesh(collection, room, '前排临桥办公室', layout, reshape))
            replaced.update(room)
    rebuilt.extend(lobby_mesh(collection, [lobby[0], *named(two, ('前排大堂柱',))],
                            '中轴大堂', layout, lateral))
    replaced.update(lobby)
    replaced.update(named(two, ('前排大堂柱',)))
    rebuilt.extend(lobby_mesh(collection, [lobby[1]], '二层中央办公室楼板', layout, shortened([lobby[1]])))

    link = two['前部二层采光顶连廊楼板']
    link_low, link_high = bounds([link], layout)
    link_center = (link_low.y+link_high.y)/2
    middle = two['靠前排 · 2层中央过道']
    middle_low, middle_high = bounds([middle], layout)
    link_half_width = min(center_y-middle_low.y, middle_high.y-center_y)-.50
    if link_half_width < 2.2:
        raise ValueError('The centered link does not meet the middle-floor passage')
    link_scale = 2*link_half_width/(link_high.y-link_low.y)

    def center_link(point):
        point.y = center_y+(point.y-link_center)*link_scale
        return point

    connectors = named(two, ('前部二层采光顶连廊', '采光连廊混凝土顶', '四棱锥采光顶边梁', '四棱锥玻璃采光顶'))
    rebuilt.extend(lobby_mesh(collection, connectors, '中轴采光连廊', layout, center_link))
    replaced.update(connectors)
    opening_low, opening_high = center_y-link_half_width, center_y+link_half_width
    corridor = [((rear,row_low.y-.22,z0), (partition+.04,row_high.y+.22,floor),stone)]
    # The two side walks and older skylight deck are slightly skewed. Bridge their
    # floor seams at the existing 4.14m level without moving the teaching rows.
    corridor.append(((link_high.x-.19,opening_low,z0), (rear+.29,opening_high,floor),stone))
    corridor.append(((middle_high.x-.12,opening_low,z0), (link_low.x+.24,opening_high,floor),stone))
    corridor.append(((rear+.05,row_low.y,top-.15), (partition,row_high.y,top),stone))
    rebuilt.append(lobby_boxes(collection, '二层院侧横廊 · 楼板与顶板', raw, corridor))

    rails = []
    for a,b in ((row_low.y-.22,opening_low+.23),(opening_high-.23,row_high.y+.22)):
        rails.append(((rear+.08,a,floor), (rear+.28,b,floor+.23),stone))
        rails.append(((rear+.111,a,floor+1.020), (rear+.20,b,floor+1.075),iron))
        count = math.ceil((b-a)/.27)
        for index in range(1,count):
            y = a+(b-a)*index/count
            rails.append(((rear+.136,y-.016,floor+.22), (rear+.168,y+.016,floor+1.04),iron))
    rebuilt.append(lobby_boxes(collection, '二层院侧横廊 · 石座与护栏', raw, rails))

    half = (high.y-low.y)/2
    left,right = center_y-half,center_y+half
    partition_walls = [((partition-.05,y0,floor),(partition+.22,y1,top),brick)
                       for y0,y1 in ((left,center_y-.88),(center_y+.88,right))]
    partition_walls.append(((partition-.05,center_y-.88,floor+2.26),
                            (partition+.22,center_y+.88,top),brick))
    # The central upper bay also contains an office. The original stone fascia
    # and plaque sit in front of this wall and the open entrance remains below.
    for a,b in ((left,center_y-2.04),(center_y+2.04,right)):
        partition_walls.append(((front,a,floor),(front+.25,b,top),brick))
    window_left,window_right = center_y-2.04,center_y+2.04
    partition_walls.extend([
        ((front,window_left,floor),(front+.25,window_right,floor+.81),brick),
        ((front,window_left,floor+2.69),(front+.25,window_right,top),brick),
        ((front+.07,window_left,floor+.81),(front+.12,window_right,floor+2.69),glass),
    ])
    for offset in (-1.02,0,1.02):
        y = center_y+offset
        partition_walls.append(((front+.075,y-.029,floor+.81),(front+.18,y+.029,floor+2.69),iron))
    rebuilt.append(lobby_boxes(collection, '二层临桥中央办公室 · 砖墙与窗', raw, partition_walls))
    path_x = (rear+.28+partition-.05)/2
    path = [tuple(view @ Vector((path_x,y,floor))) for y in (row_low.y-.12,row_high.y+.12)]
    return rebuilt, replaced, {'level_m': floor, 'clear_width_m': partition-.05-(rear+.28),
                              'cross_gallery': path, 'link_center_offset_before_m': link_center-center_y,
                              'portal_center_offset_before_m': original_y-center_y}


def prepare_grade_two(scene, grade_one_objects, grade_two_objects, survey_shapes, projected):
    """Return adjusted source objects, export transform and the new entrance in atlas coordinates."""
    one = {obj.name.removeprefix(GRADE_ONE): obj for obj in grade_one_objects if obj.name.startswith(GRADE_ONE) and obj.type == 'MESH'}
    two = {obj.name.removeprefix(GRADE_TWO): obj for obj in grade_two_objects if obj.name.startswith(GRADE_TWO) and obj.type == 'MESH'}
    alignment, old_axis, new_axis, survey_rows, saved_rows, bridge, approach = row_alignment(two, survey_shapes, projected)
    transform = alignment @ projected
    collection = bpy.data.collections.new('高二 · 朝桥入口与办公连廊')
    scene.collection.children.link(collection)
    one_frame = source_template_frame(one, projected)
    two_frame = basis(old_axis)
    low, high = bounds([two[ROW_ROOFS[-1]]], two_frame.inverted() @ projected)
    center_y = (low.y+high.y)/2
    centered_y = (alignment @ two_frame @ Vector((0, center_y, 0))).dot(Z_UP.cross(new_axis))
    removed = set()
    replacement = []
    office_windows = []

    for template_side, target_side in SIDE_PAIRS:
        wing = [obj for name, obj in one.items()
                if name.startswith((f'{template_side}前翼', f'前楼凸出段{template_side}短翼'))
                and ('短廊' not in name or name.startswith('前楼凸出段'))]
        old_wing = named(two, (f'前部{target_side}翼',))
        fit_wing = fitted_component(wing, old_wing, one_frame, two_frame, projected)
        replacement.extend(copy_template(collection, wing, fit_wing, projected.inverted(), f'前部{target_side}办公翼'))
        old_roofs = (f'前部{target_side}翼绿瓦坡顶', f'前部{target_side}翼砖山花')
        removed.update(named(two, old_roofs))
        # The transferred v50 wings are detailed shells. The original office rooms fill the
        # lower walls, openings and interior volumes without disturbing the surveyed floor plan.
        office_windows.extend(obj for name, obj in two.items()
                              if name.startswith(f'前部{target_side}翼 ·') and '玻璃窗' in name)

        short_passage = [obj for name, obj in one.items()
                         if name.startswith((f'{template_side}前翼', f'{template_side}办公短廊')) and '短廊' in name]
        old_passage = named(two, (f'前部{target_side}侧退口短廊',))
        fit_passage = fitted_component(short_passage, old_passage, one_frame, two_frame, projected, passage=True)
        replacement.extend(copy_template(collection, short_passage, fit_passage, projected.inverted(), f'前部{target_side}办公连廊'))
        removed.update(old_passage)

    portal = named(one, ('正门灰石', '正门木匾', '入口上窗灰石'))
    local_frame = one_frame.inverted() @ projected
    portal_low, portal_high = bounds(portal, local_frame)
    core_panel = only_portal_faces(collection, one['灰石门廊和正面窗组'], local_frame,
                                  (portal_low.y - 0.35, portal_high.y + 0.35))
    portal.append(core_panel)
    facade = [obj for name, obj in two.items() if name.startswith('前排大堂柱') or '中央大堂楼板' in name]
    fit_portal = fitted_component(portal, facade, one_frame, two_frame, projected, frontage=True, center_y=center_y)
    replacement.extend(copy_template(collection, portal, fit_portal, projected.inverted(), '朝桥正门'))
    bpy.data.objects.remove(core_panel, do_unlink=True)
    frontage, displaced, lobby_metadata = center_front_lobby(collection, two, transform, new_axis, centered_y)
    removed.update(displaced)
    replacement.extend(frontage)
    office_windows.extend(obj for obj in frontage if re.search(r'前排 · [12]层办公室\d+ · 玻璃窗', obj.name))
    stone_band = next(mat for mat in one['灰石门廊和正面窗组'].data.materials if '浅灰花岗岩' in mat.name)
    window_frame = next(mat for mat in one['灰石门廊和正面窗组'].data.materials if '门窗深灰' in mat.name)
    replacement.append(trim_windows(collection, office_windows, two_frame, projected, stone_band, window_frame))

    nameboard = one['正门木匾']
    plaque_vertices = [alignment @ fit_portal(nameboard.matrix_world @ vertex.co) for vertex in nameboard.data.vertices]
    plaque_center = sum(plaque_vertices, Vector((0.0, 0.0, 0.0))) / len(plaque_vertices)
    outward = max((point - plaque_center).dot(new_axis) for point in plaque_vertices)
    plaque = plaque_center + new_axis * (outward + 0.015)
    gold = next(iter(one['正门金字'].data.materials), None)
    replacement.append(lettering(collection, plaque, new_axis, transform.inverted(), gold))

    lobby_low, lobby_high = bounds([two['前排 · 1层中央大堂楼板']], two_frame.inverted() @ projected)
    portal_local = Vector((lobby_high.x + 0.28, center_y, lobby_high.z))
    entry = alignment @ two_frame @ portal_local
    first_landing = entry + new_axis * 3.8
    first_landing.z = approach.z + 0.01
    approach.z += 0.01
    stone = next((mat for mat in one['灰石门廊和正面窗组'].data.materials if mat and any(word in mat.name for word in ('浅石', '灰石', '铺地'))), None)
    if stone is None:
        stone = next(iter(two['前排 · 1层中央大堂楼板'].data.materials), None)
    # The upper tread overlaps the lobby floor. The lower apron keeps a shared
    # section through the path's turn towards the real bridge landing.
    stairs, foot, tread_heights = entrance_stairs(
        f'{GRADE_TWO}正门灰石三级台阶', collection, entry, new_axis, first_landing.z,
        1.9, stone_band, transform.inverted(),
    )
    replacement.append(stairs)
    bridge_join = approach + horizontal(bridge - approach).normalized() * 0.18
    replacement.append(entrance_walkway(
        f'{GRADE_TWO}正门至状元桥人行道', collection, (foot - new_axis * 0.08, first_landing, approach, bridge_join),
        1.9, stone, transform.inverted(),
    ))

    bpy.context.view_layer.update()
    aligned_rows = [alignment @ point for point in saved_rows]
    metadata = {
        'position': tuple(entry),
        'forward': tuple(new_axis),
        'approach': tuple(approach),
        'bridge_center': tuple(bridge),
        'stair_foot': tuple(foot),
        'stair_tread_heights_m': tread_heights,
        'lobby': lobby_metadata,
        'row_center_residuals_m': [round((point.xy - reference.xy).length, 3)
                                   for point, reference in zip(aligned_rows, survey_rows)],
    }
    return [obj for obj in grade_two_objects if obj not in removed] + replacement, transform, metadata
