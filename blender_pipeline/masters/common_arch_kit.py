"""Closed BMesh components and the modern school building master."""

from dataclasses import dataclass
import math

import bmesh
import bpy
from mathutils import Vector

from .materials import MATERIAL_SLOTS as SLOT, get_or_create_materials


GRANITE = "Mat_Granite_Plinth"
CREAM = "Mat_Cream_Trim"
FRAME = "Mat_Window_Frame"
GLASS = "Mat_Window_Glass"
MODERN = "Mat_Modern_Wall"
ACCENT = "Mat_Modern_Accent"
FOUNDATION_EMBED = 1.3
MIN_WALL = 0.24
MAX_RISER = 0.17
MIN_PORTAL = 2.6


def _face(bm, verts, material):
    face = bm.faces.new(verts)
    face.material_index = SLOT[material]
    return face


def _shell(bm, coords, polygons, material):
    verts = [bm.verts.new(co) for co in coords]
    return [_face(bm, [verts[i] for i in poly], material) for poly in polygons]


def _loft(bm, rings, material):
    """Cap both ends of a sequence of corresponding convex rings."""
    rows = [[bm.verts.new(co) for co in ring] for ring in rings]
    count = len(rows[0])
    _face(bm, rows[0][::-1], material)
    for lower, upper in zip(rows, rows[1:]):
        for i in range(count):
            j = (i + 1) % count
            _face(bm, (lower[i], lower[j], upper[j], upper[i]), material)
    _face(bm, rows[-1], material)


def _rect_ring(cx, cy, length, width, z):
    x, y = length / 2, width / 2
    return [(cx - x, cy - y, z), (cx + x, cy - y, z),
            (cx + x, cy + y, z), (cx - x, cy + y, z)]


def _box(bm, x0, x1, y0, y1, z0, z1, material):
    _loft(bm, [[(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
               for z in (z0, z1)], material)


def _center_box(bm, cx, cy, length, width, z0, z1, material):
    _box(bm, cx - length / 2, cx + length / 2, cy - width / 2, cy + width / 2,
         z0, z1, material)


def _mesh_object(bm, name, collection=None, origin=(0, 0, 0)):
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bmesh.ops.translate(bm, verts=list(bm.verts), vec=-Vector(origin))
    mesh = bpy.data.meshes.new(name)
    for material in get_or_create_materials().values():
        mesh.materials.append(material)
    bm.to_mesh(mesh)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = origin
    (collection if collection is not None else bpy.context.collection).objects.link(obj)
    return obj


def create_solid_stair(bm, start_xyz, end_xyz, width, max_riser=0.17):
    """Stair from lower grade to landing, with one continuous sloping soffit.

    The endpoints are the centerlines of the first riser and landing edge.
    Reversed endpoints are supported. Faces use the shared granite slot.
    """
    start, end = Vector(start_xyz), Vector(end_xyz)
    if end.z < start.z:
        start, end = end, start
    run_vector = Vector((end.x - start.x, end.y - start.y, 0))
    run, rise = run_vector.length, end.z - start.z
    if not all(math.isfinite(v) and v > 0 for v in (width, max_riser, run, rise)):
        raise ValueError("Stairs need positive width, run, rise and riser limit")
    count = math.ceil(rise / min(max_riser, MAX_RISER))
    tread, riser = run / count, rise / count
    if min(tread * width, riser * width, tread * riser) <= 1e-6:
        raise ValueError("Stair dimensions would produce degenerate faces")

    direction = run_vector / run
    side = Vector((-direction.y, direction.x, 0)) * (width / 2)
    profile = [(0, 0)]
    for i in range(count):
        z = (i + 1) * riser
        profile.extend(((i * tread, z), ((i + 1) * tread, z)))
    profile.extend(((run, rise - 0.24), (0, -0.24)))
    coords = [start + direction * d + Vector((0, 0, z)) + offset
              for offset in (-side, side) for d, z in profile]
    size = len(profile)
    faces = [tuple(reversed(range(size))), tuple(range(size, 2 * size))]
    for i in range(size):
        j = (i + 1) % size
        faces.append((i, j, j + size, i + size))
    _shell(bm, coords, faces, GRANITE)


@dataclass(frozen=True)
class _Facade:
    x: float
    y: float
    ux: int
    uy: int
    length: float

    def point(self, u, depth, z):
        return (self.x + self.ux * u - self.uy * depth,
                self.y + self.uy * u + self.ux * depth, z)


def _facades(cx, cy, length, width):
    return (_Facade(cx, cy - width / 2, 1, 0, length),
            _Facade(cx + length / 2, cy, 0, 1, width),
            _Facade(cx, cy + width / 2, -1, 0, length),
            _Facade(cx - length / 2, cy, 0, -1, width))


def _facade_box(bm, facade, x0, x1, d0, d1, z0, z1, material):
    _loft(bm, [[facade.point(x, d, z) for x, d in
                ((x0, d0), (x1, d0), (x1, d1), (x0, d1))] for z in (z0, z1)], material)


@dataclass(frozen=True)
class _Opening:
    left: float
    right: float
    bottom: float
    top: float
    portal: bool = False


def _openings(facade, base, storey, floors, entry, modern):
    # An odd number of bays keeps the south door at the center of a bay.
    nominal_bay = 4.0 if modern else 2.9
    bays = max(1, 2 * round((facade.length / nominal_bay - 1) / 2) + 1)
    bay = (facade.length - 1.1) / bays
    result = []
    for i in range(floors):
        floor = base + i * storey
        for j in range(bays):
            center = (j - (bays - 1) / 2) * bay
            if entry and i == 0 and j == bays // 2:
                door_width = min(bay * 0.86, 3.1 if modern else 2.65)
                result.append(_Opening(-door_width / 2, door_width / 2, floor,
                                       floor + min(storey - 0.28, 3.7), True))
            else:
                span = min(bay * (0.77 if modern else 0.57), 3.4 if modern else 1.95)
                sill = min(0.92, storey * 0.29)
                head = min(storey - 0.36, sill + (1.95 if modern else 2.15))
                result.append(_Opening(center - span / 2, center + span / 2,
                                       floor + sill, floor + head))
    return result


def _perforated_wall(bm, facade, base, top, thickness, openings, material):
    """Extrude only masonry cells. Neighboring cells share vertices and skin."""
    half = facade.length / 2
    xs = sorted({-half, half, *(x for op in openings for x in (op.left, op.right))})
    zs = sorted({base, top, *(z for op in openings for z in (op.bottom, op.top))})
    holes = set()
    x_index = {x: i for i, x in enumerate(xs)}
    z_index = {z: j for j, z in enumerate(zs)}
    for op in openings:
        holes.update((i, j) for i in range(x_index[op.left], x_index[op.right])
                     for j in range(z_index[op.bottom], z_index[op.top]))
    solid = {(i, j) for i in range(len(xs) - 1) for j in range(len(zs) - 1)
             if (i, j) not in holes}
    verts = {}

    def vertex(i, j, inside):
        key = (i, j, inside)
        if key not in verts:
            depth = thickness if inside else 0.0
            u = xs[i]
            # Miter the facade corners without shifting the window jambs.
            if i == 0:
                u += depth
            elif i == len(xs) - 1:
                u -= depth
            verts[key] = bm.verts.new(facade.point(u, depth, zs[j]))
        return verts[key]

    for i, j in sorted(solid):
        corners = ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))
        front = [vertex(x, z, False) for x, z in corners]
        rear = [vertex(x, z, True) for x, z in corners]
        _face(bm, front, material)
        _face(bm, rear[::-1], material)
        neighbors = ((i, j - 1), (i + 1, j), (i, j + 1), (i - 1, j))
        for k, neighbor in enumerate(neighbors):
            if neighbor not in solid:
                m = (k + 1) % 4
                _face(bm, (front[m], front[k], rear[k], rear[m]), material)


def _fit_windows(bm, facade, openings, thickness, modern):
    for op in openings:
        x0, x1, z0, z1 = op.left, op.right, op.bottom, op.top
        if op.portal:
            # A lintel and jamb trim around the opening leave the full passage clear.
            _facade_box(bm, facade, x0 - 0.15, x1 + 0.15, -0.10, 0.06, z1, z1 + 0.15, CREAM)
            for x in (x0 - 0.15, x1):
                _facade_box(bm, facade, x, x + 0.15, -0.09, 0.06, z0, z1, CREAM)
            continue

        bar = 0.055 if modern else 0.063
        # Glass starts at 0.183 m. The visible front of every sash is at 0.149 m.
        _facade_box(bm, facade, x0 - 0.08, x1 + 0.08, -0.11, thickness - 0.013,
                    z0 - 0.062, z0 + 0.017, CREAM)
        _facade_box(bm, facade, x0 + bar / 2, x1 - bar / 2, 0.183, 0.205,
                    z0 + bar / 2, z1 - bar / 2, GLASS)
        for x in (x0, x1 - bar):
            _facade_box(bm, facade, x, x + bar, 0.149, 0.218, z0, z1, FRAME)
        for z in (z0 + 0.017, z1 - bar, z0 + (z1 - z0) * 0.69):
            _facade_box(bm, facade, x0 + bar, x1 - bar, 0.149, 0.218, z, z + bar, FRAME)
        divisions = 3 if modern and x1 - x0 > 1.8 else 2
        for i in range(1, divisions):
            x = x0 + (x1 - x0) * i / divisions
            crossbar = z0 + (z1 - z0) * 0.69
            for low, high in ((z0 + bar + 0.017, crossbar), (crossbar + bar, z1 - bar)):
                _facade_box(bm, facade, x - bar / 2, x + bar / 2, 0.149, 0.218, low, high, FRAME)


def _check_body(length, width, height, floors, thickness, entry):
    if not isinstance(floors, int) or isinstance(floors, bool) or floors <= 0:
        raise ValueError("floors must be a positive integer")
    if not all(math.isfinite(v) for v in (length, width, height, thickness)):
        raise ValueError("Building dimensions must be finite")
    min_storey = MIN_PORTAL + 0.28 if entry else 2.4
    if thickness < MIN_WALL or min(length, width) < max(4.0, 2 * thickness + 1.2):
        raise ValueError("Footprint is too small for load-bearing walls and clear bays")
    if height / floors < min_storey - 1e-9:
        raise ValueError("Building height is too low for its floor count and clear entry")


def _enclosed_body(bm, cx, cy, base, length, width, height, floors, thickness,
                   entry, wall_material, structure_material, modern=False):
    storey = height / floors
    top = base + height
    for side, facade in enumerate(_facades(cx, cy, length, width)):
        openings = _openings(facade, base, storey, floors, side == 0 and entry, modern)
        _perforated_wall(bm, facade, base, top, thickness, openings, wall_material)
        _fit_windows(bm, facade, openings, thickness, modern)

    ix, iy = length - 2 * thickness, width - 2 * thickness
    # Cap each storey with a closed structural slab. A bearing overlap joins it to the wall.
    for i in range(1, floors + 1):
        z = base + i * storey
        _center_box(bm, cx, cy, ix + 0.08, iy + 0.08, z - 0.23, z, structure_material)

    cols = max(2, 2 * round(ix / 11))
    rows = max(1, round(iy / 5))
    for i in range(cols):
        x = cx + ((i + 0.5) / cols - 0.5) * ix
        for j in range(rows):
            y = cy + ((j + 0.5) / rows - 0.5) * iy
            for level in range(floors):
                z = base + level * storey
                _center_box(bm, x, y, 0.38, 0.38, z, z + storey - 0.20, structure_material)
        for level in range(1, floors + 1):
            z = base + level * storey
            _center_box(bm, x, cy, 0.31, iy + 0.08, z - 0.38, z - 0.20, structure_material)


def _entry_stair(bm, facade, landing_z, grade_z, width):
    rise = landing_z - grade_z
    if rise < 0.003:
        return
    run = math.ceil(rise / MAX_RISER) * 0.32
    create_solid_stair(bm, facade.point(0, -run, grade_z),
                       facade.point(0, 0, landing_z), width)


def build_modern_building(name, cx, cy, ground_min_z, base_z, length_x, width_y,
                          height_z, floors=4, collection=None):
    """Build a windowed classroom/gym shell with south access and structural decks.

    ``base_z`` is the finished ground-floor elevation, and ``height_z`` includes
    the parapet. Pass ``floors=1`` for a single-volume hall.
    """
    parapet = 0.86
    thickness = 0.30
    height = height_z - parapet
    _check_body(length_x, width_y, height, floors, thickness, True)
    bottom = ground_min_z - FOUNDATION_EMBED
    if not all(math.isfinite(v) for v in (cx, cy, bottom, base_z)) or base_z <= bottom:
        raise ValueError("Finished floor must be above the embedded foundation")

    bm = bmesh.new()
    try:
        _center_box(bm, cx, cy, length_x + 0.16, width_y + 0.16, bottom, base_z, GRANITE)
        south = _facades(cx, cy, length_x + 0.16, width_y + 0.16)[0]
        _entry_stair(bm, south, base_z, ground_min_z, 2.7)
        _enclosed_body(bm, cx, cy, base_z, length_x, width_y, height, floors,
                       thickness, True, MODERN, MODERN, modern=True)

        roof_z = base_z + height
        for facade in _facades(cx, cy, length_x, width_y):
            half = facade.length / 2
            for level in range(1, floors + 1):
                z = base_z + height * level / floors
                _facade_box(bm, facade, -half - 0.056, half + 0.056, -0.113, 0.04,
                            z - 0.18, z + 0.018, ACCENT)
            for sign in (-1, 1):
                x = sign * (half - 0.43)
                _facade_box(bm, facade, x - 0.12, x + 0.12, -0.08, 0.032,
                            base_z + 0.045, roof_z - 0.20, ACCENT)
            _perforated_wall(bm, facade, roof_z - 0.045, roof_z + parapet - 0.13,
                             thickness, (), MODERN)

        # One closed rectangular parapet cap, with a continuous top and bottom annulus.
        rings = [_rect_ring(cx, cy, length_x + offset, width_y + offset, z)
                 for z in (roof_z + parapet - 0.155, roof_z + parapet)
                 for offset in (0.14, -2 * thickness - 0.10)]
        faces = []
        for i in range(4):
            j = (i + 1) % 4
            faces.extend(((i, j, j + 8, i + 8), (i + 4, i + 12, j + 12, j + 4),
                          (i, i + 4, j + 4, j), (i + 8, j + 8, j + 12, i + 12)))
        _shell(bm, [co for ring in rings for co in ring], faces, ACCENT)
        return _mesh_object(bm, name, collection, (cx, cy, base_z))
    finally:
        bm.free()
