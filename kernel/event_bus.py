"""异步事件总线，负责标准载荷校验、有序通知和订阅器异常隔离。

卡带之间通过冻结的事件契约通信。每次发布在入口校验，然后按订阅快照逐项
等待；订阅器只能接收通知，返回值不会参与状态写入或 Prompt 改写。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from inspect import ismethod
from typing import Any, TypeVar, overload

from pydantic import BaseModel

from .contracts import PAYLOAD_MODELS, EventNames, LoggerProtocol, TargetBindingRef

_Handler = Callable[[Any], Awaitable[object]]
_HandlerT = TypeVar("_HandlerT", bound=_Handler)
_Cleanup = Callable[[], None]


@dataclass(eq=False, frozen=True)
class _Subscription:
    """以对象身份标识一次订阅，同一处理器可登记多个独立的撤销句柄。"""

    handler: _Handler
    priority: int


def _payload_model(event_name: str) -> type[BaseModel]:
    """限定总线入口使用冻结的事件名，同时避免回显不受信任的名称。"""
    if not isinstance(event_name, str) or event_name not in PAYLOAD_MODELS:
        raise ValueError("未知的标准事件名")
    return PAYLOAD_MODELS[event_name]


class EventBus:
    """在宿主事件循环内运行的异步通知总线，可选注入结构化日志。"""

    def __init__(self, logger: LoggerProtocol | None = None) -> None:
        """为标准事件准备独立订阅列表，并保存日志接口。"""
        self._logger = logger
        self._subscriptions: dict[str, list[_Subscription]] = {
            name: [] for name in PAYLOAD_MODELS
        }

    @overload
    def on(self, event_name: str, handler: _Handler, priority: int = 0) -> _Cleanup: ...

    @overload
    def on(
        self, event_name: str, handler: None = None, priority: int = 0
    ) -> Callable[[_HandlerT], _HandlerT]: ...

    def on(
        self, event_name: str, handler: _Handler | None = None, priority: int = 0
    ) -> _Cleanup | Callable[[_HandlerT], _HandlerT]:
        """直接订阅时返回幂等撤销函数，作为装饰器时保留原处理器。"""
        _payload_model(event_name)
        if type(priority) is not int:
            raise TypeError("订阅优先级须为整数")
        subscriptions = self._subscriptions[event_name]

        def subscribe(callback: _Handler) -> _Cleanup:
            """登记单次订阅，并返回仅对该次登记生效的清理动作。"""
            if not callable(callback):
                raise TypeError("订阅处理器须为异步可调用对象")
            subscription = _Subscription(callback, priority)
            subscriptions.append(subscription)

            def unsubscribe() -> None:
                """可直接传给卡带的 _add_cleanup，多次调用安全。"""
                if subscription in subscriptions:
                    subscriptions.remove(subscription)

            return unsubscribe

        if handler is not None:
            return subscribe(handler)

        def decorator(callback: _HandlerT) -> _HandlerT:
            """保留被装饰函数，调用方可以传给 off 撤销订阅。"""
            subscribe(callback)
            return callback

        return decorator

    def off(self, event_name: str, handler: _Handler) -> None:
        """幂等移除指定处理器在该事件上的订阅，支持重新取出的绑定方法。"""
        _payload_model(event_name)
        subscriptions = self._subscriptions[event_name]
        # 用切片保留列表身份，使此前返回的撤销句柄仍指向同一份列表。
        subscriptions[:] = [
            subscription
            for subscription in subscriptions
            if not (
                subscription.handler is handler
                or (
                    ismethod(handler)
                    and ismethod(subscription.handler)
                    and subscription.handler.__self__ is handler.__self__
                    and subscription.handler.__func__ is handler.__func__
                )
            )
        ]

    async def publish(self, event_name: str, payload: dict[str, Any] | BaseModel) -> None:
        """先校验整份载荷，再按优先级降序逐项等待，同级按注册顺序。"""
        model = _payload_model(event_name)
        # Pydantic 默认可能直接返回同类实例。取字段重新验证，防止
        # model_construct、model_copy(update=...) 或后续赋值绕过入口检查。
        if isinstance(payload, model):
            payload = dict(payload)
        if event_name == EventNames.WORLD_MEDIA_REQUESTED and isinstance(payload, dict):
            binding_ref = payload.get("target_binding_ref")
            if isinstance(binding_ref, TargetBindingRef):
                payload = {**payload, "target_binding_ref": dict(binding_ref)}
        validated = model.model_validate(payload, strict=True)
        trace_id = getattr(validated, "trace_id", "")

        # sorted 生成独立列表且排序稳定。派发中增删只影响下一次发布。
        snapshot = sorted(self._subscriptions[event_name], key=lambda item: -item.priority)
        for subscription in snapshot:
            # 各处理器接收自己的载荷副本。包括 god_drop 中的嵌套数据，
            # 都不能经由订阅器的修改回填发布者或传给后续订阅器。
            try:
                await subscription.handler(validated.model_copy(deep=True))
            except Exception:
                # 任务取消由调用方处理，常规处理器故障只影响本次通知。
                self._log_handler_error(event_name, trace_id, subscription.handler)

    def _log_handler_error(self, event_name: str, trace_id: str, handler: _Handler) -> None:
        """以固定文本记录失败，保留事件、Trace 与处理器定位信息。"""
        if self._logger is None:
            return
        try:
            # 异常文本与堆栈可能包含无标签凭据、Prompt 或私密摘要。
            # 日志只接收固定提示及代码标识，避免把原始异常交给注入方。
            handler_name = getattr(handler, "__qualname__", type(handler).__qualname__)
            self._logger.log(
                "ERROR",
                "event_bus",
                event_name,
                "事件订阅器执行失败",
                trace_id=trace_id,
                detail={"handler": handler_name, "error": "***REDACTED***"},
            )
        except Exception:
            # 注入方缺少 log 或日志写入失败时，后续订阅器仍须收到通知。
            pass
