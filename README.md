# MicroCAD (EdgeCAD-AOSP v2.0)

**Universal Edge-AI Multi-Sensor Fusion & SLM-Driven Parametric CAD System for Repurposed Android Devices**

MicroCAD turns virtually any repurposed Android 8.0+ smartphone into a low-cost 3D metrology scanner and natural-language parametric CAD controller. Using a dual-path deployment strategy—a stripped **Project Treble Vanilla AOSP GSI** for unlockable bootloaders and a **Zero-Flash ADB Kiosk Mode** for locked-bootloader devices—a single codebase serves hundreds of smartphone models without device-specific ROM maintenance.

---

## Key Technical Pillars

- **Dual-Path Universal OS Deployment**
  - **Path A (Universal AOSP GSI):** Flashes a stripped, GApps-free Vanilla AOSP GSI (`arm64_bgN`) via `fastbootd` onto Treble-enabled unlockable devices (e.g., Samsung Galaxy M31s reference hardware, Xiaomi, OnePlus, Motorola, Pixel).
  - **Path B (Zero-Flash ADB Kiosk):** Uses `adb shell pm uninstall --user 0` to freeze bloatware, disable animations/sync, and lock the Edge-CAD capture app as the default Home Launcher on locked-bootloader phones (Oppo, Vivo, Realme, Nokia, carrier units) in ~60 seconds without root.
- **Self-Adapting Hardware Abstraction Layer (HAL)**
  - Queries `SensorManager.getSensorList()` on startup; automatically falls back to **ORB Visual Odometry + ArUco marker pose tracking** when `TYPE_GYROSCOPE` or `TYPE_MAGNETIC_FIELD` is absent.
  - Reads `CameraCharacteristics.LENS_INTRINSIC_CALIBRATION` or runs a 10-second first-boot ArUco checkerboard calibration wizard to compute `(fx, fy, cx, cy)` and distortion coefficients.
  - Probes `ActivityManager.MemoryInfo` for RAM-based compute tiering (`<4 GB` offloads SLM to PC; `6–8 GB+` supports on-device chunked preprocessing and local 1.5B–3B GGUF SLM operation).
- **AMOLED/OLED Edge-Only Live Viewfinder**
  - Processes only the `YUV_420_888` Y (luminance) plane with `TYPE_LIGHT` lux-adaptive Canny edge detection, rendering pure white wireframe contours on a `#000000` canvas (>60% display power and heat reduction).
- **Magnetic Peltier Cooling + 3D Hard-Iron Calibration**
  - Eliminates SoC thermal throttling using an external magnetic Peltier cooler while subtracting static magnetic ring bias in software:
    ```text
    Offset_x = (X_max + X_min) / 2 | Offset_y = (Y_max + Y_min) / 2 | Offset_z = (Z_max + Z_min) / 2
    M_calibrated = M_raw - Offset
    ```
- **Decoupled PC Reconstruction & Grammar-Constrained SLM Loop**
  - Syncs nanosecond-aligned IMU CSV logs, context telemetry, and touchless proximity-triggered keyframes via USB ADB to a host PC running:
    1. **Trajectory Optimizer (`rts_pose_solver.py`):** Forward-backward Rauch-Tung-Striebel (RTS) Kalman smoother (with VIO fallback).
    2. **Metric 3D Solver (`reconstruct_3d.py`):** Multi-view triangulation + ArUco metric scale solver producing `geometry_state.json`.
    3. **Headless FreeCAD Compiler (`cad_builder.py`):** Invokes `freecadcmd` to generate parametric `.FCStd` models, 2D `.DXF` TechDraw blueprints, and `.OBJ` 3D renders.
    4. **Terminal SLM Bot (`slm_cad_cli.py`):** Quantized Qwen 2.5 Coder (1.5B/3B GGUF via `llama.cpp`) constrained by a strict JSON schema grammar to edit `geometry_state.json` and rebuild CAD models closed-loop.

---

## System Architecture

```text
[1-Click PC Provisioner] ──► Detects Device ──► Path A (Fastboot Treble GSI) OR Path B (ADB Debloat Kiosk)
        │
        ▼
[Android 8.0+ Capture Node (Reference: Samsung Galaxy M31s + Peltier Cooler)]
 ├──► Self-Adapting HAL (IMU / Lux / Proximity / Camera2 Intrinsics)
 ├──► AMOLED Edge-Only Viewfinder (YUV Y-Plane -> Lux-Adaptive Canny -> #000000 Canvas @ 30 FPS)
 ├──► Sensor Fusion (Accel + Gyro + Hard-Iron Calibrated Mag @ 100–200 Hz + Touchless Keyframes)
 └──► Nanosecond-Synced Logs (imu.csv + context.csv + keyframes/)
        │
        ▼  [USB ADB Pull / Chunked Sync]
[Host PC Reconstruction & Closed-Loop SLM Pipeline]
 ├──► Step 1: Forward-Backward RTS Kalman Smoother (rts_pose_solver.py)
 ├──► Step 2: Multi-View ArUco Metric Triangulation -> geometry_state.json (reconstruct_3d.py)
 ├──► Step 3: Headless FreeCAD (freecadcmd) -> .FCStd + .DXF + .OBJ (cad_builder.py)
 └──► Step 4: Grammar-Constrained SLM (Qwen 2.5 Coder 1.5B/3B GGUF) <-> Rebuilds CAD (slm_cad_cli.py)
```

---

## 60-Day Execution Roadmap (2 Hours/Day | 120 Hours Total)

Daily 2-hour block format: **20 min Hypothesis & Setup → 75 min Implementation → 25 min Test Execution, CSV Telemetry Logging & Git Commit**.

| Phase | Days | Focus | Core Deliverables |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Days 0–14 | Hardware Prep, Universal GSI & Zero-Flash ADB Provisioner | Git & `experiment_logs/` schema, TC-00 baseline, cooler mount, `edgecad_aosp_gsi.img`, `install_edgecad.py` |
| **Phase 2** | Days 15–30 | Hardware-Agnostic AMOLED Edge Capture App (Kotlin + Camera2 + OpenCV) | Zero-fill 30 FPS edge viewfinder, dynamic sensor HAL + Hard-Iron calibrator, ArUco intrinsics wizard, Edge-Capture APK (`v1.0-rc1`) |
| **Phase 3** | Days 31–45 | PC FreeCAD Reconstruction & Grammar-Constrained SLM Bot | `rts_pose_solver.py`, `reconstruct_3d.py`, `cad_builder.py`, `slm_cad_cli.py` |
| **Phase 4** | Days 46–60 | Cross-Device Benchmarks, IEEE/ASME Paper & Commercial Launch | TC-01–TC-06 ablation plots, LaTeX manuscript (arXiv + Zenodo DOI), Commercial Release `v1.0` |

---

## Validation & Benchmark Suite (`experiment_logs/benchmarks/`)

| Test ID | Experiment Name | Pass Criteria & Target Metric |
| :--- | :--- | :--- |
| **TC-00** | Stock Baseline Thermal & Sensor Audit | Captures baseline throttling curve (~25–35% clock drop) |
| **TC-01** | AMOLED Edge Preview & Cooler Ablation | Mode C sustains ≥98% peak CPU clock (2.3 GHz) & ≥28 FPS |
| **TC-02** | Hard-Iron Magnetic Calibration Accuracy | Static yaw drift <1.0°/min; heading error reduced >85% |
| **TC-03** | Camera-IMU Timestamp Sync Jitter | Clock skew <2.0 ms across 500 consecutive keyframes |
| **TC-04** | 3D CAD Dimensional Reconstruction MAE | Mean Absolute Error (MAE) ≤ 1.5 mm; RMSE ≤ 2.0 mm |
| **TC-05** | Grammar-Constrained SLM Reliability | ≥96% valid JSON schema; ≥92% valid FreeCAD rebuilds |
| **TC-06** | Cross-Device Portability Benchmark | <10 min automated setup; MAE variance <0.4 mm across devices |

---

## Planned Repository Structure

```text
microcad/
├── provisioner/          # 1-Click Universal PC Installer (Path A GSI & Path B ADB Kiosk)
├── android_app/          # Kotlin Camera2 + OpenCV AMOLED Edge-Capture APK
├── pc_pipeline/          # RTS pose solver, ArUco 3D reconstructor, FreeCAD builder, SLM CLI
├── experiment_logs/      # lab_notebook.csv, raw_sessions/, and TC-00..TC-06 benchmarks/
└── paper/                # IEEE/ASME LaTeX manuscript, figures, and reproducibility checklist
```

---

## Open-Source License Compliance

- **Clean Separation:** Distribute only clean AOSP-compiled GSI system images (no proprietary OEM vendor blobs or GApps), publish any modified Linux kernel patches under GPLv2, invoke FreeCAD externally via `freecadcmd` (LGPLv2+), and bundle Apache 2.0 SLM weights (Qwen 2.5 Coder).
