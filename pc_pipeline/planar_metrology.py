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
