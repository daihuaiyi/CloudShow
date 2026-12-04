"""Load three-column XYZ clouds. Zero points are dropped. No SRAM is synthesized."""

from __future__ import annotations

import io
import math
from pathlib import Path

import numpy as np

_cache: dict[str, np.ndarray] = {}


def load_xyz(path: Path | str) -> np.ndarray:
    """Return finite, non-zero points as ``(N, 3)`` in file order.

    Separators may be spaces, commas, or a mix. Only the first three columns
    are read. ``X = Y = Z = 0`` is an invalid point and is omitted.
    """
    path = Path(path)
    key = str(path.resolve())
    cached = _cache.get(key)
    if cached is not None:
        return cached
    cloud = _parse_xyz(path)
    _cache[key] = cloud
    return cloud


def _parse_xyz(path: Path) -> np.ndarray:
    text = path.read_text(encoding="utf-8", errors="replace").replace(",", " ")
    try:
        raw = np.loadtxt(io.StringIO(text), dtype=np.float64, ndmin=2, comments="#")
    except ValueError:
        return _parse_xyz_lines(text)
    if raw.size == 0:
        return np.zeros((0, 3), dtype=np.float64)
    if raw.ndim == 1:
        raw = raw.reshape(1, -1)
    if raw.shape[1] < 3:
        return _parse_xyz_lines(text)
    xyz = raw[:, :3]
    keep = np.all(np.isfinite(xyz), axis=1) & np.any(xyz != 0.0, axis=1)
    return np.ascontiguousarray(xyz[keep])


def _parse_xyz_lines(text: str) -> np.ndarray:
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for line in text.splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        parts = raw.split()
        if len(parts) < 3:
            continue
        try:
            x = float(parts[0])
            y = float(parts[1])
            z = float(parts[2])
        except ValueError:
            continue
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            continue
        if x == 0.0 and y == 0.0 and z == 0.0:
            continue
        xs.append(x)
        ys.append(y)
        zs.append(z)
    if not xs:
        return np.zeros((0, 3), dtype=np.float64)
    return np.column_stack(
        (
            np.asarray(xs, dtype=np.float64),
            np.asarray(ys, dtype=np.float64),
            np.asarray(zs, dtype=np.float64),
        )
    )


def downsample(xyz: np.ndarray, max_points: int | None) -> np.ndarray:
    cloud = np.asarray(xyz, dtype=np.float64)
    if cloud.ndim != 2 or cloud.shape[1] != 3:
        raise ValueError("xyz must have shape (N, 3)")
    n = int(cloud.shape[0])
    if max_points is None or max_points <= 0 or n <= max_points:
        return cloud
    step = int(math.ceil(n / int(max_points)))
    return cloud[::step]


def cloud_columns(xyz: np.ndarray) -> dict[str, list[float]]:
    cloud = np.asarray(xyz, dtype=np.float64)
    if cloud.shape[0] == 0:
        return {"x": [], "y": [], "z": []}
    return {
        "x": cloud[:, 0].tolist(),
        "y": cloud[:, 1].tolist(),
        "z": cloud[:, 2].tolist(),
    }
