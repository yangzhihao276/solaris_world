"""结构化运行日志、内存查询与控制台脱敏排障包。

日志目录由装配方注入的插件数据根目录推导。单个实例拥有活动文件的
写入句柄，通过同一把锁串行化写入、轮转、归档及关闭。AstrBot 日志仅作
为借用的输出端。HTTP 门禁和响应包裹由控制台服务及薄壳负责，角标可
在调试模式关闭时独立读取。
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from bisect import bisect_left, bisect_right, insort_right
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import BinaryIO, Final, Literal, Protocol, TypedDict, Unpack, cast, get_args
from urllib.parse import unquote_plus
from uuid import uuid4

from .contracts import CONTRACT_VERSION, JsonObject
from .models import LogLevel, LogRecord, WorldState

REDACTED: Final = "***REDACTED***"
API_KEY_CONFIGURED: Final = "***已配置***"
MAX_LOG_FILE_BYTES: Final = 5_000_000
MAX_LOG_FILES: Final = 5
LOG_BUFFER_SIZE: Final = 500
_TAIL_BLOCK_BYTES: Final = 64 * 1024
_LOG_LEVELS = {level: index for index, level in enumerate(get_args(LogLevel))}
_WALL_TZ = timezone(timedelta(hours=8))
_ERROR_WINDOW = timedelta(hours=24)
_SECRET_NAME = (
    r"api[-_ ]?key|access[-_ ]?key|subscription[-_ ]?key|private[-_ ]?key|"
    r"client[-_ ]?secret|credential(?:s)?|secret|password|passwd|passphrase|"
    r"access[-_ ]?token|refresh[-_ ]?token|auth[-_ ]?token|session[-_ ]?token|"
    r"bot[-_ ]?token|id[-_ ]?token|token|authorization|proxy[-_ ]?authorization|"
    r"set[-_ ]?cookie|cookie(?:s)?|signature|sig"
)
# 只识别完整字段名或有常见前缀的凭据名，保留 prompt_tokens、token_count 等计量字段。
_SECRET_FIELD = re.compile(rf"(?:[a-z][a-z0-9]*[-_])*(?:{_SECRET_NAME})", re.I | re.ASCII)
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_KEY_BOUNDARY = r"(?<![A-Za-z0-9_.-])"
_QUOTED_VALUE = r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
_UNQUOTED_VALUE = r"""[^\s"'<>`,;)}\]&，。；、！？）】]+"""
_ASSIGNMENT = re.compile(
    rf"""{_KEY_BOUNDARY}(?P<prefix>["']?(?:[a-z][a-z0-9]*[-_])*(?:{_SECRET_NAME})"""
    rf"""["']?[ \t]*[:=][ \t]*)(?P<value>{_QUOTED_VALUE}|"""
    rf"""(?:Bearer|Basic)[ \t]+{_UNQUOTED_VALUE}|["']?{_UNQUOTED_VALUE})""",
    re.I,
)
_COOKIE_HEADER = re.compile(
    rf"{_KEY_BOUNDARY}((?:Set-)?Cookie[ \t]*:[ \t]*)[!-~]+(?:[ \t]+[!-~]+)*",
    re.I,
)
_DIGEST_AUTH = re.compile(
    rf"{_KEY_BOUNDARY}((?:Proxy-)?Authorization[ \t]*:[ \t]*Digest[ \t]+)"
    r"[!-~]+(?:[ \t]+[!-~]+)*",
    re.I,
)
_BEARER = re.compile(r"(?i)(?<![A-Za-z0-9_])(Bearer[ \t]+)[A-Za-z0-9._~+/=-]+")
_PROVIDER_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:sk-[A-Za-z0-9_-]{3,}|"
    r"(?:gh[pousr]_|github_pat_|xox[baprs]-)[A-Za-z0-9_-]{8,})"
)
_URL_USERINFO = re.compile(
    r"""(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]*://)[^/\s?#"'<>]+@"""
)
_URL_PARAMETER = re.compile(r"""([?&#])([%A-Za-z0-9_+-]+)=([^&#\s"'<>，。；、！？）】]*)""")

_DIAGNOSTIC_FIELD = re.compile(
    r"(?:(?:raw|full|original)[-_]?)?(?:config(?:uration)?|module[-_]?settings|"
    r"(?:(?:http|raw|upstream)[-_]?)?request(?:[-_]?(?:body|payload|headers))?|"
    r"(?:system|model|user|llm)[-_]?prompt|prompt|messages|"
    r"(?:absolute|local|host|file|data)[-_]?path|path)",
    re.I,
)
_DIAGNOSTIC_TEXT = re.compile(
    rf"""{_KEY_BOUNDARY}((?:system[-_ ]?prompt|(?:raw|full|original)[-_ ]?"""
    rf"""(?:request|config(?:uration)?|(?:model[-_ ]?)?prompt)|request[-_ ]?(?:body|payload))"""
    rf"""["']?[ \t]*[:=][ \t]*)(?:{_QUOTED_VALUE}|[^\r\n]+)""",
    re.I,
)
_QUOTED_PATH = re.compile(r"""(?i)(["'])(?:[A-Z]:[\\/]|/|\\\\|file://)[^"'\r\n]+\1""")
_ABSOLUTE_PATH = re.compile(
    r"""(?i)(?<![A-Za-z0-9_./\\:+-])(?:[A-Z]:[\\/]|\\\\|/(?=[^\s/])|file://)"""
    r"""[^\s"'<>|,;)\]}，。；、！？）】]+"""
)


class HostLogger(Protocol):
    """AstrBot 主日志所需的四个调用，允许注入标准日志对象或离线替身。"""

    def debug(self, message: str) -> object: ...
    def info(self, message: str) -> object: ...
    def warning(self, message: str) -> object: ...
    def error(self, message: str) -> object: ...


class _LogContext(TypedDict, total=False):
    """日志便捷方法共享的可选上下文，与 LoggerProtocol 保持一致。"""

    trace_id: str
    detail: JsonObject | None
    traceback: str


class LogQueryResult(TypedDict):
    """控制台日志查询响应，文件大小为活动 JSONL 的实际字节数。"""

    items: list[JsonObject]
    recent_error_count: int
    log_file_size_bytes: int


class LogPage(LogQueryResult):
    """内核内部分页结果，total 是应用筛选后、分页前的条数。"""

    total: int


class TraceRecord(TypedDict):
    """同一非空 Trace 的时间范围和按时间正序排列的记录。"""

    trace_id: str
    first_ts_iso: str
    last_ts_iso: str
    records: list[JsonObject]


class ManifestSummary(TypedDict):
    """导出只收录契约版本与启用模块标识。"""

    contract_version: Literal["2.0"]
    enabled_modules: list[str]


class ErrorSummary(TypedDict):
    """角标使用完整错误计数，错误详情来自当前可用日志视图。"""

    recent_error_count: int
    recent_errors: list[JsonObject]


class LogExport(TypedDict):
    """诊断包的七项 API 数据字段。"""

    exported_at_iso: str
    plugin_version: str
    world_state_summary: JsonObject
    manifest_summary: ManifestSummary
    recent_logs: list[JsonObject]
    recent_traces: list[TraceRecord]
    error_summary: ErrorSummary


class LogClearResult(TypedDict):
    """归档成功时只交付文件名，未归档时为 null。"""

    cleared_count: int
    archived_file: str | None


class InvalidLogRequest(ValueError):
    """参数错误可由控制台服务转换为 HTTP 400 INVALID_REQUEST。"""

    code = "INVALID_REQUEST"
    http_status = 400


class LoggerStorageError(RuntimeError):
    """安全的日志存储异常，交给薄壳统一处理 HTTP 500。"""


def mask_channel_api_key(value: str) -> str:
    """为角色 API 投影返回已配置掩码，空密钥仍为空字符串。"""
    return API_KEY_CONFIGURED if value else ""


def _field_name(key: str) -> str:
    """把 camelCase 与常见分隔符统一后做完整字段匹配。"""
    return _CAMEL_BOUNDARY.sub("_", key).replace(".", "_").casefold()


def _mask_assignment(match: re.Match[str]) -> str:
    """保留字段名和引号，将赋值的凭据整体遮盖。"""
    value = match["value"]
    if value[0] in "\"'":
        quote = value[0]
        closing = quote if value.endswith(quote) else ""
        return f"{match['prefix']}{quote}{REDACTED}{closing}"
    return match["prefix"] + REDACTED


def _mask_url_parameter(match: re.Match[str]) -> str:
    """识别百分号编码过的查询键名，保留其他 URL 参数。"""
    key = _field_name(unquote_plus(match[2]))
    if match[3] and (key == "key" or _SECRET_FIELD.fullmatch(key)):
        return f"{match[1]}{match[2]}={REDACTED}"
    return match[0]


def redact_secrets(value: str) -> str:
    """替换异常或业务文本中的凭据，保留普通中文及业务用量描述。"""
    if "://" in value and "@" in value:
        value = _URL_USERINFO.sub(rf"\g<1>{REDACTED}@", value)
    if "=" in value and any(mark in value for mark in ("?", "&", "#")):
        value = _URL_PARAMETER.sub(_mask_url_parameter, value)
    if ":" in value:
        # Cookie 头可含多个分号分隔的值，须在通用赋值规则之前整体处理。
        value = _COOKIE_HEADER.sub(rf"\g<1>{REDACTED}", value)
        value = _DIGEST_AUTH.sub(rf"\g<1>{REDACTED}", value)
    if "=" in value or ":" in value:
        value = _ASSIGNMENT.sub(_mask_assignment, value)
    value = _BEARER.sub(rf"\g<1>{REDACTED}", value)
    return _PROVIDER_TOKEN.sub(REDACTED, value)


def sanitize_value(value: object) -> object:
    """递归复制 JSON 风格数据并脱敏，可用于控制台的响应和错误详情。

    角色绑定先通过 mask_channel_api_key 投影，已配置掩码会原样保留。
    真实配置的写入仍使用经校验的原值，不能把展示掩码作为新密钥保存。
    """
    return _sanitize(value, set())


def _sanitize(value: object, active: set[int], *, diagnostic: bool = False) -> object:
    """只遍历当前递归路径，允许共享子对象，遮盖循环及无法安全序列化的对象。"""
    if isinstance(value, str):
        # 代理字符不能直接写成 UTF-8，把它们转成可显示的转义文本。
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            value = value.encode("utf-8", "backslashreplace").decode("utf-8")
        value = redact_secrets(value)
        if diagnostic:
            value = _DIAGNOSTIC_TEXT.sub(rf"\g<1>{REDACTED}", value)
            value = _QUOTED_PATH.sub(rf"\g<1>{REDACTED}\g<1>", value)
            value = _ABSOLUTE_PATH.sub(REDACTED, value)
        return value
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, BaseException):
        return _sanitize(str(value), active, diagnostic=diagnostic)
    if not isinstance(value, (Mapping, list, tuple)) or id(value) in active or len(active) >= 64:
        return REDACTED
    active.add(id(value))
    try:
        if isinstance(value, Mapping):
            result: JsonObject = {}
            for key, item in value.items():
                key = str(key) if isinstance(key, (str, int)) else REDACTED
                field = _field_name(key)
                safe_key = cast(str, _sanitize(key, active, diagnostic=diagnostic))
                if diagnostic and _DIAGNOSTIC_FIELD.fullmatch(field):
                    result[safe_key] = REDACTED
                elif _SECRET_FIELD.fullmatch(field):
                    safe_marker = isinstance(item, str) and (
                        item == "" or (field == "api_key" and item == API_KEY_CONFIGURED)
                    )
                    result[safe_key] = item if safe_marker else REDACTED
                else:
                    result[safe_key] = _sanitize(item, active, diagnostic=diagnostic)
            return result
        return [_sanitize(item, active, diagnostic=diagnostic) for item in value]
    finally:
        active.remove(id(value))


def tail_lines(path: str | Path, limit: int = 100) -> str:
    """从文件末尾按块读出至多 limit 行，保留行分隔并再次脱敏。"""
    if type(limit) is not int or limit < 1:
        raise InvalidLogRequest("尾读条数须为正整数")
    blocks: deque[bytes] = deque()
    newline_count = 0
    try:
        with Path(path).open("rb") as stream:
            position = stream.seek(0, 2)
            # 即使第一块不足 64 KiB，也先取回实际字节再结束读取。
            # 在合并后才按行切开和解码，多字节字符跨块时也能完整保留。
            while position and newline_count <= limit:
                block_size = min(position, _TAIL_BLOCK_BYTES)
                position -= block_size
                stream.seek(position)
                block = stream.read(block_size)
                blocks.appendleft(block)
                newline_count += block.count(b"\n")
    except FileNotFoundError:
        return ""

    result = []
    for line in b"".join(blocks).splitlines(keepends=True)[-limit:]:
        decoded = line.decode("utf-8", errors="replace")
        try:
            raw = json.loads(decoded)
        except ValueError:
            result.append(redact_secrets(decoded))
        else:
            safe = sanitize_value(raw)
            # 正常 JSONL 保持原有格式；旧日志中发现凭据时按结构安全回传。
            if safe == raw:
                result.append(decoded)
            else:
                newline = "\r\n" if decoded.endswith("\r\n") else "\n" if decoded.endswith("\n") else ""
                result.append(json.dumps(safe, ensure_ascii=False) + newline)
    return "".join(result)


def _wall_now() -> datetime:
    """现实日志时间统一使用东八区。"""
    return datetime.now(_WALL_TZ)


def _jsonl_bytes(record: LogRecord) -> bytes:
    """序列化完整 JSON 行，换行与 UTF-8 编码字节全部计入容量。"""
    return (record.model_dump_json() + "\n").encode("utf-8")


class StructuredLogger:
    """满足 LoggerProtocol 的日志组件，可由总线、数据库和卡带共享。"""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        log_level: LogLevel = "INFO",
        host_logger: HostLogger | None = None,
        now: Callable[[], datetime] = _wall_now,
    ) -> None:
        """初始化状态和输出端。首次写入才创建日志目录和活动文件。"""
        self._lock = Lock()
        self._closed = False
        self._file: BinaryIO | None = None
        self._level = self._validate_level(log_level)
        self._host_logger = host_logger
        self._now = now
        self._ring: deque[LogRecord] = deque(maxlen=LOG_BUFFER_SIZE)
        self._error_times: list[datetime] = []
        self.log_path = Path(data_dir) / "logs" / "solaris.log.jsonl"
        self.archive_dir = self.log_path.parent / "archive"

    @staticmethod
    def _validate_level(level: str) -> LogLevel:
        """级别既用于热设置也用于精确查询，拒绝未声明的级别。"""
        if not isinstance(level, str) or level not in _LOG_LEVELS:
            raise InvalidLogRequest("日志级别须为 DEBUG、INFO、WARNING 或 ERROR")
        return cast(LogLevel, level)

    @property
    def log_level(self) -> LogLevel:
        """读取当前记录级别。"""
        with self._lock:
            return self._level

    @log_level.setter
    def log_level(self, level: LogLevel) -> None:
        """允许设置热更新通过属性触发相同的验证。"""
        self.set_level(level)

    def set_level(self, level: LogLevel) -> None:
        """同步更新阈值，下一条日志起生效。"""
        with self._lock:
            self._level = self._validate_level(level)

    def log(
        self,
        level: LogLevel,
        module: str,
        event: str,
        message: str,
        *,
        trace_id: str = "",
        detail: JsonObject | None = None,
        traceback: str = "",
    ) -> None:
        """接收结构化日志。脱敏成功后才可落盘、入环或传给宿主。"""
        if getattr(self, "_closed", False):
            return
        with self._lock:
            # 停机标志与写盘共用锁，关闭后连首次创建也不得发生。
            if self._closed or _LOG_LEVELS[self._validate_level(level)] < _LOG_LEVELS[self._level]:
                return

            now = self._now().astimezone(_WALL_TZ)
            clean = cast(JsonObject, sanitize_value({
                "module": module,
                "event": event,
                "message": message,
                "trace_id": trace_id,
                "detail": {} if detail is None else detail,
                "traceback": traceback,
            }))
            record = LogRecord(ts_iso=now.isoformat(timespec="microseconds"), level=level, **clean)
            line = _jsonl_bytes(record)
            if len(line) > MAX_LOG_FILE_BYTES:
                # 单条过大时保留定位字段、消息和堆栈的开头。同一截断版本
                # 用于全部输出，避免大对象长期驻留或破坏 JSON 行。
                record.module = record.module[:256]
                record.event = record.event[:256]
                record.trace_id = record.trace_id[:256]
                record.message = record.message[:4096] + "…（日志内容过长，已截断）"
                record.traceback = record.traceback[:16384]
                record.detail = {"truncated": True, "original_size_bytes": len(line)}
                line = _jsonl_bytes(record)

            self._ring.append(record)
            if level == "ERROR":
                insort_right(self._error_times, now)
                self._prune_errors(now)
            disk_failed = False
            try:
                self._append_line(line)
            except OSError:
                # 磁盘满等故障时仍保留内存诊断，避免记录日志打断业务事务。
                disk_failed = True

        # 宿主可能同步转发给其他处理器，不在日志锁内调用借用的对象。
        if self._host_logger is not None:
            try:
                if disk_failed:
                    self._host_logger.error("索拉里斯运行日志写入磁盘失败，记录仍可在内存日志视图中查询")
                getattr(self._host_logger, level.lower())(line[:-1].decode("utf-8"))
            except Exception:
                # 宿主输出失败不回显其原始异常，也不影响已接收的日志。
                pass

    def debug(self, module: str, event: str, message: str, **context: Unpack[_LogContext]) -> None:
        """记录调试日志，可附 trace_id、detail 和 traceback。"""
        self.log("DEBUG", module, event, message, **context)
    def info(self, module: str, event: str, message: str, **context: Unpack[_LogContext]) -> None:
        """记录常规运行日志，可附链路和结构化详情。"""
        self.log("INFO", module, event, message, **context)
    def warning(self, module: str, event: str, message: str, **context: Unpack[_LogContext]) -> None:
        """记录非阻塞的运行异常或降级原因。"""
        self.log("WARNING", module, event, message, **context)
    def error(self, module: str, event: str, message: str, **context: Unpack[_LogContext]) -> None:
        """记录错误与可选异常堆栈，纳入现实 24 小时角标。"""
        self.log("ERROR", module, event, message, **context)
    def _append_line(self, line: bytes) -> None:
        """用二进制追加防止平台换行转换，并在越界前轮转。调用方已加锁。"""
        if self._file is None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._file = self.log_path.open("ab", buffering=0)
        size = self._file.tell()
        if size + len(line) > MAX_LOG_FILE_BYTES:
            self._rotate()
            self._file = self.log_path.open("ab", buffering=0)
            size = 0
        try:
            if self._file.write(line) != len(line):
                raise OSError("运行日志写入不完整")
        except OSError:
            # 短写时尽力回到上一条完整 JSONL 的末尾，后续写入重新取得句柄。
            try:
                self._file.truncate(size)
            finally:
                self._release_file()
            raise

    def _rotate(self) -> None:
        """最多保留四份自动轮转历史，归档文件存放在独立目录。"""
        self._release_file()
        # 从最老的目标开始覆盖，移动过程中也不会多出第六份自动轮转文件。
        for index in range(MAX_LOG_FILES - 1, 0, -1):
            source = self.log_path if index == 1 else self.log_path.with_suffix(f".jsonl.{index - 1}")
            target = self.log_path.with_suffix(f".jsonl.{index}")
            try:
                source.replace(target)
            except FileNotFoundError:
                continue

    def _prune_errors(self, now: datetime) -> None:
        """裁掉窗口之前的时间点，错误计数不受 500 条环或筛选限制。"""
        expired = bisect_left(self._error_times, now - _ERROR_WINDOW)
        if expired:
            del self._error_times[:expired]

    def _count_errors(self, now: datetime) -> int:
        """按现实时间计算窗口计数，墙钟回拨时不计未来时间戳。"""
        self._prune_errors(now)
        return bisect_right(self._error_times, now)

    def recent_error_count(self) -> int:
        """返回近 24 小时错误条数，供非调试模式的角标及状态接口使用。"""
        with self._lock:
            return self._count_errors(self._now())

    def query_logs(
        self,
        *,
        level: LogLevel | None = None,
        module: str | None = None,
        trace_id: str | None = None,
        keyword: str | None = None,
        limit: int = 100,
    ) -> LogQueryResult:
        """返回控制台查询的三个冻结字段，按日志时间降序排列。"""
        page = self.query(level=level, module=module, trace_id=trace_id, keyword=keyword, limit=limit)
        return {
            "items": page["items"],
            "recent_error_count": page["recent_error_count"],
            "log_file_size_bytes": page["log_file_size_bytes"],
        }

    def query(
        self,
        *,
        level: LogLevel | None = None,
        module: str | None = None,
        trace_id: str | None = None,
        keyword: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> LogPage:
        """在当前内存视图中筛选、追踪和分页，返回过滤后、分页前总数。"""
        if level is not None:
            self._validate_level(level)
        if any(value is not None and not isinstance(value, str) for value in (module, trace_id, keyword)):
            raise InvalidLogRequest("模块、链路和关键字须为字符串")
        if type(limit) is not int or not 1 <= limit <= LOG_BUFFER_SIZE:
            raise InvalidLogRequest("日志条数范围为 1 到 500")
        if type(offset) is not int or offset < 0:
            raise InvalidLogRequest("日志分页偏移量须为非负整数")

        needle = keyword.casefold() if keyword else ""
        with self._lock:
            error_count = self._count_errors(self._now())
            try:
                file_size = self.log_path.stat().st_size
            except FileNotFoundError:
                file_size = 0
            records = tuple(reversed(self._ring))
        matched = []
        for record in records:
            if level is not None and record.level != level:
                continue
            if module is not None and record.module != module:
                continue
            if trace_id is not None and record.trace_id != trace_id:
                continue
            if needle and not (
                needle in record.message.casefold()
                or needle in record.event.casefold()
                or needle in json.dumps(record.detail, ensure_ascii=False).casefold()
            ):
                continue
            matched.append(record)
        # 墙钟回拨时也按时间降序；同时间戳仍以最近提交的记录优先。
        matched.sort(key=lambda record: record.ts_iso, reverse=True)
        return {
            "items": [record.model_dump() for record in matched[offset:offset + limit]],
            "total": len(matched),
            "recent_error_count": error_count,
            "log_file_size_bytes": file_size,
        }

    def tail_lines(self, limit: int = 100) -> str:
        """在轮转锁保护下尾读当前文件，缺失时返回空字符串。"""
        with self._lock:
            return tail_lines(self.log_path, limit)

    def export_diagnostic_pack(
        self,
        *,
        world_state: WorldState,
        plugin_version: str,
        enabled_modules: Iterable[str],
        low_power_mode: bool,
        effective_tick_interval_minutes: int,
    ) -> LogExport:
        """用调用方提供的运行状态与巡航派生值打包，绝不读取原始配置或请求。"""
        with self._lock:
            now = self._now().astimezone(_WALL_TZ)
            error_count = self._count_errors(now)
            ring = sorted(reversed(self._ring), key=lambda record: record.ts_iso, reverse=True)
        bounds = ((now - _ERROR_WINDOW).isoformat(timespec="microseconds"), now.isoformat(timespec="microseconds"))
        recent = [record.model_dump() for record in ring[:300]]
        errors = [
            record.model_dump() for record in ring
            if record.level == "ERROR" and bounds[0] <= record.ts_iso <= bounds[1]
        ]
        # 两个入口共享相同的脱敏口径。先脱敏可保证 Trace 分组键和组内
        # 日志使用同一个标识，也避免一个未脱敏标识出现在导出索引中。
        recent = cast(list[JsonObject], _sanitize(recent, set(), diagnostic=True))
        errors = cast(list[JsonObject], _sanitize(errors, set(), diagnostic=True))
        by_trace: dict[str, list[JsonObject]] = {}
        for record in recent:
            trace_id = record["trace_id"]
            if trace_id:
                by_trace.setdefault(trace_id, []).append(record)
        traces: list[TraceRecord] = [
            {
                "trace_id": trace_id,
                "first_ts_iso": records[-1]["ts_iso"],
                "last_ts_iso": records[0]["ts_iso"],
                "records": list(reversed(records)),
            }
            for trace_id, records in by_trace.items()
        ]
        metadata = cast(JsonObject, _sanitize({
            "plugin_version": plugin_version,
            "world_state_summary": {
                "world_time_iso": world_state.world_time_iso,
                "clock_mode": "scaled" if world_state.clock_mode == "accelerated" else world_state.clock_mode,
                "speed_multiplier": world_state.speed_multiplier,
                "tick_count": world_state.tick_count,
                "global_weather": world_state.global_weather,
                "player_location_id": world_state.player_location_id,
                "debug_mode": world_state.debug_mode,
                "dry_run_mode": world_state.dry_run_mode,
                "log_level": world_state.log_level,
                "low_power_enabled": world_state.low_power_enabled,
                "low_power_mode": low_power_mode,
                "effective_tick_interval_minutes": effective_tick_interval_minutes,
            },
            "enabled_modules": list(enabled_modules),
        }, set(), diagnostic=True))
        return {
            "exported_at_iso": bounds[1],
            "plugin_version": metadata["plugin_version"],
            "world_state_summary": metadata["world_state_summary"],
            "manifest_summary": {
                "contract_version": cast(Literal["2.0"], CONTRACT_VERSION),
                "enabled_modules": metadata["enabled_modules"],
            },
            "recent_logs": recent,
            "recent_traces": traces,
            "error_summary": {"recent_error_count": error_count, "recent_errors": errors},
        }

    def clear_logs(self, *, archive: bool = True) -> LogClearResult:
        """清空当前视图。请求归档时，只有保存原文件并启用新文件后才清内存。"""
        if type(archive) is not bool:
            raise InvalidLogRequest("是否归档须为布尔值")
        with self._lock:
            if self._closed:
                raise LoggerStorageError("日志组件已关闭")
            try:
                archived = self._archive_active_file() if archive else None
            except OSError:
                raise LoggerStorageError("归档日志失败，当前日志视图已保留") from None
            cleared_count = len(self._ring)
            self._ring.clear()
            self._error_times.clear()
            # 不从磁盘重建已清空的视图。仅归档分支更换活动文件，其余
            # 原有磁盘记录继续随常规轮转保留。
            return {"cleared_count": cleared_count, "archived_file": archived}

    def _archive_active_file(self) -> str | None:
        """先准备可用的新文件，再移动旧文件，启用失败时尝试原位恢复。"""
        try:
            self.log_path.stat()
        except FileNotFoundError:
            return None
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = self._now().astimezone(_WALL_TZ).strftime("%Y%m%dT%H%M%S%f")
        archived = self.archive_dir / f"solaris-{stamp}-{uuid4().hex}.log.jsonl"
        # 新文件在活动文件所在目录创建，确保重命名不跨盘；归档失败时
        # 清理这个空文件，继续使用原活动文件，不影响内存视图。
        with NamedTemporaryFile(dir=self.log_path.parent, prefix=".solaris-", delete=False) as staged:
            replacement = Path(staged.name)
        try:
            self._release_file()
            self.log_path.rename(archived)
            try:
                replacement.replace(self.log_path)
                self._file = self.log_path.open("ab", buffering=0)
            except OSError:
                archived.replace(self.log_path)
                raise
        finally:
            replacement.unlink(missing_ok=True)
        return archived.name

    def _release_file(self) -> None:
        """先撤掉对句柄的引用，刷新失败也尝试关闭自有句柄。"""
        handle = getattr(self, "_file", None)
        self._file = None
        if handle is not None and not handle.closed:
            try:
                handle.flush()
            finally:
                handle.close()

    def close(self) -> None:
        """幂等停机，串行完成正在写的日志，再关闭本实例的活动文件。"""
        lock = getattr(self, "_lock", None)
        if lock is None:
            # 初始化尚未建立锁时仍可安全关闭，且不需要触碰宿主日志。
            self._closed = True
            return
        with lock:
            if getattr(self, "_closed", False):
                return
            self._closed = True
            try:
                self._release_file()
            except OSError:
                raise LoggerStorageError("关闭运行日志时刷新或释放文件失败") from None

    async def aclose(self) -> None:
        """异步卸载时可等待同一关闭入口，文件操作交由工作线程。"""
        await asyncio.to_thread(self.close)
