"""Prepare the campus source materials for portable rendering in glTF."""

import bpy
from mathutils import Vector
import numpy as np


FINISH_UV = "AcademyFinish"
BRICK = "brick"
TILE = "tile"
FINISHES = {
    "新校 · 赤陶砖": BRICK,
    "高一实拍材质 · 高二前翼 · 红砖": BRICK,
    "高二前翼 · 红砖": BRICK,
    "新校 · 青瓷瓦": TILE,
    "高二前翼 · 绿瓦": TILE,
}
# Metres covered by one seamless material repeat.
REPEAT = {BRICK: (1.92, 0.60), TILE: (1.12, 0.44)}
DEFAULT_BASE = (0.8, 0.8, 0.8)
IMAGE_TEXTURE = "TEX_IMAGE"


def principled_shader(material):
    tree = material.node_tree
    if tree is None:
        return None
    return next((node for node in tree.nodes if node.type == "BSDF_PRINCIPLED"), None)


def linked_image(socket):
    return any(link.from_node.type == IMAGE_TEXTURE and link.from_node.image for link in socket.links)


def export_color(material, color_input):
    if color_input is None:
        return tuple(material.diffuse_color)
    current = tuple(color_input.default_value)
    viewport = tuple(material.diffuse_color)
    # Procedural source shaders already set their base colour fallback. The
    # high-one stone, lettering, wood and grilles only set the viewport swatch.
    default_gray = all(abs(actual - default) < 0.001 for actual, default in zip(current, DEFAULT_BASE))
    return viewport if default_gray else current


def image_for_finish(name, color, finish):
    width, height = (384, 192) if finish == BRICK else (256, 96)
    rows, cols = np.indices((height, width), dtype=np.float32)
    x = (cols + 0.5) / width
    y = (rows + 0.5) / height
    rng = np.random.default_rng(38)
    grain = rng.normal(0.0, 0.025, (height, width))
    base = np.asarray(color[:3], dtype=np.float32)

    if finish == BRICK:
        row = np.floor(y * 8).astype(int)
        offset = (row % 2) * 0.5
        brick_x, brick_y = (x * 8 + offset) % 1, (y * 8) % 1
        col = np.floor(x * 8 + offset).astype(int) % 8
        shade = rng.uniform(0.75, 1.12, (8, 8))[row, col]
        brick_edge = np.minimum(np.minimum(brick_x, 1 - brick_x) / 0.023, np.minimum(brick_y, 1 - brick_y) / 0.056)
        mortar = np.array((0.28, 0.21, 0.16), dtype=np.float32)
        coverage = np.clip((brick_edge - 0.66) * 3, 0, 1)[..., None]
        value = base * (shade + grain)[..., None] * coverage + mortar * (1 - coverage)
    else:
        # Dark joints, rounded glaze and subdued overlapping rows.
        tile_x, tile_y = (x * 8) % 1, (y * 2) % 1
        rib = 0.79 + 0.32 * np.sin(np.pi * tile_x)
        overlap = 0.92 + 0.08 * np.sqrt(tile_y)
        value = base * (rib * overlap + grain * 0.45)[..., None]

    linear = np.clip(value, 0, 1)
    srgb = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * np.power(linear, 1 / 2.4) - 0.055)
    rgba = np.ones((height, width, 4), dtype=np.float32)
    rgba[..., :3] = srgb
    image = bpy.data.images.new(name + " · 网页表面", width=width, height=height, alpha=False)
    image.colorspace_settings.name = "sRGB"
    image.pixels.foreach_set(rgba.ravel())
    image.update()
    image.file_format = "PNG"
    image.pack()
    return image


def make_export_material(source):
    shader = principled_shader(source)
    base_input = shader.inputs["Base Color"] if shader is not None else None
    if base_input is not None and linked_image(base_input):
        return source

    color = export_color(source, base_input)
    finish = FINISHES.get(source.name)
    if base_input is not None and not base_input.is_linked and tuple(base_input.default_value) == color and finish is None:
        return source

    material = source.copy()
    material.name = source.name + " · 网页"
    material.diffuse_color = color
    if material.node_tree is None:
        material.use_nodes = True
    shader = principled_shader(material)
    if shader is None:
        shader = material.node_tree.nodes.new("ShaderNodeBsdfPrincipled")
        output = material.node_tree.nodes.new("ShaderNodeOutputMaterial")
        material.node_tree.links.new(shader.outputs["BSDF"], output.inputs["Surface"])
    tree = material.node_tree
    for name in ("Base Color", "Roughness", "Metallic", "Normal"):
        socket = shader.inputs[name]
        for link in list(socket.links):
            tree.links.remove(link)
    shader.inputs["Base Color"].default_value = color
    if finish is not None:
        texture = tree.nodes.new("ShaderNodeTexImage")
        texture.image = image_for_finish(source.name, color, finish)
        coordinates = tree.nodes.new("ShaderNodeUVMap")
        coordinates.uv_map = FINISH_UV
        tree.links.new(coordinates.outputs["UV"], texture.inputs["Vector"])
        tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
    return material


def assign_finish_coordinates(obj, finishes):
    mesh = obj.data
    layer = mesh.uv_layers.get(FINISH_UV) or mesh.uv_layers.new(name=FINISH_UV, do_init=False)
    normal_matrix = obj.matrix_world.inverted_safe().to_3x3().transposed()
    world_points = [obj.matrix_world @ vertex.co for vertex in mesh.vertices]
    north = Vector((0, 1, 0))
    east = Vector((1, 0, 0))
    up = Vector((0, 0, 1))
    for polygon in mesh.polygons:
        finish = finishes.get(polygon.material_index)
        if finish is None:
            continue
        normal = (normal_matrix @ polygon.normal).normalized()
        along = up.cross(normal)
        across = up
        if along.length_squared < 0.01:
            along, across = east, north
        else:
            along.normalize()
            if finish == TILE:
                across = normal.cross(along).normalized()
        repeat_u, repeat_v = REPEAT[finish]
        for index in polygon.loop_indices:
            point = world_points[mesh.loops[index].vertex_index]
            layer.uv[index].vector = (point.dot(along) / repeat_u, point.dot(across) / repeat_v)


def prepare_academy_materials(scene):
    """Replace unsupported colour graphs in the export scene, leaving source materials intact."""
    exports = {}
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        finishes = {}
        for index, source in enumerate(obj.data.materials):
            if source is None:
                continue
            if source not in exports:
                exports[source] = make_export_material(source)
            material = exports[source]
            if material == source:
                continue
            obj.data.materials[index] = material
            finish = FINISHES.get(source.name)
            if finish is not None:
                finishes[index] = finish
        if finishes:
            assign_finish_coordinates(obj, finishes)
    return {
        source.name: material.name
        for source, material in exports.items()
        if source != material
    }
