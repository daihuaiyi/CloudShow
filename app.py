"""Local point-cloud browser and XYZ scene metrics."""

from __future__ import annotations

import argparse
import math
import webbrowser
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from flask import Flask, jsonify, render_template, request, send_file

from catalog import Catalog, scan_catalog
from evaluate import (
    KIND_LABEL,
    eval_bend,
    eval_plane_fit_angle,
    eval_ranging,
    eval_target,
    eval_wave,
    list_results,
    load_result,
    ransac_params,
    resolve_result,
    save_result,
    scene_clouds,
)
from geometry import parse_roi
from loader import cloud_columns, downsample, load_xyz

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = PACKAGE_DIR / "config.yaml"

Z_AXIS_MAX_FLOOR_M = 0.5
AXIS_PAD_FRAC = 0.05
AXIS_PAD_MIN_M = 0.01

app = Flask(__name__)
_settings: dict[str, Any] = {}
_catalog: Catalog | None = None
_bounds_cache: dict[tuple[str, str, bool], dict[str, Any]] = {}


def load_settings(config_path: Path) -> dict[str, Any]:
    config_path = Path(config_path).resolve()
    with config_path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    base = config_path.parent

    def resolve(value: Any, default: str) -> str:
        raw = value if value else default
        path = Path(str(raw))
        if not path.is_absolute():
            path = (base / path).resolve()
        return str(path)

    data["data_root"] = resolve(data.get("data_root"), "Data")
    data["host"] = str(data.get("host") or "127.0.0.1")
    data["port"] = int(data.get("port") or 8765)
    data["max_points"] = int(data.get("max_points") or 50000)
    data["bounds_percentile_low"] = float(data.get("bounds_percentile_low") or 2)
    data["bounds_percentile_high"] = float(data.get("bounds_percentile_high") or 98)
    data["bounds_exclude_frame_span_ratio"] = float(data.get("bounds_exclude_frame_span_ratio") or 3)
    data["_config_path"] = str(config_path)
    return data


def _pad_axis(lo: float, hi: float, *, is_z: bool = False) -> list[float]:
    span = max(hi - lo, 0.0)
    pad = max(span * AXIS_PAD_FRAC, AXIS_PAD_MIN_M)
    hi_p = hi + pad
    if is_z:
        hi_p = max(hi_p, Z_AXIS_MAX_FLOOR_M)
    return [lo - pad, hi_p]


def _aspect(x_range: list[float], y_range: list[float], z_range: list[float]) -> dict[str, float]:
    sx = max(x_range[1] - x_range[0], 1e-9)
    sy = max(y_range[1] - y_range[0], 1e-9)
    sz = max(z_range[1] - z_range[0], 1e-9)
    max_span = max(sx, sy, sz)
    return {"x": sx / max_span, "y": sy / max_span, "z": sz / max_span}


def _frame_percentile(cloud: np.ndarray, low: float, high: float) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]] | None:
    if cloud.shape[0] == 0:
        return None
    lo = np.percentile(cloud, low, axis=0)
    hi = np.percentile(cloud, high, axis=0)
    return (float(lo[0]), float(hi[0])), (float(lo[1]), float(hi[1])), (float(lo[2]), float(hi[2]))


def compute_bounds(module: str, scene: str, *, full: bool) -> dict[str, Any]:
    assert _catalog is not None
    key = (module, scene, full)
    cached = _bounds_cache.get(key)
    if cached is not None:
        return cached
    frames = _catalog.get(module, scene)
    if full:
        parts = []
        for frame in frames:
            cloud = load_xyz(frame.path)
            if cloud.shape[0]:
                parts.append(cloud)
        if not parts:
            payload = {"method": "full", "x": None, "y": None, "z": None, "aspectratio": None}
        else:
            stacked = np.vstack(parts)
            x_range = _pad_axis(float(stacked[:, 0].min()), float(stacked[:, 0].max()))
            y_range = _pad_axis(float(stacked[:, 1].min()), float(stacked[:, 1].max()))
            z_range = _pad_axis(float(stacked[:, 2].min()), float(stacked[:, 2].max()), is_z=True)
            payload = {
                "method": "full",
                "x": x_range,
                "y": y_range,
                "z": z_range,
                "aspectratio": _aspect(x_range, y_range, z_range),
                "frame_count": len(frames),
            }
    else:
        low = float(_settings["bounds_percentile_low"])
        high = float(_settings["bounds_percentile_high"])
        per_frame = []
        for frame in frames:
            box = _frame_percentile(load_xyz(frame.path), low, high)
            if box is None:
                continue
            span = max(box[0][1] - box[0][0], box[1][1] - box[1][0], box[2][1] - box[2][0], 1e-9)
            per_frame.append((frame.index, box, span))
        if not per_frame:
            payload = {"method": "robust", "x": None, "y": None, "z": None, "aspectratio": None}
        else:
            span_med = float(np.median([item[2] for item in per_frame]))
            ratio = float(_settings["bounds_exclude_frame_span_ratio"])
            used = [item for item in per_frame if item[2] <= span_med * ratio] or per_frame
            x_lo = float(np.median([item[1][0][0] for item in used]))
            x_hi = float(np.median([item[1][0][1] for item in used]))
            y_lo = float(np.median([item[1][1][0] for item in used]))
            y_hi = float(np.median([item[1][1][1] for item in used]))
            z_lo = float(np.median([item[1][2][0] for item in used]))
            z_hi = float(np.median([item[1][2][1] for item in used]))
            x_range = _pad_axis(x_lo, x_hi)
            y_range = _pad_axis(y_lo, y_hi)
            z_range = _pad_axis(z_lo, z_hi, is_z=True)
            payload = {
                "method": "robust",
                "x": x_range,
                "y": y_range,
                "z": z_range,
                "aspectratio": _aspect(x_range, y_range, z_range),
                "frame_count": len(frames),
                "used_frame_count": len(used),
            }
    _bounds_cache[key] = payload
    return payload


def _enabled_kinds() -> list[dict[str, Any]]:
    order = ("ranging", "wave", "plane_fit_angle", "bend", "target")
    return [{"id": kind, "label": KIND_LABEL[kind]} for kind in order]


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items() if key != "inlier_xyz"}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, np.ndarray):
        return _jsonable(value.tolist())
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (np.integer, int)):
        return int(value)
    return value


def _body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("请求体须为 JSON")
    return data


def _scene_from_body(body: dict[str, Any]) -> tuple[str, str, int]:
    module = str(body.get("module") or "").strip()
    scene = str(body.get("scene") or "").strip()
    if not module or not scene:
        raise ValueError("请选择模组和场景")
    ref = int(body.get("ref_frame") or 0)
    return module, scene, ref


def _optional_limit(value: Any) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("门限须为数字") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError("门限须大于等于 0")
    return number


def run_evaluation(body: dict[str, Any]) -> dict[str, Any]:
    assert _catalog is not None
    kind = str(body.get("kind") or "")
    enabled = {item["id"] for item in _enabled_kinds()}
    if kind not in enabled:
        raise ValueError("该评估未启用")
    module, scene, ref_frame = _scene_from_body(body)
    save = bool(body.get("save"))
    rows = scene_clouds(_catalog, module, scene)
    if kind == "plane_fit_angle":
        result = eval_plane_fit_angle(
            rows,
            parse_roi(body.get("roi")),
            ransac_params(_settings, "plane_fit_angle"),
            limit_deg=_optional_limit(body.get("angle_limit_deg")),
        )
    elif kind == "ranging":
        result = _run_ranging(rows, body, ref_frame)
    elif kind == "wave":
        result = eval_wave(
            rows,
            parse_roi(body.get("roi")),
            wave_x_pct=_wave(body.get("wave_x_pct")),
            settings=_settings,
            params=ransac_params(_settings, "ranging_accuracy"),
        )
    elif kind == "bend":
        result = eval_bend(
            rows,
            parse_roi(body.get("roi")),
            ref_frame=ref_frame,
            limit_deg=_optional_limit(body.get("bend_limit_deg")),
            settings=_settings,
            params=ransac_params(_settings, "plane_bend"),
        )
    elif kind == "target":
        result = eval_target(
            rows,
            parse_roi(body.get("roi")),
            ref_frame=ref_frame,
            d_gt_mm=_positive(body.get("d_gt_mm"), "实际距离"),
            limit_pct=_optional_limit(body.get("limit_pct")),
            wave_x_pct=_wave(body.get("wave_x_pct")),
            angle_limit_deg=_optional_limit(body.get("angle_limit_deg")),
            bend_limit_deg=_optional_limit(body.get("bend_limit_deg")),
            settings=_settings,
        )
    else:
        raise ValueError("未知评估类型")
    if save:
        result["xlsx"] = save_result(
            _catalog.scene_dir(module, scene),
            kind,
            result.get("summary") or {"kind": kind},
            result.get("frames") or [],
            result.get("display") or [],
        )
    return result


def _fit_call(section: str) -> dict[str, Any]:
    params = ransac_params(_settings, section)
    return {
        "min_fit_points": params["min_fit_points"],
        "dist_thresh_m": params["dist_thresh_m"],
        "max_iter": params["max_iter"],
        "min_inlier_ratio": params["min_inlier_ratio"],
        "rng_seed": 12345,
    }


def _positive(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须大于 0") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label}必须大于 0")
    return number


def _wave(value: Any) -> float:
    default = float((_settings.get("ranging_accuracy") or {}).get("wave_x_pct", 1))
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("波动 X 须大于等于 0") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError("波动 X 须大于等于 0")
    return number


def _run_ranging(rows: list[dict[str, Any]], body: dict[str, Any], ref_frame: int) -> dict[str, Any]:
    del ref_frame
    return eval_ranging(
        rows,
        parse_roi(body.get("roi")),
        d_gt_mm=_positive(body.get("d_gt_mm"), "实际距离"),
        limit_pct=_optional_limit(body.get("limit_pct")),
        settings=_settings,
        params=ransac_params(_settings, "ranging_accuracy"),
    )


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/catalog")
def api_catalog():
    assert _catalog is not None
    return jsonify(_catalog.to_json())


@app.get("/api/config")
def api_config():
    ranging = _settings.get("ranging_accuracy") or {}
    bend = _settings.get("plane_bend") or {}
    return jsonify(
        {
            "kinds": _enabled_kinds(),
            "max_points": _settings["max_points"],
            "ranging": {
                "origin_m": ranging.get("origin_m"),
                "wave_x_pct": ranging.get("wave_x_pct", 1),
                "min_frames": ranging.get("min_frames", 10),
            },
            "bend": {"min_frames": bend.get("min_frames", 10)},
        }
    )


@app.get("/api/frame")
def api_frame():
    assert _catalog is not None
    module = request.args.get("module", "")
    scene = request.args.get("scene", "")
    try:
        index = int(request.args.get("frame", "0"))
        frame = _catalog.frame(module, scene, index)
    except (KeyError, ValueError) as exc:
        return jsonify(error=str(exc)), 404
    cloud = downsample(load_xyz(frame.path), int(_settings["max_points"]))
    payload = cloud_columns(cloud)
    payload.update(
        {
            "frame": frame.index,
            "stamp": frame.stamp,
            "count": int(cloud.shape[0]),
            "frame_count": len(_catalog.get(module, scene)),
        }
    )
    return jsonify(payload)


@app.get("/api/bounds")
def api_bounds():
    module = request.args.get("module", "")
    scene = request.args.get("scene", "")
    full = request.args.get("full", "0") in ("1", "true", "yes")
    try:
        payload = compute_bounds(module, scene, full=full)
    except KeyError as exc:
        return jsonify(error=str(exc)), 404
    return jsonify(payload)


@app.post("/api/eval")
def api_eval():
    try:
        result = run_evaluation(_body())
    except FileNotFoundError as exc:
        return jsonify(error=str(exc)), 404
    except (KeyError, ValueError) as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(_jsonable(result))


@app.get("/api/results")
def api_results():
    assert _catalog is not None
    module = request.args.get("module", "")
    scene = request.args.get("scene", "")
    try:
        scene_dir = _catalog.scene_dir(module, scene)
    except KeyError as exc:
        return jsonify(error=str(exc)), 404
    return jsonify(files=list_results(scene_dir))


@app.get("/api/results/file")
def api_result_file():
    assert _catalog is not None
    module = request.args.get("module", "")
    scene = request.args.get("scene", "")
    name = request.args.get("name", "")
    download = request.args.get("download", "0") in ("1", "true", "yes")
    try:
        path = resolve_result(_catalog.scene_dir(module, scene), name)
    except FileNotFoundError as exc:
        return jsonify(error=str(exc)), 404
    except (KeyError, ValueError) as exc:
        return jsonify(error=str(exc)), 400
    if download:
        return send_file(path, as_attachment=True, download_name=path.name)
    try:
        payload = load_result(path)
    except OSError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(_jsonable(payload))


def main(argv: list[str] | None = None) -> None:
    global _settings, _catalog
    parser = argparse.ArgumentParser(description="CloudShow 点云浏览")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    _settings = load_settings(Path(args.config))
    if args.host:
        _settings["host"] = args.host
    if args.port:
        _settings["port"] = args.port
    _catalog = scan_catalog(_settings["data_root"])
    _bounds_cache.clear()
    host = _settings["host"]
    port = int(_settings["port"])
    if not args.no_browser:
        webbrowser.open(f"http://{host}:{port}")
    app.run(host=host, port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
