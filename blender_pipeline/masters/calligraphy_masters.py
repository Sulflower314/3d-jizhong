"""Solid gilt plaques with packed, supersampled Kai-style vector lettering."""

import hashlib
import math
import os
from pathlib import Path
import struct
import tempfile
import zlib

import bmesh
import bpy
from mathutils import Vector
import numpy as np

from .common_arch_kit import _box, _mesh_object, _shell


_TEXTURES = Path(__file__).resolve().parent / "textures"
_TMP = _TEXTURES.parents[2] / ".tmp"
_FACING = {"-Y": 0.0, "+X": 90.0, "+Y": 180.0, "-X": -90.0}
_GOLD = "Mat_Gold_Ridge"
_BG = "Mat_Plaque_Bg"


def _local_font(text):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (windows / "simkai.ttf", windows / "STKAITI.TTF",
                  Path("/System/Library/Fonts/Supplemental/Kaiti.ttc"),
                  Path("/usr/share/fonts/truetype/arphic/ukai.ttc"),
                  windows / "msyh.ttc")
    for path in candidates:
        if path.is_file():
            return path
    if text.isascii():
        return None
    raise RuntimeError("Chinese plaques require an installed Chinese system font (e.g. Windows KaiTi)")


def _glyph_triangles(text, font_path):
    existing_fonts = set(bpy.data.fonts.keys())
    font = bpy.data.fonts.load(str(font_path), check_existing=True) if font_path else None
    curve = bpy.data.curves.new("Plaque lettering outline", "FONT")
    obj = bpy.data.objects.new("Plaque lettering outline", curve)
    try:
        if font is not None:
            curve.font = font
        curve.body = text
        curve.align_x = "CENTER"
        curve.space_character = 1.13
        curve.resolution_u = 36
        mesh = obj.to_mesh()
        mesh.calc_loop_triangles()
        vertices = np.array([v.co[:2] for v in mesh.vertices], dtype=np.float64)
        indices = np.array([tuple(tri.vertices) for tri in mesh.loop_triangles], dtype=np.int32)
        if not len(indices):
            raise ValueError("The selected font produced no visible glyphs")
        return vertices[indices]
    finally:
        obj.to_mesh_clear()
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.curves.remove(curve)
        if font is not None and font.name not in existing_fonts and font.users == 0:
            bpy.data.fonts.remove(font)


def _rasterize_lettering(triangles, cols, rows):
    samples = 2
    w, h = cols * samples, rows * samples
    bounds_lo = triangles.min(axis=(0, 1))
    bounds_hi = triangles.max(axis=(0, 1))
    span = bounds_hi - bounds_lo
    if min(span) <= 0:
        raise ValueError("Lettering outlines must have nonzero width and height")
    factor = min(w * 0.82 / span[0], h * 0.72 / span[1])
    scaled = (triangles - (bounds_lo + bounds_hi) / 2) * factor + np.array([w / 2, h / 2])
    mask = np.zeros((h, w), dtype=np.uint8)
    for tri in scaled:
        a, b, c = tri
        signed_area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(signed_area) < 1e-9:
            continue
        if signed_area < 0:
            tri = tri[::-1]
        x0, y0 = np.floor(tri.min(axis=0)).astype(int)
        x1, y1 = np.ceil(tri.max(axis=0)).astype(int)
        x = np.arange(x0, x1)[None, :] + 0.5
        y = np.arange(y0, y1)[:, None] + 0.5
        inside = np.ones((y1 - y0, x1 - x0), dtype=bool)
        for origin, dest in zip(tri, np.roll(tri, -1, axis=0)):
            edge = dest - origin
            inside &= edge[0] * (y - origin[1]) - edge[1] * (x - origin[0]) >= -1e-9
        mask[y0:y1, x0:x1] |= inside

    coverage = mask.reshape(rows, samples, cols, samples).mean(axis=(1, 3))[::-1]
    navy = np.array((20, 38, 60), dtype=float)
    gilt = np.array((249, 213, 126), dtype=float)
    colors = navy + (gilt - navy) * coverage[:, :, None]
    # A fine inline border echoes the gilt outer molding.
    gap, weight = max(2, round(rows * 0.035)), max(1, round(rows * 0.004))
    if min(rows, cols) > 2 * (gap + weight):
        line = (146, 111, 56)
        colors[gap:gap + weight, gap:-gap] = line
        colors[-gap - weight:-gap, gap:-gap] = line
        colors[gap:-gap, gap:gap + weight] = line
        colors[gap:-gap, -gap - weight:-gap] = line
    return colors.round().astype(np.uint8)


def _png_bytes(pixels):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows, cols, _channels = pixels.shape
    header = struct.pack(">IIBBBBB", cols, rows, 8, 2, 0, 0, 0)
    scanlines = b"".join(b"\0" + row.tobytes() for row in pixels)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"sRGB", b"\0")
            + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b""))


def _plaque_finish(text, width, height):
    font = _local_font(text)
    scale = min(512 / height, 3072 / width)
    cols, rows = max(16, round(width * scale)), max(16, round(height * scale))
    font_key = (font.name, font.stat().st_size) if font else "Bfont"
    key = hashlib.sha256(repr((1, text, cols, rows, font_key)).encode("utf-8")).hexdigest()[:16]
    path = _TEXTURES / f"plaque_{key}.png"
    if not path.is_file():
        pixels = _rasterize_lettering(_glyph_triangles(text, font), cols, rows)
        _TEXTURES.mkdir(parents=True, exist_ok=True)
        _TMP.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=_TMP, suffix=".png", delete=False) as stage:
            stage.write(_png_bytes(pixels))
            temp_path = Path(stage.name)
        try:
            os.replace(temp_path, path)
        except PermissionError:
            if not path.is_file():
                raise
        finally:
            temp_path.unlink(missing_ok=True)

    image = bpy.data.images.load(str(path), check_existing=True)
    if image.packed_file is None:
        image.pack()
    material_name = f"Mat_Plaque_Lettering_{key}"
    material = bpy.data.materials.get(material_name)
    if material is None:
        material = bpy.data.materials.new(material_name)
        material.use_nodes = True
        nodes = material.node_tree.nodes
        shader = nodes.get("Principled BSDF")
        shader.inputs["Roughness"].default_value = 0.51
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        tex.extension = "EXTEND"
        material.node_tree.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
    return material


def verify_plaque_alignment(obj, expected_yaw_deg, max_err_deg=0.1):
    """Assert world-space up and horizontal facing, and return the worst error in degrees.

    Yaw is relative to the plaque's stored cardinal facing and is positive
    about world +Z. Wrap-around and parent transformations are included.
    """
    if not math.isfinite(expected_yaw_deg) or not math.isfinite(max_err_deg) or max_err_deg <= 0:
        raise ValueError("Alignment requires finite yaw and positive tolerance")
    bpy.context.view_layer.update()

    def world_matrix(item):
        if item.name in bpy.context.view_layer.objects:
            return item.matrix_world
        if item.parent is None:
            return item.matrix_basis
        return world_matrix(item.parent) @ item.matrix_parent_inverse @ item.matrix_basis

    basis = world_matrix(obj).to_3x3()
    yaw = math.radians(_FACING[obj.get("plaque_facing", "-Y")] + expected_yaw_deg)
    expected = (Vector((math.cos(yaw), math.sin(yaw), 0)),
                Vector((-math.sin(yaw), math.cos(yaw), 0)), Vector((0, 0, 1)))
    errors = []
    for i, direction in enumerate(expected):
        axis = basis.col[i]
        if axis.length < 1e-9:
            raise AssertionError(f"{obj.name}: plaque axis has zero length")
        errors.append(math.degrees(math.atan2(direction.cross(axis).length, direction.dot(axis))))
    error = max(errors)
    if not error < max_err_deg:
        raise AssertionError(f"{obj.name}: plaque alignment error {error:.5f}°; limit < {max_err_deg}°")
    return error


def create_plaque_mesh(name, text, cx, cy, cz, width, height, facing="-Y", yaw_deg=0.0,
                       collection=None):
    """Create a gilt-framed plaque mesh. Local -Y is the lettered front."""
    if facing not in _FACING or not text.strip():
        raise ValueError("Plaques require visible lettering and a cardinal facing (-Y, +X, +Y, -X)")
    if not all(math.isfinite(v) for v in (cx, cy, cz, width, height, yaw_deg)) or min(width, height) < 0.15:
        raise ValueError("Plaque coordinates must be finite and both dimensions at least 0.15 m")
    rim = min(width, height) * 0.085
    px, pz = width / 2 - 0.86 * rim, height / 2 - 0.86 * rim
    finish = _plaque_finish(text, 2 * px, 2 * pz)
    bm = bmesh.new()
    try:
        _box(bm, -px, px, -0.077, 0.075, -pz, pz, _BG)
        # The four loops enclose a continuous gold frame without corner seams.
        def rim_ring(y, inset):
            x, z = width / 2 - inset, height / 2 - inset
            return [(-x, y, -z), (x, y, -z), (x, y, z), (-x, y, z)]

        rings = [rim_ring(-0.112, 0), rim_ring(-0.138, rim * 0.19),
                 rim_ring(-0.138, rim * 0.81), rim_ring(-0.088, rim),
                 rim_ring(0.058, rim), rim_ring(0.058, 0)]
        faces = []
        for ring in range(len(rings)):
            next_ring = (ring + 1) % len(rings)
            for i in range(4):
                j = (i + 1) % 4
                faces.append((ring * 4 + i, ring * 4 + j, next_ring * 4 + j, next_ring * 4 + i))
        _shell(bm, [co for ring in rings for co in ring], faces, _GOLD)
        # BMesh material indices resolve against the shared pool followed by this finish.
        obj = _mesh_object(bm, name, collection)
    finally:
        bm.free()

    obj.data.materials.append(finish)
    uv_layer = obj.data.uv_layers.new(name="PlaqueUV")
    for poly in obj.data.polygons:
        if poly.normal.y < -0.99 and abs(poly.center.y + 0.077) < 1e-5:
            poly.material_index = len(obj.data.materials) - 1
            for loop_index in poly.loop_indices:
                co = obj.data.vertices[obj.data.loops[loop_index].vertex_index].co
                uv_layer.data[loop_index].uv = (0.5 + co.x / (2 * px), 0.5 + co.z / (2 * pz))
    obj.location = (cx, cy, cz)
    obj.rotation_euler.z = math.radians(_FACING[facing] + yaw_deg)
    obj["plaque_facing"] = facing
    obj["plaque_text"] = text
    verify_plaque_alignment(obj, yaw_deg)
    return obj
