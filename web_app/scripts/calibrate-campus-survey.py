"""Calibrate a complete campus export against the printed orienteering scale."""

from argparse import ArgumentParser
from hashlib import sha256
import importlib.util
import json
from math import cos, hypot, radians, sin
from pathlib import Path


ASSETS = {
    "zones": (
        "zone_01_heritage_core.glb", "zone_02_campus_modern.glb",
        "zone_03_foliage.glb", "academies_v50.glb",
    ),
    "colliders": ("campus_collider.glb", "academies_v50_collider.glb"),
}
DATA = Path(__file__).with_name("data") / "campus-survey-calibration.json"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, data, *, compact=False):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=None if compact else 2,
                  separators=(",", ":") if compact else None)
        file.write("\n")


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def transform_group(document, roots, name, scale, shift, yaw=0):
    nodes = document["nodes"]
    index = len(nodes)
    group = {"name": name, "children": roots, "scale": scale, "translation": shift}
    if yaw:
        group["rotation"] = [0, sin(yaw / 2), 0, cos(yaw / 2)]
    nodes.append(group)
    return index


def local_transform(correction):
    sx, sz = correction.get("scale_xz", [1, 1])
    x, z = correction["before_xz"]
    target_x, target_z = correction["after_xz"]
    yaw = radians(correction.get("yaw_deg", 0))
    shift_x = target_x - cos(yaw) * sx * x - sin(yaw) * sz * z
    shift_z = target_z + sin(yaw) * sx * x - cos(yaw) * sz * z
    return [sx, 1, sz], [shift_x, correction.get("lift_m", 0), shift_z], yaw


def correct_scene(data, helpers, statistics, previous, config, scale, counts):
    document, binary = helpers.read_glb(data)
    scene = document["scenes"][document["scene"]]
    if document.get("skins") or document.get("animations") or any(
        document["nodes"][i].get("children") for i in scene["nodes"]
    ):
        raise ValueError("Expected the original static scene with flat mesh roots")

    def source(index):
        node = document["nodes"][index]
        return node.get("extras", {}).get("source_object", node["name"])

    excluded_prefixes = tuple(config["remove_prefixes"])
    excluded_sources = set(config["remove_sources"])
    roots = [i for i in scene["nodes"] if not source(i).startswith(excluded_prefixes)
             and source(i) not in excluded_sources]
    counts["removed"] += len(scene["nodes"]) - len(roots)
    scene["nodes"] = roots
    stats = statistics(data, document, previous) if previous is not None else None

    corrected_roots = []
    for correction in config["corrections"]:
        prefixes = tuple(correction["prefixes"])
        exact = set(correction.get("extra_sources", []))
        group = [i for i in roots if source(i).startswith(prefixes) or source(i) in exact]
        if group:
            counts[correction["name"]] += len(group)
            axes, delta, yaw = local_transform(correction)
            corrected_roots.append(transform_group(document, group, correction["name"], axes, delta, yaw))
            selected = set(group)
            roots = [i for i in roots if i not in selected]
    scene["nodes"] = [transform_group(document, roots + corrected_roots, "校园平面校准", [scale, 1, scale], [0, 0, 0])]
    result = helpers.write_glb(document, binary)
    if helpers.read_glb(result)[1] != binary:
        raise ValueError("Mesh binary changed during coordinate calibration")
    if stats is not None:
        stats.update(bytes=len(result), size_mb=round(len(result) / 1048576, 3),
                     size_mb_decimal=round(len(result) / 1000000, 3), sha256=sha256(result).hexdigest())
    return result, stats


def coordinates(scale, correction=None):
    (sx, _, sz), (dx, dy, dz), yaw = (
        local_transform(correction) if correction else ([1, 1, 1], [0, 0, 0], 0)
    )
    cosine, sine = cos(yaw), sin(yaw)

    def point(value):
        x, y, z = value
        new_x = (cosine * x * sx + sine * z * sz + dx) * scale
        new_z = (-sine * x * sx + cosine * z * sz + dz) * scale
        return [round(new_x, 5), round(y + dy, 5) if dy else y, round(new_z, 5)]

    return point


def blender_point(value, point):
    x, z, y = value
    x, y, z = point([x, y, -z])
    return [x, -z, y]


def transform_metadata(data, config, scale, counts):
    global_point = coordinates(scale)
    corrections = {item["landmark"]: item for item in config["corrections"] if "landmark" in item}
    removed_landmarks = set(config["remove_landmarks"])
    data["landmarks"] = [item for item in data["landmarks"] if item["id"] not in removed_landmarks]
    data["landmarks"].extend(config["new_landmarks"])

    def fields(record, keys, point):
        for key in keys:
            if key in record:
                record[key] = point(record[key])

    def ray_origin(record, point):
        if "ground_raycast" in record:
            fields(record["ground_raycast"], ("ray_origin_blender",), lambda v: blender_point(v, point))

    for key in ("landmarks", "tour_keyframes", "spawn_point"):
        items = [data[key]] if key == "spawn_point" else data[key]
        for item in items:
            correction = corrections.get(item.get("id"))
            point = coordinates(scale, correction)
            points = ("position", "target", "look_at", "camera_pos", "camera_target", "walk_pos")
            fields(item, points, point)
            fields(item, ("blender_" + name for name in points), lambda v: blender_point(v, point))
            ray_origin(item, point)

            if correction:
                # The old ray hit and sightline belonged to the previous location.
                item.pop("verification", None)
            elif "verification" in item:
                ray_origin(item["verification"], point)

            survey = item.get("survey", {})
            if correction and "anchor_xy" in correction:
                survey["projected_xy"] = correction["anchor_xy"]
            if "projected_xy" in survey:
                x, y = survey["projected_xy"]
                survey["projected_xy"] = [round(x * scale, 5), round(y * scale, 5)]
                survey["offset_m"] = round(hypot(
                    item["position"][0] - x * scale, item["position"][2] + y * scale,
                ), 3)
            if "shore_clearance_m" in survey:
                for name, gap in survey["shore_clearance_m"].items():
                    survey["shore_clearance_m"][name] = round(gap * scale, 3)

            entrance = item.get("entrance", {})
            fields(entrance, ("position", "bridge_approach"), point)
            if "lobby" in item:
                lobby = item["lobby"]
                lobby["cross_gallery"] = [point(v) for v in lobby["cross_gallery"]]
                lobby["clear_width_m"] = round(lobby["clear_width_m"] * scale, 3)

            stairs = item.get("stair_route", {})
            fields(stairs, ("position", "start", "end"), point)
            for name in ("route", "entries", "exits"):
                if name in stairs:
                    stairs[name] = [point(v) for v in stairs[name]]
            for name in ("routes", "level_crossing"):
                if name in stairs:
                    stairs[name] = [[point(v) for v in route] for route in stairs[name]]
            if "door_alignment" in stairs:
                for name, segments in stairs["door_alignment"].items():
                    stairs["door_alignment"][name] = [[point(v) for v in segment] for segment in segments]
            for dimension in ("run_m", "tread_depth_m", "right_lane_width_m", "width_m", "handrail_clear_width_m"):
                if dimension in stairs:
                    stairs[dimension] = round(stairs[dimension] * scale, 3)
            if "slope_route" in item:
                slope = item["slope_route"]
                slope["route"] = [point(v) for v in slope["route"]]
                slope["door"] = point(slope["door"])
                for dimension in ("run_m", "width_m"):
                    slope[dimension] = round(slope[dimension] * scale, 3)
                slope["max_grade_percent"] = round(slope["max_grade_percent"] / scale, 3)

    # Recompute pitch from the transformed sightline, preserving the gate as origin.
    spawn = data["spawn_point"]
    forward = [to - origin for to, origin in zip(spawn["target"], spawn["position"])]
    spawn["forward"] = [round(v / hypot(*forward), 5) for v in forward]
    spawn["facing_note"] = "沿中轴正对宋庆龄题字校门牌坊与逸仙堂。"
    bounds = data["world_bounds"]
    fields(bounds, ("min", "max", "center", "size"), global_point)
    fields(bounds, ("blender_min", "blender_max"), lambda v: blender_point(v, global_point))
    bounds["campus_outline"] = [[round(x * scale, 5), round(z * scale, 5)] for x, z in bounds["campus_outline"]]
    data["horizontal_scale"] = scale
    data["local_revision"]["orienteering_calibration"] = {
        "source": config["source"],
        "printed_scale_m": config["printed_scale_m"],
        "printed_scale_px": config["printed_scale_px"],
        "horizontal_scale": scale,
        "previous_map_to_scene_scale": data["map31_web_update"]["scale"],
        "current_map_to_scene_scale": round(data["map31_web_update"]["scale"] * scale, 6),
        "corrections": counts,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source_assets", type=Path)
    parser.add_argument("output_assets", type=Path)
    parser.add_argument("--config", default=DATA, type=Path)
    args = parser.parse_args()
    config = load_json(args.config)
    scale = config["horizontal_scale"]
    data = load_json(args.source_assets / "landmarks.json")
    if "horizontal_scale" in data or not 0.9 < scale < 1.2:
        raise ValueError("Expected an uncalibrated campus and a valid horizontal scale")
    export = load_script("align-lake-north")
    helpers = export.read_helpers()
    statistics = export.statistics
    modern = (args.source_assets / "zones" / "zone_02_campus_modern.glb").read_bytes()
    replace_track = load_script("replace-track-collider").replace_track_collider
    counts = {item["name"]: 0 for item in config["corrections"]}
    counts["removed"] = 0
    args.output_assets.mkdir(parents=True, exist_ok=False)
    for directory, names in ASSETS.items():
        target = args.output_assets / directory
        target.mkdir()
        for name in names:
            source = modern if name == "zone_02_campus_modern.glb" else (args.source_assets / directory / name).read_bytes()
            if name == "campus_collider.glb":
                source = replace_track(modern, source, helpers)
            result, stats = correct_scene(
                source, helpers, statistics, data["export_stats"].get(name), config, scale, counts,
            )
            with (target / name).open("xb") as file:
                file.write(result)
            if stats is not None:
                data["export_stats"][name] = stats
            print(f"{directory}/{name}: {len(result)} bytes")
    if any(not count for name, count in counts.items() if name != "removed"):
        raise ValueError(f"Unmatched correction in the source export: {counts}")
    transform_metadata(data, config, scale, counts)
    save_json(args.output_assets / "landmarks.json", data)
    contours = load_json(args.source_assets / "terrain_contours.json")
    for contour in contours["contours"]:
        contour["points"] = [[round(x * scale, 4), round(z * scale, 4)] for x, z in contour["points"]]
    save_json(args.output_assets / "terrain_contours.json", contours, compact=True)
    print(f"Horizontal scale {scale}; local nodes {counts}")


if __name__ == "__main__":
    main()
