"""CLI-first ADB bridge for device probing, thermal/CPU telemetry, and session sync."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def find_adb() -> str:
    """Locate adb executable on PATH or in WinGet Platform-Tools."""
    adb_on_path = shutil.which("adb")
    if adb_on_path:
        return adb_on_path

    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        pattern = os.path.join(
            local_app,
            "Microsoft",
            "WinGet",
            "Packages",
            "Google.PlatformTools*",
            "platform-tools",
            "adb.exe",
        )
        matches = glob.glob(pattern)
        if matches:
            return matches[0]

    raise FileNotFoundError(
        "adb not found on PATH or in WinGet Packages. Install Android Platform-Tools first."
    )


def run_adb(adb_path: str, args: list[str], serial: str | None = None) -> str:
    """Execute an adb command and return stripped stdout."""
    cmd = [adb_path]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)

    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip()
        raise RuntimeError(f"ADB command failed ({' '.join(cmd)}): {err}")
    return res.stdout.strip()


def list_devices(adb_path: str) -> list[dict[str, str]]:
    """Return attached ADB devices with serial and state."""
    out = run_adb(adb_path, ["devices", "-l"])
    devices: list[dict[str, str]] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2:
            devices.append({"serial": parts[0], "state": parts[1], "raw": line})
    return devices


def get_prop(adb_path: str, prop: str, serial: str | None = None) -> str:
    """Read a single Android system property via getprop."""
    return run_adb(adb_path, ["shell", f"getprop {prop}"], serial=serial)


def parse_ram_mb(adb_path: str, serial: str | None = None) -> int:
    """Parse MemTotal from /proc/meminfo in MB."""
    out = run_adb(adb_path, ["shell", "head -n 1 /proc/meminfo"], serial=serial)
    match = re.search(r"MemTotal:\s+(\d+)\s+kB", out)
    return int(match.group(1)) // 1024 if match else 0


def parse_sensors(adb_path: str, serial: str | None = None) -> list[dict[str, str]]:
    """Extract hardware sensor names and types from dumpsys sensorservice."""
    out = run_adb(adb_path, ["shell", "dumpsys sensorservice"], serial=serial)
    sensors: list[dict[str, str]] = []
    in_list = False
    for line in out.splitlines():
        if line.strip() == "Sensor List:":
            in_list = True
            continue
        if not in_list:
            continue
        match = re.match(
            r"^\s*0x[0-9a-fA-F]+\)\s+([^|]+)\|\s*([^|]+)\|.*type:\s*([^\s|]+)",
            line,
        )
        if match:
            sensors.append(
                {
                    "name": match.group(1).strip(),
                    "vendor": match.group(2).strip(),
                    "type": match.group(3).strip(),
                }
            )
    return sensors


def probe_device(adb_path: str, serial: str | None, out_path: Path | None) -> dict:
    """Collect hardware, Treble, RAM, and sensor profile from a connected device."""
    devices = list_devices(adb_path)
    ready = [d for d in devices if d["state"] == "device"]
    if not ready:
        raise RuntimeError(f"No authorized ADB devices found. Raw: {devices}")

    target = serial or ready[0]["serial"]
    model = get_prop(adb_path, "ro.product.model", target)
    ram_mb = parse_ram_mb(adb_path, target)
    sensors = parse_sensors(adb_path, target)

    profile = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "serial": target,
        "model": model,
        "soc": get_prop(adb_path, "ro.hardware", target),
        "platform": get_prop(adb_path, "ro.board.platform", target),
        "android_release": get_prop(adb_path, "ro.build.version.release", target),
        "sdk_int": int(get_prop(adb_path, "ro.build.version.sdk", target) or 0),
        "abi": get_prop(adb_path, "ro.product.cpu.abi", target),
        "treble_enabled": get_prop(adb_path, "ro.treble.enabled", target) == "true",
        "vndk_version": get_prop(adb_path, "ro.vndk.version", target),
        "dynamic_partitions": get_prop(adb_path, "ro.boot.dynamic_partitions", target) == "true",
        "ab_update": get_prop(adb_path, "ro.build.ab_update", target) == "true",
        "ram_mb": ram_mb,
        "ram_tier": "high_6gb_plus" if ram_mb >= 5500 else "low_capture_only",
        "os_mode": "STOCK_ADB",
        "sensors_available": sensors,
        "camera_intrinsics": None,
        "mag_offsets": None,
    }

    if out_path is None:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = Path("experiment_logs") / "raw_sessions" / f"PROBE_{model}_{stamp}"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "device_profile.json"
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)

    out_path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    print(f"Saved device profile -> {out_path}")
    return profile


def read_live_sensors(adb_path: str, serial: str | None) -> list[dict[str, str]]:
    """Parse the latest cached reading for each active sensor from dumpsys sensorservice."""
    out = run_adb(adb_path, ["shell", "dumpsys sensorservice"], serial=serial)
    results: list[dict[str, str]] = []
    current_name: str | None = None
    last_event: dict[str, str] | None = None

    for line in out.splitlines():
        hdr = re.match(r"^([^:\n]+):\s+last\s+\d+\s+events", line.strip())
        if hdr:
            if current_name and last_event:
                results.append(last_event)
            current_name = hdr.group(1).strip()
            last_event = None
            continue
        if current_name:
            ev = re.match(r"^\s*\d+\s+\(ts=[^,]+,\s*wall=([^)]+)\)\s+(.+)$", line)
            if ev:
                last_event = {
                    "sensor": current_name,
                    "wall_time": ev.group(1).strip(),
                    "values": ev.group(2).strip().rstrip(","),
                }
            elif line.strip() == "" or line.startswith("Active sensors:"):
                if last_event:
                    results.append(last_event)
                current_name = None
                last_event = None
    if current_name and last_event:
        results.append(last_event)
    return results


def read_thermal_and_clocks(adb_path: str, serial: str | None) -> dict[str, float | int]:
    """Read SoC thermal zones (C) and CPU cluster frequencies (MHz) in one shell call."""
    cmd = (
        "echo T:$(cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null | tr '\\n' ','); "
        "echo F:$(cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq 2>/dev/null | tr '\\n' ',')"
    )
    out = run_adb(adb_path, ["shell", cmd], serial=serial)

    temps: list[float] = []
    freqs_mhz: list[float] = []
    for line in out.splitlines():
        if line.startswith("T:"):
            for val in line[2:].split(","):
                if val.strip().lstrip("-").isdigit():
                    raw = int(val.strip())
                    temps.append(raw / 1000.0 if raw > 1000 else float(raw))
        elif line.startswith("F:"):
            for val in line[2:].split(","):
                if val.strip().isdigit():
                    freqs_mhz.append(int(val.strip()) / 1000.0)

    if not temps:
        therm = run_adb(adb_path, ["shell", "dumpsys thermalservice"], serial=serial)
        in_hal = False
        for line in therm.splitlines():
            if "Current temperatures from HAL:" in line:
                in_hal = True
                continue
            if in_hal and line.strip().startswith("Temperature{"):
                m = re.search(r"mValue=([0-9.]+).*mName=([A-Za-z0-9_]+)", line)
                if m and float(m.group(1)) > 0.0:
                    temps.append(float(m.group(1)))
            elif in_hal and not line.strip().startswith("Temperature{"):
                break

    return {
        "max_temp_C": round(max(temps), 2) if temps else -1.0,
        "mean_temp_C": round(sum(temps) / len(temps), 2) if temps else -1.0,
        "cpu_little_MHz": round(freqs_mhz[0], 1) if freqs_mhz else -1.0,
        "cpu_big_MHz": round(freqs_mhz[-1], 1) if freqs_mhz else -1.0,
        "cpu_max_MHz": round(max(freqs_mhz), 1) if freqs_mhz else -1.0,
    }


def stream_telemetry(
    adb_path: str,
    serial: str | None,
    duration_sec: int,
    interval_sec: float,
    out_csv: Path,
    append: bool = False,
) -> None:
    """Log live thermal and CPU clock telemetry to CSV for TC-00 / TC-01."""
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    fieldnames = [
        "elapsed_s",
        "timestamp_utc",
        "max_temp_C",
        "mean_temp_C",
        "cpu_little_MHz",
        "cpu_big_MHz",
        "cpu_max_MHz",
    ]

    write_header = not (append and out_csv.exists() and out_csv.stat().st_size > 0)
    mode = "a" if append else "w"
    with out_csv.open(mode, newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        while True:
            elapsed = time.monotonic() - start
            if elapsed > duration_sec:
                break
            sample = read_thermal_and_clocks(adb_path, serial)
            row = {
                "elapsed_s": round(elapsed, 2),
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                **sample,
            }
            writer.writerow(row)
            f.flush()
            print(
                f"[{row['elapsed_s']:6.1f}s] Temp(max/mean): {row['max_temp_C']}/{row['mean_temp_C']} C | "
                f"CPU(little/big/max): {row['cpu_little_MHz']}/{row['cpu_big_MHz']}/{row['cpu_max_MHz']} MHz"
            )
            time.sleep(interval_sec)

    print(f"Telemetry saved -> {out_csv}")


def main() -> int:
    parser = argparse.ArgumentParser(description="MicroCAD CLI ADB Bridge")
    parser.add_argument("--serial", help="Target ADB device serial", default=None)
    parser.add_argument("--probe", action="store_true", help="Probe device & export device_profile.json")
    parser.add_argument("--sensors-live", action="store_true", help="Print latest reading for all active sensors")
    parser.add_argument("--out", type=Path, help="Output file path", default=None)
    parser.add_argument("--telemetry", action="store_true", help="Stream live thermal/CPU telemetry")
    parser.add_argument("--duration", type=int, default=10, help="Telemetry duration in seconds")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval in seconds")
    parser.add_argument("--append", action="store_true", help="Append to existing telemetry CSV")
    parser.add_argument("--pull", nargs=2, metavar=("REMOTE", "LOCAL"), help="Pull files from device")
    args = parser.parse_args()

    try:
        adb_path = find_adb()
        if args.probe:
            profile = probe_device(adb_path, args.serial, args.out)
            print(
                f"Model={profile['model']} | SoC={profile['soc']} | Android={profile['android_release']} | "
                f"Treble={profile['treble_enabled']} | RAM={profile['ram_mb']}MB ({profile['ram_tier']}) | "
                f"Sensors={len(profile['sensors_available'])}"
            )
        if args.sensors_live:
            for item in read_live_sensors(adb_path, args.serial):
                print(f"{item['sensor']:34s} | {item['wall_time']} | {item['values']}")
        if args.telemetry:
            out_csv = args.out or Path("experiment_logs/benchmarks/TC00_sample.csv")
            stream_telemetry(
                adb_path, args.serial, args.duration, args.interval, out_csv, append=args.append
            )
        if args.pull:
            run_adb(adb_path, ["pull", args.pull[0], args.pull[1]], serial=args.serial)
            print(f"Pulled {args.pull[0]} -> {args.pull[1]}")
        if not (args.probe or args.sensors_live or args.telemetry or args.pull):
            for dev in list_devices(adb_path):
                print(dev["raw"])
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
