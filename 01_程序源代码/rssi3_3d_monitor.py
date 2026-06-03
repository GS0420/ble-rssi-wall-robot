import argparse
import copy
import csv
import hashlib
import json
import math
import os
import queue
import random
import sys
import threading
import time
import tkinter as tk
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

try:
    import matplotlib

    matplotlib.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "Arial Unicode MS",
        "DejaVu Sans",
    ]
    matplotlib.rcParams["axes.unicode_minus"] = False
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure

    MATPLOTLIB_AVAILABLE = True
except Exception as exc:
    matplotlib = None
    FigureCanvasTkAgg = None
    Figure = None
    MATPLOTLIB_AVAILABLE = False
    MATPLOTLIB_IMPORT_ERROR = exc
else:
    MATPLOTLIB_IMPORT_ERROR = None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AnchorConfig:
    name: str
    mac: str
    x: float
    z: float
    enabled: bool = True
    y: float = 0.0


ANCHORS = [
    AnchorConfig("A1", "6CE4A400C9A7", 0.0, 0.0, True, y=0.0),
    AnchorConfig("A2", "6CE4A400C9D1", 500.0, 0.0, True, y=0.0),
    AnchorConfig("A3", "18690AE10ACB", 250.0, 300.0, True, y=300.0),
    AnchorConfig("A4", "BA5E", 500.0, 300.0, False, y=300.0),
]

class AppMode:
    IDLE = "idle 未开始"
    CONFIG = "config 实验设置"
    REAL_READY = "real_ready 蓝牙定位待连接"
    REAL_RUNNING = "real_running 真实蓝牙定位中"
    CALIBRATION = "calibration 标定修正"
    DEMO_RUNNING = "demo_running 演示/回放中"
    DEBUG = "debug 开发者调试"
    REAL_POSITIONING = REAL_READY
    SCENE_SETUP = CONFIG
    DEMO_CENTER = DEMO_RUNNING


class DataSourceKind:
    NONE = "未选择"
    BLUETOOTH_SERIAL = "蓝牙连接"
    USB_DEBUG = "USB调试串口"
    REPLAY_REAL_LOG = "真实数据回放"
    SIMULATE_FAKE = "虚拟数据"

DEFAULT_CONFIG = {
    "surface": {
        "model": "plane",
        "area_type": "平面地面实验",
    },
    "wall": {"width_cm": 500, "height_cm": 300, "display_y_cm": 20},
    "anchors": [
        {"name": "A1", "mac": "6CE4A400C9A7", "x": 0, "y": 0, "z": 0, "enabled": True},
        {"name": "A2", "mac": "6CE4A400C9D1", "x": 500, "y": 0, "z": 0, "enabled": True},
        {"name": "A3", "mac": "18690AE10ACB", "x": 250, "y": 300, "z": 300, "enabled": True},
        {"name": "A4", "mac": "BA5E", "x": 500, "y": 300, "z": 300, "enabled": False},
    ],
    "filter": {"position_ema_alpha": 0.35, "track_break_distance_cm": 180},
    "display": {"smoothing_level": "medium"},
    "knn": {"k": 3, "min_samples": 3},
    "rssi_distance_model": {
        "mode": "per_anchor",
        "description": "Empirical/effective RSSI distance parameters fitted from local calibration samples; not physical 1m TX power.",
        "default": {
            "rssi_at_1m": -48.0,
            "path_loss_n": 2.2,
            "min_distance_cm": 10.0,
            "max_distance_cm": 500.0,
        },
        "anchors": {
            "A1": {"rssi_at_1m": -74.75, "path_loss_n": 1.97},
            "A2": {"rssi_at_1m": -75.02, "path_loss_n": 3.23},
            "A3": {"rssi_at_1m": -81.58, "path_loss_n": 2.82},
            "A4": {"rssi_at_1m": -75.91, "path_loss_n": 4.10},
        },
    },
    "defaults": {"source": "serial_usb", "algorithm": "fusion_rssi", "port": "COM6"},
}

DEMO_CONFIGS = {
    "plane": {
        "surface": {"model": "plane", "area_type": "平面地面实验"},
        "wall": {"width_cm": 520, "height_cm": 320, "display_y_cm": 0},
        "anchors": [
            {"name": "A1", "mac": "DEMO-A1-C9A7", "x": 0, "y": 0, "z": 0, "enabled": True},
            {"name": "A2", "mac": "DEMO-A2-C9D1", "x": 520, "y": 0, "z": 0, "enabled": True},
            {"name": "A3", "mac": "DEMO-A3-0ACB", "x": 260, "y": 320, "z": 320, "enabled": True},
            {"name": "A4", "mac": "", "x": 520, "y": 320, "z": 320, "enabled": False},
        ],
    },
    "wall": {
        "surface": {"model": "plane", "area_type": "垂直墙面实验"},
        "wall": {"width_cm": 520, "height_cm": 320, "display_y_cm": 20},
        "anchors": [
            {"name": "A1", "mac": "DEMO-A1-C9A7", "x": 0, "y": 20, "z": 0, "enabled": True},
            {"name": "A2", "mac": "DEMO-A2-C9D1", "x": 520, "y": 20, "z": 0, "enabled": True},
            {"name": "A3", "mac": "DEMO-A3-0ACB", "x": 260, "y": 20, "z": 320, "enabled": True},
            {"name": "A4", "mac": "", "x": 520, "y": 20, "z": 320, "enabled": False},
        ],
    },
    "free": {
        "surface": {"model": "plane", "area_type": "自由空间/实验区域"},
        "wall": {"width_cm": 520, "height_cm": 320, "display_y_cm": 120},
        "anchors": [
            {"name": "A1", "mac": "DEMO-A1-C9A7", "x": 0, "y": 0, "z": 0, "enabled": True},
            {"name": "A2", "mac": "DEMO-A2-C9D1", "x": 520, "y": 0, "z": 0, "enabled": True},
            {"name": "A3", "mac": "DEMO-A3-0ACB", "x": 0, "y": 120, "z": 0, "enabled": True},
            {"name": "A4", "mac": "DEMO-A4-SPARE", "x": 520, "y": 120, "z": 320, "enabled": True},
        ],
    },
}

DEFAULT_Y = 20.0
SURFACE_MODEL = "plane"
SURFACE_AREA_TYPE = "平面地面实验"
PLOT_INTERVAL_MS = 180
MAX_LOG_LINES = 200
MAX_TRACK_POINTS = 1000
SERIAL_PROTOCOL_TIMEOUT_S = 5.0
POSITION_EMA_ALPHA = 0.35
TRACK_BREAK_DISTANCE = 180.0
DISPLAY_SMOOTHING_LEVEL = "medium"
DISPLAY_SMOOTH_ALPHA = 0.28
DISPLAY_SPEED_LIMIT_CM = 55.0
FOLLOW_MARGIN_X = 180.0
FOLLOW_MARGIN_Z = 140.0
DEFAULT_ELEV = 25
DEFAULT_AZIM = -60
DEFAULT_CAMERA_ZOOM = 1.18
MIN_ELEV = -75
MAX_ELEV = 80
MIN_ZOOM_SCALE = 0.35
MAX_ZOOM_SCALE = 2.2
RIGHT_PANEL_PAD_X = 18
RIGHT_PANEL_PAD_Y = 10
RIGHT_PANEL_INNER_MARGIN = 44
RIGHT_PANEL_MIN_CONTENT_WIDTH = 280
RIGHT_PANEL_WRAP_SAFETY = 52
BASE_X_SPAN = 620.0
BASE_Y_SPAN = 180.0
BASE_Z_SPAN = 420.0
DEFAULT_VIEW_CENTER = [250.0, DEFAULT_Y, 150.0]
RSSI_DISTANCE_MODEL_CONFIG = copy.deepcopy(DEFAULT_CONFIG["rssi_distance_model"])

POSITION_CSV_FIELDS = [
    "time",
    "protocol",
    "round",
    "find",
    "dur",
    "A1",
    "A2",
    "A3",
    "A4",
    "V1",
    "V2",
    "V3",
    "V4",
    "CONF1",
    "CONF2",
    "CONF3",
    "CONF4",
    "S1",
    "S2",
    "S3",
    "S4",
    "wall_x",
    "wall_z",
    "pos_x",
    "pos_y",
    "pos_z",
    "quality",
    "status",
    "algorithm",
    "source",
    "raw_line",
]

CALIBRATION_CSV_FIELDS = [
    "timestamp",
    "sample_type",
    "batch_id",
    "point_index",
    "grid_size",
    "scene_id",
    "area_width_cm",
    "area_height_cm",
    "area_type",
    "anchor_layout_hash",
    "known_x_norm",
    "known_z_norm",
    "scene_note",
    "label",
    "known_wall_x",
    "known_wall_z",
    "round",
    "find",
    "dur",
    "a1",
    "a2",
    "a3",
    "a4",
    "v1",
    "v2",
    "v3",
    "v4",
    "age1",
    "age2",
    "age3",
    "age4",
    "conf1",
    "conf2",
    "conf3",
    "conf4",
    "s1",
    "s2",
    "s3",
    "s4",
    "mean_a1",
    "mean_a2",
    "mean_a3",
    "mean_a4",
    "std_a1",
    "std_a2",
    "std_a3",
    "std_a4",
    "miss_a1",
    "miss_a2",
    "miss_a3",
    "miss_a4",
    "valid_frames",
    "quality_hint",
    "true_x",
    "true_y",
    "true_z",
    "geo_x",
    "geo_y",
    "geo_z",
    "residual_dx",
    "residual_dy",
    "residual_dz",
    "dist_a1",
    "dist_a2",
    "dist_a3",
    "dist_a4",
    "a1_x",
    "a1_y",
    "a1_z",
    "a1_mac",
    "a1_enabled",
    "a2_x",
    "a2_y",
    "a2_z",
    "a2_mac",
    "a2_enabled",
    "a3_x",
    "a3_y",
    "a3_z",
    "a3_mac",
    "a3_enabled",
    "a4_x",
    "a4_y",
    "a4_z",
    "a4_mac",
    "a4_enabled",
    "residual_model_version",
    "residual_quality",
    "raw_line",
]

DISTANCE_CALIBRATION_CSV_FIELDS = [
    "batch_id",
    "batch_group_id",
    "timestamp",
    "target_anchor",
    "distance_cm",
    "target_frames",
    "max_seconds",
    "valid_frames",
    "total_rssi4_frames",
    "target_mean",
    "target_median",
    "target_trimmed_mean",
    "target_std",
    "target_min",
    "target_max",
    "quality_hint",
    "target_p10",
    "target_p25",
    "target_p75",
    "target_p90",
    "target_iqr",
    "target_mad",
    "weak_tail_count",
    "weak_tail_ratio",
    "strong_spike_count",
    "strong_spike_ratio",
    "dominant_bin_range",
    "dominant_bin_count",
    "dominant_bin_ratio",
    "representative_rssi",
    "representative_method",
    "distribution_hint",
    "a1_mean",
    "a1_median",
    "a1_std",
    "a1_min",
    "a1_max",
    "a1_count",
    "a2_mean",
    "a2_median",
    "a2_std",
    "a2_min",
    "a2_max",
    "a2_count",
    "a3_mean",
    "a3_median",
    "a3_std",
    "a3_min",
    "a3_max",
    "a3_count",
    "a4_mean",
    "a4_median",
    "a4_std",
    "a4_min",
    "a4_max",
    "a4_count",
]

DISTANCE_CALIBRATION_RAW_CSV_FIELDS = [
    "batch_id",
    "frame_index",
    "timestamp",
    "target_anchor",
    "distance_cm",
    "a1_rssi",
    "a2_rssi",
    "a3_rssi",
    "a4_rssi",
    "target_rssi",
]


# ---------------------------------------------------------------------------
# RSSI3 protocol helpers
# ---------------------------------------------------------------------------


def enabled_anchors():
    return [anchor for anchor in ANCHORS if anchor.enabled]


def short_hash(payload, length=10):
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:length].upper()


def safe_float_or_none(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def anchor_layout_hash(anchors=None):
    anchors = enabled_anchors() if anchors is None else [anchor for anchor in anchors if anchor.enabled]
    payload = [
        {
            "name": anchor.name,
            "mac": (anchor.mac or "").upper(),
            "x": round(float(anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)[0]), 3),
            "y": round(float(anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)[1]), 3),
            "z": round(float(anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)[2]), 3),
            "enabled": bool(anchor.enabled),
        }
        for anchor in sorted(anchors, key=lambda item: item.name)
    ]
    return "ANC_" + short_hash(payload)


def scene_profile_id(area_type=None, width=None, height=None, grid_size=None, anchors=None):
    payload = {
        "surface_model": SURFACE_MODEL,
        "area_type": str(SURFACE_AREA_TYPE if area_type is None else area_type),
        "width_cm": round(float(DEFAULT_VIEW_CENTER[0] * 2.0 if width is None else width), 3),
        "height_cm": round(float(DEFAULT_VIEW_CENTER[2] * 2.0 if height is None else height), 3),
        "anchor_layout_hash": anchor_layout_hash(anchors),
    }
    return "SCN_" + short_hash(payload)


SAMPLE_MATCH_POLICY = "same_surface_area_and_named_anchor_layout; grid_size_ignored"


def _sample_surface_kind(area_type):
    if is_ground_area(area_type):
        return "ground"
    if is_wall_area(area_type):
        return "wall"
    if is_free_space_area(area_type):
        return "free"
    return str(area_type or "").strip()


def _sample_row_anchor_layout_matches(row, anchors, area_type):
    """Match named anchors in the recorded physical coordinates; do not rotate/remap layouts."""
    compared = 0
    for anchor in anchors:
        idx = anchor_index(anchor.name)
        if idx is None:
            continue
        fields = (f"a{idx}_x", f"a{idx}_y", f"a{idx}_z")
        recorded = [safe_float_or_none(row.get(field)) for field in fields]
        if any(value is None for value in recorded):
            return None
        expected = anchor_xyz(anchor, area_type=area_type, display_y=DEFAULT_Y)
        if any(abs(float(got) - float(want)) > 0.5 for got, want in zip(recorded, expected)):
            return False
        recorded_mac = str(row.get(f"a{idx}_mac") or "").strip().upper()
        current_mac = str(anchor.mac or "").strip().upper()
        if recorded_mac and current_mac and recorded_mac != current_mac:
            return False
        recorded_enabled = str(row.get(f"a{idx}_enabled") or "").strip().lower()
        if recorded_enabled not in ("", "1", "true", "yes") and anchor.enabled:
            return False
        compared += 1
    return True if compared >= 2 else None


def calibration_sample_compatibility(row, profile, anchors, require_position=True):
    """Classify calibration compatibility independently of sampling grid density."""
    width = safe_float_or_none(profile.get("area_width_cm"))
    height = safe_float_or_none(profile.get("area_height_cm"))
    row_width = safe_float_or_none(row.get("area_width_cm"))
    row_height = safe_float_or_none(row.get("area_height_cm"))
    if width is not None and row_width is not None and abs(width - row_width) > 0.5:
        return "incompatible_layout", 0.0, "area_width_mismatch"
    if height is not None and row_height is not None and abs(height - row_height) > 0.5:
        return "incompatible_layout", 0.0, "area_height_mismatch"

    current_surface = _sample_surface_kind(profile.get("area_type"))
    row_surface = _sample_surface_kind(row.get("area_type"))
    if current_surface and row_surface and current_surface != row_surface:
        return "incompatible_layout", 0.0, "surface_type_mismatch"

    if require_position:
        x_value = safe_float_or_none(row.get("known_wall_x"))
        z_value = safe_float_or_none(row.get("known_wall_z"))
        if x_value is None or z_value is None:
            return "incompatible_layout", 0.0, "missing_sample_position"
        if width is not None and (x_value < -1.0 or x_value > width + 1.0):
            return "incompatible_layout", 0.0, "sample_position_out_of_area"
        if height is not None and (z_value < -1.0 or z_value > height + 1.0):
            return "incompatible_layout", 0.0, "sample_position_out_of_area"

    current_hash = str(profile.get("anchor_layout_hash") or "").strip()
    row_hash = str(row.get("anchor_layout_hash") or "").strip()
    snapshot_match = _sample_row_anchor_layout_matches(row, anchors, profile.get("area_type"))
    layout_compatible = bool(current_hash and row_hash and current_hash == row_hash)
    if snapshot_match is False:
        return "incompatible_layout", 0.0, "named_anchor_coordinate_mismatch"
    if not layout_compatible and snapshot_match is not True:
        return "incompatible_layout", 0.0, "anchor_layout_unverifiable_or_mismatch"

    current_scene = str(profile.get("scene_id") or "").strip()
    row_scene = str(row.get("scene_id") or "").strip()
    if not row_scene:
        return "legacy_compatible", 0.65, "legacy_layout_snapshot_compatible"
    if current_scene and row_scene == current_scene:
        return "exact_match", 1.0, "exact_scene_match"
    return "compatible_layout", 0.9, "same_layout_grid_size_or_scene_id_differs"


def normalized_anchor_enabled(name, mac, enabled):
    if str(name).upper() in ("A1", "A2", "A3") and str(mac).strip():
        return True
    if str(name).upper() == "A4" and not str(mac).strip():
        return False
    return bool(enabled)


def anchor_y_from_legacy(item, area_type=None, display_y=None):
    if "y" in item and item.get("y") not in (None, ""):
        value = safe_float_or_none(item.get("y"))
        if value is not None:
            return value
    surface_v = safe_float_or_none(item.get("z"))
    y_offset = DEFAULT_Y if display_y is None else display_y
    if is_ground_area(area_type):
        return 0.0 if surface_v is None else surface_v
    if is_wall_area(area_type):
        return y_offset
    if is_free_space_area(area_type):
        return y_offset
    return y_offset


def anchor_xyz(anchor, area_type=None, display_y=None):
    """Return the display/future-3D coordinates for an anchor.

    Existing locators still use anchor.x/anchor.z as 2D surface coordinates.
    New 3D-aware code should use this helper instead of duplicating mapping logic.
    """
    y_value = float(getattr(anchor, "y", DEFAULT_Y))
    if is_ground_area(area_type):
        return float(anchor.x), y_value, 0.0
    return float(anchor.x), y_value, float(anchor.z)


def anchor_config_to_xyz(anchor, area_type=None, display_y=None):
    return anchor_xyz(anchor, area_type=area_type, display_y=display_y)


def load_config(path):
    config_path = Path(path)
    if not config_path.is_absolute():
        config_path = Path(__file__).resolve().parent / config_path
    if not config_path.exists():
        return DEFAULT_CONFIG.copy(), config_path
    with config_path.open("r", encoding="utf-8") as fp:
        user_config = json.load(fp)
    config = DEFAULT_CONFIG.copy()
    for key, value in user_config.items():
        if isinstance(value, dict) and isinstance(config.get(key), dict):
            merged = config[key].copy()
            merged.update(value)
            config[key] = merged
        else:
            config[key] = value
    return config, config_path


def apply_config(config):
    global ANCHORS, DEFAULT_Y, POSITION_EMA_ALPHA, TRACK_BREAK_DISTANCE
    global BASE_X_SPAN, BASE_Z_SPAN, DEFAULT_VIEW_CENTER
    global DISPLAY_SMOOTHING_LEVEL, DISPLAY_SMOOTH_ALPHA, DISPLAY_SPEED_LIMIT_CM
    global SURFACE_MODEL, SURFACE_AREA_TYPE, RSSI_DISTANCE_MODEL_CONFIG

    surface = config.get("surface", {})
    model = str(surface.get("model", SURFACE_MODEL)).lower()
    SURFACE_MODEL = model if model in ("plane", "demo") else "plane"
    SURFACE_AREA_TYPE = str(surface.get("area_type", SURFACE_AREA_TYPE))

    wall = config.get("wall", {})
    DEFAULT_Y = float(wall.get("display_y_cm", DEFAULT_Y))
    width = float(wall.get("width_cm", 500))
    height = float(wall.get("height_cm", 300))

    anchors = []
    for item in config.get("anchors", DEFAULT_CONFIG["anchors"]):
        name = str(item.get("name", ""))
        mac = str(item.get("mac", "")).strip().upper()
        x = float(item.get("x", 0.0))
        z = float(item.get("z", 0.0))
        y = anchor_y_from_legacy(item, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
        surface_z = y if is_ground_area(SURFACE_AREA_TYPE) and "y" in item else z
        anchors.append(
            AnchorConfig(
                name,
                mac,
                x,
                surface_z,
                normalized_anchor_enabled(name, mac, item.get("enabled", True)),
                y=y,
            )
        )
    if anchors:
        ANCHORS = anchors

    BASE_X_SPAN = max(300.0, width + 120.0)
    BASE_Y_SPAN = max(180.0, DEFAULT_Y + 120.0)
    BASE_Z_SPAN = max(240.0, height + 120.0)
    DEFAULT_VIEW_CENTER = [width / 2.0, DEFAULT_Y, height / 2.0]

    filt = config.get("filter", {})
    POSITION_EMA_ALPHA = float(filt.get("position_ema_alpha", POSITION_EMA_ALPHA))
    TRACK_BREAK_DISTANCE = float(filt.get("track_break_distance_cm", TRACK_BREAK_DISTANCE))

    display = config.get("display", {})
    level = str(display.get("smoothing_level", DISPLAY_SMOOTHING_LEVEL)).lower()
    smoothing_profiles = {
        "low": (0.45, 90.0),
        "medium": (0.28, 55.0),
        "high": (0.16, 35.0),
    }
    DISPLAY_SMOOTHING_LEVEL = level if level in smoothing_profiles else "medium"
    DISPLAY_SMOOTH_ALPHA, DISPLAY_SPEED_LIMIT_CM = smoothing_profiles[DISPLAY_SMOOTHING_LEVEL]
    rssi_model = config.get("rssi_distance_model", DEFAULT_CONFIG.get("rssi_distance_model", {}))
    RSSI_DISTANCE_MODEL_CONFIG = rssi_model if isinstance(rssi_model, dict) else {}


def is_ground_area(area_type=None):
    text = str(SURFACE_AREA_TYPE if area_type is None else area_type).lower()
    return "ground" in text or "地面" in text or "鍦伴潰" in text or "骞抽潰" in text


def is_free_space_area(area_type=None):
    text = str(SURFACE_AREA_TYPE if area_type is None else area_type).lower()
    return "free" in text or "自由空间" in text or "鑷由" in text


def is_wall_area(area_type=None):
    text = str(SURFACE_AREA_TYPE if area_type is None else area_type).lower()
    return "wall" in text or "墙面" in text or "澧欓潰" in text


def logical_to_3d(
    u,
    v,
    w=0.0,
    scene_type=None,
    area_type=None,
    display_y=None,
):
    """Map experiment-surface coordinates to the single 3D display space."""
    model = SURFACE_MODEL if scene_type is None else scene_type
    y_offset = DEFAULT_Y if display_y is None else display_y
    if is_free_space_area(area_type):
        return u, y_offset, v
    if is_ground_area(area_type):
        return u, v, w
    return u, y_offset, v


def surface_to_pos3(wall_x, wall_z):
    return logical_to_3d(wall_x, wall_z)


def anchor_index(anchor_name):
    if not anchor_name.startswith("A"):
        return None
    try:
        return int(anchor_name[1:])
    except ValueError:
        return None


def anchor_display_name(anchor):
    idx = anchor_index(anchor.name) or anchor.name
    suffix = (anchor.mac or "").replace(":", "")[-4:] or "未配置"
    return f"信标{idx}（{anchor.name}）尾号{suffix}"


def anchor_short_label(anchor):
    suffix = (anchor.mac or "").replace(":", "")[-4:] or "----"
    return f"{anchor.name} {suffix}"


def parse_args():
    parser = argparse.ArgumentParser(
        description="BLE RSSI surface-constrained 3D localization and visualization platform."
    )
    mode = parser.add_mutually_exclusive_group(required=False)
    mode.add_argument("--port", help="USB/CH340 serial COM port, for example COM6.")
    mode.add_argument("--wireless-port", help="Future wireless serial COM port.")
    mode.add_argument("--replay", help="Replay CSV generated by RSSI3 tools.")
    mode.add_argument(
        "--simulate",
        action="store_true",
        help="Generate simulated RSSI3 frames without hardware.",
    )
    mode.add_argument("--wireless", help="Reserved non-serial wireless endpoint.")
    parser.add_argument("--baudrate", type=int, default=115200)
    parser.add_argument("--config", default="rssi3_config.json")
    parser.add_argument("--csv", default="rssi3_position_log.csv")
    parser.add_argument("--calibration-csv", default="calibration_samples.csv")
    parser.add_argument("--replay-interval", type=float, default=0.45)
    parser.add_argument("--simulate-interval", type=float, default=0.8)
    parser.add_argument(
        "--simulate-path",
        choices=("rectangle", "line", "triangle", "circle", "space_loop", "random", "anchor_loss"),
        default="rectangle",
        help="Simulation trajectory used by --simulate.",
    )
    parser.add_argument(
        "--simulate-protocol",
        choices=("rssi3", "pos3"),
        default="rssi3",
        help="Generate RSSI3 or POS3 frames in simulation.",
    )
    parser.add_argument(
        "--locator",
        choices=(
            "weighted_centroid",
            "fingerprint_knn",
            "hybrid",
            "fusion_rssi",
            "geometric_rssi",
            "geometric_3d_rssi",
            "centroid",
            "fingerprint",
        ),
        default=None,
        help=(
            "weighted_centroid, fingerprint_knn, hybrid, fusion_rssi, geometric_rssi, or geometric_3d_rssi. "
            "centroid/fingerprint are compatibility aliases. Omit this option to use defaults.algorithm from config."
        ),
    )
    return parser.parse_args()


LOCATOR_CHOICES = {
    "weighted_centroid",
    "fingerprint_knn",
    "hybrid",
    "fusion_rssi",
    "geometric_rssi",
    "geometric_3d_rssi",
    "centroid",
    "fingerprint",
}


def resolve_default_locator(args, config):
    if getattr(args, "locator", None):
        args.locator_from = "command_line"
        return args.locator
    defaults = config.get("defaults", {}) if isinstance(config, dict) else {}
    configured = str(defaults.get("algorithm") or DEFAULT_CONFIG["defaults"]["algorithm"]).strip()
    if configured not in LOCATOR_CHOICES:
        configured = "fusion_rssi"
    args.locator_from = "config" if defaults.get("algorithm") else "built_in_default"
    return configured


def parse_protocol_line(line):
    if not line:
        return None
    line = line.strip()
    if line.startswith("RSSI3,"):
        protocol = "RSSI3"
    elif line.startswith("RSSI4,"):
        protocol = "RSSI4"
    elif line.startswith("POS3,"):
        protocol = "POS3"
    else:
        return None

    frame = {"RAW_LINE": line, "PROTOCOL": protocol}
    for part in line.split(",")[1:]:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        frame[key.strip().upper()] = value.strip()
    return frame


def parse_rssi3_line(line):
    return parse_protocol_line(line)


def is_rssi_protocol(protocol):
    return str(protocol or "").upper() in ("RSSI3", "RSSI4")


def is_rssi_frame(frame):
    return bool(frame) and is_rssi_protocol(frame.get("PROTOCOL"))


def get_int(frame, key, default=None):
    value = frame.get(key)
    if value is None or value == "MISS":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def get_float(frame, key, default=None):
    value = frame.get(key)
    if value is None or value == "MISS":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def anchor_snapshot(frame, anchor):
    idx = anchor_index(anchor.name)
    if idx is None:
        return {
            "rssi": None,
            "valid": 0,
            "age": None,
            "conf": 0,
            "state": "LOST",
        }
    return {
        "rssi": get_int(frame, f"A{idx}"),
        "valid": get_int(frame, f"V{idx}", 0),
        "age": get_float(frame, f"AGE{idx}"),
        "conf": get_int(frame, f"CONF{idx}", 0),
        "state": frame.get(f"S{idx}", "LOST"),
    }


def frame_from_columns(row):
    frame = {}
    protocol = (row.get("protocol") or row.get("PROTOCOL") or "RSSI3").upper()
    if protocol == "POS3":
        aliases = {
            "round": "ROUND",
            "x": "X",
            "pos_x": "X",
            "y": "Y",
            "pos_y": "Y",
            "z": "Z",
            "pos_z": "Z",
            "q": "Q",
            "quality": "Q",
            "s": "S",
            "status": "S",
            "src": "SRC",
            "source": "SRC",
        }
        for key, target in aliases.items():
            value = row.get(key) or row.get(key.upper())
            if value not in (None, ""):
                frame[target] = value
        if "X" in frame and "Z" in frame:
            parts = [f"{key}={value}" for key, value in frame.items()]
            frame["RAW_LINE"] = "POS3," + ",".join(parts)
            frame["PROTOCOL"] = "POS3"
            return frame
    for key in (
        "round",
        "find",
        "dur",
        "a1",
        "a2",
        "a3",
        "a4",
        "v1",
        "v2",
        "v3",
        "v4",
        "age1",
        "age2",
        "age3",
        "age4",
        "conf1",
        "conf2",
        "conf3",
        "conf4",
        "s1",
        "s2",
        "s3",
        "s4",
    ):
        value = row.get(key) or row.get(key.upper())
        if value not in (None, ""):
            frame[key.upper()] = value
    if "ROUND" not in frame:
        return None
    if not is_rssi_protocol(protocol):
        protocol = "RSSI3"
    frame["PROTOCOL"] = protocol
    parts = [f"{key}={value}" for key, value in frame.items()]
    frame["RAW_LINE"] = protocol + "," + ",".join(parts)
    return frame


# ---------------------------------------------------------------------------
# Data source layer
# ---------------------------------------------------------------------------


class BaseRssiSource(threading.Thread, ABC):
    def __init__(self, source_name, out_queue, stop_event, log_queue, done_queue, source_id=0):
        super().__init__(daemon=True)
        self.source_name = source_name
        self.source_id = source_id
        self.out_queue = out_queue
        self.stop_event = stop_event
        self.log_queue = log_queue
        self.done_queue = done_queue

    def emit_frame(self, frame):
        if frame:
            frame["SOURCE"] = self.source_name
            frame["SOURCE_ID"] = self.source_id
            self.out_queue.put(frame)

    def emit_log(self, message):
        self.log_queue.put(f"SOURCE_ID:{self.source_id}:{message}")

    def emit_done(self):
        self.done_queue.put((self.source_name, self.source_id))


class SerialSource(BaseRssiSource):
    def __init__(self, source_name, port, baudrate, out_queue, stop_event, log_queue, done_queue, source_id=0):
        super().__init__(source_name, out_queue, stop_event, log_queue, done_queue, source_id=source_id)
        self.port = port
        self.baudrate = baudrate

    def run(self):
        try:
            import serial
            from serial.tools import list_ports
        except ImportError:
            self.emit_log(
                "ERROR: pyserial is not installed. Install later with: python -m pip install pyserial"
            )
            self.emit_done()
            return

        try:
            ports = [port.device for port in list_ports.comports()]
            self.emit_log("AVAILABLE_COM_PORTS:" + (", ".join(ports) if ports else "none"))
            ser = None
            try:
                ser = serial.Serial(self.port, self.baudrate, timeout=1)
                opened_at = time.time()
                last_any = opened_at
                warned_no_data = False
                warned_no_protocol = False
                self.emit_log(f"Serial connected: {self.port} @ {self.baudrate}")
                self.emit_log(f"SERIAL_STATUS:OPEN:{self.port}")
                while not self.stop_event.is_set():
                    raw = ser.readline()
                    if not raw:
                        now = time.time()
                        if not warned_no_data and now - last_any >= SERIAL_PROTOCOL_TIMEOUT_S:
                            self.emit_log("SERIAL_STATUS:NO_DATA")
                            self.emit_log(
                                "串口已打开但 5 秒内没有收到任何数据：可能 COM 口选错、开发板未输出、程序未烧录、串口被占用，或需要按 RESET。"
                            )
                            warned_no_data = True
                        continue
                    last_any = time.time()
                    line = raw.decode("utf-8", errors="replace").strip()
                    warned_no_data = False
                    self.emit_log(f"SERIAL_RAW_SEEN:{line}")
                    frame = parse_rssi3_line(line)
                    if frame:
                        self.emit_frame(frame)
                        warned_no_protocol = True
                    else:
                        self.emit_log("SERIAL_STATUS:NON_PROTOCOL")
                        self.emit_log(f"RAW_SERIAL:{line}")
                        if not warned_no_protocol and time.time() - opened_at >= SERIAL_PROTOCOL_TIMEOUT_S:
                            self.emit_log(
                                "串口已有数据但 5 秒内没有 RSSI3/POS3：请检查 STM32 输出前缀、波特率和烧录程序。"
                            )
                            warned_no_protocol = True
            finally:
                if ser is not None and getattr(ser, "is_open", False):
                    ser.close()
                    self.emit_log(f"SERIAL_STATUS:CLOSE_OK:{self.port}")
        except Exception as exc:
            self.emit_log(f"SERIAL_STATUS:ERROR:{self.port}")
            self.emit_log(f"Serial source error: {exc}")
        finally:
            self.emit_log("SERIAL_STATUS:CLOSED")
            self.emit_done()


class ReplaySource(BaseRssiSource):
    def __init__(self, path, interval, out_queue, stop_event, log_queue, done_queue, source_id=0):
        super().__init__("replay", out_queue, stop_event, log_queue, done_queue, source_id=source_id)
        self.path = Path(path)
        self.interval = interval

    def run(self):
        if not self.path.exists():
            self.emit_log(
                f"Replay file not found: {self.path}. "
                "请先运行实时采集生成 rssi3_log.csv，或用 --replay 指定正确的 CSV 文件。"
            )
            self.emit_done()
            return

        self.emit_log(f"Replay started: {self.path}")
        try:
            with self.path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                for row in reader:
                    if self.stop_event.is_set():
                        break
                    raw_line = row.get("raw_line") or row.get("RAW_LINE") or ""
                    frame = parse_rssi3_line(raw_line) or frame_from_columns(row)
                    self.emit_frame(frame)
                    time.sleep(max(0.02, self.interval))
            self.emit_log("Replay finished.")
        except Exception as exc:
            self.emit_log(f"Replay source error: {exc}")
        finally:
            self.emit_done()


class SimulateSource(BaseRssiSource):
    def __init__(self, interval, path_mode, protocol, out_queue, stop_event, log_queue, done_queue, source_id=0):
        super().__init__("simulate", out_queue, stop_event, log_queue, done_queue, source_id=source_id)
        self.interval = interval
        self.path_mode = path_mode
        self.protocol = protocol.upper()

    def run(self):
        self.emit_log(f"Simulation source started, path={self.path_mode}, protocol={self.protocol}.")
        start = time.time()
        round_id = 1
        while not self.stop_event.is_set():
            t = time.time() - start
            x, z = self._path_point(t)
            frame = self._make_frame(round_id, x, z)
            self.emit_frame(frame)
            round_id += 1
            time.sleep(max(0.05, self.interval))
        self.emit_done()

    def _path_point(self, t):
        if self.path_mode == "line":
            phase = (t * 0.055) % 2.0
            u = phase if phase <= 1.0 else 2.0 - phase
            return 60.0 + 380.0 * u, 80.0 + 120.0 * math.sin(u * math.pi)

        if self.path_mode == "random":
            return (
                250.0 + 180.0 * math.sin(t * 0.18),
                150.0 + 105.0 * math.sin(t * 0.31 + 0.9),
            )

        if self.path_mode == "triangle":
            period = 36.0
            u = (t % period) / period
            points = [(80.0, 65.0), (420.0, 65.0), (250.0, 250.0)]
            seg = min(2, int(u * 3.0))
            local = u * 3.0 - seg
            x0, z0 = points[seg]
            x1, z1 = points[(seg + 1) % 3]
            return x0 + (x1 - x0) * local, z0 + (z1 - z0) * local

        if self.path_mode == "circle":
            return (
                250.0 + 155.0 * math.cos(t * 0.16),
                150.0 + 95.0 * math.sin(t * 0.16),
            )

        if self.path_mode == "space_loop":
            return (
                260.0 + 165.0 * math.cos(t * 0.15),
                160.0 + 105.0 * math.sin(t * 0.22),
            )

        # Rectangle-like demonstration path for defense/demo use.
        period = 44.0
        u = (t % period) / period
        points = [(70.0, 55.0), (430.0, 55.0), (430.0, 245.0), (70.0, 245.0)]
        seg = min(3, int(u * 4.0))
        local = u * 4.0 - seg
        x0, z0 = points[seg]
        x1, z1 = points[(seg + 1) % 4]
        return x0 + (x1 - x0) * local, z0 + (z1 - z0) * local

    @staticmethod
    def _rssi_from_anchor(x, z, anchor):
        distance = max(35.0, math.hypot(x - anchor.x, z - anchor.z))
        rssi = -42.0 - 22.0 * math.log10(distance / 100.0)
        rssi += random.uniform(-2.8, 2.8)
        return int(round(rssi))

    def _make_frame(self, round_id, x, z):
        if self.protocol == "POS3":
            quality = 86 + int(8 * math.sin(round_id * 0.13))
            status = "GOOD" if quality >= 80 else "WEAK"
            if self.path_mode == "space_loop":
                px = x
                py = 120.0 + 80.0 * math.sin(round_id * 0.11)
                pz = z
            else:
                px, py, pz = surface_to_pos3(x, z)
            return parse_protocol_line(
                "POS3,"
                f"ROUND={round_id},X={px:.1f},Y={py:.1f},Z={pz:.1f},"
                f"Q={quality},S={status},SRC=SIM"
            )

        parts = [
            f"ROUND={round_id}",
            "FIND=3",
            f"DUR={int(self.interval * 1000)}",
        ]
        for idx, anchor in enumerate(ANCHORS, start=1):
            if not anchor.enabled:
                parts.extend([f"A{idx}=MISS", f"V{idx}=0", f"AGE{idx}=99.9", f"CONF{idx}=0", f"S{idx}=LOST"])
                continue
            miss_rate = 0.035
            if self.path_mode == "anchor_loss" and anchor.name in ("A2", "A3"):
                miss_rate = 0.28 if (round_id // 8) % 2 == 0 else 0.08
            miss = random.random() < miss_rate
            if miss:
                parts.extend([f"A{idx}=MISS", f"V{idx}=0", f"AGE{idx}=6.0", f"CONF{idx}=30", f"S{idx}=WEAK"])
            else:
                rssi = self._rssi_from_anchor(x, z, anchor)
                parts.extend([f"A{idx}={rssi}", f"V{idx}=1", f"AGE{idx}=0.0", f"CONF{idx}=95", f"S{idx}=GOOD"])
        return parse_protocol_line("RSSI3," + ",".join(parts))


class WirelessSource(BaseRssiSource):
    """Reserved adapter for future BLE-serial, Wi-Fi socket, or second radio module."""

    def __init__(self, url, out_queue, stop_event, log_queue, done_queue, source_id=0):
        super().__init__("wireless", out_queue, stop_event, log_queue, done_queue, source_id=source_id)
        self.url = url

    def run(self):
        self.emit_log(
            f"WirelessSource is reserved. Future BLE-serial modules should appear as a COM port and can use SerialSource directly. Endpoint: {self.url}"
        )
        self.emit_done()


# ---------------------------------------------------------------------------
# Localization layer
# ---------------------------------------------------------------------------


class BaseLocator(ABC):
    @abstractmethod
    def reset(self):
        pass

    @abstractmethod
    def locate(self, frame):
        pass


def rssi_weight(rssi, conf, state, valid, age):
    if rssi is None or state == "LOST":
        return 0.0
    conf_factor = max(0.0, min(1.0, (conf or 0) / 100.0))
    if conf_factor <= 0.0:
        return 0.0

    state_factor = 1.0 if state == "GOOD" else 0.35 if state == "WEAK" else 0.0
    valid_factor = 1.0 if valid else 0.45
    age_factor = 1.0
    if age is not None:
        age_factor = max(0.08, min(1.0, math.exp(-age / 8.0)))

    # Relative-strength weighting. This is deliberately not sold as
    # a high-precision distance model.
    strength = 10.0 ** (rssi / 20.0)
    return strength * conf_factor * state_factor * valid_factor * age_factor


def _compute_weighted_centroid_stateless(
    rssi_values,
    anchors,
    confidences=None,
    states=None,
    valids=None,
    ages=None,
    area_width=None,
    area_height=None,
):
    weighted_x = 0.0
    weighted_z = 0.0
    total_weight = 0.0
    used = []
    quality_parts = []
    confidences = confidences or []
    states = states or []
    valids = valids or []
    ages = ages or []

    for idx, (anchor, rssi) in enumerate(zip(anchors, rssi_values)):
        if rssi is None:
            continue
        conf = confidences[idx] if idx < len(confidences) and confidences[idx] is not None else 100
        state = states[idx] if idx < len(states) and states[idx] else "GOOD"
        valid = valids[idx] if idx < len(valids) and valids[idx] is not None else True
        age = ages[idx] if idx < len(ages) else None
        weight = rssi_weight(rssi, conf, state, bool(valid), age)
        if weight <= 0.0:
            continue
        weighted_x += anchor.x * weight
        weighted_z += anchor.z * weight
        total_weight += weight
        used.append(anchor.name)
        state_factor = 1.0 if state == "GOOD" else 0.55
        valid_factor = 1.0 if valid else 0.65
        age_factor = 1.0 if age is None else max(0.1, min(1.0, math.exp(-age / 8.0)))
        quality_parts.append((float(conf) / 100.0) * state_factor * valid_factor * age_factor)

    if len(used) < 2 or total_weight <= 0.0:
        return None

    x = weighted_x / total_weight
    z = weighted_z / total_weight
    if area_width is not None:
        x = max(0.0, min(float(area_width), x))
    else:
        x = max(-80.0, min(580.0, x))
    if area_height is not None:
        z = max(0.0, min(float(area_height), z))
    else:
        z = max(-80.0, min(380.0, z))
    quality = int(round(100.0 * sum(quality_parts) / max(1, len(anchors))))
    quality = max(0, min(100, quality))
    return {
        "wall_x": x,
        "wall_z": z,
        "valid_count": len(used),
        "used_anchors": used,
        "quality": quality,
    }


def rssi_to_distance_cm(rssi, rssi_at_1m=-48.0, path_loss_n=2.2, min_distance_cm=10.0, max_distance_cm=500.0):
    """Convert RSSI to a rough distance estimate using a log-distance path-loss model."""
    try:
        rssi_value = float(rssi)
        rssi_ref = float(rssi_at_1m)
        path_loss = float(path_loss_n)
        min_cm = float(min_distance_cm)
        max_cm = float(max_distance_cm)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(rssi_value) and math.isfinite(rssi_ref) and math.isfinite(path_loss)):
        return None
    if path_loss <= 0.0:
        return None
    distance = 100.0 * (10.0 ** ((rssi_ref - rssi_value) / (10.0 * path_loss)))
    if not math.isfinite(distance):
        return None
    if max_cm < min_cm:
        min_cm, max_cm = max_cm, min_cm
    return max(min_cm, min(max_cm, distance))


def _model_float(value, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _anchor_model_candidates(anchor):
    candidates = []
    name = getattr(anchor, "name", "")
    mac = getattr(anchor, "mac", "")
    for value in (name, mac):
        text = str(value or "").strip().upper()
        if text:
            candidates.append(text)
            if len(text) >= 4:
                candidates.append(text[-4:])
    return candidates


def rssi_distance_model_for_anchor(
    anchor,
    default_rssi_at_1m=-48.0,
    default_path_loss_n=2.2,
    default_min_distance_cm=10.0,
    default_max_distance_cm=500.0,
):
    """Return the effective distance-model parameters for one anchor."""
    config = RSSI_DISTANCE_MODEL_CONFIG if isinstance(RSSI_DISTANCE_MODEL_CONFIG, dict) else {}
    default_cfg = config.get("default", {}) if isinstance(config.get("default", {}), dict) else {}
    model = {
        "rssi_at_1m": _model_float(default_cfg.get("rssi_at_1m"), default_rssi_at_1m),
        "path_loss_n": _model_float(default_cfg.get("path_loss_n"), default_path_loss_n),
        "min_distance_cm": _model_float(default_cfg.get("min_distance_cm"), default_min_distance_cm),
        "max_distance_cm": _model_float(default_cfg.get("max_distance_cm"), default_max_distance_cm),
        "source": "default",
    }
    anchors_cfg = config.get("anchors", {}) if isinstance(config.get("anchors", {}), dict) else {}
    for key in _anchor_model_candidates(anchor):
        item = anchors_cfg.get(key)
        if not isinstance(item, dict):
            continue
        model["rssi_at_1m"] = _model_float(item.get("rssi_at_1m"), model["rssi_at_1m"])
        model["path_loss_n"] = _model_float(item.get("path_loss_n"), model["path_loss_n"])
        model["min_distance_cm"] = _model_float(item.get("min_distance_cm"), model["min_distance_cm"])
        model["max_distance_cm"] = _model_float(item.get("max_distance_cm"), model["max_distance_cm"])
        model["source"] = "per_anchor"
        break
    return model


def rssi_to_distance_for_anchor(
    anchor,
    rssi,
    default_rssi_at_1m=-48.0,
    default_path_loss_n=2.2,
    min_distance_cm=10.0,
    max_distance_cm=500.0,
):
    model = rssi_distance_model_for_anchor(
        anchor,
        default_rssi_at_1m=default_rssi_at_1m,
        default_path_loss_n=default_path_loss_n,
        default_min_distance_cm=min_distance_cm,
        default_max_distance_cm=max_distance_cm,
    )
    distance = rssi_to_distance_cm(
        rssi,
        rssi_at_1m=model["rssi_at_1m"],
        path_loss_n=model["path_loss_n"],
        min_distance_cm=model["min_distance_cm"],
        max_distance_cm=model["max_distance_cm"],
    )
    return distance, model


def distance_model_mode_from_params(params):
    if not params:
        return "default"
    return "per_anchor" if any(item.get("source") == "per_anchor" for item in params.values()) else "default"


def format_distance_model_params(params):
    if not params:
        return "-"
    parts = []
    for name, item in params.items():
        try:
            parts.append(
                f"{name}:rssi@1m={float(item.get('rssi_at_1m')):.2f},n={float(item.get('path_loss_n')):.2f}"
            )
        except (TypeError, ValueError):
            parts.append(f"{name}:{item}")
    return "; ".join(parts)


def rssi_distance_conversion_diagnostic(rssi, distance, model):
    """Describe one RSSI-to-distance conversion without changing its result."""
    try:
        rssi_value = float(rssi)
        ref = float(model.get("rssi_at_1m"))
        path_loss = float(model.get("path_loss_n"))
        min_cm = float(model.get("min_distance_cm"))
        max_cm = float(model.get("max_distance_cm"))
        distance_value = float(distance)
        raw_distance = 100.0 * (10.0 ** ((ref - rssi_value) / (10.0 * path_loss)))
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"rssi": rssi, "distance_cm": distance, "conversion_status": "invalid"}
    clamp = "none"
    if raw_distance < min_cm:
        clamp = "min_distance_cm"
    elif raw_distance > max_cm:
        clamp = "max_distance_cm"
    return {
        "rssi": round(rssi_value, 2),
        "rssi_at_1m": round(ref, 2),
        "path_loss_n": round(path_loss, 3),
        "raw_distance_cm": round(raw_distance, 2),
        "distance_cm": round(distance_value, 2),
        "clamp": clamp,
        "model_source": model.get("source", "default"),
    }


def solve_geometric_rssi_2d(anchors, distances):
    """Solve a 2D multilateration estimate on wall_x/wall_z without scipy."""
    pairs = []
    for anchor, distance in zip(anchors, distances):
        try:
            d = float(distance)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(d) or d <= 0.0:
            continue
        pairs.append((anchor, d))
    if len(pairs) < 3:
        return None

    ref_anchor, ref_distance = pairs[0]
    x0 = float(ref_anchor.x)
    z0 = float(ref_anchor.z)
    d0 = float(ref_distance)
    rows = []
    values = []
    for anchor, distance in pairs[1:]:
        xi = float(anchor.x)
        zi = float(anchor.z)
        di = float(distance)
        ax = 2.0 * (xi - x0)
        az = 2.0 * (zi - z0)
        b = (d0 * d0) - (di * di) + (xi * xi - x0 * x0) + (zi * zi - z0 * z0)
        rows.append((ax, az))
        values.append(b)

    s_xx = sum(ax * ax for ax, _az in rows)
    s_xz = sum(ax * az for ax, az in rows)
    s_zz = sum(az * az for _ax, az in rows)
    s_xb = sum(ax * b for (ax, _az), b in zip(rows, values))
    s_zb = sum(az * b for (_ax, az), b in zip(rows, values))
    det = s_xx * s_zz - s_xz * s_xz
    if abs(det) < 1e-6:
        return None

    x = (s_xb * s_zz - s_zb * s_xz) / det
    z = (s_xx * s_zb - s_xz * s_xb) / det
    if not (math.isfinite(x) and math.isfinite(z)):
        return None

    anchor_xs = [float(anchor.x) for anchor, _distance in pairs]
    anchor_zs = [float(anchor.z) for anchor, _distance in pairs]
    max_distance = max(distance for _anchor, distance in pairs)
    span = max(max(anchor_xs) - min(anchor_xs), max(anchor_zs) - min(anchor_zs), 1.0)
    safety = max(500.0, span * 2.0, max_distance * 1.25)
    x = max(min(anchor_xs) - safety, min(max(anchor_xs) + safety, x))
    z = max(min(anchor_zs) - safety, min(max(anchor_zs) + safety, z))

    residuals = []
    for anchor, distance in pairs:
        predicted = math.hypot(x - float(anchor.x), z - float(anchor.z))
        residuals.append(predicted - distance)
    residual = math.sqrt(sum(value * value for value in residuals) / len(residuals))
    return {
        "wall_x": x,
        "wall_z": z,
        "residual_cm": residual,
        "valid_count": len(pairs),
        "used_anchors": [anchor.name for anchor, _distance in pairs],
    }


def solve_weighted_geometric_rssi_2d(anchors, distances, weights=None, iterations=18):
    """Solve surface RSSI geometry using range-weighted robust Gauss-Newton."""
    weight_map = weights or {}
    pairs = []
    for anchor, distance in zip(anchors, distances):
        try:
            d = float(distance)
            weight = float(weight_map.get(anchor.name, 1.0))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(d) or d <= 0.0 or not math.isfinite(weight) or weight <= 0.0:
            continue
        pairs.append((anchor, d, max(0.01, min(3.0, weight))))
    if len(pairs) < 3:
        return None

    seed_weights = [weight / max(20.0, distance) for _anchor, distance, weight in pairs]
    seed_total = sum(seed_weights)
    if seed_total <= 0.0:
        return None
    px = sum(float(anchor.x) * seed_weight for (anchor, _distance, _weight), seed_weight in zip(pairs, seed_weights)) / seed_total
    pz = sum(float(anchor.z) * seed_weight for (anchor, _distance, _weight), seed_weight in zip(pairs, seed_weights)) / seed_total

    anchor_xs = [float(anchor.x) for anchor, _distance, _weight in pairs]
    anchor_zs = [float(anchor.z) for anchor, _distance, _weight in pairs]
    max_distance = max(distance for _anchor, distance, _weight in pairs)
    span = max(max(anchor_xs) - min(anchor_xs), max(anchor_zs) - min(anchor_zs), 1.0)
    safety = max(500.0, span * 2.0, max_distance * 1.25)
    min_x, max_x = min(anchor_xs) - safety, max(anchor_xs) + safety
    min_z, max_z = min(anchor_zs) - safety, max(anchor_zs) + safety

    for _iteration in range(max(1, int(iterations))):
        n_xx = n_xz = n_zz = 0.0
        r_x = r_z = 0.0
        for anchor, distance, weight in pairs:
            dx = px - float(anchor.x)
            dz = pz - float(anchor.z)
            predicted = max(1e-6, math.hypot(dx, dz))
            residual = predicted - distance
            cutoff = max(25.0, distance * 0.32)
            huber = 1.0 if abs(residual) <= cutoff else cutoff / max(abs(residual), 1e-6)
            effective_weight = weight * huber
            jx = dx / predicted
            jz = dz / predicted
            n_xx += effective_weight * jx * jx
            n_xz += effective_weight * jx * jz
            n_zz += effective_weight * jz * jz
            r_x += effective_weight * jx * residual
            r_z += effective_weight * jz * residual
        damping = 0.06
        n_xx += damping
        n_zz += damping
        det = n_xx * n_zz - n_xz * n_xz
        if abs(det) < 1e-9:
            return None
        delta_x = (r_x * n_zz - r_z * n_xz) / det
        delta_z = (n_xx * r_z - n_xz * r_x) / det
        step = math.hypot(delta_x, delta_z)
        if not math.isfinite(step):
            return None
        if step > 120.0:
            scale = 120.0 / step
            delta_x *= scale
            delta_z *= scale
            step = 120.0
        px = max(min_x, min(max_x, px - delta_x))
        pz = max(min_z, min(max_z, pz - delta_z))
        if step < 0.03:
            break

    range_residuals = {}
    geometric_distances = {}
    residual_sq = 0.0
    weighted_sq = 0.0
    weight_total = 0.0
    for anchor, distance, weight in pairs:
        predicted = math.hypot(px - float(anchor.x), pz - float(anchor.z))
        residual = predicted - distance
        geometric_distances[anchor.name] = round(predicted, 2)
        range_residuals[anchor.name] = round(residual, 2)
        residual_sq += residual * residual
        weighted_sq += weight * residual * residual
        weight_total += weight
    residual = math.sqrt(residual_sq / len(pairs))
    weighted_residual = math.sqrt(weighted_sq / weight_total) if weight_total > 0.0 else residual
    return {
        "wall_x": px,
        "wall_z": pz,
        "residual_cm": weighted_residual,
        "residual_rms_unweighted_cm": residual,
        "valid_count": len(pairs),
        "used_anchors": [anchor.name for anchor, _distance, _weight in pairs],
        "geo_anchor_distances": geometric_distances,
        "geo_range_residuals": range_residuals,
        "geo_anchor_weights": {anchor.name: round(weight, 4) for anchor, _distance, weight in pairs},
    }


def _solve_3x3_linear(matrix, vector):
    rows = [
        [float(matrix[0][0]), float(matrix[0][1]), float(matrix[0][2]), float(vector[0])],
        [float(matrix[1][0]), float(matrix[1][1]), float(matrix[1][2]), float(vector[1])],
        [float(matrix[2][0]), float(matrix[2][1]), float(matrix[2][2]), float(vector[2])],
    ]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda row: abs(rows[row][col]))
        if abs(rows[pivot][col]) < 1e-9:
            return None
        if pivot != col:
            rows[col], rows[pivot] = rows[pivot], rows[col]
        divisor = rows[col][col]
        for idx in range(col, 4):
            rows[col][idx] /= divisor
        for row in range(3):
            if row == col:
                continue
            factor = rows[row][col]
            for idx in range(col, 4):
                rows[row][idx] -= factor * rows[col][idx]
    return rows[0][3], rows[1][3], rows[2][3]


def _weighted_centroid_3d(anchor_items):
    total = 0.0
    cx = cy = cz = 0.0
    used = []
    for item in anchor_items:
        anchor = item["anchor"]
        weight = float(item.get("weight", 1.0) or 1.0)
        if weight <= 0.0:
            continue
        x, y, z = item["xyz"]
        cx += x * weight
        cy += y * weight
        cz += z * weight
        total += weight
        used.append(anchor.name)
    if total <= 0.0:
        return None
    return {
        "pos_x": cx / total,
        "pos_y": cy / total,
        "pos_z": cz / total,
        "used_anchors": used,
    }


def solve_geometric_rssi_3d(anchor_items, iterations=14):
    """Estimate a 3D point from anchor xyz + RSSI-derived ranges without scipy."""
    items = []
    for item in anchor_items:
        distance = item.get("distance")
        try:
            d = float(distance)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(d) or d <= 0.0:
            continue
        x, y, z = item["xyz"]
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            continue
        clean = dict(item)
        clean["distance"] = d
        clean["xyz"] = (float(x), float(y), float(z))
        items.append(clean)
    if len(items) < 3:
        return None

    centroid = _weighted_centroid_3d(items)
    if centroid is None:
        return None
    px = float(centroid["pos_x"])
    py = float(centroid["pos_y"])
    pz = float(centroid["pos_z"])

    anchor_xs = [item["xyz"][0] for item in items]
    anchor_ys = [item["xyz"][1] for item in items]
    anchor_zs = [item["xyz"][2] for item in items]
    max_range = max(item["distance"] for item in items)
    span = max(
        max(anchor_xs) - min(anchor_xs),
        max(anchor_ys) - min(anchor_ys),
        max(anchor_zs) - min(anchor_zs),
        1.0,
    )
    safety = max(600.0, span * 2.5, max_range * 1.5)
    min_x, max_x = min(anchor_xs) - safety, max(anchor_xs) + safety
    min_y, max_y = min(anchor_ys) - safety, max(anchor_ys) + safety
    min_z, max_z = min(anchor_zs) - safety, max(anchor_zs) + safety

    failed = False
    for _ in range(max(1, int(iterations))):
        normal = [[0.0, 0.0, 0.0] for _row in range(3)]
        rhs = [0.0, 0.0, 0.0]
        for item in items:
            ax, ay, az = item["xyz"]
            dx = px - ax
            dy = py - ay
            dz = pz - az
            predicted = math.sqrt(dx * dx + dy * dy + dz * dz)
            if predicted < 1e-6:
                predicted = 1e-6
            residual = predicted - item["distance"]
            jacobian = (dx / predicted, dy / predicted, dz / predicted)
            weight = max(0.05, min(3.0, float(item.get("weight", 1.0) or 1.0)))
            for row in range(3):
                rhs[row] += weight * jacobian[row] * residual
                for col in range(3):
                    normal[row][col] += weight * jacobian[row] * jacobian[col]
        damping = 0.08
        for idx in range(3):
            normal[idx][idx] += damping
        delta = _solve_3x3_linear(normal, rhs)
        if delta is None:
            failed = True
            break
        step = math.sqrt(delta[0] * delta[0] + delta[1] * delta[1] + delta[2] * delta[2])
        if not math.isfinite(step):
            failed = True
            break
        if step > 150.0:
            scale = 150.0 / step
            delta = (delta[0] * scale, delta[1] * scale, delta[2] * scale)
            step = 150.0
        px -= delta[0]
        py -= delta[1]
        pz -= delta[2]
        px = max(min_x, min(max_x, px))
        py = max(min_y, min(max_y, py))
        pz = max(min_z, min(max_z, pz))
        if step < 0.05:
            break

    residual_parts = []
    geometric_distances = {}
    range_residuals = {}
    anchor_weights = {}
    weighted_total = 0.0
    weighted_sq = 0.0
    for item in items:
        ax, ay, az = item["xyz"]
        predicted = math.sqrt((px - ax) ** 2 + (py - ay) ** 2 + (pz - az) ** 2)
        residual = predicted - item["distance"]
        weight = max(0.05, min(3.0, float(item.get("weight", 1.0) or 1.0)))
        name = item["anchor"].name
        geometric_distances[name] = round(predicted, 2)
        range_residuals[name] = round(residual, 2)
        anchor_weights[name] = round(weight, 4)
        weighted_total += weight
        weighted_sq += weight * residual * residual
        residual_parts.append(residual)
    residual_cm = math.sqrt(weighted_sq / weighted_total) if weighted_total > 0.0 else None
    if residual_cm is None or not math.isfinite(residual_cm):
        failed = True
        residual_cm = 999.0

    return {
        "pos_x": px,
        "pos_y": py,
        "pos_z": pz,
        "residual_cm": residual_cm,
        "valid_count": len(items),
        "used_anchors": [item["anchor"].name for item in items],
        "solver_failed": failed,
        "centroid": centroid,
        "geo_3d_anchor_distances": geometric_distances,
        "geo_3d_range_residuals": range_residuals,
        "geo_3d_anchor_weights": anchor_weights,
    }


class WeightedCentroidLocator(BaseLocator):
    def __init__(self, anchors):
        self.anchors = anchors
        self.smoothed = None
        self.last_status = "waiting"

    def reset(self):
        self.smoothed = None
        self.last_status = "waiting"

    def locate(self, frame):
        weighted_x = 0.0
        weighted_z = 0.0
        total_weight = 0.0
        used = []
        quality_parts = []

        for anchor in self.anchors:
            snap = anchor_snapshot(frame, anchor)
            weight = rssi_weight(
                snap["rssi"],
                snap["conf"],
                snap["state"],
                snap["valid"] == 1,
                snap["age"],
            )
            if weight <= 0.0:
                continue

            weighted_x += anchor.x * weight
            weighted_z += anchor.z * weight
            total_weight += weight
            used.append(anchor.name)

            state_factor = 1.0 if snap["state"] == "GOOD" else 0.55
            valid_factor = 1.0 if snap["valid"] == 1 else 0.65
            age_factor = 1.0 if snap["age"] is None else max(0.1, min(1.0, math.exp(-snap["age"] / 8.0)))
            quality_parts.append((snap["conf"] / 100.0) * state_factor * valid_factor * age_factor)

        if len(used) < 2 or total_weight <= 0.0:
            self.last_status = "insufficient anchors"
            return None

        raw_x = weighted_x / total_weight
        raw_z = weighted_z / total_weight
        raw_x = max(-80.0, min(580.0, raw_x))
        raw_z = max(-80.0, min(380.0, raw_z))

        if self.smoothed is None:
            smooth_x, smooth_z = raw_x, raw_z
            track_break = False
        else:
            old_x, old_z = self.smoothed
            jump = math.hypot(raw_x - old_x, raw_z - old_z)
            alpha = POSITION_EMA_ALPHA
            track_break = False
            if jump > TRACK_BREAK_DISTANCE:
                alpha = 0.18
                track_break = True
            smooth_x = old_x * (1.0 - alpha) + raw_x * alpha
            smooth_z = old_z * (1.0 - alpha) + raw_z * alpha

        self.smoothed = (smooth_x, smooth_z)
        quality = int(round(100.0 * sum(quality_parts) / max(1, len(self.anchors))))
        quality = max(0, min(100, quality))

        if track_break:
            status = "jump smoothed"
        elif quality >= 65:
            status = "normal"
        elif quality >= 35:
            status = "weak localization"
        else:
            status = "low quality"
        self.last_status = status

        return {
            "wall_x": smooth_x,
            "wall_z": smooth_z,
            "pos_x": smooth_x,
            "pos_y": DEFAULT_Y,
            "pos_z": smooth_z,
            "quality": quality,
            "status": status,
            "track_break": track_break,
            "valid_count": len(used),
            "used_anchors": used,
            "algorithm": "weighted_centroid",
        }


class GeometricRssiLocator(BaseLocator):
    """RSSI distance-estimation + 2D multilateration locator for surface coordinates."""

    def __init__(
        self,
        anchors,
        rssi_at_1m=-48.0,
        path_loss_n=2.2,
        min_distance_cm=10.0,
        max_distance_cm=500.0,
    ):
        self.anchors = anchors
        self.rssi_at_1m = rssi_at_1m
        self.path_loss_n = path_loss_n
        self.min_distance_cm = min_distance_cm
        self.max_distance_cm = max_distance_cm
        self.fallback_locator = WeightedCentroidLocator(anchors)
        self.smoothed = None
        self.last_status = "geometric waiting"
        self.last_distances = {}
        self.last_distance_models = {}
        self.last_distance_conversion_details = {}
        self.last_anchor_frame_states = {}
        self.last_stale_anchor_warning = "-"
        self.last_solver_diagnostics = {}

    def reset(self):
        self.fallback_locator.reset()
        self.smoothed = None
        self.last_status = "geometric waiting"
        self.last_distances = {}
        self.last_distance_models = {}
        self.last_distance_conversion_details = {}
        self.last_anchor_frame_states = {}
        self.last_stale_anchor_warning = "-"
        self.last_solver_diagnostics = {}

    def _valid_anchor_distances(self, frame):
        used_anchors = []
        distances = []
        diagnostics = []
        distance_map = {}
        model_map = {}
        conversion_details = {}
        anchor_frame_states = {}
        for anchor in self.anchors:
            idx = anchor_index(anchor.name)
            if idx is None:
                continue
            rssi = get_float(frame, f"A{idx}")
            state = str(frame.get(f"S{idx}", "GOOD") or "GOOD").upper()
            valid = get_int(frame, f"V{idx}", 1)
            conf = get_int(frame, f"CONF{idx}", 100)
            age = get_float(frame, f"AGE{idx}")
            anchor_frame_states[anchor.name] = {
                "rssi": rssi,
                "age": age,
                "conf": conf,
                "state": state,
                "valid": valid,
            }
            if rssi is None:
                diagnostics.append(f"{anchor.name}: no RSSI")
                continue
            if state in ("LOST", "MISS"):
                diagnostics.append(f"{anchor.name}: {state}")
                continue
            if valid == 0 and conf <= 0:
                diagnostics.append(f"{anchor.name}: invalid")
                continue
            distance, model = rssi_to_distance_for_anchor(
                anchor,
                rssi,
                default_rssi_at_1m=self.rssi_at_1m,
                default_path_loss_n=self.path_loss_n,
                min_distance_cm=self.min_distance_cm,
                max_distance_cm=self.max_distance_cm,
            )
            if distance is None:
                diagnostics.append(f"{anchor.name}: invalid distance")
                continue
            used_anchors.append(anchor)
            distances.append(distance)
            distance_map[anchor.name] = round(float(distance), 2)
            model_map[anchor.name] = model
            conversion_details[anchor.name] = rssi_distance_conversion_diagnostic(rssi, distance, model)
        self.last_distances = distance_map
        self.last_distance_models = model_map
        self.last_distance_conversion_details = conversion_details
        self.last_anchor_frame_states = anchor_frame_states
        valid_ages = [
            (name, detail.get("age"))
            for name, detail in anchor_frame_states.items()
            if name in distance_map
            and isinstance(detail.get("age"), (int, float))
            and math.isfinite(float(detail.get("age")))
        ]
        self.last_stale_anchor_warning = "-"
        if len(valid_ages) >= 2:
            newest_name, newest_age = min(valid_ages, key=lambda item: float(item[1]))
            stale_name, stale_age = max(valid_ages, key=lambda item: float(item[1]))
            if float(stale_age) - float(newest_age) > 2.0 or float(stale_age) > 4.0:
                self.last_stale_anchor_warning = (
                    f"stale_anchor_may_distort_geometry:"
                    f"{stale_name}(AGE={float(stale_age):.1f}s) vs "
                    f"{newest_name}(AGE={float(newest_age):.1f}s)"
                )
        return used_anchors, distances, diagnostics

    def _solver_weights(self, frame, anchors, distances):
        nearest = min(float(distance) for distance in distances)
        reference_distance = max(30.0, nearest * 1.35)
        close_threshold = max(20.0, self.min_distance_cm * 2.0)
        weights = {}
        close_anchors = []
        for anchor, distance in zip(anchors, distances):
            distance = float(distance)
            idx = anchor_index(anchor.name)
            state = str(frame.get(f"S{idx}", "GOOD") or "GOOD").upper() if idx else "GOOD"
            valid = get_int(frame, f"V{idx}", 1) if idx else 1
            conf = get_int(frame, f"CONF{idx}", 100) if idx else 100
            state_factor = 1.0 if state == "GOOD" else 0.65
            valid_factor = 1.0 if valid != 0 else 0.55
            conf_factor = max(0.35, min(1.0, float(conf or 0) / 100.0))
            distance_factor = (reference_distance / max(reference_distance, distance)) ** 1.35
            weight = max(0.06, min(1.0, distance_factor * state_factor * valid_factor * conf_factor))
            if distance <= close_threshold:
                close_anchors.append(anchor.name)
                weight = max(weight, 2.6)
            weights[anchor.name] = round(weight, 4)
        return weights, close_anchors

    @staticmethod
    def _solution_residuals(solution, anchors, distances):
        if not isinstance(solution, dict):
            return {}
        try:
            px = float(solution["wall_x"])
            pz = float(solution["wall_z"])
        except (KeyError, TypeError, ValueError):
            return {}
        return {
            anchor.name: math.hypot(px - float(anchor.x), pz - float(anchor.z)) - float(distance)
            for anchor, distance in zip(anchors, distances)
        }

    @staticmethod
    def _pairwise_geometry_diagnostics(anchors, distances):
        checks = []
        contradictions = []
        for left_idx in range(len(anchors)):
            for right_idx in range(left_idx + 1, len(anchors)):
                left = anchors[left_idx]
                right = anchors[right_idx]
                left_distance = float(distances[left_idx])
                right_distance = float(distances[right_idx])
                spacing = math.hypot(float(left.x) - float(right.x), float(left.z) - float(right.z))
                difference = abs(left_distance - right_distance)
                distance_sum = left_distance + right_distance
                feasible = difference <= spacing + 1e-6 and spacing <= distance_sum + 1e-6
                reason = "-"
                if difference > spacing + 1e-6:
                    reason = "abs_distance_difference_exceeds_anchor_spacing"
                elif spacing > distance_sum + 1e-6:
                    reason = "anchor_spacing_exceeds_distance_sum"
                item = {
                    "pair": f"{left.name}-{right.name}",
                    "distance_i_cm": round(left_distance, 2),
                    "distance_j_cm": round(right_distance, 2),
                    "anchor_spacing_cm": round(spacing, 2),
                    "abs_distance_difference_cm": round(difference, 2),
                    "distance_sum_cm": round(distance_sum, 2),
                    "feasible": feasible,
                    "reason": reason,
                }
                checks.append(item)
                if not feasible:
                    relation = ">" if difference > spacing + 1e-6 else "<"
                    contradictions.append(
                        f"{left.name}-{right.name} impossible: "
                        f"|{left_distance:.1f}-{right_distance:.1f}|={difference:.1f} "
                        f"{relation} spacing={spacing:.1f}"
                    )
        return checks, contradictions

    @staticmethod
    def _close_anchor_geometry_conflicts(solution, anchors, distances):
        if not isinstance(solution, dict):
            return []
        try:
            px = float(solution["wall_x"])
            pz = float(solution["wall_z"])
        except (KeyError, TypeError, ValueError):
            return []
        conflicts = []
        for anchor, distance in zip(anchors, distances):
            estimate = float(distance)
            geometric = math.hypot(px - float(anchor.x), pz - float(anchor.z))
            if estimate < 30.0 and geometric > 60.0:
                conflicts.append(
                    f"{anchor.name}(estimated={estimate:.1f}cm, geometric={geometric:.1f}cm)"
                )
        return conflicts

    @staticmethod
    def _robust_solution_score(solution, close_anchors):
        if not isinstance(solution, dict):
            return float("inf")
        residuals = solution.get("geo_range_residuals") or {}
        close_error = max((abs(float(residuals.get(name, 0.0))) for name in close_anchors), default=0.0)
        return (
            float(solution.get("residual_cm", 999.0) or 999.0)
            + close_error * 2.4
            + float(solution.get("residual_rms_unweighted_cm", 999.0) or 999.0) * 0.08
        )

    def _solve_robust_surface_geometry(self, frame, anchors, distances):
        raw_solution = solve_geometric_rssi_2d(anchors, distances)
        base_weights, close_anchors = self._solver_weights(frame, anchors, distances)
        solution = solve_weighted_geometric_rssi_2d(anchors, distances, base_weights)
        if solution is None:
            return raw_solution

        solution["geo_solver_weight_mode"] = "weighted_by_distance"
        solution["geo_excluded_anchors"] = []
        solution["close_anchor_used"] = close_anchors
        solution["robust_geo_improved"] = False
        solution["robust_geo_reason"] = "distance_weighted_solution"
        if isinstance(raw_solution, dict):
            solution["raw_unweighted_geo"] = (
                round(float(raw_solution["wall_x"]), 2),
                round(float(raw_solution["wall_z"]), 2),
            )
            solution["raw_unweighted_residual_cm"] = raw_solution.get("residual_cm")
            raw_residuals = self._solution_residuals(raw_solution, anchors, distances)
        else:
            raw_residuals = {}

        residuals = solution.get("geo_range_residuals") or {}
        non_close = [name for name in residuals if name not in close_anchors]
        worst_anchor = max(non_close, key=lambda name: abs(float(residuals[name])), default=None)
        worst_error = abs(float(residuals.get(worst_anchor, 0.0))) if worst_anchor else 0.0
        raw_close_error = max((abs(float(raw_residuals.get(name, 0.0))) for name in close_anchors), default=0.0)
        close_error = max((abs(float(residuals.get(name, 0.0))) for name in close_anchors), default=0.0)
        should_retry = bool(close_anchors) and (
            raw_close_error > 50.0
            or close_error > 28.0
            or worst_error > max(45.0, float(solution.get("residual_cm", 0.0)) * 1.6)
        )
        if should_retry:
            retry_weights = dict(base_weights)
            excluded = []
            if worst_anchor is not None and worst_error > 35.0:
                retry_weights[worst_anchor] = max(0.01, retry_weights[worst_anchor] * 0.12)
                excluded.append(worst_anchor)
            for name in close_anchors:
                retry_weights[name] = max(3.0, retry_weights[name])
            retry = solve_weighted_geometric_rssi_2d(anchors, distances, retry_weights)
            if retry is not None and self._robust_solution_score(retry, close_anchors) < self._robust_solution_score(solution, close_anchors):
                retry["geo_solver_weight_mode"] = "robust_reweighted"
                retry["geo_excluded_anchors"] = excluded
                retry["close_anchor_used"] = close_anchors
                retry["robust_geo_improved"] = True
                retry["robust_geo_reason"] = (
                    "close_anchor_consistency_reweighted"
                    if close_anchors
                    else "large_residual_reweighted"
                )
                retry["raw_unweighted_geo"] = solution.get("raw_unweighted_geo")
                retry["raw_unweighted_residual_cm"] = solution.get("raw_unweighted_residual_cm")
                solution = retry
            elif close_anchors:
                solution["robust_geo_reason"] = "close_anchor_checked_weighted_solution_kept"
        self.last_solver_diagnostics = {
            key: solution.get(key)
            for key in (
                "geo_solver_weight_mode",
                "geo_excluded_anchors",
                "geo_anchor_weights",
                "close_anchor_used",
                "robust_geo_improved",
                "robust_geo_reason",
                "raw_unweighted_geo",
                "raw_unweighted_residual_cm",
                "residual_rms_unweighted_cm",
            )
        }
        return solution

    def _fallback(self, frame, reason):
        result = self.fallback_locator.locate(frame)
        self.last_status = f"geometric fallback: {reason}"
        if result is not None:
            result = result.copy()
            result["algorithm"] = "geometric_rssi_fallback_weighted_centroid"
            result["status"] = f"几何定位失败，RSSI质心兜底：{reason}"
            result["reason"] = reason
        return result

    @staticmethod
    def _quality_from_residual(residual, valid_count):
        if residual is None or not math.isfinite(residual):
            return 30
        quality = 100.0 - residual * 1.15
        quality += max(0, valid_count - 3) * 8.0
        return max(15, min(92, int(round(quality))))

    def locate(self, frame):
        used_anchors, distances, diagnostics = self._valid_anchor_distances(frame)
        if len(used_anchors) < 3:
            reason = f"有效信标少于3个：{len(used_anchors)}"
            if diagnostics:
                reason += "；" + "，".join(diagnostics[:3])
            return self._fallback(frame, reason)

        solution = self._solve_robust_surface_geometry(frame, used_anchors, distances)
        if solution is None:
            return self._fallback(frame, "二维最小二乘求解失败，可能信标几何布局退化")

        final_x = float(solution["wall_x"])
        final_z = float(solution["wall_z"])
        residual = float(solution.get("residual_cm", 0.0))
        track_break = False
        if self.smoothed is None:
            smooth_x, smooth_z = final_x, final_z
        else:
            old_x, old_z = self.smoothed
            jump = math.hypot(final_x - old_x, final_z - old_z)
            track_break = jump > TRACK_BREAK_DISTANCE
            alpha = POSITION_EMA_ALPHA if not track_break else 0.18
            smooth_x = old_x * (1.0 - alpha) + final_x * alpha
            smooth_z = old_z * (1.0 - alpha) + final_z * alpha
        self.smoothed = (smooth_x, smooth_z)

        quality = self._quality_from_residual(residual, solution["valid_count"])
        if residual <= 35.0:
            quality_text = "normal"
        elif residual <= 80.0:
            quality_text = "weak geometry"
        else:
            quality_text = "high residual"
        status = (
            f"RSSI测距几何定位：有效信标{solution['valid_count']}个，"
            f"残差{residual:.1f}cm，{quality_text}；"
            f"距离模型={distance_model_mode_from_params(self.last_distance_models)}；"
            "当前为二维投影几何定位"
        )
        if track_break:
            status += "；跳变已平滑"
        self.last_status = status
        pairwise_checks, impossible_pairs = self._pairwise_geometry_diagnostics(used_anchors, distances)
        solver_candidate = {"wall_x": final_x, "wall_z": final_z}
        close_geometry_conflicts = self._close_anchor_geometry_conflicts(
            solver_candidate, used_anchors, distances
        )
        raw_unweighted = solution.get("raw_unweighted_geo")
        raw_close_geometry_conflicts = []
        if isinstance(raw_unweighted, (tuple, list)) and len(raw_unweighted) >= 2:
            raw_close_geometry_conflicts = self._close_anchor_geometry_conflicts(
                {"wall_x": raw_unweighted[0], "wall_z": raw_unweighted[1]},
                used_anchors,
                distances,
            )
        strongest_rssi_anchor = max(
            used_anchors,
            key=lambda anchor: get_float(frame, f"A{anchor_index(anchor.name)}") or -999.0,
        ).name
        nearest_estimated_anchor = min(
            zip(used_anchors, distances), key=lambda item: float(item[1])
        )[0].name
        return {
            "wall_x": smooth_x,
            "wall_z": smooth_z,
            "pos_x": smooth_x,
            "pos_y": DEFAULT_Y,
            "pos_z": smooth_z,
            "quality": quality,
            "status": status,
            "track_break": track_break,
            "valid_count": solution["valid_count"],
            "used_anchors": solution["used_anchors"],
            "residual_cm": residual,
            "algorithm": "geometric_rssi",
            "estimated_distances": self.last_distances,
            "distance_model": distance_model_mode_from_params(self.last_distance_models),
            "distance_model_params": self.last_distance_models,
            "distance_conversion_details": self.last_distance_conversion_details,
            "anchor_frame_states": self.last_anchor_frame_states,
            "stale_anchor_warning": self.last_stale_anchor_warning,
            "pairwise_geometry_checks": pairwise_checks,
            "impossible_pairs": impossible_pairs,
            "pairwise_contradiction_summary": "; ".join(impossible_pairs) if impossible_pairs else "-",
            "strongest_rssi_anchor": strongest_rssi_anchor,
            "nearest_estimated_anchor": nearest_estimated_anchor,
            "close_anchor_geometry_conflict": (
                "; ".join(close_geometry_conflicts) if close_geometry_conflicts else "-"
            ),
            "raw_close_anchor_geometry_conflict": (
                "; ".join(raw_close_geometry_conflicts) if raw_close_geometry_conflicts else "-"
            ),
            "geo_anchor_distances": solution.get("geo_anchor_distances", {}),
            "geo_range_residuals": solution.get("geo_range_residuals", {}),
            "geo_solver_weight_mode": solution.get("geo_solver_weight_mode", "-"),
            "geo_excluded_anchors": solution.get("geo_excluded_anchors", []),
            "geo_anchor_weights": solution.get("geo_anchor_weights", {}),
            "close_anchor_used": solution.get("close_anchor_used", []),
            "robust_geo_improved": solution.get("robust_geo_improved", False),
            "robust_geo_reason": solution.get("robust_geo_reason", "-"),
            "raw_unweighted_geo": solution.get("raw_unweighted_geo"),
            "raw_unweighted_residual_cm": solution.get("raw_unweighted_residual_cm"),
            "residual_rms_unweighted_cm": solution.get("residual_rms_unweighted_cm"),
        }


class Geometric3DRssiLocator(BaseLocator):
    """RSSI distance-estimation + 3D iterative multilateration locator."""

    def __init__(
        self,
        anchors,
        rssi_at_1m=-55.0,
        path_loss_n=2.2,
        min_distance_cm=10.0,
        max_distance_cm=1000.0,
        max_age_s=8.0,
    ):
        self.anchors = anchors
        self.rssi_at_1m = rssi_at_1m
        self.path_loss_n = path_loss_n
        self.min_distance_cm = min_distance_cm
        self.max_distance_cm = max_distance_cm
        self.max_age_s = max_age_s
        self.smoothed = None
        self.last_status = "geometric 3D waiting"
        self.last_distances = {}
        self.last_distance_models = {}
        self.last_distance_conversion_details = {}
        self.last_anchor_frame_states = {}
        self.last_stale_anchor_warning = "-"
        self.last_residual_cm = None

    def reset(self):
        self.smoothed = None
        self.last_status = "geometric 3D waiting"
        self.last_distances = {}
        self.last_distance_models = {}
        self.last_distance_conversion_details = {}
        self.last_anchor_frame_states = {}
        self.last_stale_anchor_warning = "-"
        self.last_residual_cm = None

    def _anchor_weight(self, snap):
        if snap["rssi"] is None:
            return 0.0
        state = str(snap["state"] or "GOOD").upper()
        if state in ("LOST", "MISS"):
            return 0.0
        conf = max(0.0, min(100.0, float(snap["conf"] or 0.0)))
        if conf <= 0.0:
            return 0.0
        valid_factor = 1.0 if snap["valid"] == 1 else 0.35
        state_factor = 1.0 if state == "GOOD" else 0.55 if state == "WEAK" else 0.25
        age = snap["age"]
        age_factor = 1.0
        if age is not None:
            try:
                age_value = float(age)
            except (TypeError, ValueError):
                age_value = None
            if age_value is not None and math.isfinite(age_value):
                if age_value > self.max_age_s:
                    return 0.0
                age_factor = max(0.15, min(1.0, math.exp(-age_value / self.max_age_s)))
        return max(0.0, (conf / 100.0) * valid_factor * state_factor * age_factor)

    def _valid_anchor_items(self, frame):
        items = []
        distances = {}
        distance_models = {}
        conversion_details = {}
        anchor_frame_states = {}
        diagnostics = []
        for anchor in self.anchors:
            snap = anchor_snapshot(frame, anchor)
            anchor_frame_states[anchor.name] = {
                "rssi": snap["rssi"],
                "age": snap["age"],
                "conf": snap["conf"],
                "state": snap["state"],
                "valid": snap["valid"],
            }
            weight = self._anchor_weight(snap)
            if weight <= 0.0:
                diagnostics.append(f"{anchor.name}:无效/过期")
                continue
            distance, model = rssi_to_distance_for_anchor(
                anchor,
                snap["rssi"],
                default_rssi_at_1m=self.rssi_at_1m,
                default_path_loss_n=self.path_loss_n,
                min_distance_cm=self.min_distance_cm,
                max_distance_cm=self.max_distance_cm,
            )
            if distance is None:
                diagnostics.append(f"{anchor.name}:距离无效")
                continue
            xyz = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            items.append(
                {
                    "anchor": anchor,
                    "xyz": xyz,
                    "distance": distance,
                    "weight": weight,
                    "rssi": snap["rssi"],
                    "state": snap["state"],
                    "conf": snap["conf"],
                }
            )
            distances[anchor.name] = round(float(distance), 2)
            distance_models[anchor.name] = model
            conversion_details[anchor.name] = rssi_distance_conversion_diagnostic(snap["rssi"], distance, model)
        self.last_distance_models = distance_models
        self.last_distance_conversion_details = conversion_details
        self.last_anchor_frame_states = anchor_frame_states
        valid_ages = [
            (name, detail.get("age"))
            for name, detail in anchor_frame_states.items()
            if name in distances
            and isinstance(detail.get("age"), (int, float))
            and math.isfinite(float(detail.get("age")))
        ]
        self.last_stale_anchor_warning = "-"
        if len(valid_ages) >= 2:
            newest_name, newest_age = min(valid_ages, key=lambda item: float(item[1]))
            stale_name, stale_age = max(valid_ages, key=lambda item: float(item[1]))
            if float(stale_age) - float(newest_age) > 2.0 or float(stale_age) > 4.0:
                self.last_stale_anchor_warning = (
                    f"stale_anchor_may_distort_geometry:"
                    f"{stale_name}(AGE={float(stale_age):.1f}s) vs "
                    f"{newest_name}(AGE={float(newest_age):.1f}s)"
                )
        return items, distances, diagnostics

    @staticmethod
    def _solution_score_3d(solution, near_anchor=None):
        if not isinstance(solution, dict):
            return float("inf")
        residual = float(solution.get("residual_cm", 999.0) or 999.0)
        near_error = 0.0
        if near_anchor:
            near_error = abs(float((solution.get("geo_3d_range_residuals") or {}).get(near_anchor, 0.0)))
        return residual + near_error * 2.6

    def _solve_robust_3d(self, items):
        """Keep close-range anchors influential while softly downweighting contradictory ranges."""
        raw_items = [dict(item, weight=1.0) for item in items]
        raw_solution = solve_geometric_rssi_3d(raw_items)
        nearest_item = min(items, key=lambda item: float(item["distance"]))
        strongest_item = max(items, key=lambda item: float(item.get("rssi") or -999.0))
        nearest_anchor = nearest_item["anchor"].name
        strongest_anchor = strongest_item["anchor"].name
        near_anchor = (
            nearest_anchor
            if nearest_anchor == strongest_anchor and float(nearest_item["distance"]) <= 20.0
            else None
        )
        nearest_distance = float(nearest_item["distance"])
        reference_distance = max(30.0, nearest_distance * 1.35)
        solver_items = []
        for item in items:
            distance = float(item["distance"])
            state_weight = max(0.05, float(item.get("weight", 1.0) or 1.0))
            distance_weight = (reference_distance / max(reference_distance, distance)) ** 1.35
            weight = max(0.06, min(1.0, state_weight * distance_weight))
            if item["anchor"].name == near_anchor:
                weight = max(2.6, weight)
            solver_items.append(dict(item, weight=weight))
        solution = solve_geometric_rssi_3d(solver_items)
        if solution is None:
            return raw_solution
        solution.update(
            {
                "geo_3d_solver_weight_mode": "weighted_by_distance",
                "geo_3d_excluded_anchors": [],
                "geo_3d_near_anchor_used": near_anchor or "-",
                "geo_3d_robust_improved": False,
                "geo_3d_reason": "distance_weighted_solution",
                "raw_unweighted_geo_3d": (
                    (
                        round(float(raw_solution["pos_x"]), 2),
                        round(float(raw_solution["pos_y"]), 2),
                        round(float(raw_solution["pos_z"]), 2),
                    )
                    if isinstance(raw_solution, dict)
                    else None
                ),
                "raw_unweighted_geo_3d_residual_cm": (
                    raw_solution.get("residual_cm") if isinstance(raw_solution, dict) else None
                ),
                "strongest_rssi_anchor": strongest_anchor,
                "nearest_estimated_anchor": nearest_anchor,
            }
        )
        residuals = solution.get("geo_3d_range_residuals") or {}
        near_conflict = (
            near_anchor is not None
            and float(nearest_item["distance"]) < 20.0
            and float(solution.get("geo_3d_anchor_distances", {}).get(near_anchor, 0.0)) > 40.0
        )
        non_near = [name for name in residuals if name != near_anchor]
        worst_anchor = max(non_near, key=lambda name: abs(float(residuals[name])), default=None)
        worst_error = abs(float(residuals.get(worst_anchor, 0.0))) if worst_anchor else 0.0
        if near_conflict or (near_anchor and worst_error > 45.0):
            retry_items = []
            excluded = []
            for item in solver_items:
                name = item["anchor"].name
                weight = float(item["weight"])
                if name == worst_anchor and worst_error > 35.0:
                    weight = max(0.01, weight * 0.12)
                    excluded.append(name)
                if name == near_anchor:
                    weight = max(3.0, weight)
                retry_items.append(dict(item, weight=weight))
            retry = solve_geometric_rssi_3d(retry_items)
            if retry is not None and self._solution_score_3d(retry, near_anchor) < self._solution_score_3d(solution, near_anchor):
                retry.update(
                    {
                        "geo_3d_solver_weight_mode": "robust_reweighted",
                        "geo_3d_excluded_anchors": excluded,
                        "geo_3d_near_anchor_used": near_anchor or "-",
                        "geo_3d_robust_improved": True,
                        "geo_3d_reason": "close_anchor_consistency_reweighted",
                        "raw_unweighted_geo_3d": solution.get("raw_unweighted_geo_3d"),
                        "raw_unweighted_geo_3d_residual_cm": solution.get("raw_unweighted_geo_3d_residual_cm"),
                        "strongest_rssi_anchor": strongest_anchor,
                        "nearest_estimated_anchor": nearest_anchor,
                    }
                )
                solution = retry
        final_near_conflict = (
            near_anchor is not None
            and float(nearest_item["distance"]) < 20.0
            and float(solution.get("geo_3d_anchor_distances", {}).get(near_anchor, 0.0)) > 40.0
        )
        solution["geo_3d_near_anchor_conflict"] = (
            f"{near_anchor}(estimated={float(nearest_item['distance']):.1f}cm,"
            f" geometric={float(solution.get('geo_3d_anchor_distances', {}).get(near_anchor, 0.0)):.1f}cm)"
            if final_near_conflict
            else "-"
        )
        if final_near_conflict:
            solution["geo_3d_reason"] = "low_confidence_near_anchor_conflict"
        return solution

    @staticmethod
    def _quality_from_residual(residual_cm, valid_count):
        if residual_cm is None or not math.isfinite(residual_cm):
            return 25
        quality = 100.0 - residual_cm * 0.9
        if valid_count >= 4:
            quality += 8.0
        elif valid_count == 3:
            quality -= 18.0
        return max(10, min(92, int(round(quality))))

    def _fallback_centroid(self, items, reason):
        centroid = _weighted_centroid_3d(items)
        self.last_status = f"RSSI三维几何定位失败，三维质心兜底：{reason}"
        if centroid is None:
            return None
        x = float(centroid["pos_x"])
        y = float(centroid["pos_y"])
        z = float(centroid["pos_z"])
        return {
            "pos_x": x,
            "pos_y": y,
            "pos_z": z,
            "wall_x": x,
            "wall_z": z,
            "quality": 22,
            "status": self.last_status,
            "track_break": False,
            "valid_count": len(items),
            "used_anchors": centroid["used_anchors"],
            "algorithm": "geometric_3d_rssi_fallback_3d_centroid",
            "residual_cm": None,
            "estimated_distances": self.last_distances,
            "distance_model": distance_model_mode_from_params(self.last_distance_models),
            "distance_model_params": self.last_distance_models,
            "reason": reason,
        }

    def locate(self, frame):
        items, distances, diagnostics = self._valid_anchor_items(frame)
        self.last_distances = distances
        if len(items) < 3:
            reason = f"有效信标少于3个：{len(items)}"
            if diagnostics:
                reason += "；" + "，".join(diagnostics[:3])
            return self._fallback_centroid(items, reason)

        solution = self._solve_robust_3d(items)
        if solution is None:
            return self._fallback_centroid(items, "三维最小二乘初始化失败")

        if solution.get("solver_failed"):
            result = self._fallback_centroid(items, "三维迭代求解退化")
            if result is not None:
                result["residual_cm"] = solution.get("residual_cm")
            return result

        x = float(solution["pos_x"])
        y = float(solution["pos_y"])
        z = float(solution["pos_z"])
        residual = float(solution.get("residual_cm", 999.0))
        track_break = False
        if self.smoothed is None:
            smooth_x, smooth_y, smooth_z = x, y, z
        else:
            old_x, old_y, old_z = self.smoothed
            jump = math.sqrt((x - old_x) ** 2 + (y - old_y) ** 2 + (z - old_z) ** 2)
            track_break = jump > TRACK_BREAK_DISTANCE
            alpha = POSITION_EMA_ALPHA if not track_break else 0.18
            smooth_x = old_x * (1.0 - alpha) + x * alpha
            smooth_y = old_y * (1.0 - alpha) + y * alpha
            smooth_z = old_z * (1.0 - alpha) + z * alpha
        self.smoothed = (smooth_x, smooth_y, smooth_z)

        valid_count = int(solution.get("valid_count", len(items)))
        quality = self._quality_from_residual(residual, valid_count)
        if valid_count >= 4:
            mode = "full_3d_4anchors"
            confidence = "normal" if residual <= 60.0 else "high_residual"
        else:
            mode = "low_confidence_3anchors"
            confidence = "low_confidence_3anchors"
        status = (
            f"RSSI三维几何定位：{valid_count}个信标，mode={mode}，"
            f"residual={residual:.1f}cm，{confidence}；"
            f"距离模型={distance_model_mode_from_params(self.last_distance_models)}"
        )
        if track_break:
            status += "；跳变已平滑"
        self.last_status = status
        self.last_residual_cm = residual
        return {
            "pos_x": smooth_x,
            "pos_y": smooth_y,
            "pos_z": smooth_z,
            "wall_x": smooth_x,
            "wall_z": smooth_z,
            "quality": quality,
            "status": status,
            "track_break": track_break,
            "valid_count": valid_count,
            "used_anchors": solution["used_anchors"],
            "algorithm": "geometric_3d_rssi",
            "residual_cm": residual,
            "estimated_distances": distances,
            "distance_model": distance_model_mode_from_params(self.last_distance_models),
            "distance_model_params": self.last_distance_models,
            "distance_conversion_details": self.last_distance_conversion_details,
            "anchor_frame_states": self.last_anchor_frame_states,
            "stale_anchor_warning": self.last_stale_anchor_warning,
            "mode": mode,
            "p_geo_3d": (x, y, z),
            "geo_3d_smoothed_pos": (smooth_x, smooth_y, smooth_z),
            "raw_unweighted_geo_3d": solution.get("raw_unweighted_geo_3d"),
            "raw_unweighted_geo_3d_residual_cm": solution.get("raw_unweighted_geo_3d_residual_cm"),
            "geo_3d_solver_weight_mode": solution.get("geo_3d_solver_weight_mode", "state_weight_only"),
            "geo_3d_anchor_weights": solution.get("geo_3d_anchor_weights", {}),
            "geo_3d_anchor_distances": solution.get("geo_3d_anchor_distances", {}),
            "geo_3d_range_residuals": solution.get("geo_3d_range_residuals", {}),
            "geo_3d_excluded_anchors": solution.get("geo_3d_excluded_anchors", []),
            "geo_3d_near_anchor_used": solution.get("geo_3d_near_anchor_used", "-"),
            "geo_3d_robust_improved": solution.get("geo_3d_robust_improved", False),
            "geo_3d_reason": solution.get("geo_3d_reason", "-"),
            "geo_3d_near_anchor_conflict": solution.get("geo_3d_near_anchor_conflict", "-"),
            "strongest_rssi_anchor": solution.get("strongest_rssi_anchor", "-"),
            "nearest_estimated_anchor": solution.get("nearest_estimated_anchor", "-"),
        }


def frame_rssi_vector(frame, anchors):
    values = []
    for anchor in anchors:
        idx = anchor_index(anchor.name)
        rssi = get_float(frame, f"A{idx}") if idx else None
        state = frame.get(f"S{idx}", "LOST") if idx else "LOST"
        conf = get_int(frame, f"CONF{idx}", 0) if idx else 0
        if rssi is None or state == "LOST" or conf <= 0:
            values.append(None)
        else:
            values.append(float(rssi))
    return values


def vector_distance(left, right):
    total = 0.0
    count = 0
    for a, b in zip(left, right):
        if a is None or b is None:
            continue
        total += (a - b) ** 2
        count += 1
    if count < 2:
        return None
    return math.sqrt(total / count)


class FingerprintKnnLocator(BaseLocator):
    """Lightweight KNN RSSI fingerprint locator using calibration_samples.csv."""

    def __init__(self, anchors, calibration_path, fallback_locator, k=3, min_samples=3, scene_profile_provider=None):
        self.anchors = anchors
        self.path = Path(calibration_path)
        if not self.path.is_absolute():
            self.path = Path(__file__).resolve().parent / self.path
        self.fallback_locator = fallback_locator
        self.k = k
        self.min_samples = min_samples
        self.scene_profile_provider = scene_profile_provider
        self.samples = []
        self.smoothed = None
        self.last_status = "fingerprint samples not loaded"
        self.scene_stats = {
            "current_rows": 0,
            "current_batches": 0,
            "current_points": 0,
            "exact_scene_sample_count": 0,
            "compatible_scene_sample_count": 0,
            "legacy_compatible_sample_count": 0,
            "incompatible_sample_count": 0,
            "knn_usable_sample_count": 0,
            "legacy_rows": 0,
            "other_scene_rows": 0,
            "correction_rows": 0,
            "layout_mismatch_rows": 0,
            "out_of_area_rows": 0,
            "invalid_rssi_rows": 0,
        }
        self.load_samples()

    def _current_scene_profile(self):
        if callable(self.scene_profile_provider):
            try:
                return self.scene_profile_provider() or {}
            except Exception:
                return {}
        return {}

    @staticmethod
    def _batch_key(row):
        batch_id = (row.get("batch_id") or "").strip()
        if batch_id:
            return batch_id
        return "|".join(
            [
                (row.get("label") or "").strip(),
                str(row.get("known_wall_x") or ""),
                str(row.get("known_wall_z") or ""),
                str(row.get("timestamp") or ""),
            ]
        )

    def load_samples(self):
        self.samples = []
        stats = {
            "current_rows": 0,
            "current_batches": 0,
            "current_points": 0,
            "exact_scene_sample_count": 0,
            "compatible_scene_sample_count": 0,
            "legacy_compatible_sample_count": 0,
            "incompatible_sample_count": 0,
            "knn_usable_sample_count": 0,
            "sample_match_policy": SAMPLE_MATCH_POLICY,
            "sample_compatibility_reason": "-",
            "legacy_rows": 0,
            "other_scene_rows": 0,
            "correction_rows": 0,
            "layout_mismatch_rows": 0,
            "out_of_area_rows": 0,
            "invalid_rssi_rows": 0,
        }
        current_batches = set()
        current_points = set()
        profile = self._current_scene_profile()
        area_width = profile.get("area_width_cm")
        area_height = profile.get("area_height_cm")
        if not self.path.exists():
            self.last_status = "KNN样本不足：calibration_samples.csv 不存在，已自动回退加权质心"
            self.scene_stats = stats
            return
        try:
            with self.path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                for row in reader:
                    sample_type = (row.get("sample_type") or "grid_calibration").strip()
                    if sample_type == "correction":
                        stats["correction_rows"] += 1
                        continue
                    if sample_type != "grid_calibration":
                        continue
                    match_status, match_weight, match_reason = calibration_sample_compatibility(
                        row, profile, self.anchors
                    )
                    if match_status == "incompatible_layout":
                        stats["incompatible_sample_count"] += 1
                        if match_reason == "sample_position_out_of_area":
                            stats["out_of_area_rows"] += 1
                        elif match_reason in ("named_anchor_coordinate_mismatch", "anchor_layout_unverifiable_or_mismatch"):
                            stats["layout_mismatch_rows"] += 1
                        else:
                            stats["other_scene_rows"] += 1
                        continue
                    if match_status == "exact_match":
                        stats["exact_scene_sample_count"] += 1
                    elif match_status == "compatible_layout":
                        stats["compatible_scene_sample_count"] += 1
                    else:
                        stats["legacy_rows"] += 1
                        stats["legacy_compatible_sample_count"] += 1
                    try:
                        x = float(row.get("known_wall_x", ""))
                        z = float(row.get("known_wall_z", ""))
                    except ValueError:
                        continue
                    if area_width and (x < -1.0 or x > float(area_width) + 1.0):
                        stats["out_of_area_rows"] += 1
                        continue
                    if area_height and (z < -1.0 or z > float(area_height) + 1.0):
                        stats["out_of_area_rows"] += 1
                        continue
                    vector = []
                    for anchor in self.anchors:
                        idx = anchor_index(anchor.name)
                        try:
                            vector.append(float(row.get(f"a{idx}", "")))
                        except (TypeError, ValueError):
                            vector.append(None)
                    if sum(1 for value in vector if value is not None and math.isfinite(value)) < 2:
                        stats["invalid_rssi_rows"] += 1
                        continue
                    self.samples.append(
                        {
                            "x": x,
                            "z": z,
                            "vector": vector,
                            "label": (row.get("label") or "").strip(),
                            "batch_id": (row.get("batch_id") or "").strip(),
                            "compatibility_status": match_status,
                            "compatibility_weight": match_weight,
                            "compatibility_reason": match_reason,
                        }
                    )
                    stats["current_rows"] += 1
                    current_batches.add(self._batch_key(row))
                    current_points.add(((row.get("label") or "").strip(), round(x, 3), round(z, 3)))
            stats["current_batches"] = len(current_batches)
            stats["current_points"] = len(current_points)
            stats["knn_usable_sample_count"] = len(self.samples)
            stats["sample_compatibility_reason"] = "grid_size ignored; same named anchor layout accepted"
            self.scene_stats = stats
            self.last_status = (
                f"KNN可用样本：{stats['current_points']}点/{stats['current_batches']}批/{len(self.samples)}行；"
                f"精确匹配{stats['exact_scene_sample_count']}行，布局兼容{stats['compatible_scene_sample_count']}行，"
                f"旧格式兼容{stats['legacy_compatible_sample_count']}行，不兼容排除{stats['incompatible_sample_count']}行"
            )
        except Exception as exc:
            self.samples = []
            self.scene_stats = stats
            self.last_status = f"fingerprint load error: {exc}"

    def reset(self):
        self.fallback_locator.reset()
        self.smoothed = None
        self.load_samples()

    def locate(self, frame):
        current_points = int(self.scene_stats.get("current_points", 0) or 0)
        if len(self.samples) < self.min_samples or current_points < self.min_samples:
            result = self.fallback_locator.locate(frame)
            if result is not None:
                result["algorithm"] = "fingerprint_knn_fallback_weighted_centroid"
                result["status"] = (
                    result["status"]
                    + f" / 当前场景KNN样本不足({current_points}个点/{len(self.samples)}行)，当前为质心法兜底；"
                    + "请至少采集3个不同位置，建议9个点每点5次"
                )
                result["knn_candidate_valid"] = False
                result["knn_reject_reason"] = "knn_not_enough_current_scene_samples"
                result["knn_neighbors"] = []
                result["knn_sample_support"] = dict(self.scene_stats)
            self.last_status = (
                f"当前场景样本不足：当前场景有效点 {current_points} / 至少 {self.min_samples}；"
                f"布局兼容样本 {self.scene_stats.get('compatible_scene_sample_count', 0)} 行已纳入，"
                f"不兼容样本 {self.scene_stats.get('incompatible_sample_count', 0)} 行未参与，"
                f"correction 样本 {self.scene_stats.get('correction_rows', 0)} 行未参与"
            )
            return result

        current = frame_rssi_vector(frame, self.anchors)
        neighbors = []
        for sample in self.samples:
            dist = vector_distance(current, sample["vector"])
            if dist is not None:
                compatibility_weight = max(0.1, float(sample.get("compatibility_weight", 1.0) or 1.0))
                neighbors.append((dist / compatibility_weight, sample))

        if len(neighbors) < self.min_samples:
            result = self.fallback_locator.locate(frame)
            if result is not None:
                result["algorithm"] = "fingerprint_knn_fallback_weighted_centroid"
                result["status"] = result["status"] + " / KNN有效信标不足，当前为质心法兜底"
                result["knn_candidate_valid"] = False
                result["knn_reject_reason"] = "knn_not_enough_comparable_neighbors"
                result["knn_neighbors"] = []
                result["knn_sample_support"] = dict(self.scene_stats)
            self.last_status = "KNN有效信标不足"
            return result

        neighbors.sort(key=lambda item: item[0])
        selected = neighbors[: self.k]
        weight_sum = 0.0
        x_sum = 0.0
        z_sum = 0.0
        for dist, sample in selected:
            weight = 1.0 / (dist + 1.0)
            weight_sum += weight
            x_sum += sample["x"] * weight
            z_sum += sample["z"] * weight

        raw_x = x_sum / weight_sum
        raw_z = z_sum / weight_sum
        smoothing_alpha = 1.0
        if self.smoothed is None:
            smooth_x, smooth_z = raw_x, raw_z
            track_break = False
        else:
            old_x, old_z = self.smoothed
            jump = math.hypot(raw_x - old_x, raw_z - old_z)
            alpha = 0.42
            track_break = jump > TRACK_BREAK_DISTANCE
            if track_break:
                alpha = 0.2
            smoothing_alpha = alpha
            smooth_x = old_x * (1.0 - alpha) + raw_x * alpha
            smooth_z = old_z * (1.0 - alpha) + raw_z * alpha
        self.smoothed = (smooth_x, smooth_z)

        nearest = selected[0][0]
        quality = max(25, min(95, int(round(95 - nearest * 7))))
        status = "fingerprint normal" if quality >= 60 else "fingerprint weak"
        if track_break:
            status = "fingerprint jump smoothed"
        self.last_status = status
        neighbor_diag = [
            {
                "label": sample.get("label", "-"),
                "batch_id": sample.get("batch_id", "-"),
                "feature_distance": round(float(dist), 3),
                "wall_x": round(float(sample["x"]), 2),
                "wall_z": round(float(sample["z"]), 2),
                "sample_match": sample.get("compatibility_status", "-"),
                "sample_match_weight": round(float(sample.get("compatibility_weight", 1.0)), 2),
            }
            for dist, sample in selected
        ]
        return {
            "wall_x": smooth_x,
            "wall_z": smooth_z,
            "pos_x": smooth_x,
            "pos_y": DEFAULT_Y,
            "pos_z": smooth_z,
            "quality": quality,
            "status": status,
            "track_break": track_break,
            "valid_count": len([v for v in current if v is not None]),
            "used_anchors": [
                anchor.name for anchor, value in zip(self.anchors, current) if value is not None
            ],
            "algorithm": f"fingerprint_knn(k={len(selected)}, samples={len(self.samples)})",
            "knn_candidate_valid": True,
            "knn_reject_reason": "-",
            "knn_neighbors": neighbor_diag,
            "knn_nearest_feature_distance": round(float(nearest), 3),
            "knn_sample_support": dict(self.scene_stats),
            "knn_raw_wall_pos": (raw_x, raw_z),
            "knn_smoothed_wall_pos": (smooth_x, smooth_z),
            "knn_internal_smoothing_alpha": smoothing_alpha,
        }


class HybridLocator(BaseLocator):
    def __init__(self, fingerprint_locator, fallback_locator):
        self.fingerprint_locator = fingerprint_locator
        self.fallback_locator = fallback_locator
        self.last_status = "hybrid waiting"

    def reset(self):
        self.fingerprint_locator.reset()
        self.fallback_locator.reset()
        self.last_status = "hybrid reset"

    def locate(self, frame):
        result = self.fingerprint_locator.locate(frame)
        if result is None:
            result = self.fallback_locator.locate(frame)
        if result is not None:
            if result["algorithm"].startswith("fingerprint_knn("):
                result["algorithm"] = "hybrid:" + result["algorithm"]
            elif "fallback_weighted_centroid" in result["algorithm"]:
                result["algorithm"] = "hybrid:质心法兜底"
            self.last_status = result["status"]
        return result


class ResidualCorrectionModel:
    """Supervised 3D residual correction loaded from current-scene calibration rows."""

    RESIDUAL_NORMAL_MAX_CM = 25.0
    RESIDUAL_CAUTION_MAX_CM = 40.0
    RESIDUAL_CAUTION_WEIGHT = 0.35

    @staticmethod
    def residual_norm(delta):
        try:
            return math.sqrt(sum(float(value) ** 2 for value in delta))
        except (TypeError, ValueError):
            return None

    @classmethod
    def residual_norm_gate(cls, residual_norm):
        if residual_norm is None or not math.isfinite(residual_norm):
            return "excluded", 0.0, "invalid_residual_norm"
        if residual_norm <= cls.RESIDUAL_NORMAL_MAX_CM:
            return "normal", 1.0, "residual_norm_ok"
        if residual_norm <= cls.RESIDUAL_CAUTION_MAX_CM:
            return "downweighted", cls.RESIDUAL_CAUTION_WEIGHT, "downweighted_residual_sample"
        return "excluded", 0.0, "unsafe_residual_sample"

    @classmethod
    def residual_quality_filter_text(cls):
        return (
            f"normal<= {cls.RESIDUAL_NORMAL_MAX_CM:.0f}cm; "
            f"downweighted {cls.RESIDUAL_NORMAL_MAX_CM:.0f}-{cls.RESIDUAL_CAUTION_MAX_CM:.0f}cm"
            f"(x{cls.RESIDUAL_CAUTION_WEIGHT:.2f}); excluded> {cls.RESIDUAL_CAUTION_MAX_CM:.0f}cm"
        )

    def __init__(self, anchors, calibration_path, scene_profile_provider=None, k=5):
        self.anchors = anchors
        self.path = Path(calibration_path)
        if not self.path.is_absolute():
            self.path = Path(__file__).resolve().parent / self.path
        self.scene_profile_provider = scene_profile_provider
        self.k = k
        self.samples = []
        self.diagnostic_samples = []
        self.last_status = "residual correction waiting"
        self.stats = {
            "loaded": 0,
            "exact_scene_sample_count": 0,
            "compatible_scene_sample_count": 0,
            "legacy_compatible_sample_count": 0,
            "incompatible_sample_count": 0,
            "residual_usable_sample_count": 0,
            "legacy_or_missing": 0,
            "other_scene": 0,
            "layout_mismatch": 0,
            "invalid_residual": 0,
            "downweighted_residual_samples": 0,
            "excluded_unsafe_residual": 0,
            "risky_residual_samples": [],
        }
        self.load_samples()

    def _current_scene_profile(self):
        if callable(self.scene_profile_provider):
            try:
                return self.scene_profile_provider() or {}
            except Exception:
                return {}
        return {}

    def reset(self):
        self.load_samples()

    def _row_vector(self, row, prefix):
        values = []
        for anchor in self.anchors:
            idx = anchor_index(anchor.name)
            value = row.get(f"{prefix}{idx}") if idx else None
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = None
            values.append(number if number is not None and math.isfinite(number) else None)
        return values

    def load_samples(self):
        self.samples = []
        self.diagnostic_samples = []
        stats = {
            "loaded": 0,
            "exact_scene_sample_count": 0,
            "compatible_scene_sample_count": 0,
            "legacy_compatible_sample_count": 0,
            "incompatible_sample_count": 0,
            "residual_usable_sample_count": 0,
            "sample_match_policy": SAMPLE_MATCH_POLICY,
            "sample_compatibility_reason": "-",
            "legacy_or_missing": 0,
            "other_scene": 0,
            "layout_mismatch": 0,
            "invalid_residual": 0,
            "downweighted_residual_samples": 0,
            "excluded_unsafe_residual": 0,
            "risky_residual_samples": [],
        }
        profile = self._current_scene_profile()
        if not self.path.exists():
            self.stats = stats
            self.last_status = "无残差修正样本"
            return
        try:
            with self.path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                for row in reader:
                    match_status, match_weight, match_reason = calibration_sample_compatibility(
                        row, profile, self.anchors
                    )
                    if match_status == "legacy_compatible":
                        stats["legacy_compatible_sample_count"] += 1
                        stats["legacy_or_missing"] += 1
                        continue
                    if match_status == "incompatible_layout":
                        stats["incompatible_sample_count"] += 1
                        if match_reason in ("named_anchor_coordinate_mismatch", "anchor_layout_unverifiable_or_mismatch"):
                            stats["layout_mismatch"] += 1
                        else:
                            stats["other_scene"] += 1
                        continue
                    if match_status == "exact_match":
                        stats["exact_scene_sample_count"] += 1
                    else:
                        stats["compatible_scene_sample_count"] += 1
                    quality = (row.get("residual_quality") or "").strip()
                    if quality in ("", "invalid_geo"):
                        stats["invalid_residual"] += 1
                        continue
                    try:
                        true_pos = (
                            float(row.get("true_x", "")),
                            float(row.get("true_y", "")),
                            float(row.get("true_z", "")),
                        )
                        geo_pos = (
                            float(row.get("geo_x", "")),
                            float(row.get("geo_y", "")),
                            float(row.get("geo_z", "")),
                        )
                        delta = (
                            float(row.get("residual_dx", "")),
                            float(row.get("residual_dy", "")),
                            float(row.get("residual_dz", "")),
                        )
                    except (TypeError, ValueError):
                        stats["invalid_residual"] += 1
                        continue
                    if not all(math.isfinite(value) for value in (*true_pos, *geo_pos, *delta)):
                        stats["invalid_residual"] += 1
                        continue
                    residual_norm = self.residual_norm(delta)
                    residual_gate, residual_weight, residual_reason = self.residual_norm_gate(residual_norm)
                    rssi_vector = self._row_vector(row, "mean_a")
                    if sum(1 for value in rssi_vector if value is not None) < 2:
                        rssi_vector = self._row_vector(row, "a")
                    dist_vector = self._row_vector(row, "dist_a")
                    sample = {
                        "rssi_vector": rssi_vector,
                        "dist_vector": dist_vector,
                        "true_pos": true_pos,
                        "geo_pos": geo_pos,
                        "delta": delta,
                        "valid_frames": get_int(row, "valid_frames", 0) or 0,
                        "quality": quality,
                        "label": row.get("label", ""),
                        "batch_id": row.get("batch_id", ""),
                        "area_type": row.get("area_type", ""),
                        "residual_model_version": row.get("residual_model_version", ""),
                        "residual_norm": residual_norm,
                        "residual_quality_gate": residual_gate,
                        "residual_quality_weight": residual_weight,
                        "residual_quality_reason": residual_reason,
                        "compatibility_status": match_status,
                        "compatibility_weight": match_weight,
                        "compatibility_reason": match_reason,
                    }
                    self.diagnostic_samples.append(sample)
                    if residual_gate == "excluded":
                        stats["excluded_unsafe_residual"] += 1
                        if len(stats["risky_residual_samples"]) < 5:
                            stats["risky_residual_samples"].append(
                                f"{row.get('label', '-') or '-'}:{float(residual_norm):.1f}cm"
                                if residual_norm is not None
                                else f"{row.get('label', '-') or '-'}:invalid"
                            )
                        continue
                    if residual_gate == "downweighted":
                        stats["downweighted_residual_samples"] += 1
                        if len(stats["risky_residual_samples"]) < 5:
                            stats["risky_residual_samples"].append(
                                f"{row.get('label', '-') or '-'}:{float(residual_norm):.1f}cm(downweighted)"
                            )
                    self.samples.append(sample)
                    stats["loaded"] += 1
            stats["residual_usable_sample_count"] = len(self.samples)
            stats["sample_compatibility_reason"] = "exact or compatible named anchor layout; residual quality gate retained"
            self.stats = stats
            self.last_status = (
                f"残差修正样本：可用 {stats['loaded']} 条，"
                f"降权 {stats['downweighted_residual_samples']} 条，"
                f"过大排除 {stats['excluded_unsafe_residual']} 条"
            )
        except Exception as exc:
            self.samples = []
            self.diagnostic_samples = []
            self.stats = stats
            self.last_status = f"残差修正样本加载失败：{exc}"

    @staticmethod
    def _distance3(left, right):
        try:
            return math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(left, right)))
        except (TypeError, ValueError):
            return None

    def estimate(self, frame, geo_result):
        quality_diag = {
            "residual_sample_quality_filter": self.residual_quality_filter_text(),
            "residual_samples_used": int(self.stats.get("loaded", len(self.samples)) or 0),
            "residual_samples_downweighted": int(self.stats.get("downweighted_residual_samples", 0) or 0),
            "residual_samples_excluded": int(self.stats.get("excluded_unsafe_residual", 0) or 0),
            "residual_excluded_reason": "unsafe_residual_sample: residual_norm>40cm",
            "risky_residual_samples": list(self.stats.get("risky_residual_samples", []) or []),
            "selected_residual_samples": [],
            "residual_selected_count_before_filter": 0,
            "residual_selected_count_after_filter": 0,
            "residual_excluded_by_large_delta_count": 0,
            "residual_max_norm_in_selected": None,
            "residual_gate_policy": self.residual_quality_filter_text(),
            "sample_match_policy": self.stats.get("sample_match_policy", SAMPLE_MATCH_POLICY),
            "exact_scene_sample_count": int(self.stats.get("exact_scene_sample_count", 0) or 0),
            "compatible_scene_sample_count": int(self.stats.get("compatible_scene_sample_count", 0) or 0),
            "legacy_compatible_sample_count": int(self.stats.get("legacy_compatible_sample_count", 0) or 0),
            "incompatible_sample_count": int(self.stats.get("incompatible_sample_count", 0) or 0),
            "residual_usable_sample_count": int(self.stats.get("residual_usable_sample_count", 0) or 0),
            "sample_compatibility_reason": self.stats.get("sample_compatibility_reason", "-"),
        }
        available_sample_count = len(self.samples)
        available_label_count = len(
            {
                tuple(round(float(value), 3) for value in sample.get("true_pos", ()))
                for sample in self.samples
                if sample.get("true_pos") and len(sample.get("true_pos", ())) == 3
            }
        )
        if not self.diagnostic_samples:
            return {
                "delta_hat": None,
                "confidence_corr": 0.0,
                "used_sample_count": 0,
                "selected_sample_count": 0,
                "available_sample_count": 0,
                "available_label_count": 0,
                "best_similarity": 0.0,
                "correction_status": "no_residual_samples",
                **quality_diag,
            }
        if geo_result is None:
            return {
                "delta_hat": None,
                "confidence_corr": 0.0,
                "used_sample_count": 0,
                "selected_sample_count": 0,
                "available_sample_count": available_sample_count,
                "available_label_count": available_label_count,
                "best_similarity": 0.0,
                "correction_status": "no_geo_result",
                **quality_diag,
            }
        try:
            geo_pos = (
                float(geo_result.get("pos_x")),
                float(geo_result.get("pos_y")),
                float(geo_result.get("pos_z")),
            )
        except (TypeError, ValueError):
            return {
                "delta_hat": None,
                "confidence_corr": 0.0,
                "used_sample_count": 0,
                "selected_sample_count": 0,
                "available_sample_count": available_sample_count,
                "available_label_count": available_label_count,
                "best_similarity": 0.0,
                "correction_status": "invalid_geo_result",
                **quality_diag,
            }
        current_rssi = frame_rssi_vector(frame, self.anchors)
        distances = geo_result.get("estimated_distances") or {}
        current_dist = []
        for anchor in self.anchors:
            current_dist.append(distances.get(anchor.name))

        all_neighbors = []
        eligible_neighbors = []
        for sample in self.diagnostic_samples:
            rssi_dist = vector_distance(current_rssi, sample["rssi_vector"])
            geo_dist = self._distance3(geo_pos, sample["geo_pos"])
            dist_dist = vector_distance(current_dist, sample["dist_vector"])
            if rssi_dist is None and geo_dist is None and dist_dist is None:
                continue
            score = 0.0
            if rssi_dist is not None:
                score += rssi_dist / 12.0
            else:
                score += 2.0
            if geo_dist is not None:
                score += min(geo_dist, 250.0) / 120.0
            if dist_dist is not None:
                score += min(dist_dist, 300.0) / 180.0
            quality_factor = 1.0
            if sample.get("quality") == "good":
                quality_factor = 1.15
            elif sample.get("quality") == "weak_geo":
                quality_factor = 0.75
            valid_frames = max(1, int(sample.get("valid_frames") or 1))
            frame_factor = min(1.2, 0.75 + valid_frames / 20.0)
            base_similarity = quality_factor * frame_factor / (1.0 + score)
            if base_similarity <= 0.0:
                continue
            neighbor = (base_similarity, sample, rssi_dist, geo_dist, dist_dist)
            all_neighbors.append(neighbor)
            gate_weight = (
                float(sample.get("residual_quality_weight", 1.0) or 0.0)
                * float(sample.get("compatibility_weight", 1.0) or 0.0)
            )
            if gate_weight > 0.0:
                eligible_neighbors.append((base_similarity * gate_weight, sample, rssi_dist, geo_dist, dist_dist))
        if not all_neighbors:
            return {
                "delta_hat": None,
                "confidence_corr": 0.0,
                "used_sample_count": 0,
                "selected_sample_count": 0,
                "available_sample_count": available_sample_count,
                "available_label_count": available_label_count,
                "best_similarity": 0.0,
                "correction_status": "no_similar_residual_samples",
                **quality_diag,
            }
        all_neighbors.sort(key=lambda item: item[0], reverse=True)
        selected_before_filter = all_neighbors[: max(1, min(self.k, len(all_neighbors)))]
        eligible_neighbors.sort(key=lambda item: item[0], reverse=True)
        selected = eligible_neighbors[: max(1, min(self.k, len(eligible_neighbors)))]
        selected_ids = {id(sample) for _weight, sample, _rssi, _geo, _dist in selected}
        selected_weights = {id(sample): weight for weight, sample, _rssi, _geo, _dist in selected}
        before_filter_ids = {id(sample) for _weight, sample, _rssi, _geo, _dist in selected_before_filter}
        selected_diag_rows = []
        seen_ids = set()
        for similarity, sample, rssi_dist, _geo_dist, _dist_dist in selected_before_filter + selected:
            sample_id = id(sample)
            if sample_id in seen_ids:
                continue
            seen_ids.add(sample_id)
            participates = sample_id in selected_ids
            gate_weight = float(sample.get("residual_quality_weight", 1.0) or 0.0)
            display_similarity = (
                similarity / gate_weight
                if sample_id not in before_filter_ids and gate_weight > 0.0
                else similarity
            )
            selected_diag_rows.append(
                {
                    "label": sample.get("label") or "-",
                    "batch_id": sample.get("batch_id") or "-",
                    "true_pos": sample.get("true_pos"),
                    "baseline_pos": sample.get("geo_pos"),
                    "residual": sample.get("delta"),
                    "residual_norm": round(float(sample.get("residual_norm")), 2),
                    "feature_distance": round(float(rssi_dist), 3) if rssi_dist is not None else None,
                    "similarity": round(float(display_similarity), 5),
                    "weight": round(float(selected_weights.get(sample_id, 0.0)), 5),
                    "quality": sample.get("quality") or "-",
                    "sample_match": sample.get("compatibility_status") or "-",
                    "sample_match_weight": round(float(sample.get("compatibility_weight", 1.0) or 1.0), 2),
                    "participates_in_correction": participates,
                    "gate_reason": sample.get("residual_quality_reason") or "-",
                }
            )
        selected_norms = [
            float(sample.get("residual_norm"))
            for _similarity, sample, _rssi, _geo, _dist in selected_before_filter
            if sample.get("residual_norm") is not None
        ]
        quality_diag.update(
            {
                "selected_residual_samples": selected_diag_rows,
                "residual_selected_count_before_filter": len(selected_before_filter),
                "residual_selected_count_after_filter": len(selected),
                "residual_excluded_by_large_delta_count": sum(
                    1
                    for _similarity, sample, _rssi, _geo, _dist in selected_before_filter
                    if sample.get("residual_quality_gate") == "excluded"
                ),
                "residual_max_norm_in_selected": round(max(selected_norms), 2) if selected_norms else None,
            }
        )
        if not selected:
            return {
                "delta_hat": None,
                "confidence_corr": 0.0,
                "used_sample_count": 0,
                "selected_sample_count": 0,
                "available_sample_count": available_sample_count,
                "available_label_count": available_label_count,
                "best_similarity": selected_before_filter[0][0] if selected_before_filter else 0.0,
                "correction_status": "residual_samples_filtered_out",
                **quality_diag,
            }
        weight_sum = sum(weight for weight, _sample, _rssi, _geo, _dist in selected)
        if weight_sum <= 0.0:
            return {
                "delta_hat": None,
                "confidence_corr": 0.0,
                "used_sample_count": 0,
                "selected_sample_count": 0,
                "available_sample_count": available_sample_count,
                "available_label_count": available_label_count,
                "best_similarity": 0.0,
                "correction_status": "zero_residual_weight",
                **quality_diag,
            }
        dx = sum(weight * sample["delta"][0] for weight, sample, _rssi, _geo, _dist in selected) / weight_sum
        dy = sum(weight * sample["delta"][1] for weight, sample, _rssi, _geo, _dist in selected) / weight_sum
        dz = sum(weight * sample["delta"][2] for weight, sample, _rssi, _geo, _dist in selected) / weight_sum
        best_similarity = selected[0][0]
        count_factor = min(1.0, len(selected) / 4.0)
        confidence = max(0.0, min(0.55, best_similarity * 0.42 + count_factor * 0.18))
        return {
            "delta_hat": (dx, dy, dz),
            "confidence_corr": confidence,
            "used_sample_count": len(selected),
            "selected_sample_count": len(selected),
            "available_sample_count": available_sample_count,
            "available_label_count": available_label_count,
            "best_similarity": best_similarity,
            "correction_status": "residual_correction_ready",
            **quality_diag,
        }


class FusionRssiLocator(BaseLocator):
    """Fusion locator: 3D geometric RSSI primary + 3D WCL fallback + residual hook."""

    def __init__(self, anchors, calibration_path, knn_locator, k=3, min_samples=3, scene_profile_provider=None):
        self.anchors = anchors
        self.path = Path(calibration_path)
        if not self.path.is_absolute():
            self.path = Path(__file__).resolve().parent / self.path
        self.knn_locator = knn_locator
        self.k = k
        self.min_samples = min_samples
        self.scene_profile_provider = scene_profile_provider
        self.residual_samples = []
        self.smoothed = None
        self.last_status = "fusion waiting"
        self.scene_stats = {}
        self.geo_locator = Geometric3DRssiLocator(anchors)
        self.surface_geo_locator = GeometricRssiLocator(anchors)
        self.residual_model = ResidualCorrectionModel(
            anchors,
            calibration_path,
            scene_profile_provider=scene_profile_provider,
            k=max(3, k),
        )
        self.load_samples()

    def _current_scene_profile(self):
        if callable(self.scene_profile_provider):
            try:
                return self.scene_profile_provider() or {}
            except Exception:
                return {}
        return {}

    @staticmethod
    def _batch_key(row):
        batch_id = (row.get("batch_id") or "").strip()
        if batch_id:
            return batch_id
        return "|".join(
            [
                (row.get("label") or "").strip(),
                str(row.get("known_wall_x") or ""),
                str(row.get("known_wall_z") or ""),
                str(row.get("timestamp") or ""),
            ]
        )

    def _sample_vector_from_row(self, row):
        vector = []
        for anchor in self.anchors:
            idx = anchor_index(anchor.name)
            value = row.get(f"mean_a{idx}") if idx else None
            if value in (None, ""):
                value = row.get(f"a{idx}") if idx else None
            try:
                rssi = float(value)
            except (TypeError, ValueError):
                rssi = None
            vector.append(rssi if rssi is not None and math.isfinite(rssi) else None)
        return vector

    def load_samples(self):
        self.residual_samples = []
        stats = {
            "current_rows": 0,
            "current_batches": 0,
            "current_points": 0,
            "exact_scene_sample_count": 0,
            "compatible_scene_sample_count": 0,
            "legacy_compatible_sample_count": 0,
            "incompatible_sample_count": 0,
            "knn_usable_sample_count": 0,
            "sample_match_policy": SAMPLE_MATCH_POLICY,
            "sample_compatibility_reason": "-",
            "legacy_rows": 0,
            "other_scene_rows": 0,
            "correction_rows": 0,
            "layout_mismatch_rows": 0,
            "out_of_area_rows": 0,
            "invalid_rssi_rows": 0,
            "invalid_centroid_rows": 0,
        }
        profile = self._current_scene_profile()
        area_width = profile.get("area_width_cm")
        area_height = profile.get("area_height_cm")
        seen_batches = set()
        current_points = set()
        if not self.path.exists():
            self.scene_stats = stats
            self.last_status = "fusion样本不足：calibration_samples.csv 不存在"
            return
        try:
            with self.path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                for row in reader:
                    sample_type = (row.get("sample_type") or "grid_calibration").strip()
                    if sample_type == "correction":
                        stats["correction_rows"] += 1
                        continue
                    if sample_type != "grid_calibration":
                        continue
                    match_status, match_weight, match_reason = calibration_sample_compatibility(
                        row, profile, self.anchors
                    )
                    if match_status == "incompatible_layout":
                        stats["incompatible_sample_count"] += 1
                        if match_reason == "sample_position_out_of_area":
                            stats["out_of_area_rows"] += 1
                        elif match_reason in ("named_anchor_coordinate_mismatch", "anchor_layout_unverifiable_or_mismatch"):
                            stats["layout_mismatch_rows"] += 1
                        else:
                            stats["other_scene_rows"] += 1
                        continue
                    if match_status == "exact_match":
                        stats["exact_scene_sample_count"] += 1
                    elif match_status == "compatible_layout":
                        stats["compatible_scene_sample_count"] += 1
                    else:
                        stats["legacy_rows"] += 1
                        stats["legacy_compatible_sample_count"] += 1
                    try:
                        true_x = float(row.get("known_wall_x", ""))
                        true_z = float(row.get("known_wall_z", ""))
                    except (TypeError, ValueError):
                        continue
                    if area_width and (true_x < -1.0 or true_x > float(area_width) + 1.0):
                        stats["out_of_area_rows"] += 1
                        continue
                    if area_height and (true_z < -1.0 or true_z > float(area_height) + 1.0):
                        stats["out_of_area_rows"] += 1
                        continue
                    vector = self._sample_vector_from_row(row)
                    if sum(1 for value in vector if value is not None) < 2:
                        stats["invalid_rssi_rows"] += 1
                        continue
                    batch_key = self._batch_key(row)
                    if batch_key in seen_batches:
                        continue
                    wcl = _compute_weighted_centroid_stateless(
                        vector,
                        self.anchors,
                        area_width=area_width,
                        area_height=area_height,
                    )
                    if wcl is None:
                        stats["invalid_centroid_rows"] += 1
                        continue
                    seen_batches.add(batch_key)
                    current_points.add(((row.get("label") or "").strip(), round(true_x, 3), round(true_z, 3)))
                    self.residual_samples.append(
                        {
                            "vector": vector,
                            "true_pos": (true_x, true_z),
                            "wcl_pos": (wcl["wall_x"], wcl["wall_z"]),
                            "delta": (true_x - wcl["wall_x"], true_z - wcl["wall_z"]),
                            "valid_frames": get_int(row, "valid_frames", 0) or 0,
                            "quality_hint": row.get("quality_hint", ""),
                            "label": row.get("label", ""),
                            "batch_id": row.get("batch_id", ""),
                            "compatibility_status": match_status,
                            "compatibility_weight": match_weight,
                            "compatibility_reason": match_reason,
                        }
                    )
                    stats["current_rows"] += 1
            stats["current_batches"] = len(seen_batches)
            stats["current_points"] = len(current_points)
            stats["knn_usable_sample_count"] = stats["current_rows"]
            stats["sample_compatibility_reason"] = "grid_size ignored; same named anchor layout accepted"
            self.scene_stats = stats
            self.last_status = (
                f"fusion残差样本：{len(self.residual_samples)}批/{stats['current_points']}点；"
                f"精确匹配{stats['exact_scene_sample_count']}行，布局兼容{stats['compatible_scene_sample_count']}行，"
                f"不兼容排除{stats['incompatible_sample_count']}行"
            )
        except Exception as exc:
            self.residual_samples = []
            self.scene_stats = stats
            self.last_status = f"fusion load error: {exc}"

    def reset(self):
        self.smoothed = None
        self.geo_locator.reset()
        self.surface_geo_locator.reset()
        self.residual_model.reset()
        self.knn_locator.reset()
        self.load_samples()

    def _surface_pos3_from_wall(self, wall_x, wall_z):
        if is_ground_area(SURFACE_AREA_TYPE):
            return float(wall_x), float(wall_z), 0.0
        if is_wall_area(SURFACE_AREA_TYPE):
            return float(wall_x), DEFAULT_Y, float(wall_z)
        return float(wall_x), DEFAULT_Y, float(wall_z)

    def _surface_extent_diag(self):
        profile = self._current_scene_profile()
        width = safe_float_or_none(profile.get("area_width_cm")) or 0.0
        height = safe_float_or_none(profile.get("area_height_cm")) or 0.0
        diag = math.hypot(width, height) if width > 0.0 and height > 0.0 else 160.0
        return width, height, max(80.0, diag)

    def _surface_bounds_state(self, result):
        width, height, _diag = self._surface_extent_diag()
        if not self._is_result_3d_valid(result) or width <= 0.0 or height <= 0.0:
            return False, False
        inside_sample, _inside_soft, inside_hard = self._surface_area_membership(result)
        return not inside_sample, not inside_hard

    def _surface_uv_from_result(self, result):
        if not self._is_result_3d_valid(result):
            return None
        try:
            u = float(result["pos_x"])
            v = float(result["pos_y"]) if is_ground_area(SURFACE_AREA_TYPE) else float(result["pos_z"])
        except (TypeError, ValueError):
            return None
        return (u, v) if math.isfinite(u) and math.isfinite(v) else None

    def _surface_inside_state(self, result):
        width, height, _diag = self._surface_extent_diag()
        uv = self._surface_uv_from_result(result)
        if uv is None or width <= 0.0 or height <= 0.0:
            return False, False
        u, v = uv
        margin = max(4.0, min(width, height) * 0.08)
        inside = 0.0 <= u <= width and 0.0 <= v <= height
        slight = -margin <= u <= width + margin and -margin <= v <= height + margin
        return inside, slight

    def _surface_soft_display_bounds(self):
        width, height, _diag = self._surface_extent_diag()
        margin_u = max(20.0, width * 0.5) if width > 0.0 else 80.0
        margin_v = max(20.0, height * 0.5) if height > 0.0 else 80.0
        return -margin_u, width + margin_u, -margin_v, height + margin_v

    def _surface_hard_safety_bounds(self):
        width, height, _diag = self._surface_extent_diag()
        margin_u = max(60.0, width * 1.5) if width > 0.0 else 200.0
        margin_v = max(60.0, height * 1.5) if height > 0.0 else 200.0
        return -margin_u, width + margin_u, -margin_v, height + margin_v

    def _surface_extended_bounds(self):
        """Backward-compatible name for the normal outside display region."""
        return self._surface_soft_display_bounds()

    def _surface_area_membership(self, result):
        width, height, _diag = self._surface_extent_diag()
        uv = self._surface_uv_from_result(result)
        if uv is None or width <= 0.0 or height <= 0.0:
            return False, False, False
        u, v = uv
        soft_min_u, soft_max_u, soft_min_v, soft_max_v = self._surface_soft_display_bounds()
        hard_min_u, hard_max_u, hard_min_v, hard_max_v = self._surface_hard_safety_bounds()
        return (
            0.0 <= u <= width and 0.0 <= v <= height,
            soft_min_u <= u <= soft_max_u and soft_min_v <= v <= soft_max_v,
            hard_min_u <= u <= hard_max_u and hard_min_v <= v <= hard_max_v,
        )

    def _surface_outside_distance(self, result):
        width, height, _diag = self._surface_extent_diag()
        uv = self._surface_uv_from_result(result)
        if uv is None or width <= 0.0 or height <= 0.0:
            return None
        u, v = uv
        outside_u = max(0.0, -u, u - width)
        outside_v = max(0.0, -v, v - height)
        return math.hypot(outside_u, outside_v)

    def _surface_geo_anchor_diagnostics(self, geo_result):
        anchor_layout = {}
        geometric_distances = {}
        range_residuals = {}
        solver_weights = dict(geo_result.get("geo_anchor_weights") or {}) if isinstance(geo_result, dict) else {}
        conflicts = []
        suspect_anchors = set()
        suspect_reasons = []
        estimated = geo_result.get("estimated_distances") or {} if isinstance(geo_result, dict) else {}
        used = set(geo_result.get("used_anchors") or []) if isinstance(geo_result, dict) else set()
        valid_geo = self._is_result_3d_valid(geo_result)
        for anchor in self.anchors:
            xyz = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            anchor_layout[anchor.name] = tuple(round(float(value), 2) for value in xyz)
            if not valid_geo:
                continue
            distance = math.sqrt(
                (float(geo_result["pos_x"]) - xyz[0]) ** 2
                + (float(geo_result["pos_y"]) - xyz[1]) ** 2
                + (float(geo_result["pos_z"]) - xyz[2]) ** 2
            )
            geometric_distances[anchor.name] = round(distance, 2)
            if anchor.name in used and anchor.name not in solver_weights:
                solver_weights[anchor.name] = 1.0
            try:
                estimate = float(estimated.get(anchor.name))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(estimate):
                continue
            range_residuals[anchor.name] = round(distance - estimate, 2)
            if estimate <= 20.0 and distance - estimate > max(30.0, estimate * 2.0):
                conflicts.append(
                    f"{anchor.name}(estimated={estimate:.1f}cm, geometric={distance:.1f}cm)"
                )
            if abs(distance - estimate) > 55.0:
                suspect_anchors.add(anchor.name)
                suspect_reasons.append(
                    f"{anchor.name}:range_residual={distance - estimate:.1f}cm"
                )
        for name in geo_result.get("geo_excluded_anchors", []) if isinstance(geo_result, dict) else []:
            suspect_anchors.add(name)
            suspect_reasons.append(f"{name}:robust_reweighted_conflict")
        solver_uses_unit_weights = False
        if solver_weights:
            try:
                solver_uses_unit_weights = all(
                    abs(float(weight) - 1.0) <= 1e-6 for weight in solver_weights.values()
                )
            except (TypeError, ValueError):
                solver_uses_unit_weights = False
        return {
            "anchor_layout": anchor_layout,
            "geo_anchor_distances": geometric_distances,
            "geo_range_residuals": range_residuals,
            "geo_solver_weights": solver_weights,
            "geo_solver_weight_mode": (
                geo_result.get("geo_solver_weight_mode", "unweighted_linear_least_squares")
                if isinstance(geo_result, dict)
                else "-"
            ),
            "geo_excluded_anchors": geo_result.get("geo_excluded_anchors", []) if isinstance(geo_result, dict) else [],
            "close_anchor_used": geo_result.get("close_anchor_used", []) if isinstance(geo_result, dict) else [],
            "robust_geo_improved": geo_result.get("robust_geo_improved", False) if isinstance(geo_result, dict) else False,
            "robust_geo_reason": geo_result.get("robust_geo_reason", "-") if isinstance(geo_result, dict) else "-",
            "raw_unweighted_geo": geo_result.get("raw_unweighted_geo") if isinstance(geo_result, dict) else None,
            "raw_unweighted_residual_cm": geo_result.get("raw_unweighted_residual_cm") if isinstance(geo_result, dict) else None,
            "residual_rms_unweighted_cm": geo_result.get("residual_rms_unweighted_cm") if isinstance(geo_result, dict) else None,
            "close_anchor_conflict": "; ".join(conflicts) if conflicts else "-",
            "distance_conversion_details": geo_result.get("distance_conversion_details", {}) if isinstance(geo_result, dict) else {},
            "anchor_frame_states": geo_result.get("anchor_frame_states", {}) if isinstance(geo_result, dict) else {},
            "stale_anchor_warning": geo_result.get("stale_anchor_warning", "-") if isinstance(geo_result, dict) else "-",
            "pairwise_geometry_checks": geo_result.get("pairwise_geometry_checks", []) if isinstance(geo_result, dict) else [],
            "impossible_pairs": geo_result.get("impossible_pairs", []) if isinstance(geo_result, dict) else [],
            "pairwise_contradiction_summary": geo_result.get("pairwise_contradiction_summary", "-") if isinstance(geo_result, dict) else "-",
            "strongest_rssi_anchor": geo_result.get("strongest_rssi_anchor", "-") if isinstance(geo_result, dict) else "-",
            "nearest_estimated_anchor": geo_result.get("nearest_estimated_anchor", "-") if isinstance(geo_result, dict) else "-",
            "close_anchor_geometry_conflict": geo_result.get("close_anchor_geometry_conflict", "-") if isinstance(geo_result, dict) else "-",
            "raw_close_anchor_geometry_conflict": geo_result.get("raw_close_anchor_geometry_conflict", "-") if isinstance(geo_result, dict) else "-",
            "surface_solver_uses_unit_weights": solver_uses_unit_weights,
            "suspect_anchor": ",".join(sorted(suspect_anchors)) if suspect_anchors else "-",
            "suspect_reason": "; ".join(dict.fromkeys(suspect_reasons)) if suspect_reasons else "-",
        }

    def _residual_sample_support_label(self):
        width, height, _diag = self._surface_extent_diag()
        samples = getattr(self.residual_model, "samples", []) or []
        if not samples:
            return "none"
        if width <= 0.0 or height <= 0.0:
            return "unknown"
        for sample in samples:
            true_pos = sample.get("true_pos")
            if not true_pos or len(true_pos) < 3:
                return "unknown"
            u = float(true_pos[0])
            v = float(true_pos[1]) if is_ground_area(SURFACE_AREA_TYPE) else float(true_pos[2])
            if not (0.0 <= u <= width and 0.0 <= v <= height):
                return "includes_outside"
        return "inside_only"

    def _surface_distance_between(self, left, right):
        if not (self._is_result_3d_valid(left) and self._is_result_3d_valid(right)):
            return None
        try:
            left_u = float(left["pos_x"])
            left_v = float(left["pos_y"]) if is_ground_area(SURFACE_AREA_TYPE) else float(left["pos_z"])
            right_u = float(right["pos_x"])
            right_v = float(right["pos_y"]) if is_ground_area(SURFACE_AREA_TYPE) else float(right["pos_z"])
        except (TypeError, ValueError):
            return None
        return math.hypot(left_u - right_u, left_v - right_v)

    def _surface_rssi_std(self, frame):
        values = []
        for anchor in self.anchors:
            idx = anchor_index(anchor.name)
            value = get_float(frame, f"A{idx}") if idx else None
            state = str(frame.get(f"S{idx}", "GOOD") or "GOOD").upper() if idx else "LOST"
            if value is not None and state not in ("LOST", "MISS"):
                values.append(float(value))
        if len(values) < 4:
            return None
        avg = sum(values) / len(values)
        return math.sqrt(sum((value - avg) ** 2 for value in values) / len(values))

    def _apply_surface_geo_dynamic_weight_gate(self, frame, geo_result, wcl_result, confidence_geo, gate_reason, outside_hard_safety):
        reasons = []
        geo_wcl_distance = self._surface_distance_between(geo_result, wcl_result)
        _width, _height, diag = self._surface_extent_diag()
        p_geo_inside, p_geo_slight = self._surface_inside_state(geo_result)
        _inside_sample, p_geo_inside_soft, p_geo_inside_hard = self._surface_area_membership(geo_result)
        if outside_hard_safety or not p_geo_inside_hard:
            return 0.0, "hard_safety_exceeded", geo_wcl_distance
        if not p_geo_inside:
            if p_geo_slight:
                confidence_geo = min(confidence_geo * 0.72, 0.46)
                reasons.append("p_geo_slightly_outside_allowed_with_penalty")
            elif p_geo_inside_soft:
                confidence_geo = min(confidence_geo * 0.45, 0.30)
                reasons.append("p_geo_outside_allowed_with_penalty")
            else:
                confidence_geo = min(confidence_geo * 0.22, 0.12)
                reasons.append("p_geo_outside_soft_display_strong_penalty")
        if geo_wcl_distance is not None:
            if geo_wcl_distance > diag * 0.70:
                if not p_geo_inside:
                    confidence_geo *= 0.30
                    reasons.append("geo_wcl_disagree_outside_hard_penalty")
                else:
                    confidence_geo *= 0.25
                    reasons.append("geo_wcl_disagree_hard")
            elif geo_wcl_distance > diag * 0.35:
                if not p_geo_inside:
                    confidence_geo *= 0.55
                    reasons.append("geo_wcl_disagree_outside_soft_penalty")
                else:
                    confidence_geo *= 0.25
                    reasons.append("geo_wcl_disagree_hard")
            elif geo_wcl_distance > diag * 0.25:
                confidence_geo *= 0.55
                reasons.append("geo_wcl_disagree_soft")
        if self.smoothed is not None and self._is_result_3d_valid(geo_result):
            stable_probe = {"pos_x": self.smoothed[0], "pos_y": self.smoothed[1], "pos_z": self.smoothed[2]}
            stable_distance = self._surface_distance_between(geo_result, stable_probe)
            if stable_distance is not None:
                if stable_distance > diag * 0.95:
                    confidence_geo *= 0.35
                    reasons.append("geo_jump_from_stable_hard")
                elif stable_distance > diag * 0.55:
                    confidence_geo *= 0.65
                    reasons.append("geo_jump_from_stable_soft")
        rssi_std = self._surface_rssi_std(frame)
        if rssi_std is not None and rssi_std <= 4.0:
            confidence_geo *= 0.72
            reasons.append(f"rssi_center_ambiguous_std={rssi_std:.1f}")
        if confidence_geo <= 0.08 and reasons:
            confidence_geo = 0.0
        if reasons:
            gate_reason = f"{gate_reason}+{'+'.join(reasons)}"
        return max(0.0, min(0.88, confidence_geo)), gate_reason, geo_wcl_distance

    def _wcl_surface_from_frame(self, frame):
        weighted_u = 0.0
        weighted_v = 0.0
        total_weight = 0.0
        used = []
        quality_parts = []
        width, height, _diag = self._surface_extent_diag()
        for anchor in self.anchors:
            snap = anchor_snapshot(frame, anchor)
            weight = rssi_weight(
                snap["rssi"],
                snap["conf"],
                snap["state"],
                snap["valid"] == 1,
                snap["age"],
            )
            if weight <= 0.0:
                continue
            ax, ay, az = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            surface_u = ax
            surface_v = ay if is_ground_area(SURFACE_AREA_TYPE) else az
            weighted_u += surface_u * weight
            weighted_v += surface_v * weight
            total_weight += weight
            used.append(anchor.name)
            state_factor = 1.0 if snap["state"] == "GOOD" else 0.55
            valid_factor = 1.0 if snap["valid"] == 1 else 0.65
            age_factor = 1.0 if snap["age"] is None else max(0.1, min(1.0, math.exp(-float(snap["age"]) / 8.0)))
            quality_parts.append((float(snap["conf"] or 0) / 100.0) * state_factor * valid_factor * age_factor)
        if len(used) < 2 or total_weight <= 0.0:
            return None
        wall_x = weighted_u / total_weight
        wall_z = weighted_v / total_weight
        if width > 0.0:
            wall_x = max(0.0, min(width, wall_x))
        if height > 0.0:
            wall_z = max(0.0, min(height, wall_z))
        pos_x, pos_y, pos_z = self._surface_pos3_from_wall(wall_x, wall_z)
        quality = int(round(100.0 * sum(quality_parts) / max(1, len(self.anchors))))
        return {
            "wall_x": wall_x,
            "wall_z": wall_z,
            "pos_x": pos_x,
            "pos_y": pos_y,
            "pos_z": pos_z,
            "quality": max(10, min(75, quality)),
            "valid_count": len(used),
            "used_anchors": used,
            "algorithm": "fusion_surface_wcl_fallback",
            "status": "表面 RSSI 质心兜底",
        }

    def _knn_surface_candidate(self, frame, geo_result=None):
        """Return a scene-matched KNN surface candidate without accepting its WCL fallback."""
        knn_result = self.knn_locator.locate(frame)
        support = dict(getattr(self.knn_locator, "scene_stats", {}) or {})
        neighbors = knn_result.get("knn_neighbors", []) if isinstance(knn_result, dict) else []
        if not isinstance(knn_result, dict):
            return None, 0.0, neighbors, support, "knn_no_result"
        algorithm = str(knn_result.get("algorithm", ""))
        if not algorithm.startswith("fingerprint_knn("):
            reason = knn_result.get("knn_reject_reason") or "knn_fallback_not_candidate"
            return None, 0.0, neighbors, support, reason
        try:
            smoothed_wall_x = float(knn_result.get("wall_x"))
            smoothed_wall_z = float(knn_result.get("wall_z"))
            raw_wall_pos = knn_result.get("knn_raw_wall_pos") or (smoothed_wall_x, smoothed_wall_z)
            wall_x = float(raw_wall_pos[0])
            wall_z = float(raw_wall_pos[1])
        except (TypeError, ValueError, IndexError):
            return None, 0.0, neighbors, support, "knn_invalid_position"
        if not (math.isfinite(wall_x) and math.isfinite(wall_z)):
            return None, 0.0, neighbors, support, "knn_invalid_position"
        pos_x, pos_y, pos_z = self._surface_pos3_from_wall(wall_x, wall_z)
        smoothed_pos_x, smoothed_pos_y, smoothed_pos_z = self._surface_pos3_from_wall(
            smoothed_wall_x, smoothed_wall_z
        )
        candidate = knn_result.copy()
        candidate.update(
            {
                "wall_x": wall_x,
                "wall_z": wall_z,
                "pos_x": pos_x,
                "pos_y": pos_y,
                "pos_z": pos_z,
                "estimated_distances": (
                    geo_result.get("estimated_distances", {}) if isinstance(geo_result, dict) else {}
                ),
                "p_knn_raw": (pos_x, pos_y, pos_z),
                "p_knn_smoothed": (smoothed_pos_x, smoothed_pos_y, smoothed_pos_z),
                "knn_fusion_position_source": "raw_current_frame",
            }
        )
        try:
            nearest = float(candidate.get("knn_nearest_feature_distance"))
        except (TypeError, ValueError):
            return candidate, 0.0, neighbors, support, "knn_missing_similarity"
        if not math.isfinite(nearest):
            return candidate, 0.0, neighbors, support, "knn_missing_similarity"
        quality = max(0.0, min(1.0, float(candidate.get("quality", 0) or 0) / 95.0))
        points = int(support.get("current_points", 0) or 0)
        batches = int(support.get("current_batches", 0) or 0)
        if points < self.min_samples or batches < self.min_samples:
            return candidate, 0.0, neighbors, support, "knn_not_enough_current_scene_support"
        if nearest > 12.0:
            return candidate, 0.0, neighbors, support, f"knn_similarity_low:{nearest:.1f}"
        similarity = max(0.0, min(1.0, 1.0 - nearest / 14.0))
        confidence = min(0.52, (0.12 + 0.43 * similarity) * max(0.45, quality))
        if points < 9:
            confidence *= 0.70
            reason = "knn_local_support_limited"
        else:
            reason = "knn_scene_match_high_similarity"
        return candidate, max(0.0, confidence), neighbors, support, reason

    def _apply_knn_consistency_gate(self, knn_result, confidence_knn, knn_neighbors, geo_result, p_geo_trusted):
        """Reduce a KNN candidate that disagrees with reliable geometric evidence."""
        confidence_before = max(0.0, float(confidence_knn or 0.0))
        confidence_after = confidence_before
        knn_geo_distance_cm = self._surface_distance_between(knn_result, geo_result)
        knn_close_anchor_conflict = "-"
        knn_neighbor_spread_cm = None
        reasons = []
        geo_gate = "geo_not_trusted_no_gate"
        if not self._is_result_3d_valid(knn_result) or confidence_before <= 0.0:
            return confidence_after, {
                "confidence_knn_before_gate": confidence_before,
                "confidence_knn_after_gate": confidence_after,
                "knn_geo_distance_cm": knn_geo_distance_cm,
                "knn_geo_consistency_gate": "knn_candidate_unavailable",
                "knn_close_anchor_conflict": knn_close_anchor_conflict,
                "knn_neighbor_spread_cm": knn_neighbor_spread_cm,
                "knn_neighbor_spread_gate": "not_evaluated",
                "knn_gate_reason": "knn_candidate_unavailable",
            }
        if p_geo_trusted and knn_geo_distance_cm is not None:
            if knn_geo_distance_cm > 50.0:
                confidence_after = 0.0
                geo_gate = "knn_geo_distance_over_50_rejected"
                reasons.append(geo_gate)
            elif knn_geo_distance_cm > 35.0:
                confidence_after *= 0.25
                geo_gate = "knn_geo_distance_over_35_downweighted"
                reasons.append(geo_gate)
            else:
                geo_gate = "knn_geo_consistent"

        if isinstance(geo_result, dict):
            nearest_anchor = str(geo_result.get("nearest_estimated_anchor") or "")
            estimated_distances = geo_result.get("estimated_distances") or {}
            try:
                nearest_distance = float(estimated_distances.get(nearest_anchor))
            except (TypeError, ValueError):
                nearest_distance = None
            if nearest_anchor and nearest_distance is not None and math.isfinite(nearest_distance) and nearest_distance <= 20.0:
                target_anchor = next((anchor for anchor in self.anchors if anchor.name == nearest_anchor), None)
                if target_anchor is not None:
                    ax, ay, az = anchor_xyz(target_anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
                    anchor_probe = {"pos_x": ax, "pos_y": ay, "pos_z": az}
                    knn_anchor_distance = self._surface_distance_between(knn_result, anchor_probe)
                    if knn_anchor_distance is not None and knn_anchor_distance > 40.0:
                        confidence_after = 0.0
                        knn_close_anchor_conflict = (
                            f"{nearest_anchor}(estimated={nearest_distance:.1f}cm,"
                            f" knn_distance={knn_anchor_distance:.1f}cm)"
                        )
                        reasons.append("knn_close_anchor_conflict")

        neighbor_coords = []
        for neighbor in knn_neighbors or []:
            try:
                u = float(neighbor.get("wall_x"))
                v = float(neighbor.get("wall_z"))
            except (AttributeError, TypeError, ValueError):
                continue
            if math.isfinite(u) and math.isfinite(v):
                neighbor_coords.append((u, v))
        neighbor_spread_gate = "knn_neighbor_spread_ok"
        if len(neighbor_coords) >= 2:
            span_u = max(point[0] for point in neighbor_coords) - min(point[0] for point in neighbor_coords)
            span_v = max(point[1] for point in neighbor_coords) - min(point[1] for point in neighbor_coords)
            knn_neighbor_spread_cm = max(span_u, span_v)
            if knn_neighbor_spread_cm > 60.0:
                confidence_after *= 0.35
                neighbor_spread_gate = "knn_neighbor_spread_over_60_downweighted"
                reasons.append(neighbor_spread_gate)
        if confidence_after < 0.02:
            confidence_after = 0.0
        return confidence_after, {
            "confidence_knn_before_gate": confidence_before,
            "confidence_knn_after_gate": confidence_after,
            "knn_geo_distance_cm": knn_geo_distance_cm,
            "knn_geo_consistency_gate": geo_gate,
            "knn_close_anchor_conflict": knn_close_anchor_conflict,
            "knn_neighbor_spread_cm": knn_neighbor_spread_cm,
            "knn_neighbor_spread_gate": neighbor_spread_gate,
            "knn_gate_reason": "+".join(reasons) if reasons else "knn_consistent",
        }

    def _knn_confidence_level(self, knn_result, confidence_knn, knn_neighbors, support, gate_detail):
        """Classify a gated KNN candidate before it is allowed to dominate fusion."""
        confidence = max(0.0, float(confidence_knn or 0.0))
        try:
            nearest_feature_distance = float(knn_result.get("knn_nearest_feature_distance"))
        except (AttributeError, TypeError, ValueError):
            nearest_feature_distance = None
        if nearest_feature_distance is not None and not math.isfinite(nearest_feature_distance):
            nearest_feature_distance = None
        rows = int(support.get("current_rows", support.get("knn_usable_sample_count", 0)) or 0)
        points = int(support.get("current_points", 0) or 0)
        density_score = max(
            min(1.0, rows / 60.0),
            min(1.0, points / 9.0),
        )
        spread = gate_detail.get("knn_neighbor_spread_cm")
        try:
            spread = float(spread) if spread is not None else None
        except (TypeError, ValueError):
            spread = None
        if spread is None:
            consistency_score = 0.45
        elif spread <= 10.0:
            consistency_score = 1.0
        elif spread <= 20.0:
            consistency_score = 0.88
        elif spread <= 40.0:
            consistency_score = 0.62
        else:
            consistency_score = 0.20
        neighbor_positions = set()
        for neighbor in knn_neighbors or []:
            try:
                neighbor_positions.add(
                    (round(float(neighbor.get("wall_x")), 3), round(float(neighbor.get("wall_z")), 3))
                )
            except (AttributeError, TypeError, ValueError):
                continue
        same_point_neighbors = len(neighbor_positions) == 1 and len(knn_neighbors or []) >= 2
        if same_point_neighbors:
            consistency_score = 1.0
        if nearest_feature_distance is None:
            feature_score = 0.0
        else:
            feature_score = max(0.0, min(1.0, 1.0 - nearest_feature_distance / 12.0))
        gate_reason = str(gate_detail.get("knn_gate_reason", "-"))
        close_anchor_conflict = str(gate_detail.get("knn_close_anchor_conflict", "-")) != "-"
        rejected = (
            not self._is_result_3d_valid(knn_result)
            or confidence <= 0.0
            or close_anchor_conflict
            or "rejected" in gate_reason
            or "conflict" in gate_reason
        )
        if rejected:
            level = "rejected"
            reason = gate_reason if gate_reason not in ("", "-") else "knn_candidate_rejected"
        elif (
            density_score >= 0.85
            and consistency_score >= 0.85
            and feature_score >= 0.35
        ):
            level = "high"
            reason = "dense_samples_concentrated_neighbors_high_similarity"
        elif density_score >= 0.35 and consistency_score >= 0.45 and feature_score >= 0.18:
            level = "medium"
            reason = "usable_samples_moderate_similarity"
        else:
            level = "low"
            reason = "sparse_or_weakly_matched_neighbors"
        return {
            "knn_confidence_level": level,
            "knn_confidence_reason": reason,
            "knn_density_score": round(density_score, 3),
            "knn_neighbor_consistency_score": round(consistency_score, 3),
            "knn_feature_similarity_score": round(feature_score, 3),
            "knn_neighbor_same_point": same_point_neighbors,
            "knn_nearest_feature_distance": nearest_feature_distance,
        }

    def _apply_adaptive_knn_fusion_weights(
        self,
        confidence_geo,
        confidence_wcl,
        confidence_knn,
        confidence_corr,
        geo_result,
        wcl_result,
        knn_result,
        p_corr,
        knn_confidence_detail,
    ):
        """Promote reliable in-sample KNN results while retaining geometric fallbacks."""
        c_geo = max(0.0, float(confidence_geo or 0.0))
        c_wcl = max(0.0, float(confidence_wcl or 0.0))
        c_knn_before = max(0.0, float(confidence_knn or 0.0))
        c_knn = c_knn_before
        c_corr = max(0.0, float(confidence_corr or 0.0))
        level = str(knn_confidence_detail.get("knn_confidence_level", "rejected"))
        geo_knn_distance = self._surface_distance_between(geo_result, knn_result)
        corr_knn_distance = self._surface_distance_between(p_corr, knn_result)
        detail = {
            "fusion_mode": "geo_dominant" if c_geo > 0.0 else "fallback",
            "fusion_mode_reason": "knn_not_high_confidence",
            "knn_weight_boost_reason": "-",
            "confidence_knn_before_boost": c_knn_before,
            "confidence_knn_after_boost": c_knn_before,
            "geo_capped_by_knn": False,
            "corr_capped_by_knn": False,
            "wcl_capped_by_knn": False,
            "geo_knn_distance_cm": geo_knn_distance,
            "corr_knn_distance_cm": corr_knn_distance,
        }
        if level == "high" and self._is_result_3d_valid(knn_result) and c_knn > 0.0:
            detail["fusion_mode"] = "knn_dominant"
            detail["fusion_mode_reason"] = "dense_concentrated_high_similarity_knn"
            detail["knn_weight_boost_reason"] = "high_confidence_in_sample_region"
            c_knn = min(0.95, max(0.72, c_knn * 1.85))
            if c_wcl > 0.10:
                c_wcl = 0.10
                detail["wcl_capped_by_knn"] = True
            geo_cap = 0.35
            if geo_knn_distance is not None and geo_knn_distance > 35.0:
                geo_cap = 0.16
            elif geo_knn_distance is not None and geo_knn_distance > 25.0:
                geo_cap = 0.25
            if c_geo > geo_cap:
                c_geo = geo_cap
                detail["geo_capped_by_knn"] = True
            corr_cap = 0.22
            if corr_knn_distance is not None and corr_knn_distance > 25.0:
                corr_cap = 0.10
            elif corr_knn_distance is not None and corr_knn_distance > 15.0:
                corr_cap = 0.18
            if c_corr > corr_cap:
                c_corr = corr_cap
                detail["corr_capped_by_knn"] = True
        elif level == "medium" and self._is_result_3d_valid(knn_result) and c_knn > 0.0:
            detail["fusion_mode"] = "balanced_fusion"
            detail["fusion_mode_reason"] = "moderate_knn_support_keep_multi_candidate_blend"
            detail["knn_weight_boost_reason"] = "medium_confidence_knn_balance"
            c_knn = min(0.68, max(0.32, c_knn * 1.25))
            if c_wcl > 0.18 and (c_geo > 0.0 or c_corr > 0.0):
                c_wcl = 0.18
                detail["wcl_capped_by_knn"] = True
        elif level in ("low", "rejected"):
            if c_geo > 0.0:
                detail["fusion_mode"] = "geo_dominant"
                detail["fusion_mode_reason"] = f"knn_{level}_keep_geometry_primary"
            elif c_wcl > 0.0:
                detail["fusion_mode"] = "fallback"
                detail["fusion_mode_reason"] = f"knn_{level}_and_geo_unavailable_use_wcl"
        detail["confidence_knn_after_boost"] = c_knn
        return c_geo, c_wcl, c_knn, c_corr, detail

    def _surface_geo_gate(self, geo_result):
        if not self._is_result_3d_valid(geo_result):
            return 0.0, "geo_invalid", "in_area", False, False
        width, height, diag = self._surface_extent_diag()
        residual = geo_result.get("residual_cm")
        try:
            residual = float(residual)
        except (TypeError, ValueError):
            residual = 9999.0
        out_level = self._out_of_area_level(
            float(geo_result["pos_x"]),
            float(geo_result["pos_y"]),
            float(geo_result["pos_z"]),
        )
        outside_core, outside_hard_safety = self._surface_bounds_state(geo_result)
        valid_count = int(geo_result.get("valid_count") or 0)
        count_score = 0.42 if valid_count >= 4 else 0.28 if valid_count == 3 else 0.08
        residual_ratio = residual / max(diag, 1.0)
        if residual_ratio <= 0.5:
            residual_score = 0.42
            reason = "geo_good"
        elif residual_ratio <= 1.0:
            residual_score = 0.24
            reason = "residual_elevated"
        elif residual_ratio <= 2.0:
            residual_score = 0.08
            reason = "residual_too_large"
        elif residual_ratio <= 3.0 and residual <= 300.0:
            residual_score = 0.0
            count_score *= 0.25
            reason = "geometry_low_confidence"
        else:
            residual_score = 0.0
            count_score = 0.0
            reason = "residual_model_broken"
        confidence = count_score + residual_score
        if outside_hard_safety:
            confidence = 0.0
            reason = "hard_safety_exceeded"
        elif outside_core:
            if residual_ratio > 2.0:
                reason = "low_confidence_outside"
                confidence = min(confidence, 0.24)
            else:
                reason = "outside_extrapolated"
                confidence = min(confidence, 0.42)
        elif out_level == "out_of_area":
            confidence *= 0.45
            if reason == "geo_good":
                reason = "credible_out_of_area"
        elif out_level == "near_boundary":
            confidence *= 0.80
        return max(0.0, min(0.88, confidence)), reason, out_level, outside_core, outside_hard_safety

    def _locate_constrained_surface(self, frame):
        surface_result = self.surface_geo_locator.locate(frame)
        wcl_result = self._wcl_surface_from_frame(frame)
        geo_result = None
        if isinstance(surface_result, dict):
            try:
                wall_x = float(surface_result.get("wall_x"))
                wall_z = float(surface_result.get("wall_z"))
            except (TypeError, ValueError):
                wall_x = float("nan")
                wall_z = float("nan")
            if math.isfinite(wall_x) and math.isfinite(wall_z):
                pos_x, pos_y, pos_z = self._surface_pos3_from_wall(wall_x, wall_z)
                geo_result = surface_result.copy()
                geo_result.update({"wall_x": wall_x, "wall_z": wall_z, "pos_x": pos_x, "pos_y": pos_y, "pos_z": pos_z})
        knn_result, confidence_knn, knn_neighbors, knn_sample_support, knn_status = self._knn_surface_candidate(
            frame, geo_result
        )
        confidence_geo, gate_reason, out_level, geo_outside_core, geo_outside_hard_safety = self._surface_geo_gate(geo_result)
        confidence_geo, gate_reason, geo_wcl_distance = self._apply_surface_geo_dynamic_weight_gate(
            frame,
            geo_result,
            wcl_result,
            confidence_geo,
            gate_reason,
            geo_outside_hard_safety,
        )
        p_geo_inside_surface, p_geo_slightly_outside_surface = self._surface_inside_state(geo_result)
        p_geo_outside_distance_cm = self._surface_outside_distance(geo_result)
        (
            p_geo_inside_sample_area,
            p_geo_inside_soft_display_area,
            p_geo_inside_hard_safety_area,
        ) = self._surface_area_membership(geo_result)
        geo_detail = self._surface_geo_anchor_diagnostics(geo_result)
        geo_reject_reason = "-"
        _width, _height, scene_diag = self._surface_extent_diag()
        geo_blocker_tokens = {
            "hard_safety_exceeded",
            "extreme_out_of_area",
            "expanded_safety_exceeded",
            "p_geo_outside_surface",
            "geo_wcl_disagree_outside_surface",
            "residual_model_broken",
            "residual_too_large",
            "far_low_confidence",
        }
        if not p_geo_inside_surface:
            geo_reject_reason = (
                "p_geo_slightly_outside_allowed_with_penalty"
                if p_geo_slightly_outside_surface
                else "p_geo_outside_allowed_with_penalty"
            )
        if geo_wcl_distance is not None:
            if geo_wcl_distance > scene_diag * 0.35:
                geo_reject_reason = "geo_wcl_disagree_use_wcl"
        if any(token in str(gate_reason) for token in geo_blocker_tokens):
            geo_reject_reason = str(gate_reason)
        p_geo_trusted = (
            self._is_result_3d_valid(geo_result)
            and p_geo_inside_surface
            and confidence_geo > 0.15
            and not any(token in str(gate_reason) for token in geo_blocker_tokens)
            and out_level not in ("out_of_area", "far_low_confidence")
            and not geo_outside_hard_safety
            and not (geo_wcl_distance is not None and geo_wcl_distance > scene_diag * 0.35)
        )
        confidence_knn, knn_gate_detail = self._apply_knn_consistency_gate(
            knn_result,
            confidence_knn,
            knn_neighbors,
            geo_result,
            p_geo_trusted,
        )
        knn_confidence_detail = self._knn_confidence_level(
            knn_result,
            confidence_knn,
            knn_neighbors,
            knn_sample_support,
            knn_gate_detail,
        )
        confidence_wcl = 0.0
        if self._is_result_3d_valid(wcl_result):
            quality_factor = max(0.25, min(1.0, float(wcl_result.get("quality", 35) or 35) / 75.0))
            if confidence_geo <= 0.0:
                confidence_wcl = 0.62 * quality_factor
            elif confidence_geo < 0.35:
                confidence_wcl = 0.42 * quality_factor
            else:
                confidence_wcl = 0.16 * quality_factor
            if geo_outside_core and not geo_outside_hard_safety and confidence_geo > 0.0:
                confidence_wcl = min(confidence_wcl, confidence_geo * 0.55)
        if confidence_knn > 0.0 and self._is_result_3d_valid(knn_result):
            if confidence_geo <= 0.12:
                confidence_wcl = min(confidence_wcl, max(0.14, confidence_knn * 0.80))
            elif confidence_geo < 0.35:
                confidence_wcl = min(confidence_wcl, max(0.12, confidence_knn * 0.95))

        if (
            knn_confidence_detail.get("knn_confidence_level") == "high"
            and confidence_knn > 0.0
            and self._is_result_3d_valid(knn_result)
        ):
            correction_base = knn_result
            correction_base_source = "knn"
            correction_base_reason = "high_confidence_knn_local_base"
        elif p_geo_trusted:
            correction_base = geo_result
            correction_base_source = "geo"
            correction_base_reason = "geo_trusted"
        elif confidence_knn >= 0.28 and self._is_result_3d_valid(knn_result):
            correction_base = knn_result
            correction_base_source = "knn"
            correction_base_reason = "geo_rejected_use_knn"
        elif self._is_result_3d_valid(wcl_result):
            correction_base = wcl_result
            correction_base_source = "wcl"
            if geo_reject_reason == "p_geo_outside_surface":
                correction_base_reason = "geo_outside_use_wcl"
            elif geo_reject_reason == "geo_wcl_disagree_use_wcl":
                correction_base_reason = "geo_wcl_disagree_use_wcl"
            else:
                correction_base_reason = "geo_rejected_use_wcl"
        else:
            correction_base = None
            correction_base_source = "none"
            correction_base_reason = "no_valid_base"

        correction = self.residual_model.estimate(frame, correction_base)
        confidence_corr = float(correction.get("confidence_corr", 0.0) or 0.0)
        p_corr = None
        delta_hat = correction.get("delta_hat")
        if (
            confidence_corr > 0.0
            and delta_hat is not None
            and self._is_result_3d_valid(correction_base)
        ):
            try:
                corr_x = float(correction_base["pos_x"]) + float(delta_hat[0])
                corr_y = float(correction_base["pos_y"]) + float(delta_hat[1])
                corr_z = float(correction_base["pos_z"]) + float(delta_hat[2])
                corr_x, corr_y, corr_z = self._limit_3d_safety(corr_x, corr_y, corr_z)
                corr_wall_x = corr_x
                corr_wall_z = corr_y if is_ground_area(SURFACE_AREA_TYPE) else corr_z
                corr_x, corr_y, corr_z = self._surface_pos3_from_wall(corr_wall_x, corr_wall_z)
                p_corr = {
                    "wall_x": corr_wall_x,
                    "wall_z": corr_wall_z,
                    "pos_x": corr_x,
                    "pos_y": corr_y,
                    "pos_z": corr_z,
                    "algorithm": "fusion_surface_residual_correction",
                }
            except (TypeError, ValueError, IndexError):
                confidence_corr = 0.0
                p_corr = None
        correction_disabled_reason = "-" if correction_base is not None else "no_valid_correction_base"
        correction_used_samples = int(correction.get("used_sample_count", 0) or 0)
        selected_sample_count = int(correction.get("selected_sample_count", correction_used_samples) or 0)
        available_sample_count = int(correction.get("available_sample_count", 0) or 0)
        available_label_count = int(correction.get("available_label_count", 0) or 0)
        correction_delta_norm = None
        correction_delta_gate = "-"
        pcorr_inside_surface = None
        pcorr_clamped = False
        p_corr_outside_distance_cm = None
        p_corr_inside_sample_area = None
        p_corr_inside_soft_display_area = None
        p_corr_inside_hard_safety_area = None
        outside_correction_confidence_decay = 1.0
        correction_sample_support = self._residual_sample_support_label()
        if confidence_corr > 0.0 and self._is_result_3d_valid(p_corr):
            width, height, diag = self._surface_extent_diag()
            try:
                dx = float(delta_hat[0])
                dy = float(delta_hat[1])
                dz = float(delta_hat[2])
                delta_norm = math.sqrt(dx * dx + dy * dy + dz * dz)
            except (TypeError, ValueError, IndexError):
                delta_norm = float("inf")
            correction_delta_norm = delta_norm if math.isfinite(delta_norm) else None
            corr_u = float(p_corr["pos_x"])
            corr_v = float(p_corr["pos_y"]) if is_ground_area(SURFACE_AREA_TYPE) else float(p_corr["pos_z"])
            p_corr_outside_distance_cm = self._surface_outside_distance(p_corr)
            (
                p_corr_inside_sample_area,
                p_corr_inside_soft_display_area,
                p_corr_inside_hard_safety_area,
            ) = self._surface_area_membership(p_corr)
            if width > 0.0 and height > 0.0:
                pcorr_inside_surface = 0.0 <= corr_u <= width and 0.0 <= corr_v <= height
                surface_margin = max(5.0, min(width, height) * 0.08)
                pcorr_slightly_outside = (
                    not pcorr_inside_surface
                    and -surface_margin <= corr_u <= width + surface_margin
                    and -surface_margin <= corr_v <= height + surface_margin
                )
            else:
                pcorr_inside_surface = True
                pcorr_slightly_outside = False
            if available_label_count < 3:
                correction_disabled_reason = "residual_not_enough_labels"
            else:
                if available_label_count < 9:
                    confidence_corr *= 0.55
                if correction_base_source == "wcl":
                    confidence_corr = min(confidence_corr, 0.30)
                elif correction_base_source == "knn":
                    confidence_corr = min(confidence_corr, 0.38)
                if delta_norm > diag * 0.5:
                    correction_disabled_reason = "residual_delta_too_large"
                    correction_delta_gate = "delta_hard_disabled"
                elif p_corr_inside_soft_display_area is False:
                    correction_disabled_reason = "residual_pcorr_out_of_soft_display_area"
                    correction_delta_gate = "pcorr_out_of_soft_display_area"
                    outside_correction_confidence_decay = 0.0
                elif pcorr_inside_surface is False and pcorr_slightly_outside:
                    confidence_corr *= 0.70
                    outside_correction_confidence_decay = 0.70
                    correction_delta_gate = "pcorr_slightly_outside_allowed_with_penalty"
                elif pcorr_inside_surface is False:
                    confidence_corr = min(confidence_corr * 0.40, 0.22)
                    outside_correction_confidence_decay = 0.40
                    correction_delta_gate = "pcorr_outside_allowed_with_penalty"
                elif gate_reason == "residual_model_broken" and available_label_count < 9:
                    correction_disabled_reason = "residual_disabled_when_geo_broken"
                if correction_disabled_reason == "-" and delta_norm > diag * 0.25:
                    confidence_corr *= 0.45
                    if correction_base_source == "wcl":
                        confidence_corr = min(confidence_corr, 0.25)
                    if correction_delta_gate == "-":
                        correction_delta_gate = "delta_soft_downweighted"
                    else:
                        correction_delta_gate = f"{correction_delta_gate}+delta_soft_downweighted"
            if correction_disabled_reason != "-":
                confidence_corr = 0.0
        if confidence_corr > 0.0 and self._is_result_3d_valid(p_corr):
            if confidence_geo <= 0.12:
                confidence_wcl *= 0.55
            elif confidence_geo < 0.35:
                confidence_wcl *= 0.75
        (
            confidence_geo,
            confidence_wcl,
            confidence_knn,
            confidence_corr,
            fusion_mode_detail,
        ) = self._apply_adaptive_knn_fusion_weights(
            confidence_geo,
            confidence_wcl,
            confidence_knn,
            confidence_corr,
            geo_result,
            wcl_result,
            knn_result,
            p_corr,
            knn_confidence_detail,
        )
        weighted = []
        if confidence_geo > 0.0 and self._is_result_3d_valid(geo_result):
            weighted.append((confidence_geo, geo_result))
        if confidence_wcl > 0.0 and self._is_result_3d_valid(wcl_result):
            weighted.append((confidence_wcl, wcl_result))
        if confidence_knn > 0.0 and self._is_result_3d_valid(knn_result):
            weighted.append((confidence_knn, knn_result))
        if confidence_corr > 0.0 and self._is_result_3d_valid(p_corr):
            weighted.append((confidence_corr, p_corr))
        final_blend_weight_values = {
            "geo": confidence_geo if self._is_result_3d_valid(geo_result) else 0.0,
            "wcl": confidence_wcl if self._is_result_3d_valid(wcl_result) else 0.0,
            "knn": confidence_knn if self._is_result_3d_valid(knn_result) else 0.0,
            "corr": confidence_corr if self._is_result_3d_valid(p_corr) else 0.0,
        }
        final_blend_total = sum(value for value in final_blend_weight_values.values() if value > 0.0)
        final_blend_weights = (
            {
                key: round(max(0.0, value) / final_blend_total, 3)
                for key, value in final_blend_weight_values.items()
            }
            if final_blend_total > 0.0
            else {"geo": 0.0, "wcl": 0.0, "knn": 0.0, "corr": 0.0}
        )
        final = self._blend_3d(weighted)
        source = "fusion_surface_geo_primary"
        fallback_reason = "-"
        if final is None and self.smoothed is not None:
            final = self.smoothed
            source = "fusion_surface_keep_last_stable"
            fallback_reason = "fallback_to_last_stable"
        elif confidence_geo <= 0.0 and confidence_knn > 0.0 and self._is_result_3d_valid(knn_result):
            source = "fusion_surface_knn_assist"
            fallback_reason = f"knn_assist:{knn_status}"
        elif confidence_geo <= 0.0 and self._is_result_3d_valid(wcl_result):
            source = "fusion_surface_fallback_wcl"
            fallback_reason = f"fallback_to_wcl:{gate_reason}"
        elif confidence_geo < 0.35 and self._is_result_3d_valid(wcl_result):
            source = "fusion_surface_geo_low_confidence"
            fallback_reason = f"wcl_assist:{gate_reason}"
        if final is None:
            self.last_status = "fusion_rssi constrained_surface: 表面几何和质心均无有效结果"
            return None
        final_x, final_y, final_z = final
        wall_x = final_x
        wall_z = final_y if is_ground_area(SURFACE_AREA_TYPE) else final_z
        width, height, _diag = self._surface_extent_diag()
        final_clamped_to_surface = False
        final_clamped_to_extended_surface = False
        final_clamped_to_hard_safety_area = False
        final_outside_calibration_area = False
        if width > 0.0 and height > 0.0:
            final_outside_calibration_area = (
                wall_x < 0.0 or wall_x > width or wall_z < 0.0 or wall_z > height
            )
            min_u, max_u, min_v, max_v = self._surface_hard_safety_bounds()
            clamped_wall_x = max(min_u, min(max_u, wall_x))
            clamped_wall_z = max(min_v, min(max_v, wall_z))
            final_clamped_to_extended_surface = (
                abs(clamped_wall_x - wall_x) > 1e-6
                or abs(clamped_wall_z - wall_z) > 1e-6
            )
            final_clamped_to_hard_safety_area = final_clamped_to_extended_surface
            wall_x, wall_z = clamped_wall_x, clamped_wall_z
        pos_x, pos_y, pos_z = self._surface_pos3_from_wall(wall_x, wall_z)
        final_probe = {"pos_x": pos_x, "pos_y": pos_y, "pos_z": pos_z}
        inside_sample_area, inside_soft_display_area, inside_hard_safety_area = self._surface_area_membership(final_probe)
        self.smoothed = (pos_x, pos_y, pos_z)
        source = "fusion_surface_plane_ground" if is_ground_area(SURFACE_AREA_TYPE) else "fusion_surface_plane_wall"
        if fallback_reason != "-":
            source = f"{source}:{fallback_reason}"
        status = (
            f"{source}; P_geo=constrained_surface_rssi; gate={gate_reason}; "
            f"C_geo={confidence_geo:.2f}, C_wcl={confidence_wcl:.2f}, C_knn={confidence_knn:.2f}; "
            f"C_corr={confidence_corr:.2f}; "
            f"residual_cm={geo_result.get('residual_cm', '-') if isinstance(geo_result, dict) else '-'}; "
            f"out_of_area_level={out_level}; geo_outside={geo_outside_core}; "
            f"outside_extrapolated={geo_outside_core and not geo_outside_hard_safety and confidence_geo > 0.0}; "
            f"hard_safety_exceeded={geo_outside_hard_safety}; "
            f"distance_model={geo_result.get('distance_model', '-') if isinstance(geo_result, dict) else '-'}; "
            f"corr={correction.get('correction_status', '-')}; "
            f"corr_selected={selected_sample_count}; corr_available={available_sample_count}; "
            f"corr_labels={available_label_count}; "
            f"corr_safe_used={correction.get('residual_samples_used', '-')}; "
            f"corr_excluded={correction.get('residual_samples_excluded', '-')}; "
            f"corr_base={correction_base_source}; corr_base_reason={correction_base_reason}; "
            f"knn={knn_status}; knn_participates={confidence_knn > 0.0}; "
            f"knn_level={knn_confidence_detail.get('knn_confidence_level', '-')}; "
            f"fusion_mode={fusion_mode_detail.get('fusion_mode', '-')}; "
            f"knn_gate={knn_gate_detail.get('knn_gate_reason', '-')}; "
            f"knn_geo_dist={knn_gate_detail.get('knn_geo_distance_cm', '-')}; "
            f"corr_support={correction_sample_support}; outside_corr_decay={outside_correction_confidence_decay}; "
            f"pcorr_inside_surface={pcorr_inside_surface}; pcorr_clamped={pcorr_clamped}; "
            f"p_geo_outside_distance_cm={p_geo_outside_distance_cm if p_geo_outside_distance_cm is not None else '-'}; "
            f"p_corr_outside_distance_cm={p_corr_outside_distance_cm if p_corr_outside_distance_cm is not None else '-'}; "
            f"delta_norm={correction_delta_norm if correction_delta_norm is not None else '-'}; "
            f"delta_gate={correction_delta_gate}; blend={final_blend_weights}; "
            f"geo_wcl_distance={geo_wcl_distance if geo_wcl_distance is not None else '-'}; "
            f"p_geo_inside_surface={p_geo_inside_surface}; p_geo_trusted={p_geo_trusted}; "
            f"geo_reject_reason={geo_reject_reason}; final_clamped_to_surface={final_clamped_to_surface}; "
            f"final_clamped_to_extended_surface={final_clamped_to_extended_surface}; "
            f"final_clamped_to_hard_safety_area={final_clamped_to_hard_safety_area}; "
            f"final_outside_calibration_area={final_outside_calibration_area}; "
            f"inside_sample_area={inside_sample_area}; inside_soft_display_area={inside_soft_display_area}; "
            f"inside_hard_safety_area={inside_hard_safety_area}; "
            f"corr_disabled={correction_disabled_reason}; "
            f"outside_allowed_with_penalty=True; p_final_outside_allowed=True; 平面/墙面模式使用表面约束定位"
        )
        result = (geo_result or wcl_result or {}).copy()
        result.update(
            {
                "wall_x": wall_x,
                "wall_z": wall_z,
                "pos_x": pos_x,
                "pos_y": pos_y,
                "pos_z": pos_z,
                "p_final_raw": (pos_x, pos_y, pos_z),
                "fusion_final_raw": (pos_x, pos_y, pos_z),
                "algorithm": "fusion_rssi",
                "source": source,
                "status": status,
                "confidence_geo": confidence_geo,
                "confidence_wcl": confidence_wcl,
                "confidence_knn": confidence_knn,
                "confidence_corr": confidence_corr,
                "distance_model_source": (
                    geo_result.get("distance_model", "-") if isinstance(geo_result, dict) else "-"
                ),
                "per_anchor_distance_params": (
                    geo_result.get("distance_model_params", {}) if isinstance(geo_result, dict) else {}
                ),
                "out_of_area_level": out_level,
                "geo_wcl_distance": geo_wcl_distance,
                "geo_weight_gate_reason": gate_reason,
                "p_geo_inside_surface": p_geo_inside_surface,
                "p_geo_trusted": p_geo_trusted,
                "geo_reject_reason": geo_reject_reason,
                "final_clamped_to_surface": final_clamped_to_surface,
                "final_clamped_to_extended_surface": final_clamped_to_extended_surface,
                "final_clamped_to_hard_safety_area": final_clamped_to_hard_safety_area,
                "final_outside_calibration_area": final_outside_calibration_area,
                "outside_allowed_with_penalty": True,
                "p_final_outside_allowed": True,
                "inside_sample_area": inside_sample_area,
                "inside_soft_display_area": inside_soft_display_area,
                "inside_hard_safety_area": inside_hard_safety_area,
                "sample_area_bounds": (0.0, width, 0.0, height),
                "soft_display_bounds": self._surface_soft_display_bounds(),
                "hard_safety_bounds": self._surface_hard_safety_bounds(),
                "p_geo_inside_sample_area": p_geo_inside_sample_area,
                "p_geo_inside_soft_display_area": p_geo_inside_soft_display_area,
                "p_geo_inside_hard_safety_area": p_geo_inside_hard_safety_area,
                "p_geo_outside_distance_cm": p_geo_outside_distance_cm,
                "p_geo": (
                    (geo_result.get("pos_x"), geo_result.get("pos_y"), geo_result.get("pos_z"))
                    if isinstance(geo_result, dict)
                    else None
                ),
                "p_wcl": (
                    (wcl_result.get("pos_x"), wcl_result.get("pos_y"), wcl_result.get("pos_z"))
                    if isinstance(wcl_result, dict)
                    else None
                ),
                "p_knn": (
                    (knn_result.get("pos_x"), knn_result.get("pos_y"), knn_result.get("pos_z"))
                    if isinstance(knn_result, dict)
                    else None
                ),
                "p_knn_raw": knn_result.get("p_knn_raw") if isinstance(knn_result, dict) else None,
                "p_knn_smoothed": knn_result.get("p_knn_smoothed") if isinstance(knn_result, dict) else None,
                "knn_internal_smoothing_alpha": (
                    knn_result.get("knn_internal_smoothing_alpha") if isinstance(knn_result, dict) else None
                ),
                "knn_fusion_position_source": (
                    knn_result.get("knn_fusion_position_source", "-") if isinstance(knn_result, dict) else "-"
                ),
                "knn_neighbors": knn_neighbors,
                "knn_sample_support": knn_sample_support,
                "knn_status": knn_status,
                "knn_reject_reason": "-" if confidence_knn > 0.0 else knn_gate_detail.get("knn_gate_reason", knn_status),
                "knn_participates": confidence_knn > 0.0,
                **knn_gate_detail,
                **knn_confidence_detail,
                **fusion_mode_detail,
                "p_corr": (
                    (p_corr.get("pos_x"), p_corr.get("pos_y"), p_corr.get("pos_z"))
                    if isinstance(p_corr, dict)
                    else None
                ),
                "correction_base_source": correction_base_source,
                "correction_base_reason": correction_base_reason,
                "correction_base_pos": (
                    (correction_base.get("pos_x"), correction_base.get("pos_y"), correction_base.get("pos_z"))
                    if isinstance(correction_base, dict)
                    else None
                ),
                "correction_delta": delta_hat,
                "correction_delta_norm": correction_delta_norm,
                "correction_delta_gate": correction_delta_gate,
                "correction_confidence": confidence_corr,
                "pcorr_inside_surface": pcorr_inside_surface,
                "pcorr_clamped": pcorr_clamped,
                "p_corr_inside_sample_area": p_corr_inside_sample_area,
                "p_corr_inside_soft_display_area": p_corr_inside_soft_display_area,
                "p_corr_inside_hard_safety_area": p_corr_inside_hard_safety_area,
                "p_corr_outside_distance_cm": p_corr_outside_distance_cm,
                "correction_sample_support": correction_sample_support,
                "outside_correction_confidence_decay": outside_correction_confidence_decay,
                "final_blend_weights": final_blend_weights,
                "selected_sample_count": selected_sample_count,
                "available_sample_count": available_sample_count,
                "available_label_count": available_label_count,
                "correction_status": (
                    correction_disabled_reason
                    if correction_disabled_reason != "-"
                    else correction.get("correction_status", "surface_constrained_no_residual")
                ),
                "correction_reject_reason": correction_disabled_reason,
                "correction_disabled_reason": correction_disabled_reason,
                "correction_used_samples": correction_used_samples,
                "residual_sample_quality_filter": correction.get("residual_sample_quality_filter", "-"),
                "residual_samples_used": correction.get("residual_samples_used", "-"),
                "residual_samples_downweighted": correction.get("residual_samples_downweighted", "-"),
                "residual_samples_excluded": correction.get("residual_samples_excluded", "-"),
                "residual_excluded_reason": correction.get("residual_excluded_reason", "-"),
                "risky_residual_samples": correction.get("risky_residual_samples", []),
                "selected_residual_samples": correction.get("selected_residual_samples", []),
                "residual_selected_count_before_filter": correction.get("residual_selected_count_before_filter", 0),
                "residual_selected_count_after_filter": correction.get("residual_selected_count_after_filter", 0),
                "residual_excluded_by_large_delta_count": correction.get("residual_excluded_by_large_delta_count", 0),
                "residual_max_norm_in_selected": correction.get("residual_max_norm_in_selected"),
                "residual_gate_policy": correction.get("residual_gate_policy", "-"),
                "sample_match_policy": correction.get("sample_match_policy", SAMPLE_MATCH_POLICY),
                "exact_scene_sample_count": correction.get("exact_scene_sample_count", 0),
                "compatible_scene_sample_count": correction.get("compatible_scene_sample_count", 0),
                "legacy_compatible_sample_count": correction.get("legacy_compatible_sample_count", 0),
                "incompatible_sample_count": correction.get("incompatible_sample_count", 0),
                "knn_usable_sample_count": knn_sample_support.get("knn_usable_sample_count", 0),
                "residual_usable_sample_count": correction.get("residual_usable_sample_count", 0),
                "sample_compatibility_reason": correction.get("sample_compatibility_reason", "-"),
                "fusion_knn_participates": confidence_knn > 0.0,
                "calibration_samples_usage": (
                    "residual_correction + fusion_knn_candidate"
                    if confidence_knn > 0.0
                    else "residual_correction; KNN candidate rejected or unavailable"
                ),
                "residual_scene_id": self._current_scene_profile().get("scene_id", "-"),
                "residual_anchor_layout_hash": self._current_scene_profile().get("anchor_layout_hash", "-"),
                **geo_detail,
                "quality": max(
                    15,
                    min(
                        85,
                        int(
                            round(
                                confidence_geo * 80.0
                                + confidence_wcl * 55.0
                                + confidence_knn * 68.0
                                + confidence_corr * 72.0
                            )
                        ),
                    ),
                ),
            }
        )
        self.last_status = status
        return result

    def _estimate_residual(self, current_vector):
        neighbors = []
        for sample in self.residual_samples:
            dist = vector_distance(current_vector, sample["vector"])
            if dist is not None:
                neighbors.append((dist, sample))
        if not neighbors:
            return None, []
        neighbors.sort(key=lambda item: item[0])
        selected = neighbors[: max(1, min(self.k, len(neighbors)))]
        weight_sum = 0.0
        dx_sum = 0.0
        dz_sum = 0.0
        for dist, sample in selected:
            weight = 1.0 / (dist + 1.0)
            weight *= float(sample.get("compatibility_weight", 1.0) or 1.0)
            if sample.get("quality_hint") == "质量良好":
                weight *= 1.15
            elif sample.get("quality_hint") == "建议重采":
                weight *= 0.7
            weight_sum += weight
            dx_sum += sample["delta"][0] * weight
            dz_sum += sample["delta"][1] * weight
        if weight_sum <= 0.0:
            return None, selected
        return (dx_sum / weight_sum, dz_sum / weight_sum), selected

    def _safe_limits_3d(self):
        profile = self._current_scene_profile()
        width = safe_float_or_none(profile.get("area_width_cm")) or 0.0
        height = safe_float_or_none(profile.get("area_height_cm")) or 0.0
        xs, ys, zs = [], [], []
        for anchor in self.anchors:
            x, y, z = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            xs.append(x)
            ys.append(y)
            zs.append(z)
        if width > 0.0:
            xs.extend([0.0, width])
        if height > 0.0:
            zs.extend([0.0, height])
            if is_ground_area(SURFACE_AREA_TYPE):
                ys.extend([0.0, height])
        if not xs:
            xs = [0.0]
        if not ys:
            ys = [DEFAULT_Y]
        if not zs:
            zs = [0.0]
        span = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs), width, height, 100.0)
        margin = max(200.0, span * 2.0)
        return (
            min(xs) - margin,
            max(xs) + margin,
            min(ys) - margin,
            max(ys) + margin,
            min(zs) - margin,
            max(zs) + margin,
        )

    def _limit_3d_safety(self, x, y, z):
        min_x, max_x, min_y, max_y, min_z, max_z = self._safe_limits_3d()
        return (
            max(min_x, min(max_x, x)),
            max(min_y, min(max_y, y)),
            max(min_z, min(max_z, z)),
        )

    def _out_of_area_level(self, x, y, z):
        profile = self._current_scene_profile()
        width = safe_float_or_none(profile.get("area_width_cm")) or 0.0
        height = safe_float_or_none(profile.get("area_height_cm")) or 0.0
        if width <= 0.0 or height <= 0.0:
            return "in_area"
        if is_ground_area(SURFACE_AREA_TYPE):
            surface_u, surface_v = x, y
        else:
            surface_u, surface_v = x, z
        margin = max(8.0, min(width, height) * 0.08)
        far_margin = max(width, height) * 1.2
        if surface_u < -far_margin or surface_u > width + far_margin or surface_v < -far_margin or surface_v > height + far_margin:
            return "far_low_confidence"
        if surface_u < -margin or surface_u > width + margin or surface_v < -margin or surface_v > height + margin:
            return "out_of_area"
        if surface_u < margin or surface_u > width - margin or surface_v < margin or surface_v > height - margin:
            return "near_boundary"
        return "in_area"

    def _wcl_3d_from_frame(self, frame):
        items = []
        for anchor in self.anchors:
            snap = anchor_snapshot(frame, anchor)
            weight = rssi_weight(
                snap["rssi"],
                snap["conf"],
                snap["state"],
                snap["valid"] == 1,
                snap["age"],
            )
            if weight <= 0.0:
                continue
            items.append({"anchor": anchor, "xyz": anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y), "weight": weight})
        if len(items) < 2:
            return None
        centroid = _weighted_centroid_3d(items)
        if centroid is None:
            return None
        return {
            "pos_x": centroid["pos_x"],
            "pos_y": centroid["pos_y"],
            "pos_z": centroid["pos_z"],
            "wall_x": centroid["pos_x"],
            "wall_z": centroid["pos_z"],
            "quality": max(20, min(65, int(round(38 + len(items) * 6)))),
            "valid_count": len(items),
            "used_anchors": centroid["used_anchors"],
            "algorithm": "fusion_wcl_3d",
        }

    @staticmethod
    def _is_result_3d_valid(result):
        if result is None:
            return False
        try:
            values = [float(result.get(key)) for key in ("pos_x", "pos_y", "pos_z")]
        except (TypeError, ValueError):
            return False
        return all(math.isfinite(value) for value in values)

    def _geo_confidence(self, geo_result, out_level):
        if not self._is_result_3d_valid(geo_result):
            return 0.0
        algorithm = str(geo_result.get("algorithm", ""))
        if "fallback" in algorithm:
            return 0.12
        valid_count = int(geo_result.get("valid_count") or 0)
        residual = geo_result.get("residual_cm")
        try:
            residual = float(residual)
        except (TypeError, ValueError):
            residual = 999.0
        count_score = 0.50 if valid_count >= 4 else 0.30 if valid_count == 3 else 0.0
        residual_score = max(0.0, min(0.45, 0.45 * (1.0 - min(residual, 150.0) / 150.0)))
        quality_score = max(0.0, min(0.15, float(geo_result.get("quality", 0) or 0) / 100.0 * 0.15))
        confidence = count_score + residual_score + quality_score
        if out_level == "far_low_confidence":
            confidence *= 0.55
        elif out_level == "out_of_area":
            confidence *= 0.82
        near_conflict = str(geo_result.get("geo_3d_near_anchor_conflict", "-") or "-")
        if near_conflict != "-":
            confidence *= 0.20
        elif str(geo_result.get("geo_3d_near_anchor_used", "-") or "-") != "-":
            confidence = min(1.0, confidence + 0.06)
        return max(0.0, min(1.0, confidence))

    def _geo_3d_current_frame_candidate(self, result):
        """Use the current robust 3D solve for fusion; keep locator EMA only for diagnostics."""
        if not self._is_result_3d_valid(result):
            return result
        candidate = result.copy()
        raw = result.get("p_geo_3d")
        if isinstance(raw, (tuple, list)) and len(raw) >= 3:
            try:
                x, y, z = (float(raw[0]), float(raw[1]), float(raw[2]))
            except (TypeError, ValueError):
                return candidate
            if all(math.isfinite(value) for value in (x, y, z)):
                candidate["pos_x"] = x
                candidate["pos_y"] = y
                candidate["pos_z"] = z
                candidate["wall_x"] = x
                candidate["wall_z"] = z
                candidate["geo_3d_fusion_position_source"] = "raw_current_frame"
        return candidate

    def _free_space_residual_support(self):
        """Require genuine volumetric calibration before applying residuals in free space."""
        candidates = []
        for sample in self.residual_model.samples:
            version = str(sample.get("residual_model_version") or "")
            true_pos = sample.get("true_pos")
            geo_pos = sample.get("geo_pos")
            if "raw_3d_baseline" not in version or "surface_constrained" in version:
                continue
            if not isinstance(true_pos, (tuple, list)) or len(true_pos) < 3:
                continue
            if not isinstance(geo_pos, (tuple, list)) or len(geo_pos) < 3:
                continue
            if not all(math.isfinite(float(value)) for value in (*true_pos[:3], *geo_pos[:3])):
                continue
            candidates.append(sample)
        labels = {
            str(sample.get("label") or sample.get("true_pos") or "").strip()
            for sample in candidates
            if str(sample.get("label") or sample.get("true_pos") or "").strip()
        }
        has_depth_variation = any(abs(float(sample["true_pos"][2])) > 1e-6 for sample in candidates)
        if len(labels) < 3 or not has_depth_variation:
            return False, "insufficient_3d_residual_samples", len(candidates), len(labels)
        return True, "reliable_3d_residual_samples", len(candidates), len(labels)

    def _wcl_confidence(self, wcl_result, geo_result, confidence_geo, out_level):
        if not self._is_result_3d_valid(wcl_result):
            return 0.0
        confidence = 0.22 * (float(wcl_result.get("quality", 35) or 35) / 65.0)
        if not self._is_result_3d_valid(geo_result):
            confidence += 0.45
        elif confidence_geo < 0.35:
            confidence += 0.25
        if out_level == "near_boundary":
            confidence *= 0.70
        elif out_level in ("out_of_area", "far_low_confidence"):
            confidence *= 0.35
        return max(0.0, min(0.65, confidence))

    def _blend_3d(self, weighted_results):
        total = sum(weight for weight, _result in weighted_results if weight > 0.0)
        if total <= 0.0:
            return None
        x = sum(weight * float(result["pos_x"]) for weight, result in weighted_results if weight > 0.0) / total
        y = sum(weight * float(result["pos_y"]) for weight, result in weighted_results if weight > 0.0) / total
        z = sum(weight * float(result["pos_z"]) for weight, result in weighted_results if weight > 0.0) / total
        return self._limit_3d_safety(x, y, z)

    def locate(self, frame):
        if not is_free_space_area(SURFACE_AREA_TYPE):
            return self._locate_constrained_surface(frame)
        geo_locator_result = self.geo_locator.locate(frame)
        geo_result = self._geo_3d_current_frame_candidate(geo_locator_result)
        wcl_result = self._wcl_3d_from_frame(frame)
        if not self._is_result_3d_valid(geo_result) and not self._is_result_3d_valid(wcl_result):
            self.last_status = "fusion_rssi: geometric_3d 与 3D质心均无有效结果"
            return None

        probe = geo_result if self._is_result_3d_valid(geo_result) else wcl_result
        out_level = self._out_of_area_level(float(probe["pos_x"]), float(probe["pos_y"]), float(probe["pos_z"]))
        confidence_geo = self._geo_confidence(geo_result, out_level)
        confidence_wcl = self._wcl_confidence(wcl_result, geo_result, confidence_geo, out_level)
        residual_3d_available, residual_3d_reason, residual_3d_sample_count, residual_3d_label_count = (
            self._free_space_residual_support()
        )
        if residual_3d_available:
            correction = self.residual_model.estimate(frame, geo_result if self._is_result_3d_valid(geo_result) else None)
        else:
            correction = {
                "delta_hat": None,
                "confidence_corr": 0.0,
                "used_sample_count": 0,
                "selected_sample_count": 0,
                "available_sample_count": residual_3d_sample_count,
                "available_label_count": residual_3d_label_count,
                "correction_status": residual_3d_reason,
            }
        confidence_corr = float(correction.get("confidence_corr", 0.0) or 0.0)
        p_corr = None
        delta_hat = correction.get("delta_hat")
        if (
            confidence_corr > 0.0
            and delta_hat is not None
            and self._is_result_3d_valid(geo_result)
        ):
            try:
                corr_x = float(geo_result["pos_x"]) + float(delta_hat[0])
                corr_y = float(geo_result["pos_y"]) + float(delta_hat[1])
                corr_z = float(geo_result["pos_z"]) + float(delta_hat[2])
                corr_x, corr_y, corr_z = self._limit_3d_safety(corr_x, corr_y, corr_z)
                p_corr = {
                    "pos_x": corr_x,
                    "pos_y": corr_y,
                    "pos_z": corr_z,
                    "wall_x": corr_x,
                    "wall_z": corr_z,
                    "algorithm": "fusion_residual_correction",
                }
            except (TypeError, ValueError, IndexError):
                confidence_corr = 0.0
                p_corr = None
        if self._is_result_3d_valid(geo_result) and confidence_geo >= 0.72:
            confidence_wcl *= 0.35
        weighted = []
        if confidence_geo > 0.0 and self._is_result_3d_valid(geo_result):
            weighted.append((confidence_geo, geo_result))
        if confidence_wcl > 0.0 and self._is_result_3d_valid(wcl_result):
            weighted.append((confidence_wcl, wcl_result))
        if confidence_corr > 0.0 and self._is_result_3d_valid(p_corr):
            weighted.append((confidence_corr, p_corr))
        final = self._blend_3d(weighted)
        if final is None:
            final = (
                float(probe["pos_x"]),
                float(probe["pos_y"]),
                float(probe["pos_z"]),
            )
            final = self._limit_3d_safety(*final)
        final_x, final_y, final_z = final
        blend_total = sum(weight for weight, _candidate in weighted if weight > 0.0)
        final_blend_weights_3d = {
            "geo": round(confidence_geo / blend_total, 3) if blend_total > 0.0 else 0.0,
            "wcl": round(confidence_wcl / blend_total, 3) if blend_total > 0.0 else 0.0,
            "corr": round(confidence_corr / blend_total, 3) if blend_total > 0.0 else 0.0,
        }
        track_break = False
        if self.smoothed is None:
            smooth_x, smooth_y, smooth_z = final_x, final_y, final_z
        else:
            old_x, old_y, old_z = self.smoothed
            jump = math.sqrt((final_x - old_x) ** 2 + (final_y - old_y) ** 2 + (final_z - old_z) ** 2)
            track_break = jump > TRACK_BREAK_DISTANCE
            alpha = 0.35 if not track_break else 0.18
            smooth_x = old_x * (1.0 - alpha) + final_x * alpha
            smooth_y = old_y * (1.0 - alpha) + final_y * alpha
            smooth_z = old_z * (1.0 - alpha) + final_z * alpha
        self.smoothed = (smooth_x, smooth_y, smooth_z)

        if self._is_result_3d_valid(geo_result) and confidence_geo >= 0.55:
            source = "fusion_geo_primary"
        elif self._is_result_3d_valid(geo_result):
            source = "fusion_geo_low_confidence"
        elif self._is_result_3d_valid(wcl_result):
            source = "fusion_fallback_wcl"
        else:
            source = "fusion_invalid"
        residual_cm = geo_result.get("residual_cm") if isinstance(geo_result, dict) else None
        valid_count = max(
            int(geo_result.get("valid_count", 0) or 0) if isinstance(geo_result, dict) else 0,
            int(wcl_result.get("valid_count", 0) or 0) if isinstance(wcl_result, dict) else 0,
        )
        quality = int(round((confidence_geo * 82.0) + (confidence_wcl * 45.0) + (confidence_corr * 72.0)))
        if source == "fusion_fallback_wcl":
            quality = min(55, max(20, quality))
        if out_level == "far_low_confidence":
            quality = min(45, quality)
        quality = max(10, min(92, quality))
        used = []
        if isinstance(geo_result, dict):
            used.extend(geo_result.get("used_anchors") or [])
        if isinstance(wcl_result, dict):
            used.extend(wcl_result.get("used_anchors") or [])
        used = list(dict.fromkeys(used))
        distances = geo_result.get("estimated_distances", {}) if isinstance(geo_result, dict) else {}
        status = (
            f"{source}; C_geo={confidence_geo:.2f}, C_wcl={confidence_wcl:.2f}, "
            f"C_corr={confidence_corr:.2f}; residual_cm="
            f"{float(residual_cm):.1f}" if residual_cm is not None else
            f"{source}; C_geo={confidence_geo:.2f}, C_wcl={confidence_wcl:.2f}, C_corr={confidence_corr:.2f}; residual_cm=-"
        )
        status += (
            f"; out_of_area_level={out_level}; residual_samples_reserved={len(self.residual_samples)}; "
            f"corr={correction.get('correction_status', '-')}; "
            f"corr_selected={correction.get('selected_sample_count', correction.get('used_sample_count', 0))}; "
            f"corr_available={correction.get('available_sample_count', '-')}; "
            f"corr_labels={correction.get('available_label_count', '-')}; "
            f"corr_safe_used={correction.get('residual_samples_used', '-')}; "
            f"corr_excluded={correction.get('residual_samples_excluded', '-')}"
        )
        if track_break:
            status += "; 跳变已平滑"
        self.last_status = status
        return {
            "wall_x": smooth_x,
            "wall_z": smooth_z,
            "pos_x": smooth_x,
            "pos_y": smooth_y,
            "pos_z": smooth_z,
            "p_final_raw": (final_x, final_y, final_z),
            "fusion_final_raw": (final_x, final_y, final_z),
            "fusion_internal_smoothed_pos": (smooth_x, smooth_y, smooth_z),
            "quality": quality,
            "status": status,
            "track_break": track_break,
            "valid_count": valid_count,
            "used_anchors": used,
            "algorithm": "fusion_rssi",
            "source": source,
            "residual_cm": residual_cm,
            "confidence_geo": confidence_geo,
            "confidence_wcl": confidence_wcl,
            "confidence_corr": confidence_corr,
            "final_blend_weights": final_blend_weights_3d,
            "final_blend_weights_3d": final_blend_weights_3d,
            "estimated_distances": distances,
            "distance_model": geo_result.get("distance_model", "-") if isinstance(geo_result, dict) else "-",
            "distance_model_params": geo_result.get("distance_model_params", {}) if isinstance(geo_result, dict) else {},
            "out_of_area_level": out_level,
            "correction_delta": delta_hat,
            "correction_confidence": confidence_corr,
            "correction_used_samples": correction.get("used_sample_count", 0),
            "selected_sample_count": correction.get("selected_sample_count", correction.get("used_sample_count", 0)),
            "available_sample_count": correction.get("available_sample_count", "-"),
            "available_label_count": correction.get("available_label_count", "-"),
            "correction_status": correction.get("correction_status", "-"),
            "residual_3d_available": residual_3d_available,
            "residual_3d_reason": residual_3d_reason,
            "residual_3d_sample_count": residual_3d_sample_count,
            "residual_3d_label_count": residual_3d_label_count,
            "residual_sample_quality_filter": correction.get("residual_sample_quality_filter", "-"),
            "residual_samples_used": correction.get("residual_samples_used", "-"),
            "residual_samples_downweighted": correction.get("residual_samples_downweighted", "-"),
            "residual_samples_excluded": correction.get("residual_samples_excluded", "-"),
            "residual_excluded_reason": correction.get("residual_excluded_reason", "-"),
            "risky_residual_samples": correction.get("risky_residual_samples", []),
            "selected_residual_samples": correction.get("selected_residual_samples", []),
            "residual_selected_count_before_filter": correction.get("residual_selected_count_before_filter", 0),
            "residual_selected_count_after_filter": correction.get("residual_selected_count_after_filter", 0),
            "residual_excluded_by_large_delta_count": correction.get("residual_excluded_by_large_delta_count", 0),
            "residual_max_norm_in_selected": correction.get("residual_max_norm_in_selected"),
            "residual_gate_policy": correction.get("residual_gate_policy", "-"),
            "sample_match_policy": correction.get("sample_match_policy", SAMPLE_MATCH_POLICY),
            "exact_scene_sample_count": correction.get("exact_scene_sample_count", 0),
            "compatible_scene_sample_count": correction.get("compatible_scene_sample_count", 0),
            "legacy_compatible_sample_count": correction.get("legacy_compatible_sample_count", 0),
            "incompatible_sample_count": correction.get("incompatible_sample_count", 0),
            "knn_usable_sample_count": 0,
            "residual_usable_sample_count": correction.get("residual_usable_sample_count", 0),
            "sample_compatibility_reason": correction.get("sample_compatibility_reason", "-"),
            "p_geo": (
                (geo_result.get("pos_x"), geo_result.get("pos_y"), geo_result.get("pos_z"))
                if isinstance(geo_result, dict)
                else None
            ),
            "p_geo_3d": geo_result.get("p_geo_3d") if isinstance(geo_result, dict) else None,
            "raw_unweighted_geo_3d": geo_result.get("raw_unweighted_geo_3d") if isinstance(geo_result, dict) else None,
            "geo_3d_smoothed_pos": geo_result.get("geo_3d_smoothed_pos") if isinstance(geo_result, dict) else None,
            "geo_3d_fusion_position_source": geo_result.get("geo_3d_fusion_position_source", "-") if isinstance(geo_result, dict) else "-",
            "geo_3d_solver_weight_mode": geo_result.get("geo_3d_solver_weight_mode", "-") if isinstance(geo_result, dict) else "-",
            "geo_3d_anchor_weights": geo_result.get("geo_3d_anchor_weights", {}) if isinstance(geo_result, dict) else {},
            "geo_3d_anchor_distances": geo_result.get("geo_3d_anchor_distances", {}) if isinstance(geo_result, dict) else {},
            "geo_3d_range_residuals": geo_result.get("geo_3d_range_residuals", {}) if isinstance(geo_result, dict) else {},
            "geo_3d_excluded_anchors": geo_result.get("geo_3d_excluded_anchors", []) if isinstance(geo_result, dict) else [],
            "geo_3d_near_anchor_used": geo_result.get("geo_3d_near_anchor_used", "-") if isinstance(geo_result, dict) else "-",
            "geo_3d_robust_improved": geo_result.get("geo_3d_robust_improved", False) if isinstance(geo_result, dict) else False,
            "geo_3d_reason": geo_result.get("geo_3d_reason", "-") if isinstance(geo_result, dict) else "-",
            "geo_3d_residual_cm": geo_result.get("residual_cm") if isinstance(geo_result, dict) else None,
            "geo_3d_near_anchor_conflict": geo_result.get("geo_3d_near_anchor_conflict", "-") if isinstance(geo_result, dict) else "-",
            "strongest_rssi_anchor": geo_result.get("strongest_rssi_anchor", "-") if isinstance(geo_result, dict) else "-",
            "nearest_estimated_anchor": geo_result.get("nearest_estimated_anchor", "-") if isinstance(geo_result, dict) else "-",
            "distance_conversion_details": geo_result.get("distance_conversion_details", {}) if isinstance(geo_result, dict) else {},
            "anchor_frame_states": geo_result.get("anchor_frame_states", {}) if isinstance(geo_result, dict) else {},
            "stale_anchor_warning": geo_result.get("stale_anchor_warning", "-") if isinstance(geo_result, dict) else "-",
            "current_positioning_branch": "free_space_geometric_3d",
            "fusion_knn_participates": False,
            "calibration_samples_usage": (
                "3d_residual_correction_only" if residual_3d_available else "no_reliable_3d_samples"
            ),
            "p_corr": (
                (p_corr.get("pos_x"), p_corr.get("pos_y"), p_corr.get("pos_z"))
                if isinstance(p_corr, dict)
                else None
            ),
            "p_wcl": (
                (wcl_result.get("pos_x"), wcl_result.get("pos_y"), wcl_result.get("pos_z"))
                if isinstance(wcl_result, dict)
                else None
            ),
        }


class FingerprintLocator(FingerprintKnnLocator):
    """Backward-compatible alias kept for older command lines."""

    def __init__(self, fallback_locator):
        super().__init__(enabled_anchors(), "calibration_samples.csv", fallback_locator)

    def locate(self, frame):
        result = self.fallback_locator.locate(frame)
        if result is not None:
            result["algorithm"] = "fingerprint_alias_fallback_weighted_centroid"
            result["status"] = result["status"] + " / 请改用 fingerprint_knn 或 hybrid"
            self.last_status = result["status"]
        else:
            self.last_status = "fingerprint alias / insufficient anchors"
        return result


def compute_rssi_batch_stats(frames):
    stats = {}
    valid_frames = 0
    std_values = []
    miss_total = 0

    for idx in range(1, 5):
        values = []
        misses = 0
        for frame in frames:
            value = get_float(frame, f"A{idx}")
            state = frame.get(f"S{idx}", "LOST")
            if value is None or state == "LOST":
                misses += 1
            else:
                values.append(value)
        if values:
            mean = sum(values) / len(values)
            variance = sum((value - mean) ** 2 for value in values) / len(values)
            std = math.sqrt(variance)
            stats[f"mean_a{idx}"] = round(mean, 2)
            stats[f"std_a{idx}"] = round(std, 2)
            std_values.append(std)
        else:
            stats[f"mean_a{idx}"] = ""
            stats[f"std_a{idx}"] = ""
        stats[f"miss_a{idx}"] = misses
        miss_total += misses

    for frame in frames:
        usable = 0
        for idx in range(1, 5):
            if get_float(frame, f"A{idx}") is not None and frame.get(f"S{idx}", "LOST") != "LOST":
                usable += 1
        if usable >= 2:
            valid_frames += 1

    if not frames or valid_frames < max(2, int(len(frames) * 0.6)):
        quality_hint = "建议重采"
    elif any(std > 7.0 for std in std_values) or miss_total > len(frames):
        quality_hint = "波动较大"
    else:
        quality_hint = "质量良好"

    stats["valid_frames"] = valid_frames
    stats["quality_hint"] = quality_hint
    return stats


class CalibrationRecorder:
    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_absolute():
            self.path = Path(__file__).resolve().parent / self.path

    def save_sample(
        self,
        label,
        wall_x,
        wall_z,
        frame,
        sample_type="grid_calibration",
        batch_id="",
        point_index="",
        grid_size="",
        batch_stats=None,
        scene_meta=None,
        residual_meta=None,
    ):
        exists = self.path.exists()
        if exists:
            self._upgrade_header_if_needed()
        with self.path.open("a", newline="", encoding="utf-8-sig") as fp:
            writer = csv.DictWriter(fp, fieldnames=CALIBRATION_CSV_FIELDS)
            if not exists:
                writer.writeheader()
            writer.writerow(
                self._row(
                    label,
                    wall_x,
                    wall_z,
                    frame,
                    sample_type,
                    batch_id,
                    point_index,
                    grid_size,
                    batch_stats or {},
                    scene_meta or {},
                    residual_meta or {},
                )
            )
        return self.path

    def _upgrade_header_if_needed(self):
        try:
            with self.path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                old_fields = reader.fieldnames or []
                if all(field in old_fields for field in CALIBRATION_CSV_FIELDS):
                    return
                rows = list(reader)
            backup = self.path.with_name(
                f"{self.path.stem}_before_residual_schema_{time.strftime('%Y%m%d_%H%M%S')}{self.path.suffix}"
            )
            backup.write_text(self.path.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
            with self.path.open("w", encoding="utf-8-sig", newline="") as fp:
                writer = csv.DictWriter(fp, fieldnames=CALIBRATION_CSV_FIELDS)
                writer.writeheader()
                for row in rows:
                    writer.writerow({field: row.get(field, "") for field in CALIBRATION_CSV_FIELDS})
        except Exception:
            return

    def summary(self):
        if not self.path.exists():
            return {"total": 0, "labels": 0, "corrections": 0}
        total = 0
        labels = set()
        corrections = 0
        try:
            with self.path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                for row in reader:
                    total += 1
                    label = (row.get("label") or "").strip()
                    sample_type = (row.get("sample_type") or "").strip()
                    if label and sample_type != "correction":
                        labels.add(label)
                    if sample_type == "correction":
                        corrections += 1
        except Exception:
            return {"total": 0, "labels": 0, "corrections": 0}
        return {"total": total, "labels": len(labels), "corrections": corrections}

    @staticmethod
    def _row(
        label,
        wall_x,
        wall_z,
        frame,
        sample_type,
        batch_id,
        point_index,
        grid_size,
        batch_stats,
        scene_meta,
        residual_meta,
    ):
        area_width = safe_float_or_none(scene_meta.get("area_width_cm"))
        area_height = safe_float_or_none(scene_meta.get("area_height_cm"))
        x_norm = ""
        z_norm = ""
        if area_width and area_width > 0:
            x_norm = round(float(wall_x) / area_width, 6)
        if area_height and area_height > 0:
            z_norm = round(float(wall_z) / area_height, 6)
        row = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "sample_type": sample_type,
            "batch_id": batch_id,
            "point_index": point_index,
            "grid_size": grid_size,
            "scene_id": scene_meta.get("scene_id", ""),
            "area_width_cm": scene_meta.get("area_width_cm", ""),
            "area_height_cm": scene_meta.get("area_height_cm", ""),
            "area_type": scene_meta.get("area_type", ""),
            "anchor_layout_hash": scene_meta.get("anchor_layout_hash", ""),
            "known_x_norm": x_norm,
            "known_z_norm": z_norm,
            "scene_note": scene_meta.get("scene_note", ""),
            "label": label,
            "known_wall_x": wall_x,
            "known_wall_z": wall_z,
            "round": get_int(frame, "ROUND"),
            "find": get_int(frame, "FIND"),
            "dur": get_int(frame, "DUR"),
            "raw_line": frame.get("RAW_LINE", ""),
        }
        for idx in range(1, 5):
            row[f"a{idx}"] = frame.get(f"A{idx}")
            row[f"v{idx}"] = get_int(frame, f"V{idx}")
            row[f"age{idx}"] = get_float(frame, f"AGE{idx}")
            row[f"conf{idx}"] = get_int(frame, f"CONF{idx}")
            row[f"s{idx}"] = frame.get(f"S{idx}")
            row[f"mean_a{idx}"] = batch_stats.get(f"mean_a{idx}", "")
            row[f"std_a{idx}"] = batch_stats.get(f"std_a{idx}", "")
            row[f"miss_a{idx}"] = batch_stats.get(f"miss_a{idx}", "")
        row["valid_frames"] = batch_stats.get("valid_frames", "")
        row["quality_hint"] = batch_stats.get("quality_hint", "")
        for field in (
            "true_x",
            "true_y",
            "true_z",
            "geo_x",
            "geo_y",
            "geo_z",
            "residual_dx",
            "residual_dy",
            "residual_dz",
            "dist_a1",
            "dist_a2",
            "dist_a3",
            "dist_a4",
            "residual_model_version",
            "residual_quality",
        ):
            row[field] = residual_meta.get(field, "")
        anchor_meta = residual_meta.get("anchors", {})
        for idx in range(1, 5):
            meta = anchor_meta.get(f"A{idx}", {})
            row[f"a{idx}_x"] = meta.get("x", "")
            row[f"a{idx}_y"] = meta.get("y", "")
            row[f"a{idx}_z"] = meta.get("z", "")
            row[f"a{idx}_mac"] = meta.get("mac", "")
            row[f"a{idx}_enabled"] = meta.get("enabled", "")
        return row


class MonitorStats:
    def __init__(self, anchors):
        self.anchors = anchors
        self.frames = 0
        self.dur_sum = 0.0
        self.dur_count = 0
        self.insufficient = 0
        self.jumps = 0
        self.quality_sum = 0.0
        self.quality_count = 0
        self.state_counts = {
            anchor.name: {"GOOD": 0, "WEAK": 0, "LOST": 0, "OTHER": 0}
            for anchor in anchors
        }
        self.rssi_values = {anchor.name: [] for anchor in anchors}
        self.miss_counts = {anchor.name: 0 for anchor in anchors}

    def update(self, frame, result):
        self.frames += 1
        dur = get_float(frame, "DUR")
        if dur is not None:
            self.dur_sum += dur
            self.dur_count += 1
        for anchor in self.anchors:
            idx = anchor_index(anchor.name)
            state = frame.get(f"S{idx}", "LOST") if idx else "LOST"
            bucket = state if state in ("GOOD", "WEAK", "LOST") else "OTHER"
            self.state_counts[anchor.name][bucket] += 1
            rssi = get_float(frame, f"A{idx}") if idx else None
            if rssi is None:
                self.miss_counts[anchor.name] += 1
            else:
                self.rssi_values[anchor.name].append(rssi)
        if result is None:
            self.insufficient += 1
        else:
            if result.get("track_break"):
                self.jumps += 1
            self.quality_sum += result.get("quality", 0)
            self.quality_count += 1

    def summary_lines(self):
        avg_dur = self.dur_sum / self.dur_count if self.dur_count else 0.0
        avg_quality = self.quality_sum / self.quality_count if self.quality_count else 0.0
        lines = [
            "=== RSSI3 position summary ===",
            f"Total frames: {self.frames}",
            f"Average scan duration: {avg_dur:.1f} ms",
            f"Insufficient localization frames: {self.insufficient}",
            f"Track jump splits: {self.jumps}",
            f"Average localization quality: {avg_quality:.1f}",
        ]
        for anchor in self.anchors:
            counts = self.state_counts[anchor.name]
            lines.append(
                f"{anchor.name}: GOOD={counts['GOOD']}, WEAK={counts['WEAK']}, LOST={counts['LOST']}"
            )
        return lines

    def experiment_summary_lines(self, calibration_summary, track_points, locator_name):
        avg_dur = self.dur_sum / self.dur_count if self.dur_count else 0.0
        avg_quality = self.quality_sum / self.quality_count if self.quality_count else 0.0
        lines = [
            "=== Experiment Summary ===",
            f"Generated at: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"Total frames: {self.frames}",
            f"Valid position frames: {self.quality_count}",
            f"Average scan duration: {avg_dur:.1f} ms",
            f"Average localization quality: {avg_quality:.1f}",
            f"Insufficient localization frames: {self.insufficient}",
            f"Track jump splits: {self.jumps}",
            f"Track points: {track_points}",
            f"Locator: {locator_name}",
            f"Calibration samples: {calibration_summary['total']}",
            f"Calibration points: {calibration_summary['labels']}",
            f"Correction samples: {calibration_summary['corrections']}",
        ]
        for anchor in self.anchors:
            counts = self.state_counts[anchor.name]
            values = self.rssi_values[anchor.name]
            if values:
                avg = sum(values) / len(values)
                variance = sum((value - avg) ** 2 for value in values) / len(values)
                std = math.sqrt(variance)
                rssi_text = f"avg_rssi={avg:.1f}, std={std:.1f}, n={len(values)}"
            else:
                rssi_text = "avg_rssi=-, std=-, n=0"
            lines.append(
                f"{anchor.name}: GOOD={counts['GOOD']}, WEAK={counts['WEAK']}, "
                f"LOST={counts['LOST']}, MISS={self.miss_counts[anchor.name]}, {rssi_text}"
            )
        return lines


# ---------------------------------------------------------------------------
# Display layer
# ---------------------------------------------------------------------------


class MatplotlibWallScene:
    def __init__(self, parent, anchors, log_callback):
        self.anchors = anchors
        self.log = log_callback
        self.figure = None
        self.ax = None
        self.canvas = None
        self.current_elev = DEFAULT_ELEV
        self.current_azim = DEFAULT_AZIM
        self.zoom_scale = 1.0
        self.view_center = list(DEFAULT_VIEW_CENTER)
        self.view_span = (BASE_X_SPAN, BASE_Y_SPAN, BASE_Z_SPAN)
        self.wall_width = DEFAULT_VIEW_CENTER[0] * 2.0
        self.wall_height = DEFAULT_VIEW_CENTER[2] * 2.0
        self.surface_model = SURFACE_MODEL
        self.area_type = SURFACE_AREA_TYPE
        self.display_y = DEFAULT_Y
        self._axis_points = []
        self.camera_zoom_factor = DEFAULT_CAMERA_ZOOM
        self.min_camera_zoom = 0.35
        self.max_camera_zoom = 4.0
        self._base_get_proj = None
        self.manual_pan_active = False
        self.manual_view_enabled = False
        self.user_camera_modified = False
        self.manual_axis_span = None
        self.fit_margin = 0.14
        self.last_scene_bounds = None
        self.drag_button = None
        self.drag_last = None
        self.pan_start_mouse = None
        self.pan_start_center = None
        self.pan_start_span = None
        self.pan_projection_basis = None

        if not MATPLOTLIB_AVAILABLE:
            msg = (
                "matplotlib is not installed, so the 3D scene cannot be shown.\n"
                "Install it later if needed; this program will not install dependencies.\n\n"
                f"Import error: {MATPLOTLIB_IMPORT_ERROR}"
            )
            tk.Label(parent, text=msg, justify=tk.LEFT, fg="red", padx=14, pady=14).pack(
                fill=tk.BOTH, expand=True
            )
            return

        self.figure = Figure(figsize=(9.4, 7.0), dpi=100)
        self.figure.subplots_adjust(left=0.0, right=0.99, bottom=0.02, top=0.94)
        self.ax = self.figure.add_subplot(111, projection="3d")
        self._maximize_axes()
        self._init_3d_camera_zoom()
        self.ax.view_init(elev=self.current_elev, azim=self.current_azim)
        if hasattr(self.ax, "disable_mouse_rotation"):
            self.ax.disable_mouse_rotation()
        self.canvas = FigureCanvasTkAgg(self.figure, master=parent)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self.canvas.mpl_connect("button_press_event", self._on_mouse_press)
        self.canvas.mpl_connect("button_release_event", self._on_mouse_release)
        self.canvas.mpl_connect("motion_notify_event", self._on_mouse_motion)
        self.canvas.mpl_connect("scroll_event", self._on_scroll)

    def redraw(self, track_segments, latest_position, follow_robot, target_point=None, preserve_camera=False):
        if not MATPLOTLIB_AVAILABLE or self.ax is None:
            return

        self._capture_view()
        self._axis_points = self._collect_axis_points(track_segments, latest_position, target_point)
        if self._axis_points:
            self.last_scene_bounds = self._bounds_from_points(self._axis_points)
        if follow_robot and latest_position:
            self.manual_view_enabled = True
            self.manual_pan_active = True
            self.view_center[0] = latest_position["pos_x"]
            self.view_center[1] = latest_position["pos_y"]
            self.view_center[2] = latest_position["pos_z"]
        elif not preserve_camera and not self.manual_view_enabled and not self.user_camera_modified:
            self.fit_to_view(self._axis_points, reset_angles=False, draw=False)
        self.ax.clear()
        self._maximize_axes()
        self._draw_surface()
        self._draw_anchors()
        self._draw_target(target_point)
        self._draw_track(track_segments)
        self._draw_robot(latest_position)
        self._apply_camera_view()
        self.ax.view_init(elev=self.current_elev, azim=self.current_azim)
        self.ax.legend(loc="upper left", fontsize=8, frameon=True)
        self.figure.subplots_adjust(left=0.0, right=0.99, bottom=0.02, top=0.94)
        self.canvas.draw_idle()

    def _maximize_axes(self):
        if self.ax is not None:
            self.ax.set_position([0.0, 0.03, 0.98, 0.90])

    def reset_view(self):
        if self.ax is None:
            return
        self.fit_to_view(self._axis_points, reset_angles=True, draw=False)
        self._apply_camera_view()
        self.canvas.draw_idle()

    def _init_3d_camera_zoom(self):
        if self.ax is None or self._base_get_proj is not None:
            return
        self._base_get_proj = self.ax.get_proj
        self.ax.get_proj = self._camera_zoom_get_proj

    def _camera_zoom_get_proj(self):
        proj = self._base_get_proj()
        # Matplotlib 3D does not expose CAD-style cursor anchored dolly zoom.
        # Scaling only the projected screen X/Y rows gives a stable visual
        # camera push/pull without touching data coordinates or axis limits.
        proj = proj.copy()
        proj[0, :] *= self.camera_zoom_factor
        proj[1, :] *= self.camera_zoom_factor
        return proj

    def default_view_center(self):
        if self._is_ground_plane():
            return [self.wall_width / 2.0, self.wall_height / 2.0, 0.0]
        if is_free_space_area(self.area_type):
            return [self.wall_width / 2.0, self.display_y / 2.0, self.wall_height / 2.0]
        return [self.wall_width / 2.0, self.display_y, self.wall_height / 2.0]

    def default_view_angles(self):
        if self._is_ground_plane():
            return 58.0, -58.0
        if is_free_space_area(self.area_type):
            return 28.0, -52.0
        return 12.0, -90.0

    def _is_ground_plane(self):
        return is_ground_area(self.area_type)

    def top_view(self):
        self.current_elev = 78.0
        self.current_azim = -90.0
        self.manual_view_enabled = True
        self.manual_pan_active = True
        if self.ax is not None:
            self.ax.view_init(elev=self.current_elev, azim=self.current_azim)
            self.canvas.draw_idle()

    def side_view(self):
        self.current_elev = 5.0
        self.current_azim = -90.0
        self.manual_view_enabled = True
        self.manual_pan_active = True
        if self.ax is not None:
            self.ax.view_init(elev=self.current_elev, azim=self.current_azim)
            self.canvas.draw_idle()

    def zoom_in(self):
        self.zoom_camera(1.12)
        if self.ax is not None:
            self.canvas.draw_idle()

    def zoom_out(self):
        self.zoom_camera(1.0 / 1.12)
        if self.ax is not None:
            self.canvas.draw_idle()

    def zoom_camera(self, factor):
        self.camera_zoom_factor = max(
            self.min_camera_zoom,
            min(self.max_camera_zoom, self.camera_zoom_factor * factor),
        )
        self.manual_view_enabled = True
        self.manual_pan_active = True

    def pan_to(self, position):
        if not position:
            return
        self.manual_view_enabled = True
        self.manual_pan_active = True
        self.view_center[0] = position["pos_x"]
        self.view_center[1] = position["pos_y"]
        self.view_center[2] = position["pos_z"]

    def _capture_view(self):
        if self.ax is not None:
            self.current_elev = max(MIN_ELEV, min(MAX_ELEV, self.ax.elev))
            self.current_azim = self.ax.azim

    def fit_to_view(self, points=None, reset_angles=True, draw=True):
        points = list(points or self._axis_points or [])
        points.extend(self._scene_bounds_points())
        if not points:
            points = [tuple(self.default_view_center())]
        self.last_scene_bounds = self._bounds_from_points(points)
        min_x, max_x, min_y, max_y, min_z, max_z = self.last_scene_bounds
        span_x = max(80.0, max_x - min_x)
        span_y = max(80.0, max_y - min_y)
        span_z = max(80.0, max_z - min_z)
        margin = 1.75
        self.view_center = [
            (min_x + max_x) / 2.0,
            (min_y + max_y) / 2.0,
            (min_z + max_z) / 2.0,
        ]
        self.view_span = (
            max(300.0, span_x * margin),
            max(300.0, span_y * margin),
            max(300.0, span_z * margin),
        )
        self.zoom_scale = 1.0
        self.camera_zoom_factor = DEFAULT_CAMERA_ZOOM
        self.manual_view_enabled = False
        self.user_camera_modified = False
        self.manual_pan_active = False
        self.manual_axis_span = None
        if reset_angles:
            self.current_elev, self.current_azim = self.default_view_angles()
            if self.ax is not None:
                self.ax.view_init(elev=self.current_elev, azim=self.current_azim)
        if draw and self.ax is not None:
            self._apply_camera_view()
            self.canvas.draw_idle()

    def _scene_bounds_points(self):
        points = []
        if is_free_space_area(self.area_type):
            depth = max(1.0, self.display_y)
            for x in (0.0, self.wall_width):
                for y in (0.0, depth):
                    for z in (0.0, self.wall_height):
                        points.append((x, y, z))
        else:
            for u, v in (
                (0.0, 0.0),
                (self.wall_width, 0.0),
                (0.0, self.wall_height),
                (self.wall_width, self.wall_height),
            ):
                points.append(self._surface_point(u, v))
        return points

    def _bounds_from_points(self, points):
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        zs = [p[2] for p in points]
        return (
            min(xs),
            max(xs),
            min(ys),
            max(ys),
            min(zs),
            max(zs),
        )

    def _clamp_view_center(self):
        if not self.last_scene_bounds:
            return
        min_x, max_x, min_y, max_y, min_z, max_z = self.last_scene_bounds
        span_x, span_y, span_z = self.view_span
        scene_span_x = max(1.0, max_x - min_x)
        scene_span_y = max(1.0, max_y - min_y)
        scene_span_z = max(1.0, max_z - min_z)
        limit_x = max(span_x * 0.35, scene_span_x * 0.75)
        limit_y = max(span_y * 0.35, scene_span_y * 0.75)
        limit_z = max(span_z * 0.35, scene_span_z * 0.75)
        self.view_center[0] = max(min_x - limit_x, min(max_x + limit_x, self.view_center[0]))
        self.view_center[1] = max(min_y - limit_y, min(max_y + limit_y, self.view_center[1]))
        self.view_center[2] = max(min_z - limit_z, min(max_z + limit_z, self.view_center[2]))

    def _apply_axis_limits(self):
        self._apply_camera_view()

    def _apply_camera_view(self):
        if self.ax is None:
            return
        self._clamp_view_center()
        cx, cy, cz = self.view_center
        span_x, span_y, span_z = self.view_span
        half_x = max(1.0, span_x) / 2.0
        half_y = max(1.0, span_y) / 2.0
        half_z = max(1.0, span_z) / 2.0
        self.ax.set_xlim(cx - half_x, cx + half_x)
        self.ax.set_ylim(cy - half_y, cy + half_y)
        self.ax.set_zlim(cz - half_z, cz + half_z)
        self._apply_3d_equal_aspect(half_x * 2.0, half_y * 2.0, half_z * 2.0)
        if self._is_ground_plane():
            self.ax.set_xlabel("X 水平位置 / cm")
            self.ax.set_ylabel("Y 地面纵向 / cm")
            self.ax.set_zlabel("Z 高度 / cm")
            self.ax.set_title("表面约束定位：地面平面 X/Y -> 三维轨迹显示")
        elif is_free_space_area(self.area_type):
            self.ax.set_xlabel("X 实验区长度 / cm")
            self.ax.set_ylabel("Y 实验区宽度 / cm")
            self.ax.set_zlabel("Z 实验区高度 / cm")
            self.ax.set_title("自由空间展示：用于答辩三维轨迹演示，非真实高精度三维定位声明")
        else:
            self.ax.set_xlabel("X 水平位置 / cm")
            self.ax.set_ylabel("Y 离墙显示偏移 / cm")
            self.ax.set_zlabel("Z 墙面高度 / cm")
            self.ax.set_title("表面约束定位：平面二维 X/Z -> 三维可视化映射")
        self._apply_nice_ticks(span_x, span_y, span_z)

    def _point_in_current_view(self, x, y, z, margin=0.05):
        span_x, span_y, span_z = self.view_span
        cx, cy, cz = self.view_center
        half_x = span_x * (0.5 + margin)
        half_y = span_y * (0.5 + margin)
        half_z = span_z * (0.5 + margin)
        return (
            cx - half_x <= x <= cx + half_x
            and cy - half_y <= y <= cy + half_y
            and cz - half_z <= z <= cz + half_z
        )

    def _apply_3d_equal_aspect(self, x_span, y_span, z_span):
        if self.ax is None or not hasattr(self.ax, "set_box_aspect"):
            return
        self.ax.set_box_aspect(
            (
                max(1.0, x_span),
                max(1.0, y_span),
                max(1.0, z_span),
            )
        )

    @staticmethod
    def _nice_tick_spacing(span):
        target = max(1.0, span / 6.0)
        base = 10 ** math.floor(math.log10(target))
        for mul in (1, 2, 5, 10):
            step = mul * base
            if step >= target:
                return step
        return 10 * base

    @staticmethod
    def _tick_values(lo, hi, step):
        start = math.ceil(lo / step) * step
        values = []
        value = start
        limit = hi + step * 0.5
        while value <= limit and len(values) < 12:
            values.append(round(value, 6))
            value += step
        return values

    def _apply_nice_ticks(self, x_span, y_span, z_span):
        if self.ax is None:
            return
        for getter, setter, span in (
            (self.ax.get_xlim3d, self.ax.set_xticks, x_span),
            (self.ax.get_ylim3d, self.ax.set_yticks, y_span),
            (self.ax.get_zlim3d, self.ax.set_zticks, z_span),
        ):
            lo, hi = getter()
            setter(self._tick_values(lo, hi, self._nice_tick_spacing(span)))

    def _surface_point(self, wall_x, wall_z):
        return logical_to_3d(
            wall_x,
            wall_z,
            scene_type=self.surface_model,
            area_type=self.area_type,
            display_y=self.display_y,
        )

    def _collect_axis_points(self, track_segments, latest_position, target_point):
        points = []
        if is_free_space_area(self.area_type):
            depth = max(1.0, self.display_y)
            for x in (0.0, self.wall_width):
                for y in (0.0, depth):
                    for z in (0.0, self.wall_height):
                        points.append((x, y, z))
        else:
            for u, v in (
                (0.0, 0.0),
                (self.wall_width, 0.0),
                (0.0, self.wall_height),
                (self.wall_width, self.wall_height),
            ):
                points.append(self._surface_point(u, v))
        for anchor in self.anchors:
            points.append(anchor_xyz(anchor, area_type=self.area_type, display_y=self.display_y))
        for segment in track_segments:
            points.extend(segment)
        if latest_position:
            points.append((latest_position["pos_x"], latest_position["pos_y"], latest_position["pos_z"]))
        if target_point:
            _, x, z = target_point
            points.append(self._surface_point(x, z))
        return points

    def _draw_surface(self):
        self._draw_plane_surface()

    def _draw_plane_surface(self):
        width = self.wall_width
        height = self.wall_height
        x_step = max(50, int(width / 5))
        z_step = max(50, int(height / 5))
        if is_free_space_area(self.area_type):
            depth = max(1.0, self.display_y)
            x_step = self._nice_tick_spacing(width)
            y_step = self._nice_tick_spacing(depth)
            z_step = self._nice_tick_spacing(height)
            for x in self._tick_values(0, width, x_step):
                for y in (0, depth):
                    self.ax.plot([x, x], [y, y], [0, height], color="#d1d5db", linewidth=0.8)
            for x in (0, width):
                for z in self._tick_values(0, height, z_step):
                    self.ax.plot([x, x], [0, depth], [z, z], color="#d1d5db", linewidth=0.8)
            for y in self._tick_values(0, depth, y_step):
                for z in (0, height):
                    self.ax.plot([0, width], [y, y], [z, z], color="#d1d5db", linewidth=0.8)
            self.ax.text(0, 0, 0, "O", color="#334155")
            self.ax.text(width, 0, 0, "X+", color="#334155")
            self.ax.text(0, depth, 0, "Y+", color="#334155")
            self.ax.text(0, 0, height, "Z+", color="#334155")
            return
        if self._is_ground_plane():
            x_step = self._nice_tick_spacing(width)
            z_step = self._nice_tick_spacing(height)
            for x in self._tick_values(0, width, x_step):
                self.ax.plot([x, x], [0, height], [0, 0], color="#d1d5db", linewidth=0.7)
            for y in self._tick_values(0, height, z_step):
                self.ax.plot([0, width], [y, y], [0, 0], color="#d1d5db", linewidth=0.7)
            self.ax.plot(
                [0, width, width, 0, 0],
                [0, 0, height, height, 0],
                [0, 0, 0, 0, 0],
                color="#6b7280",
                linewidth=1.2,
            )
            self.ax.text(0, 0, 0, "O(0,0)", color="#334155")
            self.ax.text(width, 0, 0, "X+", color="#334155")
            self.ax.text(0, height, 0, "Y/表面纵向+", color="#334155")
        else:
            plane_y = self.display_y
            x_step = self._nice_tick_spacing(width)
            z_step = self._nice_tick_spacing(height)
            for x in self._tick_values(0, width, x_step):
                self.ax.plot([x, x], [plane_y, plane_y], [0, height], color="#d1d5db", linewidth=0.7)
            for z in self._tick_values(0, height, z_step):
                self.ax.plot([0, width], [plane_y, plane_y], [z, z], color="#d1d5db", linewidth=0.7)
            self.ax.plot(
                [0, width, width, 0, 0],
                [plane_y, plane_y, plane_y, plane_y, plane_y],
                [0, 0, height, height, 0],
                color="#6b7280",
                linewidth=1.2,
            )
            self.ax.text(0, plane_y, 0, "O(0,0)", color="#334155")
            self.ax.text(width, plane_y, 0, "X+", color="#334155")
            self.ax.text(0, plane_y, height, "Z/高度+", color="#334155")

    def _draw_anchors(self):
        first = True
        for anchor in self.anchors:
            x, y, z = anchor_xyz(anchor, area_type=self.area_type, display_y=self.display_y)
            self.ax.scatter(
                [x],
                [y],
                [z],
                s=80,
                color="#f97316",
                marker="^",
                label="信标" if first else None,
            )
            if self._point_in_current_view(x, y, z, margin=0.15):
                self.ax.text(x, y, z + 12, self._anchor_3d_label(anchor, x, y, z), color="#9a3412")
            first = False

    @staticmethod
    def _anchor_3d_label(anchor, x, y, z):
        idx = anchor_index(anchor.name) or anchor.name
        suffix = (anchor.mac or "").replace(":", "")[-4:] or "未配置"
        return f"信标{idx}（{anchor.name}）尾号{suffix}\n3D=({x:.0f},{y:.0f},{z:.0f})"

    def _draw_track(self, track_segments):
        first = True
        for segment in track_segments:
            if len(segment) < 2:
                continue
            xs = [p[0] for p in segment]
            ys = [p[1] for p in segment]
            zs = [p[2] for p in segment]
            self.ax.plot(
                xs,
                ys,
                zs,
                color="#2563eb",
                linewidth=2.0,
                label="轨迹" if first else None,
            )
            first = False

    def _draw_robot(self, latest_position):
        if not latest_position:
            return
        x = latest_position["pos_x"]
        y = latest_position["pos_y"]
        z = latest_position["pos_z"]
        self.ax.scatter([x], [y], [z], s=95, color="#dc2626", marker="o", label="定位目标")
        if self._point_in_current_view(x, y, z, margin=0.12):
            self.ax.text(x, y + 8, z + 8, "定位目标", color="#b91c1c")

    def _draw_target(self, target_point):
        if not target_point:
            return
        label, x, z = target_point
        px, py, pz = self._surface_point(x, z)
        self.ax.scatter([px], [py], [pz], s=90, color="#7c3aed", marker="x", label="标定目标点")
        if self._point_in_current_view(px, py, pz, margin=0.12):
            self.ax.text(px, py + 8, pz + 10, str(label), color="#5b21b6")

    def _on_mouse_press(self, event):
        if event.inaxes != self.ax:
            return
        if getattr(event, "dblclick", False):
            self.reset_view()
            return
        self.drag_button = event.button
        self.drag_last = (event.x, event.y)
        if event.button in (2, 3):
            self._begin_screen_pan(event)

    def _on_mouse_release(self, event):
        self.drag_button = None
        self.drag_last = None
        self.pan_start_mouse = None
        self.pan_start_center = None
        self.pan_start_span = None
        self.pan_projection_basis = None

    def _on_mouse_motion(self, event):
        if self.drag_button is None or self.drag_last is None or event.x is None or event.y is None:
            return

        if self.drag_button == 1:
            dx = event.x - self.drag_last[0]
            dy = event.y - self.drag_last[1]
            self.drag_last = (event.x, event.y)
            self.current_azim -= dx * 0.35
            self.current_elev = max(MIN_ELEV, min(MAX_ELEV, self.current_elev - dy * 0.25))
            self.manual_view_enabled = True
            self.user_camera_modified = True
            self.ax.view_init(elev=self.current_elev, azim=self.current_azim)
            self.canvas.draw_idle()
        elif self.drag_button in (2, 3):
            dx = event.x - self.pan_start_mouse[0]
            dy = event.y - self.pan_start_mouse[1]
            self._pan_view_by_pixels(dx, dy)

    def _begin_screen_pan(self, event):
        x0, x1 = self.ax.get_xlim3d()
        y0, y1 = self.ax.get_ylim3d()
        z0, z1 = self.ax.get_zlim3d()
        self.pan_start_mouse = (event.x, event.y)
        self.pan_start_center = tuple(self.view_center)
        self.pan_start_span = (
            max(1.0, abs(x1 - x0)),
            max(1.0, abs(y1 - y0)),
            max(1.0, abs(z1 - z0)),
        )
        self.pan_projection_basis = self._screen_pan_projection_basis()

    def _screen_pan_projection_basis(self):
        try:
            from mpl_toolkits.mplot3d import proj3d
        except Exception:
            return None
        cx, cy, cz = self.view_center
        spans = self.pan_start_span or (BASE_X_SPAN, BASE_Y_SPAN, BASE_Z_SPAN)
        steps = [max(1.0, span / 12.0) for span in spans]
        matrix = self.ax.get_proj()

        def project(point):
            x2, y2, _ = proj3d.proj_transform(point[0], point[1], point[2], matrix)
            return self.ax.transData.transform((x2, y2))

        center_screen = project((cx, cy, cz))
        columns = []
        for axis, step in enumerate(steps):
            point = [cx, cy, cz]
            point[axis] += step
            screen = project(point)
            columns.append(
                (
                    (screen[0] - center_screen[0]) / step,
                    (screen[1] - center_screen[1]) / step,
                )
            )
        return columns

    def _pan_view_by_pixels(self, dx, dy):
        if self.ax is None or self.canvas is None:
            return
        if not (self.pan_start_center and self.pan_start_span):
            return
        shift_x, shift_y, shift_z = self._screen_pan_center_shift(dx, dy)
        self.view_center[0] = self.pan_start_center[0] + shift_x
        self.view_center[1] = self.pan_start_center[1] + shift_y
        self.view_center[2] = self.pan_start_center[2] + shift_z
        self.manual_pan_active = True
        self.manual_view_enabled = True
        self.user_camera_modified = True
        self.view_span = self.pan_start_span
        self.manual_axis_span = self.pan_start_span
        self._apply_axis_limits()
        self.canvas.draw_idle()

    def _screen_pan_center_shift(self, dx, dy):
        basis = self.pan_projection_basis
        if basis:
            # Columns are pixel displacement per +1 world unit on X/Y/Z.
            # For a fixed scene, moving the view center by c moves the scene by
            # approximately -A*c on screen. Solve the minimum-norm inverse so
            # the whole scene follows the mouse without changing axis spans.
            a = basis
            s00 = sum(col[0] * col[0] for col in a)
            s01 = sum(col[0] * col[1] for col in a)
            s11 = sum(col[1] * col[1] for col in a)
            det = s00 * s11 - s01 * s01
            if abs(det) > 1e-9:
                b0 = dx
                b1 = dy
                inv_b0 = (s11 * b0 - s01 * b1) / det
                inv_b1 = (-s01 * b0 + s00 * b1) / det
                world_dx = sum(col[0] * inv_b0 + col[1] * inv_b1 for col in a[:1])
                world_dy = sum(col[0] * inv_b0 + col[1] * inv_b1 for col in a[1:2])
                world_dz = sum(col[0] * inv_b0 + col[1] * inv_b1 for col in a[2:3])
                return -world_dx, -world_dy, -world_dz

        # Projection fallback: preserve the old intuitive directions, but still
        # keep fixed axis spans and move only view_center.
        x_span, y_span, z_span = self.pan_start_span
        widget = self.canvas.get_tk_widget()
        width_px = max(1.0, float(widget.winfo_width() or 700))
        height_px = max(1.0, float(widget.winfo_height() or 520))
        horizontal_units = -dx * max(x_span, y_span) / width_px
        vertical_units = dy * z_span / height_px
        azim = math.radians(self.current_azim)
        return (
            horizontal_units * math.cos(azim),
            horizontal_units * math.sin(azim),
            vertical_units,
        )

    def _on_scroll(self, event):
        if event.inaxes != self.ax:
            return
        factor = 1.08 if event.button == "up" else 1.0 / 1.08
        self.camera_zoom_factor = max(
            self.min_camera_zoom,
            min(self.max_camera_zoom, self.camera_zoom_factor * factor),
        )
        self.manual_view_enabled = True
        self.user_camera_modified = True
        self.canvas.draw_idle()


class Rssi3MonitorApp:
    def __init__(self, root, args):
        self.root = root
        self.args = args
        self.anchors = enabled_anchors()
        self.root.title("BLE RSSI 表面约束三维定位与可视化平台")
        self.root.geometry("1340x880")

        self.data_queue = queue.Queue()
        self.log_queue = queue.Queue()
        self.done_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.source = None
        self.source_label = self._source_label()
        self.locator = self._create_locator(args.locator)
        self.calibration = CalibrationRecorder(args.calibration_csv)
        self.stats = MonitorStats(self.anchors)
        self.latest_frame = None
        self.latest_position = None
        self.last_valid_live_position = None
        self.display_position = None
        self.recent_rssi_frames = deque(maxlen=30)
        self.rssi3_receive_times = deque(maxlen=30)
        self.recent_raw_lines = deque(maxlen=8)
        self.latest_raw_serial_line = "-"
        self.latest_protocol_raw_line = "-"
        self.latest_non_protocol_line = "-"
        self.last_raw_serial_ts = 0.0
        self.last_stream_stall_log_ts = 0.0
        self.serial_stream_stalled = False
        self.track_segments = [[]]
        self.pending_track_break = False
        self.thesis_test_recent_samples = deque(maxlen=200)
        self.thesis_test_last_recorded_frame_id = 0
        self.thesis_track_start_ts = 0.0
        self.thesis_track_last_ts = 0.0
        self.latest_position_frame_id = 0
        self.last_track_frame_id = 0
        self.packet_count = 0
        self.position_update_count = 0
        self.serial_lines_total = 0
        self.protocol_frame_count = 0
        self.rssi3_frame_count = 0
        self.dbg_lines_total = 0
        self.dbg_lines_throttled = 0
        self.other_non_protocol_lines = 0
        self.plot_update_count = 0
        self.last_protocol_frame_time = 0.0
        self.last_dbg_log_emit_ts = 0.0
        self.last_ui_log_update_ts = 0.0
        self.last_frame_round = "-"
        self.last_position_reason = "等待数据"
        self.last_plot_update_time = "-"
        self.last_plot_update_ts = 0.0
        self.last_position_update_time = "-"
        self.last_position_update_ts = 0.0
        self.last_disconnect_time = "-"
        self.last_source_stop_diag = "未断开"
        self.latest_raw_position_diag = "-"
        self.latest_display_point_diag = "-"
        self.latest_locator_result_diag = "-"
        self.latest_fallback_result_diag = "-"
        self.latest_unfiltered_locator_result = None
        self.latest_output_source = "等待数据"
        self.latest_fallback_reason = "-"
        self.latest_filter_input_diag = "-"
        self.latest_filter_output_diag = "-"
        self.latest_filter_decision = "等待数据"
        self.latest_filter_reject_reason = "-"
        self.stationary_state = "waiting"
        self.hold_reason = "-"
        self.position_jump_cm = "-"
        self.pending_jump_candidate = None
        self.pending_jump_count = 0
        self.latest_locator_name_diag = args.locator
        self.last_track_append_time = "-"
        self.last_track_append_reason = "等待数据"
        self.latest_raw_position_diag = "-"
        self.latest_display_point_diag = "-"
        self.latest_locator_result_diag = "-"
        self.latest_fallback_result_diag = "-"
        self.latest_unfiltered_locator_result = None
        self.latest_output_source = "等待数据"
        self.latest_fallback_reason = "-"
        self.latest_filter_input_diag = "-"
        self.latest_filter_output_diag = "-"
        self.latest_filter_decision = "等待数据"
        self.latest_filter_reject_reason = "-"
        self.latest_locator_name_diag = args.locator
        self.last_track_append_time = "-"
        self.last_track_append_reason = "等待数据"
        self.follow_robot = False
        self.refresh_paused = False
        self.focus_view_active = False
        self.plot_dirty = True
        self.csv_file = None
        self.csv_writer = None
        self.status_vars = {}
        self.overview_vars = {}
        self.signal_card_vars = {}
        self.signal_card_widgets = {}
        self.nav_buttons = {}
        self.workflow_tab_specs = []
        self.calibration_pending = 0
        self.calibration_running = False
        self.calibration_batch_frames = []
        self.calibration_batch_stats = None
        self.calibration_batch_id = ""
        self.calibration_batch_label = ""
        self.calibration_batch_wall_x = None
        self.calibration_batch_wall_z = None
        self.calibration_batch_true_pos = None
        self.calibration_batch_point_index = ""
        self.calibration_batch_grid_size = ""
        self.calibration_residual_baseline_source = "-"
        self.distance_calibration_running = False
        self.distance_calibration_state = "idle"
        self.distance_calibration_pending_row = None
        self.distance_calibration_started_at = 0.0
        self.distance_calibration_target_anchor = "A1"
        self.distance_calibration_distance_cm = 0.0
        self.distance_calibration_target_frames = 30
        self.distance_calibration_max_seconds = 90.0
        self.distance_calibration_total_rssi4_frames = 0
        self.distance_calibration_anchor_values = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_calibration_last_values = {}
        self.distance_calibration_raw_frames = []
        self.distance_batch_running = False
        self.distance_batch_state = "idle"
        self.distance_batch_selected_anchors = []
        self.distance_batch_pending_rows = []
        self.distance_batch_pending_raw = {}
        self.distance_batch_group_id = ""
        self.distance_batch_time_token = ""
        self.distance_batch_started_at = 0.0
        self.distance_batch_distance_cm = 0.0
        self.distance_batch_target_frames = 30
        self.distance_batch_max_seconds = 90.0
        self.distance_batch_total_rssi4_frames = 0
        self.distance_batch_anchor_values = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_batch_raw_frames = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.grid_points = []
        self.grid_index = 0
        self.current_target = None
        self.current_mode = AppMode.IDLE
        self.current_data_source_kind = DataSourceKind.NONE
        self.serial_status = "未连接"
        self.serial_open_failed = False
        self.last_serial_error_message = ""
        self.connection_attempt_id = 0
        self.active_source_id = 0
        self.connecting = False
        self.stop_requested = False
        self.last_source_open_time = "-"
        self.last_source_close_time = "-"
        self.last_source_open_ts = 0.0
        self.last_source_close_ts = 0.0
        self.last_source_port = "-"
        self.last_handle_frame_ts = 0.0
        self.last_locator_ts = 0.0
        self.last_filter_ts = 0.0
        self.latest_locator_valid = False
        self.latest_position_valid = False
        self.latest_raw_locator_pos_diag = "-"
        self.latest_mapped_position_diag = "-"
        self.coordinate_constraint_applied = "否"
        self.coordinate_constraint_reason = "-"
        self.available_ports = "-"
        self.last_protocol = "-"
        self.config_path = args.config_path
        self.wall_width = DEFAULT_VIEW_CENTER[0] * 2.0
        self.wall_height = DEFAULT_VIEW_CENTER[2] * 2.0
        self.area_type_var = tk.StringVar(value=SURFACE_AREA_TYPE)
        self.surface_model_var = tk.StringVar(value=self._surface_model_label(SURFACE_MODEL))
        self.scene_choice_var = tk.StringVar(value=self._scene_choice_from_config())
        self.display_depth_var = tk.StringVar(value=f"{DEFAULT_Y:.0f}")
        self.source_type_var = tk.StringVar(value=self._initial_source_type())
        self.port_var = tk.StringVar(value=args.wireless_port or args.port or "COM6")
        self.replay_path_var = tk.StringVar(value=args.replay or "rssi3_log.csv")
        self.next_step_var = tk.StringVar(value="下一步：先检查试验区域与信标坐标，再连接设备。")
        self.signal_summary_var = tk.StringVar(value="信号检查：等待数据")
        self.connection_feedback_var = tk.StringVar(value="连接状态：未开始。请先在首页选择工作台。")
        self.demo_notice_var = tk.StringVar(value="")
        self.demo_active = False
        self.demo_saved_config_data = None
        self.demo_saved_args = None
        self.preview_canvas = None

        self._build_ui()
        cal_summary = self.calibration.summary()
        rows = self._read_calibration_record_rows()
        current_points, current_batches, _fallback_used = self._calibration_point_summaries(rows)
        scene_stats = self._calibration_scene_sample_stats(rows)
        if cal_summary["total"] == 0:
            self.log_queue.put(
                "当前场景暂无校准样本：fusion_rssi 将先依赖 RSSI 三维几何定位；采集真实位置样本后可建立残差修正模型。"
            )
        else:
            self.log_queue.put(
                f"已加载校准样本：当前场景 {len(current_points)} 个真实位置/{len(current_batches)} 批；"
                f"布局兼容 {scene_stats['compatible_scene_sample_count']} 行已纳入，"
                f"不兼容 {scene_stats['incompatible_sample_count']} 行未参与，"
                f"correction {scene_stats['correction_rows']} 行作为残差修正记录保留。"
            )
        self.log_queue.put(self._locator_recommendation_text())
        self.log_queue.put("系统已启动：当前未连接数据源，请先选择工作模式。")
        self._poll_queues()
        self._plot_timer()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _source_label(self):
        if self.args.replay:
            return "replay"
        if self.args.simulate:
            return "simulate"
        if self.args.wireless_port:
            return "serial_wireless"
        if self.args.wireless:
            return "wireless"
        if self.args.port:
            return "serial_usb"
        return "not_started"

    def _human_source_label(self):
        labels = {
            "serial_usb": f"真实硬件 USB 串口 {self.args.port}",
            "serial_wireless": f"真实硬件蓝牙无线串口 {self.args.wireless_port}",
            "replay": f"回放文件 {self.args.replay}",
            "simulate": f"虚拟数据 {self.args.simulate_path}/{self.args.simulate_protocol.upper()}",
            "wireless": "预留无线端点",
            "not_started": "未选择数据源",
        }
        return labels.get(self.source_label, self.source_label)

    def _initial_source_type(self):
        if self.args.replay:
            return "离线回放"
        if self.args.simulate:
            return "虚拟数据"
        if self.args.wireless_port:
            return "蓝牙无线串口"
        if self.args.port:
            return "USB调试串口（高级）"
        return "蓝牙无线串口"

    @staticmethod
    def _surface_model_label(model):
        return {
            "plane": "平面表面",
            "demo": "虚拟演示",
        }.get(model, "平面表面")

    def _surface_model_code(self):
        return {
            "平面表面": "plane",
            "虚拟演示": "demo",
            "plane": "plane",
            "demo": "demo",
        }.get(self.surface_model_var.get(), "plane")

    def _locator_recommendation_text(self):
        source = getattr(self.args, "locator_from", "unknown")
        source_text = {
            "command_line": "命令行 --locator",
            "config": "rssi3_config.json defaults.algorithm",
            "built_in_default": "程序内置默认",
        }.get(source, source)
        if self.args.locator == "fusion_rssi":
            return f"推荐算法：fusion_rssi（三维融合定位）已启用；来源：{source_text}"
        return (
            f"推荐算法：fusion_rssi（三维融合定位）。当前算法为 {self.args.locator}，"
            f"来源：{source_text}；当前未启用三维融合主线。"
        )

    def _scene_choice_from_config(self):
        if is_free_space_area(SURFACE_AREA_TYPE):
            return "自由空间展示"
        if is_wall_area(SURFACE_AREA_TYPE):
            return "墙面实验"
        return "地面实验"

    @staticmethod
    def _scene_config(choice):
        if choice == "墙面实验":
            return "垂直墙面实验", "plane"
        if choice == "自由空间展示":
            return "自由空间/实验区域", "plane"
        return "平面地面实验", "plane"

    def _current_scene_profile(self):
        grid_size = ""
        if hasattr(self, "grid_size_var"):
            grid_value = str(self.grid_size_var.get() or "").strip()
            grid_size = f"{grid_value}x{grid_value}" if grid_value and "x" not in grid_value.lower() else grid_value
        if not grid_size and self.grid_points:
            grid_size = str(self.grid_points[0].get("grid_size") or "")
        area_width = max(0.0, float(getattr(self, "wall_width", 0.0) or 0.0))
        area_height = max(0.0, float(getattr(self, "wall_height", 0.0) or 0.0))
        layout_hash = anchor_layout_hash(self.anchors)
        return {
            "scene_id": scene_profile_id(
                area_type=SURFACE_AREA_TYPE,
                width=area_width,
                height=area_height,
                grid_size=grid_size,
                anchors=self.anchors,
            ),
            "area_width_cm": round(area_width, 3),
            "area_height_cm": round(area_height, 3),
            "area_type": SURFACE_AREA_TYPE,
            "anchor_layout_hash": layout_hash,
            "grid_size": grid_size,
            "scene_note": "current_scene",
        }

    def _calibration_baseline_position_from_frame(self, frame):
        if is_ground_area(SURFACE_AREA_TYPE) or is_wall_area(SURFACE_AREA_TYPE):
            geo = GeometricRssiLocator(self.anchors).locate(frame)
            geo_result = None
            if isinstance(geo, dict):
                try:
                    wall_x = float(geo.get("wall_x"))
                    wall_z = float(geo.get("wall_z"))
                except (TypeError, ValueError):
                    wall_x = float("nan")
                    wall_z = float("nan")
                if math.isfinite(wall_x) and math.isfinite(wall_z):
                    pos_x, pos_y, pos_z = self._surface_position_to_true_xyz(wall_x, wall_z)
                    geo_result = geo.copy()
                    geo_result.update(
                        {
                            "wall_x": wall_x,
                            "wall_z": wall_z,
                            "pos_x": pos_x,
                            "pos_y": pos_y,
                            "pos_z": pos_z,
                            "algorithm": "surface_constrained_baseline_geo",
                            "baseline_source": "surface_constrained_baseline_geo",
                        }
                    )
            wcl_result = self._calibration_wcl_surface_baseline_from_frame(frame)
            geo_ok, geo_reason = self._calibration_surface_baseline_usable(geo_result)
            if geo_ok:
                geo_result["baseline_gate_reason"] = geo_reason
                return geo_result, "surface_constrained_baseline_geo"
            if isinstance(wcl_result, dict):
                wcl_result["baseline_gate_reason"] = f"geo_rejected:{geo_reason}"
                return wcl_result, "surface_constrained_baseline_wcl"
            return None, f"surface_constrained_baseline_no_result:{geo_reason}"
        geo = Geometric3DRssiLocator(self.anchors).locate(frame)
        if isinstance(geo, dict):
            geo = geo.copy()
            geo["baseline_source"] = "raw_3d_baseline"
            return geo, "raw_3d_baseline"
        return None, "raw_3d_baseline_no_result"

    def _calibration_wcl_surface_baseline_from_frame(self, frame):
        weighted_u = 0.0
        weighted_v = 0.0
        total_weight = 0.0
        used = []
        for anchor in self.anchors:
            snap = anchor_snapshot(frame, anchor)
            weight = rssi_weight(
                snap["rssi"],
                snap["conf"],
                snap["state"],
                snap["valid"] == 1,
                snap["age"],
            )
            if weight <= 0.0:
                continue
            ax, ay, az = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            weighted_u += ax * weight
            weighted_v += (ay if is_ground_area(SURFACE_AREA_TYPE) else az) * weight
            total_weight += weight
            used.append(anchor.name)
        if len(used) < 2 or total_weight <= 0.0:
            return None
        width, height, _diag = self._calibration_surface_extent()
        wall_x = weighted_u / total_weight
        wall_z = weighted_v / total_weight
        if width > 0.0:
            wall_x = max(0.0, min(width, wall_x))
        if height > 0.0:
            wall_z = max(0.0, min(height, wall_z))
        pos_x, pos_y, pos_z = self._surface_position_to_true_xyz(wall_x, wall_z)
        return {
            "wall_x": wall_x,
            "wall_z": wall_z,
            "pos_x": pos_x,
            "pos_y": pos_y,
            "pos_z": pos_z,
            "quality": 35,
            "valid_count": len(used),
            "used_anchors": used,
            "algorithm": "surface_constrained_baseline_wcl",
            "status": "校准保存使用表面 WCL baseline",
            "baseline_source": "surface_constrained_baseline_wcl",
        }

    def _calibration_surface_extent(self):
        try:
            width = float(self.wall_width)
            height = float(self.wall_height)
        except (TypeError, ValueError):
            width, height = 0.0, 0.0
        diag = math.hypot(width, height) if width > 0.0 and height > 0.0 else 160.0
        return width, height, max(80.0, diag)

    def _calibration_surface_baseline_usable(self, result):
        if not isinstance(result, dict):
            return False, "geo_missing"
        try:
            pos_x = float(result.get("pos_x"))
            pos_y = float(result.get("pos_y"))
            pos_z = float(result.get("pos_z"))
        except (TypeError, ValueError):
            return False, "geo_invalid"
        if not all(math.isfinite(value) for value in (pos_x, pos_y, pos_z)):
            return False, "geo_invalid"
        width, height, diag = self._calibration_surface_extent()
        surface_u = pos_x
        surface_v = pos_y if is_ground_area(SURFACE_AREA_TYPE) else pos_z
        if width > 0.0 and height > 0.0:
            if surface_u < -width or surface_u > 2.0 * width or surface_v < -height or surface_v > 2.0 * height:
                return False, "geo_outside_expanded_safety"
        residual_cm = result.get("residual_cm")
        try:
            residual_value = float(residual_cm)
        except (TypeError, ValueError):
            residual_value = 9999.0
        if residual_value > max(2.0 * diag, 240.0):
            return False, "geo_residual_too_large"
        if int(result.get("valid_count") or 0) < 3:
            return False, "geo_not_enough_anchors"
        return True, "geo_accepted"

    def _residual_meta_for_sample(self, wall_x, wall_z, frame, batch_stats=None, true_pos=None):
        if true_pos is None:
            true_x, true_y, true_z = self._surface_position_to_true_xyz(wall_x, wall_z)
        else:
            true_x, true_y, true_z = true_pos
        meta = {
            "true_x": round(float(true_x), 3),
            "true_y": round(float(true_y), 3),
            "true_z": round(float(true_z), 3),
            "residual_model_version": "residual_3d_v1",
            "residual_quality": "invalid_geo",
            "anchors": {},
        }
        for anchor in ANCHORS:
            x, y, z = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            meta["anchors"][anchor.name] = {
                "x": round(float(x), 3),
                "y": round(float(y), 3),
                "z": round(float(z), 3),
                "mac": anchor.mac,
                "enabled": int(bool(anchor.enabled)),
            }
        geo, baseline_source = self._calibration_baseline_position_from_frame(frame)
        meta["residual_model_version"] = f"residual_3d_v1_{baseline_source}"
        self.calibration_residual_baseline_source = baseline_source
        if not isinstance(geo, dict):
            return meta
        distances = geo.get("estimated_distances") or {}
        for idx in range(1, 5):
            value = distances.get(f"A{idx}", "")
            meta[f"dist_a{idx}"] = round(float(value), 3) if isinstance(value, (int, float)) else ""
        algorithm = str(geo.get("algorithm", ""))
        try:
            geo_x = float(geo.get("pos_x"))
            geo_y = float(geo.get("pos_y"))
            geo_z = float(geo.get("pos_z"))
        except (TypeError, ValueError):
            return meta
        if not all(math.isfinite(value) for value in (geo_x, geo_y, geo_z)):
            return meta
        meta["geo_x"] = round(geo_x, 3)
        meta["geo_y"] = round(geo_y, 3)
        meta["geo_z"] = round(geo_z, 3)
        if int(geo.get("valid_count") or 0) < 2:
            meta["residual_quality"] = "invalid_geo"
            return meta
        meta["residual_dx"] = round(float(true_x) - geo_x, 3)
        meta["residual_dy"] = round(float(true_y) - geo_y, 3)
        meta["residual_dz"] = round(float(true_z) - geo_z, 3)
        residual_norm = math.sqrt(
            float(meta["residual_dx"]) * float(meta["residual_dx"])
            + float(meta["residual_dy"]) * float(meta["residual_dy"])
            + float(meta["residual_dz"]) * float(meta["residual_dz"])
        )
        residual_cm = geo.get("residual_cm")
        valid_frames = 0
        if batch_stats:
            valid_frames = int(batch_stats.get("valid_frames") or 0)
        try:
            residual_value = float(residual_cm)
        except (TypeError, ValueError):
            residual_value = 999.0
        _width, _height, diag = self._calibration_surface_extent()
        if residual_norm > max(2.0 * diag, 240.0):
            meta["residual_quality"] = "invalid_geo"
        elif valid_frames < 2 or residual_value > max(1.5 * diag, 180.0) or residual_norm > max(1.25 * diag, 160.0):
            meta["residual_quality"] = "weak_geo"
        else:
            meta["residual_quality"] = "good"
        return meta

    def _create_locator(self, name):
        if name == "centroid":
            name = "weighted_centroid"
        elif name == "fingerprint":
            name = "fingerprint_knn"
        knn_cfg = self.args.config_data.get("knn", {}) if hasattr(self.args, "config_data") else {}
        k = int(knn_cfg.get("k", 3))
        min_samples = int(knn_cfg.get("min_samples", 3))
        base = WeightedCentroidLocator(self.anchors)
        if name == "fingerprint_knn":
            return FingerprintKnnLocator(
                self.anchors,
                self.args.calibration_csv,
                base,
                k=k,
                min_samples=min_samples,
                scene_profile_provider=self._current_scene_profile,
            )
        if name == "hybrid":
            knn = FingerprintKnnLocator(
                self.anchors,
                self.args.calibration_csv,
                WeightedCentroidLocator(self.anchors),
                k=k,
                min_samples=min_samples,
                scene_profile_provider=self._current_scene_profile,
            )
            return HybridLocator(knn, base)
        if name == "fusion_rssi":
            knn = FingerprintKnnLocator(
                self.anchors,
                self.args.calibration_csv,
                WeightedCentroidLocator(self.anchors),
                k=k,
                min_samples=min_samples,
                scene_profile_provider=self._current_scene_profile,
            )
            return FusionRssiLocator(
                self.anchors,
                self.args.calibration_csv,
                knn,
                k=k,
                min_samples=min_samples,
                scene_profile_provider=self._current_scene_profile,
            )
        if name == "geometric_rssi":
            geom_cfg = self.args.config_data.get("geometric_rssi", {}) if hasattr(self.args, "config_data") else {}
            return GeometricRssiLocator(
                self.anchors,
                rssi_at_1m=float(geom_cfg.get("rssi_at_1m", -48.0)),
                path_loss_n=float(geom_cfg.get("path_loss_n", 2.2)),
                min_distance_cm=float(geom_cfg.get("min_distance_cm", 10.0)),
                max_distance_cm=float(geom_cfg.get("max_distance_cm", 500.0)),
            )
        if name == "geometric_3d_rssi":
            geom_cfg = self.args.config_data.get("geometric_3d_rssi", {}) if hasattr(self.args, "config_data") else {}
            return Geometric3DRssiLocator(
                self.anchors,
                rssi_at_1m=float(geom_cfg.get("rssi_at_1m", -55.0)),
                path_loss_n=float(geom_cfg.get("path_loss_n", 2.2)),
                min_distance_cm=float(geom_cfg.get("min_distance_cm", 10.0)),
                max_distance_cm=float(geom_cfg.get("max_distance_cm", 1000.0)),
                max_age_s=float(geom_cfg.get("max_age_s", 8.0)),
            )
        return base

    def set_mode(self, mode_name):
        self.current_mode = mode_name
        if "mode" in self.status_vars:
            self.status_vars["mode"].set(f"交互模式：{self.current_mode}")
        self._set_overview("mode", f"当前模式：{self.current_mode}")
        self._log(f"已切换到：{self.current_mode}")

    def switch_mode(self, new_mode, page_index=0, data_source_kind=None, clear_track=True):
        """Central mode switch: stop old streams so demo/replay/real data never mix."""
        self._stop_source(silent=True)
        self._drain_runtime_queues()
        if self.demo_active and new_mode != AppMode.DEMO_CENTER:
            self._restore_demo_sandbox()
        if clear_track:
            self._clear_track_state(log=False)
            self._reset_runtime_measurements()
        if new_mode != AppMode.CALIBRATION:
            self.current_target = None
        self.set_mode(new_mode)
        self.current_data_source_kind = data_source_kind or DataSourceKind.NONE
        self._set_overview("source", f"数据来源：{self.current_data_source_kind}")
        self._set_overview("connection", "连接状态：未连接")
        self.serial_status = "未连接"
        self.serial_open_failed = False
        self.last_serial_error_message = ""
        if "serial" in self.status_vars:
            self.status_vars["serial"].set("串口状态：未连接")
        self._reset_top_status_for_mode(new_mode)
        self.connection_feedback_var.set("已切换模式，旧数据源已停止。")
        self._show_workflow_step(page_index)
        self.plot_dirty = True

    def _is_source_alive(self):
        return self.source is not None and self.source.is_alive()

    def _is_real_source_alive(self):
        return self._is_source_alive() and self.current_data_source_kind in (
            DataSourceKind.BLUETOOTH_SERIAL,
            DataSourceKind.USB_DEBUG,
        )

    def _show_page_without_stopping_source(self, page_index, idle_mode=None):
        """Switch only the visible workbench page; keep any live serial source running."""
        self._show_workflow_step(page_index)
        if idle_mode is not None:
            self.set_mode(idle_mode)
        if not self._is_source_alive() and idle_mode is not None:
            if self.current_data_source_kind == DataSourceKind.NONE:
                self._reset_top_status_for_mode(idle_mode)
        if self._is_source_alive():
            self._set_overview("source", f"数据来源：{self._human_source_label()}")
            self._set_overview("connection", f"连接状态：{self.serial_status}")
            self.connection_feedback_var.set(
                f"页面已切换，当前数据源仍在运行：{self._human_source_label()} / {self.serial_status}"
            )

    def _protocol_seen_recently(self, seconds=3.0):
        return self.last_protocol_frame_time > 0 and (time.time() - self.last_protocol_frame_time) <= seconds

    def _track_point_count(self):
        return sum(len(segment) for segment in self.track_segments)

    def _format_position_diag(self, result):
        if result is None:
            return "None"
        residual = result.get("residual_cm")
        residual_text = ""
        if residual is not None:
            try:
                residual_text = f",residual={float(residual):.1f}cm"
            except (TypeError, ValueError):
                residual_text = f",residual={residual}"
        distances = result.get("estimated_distances") or {}
        distance_text = ""
        if distances:
            distance_text = ",dist=" + "/".join(
                f"{key}:{value:.0f}" if isinstance(value, (int, float)) else f"{key}:{value}"
                for key, value in list(distances.items())[:4]
            )
        model_text = ""
        if result.get("distance_model"):
            model_text = f",distance_model={result.get('distance_model')}"
        confidence_text = ""
        if result.get("confidence_geo") is not None:
            confidence_text = (
                f",Cgeo={float(result.get('confidence_geo', 0.0)):.2f}"
                f",Cwcl={float(result.get('confidence_wcl', 0.0)):.2f}"
                f",Ccorr={float(result.get('confidence_corr', 0.0)):.2f}"
            )
        p_text = ""
        if result.get("p_geo") or result.get("p_wcl") or result.get("p_corr"):
            p_text = f",Pgeo={result.get('p_geo')},Pcorr={result.get('p_corr')},Pwcl={result.get('p_wcl')}"
        correction_text = ""
        if result.get("correction_status") is not None:
            correction_text = (
                f",corr={result.get('correction_status')}"
                f",corr_n={result.get('correction_used_samples', 0)}"
                f",delta={result.get('correction_delta')}"
                f",delta_norm={result.get('correction_delta_norm', '-')}"
                f",delta_gate={result.get('correction_delta_gate', '-')}"
            )
        return (
            f"wall=({result.get('wall_x', 0.0):.1f},{result.get('wall_z', 0.0):.1f}),"
            f"pos3=({result.get('pos_x', 0.0):.1f},{result.get('pos_y', 0.0):.1f},{result.get('pos_z', 0.0):.1f}),"
            f"alg={result.get('algorithm', '-')}{residual_text}{confidence_text}{distance_text}{model_text}{p_text}{correction_text}"
        )

    def _source_lifecycle_diag(self):
        alive = self._is_source_alive()
        source_class = self.source.__class__.__name__ if self.source is not None else "None"
        last_frame_age = "-"
        if self.last_protocol_frame_time > 0:
            last_frame_age = f"{time.time() - self.last_protocol_frame_time:.1f}s ago"
        last_position_age = "-"
        if self.last_position_update_ts > 0:
            last_position_age = f"{time.time() - self.last_position_update_ts:.1f}s ago"
        connect_state = "disabled/connecting" if self.connecting else "disabled/already_connected" if alive else "enabled"
        source_id = getattr(self.source, "source_id", None) if self.source is not None else None
        return (
            f"mode={self.current_mode}, source_kind={self.current_data_source_kind}, "
            f"source_label={self.source_label}, source={source_class}, source_id={source_id}, "
            f"active_source_id={self.active_source_id}, attempt_id={self.connection_attempt_id}, "
            f"thread_alive={alive}, connecting={self.connecting}, stop_requested={self.stop_requested}, "
            f"serial_status={self.serial_status}, demo_active={self.demo_active}, "
            f"refresh_paused={self.refresh_paused}, connect_button={connect_state}, last_frame={last_frame_age}, "
            f"last_position={last_position_age}, last_plot={self.last_plot_update_time}, "
            f"last_disconnect={self.last_disconnect_time}, last_open={self.last_source_open_time}, "
            f"last_close={self.last_source_close_time}, last_port={self.last_source_port}, "
            f"raw_age={self._age_text(self.last_raw_serial_ts)}, stream_stalled={self.serial_stream_stalled}, "
            f"last_open_error={self.last_serial_error_message or '-'}, stop_diag={self.last_source_stop_diag}"
        )

    def _current_serial_port_label(self):
        if getattr(self.args, "wireless_port", None):
            return self.args.wireless_port
        if getattr(self.args, "port", None):
            return self.args.port
        if hasattr(self, "port_var"):
            return self.port_var.get().strip() or "COM?"
        return "COM?"

    def _unpack_source_message(self, message):
        if not isinstance(message, str) or not message.startswith("SOURCE_ID:"):
            return None, message
        parts = message.split(":", 2)
        if len(parts) < 3:
            return None, message
        try:
            source_id = int(parts[1])
        except (TypeError, ValueError):
            return None, parts[2]
        return source_id, parts[2]

    def _is_stale_source_id(self, source_id):
        return source_id is not None and source_id != self.active_source_id

    def _serial_error_hint(self, raw_error):
        text = (raw_error or "").lower()
        if not raw_error:
            return "端口打开失败"
        if "access is denied" in text or "permissionerror" in text or "拒绝访问" in raw_error:
            return "端口可能被串口助手、旧程序或其他进程占用"
        if "cannot find" in text or "找不到" in raw_error or "不存在" in raw_error:
            return "端口不存在或 Windows 蓝牙虚拟串口未就绪"
        if "timeout" in text or "timed out" in text or "信号灯超时时间已到" in raw_error or "121" in raw_error:
            return "蓝牙虚拟串口打开超时，可能未连接、未释放或蓝牙栈未就绪"
        if "could not open port" in text or "无法打开" in raw_error:
            return "端口无法打开，可能被占用或蓝牙串口未释放"
        return "端口打开异常，请检查占用、蓝牙连接和端口号"

    def _serial_open_failure_text(self, port=None):
        port = port or self._current_serial_port_label()
        return (
            f"连接失败：{port} 无法打开，可能被占用、蓝牙未连接或 Windows 蓝牙串口未释放。"
        )

    def _serial_open_failure_next_step(self, port=None):
        port = port or self._current_serial_port_label()
        return (
            f"连接失败：{port} 无法打开。请关闭串口助手/其他占用程序；断开并重连 Windows 蓝牙；"
            "点击“检测 COM”后重新选择端口；必要时重新配对蓝牙设备。"
        )

    def _mark_serial_open_failed(self, port=None, raw_error="", source_id=None):
        if self._is_stale_source_id(source_id):
            self._log(f"忽略旧串口线程的连接失败消息：source_id={source_id}, active={self.active_source_id}")
            return
        port = port or self._current_serial_port_label()
        hint = self._serial_error_hint(raw_error)
        self.serial_open_failed = True
        self.last_serial_error_message = raw_error or self.last_serial_error_message
        self.serial_status = "连接失败"
        self.connecting = False
        self.stop_requested = False
        self.source = None
        self.current_data_source_kind = DataSourceKind.NONE
        self.last_source_port = port
        self.last_source_close_time = time.strftime("%H:%M:%S")
        self.last_source_stop_diag = raw_error or f"{port} 打开失败：{hint}"
        if "serial" in self.status_vars:
            self.status_vars["serial"].set(f"串口状态：连接失败（{port}）")
        if "source" in self.status_vars:
            self.status_vars["source"].set("数据源：未连接")
        self._set_overview("source", "数据来源：未连接")
        failure_text = f"{self._serial_open_failure_text(port)}原因判断：{hint}。"
        self._set_overview("connection", failure_text)
        self.connection_feedback_var.set(failure_text)
        self.next_step_var.set("下一步：" + self._serial_open_failure_next_step(port))
        self.latest_filter_decision = "serial_open_failed"
        self.latest_filter_reject_reason = raw_error or "-"
        self.refresh_paused = False
        if hasattr(self, "pause_btn"):
            self.pause_btn.config(text="暂停刷新")

    def _anchor_xyz_diag(self):
        parts = []
        for anchor in self.anchors:
            x, y, z = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            parts.append(f"{anchor.name}=({x:.1f},{y:.1f},{z:.1f})")
        return "anchor_xyz: " + ", ".join(parts) if parts else "anchor_xyz: none"

    def _anchor_frame_status(self, frame, anchor):
        idx = anchor_index(anchor.name)
        if idx is None or not frame:
            return {
                "idx": idx,
                "has_rssi": False,
                "has_any_field": False,
                "rssi": "-",
                "conf": "-",
                "state": "-",
                "valid": "-",
                "age": "-",
            }
        rssi_key = f"A{idx}"
        field_keys = (rssi_key, f"V{idx}", f"AGE{idx}", f"CONF{idx}", f"S{idx}")
        has_any_field = any(key in frame for key in field_keys)
        rssi_value = get_float(frame, rssi_key)
        return {
            "idx": idx,
            "has_rssi": rssi_value is not None,
            "has_any_field": has_any_field,
            "rssi": frame.get(rssi_key, "-"),
            "conf": frame.get(f"CONF{idx}", "-"),
            "state": frame.get(f"S{idx}", "-"),
            "valid": frame.get(f"V{idx}", "-"),
            "age": frame.get(f"AGE{idx}", "-"),
        }

    def _a4_enabled_anchor(self):
        for anchor in self.anchors:
            if anchor.name == "A4" and anchor.enabled:
                return anchor
        return None

    def _a4_missing_in_frame(self, frame=None):
        anchor = self._a4_enabled_anchor()
        if anchor is None:
            return False
        frame = self.latest_frame if frame is None else frame
        if not is_rssi_frame(frame):
            return False
        return not self._anchor_frame_status(frame, anchor)["has_rssi"]

    def _a4_status_message(self, frame=None):
        anchor = self._a4_enabled_anchor()
        if anchor is None:
            return "A4：未启用，不参与定位和绘图。"
        frame = self.latest_frame if frame is None else frame
        if not frame:
            return "A4：已配置并已绘制；等待串口数据确认是否收到 RSSI。"
        status = self._anchor_frame_status(frame, anchor)
        if status["has_rssi"]:
            return f"A4：已配置、已绘制、已收到 RSSI={status['rssi']}，可参与当前定位算法。"
        if str(frame.get("PROTOCOL", "")).upper() == "RSSI4":
            return "A4：已配置并已绘制，但当前 RSSI4 帧仍未提供有效 A4 RSSI；三信标定位仍可继续。"
        return "A4：已配置并已绘制，但未收到 RSSI；当前下位机可能仍只输出 RSSI3 三信标字段，三信标定位仍可继续。"

    def _frame_fields_summary(self, frame=None):
        frame = self.latest_frame if frame is None else frame
        if not frame:
            return "数据帧字段：等待数据"
        parts = []
        for anchor in self.anchors:
            status = self._anchor_frame_status(frame, anchor)
            if status["has_rssi"]:
                parts.append(f"{anchor.name}正常")
            elif anchor.name == "A4" and anchor.enabled:
                parts.append("A4未收到")
            else:
                parts.append(f"{anchor.name}未收到")
        return "数据帧字段：" + "，".join(parts)

    def _received_anchor_names(self, frame=None):
        frame = self.latest_frame if frame is None else frame
        if not frame:
            return []
        names = []
        for anchor in self.anchors:
            if self._anchor_frame_status(frame, anchor)["has_rssi"]:
                names.append(anchor.name)
        return names

    def _calibration_rssi_summary_text(self, state):
        names = state.get("received_anchors") or []
        if not state.get("connected"):
            return "未收到"
        text = "已收到 " + "/".join(names) if names else "RSSI 数据已收到，暂无有效信标"
        if self._a4_missing_in_frame(self.latest_frame):
            text += "，A4 暂未收到"
        return text

    def _diagnostic_text(self):
        if self.latest_position is None:
            pos = "-"
        else:
            pos = (
                f"({self.latest_position.get('pos_x', 0.0):.1f},"
                f"{self.latest_position.get('pos_y', 0.0):.1f},"
                f"{self.latest_position.get('pos_z', 0.0):.1f})"
            )
        rssi3_speed = self._rssi3_speed_diag()
        rssi3_fields = self._rssi3_raw_fields_diag()
        a4_diag = self._a4_status_message(self.latest_frame)
        frame_fields = self._frame_fields_summary(self.latest_frame)
        result = self.latest_position or {}
        current_result = self.latest_unfiltered_locator_result or {}
        p_geo = result.get("p_geo")
        p_corr = result.get("p_corr")
        p_wcl = result.get("p_wcl")
        p_final = (
            f"({result.get('pos_x', 0.0):.1f},{result.get('pos_y', 0.0):.1f},{result.get('pos_z', 0.0):.1f})"
            if result
            else "-"
        )
        distances = result.get("estimated_distances") or {}
        dist_text = "/".join(
            f"{key}:{value:.0f}" if isinstance(value, (int, float)) else f"{key}:{value}"
            for key, value in distances.items()
        ) or "-"
        distance_model_params = result.get("distance_model_params") or {}
        distance_model_text = format_distance_model_params(distance_model_params)
        return (
            "开发者诊断：\n"
            f"{self._live_pipeline_health_diag()}\n\n"
            f"[算法主线]\n"
            f"- {self._locator_recommendation_text()}\n"
            f"- current_locator={self.args.locator}, locator_source={getattr(self.args, 'locator_from', '-')}\n"
            "\n[当前帧/显示链路]\n"
            f"- P_final_raw={current_result.get('p_final_raw', current_result.get('fusion_final_raw', '-'))}\n"
            f"- final_blend_weights={current_result.get('final_blend_weights', '-')}\n"
            f"- filter_in={self.latest_filter_input_diag}\n"
            f"- filter_out={self.latest_filter_output_diag}\n"
            f"- display_point={self.latest_display_point_diag}\n"
            f"- smoothing_state={self.stationary_state}, hold_reason={self.hold_reason}, "
            f"position_jump_cm={self.position_jump_cm}\n"
            f"- display_smoothing={DISPLAY_SMOOTHING_LEVEL}, alpha={DISPLAY_SMOOTH_ALPHA:.2f}, "
            f"speed_limit={DISPLAY_SPEED_LIMIT_CM:.0f}cm/frame\n"
            "\n[KNN 当前帧与历史平滑]\n"
            f"- P_knn_raw={current_result.get('p_knn_raw', '-')}\n"
            f"- P_knn_smoothed={current_result.get('p_knn_smoothed', '-')}\n"
            f"- fusion_knn_position_source={current_result.get('knn_fusion_position_source', '-')}\n"
            f"- knn_internal_smoothing_alpha={current_result.get('knn_internal_smoothing_alpha', '-')}\n"
            f"- C_knn_before_gate={current_result.get('confidence_knn_before_gate', '-')}, "
            f"C_knn_after_gate={current_result.get('confidence_knn_after_gate', '-')}, "
            f"knn_gate_reason={current_result.get('knn_gate_reason', '-')}\n"
            f"- knn_neighbors={current_result.get('knn_neighbors', '-')}\n"
            "\n"
            "[1 输入帧]\n"
            f"- frame_id={self.packet_count}, ROUND={self.last_frame_round}, surface_model={SURFACE_MODEL}/{SURFACE_AREA_TYPE}\n"
            f"- total_serial_lines={self.serial_lines_total}, protocol_frames={self.protocol_frame_count}, "
            f"rssi_frames={self.rssi3_frame_count}, "
            f"locate_ok={self.position_update_count}\n"
            f"- dbg_lines_dropped_or_throttled={self.dbg_lines_throttled}, "
            f"last_protocol_frame_age={self._age_text(self.last_protocol_frame_time)}, "
            f"last_ui_log_update_age={self._age_text(self.last_ui_log_update_ts)}\n"
            f"- {rssi3_speed}\n"
            f"- {rssi3_fields}\n"
            f"- {frame_fields}\n"
            f"- {a4_diag}\n"
            "\n[2 几何定位]\n"
            f"- P_geo={p_geo}\n"
            f"- residual_cm={result.get('residual_cm', '-')}\n"
            f"- estimated_distances={dist_text}\n"
            f"- distance_model={result.get('distance_model', '-')}, "
            f"distance_model_source={result.get('distance_model_source', result.get('distance_model', '-'))}\n"
            f"- distance_model_params={distance_model_text}\n"
            f"- per_anchor_distance_params={result.get('per_anchor_distance_params', distance_model_params)}\n"
            f"- distance_conversion_details={result.get('distance_conversion_details', '-')}\n"
            f"- anchor_layout={result.get('anchor_layout', '-')}\n"
            f"- anchor_frame_states={result.get('anchor_frame_states', '-')}\n"
            f"- stale_anchor_warning={result.get('stale_anchor_warning', '-')}\n"
            f"- geo_anchor_distances={result.get('geo_anchor_distances', '-')}\n"
            f"- geo_range_residuals={result.get('geo_range_residuals', '-')}\n"
            f"- pairwise_geometry_checks={result.get('pairwise_geometry_checks', '-')}\n"
            f"- pairwise_contradiction_summary={result.get('pairwise_contradiction_summary', '-')}\n"
            f"- geo_anchor_weights={result.get('geo_anchor_weights', result.get('geo_solver_weights', '-'))}, "
            f"geo_solver_weights={result.get('geo_solver_weights', '-')}, "
            f"weight_mode={result.get('geo_solver_weight_mode', '-')}, "
            f"unit_weights={result.get('surface_solver_uses_unit_weights', '-')}\n"
            f"- geo_excluded_anchors={result.get('geo_excluded_anchors', '-')}, "
            f"close_anchor_used={result.get('close_anchor_used', '-')}\n"
            f"- robust_geo_improved={result.get('robust_geo_improved', '-')}, "
            f"robust_geo_reason={result.get('robust_geo_reason', '-')}, "
            f"raw_unweighted_geo={result.get('raw_unweighted_geo', '-')}\n"
            f"- residual_rms_unweighted_cm={result.get('residual_rms_unweighted_cm', '-')}, "
            f"raw_unweighted_residual_cm={result.get('raw_unweighted_residual_cm', '-')}\n"
            f"- close_anchor_conflict={result.get('close_anchor_conflict', '-')}\n"
            f"- strongest_rssi_anchor={result.get('strongest_rssi_anchor', '-')}, "
            f"nearest_estimated_anchor={result.get('nearest_estimated_anchor', '-')}\n"
            f"- close_anchor_geometry_conflict={result.get('close_anchor_geometry_conflict', '-')}, "
            f"raw_close_anchor_geometry_conflict={result.get('raw_close_anchor_geometry_conflict', '-')}\n"
            f"- suspect_anchor={result.get('suspect_anchor', '-')}, "
            f"suspect_reason={result.get('suspect_reason', '-')}\n"
            "\n[2A 自由空间三维定位]\n"
            f"- current_positioning_branch={result.get('current_positioning_branch', '-')}\n"
            f"- P_geo_3d={result.get('p_geo_3d', '-')}, "
            f"raw_unweighted_geo_3d={result.get('raw_unweighted_geo_3d', '-')}, "
            f"geo_3d_smoothed_pos={result.get('geo_3d_smoothed_pos', '-')}\n"
            f"- geo_3d_fusion_position_source={result.get('geo_3d_fusion_position_source', '-')}, "
            f"geo_3d_solver_weight_mode={result.get('geo_3d_solver_weight_mode', '-')}\n"
            f"- geo_3d_anchor_weights={result.get('geo_3d_anchor_weights', '-')}\n"
            f"- geo_3d_anchor_distances={result.get('geo_3d_anchor_distances', '-')}\n"
            f"- geo_3d_range_residuals={result.get('geo_3d_range_residuals', '-')}\n"
            f"- geo_3d_excluded_anchors={result.get('geo_3d_excluded_anchors', '-')}, "
            f"geo_3d_near_anchor_used={result.get('geo_3d_near_anchor_used', '-')}\n"
            f"- geo_3d_robust_improved={result.get('geo_3d_robust_improved', '-')}, "
            f"geo_3d_reason={result.get('geo_3d_reason', '-')}, "
            f"geo_3d_residual_cm={result.get('geo_3d_residual_cm', '-')}\n"
            f"- geo_3d_near_anchor_conflict={result.get('geo_3d_near_anchor_conflict', '-')}\n"
            f"- residual_3d_available={result.get('residual_3d_available', '-')}, "
            f"residual_3d_reason={result.get('residual_3d_reason', '-')}, "
            f"samples={result.get('residual_3d_sample_count', '-')}/labels={result.get('residual_3d_label_count', '-')}\n"
            f"- fusion_knn_participates_3d={result.get('fusion_knn_participates', '-')}, "
            f"final_blend_weights_3d={result.get('final_blend_weights_3d', '-')}\n"
            "\n[3 残差修正]\n"
            f"- P_corr={p_corr}\n"
            f"- correction_base_source={result.get('correction_base_source', '-')}, "
            f"correction_base_reason={result.get('correction_base_reason', '-')}, "
            f"correction_base_pos={result.get('correction_base_pos', '-')}\n"
            f"- correction_delta={result.get('correction_delta', '-')}\n"
            f"- correction_delta_norm={result.get('correction_delta_norm', '-')}, "
            f"correction_delta_gate={result.get('correction_delta_gate', '-')}\n"
            f"- pcorr_inside_surface={result.get('pcorr_inside_surface', '-')}, "
            f"pcorr_clamped={result.get('pcorr_clamped', '-')}, "
            f"p_corr_outside_distance_cm={result.get('p_corr_outside_distance_cm', '-')}\n"
            f"- p_corr_inside_sample_area={result.get('p_corr_inside_sample_area', '-')}, "
            f"inside_soft_display_area={result.get('p_corr_inside_soft_display_area', '-')}, "
            f"inside_hard_safety_area={result.get('p_corr_inside_hard_safety_area', '-')}\n"
            f"- correction_confidence={result.get('correction_confidence', '-')}\n"
            f"- correction_used_samples={result.get('correction_used_samples', '-')}\n"
            f"- selected_sample_count={result.get('selected_sample_count', '-')}\n"
            f"- available_sample_count={result.get('available_sample_count', '-')}\n"
            f"- available_label_count={result.get('available_label_count', '-')}\n"
            f"- correction_status={result.get('correction_status', '-')}\n"
            f"- correction_reject_reason={result.get('correction_reject_reason', '-')}\n"
            f"- correction_sample_support={result.get('correction_sample_support', '-')}, "
            f"outside_correction_confidence_decay={result.get('outside_correction_confidence_decay', '-')}\n"
            f"- residual_sample_quality_filter={result.get('residual_sample_quality_filter', '-')}\n"
            f"- residual_samples_used={result.get('residual_samples_used', '-')}, "
            f"residual_samples_downweighted={result.get('residual_samples_downweighted', '-')}, "
            f"residual_samples_excluded={result.get('residual_samples_excluded', '-')}\n"
            f"- residual_excluded_reason={result.get('residual_excluded_reason', '-')}, "
            f"risky_residual_samples={result.get('risky_residual_samples', '-')}\n"
            f"- residual_gate_policy={result.get('residual_gate_policy', '-')}\n"
            f"- sample_match_policy={result.get('sample_match_policy', SAMPLE_MATCH_POLICY)}\n"
            f"- exact_scene_sample_count={result.get('exact_scene_sample_count', '-')}, "
            f"compatible_scene_sample_count={result.get('compatible_scene_sample_count', '-')}, "
            f"legacy_compatible_sample_count={result.get('legacy_compatible_sample_count', '-')}, "
            f"incompatible_sample_count={result.get('incompatible_sample_count', '-')}\n"
            f"- knn_usable_sample_count={result.get('knn_usable_sample_count', '-')}, "
            f"residual_usable_sample_count={result.get('residual_usable_sample_count', '-')}, "
            f"sample_compatibility_reason={result.get('sample_compatibility_reason', '-')}\n"
            f"- residual_selected_count_before_filter={result.get('residual_selected_count_before_filter', '-')}, "
            f"residual_selected_count_after_filter={result.get('residual_selected_count_after_filter', '-')}, "
            f"residual_excluded_by_large_delta_count={result.get('residual_excluded_by_large_delta_count', '-')}, "
            f"residual_max_norm_in_selected={result.get('residual_max_norm_in_selected', '-')}\n"
            f"- selected_residual_samples={result.get('selected_residual_samples', '-')}\n"
            f"- calibration_geo_source={self.calibration_residual_baseline_source}\n"
            "\n[4 最终融合]\n"
            f"- P_wcl={p_wcl}\n"
            f"- P_knn={result.get('p_knn', '-')}\n"
            f"- P_knn_raw={result.get('p_knn_raw', '-')}, P_knn_smoothed={result.get('p_knn_smoothed', '-')}, "
            f"knn_fusion_position_source={result.get('knn_fusion_position_source', '-')}\n"
            f"- C_knn={result.get('confidence_knn', '-')}, "
            f"C_knn_before_gate={result.get('confidence_knn_before_gate', '-')}, "
            f"C_knn_after_gate={result.get('confidence_knn_after_gate', '-')}, "
            f"C_knn_before_boost={result.get('confidence_knn_before_boost', '-')}, "
            f"C_knn_after_boost={result.get('confidence_knn_after_boost', '-')}, "
            f"knn_participates={result.get('knn_participates', result.get('fusion_knn_participates', '-'))}, "
            f"knn_status={result.get('knn_status', '-')}\n"
            f"- knn_neighbors={result.get('knn_neighbors', '-')}\n"
            f"- knn_sample_support={result.get('knn_sample_support', '-')}, "
            f"knn_reject_reason={result.get('knn_reject_reason', '-')}\n"
            f"- knn_geo_distance_cm={result.get('knn_geo_distance_cm', '-')}, "
            f"knn_geo_consistency_gate={result.get('knn_geo_consistency_gate', '-')}, "
            f"knn_close_anchor_conflict={result.get('knn_close_anchor_conflict', '-')}\n"
            f"- knn_neighbor_spread_cm={result.get('knn_neighbor_spread_cm', '-')}, "
            f"knn_neighbor_spread_gate={result.get('knn_neighbor_spread_gate', '-')}, "
            f"knn_gate_reason={result.get('knn_gate_reason', '-')}\n"
            f"- knn_confidence_level={result.get('knn_confidence_level', '-')}, "
            f"knn_confidence_reason={result.get('knn_confidence_reason', '-')}\n"
            f"- knn_density_score={result.get('knn_density_score', '-')}, "
            f"knn_neighbor_consistency_score={result.get('knn_neighbor_consistency_score', '-')}, "
            f"knn_feature_similarity_score={result.get('knn_feature_similarity_score', '-')}, "
            f"knn_neighbor_same_point={result.get('knn_neighbor_same_point', '-')}\n"
            f"- P_final={p_final}\n"
            f"- C_geo={result.get('confidence_geo', '-')}, C_wcl={result.get('confidence_wcl', '-')}, "
            f"C_knn={result.get('confidence_knn', '-')}, C_corr={result.get('confidence_corr', '-')}\n"
            f"- geo_wcl_distance={result.get('geo_wcl_distance', '-')}, geo_weight_gate_reason={result.get('geo_weight_gate_reason', '-')}\n"
            f"- p_geo_inside_surface={result.get('p_geo_inside_surface', '-')}, "
            f"p_geo_trusted={result.get('p_geo_trusted', '-')}, "
            f"geo_reject_reason={result.get('geo_reject_reason', '-')}, "
            f"p_geo_outside_distance_cm={result.get('p_geo_outside_distance_cm', '-')}\n"
            f"- p_geo_inside_sample_area={result.get('p_geo_inside_sample_area', '-')}, "
            f"inside_soft_display_area={result.get('p_geo_inside_soft_display_area', '-')}, "
            f"inside_hard_safety_area={result.get('p_geo_inside_hard_safety_area', '-')}\n"
            f"- final_blend_weights={result.get('final_blend_weights', '-')}\n"
            f"- fusion_mode={result.get('fusion_mode', '-')}, "
            f"fusion_mode_reason={result.get('fusion_mode_reason', '-')}, "
            f"knn_weight_boost_reason={result.get('knn_weight_boost_reason', '-')}\n"
            f"- geo_capped_by_knn={result.get('geo_capped_by_knn', '-')}, "
            f"corr_capped_by_knn={result.get('corr_capped_by_knn', '-')}, "
            f"wcl_capped_by_knn={result.get('wcl_capped_by_knn', '-')}, "
            f"geo_knn_distance_cm={result.get('geo_knn_distance_cm', '-')}, "
            f"corr_knn_distance_cm={result.get('corr_knn_distance_cm', '-')}\n"
            f"- final_clamped_to_surface={result.get('final_clamped_to_surface', '-')}, "
            f"final_clamped_to_extended_surface={result.get('final_clamped_to_extended_surface', '-')}, "
            f"final_clamped_to_hard_safety_area={result.get('final_clamped_to_hard_safety_area', '-')}, "
            f"final_outside_calibration_area={result.get('final_outside_calibration_area', '-')}\n"
            f"- outside_allowed_with_penalty={result.get('outside_allowed_with_penalty', '-')}, "
            f"p_final_outside_allowed={result.get('p_final_outside_allowed', '-')}\n"
            f"- inside_sample_area={result.get('inside_sample_area', '-')}, "
            f"inside_soft_display_area={result.get('inside_soft_display_area', '-')}, "
            f"inside_hard_safety_area={result.get('inside_hard_safety_area', '-')}\n"
            f"- sample_area_bounds={result.get('sample_area_bounds', '-')}, "
            f"soft_display_bounds={result.get('soft_display_bounds', '-')}, "
            f"hard_safety_bounds={result.get('hard_safety_bounds', '-')}\n"
            f"- source={result.get('source', self.latest_output_source)}, out_of_area_level={result.get('out_of_area_level', '-')}\n"
            f"- output_source={self.latest_output_source}, fallback_reason={self.latest_fallback_reason}\n"
            f"- fusion_knn_participates={result.get('fusion_knn_participates', '-')}, "
            f"calibration_samples_usage={result.get('calibration_samples_usage', '-')}\n"
            f"- residual_scene_id={result.get('residual_scene_id', '-')}, "
            f"residual_anchor_layout_hash={result.get('residual_anchor_layout_hash', '-')}\n"
            "\n[校准记录管理摘要]\n"
            f"{self._calibration_records_diag_summary()}\n"
            f"{self._recent_calibration_batches_diag_summary()}\n"
            "\n[5 程序链路]\n"
            f"- plot_updates={self.plot_update_count}, track_points={self._track_point_count()}\n"
            f"- lifecycle={self._source_lifecycle_diag()}\n"
            f"- {self._anchor_xyz_diag()}\n"
            f"- locator_config={self.latest_locator_name_diag}\n"
            f"- locator_result={self.latest_locator_result_diag}\n"
            f"- fallback_result={self.latest_fallback_result_diag}\n"
            f"- raw_locator_pos={self.latest_raw_locator_pos_diag}\n"
            f"- mapped_display_pos={self.latest_mapped_position_diag}\n"
            f"- coordinate_constraint={self.coordinate_constraint_applied}, reason={self.coordinate_constraint_reason}\n"
            f"- stationary_state={self.stationary_state}, hold_reason={self.hold_reason}, position_jump_cm={self.position_jump_cm}\n"
            f"- filter_in={self.latest_filter_input_diag}\n"
            f"- filter_out={self.latest_filter_output_diag}\n"
            f"- filter_decision={self.latest_filter_decision}, reject={self.latest_filter_reject_reason}\n"
            f"- raw_position={self.latest_raw_position_diag}\n"
            f"- display_point={self.latest_display_point_diag}, latest_position={pos}\n"
            f"- latest_position_frame_id={self.latest_position_frame_id}, "
            f"last_plotted_frame_id={self.last_track_frame_id}\n"
            f"- last_track_append={self.last_track_append_time}, "
            f"last_track_reason={self.last_track_append_reason}\n"
            f"- last_fail_reason={self.last_position_reason}"
        )

    def _age_text(self, timestamp):
        if not timestamp:
            return "-"
        return f"{time.time() - timestamp:.1f}s ago"

    def _live_pipeline_health_diag(self):
        now = time.time()
        last_frame_age = now - self.last_protocol_frame_time if self.last_protocol_frame_time > 0 else None
        last_position_age = now - self.last_position_update_ts if self.last_position_update_ts > 0 else None
        last_plot_age = now - self.last_plot_update_ts if self.last_plot_update_ts > 0 else None
        source_alive = self._is_source_alive()
        if source_alive and last_frame_age is not None and last_frame_age > 2.0:
            conclusion = "串口已打开但未收到新的 RSSI4/RSSI3 帧"
        elif self.last_protocol_frame_time <= 0 and source_alive:
            conclusion = "串口线程运行中，等待首帧 RSSI4/RSSI3"
        elif self.last_protocol_frame_time > 0 and (
            self.last_position_update_ts <= 0 or (last_position_age is not None and last_position_age > max(2.0, (last_frame_age or 0.0) + 1.0))
        ):
            conclusion = "定位/过滤链路未更新"
        elif self.latest_position_frame_id != self.last_track_frame_id and not self.refresh_paused:
            conclusion = "绘图刷新链路未更新"
        elif self.refresh_paused:
            conclusion = "画面刷新已暂停"
        else:
            conclusion = "实时链路正常或等待下一帧"
        return (
            "[实时链路健康]\n"
            f"- conclusion={conclusion}\n"
            f"- frame_id={self.packet_count}, ROUND={self.last_frame_round}, "
            f"total_serial_lines={self.serial_lines_total}, protocol_frames={self.protocol_frame_count}, "
            f"rssi_frames={self.rssi3_frame_count}\n"
            f"- dbg_lines_total={self.dbg_lines_total}, "
            f"dbg_lines_dropped_or_throttled={self.dbg_lines_throttled}, "
            f"other_non_protocol={self.other_non_protocol_lines}\n"
            f"- queue_backlog=data:{self.data_queue.qsize()} log:{self.log_queue.qsize()} done:{self.done_queue.qsize()}, "
            f"source_thread_alive={source_alive}\n"
            f"- last_protocol_frame_age={self._age_text(self.last_protocol_frame_time)}, "
            f"last_ui_log_update_age={self._age_text(self.last_ui_log_update_ts)}, "
            f"last_handle_frame_age={self._age_text(self.last_handle_frame_ts)}, "
            f"last_locator_age={self._age_text(self.last_locator_ts)}, "
            f"last_filter_age={self._age_text(self.last_filter_ts)}, "
            f"last_plot_age={self._age_text(self.last_plot_update_ts)}\n"
            f"- latest_position_frame_id={self.latest_position_frame_id}, "
            f"last_plotted_frame_id={self.last_track_frame_id}, refresh_paused={self.refresh_paused}\n"
            f"- locator_valid={self.latest_locator_valid}, latest_position_valid={self.latest_position_valid}, "
            f"filter_decision={self.latest_filter_decision}, reject_reason={self.latest_filter_reject_reason}\n"
            f"- latest_raw_serial={self.latest_raw_serial_line or '-'}\n"
            f"- latest_protocol_line={self.latest_protocol_raw_line or '-'}\n"
            f"- latest_non_protocol_dbg={self.latest_non_protocol_line or '-'}"
        )

    def _rssi3_speed_diag(self):
        if not self.rssi3_receive_times:
            return "RSSI速度：等待RSSI3/RSSI4帧"
        now = time.time()
        last_age = now - self.rssi3_receive_times[-1]
        intervals = [
            self.rssi3_receive_times[idx] - self.rssi3_receive_times[idx - 1]
            for idx in range(1, len(self.rssi3_receive_times))
        ]
        if intervals:
            avg_interval = sum(intervals) / len(intervals)
            recent_intervals = intervals[-9:]
            recent_avg = sum(recent_intervals) / len(recent_intervals)
            recent_fps = 1.0 / recent_avg if recent_avg > 0 else 0.0
            interval_text = f"上一帧过去{last_age:.1f}s，平均间隔{avg_interval:.2f}s，最近10帧{recent_fps:.1f} FPS"
            plot_age = now - self.last_plot_update_ts if self.last_plot_update_ts > 0 else None
            if avg_interval > 2.0:
                hint = "RSSI输入偏慢，优先检查信标广播间隔/扫描间隔/STM32扫描状态机"
            elif avg_interval <= 1.0 and plot_age is not None and plot_age > 1.5:
                hint = "串口输入正常，优先检查上位机绘图刷新/滤波"
            elif avg_interval <= 1.0:
                hint = "串口输入正常；若图像更新慢，优先检查上位机绘图刷新/滤波"
            else:
                hint = "RSSI输入速度中等，继续观察DUR和绘图刷新"
        else:
            interval_text = f"上一帧过去{last_age:.1f}s，平均间隔--，最近10帧-- FPS"
            hint = "RSSI样本不足，等待更多帧统计刷新速度"
        return f"RSSI速度：{interval_text}；判断：{hint}"

    def _rssi3_raw_fields_diag(self):
        frame = self.latest_frame
        if not is_rssi_frame(frame):
            return "RSSI原始字段：等待RSSI3/RSSI4"
        protocol = frame.get("PROTOCOL", "RSSI3")
        ages = "/".join(str(frame.get(f"AGE{idx}", "-")) for idx in (1, 2, 3, 4))
        rssis = "/".join(str(frame.get(f"A{idx}", "-")) for idx in (1, 2, 3, 4))
        states = "/".join(str(frame.get(f"S{idx}", "-")) for idx in (1, 2, 3, 4))
        return (
            f"{protocol}原始字段："
            f"ROUND={frame.get('ROUND', '-')}, "
            f"FIND={frame.get('FIND', '-')}, "
            f"DUR={frame.get('DUR', '-')}ms, "
            f"AGE1/2/3/4={ages}, "
            f"A1/2/3/4={rssis}, "
            f"S1/2/3/4={states}"
        )

    def _reset_runtime_measurements(self):
        self.latest_frame = None
        self.last_protocol = "-"
        self.packet_count = 0
        self.position_update_count = 0
        self.serial_lines_total = 0
        self.protocol_frame_count = 0
        self.rssi3_frame_count = 0
        self.dbg_lines_total = 0
        self.dbg_lines_throttled = 0
        self.other_non_protocol_lines = 0
        self.rssi3_receive_times.clear()
        self.plot_update_count = 0
        self.last_protocol_frame_time = 0.0
        self.last_dbg_log_emit_ts = 0.0
        self.last_ui_log_update_ts = 0.0
        self.last_frame_round = "-"
        self.last_position_reason = "等待数据"
        self.last_plot_update_time = "-"
        self.last_plot_update_ts = 0.0
        self.last_position_update_time = "-"
        self.last_position_update_ts = 0.0
        self.recent_rssi_frames.clear()
        self.recent_raw_lines.clear()
        self.latest_raw_serial_line = "-"
        self.latest_protocol_raw_line = "-"
        self.latest_non_protocol_line = "-"
        self.last_raw_serial_ts = 0.0
        self.serial_stream_stalled = False
        self.pending_track_break = False
        self.latest_position_frame_id = 0
        self.last_track_frame_id = 0
        self.last_valid_live_position = None
        self.stationary_state = "waiting"
        self.hold_reason = "-"
        self.position_jump_cm = "-"
        self.pending_jump_candidate = None
        self.pending_jump_count = 0
        self.latest_output_source = "等待数据"
        self.latest_fallback_reason = "-"
        if hasattr(self, "raw_preview_var"):
            self.raw_preview_var.set("-")

    def _reset_top_status_for_mode(self, mode):
        self._reset_signal_cards()
        if mode in (AppMode.IDLE, AppMode.REAL_READY, AppMode.CONFIG, AppMode.CALIBRATION, AppMode.DEBUG):
            self._set_overview("position", "当前位置：未开始")
            self._set_overview("quality", "定位质量：等待数据")
            self._set_overview("anchors", "信标健康：等待数据")
            return
        if mode == AppMode.DEMO_RUNNING and self.current_data_source_kind == DataSourceKind.NONE:
            self._set_overview("position", "当前位置：等待演示/回放")
            self._set_overview("quality", "定位质量：等待数据")
            self._set_overview("anchors", "信标健康：演示/回放待启动")

    def _reset_signal_cards(self):
        for anchor in ANCHORS:
            var = self.signal_card_vars.get(anchor.name)
            if var is not None:
                if anchor.enabled:
                    var.set(f"{anchor_display_name(anchor)}：等待数据")
                else:
                    var.set(f"{anchor_display_name(anchor)}：未启用")
            widget = self.signal_card_widgets.get(anchor.name)
            if widget is not None:
                widget.configure(bg="#f1f5f9", fg="#334155")

    def _drain_runtime_queues(self):
        for q in (self.data_queue, self.done_queue):
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

    def _clear_track_state(self, log=True):
        self.track_segments = [[]]
        self.pending_track_break = False
        self.thesis_test_recent_samples.clear()
        self.thesis_test_last_recorded_frame_id = 0
        self.thesis_track_start_ts = 0.0
        self.thesis_track_last_ts = 0.0
        self.latest_position_frame_id = 0
        self.last_track_frame_id = 0
        self.latest_position = None
        self.last_valid_live_position = None
        self.display_position = None
        self.last_position_update_time = "-"
        self.last_position_update_ts = 0.0
        self.plot_dirty = True
        if log:
            self._log("轨迹与定位显示状态已清空。")

    def _reset_live_position_state(self, reason="config_refresh"):
        """Clear stale live position/diagnostic state without touching the serial source."""
        self._clear_track_state(log=False)
        self.latest_raw_position_diag = "-"
        self.latest_display_point_diag = "-"
        self.latest_locator_result_diag = "-"
        self.latest_fallback_result_diag = "-"
        self.latest_unfiltered_locator_result = None
        self.latest_filter_input_diag = "-"
        self.latest_filter_output_diag = "-"
        self.latest_filter_decision = reason
        self.latest_filter_reject_reason = "-"
        self.latest_locator_valid = False
        self.latest_position_valid = False
        self.latest_raw_locator_pos_diag = "-"
        self.latest_mapped_position_diag = "-"
        self.coordinate_constraint_applied = "否"
        self.coordinate_constraint_reason = "-"
        self.latest_output_source = "等待数据"
        self.latest_fallback_reason = "-"
        self.last_position_reason = reason
        self.last_track_append_time = "-"
        self.last_track_append_reason = reason

    def _force_scene_redraw(self, preserve_camera=False):
        if not getattr(self, "scene", None):
            return
        self.scene.redraw(
            self.track_segments,
            None,
            self.follow_robot,
            self.current_target,
            preserve_camera=preserve_camera,
        )
        self.plot_update_count += 1
        self.last_plot_update_ts = time.time()
        self.last_plot_update_time = time.strftime("%H:%M:%S")
        self.plot_dirty = False
        if "plotdiag" in self.status_vars:
            self.status_vars["plotdiag"].set(self._diagnostic_text())

    def _snapshot_args_for_demo(self):
        keys = (
            "replay",
            "simulate",
            "simulate_path",
            "simulate_protocol",
            "wireless_port",
            "wireless",
            "port",
        )
        return {key: copy.deepcopy(getattr(self.args, key, None)) for key in keys}

    def _restore_args_after_demo(self):
        if not self.demo_saved_args:
            return
        for key, value in self.demo_saved_args.items():
            setattr(self.args, key, value)
        self.source_label = self._source_label()

    def _apply_runtime_config(self, config_data, clear_track=True):
        apply_config(config_data)
        self.anchors = enabled_anchors()
        wall = config_data.get("wall", {})
        self.wall_width = float(wall.get("width_cm", self.wall_width))
        self.wall_height = float(wall.get("height_cm", self.wall_height))
        if hasattr(self, "scene_choice_var"):
            self.scene_choice_var.set(self._scene_choice_from_config())
        if hasattr(self, "area_type_var"):
            self.area_type_var.set(SURFACE_AREA_TYPE)
        if hasattr(self, "surface_model_var"):
            self.surface_model_var.set(self._surface_model_label(SURFACE_MODEL))
        if hasattr(self, "wall_width_var"):
            self.wall_width_var.set(f"{self.wall_width:.0f}")
        if hasattr(self, "wall_height_var"):
            self.wall_height_var.set(f"{self.wall_height:.0f}")
        if hasattr(self, "display_depth_var"):
            self.display_depth_var.set(f"{DEFAULT_Y:.0f}")
        if hasattr(self, "anchor_vars"):
            by_name = {item.get("name"): item for item in config_data.get("anchors", [])}
            for name, values in self.anchor_vars.items():
                item = by_name.get(name)
                if not item:
                    continue
                mac = str(item.get("mac", "")).strip().upper()
                values["x"].set(str(item.get("x", 0)))
                values["y"].set(str(item.get("y", anchor_y_from_legacy(item, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y))))
                values["z"].set(str(item.get("z", 0)))
                values["mac"].set(mac)
                values["enabled"].set(normalized_anchor_enabled(name, mac, item.get("enabled", False)))
        if self.scene:
            self.scene.anchors = self.anchors
            self.scene.wall_width = self.wall_width
            self.scene.wall_height = self.wall_height
            self.scene.surface_model = SURFACE_MODEL
            self.scene.area_type = SURFACE_AREA_TYPE
            self.scene.display_y = DEFAULT_Y
            self.scene.reset_view()
        self.stats = MonitorStats(self.anchors)
        self.locator = self._create_locator(self.args.locator)
        if clear_track:
            self._reset_live_position_state("runtime_config_applied")
            self._reset_runtime_measurements()
        self.plot_dirty = True
        if "surface" in self.status_vars:
            self.status_vars["surface"].set(f"表面模型：{SURFACE_MODEL} / {SURFACE_AREA_TYPE}")
        if "anchors" in self.status_vars:
            self.status_vars["anchors"].set(
                f"启用信标：{len(self.anchors)} / {len(ANCHORS)}；"
                + "，".join(anchor_display_name(anchor) for anchor in self.anchors)
            )
        self._redraw_2d_preview()
        self._force_scene_redraw(preserve_camera=False)

    def _enter_demo_sandbox(self, preset_key, label):
        if not self.demo_active:
            self.demo_saved_config_data = copy.deepcopy(self.args.config_data)
            self.demo_saved_args = self._snapshot_args_for_demo()
        self.demo_active = True
        demo_config = copy.deepcopy(DEMO_CONFIGS[preset_key])
        self._apply_runtime_config(demo_config, clear_track=True)
        self.demo_notice_var.set(f"当前演示：{label}。虚拟数据只展示软件效果，不代表真实硬件。")

    def _restore_demo_sandbox(self):
        if not self.demo_active:
            return
        if self.demo_saved_config_data:
            self.args.config_data = copy.deepcopy(self.demo_saved_config_data)
            self._apply_runtime_config(copy.deepcopy(self.demo_saved_config_data), clear_track=True)
        self._restore_args_after_demo()
        self.demo_active = False
        self.demo_saved_config_data = None
        self.demo_saved_args = None
        self.demo_notice_var.set("")

    def _build_ui(self):
        header = tk.Frame(self.root, padx=12, pady=8, bg="#f8fafc")
        header.pack(fill=tk.X)
        tk.Label(
            header,
            text="BLE RSSI 表面约束三维定位实验平台",
            font=("Microsoft YaHei UI", 16, "bold"),
            anchor=tk.W,
            bg="#f8fafc",
        ).pack(side=tk.LEFT)
        tk.Label(
            header,
            text="实验表面定位：地面/墙面真实验证；自由空间仅用于三维可视化展示",
            font=("Microsoft YaHei UI", 10),
            fg="#475569",
            bg="#f8fafc",
        ).pack(side=tk.LEFT, padx=18)

        overview = tk.Frame(self.root, padx=12, pady=6, bg="#ffffff")
        overview.pack(fill=tk.X)
        self._build_overview_bar(overview)

        main = tk.Frame(self.root)
        main.pack(fill=tk.BOTH, expand=True)

        self.main_frame = main
        self.nav_frame = tk.Frame(main, width=200, padx=8, pady=8, bg="#eef2f7")
        self.nav_frame.pack(side=tk.LEFT, fill=tk.Y)
        self.nav_frame.pack_propagate(False)
        self._build_flow_nav(self.nav_frame)

        self.plot_frame = tk.Frame(main)
        self.plot_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._build_canvas_toolbar(self.plot_frame)
        scene_frame = tk.Frame(self.plot_frame)
        scene_frame.pack(fill=tk.BOTH, expand=True)
        self.scene = MatplotlibWallScene(scene_frame, self.anchors, self._log)
        self.scene.redraw(self.track_segments, self.latest_position, self.follow_robot, self.current_target)

        self.side_panel = tk.Frame(main, width=400, padx=6, pady=8)
        self.side_panel.pack(side=tk.RIGHT, fill=tk.Y)
        self.side_panel.pack_propagate(False)
        style = ttk.Style()
        try:
            style.layout("ModePages.TNotebook.Tab", [])
        except tk.TclError:
            pass
        self.workflow_tabs = ttk.Notebook(self.side_panel, style="ModePages.TNotebook")
        self.workflow_tabs.pack(fill=tk.BOTH, expand=True)
        self._add_workflow_tabs()
        self.workflow_tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _build_canvas_toolbar(self, parent):
        bar = tk.Frame(parent, padx=8, pady=6, bg="#f8fafc")
        bar.pack(fill=tk.X)
        tk.Label(bar, text="3D 轨迹视图", font=("Microsoft YaHei UI", 10, "bold"), bg="#f8fafc").pack(side=tk.LEFT, padx=(0, 8))
        self.pause_btn = tk.Button(bar, text="暂停刷新", command=self.toggle_pause, width=9)
        self.pause_btn.pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="清空轨迹", command=self.clear_track, width=9).pack(side=tk.LEFT, padx=2)
        self.follow_btn = tk.Button(bar, text="跟随目标", command=self.toggle_follow, width=9)
        self.follow_btn.pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="恢复视角", command=self.reset_view, width=9).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="俯视", command=self.top_view, width=7).pack(side=tk.LEFT, padx=2)
        tk.Button(bar, text="侧视", command=self.side_view, width=7).pack(side=tk.LEFT, padx=2)
        self.focus_btn = tk.Button(bar, text="专注视图", command=self.toggle_focus_view, width=9)
        self.focus_btn.pack(side=tk.LEFT, padx=2)
        tk.Label(
            bar,
            text="红点=当前位置，蓝线=历史轨迹；轨迹最后点与红点使用同一显示坐标。",
            fg="#64748b",
            bg="#f8fafc",
        ).pack(side=tk.LEFT, padx=10)

    def toggle_focus_view(self):
        self.focus_view_active = not self.focus_view_active
        if self.focus_view_active:
            if hasattr(self, "nav_frame"):
                self.nav_frame.pack_forget()
            if hasattr(self, "side_panel"):
                self.side_panel.pack_forget()
            self.focus_btn.config(text="恢复面板")
            self._log("已进入专注视图：左侧工作台和右侧操作面板已临时隐藏，数据源与轨迹保持不变。")
        else:
            if hasattr(self, "nav_frame"):
                self.nav_frame.pack(side=tk.LEFT, fill=tk.Y, before=self.plot_frame)
            if hasattr(self, "side_panel"):
                self.side_panel.pack(side=tk.RIGHT, fill=tk.Y)
            self.focus_btn.config(text="专注视图")
            self._log("已退出专注视图：左侧工作台和右侧操作面板已恢复。")
        if self.scene and self.scene.canvas:
            self.scene.canvas.draw_idle()

    def _build_overview_bar(self, parent):
        items = [
            ("mode", "当前模式：未开始"),
            ("source", "数据来源：未选择"),
            ("connection", "连接状态：未连接"),
            ("position", "当前位置：-"),
            ("quality", "定位质量：-"),
            ("anchors", "信标健康：等待数据"),
        ]
        for key, text in items:
            var = tk.StringVar(value=text)
            self.overview_vars[key] = var
            tk.Label(
                parent,
                textvariable=var,
                bg="#ffffff",
                fg="#0f172a",
                anchor=tk.W,
                padx=8,
                pady=3,
                justify=tk.LEFT,
                wraplength=170,
                relief=tk.GROOVE,
                bd=1,
            ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)

    def _set_overview(self, key, text):
        var = self.overview_vars.get(key)
        if var is not None:
            var.set(text)

    def _build_flow_nav(self, parent):
        tk.Label(
            parent,
            text="工作台",
            font=("Microsoft YaHei UI", 13, "bold"),
            bg="#eef2f7",
            anchor=tk.W,
        ).pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            parent,
            text="只保留一套入口：先选工作台，再按右侧当前任务操作。",
            fg="#475569",
            bg="#eef2f7",
            justify=tk.LEFT,
            wraplength=190,
        ).pack(fill=tk.X, pady=(0, 8))
        self.workflow_tab_specs = [
            ("首页", "选择任务", self._build_home_page),
            ("实验设置", "区域 / 信标 / 场景", self._build_config_page),
            ("蓝牙定位", "连接 / 实时轨迹", self._build_real_positioning_page),
            ("标定修正", "定位校准 / 残差修正", self._build_calibration_workbench_page),
            ("演示与导出", "回放 / 虚拟 / 摘要", self._build_demo_export_page),
            ("开发者调试", "USB备用 / 原始日志", self._build_debug_page),
        ]
        for index, (title, subtitle, _builder) in enumerate(self.workflow_tab_specs):
            btn = tk.Button(
                parent,
                text=f"{title}\n{subtitle}",
                justify=tk.LEFT,
                anchor=tk.W,
                relief=tk.FLAT,
                bg="#ffffff",
                activebackground="#dbeafe",
                command=lambda idx=index: self.navigate_to_workbench(idx),
            )
            btn.pack(fill=tk.X, pady=3)
            self.nav_buttons[index] = btn
        tk.Frame(parent, height=1, bg="#cbd5e1").pack(fill=tk.X, pady=10)
        tk.Button(
            parent,
            text="导出实验记录/答辩摘要",
            command=self.export_experiment_summary,
        ).pack(fill=tk.X, pady=3)
        tk.Label(
            parent,
            text="主流程：蓝牙连接 → 信标检查 → 实时轨迹。USB 串口只作为高级调试入口。",
            fg="#64748b",
            bg="#eef2f7",
            justify=tk.LEFT,
            wraplength=190,
        ).pack(fill=tk.X, pady=(12, 0))
        self._highlight_nav(0)

    def _add_workflow_tabs(self):
        if not self.workflow_tab_specs:
            self.workflow_tab_specs = [
                ("首页", "选择任务", self._build_home_page),
                ("实验设置", "区域 / 信标 / 场景", self._build_config_page),
                ("蓝牙定位", "连接 / 实时轨迹", self._build_real_positioning_page),
                ("标定修正", "定位校准 / 残差修正", self._build_calibration_workbench_page),
                ("演示与导出", "回放 / 虚拟 / 摘要", self._build_demo_export_page),
                ("开发者调试", "USB备用 / 原始日志", self._build_debug_page),
            ]
        for title, _subtitle, builder in self.workflow_tab_specs:
            outer = tk.Frame(self.workflow_tabs)
            self.workflow_tabs.add(outer, text=title)
            page = self._make_scrollable_page(outer)
            builder(page)
            self._bind_mousewheel_to_scrollable(page._right_panel_canvas, page)

    def _make_scrollable_page(self, parent):
        canvas = tk.Canvas(parent, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL)
        body = tk.Frame(canvas, padx=RIGHT_PANEL_PAD_X, pady=RIGHT_PANEL_PAD_Y)
        window_id = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.configure(command=canvas.yview)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas._right_panel_window_id = window_id
        body._right_panel_canvas = canvas

        def update_scrollregion(_event=None):
            bbox = canvas.bbox("all")
            if bbox is None:
                bbox = (0, 0, canvas.winfo_width(), canvas.winfo_height())
            canvas.configure(scrollregion=bbox)
            self._bind_mousewheel_to_scrollable(canvas, body)

        def update_window_width(event=None):
            visible_width = max(1, canvas.winfo_width())
            safe_width = max(1, visible_width - 2)
            current_width = canvas.itemcget(window_id, "width")
            try:
                current_width = int(float(current_width))
            except (TypeError, ValueError):
                current_width = 0
            if current_width != int(safe_width):
                canvas.itemconfigure(window_id, width=int(safe_width))
            self._normalize_right_panel_layout(body, safe_width)
            update_scrollregion(event)

        body.bind("<Configure>", update_scrollregion)
        canvas.bind("<Configure>", update_window_width)
        body.after_idle(update_window_width)
        return body

    def _right_wraplength(self, safe_width):
        usable_width = int(safe_width) - (RIGHT_PANEL_PAD_X * 2) - RIGHT_PANEL_WRAP_SAFETY
        return max(220, min(360, usable_width))

    def _safe_wrap_label(self, label, safe_width=None, wraplength=None):
        if wraplength is None:
            wraplength = self._right_wraplength(safe_width or RIGHT_PANEL_MIN_CONTENT_WIDTH)
        try:
            label.configure(
                wraplength=wraplength,
                justify=tk.LEFT,
                anchor=tk.W,
                padx=8,
                pady=3,
            )
        except tk.TclError:
            pass
        return label

    def _normalize_right_panel_layout(self, widget, safe_width):
        wrap = self._right_wraplength(safe_width)
        for child in widget.winfo_children():
            if isinstance(child, tk.Label):
                try:
                    current_wrap = int(child.cget("wraplength") or 0)
                except (tk.TclError, ValueError):
                    current_wrap = 0
                try:
                    text = child.cget("text")
                    textvariable = child.cget("textvariable")
                except tk.TclError:
                    text = ""
                    textvariable = ""
                should_wrap = current_wrap > wrap or current_wrap >= 260 or textvariable or len(str(text)) > 18
                if should_wrap and current_wrap != wrap:
                    self._safe_wrap_label(child, safe_width=safe_width, wraplength=wrap)
                elif should_wrap:
                    self._safe_wrap_label(child, safe_width=safe_width, wraplength=current_wrap or wrap)
            elif isinstance(child, tk.LabelFrame):
                try:
                    child.configure(padx=8, pady=8)
                except tk.TclError:
                    pass
                try:
                    child.columnconfigure(0, weight=1)
                except tk.TclError:
                    pass
            elif isinstance(child, tk.Frame):
                try:
                    child.columnconfigure(0, weight=1)
                except tk.TclError:
                    pass
            elif isinstance(child, tk.Entry):
                try:
                    if int(child.cget("width") or 0) > 24:
                        child.configure(width=24)
                except (tk.TclError, ValueError):
                    pass
            elif isinstance(child, tk.Button):
                try:
                    child.configure(wraplength=max(180, wrap), justify=tk.CENTER)
                except tk.TclError:
                    pass
            self._normalize_right_panel_layout(child, safe_width)

    @staticmethod
    def _widget_is_descendant(widget, parent):
        while widget is not None:
            if widget == parent:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _mousewheel_units(self, event):
        if getattr(event, "num", None) == 4:
            return -3
        if getattr(event, "num", None) == 5:
            return 3
        delta = getattr(event, "delta", 0)
        if delta == 0:
            return 0
        return -max(-5, min(5, int(delta / 120)))

    def _bind_mousewheel_to_scrollable(self, canvas, body=None):
        if body is None:
            try:
                body = canvas.nametowidget(canvas.itemcget(canvas._right_panel_window_id, "window"))
            except Exception:
                body = None

        def on_mousewheel(event):
            units = self._mousewheel_units(event)
            if not units:
                return "break"
            try:
                first, last = canvas.yview()
            except tk.TclError:
                return "break"
            if units < 0 and first <= 0.0:
                canvas.yview_moveto(0.0)
                return "break"
            if units > 0 and last >= 1.0:
                canvas.yview_moveto(max(0.0, 1.0 - (last - first)))
                return "break"
            canvas.yview_scroll(units, "units")
            return "break"

        def should_skip(widget):
            scrollable_classes = (tk.Text, tk.Listbox)
            if isinstance(widget, scrollable_classes):
                return True
            if hasattr(ttk, "Treeview") and isinstance(widget, ttk.Treeview):
                return True
            return False

        def bind_widget(widget):
            if widget is None or should_skip(widget):
                return
            if getattr(widget, "_right_panel_mousewheel_bound_canvas", None) == id(canvas):
                return
            try:
                widget.bind("<MouseWheel>", on_mousewheel)
                widget.bind("<Button-4>", on_mousewheel)
                widget.bind("<Button-5>", on_mousewheel)
                widget._right_panel_mousewheel_bound_canvas = id(canvas)
            except tk.TclError:
                return

        def bind_tree(widget):
            bind_widget(widget)
            try:
                children = widget.winfo_children()
            except tk.TclError:
                children = []
            for child in children:
                if should_skip(child):
                    continue
                bind_tree(child)

        bind_widget(canvas)
        if body is not None:
            bind_tree(body)

    def _install_right_panel_mousewheel(self, parent, canvas, body=None):
        return self._bind_mousewheel_to_scrollable(canvas)

    def _show_workflow_step(self, index):
        try:
            self.workflow_tabs.select(index)
        except Exception:
            return
        self._highlight_nav(index)

    def _select_workflow_step(self, index):
        self._show_workflow_step(index)

    def navigate_to_workbench(self, index):
        if index == 0:
            self._show_page_without_stopping_source(0, AppMode.IDLE)
        elif index == 1:
            self._show_page_without_stopping_source(1, AppMode.CONFIG)
            self.connection_feedback_var.set("请先确认实验表面、区域尺寸和信标坐标；保存配置后 3D 图会立即刷新。")
        elif index == 2:
            self.select_real_hardware_mode()
        elif index == 3:
            self.select_calibration_mode()
        elif index == 4:
            self.select_demo_center()
        elif index == 5:
            self.select_debug_mode()

    def _on_tab_changed(self, _event=None):
        try:
            index = self.workflow_tabs.index(self.workflow_tabs.select())
        except Exception:
            return
        self._highlight_nav(index)

    def _highlight_nav(self, active_index):
        for index, button in self.nav_buttons.items():
            if index == active_index:
                button.configure(bg="#bfdbfe", fg="#0f172a", font=("Microsoft YaHei UI", 9, "bold"))
            else:
                button.configure(bg="#ffffff", fg="#334155", font=("Microsoft YaHei UI", 9))

    def _build_status_log_page(self, parent):
        self._build_status(parent)
        self._build_next_step(parent)
        self._build_log(parent)

    def _build_home_page(self, parent):
        self._section_title(
            parent,
            "首页：选择你现在要做什么",
            "普通用户先从这里开始。真实蓝牙、真实回放、虚拟兜底会在状态栏中明确区分。",
        )
        tk.Button(parent, text="A. 配置实验区域与信标", command=lambda: self.navigate_to_workbench(1)).pack(fill=tk.X, pady=4)
        tk.Label(parent, text="设置地面、墙面或自由空间展示区域，填写信标 MAC 与坐标。", fg="#475569").pack(fill=tk.X)
        tk.Button(parent, text="B. 开始蓝牙定位", command=self.select_real_hardware_mode).pack(fill=tk.X, pady=(10, 4))
        tk.Label(parent, text="连接蓝牙模块，显示真实目标位置和轨迹。", fg="#475569").pack(fill=tk.X)
        tk.Button(parent, text="C. 定位校准与误差修正", command=self.select_calibration_mode).pack(fill=tk.X, pady=(10, 4))
        tk.Label(parent, text="在已知真实位置采集校准样本，系统计算 P_true - P_geo 残差，并用于 fusion_rssi 后续修正。", fg="#475569").pack(fill=tk.X)
        tk.Button(parent, text="D. 演示与导出", command=self.select_demo_center).pack(fill=tk.X, pady=(10, 4))
        tk.Label(parent, text="真实数据回放、虚拟兜底演示、导出答辩摘要。", fg="#475569").pack(fill=tk.X)
        tk.Frame(parent, height=1, bg="#cbd5e1").pack(fill=tk.X, pady=12)
        tk.Button(parent, text="E. 开发者调试 / USB备用", command=self.select_debug_mode).pack(fill=tk.X, pady=3)
        tk.Label(
            parent,
            text=(
                "图中含义：橙色三角形=信标，红色圆点=定位目标，蓝色线=轨迹，"
                "紫色叉=当前标定目标点。RSSI3/POS3 是通信协议名。"
            ),
            fg="#475569",
            justify=tk.LEFT,
            wraplength=380,
        ).pack(fill=tk.X, pady=(12, 0))

    def _build_real_positioning_page(self, parent):
        self._section_title(
            parent,
            "真实蓝牙定位",
            "主流程：连接蓝牙虚拟串口 → 确认 RSSI3/POS3 正常 → 观察定位目标和轨迹。USB COM6 仅作为调试备用。",
        )
        tk.Label(parent, text="数据来源").pack(anchor=tk.W)
        tk.OptionMenu(parent, self.source_type_var, "蓝牙无线串口", "USB调试串口（高级）").pack(fill=tk.X)
        tk.Label(parent, text="蓝牙/USB COM 口").pack(anchor=tk.W, pady=(8, 0))
        tk.Entry(parent, textvariable=self.port_var).pack(fill=tk.X)
        tk.Button(parent, text="检测 COM", command=self.detect_com_ports).pack(fill=tk.X, pady=(8, 3))
        row = tk.Frame(parent)
        row.pack(fill=tk.X, pady=(0, 8))
        tk.Button(row, text="连接 / 开始", command=self.connect_from_gui).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        tk.Button(row, text="断开", command=self.disconnect_from_gui).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))
        self._safe_wrap_label(
            tk.Label(parent, textvariable=self.connection_feedback_var, fg="#0f766e"),
            wraplength=320,
        ).pack(fill=tk.X, pady=(4, 8))
        self._build_signal_cards(parent)
        self.pause_btn = tk.Button(parent, text="暂停刷新", command=self.toggle_pause)
        self.pause_btn.pack(fill=tk.X, pady=(8, 3))
        tk.Button(parent, text="清空轨迹", command=self.clear_track).pack(fill=tk.X, pady=3)
        tk.Button(parent, text="静态测试重置", command=self.reset_static_test_state).pack(fill=tk.X, pady=3)
        self.follow_btn = tk.Button(parent, text="跟随机器人", command=self.toggle_follow)
        self.follow_btn.pack(fill=tk.X, pady=3)
        tk.Button(parent, text="恢复视角", command=self.reset_view).pack(fill=tk.X, pady=(6, 3))
        row3 = tk.Frame(parent)
        row3.pack(fill=tk.X, pady=(0, 2))
        tk.Button(row3, text="俯视图", command=self.top_view).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        tk.Button(row3, text="侧视图", command=self.side_view).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))
        self._build_next_step(parent)

    def _build_calibration_workbench_page(self, parent):
        self._section_title(
            parent,
            "定位校准与误差修正",
            "采集已知真实位置样本，系统会记录几何定位 P_geo、真实位置 P_true 和残差 ΔP，用于后续 fusion_rssi 动态修正。",
        )
        self.cal_connection_shortcut_text = tk.StringVar(value="未连接：先去真实蓝牙定位页连接 COM8")
        tk.Button(
            parent,
            textvariable=self.cal_connection_shortcut_text,
            command=self.select_real_hardware_mode,
        ).pack(fill=tk.X, pady=(0, 6))
        self._build_calibration_panel(parent, include_correction=True)
        self._build_next_step(parent)

    def _build_debug_page(self, parent):
        self._section_title(parent, "开发者调试", "原始日志、协议字段、USB 调试串口和异常信息集中放在这里；普通演示不需要进入。")
        copy_row = tk.Frame(parent)
        copy_row.pack(fill=tk.X, pady=(0, 8))
        tk.Button(copy_row, text="复制诊断信息", command=self.copy_diagnostics_to_clipboard).pack(
            side=tk.RIGHT
        )
        tk.Button(copy_row, text="复制论文测试数据", command=self.copy_thesis_test_data_to_clipboard).pack(
            side=tk.RIGHT, padx=(0, 6)
        )
        tk.Label(parent, text="USB 调试 COM 口").pack(anchor=tk.W)
        tk.Entry(parent, textvariable=self.port_var).pack(fill=tk.X)
        tk.Button(parent, text="检测 COM", command=self.detect_com_ports).pack(fill=tk.X, pady=(6, 3))
        tk.Button(parent, text="连接 USB 调试口", command=self.start_usb_debug).pack(fill=tk.X, pady=(3, 6))
        tk.Button(parent, text="刷新信号健康结论", command=self.refresh_signal_summary).pack(fill=tk.X, pady=(8, 4))
        self._safe_wrap_label(tk.Label(parent, textvariable=self.signal_summary_var), wraplength=320).pack(fill=tk.X)
        self._build_status(parent)
        self._build_next_step(parent)
        self._build_log(parent)

    def copy_diagnostics_to_clipboard(self):
        try:
            diagnostic_text = self._diagnostic_text()
            log_text = "-"
            if hasattr(self, "log_text") and self.log_text is not None:
                try:
                    log_text = self.log_text.get("1.0", tk.END).strip() or "-"
                except Exception:
                    log_text = "-"
            text = (
                f"{diagnostic_text}\n\n"
                "[事件日志当前保留内容]\n"
                f"{log_text}\n"
            )
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
            self._log("诊断信息已复制到剪贴板。")
        except Exception as exc:
            self._log(f"复制失败：{exc}")

    @staticmethod
    def _thesis_format_value(value, digits=2):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return "-"
        return f"{number:.{digits}f}" if math.isfinite(number) else "-"

    @staticmethod
    def _thesis_numeric_summary(values):
        numeric = [float(value) for value in values if value is not None and math.isfinite(float(value))]
        if not numeric:
            return None
        mean = sum(numeric) / len(numeric)
        variance = sum((value - mean) ** 2 for value in numeric) / len(numeric)
        return {
            "count": len(numeric),
            "mean": mean,
            "std": math.sqrt(variance),
            "min": min(numeric),
            "max": max(numeric),
            "range": max(numeric) - min(numeric),
        }

    @staticmethod
    def _thesis_candidate_text(value):
        if not isinstance(value, (tuple, list)) or len(value) < 3:
            return "-"
        return "(" + ", ".join(Rssi3MonitorApp._thesis_format_value(item, 1) for item in value[:3]) + ")"

    def _capture_thesis_test_snapshot(self, display_position):
        """Store one compact rendered-position sample per accepted frame for thesis summaries."""
        frame_id = int(self.latest_position_frame_id or 0)
        if frame_id <= 0 or frame_id == self.thesis_test_last_recorded_frame_id:
            return
        frame = self.latest_frame or {}
        if not is_rssi_protocol(frame.get("PROTOCOL", "")):
            return
        raw = self.latest_unfiltered_locator_result or {}
        display_x = safe_float_or_none(display_position.get("wall_x", display_position.get("pos_x")))
        display_v = safe_float_or_none(display_position.get("wall_z", display_position.get("pos_z")))
        raw_x = safe_float_or_none(raw.get("wall_x", raw.get("pos_x")))
        raw_v = safe_float_or_none(raw.get("wall_z", raw.get("pos_z")))
        self.thesis_test_recent_samples.append(
            {
                "timestamp": time.time(),
                "frame_id": frame_id,
                "round": frame.get("ROUND", "-"),
                "protocol": frame.get("PROTOCOL", "-"),
                "rssi_a1": frame.get("A1", ""),
                "rssi_a2": frame.get("A2", ""),
                "rssi_a3": frame.get("A3", ""),
                "rssi_a4": frame.get("A4", ""),
                "p_final_raw_x": raw_x,
                "p_final_raw_v": raw_v,
                "display_x": display_x,
                "display_v": display_v,
                "fusion_mode": raw.get("fusion_mode", "-"),
                "output_source": raw.get("source", self.latest_output_source),
            }
        )
        self.thesis_test_last_recorded_frame_id = frame_id

    def _thesis_basic_and_snapshot_lines(self):
        frame = self.latest_frame or {}
        result = self.latest_unfiltered_locator_result or {}
        filtered = self.latest_position or {}
        display = self.display_position or {}
        distances = result.get("estimated_distances") or {}
        anchor_lines = []
        for anchor in ANCHORS:
            xyz = anchor_xyz(anchor, area_type=SURFACE_AREA_TYPE, display_y=DEFAULT_Y)
            anchor_lines.append(
                f"  {anchor.name}: xyz={self._thesis_candidate_text(xyz)}, enabled={'是' if anchor.enabled else '否'}"
            )
        model_source = result.get("distance_model_source", result.get("distance_model", "-"))
        lines = [
            "1. 基本信息",
            f"- 当前时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"- 场景类型：{SURFACE_AREA_TYPE}",
            f"- 实验区域：{self.wall_width:.1f} cm x {self.wall_height:.1f} cm",
            "- 信标配置：",
            *anchor_lines,
            f"- 数据帧类型：{frame.get('PROTOCOL', '-')}",
            f"- 定位/融合模式：{result.get('fusion_mode', result.get('algorithm', self.args.locator))}",
            f"- KNN可用样本数：{result.get('knn_usable_sample_count', '-')}",
            f"- 残差修正可用样本数：{result.get('residual_usable_sample_count', '-')}",
            f"- 距离模型来源：{model_source}",
            "",
            "2. 当前静态定位快照",
            "- 当前 RSSI：" + ", ".join(f"A{i}={frame.get(f'A{i}', '-')}" for i in range(1, 5)),
            "- 估算距离(cm)：" + ", ".join(
                f"A{i}={self._thesis_format_value(distances.get(f'A{i}'), 1)}" for i in range(1, 5)
            ),
            f"- P_geo={self._thesis_candidate_text(result.get('p_geo'))}",
            f"- P_knn_raw={self._thesis_candidate_text(result.get('p_knn_raw', result.get('p_knn')))}",
            f"- P_corr={self._thesis_candidate_text(result.get('p_corr'))}",
            f"- P_wcl={self._thesis_candidate_text(result.get('p_wcl'))}",
            f"- P_final_raw={self._thesis_candidate_text(result.get('p_final_raw', result.get('fusion_final_raw')))}",
            f"- filter_out={self._format_position_diag(filtered) if filtered else '-'}",
            f"- display_point={self._format_position_diag(display) if display else '-'}",
            f"- final_blend_weights={result.get('final_blend_weights', '-')}",
            f"- fusion_mode={result.get('fusion_mode', '-')}",
            f"- output_source={result.get('source', self.latest_output_source)}",
            f"- suspect_anchor={result.get('suspect_anchor', '-')}",
            f"- knn_confidence_level={result.get('knn_confidence_level', '-')}",
            f"- knn_gate_reason={result.get('knn_gate_reason', '-')}",
            f"- correction_base_source={result.get('correction_base_source', '-')}",
            f"- correction_status={result.get('correction_status', '-')}",
            f"- correction_reject_reason={result.get('correction_reject_reason', '-')}",
            f"- 关键异常：geo={result.get('geo_weight_gate_reason', '-')}; "
            f"knn={result.get('knn_reject_reason', result.get('knn_gate_reason', '-'))}; "
            f"residual={result.get('residual_excluded_reason', '-')}",
        ]
        return lines

    def _thesis_stability_lines(self):
        now = time.time()
        samples = [item for item in self.thesis_test_recent_samples if now - item["timestamp"] <= 10.0]
        if not samples:
            return ["3. 最近稳定性统计", "- 暂无最近可绘制 RSSI 定位帧。", "", "4. 最近帧数据 CSV", "-"]
        display_x = self._thesis_numeric_summary([item["display_x"] for item in samples])
        display_v = self._thesis_numeric_summary([item["display_v"] for item in samples])
        raw_x = self._thesis_numeric_summary([item["p_final_raw_x"] for item in samples])
        raw_v = self._thesis_numeric_summary([item["p_final_raw_v"] for item in samples])
        jumps = []
        for left, right in zip(samples, samples[1:]):
            if None not in (left["display_x"], left["display_v"], right["display_x"], right["display_v"]):
                jumps.append(math.hypot(right["display_x"] - left["display_x"], right["display_v"] - left["display_v"]))
        max_jump = max(jumps) if jumps else 0.0
        max_std = max(display_x["std"], display_v["std"]) if display_x and display_v else float("inf")
        if max_std <= 3.0 and max_jump <= 6.0:
            judgment = "稳定"
        elif max_std <= 8.0 and max_jump <= 15.0:
            judgment = "轻微波动"
        else:
            judgment = "波动较大"
        def summary_text(name, stats):
            if not stats:
                return f"- {name}：-"
            return (
                f"- {name}：mean={stats['mean']:.2f}, std={stats['std']:.2f}, "
                f"min={stats['min']:.2f}, max={stats['max']:.2f}, range={stats['range']:.2f}"
            )
        lines = [
            "3. 最近稳定性统计",
            f"- 统计窗口：最近约10秒；样本帧数={len(samples)}",
            summary_text("display_x(cm)", display_x),
            summary_text("display_z/v(cm)", display_v),
            summary_text("P_final_raw_x(cm)", raw_x),
            summary_text("P_final_raw_z/v(cm)", raw_v),
            f"- 最大相邻显示跳变：{max_jump:.2f} cm",
            f"- 稳定性判断：{judgment}",
            "",
            "4. 最近帧数据 CSV",
            "timestamp,frame_id,round,rssi_a1,rssi_a2,rssi_a3,rssi_a4,p_final_raw_x,p_final_raw_z_or_v,display_x,display_z_or_v,fusion_mode,output_source",
        ]
        for item in samples[-100:]:
            lines.append(
                f"{time.strftime('%H:%M:%S', time.localtime(item['timestamp']))},"
                f"{item['frame_id']},{item['round']},{item['rssi_a1']},{item['rssi_a2']},"
                f"{item['rssi_a3']},{item['rssi_a4']},"
                f"{self._thesis_format_value(item['p_final_raw_x'])},"
                f"{self._thesis_format_value(item['p_final_raw_v'])},"
                f"{self._thesis_format_value(item['display_x'])},"
                f"{self._thesis_format_value(item['display_v'])},"
                f"{item['fusion_mode']},{item['output_source']}"
            )
        return lines

    def _thesis_track_lines(self):
        points = [point for segment in self.track_segments for point in segment]
        if not points:
            return ["5. 轨迹数据摘要", "- 当前没有轨迹点。", "", "6. 最近轨迹点 CSV", "-"]
        surface_points = [
            (float(point[0]), float(point[1]) if is_ground_area(SURFACE_AREA_TYPE) else float(point[2]), point)
            for point in points
        ]
        xs = self._thesis_numeric_summary([point[0] for point in surface_points])
        vs = self._thesis_numeric_summary([point[1] for point in surface_points])
        jumps = [
            math.hypot(right[0] - left[0], right[1] - left[1])
            for left, right in zip(surface_points, surface_points[1:])
        ]
        duration = max(0.0, self.thesis_track_last_ts - self.thesis_track_start_ts)
        lines = [
            "5. 轨迹数据摘要",
            f"- 轨迹点数量：{len(points)}",
            f"- 轨迹起点：(x={surface_points[0][0]:.2f}, z/v={surface_points[0][1]:.2f})",
            f"- 轨迹终点：(x={surface_points[-1][0]:.2f}, z/v={surface_points[-1][1]:.2f})",
            f"- 轨迹持续时间：{duration:.2f} s",
            f"- 轨迹范围：x=[{xs['min']:.2f}, {xs['max']:.2f}], z/v=[{vs['min']:.2f}, {vs['max']:.2f}]",
            f"- 最大相邻跳变距离：{max(jumps) if jumps else 0.0:.2f} cm",
            "",
            "6. 最近轨迹点 CSV",
            "index,x_cm,z_or_v_cm,pos_y_cm,pos_z_cm",
        ]
        offset = max(0, len(surface_points) - 100)
        for idx, (x_value, v_value, point) in enumerate(surface_points[-100:], start=offset + 1):
            lines.append(f"{idx},{x_value:.2f},{v_value:.2f},{float(point[1]):.2f},{float(point[2]):.2f}")
        return lines

    def _thesis_distance_calibration_lines(self):
        summary_path = self._distance_calibration_path()
        raw_path = self._distance_calibration_raw_path()
        rows = []
        if summary_path.exists():
            try:
                with summary_path.open("r", encoding="utf-8-sig", newline="") as fp:
                    rows = list(csv.DictReader(fp))
            except Exception as exc:
                return ["7. RSSI距离标定摘要", f"- 摘要文件读取失败：{exc}"]
        lines = [
            "7. RSSI距离标定摘要",
            f"- rssi_distance_calibration.csv：{'存在' if summary_path.exists() else '不存在'}；路径={summary_path}",
            f"- rssi_distance_calibration_raw.csv：{'存在' if raw_path.exists() else '不存在'}；路径={raw_path}",
        ]
        for anchor in ("A1", "A2", "A3", "A4"):
            anchor_rows = [row for row in rows if str(row.get("target_anchor", "")).strip().upper() == anchor]
            if not anchor_rows:
                lines.append(f"- {anchor}：暂无记录")
                continue
            items = []
            for row in sorted(anchor_rows, key=lambda item: safe_float_or_none(item.get("distance_cm")) or 0.0):
                distance = row.get("distance_cm", "-")
                representative = row.get("representative_rssi") or row.get("target_trimmed_mean") or "-"
                items.append(
                    f"{distance}cm(rep={representative}, std={row.get('target_std', '-')}, "
                    f"n={row.get('valid_frames', '-')}, quality={row.get('quality_hint', '-')})"
                )
            lines.append(f"- {anchor}：" + "; ".join(items))
        optional_paths = [
            Path(__file__).resolve().parent / "suggested_keep_exclude.csv",
            Path(__file__).resolve().parent / "rssi_raw_analysis_report",
        ]
        for path in optional_paths:
            if path.exists():
                lines.append(f"- 辅助分析文件/目录：{path}")
        lines.extend(
            [
                "",
                "8. 给论文第5章的使用建议",
                "- 静态定位快照可用于整理代表位置的候选点、融合权重与输出来源。",
                "- 最近稳定性统计可用于描述静止状态下的显示波动，不等同于定位精度结论。",
                "- 轨迹数据可用于绘制移动测试轨迹与说明显示连续性。",
                "- 距离标定摘要可用于说明 RSSI 数据采集与质量分析过程，结论应以真实记录为依据。",
            ]
        )
        return lines

    def copy_thesis_test_data_to_clipboard(self):
        try:
            lines = ["【论文测试数据包】", ""]
            lines.extend(self._thesis_basic_and_snapshot_lines())
            lines.append("")
            lines.extend(self._thesis_stability_lines())
            lines.append("")
            lines.extend(self._thesis_track_lines())
            lines.append("")
            lines.extend(self._thesis_distance_calibration_lines())
            text = "\n".join(lines) + "\n"
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
            self._log("已复制论文测试数据。")
        except Exception as exc:
            self._log(f"复制论文测试数据失败：{exc}")

    def _section_title(self, parent, title, desc=""):
        tk.Label(parent, text=title, font=("Microsoft YaHei UI", 12, "bold"), anchor=tk.W).pack(fill=tk.X)
        if desc:
            self._safe_wrap_label(
                tk.Label(parent, text=desc, fg="#475569"),
                wraplength=320,
            ).pack(fill=tk.X, pady=(2, 8))

    def _build_config_page(self, parent):
        self._section_title(
            parent,
            "信标与实验表面设置",
            "这里定义现实实验区域：地面、墙面和自由空间展示使用不同坐标映射，信标坐标必须和实体摆放一致。",
        )
        self._build_config_panel(parent)
        self._build_next_step(parent)

    def _build_connection_page(self, parent):
        self._section_title(parent, "真实硬件采集 / 数据连接", "选择 USB 串口或蓝牙无线串口。连接成功后状态栏会显示是否收到 RSSI3/POS3。")
        tk.Label(parent, text="数据源").pack(anchor=tk.W)
        tk.OptionMenu(parent, self.source_type_var, "蓝牙无线串口", "离线回放", "虚拟数据", "USB调试串口（高级）").pack(fill=tk.X)
        tk.Label(parent, text="串口号 / 回放文件").pack(anchor=tk.W, pady=(8, 0))
        tk.Entry(parent, textvariable=self.port_var).pack(fill=tk.X)
        tk.Label(parent, text="离线回放文件").pack(anchor=tk.W, pady=(8, 0))
        tk.Entry(parent, textvariable=self.replay_path_var).pack(fill=tk.X)
        tk.Button(parent, text="检测 COM", command=self.detect_com_ports).pack(fill=tk.X, pady=(8, 3))
        row = tk.Frame(parent)
        row.pack(fill=tk.X, pady=(0, 8))
        tk.Button(row, text="连接 / 开始", command=self.connect_from_gui).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        tk.Button(row, text="断开", command=self.disconnect_from_gui).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))
        self._safe_wrap_label(
            tk.Label(parent, textvariable=self.connection_feedback_var, fg="#0f766e"),
            wraplength=320,
        ).pack(fill=tk.X, pady=(4, 8))
        tk.Label(parent, text="最近非协议原始数据").pack(anchor=tk.W, pady=(8, 0))
        self.raw_preview_var = tk.StringVar(value="-")
        self._safe_wrap_label(
            tk.Label(parent, textvariable=self.raw_preview_var, fg="#64748b"),
            wraplength=320,
        ).pack(fill=tk.X)

    def _build_signal_page(self, parent):
        self._section_title(parent, "第 3 步：信号健康检查", "正式校准前，先确认 A1/A2/A3/A4 是否稳定出现，避免采集一堆不可用样本。")
        tk.Button(parent, text="刷新信号结论", command=self.refresh_signal_summary).pack(fill=tk.X, pady=(0, 8))
        self._safe_wrap_label(tk.Label(parent, textvariable=self.signal_summary_var), wraplength=320).pack(fill=tk.X)
        self._build_next_step(parent)

    def _build_calibration_page(self, parent):
        self._section_title(parent, "定位校准：采集真实位置样本", "请把定位目标移动到图中紫色高亮点，再点击“开始采集校准样本”。样本会用于三维几何定位残差修正。")
        self._build_calibration_panel(parent, include_correction=False)
        self._build_next_step(parent)

    def _build_realtime_page(self, parent):
        self._section_title(parent, "第 5 步：实时定位", "用 RSSI3 估计实验表面 X/Z，并映射到 3D 场景。")
        self.pause_btn = tk.Button(parent, text="暂停刷新", command=self.toggle_pause)
        self.pause_btn.pack(fill=tk.X, pady=2)
        tk.Button(parent, text="清空轨迹", command=self.clear_track).pack(fill=tk.X, pady=2)
        self.follow_btn = tk.Button(parent, text="跟随机器人", command=self.toggle_follow)
        self.follow_btn.pack(fill=tk.X, pady=2)
        row = tk.Frame(parent)
        row.pack(fill=tk.X, pady=2)
        tk.Button(row, text="恢复视角", command=self.reset_view).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        tk.Button(row, text="俯视图", command=self.top_view).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))
        tk.Button(parent, text="侧视图", command=self.side_view).pack(fill=tk.X, pady=(2, 0))
        row2 = tk.Frame(parent)
        row2.pack(fill=tk.X, pady=2)
        tk.Button(row2, text="放大", command=self.zoom_in).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 3))
        tk.Button(row2, text="缩小", command=self.zoom_out).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(3, 0))
        self._build_next_step(parent)

    def _build_correction_page(self, parent):
        self._section_title(parent, "残差修正（可选）", "当红点和开发板真实位置偏差明显时，输入现实中的 X/Z 坐标，系统会把最近几帧 RSSI 保存为 P_true-P_geo 残差样本，不会覆盖原有数据。")
        self._build_correction_panel(parent)
        self._build_next_step(parent)

    def _build_demo_export_page(self, parent):
        self._section_title(parent, "演示与导出", "这是独立演示区：真实日志回放优先；虚拟轨迹用于无硬件兜底，不会写入真实实验配置。")
        notice = tk.Label(
            parent,
            textvariable=self.demo_notice_var,
            fg="#b45309",
            bg="#fffbeb",
        )
        self._safe_wrap_label(notice, wraplength=320)
        notice.pack(fill=tk.X, pady=(0, 8))

        replay_box = tk.LabelFrame(parent, text="真实结果回放（推荐答辩兜底）", padx=6, pady=6)
        replay_box.pack(fill=tk.X, pady=(0, 8))
        tk.Label(replay_box, text="回放文件").pack(anchor=tk.W)
        tk.Entry(replay_box, textvariable=self.replay_path_var).pack(fill=tk.X)
        tk.Button(replay_box, text="开始真实日志回放", command=self.start_replay_demo).pack(fill=tk.X, pady=3)
        self._safe_wrap_label(tk.Label(
            replay_box,
            text="说明：回放来自历史实验 CSV，不连接蓝牙，不代表当前实时硬件状态。",
            fg="#475569",
        ), wraplength=300).pack(fill=tk.X)

        demo_box = tk.LabelFrame(parent, text="虚拟轨迹 mini demo（非真实硬件数据）", padx=6, pady=6)
        demo_box.pack(fill=tk.X, pady=(0, 8))
        tk.Button(demo_box, text="平面轨迹虚拟演示", command=lambda: self.start_virtual_demo("rectangle", "平面轨迹虚拟演示", "plane")).pack(fill=tk.X, pady=2)
        tk.Button(demo_box, text="墙面轨迹虚拟演示", command=lambda: self.start_virtual_demo("triangle", "墙面轨迹虚拟演示", "wall")).pack(fill=tk.X, pady=2)
        tk.Button(demo_box, text="自由空间虚拟演示（启用 A4）", command=lambda: self.start_virtual_demo("space_loop", "自由空间虚拟演示", "free")).pack(fill=tk.X, pady=2)
        self._safe_wrap_label(tk.Label(
            demo_box,
            text="每个虚拟模板自带独立区域、信标布局和轨迹；退出演示后会恢复真实实验配置。",
            fg="#475569",
        ), wraplength=300).pack(fill=tk.X, pady=(4, 0))

        tk.Frame(parent, height=1, bg="#cbd5e1").pack(fill=tk.X, pady=8)
        tk.Button(parent, text="导出实验记录/答辩摘要", command=self.export_experiment_summary).pack(fill=tk.X, pady=2)
        tk.Button(parent, text="停止演示/回放并回到首页", command=self.stop_demo_and_home).pack(fill=tk.X, pady=2)
        self._safe_wrap_label(tk.Label(
            parent,
            text="真实蓝牙演示请进入“蓝牙定位”页面。这里的虚拟演示是沙盒，不修改 rssi3_config.json，不占用真实串口。",
            fg="#475569",
        ), wraplength=320).pack(fill=tk.X, pady=8)
        self._build_next_step(parent)

    def _build_signal_cards(self, parent):
        box = tk.LabelFrame(parent, text="信标健康概览", padx=6, pady=6)
        box.pack(fill=tk.X, pady=(8, 6))
        self._safe_wrap_label(tk.Label(
            box,
            text="信标健康按当前启用信标动态显示。A4 已绘制不等于已收到数据；若串口帧没有 A4 字段，会明确显示未收到。",
            fg="#475569",
        ), wraplength=300).pack(fill=tk.X, pady=(0, 6))
        self.signal_card_vars = {}
        self.signal_card_widgets = {}
        for anchor in ANCHORS:
            var = tk.StringVar(value=f"{anchor_display_name(anchor)}：{'等待数据' if anchor.enabled else '未启用'}")
            label = tk.Label(
                box,
                textvariable=var,
                anchor=tk.W,
                justify=tk.LEFT,
                padx=8,
                pady=5,
                wraplength=300,
                bg="#f1f5f9",
                fg="#334155",
                relief=tk.GROOVE,
                bd=1,
            )
            label.pack(fill=tk.X, pady=2)
            self.signal_card_vars[anchor.name] = var
            self.signal_card_widgets[anchor.name] = label

    def _build_status(self, parent):
        def add_var(key, label):
            var = self.status_vars.get(key)
            if var is None:
                var = tk.StringVar(value=f"{label}: -")
                self.status_vars[key] = var
            self._safe_wrap_label(tk.Label(parent, textvariable=var), wraplength=320).pack(
                fill=tk.X, pady=3
            )

        tk.Label(parent, text="状态信息", font=("Microsoft YaHei UI", 12, "bold"), anchor=tk.W).pack(
            fill=tk.X
        )
        add_var("mode", "交互模式")
        add_var("source", "数据源")
        add_var("serial", "串口状态")
        add_var("ports", "可用COM")
        add_var("protocol", "协议类型")
        add_var("surface", "表面模型")
        add_var("anchors", "启用信标")
        add_var("round", "ROUND / FIND / DUR")
        for anchor in ANCHORS:
            add_var(anchor.name.lower(), f"{anchor.name} RSSI")
        add_var("wall", "表面坐标")
        add_var("pos3", "三维映射")
        add_var("quality", "定位质量")
        add_var("track", "轨迹点")
        add_var("plotdiag", "显示链路诊断")
        add_var("follow", "跟随状态")
        add_var("locator", "定位算法")
        add_var("smoothing", "显示平滑")
        add_var("target", "当前目标点")
        add_var("calibration", "校准样本")
        self.status_vars["mode"].set(f"交互模式：{self.current_mode}")
        self.status_vars["source"].set(f"数据源：{self.source_label}")
        self.status_vars["serial"].set(f"串口状态：{self.serial_status}")
        self.status_vars["ports"].set(f"可用COM：{self.available_ports}")
        self.status_vars["protocol"].set("协议类型：-")
        self.status_vars["surface"].set(f"表面模型：{SURFACE_MODEL} / {SURFACE_AREA_TYPE}")
        self.status_vars["anchors"].set(
            f"启用信标：{len(self.anchors)} / {len(ANCHORS)}；"
            + "，".join(anchor_display_name(anchor) for anchor in self.anchors)
        )
        self.status_vars["follow"].set("跟随状态：关闭")
        self.status_vars["plotdiag"].set("显示链路诊断：等待数据")
        self.status_vars["smoothing"].set(
            f"显示平滑：{DISPLAY_SMOOTHING_LEVEL} (alpha={DISPLAY_SMOOTH_ALPHA:.2f}, speed={DISPLAY_SPEED_LIMIT_CM:.0f}cm/frame)"
        )
        self.status_vars["target"].set("当前目标点：未生成")
        self._update_calibration_status()

    def _build_config_panel(self, parent):
        self.wall_width_var = tk.StringVar(value=f"{self.wall_width:.0f}")
        self.wall_height_var = tk.StringVar(value=f"{self.wall_height:.0f}")
        self.anchor_vars = {}
        self.preview_canvas = None

        scene_box = tk.LabelFrame(parent, text="第一步：实验场景", padx=8, pady=8)
        scene_box.pack(fill=tk.X, pady=(10, 6))
        scene_options = [
            ("地面实验", "桌面/地面移动验证，表面坐标 U/V 映射到 3D 的 X/Y 平面。"),
            ("墙面实验", "爬墙机器人场景，表面坐标 U/V 映射到 3D 的 X/Z 墙面。"),
            ("自由空间展示", "用于答辩展示三维实验区域；当前 RSSI3 仍以二维表面定位为主。"),
        ]
        for text, desc in scene_options:
            row = tk.Frame(scene_box)
            row.pack(fill=tk.X, pady=2)
            tk.Radiobutton(
                row,
                text=text,
                variable=self.scene_choice_var,
                value=text,
                command=self._update_scene_form,
            ).pack(side=tk.LEFT)
            tk.Label(row, text=desc, fg="#475569", wraplength=310, justify=tk.LEFT).pack(
                side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0)
            )

        size_box = tk.LabelFrame(parent, text="第二步：实验区域尺寸", padx=8, pady=8)
        size_box.pack(fill=tk.X, pady=6)
        self.dimension_hint_var = tk.StringVar(value="")
        tk.Label(size_box, textvariable=self.dimension_hint_var, fg="#475569", wraplength=380, justify=tk.LEFT).pack(
            fill=tk.X, pady=(0, 6)
        )
        dim_grid = tk.Frame(size_box)
        dim_grid.pack(fill=tk.X)
        self.dim1_label = tk.Label(dim_grid, text="宽度 U(cm)")
        self.dim1_label.grid(row=0, column=0, sticky=tk.W, pady=2)
        tk.Entry(dim_grid, textvariable=self.wall_width_var, width=9).grid(row=0, column=1, sticky=tk.W, pady=2)
        self.dim2_label = tk.Label(dim_grid, text="高度/纵向 V(cm)")
        self.dim2_label.grid(row=1, column=0, sticky=tk.W, pady=2)
        tk.Entry(dim_grid, textvariable=self.wall_height_var, width=9).grid(row=1, column=1, sticky=tk.W, pady=2)
        self.depth_label = tk.Label(dim_grid, text="显示深度 Y(cm)")
        self.depth_label.grid(row=2, column=0, sticky=tk.W, pady=2)
        self.depth_entry = tk.Entry(dim_grid, textvariable=self.display_depth_var, width=9)
        self.depth_entry.grid(row=2, column=1, sticky=tk.W, pady=2)
        box = tk.LabelFrame(parent, text="第三步：信标配置", padx=8, pady=8)
        box.pack(fill=tk.X, pady=6)
        tk.Label(
            box,
            text="请在实体信标上贴 A1/A2/A3 标签，并核对 MAC 尾号。坐标填写实验表面坐标 U/V，软件会自动映射到中间 3D 主画面。",
            fg="#475569",
            wraplength=380,
            justify=tk.LEFT,
        ).pack(fill=tk.X, pady=(0, 6))
        tk.Button(
            box,
            text="按当前场景推荐信标布局",
            command=self.recommend_anchor_layout_for_scene,
        ).pack(fill=tk.X, pady=(0, 6))
        self.anchor_recommend_hint_var = tk.StringVar(value="")
        self._safe_wrap_label(
            tk.Label(box, textvariable=self.anchor_recommend_hint_var, fg="#0f766e"),
            wraplength=360,
        ).pack(fill=tk.X, pady=(0, 6))

        table = tk.Frame(box)
        table.pack(fill=tk.X)
        self.anchor_coord_header_1 = tk.StringVar(value="X")
        self.anchor_coord_header_2 = tk.StringVar(value="Y")
        self.anchor_coord_header_3 = tk.StringVar(value="Z")

        for anchor in ANCHORS:
            is_a4 = anchor.name == "A4"
            default_x = anchor.x
            default_y = getattr(anchor, "y", DEFAULT_Y)
            default_z = anchor.z
            if is_a4 and not anchor.enabled:
                default_x = min(max(0.0, anchor.x), max(0.0, self.wall_width))
                default_y = min(max(0.0, default_y), max(0.0, self.wall_height if is_ground_area(self.area_type_var.get()) else DEFAULT_Y))
                default_z = min(max(0.0, anchor.z), max(0.0, self.wall_height))
            x_var = tk.StringVar(value=f"{default_x:.0f}")
            y_var = tk.StringVar(value=f"{default_y:.0f}")
            z_var = tk.StringVar(value=f"{default_z:.0f}")
            fixed_z_var = tk.StringVar(value="0")
            xyz_var = tk.StringVar(value="")
            enabled_var = tk.BooleanVar(value=anchor.enabled)
            mac_var = tk.StringVar(value=(anchor.mac or ("BA5E" if is_a4 else "")))
            self.anchor_vars[anchor.name] = {
                "x": x_var,
                "y": y_var,
                "z": z_var,
                "fixed_z": fixed_z_var,
                "xyz": xyz_var,
                "enabled": enabled_var,
                "mac": mac_var,
            }
            card = tk.LabelFrame(table, text=(f"信标4（{anchor.name}）" if is_a4 else anchor_display_name(anchor)), padx=6, pady=6)
            card.pack(fill=tk.X, pady=(0, 6))
            card.columnconfigure(1, weight=1)

            top_row = tk.Frame(card)
            top_row.grid(row=0, column=0, columnspan=4, sticky=tk.EW)
            if is_a4:
                tk.Checkbutton(top_row, text="启用 A4", variable=enabled_var, command=self._update_anchor_xyz_labels).pack(side=tk.LEFT)
                tk.Label(top_row, text="信标4（A4）尾号", fg="#334155").pack(side=tk.LEFT, padx=(8, 4))
            else:
                tk.Checkbutton(top_row, text="启用", variable=enabled_var, command=self._update_anchor_xyz_labels).pack(side=tk.LEFT)
                tk.Label(top_row, text="MAC/尾号", fg="#334155").pack(side=tk.LEFT, padx=(8, 4))
            tk.Entry(top_row, textvariable=mac_var, width=18).pack(side=tk.LEFT, fill=tk.X, expand=True)

            coord_row = tk.Frame(card)
            coord_row.grid(row=1, column=0, columnspan=4, sticky=tk.EW, pady=(6, 0))
            tk.Label(coord_row, textvariable=self.anchor_coord_header_1).pack(side=tk.LEFT)
            entry_x = tk.Entry(coord_row, textvariable=x_var, width=7)
            entry_x.pack(side=tk.LEFT, padx=(3, 8))
            tk.Label(coord_row, textvariable=self.anchor_coord_header_2).pack(side=tk.LEFT)
            entry_y = tk.Entry(coord_row, width=7)
            entry_y.pack(side=tk.LEFT, padx=(3, 8))
            tk.Label(coord_row, textvariable=self.anchor_coord_header_3).pack(side=tk.LEFT)
            entry_z = tk.Entry(coord_row, width=7)
            entry_z.pack(side=tk.LEFT, padx=(3, 0))
            tk.Label(card, textvariable=xyz_var, fg="#475569", anchor=tk.W, justify=tk.LEFT, wraplength=340).grid(
                row=2, column=0, columnspan=4, sticky=tk.EW, pady=(4, 0)
            )
            self.anchor_vars[anchor.name].update(
                {
                    "entry_x": entry_x,
                    "entry_y": entry_y,
                    "entry_z": entry_z,
                    "card": card,
                }
            )
            for watched in (x_var, y_var, z_var, mac_var):
                watched.trace_add("write", lambda *_: self._update_anchor_xyz_labels())
        self.display_depth_var.trace_add("write", lambda *_: self._update_anchor_xyz_labels())

        tk.Label(
            box,
            text="A4 默认关闭。第四信标到货后，可勾选“启用 A4”，填写尾号 BA5E 和坐标后保存；未启用时不参与定位和绘图。",
            fg="#64748b",
            wraplength=380,
            justify=tk.LEFT,
        ).pack(fill=tk.X, pady=(6, 0))

        config_btn_row = tk.Frame(parent)
        config_btn_row.pack(fill=tk.X, pady=(8, 2))
        tk.Button(config_btn_row, text="保存配置并刷新 3D 主画面", command=self.save_runtime_config).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4)
        )
        tk.Button(config_btn_row, text="恢复默认实验区", command=self.restore_default_config).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0)
        )
        self._update_scene_form()

    def _update_scene_form(self):
        if not hasattr(self, "dim1_label"):
            return
        choice = self.scene_choice_var.get()
        area_type, model = self._scene_config(choice)
        self.area_type_var.set(area_type)
        self.surface_model_var.set(self._surface_model_label(model))

        if choice == "地面实验":
            self.dim1_label.config(text="地面横向 U / X(cm)")
            self.dim2_label.config(text="地面纵向 V / Y(cm)")
            self.dimension_hint_var.set("地面实验：U/V 是地面平面坐标，3D 显示中映射为 X/Y，Z=0。")
            self.depth_label.grid_remove()
            self.depth_entry.grid_remove()
            self.anchor_coord_header_1.set("X")
            self.anchor_coord_header_2.set("Y")
            self.anchor_coord_header_3.set("Z")
        elif choice == "墙面实验":
            self.dim1_label.config(text="墙面宽度 U / X(cm)")
            self.dim2_label.config(text="墙面高度 V / Z(cm)")
            self.dimension_hint_var.set("墙面实验：U/V 是墙面表面坐标，3D 显示中映射为 X/Z；Y 只是显示偏移。")
            self.depth_label.config(text="显示偏移 Y(cm)")
            self.depth_label.grid()
            self.depth_entry.grid()
            self.anchor_coord_header_1.set("X")
            self.anchor_coord_header_2.set("Y")
            self.anchor_coord_header_3.set("Z")
        elif choice == "自由空间展示":
            self.dim1_label.config(text="实验区长度 X(cm)")
            self.dim2_label.config(text="实验区高度 Z(cm)")
            self.dimension_hint_var.set("自由空间展示：用于三维可视化/答辩展示。当前 RSSI3 仍优先按二维 U/V 定位，Y 作为统一显示深度。")
            self.depth_label.config(text="实验区宽度/显示 Y(cm)")
            self.depth_label.grid()
            self.depth_entry.grid()
            self.anchor_coord_header_1.set("X")
            self.anchor_coord_header_2.set("Y")
            self.anchor_coord_header_3.set("Z")
        self._configure_anchor_coordinate_entries()
        self._update_anchor_xyz_labels()

    def _configure_anchor_coordinate_entries(self):
        if not hasattr(self, "anchor_vars"):
            return
        choice = self.scene_choice_var.get()
        for values in self.anchor_vars.values():
            entry_x = values.get("entry_x")
            entry_y = values.get("entry_y")
            entry_z = values.get("entry_z")
            if not (entry_x and entry_y and entry_z):
                continue
            entry_x.config(textvariable=values["x"], state=tk.NORMAL)
            if choice == "地面实验":
                entry_y.config(textvariable=values["y"], state=tk.NORMAL)
                entry_z.config(textvariable=values["fixed_z"], state="readonly")
            else:
                # 墙面和自由空间展示开始使用每个信标独立 Y；
                # 旧算法仍继续读取 anchor.x / anchor.z 作为二维兼容坐标。
                entry_y.config(textvariable=values["y"], state=tk.NORMAL)
                entry_z.config(textvariable=values["z"], state=tk.NORMAL)

    def _anchor_final_3d_from_vars(self, values):
        try:
            x = float(values["x"].get())
            y = float(values["y"].get())
            z = float(values["z"].get())
        except (ValueError, KeyError, tk.TclError):
            return None
        if self.scene_choice_var.get() == "地面实验":
            return x, y, 0.0
        return x, y, z

    def _update_anchor_xyz_labels(self):
        if not hasattr(self, "anchor_vars"):
            return
        out_of_range = []
        try:
            width = max(0.0, float(self.wall_width_var.get()))
            height = max(0.0, float(self.wall_height_var.get()))
        except (ValueError, tk.TclError):
            width = height = 0.0
        for name, values in self.anchor_vars.items():
            xyz_var = values.get("xyz")
            if xyz_var is None:
                continue
            point = self._anchor_final_3d_from_vars(values)
            if point is None:
                xyz_var.set("最终 3D=(坐标格式错误)")
                continue
            x, y, z = point
            if name == "A4":
                if values.get("enabled") and values["enabled"].get():
                    status = "A4 已启用，保存后将参与信标布局与定位算法。"
                else:
                    status = "A4 当前未启用，不参与定位和绘图。"
                xyz_var.set(f"最终 3D=({x:.0f}, {y:.0f}, {z:.0f}) cm；{status}")
            else:
                xyz_var.set(f"最终 3D=({x:.0f}, {y:.0f}, {z:.0f}) cm")
            try:
                surface_x = float(values["x"].get())
                surface_v = float(values["y"].get() if self.scene_choice_var.get() == "地面实验" else values["z"].get())
            except (ValueError, KeyError, tk.TclError):
                continue
            if width > 0.0 and (surface_x < 0.0 or surface_x > width):
                out_of_range.append(name)
                continue
            if height > 0.0 and (surface_v < 0.0 or surface_v > height):
                out_of_range.append(name)
        if hasattr(self, "anchor_recommend_hint_var") and out_of_range:
            self.anchor_recommend_hint_var.set("当前信标坐标可能超出实验区域，建议点击“按当前场景推荐信标布局”。")

    def recommend_anchor_layout_for_scene(self):
        if not hasattr(self, "anchor_vars"):
            return
        try:
            width = max(1.0, float(self.wall_width_var.get()))
            height = max(1.0, float(self.wall_height_var.get()))
        except (ValueError, tk.TclError):
            messagebox.showerror("推荐失败", "请先填写有效的实验区域宽度和高度。")
            return
        try:
            depth = float(self.display_depth_var.get())
        except (ValueError, tk.TclError):
            depth = DEFAULT_Y
        choice = self.scene_choice_var.get()
        fallback_depth = False
        if depth <= 0.0:
            depth = max(1.0, min(width, height) / 2.0)
            fallback_depth = True

        if choice == "地面实验":
            layout = {
                "A1": (0.0, 0.0, 0.0),
                "A2": (0.0, height, 0.0),
                "A3": (width, 0.0, 0.0),
                "A4": (width, height, 0.0),
            }
            hint = "地面：已推荐四角环绕布局，最终 3D 约为 A1(0,0,0)、A2(0,H,0)、A3(W,0,0)、A4(W,H,0)。"
        elif choice == "墙面实验":
            layout = {
                "A1": (0.0, depth, 0.0),
                "A2": (0.0, depth, height),
                "A3": (width, depth, 0.0),
                "A4": (width, depth, height),
            }
            hint = f"墙面：已推荐墙面四角布局，Y 使用当前显示偏移 {depth:.0f} cm。"
        elif choice == "自由空间展示":
            layout = {
                "A1": (0.0, 0.0, 0.0),
                "A2": (width, 0.0, 0.0),
                "A3": (0.0, depth, 0.0),
                "A4": (width, depth, height),
            }
            self.display_depth_var.set(f"{depth:.0f}")
            hint = (
                "自由空间：已推荐底面三点 + 高处对角点布局，A4 放在高处/对角位置更利于后续三维几何定位。"
            )
            if fallback_depth:
                hint += f" 由于深度无效，已用 min(W,H)/2={depth:.0f} cm 作为展示深度兜底。"
        else:
            layout = {
                "A1": (0.0, 0.0, 0.0),
                "A2": (0.0, depth, height),
                "A3": (width, depth, 0.0),
                "A4": (width, depth, height),
            }
            hint = "已按当前场景填入推荐信标布局。"

        for name, (x, y, z) in layout.items():
            values = self.anchor_vars.get(name)
            if not values:
                continue
            values["x"].set(f"{x:.0f}")
            values["y"].set(f"{y:.0f}")
            values["z"].set(f"{z:.0f}")
        if hasattr(self, "anchor_recommend_hint_var"):
            self.anchor_recommend_hint_var.set(hint + " 已只填入界面输入框，尚未保存配置。")
        self._update_anchor_xyz_labels()
        self._log("已按当前场景推荐信标布局并填入输入框；未保存配置。")

    def restore_default_config(self):
        if not messagebox.askyesno(
            "恢复默认配置",
            "将恢复 500cm x 300cm 平面定位区域和 A1/A2/A3 默认三角形信标坐标，A4 继续预留关闭。请按界面 MAC 尾号给实体信标贴标签。是否继续？",
        ):
            return
        surface = DEFAULT_CONFIG["surface"]
        wall = DEFAULT_CONFIG["wall"]
        self.area_type_var.set(surface["area_type"])
        self.surface_model_var.set(self._surface_model_label(surface["model"]))
        self.scene_choice_var.set("地面实验")
        self.wall_width_var.set(str(wall["width_cm"]))
        self.wall_height_var.set(str(wall["height_cm"]))
        self.display_depth_var.set(str(wall.get("display_y_cm", DEFAULT_Y)))
        default_by_name = {anchor["name"]: anchor for anchor in DEFAULT_CONFIG["anchors"]}
        for name, values in self.anchor_vars.items():
            default_anchor = default_by_name.get(name, {})
            values["x"].set(str(default_anchor.get("x", 0)))
            values["y"].set(str(default_anchor.get("y", anchor_y_from_legacy(default_anchor, area_type=surface["area_type"], display_y=wall.get("display_y_cm", DEFAULT_Y)))))
            values["z"].set(str(default_anchor.get("z", 0)))
            values["mac"].set(str(default_anchor.get("mac", "")))
            values["enabled"].set(bool(default_anchor.get("enabled", False)))
        self._update_scene_form()
        self.save_runtime_config()
        self._log("已恢复默认平面定位区域：A1 尾号 C9A7、A2 尾号 C9D1、A3 尾号 0ACB，A4 预留。请保证实体标签与界面一致。")

    def save_runtime_config(self):
        try:
            self._update_scene_form()
            width = max(50.0, float(self.wall_width_var.get()))
            height = max(50.0, float(self.wall_height_var.get()))
            display_depth = max(0.0, float(self.display_depth_var.get()))
        except ValueError:
            messagebox.showerror("配置错误", "区域尺寸和显示深度必须是数字。")
            return

        config_anchors = []
        is_ground_scene = self.scene_choice_var.get() == "地面实验"
        for anchor in ANCHORS:
            values = self.anchor_vars.get(anchor.name)
            if not values:
                config_anchors.append(
                    {
                        "name": anchor.name,
                        "mac": anchor.mac,
                        "x": anchor.x,
                        "y": getattr(anchor, "y", DEFAULT_Y),
                        "z": 0.0 if is_ground_scene else anchor.z,
                        "enabled": anchor.enabled,
                    }
                )
                continue
            try:
                x = float(values["x"].get())
                y = float(values["y"].get())
                true_z = float(values["z"].get())
            except ValueError:
                messagebox.showerror("配置错误", f"{anchor.name} 的坐标必须是数字。")
                return
            # 配置文件保存真实三维 x/y/z；旧二维算法的 surface-z 在 apply_config 中兼容生成。
            enabled = bool(values["enabled"].get())
            mac = values["mac"].get().strip().upper()
            if enabled and not mac:
                messagebox.showerror("配置错误", f"{anchor.name} 已启用，但 MAC 为空。A4 未配置时请保持关闭。")
                return
            enabled = normalized_anchor_enabled(anchor.name, mac, enabled)
            if anchor.name in ("A1", "A2", "A3") and mac:
                values["enabled"].set(True)
            config_anchors.append(
                {
                    "name": anchor.name,
                    "mac": mac,
                    "x": x,
                    "y": y,
                    "z": true_z,
                    "enabled": enabled,
                }
            )

        self.args.config_data["surface"] = {
            "model": self._surface_model_code(),
            "area_type": self.area_type_var.get(),
        }
        self.args.config_data["wall"] = {
            "width_cm": width,
            "height_cm": height,
            "display_y_cm": display_depth,
        }
        defaults = self.args.config_data.setdefault("defaults", {})
        defaults.setdefault("source", DEFAULT_CONFIG["defaults"]["source"])
        defaults.setdefault("port", DEFAULT_CONFIG["defaults"]["port"])
        if getattr(self.args, "locator_from", "") != "command_line" and self.args.locator != "fusion_rssi":
            previous_locator = self.args.locator
            self.args.locator = "fusion_rssi"
            self.args.locator_from = "recommended_on_save"
            self.latest_locator_name_diag = self.args.locator
            self._log(
                f"算法提示：配置保存时已从旧配置 {previous_locator} 切换为推荐主算法 fusion_rssi；"
                "如需调试旧算法，可用命令行 --locator 明确指定。"
            )
        defaults["algorithm"] = self.args.locator
        self.args.config_data["anchors"] = config_anchors
        try:
            self.config_path.write_text(
                json.dumps(self.args.config_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            messagebox.showerror("保存失败", f"无法保存 rssi3_config.json：{exc}")
            return

        self._apply_runtime_config(self.args.config_data, clear_track=True)
        self.generate_grid_points()
        self.plot_dirty = True
        self._set_overview("mode", f"当前模式：实验设置 / {self.scene_choice_var.get()}")
        self._set_overview("position", "当前位置：配置已更新，等待新数据")
        self._set_overview("quality", "定位质量：等待新数据")
        self.status_vars["anchors"].set(
            f"启用信标：{len(self.anchors)} / {len(ANCHORS)}；"
            + "，".join(anchor_display_name(anchor) for anchor in self.anchors)
        )
        if "surface" in self.status_vars:
            self.status_vars["surface"].set(f"当前场景：{self.scene_choice_var.get()} / {SURFACE_AREA_TYPE}")
        self._log(f"实验设置已保存，旧轨迹已清空，3D 主画面已刷新：{self.config_path}")
        self._warn_if_anchor_layout_is_weak()
        self._update_anchor_xyz_labels()
        self._refresh_calibration_wizard_ui()
        self._update_next_step()
        self._redraw_2d_preview()
        self._force_scene_redraw(preserve_camera=False)

    def _warn_if_anchor_layout_is_weak(self):
        active = [anchor for anchor in self.anchors if anchor.enabled]
        if len(active) < 3:
            self._log("布局提醒：启用信标少于 3 个，只适合链路测试，不建议正式定位。")
            return
        min_dist = min(
            math.hypot(a.x - b.x, a.z - b.z)
            for i, a in enumerate(active)
            for b in active[i + 1 :]
        )
        area2 = abs(
            (active[1].x - active[0].x) * (active[2].z - active[0].z)
            - (active[2].x - active[0].x) * (active[1].z - active[0].z)
        ) / 2.0
        if min_dist < 50:
            self._log("布局提醒：有信标距离过近，RSSI 区分度可能不足。")
        if area2 < max(1.0, self.wall_width * self.wall_height * 0.04):
            self._log("布局提醒：前三个信标几乎共线或覆盖面积过小，建议呈三角形布置。")

    def _calibration_wizard_state(self):
        rows = self._read_calibration_record_rows()
        points, batches, _fallback_used = self._calibration_point_summaries(rows)
        scene_stats = self._calibration_scene_sample_stats(rows)
        connected = self._has_recent_valid_rssi3()
        grid_ready = bool(self.grid_points)
        min_points = int(self.args.config_data.get("knn", {}).get("min_samples", 3)) if hasattr(self.args, "config_data") else 3
        min_points = max(3, min_points)
        labels = len(points)
        total = len(batches)
        samples_ready = labels >= min_points
        sample_library_ready = total > 0 and samples_ready
        residual_count, _residual_invalid = self._residual_sample_summary(rows)
        output_source = self.latest_output_source or "等待数据"
        fallback_active = "兜底" in output_source or self.latest_fallback_reason != "-"
        fusion_live = "融合" in output_source and not fallback_active
        received_anchors = self._received_anchor_names(self.latest_frame) if connected else []
        can_sample = bool(grid_ready and connected and not self.calibration_running)
        can_realtime = bool(samples_ready and connected)
        progress = 0
        if connected:
            progress += 20
        if grid_ready:
            progress += 20
        if samples_ready:
            progress += 30
        if sample_library_ready or residual_count > 0:
            progress += 20
        if fusion_live:
            progress += 10
        return {
            "connected": connected,
            "grid_ready": grid_ready,
            "min_points": min_points,
            "labels": labels,
            "total": total,
            "corrections": scene_stats["correction_rows"],
            "samples_ready": samples_ready,
            "sample_library_ready": sample_library_ready,
            "output_source": output_source,
            "fallback_active": fallback_active,
            "fingerprint_live": fusion_live,
            "residual_count": residual_count,
            "received_anchors": received_anchors,
            "can_sample": can_sample,
            "can_realtime": can_realtime,
            "progress": min(100, progress),
        }

    @staticmethod
    def _wizard_mark(done, active=False, warn=False):
        if done:
            return "[完成]"
        if warn:
            return "[注意]"
        if active:
            return "[进行中]"
        return "[未完成]"

    def _calibration_next_action(self, state):
        health = self._calibration_sample_health()
        if not state["connected"]:
            return "下一步：请先连接 COM8 并确认 RSSI3/RSSI4 正常接收。"
        if not state["grid_ready"]:
            return "下一步：请先生成校准网格，用于批量采集真实位置校准点。"
        if self.calibration_running:
            return "下一步：请保持开发板静止，等待采满帧数。"
        if self.calibration_batch_frames:
            return "下一步：请点击“保存本点并进入下一个”。"
        if health["sampled"] <= 0:
            first_label = self.grid_points[0]["label"] if self.grid_points else "P001"
            return f"下一步：请从 {first_label} 开始采集校准样本；至少 3 个不同真实位置，建议 9 点，每点 5-10 帧。"
        if health["missing"]:
            return f"下一步：建议优先采集未校准点：{health['missing'][0]}；至少 3 个不同真实位置，建议 9 点，每点 5-10 帧。"
        if health["low"]:
            return "下一步：建议补采校准样本较少的点：" + "、".join(health["low"][:3]) + "；每点建议 5-10 帧。"
        if health["score"] >= 80:
            return "下一步：可以进入蓝牙定位页，进行实时轨迹验证。"
        if state["samples_ready"]:
            if self._a4_missing_in_frame(self.latest_frame):
                return "下一步：可以继续三信标实时定位验证；A4 暂未参与，四信标定位需下位机输出 A4 字段。"
            return "下一步：校准样本达到最低可用，建议继续补采到 9 点，每点 5-10 帧，以提高残差修正稳定性。"
        return "下一步：请采集至少 3 个不同真实位置的校准样本，建议 9 点，每点 5-10 帧。"

    def _calibration_scene_status_text(self, state, health):
        received = "、".join(state.get("received_anchors") or []) or "未收到"
        sample_state = "有可用校准样本" if state["samples_ready"] else "当前场景暂无足够校准样本"
        sample_action = "已连接，可开始采集校准样本" if state["can_sample"] else "暂不能采集校准样本"
        realtime_action = "实时定位链路可运行" if state["connected"] else "实时定位需先连接设备"
        residual_text = (
            f"残差修正样本：{state.get('residual_count', 0)} 条"
            if state.get("residual_count", 0)
            else "残差修正：当前场景尚未建立三维残差样本"
        )
        next_action = self._calibration_next_action(state).replace("下一步：", "下一步：")
        return (
            f"连接：{'已收到 RSSI数据' if state['connected'] else '未连接或暂无有效 RSSI数据'}；收到信标：{received}\n"
            f"当前场景校准点：{sample_state}（{state['labels']} / {state['min_points']} 点）；{sample_action}；{realtime_action}\n"
            f"{residual_text}\n"
            f"{next_action}"
        )

    def _set_calibration_action_button_state(self, button, enabled, normal_bg, active_bg):
        if enabled:
            button.config(
                state=tk.NORMAL,
                bg=normal_bg,
                fg="white",
                activebackground=active_bg,
                activeforeground="white",
                disabledforeground="#334155",
            )
        else:
            button.config(
                state=tk.DISABLED,
                bg="#e5e7eb",
                fg="#334155",
                activebackground="#e5e7eb",
                activeforeground="#334155",
                disabledforeground="#334155",
            )

    def _refresh_calibration_wizard_ui(self):
        if not hasattr(self, "cal_wizard_overview_var"):
            return
        self._refresh_true_position_input_ui()
        state = self._calibration_wizard_state()
        health = self._calibration_sample_health()
        grid_text = "未生成"
        if state["grid_ready"]:
            grid_size = self.grid_points[0].get("grid_size", "-")
            grid_text = f"已生成 {grid_size}"
        if state["fingerprint_live"]:
            live_text = "fusion_rssi 正在输出"
        elif state["samples_ready"] and state["fallback_active"]:
            live_text = "质心兜底"
        elif state["samples_ready"]:
            live_text = "等待实时帧"
        else:
            live_text = "等待样本"
        live_mark = self._wizard_mark(state["fingerprint_live"], warn=state["samples_ready"] and state["fallback_active"])
        lines = [
            f"1 RSSI4 输入：{self._calibration_rssi_summary_text(state)}",
            f"2 P_geo 几何定位：{live_text}",
            f"3 输入真实位置 P_true：已采 {health['sampled']} / {health['grid_total']} 个校准点",
            f"4 计算 ΔP=P_true-P_geo：{state.get('residual_count', 0)} 条残差可用",
            "5 建立残差模型：后续 fusion_rssi 自动生成 P_corr",
            f"6 输出 P_final：{'当前已启用三维融合定位' if self.args.locator == 'fusion_rssi' else '当前未启用三维融合主线，可在开发者参数中切换 fusion_rssi'}",
        ]
        if hasattr(self, "cal_scene_status_var"):
            self.cal_scene_status_var.set(self._calibration_scene_status_text(state, health))
        self.cal_wizard_overview_var.set("\n".join(lines))
        if hasattr(self, "cal_completion_bar"):
            self.cal_completion_bar["value"] = state["progress"]
        if state["connected"] and state.get("received_anchors"):
            if self.latest_position and self.latest_position.get("p_geo") is not None:
                link_text = "已收到RSSI4/P_geo可用"
            else:
                link_text = "已收到RSSI4/等待P_geo"
        elif state["connected"]:
            link_text = "已连接/等待RSSI4"
        else:
            link_text = "未连接"
        target_points = len(self.grid_points) if self.grid_points else 9
        residual_state = "已启用" if state.get("residual_count", 0) > 0 and self.args.locator == "fusion_rssi" else "未启用"
        self.cal_completion_var.set(
            f"实时定位链路：{link_text}\n"
            f"校准样本进度：{health['sampled']} / {target_points}\n"
            f"残差修正状态：{residual_state}"
        )
        if hasattr(self, "cal_connection_shortcut_text"):
            self.cal_connection_shortcut_text.set(
                "已连接，可开始采集校准样本" if state["connected"] else "未连接：先去真实蓝牙定位页连接 COM8"
            )
        stability_text = "暂无稳定性统计" if health["stability"] is None else f"稳定性={health['stability'] * 100:.0f}%"
        if hasattr(self, "cal_sample_health_var"):
            if health["score"] <= 0 and health["sampled"] <= 0:
                target_points = len(self.grid_points) if self.grid_points else 9
                self.cal_sample_health_var.set(
                    f"当前场景校准进度：0 / {target_points} 个点\n"
                    "建议：请采集至少 3 个不同真实位置的校准样本，建议 9 点，每点 5-10 帧。"
                )
            else:
                self.cal_sample_health_var.set(
                    f"校准样本健康度：{health['score']}%  等级：{health['level']}\n"
                    f"覆盖度={health['coverage'] * 100:.0f}%，样本密度={health['density'] * 100:.0f}%，{stability_text}\n"
                    f"当前场景校准点：{health['sampled']} / {health['grid_total']}；建议每点至少 {health['recommended']} 批，每批 5-10 帧"
                )
        if hasattr(self, "cal_sample_coverage_var"):
            self.cal_sample_coverage_var.set(self._calibration_coverage_text(health))
        self.cal_next_action_var.set(self._calibration_next_action(state))

        if hasattr(self, "cal_multi_btn"):
            self._set_calibration_action_button_state(
                self.cal_multi_btn, bool(state["can_sample"]), "#0f766e", "#0d9488"
            )
        if hasattr(self, "cal_save_btn"):
            can_save = bool(self.calibration_batch_frames) and not self.calibration_running and self.calibration_pending <= 0
            self._set_calibration_action_button_state(
                self.cal_save_btn, bool(can_save), "#2563eb", "#1d4ed8"
            )
        if hasattr(self, "cal_discard_btn"):
            can_discard = bool(self.calibration_batch_frames) or self.calibration_running or self.calibration_pending > 0
            self.cal_discard_btn.config(state=tk.NORMAL if can_discard else tk.DISABLED)
        if hasattr(self, "cal_skip_btn"):
            self.cal_skip_btn.config(state=tk.NORMAL if state["grid_ready"] and not self.calibration_running else tk.DISABLED)
        if hasattr(self, "cal_prev_btn"):
            self.cal_prev_btn.config(state=tk.NORMAL if state["grid_ready"] and self.grid_index > 0 and not self.calibration_running else tk.DISABLED)
        if hasattr(self, "cal_next_btn"):
            last = state["grid_ready"] and self.grid_index >= len(self.grid_points) - 1
            self.cal_next_btn.config(state=tk.NORMAL if state["grid_ready"] and not last and not self.calibration_running else tk.DISABLED)

    def _build_calibration_panel(self, parent, include_correction=True):
        box = tk.LabelFrame(parent, text="定位校准与残差修正向导", padx=10, pady=8)
        box.pack(fill=tk.X, pady=(10, 6), padx=(0, 12))
        box.columnconfigure(0, weight=0)
        box.columnconfigure(1, weight=1)
        box.columnconfigure(2, weight=1)

        self.cal_label_var = tk.StringVar(value="P001")
        self.cal_x_var = tk.StringVar(value="0")
        self.cal_y_var = tk.StringVar(value="0")
        self.cal_z_var = tk.StringVar(value="0")
        self.cal_repeat_var = tk.StringVar(value="5")
        self.grid_size_var = tk.StringVar(value="3")
        self.cal_progress_var = tk.StringVar(value="校准样本采集进度：未开始")
        self.cal_quality_var = tk.StringVar(value="质量提示：-")
        self.cal_algorithm_var = tk.StringVar(value="高级诊断：等待校准样本状态")
        self.cal_instruction_var = tk.StringVar(value="校准网格用于批量采集真实位置校准点；请先生成网格，再把开发板移动到图中紫色高亮点。")
        self.cal_scene_status_var = tk.StringVar(value="当前场景状态：等待初始化")
        self.cal_wizard_overview_var = tk.StringVar(value="校准流程总览：等待初始化")
        self.cal_completion_var = tk.StringVar(value="实时定位链路：未连接\n校准样本进度：0/9\n残差修正状态：未启用")
        self.cal_next_action_var = tk.StringVar(value="下一步：请点击“生成网格”，批量采集真实位置校准点。")
        self.cal_sample_health_var = tk.StringVar(value="校准样本健康度：等待校准记录")
        self.cal_sample_coverage_var = tk.StringVar(value="校准覆盖表：等待生成网格")
        self.correction_x_var = tk.StringVar(value="0")
        self.correction_y_var = tk.StringVar(value="0")
        self.correction_z_var = tk.StringVar(value="0")
        self.correction_count_var = tk.StringVar(value="5")
        self.distance_cal_anchor_var = tk.StringVar(value="A1")
        self.distance_cal_distance_var = tk.StringVar(value="40")
        self.distance_cal_target_frames_var = tk.StringVar(value="30")
        self.distance_cal_max_seconds_var = tk.StringVar(value="90")
        self.distance_cal_status_var = tk.StringVar(value="开发者标定：RSSI 距离函数：未开始")
        self.distance_batch_anchor_vars = {
            name: tk.BooleanVar(value=(name == "A1")) for name in ("A1", "A2", "A3", "A4")
        }
        self.distance_batch_all_var = tk.BooleanVar(value=False)

        scene_status = tk.LabelFrame(box, text="当前场景状态", padx=8, pady=8)
        scene_status.grid(row=0, column=0, columnspan=3, sticky=tk.EW, pady=(0, 8))
        tk.Label(
            scene_status,
            textvariable=self.cal_scene_status_var,
            justify=tk.LEFT,
            anchor=tk.W,
            wraplength=300,
            fg="#0f172a",
        ).pack(fill=tk.X)

        overview = tk.LabelFrame(box, text="定位校准流程总览", padx=8, pady=8)
        overview.grid(row=1, column=0, columnspan=3, sticky=tk.EW, pady=(0, 8))
        tk.Label(
            overview,
            textvariable=self.cal_wizard_overview_var,
            justify=tk.LEFT,
            anchor=tk.W,
            wraplength=300,
        ).pack(fill=tk.X)
        tk.Label(overview, textvariable=self.cal_completion_var, anchor=tk.W).pack(fill=tk.X, pady=(6, 0))
        self.cal_completion_bar = ttk.Progressbar(overview, maximum=100, mode="determinate")

        operation = tk.LabelFrame(box, text="当前操作：批量采集真实位置校准点", padx=8, pady=8)
        operation.grid(row=2, column=0, columnspan=3, sticky=tk.EW, pady=(0, 8))
        operation.columnconfigure(0, weight=0)
        operation.columnconfigure(1, weight=1)
        operation.columnconfigure(2, weight=1)

        row_offset = 0
        tk.Label(operation, text="校准网格").grid(row=row_offset + 0, column=0, sticky=tk.W)
        tk.OptionMenu(operation, self.grid_size_var, "3", "4", "5").grid(row=row_offset + 0, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0))
        self.cal_grid_btn = tk.Button(operation, text="生成校准网格", command=self.generate_grid_points)
        self.cal_grid_btn.grid(row=row_offset + 1, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        self.cal_prev_btn = tk.Button(operation, text="上一个点", command=self.prev_grid_point)
        self.cal_prev_btn.grid(row=row_offset + 2, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        self.cal_next_btn = tk.Button(operation, text="下一个点", command=self.next_grid_point)
        self.cal_next_btn.grid(row=row_offset + 3, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        tk.Label(
            operation,
            textvariable=self.cal_instruction_var,
            fg="#334155",
            justify=tk.LEFT,
            wraplength=300,
        ).grid(row=row_offset + 4, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0))

        tk.Label(operation, text="目标点").grid(row=row_offset + 5, column=0, sticky=tk.W, pady=(6, 0))
        tk.Entry(operation, textvariable=self.cal_label_var, width=10).grid(row=row_offset + 5, column=1, sticky=tk.W, pady=(6, 0), padx=(6, 0))
        self.cal_true_position_label_var = tk.StringVar(value=f"真实位置 {self._surface_coord_label()}")
        tk.Label(operation, textvariable=self.cal_true_position_label_var).grid(row=row_offset + 6, column=0, sticky=tk.W)
        coord_row = tk.Frame(operation)
        coord_row.grid(row=row_offset + 6, column=1, columnspan=2, sticky=tk.W, padx=(6, 0))
        self.cal_x_entry_widget = tk.Entry(coord_row, textvariable=self.cal_x_var, width=7)
        self.cal_sep_xy_widget = tk.Label(coord_row, text=" / ")
        self.cal_y_entry_widget = tk.Entry(coord_row, textvariable=self.cal_y_var, width=7)
        self.cal_sep_yz_widget = tk.Label(coord_row, text=" / ")
        self.cal_z_entry_widget = tk.Entry(coord_row, textvariable=self.cal_z_var, width=7)
        self.cal_x_entry_widget.pack(side=tk.LEFT)
        self.cal_sep_xy_widget.pack(side=tk.LEFT)
        self.cal_y_entry_widget.pack(side=tk.LEFT)
        self.cal_sep_yz_widget.pack(side=tk.LEFT)
        self.cal_z_entry_widget.pack(side=tk.LEFT)
        tk.Label(operation, text="每点帧数").grid(row=row_offset + 7, column=0, sticky=tk.W)
        tk.Entry(operation, textvariable=self.cal_repeat_var, width=10).grid(row=row_offset + 7, column=1, sticky=tk.W, padx=(6, 0))
        tk.Label(
            operation,
            text="每点帧数=每个已知真实位置连续采集的 RSSI4 帧数；建议 5~10，越大越稳但越慢。",
            fg="#64748b",
            justify=tk.LEFT,
            wraplength=300,
        ).grid(row=row_offset + 8, column=0, columnspan=3, sticky=tk.EW)
        self.true_position_hint_var = tk.StringVar(
            value="表面模式：真实位置由表面坐标换算为 3D；自由空间模式：请直接输入目标真实 X/Y/Z。"
        )
        tk.Label(
            operation,
            textvariable=self.true_position_hint_var,
            fg="#0f766e",
            justify=tk.LEFT,
            wraplength=300,
        ).grid(row=row_offset + 9, column=0, columnspan=3, sticky=tk.EW, pady=(2, 0))

        self.cal_multi_btn = tk.Button(operation, text="开始采集校准样本", command=self.start_continuous_calibration, bg="#0f766e", fg="white", activebackground="#0d9488", activeforeground="white", disabledforeground="#334155")
        self.cal_multi_btn.grid(row=row_offset + 10, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0))
        self.cal_save_btn = tk.Button(operation, text="保存本点并进入下一个", command=self.save_current_calibration_batch, bg="#2563eb", fg="white", activebackground="#1d4ed8", activeforeground="white", disabledforeground="#334155")
        self.cal_save_btn.grid(
            row=row_offset + 11, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0)
        )
        tk.Button(operation, text="查看/管理校准记录", command=self.open_calibration_records_manager).grid(
            row=row_offset + 12, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0)
        )
        self.cal_discard_btn = tk.Button(operation, text="作废重采", command=self.discard_current_calibration_batch)
        self.cal_discard_btn.grid(row=row_offset + 13, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        self.cal_skip_btn = tk.Button(operation, text="跳过该点", command=self.skip_current_grid_point)
        self.cal_skip_btn.grid(row=row_offset + 14, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        tk.Label(operation, textvariable=self.cal_progress_var, anchor=tk.W, justify=tk.LEFT, wraplength=300).grid(row=row_offset + 15, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        tk.Label(operation, textvariable=self.cal_quality_var, anchor=tk.W, justify=tk.LEFT, wraplength=300).grid(row=row_offset + 16, column=0, columnspan=3, sticky=tk.EW)
        tk.Label(
            operation,
            text="说明：保存校准点后会记录 P_true、P_geo 和残差 ΔP；红点不会立刻跳到该点，后续 fusion_rssi 实时帧会根据残差样本自动修正。",
            fg="#64748b",
            justify=tk.LEFT,
            wraplength=300,
        ).grid(row=row_offset + 17, column=0, columnspan=3, sticky=tk.EW, pady=(2, 0))

        health_box = tk.LabelFrame(box, text="校准覆盖表", padx=8, pady=8)
        health_box.grid(row=3, column=0, columnspan=3, sticky=tk.EW, pady=(0, 8))
        tk.Label(
            health_box,
            textvariable=self.cal_sample_health_var,
            justify=tk.LEFT,
            anchor=tk.W,
            wraplength=300,
        ).pack(fill=tk.X)
        tk.Label(
            health_box,
            textvariable=self.cal_sample_coverage_var,
            justify=tk.LEFT,
            anchor=tk.W,
            wraplength=300,
            fg="#475569",
        ).pack(fill=tk.X, pady=(4, 0))

        self._build_distance_model_calibration_panel(box, row=4)

        advanced = tk.LabelFrame(box, text="高级诊断信息（调试用）", padx=8, pady=8)
        advanced.grid(row=5, column=0, columnspan=3, sticky=tk.EW, pady=(0, 8))
        tk.Label(
            advanced,
            textvariable=self.cal_algorithm_var,
            anchor=tk.W,
            fg="#475569",
            justify=tk.LEFT,
            wraplength=300,
        ).pack(fill=tk.X)

        if include_correction:
            sep = tk.Frame(box, height=1, bg="#d1d5db")
            sep.grid(row=6, column=0, columnspan=3, sticky=tk.EW, pady=8)
            self._build_correction_panel(box, start_row=7)
        self._refresh_calibration_wizard_ui()

    def _build_distance_model_calibration_panel(self, parent, row):
        box = tk.LabelFrame(parent, text="开发者标定：RSSI 距离函数", padx=8, pady=8)
        box.grid(row=row, column=0, columnspan=3, sticky=tk.EW, pady=(0, 8))
        box.columnconfigure(0, weight=0)
        box.columnconfigure(1, weight=1)
        box.columnconfigure(2, weight=1)
        tk.Label(
            box,
            text="用于前期建立每个信标的 RSSI→距离函数。生成结果仅作为建议，不会自动影响实时定位；确认后再写入配置。采集以目标帧数为准；最长等待只用于防止长时间采不到帧。",
            fg="#475569",
            justify=tk.LEFT,
            wraplength=300,
        ).grid(row=0, column=0, columnspan=3, sticky=tk.EW, pady=(0, 4))
        tk.Label(box, text="目标信标").grid(row=1, column=0, sticky=tk.W)
        anchor_select = tk.Frame(box)
        anchor_select.grid(row=1, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0))
        for idx, name in enumerate(("A1", "A2", "A3", "A4")):
            tk.Checkbutton(
                anchor_select,
                text=name,
                variable=self.distance_batch_anchor_vars[name],
                command=self._sync_distance_batch_all_var,
            ).grid(row=0, column=idx, sticky=tk.W, padx=(0, 4))
        tk.Checkbutton(
            anchor_select,
            text="全选",
            variable=self.distance_batch_all_var,
            command=self._toggle_distance_batch_all,
        ).grid(row=0, column=4, sticky=tk.W)
        tk.Label(box, text="已知距离 cm").grid(row=2, column=0, sticky=tk.W, pady=(4, 0))
        tk.Entry(box, textvariable=self.distance_cal_distance_var, width=10).grid(
            row=2, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=(4, 0)
        )
        tk.Label(box, text="目标帧数").grid(row=3, column=0, sticky=tk.W, pady=(4, 0))
        tk.Entry(box, textvariable=self.distance_cal_target_frames_var, width=10).grid(
            row=3, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=(4, 0)
        )
        tk.Label(box, text="最长等待秒").grid(row=4, column=0, sticky=tk.W, pady=(4, 0))
        tk.Entry(box, textvariable=self.distance_cal_max_seconds_var, width=10).grid(
            row=4, column=1, columnspan=2, sticky=tk.EW, padx=(6, 0), pady=(4, 0)
        )
        self.distance_cal_start_btn = tk.Button(box, text="开始距离标定采集", command=self.start_distance_model_calibration)
        self.distance_cal_start_btn.grid(
            row=5, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0)
        )
        self.distance_cal_stop_btn = tk.Button(box, text="停止采集", command=self.stop_distance_model_calibration)
        self.distance_cal_stop_btn.grid(
            row=6, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0)
        )
        self.distance_cal_progress = ttk.Progressbar(box, maximum=100, mode="determinate")
        self.distance_cal_progress.grid(row=7, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0))
        self.distance_cal_save_btn = tk.Button(box, text="保存本次采集", command=self.save_distance_model_calibration_batch)
        self.distance_cal_save_btn.grid(row=8, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        self.distance_cal_discard_btn = tk.Button(box, text="丢弃重采", command=self.discard_distance_model_calibration_batch)
        self.distance_cal_discard_btn.grid(row=9, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0))
        tk.Button(box, text="生成距离函数建议（不自动应用）", command=self.fit_distance_model_parameters).grid(
            row=10, column=0, columnspan=3, sticky=tk.EW, pady=(4, 0)
        )
        tk.Label(
            box,
            textvariable=self.distance_cal_status_var,
            justify=tk.LEFT,
            anchor=tk.W,
            wraplength=300,
            fg="#0f172a",
        ).grid(row=11, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0))

        table_box = tk.LabelFrame(box, text="已采集距离标定记录", padx=4, pady=4)
        table_box.grid(row=12, column=0, columnspan=3, sticky=tk.EW, pady=(8, 0))
        table_box.columnconfigure(0, weight=1)
        columns = (
            "batch_id",
            "timestamp",
            "target_anchor",
            "distance_cm",
            "valid_frames",
            "target_trimmed_mean",
            "target_median",
            "target_std",
            "quality_hint",
            "representative_rssi",
            "distribution_hint",
        )
        self.distance_cal_tree = ttk.Treeview(table_box, columns=columns, show="headings", height=7)
        headings = {
            "batch_id": "batch_id",
            "timestamp": "时间",
            "target_anchor": "信标",
            "distance_cm": "距离cm",
            "valid_frames": "帧数",
            "target_trimmed_mean": "trimmed",
            "target_median": "median",
            "target_std": "std",
            "quality_hint": "质量",
            "representative_rssi": "代表RSSI",
            "distribution_hint": "分布提示",
        }
        widths = {
            "batch_id": 150,
            "timestamp": 130,
            "target_anchor": 48,
            "distance_cm": 60,
            "valid_frames": 50,
            "target_trimmed_mean": 70,
            "target_median": 70,
            "target_std": 55,
            "quality_hint": 92,
            "representative_rssi": 70,
            "distribution_hint": 150,
        }
        for col in columns:
            self.distance_cal_tree.heading(col, text=headings[col])
            self.distance_cal_tree.column(col, width=widths[col], anchor=tk.W, stretch=False)
        ybar = ttk.Scrollbar(table_box, orient=tk.VERTICAL, command=self.distance_cal_tree.yview)
        xbar = ttk.Scrollbar(table_box, orient=tk.HORIZONTAL, command=self.distance_cal_tree.xview)
        self.distance_cal_tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self.distance_cal_tree.grid(row=0, column=0, sticky=tk.EW)
        ybar.grid(row=0, column=1, sticky=tk.NS)
        xbar.grid(row=1, column=0, sticky=tk.EW)
        tk.Button(table_box, text="管理距离标定记录", command=self.open_distance_calibration_records_manager).grid(
            row=2, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0)
        )
        tk.Button(table_box, text="删除选中批次", command=self.delete_selected_distance_calibration_batch).grid(
            row=3, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0)
        )
        tk.Button(table_box, text="查看选中批次详情", command=self.show_selected_distance_calibration_detail).grid(
            row=4, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0)
        )
        tk.Button(table_box, text="复制选中批次", command=self.copy_selected_distance_calibration_batch).grid(
            row=5, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0)
        )
        tk.Button(table_box, text="复制全部记录摘要", command=self.copy_distance_calibration_summary).grid(
            row=6, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0)
        )
        tk.Button(table_box, text="打开 CSV 所在文件夹", command=self.open_distance_calibration_folder).grid(
            row=7, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0)
        )
        aggregate_box = tk.LabelFrame(table_box, text="同距离聚合摘要", padx=4, pady=4)
        aggregate_box.grid(row=8, column=0, columnspan=2, sticky=tk.EW, pady=(8, 0))
        aggregate_box.columnconfigure(0, weight=1)
        aggregate_columns = (
            "target_anchor",
            "distance_cm",
            "batch_count",
            "total_frames",
            "old_aggregated_trimmed_mean",
            "pooled_representative_rssi",
            "pooled_dominant_bin_range",
            "pooled_dominant_bin_ratio",
            "batch_representative_spread",
            "pooled_quality_hint",
        )
        self.distance_cal_aggregate_tree = ttk.Treeview(
            aggregate_box,
            columns=aggregate_columns,
            show="headings",
            height=5,
        )
        aggregate_headings = {
            "target_anchor": "信标",
            "distance_cm": "距离cm",
            "batch_count": "批次",
            "total_frames": "总帧",
            "old_aggregated_trimmed_mean": "旧聚合",
            "pooled_representative_rssi": "raw代表",
            "pooled_dominant_bin_range": "raw主峰",
            "pooled_dominant_bin_ratio": "主峰占比",
            "batch_representative_spread": "批代表spread",
            "pooled_quality_hint": "pooled质量",
        }
        aggregate_widths = {
            "target_anchor": 48,
            "distance_cm": 60,
            "batch_count": 48,
            "total_frames": 50,
            "old_aggregated_trimmed_mean": 72,
            "pooled_representative_rssi": 72,
            "pooled_dominant_bin_range": 70,
            "pooled_dominant_bin_ratio": 70,
            "batch_representative_spread": 88,
            "pooled_quality_hint": 160,
        }
        for col in aggregate_columns:
            self.distance_cal_aggregate_tree.heading(col, text=aggregate_headings[col])
            self.distance_cal_aggregate_tree.column(col, width=aggregate_widths[col], anchor=tk.W, stretch=False)
        agg_ybar = ttk.Scrollbar(aggregate_box, orient=tk.VERTICAL, command=self.distance_cal_aggregate_tree.yview)
        agg_xbar = ttk.Scrollbar(aggregate_box, orient=tk.HORIZONTAL, command=self.distance_cal_aggregate_tree.xview)
        self.distance_cal_aggregate_tree.configure(yscrollcommand=agg_ybar.set, xscrollcommand=agg_xbar.set)
        self.distance_cal_aggregate_tree.grid(row=0, column=0, sticky=tk.EW)
        agg_ybar.grid(row=0, column=1, sticky=tk.NS)
        agg_xbar.grid(row=1, column=0, sticky=tk.EW)
        tk.Button(
            aggregate_box,
            text="复制聚合摘要",
            command=self.copy_distance_calibration_aggregate_summary,
        ).grid(row=2, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0))
        tk.Button(
            aggregate_box,
            text="查看聚合摘要详情",
            command=self.show_distance_calibration_aggregate_detail,
        ).grid(row=3, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0))
        self._set_distance_calibration_button_state()
        self.refresh_distance_calibration_table()

    def _distance_calibration_path(self):
        return Path(__file__).resolve().parent / "rssi_distance_calibration.csv"

    def _distance_calibration_raw_path(self):
        return Path(__file__).resolve().parent / "rssi_distance_calibration_raw.csv"

    def _distance_model_suggestions_path(self):
        return Path(__file__).resolve().parent / "rssi_distance_model_suggestions.json"

    @staticmethod
    def _distance_recommended_max_seconds(target_frames):
        try:
            frames = max(1, int(float(target_frames)))
        except (TypeError, ValueError):
            frames = 30
        return float(max(60, min(150, frames * 3)))

    def _set_distance_calibration_button_state(self):
        state = getattr(self, "distance_calibration_state", "idle")
        collecting = state == "collecting"
        preview = state == "preview"
        batch_state = getattr(self, "distance_batch_state", "idle")
        batch_collecting = batch_state == "collecting"
        batch_preview = batch_state == "preview"
        if hasattr(self, "distance_cal_start_btn"):
            self.distance_cal_start_btn.config(state=tk.DISABLED if collecting or batch_collecting else tk.NORMAL)
        if hasattr(self, "distance_cal_stop_btn"):
            self.distance_cal_stop_btn.config(state=tk.NORMAL if collecting or batch_collecting else tk.DISABLED)
        if hasattr(self, "distance_cal_save_btn"):
            self.distance_cal_save_btn.config(state=tk.NORMAL if preview or batch_preview else tk.DISABLED)
        if hasattr(self, "distance_cal_discard_btn"):
            self.distance_cal_discard_btn.config(state=tk.NORMAL if preview or batch_preview else tk.DISABLED)
        if hasattr(self, "distance_batch_start_btn"):
            self.distance_batch_start_btn.config(state=tk.DISABLED if collecting or batch_collecting else tk.NORMAL)
        if hasattr(self, "distance_batch_stop_btn"):
            self.distance_batch_stop_btn.config(state=tk.NORMAL if batch_collecting else tk.DISABLED)
        if hasattr(self, "distance_batch_save_btn"):
            self.distance_batch_save_btn.config(state=tk.NORMAL if batch_preview else tk.DISABLED)
        if hasattr(self, "distance_batch_discard_btn"):
            self.distance_batch_discard_btn.config(state=tk.NORMAL if batch_preview else tk.DISABLED)

    def _toggle_distance_batch_all(self):
        enabled = bool(self.distance_batch_all_var.get())
        for var in self.distance_batch_anchor_vars.values():
            var.set(enabled)

    def _sync_distance_batch_all_var(self):
        selected = self._selected_distance_batch_anchors()
        self.distance_batch_all_var.set(len(selected) == 4)

    def _selected_distance_batch_anchors(self):
        return [name for name in ("A1", "A2", "A3", "A4") if bool(self.distance_batch_anchor_vars[name].get())]

    def _distance_batch_id_for_row(self, row, index=0):
        batch_id = str(row.get("batch_id") or "").strip()
        if batch_id:
            return batch_id
        timestamp = str(row.get("timestamp") or "").strip().replace("-", "").replace(":", "").replace(" ", "_")
        anchor = str(row.get("target_anchor") or "A?").strip().upper()
        distance = str(row.get("distance_cm") or "unknown").strip().replace(".", "p")
        legacy_id = timestamp or f"{int(index):03d}"
        return f"DMC_LEGACY_{legacy_id}_{anchor}_{distance}"

    def _ensure_distance_calibration_header(self):
        path = self._distance_calibration_path()
        if not path.exists() or path.stat().st_size == 0:
            return
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                fieldnames = reader.fieldnames or []
                rows = list(reader)
            if all(field in fieldnames for field in DISTANCE_CALIBRATION_CSV_FIELDS):
                return
            backup = path.with_name(f"rssi_distance_calibration_before_schema_{time.strftime('%Y%m%d_%H%M%S')}.csv")
            backup.write_text(path.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
            with path.open("w", encoding="utf-8-sig", newline="") as fp:
                writer = csv.DictWriter(fp, fieldnames=DISTANCE_CALIBRATION_CSV_FIELDS)
                writer.writeheader()
                for idx, row in enumerate(rows, start=1):
                    patched = {field: row.get(field, "") for field in DISTANCE_CALIBRATION_CSV_FIELDS}
                    patched["batch_id"] = self._distance_batch_id_for_row(row, idx)
                    writer.writerow(patched)
        except Exception as exc:
            self._log(f"距离标定 CSV 表头兼容处理失败：{exc}")

    def _read_distance_calibration_rows(self):
        path = self._distance_calibration_path()
        if not path.exists():
            return []
        self._ensure_distance_calibration_header()
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                rows = list(reader)
        except Exception as exc:
            self._log(f"读取距离标定记录失败：{exc}")
            return []
        for idx, row in enumerate(rows, start=1):
            if not row.get("batch_id"):
                row["batch_id"] = self._distance_batch_id_for_row(row, idx)
        return rows

    def _read_distance_calibration_raw_rows(self, batch_id=None):
        path = self._distance_calibration_raw_path()
        if not path.exists():
            return []
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                rows = list(reader)
        except Exception as exc:
            self._log(f"读取距离标定原始帧失败：{exc}")
            return []
        if batch_id is None:
            return rows
        batch_id = str(batch_id)
        return [row for row in rows if str(row.get("batch_id") or "") == batch_id]

    def _append_distance_calibration_raw_rows(self, batch_id, rows):
        if not rows:
            return
        path = self._distance_calibration_raw_path()
        exists = path.exists() and path.stat().st_size > 0
        with path.open("a", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=DISTANCE_CALIBRATION_RAW_CSV_FIELDS)
            if not exists:
                writer.writeheader()
            for row in rows:
                patched = {field: row.get(field, "") for field in DISTANCE_CALIBRATION_RAW_CSV_FIELDS}
                patched["batch_id"] = batch_id
                writer.writerow(patched)

    def _delete_distance_calibration_raw_batches(self, batch_ids):
        batch_set = {str(batch_id) for batch_id in batch_ids if str(batch_id).strip()}
        raw_path = self._distance_calibration_raw_path()
        if not batch_set or not raw_path.exists():
            return 0
        rows = self._read_distance_calibration_raw_rows()
        kept = [row for row in rows if str(row.get("batch_id") or "") not in batch_set]
        deleted = len(rows) - len(kept)
        if deleted <= 0:
            return 0
        backup = raw_path.with_name(f"rssi_distance_calibration_raw_before_delete_{time.strftime('%Y%m%d_%H%M%S')}.csv")
        backup.write_text(raw_path.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
        with raw_path.open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=DISTANCE_CALIBRATION_RAW_CSV_FIELDS)
            writer.writeheader()
            for row in kept:
                writer.writerow({field: row.get(field, "") for field in DISTANCE_CALIBRATION_RAW_CSV_FIELDS})
        self._log(f"已同步删除距离标定 raw 原始帧 {deleted} 行，备份：{backup.name}")
        return deleted

    def refresh_distance_calibration_table(self):
        tree = getattr(self, "distance_cal_tree", None)
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        seen = set()
        for idx, row in enumerate(self._read_distance_calibration_rows(), start=1):
            batch_id = self._distance_batch_id_for_row(row)
            iid = batch_id if batch_id not in seen else f"{batch_id}__{idx}"
            seen.add(iid)
            values = (
                batch_id,
                row.get("timestamp", ""),
                row.get("target_anchor", ""),
                row.get("distance_cm", ""),
                row.get("valid_frames", ""),
                row.get("target_trimmed_mean", ""),
                row.get("target_median", ""),
                row.get("target_std", ""),
                row.get("quality_hint", ""),
                row.get("representative_rssi", ""),
                row.get("distribution_hint", ""),
            )
            tree.insert("", tk.END, iid=iid, values=values)
        self.refresh_distance_calibration_aggregate_table()

    def _distance_aggregate_quality_hint(self, batch_count, batch_spread, max_std):
        batch_count = int(batch_count or 0)
        spread = float(batch_spread) if batch_spread is not None else 0.0
        std = float(max_std) if max_std is not None else 0.0
        if batch_count >= 2 and spread <= 2.0:
            return "重复性好，可聚合使用"
        if batch_count >= 2 and spread <= 4.0:
            return "重复性一般，谨慎使用"
        if batch_count >= 2:
            return "重复性差，建议检查或重采"
        if std <= 2.0:
            return "单批稳定，可暂用"
        if std <= 4.0:
            return "单批一般，建议补采一批"
        return "单批波动大，建议补采一批验证"

    def _distance_calibration_aggregate_rows(self, rows=None):
        rows = self._read_distance_calibration_rows() if rows is None else rows
        groups = {}
        for row in rows:
            anchor = str(row.get("target_anchor") or "").strip().upper()
            distance = safe_float_or_none(row.get("distance_cm"))
            trimmed = safe_float_or_none(row.get("target_trimmed_mean")) or safe_float_or_none(row.get("target_mean"))
            median = safe_float_or_none(row.get("target_median"))
            std = safe_float_or_none(row.get("target_std"))
            representative = safe_float_or_none(row.get("representative_rssi")) or trimmed
            frames = int(safe_float_or_none(row.get("valid_frames")) or 0)
            if anchor not in ("A1", "A2", "A3", "A4") or distance is None or trimmed is None:
                continue
            key = (anchor, round(distance, 3))
            bucket = groups.setdefault(
                key,
                {
                    "target_anchor": anchor,
                    "distance_cm": float(distance),
                    "batch_count": 0,
                    "total_frames": 0,
                    "trimmed_values": [],
                    "median_values": [],
                    "std_values": [],
                    "representative_values": [],
                    "batch_ids": set(),
                },
            )
            batch_id = self._distance_batch_id_for_row(row)
            weight = max(1, frames)
            bucket["batch_count"] += 1
            bucket["total_frames"] += frames
            bucket["trimmed_values"].append((trimmed, weight))
            bucket["batch_ids"].add(batch_id)
            if representative is not None:
                bucket["representative_values"].append(representative)
            if median is not None:
                bucket["median_values"].append((median, weight))
            if std is not None:
                bucket["std_values"].append(std)
        raw_groups = {}
        for raw in self._read_distance_calibration_raw_rows():
            anchor = str(raw.get("target_anchor") or "").strip().upper()
            distance = safe_float_or_none(raw.get("distance_cm"))
            target_rssi = safe_float_or_none(raw.get("target_rssi"))
            if anchor not in ("A1", "A2", "A3", "A4") or distance is None or target_rssi is None:
                continue
            key = (anchor, round(distance, 3))
            raw_bucket = raw_groups.setdefault(key, {"values": [], "batch_ids": set()})
            raw_bucket["values"].append(target_rssi)
            batch_id = str(raw.get("batch_id") or "").strip()
            if batch_id:
                raw_bucket["batch_ids"].add(batch_id)
        aggregate_rows = []
        for (_anchor, _distance), bucket in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1])):
            total_weight = sum(weight for _value, weight in bucket["trimmed_values"]) or 1
            aggregated_trimmed = sum(value * weight for value, weight in bucket["trimmed_values"]) / total_weight
            if bucket["median_values"]:
                median_weight = sum(weight for _value, weight in bucket["median_values"]) or 1
                aggregated_median = sum(value * weight for value, weight in bucket["median_values"]) / median_weight
            else:
                aggregated_median = aggregated_trimmed
            std_values = bucket["std_values"]
            mean_of_std = sum(std_values) / len(std_values) if std_values else 0.0
            max_std = max(std_values) if std_values else 0.0
            trimmed_only = [value for value, _weight in bucket["trimmed_values"]]
            batch_spread = max(trimmed_only) - min(trimmed_only) if trimmed_only else 0.0
            representative_values = bucket["representative_values"]
            batch_representative_spread = (
                max(representative_values) - min(representative_values) if representative_values else 0.0
            )
            raw_bucket = raw_groups.get((_anchor, _distance), {"values": [], "batch_ids": set()})
            raw_values = raw_bucket.get("values") or []
            raw_batch_ids = raw_bucket.get("batch_ids") or set()
            if raw_values:
                pooled_stats = self._distance_distribution_stats(raw_values)
                pooled_representative = pooled_stats.get("representative_rssi")
                pooled_method = pooled_stats.get("representative_method")
                pooled_dominant_range = pooled_stats.get("dominant_bin_range", "")
                pooled_dominant_ratio = pooled_stats.get("dominant_bin_ratio", 0.0)
                pooled_weak_tail_ratio = pooled_stats.get("weak_tail_ratio", 0.0)
                pooled_strong_spike_ratio = pooled_stats.get("strong_spike_ratio", 0.0)
                pooled_iqr = pooled_stats.get("target_iqr")
                pooled_mad = pooled_stats.get("target_mad")
                pooled_hint = pooled_stats.get("distribution_hint", "")
            else:
                pooled_representative = aggregated_trimmed
                pooled_method = "old_aggregated_trimmed_mean_fallback"
                pooled_dominant_range = ""
                pooled_dominant_ratio = 0.0
                pooled_weak_tail_ratio = 0.0
                pooled_strong_spike_ratio = 0.0
                pooled_iqr = None
                pooled_mad = None
                pooled_hint = "无raw，沿用旧聚合值"
            missing_raw_batches = max(0, len(bucket["batch_ids"] - raw_batch_ids))
            raw_coverage = "完整" if raw_values and missing_raw_batches == 0 else ("部分" if raw_values else "无raw")
            quality = self._distance_aggregate_quality_hint(bucket["batch_count"], batch_spread, max_std)
            if raw_coverage == "完整":
                pooled_quality = pooled_hint
            elif raw_coverage == "部分":
                pooled_quality = f"{pooled_hint}；raw覆盖不完整，缺少{missing_raw_batches}批"
            else:
                pooled_quality = "无raw，使用旧聚合值复核"
            aggregate_rows.append(
                {
                    "target_anchor": bucket["target_anchor"],
                    "distance_cm": bucket["distance_cm"],
                    "batch_count": bucket["batch_count"],
                    "total_frames": bucket["total_frames"],
                    "old_aggregated_trimmed_mean": aggregated_trimmed,
                    "aggregated_trimmed_mean": aggregated_trimmed,
                    "aggregated_median": aggregated_median,
                    "mean_of_std": mean_of_std,
                    "max_std": max_std,
                    "batch_spread": batch_spread,
                    "batch_trimmed_spread": batch_spread,
                    "batch_representative_spread": batch_representative_spread,
                    "pooled_raw_frames": len(raw_values),
                    "pooled_raw_batch_count": len(raw_batch_ids),
                    "pooled_raw_coverage": raw_coverage,
                    "pooled_representative_rssi": pooled_representative,
                    "pooled_representative_method": pooled_method,
                    "pooled_dominant_bin_range": pooled_dominant_range,
                    "pooled_dominant_bin_ratio": pooled_dominant_ratio,
                    "pooled_weak_tail_ratio": pooled_weak_tail_ratio,
                    "pooled_strong_spike_ratio": pooled_strong_spike_ratio,
                    "pooled_iqr": pooled_iqr,
                    "pooled_mad": pooled_mad,
                    "pooled_quality_hint": pooled_quality,
                    "quality_hint": quality,
                }
            )
        return aggregate_rows

    def refresh_distance_calibration_aggregate_table(self):
        tree = getattr(self, "distance_cal_aggregate_tree", None)
        if tree is None:
            return
        for item in tree.get_children():
            tree.delete(item)
        for idx, row in enumerate(self._distance_calibration_aggregate_rows(), start=1):
            values = (
                row["target_anchor"],
                self._format_stat(row["distance_cm"]),
                row["batch_count"],
                row["total_frames"],
                self._format_stat(row["old_aggregated_trimmed_mean"]),
                self._format_stat(row.get("pooled_representative_rssi")),
                row.get("pooled_dominant_bin_range", ""),
                self._format_stat(row.get("pooled_dominant_bin_ratio")),
                self._format_stat(row.get("batch_representative_spread")),
                row.get("pooled_quality_hint", ""),
            )
            tree.insert("", tk.END, iid=f"{row['target_anchor']}_{row['distance_cm']}_{idx}", values=values)

    def delete_selected_distance_calibration_batch(self):
        tree = getattr(self, "distance_cal_tree", None)
        if tree is None:
            return
        selected = list(tree.selection())
        if not selected:
            messagebox.showinfo("删除距离标定记录", "请先在表格中选中一条记录。")
            return
        batch_id = str(tree.item(selected[0], "values")[0])
        if not messagebox.askyesno(
            "删除距离标定记录",
            f"只删除当前选中的距离模型标定批次：\n{batch_id}\n\n不会影响 calibration_samples.csv，删除前会自动备份。是否继续？",
            default=messagebox.NO,
        ):
            return
        self._delete_distance_calibration_batches([batch_id])

    def _delete_distance_calibration_batches(self, batch_ids):
        batch_set = {str(batch_id) for batch_id in batch_ids if str(batch_id).strip()}
        if not batch_set:
            return False
        path = self._distance_calibration_path()
        rows = self._read_distance_calibration_rows()
        kept = [row for row in rows if self._distance_batch_id_for_row(row) not in batch_set]
        if len(kept) == len(rows):
            messagebox.showwarning("删除距离标定记录", "没有找到选中的 batch_id。")
            return False
        backup = path.with_name(f"rssi_distance_calibration_before_delete_{time.strftime('%Y%m%d_%H%M%S')}.csv")
        backup.write_text(path.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
        with path.open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=DISTANCE_CALIBRATION_CSV_FIELDS)
            writer.writeheader()
            for row in kept:
                writer.writerow({field: row.get(field, "") for field in DISTANCE_CALIBRATION_CSV_FIELDS})
        self.refresh_distance_calibration_table()
        self.refresh_distance_calibration_aggregate_table()
        self._delete_distance_calibration_raw_batches(batch_set)
        self._log(f"已删除距离标定批次 {len(rows) - len(kept)} 个，备份：{backup.name}")
        return True

    def _selected_distance_calibration_row(self):
        tree = getattr(self, "distance_cal_tree", None)
        if tree is None:
            return None, None
        selected = list(tree.selection())
        if not selected:
            return None, None
        batch_id = str(tree.item(selected[0], "values")[0])
        for row in self._read_distance_calibration_rows():
            if self._distance_batch_id_for_row(row) == batch_id:
                return batch_id, row
        return batch_id, None

    def _distance_calibration_detail_text(self, row):
        if not row:
            return "未找到选中的距离标定记录。"
        lines = ["【RSSI 距离函数标定记录】"]
        fields = [
            "batch_id",
            "batch_group_id",
            "timestamp",
            "target_anchor",
            "distance_cm",
            "valid_frames",
            "target_mean",
            "target_median",
            "target_trimmed_mean",
            "target_std",
            "target_min",
            "target_max",
            "quality_hint",
        ]
        for field in fields:
            lines.append(f"{field}: {row.get(field, '')}")
        dist = self._distance_distribution_for_row(row)
        distribution_fields = [
            "target_p10",
            "target_p25",
            "target_p75",
            "target_p90",
            "target_iqr",
            "target_mad",
            "weak_tail_count",
            "weak_tail_ratio",
            "strong_spike_count",
            "strong_spike_ratio",
            "dominant_bin_range",
            "dominant_bin_count",
            "dominant_bin_ratio",
            "representative_rssi",
            "representative_method",
            "distribution_hint",
        ]
        for field in distribution_fields:
            lines.append(f"{field}: {dist.get(field, row.get(field, ''))}")
        for anchor in ("a1", "a2", "a3", "a4"):
            parts = [
                f"{anchor}_mean={row.get(f'{anchor}_mean', '')}",
                f"{anchor}_median={row.get(f'{anchor}_median', '')}",
                f"{anchor}_std={row.get(f'{anchor}_std', '')}",
                f"{anchor}_min={row.get(f'{anchor}_min', '')}",
                f"{anchor}_max={row.get(f'{anchor}_max', '')}",
                f"{anchor}_count={row.get(f'{anchor}_count', '')}",
            ]
            lines.append(", ".join(parts))
        lines.append("请帮我判断这批数据是否适合参与 RSSI→距离函数拟合。")
        return "\n".join(lines)

    def _distance_calibration_raw_text(self, row):
        if not row:
            return "该批次无逐帧原始记录。"
        batch_id = self._distance_batch_id_for_row(row)
        raw_rows = self._read_distance_calibration_raw_rows(batch_id)
        dist = self._distance_distribution_for_row(row)
        if not raw_rows:
            return "该批次无逐帧原始记录，可能是旧版本采集。"
        sequence = [str(raw.get("target_rssi") or "") for raw in raw_rows if str(raw.get("target_rssi") or "").strip()]
        lines = [
            "【RSSI 距离函数原始帧】",
            f"batch_id: {batch_id}",
            f"target_anchor: {row.get('target_anchor', '')}",
            f"distance_cm: {row.get('distance_cm', '')}",
            f"valid_frames: {row.get('valid_frames', '')}",
            f"representative_rssi: {dist.get('representative_rssi', '')}",
            f"representative_method: {dist.get('representative_method', '')}",
            f"distribution_hint: {dist.get('distribution_hint', '')}",
            "target_rssi_sequence:",
            ", ".join(sequence) if sequence else "-",
            "",
            "frame_index,target_rssi,a1_rssi,a2_rssi,a3_rssi,a4_rssi",
        ]
        for raw in raw_rows:
            lines.append(
                "{frame_index},{target_rssi},{a1_rssi},{a2_rssi},{a3_rssi},{a4_rssi}".format(
                    frame_index=raw.get("frame_index", ""),
                    target_rssi=raw.get("target_rssi", ""),
                    a1_rssi=raw.get("a1_rssi", ""),
                    a2_rssi=raw.get("a2_rssi", ""),
                    a3_rssi=raw.get("a3_rssi", ""),
                    a4_rssi=raw.get("a4_rssi", ""),
                )
            )
        lines.append("请帮我判断这批数据是偶发异常、双峰分布，还是整体漂移。")
        return "\n".join(lines)

    def _distance_distribution_for_row(self, row):
        if not row:
            return {}
        values = {}
        for field in (
            "target_p10",
            "target_p25",
            "target_p75",
            "target_p90",
            "target_iqr",
            "target_mad",
            "weak_tail_count",
            "weak_tail_ratio",
            "strong_spike_count",
            "strong_spike_ratio",
            "dominant_bin_count",
            "dominant_bin_ratio",
            "representative_rssi",
        ):
            value = safe_float_or_none(row.get(field))
            if value is not None:
                values[field] = self._format_stat(value, 3 if "ratio" in field else 2)
        for field in ("dominant_bin_range", "representative_method", "distribution_hint"):
            if row.get(field):
                values[field] = row.get(field)
        if values.get("representative_rssi") and values.get("distribution_hint"):
            return values
        batch_id = self._distance_batch_id_for_row(row)
        raw_rows = self._read_distance_calibration_raw_rows(batch_id)
        target_values = [safe_float_or_none(raw.get("target_rssi")) for raw in raw_rows]
        stats = self._series_stats([value for value in target_values if value is not None])
        dist = self._distance_distribution_stats([value for value in target_values if value is not None], stats)
        formatted = {}
        for key, value in dist.items():
            if isinstance(value, (int, float)) and key not in ("weak_tail_count", "strong_spike_count", "dominant_bin_count"):
                formatted[key] = self._format_stat(value, 3 if "ratio" in key else 2)
            else:
                formatted[key] = value
        return formatted

    def _copy_text_to_clipboard(self, text, success_message):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
            if hasattr(self, "distance_cal_status_var"):
                self.distance_cal_status_var.set(success_message)
            self._log(success_message)
        except Exception as exc:
            self._log(f"复制失败：{exc}")
            messagebox.showerror("复制失败", str(exc))

    def _show_distance_calibration_detail_window(self, row):
        batch_id = self._distance_batch_id_for_row(row)
        text = self._distance_calibration_detail_text(row)
        raw_text = self._distance_calibration_raw_text(row)
        win = tk.Toplevel(self.root)
        win.title(f"距离标定详情 - {batch_id}")
        win.geometry("720x680")
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
        win.rowconfigure(1, weight=1)
        detail = scrolledtext.ScrolledText(win, wrap=tk.WORD, padx=8, pady=8)
        detail.grid(row=0, column=0, sticky=tk.NSEW, padx=8, pady=(8, 4))
        detail.insert(tk.END, text)
        detail.configure(state=tk.DISABLED)
        raw_box = tk.LabelFrame(win, text="原始帧列表", padx=4, pady=4)
        raw_box.grid(row=1, column=0, sticky=tk.NSEW, padx=8, pady=(4, 8))
        raw_box.columnconfigure(0, weight=1)
        raw_box.rowconfigure(0, weight=1)
        raw_detail = scrolledtext.ScrolledText(raw_box, wrap=tk.NONE, padx=8, pady=8, height=10)
        raw_detail.grid(row=0, column=0, sticky=tk.NSEW)
        raw_detail.insert(tk.END, raw_text)
        raw_detail.configure(state=tk.DISABLED)
        btns = tk.Frame(win)
        btns.grid(row=2, column=0, sticky=tk.EW, padx=8, pady=(0, 8))
        btns.columnconfigure(0, weight=1)
        btns.columnconfigure(1, weight=1)
        tk.Button(
            btns,
            text="复制本批次",
            command=lambda: self._copy_text_to_clipboard(text, "选中批次已复制到剪贴板。"),
        ).grid(row=0, column=0, sticky=tk.EW, padx=(0, 6))
        tk.Button(
            btns,
            text="复制本批原始帧",
            command=lambda: self._copy_text_to_clipboard(raw_text, "本批原始帧已复制到剪贴板。"),
        ).grid(row=0, column=1, sticky=tk.EW, padx=(0, 6))
        tk.Button(btns, text="关闭", command=win.destroy).grid(row=0, column=2, sticky=tk.E)

    def show_selected_distance_calibration_detail(self):
        batch_id, row = self._selected_distance_calibration_row()
        if not batch_id:
            messagebox.showinfo("距离标定详情", "请先在表格中选中一条记录。")
            return
        if row is None:
            messagebox.showwarning("距离标定详情", f"没有找到选中的 batch_id：{batch_id}")
            return
        self._show_distance_calibration_detail_window(row)

    def copy_selected_distance_calibration_batch(self):
        batch_id, row = self._selected_distance_calibration_row()
        if not batch_id:
            messagebox.showinfo("复制距离标定记录", "请先在表格中选中一条记录。")
            return
        if row is None:
            messagebox.showwarning("复制距离标定记录", f"没有找到选中的 batch_id：{batch_id}")
            return
        text = self._distance_calibration_detail_text(row)
        self._copy_text_to_clipboard(text, "选中批次已复制到剪贴板。")

    def copy_distance_calibration_summary(self):
        rows = self._read_distance_calibration_rows()
        if not rows:
            messagebox.showinfo("复制距离标定摘要", "当前还没有 rssi_distance_calibration.csv 记录。")
            return
        grouped = {name: [] for name in ("A1", "A2", "A3", "A4")}
        for row in rows:
            anchor = str(row.get("target_anchor") or "").strip().upper()
            if anchor not in grouped:
                continue
            distance = row.get("distance_cm", "")
            trimmed = row.get("target_trimmed_mean", "") or row.get("target_mean", "")
            std = row.get("target_std", "")
            count = row.get("valid_frames", "")
            quality = row.get("quality_hint", "")
            grouped[anchor].append(f"{distance}cm={trimmed}(std={std},n={count},quality={quality})")
        lines = [
            "【RSSI 距离函数标定摘要】",
            f"source_csv: {self._distance_calibration_path()}",
        ]
        for anchor in ("A1", "A2", "A3", "A4"):
            lines.append(f"{anchor}: {', '.join(grouped[anchor]) if grouped[anchor] else '暂无记录'}")
        lines.append("请帮我判断这些记录是否足够拟合每个信标的 RSSI→距离函数，以及哪些距离点建议重采。")
        self._copy_text_to_clipboard("\n".join(lines), "已复制全部距离标定摘要。")

    def copy_distance_calibration_aggregate_summary(self):
        aggregate_rows = self._distance_calibration_aggregate_rows()
        if not aggregate_rows:
            messagebox.showinfo("复制聚合摘要", "当前还没有可聚合的距离标定记录。")
            return
        grouped = {name: [] for name in ("A1", "A2", "A3", "A4")}
        for row in aggregate_rows:
            anchor = row["target_anchor"]
            grouped.setdefault(anchor, []).append(
                (
                    row["distance_cm"],
                    "  {distance}cm: old_value={old_value}, pooled_value={pooled_value}, "
                    "batches={batches}, frames={frames}, raw_frames={raw_frames}, "
                    "dominant_bin={dominant_bin}, dominant_ratio={dominant_ratio}, "
                    "weak_tail={weak_tail}, representative_spread={rep_spread}, quality={quality}".format(
                        distance=self._format_stat(row["distance_cm"]),
                        old_value=self._format_stat(row.get("old_aggregated_trimmed_mean")),
                        pooled_value=self._format_stat(row.get("pooled_representative_rssi")),
                        batches=row["batch_count"],
                        frames=row["total_frames"],
                        raw_frames=row.get("pooled_raw_frames", 0),
                        dominant_bin=row.get("pooled_dominant_bin_range", "-") or "-",
                        dominant_ratio=self._format_stat(row.get("pooled_dominant_bin_ratio")),
                        weak_tail=self._format_stat(row.get("pooled_weak_tail_ratio")),
                        rep_spread=self._format_stat(row.get("batch_representative_spread")),
                        quality=row.get("pooled_quality_hint", row.get("quality_hint", "")),
                    ),
                )
            )
        lines = [
            "【RSSI 距离函数聚合摘要】",
            f"source_csv: {self._distance_calibration_path()}",
            f"raw_csv: {self._distance_calibration_raw_path()}",
            "说明：old_value=旧按批次加权 trimmed_mean；pooled_value=合并 raw 原始帧后的代表 RSSI。",
        ]
        for anchor in ("A1", "A2", "A3", "A4"):
            lines.append(f"{anchor}:")
            items = sorted(grouped.get(anchor, []), key=lambda item: item[0])
            if not items:
                lines.append("  暂无记录")
            else:
                lines.extend(text for _distance, text in items)
        lines.append("请帮我判断 pooled_value 是否比 old_value 更适合后续拟合 RSSI→距离函数。")
        self._copy_text_to_clipboard("\n".join(lines), "聚合摘要已复制到剪贴板。")

    def _distance_calibration_aggregate_detail_text(self):
        rows = self._distance_calibration_aggregate_rows()
        if not rows:
            return "当前还没有可聚合的距离标定记录。"
        lines = [
            "【RSSI 距离函数聚合详情】",
            f"source_csv: {self._distance_calibration_path()}",
            f"raw_csv: {self._distance_calibration_raw_path()}",
            "说明：old_aggregated_trimmed_mean 是旧按批次加权值；pooled_representative_rssi 是合并 raw 原始帧后的代表值。",
            "",
        ]
        for row in rows:
            lines.extend(
                [
                    f"{row.get('target_anchor')} {self._format_stat(row.get('distance_cm'))}cm",
                    f"  batch_count: {row.get('batch_count')}",
                    f"  total_frames: {row.get('total_frames')}",
                    f"  old_aggregated_trimmed_mean: {self._format_stat(row.get('old_aggregated_trimmed_mean'))}",
                    f"  pooled_representative_rssi: {self._format_stat(row.get('pooled_representative_rssi'))}",
                    f"  pooled_representative_method: {row.get('pooled_representative_method', '')}",
                    f"  pooled_dominant_bin_range: {row.get('pooled_dominant_bin_range', '')}",
                    f"  pooled_dominant_bin_ratio: {self._format_stat(row.get('pooled_dominant_bin_ratio'))}",
                    f"  pooled_weak_tail_ratio: {self._format_stat(row.get('pooled_weak_tail_ratio'))}",
                    f"  pooled_strong_spike_ratio: {self._format_stat(row.get('pooled_strong_spike_ratio'))}",
                    f"  pooled_iqr: {self._format_stat(row.get('pooled_iqr'))}",
                    f"  pooled_mad: {self._format_stat(row.get('pooled_mad'))}",
                    f"  batch_representative_spread: {self._format_stat(row.get('batch_representative_spread'))}",
                    f"  batch_trimmed_spread: {self._format_stat(row.get('batch_trimmed_spread'))}",
                    f"  pooled_raw_frames: {row.get('pooled_raw_frames', 0)}",
                    f"  pooled_raw_batch_count: {row.get('pooled_raw_batch_count', 0)}",
                    f"  pooled_raw_coverage: {row.get('pooled_raw_coverage', '')}",
                    f"  pooled_quality_hint: {row.get('pooled_quality_hint', '')}",
                    "",
                ]
            )
        return "\n".join(lines)

    def show_distance_calibration_aggregate_detail(self):
        text = self._distance_calibration_aggregate_detail_text()
        win = tk.Toplevel(self.root)
        win.title("同距离聚合摘要详情")
        win.geometry("760x560")
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
        detail = scrolledtext.ScrolledText(win, wrap=tk.NONE, padx=8, pady=8)
        detail.grid(row=0, column=0, sticky=tk.NSEW, padx=8, pady=8)
        detail.insert(tk.END, text)
        detail.configure(state=tk.DISABLED)
        buttons = tk.Frame(win)
        buttons.grid(row=1, column=0, sticky=tk.EW, padx=8, pady=(0, 8))
        buttons.columnconfigure(0, weight=1)
        tk.Button(
            buttons,
            text="复制聚合详情",
            command=lambda: self._copy_text_to_clipboard(text, "已复制聚合详情，已复制到剪贴板。"),
        ).grid(row=0, column=0, sticky=tk.W)
        tk.Button(buttons, text="关闭", command=win.destroy).grid(row=0, column=1, sticky=tk.E)

    def open_distance_calibration_folder(self):
        path = self._distance_calibration_path()
        try:
            os.startfile(str(path.parent))
            if hasattr(self, "distance_cal_status_var"):
                self.distance_cal_status_var.set(f"已打开文件夹：{path.parent}\n文件名：{path.name}")
            self._log(f"已打开距离标定 CSV 所在文件夹：{path.parent}")
        except Exception as exc:
            self._log(f"打开文件夹失败：{exc}")
            messagebox.showerror("打开文件夹失败", str(exc))

    def _distance_manager_quality_match(self, row, quality_filter):
        choice = str(quality_filter or "全部")
        if choice == "全部":
            return True
        hint = str(row.get("quality_hint") or "")
        if choice == "稳定":
            return hint == "稳定"
        if choice == "一般":
            return hint == "一般"
        if choice == "波动较大":
            return "波动较大" in hint
        known = ("稳定", "一般", "波动较大")
        return not any(item in hint for item in known)

    def _distance_manager_filtered_rows(self, anchor_filter=None, distance_filter=None, quality_filter=None):
        anchor_filter = str(anchor_filter or "全部")
        distance_filter = str(distance_filter or "全部")
        rows = []
        for row in self._read_distance_calibration_rows():
            anchor = str(row.get("target_anchor") or "").strip().upper()
            distance = str(row.get("distance_cm") or "").strip()
            if anchor_filter != "全部" and anchor != anchor_filter:
                continue
            if distance_filter != "全部" and distance != distance_filter:
                continue
            if not self._distance_manager_quality_match(row, quality_filter or "全部"):
                continue
            rows.append(row)
        return rows

    def open_distance_calibration_records_manager(self):
        win = tk.Toplevel(self.root)
        win.title("管理距离标定记录")
        win.geometry("1120x720")
        win.columnconfigure(0, weight=1)
        win.rowconfigure(1, weight=1)

        filter_box = tk.LabelFrame(win, text="筛选", padx=8, pady=8)
        filter_box.grid(row=0, column=0, sticky=tk.EW, padx=10, pady=(10, 6))
        filter_box.columnconfigure(7, weight=1)

        anchor_var = tk.StringVar(value="全部")
        distance_var = tk.StringVar(value="全部")
        quality_var = tk.StringVar(value="全部")
        status_var = tk.StringVar(value="距离标定记录：等待刷新")

        tk.Label(filter_box, text="信标").grid(row=0, column=0, sticky=tk.W)
        anchor_box = ttk.Combobox(filter_box, textvariable=anchor_var, values=("全部", "A1", "A2", "A3", "A4"), state="readonly", width=8)
        anchor_box.grid(row=0, column=1, sticky=tk.W, padx=(4, 12))
        tk.Label(filter_box, text="距离").grid(row=0, column=2, sticky=tk.W)
        distance_box = ttk.Combobox(filter_box, textvariable=distance_var, values=("全部",), state="readonly", width=12)
        distance_box.grid(row=0, column=3, sticky=tk.W, padx=(4, 12))
        tk.Label(filter_box, text="质量").grid(row=0, column=4, sticky=tk.W)
        quality_box = ttk.Combobox(
            filter_box,
            textvariable=quality_var,
            values=("全部", "稳定", "一般", "波动较大", "其他"),
            state="readonly",
            width=12,
        )
        quality_box.grid(row=0, column=5, sticky=tk.W, padx=(4, 12))

        table_box = tk.Frame(win)
        table_box.grid(row=1, column=0, sticky=tk.NSEW, padx=10, pady=6)
        table_box.columnconfigure(0, weight=1)
        table_box.rowconfigure(0, weight=1)
        columns = (
            "batch_id",
            "timestamp",
            "target_anchor",
            "distance_cm",
            "valid_frames",
            "target_trimmed_mean",
            "target_median",
            "target_std",
            "target_min",
            "target_max",
            "quality_hint",
            "representative_rssi",
            "distribution_hint",
        )
        tree = ttk.Treeview(table_box, columns=columns, show="headings", height=18, selectmode="extended")
        headings = {
            "batch_id": "batch_id",
            "timestamp": "timestamp",
            "target_anchor": "target_anchor",
            "distance_cm": "distance_cm",
            "valid_frames": "valid_frames",
            "target_trimmed_mean": "trimmed_mean",
            "target_median": "median",
            "target_std": "std",
            "target_min": "min",
            "target_max": "max",
            "quality_hint": "quality_hint",
            "representative_rssi": "representative",
            "distribution_hint": "distribution_hint",
        }
        widths = {
            "batch_id": 190,
            "timestamp": 145,
            "target_anchor": 92,
            "distance_cm": 90,
            "valid_frames": 85,
            "target_trimmed_mean": 110,
            "target_median": 90,
            "target_std": 75,
            "target_min": 70,
            "target_max": 70,
            "quality_hint": 160,
            "representative_rssi": 100,
            "distribution_hint": 180,
        }
        for col in columns:
            tree.heading(col, text=headings[col])
            tree.column(col, width=widths[col], anchor=tk.W, stretch=False)
        ybar = ttk.Scrollbar(table_box, orient=tk.VERTICAL, command=tree.yview)
        xbar = ttk.Scrollbar(table_box, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        tree.grid(row=0, column=0, sticky=tk.NSEW)
        ybar.grid(row=0, column=1, sticky=tk.NS)
        xbar.grid(row=1, column=0, sticky=tk.EW)

        def selected_rows():
            selected = list(tree.selection())
            rows_by_batch = {self._distance_batch_id_for_row(row): row for row in self._read_distance_calibration_rows()}
            result = []
            for item in selected:
                values = tree.item(item, "values")
                if values:
                    row = rows_by_batch.get(str(values[0]))
                    if row:
                        result.append(row)
            return result

        def populate():
            all_rows = self._read_distance_calibration_rows()
            distances = sorted({str(row.get("distance_cm") or "").strip() for row in all_rows if str(row.get("distance_cm") or "").strip()}, key=lambda item: safe_float_or_none(item) if safe_float_or_none(item) is not None else 1e9)
            distance_box["values"] = tuple(["全部"] + distances)
            if distance_var.get() not in distance_box["values"]:
                distance_var.set("全部")
            for item in tree.get_children():
                tree.delete(item)
            filtered = self._distance_manager_filtered_rows(anchor_var.get(), distance_var.get(), quality_var.get())
            seen = set()
            for idx, row in enumerate(filtered, start=1):
                batch_id = self._distance_batch_id_for_row(row, idx)
                iid = batch_id if batch_id not in seen else f"{batch_id}__{idx}"
                seen.add(iid)
                values = (
                    batch_id,
                    row.get("timestamp", ""),
                    row.get("target_anchor", ""),
                    row.get("distance_cm", ""),
                    row.get("valid_frames", ""),
                    row.get("target_trimmed_mean", ""),
                    row.get("target_median", ""),
                    row.get("target_std", ""),
                    row.get("target_min", ""),
                    row.get("target_max", ""),
                    row.get("quality_hint", ""),
                    row.get("representative_rssi", ""),
                    row.get("distribution_hint", ""),
                )
                tree.insert("", tk.END, iid=iid, values=values)
            status_var.set(f"当前显示 {len(filtered)} / {len(all_rows)} 条；CSV：{self._distance_calibration_path()}")

        def show_detail():
            rows = selected_rows()
            if not rows:
                messagebox.showinfo("距离标定详情", "请先选中一条记录。")
                return
            self._show_distance_calibration_detail_window(rows[0])

        def copy_selected():
            rows = selected_rows()
            if not rows:
                messagebox.showinfo("复制距离标定记录", "请先选中一条或多条记录。")
                return
            text = "\n\n".join(self._distance_calibration_detail_text(row) for row in rows)
            self._copy_text_to_clipboard(text, f"{len(rows)} 个批次已复制到剪贴板。")
            status_var.set(f"{len(rows)} 个批次已复制到剪贴板。")

        def delete_selected():
            rows = selected_rows()
            if not rows:
                messagebox.showinfo("批量删除距离标定记录", "请先选中一条或多条记录。")
                return
            batch_ids = [self._distance_batch_id_for_row(row) for row in rows]
            if not messagebox.askyesno(
                "批量删除距离标定记录",
                f"将删除选中的 {len(batch_ids)} 个距离标定 batch。\n删除前会自动备份，且不会影响 calibration_samples.csv。\n\n是否继续？",
                default=messagebox.NO,
            ):
                return
            if self._delete_distance_calibration_batches(batch_ids):
                populate()
                status_var.set(f"已删除 {len(batch_ids)} 个 batch，并已刷新表格。")

        def select_all_filtered():
            for item in tree.get_children():
                tree.selection_add(item)
            status_var.set(f"已选中当前筛选结果 {len(tree.get_children())} 条。")

        def clear_selection():
            tree.selection_remove(tree.selection())
            status_var.set("已取消选择。")

        tk.Button(filter_box, text="刷新", command=populate).grid(row=0, column=6, sticky=tk.W)
        for combo in (anchor_box, distance_box, quality_box):
            combo.bind("<<ComboboxSelected>>", lambda _event: populate())

        button_box = tk.Frame(win)
        button_box.grid(row=2, column=0, sticky=tk.EW, padx=10, pady=6)
        for idx in range(5):
            button_box.columnconfigure(idx, weight=1)
        tk.Button(button_box, text="查看选中批次详情", command=show_detail).grid(row=0, column=0, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="复制选中批次", command=copy_selected).grid(row=0, column=1, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="复制全部记录摘要", command=self.copy_distance_calibration_summary).grid(row=0, column=2, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="复制聚合摘要", command=self.copy_distance_calibration_aggregate_summary).grid(row=0, column=3, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="批量删除选中批次", command=delete_selected).grid(row=0, column=4, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="全选当前筛选结果", command=select_all_filtered).grid(row=1, column=0, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="取消选择", command=clear_selection).grid(row=1, column=1, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="打开 CSV 所在文件夹", command=self.open_distance_calibration_folder).grid(row=1, column=2, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="查看聚合摘要详情", command=self.show_distance_calibration_aggregate_detail).grid(row=1, column=3, sticky=tk.EW, padx=2, pady=2)
        tk.Button(button_box, text="关闭", command=win.destroy).grid(row=1, column=4, sticky=tk.EW, padx=2, pady=2)

        status = tk.Label(win, textvariable=status_var, anchor=tk.W, justify=tk.LEFT, fg="#475569")
        status.grid(row=3, column=0, sticky=tk.EW, padx=10, pady=(0, 10))
        tree.bind("<Double-1>", lambda _event: show_detail())
        populate()

    @staticmethod
    def _series_stats(values):
        clean = [float(value) for value in values if value is not None and math.isfinite(float(value))]
        if not clean:
            return {"count": 0, "mean": None, "median": None, "trimmed_mean": None, "std": None, "min": None, "max": None}
        ordered = sorted(clean)
        count = len(ordered)
        mean_value = sum(ordered) / count
        if count % 2:
            median = ordered[count // 2]
        else:
            median = (ordered[count // 2 - 1] + ordered[count // 2]) / 2.0
        trim = int(count * 0.1)
        trimmed = ordered[trim : count - trim] if count - trim > trim else ordered
        trimmed_mean = sum(trimmed) / len(trimmed)
        variance = sum((value - mean_value) ** 2 for value in ordered) / count
        return {
            "count": count,
            "mean": mean_value,
            "median": median,
            "trimmed_mean": trimmed_mean,
            "std": math.sqrt(variance),
            "min": ordered[0],
            "max": ordered[-1],
        }

    @staticmethod
    def _percentile(sorted_values, percent):
        if not sorted_values:
            return None
        if len(sorted_values) == 1:
            return sorted_values[0]
        pos = (len(sorted_values) - 1) * float(percent) / 100.0
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        if lo == hi:
            return sorted_values[lo]
        weight = pos - lo
        return sorted_values[lo] * (1.0 - weight) + sorted_values[hi] * weight

    def _distance_distribution_stats(self, values, fallback_stats=None):
        clean = sorted(float(value) for value in values if value is not None and math.isfinite(float(value)))
        fallback_stats = fallback_stats or self._series_stats(clean)
        count = len(clean)
        empty = {
            "target_p10": None,
            "target_p25": None,
            "target_p75": None,
            "target_p90": None,
            "target_iqr": None,
            "target_mad": None,
            "weak_tail_count": 0,
            "weak_tail_ratio": 0.0,
            "strong_spike_count": 0,
            "strong_spike_ratio": 0.0,
            "dominant_bin_range": "",
            "dominant_bin_count": 0,
            "dominant_bin_ratio": 0.0,
            "representative_rssi": fallback_stats.get("trimmed_mean"),
            "representative_method": "trimmed_mean_fallback",
            "distribution_hint": "样本不足",
        }
        if count == 0:
            return empty
        median = fallback_stats.get("median")
        p10 = self._percentile(clean, 10)
        p25 = self._percentile(clean, 25)
        p75 = self._percentile(clean, 75)
        p90 = self._percentile(clean, 90)
        iqr = (p75 - p25) if p75 is not None and p25 is not None else None
        deviations = sorted(abs(value - median) for value in clean) if median is not None else []
        mad = self._percentile(deviations, 50) if deviations else None
        weak_tail = [value for value in clean if median is not None and value <= median - 6.0]
        strong_spike = [value for value in clean if median is not None and value >= median + 6.0]
        bins = {}
        for value in clean:
            start = int(math.floor(value / 2.0) * 2)
            bins.setdefault(start, []).append(value)
        sorted_bins = sorted(bins.items(), key=lambda item: len(item[1]), reverse=True)
        dominant_start, dominant_values = sorted_bins[0]
        dominant_ratio = len(dominant_values) / count
        second_ratio = len(sorted_bins[1][1]) / count if len(sorted_bins) > 1 else 0.0
        dominant_range = f"{dominant_start}~{dominant_start + 2}"
        weak_tail_ratio = len(weak_tail) / count
        strong_spike_ratio = len(strong_spike) / count
        representative = fallback_stats.get("trimmed_mean")
        method = "trimmed_mean_fallback"
        if dominant_ratio >= 0.5:
            representative = self._series_stats(dominant_values).get("median")
            method = "dominant_bin"
        elif weak_tail_ratio >= 0.2:
            stable = [value for value in clean if median is None or value > median - 6.0]
            if stable:
                representative = self._series_stats(stable).get("mean")
                method = "weak_tail_filtered"
        if count < 10:
            hint = "样本不足"
        elif dominant_ratio >= 0.5 and weak_tail_ratio >= 0.15:
            hint = "主峰明显，但存在弱信号尾巴"
        elif dominant_ratio >= 0.5:
            hint = "主峰明显"
        elif strong_spike_ratio >= 0.15:
            hint = "存在强信号尖峰，谨慎使用"
        elif second_ratio >= 0.25 and dominant_ratio < 0.45:
            hint = "疑似双峰，建议检查环境反射或重采"
        elif iqr is not None and iqr > 6.0:
            hint = "分布较散，建议补采"
        else:
            hint = "分布较散，建议补采"
        return {
            "target_p10": p10,
            "target_p25": p25,
            "target_p75": p75,
            "target_p90": p90,
            "target_iqr": iqr,
            "target_mad": mad,
            "weak_tail_count": len(weak_tail),
            "weak_tail_ratio": weak_tail_ratio,
            "strong_spike_count": len(strong_spike),
            "strong_spike_ratio": strong_spike_ratio,
            "dominant_bin_range": dominant_range,
            "dominant_bin_count": len(dominant_values),
            "dominant_bin_ratio": dominant_ratio,
            "representative_rssi": representative,
            "representative_method": method,
            "distribution_hint": hint,
        }

    @staticmethod
    def _format_stat(value, digits=2):
        if value is None:
            return ""
        try:
            number = float(value)
        except (TypeError, ValueError):
            return ""
        if not math.isfinite(number):
            return ""
        return f"{number:.{digits}f}"

    @staticmethod
    def _distance_quality_hint(stats):
        count = int(stats.get("count") or 0)
        std = stats.get("std")
        if count <= 0:
            return "无有效数据"
        if std is None:
            return "样本不足"
        if std <= 2.0:
            return "稳定"
        if std <= 4.0:
            return "一般"
        return "波动较大，建议重采"

    def _update_distance_model_calibration_status(self, prefix=None):
        if not hasattr(self, "distance_cal_status_var"):
            return
        target = self.distance_calibration_target_anchor
        values = self.distance_calibration_anchor_values.get(target, [])
        target_stats = self._series_stats(values)
        quality = self._distance_quality_hint(target_stats)
        progress = 0.0
        if self.distance_calibration_target_frames > 0:
            progress = min(100.0, float(target_stats["count"]) * 100.0 / float(self.distance_calibration_target_frames))
        if hasattr(self, "distance_cal_progress"):
            self.distance_cal_progress["value"] = progress
        raw_parts = []
        for name in ("A1", "A2", "A3", "A4"):
            value = self.distance_calibration_last_values.get(name)
            raw_parts.append(f"{name}={self._format_stat(value, 0) if value is not None else '-'}")
        elapsed = max(0.0, time.time() - self.distance_calibration_started_at) if self.distance_calibration_started_at else 0.0
        state_label = {
            "idle": "未开始",
            "collecting": "采集中",
            "preview": "已完成，待保存/丢弃",
            "saved": "已保存",
            "discarded": "已丢弃",
            "failed": "失败",
        }.get(getattr(self, "distance_calibration_state", "idle"), "未开始")
        lines = [
            prefix or f"当前状态：{state_label}",
            f"当前目标信标：{target}；已知距离：{self.distance_calibration_distance_cm:.1f} cm",
            f"进度：有效帧数 {target_stats['count']} / {self.distance_calibration_target_frames}；RSSI4 帧 {self.distance_calibration_total_rssi4_frames}",
            f"最新 RSSI4：{', '.join(raw_parts)}",
            f"目标信标当前 RSSI：{self._format_stat(self.distance_calibration_last_values.get(target), 0) or '-'}",
            (
                "统计：mean={mean}, median={median}, trimmed={trimmed}, std={std}, min={minv}, max={maxv}".format(
                    mean=self._format_stat(target_stats["mean"]),
                    median=self._format_stat(target_stats["median"]),
                    trimmed=self._format_stat(target_stats["trimmed_mean"]),
                    std=self._format_stat(target_stats["std"]),
                    minv=self._format_stat(target_stats["min"], 0),
                    maxv=self._format_stat(target_stats["max"], 0),
                )
            ),
            f"质量提示：{quality}；已用时：{elapsed:.0f}s / {self.distance_calibration_max_seconds:.0f}s",
        ]
        if self.distance_calibration_pending_row:
            row = self.distance_calibration_pending_row
            lines.extend(
                [
                    "本次采集预览：",
                    f"{row.get('target_anchor')} @ {row.get('distance_cm')} cm；valid={row.get('valid_frames')}；quality={row.get('quality_hint')}",
                    f"trimmed={row.get('target_trimmed_mean')}，median={row.get('target_median')}，std={row.get('target_std')}，min/max={row.get('target_min')}/{row.get('target_max')}",
                    f"representative={row.get('representative_rssi', '-')} ({row.get('representative_method', '-')})；bin={row.get('dominant_bin_range', '-')} ratio={row.get('dominant_bin_ratio', '-')}",
                    f"weak_tail={row.get('weak_tail_ratio', '-')}，strong_spike={row.get('strong_spike_ratio', '-')}，IQR={row.get('target_iqr', '-')}，MAD={row.get('target_mad', '-')}",
                    f"分布提示：{row.get('distribution_hint', '-')}",
                ]
            )
        self.distance_cal_status_var.set("\n".join(lines))
        self._set_distance_calibration_button_state()

    def start_distance_model_calibration(self):
        selected_anchors = self._selected_distance_batch_anchors()
        if not selected_anchors:
            messagebox.showwarning("距离模型标定", "请至少勾选一个目标信标。")
            return
        if len(selected_anchors) > 1:
            self.start_batch_distance_model_calibration()
            return
        self.distance_cal_anchor_var.set(selected_anchors[0])
        if self.distance_calibration_running:
            messagebox.showinfo("距离模型标定", "当前正在采集，请先停止或等待自动完成。")
            return
        if self.distance_batch_running or self.distance_batch_state == "preview":
            messagebox.showinfo("距离模型标定", "当前有批量距离采集正在进行或待保存，请先处理后再开始单信标采集。")
            return
        try:
            anchor_name = str(self.distance_cal_anchor_var.get()).strip().upper()
            distance_cm = float(self.distance_cal_distance_var.get())
            target_frames = int(float(self.distance_cal_target_frames_var.get()))
            max_text = str(self.distance_cal_max_seconds_var.get()).strip()
            max_seconds = float(max_text) if max_text else self._distance_recommended_max_seconds(target_frames)
        except (ValueError, tk.TclError):
            messagebox.showwarning("距离模型标定", "目标信标、距离、帧数和等待秒数必须填写正确。")
            return
        if anchor_name not in ("A1", "A2", "A3", "A4"):
            messagebox.showwarning("距离模型标定", "目标信标必须是 A1/A2/A3/A4。")
            return
        if distance_cm < 0 or target_frames <= 0 or max_seconds <= 0:
            messagebox.showwarning("距离模型标定", "距离不能为负，目标帧数和最长等待秒数必须大于 0。")
            return
        if not str(self.distance_cal_max_seconds_var.get()).strip():
            self.distance_cal_max_seconds_var.set(f"{max_seconds:.0f}")
        self.distance_calibration_running = True
        self.distance_calibration_state = "collecting"
        self.distance_calibration_pending_row = None
        self.distance_calibration_started_at = time.time()
        self.distance_calibration_target_anchor = anchor_name
        self.distance_calibration_distance_cm = distance_cm
        self.distance_calibration_target_frames = target_frames
        self.distance_calibration_max_seconds = max_seconds
        self.distance_calibration_total_rssi4_frames = 0
        self.distance_calibration_anchor_values = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_calibration_last_values = {}
        self.distance_calibration_raw_frames = []
        self._update_distance_model_calibration_status("当前状态：采集中")
        self._log(f"开始 RSSI 距离模型标定：{anchor_name}，距离 {distance_cm:.1f} cm，目标 {target_frames} 帧。")
        self.root.after(1000, self._distance_model_calibration_watchdog)

    def stop_distance_model_calibration(self):
        if self.distance_batch_running:
            self.stop_batch_distance_model_calibration()
            return
        if not self.distance_calibration_running:
            self._update_distance_model_calibration_status("距离模型标定：当前没有正在进行的采集")
            return
        self._finish_distance_model_calibration("用户手动停止")

    def _distance_model_calibration_watchdog(self):
        if not self.distance_calibration_running:
            return
        if time.time() - self.distance_calibration_started_at >= self.distance_calibration_max_seconds:
            self._finish_distance_model_calibration("达到最长等待时间")
            return
        self.root.after(1000, self._distance_model_calibration_watchdog)

    def _finish_distance_model_calibration(self, reason):
        if not self.distance_calibration_running:
            return
        self.distance_calibration_running = False
        target = self.distance_calibration_target_anchor
        target_stats = self._series_stats(self.distance_calibration_anchor_values.get(target, []))
        valid_count = int(target_stats.get("count") or 0)
        if valid_count > 0:
            self.distance_calibration_pending_row = self._distance_calibration_row()
            self.distance_calibration_state = "preview"
            prefix = f"当前状态：已完成，待保存/丢弃（{reason}）"
            self._log(f"距离模型标定采集完成待确认：{reason}；有效帧 {valid_count}。")
        else:
            self.distance_calibration_state = "failed"
            self.distance_calibration_pending_row = None
            prefix = f"距离模型标定未保存：{reason}；目标信标无有效 RSSI。"
            self._log(prefix)
        self._update_distance_model_calibration_status(prefix)

    def _distance_calibration_row_from_values(
        self,
        target,
        distance_cm,
        target_frames,
        max_seconds,
        total_rssi4_frames,
        anchor_values,
        batch_id=None,
        batch_group_id="",
    ):
        target = str(target or "").strip().upper()
        target_stats = self._series_stats(anchor_values.get(target, []))
        distribution = self._distance_distribution_stats(anchor_values.get(target, []), target_stats)
        if not batch_id:
            batch_id = f"DMC{time.strftime('%Y%m%d_%H%M%S')}_{target}_{self._format_stat(distance_cm, 0) or 'D'}"
        row = {
            "batch_id": batch_id,
            "batch_group_id": batch_group_id,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "target_anchor": target,
            "distance_cm": self._format_stat(distance_cm),
            "target_frames": target_frames,
            "max_seconds": self._format_stat(max_seconds),
            "valid_frames": target_stats["count"],
            "total_rssi4_frames": total_rssi4_frames,
            "target_mean": self._format_stat(target_stats["mean"]),
            "target_median": self._format_stat(target_stats["median"]),
            "target_trimmed_mean": self._format_stat(target_stats["trimmed_mean"]),
            "target_std": self._format_stat(target_stats["std"]),
            "target_min": self._format_stat(target_stats["min"], 0),
            "target_max": self._format_stat(target_stats["max"], 0),
            "quality_hint": self._distance_quality_hint(target_stats),
            "target_p10": self._format_stat(distribution["target_p10"]),
            "target_p25": self._format_stat(distribution["target_p25"]),
            "target_p75": self._format_stat(distribution["target_p75"]),
            "target_p90": self._format_stat(distribution["target_p90"]),
            "target_iqr": self._format_stat(distribution["target_iqr"]),
            "target_mad": self._format_stat(distribution["target_mad"]),
            "weak_tail_count": distribution["weak_tail_count"],
            "weak_tail_ratio": self._format_stat(distribution["weak_tail_ratio"], 3),
            "strong_spike_count": distribution["strong_spike_count"],
            "strong_spike_ratio": self._format_stat(distribution["strong_spike_ratio"], 3),
            "dominant_bin_range": distribution["dominant_bin_range"],
            "dominant_bin_count": distribution["dominant_bin_count"],
            "dominant_bin_ratio": self._format_stat(distribution["dominant_bin_ratio"], 3),
            "representative_rssi": self._format_stat(distribution["representative_rssi"]),
            "representative_method": distribution["representative_method"],
            "distribution_hint": distribution["distribution_hint"],
        }
        for name in ("A1", "A2", "A3", "A4"):
            stats = self._series_stats(anchor_values.get(name, []))
            prefix = name.lower()
            row[f"{prefix}_mean"] = self._format_stat(stats["mean"])
            row[f"{prefix}_median"] = self._format_stat(stats["median"])
            row[f"{prefix}_std"] = self._format_stat(stats["std"])
            row[f"{prefix}_min"] = self._format_stat(stats["min"], 0)
            row[f"{prefix}_max"] = self._format_stat(stats["max"], 0)
            row[f"{prefix}_count"] = stats["count"]
        return row

    def _distance_calibration_row(self):
        return self._distance_calibration_row_from_values(
            self.distance_calibration_target_anchor,
            self.distance_calibration_distance_cm,
            self.distance_calibration_target_frames,
            self.distance_calibration_max_seconds,
            self.distance_calibration_total_rssi4_frames,
            self.distance_calibration_anchor_values,
        )

    def _append_distance_calibration_row(self, row):
        path = self._distance_calibration_path()
        self._ensure_distance_calibration_header()
        exists = path.exists() and path.stat().st_size > 0
        with path.open("a", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=DISTANCE_CALIBRATION_CSV_FIELDS)
            if not exists:
                writer.writeheader()
            writer.writerow({field: row.get(field, "") for field in DISTANCE_CALIBRATION_CSV_FIELDS})

    def _distance_calibration_valid_raw_frames(self, max_count=None):
        rows = []
        for raw in self.distance_calibration_raw_frames:
            target_rssi = safe_float_or_none(raw.get("target_rssi"))
            if target_rssi is None:
                continue
            rows.append(dict(raw))
            if max_count is not None and len(rows) >= max_count:
                break
        for idx, raw in enumerate(rows, start=1):
            raw["frame_index"] = idx
        return rows

    def save_distance_model_calibration_batch(self):
        if self.distance_batch_state == "preview" and self.distance_batch_pending_rows:
            self.save_batch_distance_model_calibration()
            return
        row = self.distance_calibration_pending_row
        if not row:
            messagebox.showinfo("RSSI 距离模型标定", "当前没有待保存的采集预览。")
            return
        valid_frames = int(safe_float_or_none(row.get("valid_frames")) or 0)
        raw_rows = self._distance_calibration_valid_raw_frames(valid_frames)
        if len(raw_rows) != valid_frames:
            self._log(
                f"距离标定 raw 有效帧数已按目标信标重新对齐：summary={valid_frames}, raw_valid={len(raw_rows)}"
            )
            valid_frames = len(raw_rows)
            row["valid_frames"] = valid_frames
            for name in ("A1", "A2", "A3", "A4"):
                if name == row.get("target_anchor"):
                    row[f"{name.lower()}_count"] = valid_frames
        if valid_frames < 10:
            if not messagebox.askyesno(
                "有效帧数较少",
                f"本次目标信标有效帧数只有 {valid_frames}，建议至少 10 帧。是否仍保存？",
                default=messagebox.NO,
            ):
                return
        self._append_distance_calibration_row(row)
        self._append_distance_calibration_raw_rows(row.get("batch_id", ""), raw_rows)
        self.distance_calibration_state = "saved"
        self.distance_calibration_pending_row = None
        self.refresh_distance_calibration_table()
        self._update_distance_model_calibration_status(f"当前状态：已保存；batch_id={row.get('batch_id')}")
        self._log(
            f"已保存 RSSI 距离标定采集：{row.get('batch_id')} -> {self._distance_calibration_path().name}；"
            f"raw帧 {len(raw_rows)} 行 -> {self._distance_calibration_raw_path().name}"
        )

    def discard_distance_model_calibration_batch(self):
        if self.distance_batch_state == "preview" and self.distance_batch_pending_rows:
            self.discard_batch_distance_model_calibration()
            return
        if not self.distance_calibration_pending_row:
            messagebox.showinfo("RSSI 距离模型标定", "当前没有待丢弃的采集预览。")
            return
        batch_id = self.distance_calibration_pending_row.get("batch_id", "-")
        self.distance_calibration_pending_row = None
        self.distance_calibration_state = "discarded"
        self.distance_calibration_anchor_values = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_calibration_raw_frames = []
        self.distance_calibration_total_rssi4_frames = 0
        self._update_distance_model_calibration_status(f"当前状态：已丢弃；原 batch_id={batch_id}")
        self._log(f"已丢弃 RSSI 距离标定采集：{batch_id}")

    def start_batch_distance_model_calibration(self):
        if self.distance_calibration_running or self.distance_batch_running:
            messagebox.showinfo("批量距离采集", "当前已有距离标定采集正在进行，请先停止或等待完成。")
            return
        if self.distance_calibration_state == "preview":
            messagebox.showinfo("批量距离采集", "当前有单信标采集待保存，请先保存或丢弃后再开始批量采集。")
            return
        anchors = self._selected_distance_batch_anchors()
        if not anchors:
            messagebox.showwarning("批量距离采集", "请至少勾选一个信标。")
            return
        try:
            distance_cm = float(self.distance_cal_distance_var.get())
            target_frames = int(float(self.distance_cal_target_frames_var.get()))
            max_text = str(self.distance_cal_max_seconds_var.get()).strip()
            max_seconds = float(max_text) if max_text else self._distance_recommended_max_seconds(target_frames)
        except (ValueError, tk.TclError):
            messagebox.showwarning("批量距离采集", "距离、目标帧数和最长等待秒数必须填写正确。")
            return
        if distance_cm < 0 or target_frames <= 0 or max_seconds <= 0:
            messagebox.showwarning("批量距离采集", "距离不能为负，目标帧数和最长等待秒数必须大于 0。")
            return
        if not str(self.distance_cal_max_seconds_var.get()).strip():
            self.distance_cal_max_seconds_var.set(f"{max_seconds:.0f}")
        self.distance_batch_running = True
        self.distance_batch_state = "collecting"
        self.distance_batch_selected_anchors = anchors
        self.distance_batch_pending_rows = []
        self.distance_batch_pending_raw = {}
        self.distance_batch_time_token = time.strftime("%Y%m%d_%H%M%S")
        self.distance_batch_group_id = f"DMCG{self.distance_batch_time_token}_{self._format_stat(distance_cm, 0) or 'D'}"
        self.distance_batch_started_at = time.time()
        self.distance_batch_distance_cm = distance_cm
        self.distance_batch_target_frames = target_frames
        self.distance_batch_max_seconds = max_seconds
        self.distance_batch_total_rssi4_frames = 0
        self.distance_batch_anchor_values = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_batch_raw_frames = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_calibration_last_values = {}
        self._update_batch_distance_model_status("批量距离采集：采集中")
        self._log(f"开始批量 RSSI 距离采集：{anchors}，距离 {distance_cm:.1f} cm，目标 {target_frames} 帧。")
        self.root.after(1000, self._batch_distance_model_calibration_watchdog)

    def stop_batch_distance_model_calibration(self):
        if not self.distance_batch_running:
            self._update_batch_distance_model_status("批量距离采集：当前没有正在进行的采集")
            return
        self._finish_batch_distance_model_calibration("用户手动停止")

    def _batch_distance_model_calibration_watchdog(self):
        if not self.distance_batch_running:
            return
        if time.time() - self.distance_batch_started_at >= self.distance_batch_max_seconds:
            self._finish_batch_distance_model_calibration("达到最长等待时间")
            return
        self.root.after(1000, self._batch_distance_model_calibration_watchdog)

    def _batch_distance_counts(self):
        return {
            name: len(self.distance_batch_anchor_values.get(name, []))
            for name in self.distance_batch_selected_anchors
        }

    def _update_batch_distance_model_status(self, prefix=None):
        if not hasattr(self, "distance_cal_status_var"):
            return
        counts = self._batch_distance_counts()
        target_frames = max(1, int(self.distance_batch_target_frames or 1))
        done = sum(min(count, target_frames) for count in counts.values())
        total = max(1, target_frames * max(1, len(counts)))
        if hasattr(self, "distance_cal_progress"):
            self.distance_cal_progress["value"] = min(100.0, done * 100.0 / total)
        elapsed = max(0.0, time.time() - self.distance_batch_started_at) if self.distance_batch_started_at else 0.0
        state_label = {
            "idle": "未开始",
            "collecting": "采集中",
            "preview": "已完成，待保存/丢弃",
            "saved": "已保存",
            "discarded": "已丢弃",
            "failed": "失败",
        }.get(self.distance_batch_state, "未开始")
        raw_parts = []
        for name in ("A1", "A2", "A3", "A4"):
            value = self.distance_calibration_last_values.get(name)
            raw_parts.append(f"{name}={self._format_stat(value, 0) if value is not None else '-'}")
        lines = [
            prefix or f"批量距离采集：{state_label}",
            f"距离：{self.distance_batch_distance_cm:.1f} cm；目标帧数：{self.distance_batch_target_frames}；组ID：{self.distance_batch_group_id or '-'}",
            f"RSSI4 帧：{self.distance_batch_total_rssi4_frames}；已用时：{elapsed:.0f}s / {self.distance_batch_max_seconds:.0f}s",
            f"最新 RSSI4：{', '.join(raw_parts)}",
        ]
        for name in self.distance_batch_selected_anchors:
            count = counts.get(name, 0)
            value = self.distance_calibration_last_values.get(name)
            status = "完成" if count >= self.distance_batch_target_frames else "采集中"
            stats = self._series_stats(self.distance_batch_anchor_values.get(name, []))
            lines.append(
                f"{name}: {count}/{self.distance_batch_target_frames}，当前 {self._format_stat(value, 0) or '-'}，"
                f"状态：{status}，median={self._format_stat(stats.get('median')) or '-'}，std={self._format_stat(stats.get('std')) or '-'}"
            )
        if self.distance_batch_pending_rows:
            lines.append("本次批量采集预览：")
            for row in self.distance_batch_pending_rows:
                lines.append(
                    f"{row.get('target_anchor')} @ {row.get('distance_cm')}cm：valid={row.get('valid_frames')}，"
                    f"representative={row.get('representative_rssi')}，quality={row.get('quality_hint')}"
                )
        self.distance_cal_status_var.set("\n".join(lines))
        self._set_distance_calibration_button_state()

    def _finish_batch_distance_model_calibration(self, reason):
        if not self.distance_batch_running:
            return
        self.distance_batch_running = False
        rows = []
        raw_by_anchor = {}
        timestamp_token = self.distance_batch_time_token or time.strftime("%Y%m%d_%H%M%S")
        for anchor in self.distance_batch_selected_anchors:
            values = self.distance_batch_anchor_values.get(anchor, [])
            if not values:
                continue
            batch_id = f"DMC{timestamp_token}_{anchor}_{self._format_stat(self.distance_batch_distance_cm, 0) or 'D'}"
            raw_rows = []
            for idx, raw in enumerate(self.distance_batch_raw_frames.get(anchor, []), start=1):
                patched = dict(raw)
                patched["frame_index"] = idx
                raw_rows.append(patched)
            row = self._distance_calibration_row_from_values(
                anchor,
                self.distance_batch_distance_cm,
                self.distance_batch_target_frames,
                self.distance_batch_max_seconds,
                self.distance_batch_total_rssi4_frames,
                self.distance_batch_anchor_values,
                batch_id=batch_id,
                batch_group_id=self.distance_batch_group_id,
            )
            row["valid_frames"] = len(raw_rows)
            row[f"{anchor.lower()}_count"] = len(raw_rows)
            rows.append(row)
            raw_by_anchor[anchor] = raw_rows
        if rows:
            self.distance_batch_state = "preview"
            self.distance_batch_pending_rows = rows
            self.distance_batch_pending_raw = raw_by_anchor
            prefix = f"批量距离采集：已完成，待保存/丢弃（{reason}）"
            self._log(f"批量距离采集完成待确认：{reason}；记录 {len(rows)} 条。")
        else:
            self.distance_batch_state = "failed"
            self.distance_batch_pending_rows = []
            self.distance_batch_pending_raw = {}
            prefix = f"批量距离采集未保存：{reason}；没有任何目标信标有效 RSSI。"
            self._log(prefix)
        self._update_batch_distance_model_status(prefix)

    def save_batch_distance_model_calibration(self):
        if not self.distance_batch_pending_rows:
            messagebox.showinfo("批量距离采集", "当前没有待保存的批量采集预览。")
            return
        low_rows = [row for row in self.distance_batch_pending_rows if int(safe_float_or_none(row.get("valid_frames")) or 0) < 10]
        if low_rows:
            names = ", ".join(f"{row.get('target_anchor')}={row.get('valid_frames')}" for row in low_rows)
            if not messagebox.askyesno(
                "有效帧数较少",
                f"以下信标有效帧数少于 10：{names}\n是否仍保存本次批量采集？",
                default=messagebox.NO,
            ):
                return
        for row in self.distance_batch_pending_rows:
            anchor = row.get("target_anchor")
            self._append_distance_calibration_row(row)
            self._append_distance_calibration_raw_rows(row.get("batch_id", ""), self.distance_batch_pending_raw.get(anchor, []))
        saved_count = len(self.distance_batch_pending_rows)
        group_id = self.distance_batch_group_id
        self.distance_batch_state = "saved"
        self.distance_batch_pending_rows = []
        self.distance_batch_pending_raw = {}
        self.refresh_distance_calibration_table()
        self._update_batch_distance_model_status(f"批量距离采集：已保存 {saved_count} 条记录；group_id={group_id}")
        self._log(f"已保存批量 RSSI 距离采集：{group_id}，记录 {saved_count} 条。")

    def discard_batch_distance_model_calibration(self):
        if not self.distance_batch_pending_rows:
            messagebox.showinfo("批量距离采集", "当前没有待丢弃的批量采集预览。")
            return
        group_id = self.distance_batch_group_id or "-"
        self.distance_batch_state = "discarded"
        self.distance_batch_pending_rows = []
        self.distance_batch_pending_raw = {}
        self.distance_batch_anchor_values = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_batch_raw_frames = {name: [] for name in ("A1", "A2", "A3", "A4")}
        self.distance_batch_total_rssi4_frames = 0
        self._update_batch_distance_model_status(f"批量距离采集：已丢弃；原 group_id={group_id}")
        self._log(f"已丢弃批量 RSSI 距离采集：{group_id}")

    def _capture_distance_model_frame(self, frame):
        if not self.distance_calibration_running or not is_rssi_frame(frame):
            return
        if time.time() - self.distance_calibration_started_at > self.distance_calibration_max_seconds:
            self._finish_distance_model_calibration("达到最长等待时间")
            return
        is_rssi4 = str(frame.get("PROTOCOL", "")).upper() == "RSSI4"
        if is_rssi4:
            self.distance_calibration_total_rssi4_frames += 1
            raw_values = {}
            for name in ("A1", "A2", "A3", "A4"):
                idx = anchor_index(name)
                raw_values[name] = get_float(frame, f"A{idx}")
            target_value = raw_values.get(self.distance_calibration_target_anchor)
            target_idx = anchor_index(self.distance_calibration_target_anchor)
            target_state = str(frame.get(f"S{target_idx}", "GOOD")).upper()
            target_valid = get_int(frame, f"V{target_idx}", 1)
            target_is_valid = target_value is not None and target_state == "GOOD" and target_valid != 0
            if target_is_valid:
                self.distance_calibration_raw_frames.append(
                    {
                        "frame_index": len(self.distance_calibration_raw_frames) + 1,
                        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "target_anchor": self.distance_calibration_target_anchor,
                        "distance_cm": self._format_stat(self.distance_calibration_distance_cm),
                        "a1_rssi": self._format_stat(raw_values.get("A1"), 0),
                        "a2_rssi": self._format_stat(raw_values.get("A2"), 0),
                        "a3_rssi": self._format_stat(raw_values.get("A3"), 0),
                        "a4_rssi": self._format_stat(raw_values.get("A4"), 0),
                        "target_rssi": self._format_stat(target_value, 0),
                    }
                )
        for name in ("A1", "A2", "A3", "A4"):
            idx = anchor_index(name)
            value = get_float(frame, f"A{idx}")
            self.distance_calibration_last_values[name] = value
            state = str(frame.get(f"S{idx}", "GOOD")).upper()
            valid = get_int(frame, f"V{idx}", 1)
            if value is None or state != "GOOD" or valid == 0:
                continue
            self.distance_calibration_anchor_values.setdefault(name, []).append(value)
        self._update_distance_model_calibration_status("距离模型标定：采集中")
        target_count = len(self.distance_calibration_anchor_values.get(self.distance_calibration_target_anchor, []))
        if target_count >= self.distance_calibration_target_frames:
            self._finish_distance_model_calibration("达到目标有效帧数")

    def _capture_batch_distance_model_frame(self, frame):
        if not self.distance_batch_running or not is_rssi_frame(frame):
            return
        if time.time() - self.distance_batch_started_at > self.distance_batch_max_seconds:
            self._finish_batch_distance_model_calibration("达到最长等待时间")
            return
        if str(frame.get("PROTOCOL", "")).upper() != "RSSI4":
            return
        self.distance_batch_total_rssi4_frames += 1
        raw_values = {}
        for name in ("A1", "A2", "A3", "A4"):
            idx = anchor_index(name)
            value = get_float(frame, f"A{idx}")
            raw_values[name] = value
            self.distance_calibration_last_values[name] = value
        for name in self.distance_batch_selected_anchors:
            if len(self.distance_batch_anchor_values.get(name, [])) >= self.distance_batch_target_frames:
                continue
            idx = anchor_index(name)
            value = raw_values.get(name)
            state = str(frame.get(f"S{idx}", "GOOD")).upper()
            valid = get_int(frame, f"V{idx}", 1)
            if value is None or state != "GOOD" or valid == 0:
                continue
            self.distance_batch_anchor_values.setdefault(name, []).append(value)
            self.distance_batch_raw_frames.setdefault(name, []).append(
                {
                    "frame_index": len(self.distance_batch_raw_frames.get(name, [])) + 1,
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "target_anchor": name,
                    "distance_cm": self._format_stat(self.distance_batch_distance_cm),
                    "a1_rssi": self._format_stat(raw_values.get("A1"), 0),
                    "a2_rssi": self._format_stat(raw_values.get("A2"), 0),
                    "a3_rssi": self._format_stat(raw_values.get("A3"), 0),
                    "a4_rssi": self._format_stat(raw_values.get("A4"), 0),
                    "target_rssi": self._format_stat(value, 0),
                }
            )
        self._update_batch_distance_model_status("批量距离采集：采集中")
        if self.distance_batch_selected_anchors and all(
            len(self.distance_batch_anchor_values.get(name, [])) >= self.distance_batch_target_frames
            for name in self.distance_batch_selected_anchors
        ):
            self._finish_batch_distance_model_calibration("所有选中信标达到目标有效帧数")

    def fit_distance_model_parameters(self):
        path = self._distance_calibration_path()
        if not path.exists():
            messagebox.showinfo("RSSI 距离模型标定", "尚未生成 rssi_distance_calibration.csv。")
            return
        aggregate_rows = self._distance_calibration_aggregate_rows()
        grouped = {name: [] for name in ("A1", "A2", "A3", "A4")}
        for row in aggregate_rows:
            anchor = str(row.get("target_anchor", "")).strip().upper()
            if anchor not in grouped:
                continue
            distance = safe_float_or_none(row.get("distance_cm"))
            rssi = safe_float_or_none(row.get("aggregated_trimmed_mean"))
            pooled_rssi = safe_float_or_none(row.get("pooled_representative_rssi"))
            if distance is None or rssi is None or distance <= 0:
                continue
            grouped[anchor].append(
                (
                    distance,
                    rssi,
                    int(row.get("batch_count") or 0),
                    int(row.get("total_frames") or 0),
                    pooled_rssi,
                    row.get("pooled_quality_hint", ""),
                )
            )
        suggestions = {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source_csv": str(path),
            "model": "RSSI = rssi_at_1m - 10 * path_loss_n * log10(distance_m)",
            "fit_source": "aggregated_distance_points",
            "fit_source_note": "default fit still uses old aggregated_trimmed_mean; pooled_representative_rssi is saved for manual review",
            "anchors": {},
        }
        lines = ["距离函数建议参数（开发者前期标定工具，拟合仍使用旧聚合 trimmed；pooled raw 代表值仅供复核）："]
        for anchor, points in grouped.items():
            distinct = sorted({round(distance, 3) for distance, _rssi, _batches, _frames, _pooled, _quality in points})
            total_batches = sum(batches for _distance, _rssi, batches, _frames, _pooled, _quality in points)
            total_frames = sum(frames for _distance, _rssi, _batches, frames, _pooled, _quality in points)
            pooled_points = [
                {
                    "distance_cm": round(distance, 3),
                    "pooled_representative_rssi": round(pooled, 3) if pooled is not None else None,
                    "pooled_quality_hint": quality,
                }
                for distance, _rssi, _batches, _frames, pooled, quality in points
            ]
            if len(distinct) < 3 or len(points) < 3:
                suggestions["anchors"][anchor] = {
                    "status": "not_enough_points",
                    "aggregate_point_count": len(points),
                    "source_batch_count": total_batches,
                    "source_frame_count": total_frames,
                    "used_distances": distinct,
                    "pooled_reference_points": pooled_points,
                }
                lines.append(
                    f"{anchor}: 是否可用=样本不足；样本不足，至少需要 3 个非零距离点，建议 4 个以上。"
                    f"使用聚合距离点={distinct or '-'}；聚合点={len(points)}，来源批次={total_batches}"
                )
                continue
            xs = [math.log10(distance / 100.0) for distance, _rssi, _batches, _frames, _pooled, _quality in points]
            ys = [rssi for _distance, rssi, _batches, _frames, _pooled, _quality in points]
            x_mean = sum(xs) / len(xs)
            y_mean = sum(ys) / len(ys)
            var_x = sum((x - x_mean) ** 2 for x in xs)
            if var_x <= 1e-12:
                suggestions["anchors"][anchor] = {
                    "status": "invalid_distance_range",
                    "aggregate_point_count": len(points),
                    "source_batch_count": total_batches,
                    "source_frame_count": total_frames,
                    "used_distances": distinct,
                    "pooled_reference_points": pooled_points,
                }
                lines.append(f"{anchor}: 距离范围不足，无法拟合")
                continue
            slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / var_x
            intercept = y_mean - slope * x_mean
            path_loss_n = -slope / 10.0
            residuals = [y - (intercept + slope * x) for x, y in zip(xs, ys)]
            rmse = math.sqrt(sum(res * res for res in residuals) / len(residuals))
            usability = "可用" if rmse <= 5.0 else "波动较大"
            suggestions["anchors"][anchor] = {
                "status": "ok",
                "usability": usability,
                "rssi_at_1m": round(intercept, 3),
                "path_loss_n": round(path_loss_n, 3),
                "fit_rmse": round(rmse, 3),
                "used_distances": distinct,
                "pooled_reference_points": pooled_points,
                "aggregate_point_count": len(points),
                "source_batch_count": total_batches,
                "source_frame_count": total_frames,
            }
            warn = "；拟合误差较大，建议检查异常距离点或重采。" if rmse > 5.0 else ""
            lines.append(
                f"{anchor}: 是否可用={usability}；rssi_at_1m={intercept:.2f}, "
                f"path_loss_n={path_loss_n:.2f}, fit_rmse={rmse:.2f} dB；"
                f"使用聚合距离点={distinct}；聚合点={len(points)}，来源批次={total_batches}，来源帧={total_frames}{warn}"
            )
        out_path = self._distance_model_suggestions_path()
        out_path.write_text(json.dumps(suggestions, ensure_ascii=False, indent=2), encoding="utf-8")
        lines.append(f"已保存到：{out_path.name}")
        lines.append("提示：尚未应用到 rssi3_config.json；确认参数后再手动写入配置。")
        self.distance_cal_status_var.set("\n".join(lines))
        self._log(f"RSSI 距离模型拟合完成：{out_path}")

    def _build_correction_panel(self, parent, start_row=None):
        if start_row is None:
            box = tk.LabelFrame(parent, text="单点快速修正样本（可选）", padx=10, pady=8)
            box.pack(fill=tk.X, pady=(8, 6), padx=(0, 12))
            grid_parent = box
            row0 = 0
        else:
            grid_parent = parent
            row0 = start_row
            tk.Label(
                grid_parent,
                text="单点快速修正样本（可选）",
                font=("Microsoft YaHei UI", 10, "bold"),
                anchor=tk.W,
            ).grid(row=row0, column=0, columnspan=3, sticky=tk.EW, pady=(2, 2))
            row0 += 1
        tk.Label(
            grid_parent,
            text="这里用于临时补充一个真实位置样本：保存 P_true-P_geo 残差，不会替代批量校准网格，也不会立刻把红点拖到输入坐标，只会作用于后续 fusion_rssi 实时帧。",
            fg="#475569",
            justify=tk.LEFT,
            wraplength=300,
        ).grid(row=row0, column=0, columnspan=3, sticky=tk.EW)
        self.correction_true_position_label_var = tk.StringVar(value=f"真实位置 {self._surface_coord_label()}")
        tk.Label(grid_parent, textvariable=self.correction_true_position_label_var).grid(row=row0 + 1, column=0, sticky=tk.W)
        corr_row = tk.Frame(grid_parent)
        corr_row.grid(row=row0 + 1, column=1, columnspan=2, sticky=tk.W, padx=(6, 0))
        self.correction_x_entry_widget = tk.Entry(corr_row, textvariable=self.correction_x_var, width=7)
        self.correction_sep_xy_widget = tk.Label(corr_row, text=" / ")
        self.correction_y_entry_widget = tk.Entry(corr_row, textvariable=self.correction_y_var, width=7)
        self.correction_sep_yz_widget = tk.Label(corr_row, text=" / ")
        self.correction_z_entry_widget = tk.Entry(corr_row, textvariable=self.correction_z_var, width=7)
        self.correction_x_entry_widget.pack(side=tk.LEFT)
        self.correction_sep_xy_widget.pack(side=tk.LEFT)
        self.correction_y_entry_widget.pack(side=tk.LEFT)
        self.correction_sep_yz_widget.pack(side=tk.LEFT)
        self.correction_z_entry_widget.pack(side=tk.LEFT)
        tk.Label(grid_parent, text="用于残差计算的最近帧数").grid(row=row0 + 2, column=0, sticky=tk.W)
        tk.Entry(grid_parent, textvariable=self.correction_count_var, width=10).grid(row=row0 + 2, column=1, sticky=tk.W, padx=(6, 0))
        tk.Label(
            grid_parent,
            text="这里输入目标当前真实三维坐标。表面模式会自动换算为 3D；自由空间模式请直接输入 X/Y/Z。系统会采集最近 RSSI4 帧，计算几何定位误差并保存为残差修正样本。",
            fg="#475569",
            justify=tk.LEFT,
            wraplength=300,
        ).grid(row=row0 + 3, column=0, columnspan=3, sticky=tk.EW)
        tk.Button(grid_parent, text="保存残差修正样本", command=self.save_correction_sample).grid(
            row=row0 + 4, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0)
        )
        self._refresh_true_position_input_ui()

    def _refresh_true_position_input_ui(self):
        free_space = is_free_space_area(SURFACE_AREA_TYPE)
        if hasattr(self, "cal_true_position_label_var"):
            if free_space:
                self.cal_true_position_label_var.set("真实三维位置 X/Y/Z")
            elif is_ground_area(SURFACE_AREA_TYPE):
                self.cal_true_position_label_var.set("真实位置 X/Y（Z=0）")
            else:
                self.cal_true_position_label_var.set("真实位置 X/Z（Y=墙面偏移）")
        if hasattr(self, "correction_true_position_label_var"):
            if free_space:
                self.correction_true_position_label_var.set("真实三维位置 X/Y/Z")
            elif is_ground_area(SURFACE_AREA_TYPE):
                self.correction_true_position_label_var.set("真实位置 X/Y（Z=0）")
            else:
                self.correction_true_position_label_var.set("真实位置 X/Z（Y=墙面偏移）")
        if hasattr(self, "true_position_hint_var"):
            if free_space:
                self.true_position_hint_var.set("自由空间模式：请直接输入目标在三维空间中的真实 X/Y/Z。保存后用于后续 fusion_rssi 残差修正。")
            elif is_ground_area(SURFACE_AREA_TYPE):
                self.true_position_hint_var.set("地面模式：输入真实 X/Y，系统保存 P_true=(X,Y,0)。")
            else:
                self.true_position_hint_var.set(f"墙面模式：输入真实 X/Z，系统保存 P_true=(X,{DEFAULT_Y:.0f},Z)。")
        for prefix in ("cal", "correction"):
            x_entry = getattr(self, f"{prefix}_x_entry_widget", None)
            sep_xy = getattr(self, f"{prefix}_sep_xy_widget", None)
            sep_yz = getattr(self, f"{prefix}_sep_yz_widget", None)
            y_entry = getattr(self, f"{prefix}_y_entry_widget", None)
            z_entry = getattr(self, f"{prefix}_z_entry_widget", None)
            if not (x_entry and sep_xy and sep_yz and y_entry and z_entry):
                continue
            for widget in (x_entry, sep_xy, y_entry, sep_yz, z_entry):
                widget.pack_forget()
            x_entry.pack(side=tk.LEFT)
            sep_xy.pack(side=tk.LEFT)
            if free_space:
                y_entry.pack(side=tk.LEFT)
                sep_yz.pack(side=tk.LEFT)
                z_entry.pack(side=tk.LEFT)
            else:
                z_entry.pack(side=tk.LEFT)

    def _surface_position_to_true_xyz(self, wall_x, wall_z):
        if is_ground_area(SURFACE_AREA_TYPE):
            return float(wall_x), float(wall_z), 0.0
        if is_wall_area(SURFACE_AREA_TYPE):
            return float(wall_x), float(DEFAULT_Y), float(wall_z)
        return float(wall_x), float(DEFAULT_Y), float(wall_z)

    def _get_true_position_for_calibration(self, source="calibration"):
        x_var = self.cal_x_var if source == "calibration" else self.correction_x_var
        y_var = self.cal_y_var if source == "calibration" else self.correction_y_var
        z_var = self.cal_z_var if source == "calibration" else self.correction_z_var
        try:
            x = float(x_var.get())
            z_or_v = float(z_var.get())
            y = float(y_var.get()) if is_free_space_area(SURFACE_AREA_TYPE) else None
        except (ValueError, tk.TclError):
            mode_text = "X/Y/Z" if is_free_space_area(SURFACE_AREA_TYPE) else self._surface_coord_label()
            return None, f"真实位置 {mode_text} 必须是数字。"
        if is_free_space_area(SURFACE_AREA_TYPE):
            return (x, y, z_or_v), None
        return self._surface_position_to_true_xyz(x, z_or_v), None

    def _build_log(self, parent):
        box = tk.LabelFrame(parent, text="事件日志", padx=8, pady=8)
        box.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        box.columnconfigure(0, weight=1)
        self.log_text = scrolledtext.ScrolledText(
            box,
            width=1,
            height=12,
            state=tk.DISABLED,
            wrap=tk.WORD,
            padx=6,
            pady=4,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _redraw_2d_preview(self):
        if not self.preview_canvas:
            return
        canvas = self.preview_canvas
        canvas.delete("all")
        w = int(canvas.winfo_width() or 350)
        h = int(canvas.winfo_height() or 210)
        pad = 24
        area_w = max(1.0, self.wall_width)
        area_h = max(1.0, self.wall_height)

        def map_point(x, z):
            px = pad + (x / area_w) * (w - 2 * pad)
            py = h - pad - (z / area_h) * (h - 2 * pad)
            return px, py

        canvas.create_rectangle(pad, pad, w - pad, h - pad, outline="#64748b", width=2)
        canvas.create_text(w / 2, 12, text="信标平面示意：只用于核对摆放关系", fill="#334155")
        for anchor in ANCHORS:
            if not anchor.enabled:
                continue
            px, py = map_point(anchor.x, anchor.z)
            canvas.create_oval(px - 6, py - 6, px + 6, py + 6, fill="#f97316", outline="")
            canvas.create_text(px + 12, py, text=anchor_short_label(anchor), fill="#9a3412", anchor=tk.W)
        for point in self.grid_points:
            px, py = map_point(point["x"], point["z"])
            color = "#7c3aed" if self.current_target and point["label"] == self.current_target[0] else "#94a3b8"
            radius = 4 if color == "#7c3aed" else 2
            canvas.create_oval(px - radius, py - radius, px + radius, py + radius, fill=color, outline="")
        preview_position = self.display_position or self.latest_position
        if preview_position:
            px, py = map_point(preview_position["wall_x"], preview_position["wall_z"])
            canvas.create_oval(px - 5, py - 5, px + 5, py + 5, fill="#dc2626", outline="")
            canvas.create_text(px + 12, py, text="Robot", fill="#b91c1c", anchor=tk.W)

    def _build_next_step(self, parent):
        box = tk.LabelFrame(parent, text="下一步建议", padx=6, pady=6)
        box.pack(fill=tk.X, pady=(8, 6))
        self._safe_wrap_label(
            tk.Label(box, textvariable=self.next_step_var, fg="#0f766e"),
            wraplength=320,
        ).pack(fill=tk.X)

    def detect_com_ports(self):
        try:
            from serial.tools import list_ports
        except Exception:
            self.available_ports = "pyserial 未安装，无法检测"
        else:
            ports = [port.device for port in list_ports.comports()]
            self.available_ports = ", ".join(ports) if ports else "none"
        if "ports" in self.status_vars:
            self.status_vars["ports"].set(f"可用COM：{self.available_ports}")
        self._log(f"当前可用 COM：{self.available_ports}")
        self._update_next_step()

    def select_real_hardware_mode(self):
        if self._is_real_source_alive():
            self._show_page_without_stopping_source(2)
            self.set_mode(AppMode.REAL_RUNNING)
        else:
            self._show_page_without_stopping_source(2, AppMode.REAL_READY)
            self.current_data_source_kind = DataSourceKind.BLUETOOTH_SERIAL
        self.source_type_var.set("蓝牙无线串口")
        if not self.port_var.get() or self.port_var.get().upper() == "COM6":
            self.port_var.set("COM8")
        self.connection_feedback_var.set(
            "主流程使用蓝牙连接。请选择 Windows 中的蓝牙虚拟串口（例如 COM8），然后点击“连接 / 开始”。"
        )

    def select_calibration_mode(self):
        self._show_page_without_stopping_source(3, AppMode.CALIBRATION)
        if not self._is_source_alive():
            self.current_data_source_kind = DataSourceKind.BLUETOOTH_SERIAL
        self.source_type_var.set("蓝牙无线串口")
        self.connection_feedback_var.set("标定前请先连接真实硬件串口并确认 RSSI3/RSSI4 正常接收。")

    def select_demo_center(self):
        self._show_page_without_stopping_source(4, AppMode.DEMO_CENTER)
        if self._is_real_source_alive():
            self._set_overview("connection", f"连接状态：{self.serial_status}（真实串口仍在后台接收）")
        self.connection_feedback_var.set(
            "请选择真实蓝牙演示、真实数据回放或虚拟轨迹兜底。虚拟轨迹不会代表真实硬件实验结果。"
        )

    def select_debug_mode(self):
        self._show_page_without_stopping_source(5, AppMode.DEBUG)
        self._set_overview("connection", f"连接状态：{self.serial_status}")

    def start_usb_debug(self):
        self.switch_mode(AppMode.DEBUG, page_index=5, data_source_kind=DataSourceKind.USB_DEBUG)
        self.args.replay = None
        self.args.simulate = False
        self.args.wireless_port = None
        self.args.wireless = None
        self.args.port = self.port_var.get().strip() or "COM6"
        self.source_type_var.set("USB调试串口（高级）")
        self.source_label = self._source_label()
        self._restart_source()
        self.set_mode(AppMode.DEBUG)
        self.connection_feedback_var.set("当前为 USB 调试串口备用连接，用于开发排查；正式演示请优先使用蓝牙连接。")

    def connect_from_gui(self):
        if self.connecting:
            self.connection_feedback_var.set("正在连接串口，请等待当前连接尝试完成；如长时间无响应，可先点击“断开”。")
            self._log("连接按钮已忽略：已有连接尝试正在进行，避免重复打开 COM 口。")
            return
        if self.source and self.source.is_alive():
            self.connection_feedback_var.set(
                f"当前已连接：{self._human_source_label()}。如需更换端口或数据源，请先点击“断开”。"
            )
            self._log("连接按钮已忽略：当前数据源仍在运行，请使用“断开”按钮结束连接。")
            return

        source_type = self.source_type_var.get()
        self.args.replay = None
        self.args.simulate = False
        self.args.wireless_port = None
        self.args.wireless = None
        if source_type in ("模拟数据", "虚拟数据"):
            self.args.simulate = True
            self.current_data_source_kind = DataSourceKind.SIMULATE_FAKE
        elif source_type == "离线回放":
            self.args.replay = self.replay_path_var.get().strip() or "rssi3_log.csv"
            self.current_data_source_kind = DataSourceKind.REPLAY_REAL_LOG
        elif source_type in ("无线串口", "蓝牙无线串口"):
            self.args.wireless_port = self.port_var.get().strip() or "COM9"
            self.current_data_source_kind = DataSourceKind.BLUETOOTH_SERIAL
        else:
            self.args.port = self.port_var.get().strip() or "COM6"
            self.current_data_source_kind = DataSourceKind.USB_DEBUG
        self.source_label = self._source_label()
        if "source" in self.status_vars:
            self.status_vars["source"].set(f"数据源：{self.source_label}")
        self._set_overview("source", f"数据来源：{self._human_source_label()}")
        self._set_overview("connection", "连接状态：正在启动数据源...")
        self.connection_feedback_var.set(
            f"正在启动 {self._human_source_label()}。如果 5 秒内无数据，请检查端口、开发板程序、蓝牙连接或 replay 文件。"
        )
        self._restart_source()
        if self.current_data_source_kind in (DataSourceKind.BLUETOOTH_SERIAL, DataSourceKind.USB_DEBUG):
            self.set_mode(AppMode.REAL_RUNNING)
        self._update_next_step()

    def disconnect_from_gui(self):
        had_source = self.source is not None
        self._stop_source(silent=False)
        self._drain_runtime_queues()
        self.last_protocol_frame_time = 0.0
        self.last_frame_round = "-"
        self.latest_frame = None
        self.recent_rssi_frames.clear()
        self.rssi3_receive_times.clear()
        self.latest_raw_serial_line = "-"
        self.latest_protocol_raw_line = "-"
        self.latest_non_protocol_line = "-"
        self.last_raw_serial_ts = 0.0
        self.serial_stream_stalled = False
        self.last_valid_live_position = None
        self.latest_filter_decision = "disconnect"
        self.latest_filter_reject_reason = "-"
        self.latest_locator_result_diag = "-"
        self.latest_fallback_result_diag = "-"
        self.latest_filter_input_diag = "-"
        self.latest_filter_output_diag = "-"
        self.latest_output_source = "等待数据"
        self.latest_fallback_reason = "-"
        self.serial_status = "已断开，可重新连接"
        self.connecting = False
        self.stop_requested = False
        self.refresh_paused = False
        if hasattr(self, "pause_btn"):
            self.pause_btn.config(text="暂停刷新")
        if "serial" in self.status_vars:
            self.status_vars["serial"].set(f"串口状态：{self.serial_status}")
        self._set_overview("connection", "连接状态：已断开，可重新连接")
        if self.current_data_source_kind in (DataSourceKind.BLUETOOTH_SERIAL, DataSourceKind.USB_DEBUG):
            self.set_mode(AppMode.REAL_READY if self.current_data_source_kind == DataSourceKind.BLUETOOTH_SERIAL else AppMode.DEBUG)
        self.connection_feedback_var.set(
            "已断开并释放串口状态；如需继续实验，请再次点击“连接 / 开始”。"
            if had_source
            else "当前没有运行中的数据源；可以直接点击“连接 / 开始”。"
        )
        self._update_next_step()

    def start_defense_demo(self):
        """Start a clean, hardware-free demo stream for defense presentation."""
        self.start_virtual_demo("rectangle", "平面轨迹虚拟演示", "plane")

    def start_virtual_demo(self, path_mode, label, preset_key):
        self.switch_mode(AppMode.DEMO_CENTER, page_index=4, data_source_kind=DataSourceKind.SIMULATE_FAKE)
        self._enter_demo_sandbox(preset_key, label)
        self.args.replay = None
        self.args.wireless_port = None
        self.args.wireless = None
        self.args.simulate = True
        self.args.simulate_protocol = "pos3"
        self.args.simulate_path = path_mode
        self.source_type_var.set("虚拟数据")
        self.source_label = self._source_label()
        self._restart_source()
        if "source" in self.status_vars:
            self.status_vars["source"].set(
                f"数据源：simulate 虚拟数据 / {self.args.simulate_path} / POS3"
            )
        self._set_overview("source", f"数据来源：虚拟数据 {self.args.simulate_path}/POS3")
        self._set_overview("connection", "连接状态：虚拟演示运行中")
        self.connection_feedback_var.set(f"当前为虚拟演示模式：{label}，不代表真实硬件实验结果。")
        self._log(
            f"已进入演示沙盒（虚拟数据）：{label}，使用内置信标布局和 POS3 轨迹，不代表真实硬件数据，不会写入真实配置。"
        )
        self._update_next_step()

    def start_replay_demo(self):
        if self.demo_active:
            self._restore_demo_sandbox()
        self.switch_mode(AppMode.DEMO_CENTER, page_index=4, data_source_kind=DataSourceKind.REPLAY_REAL_LOG)
        self.args.simulate = False
        self.args.wireless_port = None
        self.args.wireless = None
        self.args.replay = self.replay_path_var.get().strip() or "rssi3_log.csv"
        self.source_type_var.set("离线回放")
        self.source_label = self._source_label()
        self._restart_source()
        self._set_overview("source", f"数据来源：真实数据回放 {self.args.replay}")
        self._set_overview("connection", "连接状态：正在回放真实日志")
        self.connection_feedback_var.set("当前为真实数据回放，用于现场蓝牙不稳定时兜底。")
        self._log(f"已进入真实数据回放：{self.args.replay}")

    def stop_demo_and_home(self):
        self._stop_source(silent=True)
        self._drain_runtime_queues()
        if self.demo_active:
            self._restore_demo_sandbox()
        self.args.simulate = False
        self.args.replay = None
        self.source_label = self._source_label()
        self.switch_mode(AppMode.IDLE, page_index=0, data_source_kind=DataSourceKind.NONE)
        self.connection_feedback_var.set("演示/回放已停止，演示轨迹已清空，真实实验配置已恢复。")
        self._log("演示/回放已退出：虚拟数据源、回放队列和演示轨迹已清理。")

    def refresh_signal_summary(self):
        lines = []
        usable = True
        for anchor in self.anchors:
            if anchor.name == "A4" and self._a4_missing_in_frame(self.latest_frame):
                lines.append(
                    f"{anchor_display_name(anchor)}：已配置但未收到 RSSI；可能下位机仍为 RSSI3 三信标输出，三信标定位仍可继续。"
                )
                continue
            counts = self.stats.state_counts.get(anchor.name, {})
            total = max(1, sum(counts.values()))
            good = counts.get("GOOD", 0)
            weak = counts.get("WEAK", 0)
            lost = counts.get("LOST", 0)
            good_ratio = good / total
            if good_ratio >= 0.6:
                verdict = "绿色/正常：适合采集"
            elif good_ratio + weak / total >= 0.6:
                verdict = "黄色/偏弱：可用但建议靠近或减少遮挡"
                usable = False
            else:
                verdict = "红色/丢失：建议检查电池、距离、遮挡或 MAC"
                usable = False
            lines.append(
                f"{anchor_display_name(anchor)}：{verdict}；GOOD={good}, WEAK={weak}, LOST={lost}, MISS={self.stats.miss_counts.get(anchor.name, 0)}"
            )
        conclusion = "总体结论：适合进入标定采集。" if usable and self.packet_count > 0 else "总体结论：建议先调整信标/串口/遮挡后再采集。"
        self.signal_summary_var.set(conclusion + "\n" + "\n".join(lines))
        self._update_next_step()

    def _update_next_step(self):
        rows = self._read_calibration_record_rows()
        current_points, _current_batches, _fallback_used = self._calibration_point_summaries(rows)
        current_labels = len(current_points)
        if self.current_mode == AppMode.IDLE:
            text = "请选择一个工作台：真实蓝牙定位、信标与场景、标定与修正，或演示与回放。"
        elif self.current_mode == AppMode.CONFIG:
            text = "请核对实体信标标签、MAC 尾号和坐标；保存配置后再进入真实蓝牙定位。"
        elif self.serial_status == "连接失败":
            text = self._serial_open_failure_next_step()
        elif self.current_mode == AppMode.REAL_READY:
            text = "请确认蓝牙虚拟串口号，例如 COM8，然后点击“连接 / 开始”。"
        elif self.current_mode == AppMode.DEMO_RUNNING and self.current_data_source_kind == DataSourceKind.NONE:
            text = "请选择：真实蓝牙演示、真实数据回放，或虚拟轨迹兜底。虚拟数据不会代表真实硬件。"
        elif self.current_mode == AppMode.DEMO_RUNNING and self.current_data_source_kind == DataSourceKind.SIMULATE_FAKE:
            text = "当前为虚拟轨迹兜底；如果要展示真实结果，请切换到真实蓝牙演示或真实数据回放。"
        elif self.current_mode == AppMode.DEMO_RUNNING and self.current_data_source_kind == DataSourceKind.REPLAY_REAL_LOG:
            text = "当前为真实日志回放；可用于现场硬件不稳时复现历史实验数据。"
        elif not self.anchors:
            text = "请先在“配置”页启用至少 3 个信标，并填写区域尺寸。"
        elif self.serial_status in ("未连接", "串口错误"):
            text = "请先连接蓝牙串口并确认有 RSSI3/RSSI4/POS3 数据；USB COM6 仅作为高级调试备用。"
        elif self.serial_status == "无数据":
            text = "串口已打开但无数据：检查 COM、烧录程序、开发板 RESET、串口占用。"
        elif self.serial_status == "串口已打开，但数据断流":
            text = "串口线程仍在，但 RSSI4/RSSI3 协议帧已断流：请点击“断开”后重连；必要时按 STM32 RESET 或重连 Windows 蓝牙。"
        elif self.serial_status == "收到非协议数据":
            text = "串口有数据但不是 RSSI3/RSSI4/POS3：检查波特率、协议前缀或 STM32 程序版本。"
        elif current_labels < 3:
            text = f"请采集至少 3 个不同真实位置的校准样本；当前 {current_labels} 个，还差 {3 - current_labels} 个。建议 9 点，每点 5-10 帧。"
        elif self._a4_missing_in_frame(self.latest_frame):
            text = "蓝牙已连接，RSSI 数据正常；当前只收到 A1/A2/A3，A4 暂未参与实时定位。若要四信标定位，需要下位机输出 A4 字段。"
        elif self.latest_position and self.latest_position.get("track_break"):
            text = "定位跳变较大：建议补采校准样本、使用残差修正，或提高显示平滑。"
        else:
            text = "可以进入实时定位；若轨迹不准，进入定位校准页补充残差修正样本。"
        self.next_step_var.set("下一步：" + text)

    def generate_grid_points(self):
        try:
            size = int(self.grid_size_var.get())
        except ValueError:
            size = 3
        size = max(3, min(5, size))
        width = self.wall_width
        height = self.wall_height
        self.grid_points = []
        index = 1
        for row in range(size):
            z = height * row / max(1, size - 1)
            for col in range(size):
                x = width * col / max(1, size - 1)
                self.grid_points.append(
                    {"label": f"P{index:03d}", "x": round(x, 1), "z": round(z, 1), "grid_size": f"{size}x{size}"}
                )
                index += 1
        self.grid_index = 0
        self._apply_current_grid_point()
        self._log(f"已生成 {size}x{size} 标定网格，共 {len(self.grid_points)} 个点。")
        self.locator.reset()
        self._redraw_2d_preview()
        self._refresh_calibration_wizard_ui()

    def _apply_current_grid_point(self):
        if not self.grid_points:
            self.current_target = None
            return
        point = self.grid_points[self.grid_index]
        self.cal_label_var.set(point["label"])
        self.cal_x_var.set(str(point["x"]))
        self.cal_z_var.set(str(point["z"]))
        if is_free_space_area(SURFACE_AREA_TYPE) and not str(self.cal_y_var.get()).strip():
            self.cal_y_var.set(str(DEFAULT_Y))
        self.current_target = (point["label"], point["x"], point["z"])
        v_axis = self._surface_v_axis_label()
        self.cal_progress_var.set(f"当前目标：{point['label']}  X={point['x']}  {v_axis}={point['z']}")
        self.cal_instruction_var.set(
            f"请把开发板放到图中紫色高亮点 {point['label']}："
            f"距离定位区域左边 {point['x']:.1f}cm，{v_axis} 方向距离起点 {point['z']:.1f}cm。"
            "保持静止后点击“开始采集校准样本”。"
        )
        if "target" in self.status_vars:
            self.status_vars["target"].set(
                f"当前目标点：{point['label']} X={point['x']:.1f}, {v_axis}={point['z']:.1f} [{self.grid_index + 1}/{len(self.grid_points)}]"
            )
        self.plot_dirty = True
        self._redraw_2d_preview()
        self._refresh_calibration_wizard_ui()

    def prev_grid_point(self):
        if not self.grid_points:
            self.generate_grid_points()
            return
        self.grid_index = max(0, self.grid_index - 1)
        self._apply_current_grid_point()
        self._refresh_calibration_wizard_ui()

    def next_grid_point(self):
        if not self.grid_points:
            self.generate_grid_points()
            return
        self.grid_index = min(len(self.grid_points) - 1, self.grid_index + 1)
        self._apply_current_grid_point()
        self._refresh_calibration_wizard_ui()

    def skip_current_grid_point(self):
        if not self.grid_points:
            self.cal_quality_var.set("尚未生成网格，请先点击“生成网格”。")
            self._refresh_calibration_wizard_ui()
            return
        point = self.grid_points[self.grid_index]
        self._log(f"跳过标定点 {point['label']}：X={point['x']:.1f}, {self._surface_v_axis_label()}={point['z']:.1f}")
        self.next_grid_point()

    def _current_grid_meta(self):
        if not self.grid_points:
            return "", "", ""
        point = self.grid_points[self.grid_index]
        return str(self.grid_index + 1), point.get("grid_size", ""), point["label"]

    def _start_csv_if_needed(self):
        if self.args.replay:
            return
        if self.csv_file:
            return
        csv_path = Path(self.args.csv)
        if not csv_path.is_absolute():
            csv_path = Path(__file__).resolve().parent / csv_path
        self.csv_file = csv_path.open("w", newline="", encoding="utf-8-sig")
        self.csv_writer = csv.DictWriter(self.csv_file, fieldnames=POSITION_CSV_FIELDS)
        self.csv_writer.writeheader()
        self.log_queue.put(f"Position CSV: {csv_path}")

    def _start_source(self):
        if self.source and self.source.is_alive():
            self.last_source_stop_diag = "已有数据源运行，未重复启动"
            return
        self.stop_event.clear()
        source_id = self.active_source_id
        if self.args.replay:
            self.source = ReplaySource(
                self.args.replay,
                self.args.replay_interval,
                self.data_queue,
                self.stop_event,
                self.log_queue,
                self.done_queue,
                source_id=source_id,
            )
        elif self.args.simulate:
            self.source = SimulateSource(
                self.args.simulate_interval,
                self.args.simulate_path,
                self.args.simulate_protocol,
                self.data_queue,
                self.stop_event,
                self.log_queue,
                self.done_queue,
                source_id=source_id,
            )
        elif self.args.wireless_port:
            self.last_source_port = self.args.wireless_port
            self.source = SerialSource(
                "serial_wireless",
                self.args.wireless_port,
                self.args.baudrate,
                self.data_queue,
                self.stop_event,
                self.log_queue,
                self.done_queue,
                source_id=source_id,
            )
        elif self.args.wireless:
            self.source = WirelessSource(
                self.args.wireless,
                self.data_queue,
                self.stop_event,
                self.log_queue,
                self.done_queue,
                source_id=source_id,
            )
        else:
            self.last_source_port = self.args.port
            self.source = SerialSource(
                "serial_usb",
                self.args.port,
                self.args.baudrate,
                self.data_queue,
                self.stop_event,
                self.log_queue,
                self.done_queue,
                source_id=source_id,
            )
        self.last_source_stop_diag = f"正在启动 {self.source.__class__.__name__} id={source_id}"
        self.source.start()

    def _restart_source(self):
        if self.connecting:
            self.connection_feedback_var.set("已有连接尝试正在进行，请等待结果或先点击“断开”。")
            self._log("重连已忽略：正在连接中，避免重复打开同一个 COM 口。")
            return
        self._stop_source(silent=True, wait_timeout=3.5)
        if self.source is not None and self.source.is_alive():
            self.connection_feedback_var.set("旧串口线程仍在释放 COM 口，请稍等后再连接。")
            self._log("重连已暂停：旧数据源线程仍在运行，避免重复打开同一个 COM 口。")
            return
        self._drain_runtime_queues()
        self._reset_live_position_state("source_restart")
        self.refresh_paused = False
        if hasattr(self, "pause_btn"):
            self.pause_btn.config(text="暂停刷新")
        self.serial_status = "正在连接"
        self.serial_open_failed = False
        self.last_serial_error_message = ""
        self.connection_attempt_id += 1
        self.active_source_id = self.connection_attempt_id
        self.connecting = True
        self.stop_requested = False
        self.last_source_open_time = "-"
        self.last_source_close_time = "-"
        self.last_source_open_ts = 0.0
        self.last_source_close_ts = 0.0
        self.latest_filter_decision = "waiting_for_frame"
        self.latest_filter_reject_reason = "-"
        self.last_source_stop_diag = f"正在启动新数据源 id={self.active_source_id}"
        if "serial" in self.status_vars:
            self.status_vars["serial"].set("串口状态：正在连接")
        self._set_overview("connection", "连接状态：正在连接")
        self.stop_event = threading.Event()
        self._start_csv_if_needed()
        self._start_source()
        if self.source is not None and self.source.is_alive():
            self.last_source_stop_diag = f"{self.source.__class__.__name__} 线程已启动 id={self.active_source_id}"
        else:
            self.last_source_stop_diag = "数据源线程未能启动"
            self.serial_status = "启动失败"
            self.connecting = False
            self.source = None
            if "serial" in self.status_vars:
                self.status_vars["serial"].set("串口状态：启动失败")
            self._set_overview("connection", "连接状态：启动失败")

    def _stop_source(self, silent=False, wait_timeout=2.2):
        old_source = self.source
        if old_source is None:
            self.last_source_stop_diag = "无运行数据源"
            self.connecting = False
            self.stop_requested = False
            if not silent:
                self.connection_feedback_var.set("当前没有运行中的数据源。")
            return
        self.stop_requested = True
        self.stop_event.set()
        if hasattr(old_source, "stop_event"):
            old_source.stop_event.set()
        if old_source and old_source.is_alive() and old_source is not threading.current_thread():
            old_source.join(timeout=wait_timeout)
        still_alive = bool(old_source and old_source.is_alive())
        if still_alive:
            self.source = old_source
            self.last_source_stop_diag = f"{old_source.__class__.__name__} 停止超时，等待线程释放端口"
            self.connecting = False
            if not silent:
                self.connection_feedback_var.set("已请求断开，但串口线程仍在释放端口；请稍等后再重连。")
                self.log_queue.put(self.last_source_stop_diag)
            return
        self.source = None
        self.connecting = False
        self.stop_requested = False
        self.last_disconnect_time = time.strftime("%H:%M:%S")
        self.last_source_close_time = self.last_disconnect_time
        self.last_source_close_ts = time.time()
        self.last_source_stop_diag = f"{old_source.__class__.__name__} 已停止，端口应已释放"
        self.serial_status = "已断开，可重新连接"
        self.refresh_paused = False
        if hasattr(self, "pause_btn"):
            self.pause_btn.config(text="暂停刷新")
        if "serial" in self.status_vars:
            self.status_vars["serial"].set(f"串口状态：{self.serial_status}")
        self._set_overview("connection", "连接状态：已断开，可重新连接")
        if not silent:
            self.connection_feedback_var.set("已请求断开数据源。若要重新连接，请再次点击“连接 / 开始”。")
            self.log_queue.put("Data source stop requested.")

    def _poll_queues(self):
        for _ in range(80):
            try:
                frame = self.data_queue.get_nowait()
            except queue.Empty:
                break
            frame_source_id = frame.get("SOURCE_ID")
            if self._is_stale_source_id(frame_source_id):
                continue
            self._handle_frame(frame)

        for _ in range(10):
            try:
                done_item = self.done_queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(done_item, tuple):
                done_source, done_source_id = done_item
            else:
                done_source, done_source_id = done_item, None
            if self._is_stale_source_id(done_source_id):
                self._log(f"忽略旧数据源结束消息：{done_source} id={done_source_id}, active={self.active_source_id}")
                continue
            self.connecting = False
            self.stop_requested = False
            self.last_source_close_time = time.strftime("%H:%M:%S")
            self.last_source_close_ts = time.time()
            if self.source is not None and not self._is_source_alive():
                self.source = None
            if self.args.replay:
                self._log_summary()

        for _ in range(40):
            try:
                message = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self._process_log_message(message)

        self._update_serial_stream_health()
        self.root.after(80, self._poll_queues)

    def _should_log_raw_serial_line(self, raw_line):
        text = str(raw_line or "").strip()
        upper = text.upper()
        now = time.time()
        is_dbg = upper.startswith("DBG,") or upper.startswith("[INIT]") or upper.startswith("AT")
        is_important = any(token in upper for token in ("ERROR", "WARN", "OPEN", "CLOSED", "FAIL"))
        if is_dbg:
            self.dbg_lines_total += 1
        else:
            self.other_non_protocol_lines += 1
        if is_important:
            return True
        if is_dbg:
            if now - self.last_dbg_log_emit_ts >= 4.0:
                self.last_dbg_log_emit_ts = now
                return True
            self.dbg_lines_throttled += 1
            return False
        self.dbg_lines_throttled += 1
        return False

    def _process_log_message(self, message):
        source_id, message = self._unpack_source_message(message)
        if self._is_stale_source_id(source_id):
            if (
                message.startswith("SERIAL_STATUS:")
                or message.startswith("Serial source error:")
                or message.startswith("AVAILABLE_COM_PORTS:")
            ):
                self._log(f"忽略旧数据源消息 id={source_id}: {message}")
                return
        if message.startswith("SERIAL_STATUS:"):
            status = message.split(":", 2)
            code = status[1] if len(status) > 1 else ""
            if code == "OPEN":
                port = status[2] if len(status) > 2 else ""
                self.serial_open_failed = False
                self.last_serial_error_message = ""
                self.connecting = False
                self.stop_requested = False
                self.last_source_port = port
                self.last_source_open_time = time.strftime("%H:%M:%S")
                self.last_source_open_ts = time.time()
                self.serial_status = f"已打开 {port}"
                self.last_source_stop_diag = f"串口已打开：{port} id={source_id if source_id is not None else self.active_source_id}"
                self.refresh_paused = False
                if hasattr(self, "pause_btn"):
                    self.pause_btn.config(text="暂停刷新")
                self.connection_feedback_var.set(f"已打开 {port}，正在等待 RSSI3/RSSI4/POS3 数据。")
            elif code == "CLOSE_OK":
                port = status[2] if len(status) > 2 else self.last_source_port
                self.last_source_port = port or self.last_source_port
                self.last_source_close_time = time.strftime("%H:%M:%S")
                self.last_source_close_ts = time.time()
                self.last_source_stop_diag = f"串口已关闭并释放：{self.last_source_port}"
            elif code == "NO_DATA":
                if self._protocol_seen_recently(8.0):
                    return
                self.serial_status = "串口已打开，但数据断流" if self.last_protocol_frame_time > 0 else "无数据"
                self.serial_stream_stalled = True
                self.connection_feedback_var.set(
                    "串口已打开但 5 秒内没有收到新的 RSSI3/RSSI4/POS3：建议点击“断开”后重连，或按 STM32 RESET；也请检查蓝牙虚拟串口是否已释放。"
                )
            elif code == "NON_PROTOCOL":
                if self._protocol_seen_recently(8.0):
                    return
                self.serial_status = "收到非协议数据"
                self.connection_feedback_var.set(
                    "已收到串口数据，但不是 RSSI3/RSSI4/POS3。请查看最近 raw 数据，确认协议前缀和波特率。"
                )
            elif code == "ERROR":
                if self._is_source_alive() and self._protocol_seen_recently(2.0):
                    self._log("忽略旧串口线程的 ERROR 状态：当前数据源仍在接收协议帧。")
                    return
                port = status[2] if len(status) > 2 and status[2] else self._current_serial_port_label()
                self._mark_serial_open_failed(port, source_id=source_id)
            elif code == "CLOSED":
                if self._is_source_alive() and self._protocol_seen_recently(2.0):
                    self._log("忽略旧串口线程的 CLOSED 状态：当前数据源仍在接收协议帧。")
                    return
                self.connecting = False
                self.stop_requested = False
                self.last_source_close_time = time.strftime("%H:%M:%S")
                self.last_source_close_ts = time.time()
                if self.serial_open_failed:
                    if self.source is None or not self._is_source_alive():
                        self.source = None
                    if "serial" in self.status_vars:
                        self.status_vars["serial"].set(f"串口状态：连接失败（{self._current_serial_port_label()}）")
                    hint = self._serial_error_hint(self.last_serial_error_message)
                    self._set_overview("connection", f"{self._serial_open_failure_text()}原因判断：{hint}。")
                    self._refresh_calibration_wizard_ui()
                    return
                self.serial_status = "已断开，可重新连接"
                self.last_disconnect_time = time.strftime("%H:%M:%S")
                if self.source is None or not self._is_source_alive():
                    self.source = None
                    self.last_source_stop_diag = "串口线程已关闭，COM 应已释放"
                self.connection_feedback_var.set("串口已关闭并释放，可重新点击“连接 / 开始”。")
            if "serial" in self.status_vars:
                self.status_vars["serial"].set(f"串口状态：{self.serial_status}")
            self._set_overview("connection", f"连接状态：{self.serial_status}")
            self._refresh_calibration_wizard_ui()
            return
        if message.startswith("Serial source error:"):
            raw_error = message.split(":", 1)[1].strip()
            port = self._current_serial_port_label()
            self._mark_serial_open_failed(port, raw_error=raw_error, source_id=source_id)
            self._log(message)
            self._update_next_step()
            return
        if message.startswith("AVAILABLE_COM_PORTS:"):
            self.available_ports = message.split(":", 1)[1].strip() or "-"
            if "ports" in self.status_vars:
                self.status_vars["ports"].set(f"可用COM：{self.available_ports}")
            self._log(f"当前可用 COM：{self.available_ports}")
            return
        if message.startswith("RAW_SERIAL:"):
            self.serial_lines_total += 1
            raw_line = message.split(":", 1)[1]
            self.latest_raw_serial_line = raw_line
            self.latest_non_protocol_line = raw_line
            self.last_raw_serial_ts = time.time()
            self.recent_raw_lines.append(raw_line)
            if hasattr(self, "raw_preview_var"):
                self.raw_preview_var.set("\n".join(self.recent_raw_lines) or "-")
            if self._should_log_raw_serial_line(raw_line):
                self._log(f"非协议串口数据：{raw_line}")
            return
        if message.startswith("SERIAL_RAW_SEEN:"):
            raw_line = message.split(":", 1)[1]
            self.latest_raw_serial_line = raw_line
            self.last_raw_serial_ts = time.time()
            return
        self._log(message)

    def _update_serial_stream_health(self):
        if not self._is_source_alive() or self.connecting or self.serial_open_failed:
            return
        if self.current_data_source_kind not in (DataSourceKind.BLUETOOTH_SERIAL, DataSourceKind.USB_DEBUG):
            return
        now = time.time()
        stale = False
        if self.last_protocol_frame_time > 0:
            stale = now - self.last_protocol_frame_time >= 5.0
        elif self.last_source_open_ts > 0:
            stale = now - self.last_source_open_ts >= 5.0
        if not stale:
            return
        if self.serial_status != "串口已打开，但数据断流":
            self.serial_status = "串口已打开，但数据断流"
            self.serial_stream_stalled = True
            self.last_source_stop_diag = (
                "串口线程仍存活，但协议帧超过5秒未更新；建议断开重连或按 STM32 RESET"
            )
            message = (
                "串口已打开，但 RSSI3/RSSI4/POS3 数据断流。请点击“断开”后重新连接；"
                "若仍无数据，请按 STM32 RESET、断开并重连 Windows 蓝牙，或检查 COM8 是否被占用。"
            )
            self.connection_feedback_var.set(message)
            self._set_overview("connection", "连接状态：串口已打开，但数据断流")
            if "serial" in self.status_vars:
                self.status_vars["serial"].set(f"串口状态：{self.serial_status}")
            if now - self.last_stream_stall_log_ts > 10.0:
                self._log(message)
                self.last_stream_stall_log_ts = now
            self._update_next_step()
        elif now - self.last_stream_stall_log_ts > 30.0:
            self._log("串口数据仍处于断流状态：线程存活但没有新的协议帧。")
            self.last_stream_stall_log_ts = now

    def _handle_frame(self, frame):
        self.serial_lines_total += 1
        self.protocol_frame_count += 1
        receive_time = time.time()
        self.last_handle_frame_ts = receive_time
        self.latest_frame = frame
        self.last_protocol = frame.get("PROTOCOL", "RSSI3")
        self.latest_protocol_raw_line = frame.get("RAW_LINE", "-")
        self.latest_raw_serial_line = self.latest_protocol_raw_line
        self.last_raw_serial_ts = receive_time
        self.serial_stream_stalled = False
        self.last_protocol_frame_time = receive_time
        self.last_frame_round = frame.get("ROUND", "-")
        self.latest_locator_name_diag = getattr(self.args, "locator", "-")
        if is_rssi_protocol(self.last_protocol):
            self.serial_open_failed = False
            self.connecting = False
            self.stop_requested = False
            self.rssi3_frame_count += 1
            self.rssi3_receive_times.append(receive_time)
            self.serial_status = f"正常接收 {self.last_protocol}"
        elif self.last_protocol == "POS3":
            self.serial_open_failed = False
            self.connecting = False
            self.stop_requested = False
            self.serial_status = "正常接收 POS3"
        if "serial" in self.status_vars:
            self.status_vars["serial"].set(f"串口状态：{self.serial_status}")
        self.connection_feedback_var.set(
            f"正在接收 {self.last_protocol}，最近一帧 ROUND={frame.get('ROUND', '-')}。"
        )
        self._set_overview("source", f"数据来源：{self._human_source_label()}")
        self._set_overview("connection", f"连接状态：{self.serial_status}")
        if is_rssi_protocol(self.last_protocol):
            self.recent_rssi_frames.append(frame)
            self._capture_calibration_frame(frame)
            self._capture_distance_model_frame(frame)
            self._capture_batch_distance_model_frame(frame)
        candidate_result = self._locate_frame(frame)
        self.latest_unfiltered_locator_result = candidate_result.copy() if isinstance(candidate_result, dict) else None
        self.latest_raw_locator_pos_diag = self._format_position_diag(candidate_result)
        self.latest_filter_input_diag = self._format_position_diag(candidate_result)
        result = self._filter_live_position(candidate_result, frame)
        self.latest_filter_output_diag = self._format_position_diag(result)
        self.packet_count += 1
        self.stats.update(frame, result)
        if result is not None:
            self.latest_position_valid = True
            self.latest_position = result
            self.latest_position_frame_id = self.packet_count
            self.position_update_count += 1
            self.last_position_update_ts = time.time()
            self.last_position_update_time = time.strftime("%H:%M:%S")
            self.last_position_reason = "已生成有效位置"
            self.latest_raw_position_diag = (
                f"wall=({result.get('wall_x', 0.0):.1f},{result.get('wall_z', 0.0):.1f}), "
                f"pos3=({result.get('pos_x', 0.0):.1f},{result.get('pos_y', 0.0):.1f},{result.get('pos_z', 0.0):.1f}), "
                f"alg={result.get('algorithm', '-')}"
            )
            self.pending_track_break = bool(result["track_break"])
            if self.follow_robot:
                self.scene.pan_to(result)
            self._write_position_csv(frame, result)
        else:
            self.latest_position_valid = False
            if candidate_result is None:
                self.last_position_reason = self._position_failure_reason(frame)
            self.latest_raw_position_diag = "-"
            self._write_position_csv(frame, None)

        self._update_status(frame, result)
        self._redraw_2d_preview()
        self._update_next_step()
        if self.packet_count % 10 == 1:
            status = result["status"] if result else "insufficient anchors"
            self._log(f"{self.last_protocol} ROUND={frame.get('ROUND', '-')} status={status}")
        self.plot_dirty = True

    def _filter_live_position(self, candidate_pos, frame_info=None):
        """Protect the live RSSI3 display path from single-frame RSSI spikes."""
        self.last_filter_ts = time.time()
        self.latest_filter_decision = "start"
        self.latest_filter_reject_reason = "-"
        if candidate_pos is None:
            self.latest_filter_decision = "reject:no_result"
            self.latest_filter_reject_reason = "candidate_pos is None"
            return None
        frame_info = frame_info or {}
        if not (
            is_rssi_frame(frame_info)
            and self.current_data_source_kind in (DataSourceKind.BLUETOOTH_SERIAL, DataSourceKind.USB_DEBUG)
        ):
            self.latest_filter_decision = "pass:not_live_serial"
            return candidate_pos

        numeric = {}
        for key in ("pos_x", "pos_y", "pos_z"):
            try:
                value = float(candidate_pos.get(key))
            except (TypeError, ValueError):
                self.last_position_reason = f"丢弃无效定位点：{key} 不是有效数字"
                self.latest_filter_decision = "reject:invalid"
                self.latest_filter_reject_reason = self.last_position_reason
                return None
            if not math.isfinite(value):
                self.last_position_reason = f"丢弃无效定位点：{key} 为 NaN/Inf"
                self.latest_filter_decision = "reject:invalid"
                self.latest_filter_reject_reason = self.last_position_reason
                return None
            numeric[key] = value

        wall_x = float(candidate_pos.get("wall_x", numeric["pos_x"]))
        wall_z = float(candidate_pos.get("wall_z", numeric["pos_z"]))
        if not (math.isfinite(wall_x) and math.isfinite(wall_z)):
            self.last_position_reason = "丢弃无效定位点：表面坐标为 NaN/Inf"
            self.latest_filter_decision = "reject:invalid"
            self.latest_filter_reject_reason = self.last_position_reason
            return None

        algorithm = str(candidate_pos.get("algorithm", ""))
        flexible_algorithm = (
            algorithm.startswith("geometric_rssi")
            or algorithm.startswith("geometric_3d_rssi")
            or algorithm.startswith("fusion_rssi")
        )
        if flexible_algorithm:
            buffer_cm = max(500.0, float(self.wall_width or 0.0) * 5.0, float(self.wall_height or 0.0) * 5.0)
        else:
            buffer_cm = max(200.0, float(self.wall_width or 0.0) * 2.0, float(self.wall_height or 0.0) * 2.0)
        if wall_x < -buffer_cm or wall_x > self.wall_width + buffer_cm:
            self.last_position_reason = f"丢弃越界定位点：X={wall_x:.1f}cm 超出实验区域"
            self.latest_filter_decision = "reject:out_of_area"
            self.latest_filter_reject_reason = self.last_position_reason
            return None
        if wall_z < -buffer_cm or wall_z > self.wall_height + buffer_cm:
            self.last_position_reason = f"丢弃越界定位点：V/Z={wall_z:.1f}cm 超出实验区域"
            self.latest_filter_decision = "reject:out_of_area"
            self.latest_filter_reject_reason = self.last_position_reason
            return None
        if (
            is_ground_area(SURFACE_AREA_TYPE)
            and not algorithm.startswith("geometric_3d_rssi")
            and not algorithm.startswith("fusion_rssi")
            and abs(numeric["pos_z"]) > buffer_cm
        ):
            self.last_position_reason = f"丢弃越界定位点：地面模式 Z={numeric['pos_z']:.1f}cm 异常"
            self.latest_filter_decision = "reject:ground_z"
            self.latest_filter_reject_reason = self.last_position_reason
            return None

        last_valid = self.last_valid_live_position
        filter_alpha = 0.30
        self.position_jump_cm = "0.00" if last_valid is None else self.position_jump_cm
        self.stationary_state = "tracking"
        self.hold_reason = "-"
        if last_valid is not None:
            dx = numeric["pos_x"] - last_valid.get("pos_x", numeric["pos_x"])
            dy = numeric["pos_y"] - last_valid.get("pos_y", numeric["pos_y"])
            dz = numeric["pos_z"] - last_valid.get("pos_z", numeric["pos_z"])
            jump = math.sqrt(dx * dx + dy * dy + dz * dz)
            self.position_jump_cm = f"{jump:.2f}"
            last_algorithm = str(last_valid.get("algorithm", ""))
            algorithm_changed_to_flexible = flexible_algorithm and not last_algorithm.startswith(algorithm.split("_fallback")[0])
            if flexible_algorithm:
                max_jump_cm = max(500.0, float(self.wall_width or 0.0) * 5.0, float(self.wall_height or 0.0) * 5.0)
            else:
                max_jump_cm = max(180.0, float(self.wall_width or 0.0) * 2.0, float(self.wall_height or 0.0) * 2.0)
            if jump > max_jump_cm and not flexible_algorithm and not algorithm_changed_to_flexible:
                self.last_position_reason = (
                    f"丢弃异常跳点：单帧跳变 {jump:.1f}cm > {max_jump_cm:.0f}cm"
                )
                self.latest_filter_decision = "reject:jump"
                self.latest_filter_reject_reason = self.last_position_reason
                return None
            diag = math.hypot(float(self.wall_width or 0.0), float(self.wall_height or 0.0))
            tiny_cm = 4.0
            medium_cm = 12.0
            large_cm = max(26.0, diag * 0.32)
            if algorithm_changed_to_flexible:
                self.pending_jump_candidate = None
                self.pending_jump_count = 0
            elif jump <= tiny_cm:
                held = last_valid.copy()
                held["track_break"] = False
                held["hold_position"] = True
                held["stationary_state"] = "stationary_hold"
                held["hold_reason"] = f"movement {jump:.1f}cm <= {tiny_cm:.1f}cm"
                held["position_jump_cm"] = jump
                held["status"] = f"{held.get('status', 'live RSSI')} | stationary hold"
                self.stationary_state = held["stationary_state"]
                self.hold_reason = held["hold_reason"]
                self.latest_filter_decision = "hold:stationary_tiny"
                self.latest_filter_reject_reason = self.hold_reason
                return held
            elif jump <= medium_cm:
                filter_alpha = 0.12
                self.stationary_state = "stationary_slow_ema"
                self.hold_reason = f"movement {jump:.1f}cm uses slow EMA"
                self.pending_jump_candidate = None
                self.pending_jump_count = 0
            elif jump > large_cm:
                candidate_key = (numeric["pos_x"], numeric["pos_y"], numeric["pos_z"])
                if self.pending_jump_candidate is not None:
                    pdx = candidate_key[0] - self.pending_jump_candidate[0]
                    pdy = candidate_key[1] - self.pending_jump_candidate[1]
                    pdz = candidate_key[2] - self.pending_jump_candidate[2]
                    pending_delta = math.sqrt(pdx * pdx + pdy * pdy + pdz * pdz)
                else:
                    pending_delta = float("inf")
                if pending_delta <= max(8.0, large_cm * 0.35):
                    self.pending_jump_count += 1
                else:
                    self.pending_jump_candidate = candidate_key
                    self.pending_jump_count = 1
                if self.pending_jump_count < 2:
                    held = last_valid.copy()
                    held["track_break"] = False
                    held["hold_position"] = True
                    held["stationary_state"] = "pending_jump_confirm"
                    held["hold_reason"] = (
                        f"jump {jump:.1f}cm needs confirmation {self.pending_jump_count}/2"
                    )
                    held["position_jump_cm"] = jump
                    held["status"] = f"{held.get('status', 'live RSSI')} | jump pending"
                    self.stationary_state = held["stationary_state"]
                    self.hold_reason = held["hold_reason"]
                    self.latest_filter_decision = "hold:pending_jump"
                    self.latest_filter_reject_reason = self.hold_reason
                    return held
                filter_alpha = 0.42
                self.stationary_state = "confirmed_move"
                self.hold_reason = f"jump {jump:.1f}cm confirmed by {self.pending_jump_count} frames"
                self.pending_jump_candidate = None
                self.pending_jump_count = 0
            else:
                filter_alpha = 0.20
                self.stationary_state = "moving_slow_ema"
                self.hold_reason = f"movement {jump:.1f}cm uses moderate EMA"
                self.pending_jump_candidate = None
                self.pending_jump_count = 0

        filtered = candidate_pos.copy()
        if last_valid is None:
            filtered["pos_x"] = numeric["pos_x"]
            filtered["pos_y"] = numeric["pos_y"]
            filtered["pos_z"] = (
                numeric["pos_z"]
                if algorithm.startswith("geometric_3d_rssi") or algorithm.startswith("fusion_rssi")
                else 0.0 if is_ground_area(SURFACE_AREA_TYPE) else numeric["pos_z"]
            )
            filtered["wall_x"] = wall_x
            filtered["wall_z"] = wall_z
        else:
            alpha = filter_alpha
            filtered["pos_x"] = last_valid["pos_x"] * (1.0 - alpha) + numeric["pos_x"] * alpha
            filtered["pos_y"] = last_valid["pos_y"] * (1.0 - alpha) + numeric["pos_y"] * alpha
            filtered["pos_z"] = last_valid["pos_z"] * (1.0 - alpha) + numeric["pos_z"] * alpha
            filtered["wall_x"] = last_valid.get("wall_x", wall_x) * (1.0 - alpha) + wall_x * alpha
            filtered["wall_z"] = last_valid.get("wall_z", wall_z) * (1.0 - alpha) + wall_z * alpha
            if (
                is_ground_area(SURFACE_AREA_TYPE)
                and not algorithm.startswith("geometric_3d_rssi")
                and not algorithm.startswith("fusion_rssi")
            ):
                filtered["pos_z"] = 0.0

        filtered["track_break"] = False
        filtered["stationary_state"] = self.stationary_state
        filtered["hold_reason"] = self.hold_reason
        filtered["position_jump_cm"] = self.position_jump_cm
        filtered["status"] = f"{filtered.get('status', 'live RSSI')} | live filtered"
        self._apply_coordinate_constraint(filtered, "filter_output")
        self.last_valid_live_position = filtered.copy()
        if not self.latest_filter_decision.startswith("accept:algorithm_first_jump"):
            self.latest_filter_decision = "accept"
            self.latest_filter_reject_reason = "-"
        return filtered

    def _position_failure_reason(self, frame):
        if frame.get("PROTOCOL") == "POS3":
            return "收到 POS3，但缺少 X/Z 字段或字段格式错误"
        enabled_names = {anchor.name for anchor in self.anchors}
        missing_enabled = [name for name in ("A1", "A2", "A3") if name not in enabled_names]
        if missing_enabled:
            return "RSSI数据已收到，但这些核心信标未启用：" + ",".join(missing_enabled)
        usable = 0
        states = []
        for anchor in self.anchors:
            idx = anchor_index(anchor.name)
            rssi = frame.get(f"A{idx}")
            state = frame.get(f"S{idx}", "-")
            valid = str(frame.get(f"V{idx}", "0"))
            if rssi in (None, ""):
                states.append(f"{anchor.name}:帧内缺少A{idx}")
                continue
            if rssi not in (None, "", "MISS") and state != "LOST":
                usable += 1
            states.append(f"{anchor.name}:{state}/V{valid}/RSSI={rssi}")
        if usable < 2:
            return "RSSI正常接收但有效信标少于2个，无法更新定位"
        if self.args.locator in ("fingerprint_knn", "fingerprint", "fusion_rssi"):
            rows = self._read_calibration_record_rows()
            points, _batches, _fallback_used = self._calibration_point_summaries(rows)
            if len(points) < 3:
                return "当前场景校准/残差样本不足，当前算法可能只能输出几何定位或质心兜底；请采集已知真实位置样本"
        if self.args.locator == "geometric_rssi" and usable < 3:
            return "RSSI测距几何定位需要至少3个有效信标；当前有效信标不足，可能会回退质心法：" + "；".join(states)
        if self.args.locator == "geometric_3d_rssi" and usable < 3:
            return "RSSI三维几何定位需要至少3个有效信标；4个信标时三维结果更可靠：" + "；".join(states)
        return "收到数据，但定位器未生成有效位置；请检查 RSSI/CONF/信标状态：" + "；".join(states)

    @staticmethod
    def _is_valid_locator_result(result):
        if result is None:
            return False, "locator 返回 None"
        for key in ("wall_x", "wall_z", "pos_x", "pos_y", "pos_z"):
            try:
                value = float(result.get(key))
            except (TypeError, ValueError):
                return False, f"locator 返回无效坐标：{key}"
            if not math.isfinite(value):
                return False, f"locator 返回 NaN/Inf：{key}"
        status = str(result.get("status", "")).lower()
        if "invalid" in status:
            return False, f"locator 状态无效：{result.get('status')}"
        return True, "-"

    @staticmethod
    def _output_source_label(algorithm):
        algorithm = str(algorithm or "")
        if algorithm.startswith("embedded_pos3"):
            return "POS3直显"
        if "live_rssi_display_fallback" in algorithm:
            return "RSSI质心兜底"
        if "fallback_weighted_centroid" in algorithm or "兜底" in algorithm:
            return "RSSI质心兜底"
        if algorithm.startswith("geometric_3d_rssi"):
            if "fallback" in algorithm:
                return "RSSI三维几何定位兜底"
            return "RSSI三维几何定位"
        if algorithm.startswith("geometric_rssi"):
            return "RSSI测距几何定位"
        if "hybrid:fingerprint" in algorithm:
            return "混合定位：KNN兼容路径"
        if algorithm.startswith("hybrid"):
            return "混合定位"
        if algorithm.startswith("fusion_rssi"):
            return "三维融合定位（推荐）"
        if "fingerprint_knn" in algorithm:
            return "KNN兼容路径"
        if "weighted_centroid" in algorithm or "centroid" in algorithm:
            return "RSSI质心"
        return algorithm or "-"

    def _fallback_reason_for(self, locator_result, invalid_reason):
        configured = getattr(self.args, "locator", "-")
        if configured in ("weighted_centroid", "centroid"):
            return "当前选择质心算法"
        if locator_result is None:
            summary = self.calibration.summary()
            if summary["total"] <= 0:
                return "校准样本库为空"
            if summary["labels"] < 3:
                return "有效校准点不足"
            return "locator 返回 None"
        return invalid_reason or "locator 返回无效"

    def _locate_frame(self, frame):
        self.last_locator_ts = time.time()
        if frame.get("PROTOCOL") == "POS3":
            result = self._position_from_pos3(frame)
            self.latest_locator_valid = result is not None
            self.latest_output_source = self._output_source_label(result.get("algorithm") if result else "")
            self.latest_fallback_reason = "-"
            if result is not None:
                result["output_source"] = self.latest_output_source
                result["fallback_reason"] = self.latest_fallback_reason
                self._apply_surface_mapping(result)
            return result
        locator_result = self.locator.locate(frame)
        self.latest_locator_result_diag = self._format_position_diag(locator_result)
        fallback_result = self._live_rssi_display_fallback(frame)
        self.latest_fallback_result_diag = self._format_position_diag(fallback_result)

        locator_valid, invalid_reason = self._is_valid_locator_result(locator_result)
        self.latest_locator_valid = bool(locator_valid)
        if locator_valid:
            result = locator_result
            self.latest_output_source = self._output_source_label(result.get("algorithm"))
            self.latest_fallback_reason = "-"
        else:
            result = fallback_result
            self.latest_output_source = self._output_source_label(result.get("algorithm") if result else "")
            self.latest_fallback_reason = self._fallback_reason_for(locator_result, invalid_reason)
            if result is not None:
                result["fallback_reason"] = self.latest_fallback_reason
        if result is not None:
            result["output_source"] = self.latest_output_source
            result["fallback_reason"] = self.latest_fallback_reason
            self._apply_surface_mapping(result)
        return result

    def _live_rssi_display_fallback(self, frame):
        """Lenient, frame-by-frame RSSI centroid for visualization when stricter locators reject a frame."""
        usable = []
        for anchor in self.anchors:
            idx = anchor_index(anchor.name)
            if idx is None:
                continue
            rssi = get_float(frame, f"A{idx}")
            if rssi is None:
                continue
            usable.append((anchor, rssi))
        if len(usable) < min(3, max(1, len(self.anchors))):
            self.last_position_reason = "RSSI帧已收到，但可用于兜底显示的信标少于3个"
            return None

        weighted_x = 0.0
        weighted_z = 0.0
        total_weight = 0.0
        for anchor, rssi in usable:
            weight = 10.0 ** ((rssi + 80.0) / 20.0)
            weighted_x += anchor.x * weight
            weighted_z += anchor.z * weight
            total_weight += weight
        if total_weight <= 0.0:
            self.last_position_reason = "RSSI帧已收到，但兜底权重为0"
            return None

        raw_x = weighted_x / total_weight
        raw_z = weighted_z / total_weight
        track_break = False
        if self.latest_position:
            track_break = math.hypot(
                raw_x - self.latest_position.get("wall_x", raw_x),
                raw_z - self.latest_position.get("wall_z", raw_z),
            ) > TRACK_BREAK_DISTANCE
        return {
            "wall_x": raw_x,
            "wall_z": raw_z,
            "pos_x": raw_x,
            "pos_y": DEFAULT_Y,
            "pos_z": raw_z,
            "quality": 35,
            "status": "weak live RSSI display fallback",
            "track_break": track_break,
            "valid_count": len(usable),
            "used_anchors": [anchor.name for anchor, _rssi in usable],
            "algorithm": "weighted_centroid:live_rssi_display_fallback",
        }

    def _apply_surface_mapping(self, result):
        result = self._apply_coordinate_constraint(result, "locate_output")
        self.latest_mapped_position_diag = self._format_position_diag(result)
        return result

    def _apply_coordinate_constraint(self, result, reason):
        if result is None:
            return None
        def _num(key, default):
            try:
                value = float(result.get(key, default))
            except (TypeError, ValueError):
                return default
            return value if math.isfinite(value) else default
        try:
            wall_x = float(result.get("wall_x", result.get("pos_x", 0.0)))
        except (TypeError, ValueError):
            wall_x = 0.0
        if not math.isfinite(wall_x):
            wall_x = 0.0
        try:
            wall_z = float(result.get("wall_z", result.get("pos_z", 0.0)))
        except (TypeError, ValueError):
            wall_z = 0.0
        if not math.isfinite(wall_z):
            wall_z = 0.0
        changed = False
        details = []
        if is_ground_area(SURFACE_AREA_TYPE):
            # Ground mode is an X/Y experiment surface displayed at Z=0.
            pos_x = wall_x
            pos_y = wall_z
            pos_z = 0.0
            if (
                abs(_num("pos_x", pos_x) - pos_x) > 1e-6
                or abs(_num("pos_y", pos_y) - pos_y) > 1e-6
                or abs(_num("pos_z", pos_z) - pos_z) > 1e-6
            ):
                changed = True
                details.append("ground:pos_z=0,pos_y=wall_z")
            result["pos_x"] = pos_x
            result["pos_y"] = pos_y
            result["pos_z"] = pos_z
            result["surface_model"] = "ground_constraint"
        elif is_wall_area(SURFACE_AREA_TYPE):
            pos_x = wall_x
            pos_y = DEFAULT_Y
            pos_z = wall_z
            if (
                abs(_num("pos_x", pos_x) - pos_x) > 1e-6
                or abs(_num("pos_y", pos_y) - pos_y) > 1e-6
                or abs(_num("pos_z", pos_z) - pos_z) > 1e-6
            ):
                changed = True
                details.append("wall:pos_y=display_y,pos_z=wall_z")
            result["pos_x"] = pos_x
            result["pos_y"] = pos_y
            result["pos_z"] = pos_z
            result["surface_model"] = "wall_constraint"
        else:
            result["surface_model"] = "free_space_3d"
        result["out_of_area"] = self._is_out_of_area(wall_x, wall_z)
        if not is_free_space_area(SURFACE_AREA_TYPE):
            width = max(0.0, float(self.wall_width or 0.0))
            height = max(0.0, float(self.wall_height or 0.0))
            if width > 0.0 and height > 0.0:
                soft_margin_x = max(20.0, width * 0.5)
                soft_margin_y = max(20.0, height * 0.5)
                hard_margin_x = max(60.0, width * 1.5)
                hard_margin_y = max(60.0, height * 1.5)
                result["inside_sample_area"] = 0.0 <= wall_x <= width and 0.0 <= wall_z <= height
                result["inside_soft_display_area"] = (
                    -soft_margin_x <= wall_x <= width + soft_margin_x
                    and -soft_margin_y <= wall_z <= height + soft_margin_y
                )
                result["inside_hard_safety_area"] = (
                    -hard_margin_x <= wall_x <= width + hard_margin_x
                    and -hard_margin_y <= wall_z <= height + hard_margin_y
                )
                result["soft_display_bounds"] = (
                    -soft_margin_x,
                    width + soft_margin_x,
                    -soft_margin_y,
                    height + soft_margin_y,
                )
                result["hard_safety_bounds"] = (
                    -hard_margin_x,
                    width + hard_margin_x,
                    -hard_margin_y,
                    height + hard_margin_y,
                )
                result["surface_bounds_policy"] = "sample_area_soft_display_area_hard_safety_area"
        result["coordinate_constraint_applied"] = changed
        result["constraint_reason"] = f"{reason};" + (";".join(details) if details else "none")
        self.coordinate_constraint_applied = "是" if changed else "否"
        self.coordinate_constraint_reason = result["constraint_reason"]
        return result

    def _legacy_apply_surface_mapping(self, result):
        algorithm = str(result.get("algorithm", ""))
        if algorithm.startswith("geometric_3d_rssi") or algorithm.startswith("fusion_rssi"):
            result["surface_model"] = "true_3d_rssi"
            result["out_of_area"] = self._is_out_of_area(result.get("wall_x", 0.0), result.get("wall_z", 0.0))
            return result
        px, py, pz = surface_to_pos3(result["wall_x"], result["wall_z"])
        result["pos_x"] = px
        result["pos_y"] = py
        result["pos_z"] = pz
        result["surface_model"] = SURFACE_MODEL
        result["out_of_area"] = self._is_out_of_area(result["wall_x"], result["wall_z"])
        return result

    def _is_out_of_area(self, wall_x, wall_z):
        margin = 1.0
        return (
            wall_x < -margin
            or wall_z < -margin
            or wall_x > self.wall_width + margin
            or wall_z > self.wall_height + margin
        )

    def _position_from_pos3(self, frame):
        x = get_float(frame, "X")
        y = get_float(frame, "Y", DEFAULT_Y)
        z = get_float(frame, "Z")
        if x is None or z is None:
            return None
        quality = get_int(frame, "Q", 80)
        status = frame.get("S", "GOOD")
        source = frame.get("SRC", "STM32")
        track_break = False
        if self.latest_position:
            old_x = self.latest_position.get("pos_x", x)
            old_z = self.latest_position.get("pos_z", z)
            track_break = math.hypot(x - old_x, z - old_z) > TRACK_BREAK_DISTANCE
        return {
            "wall_x": x,
            "wall_z": z,
            "pos_x": x,
            "pos_y": y,
            "pos_z": z,
            "quality": max(0, min(100, quality)),
            "status": f"embedded {status}",
            "track_break": track_break,
            "out_of_area": self._is_out_of_area(x, z),
            "valid_count": len(self.anchors),
            "used_anchors": [anchor.name for anchor in self.anchors],
            "algorithm": f"embedded_pos3:{source}",
        }

    def _append_track(self, point, track_break):
        if track_break or not self.track_segments:
            self.track_segments.append([])
            self._log("Position jump detected; track segment was split.")
        now = time.time()
        if self.thesis_track_start_ts <= 0.0:
            self.thesis_track_start_ts = now
        self.thesis_track_last_ts = now
        self.track_segments[-1].append(point)
        total = sum(len(segment) for segment in self.track_segments)
        while total > MAX_TRACK_POINTS and self.track_segments:
            if self.track_segments[0]:
                self.track_segments[0].pop(0)
                total -= 1
            if not self.track_segments[0] and len(self.track_segments) > 1:
                self.track_segments.pop(0)

    def _write_position_csv(self, frame, result):
        if not self.csv_writer:
            return
        row = {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "protocol": frame.get("PROTOCOL", "RSSI3"),
            "round": get_int(frame, "ROUND"),
            "find": get_int(frame, "FIND"),
            "dur": get_int(frame, "DUR"),
            "wall_x": None,
            "wall_z": None,
            "pos_x": None,
            "pos_y": None,
            "pos_z": None,
            "quality": None,
            "status": "insufficient anchors",
            "algorithm": None,
            "source": frame.get("SOURCE", self.source_label),
            "raw_line": frame.get("RAW_LINE", ""),
        }
        for idx in range(1, 5):
            row[f"A{idx}"] = frame.get(f"A{idx}")
            row[f"V{idx}"] = get_int(frame, f"V{idx}")
            row[f"CONF{idx}"] = get_int(frame, f"CONF{idx}")
            row[f"S{idx}"] = frame.get(f"S{idx}")
        if result is not None:
            row.update(
                {
                    "wall_x": round(result["wall_x"], 2),
                    "wall_z": round(result["wall_z"], 2),
                    "pos_x": round(result["pos_x"], 2),
                    "pos_y": round(result["pos_y"], 2),
                    "pos_z": round(result["pos_z"], 2),
                    "quality": result["quality"],
                    "status": result["status"],
                    "algorithm": result["algorithm"],
                }
            )
        self.csv_writer.writerow(row)
        self.csv_file.flush()

    def _update_status(self, frame, result):
        self.status_vars["mode"].set(f"交互模式：{self.current_mode}")
        self.status_vars["source"].set(
            f"数据源：{frame.get('SOURCE', self.source_label)}"
        )
        self.status_vars["protocol"].set(f"协议类型：{frame.get('PROTOCOL', 'RSSI3')}")
        self.status_vars["round"].set(
            f"ROUND / FIND / DUR: {frame.get('ROUND', '-')} / {frame.get('FIND', '-')} / {frame.get('DUR', '-')} ms"
        )
        for anchor in ANCHORS:
            idx = anchor_index(anchor.name)
            if not anchor.enabled:
                if anchor.name.lower() in self.status_vars:
                    self.status_vars[anchor.name.lower()].set(f"{anchor_display_name(anchor)}：未启用")
                if anchor.name in self.signal_card_vars:
                    self.signal_card_vars[anchor.name].set(f"{anchor_display_name(anchor)}：未启用")
                if anchor.name in self.signal_card_widgets:
                    self.signal_card_widgets[anchor.name].configure(bg="#f1f5f9", fg="#334155")
                continue
            frame_status = self._anchor_frame_status(frame, anchor)
            rssi = frame_status["rssi"]
            conf = frame_status["conf"]
            state = frame_status["state"]
            valid = frame_status["valid"]
            if anchor.name.lower() in self.status_vars:
                if anchor.name == "A4" and not frame_status["has_rssi"]:
                    self.status_vars[anchor.name.lower()].set(
                        f"{anchor_display_name(anchor)}：已配置，未收到 RSSI；协议={frame.get('PROTOCOL', '-')}"
                    )
                else:
                    self.status_vars[anchor.name.lower()].set(
                        f"{anchor_display_name(anchor)}: RSSI={rssi} "
                        f"V={valid} "
                        f"CONF={conf} "
                        f"S={state}"
                    )
            state_cn, bg, fg = self._signal_state_style(state)
            if anchor.name == "A4" and not frame_status["has_rssi"]:
                state_cn, bg, fg = "已配置，未收到 RSSI", "#fef9c3", "#854d0e"
            if anchor.name in self.signal_card_vars:
                if anchor.name == "A4" and not frame_status["has_rssi"]:
                    reason = (
                        "原因：当前 RSSI4 帧未提供有效 A4 字段"
                        if str(frame.get("PROTOCOL", "")).upper() == "RSSI4"
                        else "原因：当前串口帧仍为 RSSI3 三信标字段"
                    )
                    self.signal_card_vars[anchor.name].set(
                        f"{anchor_display_name(anchor)}：已配置，未收到 RSSI\n"
                        f"{reason}"
                    )
                else:
                    self.signal_card_vars[anchor.name].set(
                        f"{anchor_display_name(anchor)}：{state_cn}\n"
                        f"RSSI={rssi}  可信度={conf}  本轮={'收到' if str(valid) == '1' else '沿用/未收到'}"
                    )
            if anchor.name in self.signal_card_widgets:
                self.signal_card_widgets[anchor.name].configure(bg=bg, fg=fg)

        if result is None:
            self.status_vars["wall"].set("表面坐标：定位不足")
            self.status_vars["pos3"].set("表面三维映射：-")
            self.status_vars["quality"].set("定位质量：定位不足")
            self.status_vars["locator"].set(self._locator_status_text(result))
            self._set_overview("position", "当前位置：定位不足")
            self._set_overview("quality", "定位质量：不足")
        else:
            self.status_vars["wall"].set(
                f"表面坐标：U={result['wall_x']:.1f}, V={result['wall_z']:.1f}"
            )
            self.status_vars["pos3"].set(
                f"最终输出 P_final：x={result['pos_x']:.1f}, y={result['pos_y']:.1f}, z={result['pos_z']:.1f}"
            )
            quality_text = self._human_quality(result)
            correction_status = result.get("correction_status")
            corr_note = ""
            if correction_status:
                corr_conf = result.get("correction_confidence", 0.0) or 0.0
                corr_samples = result.get("correction_used_samples", 0)
                corr_note = f" / 残差修正：{correction_status}，{corr_samples}样本，置信度{float(corr_conf) * 100:.0f}%"
            area_note = " / 当前位置超出实验区域，视野已自动扩展" if result.get("out_of_area") else ""
            low_quality_note = ""
            status_lower = str(result.get("status", "")).lower()
            if quality_text in ("不足", "较弱") or "fallback" in status_lower or "兜底" in str(result.get("status", "")):
                low_quality_note = " / 低质量或兜底位置，仅供参考"
            self.status_vars["quality"].set(
                f"定位质量：{quality_text} {result['quality']} / 使用信标={','.join(result['used_anchors'])}{corr_note}{area_note}{low_quality_note}"
            )
            self.status_vars["locator"].set(self._locator_status_text(result))
            self._set_overview(
                "position",
                f"当前位置：X={result['wall_x']:.1f}, Z={result['wall_z']:.1f}",
            )
            self._set_overview("quality", f"定位质量：{quality_text} {result['quality']}{area_note}{low_quality_note}")

        anchor_states = []
        for anchor in self.anchors:
            frame_status = self._anchor_frame_status(frame, anchor)
            state = frame_status["state"]
            if state == "GOOD":
                zh = "正常"
            elif state == "WEAK":
                zh = "偏弱"
            elif state == "LOST":
                zh = "丢失"
            elif anchor.name == "A4" and not frame_status["has_rssi"]:
                zh = "已配置未收到"
            else:
                zh = "未知"
            anchor_states.append(f"{anchor.name}:{zh}")
        self._set_overview("anchors", "信标健康：" + " / ".join(anchor_states))
        self.status_vars["anchors"].set(
            f"启用信标：{len(self.anchors)} / {len(ANCHORS)}\n"
            + "，".join(anchor_display_name(anchor) for anchor in self.anchors)
            + "\n"
            + self._frame_fields_summary(frame)
        )

        total = sum(len(segment) for segment in self.track_segments)
        self.status_vars["track"].set(f"轨迹点：{total}，数据帧：{self.packet_count}")
        self.status_vars["plotdiag"].set(self._diagnostic_text())
        self._update_calibration_status()

    @staticmethod
    def _signal_state_style(state):
        if state == "GOOD":
            return "正常", "#dcfce7", "#166534"
        if state == "WEAK":
            return "偏弱", "#fef9c3", "#854d0e"
        if state == "LOST":
            return "丢失", "#fee2e2", "#991b1b"
        if state == "MISS":
            return "本轮未收到", "#fee2e2", "#991b1b"
        return "等待数据", "#f1f5f9", "#334155"

    def _human_algorithm(self, algorithm):
        algorithm = algorithm or ""
        if algorithm.startswith("embedded_pos3"):
            return "嵌入式 POS3 直显"
        if algorithm.startswith("fusion_rssi"):
            return "三维融合定位（推荐）：P_geo + P_corr + 动态置信度输出 P_final"
        if algorithm.startswith("geometric_3d_rssi"):
            if "fallback" in algorithm:
                return "RSSI三维几何定位：失败后三维质心兜底"
            return "RSSI三维几何定位"
        if algorithm.startswith("geometric_rssi"):
            if "fallback_weighted_centroid" in algorithm:
                return "RSSI测距几何定位：失败后质心兜底"
            return "RSSI测距几何定位"
        if algorithm.startswith("hybrid:fingerprint"):
            return "混合定位：KNN兼容路径"
        if "display_fallback" in algorithm:
            return "实时显示：RSSI质心兜底"
        if "fallback" in algorithm or "兜底" in algorithm:
            return "混合定位：样本不足，当前质心法兜底"
        if algorithm.startswith("fingerprint"):
            return "KNN历史算法（开发者/兼容）"
        if algorithm.startswith("weighted"):
            return "加权质心法"
        return algorithm

    def _locator_status_text(self, result=None):
        rows = self._read_calibration_record_rows()
        points, batches, _fallback_used = self._calibration_point_summaries(rows)
        scene_stats = self._calibration_scene_sample_stats(rows)
        residual_count, residual_invalid = self._residual_sample_summary(rows)
        total = len(batches)
        labels = len(points)
        output_source = self.latest_output_source or "等待数据"
        fallback_active = "是" if "兜底" in output_source else "否"
        residual_enabled = "是" if residual_count > 0 else "否"
        reason = self.latest_fallback_reason if self.latest_fallback_reason != "-" else "locator结果有效"
        actual_algorithm = "-"
        p_line = "P_geo/P_corr/P_final：等待定位结果"
        if result is not None and result.get("algorithm"):
            actual_algorithm = self._human_algorithm(result.get("algorithm"))
            p_line = (
                f"P_geo={result.get('p_geo', '-')}\n"
                f"P_corr={result.get('p_corr', '-')}\n"
                f"P_final=({result.get('pos_x', 0.0):.1f},{result.get('pos_y', 0.0):.1f},{result.get('pos_z', 0.0):.1f})"
            )
        return (
            f"定位算法：\n"
            f"{self._locator_recommendation_text()}\n"
            f"当前配置算法：{self.args.locator}\n"
            f"当前实际输出来源：{output_source}\n"
            f"当前实际输出算法：{actual_algorithm}\n"
            f"{p_line}\n"
            f"残差修正样本：{'已启用' if residual_enabled == '是' else '未启用'}（当前场景可用 {residual_count} 条）\n"
            f"{'当前主要依赖三维几何定位，残差修正样本不足时不会强行修正。' if residual_count <= 0 else '当前会根据残差样本动态生成 P_corr。'}\n"
            f"C_geo={result.get('confidence_geo', '-') if result else '-'} / C_wcl={result.get('confidence_wcl', '-') if result else '-'} / C_corr={result.get('confidence_corr', '-') if result else '-'}\n"
            f"fallback是否接管：{fallback_active}\n"
            f"原因：{reason}\n"
            f"当前场景校准点：{labels}；校准批次：{total}\n"
            "开发者样本兼容信息：\n"
            f"- 精确匹配：{scene_stats['exact_scene_sample_count']} 行\n"
            f"- 布局兼容，可参与：{scene_stats['compatible_scene_sample_count']} 行\n"
            f"- 旧格式兼容，谨慎参与 KNN：{scene_stats['legacy_compatible_sample_count']} 行\n"
            f"- 布局不匹配，不参与：{scene_stats['incompatible_sample_count']} 行\n"
            f"- correction：{scene_stats['correction_rows']} 行\n"
            f"- 残差字段不可用：{residual_invalid} 行"
        )

    @staticmethod
    def _human_quality(result):
        q = result.get("quality", 0)
        status = result.get("status", "")
        if "insufficient" in status or q < 30:
            return "不足"
        if (
            "weak" in status
            or "fallback" in status
            or "兜底" in status
            or "high_residual" in status
            or "low_confidence" in status
            or q < 60
        ):
            return "较弱"
        if "jump" in status:
            return "跳变已平滑"
        return "正常"

    def _surface_v_axis_label(self):
        return "Y" if is_ground_area(SURFACE_AREA_TYPE) else "Z"

    def _surface_coord_label(self):
        return f"X/{self._surface_v_axis_label()}"

    def _calibration_label_sample_count(self, label):
        if not label or not self.calibration.path.exists():
            return 0
        count = 0
        try:
            with self.calibration.path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                for row in reader:
                    if (row.get("label") or "").strip() == label and self._row_matches_current_scene(row):
                        count += 1
        except Exception:
            return 0
        return count

    def _read_calibration_record_rows(self):
        path = self.calibration.path
        if not path.exists():
            return []
        try:
            self.calibration._upgrade_header_if_needed()
            with path.open("r", encoding="utf-8-sig", newline="") as fp:
                reader = csv.DictReader(fp)
                return [(idx, row) for idx, row in enumerate(reader)]
        except Exception as exc:
            self._log(f"读取标定样本失败：{exc}")
            return []

    @staticmethod
    def _row_rssi_summary(row):
        parts = []
        for idx in range(1, 4):
            value = row.get(f"mean_a{idx}") or row.get(f"a{idx}") or "-"
            parts.append(f"A{idx}={value}")
        return " ".join(parts)

    @staticmethod
    def _record_validity_text(row):
        label = (row.get("label") or "").strip()
        if not label:
            return "待检查：缺少点号"
        valid_rssi = 0
        for idx in range(1, 4):
            if row.get(f"mean_a{idx}") not in (None, "") or row.get(f"a{idx}") not in (None, "", "MISS"):
                valid_rssi += 1
        if valid_rssi >= 2:
            return "当前有效"
        return "待检查：RSSI不足"

    def _calibration_records_summary_text(self, rows):
        label_counts = {}
        corrections = 0
        for _idx, row in rows:
            sample_type = (row.get("sample_type") or "").strip()
            label = (row.get("label") or "").strip()
            if sample_type == "correction":
                corrections += 1
                continue
            if label:
                label_counts[label] = label_counts.get(label, 0) + 1
        total = len(rows)
        label_count = len(label_counts)
        if label_count >= 3:
            state = "当前状态：有效目标点已满足，后续 fusion_rssi 可尝试使用残差样本修正定位。"
        else:
            state = f"当前状态：有效目标点不足，还差 {max(0, 3 - label_count)} 个不同位置，仍使用质心法兜底。"
        details = "；".join(f"{label}：{count}组" for label, count in sorted(label_counts.items()))
        if not details:
            details = "暂无标定点样本"
        return (
            f"样本文件：{self.calibration.path}\n"
            f"总样本组：{total}    有效目标点：{label_count}    修正样本：{corrections}\n"
            f"{details}\n{state}"
        )

    @staticmethod
    def _safe_float(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    def _calibration_sample_counts(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        counts = {}
        for _idx, row in rows:
            if (row.get("sample_type") or "").strip() == "correction":
                continue
            label = (row.get("label") or "").strip()
            if label:
                counts[label] = counts.get(label, 0) + 1
        return counts

    def _calibration_sample_health(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        counts = self._calibration_sample_counts(rows)
        grid_labels = [point["label"] for point in self.grid_points]
        labels_for_health = grid_labels or sorted(counts)
        grid_total = max(1, len(labels_for_health))
        sampled = sum(1 for label in labels_for_health if counts.get(label, 0) > 0)
        recommended = 2
        coverage = sampled / grid_total
        density = 0.0
        if labels_for_health:
            density = sum(min(1.0, counts.get(label, 0) / recommended) for label in labels_for_health) / grid_total

        stability_scores = []
        for _idx, row in rows:
            if (row.get("sample_type") or "").strip() == "correction":
                continue
            std_values = [
                self._safe_float(row.get(f"std_a{idx}"))
                for idx in range(1, 5)
                if self._safe_float(row.get(f"std_a{idx}")) is not None
            ]
            miss_values = [
                self._safe_float(row.get(f"miss_a{idx}"))
                for idx in range(1, 5)
                if self._safe_float(row.get(f"miss_a{idx}")) is not None
            ]
            if not std_values and not miss_values:
                continue
            avg_std = sum(std_values) / len(std_values) if std_values else 0.0
            miss_total = sum(miss_values) if miss_values else 0.0
            valid_frames = max(1.0, self._safe_float(row.get("valid_frames")) or 1.0)
            std_score = max(0.0, min(1.0, 1.0 - max(0.0, avg_std - 3.0) / 12.0))
            miss_score = max(0.0, min(1.0, 1.0 - miss_total / (valid_frames * 4.0)))
            stability_scores.append((std_score + miss_score) / 2.0)
        if stability_scores:
            stability = sum(stability_scores) / len(stability_scores)
            health = 0.5 * coverage + 0.3 * density + 0.2 * stability
        else:
            stability = None
            health = 0.6 * coverage + 0.4 * density
        score = int(round(max(0.0, min(1.0, health)) * 100))
        if score < 30:
            level = "样本不足"
        elif score < 60:
            level = "最低可用，建议继续采样"
        elif score < 80:
            level = "基本可用"
        else:
            level = "较好"
        missing = [label for label in labels_for_health if counts.get(label, 0) <= 0]
        low = [label for label in labels_for_health if counts.get(label, 0) == 1]
        return {
            "score": score,
            "level": level,
            "coverage": coverage,
            "density": density,
            "stability": stability,
            "counts": counts,
            "grid_total": grid_total,
            "sampled": sampled,
            "recommended": recommended,
            "missing": missing,
            "low": low,
        }

    def _calibration_coverage_text(self, health=None):
        health = self._calibration_sample_health() if health is None else health
        labels = [point["label"] for point in self.grid_points] or sorted(health["counts"])
        if not labels:
            return "校准覆盖表：尚未生成网格，也没有校准记录。"
        parts = []
        for label in labels:
            count = health["counts"].get(label, 0)
            if count <= 0:
                state = "未采"
            elif count == 1:
                state = "可用但建议补采"
            elif count == 2:
                state = "良好"
            else:
                state = "较好"
            parts.append(f"{label}：{state} {count}组")
        return "校准覆盖表：\n" + "\n".join(parts)

    def _backup_calibration_csv_before_delete(self):
        path = self.calibration.path
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        backup = path.with_name(f"{path.stem}_before_delete_{timestamp}{path.suffix}")
        backup.write_text(path.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")
        return backup

    def _rewrite_calibration_rows(self, rows):
        path = self.calibration.path
        with path.open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=CALIBRATION_CSV_FIELDS)
            writer.writeheader()
            for row in rows:
                writer.writerow({field: row.get(field, "") for field in CALIBRATION_CSV_FIELDS})

    def open_calibration_records_manager(self):
        win = tk.Toplevel(self.root)
        win.title("校准记录管理")
        win.geometry("1120x620")
        win.transient(self.root)

        stats_var = tk.StringVar(value="正在读取校准记录...")
        tk.Label(win, textvariable=stats_var, justify=tk.LEFT, anchor=tk.W, wraplength=1060).pack(
            fill=tk.X, padx=10, pady=(10, 6)
        )

        columns = ("csv_row", "type", "label", "x", "v", "batch", "valid", "mean", "std", "quality")
        tree_frame = tk.Frame(win)
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)
        tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="extended")
        headings = {
            "row": "序号",
            "label": "目标点",
            "coord": f"坐标 {self._surface_coord_label()}",
            "rssi": "RSSI均值/原始值",
            "batch": "样本组",
            "type": "类型",
            "status": "是否当前有效",
            "source": "来源文件",
        }
        widths = {
            "row": 55,
            "label": 90,
            "coord": 130,
            "rssi": 180,
            "batch": 140,
            "type": 120,
            "status": 130,
            "source": 170,
        }
        headings = {
            "csv_row": "CSV行号",
            "type": "sample_type",
            "label": "目标点",
            "x": "known_wall_x",
            "v": f"known_wall_{self._surface_v_axis_label()}",
            "batch": "batch_id",
            "valid": "valid_frames",
            "mean": "mean_a1/a2/a3/a4",
            "std": "std_a1/a2/a3/a4",
            "quality": "quality_hint",
        }
        widths = {
            "csv_row": 70,
            "type": 130,
            "label": 95,
            "x": 110,
            "v": 110,
            "batch": 155,
            "valid": 95,
            "mean": 260,
            "std": 240,
            "quality": 140,
        }
        for col in columns:
            tree.heading(col, text=headings[col])
            tree.column(col, width=widths[col], anchor=tk.W, stretch=False)
        yscroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=tree.yview)
        xscroll = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=tree.xview)
        tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)
        xscroll.pack(side=tk.BOTTOM, fill=tk.X)

        record_rows = []

        def refresh_records():
            nonlocal record_rows
            record_rows = self._read_calibration_record_rows()
            tree.delete(*tree.get_children())
            stats_var.set(self._calibration_records_summary_text(record_rows))
            for idx, row in record_rows:
                mean_values = "/".join(str(row.get(f"mean_a{n}") or row.get(f"a{n}") or "-") for n in range(1, 5))
                std_values = "/".join(str(row.get(f"std_a{n}") or "-") for n in range(1, 5))
                tree.insert(
                    "",
                    tk.END,
                    iid=str(idx),
                    values=(
                        idx + 1,
                        row.get("sample_type", ""),
                        row.get("label", ""),
                        row.get("known_wall_x", ""),
                        row.get("known_wall_z", ""),
                        row.get("batch_id", ""),
                        row.get("valid_frames", ""),
                        mean_values,
                        std_values,
                        row.get("quality_hint", ""),
                    ),
                )
            self._update_calibration_status()

        def delete_selected_records():
            selected = tree.selection()
            if not selected:
                messagebox.showinfo("删除校准记录", "请先选中一条或多条校准记录。", parent=win)
                return
            if not self.calibration.path.exists():
                messagebox.showwarning("删除校准记录", "样本文件不存在，无法删除。", parent=win)
                return
            if not messagebox.askyesno(
                "确认删除",
                f"将删除选中的 {len(selected)} 条校准记录，并在删除前自动备份 CSV。是否继续？",
                parent=win,
            ):
                return
            delete_indices = {int(iid) for iid in selected}
            rows_only = [row for _idx, row in record_rows]
            kept_rows = [row for idx, row in enumerate(rows_only) if idx not in delete_indices]
            try:
                backup = self._backup_calibration_csv_before_delete()
                self._rewrite_calibration_rows(kept_rows)
            except Exception as exc:
                messagebox.showerror("删除失败", f"删除校准记录失败：{exc}", parent=win)
                return
            self.locator.reset()
            self._update_calibration_status()
            refresh_records()
            self._log(f"已删除 {len(delete_indices)} 条校准记录；删除前备份：{backup}")
            messagebox.showinfo("删除完成", f"已删除 {len(delete_indices)} 条记录。\n备份文件：{backup}", parent=win)

        btn_row = tk.Frame(win)
        btn_row.pack(fill=tk.X, padx=10, pady=(6, 10))
        tk.Button(btn_row, text="刷新列表", command=refresh_records).pack(side=tk.LEFT)
        tk.Button(btn_row, text="删除选中校准样本", command=delete_selected_records).pack(side=tk.LEFT, padx=8)
        tk.Button(btn_row, text="关闭", command=win.destroy).pack(side=tk.RIGHT)

        refresh_records()

    def _calibration_batch_key(self, idx, row):
        sample_type = (row.get("sample_type") or "grid_calibration").strip()
        batch_id = (row.get("batch_id") or "").strip()
        if batch_id:
            return f"batch:{sample_type}:{batch_id}", False
        label = (row.get("label") or "").strip()
        timestamp = (row.get("timestamp") or "").strip()
        x_value = (row.get("known_wall_x") or "").strip()
        z_value = (row.get("known_wall_z") or "").strip()
        if label or timestamp:
            return f"fallback:{sample_type}:{label}:{timestamp}:{x_value}:{z_value}", True
        return f"row:{idx}", True

    def _sample_compatibility(self, row, require_position=True):
        return calibration_sample_compatibility(
            row,
            self._current_scene_profile(),
            self.anchors,
            require_position=require_position,
        )

    def _row_matches_current_scene(self, row):
        sample_type = (row.get("sample_type") or "grid_calibration").strip()
        if sample_type != "grid_calibration":
            return False
        match_status, _weight, _reason = self._sample_compatibility(row)
        return match_status in ("exact_match", "compatible_layout", "legacy_compatible")

    def _calibration_scene_sample_stats(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        profile = self._current_scene_profile()
        current_scene = str(profile.get("scene_id") or "")
        current_anchor = str(profile.get("anchor_layout_hash") or "")
        stats = {
            "current_rows": 0,
            "current_batches": set(),
            "current_points": set(),
            "current_valid_frames": 0,
            "exact_scene_sample_count": 0,
            "compatible_scene_sample_count": 0,
            "legacy_compatible_sample_count": 0,
            "incompatible_sample_count": 0,
            "knn_usable_sample_count": 0,
            "sample_match_policy": SAMPLE_MATCH_POLICY,
            "sample_compatibility_reason": "grid_size ignored; same named anchor layout accepted",
            "legacy_rows": 0,
            "other_scene_rows": 0,
            "correction_rows": 0,
            "correction_batches": set(),
            "layout_mismatch_rows": 0,
            "out_of_area_rows": 0,
        }
        for idx, row in rows:
            sample_type = (row.get("sample_type") or "grid_calibration").strip()
            if sample_type == "correction":
                stats["correction_rows"] += 1
                key, _used_fallback = self._calibration_batch_key(idx, row)
                stats["correction_batches"].add(key)
                continue
            match_status, _match_weight, match_reason = self._sample_compatibility(row)
            if match_status == "incompatible_layout":
                stats["incompatible_sample_count"] += 1
                if match_reason == "sample_position_out_of_area":
                    stats["out_of_area_rows"] += 1
                elif match_reason in ("named_anchor_coordinate_mismatch", "anchor_layout_unverifiable_or_mismatch"):
                    stats["layout_mismatch_rows"] += 1
                else:
                    stats["other_scene_rows"] += 1
                continue
            if match_status == "exact_match":
                stats["exact_scene_sample_count"] += 1
            elif match_status == "compatible_layout":
                stats["compatible_scene_sample_count"] += 1
            else:
                stats["legacy_rows"] += 1
                stats["legacy_compatible_sample_count"] += 1
            x_value = self._safe_float(row.get("known_wall_x"))
            z_value = self._safe_float(row.get("known_wall_z"))
            key, _used_fallback = self._calibration_batch_key(idx, row)
            stats["current_rows"] += 1
            stats["current_batches"].add(key)
            stats["current_points"].add(((row.get("label") or "").strip(), round(x_value, 3), round(z_value, 3)))
        stats["current_batches_count"] = len(stats["current_batches"])
        stats["current_points_count"] = len(stats["current_points"])
        stats["correction_batches_count"] = len(stats["correction_batches"])
        stats["knn_usable_sample_count"] = stats["current_rows"]
        return stats

    def _residual_row_participation(self, row):
        match_status, _match_weight, match_reason = self._sample_compatibility(row)
        if match_status == "incompatible_layout":
            return False, f"布局不匹配，不参与({match_reason})"
        if match_status == "legacy_compatible":
            return False, "旧格式兼容，仅供 KNN 谨慎参与"
        required = ("geo_x", "geo_y", "geo_z", "residual_dx", "residual_dy", "residual_dz")
        if any((row.get(field) or "") == "" for field in required):
            return False, "缺少三维残差字段"
        quality = (row.get("residual_quality") or "").strip()
        if quality in ("", "invalid_geo"):
            return False, "invalid_geo"
        try:
            delta = tuple(float(row.get(field, "")) for field in ("residual_dx", "residual_dy", "residual_dz"))
        except (TypeError, ValueError):
            return False, "invalid_residual_norm"
        residual_norm = ResidualCorrectionModel.residual_norm(delta)
        residual_gate, _weight, residual_reason = ResidualCorrectionModel.residual_norm_gate(residual_norm)
        if residual_gate == "excluded":
            return False, f"{residual_reason}(residual_norm={float(residual_norm):.1f}cm)"
        if residual_gate == "downweighted":
            return True, f"{residual_reason}(residual_norm={float(residual_norm):.1f}cm)"
        if match_status == "compatible_layout":
            return True, "布局兼容，可参与（降权）"
        return True, "参与当前残差修正"

    def _residual_sample_summary(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        usable = 0
        invalid = 0
        for _idx, row in rows:
            ok, _reason = self._residual_row_participation(row)
            if ok:
                usable += 1
            else:
                invalid += 1
        return usable, invalid

    def _residual_quality_gate_summary(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        stats = {"normal": 0, "downweighted": 0, "excluded": 0, "examples": []}
        for _idx, row in rows:
            match_status, _weight, _reason = self._sample_compatibility(row)
            if match_status not in ("exact_match", "compatible_layout"):
                continue
            if (row.get("residual_quality") or "").strip() in ("", "invalid_geo"):
                continue
            try:
                delta = tuple(float(row.get(field, "")) for field in ("residual_dx", "residual_dy", "residual_dz"))
            except (TypeError, ValueError):
                continue
            residual_norm = ResidualCorrectionModel.residual_norm(delta)
            gate, _weight, _reason = ResidualCorrectionModel.residual_norm_gate(residual_norm)
            stats[gate] += 1
            if gate != "normal" and len(stats["examples"]) < 5:
                stats["examples"].append(
                    f"{row.get('label', '-') or '-'}:{float(residual_norm):.1f}cm({gate})"
                )
        return stats

    def _calibration_grouped_batches(self, rows=None, current_scene_only=False):
        rows = self._read_calibration_record_rows() if rows is None else rows
        groups = {}
        fallback_used = False
        for idx, row in rows:
            if current_scene_only and not self._row_matches_current_scene(row):
                continue
            key, used_fallback = self._calibration_batch_key(idx, row)
            fallback_used = fallback_used or used_fallback
            group = groups.setdefault(
                key,
                {
                    "key": key,
                    "sample_type": (row.get("sample_type") or "grid_calibration").strip(),
                    "batch_id": (row.get("batch_id") or "").strip() or "(无 batch_id)",
                    "label": (row.get("label") or "").strip(),
                    "x": row.get("known_wall_x", ""),
                    "z": row.get("known_wall_z", ""),
                    "scene_id": (row.get("scene_id") or "").strip() or "legacy_unknown_scene",
                    "anchor_layout_hash": (row.get("anchor_layout_hash") or "").strip(),
                    "rows": [],
                    "row_indices": [],
                    "valid_frames": 0,
                    "mean": ["", "", "", ""],
                    "std": ["", "", "", ""],
                    "quality_hint": "",
                    "true_pos": "",
                    "geo_pos": "",
                    "residual": "",
                    "residual_quality": "",
                    "participates": "",
                    "timestamp": row.get("timestamp", ""),
                    "fallback_key": used_fallback,
                },
            )
            group["rows"].append(row)
            group["row_indices"].append(idx)
            valid_frames = get_int(row, "valid_frames", 0) or 0
            group["valid_frames"] = max(group["valid_frames"], valid_frames)
            if not group["quality_hint"] and row.get("quality_hint"):
                group["quality_hint"] = row.get("quality_hint", "")
            if not group["true_pos"]:
                group["true_pos"] = f"({row.get('true_x', '')},{row.get('true_y', '')},{row.get('true_z', '')})"
            if not group["geo_pos"]:
                group["geo_pos"] = f"({row.get('geo_x', '')},{row.get('geo_y', '')},{row.get('geo_z', '')})"
            if not group["residual"]:
                group["residual"] = f"({row.get('residual_dx', '')},{row.get('residual_dy', '')},{row.get('residual_dz', '')})"
            if not group["residual_quality"]:
                group["residual_quality"] = row.get("residual_quality", "")
            if not group["participates"]:
                ok, reason = self._residual_row_participation(row)
                group["participates"] = "是" if ok and reason == "参与当前残差修正" else reason
            for anchor_idx in range(1, 5):
                if not group["mean"][anchor_idx - 1]:
                    group["mean"][anchor_idx - 1] = row.get(f"mean_a{anchor_idx}") or row.get(f"a{anchor_idx}") or ""
                if not group["std"][anchor_idx - 1]:
                    group["std"][anchor_idx - 1] = row.get(f"std_a{anchor_idx}") or ""
        for group in groups.values():
            if group["valid_frames"] <= 0:
                group["valid_frames"] = len(group["rows"])
            group["row_count"] = len(group["rows"])
            group["csv_range"] = self._format_csv_row_range(group["row_indices"])
        return list(groups.values()), fallback_used

    @staticmethod
    def _format_csv_row_range(indices):
        if not indices:
            return "-"
        csv_rows = sorted(index + 1 for index in indices)
        if len(csv_rows) == 1:
            return str(csv_rows[0])
        return f"{csv_rows[0]}-{csv_rows[-1]} ({len(csv_rows)}行)"

    def _calibration_point_summaries(self, rows=None, current_scene_only=True):
        rows = self._read_calibration_record_rows() if rows is None else rows
        batches, fallback_used = self._calibration_grouped_batches(rows, current_scene_only=current_scene_only)
        points = {}
        for batch in batches:
            if batch["sample_type"] == "correction":
                continue
            label = batch["label"]
            if not label:
                continue
            key = (label, str(batch["x"]), str(batch["z"]))
            point = points.setdefault(
                key,
                {
                    "label": label,
                    "x": batch["x"],
                    "z": batch["z"],
                    "batch_count": 0,
                    "valid_frames": 0,
                    "recent_batch": "",
                    "recent_quality": "",
                    "batch_keys": [],
                },
            )
            point["batch_count"] += 1
            point["valid_frames"] += int(batch.get("valid_frames", 0) or 0)
            point["recent_batch"] = batch["batch_id"]
            point["recent_quality"] = batch["quality_hint"]
            point["batch_keys"].append(batch["key"])
        return points, batches, fallback_used

    @staticmethod
    def _point_advice(batch_count):
        if batch_count <= 0:
            return "未采"
        if batch_count == 1:
            return "可用，建议补采"
        if batch_count == 2:
            return "良好"
        return "较好"

    def _calibration_scene_warning(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        out_of_area = []
        max_x = max(0.0, float(self.wall_width))
        max_z = max(0.0, float(self.wall_height))
        for _idx, row in rows:
            if (row.get("sample_type") or "").strip() == "correction":
                continue
            x_value = self._safe_float(row.get("known_wall_x"))
            z_value = self._safe_float(row.get("known_wall_z"))
            label = (row.get("label") or "").strip() or "未命名"
            if x_value is None or z_value is None:
                continue
            if x_value < -1.0 or z_value < -1.0 or x_value > max_x + 1.0 or z_value > max_z + 1.0:
                out_of_area.append(f"{label}({x_value:.1f},{z_value:.1f})")
        warning = (
            "提示：校准/残差样本与当前实验区域尺寸、信标坐标和网格配置相关。"
            "更换实验区域或移动信标后，建议新建/清理对应样本，不要混用旧场景样本。"
        )
        if out_of_area:
            warning += "\n警告：检测到样本坐标超出当前实验区域，可能来自旧场景，建议清理或切换样本文件：" + "、".join(out_of_area[:5])
        warning += "\n建议：每次换实验区域/信标布局，应使用新的 calibration_samples.csv；后续可增加 profile 管理。"
        return warning

    def _calibration_records_diag_summary(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        points, batches, _fallback_used = self._calibration_point_summaries(rows)
        grid_batches = [batch for batch in batches if batch["sample_type"] != "correction"]
        scene_stats = self._calibration_scene_sample_stats(rows)
        residual_count, residual_invalid = self._residual_sample_summary(rows)
        residual_gate_stats = self._residual_quality_gate_summary(rows)
        profile = self._current_scene_profile()
        grid_size = profile.get("grid_size") or (self.grid_points[0].get("grid_size") if self.grid_points else "-")
        target_points = len(self.grid_points) if self.grid_points else 9
        point_count = len(points)
        batch_count = len(grid_batches)
        if point_count <= 0:
            current_status = "当前场景暂无校准样本"
            residual_state = "暂不可用：还没有当前场景校准点"
            next_step = "请回到定位校准页生成校准网格，并从 P001 开始采集。"
        elif point_count < 3:
            current_status = f"当前场景已有 {point_count} 个校准点"
            residual_state = "样本不足：至少需要 3 个不同真实位置"
            next_step = "请继续采集不同位置的校准样本；建议完成 9 点，每点 5-10 帧。"
        elif residual_count <= 0:
            current_status = f"当前场景已有 {point_count} 个校准点"
            residual_state = "暂不可用：缺少可参与残差修正的有效残差行"
            next_step = "请检查 geo/residual 字段是否有效，必要时重新采集当前场景校准样本。"
        elif point_count < target_points:
            current_status = f"当前场景已有 {point_count} / {target_points} 个校准点"
            residual_state = "局部试采可用：已可参与局部残差修正，建议继续补采"
            next_step = "可以用于局部验证；若要覆盖全区域，请继续补齐更多点位。"
        else:
            current_status = f"当前场景已有 {point_count} 个校准点"
            residual_state = "可用：当前场景残差修正样本已建立"
            next_step = "可以回到蓝牙定位页验证轨迹；误采点可在“采样批次”页删除后重采。"
        return (
            f"当前状态：{current_status}\n"
            f"是否可用于残差修正：{residual_state}\n"
            f"下一步建议：{next_step}\n"
            "操作提醒：日常只建议删除明显误采的一次采样记录；不要随意清空某点全部样本。\n"
            f"calibration_samples.csv：{self.calibration.path}\n"
            f"scene_id：{profile.get('scene_id', '-')}\n"
            f"anchor_layout_hash：{profile.get('anchor_layout_hash', '-')}\n"
            f"当前区域：{self.wall_width:.0f} x {self.wall_height:.0f} cm；grid_size：{grid_size or '-'}\n"
            f"当前场景校准点数量：{point_count}；grid_calibration 批次数：{batch_count}\n"
            f"sample_match_policy：{SAMPLE_MATCH_POLICY}\n"
            f"样本兼容统计：当前场景精确匹配 {scene_stats['exact_scene_sample_count']} 行；"
            f"布局兼容可参与 {scene_stats['compatible_scene_sample_count']} 行；"
            f"旧格式兼容谨慎参与 {scene_stats['legacy_compatible_sample_count']} 行；"
            f"布局不匹配不参与 {scene_stats['incompatible_sample_count']} 行\n"
            f"可参与 KNN 样本数：{scene_stats['knn_usable_sample_count']}；"
            f"可参与 residual correction 样本数：{residual_count}\n"
            f"当前可参与残差修正行数：{residual_count}；当前不可参与行数：{residual_invalid}\n"
            f"残差质量门控：{ResidualCorrectionModel.residual_quality_filter_text()}\n"
            f"门控统计：正常 {residual_gate_stats['normal']} 行；谨慎降权 {residual_gate_stats['downweighted']} 行；"
            f"残差过大排除 {residual_gate_stats['excluded']} 行\n"
            f"高风险/降权示例：{residual_gate_stats['examples'] or '-'}\n"
            f"隔离记录：布局不匹配/不可验证 {scene_stats['layout_mismatch_rows']} 行，"
            f"区域或表面不兼容 {scene_stats['other_scene_rows']} 行，坐标超界 {scene_stats['out_of_area_rows']} 行，"
            f"correction {scene_stats['correction_rows']} 行"
        )

    def _recent_calibration_batches_diag_summary(self, rows=None, limit=5):
        rows = self._read_calibration_record_rows() if rows is None else rows
        batches, _fallback_used = self._calibration_grouped_batches(rows, current_scene_only=True)
        batches = [batch for batch in batches if batch.get("sample_type") != "correction"]
        if not batches:
            return "最近校准批次：当前场景暂无 grid_calibration 批次\n"

        def sort_key(batch):
            return (str(batch.get("timestamp") or ""), str(batch.get("batch_id") or ""), str(batch.get("key") or ""))

        lines = ["最近5个校准batch："]
        for batch in sorted(batches, key=sort_key, reverse=True)[:limit]:
            row = batch["rows"][0] if batch.get("rows") else {}
            version = str(row.get("residual_model_version") or "")
            baseline_source = version.replace("residual_3d_v1_", "") if version.startswith("residual_3d_v1_") else version or "-"
            dx = self._safe_float(row.get("residual_dx"))
            dy = self._safe_float(row.get("residual_dy"))
            dz = self._safe_float(row.get("residual_dz"))
            if dx is None or dy is None or dz is None:
                residual_norm = "-"
            else:
                residual_norm = f"{math.sqrt(dx * dx + dy * dy + dz * dz):.1f}"
            ok, reason = self._residual_row_participation(row)
            participation = "是" if ok and reason == "参与当前残差修正" else (
                f"是（{reason}）" if ok else f"否：{reason}"
            )
            lines.append(
                f"- {batch.get('label') or '-'} batch={batch.get('batch_id') or '-'} "
                f"true={batch.get('true_pos') or '-'} baseline_geo={batch.get('geo_pos') or '-'} "
                f"residual={batch.get('residual') or '-'} residual_norm={residual_norm} "
                f"quality={batch.get('residual_quality') or '-'} source={baseline_source} "
                f"参与残差修正={participation}"
            )
        return "\n".join(lines) + "\n"

    def _calibration_records_summary_text(self, rows):
        points, batches, fallback_used = self._calibration_point_summaries(rows)
        all_batches, _all_fallback_used = self._calibration_grouped_batches(rows, current_scene_only=False)
        grid_batches = [batch for batch in batches if batch["sample_type"] != "correction"]
        correction_batches = [batch for batch in all_batches if batch["sample_type"] == "correction"]
        scene_stats = self._calibration_scene_sample_stats(rows)
        residual_count, residual_invalid = self._residual_sample_summary(rows)
        profile = self._current_scene_profile()
        total_valid_frames = sum(int(batch.get("valid_frames", 0) or 0) for batch in grid_batches)
        min_points = int(self.args.config_data.get("knn", {}).get("min_samples", 3)) if hasattr(self.args, "config_data") else 3
        min_points = max(3, min_points)
        calibration_state = "满足残差修正最低采样建议" if len(points) >= min_points else f"校准覆盖不足，还差 {max(0, min_points - len(points))} 个点"
        fallback_note = "\n注意：部分记录缺少 batch_id，已退化按 label+timestamp+坐标分组；建议后续采样保留 batch_id。" if fallback_used else ""
        correction_note = "\n说明：correction 样本会作为残差修正记录保留；旧算法兼容路径仍只读取自己的字段。" if correction_batches else ""
        old_rows = scene_stats["incompatible_sample_count"]
        if not grid_batches and old_rows:
            plain_status = (
                "当前场景暂无校准批次。\n"
                "检测到历史样本，但其区域、表面或同编号信标坐标布局与当前配置不兼容，不参与定位。\n"
                "请检查当前场景配置，或为当前布局重新采集校准样本。"
            )
        elif not grid_batches:
            plain_status = (
                "当前场景暂无校准批次。\n"
                "请回到定位校准页生成校准网格，并从 P001 开始采集校准样本。"
            )
        else:
            plain_status = (
                f"当前场景已有 {len(points)} 个校准点、{len(grid_batches)} 个校准批次。\n"
                "表格包含当前精确匹配及同布局跨网格兼容样本；布局不一致样本仅作为历史记录保留。"
            )
        legacy_explain = ""
        if old_rows:
            legacy_explain = (
                "\n不兼容样本已保留，但不参与当前定位。\n"
                "原因：区域、表面类型或同编号信标坐标布局与当前配置不一致，或坐标超出当前实验区域。\n"
                "不同 grid_size 但布局一致的样本已经作为兼容样本纳入。"
            )
        return (
            f"{self._calibration_records_diag_summary(rows)}\n\n"
            f"{plain_status}\n"
            f"{legacy_explain}\n\n"
            f"高级信息：\n"
            f"- 样本文件：{self.calibration.path}\n"
            f"- 当前 scene_id：{profile['scene_id']}\n"
            f"- anchor_layout_hash：{profile['anchor_layout_hash']}\n"
            f"- 当前区域：{self.wall_width:.0f} x {self.wall_height:.0f} cm；网格：{profile.get('grid_size') or '-'}\n"
            f"- 原始 CSV 行数：{len(rows)}；当前场景有效目标点：{len(points)}；当前场景 grid_calibration 批次数：{len(grid_batches)}；correction 批次数：{len(correction_batches)}\n"
            f"- 当前场景总有效帧数：{total_valid_frames}；校准状态：{calibration_state}\n"
            f"- 当前可参与残差修正：{residual_count} 行；不可参与：{residual_invalid} 行\n"
            f"- 匹配策略：{SAMPLE_MATCH_POLICY}\n"
            f"- 精确匹配 {scene_stats['exact_scene_sample_count']} 行；布局兼容可参与 {scene_stats['compatible_scene_sample_count']} 行；"
            f"旧格式兼容谨慎参与 {scene_stats['legacy_compatible_sample_count']} 行；不兼容排除 {scene_stats['incompatible_sample_count']} 行\n"
            f"- 可参与 KNN：{scene_stats['knn_usable_sample_count']} 行；可参与 residual correction：{residual_count} 行\n"
            f"- 未参与定位：布局不匹配/不可验证 {scene_stats['layout_mismatch_rows']} 行，区域或表面不兼容 {scene_stats['other_scene_rows']} 行，坐标超界 {scene_stats['out_of_area_rows']} 行，correction {scene_stats['correction_rows']} 行"
            f"{fallback_note}{correction_note}\n{self._calibration_scene_warning(rows)}"
        )

    def _calibration_sample_counts(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        points, _batches, _fallback_used = self._calibration_point_summaries(rows)
        return {label: point["batch_count"] for (label, _x, _z), point in points.items()}

    def _calibration_sample_health(self, rows=None):
        rows = self._read_calibration_record_rows() if rows is None else rows
        points, batches, _fallback_used = self._calibration_point_summaries(rows)
        count_by_label = {label: point for (label, _x, _z), point in points.items()}
        grid_labels = [point["label"] for point in self.grid_points]
        labels_for_health = grid_labels or sorted(count_by_label)
        grid_total = max(1, len(labels_for_health))
        sampled = sum(1 for label in labels_for_health if count_by_label.get(label, {}).get("batch_count", 0) > 0)
        recommended = 2
        coverage = sampled / grid_total
        density = sum(
            min(1.0, count_by_label.get(label, {}).get("batch_count", 0) / recommended)
            for label in labels_for_health
        ) / grid_total

        stability_scores = []
        for batch in batches:
            if batch["sample_type"] == "correction":
                continue
            std_values = [self._safe_float(value) for value in batch["std"] if self._safe_float(value) is not None]
            representative = batch["rows"][0] if batch["rows"] else {}
            miss_values = [
                self._safe_float(representative.get(f"miss_a{idx}"))
                for idx in range(1, 5)
                if self._safe_float(representative.get(f"miss_a{idx}")) is not None
            ]
            if not std_values and not miss_values:
                continue
            avg_std = sum(std_values) / len(std_values) if std_values else 0.0
            miss_total = sum(miss_values) if miss_values else 0.0
            valid_frames = max(1.0, float(batch.get("valid_frames", 1) or 1))
            std_score = max(0.0, min(1.0, 1.0 - max(0.0, avg_std - 3.0) / 12.0))
            miss_score = max(0.0, min(1.0, 1.0 - miss_total / (valid_frames * 4.0)))
            stability_scores.append((std_score + miss_score) / 2.0)
        if stability_scores:
            stability = sum(stability_scores) / len(stability_scores)
            health = 0.5 * coverage + 0.3 * density + 0.2 * stability
        else:
            stability = None
            health = 0.6 * coverage + 0.4 * density
        score = int(round(max(0.0, min(1.0, health)) * 100))
        if score < 30:
            level = "样本不足"
        elif score < 60:
            level = "最低可用，建议继续采样"
        elif score < 80:
            level = "基本可用"
        else:
            level = "较好"
        missing = [label for label in labels_for_health if count_by_label.get(label, {}).get("batch_count", 0) <= 0]
        low = [label for label in labels_for_health if count_by_label.get(label, {}).get("batch_count", 0) == 1]
        return {
            "score": score,
            "level": level,
            "coverage": coverage,
            "density": density,
            "stability": stability,
            "counts": {label: point["batch_count"] for label, point in count_by_label.items()},
            "frames": {label: point["valid_frames"] for label, point in count_by_label.items()},
            "grid_total": grid_total,
            "sampled": sampled,
            "recommended": recommended,
            "missing": missing,
            "low": low,
        }

    def _calibration_coverage_text(self, health=None):
        health = self._calibration_sample_health() if health is None else health
        if not self.grid_points:
            return "尚未生成校准网格，生成后将显示 P001~P009 的校准状态。"
        labels = [point["label"] for point in self.grid_points]
        if not labels:
            return "尚未生成校准网格，生成后将显示 P001~P009 的校准状态。"
        parts = []
        for label in labels:
            batch_count = health["counts"].get(label, 0)
            frame_count = health.get("frames", {}).get(label, 0)
            state = self._point_advice(batch_count)
            parts.append(f"{label}：{state}，{batch_count}批 / {frame_count}帧")
        return f"当前场景校准点：{health['sampled']} / {len(labels)} 点\n" + "\n".join(parts)

    def open_calibration_records_manager(self):
        win = tk.Toplevel(self.root)
        win.title("校准记录管理")
        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        available_w = max(900, screen_w - 80)
        available_h = max(620, screen_h - 80)
        width = min(max(1180, int(screen_w * 0.88)), available_w)
        height = min(max(760, int(screen_h * 0.85)), available_h)
        pos_x = max(0, (screen_w - width) // 2)
        pos_y = max(0, (screen_h - height) // 2)
        win.geometry(f"{width}x{height}+{pos_x}+{pos_y}")
        win.minsize(1000, 650)
        win.resizable(True, True)
        win.transient(self.root)
        try:
            win.attributes("-toolwindow", False)
        except tk.TclError:
            pass
        win.columnconfigure(0, weight=1)
        win.rowconfigure(2, weight=1)

        compact_summary_var = tk.StringVar(value="正在读取校准记录...")
        detail_visible = tk.BooleanVar(value=False)
        detail_button_var = tk.StringVar(value="显示详细摘要")

        summary_bar = tk.Frame(win)
        summary_bar.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        summary_bar.columnconfigure(0, weight=1)
        compact_label = tk.Label(
            summary_bar,
            textvariable=compact_summary_var,
            justify=tk.LEFT,
            anchor=tk.W,
            fg="#334155",
        )
        compact_label.grid(row=0, column=0, sticky="ew")
        tk.Button(summary_bar, textvariable=detail_button_var, command=lambda: toggle_detail_summary()).grid(
            row=0, column=1, padx=(8, 0)
        )

        detail_frame = tk.Frame(win)
        detail_frame.columnconfigure(0, weight=1)
        detail_frame.rowconfigure(0, weight=1)
        detail_text = tk.Text(detail_frame, height=9, wrap=tk.WORD, state=tk.DISABLED)
        detail_scroll = ttk.Scrollbar(detail_frame, orient=tk.VERTICAL, command=detail_text.yview)
        detail_text.configure(yscrollcommand=detail_scroll.set)
        detail_text.grid(row=0, column=0, sticky="nsew")
        detail_scroll.grid(row=0, column=1, sticky="ns")

        def set_detail_summary(text):
            detail_text.configure(state=tk.NORMAL)
            detail_text.delete("1.0", tk.END)
            detail_text.insert("1.0", text)
            detail_text.configure(state=tk.DISABLED)

        def toggle_detail_summary():
            if detail_visible.get():
                detail_frame.grid_remove()
                detail_visible.set(False)
                detail_button_var.set("显示详细摘要")
            else:
                detail_frame.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 4))
                detail_visible.set(True)
                detail_button_var.set("隐藏详细摘要")

        notebook = ttk.Notebook(win)
        notebook.grid(row=2, column=0, sticky="nsew", padx=10, pady=4)

        point_frame = tk.Frame(notebook)
        batch_frame = tk.Frame(notebook)
        raw_frame = tk.Frame(notebook)
        notebook.add(point_frame, text="点位总览（平时看这里）")
        notebook.add(batch_frame, text="采样批次（删除误采）")
        notebook.add(raw_frame, text="原始CSV（仅调试）")

        def make_tree(parent, columns, headings, widths):
            frame = tk.Frame(parent)
            frame.pack(fill=tk.BOTH, expand=True)
            tree = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
            for col in columns:
                tree.heading(col, text=headings[col])
                tree.column(col, width=widths[col], anchor=tk.W, stretch=False)
            yscroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
            xscroll = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=tree.xview)
            tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
            tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            yscroll.pack(side=tk.RIGHT, fill=tk.Y)
            xscroll.pack(side=tk.BOTTOM, fill=tk.X)
            return tree

        point_columns = ("label", "coord", "batches", "frames", "recent", "quality", "advice")
        point_empty_var = tk.StringVar(value="")
        tk.Label(point_frame, textvariable=point_empty_var, anchor=tk.W, justify=tk.LEFT, fg="#64748b").pack(
            fill=tk.X, padx=4, pady=(0, 4)
        )
        point_tree = make_tree(
            point_frame,
            point_columns,
            {
                "label": "目标点",
                "coord": f"坐标 {self._surface_coord_label()}",
                "batches": "校准批次数",
                "frames": "总有效帧数",
                "recent": "最近 batch_id",
                "quality": "最近质量",
                "advice": "建议",
            },
            {"label": 100, "coord": 160, "batches": 110, "frames": 110, "recent": 180, "quality": 140, "advice": 180},
        )

        batch_columns = ("key", "type", "label", "true_pos", "geo_pos", "residual", "residual_quality", "participates", "valid", "batch", "scene", "csv")
        batch_tree = make_tree(
            batch_frame,
            batch_columns,
            {
                "key": "key",
                "type": "类型",
                "label": "目标点",
                "true_pos": "真实位置 P_true",
                "geo_pos": "几何位置 P_geo",
                "residual": "残差 dx/dy/dz",
                "residual_quality": "残差质量",
                "participates": "是否参与残差修正",
                "valid": "valid_frames",
                "batch": "batch_id",
                "scene": "scene_id",
                "csv": "CSV行范围",
            },
            {"key": 1, "type": 120, "label": 90, "true_pos": 170, "geo_pos": 170, "residual": 170, "residual_quality": 110, "participates": 180, "valid": 90, "batch": 150, "scene": 130, "csv": 120},
        )
        batch_tree.column("key", width=1, stretch=False)

        raw_columns = ("csv_row", "type", "label", "true_pos", "geo_pos", "residual", "residual_quality", "participates", "valid", "batch", "scene")
        raw_tree = make_tree(
            raw_frame,
            raw_columns,
            {
                "csv_row": "CSV行号",
                "type": "类型",
                "label": "目标点",
                "true_pos": "真实位置 P_true",
                "geo_pos": "几何位置 P_geo",
                "residual": "残差 dx/dy/dz",
                "residual_quality": "残差质量",
                "participates": "是否参与/原因",
                "batch": "batch_id",
                "valid": "valid_frames",
                "scene": "scene_id",
            },
            {"csv_row": 70, "type": 120, "label": 90, "true_pos": 170, "geo_pos": 170, "residual": 170, "residual_quality": 110, "participates": 180, "valid": 90, "batch": 150, "scene": 130},
        )

        record_rows = []
        point_items = {}

        def compact_records_summary(rows):
            points, _batches, _fallback_used = self._calibration_point_summaries(rows)
            scene_stats = self._calibration_scene_sample_stats(rows)
            residual_count, _residual_invalid = self._residual_sample_summary(rows)
            return (
                f"当前场景已有 {len(points)} 个校准点；"
                f"KNN 可用样本 {scene_stats['knn_usable_sample_count']} 行；"
                f"残差修正可用 {residual_count} 行；"
                f"不兼容样本 {scene_stats['incompatible_sample_count']} 行。"
            )

        def refresh_records():
            nonlocal record_rows, point_items
            record_rows = self._read_calibration_record_rows()
            points, _current_batches, _fallback_used = self._calibration_point_summaries(record_rows)
            batches, _all_fallback_used = self._calibration_grouped_batches(record_rows, current_scene_only=False)
            point_tree.delete(*point_tree.get_children())
            batch_tree.delete(*batch_tree.get_children())
            raw_tree.delete(*raw_tree.get_children())
            point_items = {}
            compact_summary_var.set(compact_records_summary(record_rows))
            set_detail_summary(self._calibration_records_summary_text(record_rows))
            labels_in_grid = [point["label"] for point in self.grid_points]
            point_values = list(points.values())
            if point_values:
                point_empty_var.set("")
            else:
                point_empty_var.set("当前场景暂无点位记录。请回到定位校准页为当前 scene 重新采集校准样本。")
            if labels_in_grid:
                by_label = {point["label"]: point for point in point_values}
                ordered_points = []
                for label in labels_in_grid:
                    ordered_points.append(by_label.get(label, {"label": label, "x": "", "z": "", "batch_count": 0, "valid_frames": 0, "recent_batch": "", "recent_quality": "", "batch_keys": []}))
                seen = set(labels_in_grid)
                ordered_points.extend(point for point in point_values if point["label"] not in seen)
            else:
                ordered_points = sorted(point_values, key=lambda item: item["label"])
            for point in ordered_points:
                iid = f"{point['label']}|{point.get('x', '')}|{point.get('z', '')}"
                point_items[iid] = point
                coord = f"X={point.get('x', '')}, {self._surface_v_axis_label()}={point.get('z', '')}"
                point_tree.insert(
                    "",
                    tk.END,
                    iid=iid,
                    values=(
                        point["label"],
                        coord,
                        point.get("batch_count", 0),
                        point.get("valid_frames", 0),
                        point.get("recent_batch", ""),
                        point.get("recent_quality", ""),
                        self._point_advice(point.get("batch_count", 0)),
                    ),
                )
            for batch in batches:
                sample_type = batch["sample_type"]
                type_text = "修正样本" if sample_type == "correction" else "校准样本"
                batch_tree.insert(
                    "",
                    tk.END,
                    iid=batch["key"],
                    values=(
                        batch["key"],
                        type_text,
                        batch["label"],
                        batch.get("true_pos", ""),
                        batch.get("geo_pos", ""),
                        batch.get("residual", ""),
                        batch.get("residual_quality", ""),
                        batch.get("participates", ""),
                        batch["valid_frames"],
                        batch["batch_id"],
                        batch.get("scene_id", "legacy_unknown_scene"),
                        batch["csv_range"],
                    ),
                )
            for idx, row in record_rows:
                ok, reason = self._residual_row_participation(row)
                sample_type = (row.get("sample_type") or "").strip()
                type_text = "修正样本" if sample_type == "correction" else "校准样本"
                if not (row.get("scene_id") or "").strip():
                    type_text = "旧格式样本"
                elif reason == "invalid_geo":
                    type_text = "无效样本"
                raw_tree.insert(
                    "",
                    tk.END,
                    iid=str(idx),
                    values=(
                        idx + 1,
                        type_text,
                        row.get("label", ""),
                        f"({row.get('true_x', '')},{row.get('true_y', '')},{row.get('true_z', '')})",
                        f"({row.get('geo_x', '')},{row.get('geo_y', '')},{row.get('geo_z', '')})",
                        f"({row.get('residual_dx', '')},{row.get('residual_dy', '')},{row.get('residual_dz', '')})",
                        row.get("residual_quality", ""),
                        "是" if ok else reason,
                        row.get("valid_frames", ""),
                        row.get("batch_id", ""),
                        (row.get("scene_id") or "legacy_unknown_scene"),
                    ),
                )
            self._update_calibration_status()

        def rewrite_after_delete(kept_rows, deleted_count, message_prefix):
            try:
                backup = self._backup_calibration_csv_before_delete()
                self._rewrite_calibration_rows(kept_rows)
            except Exception as exc:
                messagebox.showerror("删除失败", f"删除校准记录失败：{exc}", parent=win)
                return
            self.locator.reset()
            self._update_calibration_status()
            refresh_records()
            self._log(f"{message_prefix}，共删除 {deleted_count} 行；删除前备份：{backup}")
            messagebox.showinfo("删除完成", f"{message_prefix}\n删除 CSV 行数：{deleted_count}\n备份文件：{backup}", parent=win)

        def delete_selected_batches():
            selected = batch_tree.selection()
            if not selected:
                messagebox.showinfo("删除选中的采样记录", "请先在“采样批次（删除误采）”表中选中一个或多个批次。", parent=win)
                return
            batches, _fallback_used = self._calibration_grouped_batches(record_rows)
            selected_batches = [batch for batch in batches if batch["key"] in selected]
            selected_labels = sorted({batch.get("label") or "未命名" for batch in selected_batches})
            selected_frames = sum(int(batch.get("valid_frames", 0) or 0) for batch in selected_batches)
            if not messagebox.askyesno(
                "确认删除",
                "删除当前表格选中的一次采样记录。\n"
                "适合某一次摆放错误、误点保存、信号明显异常时使用。\n\n"
                f"将删除选中的 {len(selected_batches)} 个 batch_id，涉及目标点：{'、'.join(selected_labels) or '-'}。\n"
                f"这些记录合计有效帧数：{selected_frames}。\n"
                "只删除当前选中的采样记录，本点其他采样不会删除。\n"
                "删除前会自动备份 calibration_samples.csv。是否继续？",
                parent=win,
                default=messagebox.NO,
            ):
                return
            delete_indices = set()
            for batch in selected_batches:
                if batch["key"] in selected:
                    delete_indices.update(batch["row_indices"])
            rows_only = [row for _idx, row in record_rows]
            kept_rows = [row for idx, row in enumerate(rows_only) if idx not in delete_indices]
            rewrite_after_delete(kept_rows, len(delete_indices), f"已删除 {len(selected)} 个校准批次")

        def delete_selected_points():
            selected = point_tree.selection()
            if not selected:
                messagebox.showinfo("清空该点全部样本（危险）", "请先在“点位总览（平时看这里）”表中选中一个或多个目标点。", parent=win)
                return
            labels = [point_items[iid]["label"] for iid in selected if iid in point_items]
            if not labels:
                return
            selected_batch_count = sum(int(point_items[iid].get("batch_count", 0) or 0) for iid in selected if iid in point_items)
            selected_frame_count = sum(int(point_items[iid].get("valid_frames", 0) or 0) for iid in selected if iid in point_items)
            if not messagebox.askyesno(
                "危险操作确认",
                "会删除该目标点在当前场景下的所有采样记录。\n"
                "仅在该点坐标填错、点位整体采错、或需要彻底重采时使用。大量正式采样后不建议使用。\n\n"
                f"目标点：{'、'.join(labels)}\n"
                f"将删除批次数：{selected_batch_count}\n"
                f"将删除样本帧数：{selected_frame_count}\n"
                "不会删除 correction 样本，也不会删除其他目标点。\n"
                "删除前会自动备份 calibration_samples.csv。\n\n"
                "确定要清空这些点的全部样本吗？",
                parent=win,
                default=messagebox.NO,
            ):
                return
            selected_points = {(
                point_items[iid]["label"],
                str(point_items[iid].get("x", "")),
                str(point_items[iid].get("z", "")),
            ) for iid in selected if iid in point_items}
            rows_only = [row for _idx, row in record_rows]
            kept_rows = []
            deleted = 0
            for row in rows_only:
                row_point = ((row.get("label") or "").strip(), str(row.get("known_wall_x", "")), str(row.get("known_wall_z", "")))
                if (row.get("sample_type") or "").strip() != "correction" and row_point in selected_points and self._row_matches_current_scene(row):
                    deleted += 1
                    continue
                kept_rows.append(row)
            rewrite_after_delete(kept_rows, deleted, f"已删除 {len(selected_points)} 个目标点的全部样本")

        btn_row = tk.Frame(win)
        btn_row.grid(row=3, column=0, sticky="ew", padx=10, pady=(6, 8))
        btn_row.columnconfigure(3, weight=1)
        tk.Button(btn_row, text="刷新列表", command=refresh_records).pack(side=tk.LEFT)
        tk.Button(btn_row, text="删除选中的采样记录", command=delete_selected_batches).pack(side=tk.LEFT, padx=8)
        tk.Button(btn_row, text="关闭", command=win.destroy).pack(side=tk.RIGHT)

        danger_frame = tk.LabelFrame(win, text="高级/危险操作")
        danger_frame.grid(row=4, column=0, sticky="ew", padx=10, pady=(0, 10))
        tk.Label(
            danger_frame,
            text="清空某点全部样本只适合点位整体采错或坐标填错。后续可预留“禁用/恢复选中采样记录”，比直接删除更安全。",
            anchor=tk.W,
            justify=tk.LEFT,
            wraplength=max(900, width - 120),
            fg="#7f1d1d",
        ).pack(fill=tk.X, padx=8, pady=(6, 4))
        tk.Button(
            danger_frame,
            text="清空该点全部样本（危险）",
            command=delete_selected_points,
            bg="#fee2e2",
            fg="#991b1b",
            activebackground="#fecaca",
            activeforeground="#7f1d1d",
        ).pack(anchor=tk.W, padx=8, pady=(0, 8))

        refresh_records()

    def _valid_rssi_values_for_frame(self, frame):
        values = []
        for anchor in self.anchors:
            if not anchor.enabled:
                continue
            value = frame.get(anchor.name)
            if value in (None, "", "MISS"):
                continue
            try:
                rssi = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(rssi):
                values.append(rssi)
        return values

    def _is_valid_calibration_frame(self, frame):
        return is_rssi_frame(frame) and len(self._valid_rssi_values_for_frame(frame)) >= 2

    def _has_recent_valid_rssi3(self, max_age_s=5.0):
        if not self.latest_frame or not self._is_valid_calibration_frame(self.latest_frame):
            return False
        return (time.time() - self.last_protocol_frame_time) <= max_age_s

    def _calibration_algorithm_text(self):
        rows = self._read_calibration_record_rows()
        points, batches, _fallback_used = self._calibration_point_summaries(rows)
        scene_stats = self._calibration_scene_sample_stats(rows)
        total = len(batches)
        labels = len(points)
        corrections = scene_stats["correction_rows"]
        residual_count, _residual_invalid = self._residual_sample_summary(rows)
        health = self._calibration_sample_health()
        profile = self._current_scene_profile()
        old_rows = scene_stats["incompatible_sample_count"]
        output_source = self.latest_output_source or "等待数据"
        fallback_active = "是" if "兜底" in output_source else "否"
        if residual_count > 0 and self.args.locator == "fusion_rssi":
            headline = "当前定位状态：三维融合修正可用"
            explanation = f"当前场景已有 {residual_count} 条可用残差样本，fusion_rssi 会动态生成 P_corr。"
            next_tip = "可以进入“蓝牙定位”页验证轨迹。"
        elif labels >= 3:
            headline = "当前定位状态：校准样本已建立"
            explanation = "已记录当前场景真实位置，可继续补采以增强残差修正模型。"
            next_tip = "建议使用 fusion_rssi 验证 P_geo、P_corr 和 P_final。"
        elif total > 0:
            headline = "当前定位状态：校准样本不足"
            explanation = "系统将主要依赖 RSSI 三维几何定位；如发现偏差，请继续采集真实位置样本。"
            next_tip = "请采集至少 3 个不同真实位置的校准样本，建议 9 点，每点 5-10 帧。"
        else:
            headline = "当前定位状态：当前场景尚未建立样本库"
            if old_rows:
                explanation = "已有历史样本与当前区域或信标布局不兼容，系统已隔离以避免污染当前定位。"
            else:
                explanation = "当前场景尚未建立三维残差修正样本。系统将主要依赖 RSSI 三维几何定位。"
            next_tip = "请生成当前区域的校准网格，并从 P001 开始采集真实位置校准样本。"
        if labels >= 3 and health["missing"]:
            headline = "当前定位状态：算法已可用，但校准覆盖不足。"
            explanation = "系统已经可以使用当前场景校准样本辅助修正，但建议继续采完整个网格，以提高稳定性。"
            next_tip = "建议优先采集未校准点：" + "、".join(health["missing"][:3]) + "。"
        elif labels >= 3 and health["low"]:
            headline = "当前定位状态：基础标定可用。"
            explanation = "已覆盖部分或全部当前网格，建议对校准样本较少的点再补采 1~2 组。"
            next_tip = "建议补采：" + "、".join(health["low"][:3]) + "。"
        elif labels >= 3 and health["score"] >= 80:
            headline = "当前定位状态：标定质量较好。"
            explanation = "当前样本覆盖较完整，可以进入实时定位验证。"
            next_tip = "可以进入蓝牙定位页，进行实时轨迹验证。"
        actual_algorithm = "-"
        if self.latest_position and self.latest_position.get("algorithm"):
            actual_algorithm = self._human_algorithm(self.latest_position.get("algorithm") or "")
        reason = self.latest_fallback_reason if self.latest_fallback_reason != "-" else "无"
        compact_source = output_source
        if compact_source in ("-", "", "等待数据"):
            compact_source = "等待样本/实时帧"
        return (
            f"{headline}\n"
            f"说明：{explanation}\n"
            f"当前建议：{next_tip}\n\n"
            f"{self._locator_recommendation_text()}\n"
            f"当前算法：{self.args.locator}\n"
            f"当前输出：{compact_source}\n"
            f"当前场景校准点：{labels} / 3 点；残差修正样本：{residual_count} 条\n"
            "详细 scene_id / anchor_hash / 历史兼容信息请看“开发者调试”。"
        )

    def _update_calibration_status(self):
        if "calibration" not in self.status_vars:
            return
        rows = self._read_calibration_record_rows()
        points, batches, _fallback_used = self._calibration_point_summaries(rows)
        scene_stats = self._calibration_scene_sample_stats(rows)
        total = len(batches)
        labels = len(points)
        corrections = scene_stats["correction_rows"]
        residual_count, _residual_invalid = self._residual_sample_summary(rows)
        if labels < 3:
            tip = "请至少采集3个不同真实位置的校准样本，建议9点，每点5-10帧"
        elif total < 15:
            tip = "可用，建议继续补充到9点，每点5-10帧"
        else:
            tip = "可用于 fusion_rssi 残差修正验证"
        self.status_vars["calibration"].set(
            f"当前场景校准样本：{total}批 / {labels}个点 / 残差可用{residual_count}条 / correction{corrections}行；{tip}"
        )
        if hasattr(self, "cal_algorithm_var"):
            self.cal_algorithm_var.set(self._calibration_algorithm_text())
        self._refresh_calibration_wizard_ui()

    def _plot_timer(self):
        if not self.refresh_paused and (self.plot_dirty or self._display_position_needs_refresh()):
            display_position = self._update_display_position()
            if display_position is not None:
                display_point = (
                    display_position["pos_x"],
                    display_position["pos_y"],
                    display_position["pos_z"],
                )
                self.latest_display_point_diag = (
                    f"({display_point[0]:.1f},{display_point[1]:.1f},{display_point[2]:.1f})"
                )
                previous_track_point = None
                if self.track_segments and self.track_segments[-1]:
                    previous_track_point = self.track_segments[-1][-1]
                if self.latest_position_frame_id != self.last_track_frame_id:
                    skip_track_append = False
                    if previous_track_point is not None and display_position.get("hold_position"):
                        delta = math.sqrt(
                            (display_point[0] - previous_track_point[0]) ** 2
                            + (display_point[1] - previous_track_point[1]) ** 2
                            + (display_point[2] - previous_track_point[2]) ** 2
                        )
                        skip_track_append = delta <= 0.75
                    if skip_track_append:
                        self.last_track_append_time = time.strftime("%H:%M:%S")
                        self.last_track_append_reason = (
                            f"new frame {self.latest_position_frame_id}; stationary hold, no track append"
                        )
                        self.pending_track_break = False
                        self.last_track_frame_id = self.latest_position_frame_id
                    else:
                        self._append_track(display_point, self.pending_track_break)
                        self.last_track_append_time = time.strftime("%H:%M:%S")
                        if previous_track_point is None:
                            self.last_track_append_reason = (
                                f"new frame {self.latest_position_frame_id}; first track point"
                            )
                        else:
                            delta = math.sqrt(
                                (display_point[0] - previous_track_point[0]) ** 2
                                + (display_point[1] - previous_track_point[1]) ** 2
                                + (display_point[2] - previous_track_point[2]) ** 2
                            )
                            self.last_track_append_reason = (
                                f"new frame {self.latest_position_frame_id}; delta={delta:.2f}cm"
                            )
                        self.pending_track_break = False
                        self.last_track_frame_id = self.latest_position_frame_id
                elif self.track_segments and self.track_segments[-1]:
                    self.track_segments[-1][-1] = display_point
                    self.last_track_append_reason = (
                        f"same frame {self.latest_position_frame_id}; marker refreshed"
                    )
                self._capture_thesis_test_snapshot(display_position)
            self.scene.redraw(
                self.track_segments,
                display_position,
                self.follow_robot,
                self.current_target,
                preserve_camera=True,
            )
            self.plot_update_count += 1
            self.last_plot_update_ts = time.time()
            self.last_plot_update_time = time.strftime("%H:%M:%S")
            if "plotdiag" in self.status_vars:
                self.status_vars["plotdiag"].set(self._diagnostic_text())
            self.plot_dirty = self._display_position_needs_refresh()
        elif "plotdiag" in self.status_vars:
            self.status_vars["plotdiag"].set(self._diagnostic_text())
        self.root.after(PLOT_INTERVAL_MS, self._plot_timer)

    def _display_position_needs_refresh(self):
        if self.latest_position is None or self.display_position is None:
            return False
        dx = self.latest_position.get("pos_x", 0.0) - self.display_position.get("pos_x", 0.0)
        dy = self.latest_position.get("pos_y", 0.0) - self.display_position.get("pos_y", 0.0)
        dz = self.latest_position.get("pos_z", 0.0) - self.display_position.get("pos_z", 0.0)
        return math.sqrt(dx * dx + dy * dy + dz * dz) > 0.35

    def _update_display_position(self):
        if self.latest_position is None:
            self.display_position = None
            return None
        target = self.latest_position
        if self.display_position is None or target.get("track_break"):
            self.display_position = target.copy()
            self._apply_coordinate_constraint(self.display_position, "display_init")
            return self.display_position
        if "live_rssi_display_fallback" in str(target.get("algorithm", "")):
            self.display_position = target.copy()
            self._apply_coordinate_constraint(self.display_position, "display_fallback")
            return self.display_position

        current = self.display_position.copy()
        dx = target["pos_x"] - current["pos_x"]
        dy = target["pos_y"] - current["pos_y"]
        dz = target["pos_z"] - current["pos_z"]
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        alpha = DISPLAY_SMOOTH_ALPHA
        if dist > DISPLAY_SPEED_LIMIT_CM and dist > 0:
            alpha = min(alpha, DISPLAY_SPEED_LIMIT_CM / dist)
        for key, delta in (("pos_x", dx), ("pos_y", dy), ("pos_z", dz)):
            current[key] = current[key] + delta * alpha
        for key in ("wall_x", "wall_z"):
            if key in target and key in current:
                current[key] = current[key] + (target[key] - current[key]) * alpha
            elif key in target:
                current[key] = target[key]
        current["quality"] = target.get("quality", current.get("quality", 0))
        current["status"] = target.get("status", current.get("status", ""))
        current["algorithm"] = target.get("algorithm", current.get("algorithm", ""))
        current["used_anchors"] = target.get("used_anchors", current.get("used_anchors", []))
        for key in ("hold_position", "stationary_state", "hold_reason", "position_jump_cm"):
            if key in target:
                current[key] = target[key]
        self._apply_coordinate_constraint(current, "display_smooth")
        self.display_position = current
        return self.display_position

    def _read_calibration_inputs(self):
        try:
            wall_x = float(self.cal_x_var.get())
            wall_z = float(self.cal_z_var.get())
        except ValueError:
            self._log(f"校准 {self._surface_coord_label()} 必须是数字。")
            return None

        label = self.cal_label_var.get().strip() or "unnamed"
        return label, wall_x, wall_z

    def _save_calibration_once(self, reload_locator=True):
        if not is_rssi_frame(self.latest_frame):
            self._log("还没有 RSSI3/RSSI4 数据，无法保存校准样本。")
            return False
        inputs = self._read_calibration_inputs()
        if inputs is None:
            return False
        label, wall_x, wall_z = inputs
        true_pos, true_error = self._get_true_position_for_calibration("calibration")
        if true_error:
            self._log(true_error)
            return False
        point_index, grid_size, _ = self._current_grid_meta()
        stats = compute_rssi_batch_stats([self.latest_frame])
        scene_meta = self._current_scene_profile()
        residual_meta = self._residual_meta_for_sample(wall_x, wall_z, self.latest_frame, stats, true_pos=true_pos)
        path = self.calibration.save_sample(
            label,
            wall_x,
            wall_z,
            self.latest_frame,
            sample_type="grid_calibration",
            batch_id=time.strftime("B%Y%m%d%H%M%S"),
            point_index=point_index,
            grid_size=grid_size,
            batch_stats=stats,
            scene_meta=scene_meta,
            residual_meta=residual_meta,
        )
        if reload_locator:
            self.locator.reset()
        self._update_calibration_status()
        self._log(f"校准样本已保存：{label} ({wall_x}, {wall_z}) -> {path}")
        return True

    def save_calibration_sample(self):
        if not self._save_calibration_once(reload_locator=True):
            return
        self._log("定位器已重新加载校准样本。")

    def start_continuous_calibration(self):
        if self.calibration_running:
            self._log("校准样本采集正在进行中。")
            self._refresh_calibration_wizard_ui()
            return
        if not self.grid_points:
            self.cal_quality_var.set("校准状态：请先点击“生成校准网格”，再开始采集校准样本。")
            self._log("尚未生成校准网格，无法开始采集校准样本。")
            self._refresh_calibration_wizard_ui()
            return
        try:
            count = int(self.cal_repeat_var.get())
        except ValueError:
            self._log("连续次数必须是整数，建议 5 或 10。")
            self._refresh_calibration_wizard_ui()
            return
        count = max(1, min(50, count))
        inputs = self._read_calibration_inputs()
        if inputs is None:
            self._refresh_calibration_wizard_ui()
            return
        true_pos, true_error = self._get_true_position_for_calibration("calibration")
        if true_error:
            self.cal_quality_var.set(true_error)
            self._log(true_error)
            self._refresh_calibration_wizard_ui()
            return
        if not self._has_recent_valid_rssi3():
            self.cal_quality_var.set("校准状态：未收到有效 RSSI3/RSSI4，无法完成校准样本采集。请先连接蓝牙并确认 A1/A2/A3 有数据。")
            self._log("未收到有效 RSSI3/RSSI4，无法开始标定采样。")
            self._refresh_calibration_wizard_ui()
            return
        label, wall_x, wall_z = inputs
        v_axis = self._surface_v_axis_label()
        point_index, grid_size, _ = self._current_grid_meta()
        self.calibration_batch_frames = []
        self.calibration_batch_stats = None
        self.calibration_batch_id = time.strftime("B%Y%m%d%H%M%S")
        self.calibration_batch_label = label
        self.calibration_batch_wall_x = wall_x
        self.calibration_batch_wall_z = wall_z
        self.calibration_batch_true_pos = true_pos
        self.calibration_batch_point_index = point_index
        self.calibration_batch_grid_size = grid_size
        self.calibration_pending = count
        self.calibration_running = True
        self.cal_multi_btn.config(text=f"采集中 0/{count}", state=tk.DISABLED)
        self.cal_save_btn.config(text="采集中，请等待", state=tk.DISABLED)
        self._set_calibration_action_button_state(self.cal_multi_btn, False, "#0f766e", "#0d9488")
        self._set_calibration_action_button_state(self.cal_save_btn, False, "#2563eb", "#1d4ed8")
        self.cal_progress_var.set(
            f"{label} 校准样本采集中：已采 0/{count}；P_true=({true_pos[0]:.1f}, {true_pos[1]:.1f}, {true_pos[2]:.1f})"
        )
        self.cal_quality_var.set("校准状态：正在采集校准样本，请保持开发板静止。")
        self.set_mode(AppMode.CALIBRATION)
        self._log(f"开始采集当前点：目标 {label}，共 {count} 帧，只统计有效 RSSI3/RSSI4。")
        self._refresh_calibration_wizard_ui()

    def _capture_calibration_frame(self, frame):
        if not self.calibration_running or self.calibration_pending <= 0:
            return
        if not self._is_valid_calibration_frame(frame):
            self.cal_quality_var.set("校准状态：收到数据但不是有效 RSSI3/RSSI4，继续等待有效帧。")
            self._refresh_calibration_wizard_ui()
            return
        self.calibration_batch_frames.append(frame.copy())
        self.calibration_pending -= 1
        target_count = len(self.calibration_batch_frames) + self.calibration_pending
        done = len(self.calibration_batch_frames)
        label = self.calibration_batch_label or self.cal_label_var.get().strip() or "unnamed"
        self.cal_multi_btn.config(text=f"采集中 {done}/{target_count}", state=tk.DISABLED)
        self.cal_progress_var.set(f"{label} 校准样本采集中：已采 {done}/{target_count}")
        if self.calibration_pending > 0:
            self._refresh_calibration_wizard_ui()
            return
        self.calibration_running = False
        self.cal_multi_btn.config(text="开始采集校准样本", state=tk.NORMAL)
        self.calibration_batch_stats = compute_rssi_batch_stats(self.calibration_batch_frames)
        save_text = "保存并进入下一个点"
        if self.calibration_batch_stats["quality_hint"] == "建议重采":
            save_text = "仍然保存并进入下一个点"
        self.cal_save_btn.config(text=save_text, state=tk.NORMAL)
        self._set_calibration_action_button_state(self.cal_multi_btn, True, "#0f766e", "#0d9488")
        self._set_calibration_action_button_state(self.cal_save_btn, True, "#2563eb", "#1d4ed8")
        self.cal_progress_var.set(f"{label} 校准样本采集完成，待保存（{done}/{target_count}）")
        self.cal_quality_var.set(
            f"校准状态：校准样本采集完成待保存；质量提示：{self.calibration_batch_stats['quality_hint']}，"
            f"有效帧 {self.calibration_batch_stats['valid_frames']}/{len(self.calibration_batch_frames)}"
        )
        self._log(
            f"当前点校准样本采集完成：{label}，"
            f"{self.cal_quality_var.get()}。点击“保存本点并进入下一个”或“作废重采”。"
        )
        self._refresh_calibration_wizard_ui()

    def save_current_calibration_batch(self):
        if self.calibration_running or self.calibration_pending > 0:
            self.cal_quality_var.set("当前点尚未完成采样，请先等待采满帧数。")
            self._log("当前点尚未完成校准样本采集，请先开始采集并等待采满帧数。")
            self._refresh_calibration_wizard_ui()
            return
        if not self.calibration_batch_frames:
            self.cal_quality_var.set("当前点尚未完成校准样本采集，请先开始采集并等待采满帧数。")
            self._log("当前没有待保存的批量校准结果，请先点击“开始采集校准样本”。")
            self._refresh_calibration_wizard_ui()
            return
        if not self.calibration_batch_label or self.calibration_batch_wall_x is None or self.calibration_batch_wall_z is None:
            inputs = self._read_calibration_inputs()
            if inputs is None:
                self._refresh_calibration_wizard_ui()
                return
            label, wall_x, wall_z = inputs
            true_pos, true_error = self._get_true_position_for_calibration("calibration")
            if true_error:
                self.cal_quality_var.set(true_error)
                self._log(true_error)
                self._refresh_calibration_wizard_ui()
                return
            point_index, grid_size, _ = self._current_grid_meta()
        else:
            label = self.calibration_batch_label
            wall_x = float(self.calibration_batch_wall_x)
            wall_z = float(self.calibration_batch_wall_z)
            true_pos = self.calibration_batch_true_pos
            point_index = self.calibration_batch_point_index
            grid_size = self.calibration_batch_grid_size
        stats = self.calibration_batch_stats or compute_rssi_batch_stats(self.calibration_batch_frames)
        saved_before = self._calibration_label_sample_count(label)
        scene_meta = self._current_scene_profile()
        path = None
        for frame in self.calibration_batch_frames:
            residual_meta = self._residual_meta_for_sample(wall_x, wall_z, frame, stats, true_pos=true_pos)
            path = self.calibration.save_sample(
                label,
                wall_x,
                wall_z,
                frame,
                sample_type="grid_calibration",
                batch_id=self.calibration_batch_id,
                point_index=point_index,
                grid_size=grid_size,
                batch_stats=stats,
                scene_meta=scene_meta,
                residual_meta=residual_meta,
            )
        self.calibration_batch_frames = []
        self.calibration_batch_stats = None
        self.calibration_batch_id = ""
        self.calibration_batch_label = ""
        self.calibration_batch_wall_x = None
        self.calibration_batch_wall_z = None
        self.calibration_batch_true_pos = None
        self.calibration_batch_point_index = ""
        self.calibration_batch_grid_size = ""
        self.cal_save_btn.config(text="保存本点并进入下一个", state=tk.NORMAL)
        self._set_calibration_action_button_state(self.cal_save_btn, True, "#2563eb", "#1d4ed8")
        self.locator.reset()
        self._update_calibration_status()
        saved_now = self._calibration_label_sample_count(label)
        self.cal_progress_var.set(f"{label} 保存成功，已追加 {max(0, saved_now - saved_before)} 帧；该点累计 {saved_now} 组样本。")
        self.cal_quality_var.set("保存成功：校准/残差样本库已刷新，fusion_rssi 将作用于后续实时定位帧。")
        self._log(f"已保存标定点 {label} 的批量样本（追加保存；该点累计 {saved_now} 组）-> {path}")
        self.next_grid_point()
        self._refresh_calibration_wizard_ui()

    def discard_current_calibration_batch(self):
        self.calibration_batch_frames = []
        self.calibration_batch_stats = None
        self.calibration_batch_id = ""
        self.calibration_batch_label = ""
        self.calibration_batch_wall_x = None
        self.calibration_batch_wall_z = None
        self.calibration_batch_true_pos = None
        self.calibration_batch_point_index = ""
        self.calibration_batch_grid_size = ""
        self.calibration_pending = 0
        self.calibration_running = False
        self.cal_multi_btn.config(text="开始采集校准样本", state=tk.NORMAL)
        self.cal_save_btn.config(text="保存本点并进入下一个", state=tk.NORMAL)
        self._set_calibration_action_button_state(self.cal_multi_btn, True, "#0f766e", "#0d9488")
        self._set_calibration_action_button_state(self.cal_save_btn, True, "#2563eb", "#1d4ed8")
        self.cal_progress_var.set("校准样本采集进度：已作废，请重新采集")
        self.cal_quality_var.set("质量提示：-")
        self._log("当前点批量校准样本已作废，可重新采集。")
        self._refresh_calibration_wizard_ui()

    def save_correction_sample(self):
        try:
            wall_x = float(self.correction_x_var.get())
            wall_z = float(self.correction_z_var.get())
            count = int(self.correction_count_var.get())
        except ValueError:
            self._log(f"纠错 {self._surface_coord_label()} 和帧数必须是数字。")
            self._refresh_calibration_wizard_ui()
            return
        true_pos, true_error = self._get_true_position_for_calibration("correction")
        if true_error:
            self.cal_quality_var.set(true_error)
            self._log(true_error)
            self._refresh_calibration_wizard_ui()
            return
        frames = list(self.recent_rssi_frames)[-max(1, min(30, count)) :]
        if not frames:
            self.cal_quality_var.set("暂无最近有效定位帧，无法保存修正样本。")
            self._log("暂无最近有效定位帧，无法保存修正样本。")
            self._refresh_calibration_wizard_ui()
            return
        label = time.strftime("CORR_%Y%m%d_%H%M%S")
        batch_id = time.strftime("C%Y%m%d%H%M%S")
        stats = compute_rssi_batch_stats(frames)
        scene_meta = self._current_scene_profile()
        path = None
        for frame in frames:
            residual_meta = self._residual_meta_for_sample(wall_x, wall_z, frame, stats, true_pos=true_pos)
            path = self.calibration.save_sample(
                label,
                wall_x,
                wall_z,
                frame,
                sample_type="correction",
                batch_id=batch_id,
                point_index="correction",
                grid_size="online",
                batch_stats=stats,
                scene_meta=scene_meta,
                residual_meta=residual_meta,
            )
        self.locator.reset()
        self._update_calibration_status()
        self.set_mode("在线纠错模式")
        self.cal_quality_var.set("残差修正样本已保存；将作用于后续 fusion_rssi 实时定位帧。")
        if hasattr(self, "connection_feedback_var"):
            self.connection_feedback_var.set("残差修正样本已保存；如果当前红点未立即移动，会在后续 RSSI4 帧中生效。")
        self._log(
            f"已保存在线残差修正样本 {label}：P_true=({true_pos[0]:.1f}, {true_pos[1]:.1f}, {true_pos[2]:.1f})，"
            f"{len(frames)} 帧，{stats['quality_hint']} -> {path}"
        )
        self._refresh_calibration_wizard_ui()

    def clear_track(self):
        self.track_segments = [[]]
        self.pending_track_break = False
        self.thesis_test_recent_samples.clear()
        self.thesis_test_last_recorded_frame_id = 0
        self.thesis_track_start_ts = 0.0
        self.thesis_track_last_ts = 0.0
        self.last_track_frame_id = self.latest_position_frame_id
        self.latest_position = None
        self.display_position = None
        self.last_valid_live_position = None
        self.stationary_state = "waiting"
        self.hold_reason = "-"
        self.position_jump_cm = "-"
        self.pending_jump_candidate = None
        self.pending_jump_count = 0
        self.last_track_append_time = "-"
        self.last_track_append_reason = "track cleared; waiting for next frame"
        self.plot_dirty = True
        if "track" in self.status_vars:
            self.status_vars["track"].set(f"轨迹点：0，数据帧：{self.packet_count}")
        self.scene.redraw(
            self.track_segments,
            None,
            self.follow_robot,
            self.current_target,
            preserve_camera=True,
        )
        self._log("历史轨迹和当前红点已清空；蓝牙连接、串口线程、信标和采样目标点均保留，下一帧会继续绘制。")
        return
        self._clear_track_state(log=False)
        self.locator.reset()
        self._log("轨迹与定位平滑状态已清空。")

    def reset_static_test_state(self):
        """Reset location history for a new static probe without stopping live serial input."""
        self._reset_live_position_state("static_test_reset")
        self.stationary_state = "waiting"
        self.hold_reason = "-"
        self.position_jump_cm = "-"
        self.pending_jump_candidate = None
        self.pending_jump_count = 0
        self.locator.reset()
        if "track" in self.status_vars:
            self.status_vars["track"].set(f"轨迹点：0，数据帧：{self.packet_count}")
        self._force_scene_redraw(preserve_camera=True)
        self._log("静态测试定位状态已重置：已清空轨迹、红点、KNN/融合历史平滑和实时滤波缓存；串口连接保持不变，等待下一帧。")

    def toggle_pause(self):
        self.refresh_paused = not self.refresh_paused
        self.pause_btn.config(text="继续刷新" if self.refresh_paused else "暂停刷新")
        self._log("画面刷新已暂停，数据仍继续接收。" if self.refresh_paused else "画面刷新已恢复。")

    def reset_view(self):
        self.scene.reset_view()
        self._log("视角已恢复默认。")

    def top_view(self):
        self.scene.top_view()
        self._log("已切换到俯视图。")

    def side_view(self):
        self.scene.side_view()
        self._log("已切换到侧视图。")

    def zoom_in(self):
        self.scene.zoom_in()
        self._log("视图已放大。")

    def zoom_out(self):
        self.scene.zoom_out()
        self._log("视图已缩小。")

    def toggle_follow(self):
        self.follow_robot = not self.follow_robot
        self.follow_btn.config(text="取消跟随" if self.follow_robot else "跟随机器人")
        self.status_vars["follow"].set("跟随状态：开启" if self.follow_robot else "跟随状态：关闭")
        if self.follow_robot and self.latest_position:
            self.scene.pan_to(self.latest_position)
        self.plot_dirty = True
        self._log("已开启跟随机器人。" if self.follow_robot else "已关闭跟随机器人。")

    def export_experiment_summary(self):
        total_track = sum(len(segment) for segment in self.track_segments)
        cal_summary = self.calibration.summary()
        locator_name = (
            self.latest_position.get("algorithm", self.args.locator)
            if self.latest_position
            else self.args.locator
        )
        lines = self.stats.experiment_summary_lines(cal_summary, total_track, locator_name)
        if self.recent_raw_lines:
            lines.append("Recent non-protocol serial lines:")
            lines.extend(f"  {line}" for line in self.recent_raw_lines)
        path = Path(__file__).resolve().parent / "experiment_summary.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        for line in lines:
            self._log(line)
        self._log(f"实验记录/答辩摘要已导出：{path}")

    def _log_summary(self):
        for line in self.stats.summary_lines():
            self._log(line)

    def _log(self, message):
        ts = time.strftime("%H:%M:%S")
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{ts}] {message}\n")
        self.last_ui_log_update_ts = time.time()
        lines = self.log_text.get("1.0", tk.END).splitlines()
        if len(lines) > MAX_LOG_LINES:
            self.log_text.delete("1.0", f"{len(lines) - MAX_LOG_LINES}.0")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def on_close(self):
        try:
            self._stop_source(silent=True, wait_timeout=3.5)
        except Exception as exc:
            self.stop_event.set()
            self.last_source_stop_diag = f"关闭窗口时请求停止数据源失败：{exc}"
        self._log_summary()
        if self.csv_file:
            self.csv_file.close()
        self.root.destroy()


def main():
    args = parse_args()
    config, config_path = load_config(args.config)
    args.locator = resolve_default_locator(args, config)
    apply_config(config)
    args.config_data = config
    args.config_path = config_path
    root = tk.Tk()
    Rssi3MonitorApp(root, args)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())



