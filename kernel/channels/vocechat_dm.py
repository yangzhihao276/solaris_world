"""VoceChat 0.5.41 私聊发信。

所有角色共用 VoceChat 的出站 API 地址和一个 HTTP 连接池；AstrBot 平台的
8080/8081 是入站 webhook 端口。凭据、收件人和上传中间结果仅存在于当前调用。
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import re
from time import perf_counter
from typing import Any
from urllib.parse import unquote, urlsplit

import aiohttp

from ..contracts import ChannelCheckResult, LoggerProtocol
from ..logger import API_KEY_CONFIGURED, REDACTED
from ..models import ChannelBinding
from .base import BaseChannelAdapter


DEFAULT_VOCECHAT_BASE_URL = "http://localhost:3000"
_HANDSHAKE_TEXT = "【索拉里斯世界引擎】这是一条 VoceChat 私聊通道握手测试消息。"
_MAX_UID = 2**63 - 1
_BOT_UID_MISMATCH = "VoceChat Bot UID 与 API 密钥归属不一致"
_LOG = logging.getLogger(__name__)


class _ChannelError(Exception):
    """适合直接记录和返回的中文失败原因，不携带原始 HTTP 信息。"""

    def __init__(self, detail_zh: str, latency_ms: int = 0) -> None:
        """保留安全文案及实际请求耗时，未发请求时耗时为零。"""
        super().__init__(detail_zh)
        self.latency_ms = latency_ms


def _normalize_base_url(base_url: str) -> str:
    """校验部署地址；文档的 IP 占位值对应本机默认发信服务。"""
    value = base_url.strip()
    if value == "http://[IP]:3000":
        return DEFAULT_VOCECHAT_BASE_URL
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError("VoceChat 发信 API 地址格式不正确") from None
    if (
        parts.scheme not in {"http", "https"} or not parts.hostname
        or parts.username is not None or parts.password is not None
        or "?" in value or "#" in value or "\\" in value
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        raise ValueError("请填写不含凭据、查询参数或片段的 VoceChat HTTP(S) 发信 API 地址")
    if port in {8080, 8081} or "vocechat_webhook" in unquote(parts.path).casefold().split("/"):
        raise ValueError("请填写 VoceChat 发信 API 地址，入站 webhook 地址仅用于收信")
    return value.rstrip("/")


def _key_owner_uid(key: str) -> int | None:
    """读取 0.5.41 密钥中 32 字节签名后的 UID 声明，签名由服务端核验。"""
    try:
        claims = json.loads(bytes.fromhex(key)[32:])
    except (ValueError, RecursionError):
        return None
    uid = claims.get("uid") if isinstance(claims, dict) else None
    return uid if type(uid) is int and 1 <= uid <= _MAX_UID else None


class VoceChatDMChannel(BaseChannelAdapter):
    """按绑定在 VoceChat 私聊中发送文字和图片，并提供只读诊断。"""

    channel_type = "vocechat_dm"
    label = "VoceChat 私聊"
    desc = "通过 VoceChat Bot API 发送私聊文字与图片"
    supports_image = True

    def __init__(
        self,
        base_url: str = DEFAULT_VOCECHAT_BASE_URL,
        *,
        session: aiohttp.ClientSession | None = None,
        logger: LoggerProtocol | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        """配置出站服务，M7 可传入启动项 vocechat_base_url 和宿主日志组件。"""
        # 借用的会话始终由外部拥有者关闭。无会话时延迟到第一次实际请求才创建，
        # 因此装配可以发生在循环启动前，启动中途失败也可以安全关闭。
        self._session = session
        self._owns_session = session is None
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None
        self._base_url = _normalize_base_url(base_url)
        self._logger = logger
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)

    async def close(self) -> None:
        """封闭新请求入口，所有关闭调用等待同一次自有连接池释放。"""
        self._closed = True
        session, self._session = self._session, None
        # 检查、摘除及登记关闭任务之间没有 await，同一事件循环内不会重复关闭。
        # shield 防止其中一个等待者被取消时，同时取消真正的连接池释放。
        if self._owns_session and session is not None and not session.closed:
            self._close_task = asyncio.create_task(session.close())
        if self._close_task is not None:
            await asyncio.shield(self._close_task)

    def binding_error(self, binding: ChannelBinding) -> str | None:
        """按 VoceChat 的密钥和整数 UID 要求同步校验绑定，供业务层预选。"""
        try:
            self._credentials(binding)
        except _ChannelError as error:
            return str(error)
        return None

    def _credentials(self, binding: ChannelBinding) -> tuple[str, int]:
        """提取本次调用的凭据；校验失败只给出固定说明。"""
        error = super().binding_error(binding)
        if error is not None:
            raise _ChannelError(error)
        key = binding.api_key
        if not key or key in {API_KEY_CONFIGURED, REDACTED} or not re.fullmatch(r"[!-~]+", key):
            raise _ChannelError("请在通道绑定中填写有效的 VoceChat Bot API 密钥")
        uid_text = binding.target_id.strip()
        digits = uid_text.lstrip("0")
        # VoceChat 私聊使用正整数 i64。先约束数字位数再转换，异常输入不参与 URL 拼接。
        if not re.fullmatch(r"[0-9]+", uid_text) or not 1 <= len(digits) <= 19:
            raise _ChannelError("VoceChat 私聊收件人 UID 必须是有效的正整数")
        uid = int(digits)
        if uid > _MAX_UID:
            raise _ChannelError("VoceChat 私聊收件人 UID 超出支持范围")
        return key, uid

    def _delivery_credentials(self, binding: ChannelBinding) -> tuple[str, int]:
        """发信前拒绝明确的归属冲突，兼容未设置 Bot UID 或无法本地解读的密钥。"""
        key, uid = self._credentials(binding)
        bot_uid = binding.bot_uid
        if bot_uid is not None:
            key_uid = _key_owner_uid(key)
            if key_uid is not None and key_uid != bot_uid:
                raise _ChannelError(_BOT_UID_MISMATCH)
        return key, uid

    def _get_session(self) -> aiohttp.ClientSession:
        """在当前异步循环内取得唯一发信池，关闭后直接拒绝请求。"""
        if self._closed:
            raise _ChannelError("VoceChat 私聊通道已停止")
        if self._session is None:
            # VoceChat 只用按请求设置的 Bot 密钥；自有会话不共享任何 Cookie 状态。
            self._session = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar(), timeout=self._timeout)
        if self._session.closed:
            raise _ChannelError("VoceChat 发信连接池已关闭")
        return self._session

    async def _request(
        self,
        method: str,
        path: str,
        key: str,
        *,
        headers: dict[str, str] | None = None,
        read_json: bool = False,
        **kwargs: Any,
    ) -> tuple[object, int]:
        """发送一次请求，按调用方需要解码 JSON 响应。"""
        try:
            session = self._get_session()
        except (aiohttp.ClientError, OSError, RuntimeError):
            raise _ChannelError("无法初始化 VoceChat 发信连接池") from None
        started = perf_counter()
        try:
            # 不修改共享会话的默认头，也不跟随重定向，防止 Bot 密钥被转发到其他地址。
            async with session.request(
                method,
                self._base_url + path,
                headers={**(headers or {}), "x-api-key": key},
                allow_redirects=False,
                raise_for_status=False,
                timeout=self._timeout,
                **kwargs,
            ) as response:
                if response.status in {401, 403}:
                    raise _ChannelError("VoceChat 拒绝鉴权，请检查 Bot API 密钥")
                if not 200 <= response.status < 300:
                    raise _ChannelError(f"VoceChat 请求失败（HTTP {response.status}）")
                if read_json:
                    data = await response.json()
                else:
                    await response.read()
                    data = None
        except _ChannelError as error:
            raise _ChannelError(str(error), int((perf_counter() - started) * 1000)) from None
        except TimeoutError:
            raise _ChannelError("连接 VoceChat 超时", int((perf_counter() - started) * 1000)) from None
        except (aiohttp.ContentTypeError, ValueError):
            raise _ChannelError("VoceChat 请求或响应格式无效", int((perf_counter() - started) * 1000)) from None
        except (aiohttp.ClientError, OSError, RuntimeError):
            raise _ChannelError("无法连接 VoceChat 发信服务", int((perf_counter() - started) * 1000)) from None
        return data, int((perf_counter() - started) * 1000)

    def _failure(self, event: str, error: _ChannelError) -> ChannelCheckResult:
        """诊断和日志共用固定脱敏文案；不读取异常堆栈、上游正文或 URL。"""
        message = str(error)
        if self._logger is not None:
            try:
                self._logger.log("WARNING", self.channel_type, event, message)
            except Exception:
                # 日志组件不可用时仍保留原始投递结果，后备日志同样只写固定文案。
                _LOG.warning("%s：%s", event, message)
        else:
            _LOG.warning("%s：%s", event, message)
        return {"ok": False, "latency_ms": error.latency_ms, "detail_zh": message}

    async def _send_text(self, binding: ChannelBinding, text: str) -> int:
        """以 UTF-8 纯文字发送到本次绑定的收件人，返回请求耗时。"""
        key, uid = self._delivery_credentials(binding)
        _, latency = await self._request(
            "POST",
            f"/api/bot/send_to_user/{uid}",
            key,
            headers={"Content-Type": "text/plain"},
            data=text,
        )
        return latency

    async def send_text(self, binding: ChannelBinding, text: str) -> bool:
        """按本次传入的绑定发文字，失败时记录脱敏原因。"""
        try:
            await self._send_text(binding, text)
        except _ChannelError as error:
            self._failure("send_text", error)
            return False
        return True

    async def send_image(
        self, binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = ""
    ) -> bool:
        """按 VoceChat 0.5.41 的准备、上传、发送顺序投递私聊图片。"""
        event = "image_prepare"
        try:
            key, uid = self._delivery_credentials(binding)
            if (
                not image_bytes or not filename.strip() or filename in {".", ".."}
                or "/" in filename or "\\" in filename or not filename.isprintable()
            ):
                raise _ChannelError("请提供非空图片和有效的文件名")
            content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"

            # 第一步：用图片 MIME 类型及文件名申请临时文件 ID。
            prepared, _ = await self._request(
                "POST", "/api/bot/file/prepare", key,
                json={"content_type": content_type, "filename": filename}, read_json=True,
            )
            # 0.5.41 原生返回 JSON 字符串；兼容将字符串包装为 file_id 字段的接口代理。
            file_id = prepared.get("file_id") if isinstance(prepared, dict) else prepared
            if not isinstance(file_id, str) or not file_id.strip():
                raise _ChannelError("VoceChat 文件准备响应缺少文件 ID")

            # 第二步：单段上传图片字节，用字符串 true 标记最后一段。
            event = "image_upload"
            form = aiohttp.FormData()
            form.add_field("file_id", file_id)
            form.add_field("chunk_data", image_bytes, filename=filename, content_type=content_type)
            form.add_field("chunk_is_last", "true")
            uploaded, _ = await self._request(
                "POST", "/api/bot/file/upload", key, data=form, read_json=True,
            )
            path = uploaded.get("path") if isinstance(uploaded, dict) else None
            if not isinstance(path, str) or not path.strip():
                raise _ChannelError("VoceChat 文件上传响应缺少文件路径")

            # 第三步：原样提交服务端返回的文件路径。说明文本作为 X-Properties
            # 元数据随同一条文件消息发送，文件消息的 JSON 正文仍只有 path。
            event = "image_send"
            headers = {"Content-Type": "vocechat/file"}
            if caption:
                properties = json.dumps({"caption": caption}).encode("utf-8")
                headers["X-Properties"] = base64.b64encode(properties).decode("ascii")
            await self._request(
                "POST", f"/api/bot/send_to_user/{uid}", key, headers=headers, json={"path": path},
            )
        except _ChannelError as error:
            self._failure(event, error)
            return False
        return True

    async def health_check(self, binding: ChannelBinding) -> ChannelCheckResult:
        """以只读接口验证密钥归属、机器人身份及私聊收件人。"""
        try:
            key, uid = self._credentials(binding)
            bot_uid = binding.bot_uid
            if type(bot_uid) is not int or not 1 <= bot_uid <= _MAX_UID:
                raise _ChannelError("请填写有效的 VoceChat Bot UID")
            key_uid = _key_owner_uid(key)
            if key_uid is None:
                raise _ChannelError("无法核验 VoceChat Bot API 密钥的归属")

            # 0.5.41 的处理器从查询参数读取 UID，路径与查询均传入同一 UID。
            bot, bot_latency = await self._request(
                "GET", f"/api/bot/user/{bot_uid}", key, params={"uid": bot_uid}, read_json=True,
            )
            if (
                not isinstance(bot, dict) or type(bot.get("uid")) is not int
                or bot["uid"] != bot_uid or bot.get("is_bot") is not True
            ):
                raise _ChannelError("VoceChat Bot UID 未通过机器人身份核验", bot_latency)
            if bot_uid != key_uid:
                raise _ChannelError(_BOT_UID_MISMATCH, bot_latency)

            user, user_latency = await self._request(
                "GET", f"/api/bot/user/{uid}", key, params={"uid": uid}, read_json=True,
            )
            latency = bot_latency + user_latency
            if not isinstance(user, dict) or type(user.get("uid")) is not int or user["uid"] != uid:
                raise _ChannelError("VoceChat 用户查询响应与收件人 UID 不符", latency)
        except _ChannelError as error:
            return self._failure("health_check", error)
        return {"ok": True, "latency_ms": latency, "detail_zh": "VoceChat Bot 身份、鉴权与收件人检查通过"}

    async def send_test_handshake(self, binding: ChannelBinding) -> ChannelCheckResult:
        """核验绑定后，按用户请求发送一条中文握手消息。"""
        checked = await self.health_check(binding)
        if not checked["ok"]:
            return checked
        try:
            latency = await self._send_text(binding, _HANDSHAKE_TEXT)
        except _ChannelError as error:
            return self._failure("send_test_handshake", error)
        return {"ok": True, "latency_ms": latency, "detail_zh": "VoceChat 私聊握手测试消息已发送"}
