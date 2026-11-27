# MicroCAD Future Improvements & Post-Payment Provisioning Roadmap

## 1. Post-Payment Flashing & Provisioning From APK (Feasibility & Architecture)

### Technical Constraint (Android Verified Boot)
- A standard user-space Android APK **cannot** flash `system.img` / `super` partitions on an unrooted stock phone while Android is running—Android's SELinux and Verified Boot block direct block-device writes.

### Achievable Post-Payment APK Workflows
1. **License-Gated Bundle (Razorpay / Gumroad):**
   - APK + PC Companion verify a one-time license key post-payment.
2. **PC-Less Path B (Zero-Flash Kiosk) via Wireless Debugging / Shizuku (Android 11+):**
   - After payment, the APK can pair with local **Wireless Debugging** (or Shizuku) on-device to execute `pm uninstall --user 0` bloat-freezing and Kiosk setup **without needing a PC**.
3. **Guided Path A (Treble GSI) Handoff:**
   - The APK runs Treble/ABI/Dynamic-Partition preflight checks, downloads & verifies the `edgecad_aosp_gsi.img` SHA-256 hash post-payment, and guides the user into `fastbootd` for the PC `install_edgecad.py` flasher (or a secondary phone via USB-OTG `fastboot`).

## 2. Planned Core Improvements (Next Sessions)
- **Full `TC-00`–`TC-06` Benchmark Sweep:** Run 30-min uncooled (`TC-00`) and Peltier-cooled (`TC-01`) tests, Hard-Iron yaw drift (`TC-02`), LED sync jitter (`TC-03`), 8-part caliper MAE (`TC-04`), and Qwen 2.5 Coder GGUF (`TC-05`).
- **Phase 4 Deliverables:** `generate_paper_figures.py` + `paper/main.tex` (IEEE/ASME manuscript) + clean-PC `v1.0` installer.
- **Wireless LAN Routing:** Re-enable direct LAN Wi-Fi streaming (`192.168.x.x:5005/5006`) once core metrology benchmarks are complete.

## 3. Phase-1 Launch Model ($25 Multi-Device Wi-Fi Fleet)
- **Entry Offer ($25 One-Time):** User purchases and downloads the standalone `EdgeCADCapture.apk` + PC Studio companion (prior to full GSI OS bundle launch).
- **One-Time Wi-Fi Tunnel Registration:** On first setup, the host PC registers the local Wi-Fi network (Private profile + port `5005`/`5006` tunnel/listener).
- **Unlimited Local Devices on Same Wi-Fi AP:** Once registered, the APK can be installed on **as many Android 8.0+ phones as desired** sharing that same Wi-Fi access point, feeding multi-angle streams/scans into the PC Studio pipeline.
