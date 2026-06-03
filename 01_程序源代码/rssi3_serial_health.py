"""Raw serial health checker for RSSI3/RSSI4 streams.

This script intentionally does not import the Tkinter GUI or run localization.
It opens a COM port, records raw serial lines, classifies them, and reports
whether RSSI frames keep arriving over time.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from pathlib import Path


RSSI_KEYS = (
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


def parse_args():
    parser = argparse.ArgumentParser(description="RSSI3/RSSI4 raw serial health checker.")
    parser.add_argument("--port", default="COM8", help="Serial port, default COM8.")
    parser.add_argument("--baudrate", type=int, default=115200, help="Baudrate, default 115200.")
    parser.add_argument("--duration", type=float, default=180.0, help="Run duration in seconds.")
    parser.add_argument("--timeout", type=float, default=0.5, help="Serial readline timeout.")
    parser.add_argument("--warn-no-data", type=float, default=5.0, help="Warn after this many seconds without lines.")
    parser.add_argument("--fail-stall", type=float, default=15.0, help="Fail after this many seconds without lines.")
    return parser.parse_args()


def classify_line(line: str) -> str:
    text = line.strip()
    upper = text.upper()
    if upper.startswith("RSSI4,"):
        return "RSSI4"
    if upper.startswith("RSSI3,"):
        return "RSSI3"
    if upper.startswith("DBG") or "[DBG" in upper or "DEBUG" in upper or upper.startswith("AT"):
        return "DBG"
    return "OTHER"


def parse_protocol_fields(line: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    parts = [part.strip() for part in line.strip().split(",")]
    for part in parts[1:]:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip().upper()
        if key in RSSI_KEYS:
            fields[key] = value.strip()
    return fields


def as_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def sanitize_port_for_filename(port: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", port.strip() or "COM")


def main() -> int:
    args = parse_args()
    try:
        import serial
    except ImportError:
        print("[FAIL_OPEN] pyserial is not installed: python -m pip install pyserial")
        return 2

    start_wall = time.strftime("%Y%m%d_%H%M%S")
    log_path = Path(__file__).resolve().parent / f"serial_health_{sanitize_port_for_filename(args.port)}_{start_wall}.log"
    csv_path = log_path.with_suffix(".csv")

    total_lines = 0
    counts = {"RSSI4": 0, "RSSI3": 0, "DBG": 0, "OTHER": 0}
    rounds: list[int] = []
    last_line_time = None
    first_line_time = None
    max_gap_ms = 0.0
    warned_at = 0.0
    stalled = False
    parse_fail_count = 0

    print(f"Opening {args.port} @ {args.baudrate}, duration={args.duration:.0f}s")
    print(f"Raw log: {log_path}")
    print(f"CSV log: {csv_path}")

    try:
        ser = serial.Serial(args.port, args.baudrate, timeout=args.timeout)
    except Exception as exc:
        print(f"[FAIL_OPEN] could not open {args.port}: {exc!r}")
        return 2

    start = time.monotonic()
    next_report = start + 5.0
    exit_code = 0
    try:
        with ser, log_path.open("w", encoding="utf-8", newline="") as raw_fp, csv_path.open(
            "w", encoding="utf-8-sig", newline=""
        ) as csv_fp:
            writer = csv.DictWriter(
                csv_fp,
                fieldnames=["timestamp", "gap_ms", "type", "line", *RSSI_KEYS],
            )
            writer.writeheader()
            while time.monotonic() - start < args.duration:
                now = time.monotonic()
                raw = ser.readline()
                if raw:
                    receive_wall = time.strftime("%Y-%m-%d %H:%M:%S")
                    line = raw.decode("utf-8", errors="replace").strip()
                    gap_ms = 0.0 if last_line_time is None else (now - last_line_time) * 1000.0
                    max_gap_ms = max(max_gap_ms, gap_ms)
                    last_line_time = now
                    first_line_time = first_line_time or now
                    total_lines += 1
                    kind = classify_line(line)
                    counts[kind] += 1
                    fields = parse_protocol_fields(line) if kind in ("RSSI3", "RSSI4") else {}
                    round_id = as_int(fields.get("ROUND"))
                    if round_id is not None:
                        rounds.append(round_id)
                    elif kind in ("RSSI3", "RSSI4"):
                        parse_fail_count += 1
                    raw_fp.write(f"{receive_wall}\tgap_ms={gap_ms:.1f}\ttype={kind}\t{line}\n")
                    raw_fp.flush()
                    row = {"timestamp": receive_wall, "gap_ms": f"{gap_ms:.1f}", "type": kind, "line": line}
                    row.update({key: fields.get(key, "") for key in RSSI_KEYS})
                    writer.writerow(row)
                    csv_fp.flush()
                else:
                    no_data_age = now - last_line_time if last_line_time is not None else now - start
                    if no_data_age >= args.warn_no_data and now - warned_at >= args.warn_no_data:
                        print(f"[WARN] COM opened but no new serial line for {no_data_age:.1f} seconds")
                        warned_at = now
                    if no_data_age >= args.fail_stall:
                        stalled = True
                        print(f"[FAIL] serial data stalled for {no_data_age:.1f} seconds")
                        break

                if now >= next_report:
                    last_age = now - last_line_time if last_line_time is not None else now - start
                    round_growth = "-"
                    if len(rounds) >= 2:
                        round_growth = f"{rounds[0]}->{rounds[-1]} ({'growing' if rounds[-1] > rounds[0] else 'not growing'})"
                    print(
                        "[STAT] "
                        f"t={now - start:.1f}s total={total_lines} RSSI4={counts['RSSI4']} "
                        f"RSSI3={counts['RSSI3']} DBG={counts['DBG']} OTHER={counts['OTHER']} "
                        f"last_age={last_age:.1f}s max_gap={max_gap_ms:.1f}ms ROUND={round_growth}"
                    )
                    next_report += 5.0
    finally:
        if ser.is_open:
            ser.close()

    if total_lines == 0:
        conclusion = "FAIL_NO_DATA"
        exit_code = 3
    elif stalled:
        conclusion = "FAIL_STALL"
        exit_code = 4
    elif counts["RSSI4"] <= 0 and counts["RSSI3"] <= 0:
        conclusion = "FAIL_PARSE"
        exit_code = 5
    else:
        round_ok = len(rounds) < 2 or rounds[-1] > rounds[0]
        if counts["RSSI4"] > 0 and round_ok:
            conclusion = "PASS"
            exit_code = 0
        elif round_ok:
            conclusion = "PASS_RSSI3_ONLY"
            exit_code = 0
        else:
            conclusion = "FAIL_PARSE"
            exit_code = 5

    elapsed = time.monotonic() - start
    last_age = time.monotonic() - last_line_time if last_line_time is not None else elapsed
    print("=" * 60)
    print(f"Conclusion: {conclusion}")
    print(f"Elapsed: {elapsed:.1f}s")
    print(f"Total lines: {total_lines}")
    print(f"RSSI4/RSSI3/DBG/OTHER: {counts['RSSI4']}/{counts['RSSI3']}/{counts['DBG']}/{counts['OTHER']}")
    print(f"Last line age: {last_age:.1f}s")
    print(f"Max no-data gap: {max_gap_ms:.1f}ms")
    print(f"ROUND first/last/count: {rounds[0] if rounds else '-'} / {rounds[-1] if rounds else '-'} / {len(rounds)}")
    print(f"Parse failures: {parse_fail_count}")
    print(f"Raw log saved: {log_path}")
    print(f"CSV log saved: {csv_path}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
