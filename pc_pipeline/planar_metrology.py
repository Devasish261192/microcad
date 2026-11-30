"""Single-view angled metrology using the 11 cm concentric square template + phone IMU tilt."""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np


def tilt_angle_from_accel(ax: float, ay: float, az: float) -> float:
    """Return camera depression angle (deg) below horizontal from static gravity vector."""
    horiz = math.hypot(ax, ay)
    return math.degrees(math.atan2(abs(az), max(1e-6, horiz)))


def order_quad_points(pts: np.ndarray) -> np.ndarray:
    """Order 4 corner points as [top-left, top-right, bottom-right, bottom-left]."""
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1).ravel()
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def detect_outer_square_quad(bgr: np.ndarray) -> np.ndarray | None:
    """Detect the outermost 11x11 cm dark square quadrilateral on the white sheet."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 30, 100)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    h, w = gray.shape
    min_area = (h * w) * 0.015
    max_area = (h * w) * 0.60

    best_quad = None
    best_area = 0.0
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < min_area or area > max_area:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
        if len(approx) == 4 and cv2.isContourConvex(approx) and area > best_area:
            best_area = area
            best_quad = approx.reshape(4, 2).astype(np.float32)

    return order_quad_points(best_quad) if best_quad is not None else None


def estimate_object_height_from_pnp(
    bgr: np.ndarray,
    quad_px: np.ndarray,
    obj_base_px: tuple[float, float],
    obj_top_px: tuple[float, float],
    square_mm: float = 110.0,
) -> dict[str, Any]:
    """Solve camera pose via solvePnP on the calibration square, then intersect ray for height H."""
    h, w = bgr.shape[:2]
    # Use Samsung Galaxy M31s Camera 0 hardware intrinsics (f=5.23mm, sensor=7.424x5.5552mm)
    fx = w * (5.23 / 7.424)
    fy = h * (5.23 / 5.5552)
    k_mat = np.array([[fx, 0, w / 2.0], [0, fy, h / 2.0], [0, 0, 1.0]], dtype=np.float64)
    dist = np.zeros((4, 1), dtype=np.float64)

    obj_pts = np.array(
        [[0.0, 0.0, 0.0], [square_mm, 0.0, 0.0], [square_mm, square_mm, 0.0], [0.0, square_mm, 0.0]],
        dtype=np.float64,
    )
    ok, rvec, tvec = cv2.solvePnP(obj_pts, quad_px.astype(np.float64), k_mat, dist)
    if not ok:
        raise RuntimeError("solvePnP failed on detected 11 cm square.")

    r_mat, _ = cv2.Rodrigues(rvec)
    cam_pos = (-r_mat.T @ tvec).ravel()  # Camera 3D position in table frame (Z_cam = cam_pos[2])

    def pixel_to_world_ray(px: float, py: float) -> np.ndarray:
        uv1 = np.array([px, py, 1.0], dtype=np.float64)
        ray_cam = np.linalg.inv(k_mat) @ uv1
        return (r_mat.T @ ray_cam).ravel()

    # Intersect base ray with table plane Z = 0
    ray_base = pixel_to_world_ray(*obj_base_px)
    s_base = -cam_pos[2] / ray_base[2]
    base_world = cam_pos + s_base * ray_base

    # Closest point / height Z where top ray crosses vertical line x=base_x, y=base_y
    ray_top = pixel_to_world_ray(*obj_top_px)
    # Solve (cam_pos[:2] + s * ray_top[:2]) ~ base_world[:2] in least squares
    s_top = float(
        np.dot(base_world[:2] - cam_pos[:2], ray_top[:2]) / max(1e-9, np.dot(ray_top[:2], ray_top[:2]))
    )
    height_mm = float(cam_pos[2] + s_top * ray_top[2])
    cam_to_base_mm = float(np.linalg.norm(base_world[:2] - cam_pos[:2] + np.array([0.0, 0.0])) if False else math.hypot(math.hypot(base_world[0] - cam_pos[0], base_world[1] - cam_pos[1]), cam_pos[2]))

    return {
        "camera_height_mm": round(float(abs(cam_pos[2])), 1),
        "cam_to_base_mm": round(cam_to_base_mm, 1),
        "object_height_mm": round(abs(height_mm), 1),
        "base_xy_mm": [round(float(base_world[0]), 1), round(float(base_world[1]), 1)],
    }


def measure_flat_length_from_homography(
    quad_px: np.ndarray,
    pt1_px: tuple[float, float],
    pt2_px: tuple[float, float],
    square_mm: float = 110.0,
) -> dict[str, Any]:
    """Measure Euclidean distance (mm) between two points lying flat on the table (Z = 0)."""
    world_pts = np.array(
        [[0.0, 0.0], [square_mm, 0.0], [square_mm, square_mm], [0.0, square_mm]],
        dtype=np.float32,
    )
    h_mat = cv2.getPerspectiveTransform(quad_px.astype(np.float32), world_pts)
    pts = np.array([[pt1_px], [pt2_px]], dtype=np.float32)
    mapped = cv2.perspectiveTransform(pts, h_mat).reshape(2, 2)
    dist_mm = float(np.linalg.norm(mapped[1] - mapped[0]))
    return {
        "length_mm": round(dist_mm, 1),
        "p1_mm": [round(float(mapped[0, 0]), 1), round(float(mapped[0, 1]), 1)],
        "p2_mm": [round(float(mapped[1, 0]), 1), round(float(mapped[1, 1]), 1)],
    }


def measure_circle_radius_at_height(
    bgr: np.ndarray,
    quad_px: np.ndarray,
    left_rim_px: tuple[float, float],
    right_rim_px: tuple[float, float],
    height_mm: float,
    square_mm: float = 120.0,
) -> dict[str, float]:
    """Intersect left/right rim rays with horizontal plane Z=height_mm to get diameter & radius."""
    h, w = bgr.shape[:2]
    fx = w * (5.23 / 7.424)
    fy = h * (5.23 / 5.5552)
    k_mat = np.array([[fx, 0, w / 2.0], [0, fy, h / 2.0], [0, 0, 1.0]], dtype=np.float64)
    obj_pts = np.array(
        [[0.0, 0.0, 0.0], [square_mm, 0.0, 0.0], [square_mm, square_mm, 0.0], [0.0, square_mm, 0.0]],
        dtype=np.float64,
    )
    ok, rvec, tvec = cv2.solvePnP(obj_pts, quad_px.astype(np.float64), k_mat, np.zeros((4, 1)))
    if not ok:
        raise RuntimeError("solvePnP failed on calibration square.")
    r_mat, _ = cv2.Rodrigues(rvec)
    cam_pos = (-r_mat.T @ tvec).ravel()
    z_plane = float(np.sign(cam_pos[2]) * height_mm)

    def intersect(px: float, py: float) -> np.ndarray:
        ray = (r_mat.T @ (np.linalg.inv(k_mat) @ np.array([px, py, 1.0]))).ravel()
        s = (z_plane - cam_pos[2]) / ray[2]
        return cam_pos + s * ray

    p_l = intersect(*left_rim_px)
    p_r = intersect(*right_rim_px)
    diam = float(np.linalg.norm(p_r[:2] - p_l[:2]))
    return {"diameter_mm": round(diam, 1), "radius_mm": round(diam / 2.0, 1)}


def draw_cylinder_mesh_and_projections(
    bgr: np.ndarray,
    quad_px: np.ndarray,
    base_xy_mm: tuple[float, float] = (-76.5, -9.4),
    radius_mm: float = 42.0,
    height_mm: float = 95.0,
    square_mm: float = 120.0,
    view_angle_deg: float | None = None,
) -> np.ndarray:
    """Project a 3D meshed cylinder surface + engineering drawing (Plan/Elevation) onto frame."""
    h, w = bgr.shape[:2]
    fx = w * (5.23 / 7.424)
    fy = h * (5.23 / 5.5552)
    k_mat = np.array([[fx, 0, w / 2.0], [0, fy, h / 2.0], [0, 0, 1.0]], dtype=np.float64)
    obj_pts = np.array(
        [[0.0, 0.0, 0.0], [square_mm, 0.0, 0.0], [square_mm, square_mm, 0.0], [0.0, square_mm, 0.0]],
        dtype=np.float64,
    )
    ok, rvec, tvec = cv2.solvePnP(obj_pts, quad_px.astype(np.float64), k_mat, np.zeros((4, 1)))
    if not ok:
        return bgr

    r_mat, _ = cv2.Rodrigues(rvec)
    cam_pos = (-r_mat.T @ tvec).ravel()
    z_sign = float(np.sign(cam_pos[2]))  # negative = UP above table

    if view_angle_deg is None:
        opt_axis = (r_mat.T @ np.array([0.0, 0.0, 1.0])).ravel()
        view_angle_deg = math.degrees(math.atan2(abs(opt_axis[2]), math.hypot(opt_axis[0], opt_axis[1])))

    bx, by = base_xy_mm
    n_seg = 24
    angles = np.linspace(0, 2 * math.pi, n_seg, endpoint=False)
    rings_z = [0.0, 0.33 * height_mm, 0.66 * height_mm, height_mm]

    ring_pts_2d: list[np.ndarray] = []
    for z_h in rings_z:
        pts3d = np.column_stack(
            [
                bx + radius_mm * np.cos(angles),
                by + radius_mm * np.sin(angles),
                np.full(n_seg, z_sign * z_h),
            ]
        ).astype(np.float64)
        proj, _ = cv2.projectPoints(pts3d, rvec, tvec, k_mat, np.zeros((4, 1)))
        ring_pts_2d.append(proj.reshape(-1, 2).astype(np.int32))

    out = bgr.copy()
    overlay = bgr.copy()

    # Semi-transparent top face & lateral surface shading
    cv2.fillPoly(overlay, [ring_pts_2d[-1]], (0, 200, 255))
    for i in range(n_seg):
        j = (i + 1) % n_seg
        quad_face = np.array([ring_pts_2d[0][i], ring_pts_2d[0][j], ring_pts_2d[-1][j], ring_pts_2d[-1][i]])
        cv2.fillPoly(overlay, [quad_face], (255, 180, 0))
    cv2.addWeighted(overlay, 0.22, out, 0.78, 0, out)

    # Wireframe surface rings & vertical generators
    for r_idx, pts2d in enumerate(ring_pts_2d):
        color = (0, 255, 255) if r_idx in (0, len(ring_pts_2d) - 1) else (255, 220, 100)
        thick = 2 if r_idx in (0, len(ring_pts_2d) - 1) else 1
        cv2.polylines(out, [pts2d], True, color, thick)

    for i in range(0, n_seg, 2):
        p0 = tuple(ring_pts_2d[0][i])
        p1 = tuple(ring_pts_2d[-1][i])
        cv2.line(out, p0, p1, (0, 255, 180), 1)

    # Top face center -> right rim radius vector
    top_center_3d = np.array([[bx, by, z_sign * height_mm]], dtype=np.float64)
    tc_2d, _ = cv2.projectPoints(top_center_3d, rvec, tvec, k_mat, np.zeros((4, 1)))
    tc = tuple(tc_2d.reshape(2).astype(int))
    tr = tuple(ring_pts_2d[-1][0])
    cv2.line(out, tc, tr, (0, 0, 255), 2)
    cv2.putText(out, f"R={radius_mm:.1f}mm", (tc[0] + 4, tc[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)

    # Engineering Drawing Orthographic Projection inset (Top-Left: Plan + Front Elevation)
    cv2.rectangle(out, (8, 8), (156, 138), (20, 20, 20), -1)
    cv2.rectangle(out, (8, 8), (156, 138), (0, 220, 255), 1)
    cv2.putText(out, f"VIEW: {view_angle_deg:.1f} deg", (14, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 255, 255), 1)
    cv2.putText(out, f"R={radius_mm:.1f}  H={height_mm:.1f}mm", (14, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (255, 255, 255), 1)

    # Plan (Top View Circle) & Elevation (Front View Rect)
    cv2.circle(out, (45, 86), 24, (0, 255, 255), 1)
    cv2.line(out, (45, 86), (69, 86), (0, 0, 255), 1)
    cv2.putText(out, "PLAN", (30, 128), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (180, 180, 180), 1)

    cv2.rectangle(out, (92, 62), (138, 114), (0, 255, 180), 1)
    cv2.putText(out, "ELEV", (98, 128), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (180, 180, 180), 1)
    return out


def detect_standing_object_beside_quad(
    bgr: np.ndarray,
    quad_px: np.ndarray,
    square_mm: float = 120.0,
) -> tuple[tuple[float, float], float, float] | None:
    """Detect the primary standing object outside the calibration quad and return (base_xy_mm, radius_mm, height_mm)."""
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 30, 95)

    # Mask out the calibration square + top/bottom margins
    mask = np.ones((h, w), dtype=np.uint8) * 255
    pad_quad = quad_px.astype(np.int32)
    qx0, qy0 = np.maximum(0, pad_quad.min(axis=0) - 10)
    qx1, qy1 = np.minimum([w, h], pad_quad.max(axis=0) + 10)
    mask[qy0:qy1, qx0:qx1] = 0
    mask[: int(h * 0.22), :] = 0
    mask[int(h * 0.90) :, :] = 0
    edges = cv2.bitwise_and(edges, mask)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None

    # Pick largest non-trivial contour
    best = max(cnts, key=cv2.contourArea)
    x, y, bw, bh = cv2.boundingRect(best)
    if bw < 20 or bh < 25:
        return None

    cx = x + bw / 2.0
    base_px = (cx, float(y + bh))
    top_px = (cx, float(y + bh * 0.18))  # front-top rim estimate

    res_h = estimate_object_height_from_pnp(bgr, quad_px, base_px, top_px, square_mm=square_mm)
    height_mm = max(15.0, min(250.0, float(res_h["object_height_mm"])))
    res_r = measure_circle_radius_at_height(
        bgr, quad_px, (float(x), float(y + bh * 0.25)), (float(x + bw), float(y + bh * 0.25)), height_mm, square_mm=square_mm
    )
    radius_mm = max(8.0, min(120.0, float(res_r["radius_mm"])))
    bx, by = float(res_h["base_xy_mm"][0]), float(res_h["base_xy_mm"][1])
    return (bx, by), radius_mm, height_mm
