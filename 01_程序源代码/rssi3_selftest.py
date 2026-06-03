"""Offline RSSI4 pipeline self-test for rssi3_3d_monitor.py.

This script does not open Tkinter, serial ports, CSV files, or STM32 tools.
It exercises the parser, fusion_rssi locator, surface constraints, and a
minimal replay pipeline so failures can be assigned to a layer.
"""

from __future__ import annotations

import math
from pathlib import Path

import rssi3_3d_monitor as mon


RSSI4_LINES = [
    "RSSI4,ROUND=1,FIND=4,DUR=820,A1=-43,A2=-62,A3=-64,A4=-70,V1=1,V2=1,V3=1,V4=1,AGE1=0.0,AGE2=0.0,AGE3=0.0,AGE4=0.0,CONF1=100,CONF2=92,CONF3=88,CONF4=80,S1=GOOD,S2=GOOD,S3=GOOD,S4=GOOD",
    "RSSI4,ROUND=2,FIND=4,DUR=830,A1=-50,A2=-54,A3=-65,A4=-62,V1=1,V2=1,V3=1,V4=1,AGE1=0.0,AGE2=0.0,AGE3=0.0,AGE4=0.0,CONF1=95,CONF2=100,CONF3=82,CONF4=86,S1=GOOD,S2=GOOD,S3=GOOD,S4=GOOD",
    "RSSI4,ROUND=3,FIND=4,DUR=815,A1=-63,A2=-49,A3=-68,A4=-55,V1=1,V2=1,V3=1,V4=1,AGE1=0.0,AGE2=0.0,AGE3=0.0,AGE4=0.0,CONF1=86,CONF2=100,CONF3=78,CONF4=94,S1=GOOD,S2=GOOD,S3=WEAK,S4=GOOD",
    "RSSI4,ROUND=4,FIND=4,DUR=825,A1=-66,A2=-61,A3=-51,A4=-54,V1=1,V2=1,V3=1,V4=1,AGE1=0.0,AGE2=0.0,AGE3=0.0,AGE4=0.0,CONF1=80,CONF2=86,CONF3=100,CONF4=96,S1=WEAK,S2=GOOD,S3=GOOD,S4=GOOD",
    "RSSI4,ROUND=5,FIND=4,DUR=818,A1=-70,A2=-64,A3=-56,A4=-45,V1=1,V2=1,V3=1,V4=1,AGE1=0.0,AGE2=0.0,AGE3=0.0,AGE4=0.0,CONF1=76,CONF2=82,CONF3=94,CONF4=100,S1=WEAK,S2=GOOD,S3=GOOD,S4=GOOD",
]


def _base_config(area_type: str):
    if "自由" in area_type:
        anchors = [
            {"name": "A1", "mac": "6CE4A400C9A7", "x": 0, "y": 0, "z": 0, "enabled": True},
            {"name": "A2", "mac": "6CE4A400C9D1", "x": 80, "y": 0, "z": 0, "enabled": True},
            {"name": "A3", "mac": "18690AE10ACB", "x": 0, "y": 80, "z": 0, "enabled": True},
            {"name": "A4", "mac": "20A7165EBA5E", "x": 80, "y": 80, "z": 80, "enabled": True},
        ]
        return {
            "surface": {"model": "plane", "area_type": area_type},
            "wall": {"width_cm": 80, "height_cm": 80, "display_y_cm": 80},
            "anchors": anchors,
            "filter": {"position_ema_alpha": 0.35, "track_break_distance_cm": 180},
            "display": {"smoothing_level": "medium"},
            "knn": {"k": 3, "min_samples": 3},
            "defaults": {"algorithm": "fusion_rssi"},
        }
    anchors = [
        {"name": "A1", "mac": "6CE4A400C9A7", "x": 0, "y": 0, "z": 0, "enabled": True},
        {"name": "A2", "mac": "6CE4A400C9D1", "x": 80, "y": 0, "z": 0, "enabled": True},
        {"name": "A3", "mac": "18690AE10ACB", "x": 0, "y": 80, "z": 0, "enabled": True},
        {"name": "A4", "mac": "20A7165EBA5E", "x": 80, "y": 80, "z": 0, "enabled": True},
    ]
    return {
        "surface": {"model": "plane", "area_type": area_type},
        "wall": {"width_cm": 80, "height_cm": 80, "display_y_cm": 0},
        "anchors": anchors,
        "filter": {"position_ema_alpha": 0.35, "track_break_distance_cm": 180},
        "display": {"smoothing_level": "medium"},
        "knn": {"k": 3, "min_samples": 3},
        "defaults": {"algorithm": "fusion_rssi"},
    }


def _scene_profile():
    return {
        "scene_id": mon.scene_profile_id(
            area_type=mon.SURFACE_AREA_TYPE,
            width=80,
            height=80,
            grid_size=3,
            anchors=mon.enabled_anchors(),
        ),
        "anchor_layout_hash": mon.anchor_layout_hash(mon.enabled_anchors()),
    }


def _make_locator():
    anchors = mon.enabled_anchors()
    missing_csv = Path(__file__).with_name("__selftest_no_calibration_samples.csv")
    knn = mon.FingerprintKnnLocator(
        anchors,
        str(missing_csv),
        mon.WeightedCentroidLocator(anchors),
        k=3,
        min_samples=3,
        scene_profile_provider=_scene_profile,
    )
    return mon.FusionRssiLocator(
        anchors,
        str(missing_csv),
        knn,
        k=3,
        min_samples=3,
        scene_profile_provider=_scene_profile,
    )


def _finite_position(result):
    return all(
        math.isfinite(float(result[key]))
        for key in ("pos_x", "pos_y", "pos_z", "wall_x", "wall_z")
    )


def _apply_display_constraint(result):
    result = result.copy()
    wall_x = float(result.get("wall_x", result.get("pos_x", 0.0)))
    wall_z = float(result.get("wall_z", result.get("pos_z", 0.0)))
    if mon.is_ground_area(mon.SURFACE_AREA_TYPE):
        result["pos_x"] = wall_x
        result["pos_y"] = wall_z
        result["pos_z"] = 0.0
    elif mon.is_wall_area(mon.SURFACE_AREA_TYPE):
        result["pos_x"] = wall_x
        result["pos_y"] = mon.DEFAULT_Y
        result["pos_z"] = wall_z
    return result


class ReplayPipelineProbe:
    def __init__(self, locator):
        self.locator = locator
        self.frame_id = 0
        self.latest_position_frame_id = 0
        self.last_plotted_frame_id = 0
        self.track_points = 0
        self.positions = []
        self.rssi_vectors = []
        self.failures = []

    def feed_line(self, line):
        frame = mon.parse_rssi3_line(line)
        if frame is None:
            self.failures.append("parse_failed")
            return
        self.frame_id += 1
        for key in ("A1", "A2", "A3", "A4"):
            if mon.get_float(frame, key) is None:
                self.failures.append(f"missing_{key}")
        self.rssi_vectors.append(tuple(mon.get_float(frame, key) for key in ("A1", "A2", "A3", "A4")))
        result = self.locator.locate(frame)
        if not isinstance(result, dict):
            self.failures.append(f"locator_none_round_{frame.get('ROUND')}")
            return
        result = _apply_display_constraint(result)
        if not _finite_position(result):
            self.failures.append(f"non_finite_round_{frame.get('ROUND')}")
            return
        if mon.is_ground_area(mon.SURFACE_AREA_TYPE) and abs(float(result["pos_z"])) > 1e-6:
            self.failures.append(f"ground_z_not_zero_round_{frame.get('ROUND')}")
        if mon.is_free_space_area(mon.SURFACE_AREA_TYPE):
            # Free-space test should preserve a real 3D output path.
            if "fusion_surface_plane" in str(result.get("source", "")):
                self.failures.append(f"free_space_used_surface_branch_round_{frame.get('ROUND')}")
        self.latest_position_frame_id = self.frame_id
        self.last_plotted_frame_id = self.latest_position_frame_id
        self.track_points += 1
        self.positions.append((float(result["pos_x"]), float(result["pos_y"]), float(result["pos_z"])))

    def assert_progress(self):
        if self.frame_id != len(RSSI4_LINES):
            self.failures.append(f"frame_count_expected_{len(RSSI4_LINES)}_got_{self.frame_id}")
        if self.latest_position_frame_id != self.frame_id:
            self.failures.append("latest_position_frame_id_not_caught_up")
        if self.last_plotted_frame_id != self.latest_position_frame_id:
            self.failures.append("last_plotted_frame_id_not_caught_up")
        if self.track_points != self.frame_id:
            self.failures.append("track_points_not_growing")
        if len(set(self.rssi_vectors)) >= 4 and len({tuple(round(v, 2) for v in pos) for pos in self.positions}) <= 1:
            self.failures.append("locator_output_fixed_despite_rssi_change")


def run_case(name, area_type):
    mon.apply_config(_base_config(area_type))
    locator = _make_locator()
    probe = ReplayPipelineProbe(locator)
    for line in RSSI4_LINES:
        probe.feed_line(line)
    probe.assert_progress()
    return {
        "name": name,
        "area_type": mon.SURFACE_AREA_TYPE,
        "frames": probe.frame_id,
        "latest_position_frame_id": probe.latest_position_frame_id,
        "last_plotted_frame_id": probe.last_plotted_frame_id,
        "track_points": probe.track_points,
        "first_position": probe.positions[0] if probe.positions else None,
        "last_position": probe.positions[-1] if probe.positions else None,
        "failures": probe.failures,
    }


def main():
    cases = [
        run_case("ground", "平面地面实验"),
        run_case("free_space", "自由空间/实验区域"),
    ]
    ok = True
    print("RSSI3/RSSI4 offline self-test report")
    print("=" * 42)
    for case in cases:
        print(f"[{case['name']}] area={case['area_type']}")
        print(
            f"  frames={case['frames']} latest_position_frame_id={case['latest_position_frame_id']} "
            f"last_plotted_frame_id={case['last_plotted_frame_id']} track_points={case['track_points']}"
        )
        print(f"  first_position={case['first_position']}")
        print(f"  last_position={case['last_position']}")
        if case["failures"]:
            ok = False
            print("  FAIL:", "; ".join(case["failures"]))
        else:
            print("  PASS")
    if not ok:
        raise SystemExit(1)
    print("ALL SELF-TESTS PASSED")


if __name__ == "__main__":
    main()
