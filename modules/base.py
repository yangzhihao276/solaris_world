"""独立业务卡带的生命周期与能力声明基类。

卡带通过构造参数接收外部依赖，使用公开接口注册能力和事件；每取得
一项自有资源或注册成功一项能力，就登记其撤销动作以支持半启动清理。
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar

from pydantic import BaseModel

# 同时支持仓库根目录离线导入与 AstrBot 的父包插件导入。
if "." in __package__:
    from ..kernel.contracts import AsyncCloseable, LlmPurposeSpec, RouteSpec
    from ..kernel.models import SettingFieldSpec, UIPanelSpec
else:
    from kernel.contracts import AsyncCloseable, LlmPurposeSpec, RouteSpec
    from kernel.models import SettingFieldSpec, UIPanelSpec

_Payload = TypeVar("_Payload", bound=BaseModel)


class EventSubscriptions(Protocol):
    """卡带登记事件订阅所需的最小接口，具体总线由宿主注入。"""

    def on(
        self, event_name: str, handler: Callable[[_Payload], Awaitable[None]], priority: int = 0
    ) -> object:
        """订阅标准事件，返回值由具体总线定义。"""
        ...


_Closeable = TypeVar("_Closeable", bound=AsyncCloseable)
_Cleanup = Callable[[], Awaitable[None] | None]


class WorldModule:
    """可插拔卡带；子类声明自身标识并按需实现启动和界面入口。"""

    id: str
    name: str
    description: str
    route_namespace: str  # HTTP 命名空间省略 mod_ 前缀。

    def __init__(self) -> None:
        """初始化每张卡带独立的撤销动作和关闭状态。"""
        self._cleanup_callbacks: list[_Cleanup] = []
        self._owned_resource_ids: set[int] = set()
        self._teardown_task: asyncio.Task[None] | None = None

    async def setup(self) -> None:
        """启动本卡带；每项注册成功后立即登记对应撤销操作。"""

    def register_routes(self, bus: EventSubscriptions) -> None:
        """登记事件订阅；控制台 HTTP 路由由 web_routes 单独声明。"""

    def web_routes(self) -> list[RouteSpec]:
        """返回交由薄壳拼接及注册的相对路由。"""
        return []

    def settings_schema(self) -> list[SettingFieldSpec]:
        """返回卡带可热更新的设置声明。"""
        return []

    def ui_panels(self) -> list[UIPanelSpec]:
        """返回由控制台动态加载的面板声明。"""
        return []

    def llm_purposes(self) -> list[LlmPurposeSpec]:
        """返回卡带声明的模型用途，供注册表和前端生成选择器。"""
        return []

    def _add_cleanup(self, callback: _Cleanup) -> None:
        """登记撤销注册、订阅或其他自有状态的同步或异步动作。"""
        if self._teardown_task is not None:
            raise RuntimeError("卡带已开始卸载，不能再登记清理动作")
        self._cleanup_callbacks.append(callback)

    def _own_resource(self, resource: _Closeable) -> _Closeable:
        """登记卡带独占的资源；同一对象只登记一次，借用对象无需登记。"""
        identity = id(resource)
        if identity not in self._owned_resource_ids:
            self._add_cleanup(resource.close)
            self._owned_resource_ids.add(identity)
        return resource

    async def teardown(self) -> None:
        """逆序清理至今已登记的动作，并发调用共用一次清理。"""
        if self._teardown_task is None:
            self._teardown_task = asyncio.create_task(self._run_cleanup())
            # 即使唯一等待者取消，也消费后台清理结果；正常等待者仍收到异常。
            self._teardown_task.add_done_callback(self._read_cleanup_result)
        elif self._teardown_task.done():
            return
        await asyncio.shield(self._teardown_task)

    @staticmethod
    def _read_cleanup_result(task: asyncio.Task[None]) -> None:
        """取出无人等待时可能产生的异常，避免事件循环输出未脱敏堆栈。"""
        if not task.cancelled():
            task.exception()

    async def _run_cleanup(self) -> None:
        """某项清理失败仍尝试余项，汇总异常供宿主集中记录。"""
        failures: list[BaseException] = []
        while self._cleanup_callbacks:
            callback = self._cleanup_callbacks.pop()
            try:
                result = callback()
                if inspect.isawaitable(result):
                    await result
            except (Exception, asyncio.CancelledError) as error:
                failures.append(error)
        self._owned_resource_ids.clear()
        if failures:
            raise BaseExceptionGroup("卡带清理过程中有操作失败", failures)
