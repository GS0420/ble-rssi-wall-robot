"""Generate thesis static-position summary data and figures from GUI exports.

Usage:
    py .\make_paper_static_test_figures.py .\paper_static_tests

Input files under the given folder:
    A1.txt, P20_0.txt, P40_0.txt, P40_40.txt

The input text is produced by the monitor application's "复制论文测试数据"
function. This script is intentionally independent of the live monitor and
does not modify configuration, protocol data, or calibration CSV files.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import re
from collections import Counter
from pathlib import Path

import matplotlib


matplotlib.rcParams["font.sans-serif"] = [
    "Microsoft YaHei",
    "SimHei",
    "Arial Unicode MS",
    "DejaVu Sans",
]
matplotlib.rcParams["axes.unicode_minus"] = False
import matplotlib.pyplot as plt


TEST_POINTS = {
    "A1": (0.0, 0.0),
    "P20_0": (20.0, 0.0),
    "P40_0": (40.0, 0.0),
    "P40_40": (40.0, 40.0),
}

SUMMARY_FIELDS = [
    "test_name",
    "true_x",
    "true_z",
    "display_mean_x",
    "display_mean_z",
    "display_error_cm",
    "raw_mean_x",
    "raw_mean_z",
    "raw_error_cm",
    "display_std_x",
    "display_std_z",
    "max_neighbor_jump_cm",
    "stability",
    "fusion_mode",
]

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法识别文本编码：{path}")


def as_float(value, name: str = "value") -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 不是有效数字：{value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} 不是有限数字：{value!r}")
    return number


def numeric_summary(values: list[float]) -> dict[str, float]:
    if not values:
        raise ValueError("没有可统计的数值")
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    return {
        "mean": mean,
        "std": math.sqrt(variance),
        "min": min(values),
        "max": max(values),
        "range": max(values) - min(values),
    }


def extract_section(text: str, section_number: int) -> str:
    pattern = re.compile(
        rf"(?ms)^\s*{section_number}\.\s*[^\n]*\n(.*?)(?=^\s*{section_number + 1}\.\s|\Z)"
    )
    match = pattern.search(text)
    if not match:
        raise ValueError(f"未找到第 {section_number} 节数据")
    return match.group(1)


def parse_metric(section: str, labels: list[str]) -> dict[str, float] | None:
    for label in labels:
        pattern = re.compile(
            rf"{label}.*?mean\s*=\s*({NUMBER}).*?std\s*=\s*({NUMBER}).*?range\s*=\s*({NUMBER})",
            re.IGNORECASE,
        )
        match = pattern.search(section)
        if match:
            return {
                "mean": float(match.group(1)),
                "std": float(match.group(2)),
                "range": float(match.group(3)),
            }
    return None


def parse_stability_summary(text: str) -> dict[str, object]:
    section = extract_section(text, 3)
    display_x = parse_metric(section, [r"display_x(?:\(cm\))?"])
    display_z = parse_metric(section, [r"display_(?:z/v|z|v)(?:\(cm\))?"])
    raw_x = parse_metric(section, [r"P_final_raw_x(?:\(cm\))?"])
    raw_z = parse_metric(section, [r"P_final_raw_(?:z/v|z|v)(?:\(cm\))?"])
    jump_match = re.search(r"最大相邻显示跳变\s*[：:]\s*(" + NUMBER + r")", section)
    stability_match = re.search(r"稳定性判断\s*[：:]\s*([^\r\n]+)", section)
    return {
        "display_x": display_x,
        "display_z": display_z,
        "raw_x": raw_x,
        "raw_z": raw_z,
        "max_neighbor_jump_cm": float(jump_match.group(1)) if jump_match else None,
        "stability": stability_match.group(1).strip() if stability_match else "-",
    }


def parse_recent_frames(text: str) -> list[dict[str, object]]:
    section = extract_section(text, 4)
    lines = [line.strip() for line in section.splitlines() if line.strip()]
    header_index = next(
        (
            index
            for index, line in enumerate(lines)
            if "timestamp" in line and "frame_id" in line and "display_x" in line
        ),
        None,
    )
    if header_index is None:
        raise ValueError("最近帧数据 CSV 中缺少表头")
    csv_text = "\n".join(lines[header_index:])
    rows = []
    for row in csv.DictReader(io.StringIO(csv_text)):
        if not row.get("frame_id"):
            continue
        try:
            parsed = dict(row)
            for key in ("p_final_raw_x", "p_final_raw_z_or_v", "display_x", "display_z_or_v"):
                parsed[key] = as_float(row.get(key), key)
            rows.append(parsed)
        except ValueError:
            continue
    if not rows:
        raise ValueError("最近帧数据 CSV 中没有有效定位数据行")
    return rows


def most_common_fusion_mode(rows: list[dict[str, object]]) -> str:
    modes = [str(row.get("fusion_mode", "")).strip() for row in rows if str(row.get("fusion_mode", "")).strip()]
    return Counter(modes).most_common(1)[0][0] if modes else "-"


def analyze_test_file(test_name: str, true_position: tuple[float, float], path: Path) -> dict[str, object]:
    text = read_text(path)
    parsed_summary = parse_stability_summary(text)
    frames = parse_recent_frames(text)
    display_x_values = [float(row["display_x"]) for row in frames]
    display_z_values = [float(row["display_z_or_v"]) for row in frames]
    raw_x_values = [float(row["p_final_raw_x"]) for row in frames]
    raw_z_values = [float(row["p_final_raw_z_or_v"]) for row in frames]
    calculated = {
        "display_x": numeric_summary(display_x_values),
        "display_z": numeric_summary(display_z_values),
        "raw_x": numeric_summary(raw_x_values),
        "raw_z": numeric_summary(raw_z_values),
    }
    metrics = {}
    for key in calculated:
        metrics[key] = parsed_summary.get(key) or calculated[key]
    jumps = [
        math.hypot(right["display_x"] - left["display_x"], right["display_z_or_v"] - left["display_z_or_v"])
        for left, right in zip(frames, frames[1:])
    ]
    max_jump = parsed_summary.get("max_neighbor_jump_cm")
    if max_jump is None:
        max_jump = max(jumps) if jumps else 0.0
    true_x, true_z = true_position
    display_mean_x = float(metrics["display_x"]["mean"])
    display_mean_z = float(metrics["display_z"]["mean"])
    raw_mean_x = float(metrics["raw_x"]["mean"])
    raw_mean_z = float(metrics["raw_z"]["mean"])
    summary_row = {
        "test_name": test_name,
        "true_x": true_x,
        "true_z": true_z,
        "display_mean_x": display_mean_x,
        "display_mean_z": display_mean_z,
        "display_error_cm": math.hypot(display_mean_x - true_x, display_mean_z - true_z),
        "raw_mean_x": raw_mean_x,
        "raw_mean_z": raw_mean_z,
        "raw_error_cm": math.hypot(raw_mean_x - true_x, raw_mean_z - true_z),
        "display_std_x": float(metrics["display_x"]["std"]),
        "display_std_z": float(metrics["display_z"]["std"]),
        "max_neighbor_jump_cm": float(max_jump),
        "stability": parsed_summary.get("stability") or "-",
        "fusion_mode": most_common_fusion_mode(frames),
    }
    return {"summary": summary_row, "frames": frames}


def save_summary_csv(results: dict[str, dict[str, object]], output_path: Path) -> None:
    with output_path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for name in TEST_POINTS:
            row = results[name]["summary"]
            writer.writerow(
                {
                    field: f"{row[field]:.3f}" if isinstance(row[field], float) else row[field]
                    for field in SUMMARY_FIELDS
                }
            )


def plot_static_points(results: dict[str, dict[str, object]], output_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.0, 6.6))
    for index, name in enumerate(TEST_POINTS):
        row = results[name]["summary"]
        true_xy = (row["true_x"], row["true_z"])
        display_xy = (row["display_mean_x"], row["display_mean_z"])
        raw_xy = (row["raw_mean_x"], row["raw_mean_z"])
        ax.scatter(*true_xy, marker="*", s=150, color="#111827", label="真实点" if index == 0 else None, zorder=4)
        ax.scatter(*display_xy, marker="o", s=65, color="#dc2626", label="显示均值点" if index == 0 else None, zorder=3)
        ax.scatter(*raw_xy, marker="x", s=70, color="#2563eb", label="原始融合均值点" if index == 0 else None, zorder=3)
        ax.plot([true_xy[0], display_xy[0]], [true_xy[1], display_xy[1]], color="#fca5a5", linewidth=1)
        ax.annotate(name, display_xy, xytext=(5, 6), textcoords="offset points", fontsize=9)
    ax.set_title("静态测试点定位结果对比")
    ax.set_xlabel("X / cm")
    ax.set_ylabel("Z(V) / cm")
    ax.set_xlim(0, 80)
    ax.set_ylim(0, 80)
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(output_path, dpi=240)
    plt.close(fig)


def plot_stability_curves(results: dict[str, dict[str, object]], output_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8.0, 5.0))
    colors = ["#dc2626", "#2563eb", "#059669", "#d97706"]
    for color, name in zip(colors, TEST_POINTS):
        true_x, true_z = TEST_POINTS[name]
        frames = results[name]["frames"]
        errors = [
            math.hypot(float(row["display_x"]) - true_x, float(row["display_z_or_v"]) - true_z)
            for row in frames
        ]
        ax.plot(range(1, len(errors) + 1), errors, marker="o", markersize=2.6, linewidth=1.4, label=name, color=color)
    ax.set_title("静态测试点显示误差变化曲线")
    ax.set_xlabel("帧序号")
    ax.set_ylabel("显示误差 / cm")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend()
    fig.tight_layout()
    fig.savefig(output_path, dpi=240)
    plt.close(fig)


def plot_error_bar(results: dict[str, dict[str, object]], output_path: Path) -> None:
    names = list(TEST_POINTS)
    values = [float(results[name]["summary"]["display_error_cm"]) for name in names]
    fig, ax = plt.subplots(figsize=(6.8, 4.8))
    bars = ax.bar(names, values, color=["#2563eb", "#0f766e", "#d97706", "#dc2626"], width=0.6)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value, f"{value:.2f}", ha="center", va="bottom", fontsize=9)
    ax.set_title("静态测试点平均显示误差对比")
    ax.set_xlabel("测试点")
    ax.set_ylabel("平均显示误差 / cm")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(output_path, dpi=240)
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="从论文测试数据包生成第5章静态定位汇总图。")
    parser.add_argument(
        "input_dir",
        nargs="?",
        default="./paper_static_tests",
        help="包含 A1.txt、P20_0.txt、P40_0.txt、P40_40.txt 的目录。",
    )
    parser.add_argument(
        "--output-dir",
        default="./paper_figures",
        help="输出目录，默认为当前工作目录下的 paper_figures。",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_dir = Path(args.input_dir).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()
    missing = [str(input_dir / f"{name}.txt") for name in TEST_POINTS if not (input_dir / f"{name}.txt").exists()]
    if missing:
        raise SystemExit("缺少输入诊断文本文件：\n  " + "\n  ".join(missing))
    output_dir.mkdir(parents=True, exist_ok=True)
    results = {
        name: analyze_test_file(name, true_position, input_dir / f"{name}.txt")
        for name, true_position in TEST_POINTS.items()
    }
    summary_path = output_dir / "paper_static_test_summary.csv"
    points_path = output_dir / "fig5_static_points_compare.png"
    stability_path = output_dir / "fig5_static_display_stability.png"
    error_bar_path = output_dir / "fig5_static_error_bar.png"
    save_summary_csv(results, summary_path)
    plot_static_points(results, points_path)
    plot_stability_curves(results, stability_path)
    plot_error_bar(results, error_bar_path)

    print("论文静态定位测试图生成完成")
    print("=" * 60)
    for name in TEST_POINTS:
        row = results[name]["summary"]
        print(
            f"{name}: display_mean=({row['display_mean_x']:.2f}, {row['display_mean_z']:.2f}) cm, "
            f"display_error={row['display_error_cm']:.2f} cm, "
            f"stability={row['stability']}, fusion_mode={row['fusion_mode']}"
        )
    print("-" * 60)
    print(f"汇总 CSV: {summary_path}")
    print(f"静态点对比图: {points_path}")
    print(f"显示误差曲线图: {stability_path}")
    print(f"平均误差柱状图: {error_bar_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
