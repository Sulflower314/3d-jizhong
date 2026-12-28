"""Render the N1 terrain 45-degree bird's-eye verification image.

Can be imported by ``z01_terrain_paving.py`` or run standalone in Blender:
    D:/Blender/blender.exe --background blender_pipeline/frozen/v0.1_terrain.blend \
        --python blender_pipeline/qa/render_n1_preview.py
"""

from __future__ import annotations

import math
from pathlib import Path

import bpy
from mathutils import Vector

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = PROJECT_ROOT / "blender_pipeline" / "renders" / "n1_terrain_preview.png"
RIG_COLLECTION_NAME = "z01_qa_rig"


def _ensure_rig_collection(scene) -> bpy.types.Collection:
    coll = bpy.data.collections.get(RIG_COLLECTION_NAME)
    if coll is None:
        coll = bpy.data.collections.new(RIG_COLLECTION_NAME)
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def _link_only(obj, coll) -> None:
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    if obj.name not in coll.objects:
        coll.objects.link(obj)


def _point_at(obj, target: tuple[float, float, float]) -> None:
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def ensure_lighting_and_camera(scene) -> tuple[bpy.types.Object, bpy.types.Object]:
    rig = _ensure_rig_collection(scene)

    cam = bpy.data.objects.get("N1_Preview_Camera")
    if cam is None:
        cam_data = bpy.data.cameras.new("N1_Preview_Camera")
        cam = bpy.data.objects.new("N1_Preview_Camera", cam_data)
    _link_only(cam, rig)
    # Orthographic exact 45-degree elevation bird's-eye with a slight 12-degree
    # azimuth from the east of south so terrace risers and bridge arch depth are
    # legible in parallel projection without perspective foreshortening.
    target = (0.0, 85.0, 14.0)
    az = math.radians(12.0)
    horiz = Vector((math.sin(az), -math.cos(az), 0.0))
    offset = horiz * (600.0 * math.cos(math.radians(45.0))) + Vector((0.0, 0.0, 600.0 * math.sin(math.radians(45.0))))
    cam.location = Vector(target) + offset
    _point_at(cam, target)
    cam.data.type = "ORTHO"
    cam.data.sensor_width = 36.0
    cam.data.clip_start = 1.0
    cam.data.clip_end = 5000.0
    scene.camera = cam

    # Auto-fit ortho scale so the whole terrain envelope (X [-220, 220],
    # Y [-50, 220], Z [-6, 56]) fits inside 1280x720 with a 5% margin.
    bpy.context.view_layer.update()
    inv = cam.matrix_world.inverted()
    xs_proj, ys_proj = [], []
    for cx in (-220.0, 220.0):
        for cy in (-50.0, 220.0):
            for cz in (-6.0, 56.0):
                p = inv @ Vector((cx, cy, cz))
                xs_proj.append(p.x)
                ys_proj.append(p.y)
    half_w = max(abs(v) for v in xs_proj)
    half_h = max(abs(v) for v in ys_proj)
    cam.data.ortho_scale = 2.0 * max(half_w, half_h * (16.0 / 9.0)) * 1.05

    sun = bpy.data.objects.get("N1_Sun")
    if sun is None:
        sun_data = bpy.data.lights.new("N1_Sun", type="SUN")
        sun = bpy.data.objects.new("N1_Sun", sun_data)
    _link_only(sun, rig)
    sun.location = (35.0, -150.0, 210.0)
    _point_at(sun, (0.0, 40.0, 0.0))
    sun.data.energy = 3.0
    sun.data.angle = math.radians(5.0)

    if scene.world is None:
        scene.world = bpy.data.worlds.new("N1_World")
    world = scene.world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background") if world.node_tree else None
    if bg is not None:
        bg.inputs["Color"].default_value = (0.58, 0.70, 0.86, 1.0)
        bg.inputs["Strength"].default_value = 0.50
    return cam, sun


def render_preview(scene=None, output_path: str | Path | None = None, resolution=(1280, 720)) -> Path:
    if scene is None:
        scene = bpy.context.scene
    if output_path is None:
        output_path = DEFAULT_OUTPUT
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ensure_lighting_and_camera(scene)

    engine_items = {e.identifier for e in scene.render.bl_rna.properties["engine"].enum_items}
    if "BLENDER_EEVEE_NEXT" in engine_items:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
        if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = 64
    else:
        scene.render.engine = "BLENDER_WORKBENCH"
        if scene.render.engine == "BLENDER_WORKBENCH":
            scene.display.shading.light = "STUDIO"
            scene.display.shading.color_type = "MATERIAL"
            scene.display.shading.show_shadows = True
            scene.display.shading.show_cavity = True

    scene.render.resolution_x = int(resolution[0])
    scene.render.resolution_y = int(resolution[1])
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    try:
        scene.view_settings.view_transform = "AgX"
    except Exception:
        pass
    scene.render.filepath = str(output_path).replace("\\", "/")
    bpy.ops.render.render(write_still=True)
    return output_path


if __name__ == "__main__":
    scene = bpy.context.scene
    if scene.objects.get("Terrain_Master") is None:
        blend_path = PROJECT_ROOT / "blender_pipeline" / "frozen" / "v0.1_terrain.blend"
        bpy.ops.wm.open_mainfile(filepath=str(blend_path))
        scene = bpy.context.scene
    out = render_preview(scene)
    print("[N1_PREVIEW] saved", out)
