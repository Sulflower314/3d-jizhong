"""Authoritative single-layer campus elevation model for N1.

Pure Python (standard library only); importable both inside Blender and in a
regular CPython interpreter. Reads ``data/campus_coords.json`` as its spatial
reference and exposes :func:`get_elevation` plus grid/profile exporters.

Coordinate convention: X east, Y north along the central axis, Z up, metres.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CAMPUS_COORDS_PATH = PROJECT_ROOT / "data" / "campus_coords.json"

# Authoritative XY domain of the N1 terrain master. Mesh extends 15 m south of
# Y=-35 as a flat Z=0 riverbank apron so the bridge south abutment is embedded.
X_MIN, X_MAX = -220.0, 220.0
Y_MIN, Y_MAX = -35.0, 220.0
MESH_Y_MIN = -50.0

# Lanxi river valley and bridge constants.
VALLEY_Y_MIN, VALLEY_Y_MAX = -35.0, -8.0
VALLEY_Y_CENTER = 0.5 * (VALLEY_Y_MIN + VALLEY_Y_MAX)  # -21.5 m
VALLEY_HALF_SPAN = 0.5 * (VALLEY_Y_MAX - VALLEY_Y_MIN)  # 13.5 m
RIVERBED_MIN_Z = -1.8
WATER_Z = -0.6
BRIDGE_HALF_WIDTH = 6.0
BRIDGE_ARCH_RISE = 0.65

GATE_Y_MIN, GATE_Y_MAX = -8.0, 8.0

# Stair segments: (y_start, y_end, z_start, z_end, step_count).
STAIR_SEGMENTS: Tuple[Tuple[float, float, float, float, int], ...] = (
    (8.0, 13.0, 0.0, 2.0, 12),
    (46.0, 56.0, 2.0, 5.5, 21),
    (88.0, 98.0, 5.5, 10.0, 27),
)

# Mesh riser horizontal lip (2 cm) keeps grid quads non-degenerate where outer
# flat zones flatten a step; analytical get_elevation uses exact risers (0.0).
MESH_RISER_RUN_M = 0.02

MOUNTAIN_Y_MIN, MOUNTAIN_Y_MAX = 132.0, 220.0
MOUNTAIN_Z_START, MOUNTAIN_Z_END = 10.0, 48.0


def load_campus_coords() -> dict:
    """Load the N0 spatial coordinate reference JSON."""
    with CAMPUS_COORDS_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


_CAMPUS = load_campus_coords()
MAX_STEP_RISER_M = float(_CAMPUS.get("max_step_riser_m", 0.17))


def _validate_reference() -> None:
    terraces = {t["id"]: t for t in _CAMPUS.get("terraces", [])}
    for seg, expected_id in zip(
        STAIR_SEGMENTS[1:],
        ("mid_transition_grand_stair", "hexagonal_stele_double_stair"),
    ):
        t = terraces[expected_id]
        assert list(t["y_range"]) == [seg[0], seg[1]], (expected_id, t["y_range"])
        assert t["step_count"] == seg[4], expected_id
        assert abs(t["z_start"] - seg[2]) < 1e-9
        assert abs(t["z_end"] - seg[3]) < 1e-9
        assert (seg[3] - seg[2]) / seg[4] <= MAX_STEP_RISER_M + 1e-12
    # Zone XY metadata sanity check from campus_coords.json.
    assert len(_CAMPUS.get("zones", [])) == 5


_validate_reference()


def _smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def valley_ground_z(y: float) -> float:
    """Lanxi valley riverbed elevation across Y in [-35, -8], banks at 0.0 m."""
    if y <= VALLEY_Y_MIN or y >= VALLEY_Y_MAX:
        return 0.0
    u = (y - VALLEY_Y_CENTER) / VALLEY_HALF_SPAN
    return RIVERBED_MIN_Z * (1.0 - u * u)


def bridge_deck_z(y: float) -> float:
    """Smooth masonry bridge arch 0.0 -> +0.65 -> 0.0 over Y in [-35, -8]."""
    if y <= VALLEY_Y_MIN or y >= VALLEY_Y_MAX:
        return 0.0
    u = (y - VALLEY_Y_CENTER) / VALLEY_HALF_SPAN
    c = math.cos(0.5 * math.pi * u)
    return BRIDGE_ARCH_RISE * c * c


def bridge_soffit_z(y: float) -> float:
    """Underside of the bridge arch ring; ends reach -3.2 m into the banks."""
    u = (y - VALLEY_Y_CENTER) / VALLEY_HALF_SPAN
    thickness = 0.60 + 2.60 * u * u
    return bridge_deck_z(y) - thickness


def stair_elevation(
    y: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    n: int,
    riser_run: float = 0.0,
) -> float:
    """Exact N-riser stair height.

    With ``riser_run == 0`` risers are vertical steps at ``y0 + k * tread``
    (height ``z0 + (k + 1) * riser`` on tread ``k``); the top landing ``z1`` is
    reached at ``y1`` and every single riser is ``(z1 - z0) / n <= 0.17`` m.
    """
    if y <= y0:
        return z0
    if y >= y1:
        return z1
    tread = (y1 - y0) / n
    riser = (z1 - z0) / n
    k = int(math.floor((y - y0) / tread))
    k = max(0, min(n - 1, k))
    if riser_run > 0.0:
        local = (y - y0) - k * tread
        if local < riser_run:
            s = local / riser_run
            s = s * s * (3.0 - 2.0 * s)
            return z0 + k * riser + riser * s
    return z1 if k == n - 1 else z0 + (k + 1) * riser


def mountain_z(x: float, y: float) -> float:
    """Shouping mountain smooth heightfield from 10 m (Y=132) to 48 m (Y=220)."""
    t = max(0.0, min(1.0, (y - MOUNTAIN_Y_MIN) / (MOUNTAIN_Y_MAX - MOUNTAIN_Y_MIN)))
    base = MOUNTAIN_Z_START + (MOUNTAIN_Z_END - MOUNTAIN_Z_START) * _smoothstep(t)
    # Smoothstart envelope is zero with zero slope at Y=132 (exact C1 join to the
    # Z=10 terrace) and stays active toward Y=220 so the summit ridge has natural
    # low-frequency lateral undulation around ~48 m rather than a ruler-flat line.
    env = _smoothstep(t / 0.28)
    dy = y - MOUNTAIN_Y_MIN
    undulation = (
        2.4 * math.sin(x / 25.0 + 0.4)
        + 1.6 * math.cos(x / 14.0 - dy / 30.0)
        + 1.2 * math.sin(dy / 24.0 + x / 35.0)
    )
    return base + env * undulation


def axis_profile_z(y: float, riser_run: float = 0.0, x: float = 0.0) -> float:
    """Central zone profile (used inside |X| <= 48, before lateral blending)."""
    if y < VALLEY_Y_MIN:
        return 0.0
    if y < VALLEY_Y_MAX:
        return valley_ground_z(y)
    for y0, y1, z0, z1, n in STAIR_SEGMENTS:
        if y0 <= y < y1:
            return stair_elevation(y, y0, y1, z0, z1, n, riser_run)
    if y < 8.0:
        return 0.0
    if y < 46.0:
        return 2.0
    if y < 88.0:
        return 5.5
    if y < 98.0:
        return 10.0
    if y < MOUNTAIN_Y_MIN:
        return 10.0
    return mountain_z(x, y)


def terrain_surface_z(x: float, y: float, central_override: float | None = None) -> float:
    """Terrain_Master top-surface elevation (river valley below the bridge).

    ``central_override`` supplies precomputed central profile height at an exact
    stair riser row so mesh risers are deterministic and shared-edge.
    """
    if y < VALLEY_Y_MIN:
        return 0.0
    if y < VALLEY_Y_MAX:
        return valley_ground_z(y)

    if central_override is not None and y < MOUNTAIN_Y_MIN:
        central = central_override
    elif y < MOUNTAIN_Y_MIN:
        central = axis_profile_z(y, 0.0, x)
    else:
        central = mountain_z(x, y)

    # Lateral connection to west sports pad (Z=2.0) and east modern platform
    # (Z=2.0, matching campus_coords modern building base_elevation_m).
    # Weight ramps smoothly from 0 at Y=8 to 1 by Y=18 so Y in [-8, 8] stays 0.0.
    w_y = _smoothstep((y - 8.0) / 10.0)
    if x < -48.0:
        wx = _smoothstep((x + 64.0) / 16.0)
        w = (1.0 - wx) * w_y
        if y <= 170.0:
            pad = 2.0
        else:
            pad = 2.0 + (central - 2.0) * _smoothstep((y - 170.0) / 30.0)
        return central * (1.0 - w) + pad * w
    if x > 48.0:
        wx = _smoothstep((x - 48.0) / 16.0)
        w = wx * w_y
        if y <= 132.0:
            pad = 2.0
        else:
            pad = 2.0 + (central - 2.0) * _smoothstep((y - 132.0) / 32.0)
        return central * (1.0 - w) + pad * w
    return central


def get_elevation(x: float, y: float) -> float:
    """Authoritative walkable elevation (m) at world coordinate (x, y).

    - Y in [-35, -8]: Lanxi valley profile; on the bridge axis |X| <= 6 returns
      the smooth stone arch deck (0.0 -> +0.65 -> 0.0 m).
    - Y in [-8, 8]: gate paifang level ground Z = 0.0 m.
    - Stair bands: 12 / 21 / 27 exact risers of 1/6 m (0.16667 m) each.
    - Terraces: Z = 2.0 / 5.5 / 10.0 m, west track pad Z = 2.0 m connected by
      gentle lateral ramps, east modern platform Z = 2.0 m.
    - Y in [132, 220]: continuous Shouping mountain 10.0 -> 48.0 m.
    """
    x = float(x)
    y = float(y)
    if VALLEY_Y_MIN <= y <= VALLEY_Y_MAX and abs(x) <= BRIDGE_HALF_WIDTH:
        return bridge_deck_z(y)
    return terrain_surface_z(x, y)


def build_mesh_y_rows(riser_run: float = MESH_RISER_RUN_M) -> List[Tuple[float, float | None]]:
    """Strictly increasing Y rows for Terrain_Master.

    Returns ``(y, central_z_override_or_None)``. Stair risers are represented by
    a bottom row and a top row separated by ``riser_run`` (2 cm) so every quad
    has positive area while each riser rise is an exact 1/6 m.
    """
    rows: List[Tuple[float, float | None]] = [(MESH_Y_MIN, 0.0)]

    def add_uniform(y0: float, y1: float, max_step: float, fn) -> None:
        if y1 - y0 <= 1e-9:
            return
        n = max(1, int(math.ceil((y1 - y0) / max_step - 1e-12)))
        for i in range(1, n + 1):
            y = y0 + (y1 - y0) * i / n
            rows.append((y, fn(y) if fn is not None else None))

    # Flat south bank apron (Z=0) embedding the bridge south abutment.
    add_uniform(MESH_Y_MIN, VALLEY_Y_MIN, 2.5, lambda _y: 0.0)
    # Valley cross-section (fine sampling for smooth riverbed and shoreline).
    add_uniform(VALLEY_Y_MIN, VALLEY_Y_MAX, 0.5, valley_ground_z)
    # Gate flat zone Y in [-8, 8].
    add_uniform(GATE_Y_MIN, GATE_Y_MAX, 2.0, lambda _y: 0.0)

    # Build piecewise in exact Y order.
    ordered_intervals: List[Tuple[str, float, float, float | None]] = []
    cursor = GATE_Y_MAX
    for s in STAIR_SEGMENTS:
        y0, y1 = s[0], s[1]
        # Flat segment from cursor to y0 (z_start of stair equals preceding terrace).
        z_flat = {8.0: 0.0, 46.0: 2.0, 88.0: 5.5}[y0]
        ordered_intervals.append(("flat", cursor, y0, z_flat))
        ordered_intervals.append(("stair", y0, y1, None))
        cursor = y1
    ordered_intervals.append(("flat", cursor, MOUNTAIN_Y_MIN, 10.0))
    ordered_intervals.append(("mountain", MOUNTAIN_Y_MIN, Y_MAX, None))

    for kind, a, b, z_val in ordered_intervals:
        if kind == "flat":
            add_uniform(a, b, 2.0, lambda _y, z=z_val: z)
        elif kind == "stair":
            y0, y1 = a, b
            z0, z1, n = {(8.0, 13.0): (0.0, 2.0, 12), (46.0, 56.0): (2.0, 5.5, 21), (88.0, 98.0): (5.5, 10.0, 27)}[(y0, y1)]
            tread = (y1 - y0) / n
            riser = (z1 - z0) / n
            for k in range(n):
                yk = y0 + k * tread
                yk_top = yk + riser_run
                zl = z0 + k * riser
                zu = z1 if k == n - 1 else z0 + (k + 1) * riser
                if rows[-1][0] < yk - 1e-9:
                    rows.append((yk, zl))
                rows.append((yk_top, zu))
            rows.append((y1, z1))
        else:
            add_uniform(a, b, 2.0, None)
    return rows


def build_mesh_x_cols() -> List[float]:
    """Strictly increasing X columns, denser across central terraces/ramps."""
    segments = [(-220.0, -64.0, 4.0), (-64.0, -48.0, 2.0), (-48.0, 48.0, 2.0), (48.0, 64.0, 2.0), (64.0, 220.0, 4.0)]
    xs: List[float] = [segments[0][0]]
    for a, b, step in segments:
        n = max(1, int(round((b - a) / step)))
        for i in range(1, n + 1):
            xs.append(a + (b - a) * i / n)
    return xs


def stair_report() -> List[Dict[str, object]]:
    out = []
    for y0, y1, z0, z1, n in STAIR_SEGMENTS:
        riser = (z1 - z0) / n
        out.append(
            {
                "y_range": [y0, y1],
                "z_range": [z0, z1],
                "step_count": n,
                "riser_m": riser,
                "tread_run_m": (y1 - y0) / n,
                "riser_le_max": riser <= MAX_STEP_RISER_M + 1e-12,
            }
        )
    return out


def validate_axis_profile(x: float = 0.0, y_start: float = -30.0, y_end: float = 130.0, step: float = 0.5) -> Dict[str, object]:
    """Validate X=0 profile continuity and individual stair risers.

    On non-stair intervals consecutive 0.5 m samples must differ by <= 0.17 m
    (smooth bridge arch, ramps, flat terraces). Stair segments are validated per
    individual riser (probing each riser face left/right) and for step count.
    """
    count = int(round((y_end - y_start) / step)) + 1
    ys = [round(y_start + i * step, 6) for i in range(count)]
    zs = [get_elevation(x, y) for y in ys]

    def in_stair(y: float) -> bool:
        return any(y0 <= y <= y1 for y0, y1, _, _, _ in STAIR_SEGMENTS)

    non_stair_max_delta = 0.0
    non_stair_failures = []
    for i in range(len(ys) - 1):
        y_mid = 0.5 * (ys[i] + ys[i + 1])
        if in_stair(ys[i]) and in_stair(ys[i + 1]) and in_stair(y_mid):
            continue
        dz = abs(zs[i + 1] - zs[i])
        if dz > non_stair_max_delta:
            non_stair_max_delta = dz
        if dz > MAX_STEP_RISER_M + 1e-9:
            non_stair_failures.append((ys[i], ys[i + 1], zs[i], zs[i + 1], dz))

    max_riser = 0.0
    riser_checks = []
    riser_failures = []
    for y0, y1, z0, z1, n in STAIR_SEGMENTS:
        t = (y1 - y0) / n
        r = (z1 - z0) / n
        if r > MAX_STEP_RISER_M + 1e-12:
            riser_failures.append(("riser_formula", y0, r))
        for k in range(n):
            yr = y0 + k * t
            z_lo = get_elevation(x, yr - 1e-5)
            z_hi = get_elevation(x, yr + 1e-5)
            measured = z_hi - z_lo
            max_riser = max(max_riser, measured)
            riser_checks.append((yr, measured))
            if abs(measured - r) > 1e-6 or measured > MAX_STEP_RISER_M + 1e-9:
                riser_failures.append((yr, measured, r))

    # Endpoint and landmark checks.
    landmarks = {
        "bridge_south_bank_m": get_elevation(x, -35.0),
        "river_center_off_bridge_m": get_elevation(20.0, VALLEY_Y_CENTER),
        "bridge_crest_m": get_elevation(0.0, VALLEY_Y_CENTER),
        "gate_flat_m": get_elevation(x, 0.0),
        "terrace_1_m": get_elevation(x, 30.0),
        "terrace_2_m": get_elevation(x, 70.0),
        "terrace_3_m": get_elevation(x, 120.0),
        "west_track_flat_m": get_elevation(-136.0, 81.0),
        "east_modern_pad_m": get_elevation(120.0, 40.0),
    }
    landmark_failures = []
    expected = {
        "bridge_south_bank_m": 0.0,
        "river_center_off_bridge_m": -1.8,
        "bridge_crest_m": 0.65,
        "gate_flat_m": 0.0,
        "terrace_1_m": 2.0,
        "terrace_2_m": 5.5,
        "terrace_3_m": 10.0,
        "west_track_flat_m": 2.0,
        "east_modern_pad_m": 2.0,
    }
    for k, v in expected.items():
        if abs(landmarks[k] - v) > 1e-6:
            landmark_failures.append((k, landmarks[k], v))

    ok = not non_stair_failures and not riser_failures and not landmark_failures
    return {
        "ok": ok,
        "x": x,
        "y_range": [y_start, y_end],
        "sample_step_m": step,
        "sample_count": len(zs),
        "non_stair_max_delta_m": non_stair_max_delta,
        "non_stair_failures": non_stair_failures,
        "max_measured_riser_m": max_riser,
        "riser_count_checked": len(riser_checks),
        "riser_failures": riser_failures,
        "landmarks": landmarks,
        "landmark_failures": landmark_failures,
    }


def export_elevation_grid(output_path: str | Path | None = None, step_m: float = 1.0) -> Path:
    """Export authoritative elevation grid with metadata and bounds checks.

    Default 1 m resolution hits every integer zone boundary exactly
    (-35, -8, 8, 13, 46, 56, 88, 98, 132, 220 m). Values are sampled from
    :func:`get_elevation` in row-major order (Y outer, X inner).
    """
    if output_path is None:
        output_path = PROJECT_ROOT / "data" / "elevation_grid.json"
    output_path = Path(output_path)
    nx = int(round((X_MAX - X_MIN) / step_m)) + 1
    ny = int(round((Y_MAX - Y_MIN) / step_m)) + 1
    xs = [round(X_MIN + i * step_m, 6) for i in range(nx)]
    ys = [round(Y_MIN + j * step_m, 6) for j in range(ny)]

    # Boundary assertions before sampling.
    assert abs(xs[0] - X_MIN) < 1e-9 and abs(xs[-1] - X_MAX) < 1e-9
    assert abs(ys[0] - Y_MIN) < 1e-9 and abs(ys[-1] - Y_MAX) < 1e-9
    for boundary_y in (VALLEY_Y_MIN, VALLEY_Y_MAX, 8.0, 13.0, 46.0, 56.0, 88.0, 98.0, 132.0, 220.0):
        assert any(abs(y - boundary_y) < 1e-9 for y in ys), f"boundary {boundary_y} missing from grid"

    rows: List[List[float]] = []
    z_min = float("inf")
    z_max = float("-inf")
    for y in ys:
        row = [round(get_elevation(x, y), 6) for x in xs]
        for z in row:
            if not math.isfinite(z):
                raise ValueError(f"Non-finite elevation at row y={y}")
            z_min = min(z_min, z)
            z_max = max(z_max, z)
        rows.append(row)

    bounds_ok = (-2.0 <= z_min <= -1.7) and (40.0 <= z_max <= 55.0)
    if not bounds_ok:
        raise ValueError(f"Elevation bounds out of expected envelope: [{z_min}, {z_max}]")

    payload = {
        "schema_version": "0.1.0",
        "source_coords_file": "data/campus_coords.json",
        "unit": "m",
        "coordinate_system": _CAMPUS["coordinate_system"],
        "step_m": step_m,
        "layout": "rows indexed by y_values ascending; each row indexed by x_values ascending (row-major, Y outer)",
        "x_range": [X_MIN, X_MAX],
        "y_range": [Y_MIN, Y_MAX],
        "nx": nx,
        "ny": ny,
        "x_values": xs,
        "y_values": ys,
        "z_min": z_min,
        "z_max": z_max,
        "water_level_m": WATER_Z,
        "bridge_half_width_m": BRIDGE_HALF_WIDTH,
        "max_step_riser_m": MAX_STEP_RISER_M,
        "stairs": stair_report(),
        "boundary_check": {
            "passed": True,
            "x_min_exact": xs[0] == X_MIN,
            "x_max_exact": xs[-1] == X_MAX,
            "y_min_exact": ys[0] == Y_MIN,
            "y_max_exact": ys[-1] == Y_MAX,
            "all_values_finite": True,
            "z_within_expected_envelope": bounds_ok,
            "z_min_m": z_min,
            "z_max_m": z_max,
        },
        "grid_z": rows,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    return output_path


if __name__ == "__main__":
    out = export_elevation_grid()
    print(json.dumps(validate_axis_profile(), ensure_ascii=False, indent=2))
    print("Wrote", out)
