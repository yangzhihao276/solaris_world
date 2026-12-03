"""按当前世界配置调用模型。宿主只需注入 Provider 解析器，无需在内核导入 AstrBot。"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import re
from time import monotonic
from typing import Generic, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ValidationError, field_validator

from .logger import _text as redact_text


T = TypeVar('T', bound=BaseModel)
_TOKEN_FIELDS = ('prompt_tokens', 'completion_tokens', 'total_tokens')
# JSON 字符串作为一个整体跳过，避免误删剧情对白中的标签。其余位置去除跨行思考块，
# 包括部分模型单独吐出的结束标签。残缺的开始标签走正常解析失败路径。
_OUTPUT = re.compile(r'"(?:\\.|[^"\\])*"|<(think(?:ing)?)>.*?</\1>|</think(?:ing)?>', re.I | re.S)


@dataclass(frozen=True)
class ProviderReply:
    text: str
    usage: Mapping[str, int] | None = None
    model: str = ''
    refused: bool = False


@dataclass(frozen=True)
class Provider:
    """解析阶段完成本地可用性检查；调用 send 即发起一次请求，适配器不做隐式重试。"""

    id: str
    send: Callable[[str], Awaitable[ProviderReply]]


@dataclass
class RouteTrace:
    trace_id: str
    provider_id: str = ''
    model: str = ''
    latency_ms: int = 0
    calls: int = 0
    usage: dict[str, int] | None = None


@dataclass
class StructuredResult(Generic[T]):
    value: T
    trace: RouteTrace


class RouteError(Exception):
    def __init__(self, message: str, trace: RouteTrace):
        super().__init__(message)
        self.trace = trace


class _Probe(BaseModel):
    ok: bool

    @field_validator('ok')
    @classmethod
    def affirmative(cls, value):
        if not value:
            raise ValueError('探针要求返回 true')
        return value


class LLMRouter:
    def __init__(self, database, logger, resolve_provider: Callable[[str], Awaitable[Provider | None]],
                 *, timeout_seconds: float = 60, now=None):
        self.db = database
        self.logger = logger
        self.resolve_provider = resolve_provider
        self.timeout_seconds = timeout_seconds
        self.now = now or (lambda: datetime.now(timezone.utc))

    async def call_structured(self, purpose: str, prompt: str, schema: type[T], *,
                              trace_id: str = '', dry_run: bool = False) -> StructuredResult[T]:
        trace = RouteTrace(redact_text(trace_id) if trace_id else uuid4().hex)
        start = monotonic()

        async def step():
            # 用途由卡带声明。包括修复请求在内，每次都读取当前配置，空键交给宿主选默认。
            request = prompt
            for attempt in range(2):
                routes = (await self.db.get_world_state())['model_routes']
                try:
                    provider = await self.resolve_provider(routes.get(purpose, ''))
                except asyncio.TimeoutError:
                    raise
                except Exception:
                    raise RouteError('无法解析模型服务，请检查宿主配置', trace) from None
                if provider is None:
                    raise RouteError('当前用途没有可用的模型服务', trace)
                trace.provider_id = redact_text(provider.id)
                trace.model = ''
                sent_at = self.now()
                trace.calls += 1
                usage = None
                try:
                    try:
                        reply = await provider.send(request)
                    except asyncio.TimeoutError:
                        raise
                    except Exception:
                        # 上游异常可能包含密钥、请求体或路径，不把原文带入诊断或修复提示。
                        raise RouteError('模型请求失败，请检查服务连接与授权', trace) from None
                    trace.model = redact_text(reply.model)
                    if reply.usage is not None:
                        usage = {}
                        for key in _TOKEN_FIELDS:
                            count = reply.usage.get(key)
                            usage[key] = count if type(count) is int and count >= 0 else 0
                        if trace.usage is None:
                            trace.usage = dict.fromkeys(_TOKEN_FIELDS, 0)
                        for k, value in usage.items():
                            trace.usage[k] += value
                finally:
                    # 先固定发起日，再等响应取 Token；超时、拒绝和取消均算已调用。
                    # 等待入账结束后才向上层传播取消，避免调度锁释放后仍有后台写入。
                    if not dry_run:
                        accounting = asyncio.create_task(self.db.record_llm_usage(purpose, now=sent_at, **(usage or {})))
                        try:
                            await asyncio.shield(accounting)
                        except asyncio.CancelledError:
                            await accounting
                            raise
                if reply.refused:
                    raise RouteError('模型拒绝了请求', trace)
                cleaned = _OUTPUT.sub(lambda m: m[0] if m[0].startswith('"') else '', reply.text).strip()
                try:
                    return schema.model_validate_json(cleaned, strict=True)
                except ValidationError as exc:
                    error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
                    if error['type'] == 'json_invalid':
                        reason = '不是合法 JSON'
                    else:
                        # 只反馈调用方声明的字段与错误类别，不回显上游提供的值或任意字典键。
                        location = '.'.join(str(k) for k in error['loc'] if k in schema.model_fields)
                        reason = f'字段 {location or "（结构）"} 校验失败（{error["type"]}）'
                if attempt:
                    raise RouteError(f'修复后仍无法解析：{reason}', trace)
                request = f'{prompt}\n上次输出{reason}。请重新生成，只返回符合要求的 JSON。'

        level, message = 'INFO', '结构化模型调用成功'
        try:
            value = await asyncio.wait_for(step(), self.timeout_seconds)
            return StructuredResult(value, trace)
        except asyncio.TimeoutError:
            level, message = 'ERROR', '模型调用超时'
            raise RouteError(message, trace) from None
        except RouteError as exc:
            level, message = 'ERROR', str(exc)
            raise
        except asyncio.CancelledError:
            level, message = 'INFO', '模型调用已取消'
            raise
        except Exception:
            level, message = 'ERROR', '模型路由内部错误'
            raise
        finally:
            trace.latency_ms = int((monotonic() - start) * 1000) if trace.calls else 0
            if not dry_run:
                self.logger.log(level, 'llm_router', 'llm.structured', message, trace_id=trace.trace_id,
                                detail=dict(purpose=redact_text(purpose), provider_id=trace.provider_id,
                                            model=trace.model, calls=trace.calls, latency_ms=trace.latency_ms,
                                            usage=trace.usage))

    async def test_purpose(self, purpose: str) -> dict:
        """控制台负责调试门禁与用途注册检查。只展示探针已验证的固定字段。"""
        try:
            result = await self.call_structured(purpose, '请只返回 JSON 对象 {"ok":true}。', _Probe)
        except RouteError as exc:
            trace = exc.trace
            data = dict(ok=False, sample_preview='', detail_zh=str(exc))
        else:
            trace = result.trace
            data = dict(ok=True, sample_preview=result.value.model_dump_json(), detail_zh='结构化探测成功')
        data.update(provider_id=trace.provider_id, latency_ms=trace.latency_ms)
        if trace.usage is not None:
            data['usage'] = trace.usage
        return data
