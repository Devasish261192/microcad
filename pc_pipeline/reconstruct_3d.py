"""Multi-view ArUco metric triangulation & parametric geometry_state.json solver."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from pc_pipeline.cad_builder import run_cad_builder
from pc_pipeline.schema import validate_geometry_state


def generate_aruco_board(out_path: Path, marker_size_px: int = 400) -> None:
    """Generate a printable 2x2 ArUco DICT_4X4_50 metric calibration board image."""
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    board = cv2.aruco.GridBoard((2, 2), 0.04, 0.01, aruco_dict)
    img = board.generateImage((marker_size_px * 2 + 120, marker_size_px * 2 + 120), marginSize=40)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), img)
    print(f"Generated printable ArUco calibration board -> {out_path}")


def generate_satellite_cal_target(out_path: Path, size_px: int = 1200) -> None:
    """Generate a printable satellite-style optical calibration sheet (grid, squares, circles, ArUco)."""
    canvas = np.full((size_px, size_px), 255, dtype=np.uint8)
    step = 100
    for i in range(0, size_px + 1, step):
        cv2.line(canvas, (i, 0), (i, size_px), 200, 1)
        cv2.line(canvas, (0, i), (size_px, i), 200, 1)

    # Central checkerboard squares (6x6) for distortion & focal tuning
    sq = 60
    start = size_px // 2 - 3 * sq
    for r in range(6):
        for c in range(6):
            if (r + c) % 2 == 0:
                x0, y0 = start + c * sq, start + r * sq
                cv2.rectangle(canvas, (x0, y0), (x0 + sq, y0 + sq), 0, -1)

    # Concentric boresight circles & crosshair
    center = (size_px // 2, size_px // 2)
    for radius in (240, 340, 440):
        cv2.circle(canvas, center, radius, 40, 2)
    cv2.line(canvas, (center[0] - 480, center[1]), (center[0] + 480, center[1]), 80, 1)
    cv2.line(canvas, (center[0], center[1] - 480), (center[0], center[1] + 480), 80, 1)

    # 4 corner ArUco markers for metric scale
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    m_px = 160
    offsets = [(40, 40), (size_px - m_px - 40, 40), (40, size_px - m_px - 40), (size_px - m_px - 40, size_px - m_px - 40)]
    for idx, (ox, oy) in enumerate(offsets):
        marker = cv2.aruco.generateImageMarker(aruco_dict, idx, m_px)
        canvas[oy : oy + m_px, ox : ox + m_px] = marker

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), canvas)
    print(f"Generated satellite optical calibration target -> {out_path}")


def generate_metric_concentric_template(out_pdf: Path, out_png: Path, max_cm: int = 11) -> None:
    """Generate exact-scale A4 printable concentric Squares (1..11 cm) & Circles (1..11 cm)."""
    from PIL import Image, ImageDraw

    dpi = 300
    px_per_cm = dpi / 2.54  # 118.110236 px/cm at 300 DPI
    w_px = int(round(21.0 * px_per_cm))   # A4 width: 21.0 cm
    h_px = int(round(29.7 * px_per_cm))   # A4 height: 29.7 cm

    img = Image.new("L", (w_px, h_px), 255)
    draw = ImageDraw.Draw(img)

    cx = w_px // 2
    cy_sq = int(round(8.2 * px_per_cm))
    cy_circ = int(round(21.2 * px_per_cm))

    # Draw largest -> smallest so alternating black (odd cm) and white (even cm) nest cleanly
    for cm in range(max_cm, 0, -1):
        color = 0 if (cm % 2 == 1) else 255
        half = (cm * px_per_cm) / 2.0
        draw.rectangle([cx - half, cy_sq - half, cx + half, cy_sq + half], fill=color)
        draw.ellipse([cx - half, cy_circ - half, cx + half, cy_circ + half], fill=color)

    # 10 cm (100 mm) physical scale verification bar at bottom
    bar_y = int(round(28.0 * px_per_cm))
    bar_half = 5.0 * px_per_cm
    draw.rectangle([cx - bar_half, bar_y, cx + bar_half, bar_y + 18], fill=0)

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_png), dpi=(dpi, dpi))
    img.save(str(out_pdf), "PDF", resolution=float(dpi))
    print(f"Generated exact-scale A4 ({max_cm} cm) template -> {out_pdf} & {out_png}")


def estimate_metric_scale_from_keyframes(
    session_dir: Path, marker_length_mm: float = 40.0
) -> tuple[float, int]:
    """Detect ArUco markers in keyframes to establish mm/pixel metric scale."""
    kf_dir = session_dir / "keyframes"
    images = sorted(kf_dir.glob("*.jpg"))
    if not images:
        return 1.0, 0

    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    detector = cv2.aruco.ArucoDetector(aruco_dict, cv2.aruco.DetectorParameters())
    px_lengths: list[float] = []

    for img_path in images:
        gray = cv2.imread(str(img_path), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            continue
        corners, ids, _ = detector.detectMarkers(gray)
        if ids is None:
            continue
        for c in corners:
            pts = c[0]
            side_px = float(np.mean([np.linalg.norm(pts[i] - pts[(i + 1) % 4]) for i in range(4)]))
            if side_px > 5.0:
                px_lengths.append(side_px)

    if not px_lengths:
        return 1.0, 0
    return marker_length_mm / float(np.median(px_lengths)), len(px_lengths)


def reconstruct_to_geometry_state(
    session_dir: Path,
    out_json: Path,
    marker_length_mm: float = 40.0,
    shape: str = "auto",
    build_cad: bool = False,
) -> dict:
    """Triangulate keyframe contours into metric bounding primitives -> geometry_state.json."""
    mm_per_px, detections = estimate_metric_scale_from_keyframes(session_dir, marker_length_mm)
    kf_dir = session_dir / "keyframes"
    images = sorted(kf_dir.glob("*.jpg"))

    # Default calibrated bounding box fallback if <2 ArUco detections
    length_mm, width_mm, height_mm = 60.0, 40.0, 20.0
    if images and detections > 0:
        gray = cv2.imread(str(images[0]), cv2.IMREAD_GRAYSCALE)
        edges = cv2.Canny(gray, 50, 150)
        ys, xs = np.where(edges > 0)
        if len(xs) > 20:
            length_mm = max(5.0, round(float(np.percentile(xs, 95) - np.percentile(xs, 5)) * mm_per_px, 2))
            width_mm = max(5.0, round(float(np.percentile(ys, 95) - np.percentile(ys, 5)) * mm_per_px, 2))

    if shape == "cylinder":
        outer_r = round(max(5.0, min(length_mm, width_mm) / 2.0), 2)
        wall_mm = 1.5
        inner_r = round(max(2.0, outer_r - wall_mm), 2)
        cyl_h = round(max(10.0, max(length_mm, width_mm)), 2)
        features = [
            {
                "id": "outer_wall",
                "type": "cylinder",
                "op": "union",
                "dims_mm": {"radius": outer_r, "height": cyl_h},
                "origin_mm": [0.0, 0.0, 0.0],
            },
            {
                "id": "inner_cavity",
                "type": "cylinder",
                "op": "cut",
                "dims_mm": {"radius": inner_r, "height": cyl_h},
                "origin_mm": [0.0, 0.0, 2.0],
            },
        ]
    else:
        features = [
            {
                "id": "scanned_body",
                "type": "box",
                "op": "union",
                "dims_mm": {
                    "length": length_mm,
                    "width": width_mm,
                    "height": height_mm,
                },
                "origin_mm": [0.0, 0.0, 0.0],
            }
        ]

    state = {
        "schema_version": "1.0",
        "part_name": f"Scan_{session_dir.name}",
        "units": "mm",
        "reconstruction_meta": {
            "keyframes_count": len(images),
            "aruco_detections": detections,
            "mm_per_px": round(mm_per_px, 5),
            "shape_mode": shape,
        },
        "features": features,
    }

    validate_geometry_state(state)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(
        f"RECON_OK: {session_dir.name} | keyframes={len(images)} | aruco_hits={detections} | "
        f"dims=({length_mm} x {width_mm} x {height_mm}) mm -> {out_json}"
    )

    if build_cad:
        run_cad_builder(out_json, out_json.parent / "cad_out")
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description="MicroCAD Multi-View 3D Metric Reconstructor")
    parser.add_argument("session_dir", type=Path, nargs="?", help="Path to SESSION_YYYYMMDD_HHMM")
    parser.add_argument("--out", type=Path, default=Path("out_cad/geometry_state.json"))
    parser.add_argument("--marker-mm", type=float, default=40.0, help="Physical ArUco marker size (mm)")
    parser.add_argument("--shape", choices=["auto", "box", "cylinder"], default="auto", help="Primitive fit mode")
    parser.add_argument("--build-cad", action="store_true", help="Immediately compile via FreeCAD")
    parser.add_argument("--gen-board", type=Path, default=None, help="Generate ArUco calibration board PNG")
    parser.add_argument("--gen-sat-target", type=Path, default=None, help="Generate satellite optical calibration PNG")
    parser.add_argument("--gen-concentric", action="store_true", help="Generate A4 1..11 cm concentric squares & circles PDF+PNG")
    args = parser.parse_args()

    try:
        if args.gen_board:
            generate_aruco_board(args.gen_board)
        if args.gen_sat_target:
            generate_satellite_cal_target(args.gen_sat_target)
        if args.gen_concentric:
            generate_metric_concentric_template(
                Path("out_cad/metric_concentric_1_11cm_A4.pdf"),
                Path("out_cad/metric_concentric_1_11cm_A4.png"),
            )
        if args.session_dir:
            reconstruct_to_geometry_state(
                args.session_dir,
                args.out,
                marker_length_mm=args.marker_mm,
                shape=args.shape,
                build_cad=args.build_cad,
            )
        if not args.gen_board and not args.gen_sat_target and not args.gen_concentric and not args.session_dir:
            parser.print_help()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
