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

from pc_pipeline.wifi_quad_viewer import build_quad_view, recv_exact
from provisioner.adb_bridge import find_adb, run_adb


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
        self.latest_meta: dict = {}
        self.frame_lock = threading.Lock()
        self.ctrl_conn: socket.socket | None = None
        self.ctrl_lock = threading.Lock()
        self.snap_idx = 0

        self._setup_adb_reverse()
        self._build_ui()
        threading.Thread(target=self._video_server_loop, daemon=True).start()
        threading.Thread(target=self._control_server_loop, daemon=True).start()
        self.root.after(30, self._refresh_ui)

    def _setup_adb_reverse(self) -> None:
        """Establish USB ADB reverse tunnels for video (5005) and control (5006)."""
        try:
            adb = find_adb()
            run_adb(adb, ["reverse", f"tcp:{self.video_port}", f"tcp:{self.video_port}"])
            run_adb(adb, ["reverse", f"tcp:{self.ctrl_port}", f"tcp:{self.ctrl_port}"])
            self.adb_status = "USB ADB Tunnels Ready (5005, 5006)"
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
        tk.Label(ctrl, text="Manual Focus Distance (Diopters)", bg="#1B1B1B", fg="white").pack(anchor="w", pady=(4, 0))
        self.focus_var = tk.DoubleVar(value=0.0)
        tk.Scale(ctrl, from_=0.0, to=10.0, resolution=0.2, orient=tk.HORIZONTAL, variable=self.focus_var, bg="#1B1B1B", fg="white", highlightthickness=0, command=lambda _: self._send_camera()).pack(fill=tk.X, pady=(0, 12))

        ttk.Separator(ctrl, orient="horizontal").pack(fill=tk.X, pady=6)
        tk.Label(ctrl, text="SCAN & CAPTURE", bg="#1B1B1B", fg="#00E5FF", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(4, 6))

        for label, act in [
            ("Start Scan", "start_scan"),
            ("Trigger Keyframe", "keyframe"),
            ("Stop Scan", "stop_scan"),
            ("Calibrate Mag (Toggle)", "cal_mag"),
        ]:
            tk.Button(ctrl, text=label, bg="#2A2A2A", fg="white", command=lambda a=act: self._send_action(a)).pack(fill=tk.X, pady=3)

        tk.Button(ctrl, text="Save Quad Snapshot", bg="#005F73", fg="white", command=self._save_snapshot).pack(fill=tk.X, pady=(10, 6))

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
                    edge_img = cv2.imdecode(np.frombuffer(edge_bytes, np.uint8), cv2.IMREAD_COLOR)
                    if rgb_raw is None or edge_img is None:
                        continue

                    rgb_portrait = cv2.rotate(rgb_raw, cv2.ROTATE_90_CLOCKWISE)
                    quad = build_quad_view(rgb_portrait, edge_img, meta, cell_size=(300, 400))
                    with self.frame_lock:
                        self.latest_quad = quad
                        self.latest_meta = meta
            except (EOFError, TimeoutError, OSError):
                pass
            finally:
                conn.close()
        srv.close()

    def _refresh_ui(self) -> None:
        if not self.running:
            return
        with self.frame_lock:
            quad = self.latest_quad
            meta = self.latest_meta
        if quad is not None:
            rgb = cv2.cvtColor(quad, cv2.COLOR_BGR2RGB)
            tk_img = ImageTk.PhotoImage(Image.fromarray(rgb))
            self.video_label.configure(image=tk_img, text="")
            self.video_label.image = tk_img
            self.telem_var.set(
                f"FPS: {meta.get('fps', 0.0):.1f} | Lux: {meta.get('lux', 0.0):.0f}\n"
                f"A: ({meta.get('ax', 0.0):.1f}, {meta.get('ay', 0.0):.1f}, {meta.get('az', 0.0):.1f})"
            )
        self.root.after(30, self._refresh_ui)

    def close(self) -> None:
        self.running = False
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    app = UsbStudioApp(root)
    root.protocol("WM_DELETE_WINDOW", app.close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
