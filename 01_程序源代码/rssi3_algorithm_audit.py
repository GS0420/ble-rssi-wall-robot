"""Offline algorithm-chain audit for rssi3_3d_monitor.py.

This script does not start Tkinter, open COM ports, modify CSV files, or touch
STM32 code. It imports the monitor module and checks coordinate semantics,
RSSI distance units, geometric/WCL/fusion behavior, residual-save semantics,
ResidualCorrectionModel counting, and the current calibration CSV quality.
"""

from __future__ import annotations

import csv
import math
import statistics
from pathlib import Path

import rssi3_3d_monitor as mon


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "rssi3_config.json"
CALIBRATION_PATH = ROOT / "calibration_samples.csv"


GROUND_AREA = "平面地面实验"
WALL_AREA = "垂直墙面实验"
FREE_AREA = "自由空间/实验区域"


class Report:
    def __init__(self) -> None:
        self.pass_items: list[str] = []
        self.warn_items: list[str] = []
        self.fail_items: list[str] = []
        self.details: list[str] = []

    def ok(self, text: str) -> None:
        self.pass_items.append(text)

    def warn(self, text: str) -> None:
        self.warn_items.append(text)

    def fail(self, text: str) -> None:
        self.fail_items.append(text)

    def detail(self, text: str = "") -> None:
        self.details.append(text)

    def print(self) -> None:
        print("=" * 78)
        print("RSSI3/RSSI4 algorithm audit report")
        print("=" * 78)
        for title, items in (("PASS", self.pass_items), ("WARNING", self.warn_items), ("FAIL", self.fail_items)):
            print(f"\n[{title}]")
            if not items:
                print("  - none")
            for item in items:
                print(f"  - {item}")
        if self.details:
            print("\n[DETAILS]")
            for line in self.details:
                print(line)
        print("\n[SUMMARY]")
        print(f"  PASS={len(self.pass_items)} WARNING={len(self.warn_items)} FAIL={len(self.fail_items)}")
        print("=" * 78)


def is_finite_tuple(values) -> bool:
    try:
        return all(math.isfinite(float(v)) for v in values)
    except (TypeError, ValueError):
        return False


def distance3(left, right) -> float:
    return math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(left, right)))


def rssi_from_distance_cm(distance_cm: float, rssi_at_1m: float = -48.0, path_loss_n: float = 2.2) -> float:
    distance_cm = max(10.0, float(distance_cm))
    return rssi_at_1m - 10.0 * path_loss_n * math.log10(distance_cm / 100.0)


def make_config(area_type: str, width: float = 80.0, height: float = 80.0, display_y: float = 12.0) -> dict:
    if mon.is_wall_area(area_type):
        anchors = [
            {"name": "A1", "mac": "6CE4A400C9A7", "x": 0.0, "y": display_y, "z": 0.0, "enabled": True},
            {"name": "A2", "mac": "6CE4A400C9D1", "x": 0.0, "y": display_y, "z": height, "enabled": True},
            {"name": "A3", "mac": "18690AE10ACB", "x": width, "y": display_y, "z": 0.0, "enabled": True},
            {"name": "A4", "mac": "20A7165EBA5E", "x": width, "y": display_y, "z": height, "enabled": True},
        ]
    elif mon.is_free_space_area(area_type):
        depth = max(40.0, min(width, height))
        anchors = [
            {"name": "A1", "mac": "6CE4A400C9A7", "x": 0.0, "y": 0.0, "z": 0.0, "enabled": True},
            {"name": "A2", "mac": "6CE4A400C9D1", "x": width, "y": 0.0, "z": 0.0, "enabled": True},
            {"name": "A3", "mac": "18690AE10ACB", "x": 0.0, "y": depth, "z": 0.0, "enabled": True},
            {"name": "A4", "mac": "20A7165EBA5E", "x": width, "y": depth, "z": height, "enabled": True},
        ]
    else:
        anchors = [
            {"name": "A1", "mac": "6CE4A400C9A7", "x": 0.0, "y": 0.0, "z": 0.0, "enabled": True},
            {"name": "A2", "mac": "6CE4A400C9D1", "x": 0.0, "y": height, "z": height, "enabled": True},
            {"name": "A3", "mac": "18690AE10ACB", "x": width, "y": 0.0, "z": 0.0, "enabled": True},
            {"name": "A4", "mac": "20A7165EBA5E", "x": width, "y": height, "z": height, "enabled": True},
        ]
    return {
        "surface": {"model": "plane", "area_type": area_type},
        "wall": {"width_cm": width, "height_cm": height, "display_y_cm": display_y},
        "anchors": anchors,
        "filter": {"position_ema_alpha": 0.35, "track_break_distance_cm": 180},
        "display": {"smoothing_level": "medium"},
        "knn": {"k": 3, "min_samples": 3},
        "defaults": {"algorithm": "fusion_rssi"},
    }


def scene_profile(grid_size: str = "3x3") -> dict:
    return {
        "scene_id": mon.scene_profile_id(
            area_type=mon.SURFACE_AREA_TYPE,
            width=80.0,
            height=80.0,
            grid_size=grid_size,
            anchors=mon.enabled_anchors(),
        ),
        "anchor_layout_hash": mon.anchor_layout_hash(mon.enabled_anchors()),
        "area_width_cm": 80.0,
        "area_height_cm": 80.0,
        "area_type": mon.SURFACE_AREA_TYPE,
        "grid_size": str(grid_size),
    }


def make_frame_from_xyz(label: str, point_xyz: tuple[float, float, float], round_id: int = 1) -> dict:
    fields = {
        "PROTOCOL": "RSSI4",
        "ROUND": round_id,
        "FIND": 4,
        "DUR": 800,
        "RAW_LINE": "",
    }
    for idx, anchor in enumerate(mon.enabled_anchors(), start=1):
        xyz = mon.anchor_xyz(anchor, area_type=mon.SURFACE_AREA_TYPE, display_y=mon.DEFAULT_Y)
        distance = distance3(point_xyz, xyz)
        rssi = rssi_from_distance_cm(distance, rssi_at_1m=-48.0, path_loss_n=2.2)
        fields[f"A{idx}"] = round(rssi, 2)
        fields[f"V{idx}"] = 1
        fields[f"AGE{idx}"] = 0.0
        fields[f"CONF{idx}"] = 100
        fields[f"S{idx}"] = "GOOD"
    fields["RAW_LINE"] = "RSSI4," + ",".join(
        f"{key}={fields[key]}"
        for key in (
            "ROUND",
            "FIND",
            "DUR",
            "A1",
            "A2",
            "A3",
            "A4",
            "V1",
            "V2",
            "V3",
            "V4",
            "AGE1",
            "AGE2",
            "AGE3",
            "AGE4",
            "CONF1",
            "CONF2",
            "CONF3",
            "CONF4",
            "S1",
            "S2",
            "S3",
            "S4",
        )
    )
    fields["LABEL"] = label
    return fields


def make_fusion_locator(calibration_path: Path | None = None) -> mon.FusionRssiLocator:
    anchors = mon.enabled_anchors()
    if calibration_path is None:
        calibration_path = ROOT / "__algorithm_audit_missing_calibration.csv"
    knn = mon.FingerprintKnnLocator(
        anchors,
        str(calibration_path),
        mon.WeightedCentroidLocator(anchors),
        k=3,
        min_samples=3,
        scene_profile_provider=scene_profile,
    )
    return mon.FusionRssiLocator(
        anchors,
        str(calibration_path),
        knn,
        k=3,
        min_samples=3,
        scene_profile_provider=scene_profile,
    )


def fake_app() -> object:
    app = mon.Rssi3MonitorApp.__new__(mon.Rssi3MonitorApp)
    app.anchors = mon.enabled_anchors()
    app.wall_width = 80.0
    app.wall_height = 80.0
    app.calibration_residual_baseline_source = "-"
    return app


def check_coordinate_system(report: Report) -> None:
    mon.apply_config(make_config(GROUND_AREA, display_y=80.0))
    ground_xyz = {a.name: mon.anchor_xyz(a, area_type=mon.SURFACE_AREA_TYPE, display_y=mon.DEFAULT_Y) for a in mon.enabled_anchors()}
    if all(abs(xyz[2]) < 1e-9 for xyz in ground_xyz.values()):
        report.ok("Ground anchor_xyz keeps all anchors on z=0.")
    else:
        report.fail(f"Ground anchor_xyz z mismatch: {ground_xyz}")
    expected = {"A1": (0.0, 0.0, 0.0), "A2": (0.0, 80.0, 0.0), "A3": (80.0, 0.0, 0.0), "A4": (80.0, 80.0, 0.0)}
    if all(distance3(ground_xyz[name], xyz) < 1e-6 for name, xyz in expected.items()):
        report.ok("Ground recommended A1/A2/A3/A4 layout matches X/Y plane semantics.")
    else:
        report.fail(f"Ground recommended layout mismatch: actual={ground_xyz}, expected={expected}")

    app = fake_app()
    true_ground = app._surface_position_to_true_xyz(12.0, 34.0)
    if true_ground == (12.0, 34.0, 0.0):
        report.ok("Ground _surface_position_to_true_xyz returns (x,y,0).")
    else:
        report.fail(f"Ground true-position mapping mismatch: {true_ground}")

    mon.apply_config(make_config(WALL_AREA, display_y=12.0))
    app = fake_app()
    true_wall = app._surface_position_to_true_xyz(12.0, 34.0)
    if true_wall == (12.0, 12.0, 34.0):
        report.ok("Wall _surface_position_to_true_xyz returns (x,display_y,z).")
    else:
        report.fail(f"Wall true-position mapping mismatch: {true_wall}")

    mon.apply_config(make_config(FREE_AREA, display_y=40.0))
    free_xyz = {a.name: mon.anchor_xyz(a, area_type=mon.SURFACE_AREA_TYPE, display_y=mon.DEFAULT_Y) for a in mon.enabled_anchors()}
    if len({round(xyz[2], 3) for xyz in free_xyz.values()}) > 1:
        report.ok("Free-space anchor_xyz preserves independent z values.")
    else:
        report.warn(f"Free-space test layout is nearly coplanar in z: {free_xyz}")


def check_rssi_distance_model(report: Report) -> None:
    rssis = [-30, -40, -50, -60, -70]
    distances = [mon.rssi_to_distance_cm(r) for r in rssis]
    if all(d is not None and math.isfinite(d) for d in distances):
        report.ok(f"RSSI distance outputs are finite: {list(zip(rssis, [round(d, 2) for d in distances]))}")
    else:
        report.fail(f"RSSI distance produced invalid values: {list(zip(rssis, distances))}")
    if all(distances[i] <= distances[i + 1] for i in range(len(distances) - 1)):
        report.ok("RSSI distance is monotonic increasing as RSSI becomes weaker.")
    else:
        report.fail(f"RSSI distance is not monotonic: {distances}")
    if 9.9 <= distances[0] <= 100.0 and 100.0 <= distances[-1] <= 500.1:
        report.ok("RSSI distance clamp range is sane for -30..-70 dBm.")
    else:
        report.warn(f"RSSI distance clamp may need review: {distances}")


def check_wcl(report: Report) -> None:
    mon.apply_config(make_config(GROUND_AREA, display_y=80.0))
    locator = make_fusion_locator()

    def frame(values: dict[str, float]) -> dict:
        data = {"PROTOCOL": "RSSI4", "ROUND": 1, "FIND": 4, "DUR": 800}
        for idx in range(1, 5):
            data[f"A{idx}"] = values.get(f"A{idx}", -75.0)
            data[f"V{idx}"] = 1
            data[f"AGE{idx}"] = 0.0
            data[f"CONF{idx}"] = 100
            data[f"S{idx}"] = "GOOD"
        return data

    checks = [
        ("A1 strongest", frame({"A1": -38, "A2": -75, "A3": -75, "A4": -78}), lambda r: r["pos_x"] < 35 and r["pos_y"] < 35),
        ("A4 strongest", frame({"A1": -78, "A2": -75, "A3": -75, "A4": -38}), lambda r: r["pos_x"] > 45 and r["pos_y"] > 45),
        ("equal RSSI", frame({"A1": -55, "A2": -55, "A3": -55, "A4": -55}), lambda r: 30 <= r["pos_x"] <= 50 and 30 <= r["pos_y"] <= 50),
    ]
    for name, test_frame, predicate in checks:
        result = locator._wcl_surface_from_frame(test_frame)
        if isinstance(result, dict) and is_finite_tuple((result["pos_x"], result["pos_y"], result["pos_z"])) and predicate(result):
            report.ok(f"WCL sanity passed: {name} -> ({result['pos_x']:.1f},{result['pos_y']:.1f},{result['pos_z']:.1f})")
        else:
            report.fail(f"WCL sanity failed: {name} -> {result}")


def check_geometry_and_fusion(report: Report) -> None:
    mon.apply_config(make_config(GROUND_AREA, display_y=80.0))
    points = {
        "P001": (0.0, 0.0, 0.0),
        "P003": (80.0, 0.0, 0.0),
        "P005": (40.0, 40.0, 0.0),
        "P007": (0.0, 80.0, 0.0),
        "P009": (80.0, 80.0, 0.0),
    }
    fusion = make_fusion_locator()
    geo2d = mon.GeometricRssiLocator(mon.enabled_anchors())
    geo3d = mon.Geometric3DRssiLocator(mon.enabled_anchors())
    for idx, (label, true_pos) in enumerate(points.items(), start=1):
        frame = make_frame_from_xyz(label, true_pos, round_id=idx)
        surface = geo2d.locate(frame)
        free3d = geo3d.locate(frame)
        fused = fusion.locate(frame)
        if not isinstance(surface, dict):
            report.fail(f"{label}: GeometricRssiLocator returned no result.")
        elif not is_finite_tuple((surface.get("wall_x"), surface.get("wall_z"))):
            report.fail(f"{label}: GeometricRssiLocator returned non-finite surface result: {surface}")
        else:
            report.ok(f"{label}: surface GeometricRssiLocator finite, residual={surface.get('residual_cm')}")
        if isinstance(free3d, dict) and free3d.get("algorithm") == "geometric_3d_rssi":
            residual = float(free3d.get("residual_cm") or 0.0)
            if residual > 250.0:
                report.warn(f"{label}: raw 3D geometry is high-residual in coplanar ground layout ({residual:.1f} cm); expected degeneracy.")
        if not isinstance(fused, dict):
            report.fail(f"{label}: fusion_rssi returned no result.")
            continue
        coords = (fused.get("pos_x"), fused.get("pos_y"), fused.get("pos_z"))
        if not is_finite_tuple(coords):
            report.fail(f"{label}: fusion_rssi returned non-finite result: {fused}")
            continue
        if abs(float(fused["pos_z"])) > 1e-6:
            report.fail(f"{label}: ground fusion_rssi did not constrain z=0: {coords}")
        elif -80.0 <= float(fused["pos_x"]) <= 160.0 and -80.0 <= float(fused["pos_y"]) <= 160.0:
            report.ok(
                f"{label}: fusion_rssi finite and inside expanded ground range -> "
                f"({float(fused['pos_x']):.1f},{float(fused['pos_y']):.1f},{float(fused['pos_z']):.1f}), "
                f"C_geo={float(fused.get('confidence_geo', 0.0) or 0.0):.2f}, C_wcl={float(fused.get('confidence_wcl', 0.0) or 0.0):.2f}"
            )
        else:
            report.fail(f"{label}: fusion_rssi flew outside expanded ground range: {coords}, status={fused.get('status')}")


def check_residual_save_semantics(report: Report) -> None:
    mon.apply_config(make_config(GROUND_AREA, display_y=80.0))
    app = fake_app()
    frame = make_frame_from_xyz("P005", (40.0, 40.0, 0.0), round_id=50)
    meta = app._residual_meta_for_sample(40.0, 40.0, frame, batch_stats={"valid_frames": 5}, true_pos=(40.0, 40.0, 0.0))
    version = str(meta.get("residual_model_version", ""))
    if "raw_3d_baseline" in version:
        report.fail(f"Ground residual save still uses raw 3D baseline: {version}")
    elif "surface_constrained_baseline" in version:
        report.ok(f"Ground residual save uses surface baseline: {version}")
    else:
        report.warn(f"Ground residual baseline source is unusual: {version}")
    if all(key in meta for key in ("geo_x", "geo_y", "geo_z", "residual_dx", "residual_dy", "residual_dz")):
        report.ok(
            "Residual meta stores geo and residual fields from baseline, not display smoothing "
            f"(quality={meta.get('residual_quality')}, residual=({meta.get('residual_dx')},{meta.get('residual_dy')},{meta.get('residual_dz')}))."
        )
    else:
        report.fail(f"Residual meta missing geo/residual fields for ideal frame: {meta}")
    try:
        residual_norm = math.sqrt(
            float(meta.get("residual_dx", 0.0)) ** 2
            + float(meta.get("residual_dy", 0.0)) ** 2
            + float(meta.get("residual_dz", 0.0)) ** 2
        )
    except (TypeError, ValueError):
        residual_norm = float("inf")
    if residual_norm > math.hypot(80, 80) * 2.0 and meta.get("residual_quality") != "invalid_geo":
        report.fail(f"Large residual was not marked invalid_geo: norm={residual_norm:.1f}, meta={meta}")
    else:
        report.ok("Residual quality gate protects against very large baseline residuals.")


def write_synthetic_residual_csv(path: Path) -> None:
    mon.apply_config(make_config(GROUND_AREA, display_y=80.0))
    fields = list(mon.CALIBRATION_CSV_FIELDS)
    scene = scene_profile()
    points = [
        ("P001", (0.0, 0.0, 0.0)),
        ("P002", (40.0, 0.0, 0.0)),
        ("P003", (80.0, 0.0, 0.0)),
        ("P004", (0.0, 40.0, 0.0)),
        ("P005", (40.0, 40.0, 0.0)),
        ("P006", (80.0, 40.0, 0.0)),
        ("P007", (0.0, 80.0, 0.0)),
        ("P008", (40.0, 80.0, 0.0)),
        ("P009", (80.0, 80.0, 0.0)),
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for idx, (label, true_pos) in enumerate(points, start=1):
            frame = make_frame_from_xyz(label, true_pos, round_id=idx)
            row = {field: "" for field in fields}
            row.update(
                {
                    "timestamp": f"2026-05-19T00:00:{idx:02d}",
                    "sample_type": "grid_calibration",
                    "batch_id": f"B_SYN_{idx:03d}",
                    "point_index": idx,
                    "grid_size": "3x3",
                    "label": label,
                    "scene_id": scene["scene_id"],
                    "anchor_layout_hash": scene["anchor_layout_hash"],
                    "area_width_cm": 80,
                    "area_height_cm": 80,
                    "area_type": mon.SURFACE_AREA_TYPE,
                    "known_wall_x": true_pos[0],
                    "known_wall_z": true_pos[1],
                    "true_x": true_pos[0],
                    "true_y": true_pos[1],
                    "true_z": true_pos[2],
                    "geo_x": true_pos[0] - 10.0,
                    "geo_y": true_pos[1] + 5.0,
                    "geo_z": true_pos[2],
                    "residual_dx": 10.0,
                    "residual_dy": -5.0,
                    "residual_dz": 0.0,
                    "residual_quality": "good",
                    "valid_frames": 5,
                }
            )
            for anchor_idx in range(1, 5):
                row[f"mean_a{anchor_idx}"] = frame[f"A{anchor_idx}"]
                row[f"a{anchor_idx}"] = frame[f"A{anchor_idx}"]
                row[f"v{anchor_idx}"] = 1
                row[f"age{anchor_idx}"] = 0.0
                row[f"conf{anchor_idx}"] = 100
                row[f"s{anchor_idx}"] = "GOOD"
            writer.writerow(row)


def check_residual_model(report: Report) -> None:
    path = ROOT / "__algorithm_audit_synthetic_residual.csv"
    try:
        write_synthetic_residual_csv(path)
        model = mon.ResidualCorrectionModel(mon.enabled_anchors(), path, scene_profile_provider=scene_profile, k=3)
        frame = make_frame_from_xyz("P005", (40.0, 40.0, 0.0), round_id=100)
        geo_result = {
            "pos_x": 40.0,
            "pos_y": 40.0,
            "pos_z": 0.0,
            "estimated_distances": {},
        }
        estimate = model.estimate(frame, geo_result)
        delta = estimate.get("delta_hat")
        if estimate.get("available_sample_count") == 9 and estimate.get("available_label_count") == 9:
            report.ok("ResidualCorrectionModel distinguishes available samples/labels from selected top-k.")
        else:
            report.fail(f"ResidualCorrectionModel availability counts wrong: {estimate}")
        if estimate.get("selected_sample_count") == 3 and estimate.get("used_sample_count") == 3:
            report.ok("ResidualCorrectionModel keeps selected_sample_count=top-k instead of treating it as library size.")
        else:
            report.fail(f"ResidualCorrectionModel selected count wrong: {estimate}")
        if delta and abs(float(delta[0]) - 10.0) < 1.0 and abs(float(delta[1]) + 5.0) < 1.0:
            report.ok(f"ResidualCorrectionModel estimates fixed synthetic delta: {tuple(round(float(v), 2) for v in delta)}")
        else:
            report.fail(f"ResidualCorrectionModel fixed-delta estimate failed: {estimate}")
    finally:
        try:
            if path.exists():
                path.unlink()
        except OSError as exc:
            report.warn(f"Could not delete temporary synthetic audit CSV {path}: {exc}")


def load_current_config() -> None:
    if CONFIG_PATH.exists():
        config, _path = mon.load_config(str(CONFIG_PATH))
        mon.apply_config(config)


def float_or_none(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def audit_current_csv(report: Report) -> None:
    load_current_config()
    scene = {
        "scene_id": mon.scene_profile_id(
            area_type=mon.SURFACE_AREA_TYPE,
            width=mon.DEFAULT_VIEW_CENTER[0] * 2.0,
            height=mon.DEFAULT_VIEW_CENTER[2] * 2.0,
            grid_size="3x3",
            anchors=mon.enabled_anchors(),
        ),
        "anchor_layout_hash": mon.anchor_layout_hash(mon.enabled_anchors()),
    }
    width = mon.DEFAULT_VIEW_CENTER[0] * 2.0
    height = mon.DEFAULT_VIEW_CENTER[2] * 2.0
    diag = math.hypot(width, height) if width > 0.0 and height > 0.0 else 160.0
    report.detail("")
    report.detail("[CSV AUDIT]")
    report.detail(f"  calibration_csv={CALIBRATION_PATH}")
    report.detail(f"  current_scene_id={scene['scene_id']}")
    report.detail(f"  anchor_layout_hash={scene['anchor_layout_hash']}")
    report.detail(f"  area={width:.1f} x {height:.1f}, diag={diag:.1f}, area_type={mon.SURFACE_AREA_TYPE}")
    if not CALIBRATION_PATH.exists():
        report.warn("calibration_samples.csv does not exist; CSV audit skipped.")
        return
    rows: list[dict] = []
    with CALIBRATION_PATH.open("r", encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        for line_no, row in enumerate(reader, start=2):
            row["_line_no"] = str(line_no)
            rows.append(row)
    current_rows = [
        row
        for row in rows
        if (row.get("scene_id") or "").strip() == scene["scene_id"]
        and (row.get("anchor_layout_hash") or "").strip() == scene["anchor_layout_hash"]
        and (row.get("sample_type") or "grid_calibration").strip() == "grid_calibration"
    ]
    labels = {}
    batches = set()
    invalid = 0
    baseline_sources = {}
    over_limit = []
    for row in current_rows:
        label = (row.get("label") or "(no label)").strip()
        batches.add((row.get("batch_id") or f"line:{row.get('_line_no')}").strip())
        quality = (row.get("residual_quality") or "").strip()
        if quality == "invalid_geo":
            invalid += 1
        version = (row.get("residual_model_version") or "").strip()
        source = version.replace("residual_3d_v1_", "") if version.startswith("residual_3d_v1_") else (version or "(empty)")
        baseline_sources[source] = baseline_sources.get(source, 0) + 1
        dx = float_or_none(row.get("residual_dx"))
        dy = float_or_none(row.get("residual_dy"))
        dz = float_or_none(row.get("residual_dz"))
        norm = None if dx is None or dy is None or dz is None else math.sqrt(dx * dx + dy * dy + dz * dz)
        entry = labels.setdefault(label, {"rows": 0, "batches": set(), "norms": [], "qualities": {}, "bad": []})
        entry["rows"] += 1
        entry["batches"].add(row.get("batch_id") or f"line:{row.get('_line_no')}")
        entry["qualities"][quality or "(empty)"] = entry["qualities"].get(quality or "(empty)", 0) + 1
        if norm is not None:
            entry["norms"].append(norm)
            if norm > 2.0 * diag:
                bad = {
                    "line": row.get("_line_no"),
                    "label": label,
                    "batch_id": row.get("batch_id", ""),
                    "norm": norm,
                    "quality": quality,
                    "source": source,
                    "true": (row.get("true_x"), row.get("true_y"), row.get("true_z")),
                    "geo": (row.get("geo_x"), row.get("geo_y"), row.get("geo_z")),
                }
                entry["bad"].append(bad)
                over_limit.append(bad)
    report.detail(f"  total_rows={len(rows)} current_scene_rows={len(current_rows)}")
    report.detail(f"  current_points={len(labels)} current_batches={len(batches)} invalid_geo_rows={invalid}")
    report.detail(f"  baseline_source_distribution={baseline_sources}")
    report.detail("  per-point residual_norm:")
    for label in sorted(labels):
        item = labels[label]
        norms = item["norms"]
        if norms:
            line = (
                f"    {label}: rows={item['rows']} batches={len(item['batches'])} "
                f"norm_min/mean/max={min(norms):.1f}/{statistics.mean(norms):.1f}/{max(norms):.1f} "
                f"quality={item['qualities']}"
            )
        else:
            line = f"    {label}: rows={item['rows']} batches={len(item['batches'])} no residual_norm quality={item['qualities']}"
        report.detail(line)
    if over_limit:
        report.warn(f"CSV has {len(over_limit)} current-scene rows with residual_norm > 2x scene diagonal; recommend deleting/re-sampling those batches.")
        report.detail("  rows with residual_norm > 2x diag:")
        for bad in over_limit[:20]:
            report.detail(
                "    line={line} label={label} batch={batch_id} norm={norm:.1f} quality={quality} source={source} true={true} geo={geo}".format(
                    **bad
                )
            )
        if len(over_limit) > 20:
            report.detail(f"    ... {len(over_limit) - 20} more")
    else:
        report.ok("Current CSV has no current-scene residual rows above 2x scene diagonal.")
    if any("raw_3d_baseline" in source for source in baseline_sources):
        report.warn("Current CSV still contains raw_3d_baseline rows for the current scene; these should not train surface residual correction.")
    if not current_rows:
        report.warn("No current-scene grid_calibration rows matched current scene_id/hash.")


def main() -> int:
    report = Report()
    check_coordinate_system(report)
    check_rssi_distance_model(report)
    check_wcl(report)
    check_geometry_and_fusion(report)
    check_residual_save_semantics(report)
    check_residual_model(report)
    audit_current_csv(report)
    report.print()
    return 1 if report.fail_items else 0


if __name__ == "__main__":
    raise SystemExit(main())
