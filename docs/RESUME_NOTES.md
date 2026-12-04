# MicroCAD (EdgeCAD-AOSP v2.0) — Resume & Future Steps Notes

**Repository:** https://github.com/Devasish261192/microcad  
**Last Active Date:** 2026-12-04  
**Status at Pause:** Day 3 in progress (`usb_studio_gui.py`, `planar_metrology.py`, `EdgeCADCapture.apk`, `cad_builder.py`, `rts_pose_solver.py`, and `reconstruct_3d.py` all built and verified).

---

## How to Resume Later (Fresh Clone)
1. Clone the repository and create the Python 3.12 virtual environment:
   ```powershell
   git clone https://github.com/Devasish261192/microcad.git d:\microcad
   cd d:\microcad
   python -m venv .venv
   .\.venv\Scripts\pip.exe install numpy scipy opencv-contrib-python matplotlib pillow
   ```
2. Follow [docs/DEBUGGER_RUNBOOK.md](docs/DEBUGGER_RUNBOOK.md) to reconnect your Galaxy M31s (`SM-M317F`), launch `usb_studio_gui.py`, and run `adb_bridge.py`.

---

## Future Steps to Complete (In Priority Order)
1. **Close Day 3 Metrology (`TC-04`):**
   - Tighten single-view `solvePnP` accuracy (`115.3 mm` vs. `95.0 mm` true steel glass height) down to **`MAE ≤ 1.5 mm`** by combining the **ArUco 2×2 board + 12 cm square** or 2-view triangulation (`reconstruct_3d.py`).
2. **Run Core Hardware Benchmarks (`TC-00`–`TC-03`):**
   - `TC-00`: 30-min stock uncooled thermal/CPU baseline (`adb_bridge.py --telemetry --duration 1800`).
   - `TC-01`: Mode C (AMOLED `#000000` + Peltier cooler) 30-min ablation (`≥98%` clock, `≥28 FPS`).
   - `TC-02`: 3D Hard-Iron magnetometer drift (`<1.0°/min` with cooler attached).
   - `TC-03`: Camera-IMU timestamp sync jitter (`<2.0 ms` across 500 keyframes).
3. **Local SLM Benchmark (`TC-05`):**
   - Install `llama-cpp-python`, download **Qwen 2.5 Coder (1.5B/3B GGUF)**, and run `benchmark_tc05.py --model <path.gguf>` (`≥96%` JSON, `≥92%` FreeCAD rebuilds).
4. **OS Provisioning & Cross-Device (`TC-06`):**
   - Run `install_edgecad.py --mode path-b` live, and optionally unlock M31s bootloader for Path A Treble GSI (`arm64_bgN`).
   - Benchmark a secondary non-Samsung Android phone (`<10 min` setup, `<0.4 mm` MAE variance).
5. **Phase 4 — Paper & Commercial Launch:**
   - Add `generate_paper_figures.py` + `paper/main.tex` (IEEE/ASME), upload arXiv preprint + Zenodo DOI.
   - Execute the staged launch ladder: **\$25** Phase-1 APK (Wi-Fi fleet) → **+\$25** Phase-2 → **+\$25** Final Phase (**\$50** after 100 users).
