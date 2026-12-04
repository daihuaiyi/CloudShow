"""Scan Data/{module}/{scene}/*.xyz into an in-memory catalog."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_STAMP_RE = re.compile(r"(\d+)")


@dataclass(frozen=True)
class FrameInfo:
    index: int
    stamp: str
    path: Path


@dataclass
class Catalog:
    root: Path
    scenes: dict[tuple[str, str], list[FrameInfo]]

    def to_json(self) -> dict[str, Any]:
        modules: dict[str, Any] = {}
        for (module, scene), frames in sorted(self.scenes.items()):
            node = modules.setdefault(module, {})
            node[scene] = {
                "frames": [{"index": fr.index, "stamp": fr.stamp} for fr in frames],
                "frame_count": len(frames),
            }
        return {
            "data_root": str(self.root),
            "modules": modules,
        }

    def get(self, module: str, scene: str) -> list[FrameInfo]:
        frames = self.scenes.get((module, scene))
        if not frames:
            raise KeyError(f"未找到场景 {module}/{scene}")
        return frames

    def scene_dir(self, module: str, scene: str) -> Path:
        return self.get(module, scene)[0].path.parent

    def frame(self, module: str, scene: str, index: int) -> FrameInfo:
        frames = self.get(module, scene)
        if index < 0 or index >= len(frames):
            raise KeyError(f"帧 {index} 超出范围")
        return frames[index]


def _stamp_key(path: Path) -> tuple[int, str]:
    nums = _STAMP_RE.findall(path.stem)
    stamp = int(nums[-1]) if nums else 0
    return stamp, path.name.lower()


def scan_catalog(root: Path | str) -> Catalog:
    """Index immediate module folders and their scene folders."""
    root = Path(root)
    scenes: dict[tuple[str, str], list[FrameInfo]] = {}
    if not root.is_dir():
        return Catalog(root=root, scenes=scenes)
    for module_dir in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
        for scene_dir in sorted((p for p in module_dir.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
            files = [p for p in scene_dir.iterdir() if p.is_file() and p.suffix.lower() == ".xyz"]
            if not files:
                continue
            files.sort(key=_stamp_key)
            frames = [
                FrameInfo(index=i, stamp=str(_stamp_key(path)[0]), path=path)
                for i, path in enumerate(files)
            ]
            scenes[(module_dir.name, scene_dir.name)] = frames
    return Catalog(root=root.resolve(), scenes=scenes)
