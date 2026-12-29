"""Render web_app/public/assets/minimap_bg.png directly from the published zone GLBs.

Usage:
  blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
    --python web_app/scripts/render-minimap-bg.py
"""

import json
import os
import re
from pathlib import Path

import bpy
from mathutils import Matrix


ASSETS = Path(__file__).resolve().parents[1] / "public" / "assets"
LANDMARKS_PATH = ASSETS / "landmarks.json"
OUT_PATH = ASSETS / "minimap_bg.png"

LEGACY_ACADEMIES_RE = re.compile(
    r"^O6 · (?:"
    r"初中学堂|高一学堂|高二学堂（新综合楼）|"
    r"新综合楼 · (?:西翼\d+|入口转盘)|"
    r"兰溪湖|兰溪石岸|状元桥|状元桥北岸广场|"
    r"桥头圆形树坛广场|滨水大道与桥头广场"
    r")(?:$| · )"
)

# 与原小地图底图一致的柔和灰绿背景（sRGB 204, 212, 208）
BG_SRGB = (204 / 255.0, 212 / 255.0, 208 / 255.0)
WIDTH = 1259


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def import_glb(path: Path) -> list:
    before = set(bpy.data.objects)
    status = bpy.ops.import_scene.gltf(filepath=str(path))
    if "FINISHED" not in status:
        raise RuntimeError(f"无法导入 {path}")
    return [obj for obj in bpy.data.objects if obj not in before]


def sync_material_diffuse_colors() -> None:
    """将 glTF Principled BSDF 的 Base Color 同步到 Workbench 读取的 diffuse_color。"""
    for mat in bpy.data.materials:
        if not mat.use_nodes or not mat.node_tree:
            continue
        bsdf = next(
            (n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"),
            None,
        )
        if bsdf is None:
            continue
        base_input = bsdf.inputs.get("Base Color")
        if base_input is None:
            continue
        if not base_input.is_linked:
            val = base_input.default_value
            mat.diffuse_color = (val[0], val[1], val[2], val[3])


def build_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # 1. 现代校区基线：导入后按 WorldEngine.ts 的 replaceLegacyAcademies 规则移除被 v50 替换的旧节点
    modern_objs = import_glb(ASSETS / "zones" / "zone_02_campus_modern.glb")
    removed = 0
    for obj in modern_objs:
        src = obj.get("source_object", "") or obj.name
        if isinstance(src, str) and LEGACY_ACADEMIES_RE.match(src):
            bpy.data.objects.remove(obj, do_unlink=True)
            removed += 1
    print(f"[minimap] zone_02_campus_modern removed {removed} legacy academy objects", flush=True)

    # 2. 导入最新发布的修订包与另外两个分区
    for rel in (
        "zones/academies_v50.glb",
        "zones/zone_01_heritage_core.glb",
        "zones/zone_03_foliage.glb",
    ):
        objs = import_glb(ASSETS / rel)
        print(f"[minimap] imported {rel}: {len(objs)} objects", flush=True)

    sync_material_diffuse_colors()


def render_minimap(world_bounds: dict, out_path: Path) -> None:
    x0, z_floor, min_three_z = world_bounds["min"]
    x1, z_ceiling, max_three_z = world_bounds["max"]
    y0, y1 = -max_three_z, -min_three_z
    size_x, size_y = x1 - x0, y1 - y0
    if min(size_x, size_y) <= 0:
        raise ValueError("world_bounds 水平尺寸必须大于零")

    width = WIDTH
    height = max(1, round(width * size_y / size_x))

    scene = bpy.context.scene
    camera_data = bpy.data.cameras.new("MinimapOrthoCamera")
    camera_obj = bpy.data.objects.new(camera_data.name, camera_data)
    scene.collection.objects.link(camera_obj)
    scene.camera = camera_obj

    camera_data.type = "ORTHO"
    camera_data.ortho_scale = max(size_x, size_y)
    location = ((x0 + x1) / 2.0, (y0 + y1) / 2.0, z_ceiling + 100.0)
    camera_obj.matrix_world = Matrix.Translation(location)
    camera_data.clip_start = 0.1
    camera_data.clip_end = location[2] - z_floor + 200.0

    world = bpy.data.worlds.new("MinimapWorld")
    world.color = tuple(srgb_to_linear(c) for c in BG_SRGB)
    scene.world = world

    render = scene.render
    render.engine = "BLENDER_WORKBENCH"
    render.resolution_x = width
    render.resolution_y = height
    correction = size_x * height / (size_y * width)
    render.pixel_aspect_x = max(1.0, correction)
    render.pixel_aspect_y = max(1.0, 1.0 / correction)
    render.resolution_percentage = 100
    render.use_border = False
    render.use_multiview = False
    render.use_compositing = False
    render.use_sequencer = False
    render.film_transparent = False
    render.dither_intensity = 0.0
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGBA"
    render.image_settings.color_depth = "8"
    render.image_settings.compression = 85

    shading = scene.display.shading
    shading.light = "FLAT"
    shading.color_type = "TEXTURE"
    shading.background_type = "WORLD"
    shading.show_shadows = False
    shading.show_specular_highlight = False
    shading.show_cavity = False
    shading.show_object_outline = False

    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0

    pending = out_path.with_name(f".{out_path.stem}.render.png")
    render.filepath = str(pending.resolve())
    try:
        bpy.ops.render.render(scene=scene.name, write_still=True)
        os.replace(pending, out_path)
        print(f"[minimap] rendered {width}x{height} -> {out_path} ({out_path.stat().st_size} bytes)", flush=True)
    finally:
        pending.unlink(missing_ok=True)


def main() -> None:
    lm = json.loads(LANDMARKS_PATH.read_text(encoding="utf-8-sig"))
    build_scene()
    render_minimap(lm["world_bounds"], OUT_PATH)


if __name__ == "__main__":
    main()
