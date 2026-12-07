"""安全本地素材托管，供控制台上传和读取头像等图片。

宿主注入独立的插件数据目录，本模块仅管理其下的 assets 目录。
上层负责鉴权和 HTTP 响应包裹，业务数据仅保存 asset:// 引用。
素材以原始字节的内容哈希命名，发布后始终保留既有字节。
"""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Literal, TypedDict

MIB = 1024 * 1024
DEFAULT_UPLOAD_MIB = 50


def base64_length(size: int) -> int:
    """Return the padded Base64 length for raw image bytes."""
    return 4 * ((size + 2) // 3)

_IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}
_UPLOAD_NAME = re.compile(r"[\w-][\w.-]{0,254}")
_ASSET_NAME = re.compile(r"[0-9a-f]{16}\.(png|jpg|webp)")
_DEVICE_NAME = re.compile(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]")

AssetErrorCode = Literal[
    "INVALID_ASSET", "INVALID_ASSET_NAME", "ASSET_NOT_FOUND", "ASSET_HASH_COLLISION"
]
_ERROR_STATUS: dict[AssetErrorCode, int] = {
    "INVALID_ASSET": 400,
    "INVALID_ASSET_NAME": 400,
    "ASSET_NOT_FOUND": 404,
    "ASSET_HASH_COLLISION": 409,
}


class AssetUpload(TypedDict):
    """上传成功字段，名称和引用只依赖原始字节及其实际图片格式。"""

    asset_name: str
    asset_url: str
    content_hash: str
    size_bytes: int


class AssetDownload(TypedDict):
    """读取成功字段，data_url 供调用方解码为图片。"""

    filename: str
    mime_type: str
    content_hash: str
    size_bytes: int
    data_url: str


class AssetError(Exception):
    """可预期的素材业务错误，提供状态码、业务码与面向用户的中文提示。"""

    def __init__(self, code: AssetErrorCode, message: str) -> None:
        """接收契约内的错误码和固定提示，消息中不拼入输入值或磁盘路径。"""
        super().__init__(message)
        self.status_code = _ERROR_STATUS[code]
        self.code = code
        self.message = message

    def to_error_dict(self) -> dict[str, str]:
        """返回路由业务错误字典，由 HTTP 边界添加 status 字段。"""
        return {"code": self.code, "message": self.message}


def _image_mime_type(data: bytes) -> str | None:
    """按契约识别 PNG、JPEG 和 WebP 文件头，未知文件头返回 None。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _decode_upload(
    filename: str, mime_type: str, data_base64: str, max_bytes: int | None,
) -> tuple[bytes, str]:
    """检查原始文件名和图片声明，返回原始字节及归一化的扩展名。"""
    if (
        not isinstance(filename, str)
        or not _UPLOAD_NAME.fullmatch(filename)
        or ".." in filename
        or _DEVICE_NAME.fullmatch(filename.split(".", 1)[0].upper())
    ):
        raise AssetError("INVALID_ASSET", "上传文件名不合法")
    extension = filename.rpartition(".")[2].lower()
    if "." not in filename or extension not in _IMAGE_TYPES or mime_type != _IMAGE_TYPES[extension]:
        raise AssetError("INVALID_ASSET", "图片扩展名与声明类型必须匹配，仅支持 PNG、JPEG 和 WebP")

    # 先检查字符串长度，避免 Base64 解码产生更多内存分配。
    if not isinstance(data_base64, str) or not data_base64:
        raise AssetError("INVALID_ASSET", "请提供不带 data: 前缀的 Base64 图片内容")
    if max_bytes and len(data_base64) > base64_length(max_bytes):
        raise _size_error(max_bytes)
    try:
        data = base64.b64decode(data_base64, validate=True)
    except (binascii.Error, ValueError):
        raise AssetError("INVALID_ASSET", "图片的 Base64 编码无效") from None

    # 同一 Base64 字符数可对应不同的尾部字节数，因此仍以解码结果为准。
    if max_bytes and len(data) > max_bytes:
        raise _size_error(max_bytes)
    if _image_mime_type(data) != mime_type:
        raise AssetError("INVALID_ASSET", "图片文件头与声明类型不符")
    return data, "jpg" if extension == "jpeg" else extension


def _size_error(max_bytes: int) -> AssetError:
    limit = f"{max_bytes // MIB} MiB" if max_bytes % MIB == 0 else f"{max_bytes} 字节"
    return AssetError("INVALID_ASSET", f"图片大小不能超过 {limit}")


def _is_reparse_point(info: os.stat_result) -> bool:
    """识别 Windows 重解析点，包括目录联接和符号链接。"""
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


class AssetStore:
    """在宿主控制的插件数据目录中存取不可变素材。

    上传和读取为同步方法，异步控制台可在线程中调用。文件系统目录由
    宿主控制，请求只能选用校验过的名称，不能创建目录或文件链接。
    """

    def __init__(
        self, data_dir: str | os.PathLike[str], *, max_upload_bytes: int | None = DEFAULT_UPLOAD_MIB * MIB,
    ) -> None:
        """首次保存时创建素材目录。非正数和 None 表示不限制上传。"""
        self.max_upload_bytes = max_upload_bytes if max_upload_bytes and max_upload_bytes > 0 else None
        try:
            self._root = Path(data_dir).resolve() / "assets"
        except (OSError, RuntimeError, TypeError, ValueError):
            raise RuntimeError("无法定位插件素材目录") from None

    def _checked_path(self, name: str, invalid_code: AssetErrorCode) -> Path:
        """确认已校验的名称指向素材根内的直接子项，并拒绝目录和目标链接。"""
        target = self._root / name
        try:
            root = self._root.resolve()
            resolved_target = target.resolve()
        except RuntimeError:
            raise AssetError(invalid_code, "素材路径不合法") from None
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise AssetError(invalid_code, "素材路径不合法") from None
            raise
        # 素材根和目标都不得重定向，连指向素材根内部的别名也不接受。
        if root != self._root or resolved_target.parent != root or resolved_target != target:
            raise AssetError(invalid_code, "素材路径不合法")
        for path in (root, target):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info):
                raise AssetError(invalid_code, "素材路径不合法")
        return target

    @staticmethod
    def _read_bytes(path: Path, limit: int | None, invalid_code: AssetErrorCode) -> bytes:
        """限定读取字节数，仅从打开后身份与预检查一致的普通文件读取。"""
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info):
            raise AssetError(invalid_code, "素材路径不合法")
        if not stat.S_ISREG(info.st_mode):
            raise FileNotFoundError

        def open_regular_file(filename: str, flags: int) -> int:
            # 支持时禁止跟随链接，并避免文件被替换为管道时阻塞打开。
            flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            return os.open(filename, flags)

        try:
            with open(path, "rb", opener=open_regular_file) as file:
                opened = os.fstat(file.fileno())
                if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                    raise AssetError(invalid_code, "素材路径不合法")
                return file.read() if limit is None else file.read(limit)
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise AssetError(invalid_code, "素材路径不合法") from None
            raise

    def _matches_existing(self, target: Path, size: int, content_hash: str) -> bool:
        """不存在时返回 False，完整哈希一致时复用，否则报告短哈希冲突。"""
        try:
            # 读至比上传文件多一个字节即可识别长度不符，避免读入任意大小的文件。
            existing = self._read_bytes(target, size + 1, "INVALID_ASSET")
        except FileNotFoundError:
            return False
        if len(existing) != size or hashlib.sha256(existing).hexdigest() != content_hash:
            raise AssetError("ASSET_HASH_COLLISION", "素材短名称发生冲突，原素材已保留")
        return True

    def _publish(self, target: Path, data: bytes, content_hash: str) -> None:
        """写好临时文件后原子发布；并发同名时验证先发布的文件。"""
        staging: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=self._root, prefix=".upload-", delete=False) as file:
                staging = Path(file.name)
                file.write(data)
                file.flush()
                os.fsync(file.fileno())

            # 先关闭临时文件再发布。Windows 的重命名和 POSIX 的硬链接均
            # 原子创建目标名，并在已有同名文件时失败，杜绝覆盖或读取半成品。
            self._checked_path(target.name, "INVALID_ASSET")
            try:
                if os.name == "nt":
                    os.rename(staging, target)
                else:
                    os.link(staging, target)
            except FileExistsError:
                self._checked_path(target.name, "INVALID_ASSET")
                if not self._matches_existing(target, len(data), content_hash):
                    raise RuntimeError("已占用的素材名称无法读取") from None
        finally:
            if staging is not None:
                staging.unlink(missing_ok=True)

    def upload(self, filename: str, mime_type: str, data_base64: str) -> AssetUpload:
        """接收原始文件名、声明 MIME 和裸 Base64，返回已发布素材的四个字段。"""
        data, extension = _decode_upload(filename, mime_type, data_base64, self.max_upload_bytes)
        content_hash = hashlib.sha256(data).hexdigest()
        asset_name = f"{content_hash[:16]}.{extension}"
        try:
            target = self._checked_path(asset_name, "INVALID_ASSET")
            if not self._matches_existing(target, len(data), content_hash):
                self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
                self._checked_path(asset_name, "INVALID_ASSET")
                self._publish(target, data, content_hash)
        except OSError:
            # 真实磁盘故障由上层统一转为 500，不能透出系统异常中的绝对路径。
            raise RuntimeError("素材保存失败，请检查存储状态") from None
        return AssetUpload(
            asset_name=asset_name,
            asset_url=f"asset://{asset_name}",
            content_hash=content_hash,
            size_bytes=len(data),
        )

    def get(self, name: str) -> AssetDownload:
        """接收不带前缀的素材名，返回文件名、类型、哈希、大小与 data_url。"""
        if not isinstance(name, str) or not _ASSET_NAME.fullmatch(name):
            raise AssetError("INVALID_ASSET_NAME", "请提供不带路径或前缀的有效素材名")
        try:
            path = self._checked_path(name, "INVALID_ASSET_NAME")
            data = self._read_bytes(path, None, "INVALID_ASSET_NAME")
        except FileNotFoundError:
            raise AssetError("ASSET_NOT_FOUND", "未找到该素材") from None
        except OSError:
            raise RuntimeError("素材读取失败，请检查存储状态") from None

        mime_type = _IMAGE_TYPES[name.rpartition(".")[2]]
        content_hash = hashlib.sha256(data).hexdigest()
        # 只回传符合所请求名称的图片，避免误改文件污染前端的持久缓存。
        if _image_mime_type(data) != mime_type or content_hash[:16] != name[:16]:
            raise RuntimeError("已保存的素材内容与名称不符")
        return AssetDownload(
            filename=name,
            mime_type=mime_type,
            content_hash=content_hash,
            size_bytes=len(data),
            data_url=f"data:{mime_type};base64,{base64.b64encode(data).decode('ascii')}",
        )
