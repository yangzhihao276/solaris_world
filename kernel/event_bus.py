"""按 M1.1 的载荷契约发布异步通知。"""

import logging
from inspect import iscoroutinefunction
from typing import Protocol

from pydantic import BaseModel

if '.' in __package__:
    from ..modules.base import EventHandler
else:
    from modules.base import EventHandler
from .contracts import PAYLOAD_MODELS


class EventLogSink(Protocol):
    def log(self, level: str, module: str, event: str, message: str, *,
            detail: dict, trace_id: str) -> None: ...


class EventBus:
    def __init__(self, logger: EventLogSink | logging.Logger | None = None) -> None:
        self._logger = logging.getLogger(__name__) if logger is None else logger
        self._handlers: dict[str, list[tuple[int, EventHandler]]] = {}

    @staticmethod
    def _model(event_name: str) -> type[BaseModel]:
        if event_name not in PAYLOAD_MODELS:
            raise ValueError(f'未知事件：{event_name}')
        return PAYLOAD_MODELS[event_name]

    def on(self, event_name: str, handler: EventHandler | None = None, priority: int = 0):
        self._model(event_name)

        def register(fn: EventHandler) -> EventHandler:
            if not (iscoroutinefunction(fn) or iscoroutinefunction(getattr(fn, '__call__', None))):
                raise TypeError('事件处理器须为异步函数')
            handlers = self._handlers.setdefault(event_name, [])
            handlers.append((priority, fn))
            # 稳定排序使同优先级保持注册顺序；发布只需从高到低遍历快照。
            handlers.sort(key=lambda item: item[0], reverse=True)
            return fn

        return register if handler is None else register(handler)

    def off(self, event_name: str, handler: EventHandler) -> None:
        self._model(event_name)
        self._handlers[event_name] = [
            item for item in self._handlers.get(event_name, ()) if item[1] != handler
        ]

    async def publish(self, event_name: str, payload: dict | BaseModel) -> None:
        model = self._model(event_name)
        if isinstance(payload, model):
            # 已有模型也可能在构造后被修改，重新检查实际字段值。
            payload = dict(payload)
        validated = model.model_validate(payload, strict=True)
        trace_id = getattr(validated, 'trace_id', '')
        # 回调中增删订阅从下次发布起生效。每个处理器只得到独立通知，返回值丢弃。
        for _, handler in tuple(self._handlers.get(event_name, ())):
            notification = validated.model_copy(deep=True)
            try:
                await handler(notification)
            except Exception:
                # 只记录定位故障所需的标识。异常文本、局部变量和载荷可能含私密内容。
                detail = {'handler': getattr(handler, '__qualname__', type(handler).__qualname__)}
                message = '事件处理器执行失败'
                if isinstance(self._logger, logging.Logger):
                    self._logger.error(message, extra={'event': event_name, 'trace_id': trace_id, **detail})
                else:
                    self._logger.log('ERROR', 'event_bus', event_name, message, detail=detail, trace_id=trace_id)
