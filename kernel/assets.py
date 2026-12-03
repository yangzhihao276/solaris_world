"""本地不可变图片素材。宿主注入私有数据目录并负责接口鉴权。"""

import base64
import binascii
import hashlib
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile


_MAX_BYTES = 5 * 1024 * 1024
_MAX_ENCODED = 4 * ((_MAX_BYTES + 2) // 3)
_FILENAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,253}\.[A-Za-z]+")
_NAME = re.compile(r"[0-9a-f]{16}\.(?:png|jpg|webp)")
_MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}


class AssetError(Exception):
    """可由控制台映射为 HTTP 错误，消息中不包含宿主路径。"""

    def __init__(self, status_code: int, code: str):
        super().__init__(code)
        self.status_code = status_code
        self.code = code


def _format(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    return ""


class AssetManager:
    def __init__(self, data_dir: str | Path):
        self._root = Path(data_dir).resolve() / "assets"

    def _path(self, name: str, invalid_code: str) -> Path:
        # 两级检查：即使名称通过白名单，素材目录或末级文件也可能是链接。
        path = self._root / name
        if self._root.resolve() != self._root or path.resolve() != path or path.is_symlink():
            raise AssetError(400, invalid_code)
        return path

    def _read(self, path: Path, invalid_code: str) -> bytes:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise AssetError(400, invalid_code)
        with path.open("rb") as stream:
            # 在读取前校验打开的文件仍是已检查的普通文件。
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise AssetError(400, invalid_code)
            data = stream.read(min(info.st_size, _MAX_BYTES) + 1)
        if len(data) > _MAX_BYTES:
            raise AssetError(400, "INVALID_ASSET")
        return data

    def upload_asset(self, filename: str, mime_type: str, data_base64: str) -> dict:
        # 原文件名只用于核对扩展名，永不拼入落盘路径。先查元数据，再分配解码缓冲区。
        if not isinstance(filename, str) or len(filename) > 255 or not _FILENAME.fullmatch(filename):
            raise AssetError(400, "INVALID_ASSET")
        ext = filename.rsplit(".", 1)[1].lower()
        if ext == "jpeg":
            ext = "jpg"
        if ext not in _MIME or mime_type != _MIME[ext]:
            raise AssetError(400, "INVALID_ASSET")
        # Base64 按三字节一组取整，因此相同编码长度也可能解出超限内容。
        # 编码长度先限流，再按真实字节数裁决，恰好 5 MiB 可接受。
        if not isinstance(data_base64, str) or len(data_base64) > _MAX_ENCODED:
            raise AssetError(400, "INVALID_ASSET")
        if len(data_base64) % 4 or data_base64.endswith("==="):
            raise AssetError(400, "INVALID_ASSET")
        try:
            data = base64.b64decode(data_base64, validate=True)
        except (ValueError, binascii.Error):
            raise AssetError(400, "INVALID_ASSET") from None
        if len(data) > _MAX_BYTES or _format(data) != ext:
            raise AssetError(400, "INVALID_ASSET")

        digest = hashlib.sha256(data).hexdigest()
        name = f"{digest[:16]}.{ext}"
        try:
            path = self._path(name, "INVALID_ASSET")
            self._root.mkdir(parents=True, exist_ok=True)
            # 同目录临时文件写完关闭后，以不替换目标的硬链接原子发布。
            # 多进程竞争时只有一个发布者；失败者按完整哈希区分复用与短名碰撞。
            with NamedTemporaryFile(dir=self._root, delete=False) as staging:
                temp = Path(staging.name)
                try:
                    staging.write(data)
                    staging.close()
                    try:
                        os.link(temp, path)
                    except FileExistsError:
                        existing = self._read(self._path(name, "INVALID_ASSET"), "INVALID_ASSET")
                        if hashlib.sha256(existing).hexdigest() != digest:
                            raise AssetError(409, "ASSET_HASH_COLLISION")
                finally:
                    staging.close()
                    temp.unlink()
        except (OSError, RuntimeError):
            raise AssetError(500, "ASSET_STORAGE_ERROR") from None
        return {"asset_name": name, "asset_url": f"asset://{name}",
                "content_hash": digest, "size_bytes": len(data)}

    def get_asset(self, name: str) -> dict:
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise AssetError(400, "INVALID_ASSET_NAME")
        try:
            data = self._read(self._path(name, "INVALID_ASSET_NAME"), "INVALID_ASSET_NAME")
        except FileNotFoundError:
            raise AssetError(404, "ASSET_NOT_FOUND") from None
        except (OSError, RuntimeError):
            raise AssetError(500, "ASSET_STORAGE_ERROR") from None
        ext = name.rsplit(".", 1)[1]
        digest = hashlib.sha256(data).hexdigest()
        if _format(data) != ext or digest[:16] != name[:16]:
            raise AssetError(400, "INVALID_ASSET")
        mime = _MIME[ext]
        encoded = base64.b64encode(data).decode("ascii")
        return {"filename": name, "mime_type": mime, "content_hash": digest,
                "size_bytes": len(data), "data_url": f"data:{mime};base64,{encoded}"}
