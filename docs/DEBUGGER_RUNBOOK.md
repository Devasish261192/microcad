# MicroCAD (EdgeCAD-AOSP v2.0) — Debugger & Quick-Start Runbook

Use this step-by-step runbook whenever starting a new session, reconnecting your phone, or debugging connection/stream issues.

---

## 1. Connect the Android Device (USB or Wireless ADB)

### Option A: USB Connection (Recommended for Heavy Scans)
1. Enable **Developer Options → USB Debugging** on the phone.
2. On Samsung devices (`*#0808#`), ensure **USB = `AP`** and **USB Settings = `MTP + ADB`**.
3. Plug in a data-capable USB-C cable and accept **"Allow USB debugging?"** on the phone.
4. Verify in PowerShell:
   ```powershell
   adb devices -l
   ```
   - **If `VID_0000&PID_0002` / `Device Descriptor Request Failed`:** Swap the USB port/cable, unplug, toggle USB Debugging OFF/ON, and replug.

### Option B: Wireless ADB (No Cable)
1. Ensure PC and phone are on the **same Wi-Fi** (avoid `Public` firewall blocks or use `adb reverse`).
2. If pairing for the first time on Windows (fixes `error: unknown host service`):
   ```powershell
   $env:ADB_MDNS_OPENSCREEN = "0"
   adb kill-server
   adb start-server
   adb pair 192.168.31.37:<PAIRING_PORT> <6_DIGIT_CODE>
   ```
3. Connect using the main **IP & Port** shown under **Wireless debugging**:
   ```powershell
   adb connect 192.168.31.37:<MAIN_PORT>
   adb devices -l
   ```
   - **If `device offline`:** Wake the phone screen, confirm Wireless Debugging is ON, then run `adb disconnect` and `adb connect 192.168.31.37:<NEW_PORT>`.
   - **If `more than one device/emulator`:** Pass `-s <SERIAL>` (or `--serial <SERIAL>` to Python scripts).

---

## 2. Check Device Hardware, Sensors, Thermal & Audio Stats

Activate the Python 3.12 virtual environment first (or prefix with `.\.venv\Scripts\python.exe`):
```powershell
.\.venv\Scripts\Activate.ps1
```

- **Full Hardware & Treble Probe (`device_profile.json`):**
  ```powershell
  python -m provisioner.adb_bridge --probe
  ```
- **Live Sensor Readings (IMU, Mag, Light, Proximity):**
  ```powershell
  python -m provisioner.adb_bridge --sensors-live
  ```
- **Live CPU Clocks & SoC Thermal Telemetry (Appends to CSV):**
  ```powershell
  python -m provisioner.adb_bridge --telemetry --duration 10 --out experiment_logs/benchmarks/TC00_check.csv --append
  ```
- **Check Connected Audio Devices on Phone:**
  ```powershell
  adb shell "dumpsys audio | grep -A 15 -i 'Devices:'"
  ```
- **Check Bootloader & Knox Lock Status:**
  ```powershell
  adb shell getprop ro.boot.flash.locked
  adb shell getprop ro.boot.verifiedbootstate
  adb shell getprop ro.boot.warranty_bit
  ```

---

## 3. Launch EdgeCADCapture & USB Studio Desktop GUI

1. **Start the Desktop GUI** (automatically sets `adb reverse tcp:5005` & `tcp:5006`):
   ```powershell
   python -m pc_pipeline.usb_studio_gui
   ```
2. **Launch App on Phone with Auto-Stream** (if not already streaming):
   ```powershell
   adb shell input keyevent KEYCODE_WAKEUP
   adb shell am start -n com.microcad.edgecapture/.MainActivity --ez autostream true
   ```
3. **In the GUI:**
   - **Camera Controls:** Adjust `Exposure (EV)`, `Edge Contrast`, `Auto Focus` / `Manual Focus (Diopters)`, `Flash / Torch ON`, `Sensor Crop Zoom (1.0x–4.0x)`, and `Phone Camera Sensor (0:Main, 1:Front, 2:Wide, 3:Front2)`.
   - **Focus Tuning:** Click **Auto Focus Sweep (MTF)** to lock the sharpest diopter.
   - **Metrology:** Set **Printed Square (mm)** (e.g. `120.0`), then click **Measure Height (11cm)** or **Measure Flat Length (11cm)**.
   - **Dual Camera:** Check **`2nd CamIdx`** ON (e.g. `3` for Windows Virtual Camera / Webcam).

---

## 4. Pull Scans & Run 3D CAD + SLM Pipeline

1. **Pull Recorded Sessions from Phone:**
   ```powershell
   python -m provisioner.adb_bridge --pull /sdcard/Android/data/com.microcad.edgecapture/files/sessions experiment_logs/raw_sessions
   ```
2. **Solve RTS Pose Trajectory (`poses.json`):**
   ```powershell
   python -m pc_pipeline.rts_pose_solver experiment_logs/raw_sessions/sessions/<SESSION_DIR>
   ```
3. **Reconstruct 3D Metric CAD (`.FCStd`, `.OBJ`, `.DXF` via FreeCAD):**
   ```powershell
   python -m pc_pipeline.reconstruct_3d experiment_logs/raw_sessions/sessions/<SESSION_DIR> --shape cylinder --marker-mm 40.0 --build-cad
   ```
4. **Edit Parametric CAD via Terminal SLM (`TC-05`):**
   ```powershell
   python -m pc_pipeline.slm_cad_cli pc_pipeline/sample_geometry_state.json --prompt "set base_plate height to 8" --mock --out-dir out_cad
   ```
