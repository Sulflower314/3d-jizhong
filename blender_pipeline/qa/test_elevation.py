"""Pure-Python unit tests for authoritative elevation model and grid export."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from blender_pipeline.utils.elevation import (  # noqa: E402
    MAX_STEP_RISER_M,
    STAIR_SEGMENTS,
    bridge_deck_z,
    export_elevation_grid,
    get_elevation,
    validate_axis_profile,
)


class TestElevationModel(unittest.TestCase):
    def test_river_valley_and_bridge(self):
        self.assertAlmostEqual(get_elevation(30.0, -21.5), -1.8, places=6)
        self.assertAlmostEqual(get_elevation(0.0, -35.0), 0.0, places=6)
        self.assertAlmostEqual(get_elevation(0.0, -8.0), 0.0, places=6)
        self.assertAlmostEqual(get_elevation(0.0, -21.5), 0.65, places=6)
        # Symmetric smooth bridge arch on |X| <= 6.
        for dy in (0.5, 2.0, 5.0, 9.0):
            self.assertAlmostEqual(get_elevation(0.0, -21.5 - dy), get_elevation(0.0, -21.5 + dy), places=9)
        # Bridge profile smooth along 0.5 m sampling with no vertical discontinuity.
        ys = [-35.0 + 0.5 * i for i in range(55)]
        zs = [get_elevation(0.0, y) for y in ys]
        for a, b in zip(zs, zs[1:]):
            self.assertLessEqual(abs(b - a), 0.17)

    def test_gate_flat_all_x(self):
        for x in (-150.0, -20.0, 0.0, 20.0, 150.0):
            for y in (-8.0, -4.0, 0.0, 4.0, 8.0):
                self.assertAlmostEqual(get_elevation(x, y), 0.0, places=9)

    def test_stair_segments_and_risers(self):
        expected_riser = 1.0 / 6.0
        for y0, y1, z0, z1, n in STAIR_SEGMENTS:
            tread = (y1 - y0) / n
            riser = (z1 - z0) / n
            self.assertAlmostEqual(riser, expected_riser, places=12)
            self.assertLessEqual(riser, MAX_STEP_RISER_M)
            self.assertAlmostEqual(get_elevation(0.0, y0 - 0.01), z0, places=9)
            self.assertAlmostEqual(get_elevation(0.0, y1), z1, places=9)
            for k in range(n):
                yk = y0 + k * tread
                lo = get_elevation(0.0, yk - 1e-5)
                hi = get_elevation(0.0, yk + 1e-5)
                self.assertAlmostEqual(hi - lo, riser, places=9)

    def test_terraces_west_sports_and_east_modern(self):
        self.assertAlmostEqual(get_elevation(0.0, 20.0), 2.0, places=9)
        self.assertAlmostEqual(get_elevation(0.0, 70.0), 5.5, places=9)
        self.assertAlmostEqual(get_elevation(0.0, 110.0), 10.0, places=9)
        # Large flat west track field at Z=2.0 m.
        for x in (-185.0, -150.0, -120.0, -90.0):
            for y in (18.0, 20.0, 81.0, 120.0, 165.0):
                self.assertAlmostEqual(get_elevation(x, y), 2.0, places=6)
        # East modern platform matches reference building Z=2.0 m.
        for x, y in ((92.0, 30.0), (150.0, 30.0), (122.0, 82.0)):
            self.assertAlmostEqual(get_elevation(x, y), 2.0, places=6)

    def test_mountain_smooth_and_deterministic(self):
        self.assertAlmostEqual(get_elevation(0.0, 132.0), 10.0, places=9)
        self.assertAlmostEqual(get_elevation(0.0, 132.0), get_elevation(0.0, 132.0), places=15)
        heights = [get_elevation(0.0, 132.0 + i) for i in range(89)]
        self.assertGreater(max(heights), 40.0)
        for a, b in zip(heights, heights[1:]):
            self.assertLess(abs(b - a), 0.8)  # no spikes at 1 m sampling
        for a, b, c in zip(heights, heights[1:], heights[2:]):
            self.assertLess(abs(c - 2 * b + a), 0.08)  # smooth low-frequency slope

    def test_axis_profile_0p5m(self):
        report = validate_axis_profile(0.0, -30.0, 130.0, 0.5)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["sample_count"], 321)
        self.assertLessEqual(report["non_stair_max_delta_m"], 0.17)
        self.assertEqual(report["riser_count_checked"], 60)
        self.assertLessEqual(report["max_measured_riser_m"], 0.17 + 1e-9)

    def test_export_grid_to_temp_inside_project(self):
        (PROJECT_ROOT / ".tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT / ".tmp") as td:
            out = Path(td) / "grid_test.json"
            export_elevation_grid(out)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(data["boundary_check"]["passed"])
            self.assertEqual(len(data["grid_z"]), data["ny"])
            self.assertTrue(all(len(r) == data["nx"] for r in data["grid_z"]))
            self.assertTrue(math.isfinite(data["z_min"]))


if __name__ == "__main__":
    (PROJECT_ROOT / ".tmp").mkdir(exist_ok=True)
    unittest.main(verbosity=2)
