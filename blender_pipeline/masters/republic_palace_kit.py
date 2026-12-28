"""Republic-era hall kit. All dimensions are in meters and south is -Y."""

import math

import bmesh
import bpy
from mathutils import Vector

from .common_arch_kit import (
    CREAM, FOUNDATION_EMBED, GRANITE, _center_box, _check_body, _enclosed_body,
    _entry_stair, _facade_box, _facades, _face, _loft, _mesh_object, _rect_ring,
)


RED = "Mat_Crimson_Column"
WALL = "Mat_Red_Wall"
TILE = "Mat_Green_Glazed_Tile"
GOLD = "Mat_Gold_Ridge"
_SIDES = ("south", "east", "north", "west")


def create_solid_plinth(bm, cx, cy, length_x, width_y, top_z, bottom_z,
                         stair_sides=("south",)):
    """Granite plinth with continuous molded edges and solid entrance stairs.

    For this low-level function, the grade used for the stair start is
    ``bottom_z + 1.3``. The hall builder supplies the actual minimum terrain Z.
    """
    depth = top_z - bottom_z
    sides = tuple(dict.fromkeys(stair_sides))
    if not all(math.isfinite(v) for v in (cx, cy, length_x, width_y, top_z, bottom_z)):
        raise ValueError("Plinth coordinates must be finite")
    if depth <= 0.08 or min(length_x, width_y) < 1.0 or set(sides) - set(_SIDES):
        raise ValueError("Invalid plinth dimensions or stair side")
    trim = min(0.26, depth * 0.72)
    rings = [_rect_ring(cx, cy, length_x + extra, width_y + extra, z) for extra, z in (
        (0.04, bottom_z), (0.04, top_z - trim), (0.23, top_z - trim * 0.74),
        (0.23, top_z - trim * 0.58), (0.36, top_z - trim * 0.36),
        (0.36, top_z),
    )]
    _loft(bm, rings, GRANITE)
    facade_by_side = dict(zip(_SIDES, _facades(cx, cy, length_x + 0.36, width_y + 0.36)))
    for side in sides:
        facade = facade_by_side[side]
        stair_width = min(facade.length * 0.65, 4.6 if side == "south" else 3.3)
        _entry_stair(bm, facade, top_z, bottom_z + FOUNDATION_EMBED, stair_width)


def _column(bm, x, y, base, top):
    _center_box(bm, x, y, 0.64, 0.64, base, base + 0.12, GRANITE)
    for profile, material in (
        (((0.30, base + 0.103), (0.30, base + 0.19), (0.23, base + 0.23)), CREAM),
        (((0.224, base + 0.205), (0.215, base + 0.55), (0.18, top - 0.59)), RED),
        (((0.193, top - 0.60), (0.245, top - 0.51), (0.245, top - 0.45)), CREAM),
    ):
        rings = [[(x + radius * math.cos(i * math.tau / 24),
                   y + radius * math.sin(i * math.tau / 24), z) for i in range(24)]
                 for radius, z in profile]
        _loft(bm, rings, material)
    _center_box(bm, x, y, 0.53, 0.53, top - 0.47, top - 0.34, RED)


def _gallery_depth(length, width):
    return min(1.86, min(length, width) * 0.18)


def create_colonnade_hall_body(bm, cx, cy, base_z, length_x, width_y, wall_height,
                               floors=2, wall_thickness=0.30, open_portal_south=True):
    """Closed masonry, an open interior column grid, and a four-sided colonnade."""
    gallery = _gallery_depth(length_x, width_y)
    inside_x, inside_y = length_x - 2 * gallery, width_y - 2 * gallery
    _check_body(inside_x, inside_y, wall_height, floors, wall_thickness, open_portal_south)
    _enclosed_body(bm, cx, cy, base_z, inside_x, inside_y, wall_height, floors,
                   wall_thickness, open_portal_south, WALL, CREAM)

    top = base_z + wall_height
    column_inset = 0.42
    for facade in _facades(cx, cy, length_x - 2 * column_inset, width_y - 2 * column_inset):
        half = facade.length / 2
        bays = max(1, 2 * round((facade.length / 2.9 - 1) / 2) + 1)
        # Each side supplies its first corner. The next side supplies its last corner.
        for i in range(bays):
            x, y, _ = facade.point(facade.length * i / bays - half, 0, base_z)
            _column(bm, x, y, base_z, top)
        _facade_box(bm, facade, -half - 0.26, half + 0.26, -0.26, 0.26,
                    top - 0.43, top + 0.015, RED)
        _facade_box(bm, facade, -half - 0.29, half + 0.29, -0.29, 0.29,
                    top - 0.17, top - 0.09, CREAM)


def _tube(bm, path, radius, material, sides=8):
    points = [Vector(co) for co in path]
    rings = []
    for i, point in enumerate(points):
        tangent = (points[min(len(points) - 1, i + 1)] - points[max(0, i - 1)]).normalized()
        across = tangent.cross(Vector((0, 0, 1))).normalized()
        up = across.cross(tangent).normalized()
        rings.append([point + radius * (across * math.cos(j * math.tau / sides)
                                        + up * math.sin(j * math.tau / sides))
                      for j in range(sides)])
    _loft(bm, rings, material)


def _roof_ring(cx, cy, length, width, z, segments, lift):
    points = []
    for facade in _facades(cx, cy, length, width):
        for i in range(segments):
            t = i / segments - 0.5
            points.append(facade.point(t * facade.length, 0, z + lift * (2 * t) ** 4))
    return points


def _brackets(bm, cx, cy, length, width, z, overhang):
    projection = min(0.56, overhang * 0.45 + 0.10)
    for facade in _facades(cx, cy, length, width):
        count = max(2, round(facade.length / 1.35))
        for i in range(count):
            u = facade.length * ((i + 0.5) / count - 0.5)
            _facade_box(bm, facade, u - 0.10, u + 0.10, -0.04, 0.20,
                        z - 0.29, z - 0.12, CREAM)
            _facade_box(bm, facade, u - 0.21, u + 0.21, -projection * 0.56, 0.22,
                        z - 0.17, z - 0.045, CREAM)
            _facade_box(bm, facade, u - 0.30, u + 0.30, -projection, 0.20,
                        z - 0.068, z + 0.085, CREAM)


def _roof_shell(bm, cx, cy, eave, length, width, rise, gabled):
    """Lower hip slopes turn into vertical gable ends above the shoulder."""
    n = max(8, math.ceil(max(length, width) / 0.52 / 2) * 2)
    shoulder_x = length * (0.62 if gabled else 0.66)
    shoulder_y = width * (0.36 if gabled else 0.61)
    shoulder_rise = rise * (0.54 if gabled else 1.0)
    lift = min(0.33, rise * 0.24)
    coords = [_roof_ring(cx, cy, length - 0.19, width - 0.19, eave - 0.11, n, 0)]
    for t, elevation in ((0.0, 0.0), (0.32, 0.17), (0.69, 0.54), (1.0, 1.0)):
        coords.append(_roof_ring(cx, cy, length + t * (shoulder_x - length),
                                 width + t * (shoulder_y - width),
                                 eave + 0.055 * (1 - t) + shoulder_rise * elevation,
                                 n, lift * (1 - t) ** 2))
    if gabled:
        for t, elevation in ((0.45, 0.33), (0.75, 0.66)):
            coords.append(_roof_ring(cx, cy, shoulder_x, shoulder_y * (1 - t),
                                     eave + shoulder_rise + (rise - shoulder_rise) * elevation,
                                     n, 0))
    rings = [[bm.verts.new(co) for co in ring] for ring in coords]
    perimeter = n * 4
    bottom_center = bm.verts.new((cx, cy, eave - 0.11))
    for i in range(perimeter):
        j = (i + 1) % perimeter
        _face(bm, (rings[0][j], rings[0][i], bottom_center), CREAM)
        for k, (lower, upper) in enumerate(zip(rings, rings[1:])):
            material = TILE
            if k == 0:
                material = RED
            elif k >= 4 and (i // n) % 2 == 1:
                material = CREAM
            _face(bm, (lower[i], lower[j], upper[j], upper[i]), material)

    end = rings[-1]
    ridge_coords = [(cx + (i / n - 0.5) * shoulder_x, cy, eave + rise) for i in range(n + 1)]
    if gabled:
        ridge = [bm.verts.new(co) for co in ridge_coords]
        for i in range(n):
            _face(bm, (end[i], end[i + 1], ridge[i + 1], ridge[i]), TILE)
            _face(bm, (end[2 * n + i], end[2 * n + i + 1], ridge[n - i - 1], ridge[n - i]), TILE)
            _face(bm, (end[n + i], end[n + i + 1], ridge[-1]), CREAM)
            _face(bm, (end[3 * n + i], end[(3 * n + i + 1) % perimeter], ridge[0]), CREAM)
    else:
        lid = bm.verts.new((cx, cy, eave + rise))
        for i in range(perimeter):
            _face(bm, (end[i], end[(i + 1) % perimeter], lid), TILE)

    def trim_path(points, radius, material):
        _tube(bm, [(x, y, z + radius * 0.40) for x, y, z in points], radius, material)

    # Each tile rib is a capped solid seated into the same sampled roof slope.
    rib_radius = min(0.043, rise * 0.05)
    for side in range(4):
        for i in range(1, n):
            index = side * n + i
            path = [ring[index] for ring in coords[1:5]]
            if gabled and side % 2 == 0:
                path.extend(ring[index] for ring in coords[5:])
                path.append(ridge_coords[i if side == 0 else n - i])
            trim_path(path, rib_radius, TILE)
        trim_path([ring[side * n] for ring in coords[1:5]], min(0.065, rise * 0.069), GOLD)

    if gabled:
        for side, direction in ((0, 1), (2, -1)):
            for i, ridge_point in ((0, ridge_coords[0 if direction == 1 else -1]),
                                   (n, ridge_coords[-1 if direction == 1 else 0])):
                index = (side * n + i) % perimeter
                trim_path([ring[index] for ring in coords[4:]] + [ridge_point], 0.062, GOLD)
        trim_path([ridge_coords[0], ridge_coords[-1]], 0.104, GOLD)
        for sign in (-1, 1):
            end_x = cx + sign * shoulder_x / 2
            z = eave + rise
            ornament = [(end_x - sign * 0.29, cy, z + 0.05), (end_x + sign * 0.05, cy, z + 0.10),
                        (end_x + sign * 0.21, cy, z + 0.25), (end_x + sign * 0.31, cy, z + 0.41),
                        (end_x + sign * 0.42, cy, z + 0.44)]
            _tube(bm, ornament, 0.092, GOLD, sides=10)


def create_xieshan_roof(bm, cx, cy, eave_z, length_x, width_y, roof_height,
                        double_eave=False, overhang=1.4):
    """Build a sealed hip-and-gable roof, with an optional lower eave skirt."""
    min_height = 2.4 if double_eave else 1.5
    if not all(math.isfinite(v) for v in (cx, cy, eave_z, length_x, width_y, roof_height, overhang)):
        raise ValueError("Roof coordinates must be finite")
    if min(length_x, width_y) < 3.8 or roof_height < min_height or overhang < 0:
        raise ValueError("Roof dimensions do not allow the required eave and ridge details")
    length, width = length_x + 2 * overhang, width_y + 2 * overhang
    _brackets(bm, cx, cy, length_x - 0.50, width_y - 0.50, eave_z - 0.04, overhang)

    # Reserve the top of the envelope for the cast ridge ends.
    ridge_height = roof_height - 0.54
    if double_eave:
        lower_rise = roof_height * 0.28
        upper_eave = eave_z + roof_height * 0.43
        _roof_shell(bm, cx, cy, eave_z, length, width, lower_rise, gabled=False)
        drum_x, drum_y = length * 0.58, width * 0.53
        _center_box(bm, cx, cy, drum_x, drum_y, eave_z + lower_rise - 0.08, upper_eave, WALL)
        _brackets(bm, cx, cy, drum_x, drum_y, upper_eave - 0.04, overhang)
        _roof_shell(bm, cx, cy, upper_eave, length * 0.77, width * 0.75,
                    ridge_height - (upper_eave - eave_z), gabled=True)
    else:
        _roof_shell(bm, cx, cy, eave_z, length, width, ridge_height, gabled=True)


def build_republic_hall(name, cx, cy, ground_min_z, plinth_top_z, length_x, width_y,
                        total_height, floors=2, double_eave=False, plaque_text="", collection=None):
    """Assemble a hall; total_height is measured above the finished plinth.

    The returned mesh is the whole structural kit. A requested plaque is a
    separate closed mesh parented to it, so transformations move both together.
    """
    from .calligraphy_masters import create_plaque_mesh

    min_wall = 2.88 * floors
    wall_height = max(min_wall, total_height * (0.60 if double_eave else 0.67))
    roof_height = total_height - wall_height
    eave = plinth_top_z + wall_height
    bm = bmesh.new()
    try:
        create_solid_plinth(bm, cx, cy, length_x, width_y, plinth_top_z, ground_min_z - FOUNDATION_EMBED)
        create_colonnade_hall_body(bm, cx, cy, plinth_top_z, length_x, width_y, wall_height, floors)
        create_xieshan_roof(bm, cx, cy, eave, length_x, width_y, roof_height, double_eave)
        hall = _mesh_object(bm, name, collection, (cx, cy, plinth_top_z))
    finally:
        bm.free()

    if plaque_text:
        try:
            plaque = create_plaque_mesh(f"{name}_Plaque", plaque_text, cx, cy - width_y / 2 + 0.10,
                                        eave - 0.77, min(length_x * 0.30, 4.65), 1.04,
                                        collection=collection)
        except Exception:
            mesh = hall.data
            # Roll back the structural object when its requested plaque cannot be built.
            bpy.data.objects.remove(hall, do_unlink=True)
            bpy.data.meshes.remove(mesh)
            raise
        plaque.parent = hall
        plaque.matrix_parent_inverse = hall.matrix_basis.inverted()
    return hall
