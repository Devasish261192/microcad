"""USB Desktop Studio GUI: 4-quadrant video stream (R, G, B, Phone Edge View) + live camera controls."""

from __future__ import annotations

import json
import socket
import struct
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import cv2
import numpy as np
from PIL import Image, ImageTk

from pc_pipeline.planar_metrology import (
    detect_outer_square_quad,
    detect_standing_object_beside_quad,
    draw_cylinder_mesh_and_projections,
    estimate_object_height_from_pnp,
    measure_flat_length_from_homography,
    tilt_angle_from_accel,
)
from pc_pipeline.wifi_quad_viewer import build_quad_view, recv_exact
from provisioner.adb_bridge import find_adb, list_devices, run_adb


class UsbStudioApp:
    """Tkinter desktop GUI for USB-tunneled phone video + Camera2 parameter control."""

    def __init__(self, root: tk.Tk, video_port: int = 5005, ctrl_port: int = 5006) -> None:
        self.root = root
        self.root.title("MicroCAD USB Studio — Quad View & Camera2 Controls")
        self.root.configure(bg="#111111")
        self.video_port = video_port
        self.ctrl_port = ctrl_port

        self.running = True
        self.latest_quad: np.ndarray | None = None
        self.latest_rgb: np.ndarray | None = None
        self.latest_meta: dict = {}
        self.frame_lock = threading.Lock()
        self.ctrl_conn: socket.socket | None = None
        self.ctrl_lock = threading.Lock()
        self.snap_idx = 0
        self.cam2_cap: cv2.VideoCapture | None = None
        self.cam2_frame: np.ndarray | None = None
        self.cam2_lock = threading.Lock()
        self.smooth_quad: np.ndarray | None = None
        self.quad_missed = 0
        self.smooth_obj: np.ndarray | None = None  # [bx, by, radius, height]

        self._setup_adb_reverse()
        self._build_ui()
        threading.Thread(target=self._video_server_loop, daemon=True).start()
        threading.Thread(target=self._control_server_loop, daemon=True).start()
        self.root.after(30, self._refresh_ui)

    def _setup_adb_reverse(self) -> None:
        """Establish ADB reverse tunnels for video (5005) and control (5006)."""
        try:
            adb = find_adb()
            ready = [d["serial"] for d in list_devices(adb) if d["state"] == "device"]
            serial = ready[0] if ready else None
            run_adb(adb, ["reverse", f"tcp:{self.video_port}", f"tcp:{self.video_port}"], serial=serial)
            run_adb(adb, ["reverse", f"tcp:{self.ctrl_port}", f"tcp:{self.ctrl_port}"], serial=serial)
            self.adb_status = f"ADB Tunnels Ready ({serial or 'default'}: 5005, 5006)"
        except Exception as exc:
            self.adb_status = f"ADB Tunnel Warning: {exc}"

    def _build_ui(self) -> None:
        main_frame = tk.Frame(self.root, bg="#111111")
        main_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # Left: 4-quadrant video display
        self.video_label = tk.Label(main_frame, bg="#000000", text="Waiting for USB stream...", fg="#888888")
        self.video_label.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Right: Camera2 & Capture Controls
        ctrl = tk.Frame(main_frame, bg="#1B1B1B", width=270, padx=12, pady=12)
        ctrl.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        ctrl.pack_propagate(False)

        tk.Label(ctrl, text="CAMERA2 CONTROLS", bg="#1B1B1B", fg="#00E5FF", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 8))

        self.status_var = tk.StringVar(value=self.adb_status)
        tk.Label(ctrl, textvariable=self.status_var, bg="#1B1B1B", fg="#BBBBBB", wraplength=245, justify="left", font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 10))

        # Exposure EV
        tk.Label(ctrl, text="Exposure Compensation (EV)", bg="#1B1B1B", fg="white").pack(anchor="w")
        self.ev_var = tk.IntVar(value=0)
        tk.Scale(ctrl, from_=-12, to=12, orient=tk.HORIZONTAL, variable=self.ev_var, bg="#1B1B1B", fg="white", highlightthickness=0, command=lambda _: self._send_camera()).pack(fill=tk.X, pady=(0, 8))

        # Edge Contrast Threshold
        tk.Label(ctrl, text="Edge Contrast Threshold", bg="#1B1B1B", fg="white").pack(anchor="w")
        self.edge_var = tk.IntVar(value=20)
        tk.Scale(ctrl, from_=5, to=100, orient=tk.HORIZONTAL, variable=self.edge_var, bg="#1B1B1B", fg="white", highlightthickness=0, command=lambda _: self._send_camera()).pack(fill=tk.X)
        tk.Button(ctrl, text="Reset Auto Lux Edge", bg="#2D2D2D", fg="white", command=self._reset_auto_edge).pack(fill=tk.X, pady=(2, 10))

        # Focus Controls
        self.af_var = tk.BooleanVar(value=True)
        tk.Checkbutton(ctrl, text="Auto Focus (Continuous)", variable=self.af_var, bg="#1B1B1B", fg="white", selectcolor="#333333", command=self._send_camera).pack(anchor="w")
        self.flash_var = tk.BooleanVar(value=False)
        tk.Checkbutton(ctrl, text="Flash / Torch ON", variable=self.flash_var, bg="#1B1B1B", fg="#FFD166", selectcolor="#333333", command=self._send_camera).pack(anchor="w", pady=(2, 2))
        self.reticle_var = tk.BooleanVar(value=True)
        tk.Checkbutton(ctrl, text="Optical Reticle (Grid+Circles)", variable=self.reticle_var, bg="#1B1B1B", fg="#90E0EF", selectcolor="#333333").pack(anchor="w", pady=(0, 2))
        self.mesh_var = tk.BooleanVar(value=True)
        tk.Checkbutton(ctrl, text="Live 3D Cylinder Mesh + Proj", variable=self.mesh_var, bg="#1B1B1B", fg="#00F5D4", selectcolor="#333333").pack(anchor="w", pady=(0, 4))

        tk.Label(ctrl, text="Phone Camera Sensor", bg="#1B1B1B", fg="white").pack(anchor="w")
        cam_row = tk.Frame(ctrl, bg="#1B1B1B")
        cam_row.pack(fill=tk.X, pady=(0, 6))
        for cid, lbl in [("0", "0:Main"), ("1", "1:Front"), ("2", "2:Wide"), ("3", "3:Front2"), ("52", "52:Macro")]:
            tk.Button(
                cam_row,
                text=lbl,
                bg="#2A2A2A",
                fg="white",
                font=("Segoe UI", 7),
                command=lambda c=cid: self._send_json({"cmd": "action", "type": "switch_cam", "camera_id": c}),
            ).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

        tk.Label(ctrl, text="Window Orientation", bg="#1B1B1B", fg="white").pack(anchor="w", pady=(2, 0))
        self.orient_var = tk.StringVar(value="Auto")
        orient_menu = ttk.Combobox(ctrl, textvariable=self.orient_var, values=["Auto", "Landscape (0)", "Portrait (90)", "Landscape (180)", "Portrait (270)"], state="readonly")
        orient_menu.pack(fill=tk.X, pady=(0, 6))

        tk.Label(ctrl, text="Manual Focus Distance (Diopters)", bg="#1B1B1B", fg="white").pack(anchor="w", pady=(4, 0))
        self.focus_var = tk.DoubleVar(value=0.0)
        tk.Scale(ctrl, from_=0.0, to=10.0, resolution=0.2, orient=tk.HORIZONTAL, variable=self.focus_var, bg="#1B1B1B", fg="white", highlightthickness=0, command=lambda _: self._send_camera()).pack(fill=tk.X, pady=(0, 6))

        tk.Label(ctrl, text="Sensor Crop Zoom (1.0x - 4.0x)", bg="#1B1B1B", fg="white").pack(anchor="w")
        self.zoom_var = tk.DoubleVar(value=1.0)
        tk.Scale(ctrl, from_=1.0, to=4.0, resolution=0.5, orient=tk.HORIZONTAL, variable=self.zoom_var, bg="#1B1B1B", fg="white", highlightthickness=0, command=lambda _: self._send_camera()).pack(fill=tk.X, pady=(0, 8))

        ttk.Separator(ctrl, orient="horizontal").pack(fill=tk.X, pady=6)
        tk.Label(ctrl, text="SCAN & CAPTURE", bg="#1B1B1B", fg="#00E5FF", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 6))

        for label, act in [
            ("Start Scan", "start_scan"),
            ("Trigger Keyframe", "keyframe"),
            ("Stop Scan", "stop_scan"),
            ("Calibrate Mag (Toggle)", "cal_mag"),
        ]:
            tk.Button(ctrl, text=label, bg="#2A2A2A", fg="white", command=lambda a=act: self._send_action(a)).pack(fill=tk.X, pady=3)

        sq_row = tk.Frame(ctrl, bg="#1B1B1B")
        sq_row.pack(fill=tk.X, pady=(6, 2))
        tk.Label(sq_row, text="Printed Square (mm):", bg="#1B1B1B", fg="white").pack(side=tk.LEFT)
        self.square_mm_var = tk.DoubleVar(value=110.0)
        tk.Entry(sq_row, textvariable=self.square_mm_var, width=6, bg="#2A2A2A", fg="white").pack(side=tk.RIGHT)

        tk.Button(ctrl, text="Save Quad Snapshot", bg="#005F73", fg="white", command=self._save_snapshot).pack(fill=tk.X, pady=(6, 4))
        tk.Button(ctrl, text="Auto Focus Sweep (MTF)", bg="#3A86FF", fg="white", command=self._start_focus_sweep).pack(fill=tk.X, pady=(0, 4))
        tk.Button(ctrl, text="Measure Height (11cm)", bg="#AE2012", fg="white", command=self._measure_object_height).pack(fill=tk.X, pady=(0, 3))
        tk.Button(ctrl, text="Measure Flat Length (11cm)", bg="#CA6702", fg="white", command=self._measure_flat_length).pack(fill=tk.X, pady=(0, 6))

        ttk.Separator(ctrl, orient="horizontal").pack(fill=tk.X, pady=4)
        cam2_row = tk.Frame(ctrl, bg="#1B1B1B")
        cam2_row.pack(fill=tk.X, pady=2)
        self.cam2_var = tk.BooleanVar(value=False)
        tk.Checkbutton(cam2_row, text="2nd CamIdx:", variable=self.cam2_var, bg="#1B1B1B", fg="#FFD166", selectcolor="#333333", command=self._toggle_cam2).pack(side=tk.LEFT)
        self.cam2_idx_var = tk.IntVar(value=3)
        tk.Spinbox(cam2_row, from_=0, to=6, width=3, textvariable=self.cam2_idx_var, bg="#2A2A2A", fg="white").pack(side=tk.RIGHT)

        self.telem_var = tk.StringVar(value="FPS: -- | Lux: --")
        tk.Label(ctrl, textvariable=self.telem_var, bg="#1B1B1B", fg="#90E0EF", font=("Consolas", 9), justify="left").pack(anchor="w", pady=(8, 0))

    def _reset_auto_edge(self) -> None:
        self._send_json({"cmd": "set_camera", "edge_thresh": -1})

    def _send_camera(self) -> None:
        self._send_json(
            {
                "cmd": "set_camera",
                "exposure_ev": int(self.ev_var.get()),
                "edge_thresh": int(self.edge_var.get()),
                "auto_focus": bool(self.af_var.get()),
                "focus_dist": float(self.focus_var.get()),
                "flash": bool(self.flash_var.get()),
                "zoom": float(self.zoom_var.get()),
            }
        )

    def _send_action(self, action_type: str) -> None:
        self._send_json({"cmd": "action", "type": action_type})

    def _send_json(self, payload: dict) -> None:
        msg = (json.dumps(payload) + "\n").encode("utf-8")
        with self.ctrl_lock:
            if self.ctrl_conn is not None:
                try:
                    self.ctrl_conn.sendall(msg)
                except OSError:
                    self.ctrl_conn = None

    def _start_focus_sweep(self) -> None:
        """Run a live diopter focus sweep in background and lock the sharpest focus."""
        threading.Thread(target=self._focus_sweep_worker, daemon=True).start()

    def _focus_sweep_worker(self) -> None:
        import time

        best_sharp = -1.0
        best_dist = 0.0
        for dist in (1.5, 2.5, 3.5, 4.5, 5.5, 6.5):
            self._send_json(
                {
                    "cmd": "set_camera",
                    "auto_focus": False,
                    "focus_dist": dist,
                    "exposure_ev": int(self.ev_var.get()),
                    "edge_thresh": int(self.edge_var.get()),
                    "flash": bool(self.flash_var.get()),
                }
            )
            time.sleep(0.55)
            with self.frame_lock:
                sharp = float(self.latest_meta.get("sharpness", 0.0))
            if sharp > best_sharp:
                best_sharp = sharp
                best_dist = dist

        self.af_var.set(False)
        self.focus_var.set(best_dist)
        self._send_camera()
        self.status_var.set(f"Best Focus: {best_dist:.1f}D (MTF={best_sharp:.1f})")

    def _save_snapshot(self) -> None:
        with self.frame_lock:
            if self.latest_quad is None:
                return
            img = self.latest_quad.copy()
        self.snap_idx += 1
        out = Path("out_cad") / f"usb_quad_snap_{self.snap_idx:03d}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), img)
        self.status_var.set(f"Saved -> {out}")

    def _control_server_loop(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", self.ctrl_port))
        srv.listen(1)
        srv.settimeout(0.5)
        while self.running:
            try:
                conn, _ = srv.accept()
                with self.ctrl_lock:
                    self.ctrl_conn = conn
                self.status_var.set("Phone Control Connected (USB)")
            except socket.timeout:
                continue
            except OSError:
                break
        srv.close()

    def _video_server_loop(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", self.video_port))
        srv.listen(1)
        srv.settimeout(0.5)
        while self.running:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.settimeout(5.0)
            try:
                while self.running:
                    meta_len = struct.unpack(">I", recv_exact(conn, 4))[0]
                    meta = json.loads(recv_exact(conn, meta_len).decode("utf-8"))
                    rgb_len = struct.unpack(">I", recv_exact(conn, 4))[0]
                    rgb_bytes = recv_exact(conn, rgb_len)
                    edge_len = struct.unpack(">I", recv_exact(conn, 4))[0]
                    edge_bytes = recv_exact(conn, edge_len)

                    rgb_raw = cv2.imdecode(np.frombuffer(rgb_bytes, np.uint8), cv2.IMREAD_COLOR)
                    edge_raw = cv2.imdecode(np.frombuffer(edge_bytes, np.uint8), cv2.IMREAD_COLOR)
                    if rgb_raw is None or edge_raw is None:
                        continue

                    rot_deg = self._resolve_rotation(meta)
                    rgb_disp = self._rotate_bgr(rgb_raw, rot_deg)
                    # edge_raw arrives pre-rotated 90 deg CW from raw sensor
                    edge_disp = self._rotate_bgr(edge_raw, (rot_deg - 90) % 360)
                    cell_size = (400, 300) if rot_deg in (0, 180) else (300, 400)

                    gray_small = cv2.resize(cv2.cvtColor(rgb_disp, cv2.COLOR_BGR2GRAY), (160, 120))
                    meta["sharpness"] = float(cv2.Laplacian(gray_small, cv2.CV_64F).var())
                    if self.reticle_var.get():
                        self._draw_optical_reticle(edge_disp)
                    if self.mesh_var.get():
                        quad_live = detect_outer_square_quad(rgb_disp)
                        if quad_live is not None:
                            self.quad_missed = 0
                            if self.smooth_quad is None or self.smooth_quad.shape != quad_live.shape:
                                self.smooth_quad = quad_live.copy()
                            else:
                                self.smooth_quad = 0.78 * self.smooth_quad + 0.22 * quad_live
                        else:
                            self.quad_missed += 1
                            if self.quad_missed > 12:
                                self.smooth_quad = None

                        if self.smooth_quad is not None:
                            sq_mm = float(self.square_mm_var.get() or 120.0)
                            tilt_live = tilt_angle_from_accel(meta.get("ax", 0.0), meta.get("ay", 0.0), meta.get("az", 9.8))
                            det = detect_standing_object_beside_quad(rgb_disp, self.smooth_quad, square_mm=sq_mm)
                            if det is not None:
                                (bx, by), r_mm, h_mm = det
                                vec = np.array([bx, by, r_mm, h_mm], dtype=np.float64)
                                self.smooth_obj = vec if self.smooth_obj is None else (0.82 * self.smooth_obj + 0.18 * vec)

                            if self.smooth_obj is not None:
                                bx, by, r_mm, h_mm = [float(v) for v in self.smooth_obj]
                                edge_disp = draw_cylinder_mesh_and_projections(
                                    edge_disp,
                                    self.smooth_quad,
                                    base_xy_mm=(bx, by),
                                    radius_mm=r_mm,
                                    height_mm=h_mm,
                                    square_mm=sq_mm,
                                    view_angle_deg=tilt_live,
                                )

                    quad = build_quad_view(rgb_disp, edge_disp, meta, cell_size=cell_size)
                    with self.frame_lock:
                        self.latest_quad = quad
                        self.latest_rgb = rgb_disp
                        self.latest_meta = meta
            except (EOFError, TimeoutError, OSError):
                pass
            finally:
                conn.close()
        srv.close()

    def _resolve_rotation(self, meta: dict) -> int:
        mode = self.orient_var.get()
        if mode == "Landscape (0)":
            return 0
        if mode == "Portrait (90)":
            return 90
        if mode == "Landscape (180)":
            return 180
        if mode == "Portrait (270)":
            return 270
        return int(meta.get("rot_deg", 90)) % 360

    @staticmethod
    def _draw_optical_reticle(img: np.ndarray) -> None:
        """Draw satellite-style boresight crosshair, concentric circles, and calibration grid."""
        h, w = img.shape[:2]
        cx, cy = w // 2, h // 2
        grid_color = (0, 110, 110)
        circle_color = (0, 220, 255)

        step = max(32, min(w, h) // 8)
        for x in range(cx % step, w, step):
            cv2.line(img, (x, 0), (x, h), grid_color, 1)
        for y in range(cy % step, h, step):
            cv2.line(img, (0, y), (w, y), grid_color, 1)

        for frac in (0.12, 0.25, 0.40):
            r = int(min(w, h) * frac)
            cv2.circle(img, (cx, cy), r, circle_color, 1)

        cv2.line(img, (cx - 18, cy), (cx + 18, cy), (0, 255, 0), 1)
        cv2.line(img, (cx, cy - 18), (cx, cy + 18), (0, 255, 0), 1)

    @staticmethod
    def _rotate_bgr(img: np.ndarray, deg: int) -> np.ndarray:
        if deg == 90:
            return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        if deg == 180:
            return cv2.rotate(img, cv2.ROTATE_180)
        if deg == 270:
            return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return img

    def _measure_object_height(self) -> None:
        """Interactive 2-click (Base -> Top Rim) height measurement using 11 cm square + IMU tilt."""
        with self.frame_lock:
            if self.latest_rgb is None:
                self.status_var.set("No frame received yet.")
                return
            frame = self.latest_rgb.copy()
            meta = dict(self.latest_meta)

        quad = detect_outer_square_quad(frame)
        if quad is None:
            self.status_var.set("11 cm square not detected! Adjust lighting/angle.")
            return

        vis = frame.copy()
        cv2.polylines(vis, [quad.astype(np.int32)], True, (0, 255, 0), 2)
        clicks: list[tuple[int, int]] = []
        win = "Click BASE then TOP RIM of object (ESC to cancel)"

        def on_mouse(event: int, x: int, y: int, _flags: int, _param: object) -> None:
            if event == cv2.EVENT_LBUTTONDOWN and len(clicks) < 2:
                clicks.append((x, y))
                cv2.circle(vis, (x, y), 5, (0, 255, 255), -1)
                cv2.imshow(win, vis)

        cv2.imshow(win, vis)
        cv2.setMouseCallback(win, on_mouse)
        while len(clicks) < 2:
            if (cv2.waitKey(30) & 0xFF) == 27:
                cv2.destroyWindow(win)
                return
        cv2.destroyWindow(win)

        sq_mm = float(self.square_mm_var.get() or 110.0)
        res = estimate_object_height_from_pnp(frame, quad, clicks[0], clicks[1], square_mm=sq_mm)
        tilt = tilt_angle_from_accel(meta.get("ax", 0.0), meta.get("ay", 0.0), meta.get("az", 9.8))
        self.status_var.set(
            f"Tilt={tilt:.1f} deg | Cam2Base={res['cam_to_base_mm']}mm | ObjH={res['object_height_mm']} mm"
        )

    def _measure_flat_length(self) -> None:
        """Interactive 2-click flat length (mm) on the table plane (Z=0) using 11 cm homography."""
        with self.frame_lock:
            if self.latest_rgb is None:
                self.status_var.set("No frame received yet.")
                return
            frame = self.latest_rgb.copy()

        quad = detect_outer_square_quad(frame)
        if quad is None:
            self.status_var.set("11 cm square not detected! Adjust lighting/angle.")
            return

        vis = frame.copy()
        cv2.polylines(vis, [quad.astype(np.int32)], True, (0, 255, 0), 2)
        clicks: list[tuple[int, int]] = []
        win = "Click START then END of flat object (ESC to cancel)"

        def on_mouse(event: int, x: int, y: int, _flags: int, _param: object) -> None:
            if event == cv2.EVENT_LBUTTONDOWN and len(clicks) < 2:
                clicks.append((x, y))
                cv2.circle(vis, (x, y), 5, (0, 255, 255), -1)
                cv2.imshow(win, vis)

        cv2.imshow(win, vis)
        cv2.setMouseCallback(win, on_mouse)
        while len(clicks) < 2:
            if (cv2.waitKey(30) & 0xFF) == 27:
                cv2.destroyWindow(win)
                return
        cv2.destroyWindow(win)

        sq_mm = float(self.square_mm_var.get() or 110.0)
        res = measure_flat_length_from_homography(quad, clicks[0], clicks[1], square_mm=sq_mm)
        self.status_var.set(f"Flat Length = {res['length_mm']} mm")

    def _toggle_cam2(self) -> None:
        if self.cam2_var.get():
            idx = int(self.cam2_idx_var.get())
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if not cap.isOpened():
                self.cam2_var.set(False)
                self.status_var.set(f"2nd Cam index {idx} failed to open.")
                return
            self.cam2_cap = cap
            self.status_var.set(f"2nd Cam index {idx} active.")
            threading.Thread(target=self._cam2_loop, daemon=True).start()
        else:
            if self.cam2_cap is not None:
                self.cam2_cap.release()
                self.cam2_cap = None
            with self.cam2_lock:
                self.cam2_frame = None

    def _cam2_loop(self) -> None:
        while self.running and self.cam2_var.get() and self.cam2_cap is not None:
            ok, frame = self.cam2_cap.read()
            if ok and frame is not None:
                with self.cam2_lock:
                    self.cam2_frame = frame

    def _refresh_ui(self) -> None:
        if not self.running:
            return
        with self.frame_lock:
            quad = self.latest_quad
            meta = self.latest_meta
        with self.cam2_lock:
            c2 = self.cam2_frame

        disp = quad
        if disp is not None and c2 is not None:
            h = disp.shape[0]
            c2_res = cv2.resize(c2, (int(c2.shape[1] * (h / c2.shape[0])), h))
            cv2.putText(c2_res, f"2ND CAM (IDX {self.cam2_idx_var.get()})", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            disp = np.hstack([disp, c2_res])
        elif disp is None and c2 is not None:
            disp = c2

        if disp is not None:
            rgb = cv2.cvtColor(disp, cv2.COLOR_BGR2RGB)
            tk_img = ImageTk.PhotoImage(Image.fromarray(rgb))
            self.video_label.configure(image=tk_img, text="")
            self.video_label.image = tk_img
            self.telem_var.set(
                f"FPS: {meta.get('fps', 0.0):.1f} | Lux: {meta.get('lux', 0.0):.0f}\n"
                f"Sharpness (MTF): {meta.get('sharpness', 0.0):.1f}\n"
                f"A: ({meta.get('ax', 0.0):.1f}, {meta.get('ay', 0.0):.1f}, {meta.get('az', 0.0):.1f})"
            )
        self.root.after(30, self._refresh_ui)

    def close(self) -> None:
        self.running = False
        if self.cam2_cap is not None:
            self.cam2_cap.release()
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    app = UsbStudioApp(root)
    root.protocol("WM_DELETE_WINDOW", app.close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
