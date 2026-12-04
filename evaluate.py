"""Scene metrics from XYZ values inside axis-aligned boxes. No SRAM."""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from openpyxl import Workbook, load_workbook

from catalog import Catalog
from geometry import (
    angle_between_planes,
    bend_angle_deg,
    canonical_normal,
    format_spread_deg,
    inplane_axes,
    measured_distance_m,
    plane_rmse,
    point_plane_signed,
    population_std,
    roi_mask,
    signed_fold_deg,
    spread,
    try_fit,
    yaw_pitch_deg,
)
from loader import load_xyz

PREFIX = {
    "flatness": "_WallFlatness_",
    "plane_fit_angle": "_PlaneFitAngle_",
    "plane_angle": "_PlaneAngle_",
    "ranging": "_RangeAccuracy_",
    "wave": "_Wave_",
    "bend": "_PlaneBend_",
    "target": "_靶面综合_",
    "temp_noise": "_TempNoise_",
}

KIND_LABEL = {
    "flatness": "平面平整度",
    "plane_fit_angle": "平面拟合角度",
    "plane_angle": "多平面",
    "ranging": "测距准度",
    "wave": "波动",
    "bend": "水平/垂直弯曲度",
    "target": "靶面综合",
    "temp_noise": "TempNoise",
}

STATUS_TEXT = {
    "PASS": "PASS",
    "FAIL": "FAIL",
    "UNJUDGED": "未判定",
    "INVALID": "INVALID",
}


def ransac_params(settings: dict[str, Any], section: str) -> dict[str, Any]:
    base = settings.get("wall_flatness") or {}
    extra = settings.get(section) or {}

    def pick(name: str, default: Any) -> Any:
        if name in extra and extra[name] is not None:
            return extra[name]
        if name in base and base[name] is not None:
            return base[name]
        return default

    return {
        "dist_thresh_m": float(pick("ransac_thresh_m", 0.015)),
        "max_iter": int(pick("ransac_iterations", 300)),
        "min_inlier_ratio": float(pick("min_inlier_ratio", 0.25)),
        "min_fit_points": int(pick("min_fit_points", 30)),
    }


def _optional_float(value: Any) -> float | None:
    if value is None or (isinstance(value, str) and not str(value).strip()):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("门限须为数字") from exc
    if not math.isfinite(number):
        raise ValueError("门限须为有限数字")
    return number


def _require_positive(value: Any, label: str) -> float:
    number = _optional_float(value)
    if number is None or number <= 0:
        raise ValueError(f"{label}必须大于 0")
    return number


def _fit_kwargs(params: dict[str, Any], seed: int = 12345) -> dict[str, Any]:
    return {
        "min_fit_points": int(params["min_fit_points"]),
        "dist_thresh_m": float(params["dist_thresh_m"]),
        "max_iter": int(params["max_iter"]),
        "min_inlier_ratio": float(params["min_inlier_ratio"]),
        "rng_seed": seed,
    }


def scene_clouds(catalog: Catalog, module: str, scene: str) -> list[dict[str, Any]]:
    rows = []
    for frame in catalog.get(module, scene):
        rows.append(
            {
                "index": frame.index,
                "stamp": frame.stamp,
                "xyz": load_xyz(frame.path),
            }
        )
    return rows


def apply_roi(rows: Sequence[dict[str, Any]], roi: dict[str, Any]) -> list[dict[str, Any]]:
    selected = []
    for row in rows:
        mask = roi_mask(row["xyz"], roi)
        selected.append(
            {
                "index": row["index"],
                "stamp": row["stamp"],
                "xyz": row["xyz"][mask],
            }
        )
    return selected


def _stack(rows: Sequence[dict[str, Any]]) -> np.ndarray:
    parts = [row["xyz"] for row in rows if row["xyz"].shape[0]]
    if not parts:
        return np.zeros((0, 3), dtype=np.float64)
    return np.vstack(parts)


def _used_frames(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row["xyz"].shape[0] > 0]


def _mesh(name: str, color: str, fit: dict[str, Any] | None) -> dict[str, Any] | None:
    if not fit or not fit.get("mesh"):
        return None
    mesh = dict(fit["mesh"])
    mesh["name"] = name
    mesh["color"] = color
    return mesh


def _fmt_mm(meters: float | None, digits: int = 3) -> str:
    if meters is None:
        return ""
    return f"{meters * 1000.0:.{digits}f} mm"


def _fmt_num(value: float | None, digits: int = 3, suffix: str = "") -> str:
    if value is None:
        return ""
    text = f"{value:.{digits}f}"
    return f"{text}{suffix}"


def eval_flatness(
    rows: Sequence[dict[str, Any]],
    fit_roi: dict[str, Any],
    eval_roi: dict[str, Any],
    params: dict[str, Any],
) -> dict[str, Any]:
    fit_rows = apply_roi(rows, fit_roi)
    stacked = _stack(fit_rows)
    fit = try_fit(stacked, **_fit_kwargs(params))
    if fit is None:
        raise ValueError("拟合点数不足或平面拟合失败")
    plane = fit["plane"]
    eval_rows = apply_roi(rows, eval_roi)
    frame_rows = []
    rmses_m = []
    for row in eval_rows:
        xyz = row["xyz"]
        rmse_m = plane_rmse(xyz, plane) if xyz.shape[0] else None
        if rmse_m is not None:
            rmses_m.append(rmse_m)
        frame_rows.append(
            {
                "frame": row["index"],
                "stamp": row["stamp"],
                "points": int(xyz.shape[0]),
                "rmse_mm": None if rmse_m is None else rmse_m * 1000.0,
            }
        )
    if not rmses_m:
        raise ValueError("评估选区内没有有效点")
    mean_m = float(np.mean(rmses_m))
    jitter_m = population_std(rmses_m)
    display = [
        {"label": "拟合点数", "value": str(fit["point_count"])},
        {"label": "内点数", "value": str(fit["inlier_count"])},
        {"label": "各帧 RMSE 均值", "value": _fmt_mm(mean_m)},
        {"label": "跨帧抖动", "value": _fmt_mm(jitter_m)},
    ]
    summary = {
        "kind": "flatness",
        "fit_points": fit["point_count"],
        "inlier_count": fit["inlier_count"],
        "rmse_mean_mm": mean_m * 1000.0,
        "jitter_mm": jitter_m * 1000.0,
        "plane": json.dumps(fit["plane"]),
    }
    return {
        "ok": True,
        "kind": "flatness",
        "display": display,
        "frames": frame_rows,
        "meshes": [m for m in [_mesh("拟合平面", "#38bdf8", fit)] if m],
        "plane": fit["plane"],
        "summary": summary,
    }


def eval_plane_fit_angle(
    rows: Sequence[dict[str, Any]],
    roi: dict[str, Any],
    params: dict[str, Any],
    *,
    limit_deg: float | None = None,
) -> dict[str, Any]:
    selected = apply_roi(rows, roi)
    yaws: list[float] = []
    pitches: list[float] = []
    frame_rows = []
    meshes = []
    for row in selected:
        fit = try_fit(row["xyz"], **_fit_kwargs(params, 12345 + int(row["index"])))
        item = {"frame": row["index"], "stamp": row["stamp"], "points": int(row["xyz"].shape[0])}
        if fit is None:
            item["error"] = "拟合失败"
            frame_rows.append(item)
            continue
        orient = yaw_pitch_deg(fit["plane"])
        yaws.append(orient["yaw_deg"])
        pitches.append(orient["pitch_deg"])
        item.update(
            {
                "yaw_deg": orient["yaw_deg"],
                "pitch_deg": orient["pitch_deg"],
                "inliers": fit["inlier_count"],
            }
        )
        frame_rows.append(item)
        if not meshes:
            mesh = _mesh("平面", "#38bdf8", fit)
            if mesh:
                meshes.append(mesh)
    yaw_s = spread(yaws)
    pitch_s = spread(pitches)
    display = [
        {"label": "有效帧", "value": str(len(yaws))},
        {"label": "Yaw °", "value": format_spread_deg(yaw_s)},
        {"label": "Pitch °", "value": format_spread_deg(pitch_s)},
    ]
    if not yaws:
        display.append({"label": "说明", "value": "没有有效帧"})
    yaw_status = ""
    pitch_status = ""
    if yaw_s and pitch_s and limit_deg is not None:
        yaw_status = _judge_abs(yaw_s["mean"], limit_deg)
        pitch_status = _judge_abs(pitch_s["mean"], limit_deg)
        display.append({"label": "Yaw 判定", "value": STATUS_TEXT[yaw_status]})
        display.append({"label": "Pitch 判定", "value": STATUS_TEXT[pitch_status]})
    summary = {
        "kind": "plane_fit_angle",
        "valid_frames": len(yaws),
        "yaw": format_spread_deg(yaw_s),
        "pitch": format_spread_deg(pitch_s),
        "yaw_status": yaw_status,
        "pitch_status": pitch_status,
        "limit_deg": limit_deg,
    }
    return {
        "ok": bool(yaws),
        "kind": "plane_fit_angle",
        "display": display,
        "frames": frame_rows,
        "meshes": meshes,
        "summary": summary,
    }


def _fit_region_frame(xyz: np.ndarray, params: dict[str, Any], seed: int) -> dict[str, Any] | None:
    return try_fit(xyz, **_fit_kwargs(params, seed))


def eval_plane_angle(
    rows: Sequence[dict[str, Any]],
    regions: Sequence[dict[str, Any]],
    *,
    ref_frame: int,
    all_frames: bool,
    local: bool,
    local_roi: dict[str, Any] | None,
    params: dict[str, Any],
) -> dict[str, Any]:
    if local:
        return _eval_local(rows, local_roi or {"include": [], "exclude": []}, ref_frame, all_frames, params)
    grouped: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}
    for index, region in enumerate(regions):
        side = str(region.get("side") or "").upper()
        if side not in ("A", "B"):
            raise ValueError("区域须标记为 A 或 B")
        grouped[side].append({"id": region.get("id") or f"{side}{index + 1}", "roi": region["roi"]})
    if not grouped["A"] or len(grouped["A"]) != len(grouped["B"]):
        raise ValueError("B 区域数量须与 A 相同")
    frame_ids = [row["index"] for row in rows]
    if not all_frames:
        if ref_frame not in frame_ids:
            raise ValueError("当前帧不在该场景中")
        use_ids = [ref_frame]
    else:
        use_ids = frame_ids
    pairs = []
    frame_rows = []
    meshes = []
    for pair_index, (region_a, region_b) in enumerate(zip(grouped["A"], grouped["B"]), start=1):
        pair_id = f"A{pair_index}-B{pair_index}"
        angles = []
        distances = []
        ref_fit_a = None
        ref_fit_b = None
        for fid in use_ids:
            row = next(item for item in rows if item["index"] == fid)
            cloud_a = row["xyz"][roi_mask(row["xyz"], region_a["roi"])]
            cloud_b = row["xyz"][roi_mask(row["xyz"], region_b["roi"])]
            fit_a = _fit_region_frame(cloud_a, params, 2000 + pair_index * 100 + fid)
            fit_b = _fit_region_frame(cloud_b, params, 4000 + pair_index * 100 + fid)
            record = {"pair": pair_id, "frame": fid, "stamp": row["stamp"]}
            if fit_a is None or fit_b is None:
                record["error"] = "拟合失败"
                frame_rows.append(record)
                continue
            metrics = angle_between_planes(fit_a["plane"], fit_b["plane"], fit_a["centroid"], fit_b["centroid"])
            orient_a = yaw_pitch_deg(fit_a["plane"])
            orient_b = yaw_pitch_deg(fit_b["plane"])
            angles.append(metrics["angle_deg"])
            distances.append(metrics["distance_m"])
            record.update(
                {
                    "angle_deg": metrics["angle_deg"],
                    "distance_mm": metrics["distance_m"] * 1000.0,
                    "yaw_a": orient_a["yaw_deg"],
                    "pitch_a": orient_a["pitch_deg"],
                    "yaw_b": orient_b["yaw_deg"],
                    "pitch_b": orient_b["pitch_deg"],
                }
            )
            frame_rows.append(record)
            if fid == ref_frame or ref_fit_a is None:
                ref_fit_a = fit_a
                ref_fit_b = fit_b
        angle_s = spread(angles)
        dist_mm = [value * 1000.0 for value in distances]
        dist_s = spread(dist_mm)
        pairs.append(
            {
                "id": pair_id,
                "frames": len(angles),
                "angle": format_spread_deg(angle_s),
                "distance_mm": format_spread_deg(dist_s),
            }
        )
        if ref_fit_a and ref_fit_b and pair_index == 1:
            mesh_a = _mesh(f"{pair_id} A", "#38bdf8", ref_fit_a)
            mesh_b = _mesh(f"{pair_id} B", "#a78bfa", ref_fit_b)
            meshes.extend([item for item in (mesh_a, mesh_b) if item])
    display = []
    for pair in pairs:
        display.append({"label": f"{pair['id']} 夹角 °", "value": pair["angle"] or "无有效帧"})
        display.append({"label": f"{pair['id']} 距离", "value": pair["distance_mm"] or ""})
        display.append({"label": f"{pair['id']} 有效帧", "value": str(pair["frames"])})
    summary = {"kind": "plane_angle", "eval_mode": "local" if local else "pairs", "pair_count": len(pairs)}
    for pair in pairs:
        summary[f"{pair['id']}_angle_deg"] = pair["angle"]
        summary[f"{pair['id']}_distance"] = pair["distance_mm"]
    return {
        "ok": any(pair["frames"] for pair in pairs),
        "kind": "plane_angle",
        "display": display,
        "frames": frame_rows,
        "meshes": meshes,
        "summary": summary,
    }


def _eval_local(
    rows: Sequence[dict[str, Any]],
    roi: dict[str, Any],
    ref_frame: int,
    all_frames: bool,
    params: dict[str, Any],
) -> dict[str, Any]:
    if not roi.get("include"):
        raise ValueError("请先框选一块平面")
    use = rows if all_frames else [row for row in rows if row["index"] == ref_frame]
    if not use:
        raise ValueError("当前帧不在该场景中")
    lr_vals: list[float] = []
    tb_vals: list[float] = []
    frame_rows = []
    meshes: list[dict[str, Any]] = []
    for row in use:
        xyz = row["xyz"][roi_mask(row["xyz"], roi)]
        fit = try_fit(xyz, **_fit_kwargs(params, 5000 + int(row["index"])))
        record: dict[str, Any] = {"pair": "面内", "frame": row["index"], "stamp": row["stamp"]}
        if fit is None:
            record["error"] = "整面拟合失败"
            frame_rows.append(record)
            continue
        plane = np.asarray(fit["plane"], dtype=np.float64)
        normal = canonical_normal(plane[:3])
        if float(plane[:3] @ normal) < 0.0:
            plane = -plane
        horizontal, vertical = inplane_axes(plane[:3])
        residual = point_plane_signed(xyz, plane)
        on_plane = xyz - np.outer(residual, plane[:3])
        origin = on_plane.mean(axis=0)
        relative = on_plane - origin
        uu = relative @ horizontal
        vv = relative @ vertical
        u_med = float(np.median(uu))
        v_med = float(np.median(vv))
        left = uu < u_med
        right = ~left
        top = vv >= v_med
        bottom = ~top
        try:
            fit_l = try_fit(xyz[left], **_fit_kwargs(params, 5100 + int(row["index"])))
            fit_r = try_fit(xyz[right], **_fit_kwargs(params, 5200 + int(row["index"])))
            if fit_l is None or fit_r is None:
                raise ValueError("左右半面拟合失败")
            lr = signed_fold_deg(fit_l["plane"], fit_r["plane"], n_ref=plane[:3], fold_axis=vertical)
        except (ValueError, FloatingPointError):
            lr = None
        try:
            fit_t = try_fit(xyz[top], **_fit_kwargs(params, 5300 + int(row["index"])))
            fit_b = try_fit(xyz[bottom], **_fit_kwargs(params, 5400 + int(row["index"])))
            if fit_t is None or fit_b is None:
                raise ValueError("上下半面拟合失败")
            tb = signed_fold_deg(fit_t["plane"], fit_b["plane"], n_ref=plane[:3], fold_axis=horizontal)
        except (ValueError, FloatingPointError):
            tb = None
        if lr is not None:
            lr_vals.append(lr)
        if tb is not None:
            tb_vals.append(tb)
        record["lr_deg"] = lr
        record["tb_deg"] = tb
        if lr is None and tb is None:
            record["error"] = "半面拟合失败"
        frame_rows.append(record)
        if row["index"] == ref_frame or not meshes:
            mesh = _mesh("整面", "#38bdf8", fit)
            if mesh:
                meshes = [mesh]
    lr_s = spread(lr_vals)
    tb_s = spread(tb_vals)
    display = [
        {"label": "左右折角 °", "value": format_spread_deg(lr_s) or "失败"},
        {"label": "上下折角 °", "value": format_spread_deg(tb_s) or "失败"},
        {"label": "有效帧", "value": str(max(len(lr_vals), len(tb_vals)))},
    ]
    summary = {
        "kind": "plane_angle",
        "eval_mode": "local",
        "lr_deg": format_spread_deg(lr_s),
        "tb_deg": format_spread_deg(tb_s),
    }
    return {
        "ok": bool(lr_vals or tb_vals),
        "kind": "plane_angle",
        "display": display,
        "frames": frame_rows,
        "meshes": meshes,
        "summary": summary,
    }


def _origin(settings: dict[str, Any]) -> np.ndarray | None:
    raw = (settings.get("ranging_accuracy") or {}).get("origin_m", None)
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        return None
    origin = np.asarray([float(raw[0]), float(raw[1]), float(raw[2])], dtype=np.float64)
    if not np.all(np.isfinite(origin)):
        return None
    return origin


def _judge_abs(value: float, limit: float | None) -> str:
    if limit is None:
        return "UNJUDGED"
    return "PASS" if abs(value) <= limit else "FAIL"


def _judge_max(values: Sequence[float], limit: float | None) -> str:
    if limit is None:
        return "UNJUDGED"
    return "PASS" if values and max(abs(v) for v in values) <= limit else "FAIL"


def eval_ranging(
    rows: Sequence[dict[str, Any]],
    roi: dict[str, Any],
    *,
    d_gt_mm: float,
    limit_pct: float | None,
    settings: dict[str, Any],
    params: dict[str, Any],
) -> dict[str, Any]:
    selected = apply_roi(rows, roi)
    used = _used_frames(selected)
    cfg = settings.get("ranging_accuracy") or {}
    min_frames = int(cfg.get("min_frames", 10))
    origin = _origin(settings)
    stacked = _stack(used)
    invalid = None
    if len(used) < min_frames:
        invalid = "帧数不足"
    elif stacked.shape[0] < int(params["min_fit_points"]):
        invalid = "有效点不足"
    fit = None if invalid else try_fit(stacked, **_fit_kwargs(params))
    if fit is None and invalid is None:
        invalid = "平面拟合失败"
    ranging_status = "INVALID"
    d_meas_mm = None
    accuracy = None
    if invalid is None and origin is None:
        invalid = "原点未配置"
    if invalid is None and fit is not None and origin is not None:
        d_meas_m = measured_distance_m(fit["plane"], origin)
        d_meas_mm = d_meas_m * 1000.0
        accuracy = (d_meas_m - d_gt_mm / 1000.0) / (d_gt_mm / 1000.0) * 100.0
        ranging_status = _judge_abs(accuracy, limit_pct)
    display = [
        {"label": "测距状态", "value": STATUS_TEXT.get(ranging_status, ranging_status)},
        {"label": "无效原因", "value": invalid or ""},
        {"label": "实际距离", "value": _fmt_num(d_gt_mm, 3, " mm")},
        {"label": "测得距离", "value": _fmt_num(d_meas_mm, 3, " mm")},
        {"label": "准度", "value": _fmt_num(accuracy, 3, " %")},
        {"label": "有效帧", "value": str(len(used))},
    ]
    summary = {
        "kind": "ranging",
        "status": ranging_status,
        "invalid_reason": invalid or "",
        "d_gt_mm": d_gt_mm,
        "d_meas_mm": d_meas_mm,
        "accuracy_pct": accuracy,
        "limit_pct": limit_pct,
        "used_frames": len(used),
    }
    return {
        "ok": ranging_status != "INVALID",
        "kind": "ranging",
        "display": display,
        "frames": [{"frame": row["index"], "stamp": row["stamp"], "points": int(row["xyz"].shape[0])} for row in selected],
        "meshes": [m for m in [_mesh("测距平面", "#38bdf8", fit)] if m],
        "summary": summary,
        "ranging_status": ranging_status,
    }


def eval_wave(
    rows: Sequence[dict[str, Any]],
    roi: dict[str, Any],
    *,
    wave_x_pct: float,
    settings: dict[str, Any],
    params: dict[str, Any],
) -> dict[str, Any]:
    if wave_x_pct < 0:
        raise ValueError("波动 X 须大于等于 0")
    selected = apply_roi(rows, roi)
    used = _used_frames(selected)
    cfg = settings.get("ranging_accuracy") or {}
    min_frames = int(cfg.get("min_frames", 10))
    origin = _origin(settings)
    stacked = _stack(used)
    invalid = None
    if len(used) < min_frames:
        invalid = "帧数不足"
    elif stacked.shape[0] < int(params["min_fit_points"]):
        invalid = "有效点不足"
    fit = None if invalid else try_fit(stacked, **_fit_kwargs(params, 22345))
    if fit is None and invalid is None:
        invalid = "平面拟合失败"
    wave_pct = None
    if invalid is None and origin is None:
        invalid = "原点未配置"
    if invalid is None and fit is not None and origin is not None:
        d_base = measured_distance_m(fit["plane"], origin)
        threshold = d_base * wave_x_pct / 100.0
        residuals = np.abs(point_plane_signed(stacked, fit["plane"]))
        wave_pct = float(np.count_nonzero(residuals > threshold) / stacked.shape[0] * 100.0)
    display = [
        {"label": "无效原因", "value": invalid or ""},
        {"label": "波动 X", "value": _fmt_num(wave_x_pct, 3, " %")},
        {"label": "波动", "value": _fmt_num(wave_pct, 3, " %")},
        {"label": "有效帧", "value": str(len(used))},
    ]
    summary = {
        "kind": "wave",
        "invalid_reason": invalid or "",
        "wave_x_pct": wave_x_pct,
        "wave_pct": wave_pct,
        "used_frames": len(used),
    }
    return {
        "ok": wave_pct is not None,
        "kind": "wave",
        "display": display,
        "frames": [{"frame": row["index"], "stamp": row["stamp"], "points": int(row["xyz"].shape[0])} for row in selected],
        "meshes": [m for m in [_mesh("波动平面", "#38bdf8", fit)] if m],
        "summary": summary,
    }


def eval_bend(
    rows: Sequence[dict[str, Any]],
    roi: dict[str, Any],
    *,
    ref_frame: int,
    limit_deg: float | None,
    settings: dict[str, Any],
    params: dict[str, Any],
) -> dict[str, Any]:
    cfg = settings.get("plane_bend") or {}
    min_frames = int(cfg.get("min_frames", 10))
    min_region = int(cfg.get("min_region_points", 30))
    selected = apply_roi(rows, roi)
    used = _used_frames(selected)
    ref = next((row for row in selected if row["index"] == ref_frame), None)
    invalid = None
    center_x = None
    center_y = None
    if ref is None or ref["xyz"].shape[0] < 2:
        invalid = "框选帧有效点不足"
    else:
        center_x = float(np.median(ref["xyz"][:, 0]))
        center_y = float(np.median(ref["xyz"][:, 1]))
    if invalid is None and len(used) < min_frames:
        invalid = "帧数不足"
    frame_rows = []
    horiz: list[float] = []
    vert: list[float] = []
    if invalid is None and center_x is not None and center_y is not None:
        for row in selected:
            xyz = row["xyz"]
            record: dict[str, Any] = {"frame": row["index"], "stamp": row["stamp"], "points": int(xyz.shape[0])}
            parts = {
                "left": xyz[xyz[:, 0] < center_x] if xyz.shape[0] else xyz,
                "right": xyz[xyz[:, 0] >= center_x] if xyz.shape[0] else xyz,
                "up": xyz[xyz[:, 1] >= center_y] if xyz.shape[0] else xyz,
                "down": xyz[xyz[:, 1] < center_y] if xyz.shape[0] else xyz,
            }
            labels = {"left": "左", "right": "右", "up": "上", "down": "下"}
            fits = {}
            failed = False
            for name, part in parts.items():
                record[f"{name}_points"] = int(part.shape[0])
                if part.shape[0] < min_region:
                    failed = True
                    record["error"] = f"{labels[name]}侧点数不足"
                    break
                fit = try_fit(part, **_fit_kwargs(params, 7000 + row["index"] * 10 + len(name)))
                if fit is None:
                    failed = True
                    record["error"] = f"{labels[name]}侧拟合失败"
                    break
                fits[name] = fit
            if failed:
                invalid = record.get("error") or "分区拟合失败"
                frame_rows.append(record)
                horiz.clear()
                vert.clear()
                break
            record["theta_h_deg"] = bend_angle_deg(fits["left"]["plane"][:3], fits["right"]["plane"][:3])
            record["theta_v_deg"] = bend_angle_deg(fits["up"]["plane"][:3], fits["down"]["plane"][:3])
            horiz.append(record["theta_h_deg"])
            vert.append(record["theta_v_deg"])
            frame_rows.append(record)
    h_stats = spread(horiz) if invalid is None else None
    v_stats = spread(vert) if invalid is None else None
    status = "INVALID" if invalid else _judge_max(
        [h_stats["mean"], v_stats["mean"]] if h_stats and v_stats else [],
        limit_deg,
    )
    display = [
        {"label": "弯曲度状态", "value": STATUS_TEXT[status]},
        {"label": "无效原因", "value": invalid or ""},
        {"label": "水平弯曲度 °", "value": format_spread_deg(h_stats)},
        {"label": "垂直弯曲度 °", "value": format_spread_deg(v_stats)},
        {"label": "X 中位", "value": "" if center_x is None else f"{center_x:.4f} m"},
        {"label": "Y 中位", "value": "" if center_y is None else f"{center_y:.4f} m"},
    ]
    summary = {
        "kind": "bend",
        "status": status,
        "invalid_reason": invalid or "",
        "theta_h": format_spread_deg(h_stats),
        "theta_v": format_spread_deg(v_stats),
        "center_x_m": center_x,
        "center_y_m": center_y,
        "limit_deg": limit_deg,
    }
    return {
        "ok": status != "INVALID",
        "kind": "bend",
        "display": display,
        "frames": frame_rows,
        "meshes": [],
        "summary": summary,
        "bend_status": status,
    }


def eval_target(
    rows: Sequence[dict[str, Any]],
    roi: dict[str, Any],
    *,
    ref_frame: int,
    d_gt_mm: float,
    limit_pct: float | None,
    wave_x_pct: float,
    angle_limit_deg: float | None,
    bend_limit_deg: float | None,
    settings: dict[str, Any],
) -> dict[str, Any]:
    ranging = eval_ranging(
        rows,
        roi,
        d_gt_mm=d_gt_mm,
        limit_pct=limit_pct,
        settings=settings,
        params=ransac_params(settings, "ranging_accuracy"),
    )
    wave = eval_wave(
        rows,
        roi,
        wave_x_pct=wave_x_pct,
        settings=settings,
        params=ransac_params(settings, "ranging_accuracy"),
    )
    angle = eval_plane_fit_angle(
        rows,
        roi,
        ransac_params(settings, "plane_fit_angle"),
        limit_deg=angle_limit_deg,
    )
    bend = eval_bend(
        rows,
        roi,
        ref_frame=ref_frame,
        limit_deg=bend_limit_deg,
        settings=settings,
        params=ransac_params(settings, "plane_bend"),
    )
    display = [{"label": "测距准度", "value": ""}] + ranging["display"]
    display += [{"label": "波动", "value": ""}] + wave["display"]
    display += [{"label": "平面拟合角度", "value": ""}] + angle["display"]
    display += [{"label": "水平/垂直弯曲度", "value": ""}] + bend["display"]
    summary = {"kind": "target"}
    for prefix, block in (
        ("ranging", ranging),
        ("wave", wave),
        ("angle", angle),
        ("bend", bend),
    ):
        for key, value in block["summary"].items():
            if key == "kind":
                continue
            summary[f"{prefix}_{key}"] = value
    meshes = list(ranging.get("meshes") or [])
    meshes.extend(angle.get("meshes") or [])
    return {
        "ok": True,
        "kind": "target",
        "display": display,
        "frames": bend["frames"],
        "meshes": meshes,
        "summary": summary,
    }


def eval_temp_noise(
    catalog: Catalog,
    scenes: Sequence[tuple[str, str]],
    roi: dict[str, Any],
    settings: dict[str, Any],
) -> dict[str, Any]:
    min_samples = int((settings.get("temp_noise") or {}).get("min_samples", 2))
    scene_rows = []
    for module, scene in scenes:
        clouds = scene_clouds(catalog, module, scene)
        selected = apply_roi(clouds, roi)
        medians = []
        frames = []
        for row in selected:
            xyz = row["xyz"]
            if xyz.shape[0] == 0:
                frames.append({"frame": row["index"], "stamp": row["stamp"], "median_z_mm": None})
                continue
            median_m = float(np.median(xyz[:, 2]))
            medians.append(median_m)
            frames.append({"frame": row["index"], "stamp": row["stamp"], "median_z_mm": median_m * 1000.0})
        noise_mm = None
        if len(medians) >= min_samples:
            noise_mm = population_std(medians) * 1000.0
        scene_rows.append(
            {
                "module": module,
                "scene": scene,
                "temp_noise_mm": noise_mm,
                "frames_used": len(medians),
                "frames": frames,
            }
        )
    display = []
    for row in scene_rows:
        label = f"{row['module']} / {row['scene']}"
        value = "帧数不足" if row["temp_noise_mm"] is None else f"{row['temp_noise_mm']:.3f} mm"
        display.append({"label": label, "value": value})
    summary = {
        "kind": "temp_noise",
        "scene_count": len(scene_rows),
    }
    for row in scene_rows:
        summary[f"{row['module']}/{row['scene']}"] = row["temp_noise_mm"]
    frames_out = scene_rows[0]["frames"] if len(scene_rows) == 1 else []
    return {
        "ok": True,
        "kind": "temp_noise",
        "display": display,
        "frames": frames_out,
        "scenes": [
            {
                "module": row["module"],
                "scene": row["scene"],
                "temp_noise_mm": row["temp_noise_mm"],
                "frames_used": row["frames_used"],
            }
            for row in scene_rows
        ],
        "meshes": [],
        "summary": summary,
    }


def attach_display(summary: dict[str, Any], display: list[dict[str, str]]) -> dict[str, Any]:
    out = dict(summary)
    out["display_json"] = json.dumps(display, ensure_ascii=False)
    return out


def save_result(
    scene_dir: Path,
    kind: str,
    summary: dict[str, Any],
    frames: Sequence[dict[str, Any]] | None,
    display: list[dict[str, str]],
) -> str:
    prefix = PREFIX[kind]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{prefix}{stamp}.xlsx"
    path = scene_dir / name
    payload = attach_display(summary, display)
    wb = Workbook()
    sheet = wb.active
    sheet.title = "Summary"
    sheet.append(["key", "value"])
    for key, value in payload.items():
        sheet.append([key, "" if value is None else value])
    if frames:
        frame_sheet = wb.create_sheet("Frames")
        headers = list(frames[0].keys())
        frame_sheet.append(headers)
        for row in frames:
            frame_sheet.append(["" if row.get(header) is None else row.get(header) for header in headers])
    wb.save(path)
    return name


def list_results(scene_dir: Path) -> list[dict[str, Any]]:
    found = []
    if not scene_dir.is_dir():
        return found
    prefixes = tuple(PREFIX.values())
    for path in scene_dir.glob("*.xlsx"):
        if not path.name.startswith(prefixes):
            continue
        kind = next(key for key, prefix in PREFIX.items() if path.name.startswith(prefix))
        found.append(
            {
                "name": path.name,
                "kind": kind,
                "label": KIND_LABEL[kind],
                "mtime": path.stat().st_mtime,
            }
        )
    found.sort(key=lambda item: item["mtime"], reverse=True)
    return found


def resolve_result(scene_dir: Path, name: str) -> Path:
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError("结果文件名无效")
    if not name.lower().endswith(".xlsx"):
        raise ValueError("结果文件名无效")
    if not any(name.startswith(prefix) for prefix in PREFIX.values()):
        raise ValueError("结果文件名无效")
    path = (scene_dir / name).resolve()
    if scene_dir.resolve() not in path.parents:
        raise ValueError("结果文件名无效")
    if not path.is_file():
        raise FileNotFoundError(name)
    return path


def load_result(path: Path) -> dict[str, Any]:
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        summary_sheet = wb["Summary"] if "Summary" in wb.sheetnames else wb[wb.sheetnames[0]]
        rows = summary_sheet.iter_rows(values_only=True)
        next(rows, None)
        summary: dict[str, Any] = {}
        for row in rows:
            if not row or row[0] in (None, ""):
                continue
            summary[str(row[0])] = row[1]
        frames = []
        if "Frames" in wb.sheetnames:
            frame_sheet = wb["Frames"]
            frame_iter = frame_sheet.iter_rows(values_only=True)
            headers = [str(cell) for cell in (next(frame_iter, ()) or []) if cell is not None]
            for row in frame_iter:
                if not row or all(cell is None for cell in row):
                    continue
                frames.append({headers[i]: row[i] if i < len(row) else None for i in range(len(headers))})
    finally:
        wb.close()
    display = []
    raw_display = summary.get("display_json")
    if isinstance(raw_display, str) and raw_display.strip():
        try:
            parsed = json.loads(raw_display)
            if isinstance(parsed, list):
                display = parsed
        except json.JSONDecodeError:
            display = []
    if not display:
        display = [
            {"label": key, "value": "" if value is None else str(value)}
            for key, value in summary.items()
            if key != "display_json"
        ]
    return {"name": path.name, "display": display, "frames": frames, "summary": summary}
