"""Plane fitting and XYZ-box selection. Coordinates are point values only."""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

AXIS_EPS = 1e-12


def population_std(values: Sequence[float] | np.ndarray) -> float:
    arr = np.asarray(list(values), dtype=np.float64)
    if arr.size == 0:
        return 0.0
    mean = float(arr.mean())
    return float(math.sqrt(float(np.mean((arr - mean) ** 2))))


def normalize_plane(plane: Sequence[float]) -> np.ndarray:
    out = np.asarray(plane, dtype=np.float64).reshape(4).copy()
    norm = float(np.linalg.norm(out[:3]))
    if norm < AXIS_EPS:
        return out
    out /= norm
    return out


def point_plane_signed(xyz: np.ndarray, plane: Sequence[float]) -> np.ndarray:
    pl = np.asarray(plane, dtype=np.float64).reshape(4)
    return xyz @ pl[:3] + pl[3]


def plane_rmse(xyz: np.ndarray, plane: Sequence[float]) -> float:
    if xyz.shape[0] == 0:
        return 0.0
    residual = point_plane_signed(xyz, plane)
    return float(math.sqrt(float(np.mean(residual * residual))))


def fit_plane_pca(xyz: np.ndarray) -> np.ndarray | None:
    if xyz.shape[0] < 3:
        return None
    centroid = xyz.mean(axis=0)
    centered = xyz - centroid
    try:
        _u, _s, vh = np.linalg.svd(centered, full_matrices=False)
    except np.linalg.LinAlgError:
        return None
    normal = vh[-1]
    norm = float(np.linalg.norm(normal))
    if norm < AXIS_EPS:
        return None
    normal = normal / norm
    dist = -float(normal @ centroid)
    return normalize_plane(np.array([normal[0], normal[1], normal[2], dist], dtype=np.float64))


def _plane_from_three(p0: np.ndarray, p1: np.ndarray, p2: np.ndarray) -> np.ndarray | None:
    normal = np.cross(p1 - p0, p2 - p0)
    norm = float(np.linalg.norm(normal))
    if norm < AXIS_EPS:
        return None
    normal = normal / norm
    dist = -float(normal @ p0)
    return np.array([normal[0], normal[1], normal[2], dist], dtype=np.float64)


def ransac_plane(
    xyz: np.ndarray,
    *,
    dist_thresh_m: float = 0.015,
    max_iter: int = 300,
    min_inlier_ratio: float = 0.25,
    rng_seed: int = 12345,
) -> tuple[np.ndarray, np.ndarray] | None:
    """Return ``(plane, inlier_mask)`` or None."""
    n = int(xyz.shape[0])
    if n < 3:
        return None
    rng = np.random.default_rng(rng_seed)
    best_count = -1
    best_plane: np.ndarray | None = None
    iters = max(50, int(max_iter))
    for _ in range(iters):
        idx = rng.choice(n, size=3, replace=False)
        plane = _plane_from_three(xyz[idx[0]], xyz[idx[1]], xyz[idx[2]])
        if plane is None:
            continue
        count = int(np.count_nonzero(np.abs(point_plane_signed(xyz, plane)) <= dist_thresh_m))
        if count > best_count:
            best_count = count
            best_plane = plane
    if best_plane is None or best_count < 3:
        return None
    mask = np.abs(point_plane_signed(xyz, best_plane)) <= dist_thresh_m
    inliers = xyz[mask]
    if inliers.shape[0] / n < float(min_inlier_ratio) or inliers.shape[0] < 3:
        return None
    refined = fit_plane_pca(inliers)
    if refined is None:
        refined = normalize_plane(best_plane)
    mask2 = np.abs(point_plane_signed(xyz, refined)) <= dist_thresh_m
    if int(np.count_nonzero(mask2)) < 3:
        mask2 = mask
    return refined, mask2


def parse_box(raw: Any) -> dict[str, float]:
    if not isinstance(raw, dict):
        raise ValueError("包围盒须包含 xmin, xmax, ymin, ymax, zmin, zmax")
    keys = ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")
    try:
        box = {key: float(raw[key]) for key in keys}
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("包围盒须包含有限的 xmin, xmax, ymin, ymax, zmin, zmax") from exc
    if not all(math.isfinite(value) for value in box.values()):
        raise ValueError("包围盒坐标须为有限数")
    if box["xmin"] > box["xmax"]:
        box["xmin"], box["xmax"] = box["xmax"], box["xmin"]
    if box["ymin"] > box["ymax"]:
        box["ymin"], box["ymax"] = box["ymax"], box["ymin"]
    if box["zmin"] > box["zmax"]:
        box["zmin"], box["zmax"] = box["zmax"], box["zmin"]
    return box


def parse_roi(raw: Any, *, allow_empty: bool = False) -> dict[str, list[dict[str, float]]]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("选区格式不正确")
    include = [parse_box(item) for item in (raw.get("include") or [])]
    exclude = [parse_box(item) for item in (raw.get("exclude") or [])]
    if not include and not allow_empty:
        raise ValueError("请先框选选区")
    return {"include": include, "exclude": exclude}


def _inside(xyz: np.ndarray, box: dict[str, float]) -> np.ndarray:
    return (
        (xyz[:, 0] >= box["xmin"])
        & (xyz[:, 0] <= box["xmax"])
        & (xyz[:, 1] >= box["ymin"])
        & (xyz[:, 1] <= box["ymax"])
        & (xyz[:, 2] >= box["zmin"])
        & (xyz[:, 2] <= box["zmax"])
    )


def roi_mask(xyz: np.ndarray, roi: dict[str, list[dict[str, float]]]) -> np.ndarray:
    n = int(xyz.shape[0])
    include = roi.get("include") or []
    exclude = roi.get("exclude") or []
    if n == 0:
        return np.zeros(0, dtype=bool)
    if not include:
        mask = np.ones(n, dtype=bool)
    else:
        mask = np.zeros(n, dtype=bool)
        for box in include:
            mask |= _inside(xyz, box)
    for box in exclude:
        mask &= ~_inside(xyz, box)
    return mask


def orient_normal_to_optical_axis(normal: Sequence[float]) -> np.ndarray:
    arr = np.asarray(normal, dtype=np.float64).reshape(3)
    norm = float(np.linalg.norm(arr))
    if norm < AXIS_EPS:
        raise ValueError("平面法向无效")
    vec = arr / norm
    if (
        vec[2] < -AXIS_EPS
        or (abs(float(vec[2])) <= AXIS_EPS and vec[0] < -AXIS_EPS)
        or (
            abs(float(vec[2])) <= AXIS_EPS
            and abs(float(vec[0])) <= AXIS_EPS
            and vec[1] < 0.0
        )
    ):
        vec = -vec
    vec[np.abs(vec) <= AXIS_EPS] = 0.0
    return vec


def yaw_pitch_deg(plane: Sequence[float]) -> dict[str, float]:
    pl = normalize_plane(plane)
    normal = orient_normal_to_optical_axis(pl[:3])
    return {
        "yaw_deg": float(np.degrees(np.arctan2(normal[0], normal[2]))),
        "pitch_deg": float(np.degrees(np.arctan2(normal[1], normal[2]))),
    }


def plane_angle_to_axis_deg(plane: Sequence[float]) -> float:
    pl = normalize_plane(plane)
    normal = orient_normal_to_optical_axis(pl[:3])
    dot = abs(float(normal @ np.array([0.0, 0.0, 1.0])))
    dot = min(1.0, max(0.0, dot))
    return float(np.degrees(np.arccos(dot)))


def angle_between_planes(
    plane_a: Sequence[float],
    plane_b: Sequence[float],
    centroid_a: Sequence[float],
    centroid_b: Sequence[float],
) -> dict[str, float]:
    """Interior angle in [0, 180] deg after both normals point toward the midpoint."""
    pa = normalize_plane(plane_a)
    pb = normalize_plane(plane_b)
    ca = np.asarray(centroid_a, dtype=np.float64).reshape(3)
    cb = np.asarray(centroid_b, dtype=np.float64).reshape(3)
    mid = (ca + cb) * 0.5
    if float(pa[:3] @ (mid - ca)) < 0.0:
        pa = -pa
    if float(pb[:3] @ (mid - cb)) < 0.0:
        pb = -pb
    dot = float(np.clip(float(pa[:3] @ pb[:3]), -1.0, 1.0))
    angle = float(np.degrees(np.arccos(dot)))
    dist_b_to_a = abs(float(pa[:3] @ cb) + float(pa[3]))
    dist_a_to_b = abs(float(pb[:3] @ ca) + float(pb[3]))
    return {
        "angle_deg": angle,
        "distance_m": 0.5 * (dist_b_to_a + dist_a_to_b),
        "plane_a": pa,
        "plane_b": pb,
    }


def canonical_normal(normal: Sequence[float]) -> np.ndarray:
    vec = np.asarray(normal, dtype=np.float64).reshape(3)
    norm = float(np.linalg.norm(vec))
    if norm < AXIS_EPS:
        raise ValueError("平面法向无效")
    vec = vec / norm
    for axis in (2, 1, 0):
        if abs(float(vec[axis])) > 1e-6:
            if float(vec[axis]) < 0.0:
                vec = -vec
            break
    return vec


def inplane_axes(normal: Sequence[float]) -> tuple[np.ndarray, np.ndarray]:
    """Horizontal u and vertical v on the plane, from world up (0, 0, 1)."""
    vec = np.asarray(normal, dtype=np.float64).reshape(3)
    norm = float(np.linalg.norm(vec))
    if norm < AXIS_EPS:
        raise ValueError("平面法向无效")
    vec = vec / norm
    up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    if abs(float(vec @ up)) > 0.9:
        up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    vertical = up - vec * float(vec @ up)
    vnorm = float(np.linalg.norm(vertical))
    if vnorm < AXIS_EPS:
        raise ValueError("无法在平面上建立坐标")
    vertical = vertical / vnorm
    horizontal = np.cross(vertical, vec)
    hnorm = float(np.linalg.norm(horizontal))
    if hnorm < AXIS_EPS:
        raise ValueError("无法在平面上建立坐标")
    horizontal = horizontal / hnorm
    vertical = np.cross(vec, horizontal)
    vertical = vertical / float(np.linalg.norm(vertical))
    return horizontal, vertical


def signed_fold_deg(
    plane_a: Sequence[float],
    plane_b: Sequence[float],
    *,
    n_ref: Sequence[float],
    fold_axis: Sequence[float],
) -> float:
    pa = normalize_plane(plane_a)
    pb = normalize_plane(plane_b)
    ref = np.asarray(n_ref, dtype=np.float64).reshape(3)
    ref = ref / float(np.linalg.norm(ref))
    axis = np.asarray(fold_axis, dtype=np.float64).reshape(3)
    axis = axis / float(np.linalg.norm(axis))
    if float(pa[:3] @ ref) < 0.0:
        pa = -pa
    if float(pb[:3] @ ref) < 0.0:
        pb = -pb
    cos_val = float(np.clip(float(pa[:3] @ pb[:3]), -1.0, 1.0))
    sin_signed = float(np.cross(pa[:3], pb[:3]) @ axis)
    return float(np.degrees(np.arctan2(sin_signed, cos_val)))


def bend_angle_deg(normal_a: Sequence[float], normal_b: Sequence[float]) -> float:
    a = np.asarray(normal_a, dtype=np.float64).reshape(3)
    b = np.asarray(normal_b, dtype=np.float64).reshape(3)
    a = a / float(np.linalg.norm(a))
    b = b / float(np.linalg.norm(b))
    dot = min(1.0, max(0.0, abs(float(a @ b))))
    return float(np.degrees(np.arccos(dot)))


def measured_distance_m(plane: Sequence[float], origin: Sequence[float]) -> float:
    pl = np.asarray(plane, dtype=np.float64).reshape(4)
    origin_v = np.asarray(origin, dtype=np.float64).reshape(3)
    norm = float(np.linalg.norm(pl[:3]))
    if norm < AXIS_EPS:
        raise ValueError("平面法向无效")
    return abs(float(pl[:3] @ origin_v) + float(pl[3])) / norm


def spread(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    arr = np.asarray(list(values), dtype=np.float64)
    return {
        "mean": float(arr.mean()),
        "std": float(population_std(arr)),
        "min": float(arr.min()),
        "max": float(arr.max()),
    }


def format_spread_deg(stats: dict[str, float] | None) -> str:
    if not stats:
        return ""
    return (
        f"{stats['mean']:.3f} ± {stats['std']:.3f} "
        f"[{stats['min']:.3f}, {stats['max']:.3f}]"
    )


def mesh_from_points(xyz: np.ndarray, plane: Sequence[float]) -> dict[str, Any] | None:
    if xyz.shape[0] < 3:
        return None
    pl = normalize_plane(plane)
    normal = pl[:3]
    horizontal, vertical = inplane_axes(normal)
    centroid = xyz.mean(axis=0)
    centroid = centroid - normal * (float(normal @ centroid) + float(pl[3]))
    relative = xyz - centroid
    uu = relative @ horizontal
    vv = relative @ vertical
    corners = []
    for u_val, v_val in (
        (float(uu.min()), float(vv.min())),
        (float(uu.max()), float(vv.min())),
        (float(uu.max()), float(vv.max())),
        (float(uu.min()), float(vv.max())),
    ):
        corners.append(centroid + horizontal * u_val + vertical * v_val)
    arr = np.vstack(corners)
    return {
        "x": arr[:, 0].tolist(),
        "y": arr[:, 1].tolist(),
        "z": arr[:, 2].tolist(),
        "i": [0, 0],
        "j": [1, 2],
        "k": [2, 3],
    }


def try_fit(
    xyz: np.ndarray,
    *,
    min_fit_points: int,
    dist_thresh_m: float,
    max_iter: int,
    min_inlier_ratio: float,
    rng_seed: int = 12345,
) -> dict[str, Any] | None:
    cloud = np.asarray(xyz, dtype=np.float64)
    if cloud.ndim != 2 or cloud.shape[1] != 3:
        return None
    if cloud.shape[0]:
        cloud = cloud[np.all(np.isfinite(cloud), axis=1)]
    if int(cloud.shape[0]) < int(min_fit_points):
        return None
    fitted = ransac_plane(
        cloud,
        dist_thresh_m=dist_thresh_m,
        max_iter=max_iter,
        min_inlier_ratio=min_inlier_ratio,
        rng_seed=rng_seed,
    )
    if fitted is None:
        return None
    plane, mask = fitted
    inliers = cloud[mask]
    use = inliers if inliers.shape[0] >= 3 else cloud
    centroid = use.mean(axis=0)
    return {
        "plane": [float(v) for v in plane],
        "centroid": [float(v) for v in centroid],
        "point_count": int(cloud.shape[0]),
        "inlier_count": int(np.count_nonzero(mask)),
        "rmse_m": plane_rmse(cloud, plane),
        "mesh": mesh_from_points(use, plane),
        "inlier_xyz": use,
    }
