"""Shared Blender materials. Slot order is also the BMesh face-index contract."""

import json
from pathlib import Path

import bpy


_COORDS = Path(__file__).resolve().parents[2] / "data" / "campus_coords.json"
# Blender name, campus palette key (when present), sRGB, roughness, metallic.
_SPECS = (
    ("Mat_Green_Glazed_Tile", "glazed_tile_green_primary", "#1B6B4A", 0.30, 0.0),
    ("Mat_Gold_Ridge", "ridge_ornament_gilt", "#D4AF37", 0.32, 0.65),
    ("Mat_Crimson_Column", "column_vermilion_red", "#9E2A2B", 0.50, 0.0),
    ("Mat_Red_Wall", "wall_red", "#B23A3A", 0.78, 0.0),
    ("Mat_Cream_Trim", "trim_off_white", "#EAE4D3", 0.82, 0.0),
    ("Mat_Granite_Plinth", "granite", "#B8B5AD", 0.88, 0.0),
    ("Mat_Window_Frame", None, "#4A2520", 0.55, 0.0),
    ("Mat_Window_Glass", None, "#637F88", 0.23, 0.28),
    ("Mat_Modern_Wall", None, "#E6E2D8", 0.75, 0.0),
    ("Mat_Modern_Accent", None, "#8C4A3E", 0.72, 0.0),
    ("Mat_Track_Red", None, "#B84A39", 0.86, 0.0),
    ("Mat_Turf_Green", None, "#3B7A43", 0.92, 0.0),
    ("Mat_Bronze_Statue", None, "#5C4A32", 0.40, 0.70),
    ("Mat_Plaque_Bg", None, "#14263C", 0.57, 0.0),
)
MATERIAL_SLOTS = {spec[0]: index for index, spec in enumerate(_SPECS)}


def _hex_rgba(value):
    def linear(channel):
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    return (*[linear(int(value[i:i + 2], 16) / 255) for i in (1, 3, 5)], 1.0)


def get_or_create_materials():
    """Return the shared pool keyed by the exact Blender material names.

    For glTF, the Web client can match Mat_Window_Glass and enable the warm
    emissive color. The suggested color and strength can travel as extras.
    """
    palette = json.loads(_COORDS.read_text(encoding="utf-8-sig"))["palette"]
    materials = {}
    for name, key, fallback, roughness, metallic in _SPECS:
        material = bpy.data.materials.get(name)
        if material is None:
            material = bpy.data.materials.new(name)
        if not material.use_nodes or material.get("campus_master_version") != 1:
            color = _hex_rgba(palette.get(key, fallback))
            material.diffuse_color = color
            material.roughness = roughness
            material.metallic = metallic
            material.use_nodes = True
            nodes = material.node_tree.nodes
            shader = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None)
            if shader is None:
                shader = nodes.new("ShaderNodeBsdfPrincipled")
            output = next((node for node in nodes if node.type == "OUTPUT_MATERIAL"), None)
            if output is None:
                output = nodes.new("ShaderNodeOutputMaterial")
            material.node_tree.links.new(shader.outputs["BSDF"], output.inputs["Surface"])
            shader.inputs["Base Color"].default_value = color
            shader.inputs["Roughness"].default_value = roughness
            shader.inputs["Metallic"].default_value = metallic
            if name == "Mat_Green_Glazed_Tile":
                shader.inputs["Specular IOR Level"].default_value = 0.55
                shader.inputs["Coat Weight"].default_value = 0.38
                shader.inputs["Coat Roughness"].default_value = 0.19
            elif name == "Mat_Window_Glass":
                shader.inputs["Coat Weight"].default_value = 0.30
                shader.inputs["Transmission Weight"].default_value = 0.13
                shader.inputs["Emission Color"].default_value = _hex_rgba("#FFCE80")
                shader.inputs["Emission Strength"].default_value = 0.0
                material["night_emissive_srgb"] = "#FFCE80"
                material["night_emissive_strength"] = 1.5
            material["campus_master_version"] = 1
        materials[name] = material
    return materials
