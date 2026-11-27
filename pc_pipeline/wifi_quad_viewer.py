"""Wireless LAN 4-quadrant live viewer: R, G, B channels + Phone AMOLED Edge View."""

from __future__ import annotations

import argparse
import json
import socket
import struct
import sys
from pathlib import Path

import cv2
import numpy as np


def recv_exact(conn: socket.socket, n: int) -> bytes:
    """Read exactly n bytes from a TCP socket, or raise EOFError."""
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("Client disconnected")
        buf.extend(chunk)
    return bytes(buf)


def build_quad_view(
    rgb_bgr: np.ndarray, edge_bgr: np.ndarray, meta: dict, cell_size: tuple[int, int] = (360, 480)
) -> np.ndarray:
    """Compose 2x2 quad: [R | G] on top, [B | Phone Edge View] on bottom."""
    w, h = cell_size
    rgb_res = cv2.resize(rgb_bgr, (w, h))
    edge_res = cv2.resize(edge_bgr, (w, h))

    b_ch, g_ch, r_ch = cv2.split(rgb_res)
    zeros = np.zeros_like(b_ch)

    q_red = cv2.merge([zeros, zeros, r_ch])
    q_green = cv2.merge([zeros, g_ch, zeros])
    q_blue = cv2.merge([b_ch, zeros, zeros])
    q_edge = edge_res.copy()

    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(q_red, "1. R (RED)", (12, 26), font, 0.7, (255, 255, 255), 2)
    cv2.putText(q_green, "2. G (GREEN)", (12, 26), font, 0.7, (255, 255, 255), 2)
    cv2.putText(q_blue, "3. B (BLUE)", (12, 26), font, 0.7, (255, 255, 255), 2)
    cv2.putText(q_edge, "4. PHONE VIEW (EDGES)", (12, 26), font, 0.65, (0, 255, 255), 2)

    fps = meta.get("fps", 0.0)
    lux = meta.get("lux", 0.0)
    ax, ay, az = meta.get("ax", 0.0), meta.get("ay", 0.0), meta.get("az", 0.0)
    cv2.putText(
        q_edge,
        f"FPS:{fps:.1f} Lux:{lux:.0f} A:({ax:.1f},{ay:.1f},{az:.1f})",
        (10, h - 14),
        font,
        0.45,
        (200, 200, 200),
        1,
    )

    top = np.hstack([q_red, q_green])
    bottom = np.hstack([q_blue, q_edge])
    return np.vstack([top, bottom])


def run_server(host: str = "0.0.0.0", port: int = 5005) -> int:
    """Listen for incoming phone stream and display the 4-quadrant popup window."""
    win_name = "MicroCAD Wireless Quad-View [R | G | B | Phone View] (Q to quit, S to save)"
    cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)

    # Show waiting splash immediately so popup appears right away
    waiting = np.zeros((480, 720, 3), dtype=np.uint8)
    cv2.putText(
        waiting,
        f"Listening on port {port}... Tap 'WiFi' on phone",
        (45, 240),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.75,
        (255, 255, 255),
        2,
    )
    cv2.imshow(win_name, waiting)
    cv2.waitKey(1)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    srv.settimeout(0.2)
    print(f"Listening on {host}:{port} ...")

    snap_idx = 0
    try:
        while True:
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue

            print(f"Phone connected from {addr[0]}:{addr[1]}")
            conn.settimeout(5.0)
            try:
                while True:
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

                    # Rotate landscape camera JPEG 90 deg CW to match portrait phone view
                    rgb_portrait = cv2.rotate(rgb_raw, cv2.ROTATE_90_CLOCKWISE)
                    quad = build_quad_view(rgb_portrait, edge_img, meta)
                    cv2.imshow(win_name, quad)

                    k = cv2.waitKey(1) & 0xFF
                    if k in (ord("q"), 27):
                        return 0
                    if k == ord("s"):
                        snap_idx += 1
                        out = Path("out_cad") / f"quad_snap_{snap_idx:03d}.png"
                        out.parent.mkdir(parents=True, exist_ok=True)
                        cv2.imwrite(str(out), quad)
                        print(f"Saved snapshot -> {out}")
            except (EOFError, TimeoutError, OSError) as exc:
                print(f"Stream ended ({exc}), waiting for reconnect...")
            finally:
                conn.close()
    finally:
        srv.close()
        cv2.destroyAllWindows()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="MicroCAD Wireless 4-Quadrant Live Viewer")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5005)
    args = parser.parse_args()
    return run_server(args.host, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
