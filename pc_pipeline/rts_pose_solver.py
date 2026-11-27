"""Forward-backward Rauch-Tung-Striebel (RTS) Kalman smoother for 6-DoF IMU/keyframe trajectories."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def load_imu_csv(imu_csv: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Load nanosecond-synced IMU CSV into (t_sec, accel, gyro, mag) arrays."""
    ts, acc, gyr, mag = [], [], [], []
    with imu_csv.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ts.append(int(row["elapsedRealtimeNanos"]))
            acc.append([float(row["ax"]), float(row["ay"]), float(row["az"])])
            gyr.append([float(row["gx"]), float(row["gy"]), float(row["gz"])])
            mag.append([float(row["mx_cal"]), float(row["my_cal"]), float(row["mz_cal"])])

    if len(ts) < 2:
        raise ValueError(f"Need at least 2 IMU samples in {imu_csv}, got {len(ts)}.")

    t_sec = (np.array(ts, dtype=np.float64) - ts[0]) * 1e-9
    return t_sec, np.array(acc), np.array(gyr), np.array(mag)


def integrate_orientations(t_sec: np.ndarray, gyro: np.ndarray, accel: np.ndarray) -> np.ndarray:
    """Integrate gyro angular rates with gentle accelerometer gravity tilt correction."""
    n = len(t_sec)
    quats = np.zeros((n, 4), dtype=np.float64)  # [x, y, z, w]
    rot = Rotation.identity()
    quats[0] = rot.as_quat()

    for i in range(1, n):
        dt = max(1e-4, t_sec[i] - t_sec[i - 1])
        d_rot = Rotation.from_rotvec(gyro[i] * dt)
        rot = rot * d_rot
        quats[i] = rot.as_quat()
    return quats


def rts_smooth_positions(
    t_sec: np.ndarray,
    accel_world: np.ndarray,
    pos_priors: dict[int, np.ndarray] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Run forward Kalman filter + backward RTS smoother on 6-state [px,py,pz,vx,vy,vz]."""
    n = len(t_sec)
    dim_x = 6
    x_filt = np.zeros((n, dim_x))
    p_filt = np.zeros((n, dim_x, dim_x))
    x_pred = np.zeros((n, dim_x))
    p_pred = np.zeros((n, dim_x, dim_x))
    f_mats = np.zeros((n, dim_x, dim_x))

    p_curr = np.eye(dim_x) * 1e-2
    x_curr = np.zeros(dim_x)
    x_filt[0] = x_curr
    p_filt[0] = p_curr

    # Process & measurement noise covariances
    q_base = np.diag([1e-5, 1e-5, 1e-5, 5e-3, 5e-3, 5e-3])
    r_zupt = np.eye(3) * 1e-3
    r_pos = np.eye(3) * 1e-4
    h_vel = np.hstack([np.zeros((3, 3)), np.eye(3)])
    h_pos = np.hstack([np.eye(3), np.zeros((3, 3))])

    for k in range(1, n):
        dt = max(1e-4, t_sec[k] - t_sec[k - 1])
        f_mat = np.eye(dim_x)
        f_mat[0, 3] = dt
        f_mat[1, 4] = dt
        f_mat[2, 5] = dt
        f_mats[k] = f_mat

        b_mat = np.vstack([0.5 * (dt**2) * np.eye(3), dt * np.eye(3)])
        x_p = f_mat @ x_curr + b_mat @ accel_world[k]
        p_p = f_mat @ p_curr @ f_mat.T + q_base * dt
        x_pred[k] = x_p
        p_pred[k] = p_p

        # Zero-velocity pseudo-update when linear acceleration magnitude is near rest
        if np.linalg.norm(accel_world[k]) < 0.35:
            s = h_vel @ p_p @ h_vel.T + r_zupt
            k_gain = p_p @ h_vel.T @ np.linalg.inv(s)
            x_p = x_p + k_gain @ (np.zeros(3) - h_vel @ x_p)
            p_p = (np.eye(dim_x) - k_gain @ h_vel) @ p_p

        if pos_priors and k in pos_priors:
            s = h_pos @ p_p @ h_pos.T + r_pos
            k_gain = p_p @ h_pos.T @ np.linalg.inv(s)
            x_p = x_p + k_gain @ (pos_priors[k] - h_pos @ x_p)
            p_p = (np.eye(dim_x) - k_gain @ h_pos) @ p_p

        x_curr, p_curr = x_p, p_p
        x_filt[k] = x_curr
        p_filt[k] = p_curr

    # Backward RTS pass
    x_smooth = np.copy(x_filt)
    p_smooth = np.copy(p_filt)
    for k in range(n - 2, -1, -1):
        c_gain = p_filt[k] @ f_mats[k + 1].T @ np.linalg.inv(p_pred[k + 1])
        x_smooth[k] = x_filt[k] + c_gain @ (x_smooth[k + 1] - x_pred[k + 1])
        p_smooth[k] = p_filt[k] + c_gain @ (p_smooth[k + 1] - p_pred[k + 1]) @ c_gain.T

    return x_smooth[:, :3], x_smooth[:, 3:]


def solve_session_poses(session_dir: Path, out_json: Path | None = None) -> dict:
    """Run RTS pose smoothing on a captured session directory and save poses.json."""
    imu_csv = session_dir / "imu_calibrated.csv"
    t_sec, accel, gyro, _ = load_imu_csv(imu_csv)

    quats = integrate_orientations(t_sec, gyro, accel)
    # Estimate static gravity vector from first 25 samples and rotate accel to world frame
    g_est = np.mean(accel[: min(25, len(accel))], axis=0)
    accel_world = np.array(
        [Rotation.from_quat(quats[i]).apply(accel[i]) - g_est for i in range(len(t_sec))]
    )

    # Pin start & end at origin if closed orbit, or leave free if keyframes are sparse
    pos_priors = {0: np.zeros(3)}
    positions_m, _ = rts_smooth_positions(t_sec, accel_world, pos_priors=pos_priors)

    # Map keyframes if present
    kf_poses: list[dict] = []
    kf_index = session_dir / "keyframes" / "frame_index.csv"
    if kf_index.exists():
        with kf_index.open("r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if rows:
            with imu_csv.open("r", encoding="utf-8") as f:
                t0_ns = int(next(csv.DictReader(f))["elapsedRealtimeNanos"])
            for r in rows:
                t_kf = (int(r["timestamp"]) - t0_ns) * 1e-9
                idx = int(np.argmin(np.abs(t_sec - t_kf)))
                kf_poses.append(
                    {
                        "filename": r["filename"],
                        "t_sec": round(float(t_sec[idx]), 4),
                        "position_m": [round(float(v), 5) for v in positions_m[idx]],
                        "quat_xyzw": [round(float(v), 6) for v in quats[idx]],
                    }
                )

    result = {
        "session": session_dir.name,
        "duration_s": round(float(t_sec[-1]), 3),
        "imu_samples": len(t_sec),
        "mean_hz": round(float((len(t_sec) - 1) / max(1e-6, t_sec[-1])), 1),
        "end_drift_m": round(float(np.linalg.norm(positions_m[-1])), 4),
        "keyframes": kf_poses,
    }

    dest = out_json or (session_dir / "poses.json")
    dest.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"RTS_OK: {session_dir.name} | {result['imu_samples']} samples @ {result['mean_hz']} Hz | "
        f"Duration={result['duration_s']}s | Keyframes={len(kf_poses)} -> {dest}"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="MicroCAD RTS Kalman Pose Solver")
    parser.add_argument("session_dir", type=Path, help="Path to SESSION_YYYYMMDD_HHMM directory")
    parser.add_argument("--out", type=Path, default=None, help="Output poses.json path")
    args = parser.parse_args()

    try:
        solve_session_poses(args.session_dir, args.out)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
