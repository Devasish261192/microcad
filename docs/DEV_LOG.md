# MicroCAD (EdgeCAD-AOSP v2.0) — Dated Development Log

## 2026-11-27 (Day 0 & Day 1 — Foundation, Hardware Bring-Up & End-to-End Prototype)

### 1. Repository & Architecture Lock
- Initialized Git in `d:\microcad` on branch `main` and linked remote `https://github.com/Devasish261192/microcad.git`.
- Created [README.md](file:///d:/microcad/README.md), [.gitignore](file:///d:/microcad/.gitignore), and [ARCHITECTURE_LOCK.md](file:///d:/microcad/ARCHITECTURE_LOCK.md) locking all modules, CSV/JSON schemas, and `TC-00`–`TC-06` pass criteria.

### 2. USB Debugging, Wireless ADB & Hardware Audit (`SM-M317F`)
- Installed **Android SDK Platform-Tools (`v37.0.3`: `adb`, `fastboot`)**.
- Diagnosed initial USB enumeration failure (`VID_0000&PID_0002` / `Device Descriptor Request Failed`), verified Samsung USB `AP` + `MTP + ADB` mode, and authorized RSA debugging for `RZ8NA19CKZD`.
- Audited **Samsung Galaxy M31s (`SM-M317F`)**: `exynos9611`, Android 12 (SDK 31), `arm64-v8a`, `ro.treble.enabled=true`, `ro.boot.dynamic_partitions=true`, `7581 MB` RAM, and `34` sensors (`ICM42605M` 500 Hz Accel/Gyro, `MMC5633` 125 Hz Mag, `STK31610` Light).
- Set up **Wireless ADB** over Jio router (`192.168.31.37:37701`) by resolving Windows mDNS pairing with `ADB_MDNS_OPENSCREEN=0`.
- Verified bootloader/Knox status: `ro.boot.flash.locked=1`, `verifiedbootstate=green`, `warranty_bit=0` (locked & stock).

### 3. Python Environment & CLI Provisioner (`provisioner/`)
- Created `.venv` (**Python 3.12.10**) with `numpy`, `scipy`, `opencv-contrib-python`, `matplotlib`, and `pillow`.
- Built [adb_bridge.py](file:///d:/microcad/provisioner/adb_bridge.py) (device probe, `dumpsys thermalservice` HAL fallback, CPU clock telemetry, and ADB pull) and verified live on `SM-M317F`.
- Built [install_edgecad.py](file:///d:/microcad/provisioner/install_edgecad.py) (Path B Zero-Flash ADB Kiosk dry-run detecting 16 bloat packages + Path A Treble GSI preflight).

### 4. Android Edge-Capture App (`android_app/`)
- Installed official **`android` CLI** + SDK `platforms/android-35`, `android-36`, and `build-tools/35.0.0`.
- Built and deployed `com.microcad.edgecapture` (`minSdk=26`) with:
  - [HardwareHalManager.kt](file:///d:/microcad/android_app/app/src/main/kotlin/com/microcad/edgecapture/hal/HardwareHalManager.kt) (sensor discovery, RAM tiering, 3D Figure-8 Hard-Iron mag calibrator)
  - [EdgeYPlaneProcessor.kt](file:///d:/microcad/android_app/app/src/main/kotlin/com/microcad/edgecapture/vision/EdgeYPlaneProcessor.kt) (double-buffered `#000000` AMOLED Y-plane edge wireframe, portrait rotation, NV21 JPEG streamer)
  - [SessionLogger.kt](file:///d:/microcad/android_app/app/src/main/kotlin/com/microcad/edgecapture/logging/SessionLogger.kt) (nanosecond-synced `imu_calibrated.csv`, `context_telemetry.csv`, `keyframes/frame_index.csv`)
  - [WifiStreamClient.kt](file:///d:/microcad/android_app/app/src/main/kotlin/com/microcad/edgecapture/net/WifiStreamClient.kt) & [UsbControlClient.kt](file:///d:/microcad/android_app/app/src/main/kotlin/com/microcad/edgecapture/net/UsbControlClient.kt) (ADB-tunneled `5005`/`5006` video + Camera2 EV/Focus/Edge/Flash/Scan controls)
- Pulled real scan `SESSION_20261127_1723` (`2009` IMU samples @ `126.3 Hz`, `~25 FPS`).

### 5. PC Reconstruction, FreeCAD, Studio GUI & Printable Targets (`pc_pipeline/`)
- Built [schema.py](file:///d:/microcad/pc_pipeline/schema.py), [cad_builder.py](file:///d:/microcad/pc_pipeline/cad_builder.py) (verified live with **FreeCAD 1.0.2** exporting `.FCStd`, `.OBJ`, `.DXF`), [slm_cad_cli.py](file:///d:/microcad/pc_pipeline/slm_cad_cli.py), and [benchmark_tc05.py](file:///d:/microcad/pc_pipeline/benchmark_tc05.py) (`100/100` mock JSON + `10/10` FreeCAD rebuilds).
- Built [rts_pose_solver.py](file:///d:/microcad/pc_pipeline/rts_pose_solver.py) and [reconstruct_3d.py](file:///d:/microcad/pc_pipeline/reconstruct_3d.py) (including `--shape cylinder` hollow steel-glass fit, `aruco_board.png`, `satellite_cal_target.png`, and exact-scale `metric_concentric_1_11cm_A4.pdf`).
- Built [usb_studio_gui.py](file:///d:/microcad/pc_pipeline/usb_studio_gui.py) (4-quadrant `R | G | B | Phone Edge View` + Camera2 sliders + Optical Reticle + MTF sharpness) and [planar_metrology.py](file:///d:/microcad/pc_pipeline/planar_metrology.py) (`11 cm` square `solvePnP` + IMU tilt height solver).
- Logged Day 0 & Day 1 in [lab_notebook.csv](file:///d:/microcad/experiment_logs/lab_notebook.csv), added [FUTURE_ROADMAP.md](file:///d:/microcad/docs/FUTURE_ROADMAP.md), and pushed `main` to GitHub.

---

## 2026-11-28 (Day 2 — Future Vision, Staged Launch & Dual-Camera/Sensor Tooling)
- Documented staged commercialization & Wi-Fi fleet model (`$25 -> +$25 -> +$25`, `$50` after 100 users) in [FUTURE_ROADMAP.md](file:///d:/microcad/docs/FUTURE_ROADMAP.md).
- Added `--append` telemetry logging and `--sensors-live` snapshot parser to [adb_bridge.py](file:///d:/microcad/provisioner/adb_bridge.py).
- Added 2nd Windows/Virtual camera channel (`2nd CamIdx`) side-by-side in [usb_studio_gui.py](file:///d:/microcad/pc_pipeline/usb_studio_gui.py).

## 2026-11-30 (Day 3 — Standing Height & Flat Length Metrology) [IN PROGRESS]
- **Goal:** Measure **standing-object height** (vertical) and **flat-object length** (on table plane `Z = 0`) using the `11 cm` concentric template + phone IMU tilt trigonometry, and validate against ruler/caliper ground truth.

---

## Next 3 Major Milestones (From Current Development Base)

1. **Milestone 1 — Real Metrology Calibration & Baseline Benchmarks (`TC-00`–`TC-04`):**
   - Run the 30-min stock uncooled thermal baseline (`TC-00`).
   - Capture multi-keyframe scans of the steel glass and 8 caliper-measured test parts on the `11 cm` / ArUco template; validate `TC-04` (`MAE ≤ 1.5 mm`, `RMSE ≤ 2.0 mm`), `TC-02` Hard-Iron drift (`<1.0°/min`), and `TC-03` sync skew (`<2.0 ms`).
2. **Milestone 2 — Local Qwen 2.5 Coder GGUF & OS Provisioning (`TC-01`, `TC-05`):**
   - Install `llama-cpp-python` with Qwen 2.5 Coder (1.5B/3B GGUF) and run live `TC-05` (`≥96%` JSON / `≥92%` FreeCAD rebuilds).
   - Execute Path B Zero-Flash Kiosk live (and/or unlock M31s bootloader + flash `arm64_bgN` Treble GSI for Path A) + run Peltier cooler ablation (`TC-01`).
3. **Milestone 3 — Cross-Device Portability, Paper & `v1.0` Release (`TC-06`, Phase 4):**
   - Benchmark a secondary non-Samsung Android phone (`TC-06`: `<10 min` setup, `<0.4 mm` MAE variance).
   - Add `generate_paper_figures.py` + `paper/main.tex` (arXiv + Zenodo DOI), finalize LAN Wi-Fi streaming, and package Commercial `v1.0`.
