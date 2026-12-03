"""卡带公共入口。事件订阅、HTTP 路由和 Manifest 声明分别由宿主装配。"""

from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Protocol, overload

from pydantic import BaseModel

if '.' in __package__:
    from ..kernel.contracts import RouteSpec
    from ..kernel.models import SettingFieldSpec, UIPanelSpec
else:
    from kernel.contracts import RouteSpec
    from kernel.models import SettingFieldSpec, UIPanelSpec


EventHandler = Callable[[BaseModel], Awaitable[None]]


class SubscriptionBus(Protocol):
    """支持直接注册和装饰器形式；订阅存储与派发顺序由 M1.2 的事件总线管理。"""

    @overload
    def on(self, event_name: str, handler: EventHandler, priority: int = 0) -> object: ...

    @overload
    def on(self, event_name: str, handler: None = None, priority: int = 0) -> Callable[[EventHandler], EventHandler]: ...

    def on(self, event_name, handler=None, priority=0): ...


class WorldModule:
    """id 是持久化配置键。route_namespace 是开放的 HTTP 名称，不带 mod_ 前缀。

    首发命名空间为 world_packs、director、chat_bridge、content_compiler、proactive、visual_nai。
    卡带在初始化时注入依赖；每取得一项资源或订阅，立即向 cleanup 登记逆操作。
    同步注销使用 callback，异步释放使用 push_async_callback；借用资源由拥有者清理。
    """

    id: str
    name: str
    description: str
    route_namespace: str

    def __init__(self) -> None:
        self.cleanup = AsyncExitStack()

    async def setup(self) -> None:
        """注册能力、获取自有资源。宿主在初始化中断时也会调用 teardown。"""

    async def teardown(self) -> None:
        """逆序撤销已经成功的步骤；每个回调出栈一次，重复调用安全。"""
        await self.cleanup.aclose()

    def register_routes(self, bus: SubscriptionBus) -> None:
        """向总线订阅业务事件，将相应注销操作登记到 cleanup。"""

    def web_routes(self) -> list[RouteSpec]:
        return []

    def settings_schema(self) -> list[SettingFieldSpec]:
        return []

    def ui_panels(self) -> list[UIPanelSpec]:
        return []

    def llm_purposes(self) -> list[dict[str, str]]:
        """每项提供 key、label、desc，供控制台生成模型选择器。"""
        return []
