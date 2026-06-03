"""Read-only RSSI sanity audit for current 3x3 calibration samples.

The script reads rssi3_config.json and calibration_samples.csv from this
directory. It does not modify the monitor, config, CSV, STM32 code, or serial
ports.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "rssi3_config.json"
CSV_PATH = ROOT / "calibration_samples.csv"
ANCHOR_NAMES = ("A1", "A2", "A3", "A4")


def fnum(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def fmt(value, digits=2):
    if value is None:
        return "-"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def mean(values):
    values = [v for v in values if v is not None and math.isfinite(v)]
    return statistics.mean(values) if values else None


def stdev(values):
    values = [v for v in values if v is not None and math.isfinite(v)]
    if len(values) >= 2:
        return statistics.stdev(values)
    if len(values) == 1:
        return 0.0
    return None


def dist3(left, right):
    return math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(left, right)))


def load_config():
    with CONFIG_PATH.open("r", encoding="utf-8") as fp:
        return json.load(fp)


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


def is_ground_area(text):
    value = str(text or "").lower()
    return "ground" in value or "地面" in value or "鍦伴潰" in value or "骞抽潰" in value


def anchor_xyz_from_config(config):
    area_type = (config.get("surface") or {}).get("area_type", "")
    display_y = fnum((config.get("wall") or {}).get("display_y_cm"), 0.0)
    anchors = {}
    for item in config.get("anchors", []):
        name = str(item.get("name") or "").upper()
        if name not in ANCHOR_NAMES or not item.get("enabled", True):
            continue
        x = fnum(item.get("x"), 0.0)
        y = fnum(item.get("y"), display_y)
        z = fnum(item.get("z"), 0.0)
        if is_ground_area(area_type):
            anchors[name] = (x, y, 0.0)
        else:
            anchors[name] = (x, y, z)
    return anchors


def true_pos_from_row(row):
    tx = fnum(row.get("true_x"))
    ty = fnum(row.get("true_y"))
    tz = fnum(row.get("true_z"))
    if tx is not None and ty is not None and tz is not None:
        return tx, ty, tz
    x = fnum(row.get("known_wall_x"), 0.0)
    y = fnum(row.get("known_wall_z"), 0.0)
    return x, y, 0.0


def value_from_row(row, anchor_name, prefix_candidates):
    idx = anchor_name[1]
    keys = []
    for prefix in prefix_candidates:
        keys.extend(
            [
                f"{prefix}_a{idx}",
                f"{prefix}_A{idx}",
                f"{prefix}{idx}",
                f"{prefix.upper()}{idx}",
            ]
        )
    keys.extend([f"a{idx}", f"A{idx}", anchor_name])
    for key in keys:
        value = fnum(row.get(key))
        if value is not None:
            return value
    return None


def rssi_from_row(row, anchor_name):
    return value_from_row(row, anchor_name, ("mean", "mean_"))


def std_from_row(row, anchor_name):
    return value_from_row(row, anchor_name, ("std", "std_"))


def current_scene(rows):
    candidates = Counter()
    for row in rows:
        if (row.get("sample_type") or "grid_calibration").strip() != "grid_calibration":
            continue
        scene_id = (row.get("scene_id") or "").strip()
        anchor_hash = (row.get("anchor_layout_hash") or "").strip()
        if scene_id and anchor_hash:
            candidates[(scene_id, anchor_hash)] += 1
    if not candidates:
        return "", "", 0
    (scene_id, anchor_hash), count = candidates.most_common(1)[0]
    return scene_id, anchor_hash, count


def group_batches(rows):
    batches = {}
    for row in rows:
        batch = (row.get("batch_id") or "").strip()
        label = (row.get("label") or "").strip() or "(no label)"
        key = (label, batch or f"line_{row.get('_line_no')}")
        batches.setdefault(key, []).append(row)
    return batches


def summarize_batch(label, batch_id, rows, anchors):
    first = rows[0]
    true_pos = true_pos_from_row(first)
    rssis = {}
    stds = {}
    for name in ANCHOR_NAMES:
        vals = [rssi_from_row(row, name) for row in rows]
        vals = [value for value in vals if value is not None]
        rssis[name] = mean(vals)
        std_value = mean([std_from_row(row, name) for row in rows])
        stds[name] = std_value if std_value is not None else stdev(vals)
    valid_rssis = {name: value for name, value in rssis.items() if value is not None}
    strongest = max(valid_rssis, key=valid_rssis.get) if valid_rssis else "-"
    spread = max(valid_rssis.values()) - min(valid_rssis.values()) if len(valid_rssis) >= 2 else None
    distances = {name: dist3(true_pos, xyz) for name, xyz in anchors.items()}
    min_distance = min(distances.values()) if distances else None
    nearest = [
        name
        for name, distance in distances.items()
        if min_distance is not None and abs(distance - min_distance) <= 5.0
    ]
    return {
        "label": label,
        "batch_id": batch_id,
        "rows": rows,
        "true_pos": true_pos,
        "rssis": rssis,
        "stds": stds,
        "strongest_anchor": strongest,
        "expected_nearest_anchor": nearest,
        "spread": spread,
        "distances": distances,
    }


def expected_pair_for_edge(label):
    return {
        "P002": {"A1", "A2"},
        "P004": {"A1", "A3"},
        "P006": {"A2", "A4"},
        "P008": {"A3", "A4"},
    }.get(label)


def expected_corner_anchor(label):
    return {
        "P001": "A1",
        "P003": "A2",
        "P007": "A3",
        "P009": "A4",
    }.get(label)


def parse_live_center(text):
    values = {}
    if not text:
        return values
    for part in text.replace(";", ",").split(","):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip().upper()
        if key in ANCHOR_NAMES:
            parsed = fnum(value.strip())
            if parsed is not None:
                values[key] = parsed
    return values


def print_batch_table(summaries):
    print("\n[1] 当前场景批次 RSSI 物理一致性")
    for summary in sorted(summaries, key=lambda item: (item["label"], item["batch_id"])):
        flags = []
        label = summary["label"]
        strongest = summary["strongest_anchor"]
        nearest = set(summary["expected_nearest_anchor"])
        corner = expected_corner_anchor(label)
        edge_pair = expected_pair_for_edge(label)
        if corner and strongest != corner:
            flags.append("ANCHOR_MAPPING_OR_SIGNAL_SUSPECT")
        if edge_pair and strongest not in edge_pair:
            flags.append("EDGE_STRONGEST_UNEXPECTED")
        if label == "P005" and summary["spread"] is not None and summary["spread"] > 8.0:
            flags.append("CENTER_RSSI_IMBALANCE")
        flag_text = " | ".join(flags) if flags else "OK"
        rssi_text = " ".join(f"{name}={fmt(summary['rssis'].get(name), 1)}" for name in ANCHOR_NAMES)
        std_text = " ".join(f"{name}std={fmt(summary['stds'].get(name), 1)}" for name in ANCHOR_NAMES)
        nearest_text = "/".join(summary["expected_nearest_anchor"]) if summary["expected_nearest_anchor"] else "-"
        print(
            f"{label} batch={summary['batch_id'] or '-'} true={tuple(round(v, 1) for v in summary['true_pos'])} "
            f"strongest={strongest} expected={nearest_text} spread={fmt(summary['spread'], 1)}dB [{flag_text}]"
        )
        print(f"  RSSI: {rssi_text}")
        print(f"  STD : {std_text}")


def print_center_check(summaries, live_center):
    print("\n[2] 中心点 P005 重点检查")
    p005 = [item for item in summaries if item["label"] == "P005"]
    if not p005:
        print("WARNING: 当前场景没有 P005 样本，无法直接对比中心校准点。")
    for item in p005:
        values = item["rssis"]
        spread = item["spread"]
        diffs = {
            f"{left}-{right}": values.get(left) - values.get(right)
            for left in ANCHOR_NAMES
            for right in ANCHOR_NAMES
            if left < right and values.get(left) is not None and values.get(right) is not None
        }
        status = "CENTER_RSSI_IMBALANCE" if spread is not None and spread > 8.0 else "OK"
        print(f"P005 batch={item['batch_id']} spread={fmt(spread,1)}dB [{status}]")
        print("  " + " ".join(f"{name}={fmt(values.get(name),1)}±{fmt(item['stds'].get(name),1)}" for name in ANCHOR_NAMES))
        print("  差值: " + " ".join(f"{name}={fmt(value,1)}dB" for name, value in diffs.items()))
    if live_center:
        spread = max(live_center.values()) - min(live_center.values()) if len(live_center) >= 2 else None
        strongest = max(live_center, key=live_center.get) if live_center else "-"
        status = "CENTER_RSSI_IMBALANCE" if spread is not None and spread > 8.0 else "OK"
        print("\n用户给定实时中心 RSSI:")
        print("  " + " ".join(f"{name}={fmt(live_center.get(name),1)}" for name in ANCHOR_NAMES))
        print(f"  strongest={strongest}, spread={fmt(spread,1)}dB [{status}]")
        if spread is not None and spread > 8.0:
            print("  结论：中心点四角距离理论相同，但实时 RSSI 差异很大，算法会自然偏向强信号侧。")


def print_global_anchor_bias(summaries):
    print("\n[3] 全局信标偏强/偏弱统计")
    strongest_counts = Counter(item["strongest_anchor"] for item in summaries)
    errors = defaultdict(list)
    for item in summaries:
        rssis = item["rssis"]
        distances = item["distances"]
        for left in ANCHOR_NAMES:
            for right in ANCHOR_NAMES:
                if left >= right:
                    continue
                if rssis.get(left) is None or rssis.get(right) is None:
                    continue
                if distances.get(left) is None or distances.get(right) is None:
                    continue
                if distances[left] + 10.0 < distances[right] and rssis[left] < rssis[right] - 3.0:
                    errors[left].append(f"{item['label']}:{left} nearer but weaker than {right}")
                if distances[right] + 10.0 < distances[left] and rssis[right] < rssis[left] - 3.0:
                    errors[right].append(f"{item['label']}:{right} nearer but weaker than {left}")
    all_values = {
        name: [item["rssis"].get(name) for item in summaries if item["rssis"].get(name) is not None]
        for name in ANCHOR_NAMES
    }
    for name in ANCHOR_NAMES:
        print(
            f"{name}: mean_RSSI={fmt(mean(all_values[name]),1)}dBm, "
            f"strongest_count={strongest_counts.get(name, 0)}, "
            f"nearer_but_weaker_flags={len(errors[name])}"
        )
        for detail in errors[name][:5]:
            print(f"  - {detail}")


def conclusions(summaries, live_center):
    warning_count = 0
    fail_count = 0
    corner_mismatch = []
    edge_mismatch = []
    center_imbalance = False
    for item in summaries:
        corner = expected_corner_anchor(item["label"])
        edge_pair = expected_pair_for_edge(item["label"])
        if corner and item["strongest_anchor"] != corner:
            corner_mismatch.append((item["label"], item["batch_id"], item["strongest_anchor"], corner))
        if edge_pair and item["strongest_anchor"] not in edge_pair:
            edge_mismatch.append((item["label"], item["batch_id"], item["strongest_anchor"], "/".join(sorted(edge_pair))))
        if item["label"] == "P005" and item["spread"] is not None and item["spread"] > 8.0:
            center_imbalance = True
    if live_center:
        live_spread = max(live_center.values()) - min(live_center.values())
        if live_spread > 8.0:
            center_imbalance = True
    print("\n[4] 结论")
    if center_imbalance:
        warning_count += 1
        print("WARNING: 中心点 RSSI 明显不平衡。40,40 理论四角等距，但 A1/A2 明显强于 A3/A4 时，定位偏向 A1/A2 是数据本身导致。")
    if corner_mismatch:
        warning_count += 1
        print("WARNING: 存在角点最近信标不是最强的情况，疑似信标映射、遮挡、功率或摆放问题。")
        for label, batch, got, expected in corner_mismatch[:8]:
            print(f"  - {label} batch={batch}: strongest={got}, expected={expected}")
    if edge_mismatch:
        warning_count += 1
        print("WARNING: 存在边中点最强信标不在相邻两角内，建议复查该点采样和场地遮挡。")
        for label, batch, got, expected in edge_mismatch[:8]:
            print(f"  - {label} batch={batch}: strongest={got}, expected={expected}")
    if not summaries:
        fail_count += 1
        print("FAIL: 没有匹配到当前场景 grid_calibration 样本。")
    if warning_count == 0 and fail_count == 0:
        print("PASS: 当前样本 RSSI 大体符合物理位置关系。")
        summary = "PASS"
    elif fail_count:
        summary = "FAIL"
    else:
        summary = "WARNING"
    print("\n[5] 建议")
    if center_imbalance or corner_mismatch:
        print("- 优先检查硬件/场地：确认 A1~A4 标签与物理角点一致，A3/A4 是否被遮挡、朝向不同、电量/发射功率不同。")
        print("- 在中心 40,40 连续采 30~60 秒原始 RSSI，只看四个 RSSI 是否仍差异 >8dB。若仍然如此，先不要继续调算法。")
    else:
        print("- RSSI 物理关系基本可用，可以继续看算法门控/滤波/残差模型。")
    print(f"\nSUMMARY={summary} warnings={warning_count} fails={fail_count}")
    return 1 if fail_count else 0


def main():
    parser = argparse.ArgumentParser(description="Read-only RSSI sanity audit.")
    parser.add_argument(
        "--live-center",
        default="A1=-62,A2=-62,A3=-81,A4=-76",
        help="Optional live RSSI at physical center, e.g. A1=-62,A2=-62,A3=-81,A4=-76. Use empty string to skip.",
    )
    args = parser.parse_args()

    config = load_config()
    rows = load_rows()
    scene_id, anchor_hash, scene_count = current_scene(rows)
    current_rows = [
        row
        for row in rows
        if (row.get("scene_id") or "").strip() == scene_id
        and (row.get("anchor_layout_hash") or "").strip() == anchor_hash
        and (row.get("sample_type") or "grid_calibration").strip() == "grid_calibration"
    ]
    anchors = anchor_xyz_from_config(config)
    batches = group_batches(current_rows)
    summaries = [
        summarize_batch(label, batch_id, batch_rows, anchors)
        for (label, batch_id), batch_rows in batches.items()
    ]

    print("=" * 88)
    print("RSSI4 物理一致性审计（只读）")
    print("=" * 88)
    print(f"config={CONFIG_PATH}")
    print(f"csv={CSV_PATH}")
    print(f"scene_id={scene_id or '-'}")
    print(f"anchor_layout_hash={anchor_hash or '-'}")
    print(f"current_scene_rows={len(current_rows)}, batches={len(summaries)}, scene_count={scene_count}")
    print("anchor_xyz=" + " ".join(f"{name}:{tuple(round(v,1) for v in xyz)}" for name, xyz in anchors.items()))

    print_batch_table(summaries)
    live_center = parse_live_center(args.live_center)
    print_center_check(summaries, live_center)
    print_global_anchor_bias(summaries)
    return conclusions(summaries, live_center)


if __name__ == "__main__":
    raise SystemExit(main())
