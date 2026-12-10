"""Console image inventory and read-only access to the packaged map assets."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

from .map import MapCatalog

IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
_TILE = re.compile(r"([0-9]+)/([0-9]+)/([0-9]+)\.jpg")
_OVERLAY = re.compile(r"([0-9]+)_(panel|B|floor_(-?[0-9]+)_([0-9]+)|gravity_([0-9]+))/([0-9]+)_([0-9]+)\.png")
_SEGMENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


class MapImageError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class MapImages:
    def __init__(self, maps_root: Path) -> None:
        self._shared = maps_root.resolve() / "shared"

    def resolve(self, kind: str, relative: str) -> tuple[Path, str]:
        if kind not in ("tiles", "overlays") or not isinstance(relative, str):
            raise MapImageError(400, "地图图片路径无效")
        relative = unquote(relative)
        segments = relative.split("/")
        if not all(_SEGMENT.fullmatch(segment) and ".." not in segment for segment in segments):
            raise MapImageError(400, "地图图片路径无效")
        mime = IMAGE_TYPES.get(Path(segments[-1]).suffix.lower())
        if mime is None:
            raise MapImageError(400, "地图资源必须是图片")

        root = self._shared / kind
        target = root.joinpath(*segments)
        try:
            resolved_root = root.resolve()
            resolved = target.resolve()
            if resolved_root != root or not resolved.is_relative_to(resolved_root) or resolved != target:
                raise MapImageError(403, "地图图片路径不可访问")
            if not resolved.is_file():
                raise MapImageError(404, "未找到地图图片")
        except (OSError, RuntimeError, ValueError):
            raise MapImageError(403, "地图图片路径不可访问") from None
        return resolved, mime

    def inventory(self, catalog: MapCatalog) -> dict:
        """Use the on-disk sparse index and the stitch export's overlay naming convention."""
        tiles: dict[int, list[list[int]]] = {}
        tile_root = self._shared / "tiles"
        for path in sorted(tile_root.glob("*/*/*.jpg")):
            if match := _TILE.fullmatch(path.relative_to(tile_root).as_posix()):
                z, x, y = map(int, match.groups())
                tiles.setdefault(z, []).append([x, y])

        scenes = {scene.state_id: scene for scene in catalog.placement.scenes}
        floor_names = {
            (layer["state_id"], layer["level"]): layer.get("floor_name")
            for layer in catalog.layers if layer.get("floor_id")
        }
        overlays: dict[str, dict] = {}
        size = catalog.placement.meta.tile_px
        overlay_root = self._shared / "overlays"
        for path in sorted(overlay_root.glob("*/*.png")):
            relative = path.relative_to(overlay_root).as_posix()
            match = _OVERLAY.fullmatch(relative)
            if match is None:
                continue
            state, kind, depth, floor, gravity, x, y = match.groups()
            state_id = int(state)
            scene = scenes.get(state_id)
            if scene is None:
                continue
            level = f"{depth}/{floor}" if floor is not None else None
            layer_type = "floor" if level else "gravity" if gravity else "surface"
            label = floor_names.get((state_id, level)) or level or ("反重力" if gravity else scene.name)
            overlay = overlays.setdefault(path.parent.name, {
                "id": path.parent.name, "state_id": state_id, "kind": layer_type,
                "level": level, "floor_id": floor, "gravity_type": int(gravity) if gravity else None,
                "label": label, "default_on": layer_type == "surface", "images": [],
            })
            left, top = int(x) * size, int(y) * size
            overlay["images"].append({"path": relative, "box": [left, top, left + size, top + size]})
        return {"tiles": tiles, "overlays": sorted(overlays.values(), key=lambda layer: not layer["default_on"])}
