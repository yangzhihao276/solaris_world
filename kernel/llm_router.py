"""按世界状态热路由模型请求，提供纯文本、强类型 JSON 和控制台测速。

宿主网关负责选定 AstrBot Provider、准备会话请求以及报告实际发起的时间点。
路由器共享单步时限，解析失败时至多修复一次，并将每笔实际发起的请求交给
数据库按东八区现实自然日累计。卡带负责业务提示词、数值语义和剧情写入。
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Annotated, Generic, NoReturn, NotRequired, Protocol, TypeVar, TypedDict, cast, get_args
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, StringConstraints, TypeAdapter, ValidationError
from pydantic_core import ErrorType

from .console_service import LlmProbeResult, ProviderView, TokenUsage
from .contracts import JsonObject, LoggerProtocol
from .database import LlmUsageToday
from .logger import REDACTED, sanitize_value
from .models import MAX_LLM_TIMEOUT_SECONDS, WorldState

_WALL_TZ = timezone(timedelta(hours=8))
_PREVIEW_LIMIT = 160
_T = TypeVar("_T")

# 匹配思考标签和带转义的 JSON 字符串。被引号包住的标签可能是数据，
# 如 {"message": "</think>"}，应完整交给下游模型校验。
_THINKING_TOKEN = re.compile(
    r'"(?:\\.|[^"\\\r\n])*"|' + r'<\s*(?P<close>/)?\s*(?P<name>think(?:ing)?|reasoning)(?=[\s>])[^<>]*>',
    re.IGNORECASE,
)
_THINKING_TAG = re.compile(r'<\s*(?P<close>/)?\s*(?P<name>think(?:ing)?|reasoning)(?=[\s>])[^<>]*>', re.IGNORECASE)
_JSON_START = re.compile(r"[\[{]")
_JSON_FENCE = re.compile(r"^[ \t]*(?P<marker>~{3,}|\x60{3,})[ \t]*(?:json[ \t]*)?\r?$", re.I | re.M)
_USAGE_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens")
_VALIDATION_RULES = frozenset(get_args(ErrorType))

_ERROR_MESSAGES = {
    "LLM_INVALID_PURPOSE": "模型用途须为非空文本",
    "LLM_PROVIDER_UNAVAILABLE": "没有可用的模型 Provider，请检查用途路由和 AstrBot 默认模型设置",
    "LLM_PROVIDER_FAILED": "模型请求失败，请检查 AstrBot 的模型连接和授权设置",
    "LLM_PROVIDER_REFUSED": "模型拒绝了本次请求",
    "LLM_TIMEOUT": "模型单步调用超时，请检查模型响应速度",
    "LLM_EMPTY_TEXT": "模型没有返回可用文本",
    "LLM_INVALID_JSON": "模型未返回有效的 JSON 对象或数组",
    "LLM_INVALID_OUTPUT": "模型的 JSON 结果未通过字段校验",
    "LLM_USAGE_FAILED": "模型用量写入失败，请检查世界数据库",
}


class LlmUsageDatabase(Protocol):
    """M1 数据库的最小异步读写接口，离线调用可注入替身。"""

    async def get_world_state(self) -> WorldState:
        """读取当前完整世界配置，包含任意用途的路由字典。"""
        ...

    async def record_llm_usage(
        self,
        purpose: str,
        *,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        at: datetime | None = None,
        dry_run: bool = False,
    ) -> LlmUsageToday:
        """使用发起时刻所在的自然日，在数据库事务内累加一次用量。"""
        ...


@dataclass(frozen=True)
class LlmProviderResponse:
    """宿主适配器归一化后的响应。用量省略表示上游未上报。"""

    text: str = field(default="", repr=False)
    model: str = ""
    usage: Mapping[str, int | None] | None = None
    refused: bool = False


class LlmProvider(Protocol):
    """一次解析得到的模型调用句柄，仅提供公开 Provider 标识。"""

    @property
    def provider_id(self) -> str:
        """返回宿主模型选项使用的 ID。"""
        ...

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str,
        session_umo: str | None,
        on_dispatch: Callable[[], None],
    ) -> LlmProviderResponse:
        """发起一次请求，并在准备好交给上游时调用一次 on_dispatch。

        本地校验或会话准备出错时不调用标记。标记应位于实际发起请求的位置，
        确保响应报错或取消仍可按发起日入账。网关不自行重发请求，并须传播取消。
        """
        ...


class LlmGateway(Protocol):
    """由宿主注入的模型能力，路由器可用相同契约运行离线替身。"""

    async def resolve_provider(self, provider_id: str, *, session_umo: str | None) -> LlmProvider | None:
        """ID 为空时按宿主规则查默认模型，可沿用指定会话；不可用返回 None。"""
        ...

    async def list_providers(self) -> Sequence[ProviderView]:
        """枚举可供控制台设置的公开选项，禁止返回凭据或宿主配置。"""
        ...


class _ValidationIssue(TypedDict):
    """响应 schema 中可公开的字段位置和标准规则。"""

    field_path: str
    rule_type: str


class LlmAttemptTrace(TypedDict):
    """单次已发请求的脱敏诊断，缺报用量为 None。"""

    attempt: int
    provider_id: str
    model: str
    latency_ms: int
    usage: TokenUsage | None
    error_code: str
    validation_errors: NotRequired[list[_ValidationIssue]]


class LlmTrace(TypedDict):
    """整步可序列化的诊断摘要，与卡带的 trace_id 关联。"""

    trace_id: str
    purpose: str
    provider_id: str
    latency_ms: int
    attempts: list[LlmAttemptTrace]
    phase: NotRequired[str]


@dataclass(frozen=True)
class LlmResult(Generic[_T]):
    """业务结果与脱敏诊断，调用方按调试设置决定是否展示或保存 Trace。"""

    value: _T = field(repr=False)
    trace: LlmTrace


class LlmRouterError(RuntimeError):
    """模型路由失败，包含稳定错误码、中文说明与脱敏诊断。"""

    def __init__(self, code: str, trace: LlmTrace) -> None:
        """错误说明取自固定文案，避免透传模型回复或宿主异常。"""
        self.code = code
        self.detail_zh = _ERROR_MESSAGES[code]
        self.trace = trace
        super().__init__(self.detail_zh)


class _Failure(Exception):
    """内部失败只携带路由错误码，由路由入口生成对外异常。"""


class _OutputFailure(_Failure):
    """格式或类型验证失败，修复提示只在本次模型流程内使用。"""

    def __init__(self, code: str, feedback: str, issues: list[_ValidationIssue] | None = None) -> None:
        """记录结构错误的定位信息，避免携带原始回复。"""
        super().__init__(code)
        self.feedback = feedback
        self.issues = issues


class _ProbePayload(BaseModel):
    """短 JSON 探针只需要一个非空的文本字段。"""

    model_config = ConfigDict(extra="forbid")
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@dataclass
class _Step:
    """保存一轮调用局部状态，并让每次请求共用单调时钟截止时间。"""

    purpose: str
    trace_id: str
    dry_run: bool
    deadline: float
    phase: str = ""
    provider_id: str = ""
    first_dispatch: float | None = None
    attempts: list[LlmAttemptTrace] = field(default_factory=list)

    def trace(self) -> LlmTrace:
        """汇总耗时和请求详情；仅解析路由或校验请求时耗时为零。"""
        trace: LlmTrace = {
            "trace_id": _safe_text(self.trace_id),
            "purpose": _safe_text(self.purpose) if isinstance(self.purpose, str) else "",
            "provider_id": self.provider_id,
            "latency_ms": _latency_ms(self.first_dispatch),
            "attempts": self.attempts,
        }
        if self.phase:
            trace["phase"] = _safe_text(self.phase)
        return trace

    def check_deadline(self) -> None:
        """同步解析和立即完成的协程也须检查截止点。"""
        if asyncio.get_running_loop().time() >= self.deadline:
            raise TimeoutError


def _wall_now() -> datetime:
    """读取真实东八区墙钟，用于记账，超时计时则使用单调时钟。"""
    return datetime.now(_WALL_TZ)


def _safe_text(value: str) -> str:
    """沿用 M1 通用脱敏规则，也使输出可安全编码为 UTF-8。"""
    return cast(str, sanitize_value(value))


def _latency_ms(started: float | None) -> int:
    """未发起时返回零，实际发起后返回单调时钟差。"""
    return 0 if started is None else int((asyncio.get_running_loop().time() - started) * 1000)


def _reported_usage(raw: Mapping[str, int | None] | None) -> TokenUsage | None:
    """只接受上游报告的非负整数，缺报字段按零填充且不推算总量。"""
    if not isinstance(raw, Mapping):
        return None
    counts = {key: raw.get(key) for key in _USAGE_FIELDS}
    reported = {key: value for key, value in counts.items() if type(value) is int and value >= 0}
    if not reported:
        return None
    return {
        "prompt_tokens": reported.get("prompt_tokens", 0),
        "completion_tokens": reported.get("completion_tokens", 0),
        "total_tokens": reported.get("total_tokens", 0),
    }


def _strip_thinking(text: str) -> str:
    """清理成对或嵌套的思考段，并把孤立关闭标签之前视作前置思考。"""
    parts: list[str] = []
    opened: list[str] = []
    cursor = offset = 0
    while True:
        # 思考正文可能是任意文本，不能让不完整的引号吞掉其结束标签。
        pattern = _THINKING_TAG if opened else _THINKING_TOKEN
        token = pattern.search(text, offset)
        if token is None:
            break
        offset = token.end()
        name = token["name"]
        if name is None:
            continue
        name = name.casefold()
        if not opened:
            parts.append(text[cursor:token.start()])
        if not token["close"]:
            opened.append(name)
        elif not opened:
            # 部分模型只输出结束标签，已经累计的前缀也可能包含思考中的 JSON。
            parts.clear()
        elif opened[-1] == name:
            opened.pop()
        cursor = token.end()
    if not opened:
        parts.append(text[cursor:])
    return "".join(parts).strip()


def _reject_non_json_number(value: str) -> None:
    """排除 Python JSON 解码器默认容许的 NaN 和 Infinity。"""
    raise ValueError("JSON 数值不能使用非标准常量")


def _resolve_schema_node(node: JsonObject, definitions: JsonObject) -> JsonObject:
    """沿 Pydantic 的本地引用和单一可空分支定位当前字段。"""
    for _ in range(8):
        if not isinstance(node, dict):
            break
        ref = node.get("$ref", "")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            node = definitions.get(ref.removeprefix("#/$defs/"), {})
        elif "anyOf" in node:
            branches = [branch for branch in node["anyOf"] if branch != {"type": "null"}]
            if len(branches) != 1:
                break
            node = branches[0]
        else:
            return node
    return {}


def _safe_field_path(location: tuple[str | int, ...], schema: JsonObject) -> str:
    """沿 schema 保留字段名和数组索引，遮盖动态字典键和未知分支。"""
    parts: list[str] = []
    node = schema
    definitions = schema.get("$defs", {})
    for part in location:
        node = _resolve_schema_node(node, definitions)
        properties = node.get("properties", {})
        if isinstance(part, str) and part in properties:
            parts.append(part)
            node = properties[part]
        elif type(part) is int and part >= 0 and node.get("type") == "array":
            parts.append(str(part))
            prefix = node.get("prefixItems", [])
            item = prefix[part] if part < len(prefix) else node.get("items")
            node = item if isinstance(item, dict) else {}
        else:
            parts.append(REDACTED)
            values = node.get("additionalProperties")
            if not isinstance(values, dict):
                break
            node = values
    return ".".join(parts) or "$"


def _parse_json(text: str, schema: type[_T] | TypeAdapter[_T]) -> _T:
    """提取顶层对象或数组，再以 JSON 模式执行调用方的严格类型校验。"""
    fence = _JSON_FENCE.search(text)
    if fence is not None:
        # 有围栏时优先以正文块为准，避免把开场说明中的括号当作 JSON。
        text = text[fence.end():]
        closing = re.search(r"^[ \t]*" + re.escape(fence["marker"]) + r"[ \t]*\r?$", text, re.M)
        if closing is not None:
            text = text[:closing.start()]

    text = text.strip().lstrip("﻿")
    start = _JSON_START.search(text) if fence is None else _JSON_START.match(text)
    if start is None:
        raise _OutputFailure("LLM_INVALID_JSON", "找不到 JSON 对象或数组的起始符号")
    try:
        # 只解析首个顶层候选。外层结构坏掉时不能把其中一个嵌套对象当成成功。
        _, end = json.JSONDecoder(parse_constant=_reject_non_json_number).raw_decode(text, start.start())
        if fence is not None and text[end:].strip():
            raise _OutputFailure("LLM_INVALID_JSON", "JSON 围栏内只能有一个对象或数组")
    except json.JSONDecodeError as error:
        raise _OutputFailure("LLM_INVALID_JSON", f"JSON 语法错误（第 {error.lineno} 行，第 {error.colno} 列）") from None
    except (ValueError, RecursionError):
        raise _OutputFailure("LLM_INVALID_JSON", "JSON 数值或嵌套结构无效") from None

    document = text[start.start():end]
    try:
        if isinstance(schema, TypeAdapter):
            return schema.validate_json(document, strict=True)
        model = cast(type[BaseModel], schema)
        return cast(_T, model.model_validate_json(document, strict=True))
    except ValidationError as error:
        # 无法生成 JSON schema 的类型仍可重试，未知位置全部遮盖。
        shape: JsonObject = {}
        with suppress(Exception):
            shape = schema.json_schema() if isinstance(schema, TypeAdapter) else model.model_json_schema()
        errors = error.errors(include_input=False, include_context=False, include_url=False)
        issues: list[_ValidationIssue] = [
            {
                "field_path": _safe_field_path(item["loc"], shape),
                "rule_type": item["type"] if item["type"] in _VALIDATION_RULES else "custom_error",
            }
            for item in errors[:5]
        ]
        hints = [f"{issue['field_path']}（{issue['rule_type']}）" for issue in issues]
        feedback = _safe_text("字段校验失败：" + "、".join(hints))[:400]
        raise _OutputFailure("LLM_INVALID_OUTPUT", feedback, issues) from None


def _require_text(text: str) -> str:
    """纯文本入口保留正文形式，空回复作为明确的上游失败。"""
    if not text:
        raise _Failure("LLM_EMPTY_TEXT")
    return text


class LlmRouter:
    """动态用途模型路由器，可直接作为 ConsoleService 的 LlmProbe。"""

    def __init__(
        self,
        db: LlmUsageDatabase,
        gateway: LlmGateway,
        *,
        logger: LoggerProtocol | None = None,
        timeout_seconds: float | None = None,
        now: Callable[[], datetime] = _wall_now,
    ) -> None:
        """注入无宿主依赖的访问接口，时限可配置，现实墙钟可替换。"""
        if timeout_seconds is not None and (not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
            raise ValueError("模型单步超时须为有限正数")
        self._db = db
        self._gateway = gateway
        self._logger = logger
        self._timeout_seconds = timeout_seconds
        self._now = now

    async def list_providers(self) -> Sequence[ProviderView]:
        """按当前宿主配置枚举公开 Provider 选项，供控制台注入。"""
        return await self._gateway.list_providers()

    async def call_text(
        self,
        purpose: str,
        prompt: str,
        *,
        system_prompt: str = "",
        session_umo: str | None = None,
        trace_id: str = "",
        dry_run: bool = False,
    ) -> LlmResult[str]:
        """单次调用并返回剥离思考标签后的正文。"""
        return await self._run(
            purpose, prompt, _require_text, system_prompt=system_prompt,
            session_umo=session_umo, trace_id=trace_id, dry_run=dry_run,
        )

    async def call_json(
        self,
        purpose: str,
        prompt: str,
        schema: type[_T] | TypeAdapter[_T],
        *,
        system_prompt: str = "",
        session_umo: str | None = None,
        trace_id: str = "",
        dry_run: bool = False,
        phase: str = "",
    ) -> LlmResult[_T]:
        """按 BaseModel 或 TypeAdapter 严格校验，可修复一次格式或字段错误。"""
        def parse(text: str) -> _T:
            """把本次调用的业务响应模式交给通用 JSON 解析入口。"""
            return _parse_json(text, schema)

        return await self._run(
            purpose, prompt, parse, system_prompt=system_prompt, session_umo=session_umo,
            trace_id=trace_id, dry_run=dry_run, phase=phase,
        )

    async def _run(
        self,
        purpose: str,
        prompt: str,
        parse: Callable[[str], _T],
        *,
        system_prompt: str,
        session_umo: str | None,
        trace_id: str,
        dry_run: bool,
        phase: str = "",
    ) -> LlmResult[_T]:
        """在同一时限内解析 Provider、调用、校验及按需修复。"""
        started_at = asyncio.get_running_loop().time()
        timeout_override = self._timeout_seconds
        budget = timeout_override if timeout_override is not None else MAX_LLM_TIMEOUT_SECONDS
        step = _Step(purpose, trace_id or uuid4().hex, dry_run, started_at + budget, phase=phase)
        try:
            if not isinstance(purpose, str) or not purpose.strip():
                raise _Failure("LLM_INVALID_PURPOSE")
            for attempt in (0, 1):
                text = await self._request(
                    step, prompt, system_prompt, session_umo,
                    configured_from=started_at if attempt == 0 and timeout_override is None else None,
                )
                step.check_deadline()
                try:
                    value = parse(_strip_thinking(text))
                except _Failure as error:
                    attempt_trace = step.attempts[-1]
                    attempt_trace["error_code"] = error.args[0]
                    if not isinstance(error, _OutputFailure):
                        raise
                    if error.issues is not None:
                        attempt_trace["validation_errors"] = error.issues
                    if attempt:
                        raise
                    # 保留原始任务并附出错位置，避免转发上一次的原始回复。
                    prompt += (
                        f"\n\n上一次响应无法解析：{error.feedback}。"
                        "请根据原始任务修正并仅返回完整的 JSON 对象或数组。"
                    )
                else:
                    step.check_deadline()
                    break
        except TimeoutError:
            self._fail(step, "LLM_TIMEOUT")
        except _Failure as error:
            self._fail(step, error.args[0])

        trace = step.trace()
        self._log(step, trace)
        return LlmResult(value=value, trace=trace)

    def _fail(self, step: _Step, code: str) -> NoReturn:
        """把内部错误转为可对外公开的路由错误，已发请求才持久记录。"""
        trace = step.trace()
        self._log(step, trace, code)
        raise LlmRouterError(code, trace) from None

    async def _request(
        self, step: _Step, prompt: str, system_prompt: str, session_umo: str | None,
        *, configured_from: float | None,
    ) -> str:
        """每次请求重新读库和选路；发送边界由宿主标记，本协程内完成记账。"""
        step.check_deadline()
        sent_at: datetime | None = None
        started: float | None = None
        response: LlmProviderResponse | None = None
        code = ""
        cancelled = False

        def mark_dispatched() -> None:
            """在上游发送点同时捕获记账时刻与本次请求的延迟起点。"""
            nonlocal sent_at, started
            if sent_at is not None:
                raise RuntimeError("同一次 Provider 调用只能标记一次发起")
            step.check_deadline()
            now = self._now()
            if now.utcoffset() is None:
                raise ValueError("模型用量的现实墙钟必须带时区")
            sent_at = now.astimezone(_WALL_TZ)
            started = asyncio.get_running_loop().time()
            if step.first_dispatch is None:
                step.first_dispatch = started

        try:
            async with asyncio.timeout_at(step.deadline) as budget:
                state = await self._db.get_world_state()
                if configured_from is not None:
                    # 首次读库前使用上限，随后按实际配置收紧从调用开始计算的时限。
                    step.deadline = configured_from + state.llm_timeout_seconds
                    budget.reschedule(step.deadline)
                # 路由缺省或显式为空时，由宿主按会话配置选择默认模型。
                step.check_deadline()
                provider = await self._resolve(state, step, session_umo)
                step.check_deadline()
                result = await provider.generate(
                    prompt, system_prompt=system_prompt, session_umo=session_umo,
                    on_dispatch=mark_dispatched,
                )
                if sent_at is None or not isinstance(result, LlmProviderResponse):
                    raise _Failure("LLM_PROVIDER_FAILED")
                response = result
                if response.refused:
                    raise _Failure("LLM_PROVIDER_REFUSED")
                if not isinstance(response.text, str):
                    raise _Failure("LLM_PROVIDER_FAILED")
                return response.text
        except asyncio.CancelledError:
            # 外部熔断沿原调用栈取消 Provider；只结算已发请求，不修复或派生任务。
            cancelled = True
            raise
        except TimeoutError:
            code = "LLM_TIMEOUT"
            raise
        except _Failure as error:
            code = error.args[0]
            raise
        except Exception:
            code = "LLM_PROVIDER_FAILED"
            raise _Failure(code) from None
        finally:
            if sent_at is not None:
                usage = _reported_usage(response.usage) if response is not None else None
                step.attempts.append({
                    "attempt": len(step.attempts) + 1,
                    "provider_id": step.provider_id,
                    "model": _safe_text(response.model) if response is not None else "",
                    "latency_ms": _latency_ms(started),
                    "usage": usage,
                    "error_code": code,
                })
                if not step.dry_run:
                    # 超时范围包住 Provider 调用。退出范围后结算已发请求，确保
                    # 超时不会冲掉账本。随后仍按原截止时间决定是否需要中止。
                    try:
                        await self._db.record_llm_usage(
                            step.purpose, at=sent_at, dry_run=False,
                            prompt_tokens=usage["prompt_tokens"] if usage is not None else 0,
                            completion_tokens=usage["completion_tokens"] if usage is not None else 0,
                            total_tokens=usage["total_tokens"] if usage is not None else 0,
                        )
                    except Exception:
                        if not cancelled:
                            raise _Failure("LLM_USAGE_FAILED") from None

    async def _resolve(
        self, state: WorldState, step: _Step, session_umo: str | None,
    ) -> LlmProvider:
        """区分 Provider 选择失败与已选中后发起请求失败。"""
        try:
            provider = await self._gateway.resolve_provider(
                state.model_routes.get(step.purpose, ""), session_umo=session_umo,
            )
        except TimeoutError:
            raise
        except Exception:
            raise _Failure("LLM_PROVIDER_UNAVAILABLE") from None
        if provider is None:
            raise _Failure("LLM_PROVIDER_UNAVAILABLE")
        step.provider_id = _safe_text(provider.provider_id)
        return provider

    def _log(self, step: _Step, trace: LlmTrace, code: str = "") -> None:
        """向结构化日志提交安全元数据，演练和发请求前的失败只返回诊断。"""
        if self._logger is None or step.dry_run or not trace["attempts"]:
            return
        # 字段校验经重试恢复也写入默认 INFO 日志，便于按链路定位。
        recovered = any("validation_errors" in attempt for attempt in trace["attempts"])
        with suppress(Exception):
            self._logger.log(
                "ERROR" if code else "INFO" if recovered else "DEBUG",
                "llm_router",
                "llm.request.failed" if code else "llm.request.completed",
                _ERROR_MESSAGES[code] if code else "模型调用完成",
                trace_id=trace["trace_id"],
                detail=cast(JsonObject, {**trace, "error_code": code}),
            )

    async def test_purpose(self, purpose: str) -> LlmProbeResult:
        """用简短 JSON 请求探测任意用途，返回控制台约定的脱敏诊断。"""
        try:
            result = await self.call_json(
                purpose, '请仅返回这个 JSON 对象：{"message":"模型连通正常"}', _ProbePayload,
            )
        except LlmRouterError as error:
            ok, trace, preview, detail = False, error.trace, "", error.detail_zh
        else:
            ok, trace, detail = True, result.trace, "模型连通，JSON 校验通过"
            # 脱敏必须在截断之前完成，否则可能把截断后的凭据片段带到控制台。
            preview = _safe_text(result.value.message).strip()[:_PREVIEW_LIMIT]

        probe: LlmProbeResult = {
            "ok": ok,
            "provider_id": trace["provider_id"],
            "latency_ms": trace["latency_ms"],
            "sample_preview": preview,
            "detail_zh": _safe_text(detail),
        }
        reported = [item["usage"] for item in trace["attempts"] if item["usage"] is not None]
        if reported:
            probe["usage"] = {
                "prompt_tokens": sum(item["prompt_tokens"] for item in reported),
                "completion_tokens": sum(item["completion_tokens"] for item in reported),
                "total_tokens": sum(item["total_tokens"] for item in reported),
            }
        return probe
