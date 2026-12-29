"""Rebuild Boys' Dorm 3A. Run: blender -b --python rebuild-boys-dorm-3a.py -- --help"""

import argparse
import json
import math
import os
import random
import stat
import struct
import sys
import tempfile
import traceback
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector


ASSETS = Path(__file__).resolve().parents[1] / "public" / "assets"
VISIBLE = "60 男生宿舍三区A座 · 外观"
COLLIDER = "60 男生宿舍三区A座 · 碰撞"
GROUND_Z, BASE_Z = 31.82, 31.00
CX, CY = -397.0, 400.0
HALF, WING, ROOM = 19.0, 8.5, 6.3
COURT = HALF - WING
X0, X1 = CX - HALF, CX + HALF
Y0, Y1 = CY - HALF, CY + HALF
PLAZA_EDGE = 379.28
PORTAL_HALF, PORTAL_TOP = 2.1, GROUND_Z + 3.2
LEVELS = (GROUND_Z, 35.42, 38.72, 42.02, 45.32, 48.62)
SLAB, LIP, PIER = 0.24, 0.18, 0.45
ROOF = LEVELS[-1]
PARAPET, COPING = 49.97, 50.12
STONE_TOP, OUTER_WALL, REAR_WALL = 32.30, 0.32, 0.24
FACE_RECESS = 0.035
DRACO = "KHR_draco_mesh_compression"

# Values are display sRGB and are converted to the shader's linear color space.
PALETTE = {
    "brick": ("深红砖", "853C32", 0.86, 0.0),
    "brick_alt": ("暖红砖", "904439", 0.87, 0.0),
    "brick_dark": ("暗红砖", "73362F", 0.91, 0.0),
    "brick_pier": ("柱面红砖", "924A3D", 0.87, 0.0),
    "stone": ("灰石基脚", "777875", 0.89, 0.0),
    "concrete": ("浅灰砼", "C3C0B2", 0.78, 0.0),
    "frame": ("浅灰框", "ADB2A9", 0.59, 0.18),
    "glass": ("暗青玻璃", "314F52", 0.25, 0.22),
    "metal": ("铁青栏杆", "394347", 0.53, 0.65),
    "door": ("深色门板", "503A34", 0.83, 0.0),
    "grout": ("铺地灰缝", "687575", 0.93, 0.0),
    "tile": ("灰青方砖", "858F8E", 0.84, 0.0),
    "tile_light": ("浅灰青方砖", "8A9391", 0.86, 0.0),
    "tile_dark": ("暗灰青方砖", "7F8A8A", 0.87, 0.0),
    "path": ("卵石底色", "6F7270", 0.96, 0.0),
    "pebble": ("青灰卵石", "919895", 0.84, 0.0),
    "pebble_light": ("米灰卵石", "A5A099", 0.88, 0.0),
    "pebble_dark": ("深灰卵石", "747D7E", 0.83, 0.0),
    "garden_stone": ("花坛石缘", "B3B1A8", 0.90, 0.0),
    "garden_cap": ("浅色石缘压顶", "C9C5BA", 0.86, 0.0),
    "soil": ("种植土", "504134", 1.0, 0.0),
    "trunk": ("乔木树干", "60493A", 0.94, 0.0),
    "leaf": ("乔木中绿", "547047", 0.94, 0.0),
    "leaf_light": ("乔木黄绿", "6F8752", 0.91, 0.0),
    "leaf_dark": ("乔木深绿", "3D593C", 0.96, 0.0),
    "furniture": ("庭院灰石", "9D9D95", 0.85, 0.0),
    "gable": ("梯屋米白山墙", "DED9C9", 0.85, 0.0),
    "roof_tile": ("梯屋灰翠瓦", "5B726D", 0.76, 0.0),
    "roof_rib": ("梯屋瓦脊", "6C827C", 0.77, 0.0),
}
FORBIDDEN_MATERIAL_CHARS = frozenset("水湖波溪池")


def linear_srgb(value):
    value /= 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def make_material(key):
    label, color, roughness, metallic = PALETTE[key]
    name = f"男生三区A座 · {label}"
    if FORBIDDEN_MATERIAL_CHARS.intersection(name):
        raise ValueError(f"材质名会触发前端特效：{name}")
    rgba = tuple(linear_srgb(v) for v in bytes.fromhex(color)) + (1.0,)
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = rgba
    mat.use_nodes = True
    shader = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = rgba
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    return mat


class Geometry:
    def __init__(self):
        self.bm = bmesh.new()
        self.materials = {}

    def paint(self, face, material):
        if material is not None:
            face.material_index = self.materials.setdefault(material, len(self.materials))

    def shape(self, points, faces, material):
        verts = [self.bm.verts.new(point) for point in points]
        for indices in faces:
            self.paint(self.bm.faces.new([verts[i] for i in indices]), material)

    def box(self, x0, x1, y0, y1, z0, z1, material=None):
        if min(x1 - x0, y1 - y0, z1 - z0) <= 1e-6:
            raise ValueError(f"退化盒体：{(x0, x1, y0, y1, z0, z1)}")
        self.shape(
            [(x, y, z) for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))],
            ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)),
            material,
        )

    def disk(self, x, y, z0, z1, radius, material, sides=20, top_radius=None):
        points = []
        for z, r in ((z0, radius), (z1, radius if top_radius is None else top_radius)):
            points.extend((x + r * math.cos(a), y + r * math.sin(a), z)
                          for a in (math.tau * i / sides for i in range(sides)))
        faces = [tuple(reversed(range(sides))), tuple(range(sides, 2 * sides))]
        for i in range(sides):
            j = (i + 1) % sides
            faces.append((i, j, j + sides, i + sides))
        self.shape(points, faces, material)

    def stone_ring(self, x, y):
        sides = 24
        rings = ((1.2, 31.85), (1.2, 32.22), (1.16, 32.28),
                 (1.01, 32.28), (0.97, 32.22), (0.97, 31.85))
        verts = []
        for radius, z in rings:
            for i in range(sides):
                a = math.tau * i / sides
                verts.append(self.bm.verts.new((x + radius * math.cos(a), y + radius * math.sin(a), z)))
        for row in range(len(rings)):
            start, next_row = row * sides, (row + 1) % len(rings) * sides
            for i in range(sides):
                j = (i + 1) % sides
                face = self.bm.faces.new([verts[k] for k in (start + i, start + j,
                                                           next_row + j, next_row + i)])
                self.paint(face, "garden_cap" if 1 <= row <= 3 else "garden_stone")

    def foliage(self, x, y, z, sx, sy, sz, material, subdivisions=2):
        transform = Matrix.Translation((x, y, z)) @ Matrix.Diagonal((sx, sy, sz, 1.0))
        part = bmesh.ops.create_icosphere(
            self.bm, subdivisions=subdivisions, radius=1.0, matrix=transform,
        )
        new_verts = set(part["verts"])
        for face in {face for vert in new_verts for face in vert.link_faces}:
            self.paint(face, material)

    def profile(self, x0, x1, yz, material):
        n = len(yz)
        faces = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
        for i in range(n):
            j = (i + 1) % n
            faces.append((i, j, n + j, n + i))
        self.shape([(x, y, z) for x in (x0, x1) for y, z in yz], faces, material)

    def make_object(self, name, to_local, triangle_bounds):
        bmesh.ops.recalc_face_normals(self.bm, faces=list(self.bm.faces))
        # 顶点先按场地世界坐标建模，再烘焙为原 GLB 节点的局部坐标。
        self.bm.transform(to_local)
        if to_local.to_3x3().determinant() < 0:
            bmesh.ops.reverse_faces(self.bm, faces=list(self.bm.faces))
        mesh = bpy.data.meshes.new(name)
        try:
            self.bm.to_mesh(mesh)
        finally:
            self.bm.free()
        for key in self.materials:
            mesh.materials.append(make_material(key))
        mesh.update()
        mesh.calc_loop_triangles()
        count = len(mesh.loop_triangles)
        if not triangle_bounds[0] <= count <= triangle_bounds[1]:
            raise ValueError(f"{name} 的三角面数 {count:,} 超出范围 {triangle_bounds}")
        print(f"{name}：{count:,} 个三角面", flush=True)
        obj = bpy.data.objects.new(name, mesh)
        obj["source_object"] = name
        bpy.context.scene.collection.objects.link(obj)
        return obj


@dataclass(frozen=True)
class Side:
    along_x: bool
    line: float
    inward: int

    @property
    def ends(self):
        # 南北墙占用角部，东西墙止于南北墙内侧。
        return HALF if self.along_x else HALF - OUTER_WALL

    def box(self, g, u0, u1, d0, d1, z0, z1, mat=None):
        a = self.line + self.inward * d0
        b = self.line + self.inward * d1
        if self.along_x:
            g.box(CX + u0, CX + u1, min(a, b), max(a, b), z0, z1, mat)
        else:
            g.box(min(a, b), max(a, b), CY + u0, CY + u1, z0, z1, mat)

    def point(self, u, d, z):
        v = self.line + self.inward * d
        return (CX + u, v, z) if self.along_x else (v, CY + u, z)

    def opening(self, g, outer, inner, d0, d1, mat):
        points = []
        for d in (d0, d1):
            for a, b, low, high in (outer, inner):
                points.extend(self.point(u, d, z) for u, z in ((a, low), (b, low), (b, high), (a, high)))
        faces = []
        for i in range(4):
            j = (i + 1) % 4
            faces.extend(((i, j, j + 4, i + 4), (i + 8, i + 12, j + 12, j + 8),
                          (i, i + 8, j + 8, j), (i + 4, j + 4, j + 12, i + 12)))
        g.shape(points, faces, mat)


SIDES = (Side(True, Y0, 1), Side(True, Y1, -1), Side(False, X0, 1), Side(False, X1, -1))


def ring(g, inset, width, z0, z1, mat=None):
    for side in SIDES:
        u = HALF - inset if side.along_x else HALF - inset - width
        side.box(g, -u, u, inset, inset + width, z0, z1, mat)


def portal_wall(g, side, left, right, front, back, top, mat=None):
    side.box(g, left, -PORTAL_HALF, front, back, GROUND_Z, top, mat)
    side.box(g, PORTAL_HALF, right, front, back, GROUND_Z, top, mat)
    side.box(g, -PORTAL_HALF, PORTAL_HALF, front, back, PORTAL_TOP, top, mat)


def piers(g, bottom, top, mat=None):
    for side in SIDES:
        for i in range(1, 5):
            u = -COURT + i * 4.2
            lower_u = u
            if side.along_x and i in (2, 3):
                lower_u += math.copysign(PIER / 2, u)
                side.box(g, lower_u - PIER / 2, lower_u + PIER / 2, WING - PIER, WING,
                         bottom, PORTAL_TOP, mat)
                side.box(g, u - PIER / 2, u + PIER / 2, WING - PIER, WING, PORTAL_TOP, top, mat)
            else:
                side.box(g, u - PIER / 2, u + PIER / 2, WING - PIER, WING, bottom, top, mat)
            if mat is not None:
                # 首层柱面有薄灰缝。门洞上方恢复标准开间对应的柱轴线。
                for j in range(1, 23):
                    z = GROUND_Z + j * 0.133
                    a, b, d = lower_u - PIER / 2, lower_u + PIER / 2, WING + 0.0014
                    points = tuple(side.point(s, d, h) for s, h in
                                   ((a, z), (b, z), (b, z + 0.007), (a, z + 0.007)))
                    winding = (3, 2, 1, 0) if side.along_x == (side.inward > 0) else (0, 1, 2, 3)
                    g.shape(points, (winding,), "brick_dark")
    for x, dx in ((CX - COURT, -PIER), (CX + COURT, PIER)):
        for y, dy in ((CY - COURT, -PIER), (CY + COURT, PIER)):
            g.box(min(x, x + dx), max(x, x + dx), min(y, y + dy), max(y, y + dy),
                  bottom, top, mat)


def approach(g, material=None):
    g.box(CX - PORTAL_HALF, CX + PORTAL_HALF, PLAZA_EDGE, Y0, BASE_Z, GROUND_Z, material)


def glazing(g, side, left, right, face, lo, hi, direction, exterior):
    # direction 指向观赏面。玻璃退进框内，开口四周用独立框料。
    def trim(u0, u1, start, end, z0, z1, mat):
        d0 = face + direction * start
        d1 = face + direction * end
        side.box(g, u0, u1, min(d0, d1), max(d0, d1), z0, z1, mat)

    w = 0.07
    side.opening(g, (left, right, lo, hi), (left + w, right - w, lo + w, hi - w),
                 face - direction * 0.07, face + direction * 0.035, "frame")
    trim(left + w, right - w, -0.115, -0.095, lo + w, hi - w, "glass")
    mid = (left + right) / 2
    trim(mid - 0.025, mid + 0.025, -0.095, 0.03, lo + w, hi - w, "frame")
    if exterior:
        trim(left + w, right - w, -0.075, 0.027, hi - 0.34, hi - 0.29, "frame")
    trim(left - 0.08, right + 0.08, -0.10, 0.10, lo - 0.075, lo, "concrete")


def exterior_walls(g):
    bay_width = 2 * HALF / 9
    for side in SIDES:
        for level, (z, ceiling) in enumerate(zip(LEVELS, LEVELS[1:])):
            band = 0.13 if level else 0.0
            for i in range(9):
                mid = (i - 4) * bay_width
                left = max(-side.ends, mid - bay_width / 2)
                right = min(side.ends, mid + bay_width / 2)
                if level == 0 and side.along_x and i == 4:
                    # 4.2 m 门洞，包括石基和上方过梁。
                    for a, b in ((left, -PORTAL_HALF), (PORTAL_HALF, right)):
                        side.box(g, a, b, 0, OUTER_WALL, GROUND_Z, STONE_TOP, "stone")
                        side.box(g, a, b, FACE_RECESS, OUTER_WALL, STONE_TOP, PORTAL_TOP, "brick_pier")
                    side.box(g, left, right, FACE_RECESS, OUTER_WALL, PORTAL_TOP, ceiling, "brick_pier")
                    continue
                lo = z + (1.03 if level == 0 else 0.95)
                hi = z + (2.63 if level == 0 else 2.55)
                wl, wr = mid - 1.26, mid + 1.26
                brick = "brick_alt" if i % 3 == 1 else "brick"
                bottom = z + band
                if level == 0:
                    side.box(g, left, right, 0, OUTER_WALL, GROUND_Z, STONE_TOP, "stone")
                    bottom = STONE_TOP
                side.opening(g, (left, right, bottom, ceiling), (wl, wr, lo, hi),
                             FACE_RECESS, OUTER_WALL, brick)
                glazing(g, side, wl, wr, 0.10, lo, hi, -1, True)
            if band:
                side.box(g, -side.ends, side.ends, 0, OUTER_WALL, z, z + band, "concrete")
    # 门厅雨棚在南墙外伸，入口下方保留平坡。
    south = SIDES[0]
    south.box(g, -2.55, 2.55, -1.18, 0.18, PORTAL_TOP + 0.04, PORTAL_TOP + 0.23, "concrete")
    south.box(g, -2.52, 2.52, -1.14, -0.99, PORTAL_TOP + 0.23, PORTAL_TOP + 0.29, "stone")
    for side in SIDES[:2]:
        for a, b in ((-2.40, -2.10), (2.10, 2.40)):
            side.box(g, a, b, 0, FACE_RECESS, STONE_TOP, PORTAL_TOP, "brick_pier")
            side.box(g, a, b, OUTER_WALL, ROOM, GROUND_Z, PORTAL_TOP, "brick_dark")
        side.box(g, -2.40, 2.40, 0, FACE_RECESS, PORTAL_TOP, PORTAL_TOP + 0.13, "concrete")


def room_fronts(g):
    for side in SIDES:
        u_end = HALF - ROOM + REAR_WALL if side.along_x else HALF - ROOM
        for level, (z, ceiling) in enumerate(zip(LEVELS, LEVELS[1:])):
            floor = z + SLAB if level else z
            roof = ceiling - SLAB if ceiling == ROOF else ceiling
            back = ROOM - REAR_WALL
            for a, b in ((-u_end, -COURT), (COURT, u_end)):
                side.box(g, a, b, back, ROOM, floor, roof, "brick_dark")
            for i in range(5):
                left = -COURT + i * 4.2
                right = left + 4.2
                if level == 0 and side.along_x and i == 2:
                    side.box(g, left, right, back, ROOM, PORTAL_TOP, roof, "brick_dark")
                    continue
                dl, dr = left + 0.47, left + 1.52
                wl, wr = left + 1.93, left + 3.73
                head, sill = floor + 2.19, floor + 1.04
                for a, b, lower, upper in (
                    (left, dl, floor, head), (dr, wl, floor, head), (wr, right, floor, head),
                    (wl, wr, floor, sill), (left, right, head, roof),
                ):
                    side.box(g, a, b, back, ROOM, lower, upper, "brick_dark")
                glazing(g, side, wl, wr, ROOM, sill, head, 1, False)
                side.box(g, dl + 0.04, dr - 0.04, ROOM - 0.10, ROOM - 0.055, floor + 0.018, head,
                         "door")
                for a, b in ((dl, dl + 0.04), (dr - 0.04, dr)):
                    side.box(g, a, b, ROOM - 0.09, ROOM + 0.027, floor, head, "metal")
                side.box(g, dl + 0.04, dr - 0.04, ROOM - 0.09, ROOM + 0.027,
                         head - 0.055, head, "metal")
                side.box(g, dr - 0.23, dr - 0.12, ROOM - 0.055, ROOM,
                         floor + 1.02, floor + 1.054, "frame")


def galleries(g):
    for z in LEVELS[1:-1]:
        ring(g, OUTER_WALL, WING - OUTER_WALL, z, z + SLAB, "concrete")
        ring(g, WING, LIP, z, z + SLAB, "concrete")
        floor = z + SLAB
        for side in SIDES:
            for i in range(5):
                left = -COURT + i * 4.2 + PIER / 2
                right = -COURT + (i + 1) * 4.2 - PIER / 2
                if i == 0:
                    left -= PIER / 2
                if i == 4:
                    right += PIER / 2
                side.box(g, left, right, WING - 0.21, WING, floor, floor + 0.45, "brick_pier")
                side.box(g, left, right, WING - 0.23, WING + 0.015,
                         floor + 0.45, floor + 0.51, "concrete")
                for h0, h1 in ((0.62, 0.654), (1.097, 1.15)):
                    side.box(g, left, right, WING - 0.15, WING - 0.09, floor + h0, floor + h1, "metal")
                for j in range(1, 6):
                    u = left + (right - left) * j / 6
                    side.box(g, u - 0.017, u + 0.017, WING - 0.136, WING - 0.102,
                             floor + 0.51, floor + 1.097, "metal")
    piers(g, GROUND_Z, PARAPET, "brick_pier")


def rooftop(g):
    ring(g, OUTER_WALL, WING - OUTER_WALL, ROOF - SLAB, ROOF, "concrete")
    for inset, width in ((0, 0.34), (WING - 0.34, 0.34)):
        ring(g, inset, width, ROOF, PARAPET, "brick")
        ring(g, max(0, inset - 0.065), width + (0.065 if inset == 0 else 0.13),
             PARAPET, COPING, "concrete")
    x0, x1, y0, y1 = CX - 3.9, CX + 3.9, Y1 - 6.7, Y1 - 1.75
    mid = (y0 + y1) / 2
    eave, ridge = ROOF + 2.0, ROOF + 3.4
    g.profile(x0, x1, ((y0, ROOF), (y1, ROOF), (y1, eave), (mid, ridge - 0.13), (y0, eave)), "gable")
    for outer in (y0 - 0.24, y1 + 0.24):
        g.profile(x0 - 0.24, x1 + 0.24,
                  ((outer, eave - 0.12), (mid, ridge - 0.14), (mid, ridge), (outer, eave)), "roof_tile")
        for i in range(16):
            x = x0 + 0.5 * i + 0.15
            g.profile(x - 0.024, x + 0.024,
                      ((outer, eave), (mid, ridge), (mid, ridge + 0.034), (outer, eave + 0.034)),
                      "roof_rib")
    g.box(x0 - 0.26, x1 + 0.26, mid - 0.048, mid + 0.048, ridge - 0.026, ridge + 0.044, "roof_rib")
    g.box(CX - 0.58, CX + 0.58, y0 - 0.043, y0, ROOF, ROOF + 1.87, "frame")
    g.box(CX - 0.52, CX + 0.52, y0 - 0.064, y0 - 0.038, ROOF + 0.03, ROOF + 1.80, "door")
    g.box(CX + 0.32, CX + 0.46, y0 - 0.088, y0 - 0.062, ROOF + 0.94, ROOF + 0.977, "metal")


def path_shift(distance):
    return 0.46 * math.sin(math.pi * distance / COURT)


def courtyard_paving(g, rng):
    tile_z, path_z = 31.83, 31.85
    g.box(CX - COURT, CX + COURT, CY - COURT, CY + COURT, GROUND_Z, tile_z - 0.006, "grout")
    for i in range(21):
        for j in range(21):
            x, y = CX - COURT + i, CY - COURT + j
            material = rng.choices(("tile", "tile_light", "tile_dark"), (7, 2, 2))[0]
            g.shape(((x + 0.007, y + 0.007, tile_z), (x + 0.993, y + 0.007, tile_z),
                     (x + 0.993, y + 0.993, tile_z), (x + 0.007, y + 0.993, tile_z)),
                    ((0, 1, 2, 3),), material)
    g.disk(CX, CY, tile_z, path_z + 0.001, 2.3, "path", sides=40)
    for arm in range(4):
        angle = arm * math.pi / 2
        dx, dy = round(math.cos(angle)), round(math.sin(angle))
        points = []
        for i in range(21):
            t = 2.0 + (COURT - 2.0) * i / 20
            for across in (path_shift(t) - 0.7, path_shift(t) + 0.7):
                points.append((CX + dx * t - dy * across, CY + dy * t + dx * across, path_z))
        g.shape(points, [(i, i + 2, i + 3, i + 1) for i in range(0, len(points) - 2, 2)], "path")
    # 低浮雕鹅卵石均匀铺在圆盘与四条小径内，边缘留出完整轮廓。
    for i in range(-35, 36):
        for j in range(-35, 36):
            x = i * 0.310 + (j % 2) * 0.155 + rng.uniform(-0.045, 0.045)
            y = j * 0.303 + rng.uniform(-0.035, 0.035)
            on_run = any(2.0 < t < COURT - 0.12 and abs(u - path_shift(t)) < 0.57
                         for t, u in ((x, y), (y, -x), (-x, -y), (-y, x)))
            if math.hypot(x, y) > 2.21 and not on_run:
                continue
            rx = rng.uniform(0.069, 0.143)
            ry = rng.uniform(0.055, 0.113)
            angle = rng.uniform(0, math.pi)
            material = rng.choice(("pebble", "pebble_light", "pebble_dark", "pebble"))
            points = [(CX + x, CY + y, path_z + rng.uniform(0.006, 0.016))]
            for k in range(5):
                a = k * math.tau / 5
                vx, vy = rx * math.cos(a), ry * math.sin(a)
                points.append((CX + x + vx * math.cos(angle) - vy * math.sin(angle),
                               CY + y + vx * math.sin(angle) + vy * math.cos(angle), path_z))
            g.shape(points, [(0, k + 1, (k + 1) % 5 + 1) for k in range(5)], material)


def courtyard_furniture(g):
    for dx in (-1, 1):
        for dy in (-1, 1):
            x, y = CX + dx * 6.35, CY + dy * 6.35
            g.stone_ring(x, y)
            g.disk(x, y, 31.85, 32.17, 0.98, "soil", sides=24)
            g.disk(x, y, 32.13, 34.45, 0.13, "trunk", sides=8, top_radius=0.068)
            for i in range(8):
                a = i * math.tau / 8
                g.foliage(x + 0.72 * math.cos(a), y + 0.72 * math.sin(a), 32.19,
                          0.23, 0.21, 0.12, "leaf_dark" if i % 2 else "leaf", 1)
            for ox, oy, z, sx, sy, sz, material in (
                (0, 0, 34.18, 0.95, 0.87, 0.69, "leaf_dark"),
                (0.50, 0.18, 34.61, 0.74, 0.65, 0.72, "leaf"),
                (-0.43, -0.27, 34.65, 0.69, 0.61, 0.70, "leaf"),
                (0.03, -0.10, 35.15, 0.73, 0.70, 0.76, "leaf_light"),
            ):
                g.foliage(x + dx * ox, y + dy * oy, z, sx, sy, sz, material)
            x, y = CX + dx * 3.34, CY + dy * 5.35
            g.disk(x, y, 31.83, 32.55, 0.19, "furniture", sides=10, top_radius=0.15)
            g.disk(x, y, 32.55, 32.66, 0.50, "furniture", sides=16)
            for ox, oy in ((-0.98, 0), (0.98, 0), (0, -0.98), (0, 0.98)):
                g.disk(x + ox, y + oy, 31.83, 32.19, 0.14, "furniture", sides=8)
                g.disk(x + ox, y + oy, 32.19, 32.27, 0.24, "furniture", sides=12)


def build_visible(g):
    g.box(X0, X1, Y0, Y1, BASE_Z, GROUND_Z, "stone")
    approach(g, "tile")
    ring(g, 0, WING, GROUND_Z, GROUND_Z + 0.003, "concrete")
    exterior_walls(g)
    room_fronts(g)
    galleries(g)
    rooftop(g)
    courtyard_paving(g, random.Random(60))
    courtyard_furniture(g)


def courtyard_furniture_collider(g):
    for dx in (-1, 1):
        for dy in (-1, 1):
            # 4 座中庭石质花坛（外径 1.20 m，高度至压顶 32.28 m）
            x, y = CX + dx * 6.35, CY + dy * 6.35
            g.disk(x, y, GROUND_Z, 32.28, 1.20, None, sides=10)
            # 4 组石桌与环绕石凳
            x, y = CX + dx * 3.34, CY + dy * 5.35
            g.disk(x, y, GROUND_Z, 32.66, 0.50, None, sides=8)
            for ox, oy in ((-0.98, 0), (0.98, 0), (0, -0.98), (0, 0.98)):
                g.disk(x + ox, y + oy, GROUND_Z, 32.27, 0.24, None, sides=6)


def build_collider(g):
    g.box(X0, X1, Y0, Y1, BASE_Z, GROUND_Z)
    approach(g)
    for side in SIDES:
        for front, back, half in (
            (0, OUTER_WALL, side.ends),
            (ROOM - REAR_WALL, ROOM, HALF - ROOM + (REAR_WALL if side.along_x else 0)),
        ):
            if side.along_x:
                portal_wall(g, side, -half, half, front, back, ROOF)
            else:
                side.box(g, -half, half, front, back, GROUND_Z, ROOF)
        if side.along_x:
            for a, b in ((-2.40, -2.10), (2.10, 2.40)):
                side.box(g, a, b, OUTER_WALL, ROOM - REAR_WALL, GROUND_Z, PORTAL_TOP)
    piers(g, GROUND_Z, LEVELS[1])
    for z in LEVELS[1:-1]:
        ring(g, 0, WING + LIP, z, z + SLAB)
    ring(g, 0, WING, ROOF - SLAB, ROOF)
    courtyard_furniture_collider(g)


def read_glb(data):
    if len(data) < 20 or struct.unpack_from("<4sII", data) != (b"glTF", 2, len(data)):
        raise ValueError("输入必须是完整的 glTF 2.0 GLB 文件")
    chunks = []
    cursor = 12
    while cursor < len(data):
        size, kind = struct.unpack_from("<I4s", data, cursor)
        cursor += 8
        end = cursor + size
        if size % 4 or end > len(data):
            raise ValueError("GLB 数据块不完整或未对齐")
        chunks.append((kind, data[cursor:end]))
        cursor = end
    if len(chunks) < 2 or chunks[0][0] != b"JSON" or chunks[1][0] != b"BIN\0":
        raise ValueError("GLB 必须含 JSON 和一个内嵌 BIN 数据块")
    doc, binary = json.loads(chunks[0][1]), chunks[1][1]
    buffers = doc.get("buffers", [])
    if (len(buffers) != 1 or "uri" in buffers[0]
            or not 0 <= len(binary) - buffers[0]["byteLength"] <= 3):
        raise ValueError("GLB 必须使用单一内嵌缓冲区")
    return doc, binary, chunks[2:]


def encode_glb(doc, binary, extra_chunks):
    encoded = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    chunks = [(b"JSON", encoded), (b"BIN\0", binary), *extra_chunks]
    total = 12 + sum(8 + len(data) for _, data in chunks)
    return b"".join([struct.pack("<4sII", b"glTF", 2, total)]
                    + [part for kind, data in chunks for part in (struct.pack("<I4s", len(data), kind), data)])


def matches_name(value, target):
    if not isinstance(value, str) or not value.startswith(target):
        return False
    suffix = value[len(target):]
    return not suffix or suffix[0] in ". _·(（-"


def is_target(name, extras, target):
    source = extras.get("source_object") if hasattr(extras, "get") else None
    return matches_name(name, target) or matches_name(source, target)


def node_matrix(node):
    if "matrix" in node:
        values = node["matrix"]
        return Matrix(tuple(tuple(values[c * 4 + r] for c in range(4)) for r in range(4)))
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    return (Matrix.Translation(Vector(node.get("translation", (0, 0, 0))))
            @ Quaternion((w, x, y, z)).to_matrix().to_4x4()
            @ Matrix.Diagonal((*node.get("scale", (1, 1, 1)), 1)))


def world_to_node(nodes, index):
    parents = {}
    for i, node in enumerate(nodes):
        for child in node.get("children", []):
            if child in parents and parents[child] != i:
                raise ValueError(f"GLB 节点 {child} 有多个父节点")
            parents[child] = i
    transform = Matrix.Identity(4)
    seen = set()
    while index is not None:
        if index in seen:
            raise ValueError("GLB 节点存在循环")
        seen.add(index)
        transform = node_matrix(nodes[index]) @ transform
        index = parents.get(index)
    # B 把 Blender 分量转成 glTF 分量。换基后取逆，可同时抵消父级缩放与旋转。
    basis = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))
    return basis.inverted() @ transform.inverted() @ basis


def export_mesh(input_path, fragment_path, target, to_local, visible):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    result = bpy.ops.import_scene.gltf(filepath=str(input_path))
    if "FINISHED" not in result:
        raise RuntimeError(f"Blender 无法导入 {input_path}")
    old = [obj for obj in bpy.data.objects if is_target(obj.name, obj, target)]
    if not old:
        raise RuntimeError(f"导入场景中找不到 {target}")
    for obj in old:
        bpy.data.objects.remove(obj, do_unlink=True)
    # 释放旧场景中无引用的材质，保留重跑时相同的材质名称。
    bpy.data.orphans_purge(do_recursive=True)
    g = Geometry()
    if visible:
        build_visible(g)
    else:
        build_collider(g)
    obj = g.make_object(target, to_local, (25_000, 60_000) if visible else (1, 1999))
    for selected in tuple(bpy.context.selected_objects):
        selected.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    result = bpy.ops.export_scene.gltf(
        filepath=str(fragment_path),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_extras=True,
        export_materials="EXPORT" if visible else "NONE",
        export_draco_mesh_compression_enable=True,
        export_draco_mesh_compression_level=6,
        export_draco_position_quantization=18,
        export_draco_normal_quantization=12,
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"Blender 无法导出 {target}")
    return read_glb(fragment_path.read_bytes())[:2]


TABLES = ("bufferViews", "accessors", "materials", "meshes")


def rebase_fragment(fragment, offsets, binary_start):
    # 片段只含新网格与纯色 PBR 材质。索引映射仅处理本脚本会导出的引用。
    result = {}
    for table in TABLES:
        result[table] = [entry.copy() for entry in fragment.get(table, [])]
    for view in result["bufferViews"]:
        view["byteOffset"] = view.get("byteOffset", 0) + binary_start
    for accessor in result["accessors"]:
        if "bufferView" in accessor:
            accessor["bufferView"] += offsets["bufferViews"]
        if "sparse" in accessor:
            raise ValueError("新增宿舍片段意外含 sparse accessor")
    for mesh, src in zip(result["meshes"], fragment["meshes"]):
        mesh["primitives"] = []
        for source in src["primitives"]:
            prim = source.copy()
            for key, table in (("indices", "accessors"), ("material", "materials")):
                if key in prim:
                    prim[key] += offsets[table]
            prim["attributes"] = {key: index + offsets["accessors"] for key, index in prim["attributes"].items()}
            draco = prim["extensions"][DRACO].copy()
            draco["bufferView"] += offsets["bufferViews"]
            prim["extensions"] = {DRACO: draco}
            mesh["primitives"].append(prim)
    return result


def validate_fragment(fragment, target):
    nodes = fragment.get("nodes", [])
    meshes = fragment.get("meshes", [])
    if (len(nodes) != 1 or len(meshes) != 1 or nodes[0].get("mesh") != 0
            or nodes[0].get("extras", {}).get("source_object") != target
            or node_matrix(nodes[0]) != Matrix.Identity(4)):
        raise ValueError(f"{target} 的导出片段不是单一无变换网格")
    allowed = {"asset", "scene", "scenes", "nodes", "meshes", "materials", "accessors",
               "bufferViews", "buffers", "extensionsRequired", "extensionsUsed"}
    if set(fragment) - allowed or set(fragment.get("extensionsUsed", [])) != {DRACO}:
        raise ValueError(f"{target} 的导出片段包含未预期的顶层数据，或 Draco 不可用")
    for prim in meshes[0]["primitives"]:
        if set(prim.get("extensions", {})) != {DRACO} or "targets" in prim:
            raise ValueError(f"{target} 含未压缩或未预期的图元")
    for mat in fragment.get("materials", []):
        if FORBIDDEN_MATERIAL_CHARS.intersection(mat.get("name", "")):
            raise ValueError(f"导出材质名会触发前端特效：{mat['name']}")


def _collect_texture_indices(obj, out):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, dict) and isinstance(value.get("index"), int) and "texture" in key.lower():
                out.add(value["index"])
            else:
                _collect_texture_indices(value, out)
    elif isinstance(obj, list):
        for item in obj:
            _collect_texture_indices(item, out)


def _remap_texture_indices(obj, tex_map):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, dict) and isinstance(value.get("index"), int) and "texture" in key.lower():
                value["index"] = tex_map[value["index"]]
            else:
                _remap_texture_indices(value, tex_map)
    elif isinstance(obj, list):
        for item in obj:
            _remap_texture_indices(item, tex_map)


def compact_glb(doc, binary):
    if any(key in doc for key in ("skins", "animations")):
        raise ValueError("不支持压缩含 skins/animations 的 GLB")

    used_meshes = set()
    used_cameras = set()
    for node in doc.get("nodes", []):
        if "mesh" in node:
            used_meshes.add(node["mesh"])
        if "camera" in node:
            used_cameras.add(node["camera"])

    used_materials = set()
    used_accessors = set()
    used_views = set()
    meshes = doc.get("meshes", [])
    for mi in used_meshes:
        for prim in meshes[mi].get("primitives", []):
            if "material" in prim:
                used_materials.add(prim["material"])
            if "indices" in prim:
                used_accessors.add(prim["indices"])
            for attrs in [prim.get("attributes", {}), *prim.get("targets", [])]:
                for ai in attrs.values():
                    used_accessors.add(ai)
            draco = prim.get("extensions", {}).get(DRACO)
            if draco and "bufferView" in draco:
                used_views.add(draco["bufferView"])

    used_textures = set()
    materials = doc.get("materials", [])
    for mi in used_materials:
        _collect_texture_indices(materials[mi], used_textures)

    used_images = set()
    used_samplers = set()
    textures = doc.get("textures", [])
    for ti in used_textures:
        tex = textures[ti]
        if "source" in tex:
            used_images.add(tex["source"])
        if "sampler" in tex:
            used_samplers.add(tex["sampler"])

    images = doc.get("images", [])
    for ii in used_images:
        if "bufferView" in images[ii]:
            used_views.add(images[ii]["bufferView"])

    accessors = doc.get("accessors", [])
    for ai in used_accessors:
        acc = accessors[ai]
        if "bufferView" in acc:
            used_views.add(acc["bufferView"])
        sparse = acc.get("sparse")
        if sparse:
            for part in ("indices", "values"):
                if "bufferView" in sparse.get(part, {}):
                    used_views.add(sparse[part]["bufferView"])

    def rebuild_table(key, used):
        if key not in doc:
            return {}
        kept = sorted(used)
        mapping = {old: new for new, old in enumerate(kept)}
        if kept:
            doc[key] = [doc[key][old] for old in kept]
        else:
            del doc[key]
        return mapping

    mesh_map = rebuild_table("meshes", used_meshes)
    cam_map = rebuild_table("cameras", used_cameras)
    mat_map = rebuild_table("materials", used_materials)
    tex_map = rebuild_table("textures", used_textures)
    img_map = rebuild_table("images", used_images)
    samp_map = rebuild_table("samplers", used_samplers)
    acc_map = rebuild_table("accessors", used_accessors)
    view_map = rebuild_table("bufferViews", used_views)

    for node in doc.get("nodes", []):
        if "mesh" in node:
            node["mesh"] = mesh_map[node["mesh"]]
        if "camera" in node:
            node["camera"] = cam_map[node["camera"]]
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            if "material" in prim:
                prim["material"] = mat_map[prim["material"]]
            if "indices" in prim:
                prim["indices"] = acc_map[prim["indices"]]
            for attrs in [prim.get("attributes", {}), *prim.get("targets", [])]:
                for attr, ai in attrs.items():
                    attrs[attr] = acc_map[ai]
            draco = prim.get("extensions", {}).get(DRACO)
            if draco and "bufferView" in draco:
                draco["bufferView"] = view_map[draco["bufferView"]]
    for mat in doc.get("materials", []):
        _remap_texture_indices(mat, tex_map)
    for tex in doc.get("textures", []):
        if "source" in tex:
            tex["source"] = img_map[tex["source"]]
        if "sampler" in tex:
            tex["sampler"] = samp_map[tex["sampler"]]
    for img in doc.get("images", []):
        if "bufferView" in img:
            img["bufferView"] = view_map[img["bufferView"]]
    for acc in doc.get("accessors", []):
        if "bufferView" in acc:
            acc["bufferView"] = view_map[acc["bufferView"]]
        sparse = acc.get("sparse")
        if sparse:
            for part in ("indices", "values"):
                if "bufferView" in sparse.get(part, {}):
                    sparse[part]["bufferView"] = view_map[sparse[part]["bufferView"]]

    chunks = []
    cursor = 0
    for view in doc.get("bufferViews", []):
        offset = view.get("byteOffset", 0)
        length = view["byteLength"]
        view["byteOffset"] = cursor
        chunks.append(binary[offset:offset + length])
        pad = (-length) % 4
        if pad:
            chunks.append(b"\0" * pad)
        cursor += length + pad
    result = b"".join(chunks)
    doc["buffers"][0]["byteLength"] = len(result)
    return result


def merge_mesh(doc, binary, primary, variants, fragment, payload, target):
    node = doc["nodes"][primary]
    counts = {table: len(doc.get(table, [])) for table in TABLES}
    added = rebase_fragment(fragment, counts, len(binary))
    for table, entries in added.items():
        if entries:
            doc.setdefault(table, []).extend(entries)
    node["mesh"] = counts["meshes"]
    node["name"] = target
    extras = node["extras"].copy() if isinstance(node.get("extras"), dict) else {}
    for key in ("layout_source", "survey_footprint"):
        extras.pop(key, None)
    extras["source_object"] = target
    node["extras"] = extras
    # 同名旧件清掉几何和标签，保留节点槽位与子节点变换关系。
    for index in variants:
        old = doc["nodes"][index]
        for key in ("mesh", "name", "extras", "skin", "weights"):
            old.pop(key, None)
    for field in ("extensionsUsed", "extensionsRequired"):
        names = doc.setdefault(field, [])
        if DRACO not in names:
            names.append(DRACO)
    # 回收被替换掉的旧网格、材质、访问器与二进制切片，确保节点不在尾部时重跑也不留垃圾。
    return compact_glb(doc, binary + payload)


def rebuild_glb(path, data, fragment_path, target, visible):
    doc, binary, other_chunks = read_glb(data)
    nodes = doc["nodes"]
    matches = [i for i, n in enumerate(nodes) if is_target(n.get("name"), n.get("extras", {}), target)]
    mesh_nodes = [i for i in matches if "mesh" in nodes[i]]
    if not mesh_nodes:
        raise ValueError(f"{path} 中找不到 {target} 的网格节点")
    index = next((i for i in mesh_nodes if nodes[i].get("name") == target), mesh_nodes[0])
    node = nodes[index]
    if "skin" in node or "weights" in node:
        raise ValueError(f"{target} 必须是静态网格")
    fragment, payload = export_mesh(path, fragment_path, target, world_to_node(nodes, index), visible)
    validate_fragment(fragment, target)
    variants = [i for i in matches if i != index]
    updated = merge_mesh(doc, binary, index, variants, fragment, payload, target)
    return data if updated is None else encode_glb(doc, updated, other_chunks)


def update_landmarks(original):
    original_text = original.decode("utf-8-sig")
    doc = json.loads(original_text)
    rows = doc if isinstance(doc, list) else doc.get("landmarks", [])
    matches = [entry for entry in rows if isinstance(entry, dict) and entry.get("id") == "boys_three_a"]
    if len(matches) != 1:
        raise ValueError(f"landmarks.json 需要唯一的 boys_three_a，找到 {len(matches)} 条")
    entry = matches[0]
    coords = {
        "position": [CX, CY, GROUND_Z],
        "walk_pos": [CX, (PLAZA_EDGE + Y0) / 2, GROUND_Z],
        "camera_pos": [CX + 28, CY - 32, 92.0],
        "camera_target": [CX, CY, 39.0],
    }
    for key, (x, y, z) in coords.items():
        entry[key] = [x, z, -y]
        entry[f"blender_{key}"] = [x, y, z]
    survey = entry.get("survey")
    if isinstance(survey, dict) and isinstance(survey.get("projected_xy"), list) and len(survey["projected_xy"]) == 2:
        px, py = survey["projected_xy"]
        survey["offset_m"] = round(math.hypot(CX - px, CY - py), 3)
    bom = b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    newline = "\r\n" if "\r\n" in original_text else "\n"
    text = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False).replace("\n", newline)
    return bom + (text + (newline if original_text.endswith("\n") else "")).encode("utf-8")


def stage_file(path, data, cleanup):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as f:
        temp_path = Path(f.name)
        cleanup.callback(temp_path.unlink, missing_ok=True)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    temp_path.chmod(stat.S_IMODE(path.stat().st_mode))
    return temp_path


def fragment_file(directory, cleanup):
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".dorm-3a-", suffix=".glb", delete=False) as f:
        path = Path(f.name)
        cleanup.callback(path.unlink, missing_ok=True)
    return path


def write_outputs(outputs):
    # 三个结果全部生成后，才准备覆盖。每个文件原子替换，出错时回滚已替换的文件。
    with ExitStack() as cleanup:
        staged = []
        for path, before, after in outputs:
            if path.read_bytes() != before:
                raise RuntimeError(f"生成期间文件已被其他进程修改：{path}")
            if before != after:
                staged.append((path, stage_file(path, after, cleanup), stage_file(path, before, cleanup)))
        committed = []
        try:
            for path, updated, backup in staged:
                os.replace(updated, path)
                committed.append((path, backup))
        except OSError:
            for path, backup in reversed(committed):
                os.replace(backup, path)
            raise
    for path, before, after in outputs:
        print(f"{'已更新' if before != after else '内容一致'} {path}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="重建男生宿舍三区 A 座的可视网格、碰撞网格和地标",
                                     formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--visible-glb", type=Path, default=ASSETS / "zones" / "academies_v50.glb",
                        help="要就地更新的可视 GLB")
    parser.add_argument("--collider-glb", type=Path,
                        default=ASSETS / "colliders" / "academies_v50_collider.glb",
                        help="要就地更新的碰撞 GLB")
    parser.add_argument("--landmarks-json", type=Path, default=ASSETS / "landmarks.json",
                        help="要更新 boys_three_a 坐标的 JSON")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    visible, collider, landmarks = (p.resolve(strict=True)
                                   for p in (args.visible_glb, args.collider_glb, args.landmarks_json))
    if len({visible, collider, landmarks}) != 3:
        raise ValueError("两个 GLB 和地标 JSON 必须是三个不同的文件")
    visible_original, collider_original, landmarks_original = (p.read_bytes() for p in (visible, collider, landmarks))
    landmarks_updated = update_landmarks(landmarks_original)
    with ExitStack() as cleanup:
        temp_glb = fragment_file(visible.parent, cleanup)
        visible_updated = rebuild_glb(visible, visible_original, temp_glb, VISIBLE, True)
        collider_updated = rebuild_glb(collider, collider_original, temp_glb, COLLIDER, False)
    write_outputs(((visible, visible_original, visible_updated), (collider, collider_original, collider_updated),
                   (landmarks, landmarks_original, landmarks_updated)))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
