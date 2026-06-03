"""Read-only position/error audit for current RSSI calibration samples.

The script reads rssi3_config.json and calibration_samples.csv from this
directory, identifies the current scene_id / anchor_layout_hash, and reports
RSSI distance-model errors plus per-anchor path-loss fitting. It does not
modify the monitor, config, CSV, STM32 code, or serial ports.
"""

from __future__ import annotations

import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

import rssi3_3d_monitor as mon


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "rssi3_config.json"
CSV_PATH = ROOT / "calibration_samples.csv"

DEFAULT_RSSI_AT_1M = -48.0
DEFAULT_PATH_LOSS_N = 2.2


def fnum(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def mean(values):
    values = [v for v in values if v is not None and math.isfinite(v)]
    return statistics.mean(values) if values else None


def stdev(values):
    values = [v for v in values if v is not None and math.isfinite(v)]
    return statistics.stdev(values) if len(values) >= 2 else 0.0 if len(values) == 1 else None


def fmt(value, digits=2):
    if value is None:
        return "-"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def dist3(left, right):
    return math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(left, right)))


def load_rows():
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        rows = []
        for line_no, row in enumerate(reader, start=2):
            row["_line_no"] = line_no
            rows.append(row)
        return rows


def load_current_config():
    config, _path = mon.load_config(str(CONFIG_PATH))
    mon.apply_config(config)
    return config


def current_scene_candidates(rows, config):
    wall = config.get("wall", {}) if isinstance(config, dict) else {}
    width = fnum(wall.get("width_cm"), mon.DEFAULT_VIEW_CENTER[0] * 2.0)
    height = fnum(wall.get("height_cm"), mon.DEFAULT_VIEW_CENTER[2] * 2.0)
    anchor_hash = mon.anchor_layout_hash(mon.enabled_anchors())
    grid_values = sorted(
        {
            str(row.get("grid_size") or "").strip()
            for row in rows
            if str(row.get("grid_size") or "").strip()
        }
    )
    if "3x3" not in grid_values:
        grid_values.append("3x3")
    candidates = []
    for grid_size in grid_values:
        scene_id = mon.scene_profile_id(
            area_type=mon.SURFACE_AREA_TYPE,
            width=width,
            height=height,
            grid_size=grid_size,
            anchors=mon.enabled_anchors(),
        )
        count = sum(
            1
            for row in rows
            if (row.get("scene_id") or "").strip() == scene_id
            and (row.get("anchor_layout_hash") or "").strip() == anchor_hash
            and (row.get("sample_type") or "grid_calibration").strip() == "grid_calibration"
        )
        candidates.append((count, grid_size, scene_id))
    candidates.sort(reverse=True)
    best_count, best_grid, best_scene = candidates[0] if candidates else (0, "3x3", "")
    return {
        "scene_id": best_scene,
        "grid_size": best_grid,
        "anchor_layout_hash": anchor_hash,
        "width": width,
        "height": height,
        "matched_rows": best_count,
        "candidates": candidates,
    }


def anchor_xyz_from_row(row, anchor):
    idx = mon.anchor_index(anchor.name)
    if idx:
        x = fnum(row.get(f"a{idx}_x"))
        y = fnum(row.get(f"a{idx}_y"))
        z = fnum(row.get(f"a{idx}_z"))
        if x is not None and y is not None and z is not None:
            return x, y, z
    return mon.anchor_xyz(anchor, area_type=mon.SURFACE_AREA_TYPE, display_y=mon.DEFAULT_Y)


def true_pos_from_row(row):
    tx = fnum(row.get("true_x"))
    ty = fnum(row.get("true_y"))
    tz = fnum(row.get("true_z"))
    if tx is not None and ty is not None and tz is not None:
        return tx, ty, tz
    wall_x = fnum(row.get("known_wall_x"), 0.0)
    wall_z = fnum(row.get("known_wall_z"), 0.0)
    if mon.is_ground_area(mon.SURFACE_AREA_TYPE):
        return wall_x, wall_z, 0.0
    if mon.is_wall_area(mon.SURFACE_AREA_TYPE):
        return wall_x, mon.DEFAULT_Y, wall_z
    return wall_x, mon.DEFAULT_Y, wall_z


def row_rssi(row, idx):
    value = fnum(row.get(f"mean_a{idx}"))
    if value is not None:
        return value
    return fnum(row.get(f"a{idx}"))


def residual_norm(row):
    dx = fnum(row.get("residual_dx"))
    dy = fnum(row.get("residual_dy"))
    dz = fnum(row.get("residual_dz"))
    if dx is None or dy is None or dz is None:
        geo = (fnum(row.get("geo_x")), fnum(row.get("geo_y")), fnum(row.get("geo_z")))
        true = true_pos_from_row(row)
        if any(v is None for v in geo):
            return None
        return dist3(true, geo)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def geo_error(row):
    geo = (fnum(row.get("geo_x")), fnum(row.get("geo_y")), fnum(row.get("geo_z")))
    if any(v is None for v in geo):
        return None
    return dist3(true_pos_from_row(row), geo)


def analyze_rows(rows):
    anchors = mon.enabled_anchors()
    enriched = []
    for row in rows:
        true_pos = true_pos_from_row(row)
        item = {
            "row": row,
            "label": (row.get("label") or "(no label)").strip(),
            "batch_id": (row.get("batch_id") or "").strip(),
            "true_pos": true_pos,
            "geo_error": geo_error(row),
            "residual_norm": residual_norm(row),
            "quality": (row.get("residual_quality") or "").strip(),
            "baseline_source": (row.get("residual_model_version") or "").replace("residual_3d_v1_", ""),
            "anchors": {},
        }
        for anchor in anchors:
            idx = mon.anchor_index(anchor.name)
            if not idx:
                continue
            a_xyz = anchor_xyz_from_row(row, anchor)
            true_d = dist3(true_pos, a_xyz)
            rssi = row_rssi(row, idx)
            est_default = (
                mon.rssi_to_distance_cm(
                    rssi,
                    rssi_at_1m=DEFAULT_RSSI_AT_1M,
                    path_loss_n=DEFAULT_PATH_LOSS_N,
                    min_distance_cm=10.0,
                    max_distance_cm=500.0,
                )
                if rssi is not None
                else None
            )
            if rssi is not None:
                est_per_anchor, per_model = mon.rssi_to_distance_for_anchor(
                    anchor,
                    rssi,
                    default_rssi_at_1m=DEFAULT_RSSI_AT_1M,
                    default_path_loss_n=DEFAULT_PATH_LOSS_N,
                    min_distance_cm=10.0,
                    max_distance_cm=500.0,
                )
            else:
                est_per_anchor, per_model = None, {}
            item["anchors"][anchor.name] = {
                "idx": idx,
                "xyz": a_xyz,
                "rssi": rssi,
                "true_distance": true_d,
                "estimated_distance": est_default,
                "distance_error": None if est_default is None else est_default - true_d,
                "estimated_distance_default": est_default,
                "distance_error_default": None if est_default is None else est_default - true_d,
                "estimated_distance_per_anchor": est_per_anchor,
                "distance_error_per_anchor": None if est_per_anchor is None else est_per_anchor - true_d,
                "per_anchor_model": per_model,
            }
        enriched.append(item)
    return enriched


def fit_anchor_models(enriched):
    results = {}
    for anchor in mon.enabled_anchors():
        points = []
        for item in enriched:
            info = item["anchors"].get(anchor.name)
            if not info:
                continue
            d = info["true_distance"]
            rssi = info["rssi"]
            if rssi is None or d is None or d < 10.0:
                continue
            x = math.log10(max(d, 10.0) / 100.0)
            points.append((x, rssi, item["label"]))
        if len(points) < 2:
            results[anchor.name] = {"count": len(points), "warning": "not_enough_points"}
            continue
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        x_mean = statistics.mean(xs)
        y_mean = statistics.mean(ys)
        denom = sum((x - x_mean) ** 2 for x in xs)
        if denom <= 1e-9:
            results[anchor.name] = {"count": len(points), "warning": "distance_range_too_small"}
            continue
        slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denom
        intercept = y_mean - slope * x_mean
        n = -slope / 10.0
        predictions = [intercept + slope * x for x in xs]
        rmse = math.sqrt(statistics.mean((pred - y) ** 2 for pred, y in zip(predictions, ys)))
        results[anchor.name] = {
            "count": len(points),
            "rssi_at_1m": intercept,
            "path_loss_n": n,
            "rmse": rmse,
            "warning": None,
        }
        warnings = []
        if n < 1.0 or n > 5.0:
            warnings.append("path_loss_n_out_of_range")
        if rmse > 8.0:
            warnings.append("fit_rmse_high")
        results[anchor.name]["warning"] = ",".join(warnings) if warnings else None
    return results


def grouped_by_label(enriched):
    groups = defaultdict(list)
    for item in enriched:
        groups[item["label"]].append(item)
    return dict(sorted(groups.items()))


def print_label_summary(groups):
    print("\n[按点位汇总]")
    for label, items in groups.items():
        batches = sorted({item["batch_id"] for item in items if item["batch_id"]})
        true_pos = items[0]["true_pos"] if items else None
        geo_errors = [item["geo_error"] for item in items if item["geo_error"] is not None]
        residuals = [item["residual_norm"] for item in items if item["residual_norm"] is not None]
        print(
            f"\n{label}: rows={len(items)}, batches={len(batches)}, true={tuple(round(v, 2) for v in true_pos)}"
        )
        print(
            f"  P_geo error cm: mean={fmt(mean(geo_errors))}, max={fmt(max(geo_errors) if geo_errors else None)}"
        )
        print(
            f"  residual_norm cm: mean={fmt(mean(residuals))}, max={fmt(max(residuals) if residuals else None)}"
        )
        for anchor in mon.enabled_anchors():
            vals = [item["anchors"][anchor.name]["rssi"] for item in items if item["anchors"].get(anchor.name)]
            true_ds = [item["anchors"][anchor.name]["true_distance"] for item in items if item["anchors"].get(anchor.name)]
            est_default = [item["anchors"][anchor.name]["estimated_distance_default"] for item in items if item["anchors"].get(anchor.name)]
            err_default = [item["anchors"][anchor.name]["distance_error_default"] for item in items if item["anchors"].get(anchor.name)]
            est_per = [item["anchors"][anchor.name]["estimated_distance_per_anchor"] for item in items if item["anchors"].get(anchor.name)]
            err_per = [item["anchors"][anchor.name]["distance_error_per_anchor"] for item in items if item["anchors"].get(anchor.name)]
            warnings = []
            rssi_std = stdev(vals)
            if rssi_std is not None and rssi_std > 6.0:
                warnings.append("RSSI_STD_HIGH")
            default_err_mean = mean([abs(v) for v in err_default if v is not None])
            per_err_mean = mean([abs(v) for v in err_per if v is not None])
            if default_err_mean is not None and default_err_mean > 150.0:
                warnings.append("DEFAULT_DIST_ERR_HIGH")
            if per_err_mean is not None and per_err_mean > 80.0:
                warnings.append("PER_ANCHOR_DIST_ERR_HIGH")
            suffix = f" WARNING={','.join(warnings)}" if warnings else ""
            print(
                f"  {anchor.name}: RSSI mean/std={fmt(mean(vals))}/{fmt(rssi_std)}, "
                f"true_d={fmt(mean(true_ds))}cm, "
                f"default_est={fmt(mean(est_default))}cm/default_abs_err={fmt(default_err_mean)}cm, "
                f"per_anchor_est={fmt(mean(est_per))}cm/per_abs_err={fmt(per_err_mean)}cm{suffix}"
            )


def print_anchor_fit(fits):
    print("\n[每信标路径损耗拟合]")
    for name, fit in fits.items():
        if fit.get("count", 0) < 2:
            print(f"  {name}: samples={fit.get('count', 0)}, WARNING={fit.get('warning')}")
            continue
        warning = f" WARNING={fit['warning']}" if fit.get("warning") else ""
        print(
            f"  {name}: samples={fit['count']}, "
            f"rssi_at_1m={fmt(fit['rssi_at_1m'])} dBm, "
            f"path_loss_n={fmt(fit['path_loss_n'])}, rmse={fmt(fit['rmse'])} dB{warning}"
        )


def print_overall_conclusion(enriched, fits):
    all_abs_default_errors = []
    all_abs_per_anchor_errors = []
    all_rssi_stds = []
    for label, items in grouped_by_label(enriched).items():
        for anchor in mon.enabled_anchors():
            vals = [item["anchors"][anchor.name]["rssi"] for item in items if item["anchors"].get(anchor.name)]
            s = stdev(vals)
            if s is not None:
                all_rssi_stds.append(s)
            for item in items:
                info = item["anchors"].get(anchor.name)
                if not info:
                    continue
                if info["distance_error_default"] is not None:
                    all_abs_default_errors.append(abs(info["distance_error_default"]))
                if info["distance_error_per_anchor"] is not None:
                    all_abs_per_anchor_errors.append(abs(info["distance_error_per_anchor"]))
    residuals = [item["residual_norm"] for item in enriched if item["residual_norm"] is not None]
    fit_warnings = {name: fit.get("warning") for name, fit in fits.items() if fit.get("warning")}
    avg_abs_default_error = mean(all_abs_default_errors)
    avg_abs_per_anchor_error = mean(all_abs_per_anchor_errors)
    max_residual = max(residuals) if residuals else None
    avg_rssi_std = mean(all_rssi_stds)
    print("\n[总体结论]")
    print(f"  默认统一参数平均绝对距离误差={fmt(avg_abs_default_error)} cm")
    print(f"  每信标参数平均绝对距离误差={fmt(avg_abs_per_anchor_error)} cm")
    if avg_abs_default_error is not None and avg_abs_per_anchor_error is not None and avg_abs_default_error > 0:
        improvement = 100.0 * (avg_abs_default_error - avg_abs_per_anchor_error) / avg_abs_default_error
        print(f"  per-anchor 改善幅度={fmt(improvement)}%")
    print(f"  平均点内 RSSI 标准差={fmt(avg_rssi_std)} dB")
    print(f"  最大 residual_norm={fmt(max_residual)} cm")
    if fit_warnings:
        print(f"  WARNING: 路径损耗拟合异常信标={fit_warnings}")
    if (
        avg_abs_default_error is not None
        and avg_abs_per_anchor_error is not None
        and avg_abs_per_anchor_error < avg_abs_default_error * 0.65
    ):
        print("  判断：每信标独立参数显著降低距离误差，共用 RSSI 距离公式参数不匹配是主要误差来源之一。")
    elif avg_abs_per_anchor_error is not None and avg_abs_per_anchor_error > 120.0:
        print("  判断：即使用每信标参数后距离误差仍偏大，建议继续检查信标摆放、遮挡或样本覆盖。")
    elif avg_rssi_std is not None and avg_rssi_std > 6.0:
        print("  判断：当前主要误差更像 RSSI 波动/遮挡，建议延长采样帧数或调整信标安装。")
    elif max_residual is not None and max_residual > 80.0:
        print("  判断：残差链路中仍存在较大位置误差样本，建议先复核这些点再继续大规模采样。")
    else:
        print("  判断：当前 CSV 没有明显残差污染，误差更可能来自 RSSI 模型参数和局部信号波动。")
    print(
        "  建议：后续继续实测 per-anchor 参数在实时 P_geo/P_final 中的表现；这些参数是经验有效参数，"
        "不要解释成真实物理 1m 发射功率。"
    )


def main():
    config = load_current_config()
    rows = load_rows()
    scene = current_scene_candidates(rows, config)
    current_rows = [
        row
        for row in rows
        if (row.get("scene_id") or "").strip() == scene["scene_id"]
        and (row.get("anchor_layout_hash") or "").strip() == scene["anchor_layout_hash"]
        and (row.get("sample_type") or "grid_calibration").strip() == "grid_calibration"
    ]
    print("=" * 88)
    print("RSSI4 position/error audit (read-only)")
    print("=" * 88)
    print(f"config={CONFIG_PATH}")
    print(f"csv={CSV_PATH}")
    print(f"area_type={mon.SURFACE_AREA_TYPE}, area={scene['width']}x{scene['height']} cm")
    print(f"scene_id={scene['scene_id']}, anchor_layout_hash={scene['anchor_layout_hash']}, grid_size={scene['grid_size']}")
    print(f"total_csv_rows={len(rows)}, current_scene_grid_rows={len(current_rows)}")
    print(f"distance_formula: d_cm=100*10^(({DEFAULT_RSSI_AT_1M}-rssi)/(10*{DEFAULT_PATH_LOSS_N}))")
    print("distance_formula_compare: default shared parameters vs current per-anchor config")
    print(f"current_distance_model={mon.distance_model_mode_from_params({a.name: mon.rssi_distance_model_for_anchor(a) for a in mon.enabled_anchors()})}")
    print(f"current_distance_params={mon.format_distance_model_params({a.name: mon.rssi_distance_model_for_anchor(a) for a in mon.enabled_anchors()})}")
    if not current_rows:
        print("FAIL: no current scene grid_calibration rows matched.")
        return 1
    enriched = analyze_rows(current_rows)
    labels = grouped_by_label(enriched)
    print(f"current_scene_labels={len(labels)}, current_scene_batches={len({item['batch_id'] for item in enriched})}")
    print_label_summary(labels)
    fits = fit_anchor_models(enriched)
    print_anchor_fit(fits)

    diag = math.hypot(float(scene["width"]), float(scene["height"]))
    bad_rows = [
        item
        for item in enriched
        if item["residual_norm"] is not None and item["residual_norm"] > 2.0 * diag
    ]
    print("\n[残差异常样本]")
    if not bad_rows:
        print("  none: no residual_norm > 2x scene diagonal")
    else:
        for item in bad_rows:
            row = item["row"]
            print(
                f"  line={row.get('_line_no')} label={item['label']} batch={item['batch_id']} "
                f"residual_norm={fmt(item['residual_norm'])} quality={item['quality']} "
                f"baseline={item['baseline_source']}"
            )
    print_overall_conclusion(enriched, fits)
    print("=" * 88)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
