"""Unified 1-Click Universal Provisioner (Path A: Treble GSI | Path B: Zero-Flash ADB Kiosk)."""

from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from provisioner.adb_bridge import find_adb, list_devices, probe_device, run_adb

# Safe-to-freeze user-0 packages across Samsung/OEM/GApps; never touches Camera, Sensors, USB, or SystemUI.
BLOAT_PACKAGES = [
    "com.facebook.katana",
    "com.facebook.system",
    "com.facebook.appmanager",
    "com.facebook.services",
    "com.netflix.mediaclient",
    "com.microsoft.skydrive",
    "com.microsoft.office.excel",
    "com.microsoft.office.word",
    "com.microsoft.office.powerpoint",
    "com.linkedin.android",
    "com.spotify.music",
    "com.samsung.android.bixby.agent",
    "com.samsung.android.bixby.wakeup",
    "com.samsung.android.game.gamehome",
    "com.samsung.android.game.gametools",
    "com.samsung.android.app.tips",
    "com.samsung.android.ardrawing",
    "com.samsung.android.aremoji",
    "com.google.android.youtube",
    "com.google.android.apps.youtube.music",
    "com.google.android.apps.tachyon",
    "com.google.android.videos",
    "com.google.android.music",
    "com.google.android.apps.docs",
    "com.google.android.apps.maps",
    "com.android.chrome",
]

ANIMATION_SETTINGS = [
    ("global", "window_animation_scale", "0.0"),
    ("global", "transition_animation_scale", "0.0"),
    ("global", "animator_duration_scale", "0.0"),
]


def find_fastboot() -> str:
    """Locate fastboot executable on PATH or in WinGet Platform-Tools."""
    fb = shutil.which("fastboot")
    if fb:
        return fb

    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        pattern = os.path.join(
            local_app,
            "Microsoft",
            "WinGet",
            "Packages",
            "Google.PlatformTools*",
            "platform-tools",
            "fastboot.exe",
        )
        matches = glob.glob(pattern)
        if matches:
            return matches[0]

    raise FileNotFoundError("fastboot not found on PATH or in WinGet Packages.")


def run_cmd(cmd: list[str], dry_run: bool = False) -> str:
    """Run a host CLI command, or print it when dry_run is True."""
    if dry_run:
        print(f"[DRY-RUN] {' '.join(cmd)}")
        return ""
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip()
        raise RuntimeError(f"Command failed ({' '.join(cmd)}): {err}")
    return res.stdout.strip()


def run_path_b(
    adb_path: str,
    serial: str,
    apk_path: Path | None,
    launcher_component: str | None,
    dry_run: bool,
) -> None:
    """Apply Zero-Flash ADB Kiosk: freeze bloat, disable animations, install & lock launcher."""
    t0 = time.monotonic()
    installed_raw = run_adb(adb_path, ["shell", "pm list packages --user 0"], serial=serial)
    installed = {line.replace("package:", "").strip() for line in installed_raw.splitlines()}

    targets = [pkg for pkg in BLOAT_PACKAGES if pkg in installed]
    print(f"[Path B] Found {len(targets)} target bloat packages installed on user 0.")

    frozen = 0
    for pkg in targets:
        if dry_run:
            print(f"[DRY-RUN] adb -s {serial} shell pm uninstall --user 0 {pkg}")
            frozen += 1
            continue
        try:
            run_adb(adb_path, ["shell", f"pm uninstall --user 0 {pkg}"], serial=serial)
            frozen += 1
        except RuntimeError as exc:
            print(f"[WARN] Could not freeze {pkg}: {exc}")

    for ns, key, val in ANIMATION_SETTINGS:
        if dry_run:
            print(f"[DRY-RUN] adb -s {serial} shell settings put {ns} {key} {val}")
        else:
            run_adb(adb_path, ["shell", f"settings put {ns} {key} {val}"], serial=serial)

    if apk_path:
        if not apk_path.exists():
            raise FileNotFoundError(f"APK not found: {apk_path}")
        if dry_run:
            print(f"[DRY-RUN] adb -s {serial} install -r {apk_path}")
        else:
            run_adb(adb_path, ["install", "-r", str(apk_path)], serial=serial)

    if launcher_component:
        if dry_run:
            print(f"[DRY-RUN] adb -s {serial} shell cmd package set-home-activity {launcher_component}")
        else:
            run_adb(
                adb_path,
                ["shell", f"cmd package set-home-activity {launcher_component}"],
                serial=serial,
            )

    elapsed = time.monotonic() - t0
    print(f"[Path B] Complete in {elapsed:.1f}s (frozen={frozen}, dry_run={dry_run}).")


def preflight_path_a(profile: dict) -> bool:
    """Verify device eligibility for Project Treble arm64_bgN GSI flashing."""
    ok = True
    checks = [
        ("Treble enabled", profile["treble_enabled"], True),
        ("ABI arm64-v8a", profile["abi"], "arm64-v8a"),
        ("SDK >= 26 (Android 8.0+)", profile["sdk_int"] >= 26, True),
    ]
    for label, actual, expected in checks:
        passed = actual == expected
        status = "PASS" if passed else "FAIL"
        print(f"[Path A Preflight] {label}: {status} (got={actual})")
        ok = ok and passed

    if profile["dynamic_partitions"]:
        print(
            "[Path A Note] Device uses Dynamic Partitions. Flashing system.img requires "
            "userspace `fastbootd` (e.g. via patched recovery / `adb reboot fastboot`)."
        )
    if profile["model"].upper().startswith("SM-"):
        print(
            "[Path A Note] Samsung device detected: bootloader unlock + custom recovery/vbmeta "
            "prep must be done via Download Mode (Odin/Heimdall) before `fastbootd` is available."
        )
    return ok


def run_path_a(
    adb_path: str,
    serial: str,
    profile: dict,
    gsi_path: Path | None,
    confirm_wipe: bool,
    dry_run: bool,
) -> None:
    """Execute Path A preflight and fastbootd Treble GSI flash."""
    if not preflight_path_a(profile):
        raise RuntimeError("Path A preflight failed. Device is not eligible for arm64_bgN GSI.")

    if gsi_path is None:
        print("[Path A] Preflight only (pass --gsi <edgecad_aosp_gsi.img> --confirm-wipe to flash).")
        return
    if not gsi_path.exists():
        raise FileNotFoundError(f"GSI image not found: {gsi_path}")
    if not confirm_wipe and not dry_run:
        raise RuntimeError("Refusing to flash & wipe userdata without --confirm-wipe.")

    fb_path = find_fastboot()
    print("[Path A] Rebooting to fastbootd...")
    if dry_run:
        print(f"[DRY-RUN] adb -s {serial} reboot fastboot")
    else:
        run_adb(adb_path, ["reboot", "fastboot"], serial=serial)
        time.sleep(5)

    run_cmd([fb_path, "flash", "system", str(gsi_path)], dry_run=dry_run)
    run_cmd([fb_path, "-w"], dry_run=dry_run)
    run_cmd([fb_path, "reboot"], dry_run=dry_run)
    print("[Path A] GSI flash sequence complete.")


def main() -> int:
    parser = argparse.ArgumentParser(description="MicroCAD 1-Click Universal Provisioner")
    parser.add_argument(
        "--mode",
        choices=["auto", "path-a", "path-b"],
        default="auto",
        help="Deployment mode (default: auto)",
    )
    parser.add_argument("--serial", default=None, help="Target ADB device serial")
    parser.add_argument("--apk", type=Path, default=None, help="Path to Edge-CAD APK")
    parser.add_argument("--launcher", default=None, help="Home launcher component (pkg/activity)")
    parser.add_argument("--gsi", type=Path, default=None, help="Path to Treble GSI system.img")
    parser.add_argument("--confirm-wipe", action="store_true", help="Required for Path A userdata wipe")
    parser.add_argument("--dry-run", action="store_true", help="Print actions without modifying device")
    args = parser.parse_args()

    try:
        adb_path = find_adb()
        devices = [d for d in list_devices(adb_path) if d["state"] == "device"]
        if not devices:
            raise RuntimeError("No authorized ADB device connected.")
        serial = args.serial or devices[0]["serial"]

        profile = probe_device(adb_path, serial, out_path=None)
        if profile["sdk_int"] < 26:
            raise RuntimeError(f"Android 8.0+ (SDK 26+) required, found SDK {profile['sdk_int']}.")

        mode = args.mode
        if mode == "auto":
            mode = "path-a" if (args.gsi and profile["treble_enabled"]) else "path-b"
            print(f"[Auto Mode] Selected {mode.upper()} for {profile['model']}.")

        if mode == "path-a":
            run_path_a(adb_path, serial, profile, args.gsi, args.confirm_wipe, args.dry_run)
        else:
            run_path_b(adb_path, serial, args.apk, args.launcher, args.dry_run)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
