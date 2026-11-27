# MicroCAD (EdgeCAD-AOSP v2.0) — Locked Architecture & Execution Plan

This document is the **single source of truth** for the project. Every file, schema, and milestone built in `d:\microcad` must map directly to this specification to prevent scope creep, architectural drift, or unverified assumptions.

---

## 1. Final Vision & Non-Negotiable Scope
Build a hardware-agnostic, offline-first cyber-physical metrology and natural-language parametric CAD system that turns any repurposed Android 8.0+ smartphone into a 3D scanner and CAD controller, backed by peer-reviewed benchmarks (`TC-00`–`TC-06`) and a commercial `v1.0` bundle.

### Verified Reference Hardware (Captured via ADB)
- **Device:** Samsung Galaxy M31s (`SM-M317F`, Serial: `RZ8NA19CKZD`)
- **SoC / ABI:** `exynos9611` (`universal9611`), `arm64-v8a`
- **OS / Treble:** Android `12` (SDK `31`), `ro.treble.enabled=true`, VNDK `31`, `ro.boot.dynamic_partitions=true` (A-only)
- **RAM:** `7,763,324 kB` (~7.4 GB usable) → High-RAM tier
- **Verified Sensors:** `ICM42605M` Accel/Gyro (up to 500 Hz), `MMC5633` Magnetometer (up to 125 Hz), `STK31610` Ambient Light (5 Hz)

---

## 2. Locked System Modules & Data Contracts

### Module A: `provisioner/` (Phase 1 — OS & Device Bridge)
- **`adb_bridge.py`:** Core CLI wrapper around `adb` for device discovery, `device_profile.json` export, live thermal/CPU frequency logging (`TC-00`/`TC-01`), and chunked `adb pull` of `raw_sessions/`.
- **`install_edgecad.py`:** Unified 1-click CLI provisioner:
  - **Path A (Treble GSI):** Verifies `ro.treble.enabled=true` & `arm64-v8a`, flashes `edgecad_aosp_gsi.img` (`arm64_bgN`, no GApps) via `fastbootd` (with Odin/Heimdall recovery prep for Samsung dynamic partitions), pushes APK + weights.
  - **Path B (Zero-Flash ADB Kiosk):** Uses `adb shell pm uninstall --user 0` to freeze bloatware, disables animations/sync, and sets Edge-CAD APK as default Home Launcher in <10 min without root.

### Module B: `android_app/` (Phase 2 — Hardware-Agnostic Capture Node)
- **Viewfinder:** Kotlin `Camera2` (`YUV_420_888` Y-plane only) → OpenCV Canny edges with `TYPE_LIGHT` lux-adaptive thresholds → `#000000` pure black AMOLED canvas at 30 FPS.
- **Self-Adapting HAL:**
  - Auto-fallback to ORB Visual Odometry + ArUco pose if `TYPE_GYROSCOPE` or `TYPE_MAGNETIC_FIELD` is missing.
  - Auto-fallback to front-camera palm-shadow or volume-key shutter if `TYPE_PROXIMITY` is absent/virtual.
  - 10-second first-boot ArUco checkerboard wizard if `LENS_INTRINSIC_CALIBRATION` is missing.
  - 3D figure-8 Hard-Iron magnetometer calibrator: `Offset = (max + min) / 2`, `M_cal = M_raw - Offset`.
  - RAM tiering via `ActivityManager.MemoryInfo` (`<4 GB` capture-only; `6–8 GB+` local preprocessing + 1.5B–3B GGUF).
- **Locked Output Schema (per `SESSION_YYYYMMDD_HHMM/`):**
  - `device_profile.json`
  - `imu_calibrated.csv`: `elapsedRealtimeNanos, ax, ay, az, gx, gy, gz, mx_cal, my_cal, mz_cal`
  - `context_telemetry.csv`: `elapsedRealtimeNanos, lux, trigger_event, cpu_temp_C, cpu_freq_MHz, fps`
  - `keyframes/frame_XXXX_<timestamp>.jpg` + `keyframes/frame_index.csv` (`timestamp, quaternion, lux`)

### Module C: `pc_pipeline/` (Phase 3 — Reconstruction, CAD & SLM)
- **`rts_pose_solver.py`:** Forward-backward RTS Kalman smoother (with VIO fallback) for drift-corrected 6-DoF poses.
- **`reconstruct_3d.py`:** Multi-view triangulation + ArUco metric scale solver → **`geometry_state.json`** (parametric primitives in `mm`).
- **`cad_builder.py`:** Headless FreeCAD (`freecadcmd`) compiler reading `geometry_state.json` → `.FCStd` + 2D `.DXF` TechDraw blueprints + `.OBJ` 3D renders.
- **`slm_cad_cli.py`:** Quantized Qwen 2.5 Coder (1.5B/3B GGUF via `llama.cpp`) with strict GBNF JSON schema grammar → edits `geometry_state.json` → triggers `cad_builder.py` rebuild.

### Module D: `experiment_logs/` & `paper/` (Phase 1–4 — Scientific Rigor)
- `experiment_logs/lab_notebook.csv`: `Date, Day_ID, Device_Model, Mode, Hypothesis, Commit_Hash, Metrics_Path`
- `experiment_logs/benchmarks/`: `TC00_baseline.csv`, `TC01_thermal_throttling.csv`, `TC02_magnetic_yaw_drift.csv`, `TC03_timestamp_sync_jitter.csv`, `TC04_cad_dimensional_mae.csv`, `TC05_slm_grammar_accuracy.csv`, `TC06_cross_device_portability.csv`
- **Locked Pass Criteria:**
  - `TC-00`: Baseline throttling curve (~25–35% clock drop)
  - `TC-01`: Mode C sustains ≥98% peak CPU clock & ≥28 FPS
  - `TC-02`: Static yaw drift <1.0°/min; heading error reduced >85%
  - `TC-03`: Camera-IMU clock skew <2.0 ms across 500 keyframes
  - `TC-04`: 3D CAD MAE ≤ 1.5 mm; RMSE ≤ 2.0 mm
  - `TC-05`: ≥96% valid JSON schema; ≥92% valid FreeCAD rebuilds
  - `TC-06`: <10 min automated setup; MAE variance <0.4 mm across devices

---

## 3. Locked Build Order (Next Steps)
1. **Step 1 (Phase 1a — Now):** Scaffold `experiment_logs/` + build `provisioner/adb_bridge.py` → export `device_profile.json` and thermal/CPU telemetry from `SM-M317F` (`TC-00` readiness).
2. **Step 2 (Phase 1b):** Build `provisioner/install_edgecad.py` (Path B Zero-Flash ADB Kiosk + Path A Treble GSI workflow).
3. **Step 3 (Phase 3a — Lock PC Target First):** Lock `geometry_state.json` schema, build `cad_builder.py` (`freecadcmd`) and `slm_cad_cli.py` (Qwen 2.5 Coder GGUF + JSON grammar).
4. **Step 4 (Phase 2):** Build `android_app/` (Kotlin Camera2 + OpenCV Y-plane viewfinder + sensor HAL + nanosecond logger) matching the exact session schema.
5. **Step 5 (Phase 3b & Phase 4):** Build `rts_pose_solver.py` + `reconstruct_3d.py`, run `TC-01`–`TC-06` benchmarks, write IEEE/ASME LaTeX paper, and package `v1.0`.

---

## 4. Anti-Drift Guardrails
- No feature is added unless it directly serves a module in Section 2 or a test case (`TC-00`–`TC-06`).
- No cloud APIs in the core reconstruction/SLM loop (100% local/offline execution).
- Strict open-source license separation: clean AOSP GSI (no OEM blobs/GApps), `freecadcmd` external CLI (LGPLv2+), Apache 2.0 Qwen 2.5 weights.
