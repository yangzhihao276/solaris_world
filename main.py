"""AstrBot 插件入口。薄壳只装配服务、适配宿主 HTTP 并协调生命周期。"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import pkgutil
import re
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

try:
    from astrbot.api.star import Context, Star
except ImportError:
    Context = object

    class Star:
        """离线装配使用同一生命周期入口。"""

        def __init__(self, context: Context) -> None:
            self.context = context

try:
    from astrbot.api.event import AstrMessageEvent, filter
    from astrbot.api.provider import LLMResponse, ProviderRequest
    from astrbot.core.platform.agent_wakeup_event import AgentWakeupEvent
except ImportError:
    AstrMessageEvent = LLMResponse = ProviderRequest = Any
    AgentWakeupEvent = ()

    class _OfflineFilter:
        """宿主缺失时保留可直接调用的钩子签名。"""

        @staticmethod
        def on_llm_request(**_kwargs: Any):
            return lambda handler: handler

        on_waiting_llm_request = on_agent_begin = on_llm_response = on_llm_request

    filter = _OfflineFilter()

try:
    from astrbot.api.web import JSONResponse, file_response, request
except ImportError:
    request = None

    class JSONResponse:
        """离线测试也能检查 HTTP 状态和实际序列化的响应体。"""

        def __init__(
            self, content: object, *, status_code: int, headers: Mapping[str, str] | None = None,
        ) -> None:
            self.status_code = status_code
            self.headers = dict(headers or {})
            self.body = json.dumps(content, ensure_ascii=False, allow_nan=False).encode("utf-8")

    @dataclass(frozen=True)
    class _OfflineFileResponse:
        path: Path
        headers: dict[str, str]
        status_code: int = 200

        @property
        def body(self) -> bytes:
            return self.path.read_bytes()

    def file_response(path: Path, *, content_type: str, headers: dict[str, str]) -> _OfflineFileResponse:
        return _OfflineFileResponse(path, {"Content-Type": content_type, **headers})


# AstrBot 从数据目录的插件包加载 main，离线可从仓库根目录直接 import main。
if __package__:
    from .kernel.assets import DEFAULT_UPLOAD_MIB, MIB, AssetStore, base64_length
    from .kernel.channels import VoceChatDMChannel
    from .kernel.clock import HeartbeatSchedule, WeatherEngine, WorldClock
    from .kernel.console_service import ConsoleService, ProviderView, SessionView
    from .kernel.contracts import (
        ChatBeforeLLMPayload, ChatIdleSummaryPayload, EventNames, JsonObject,
        PromptInterceptContext, RouteSpec, WorldBootedPayload,
    )
    from .kernel.database import DatabaseError, WorldDatabase
    from .kernel.event_bus import EventBus
    from .kernel.llm_router import LlmGateway, LlmProviderResponse, LlmRouter
    from .kernel.logger import StructuredLogger, sanitize_value
    from .kernel.map import (
        InstantAdvanceTimePolicy, MapCatalog, MapLoadError, MapLoadStatus, RouteService,
        TravelService, list_map_versions, load_map_catalog, normalize_map_version,
    )
    from .kernel.map_web import MapImageError, MapImages
    from .kernel.models import ChannelBinding, CharacterProfile, UIPanelSpec
    from .kernel.registry import Registry
    from .modules import base as module_base
else:
    from kernel.assets import DEFAULT_UPLOAD_MIB, MIB, AssetStore, base64_length
    from kernel.channels import VoceChatDMChannel
    from kernel.clock import HeartbeatSchedule, WeatherEngine, WorldClock
    from kernel.console_service import ConsoleService, ProviderView, SessionView
    from kernel.contracts import (
        ChatBeforeLLMPayload, ChatIdleSummaryPayload, EventNames, JsonObject,
        PromptInterceptContext, RouteSpec, WorldBootedPayload,
    )
    from kernel.database import DatabaseError, WorldDatabase
    from kernel.event_bus import EventBus
    from kernel.llm_router import LlmGateway, LlmProviderResponse, LlmRouter
    from kernel.logger import StructuredLogger, sanitize_value
    from kernel.map import (
        InstantAdvanceTimePolicy, MapCatalog, MapLoadError, MapLoadStatus, RouteService,
        TravelService, list_map_versions, load_map_catalog, normalize_map_version,
    )
    from kernel.map_web import MapImageError, MapImages
    from kernel.models import ChannelBinding, CharacterProfile, UIPanelSpec
    from kernel.registry import Registry
    from modules import base as module_base


PLUGIN_NAME = "astrbot_plugin_solaris_world"
PLUGIN_VERSION = "2.0.0"
_PLUGIN_PATH = Path(__file__).absolute().parent
_PLUGIN_ROOT = _PLUGIN_PATH.resolve()
_SHUTDOWN_TIMEOUT_SECONDS = 5.0
_SECONDS_PER_MINUTE = 60
_HEARTBEAT_RETRY_SECONDS = 60
_DEFAULT_VOCECHAT_URL = "http://127.0.0.1:3000"
_IDLE_ROUTES = {"console/settings/save", "console/snapshots/restore", "console/mod/world_packs/character/save"}
_HEARTBEAT_ROUTES = {
    "console/clock", "console/player/move", "console/settings/save", "console/snapshots/create",
    "console/snapshots/restore", "console/snapshots/delete", "console/assets/upload",
    "console/mod/director/tick",
    "console/mod/director/god_drop", "console/mod/director/prologue",
}
_UPLOAD_PATH = f"/{PLUGIN_NAME}/console/assets/upload"
_UPLOAD_JSON_OVERHEAD = 64 * 1024
_CLOCK_BASIS_FIELDS = {"clock_mode", "speed_multiplier"}
_INTERNAL_MESSAGE = "服务内部异常，请查看调试日志"
_LOCATION_GUARD_EXTRA = "_solaris_location_guard"
_LOCATION_UNAVAILABLE = "我现在无法确认所在位置和行程。"


@dataclass(slots=True, repr=False)
class _BoundChatReply:
    character_id: str
    binding: ChannelBinding
    prompt: str
    conversation_id: str | None
    native: bool = False


class _CheckedChatProvider:
    """Only this runner's provider replies pass through the chat check."""

    def __init__(self, provider: Any, check: Callable[[LLMResponse], Awaitable[None]]) -> None:
        self._provider = provider
        self._check = check

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    async def text_chat(self, **kwargs: Any) -> LLMResponse:
        response = await self._provider.text_chat(**kwargs)
        await self._check(response)
        return response

    async def text_chat_stream(self, **kwargs: Any) -> AsyncIterator[LLMResponse]:
        # An unexpected runner-level stream request still cannot release raw chunks.
        yield await self.text_chat(**kwargs)


def _cartridge_types() -> list[type[module_base.WorldModule]]:
    """发现插件包本身的卡带，避免误载安装在别处的同名模块。"""
    package = importlib.import_module(module_base.__package__)
    discovered = []
    for entry in sorted(pkgutil.iter_modules(package.__path__), key=lambda item: item.name):
        if not entry.name.startswith("mod_"):
            continue
        cartridge = importlib.import_module(f"{package.__name__}.{entry.name}")
        discovered.extend(
            candidate for candidate in vars(cartridge).values()
            if inspect.isclass(candidate)
            and candidate.__module__ == cartridge.__name__
            and issubclass(candidate, module_base.WorldModule)
        )
    return discovered


class _AstrBotProvider:
    """借用选中的宿主 Provider，将正文和用量投影为内核契约。"""

    def __init__(self, provider: Any) -> None:
        self._provider = provider
        self.provider_id = provider.meta().id

    async def generate(
        self, prompt: str, *, system_prompt: str, session_umo: str | None,
        on_dispatch: Callable[[], None],
    ) -> LlmProviderResponse:
        # 会话仅用于网关选模。推演上下文由内核传入，独立于宿主聊天历史。
        on_dispatch()
        reply = await self._provider.text_chat(prompt=prompt, system_prompt=system_prompt)
        usage = reply.usage
        return LlmProviderResponse(
            text=reply.completion_text or "",
            usage={"prompt_tokens": usage.input, "completion_tokens": usage.output,
                   "total_tokens": usage.total} if usage is not None else None,
            refused=reply.role != "assistant",
        )


class _AstrBotGateway:
    """适配 AstrBot 的默认模型及模型列表，离线没有宿主时返回空能力。"""

    def __init__(self, context: Context | None) -> None:
        self._context = context

    async def resolve_provider(
        self, provider_id: str, *, session_umo: str | None,
    ) -> _AstrBotProvider | None:
        if provider_id:
            provider = next(
                (item for item in self._providers() if item.meta().id == provider_id), None,
            )
        else:
            select = getattr(self._context, "get_using_provider_async", None)
            provider = await select(session_umo) if select is not None else None
        return _AstrBotProvider(provider) if provider is not None else None

    def _providers(self) -> Sequence[Any]:
        list_providers = getattr(self._context, "get_all_providers", None)
        return list_providers() if list_providers is not None else ()

    async def list_providers(self) -> Sequence[ProviderView]:
        return [
            {"id": meta.id, "label": meta.model or meta.id, "driver_type": meta.type}
            for meta in (provider.meta() for provider in self._providers())
        ]


async def _call_host(method: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """宿主 v4 方法多为异步，也允许离线替身直接返回值。"""
    result = method(*args, **kwargs)
    return await result if inspect.isawaitable(result) else result


class _AstrBotConversations:
    """借用宿主当前对话选择和成对写入接口。"""

    def __init__(self, manager: Any) -> None:
        self.manager = manager

    async def get_curr_conversation_id(self, session_umo: str) -> str | None:
        lookup = getattr(self.manager, "get_curr_conversation_id", None)
        return await _call_host(lookup, session_umo) if callable(lookup) else None

    async def new_conversation(self, session_umo: str) -> str:
        return await _call_host(self.manager.new_conversation, session_umo)

    async def add_message_pair(
        self, cid: str, user_message: JsonObject, assistant_message: JsonObject,
    ) -> None:
        # v4 接收 OpenAI 字典。先适配具名参数，再兼容位置参数版本；
        # 只在调用前探测签名，写入过程中抛错时不能重试，以免重复回写。
        if any(
            message.get("role") != role or not isinstance(message.get("content"), str)
            for role, message in (("user", user_message), ("assistant", assistant_message))
        ):
            raise ValueError("回写需要 user 和 assistant 两条文本消息")
        method = self.manager.add_message_pair
        signature = inspect.signature(method)
        kwargs = {"user_message": user_message, "assistant_message": assistant_message}
        cid_parameter = signature.parameters.get("cid")
        if cid_parameter is not None and cid_parameter.kind == inspect.Parameter.KEYWORD_ONLY:
            call = signature.bind(cid=cid, **kwargs)
        else:
            try:
                call = signature.bind(cid, **kwargs)
            except TypeError:
                call = signature.bind(cid, user_message, assistant_message)
        await _call_host(method, *call.args, **call.kwargs)

    async def history(self, session_umo: str, *, expected_cid: str | None = None) -> list[JsonObject]:
        """按精确 UMO 读取当前对话，保留宿主原始消息顺序和水位边界。"""
        read = getattr(self.manager, "get_conversation", None)
        cid = await self.get_curr_conversation_id(session_umo) if callable(read) else None
        if not cid or (expected_cid is not None and cid != expected_cid):
            return []
        conversation = await _call_host(read, session_umo, cid)
        # v4 某些版本按 CID 直接读取，仍须核验返回对话归属及选择是否变化。
        if getattr(conversation, "user_id", session_umo) != session_umo:
            return []
        if await self.get_curr_conversation_id(session_umo) != cid:
            return []
        history = getattr(conversation, "history", None)
        if isinstance(history, str):
            try:
                history = json.loads(history)
            except json.JSONDecodeError:
                return []
        if not isinstance(history, list) or not all(isinstance(item, dict) for item in history):
            return []
        return history


class _AstrBotNai:
    """调用时查找已激活实例，插件热重载后自动使用新的实例。"""

    def __init__(self, context: Context | None) -> None:
        self._context = context

    async def _generate_one(self, **options: Any) -> Any:
        list_stars = getattr(self._context, "get_all_stars", None)
        stars = await _call_host(list_stars) if callable(list_stars) else ()
        name = "astrbot_plugin_nai_image"
        for star in stars or ():
            if name not in (getattr(star, "name", None), getattr(star, "root_dir_name", None)):
                continue
            if not getattr(star, "activated", False):
                continue
            instance = getattr(star, "star_cls", None)
            generate = getattr(instance, "_generate_one", None)
            if not callable(generate):
                generate = getattr(instance, "generate_one", None)
            if not callable(generate):
                continue
            signature = inspect.signature(generate)
            params = signature.parameters
            accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
            # 延续卡带的默认风格、尺寸和禁用穿搭规则。参数留空时由宿主填默认值。
            options = {**options, "apply_outfit": False}
            kwargs = {
                key: value for key, value in options.items()
                if (key not in params and accepts_kwargs) or (
                    key in params and params[key].kind in (
                        inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY,
                    )
                )
            }
            for key in ("style", "size"):
                param = params.get(key)
                if param and param.default is inspect.Parameter.empty and param.kind in (
                    inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY,
                ):
                    kwargs.setdefault(key, None)
            if "prompt" not in kwargs:
                return None, "NAI 生图回调不接受场景提示词"
            signature.bind(**kwargs)
            return await _call_host(generate, **kwargs)
        return None, "NAI 生图插件未启用"


class SolarisWorldPlugin(Star):
    """从 AstrBot 数据根装配一套世界运行时，插件重载时创建新实例。"""

    def __init__(
        self, context: Context | None = None, config: Mapping[str, Any] | None = None, *,
        data_root: Path | str | None = None, llm_gateway: LlmGateway | None = None,
        list_sessions: Callable[[], Sequence[SessionView] | Awaitable[Sequence[SessionView]]] | None = None,
        conversation_mgr: Any = None, nai_generator: Any = None,
        reschedule_heartbeat: Callable[[HeartbeatSchedule], Awaitable[None]] | None = None,
        maps_root: Path | None = None,
    ) -> None:
        super().__init__(context)
        config = config if config is not None else {}
        enabled = config.get("enabled")
        auto_start = config.get("auto_start_heartbeat")
        self.enabled = True if enabled is None else enabled
        self.auto_start_heartbeat = True if auto_start is None else auto_start
        upload_mib = config.get("max_upload_size_mb")
        self._invalid_upload_limit = upload_mib is not None and (type(upload_mib) is not int or upload_mib < 0)
        self.max_upload_size_mb = DEFAULT_UPLOAD_MIB if upload_mib is None or self._invalid_upload_limit else upload_mib
        self.max_upload_bytes = self.max_upload_size_mb * MIB
        # The transport receives Base64 plus a JSON envelope.
        self.upload_body_limit = base64_length(self.max_upload_bytes) + _UPLOAD_JSON_OVERHEAD if self.max_upload_bytes else 0
        self._dashboard_upload_limits: tuple = ()
        self._maps_root = maps_root if maps_root is not None else _PLUGIN_ROOT / "maps"
        self._map_images = MapImages(self._maps_root)
        self._configured_map_version = config.get("map_version")
        self.map_version = normalize_map_version(self._configured_map_version)
        self.supported_versions: tuple[str, ...] = ()
        requested_version = self.map_version if isinstance(self.map_version, str) else repr(self.map_version)
        self.map_status = MapLoadStatus(ready=False, requested_version=requested_version)
        self.map_catalog: MapCatalog | None = None
        self.route_service: RouteService | None = None
        self.travel_service: TravelService | None = None
        self._vocechat_base_url = (config.get("vocechat_base_url") or "").strip() or _DEFAULT_VOCECHAT_URL
        # 标准布局为 <AstrBot 数据根>/plugins/<本插件>。保留安装路径以兼容插件目录
        # 为符号链接的部署。离线仓库使用自身的 data/，相对覆盖值以数据根为基准。
        default_root = (
            _PLUGIN_PATH.parent.parent if _PLUGIN_PATH.parent.name == "plugins" else _PLUGIN_ROOT / "data"
        )
        self.data_root = (
            default_root if data_root is None else _PLUGIN_ROOT / Path(data_root).expanduser()
        ).resolve()
        plugin_data = self.data_root / "plugin_data"
        self.data_dir = plugin_data / PLUGIN_NAME
        cache_override = (config.get("danbooru_cache_path") or "").strip()
        self.danbooru_cache_path = (
            self.data_root / Path(cache_override).expanduser() if cache_override else
            plugin_data / "astrbot_plugin_danbooru_lookup" / "cache.json"
        ).resolve()

        # 注入优先；默认只借用宿主管理器和插件实例，停机无需释放这些宿主对象。
        host_manager = getattr(context, "conversation_manager", None)
        if host_manager is None:
            host_manager = getattr(context, "conversations", None)
        manager = conversation_mgr if conversation_mgr is not None else host_manager
        self._gateway = llm_gateway if llm_gateway is not None else _AstrBotGateway(context)
        self._list_sessions = list_sessions if list_sessions is not None else self._discover_sessions
        self._history = _AstrBotConversations(manager)
        self._conversation_mgr = conversation_mgr if conversation_mgr is not None else self._history
        self._nai_generator = nai_generator if nai_generator is not None else _AstrBotNai(context)
        self._notify_heartbeat = reschedule_heartbeat
        self._heartbeat_wakeup = asyncio.Event()
        self._idle_wakeup = asyncio.Event()
        self._last_clock_reset: datetime | None = None
        self._idle_tasks: dict[tuple[str, str], asyncio.Task[None]] = {}

        self.world_logger: StructuredLogger | None = None
        self.db: WorldDatabase | None = None
        self.registry: Registry | None = None
        self.channel: VoceChatDMChannel | None = None
        self._modules: list[module_base.WorldModule] = []
        self._web_handlers: set[Callable[..., Awaitable[Any]]] = set()
        self._background_tasks: set[asyncio.Task] = set()
        self._request_tasks: set[asyncio.Task] = set()
        self._startup_task: asyncio.Task[None] | None = None
        self._shutdown_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._ready = False

    async def initialize(self) -> None:
        """并发初始化共享一次装配，启动中途出错也走完整停机流程。"""
        if not self.enabled or self._stopping:
            return
        if self._startup_task is None:
            self._startup_task = asyncio.create_task(self._assemble())
        try:
            await asyncio.shield(self._startup_task)
        except (Exception, asyncio.CancelledError) as error:
            if not self._stopping:
                self._log_failure("startup.failed", error)
            await self.terminate()
            raise

    async def _assemble(self) -> None:
        """内核先就绪，卡带自行登记能力、拥有资源和撤销动作。"""
        logger = self.world_logger = StructuredLogger(self.data_dir, host_logger=getattr(self, "logger", None))
        self.bus = EventBus(logger)
        registry = self.registry = Registry(logger)
        if self._invalid_upload_limit:
            logger.warning(
                "plugin_shell", "upload.limit.invalid",
                f"max_upload_size_mb 必须为非负整数，已使用默认值 {DEFAULT_UPLOAD_MIB} MiB",
            )
        self.assets = AssetStore(self.data_dir, max_upload_bytes=self.max_upload_bytes)
        await self._load_map(logger)
        db = self.db = WorldDatabase(
            self.data_dir, self.bus, map_catalog=self.map_catalog, route_service=self.route_service,
            travel_service=self.travel_service, map_status=self.map_status,
        )
        await db.initialize()
        self.clock = WorldClock()
        self.weather = WeatherEngine()
        self.llm_router = LlmRouter(db, self._gateway, logger=logger)
        self.channel = VoceChatDMChannel(self._vocechat_base_url, logger=logger)
        registry.register_channel(self.channel)
        self.console = ConsoleService(
            db, registry, logger, self.assets, list_providers=getattr(self._gateway, "list_providers", None),
            list_sessions=self._list_sessions, llm_router=self.llm_router,
            now=self.clock.wall_time, plugin_version=PLUGIN_VERSION, supported_versions=self.supported_versions,
            map_images=self._map_images,
        )
        registry.register_ui_panel(UIPanelSpec(
            id="settings", title="设置中心", icon="⚙", order=50,
            module_js="js/panels/settings.js", badge_key="recent_errors",
        ))

        dependencies = {
            "db": db, "registry": registry, "logger": logger, "assets": self.assets,
            "bus": self.bus, "event_bus": self.bus, "clock": self.clock, "weather": self.weather,
            "llm_router": self.llm_router, "world_packs_dir": _PLUGIN_ROOT / "world_packs",
            "danbooru_cache_path": self.danbooru_cache_path, "conversation_mgr": self._conversation_mgr,
            "nai_generator": self._nai_generator, "reschedule_heartbeat": self._reschedule_heartbeat,
            "get_current_conversation_id": self._history.get_curr_conversation_id,
            "get_conversation_history": lambda session, cid: self._history.history(session, expected_cid=cid),
            "map_catalog": self.map_catalog,
        }
        for cartridge_type in _cartridge_types():
            # 按公开构造参数注入依赖。卡带自己 setup，之后才覆盖启停初值，
            # 以免预登记导致会话卡带跳过拦截器和事件订阅。
            parameters = inspect.signature(cartridge_type).parameters
            cartridge = cartridge_type(**{
                name: dependencies[name] for name in parameters if name in dependencies
            })
            self._modules.append(cartridge)
            await cartridge.setup()

        await self._seed_world(registry)
        state = await db.get_world_state()
        logger.set_level(state.log_level)
        for cartridge in self._modules:
            registry.set_module_enabled(cartridge.id, state.enabled_modules.get(cartridge.id, True))
        self._register_web_routes(registry)
        await self.bus.publish(EventNames.WORLD_BOOTED, WorldBootedPayload(
            world_time_iso=state.world_time_iso, tick_count=state.tick_count,
            loaded_modules=[module.id for module in registry.get_modules(enabled_only=True)],
        ))
        self._ready = True
        if self.enabled and self.auto_start_heartbeat:
            self.start_background_task(self._run_heartbeat, name="solaris_heartbeat")

    async def _load_map(self, logger: StructuredLogger) -> None:
        """地图故障留在地图状态，独立于世界库和卡带的启动流程。"""
        requested_version = self.map_status.requested_version
        try:
            catalog = await asyncio.to_thread(load_map_catalog, self._configured_map_version, self._maps_root)
        except MapLoadError as error:
            with suppress(MapLoadError):
                self.supported_versions = await asyncio.to_thread(list_map_versions, self._maps_root)
            message = str(error)
            self.map_status = MapLoadStatus(
                ready=False, requested_version=requested_version, error_message=message,
            )
            logger.error("plugin_shell", "map.load.failed", "地图加载失败", detail={
                "requested_version": requested_version, "error_message": message,
            })
            return

        self.map_version = catalog.version
        self.supported_versions = catalog.supported_versions
        requested_version = catalog.version
        route_service = RouteService(catalog)
        self.travel_service = TravelService(route_service, policy=InstantAdvanceTimePolicy())
        self.route_service = route_service
        self.map_catalog = catalog
        self.map_status = MapLoadStatus(
            ready=True, requested_version=requested_version, active_version=catalog.version,
            schema_version=catalog.schema_version, node_count=catalog.node_count,
            edge_count=catalog.edge_count, world_units_per_meter=catalog.world_units_per_meter,
        )

    async def _seed_world(self, registry: Registry) -> None:
        """把已校验的目录交给世界包卡带完成播种或地图同步。"""
        if self.map_catalog is None:
            return
        loader = registry.get_module_by_namespace("world_packs")
        sync = getattr(loader, "sync_map_catalog_to_db", None)
        if sync is None:
            raise RuntimeError("初始化信标地图需要世界内容包卡带")
        await sync(self.map_catalog)

    async def _discover_sessions(self) -> list[SessionView]:
        """枚举宿主已有 UMO。仅用平台元数据分类，显示标签不读取私聊标题或正文。"""
        characters = (await self.db.read_console_state())["characters"]
        listings: dict[tuple[str, str], SessionView] = {}
        for character in characters:
            for binding in character.channel_bindings:
                umo = binding.bound_session_umo
                if umo:
                    listings[binding.channel_type, umo] = {
                        "session_umo": umo, "channel_type": binding.channel_type, "label": umo,
                    }
        bound_origins = {item["session_umo"] for item in listings.values()}
        try:
            manager = self._history.manager
            filtered = getattr(manager, "get_filtered_conversations", None)
            list_all = getattr(manager, "get_conversations", None)
            platforms = getattr(getattr(self.context, "platform_manager", None), "platform_insts", ())
            platform_types = {meta.id: meta.name for meta in (inst.meta() for inst in platforms or ())}
            if callable(filtered) and "include_history" in inspect.signature(filtered).parameters:
                # 新版可以分页查询纯元数据，首屏无须加载所有宿主私聊记录。
                conversations = []
                page = 1
                while True:
                    batch, total = await _call_host(filtered, page=page, page_size=100, include_history=False)
                    conversations.extend(batch)
                    if not batch or len(conversations) >= total:
                        break
                    page += 1
            else:
                conversations = await _call_host(list_all) if callable(list_all) else ()
            for conversation in conversations or ():
                umo = getattr(conversation, "user_id", None)
                if not isinstance(umo, str):
                    continue
                parts = umo.split(":", 2)
                if len(parts) != 3 or not all(parts):
                    continue
                platform_id, kind, _ = parts
                platform_type = platform_types.get(platform_id, platform_id)
                if platform_id not in platform_types and umo in bound_origins:
                    continue
                if platform_type in {"vocechat", "vocechat_dm"}:
                    if kind != "FriendMessage":
                        continue
                    platform_type = "vocechat_dm"
                listings.setdefault((platform_type, umo), {
                    "session_umo": umo, "channel_type": platform_type, "label": umo,
                })
        except Exception as error:
            # 宿主版本差异或会话列表不可用时保留已绑定项，首屏可继续加载。
            self._log_failure("sessions.discovery.failed", error)
        return list(listings.values())

    def _director(self) -> Any:
        director = self.registry.get_module_by_namespace("director")
        if director is not None and self.registry.is_module_enabled(director.id):
            return director
        return None

    async def _reschedule_heartbeat(self, schedule: HeartbeatSchedule | None = None) -> None:
        # 先发唤醒信号。调度协程从导演重读最新状态，不使用可能已过期的回调参数。
        self._heartbeat_wakeup.set()
        if self._notify_heartbeat is None or self._stopping:
            return
        try:
            if schedule is None:
                director = self._director()
                schedule = await director.heartbeat_schedule() if director is not None else None
            if schedule is not None:
                await self._notify_heartbeat(schedule)
        except Exception as error:
            self._log_failure("heartbeat.reschedule.failed", error)

    async def _run_heartbeat(self) -> None:
        """全局唯一墙钟调度器。到点前重读有效间隔，跨日与补偿由导演结算。"""
        loop = asyncio.get_running_loop()
        last_beat = loop.time()
        clock_reset = self._last_clock_reset
        can_tick = False
        restart = True
        wakeup = self._heartbeat_wakeup
        while self.enabled and not self._stopping:
            # 在读取状态前消费上次信号，读取过程中到达的变更仍留在 Event 中。
            wakeup.clear()
            delay = None
            try:
                director = self._director()
                if director is not None:
                    schedule = await director.heartbeat_schedule()
                    if wakeup.is_set():
                        continue
                    if clock_reset != self._last_clock_reset or (
                        schedule.regular_heartbeat_enabled and not can_tick
                    ):
                        last_beat = loop.time()
                    clock_reset = self._last_clock_reset
                    can_tick = schedule.regular_heartbeat_enabled
                    if restart:
                        await director.run_heartbeat(restart=True, last_aligned_at=clock_reset)
                        restart = False
                        last_beat = loop.time()
                        continue
                    if can_tick:
                        delay = schedule.effective_tick_interval_minutes * _SECONDS_PER_MINUTE
                        delay -= loop.time() - last_beat
                        if delay <= 0:
                            await director.run_heartbeat(last_aligned_at=clock_reset)
                            last_beat = loop.time()
                            continue
                else:
                    can_tick = False
            except Exception as error:
                # 调度锁冲突可重试；其余启动补偿异常可能已部分提交，下一拍恢复常规调度。
                busy = isinstance(error, DatabaseError) and error.code == "TICK_IN_PROGRESS"
                if not busy:
                    restart = False
                    last_beat = loop.time()
                    self._log_failure("heartbeat.failed", error)
                delay = _HEARTBEAT_RETRY_SECONDS
            try:
                async with asyncio.timeout(delay):
                    await wakeup.wait()
            except TimeoutError:
                # 重新读取巡航/暂停状态，再判断到点，避免推演使用旧间隔。
                pass

    async def _find_binding(
        self, session_umo: str,
    ) -> tuple[CharacterProfile, ChannelBinding, str, int] | None:
        if not self.enabled or not self._ready or self._stopping:
            return None
        view = await self.db.read_console_state()
        matches = [
            (character, binding)
            for character in view["characters"]
            if character.active_tier != "dormant"
            for binding in character.channel_bindings
            if binding.enabled and binding.bound_session_umo == session_umo
        ]
        if len(matches) != 1 or self._stopping:
            return None
        character, binding = matches[0]
        state = view["world_state"]
        return character, binding, state.player_location_id, state.chat_idle_summary_minutes

    @staticmethod
    def _private_chat_origin(event: AstrMessageEvent) -> str | None:
        if isinstance(event, AgentWakeupEvent):
            return None
        session = getattr(event, "unified_msg_origin", None)
        parts = session.split(":", 2) if isinstance(session, str) else []
        is_private = getattr(event, "is_private_chat", None)
        if (len(parts) == 3 and all(parts) and parts[1] in {"FriendMessage", "PrivateMessage"}
                and (not callable(is_private) or is_private())):
            return session
        return None

    @filter.on_waiting_llm_request(priority=-100)
    async def prepare_location_reply(self, event: AstrMessageEvent) -> None:
        # 4.30.0-beta.2 reads this event flag again after the waiting hook, before
        # fixing both AgentInput.streaming and the platform presentation mode.
        session = self._private_chat_origin(event)
        if (session is not None and await self._find_binding(session) is not None
                and self.registry.is_module_enabled("mod_chat_bridge")):
            event.set_extra("enable_streaming", False)

    @filter.on_agent_begin()
    async def prepare_native_location_reply(self, event: AstrMessageEvent, run_context: Any) -> None:
        guard = event.get_extra(_LOCATION_GUARD_EXTRA)
        if not isinstance(guard, _BoundChatReply):
            return
        context = run_context.context
        runtime = getattr(context, "_runtime", None)
        ref = getattr(context, "agent_session", None)
        if (getattr(ref, "runtime", None) != "astrbot" or guard.conversation_id is None
                or ref.session_id != guard.conversation_id or context.event is not event):
            return
        guard.native = True
        # In 4.30.0-beta.2 the begin hook exposes the context, whereas the host
        # owns the runner. Pin the private lookup to this exact main execution.
        session = getattr(runtime, "_sessions", {}).get(("main", ref.session_id))
        runner = getattr(session, "_runner", None)
        if (getattr(session, "umo", None) != guard.binding.bound_session_umo
                or getattr(runner, "run_context", None) is not run_context):
            self._log_failure("chat.location_runner_unavailable", RuntimeError())
            event.stop_event()
            # The host polls the stop flag. Cancel here before the first model call.
            raise asyncio.CancelledError()

        async def check(response: LLMResponse) -> None:
            prompt = guard.prompt
            for message in reversed(run_context.messages):
                if message.role == "user":
                    if getattr(message, "_turn_continuation", False) and isinstance(message.content, list):
                        prompt = "".join(
                            part.text for part in message.content
                            if getattr(part, "type", None) == "text" and not getattr(part, "_no_save", False)
                        ).strip()
                    break
            await self._ground_host_reply(guard, response, prompt)

        # The native runner copies replies into its event journal before calling
        # on_llm_response. Wrap its own provider references before any model call.
        runner.streaming = False
        runner.provider = _CheckedChatProvider(runner.provider, check)
        runner.fallback_providers = [_CheckedChatProvider(provider, check) for provider in runner.fallback_providers]

    @filter.on_llm_response()
    async def ground_buffered_location_reply(self, event: AstrMessageEvent, response: LLMResponse) -> None:
        # Non-native host runners call this with the same buffered response they
        # use for the result chain and the later local transcript write.
        guard = event.get_extra(_LOCATION_GUARD_EXTRA)
        if isinstance(guard, _BoundChatReply) and not guard.native:
            await self._ground_host_reply(guard, response, guard.prompt)

    async def _ground_host_reply(self, guard: _BoundChatReply, response: LLMResponse, prompt: str) -> None:
        if not self._ready or self._stopping or response.role != "assistant":
            return
        bridge = self.registry.get_module_by_namespace("chat_bridge")
        if bridge is None or not self.registry.is_module_enabled(bridge.id):
            return
        text = response.completion_text or ""
        final = not response.tools_call_name
        try:
            checked = await bridge.ground_location_reply(
                guard.character_id, guard.binding, prompt, text, final=final,
            )
        except Exception as error:
            self._log_failure("chat.location_check.failed", error)
            checked = _LOCATION_UNAVAILABLE if final else ""
        if checked != text:
            # The beta.2 setter updates the Plain components if a chain exists.
            response.completion_text = checked

    @filter.on_llm_request()
    async def on_llm_request(self, event: AstrMessageEvent, req: ProviderRequest) -> None:
        """宿主钩子只消费精确绑定；运行中的拦截随插件请求一起停机。"""
        if not self.enabled or not self._ready or self._stopping:
            return
        session_umo = (
            getattr(event, "unified_msg_origin", None) or getattr(req, "session_umo", None)
            or getattr(req, "unified_msg_origin", None) or getattr(req, "session_id", None)
        )
        if not isinstance(session_umo, str) or not session_umo.strip():
            return
        trace_id = uuid4().hex
        task = asyncio.create_task(self._intercept_request(event, req, session_umo, trace_id))
        self._request_tasks.add(task)
        try:
            await task
        except asyncio.CancelledError:
            if not self._stopping:
                raise
        except Exception as error:
            self._log_failure("chat.before_llm.failed", error, trace_id=trace_id)
        finally:
            self._request_tasks.discard(task)

    async def _selected_host_persona(self, event: AstrMessageEvent) -> Mapping[str, Any]:
        get_extra = getattr(event, "get_extra", None)
        lookup = getattr(getattr(self.context, "persona_manager", None), "get_persona_v3_by_id", None)
        if not callable(get_extra) or not callable(lookup):
            return {}
        persona_id = get_extra("_trace_persona_id")
        if not isinstance(persona_id, str) or not persona_id:
            return {}
        persona = await _call_host(lookup, persona_id)
        return persona if isinstance(persona, Mapping) else {}

    @staticmethod
    def _remove_host_persona_examples(req: ProviderRequest, persona: Mapping[str, Any]) -> None:
        # AstrBot 把已选人格的预设对话插在历史前。前置插件也可能在它们前面插入临时记忆。
        contexts = getattr(req, "contexts", None)
        if not isinstance(contexts, list) or not contexts:
            return
        examples = persona.get("_begin_dialogs_processed")
        if not isinstance(examples, list) or not examples or not all(
            isinstance(example, Mapping) and example.get("_no_save") is True for example in examples
        ):
            return
        # 仅在开头的临时消息中移除完整、完全匹配的预设对话。
        for start, message in enumerate(contexts):
            if not isinstance(message, Mapping) or message.get("_no_save") is not True:
                break
            end = start + len(examples)
            if contexts[start:end] == examples:
                req.contexts = contexts[:start] + contexts[end:]
                break

    async def _intercept_request(
        self, event: AstrMessageEvent, req: ProviderRequest, session_umo: str, trace_id: str,
    ) -> None:
        match = await self._find_binding(session_umo)
        if match is None:
            return
        character, binding, player_location, _ = match
        # The host request already identifies its conversation on the normal v4 path.
        # Older request objects may not carry it; pin the host's current selection instead.
        cid = getattr(getattr(req, "conversation", None), "cid", None)
        try:
            if not isinstance(cid, str) or not cid:
                cid = await self._history.get_curr_conversation_id(session_umo)
            self._reset_idle_timer(character.id, binding, trace_id, cid)
        except Exception as error:
            self._log_failure("chat.idle_schedule.failed", error, trace_id=trace_id)
        ctx = PromptInterceptContext(
            character_id=character.id, session_umo=session_umo, persona_mode=binding.persona_mode,
            is_face_to_face=character.current_location_id == player_location,
            location_id=character.current_location_id, trace_id=trace_id,
        )
        prompt = getattr(req, "system_prompt", None) or ""
        takeover_applied = False
        host_persona: Mapping[str, Any] = {}
        for interceptor in self.registry.get_prompt_interceptors():
            takeover = binding.persona_mode == "takeover" and interceptor.id == "mod_chat_bridge"
            interceptor_prompt = prompt
            if takeover:
                try:
                    host_persona = await self._selected_host_persona(event)
                    host_text = host_persona.get("prompt")
                    if isinstance(host_text, str) and host_text.strip():
                        # 卡带处理宿主人格标签。只有无标签时才匹配宿主配置的完整原文。
                        original_text = re.escape(host_text.strip())
                        wrapped = r"<persona_instructions>\r?\n" + original_text + r"\r?\n</persona_instructions>"
                        if re.search(wrapped, prompt) is None:
                            pattern = r"(?m)^" + original_text + r"(?=\r?$)"
                            interceptor_prompt = re.sub(pattern, "", prompt, count=1)
                except Exception as error:
                    self._log_failure("chat.persona_lookup.failed", error, trace_id=trace_id)
            try:
                revised = await interceptor.intercept_system_prompt(ctx, interceptor_prompt)
                if not isinstance(revised, str):
                    raise TypeError("拦截器必须返回文本")
                if takeover:
                    takeover_applied = revised != interceptor_prompt
                    if not takeover_applied:
                        continue
                prompt = revised
            except Exception as error:
                self._log_failure("chat.interceptor.failed", error, trace_id=trace_id, interceptor_id=interceptor.id)

        # 模型及数据库读取均可挂起。发布前复核绑定，避免将旧角色的 Prompt 写入已转绑会话。
        current = await self._find_binding(session_umo)
        if current is None or current[0].id != character.id or current[1] != binding:
            return
        if takeover_applied:
            try:
                self._remove_host_persona_examples(req, host_persona)
            except Exception as error:
                self._log_failure("chat.persona_examples.failed", error, trace_id=trace_id)
        req.system_prompt = prompt
        if (self._private_chat_origin(event) == session_umo and callable(getattr(event, "set_extra", None))
                and self.registry.is_module_enabled("mod_chat_bridge")):
            player = getattr(req, "prompt", None)
            if not isinstance(player, str):
                player = getattr(event, "message_str", "") or ""
            address = re.match(r"^\s*@?([^，,：:\s]{2,})[，,：:\s]+", player)
            if address and character.name.endswith(address[1]):
                player = player[address.end():]
            event.set_extra(_LOCATION_GUARD_EXTRA, _BoundChatReply(character.id, binding, player, cid))
            # The third-party process stage reads the same flag after this hook.
            event.set_extra("enable_streaming", False)
        proactive_enabled = self.registry.is_module_enabled("mod_proactive")
        await self.bus.publish(EventNames.CHAT_BEFORE_LLM, ChatBeforeLLMPayload(**asdict(ctx)))
        if not proactive_enabled and not self._stopping:
            at = self.clock.wall_time()
            state = await self.db.update_world_state(self.clock.player_activity_patch(at=at))
            await self._reschedule_heartbeat(self.clock.heartbeat_schedule(state, at=at))
        else:
            self._heartbeat_wakeup.set()

    def _reset_idle_timer(
        self, character_id: str, binding: ChannelBinding, trace_id: str, conversation_id: str | None,
    ) -> None:
        key = character_id, binding.bound_session_umo
        previous = self._idle_tasks.get(key)
        if previous is not None:
            previous.cancel()
        received_at = asyncio.get_running_loop().time()
        task = self.start_background_task(
            lambda: self._wait_for_idle(key, binding, received_at, trace_id, conversation_id),
            name="solaris_chat_idle",
        )
        if task is not None:
            self._idle_tasks[key] = task

            def discard(done: asyncio.Task[None]) -> None:
                # 已取消的旧计时器完成时，不能误摘同一会话的新计时器。
                if self._idle_tasks.get(key) is done:
                    del self._idle_tasks[key]

            task.add_done_callback(discard)

    async def _wait_for_idle(
        self, key: tuple[str, str], binding: ChannelBinding, received_at: float, trace_id: str,
        conversation_id: str | None,
    ) -> None:
        character_id, session_umo = key
        loop = asyncio.get_running_loop()
        while True:
            changed = self._idle_wakeup
            match = await self._find_binding(session_umo)
            if match is None or match[0].id != character_id or match[1] != binding:
                return
            idle_minutes = match[3]
            remaining = received_at + idle_minutes * _SECONDS_PER_MINUTE - loop.time()
            if remaining > 0:
                try:
                    async with asyncio.timeout(remaining):
                        await changed.wait()
                except TimeoutError:
                    pass
                continue
            if changed.is_set():
                continue

            if conversation_id is None:
                return
            messages = await self._history.history(session_umo, expected_cid=conversation_id)
            current = await self._find_binding(session_umo)
            if current is None or current[0].id != character_id or current[1] != binding:
                return
            if current[3] != idle_minutes or changed.is_set():
                continue
            if messages:
                # M5 按宿主原始历史的消息边界筛选完整问答，并负责原子提交水位。
                await self.bus.publish(EventNames.CHAT_IDLE_SUMMARY, ChatIdleSummaryPayload(
                    character_id=character_id, session_umo=session_umo, messages=messages,
                    trace_id=trace_id, idle_minutes=idle_minutes, conversation_id=conversation_id,
                ))
            return

    def _register_web_routes(self, registry: Registry) -> None:
        """URL 取自登记声明。停用卡带仍保留路由，以便热启用和返回 409。"""
        register = getattr(self.context, "register_web_api", None)
        if register is None:
            return
        self._register_dashboard_upload_limit()
        for kind, description in (("tiles", "读取地图瓦片"), ("overlays", "读取地图叠加层")):
            handler = self._map_file_handler(kind)
            path = f"/{PLUGIN_NAME}/console/map/{kind}/<path:path>"
            self._web_handlers.add(handler)
            register(path, handler, ["GET"], description)
        routes = [(spec.path, spec, None) for spec in self.console.web_routes()]
        for cartridge in registry.get_modules():
            namespace = cartridge.route_namespace
            routes.extend(
                (f"console/mod/{namespace}/{spec.path}", spec, namespace)
                for spec in cartridge.web_routes()
            )
        for short_path, spec, namespace in routes:
            full_path = f"/{PLUGIN_NAME}/{short_path}"
            handler = self._web_handler(full_path, spec, namespace)
            methods = [spec.method]
            # 先登记撤销信息，宿主即使在写入后抛错，半启动也能清理。
            self._web_handlers.add(handler)
            register(full_path, handler, methods, spec.description)

    def _register_dashboard_upload_limit(self) -> None:
        # AstrBot v4's FastAPI middleware consults this table before plugin dispatch.
        dashboard = sys.modules.get("astrbot.dashboard.server")
        limits = getattr(dashboard, "_BODY_LIMIT_OVERRIDES", None)
        if not isinstance(limits, tuple):
            return
        limit = self.upload_body_limit or float("inf")
        self._dashboard_upload_limits = tuple(
            (prefix + _UPLOAD_PATH, limit) for prefix in ("/api/plug", "/api/v1/plugins/extensions")
        )
        dashboard._BODY_LIMIT_OVERRIDES = self._dashboard_upload_limits + limits

    def _map_file_handler(self, kind: str) -> Callable[..., Awaitable[Any]]:
        async def handler(path: str) -> Any:
            if self._stopping or not self._ready:
                return self._unavailable()
            try:
                file, mime = await asyncio.to_thread(self._map_images.resolve, kind, path)
            except MapImageError as error:
                return JSONResponse(
                    {"status": "error", "code": "MAP_IMAGE_UNAVAILABLE", "message": str(error)},
                    status_code=error.status,
                )
            return file_response(file, content_type=mime, headers={
                "Cache-Control": "private, max-age=86400",
                "X-Content-Type-Options": "nosniff",
            })

        return handler

    async def _after_console_write(self, path: str, body: JsonObject) -> None:
        if path in _IDLE_ROUTES:
            # 广播给所有会话计时器。旧 Event 先唤醒当前等待者，新 Event 供下次等待。
            previous = self._idle_wakeup
            self._idle_wakeup = asyncio.Event()
            previous.set()
        if path in _HEARTBEAT_ROUTES:
            clock_patch = body.get("world_settings", {}) if path == "console/settings/save" else body
            if path == "console/snapshots/restore" or (
                path in {"console/clock", "console/settings/save"} and _CLOCK_BASIS_FIELDS & clock_patch.keys()
            ):
                # 切档/读档后丢弃旧墙钟基准，避免下次推进把停顿或旧时间线算进来。
                self._last_clock_reset = self.clock.wall_time()
            await self._reschedule_heartbeat()

    def _web_handler(
        self, path: str, spec: RouteSpec, namespace: str | None,
    ) -> Callable[[], Awaitable[JSONResponse]]:
        """生成 AstrBot 所需的无参协程，统一处理请求、响应和 P0-5。"""
        async def dispatch() -> JSONResponse:
            # 新版 v4 用 query，兼容早期宿主及其离线请求替身的 args。
            query_values = getattr(request, "query", None)
            query = dict(getattr(request, "args", {}) if query_values is None else query_values)
            read_body = getattr(request, "body", None)
            if path == _UPLOAD_PATH and self.upload_body_limit:
                declared = getattr(request, "headers", {}).get("content-length", "")
                if ((declared.isdecimal() and int(declared) > self.upload_body_limit)
                        or (read_body and len(await read_body()) > self.upload_body_limit)):
                    return JSONResponse({
                        "status": "error", "code": "UPLOAD_BODY_TOO_LARGE",
                        "message": f"图片上传上限为 {self.max_upload_size_mb} MiB",
                    }, status_code=413)
            if spec.method == "GET":
                # 显式请求体违反 GET DTO 约定，仍交服务层先检查调试和启停门禁。
                body = None if read_body is not None and await read_body() else {}
            else:
                missing_json: JsonObject = {}
                try:
                    body = await request.json(default=missing_json)
                except json.JSONDecodeError:
                    body = None
                if body is missing_json and read_body is not None and await read_body():
                    body = None
            if namespace is None:
                status, data = await spec.handler(query, body)
            else:
                status, data = await self.console.dispatch_module_route(namespace, spec, query, body)

            if status == 200:
                if spec.method == "POST":
                    short_path = spec.path if namespace is None else f"console/mod/{namespace}/{spec.path}"
                    await self._after_console_write(short_path, body)
                envelope = {"status": "ok", "data": data,
                            "server_time_iso": self.console.wall_time().isoformat()}
            elif status == 500:
                return self._internal_error(path)
            else:
                envelope = {"status": "error", "code": data["code"], "message": data["message"]}
            return JSONResponse(sanitize_value(envelope), status_code=status)

        async def handler() -> JSONResponse:
            if self._stopping or not self._ready:
                return self._unavailable()
            try:
                # 自有任务完成前保留引用。卸载可以取消正在处理的请求，
                # 宿主外层请求则仍可收到正常 HTTP 响应。
                task = asyncio.create_task(dispatch())
                self._request_tasks.add(task)
                try:
                    return await task
                finally:
                    self._request_tasks.discard(task)
            except asyncio.CancelledError:
                if self._stopping:
                    return self._unavailable()
                raise
            except Exception as error:
                # 也保护请求解析、服务转接、脱敏和响应序列化这一整层。
                return self._internal_error(path, error)

        return handler

    def _internal_error(self, path: str, error: Exception | None = None) -> JSONResponse:
        # 错误正文遵守固定 P0-5 契约，HTTP 调用方可从响应头关联脱敏日志。
        trace_id = uuid4().hex
        self._log_failure("route.failed", error if error is not None else RuntimeError(),
                          trace_id=trace_id, route=path)
        return JSONResponse(
            {"status": "error", "code": "INTERNAL_ERROR", "message": _INTERNAL_MESSAGE},
            status_code=500, headers={"X-Trace-Id": trace_id},
        )

    @staticmethod
    def _unavailable() -> JSONResponse:
        return JSONResponse(
            {"status": "error", "code": "WORLD_UNAVAILABLE", "message": "世界引擎尚未就绪或正在停机"},
            status_code=503,
        )

    def start_background_task(
        self, run: Callable[[], Coroutine[Any, Any, None]], *, name: str,
    ) -> asyncio.Task[None] | None:
        """供 M7.2 登记心跳或会话闲置协程；接收工厂可在停机时直接拒绝。"""
        if not self._ready or self._stopping:
            return None
        task = asyncio.create_task(run(), name=name)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_done)
        return task

    def _background_done(self, task: asyncio.Task[None]) -> None:
        self._background_tasks.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            self._log_failure("background.failed", error)

    def _log_failure(
        self, action: str, error: BaseException, *, trace_id: str = "", **detail: str,
    ) -> None:
        if self.world_logger is not None:
            # 异常字符串可能包含请求、服务器路径或凭据。仅登记安全的定位字段。
            with suppress(Exception):
                self.world_logger.log(
                    "ERROR", "plugin_shell", action, _INTERNAL_MESSAGE,
                    trace_id=trace_id or uuid4().hex, detail={**detail, "exception_type": type(error).__name__},
                )

    async def terminate(self) -> None:
        """停止接收新任务；多个卸载调用等待同一次逆序清理。"""
        self._stopping = True
        self._ready = False
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.create_task(self._shutdown())
        await asyncio.shield(self._shutdown_task)

    async def _clean_up(self, action: str, callback: Callable[[], Any]) -> bool:
        try:
            result = callback()
            if inspect.isawaitable(result):
                await result
        except (Exception, asyncio.CancelledError) as error:
            self._log_failure(action, error)
            return False
        return True

    def _unregister_web_routes(self) -> None:
        # v4 暴露注册列表。按处理器身份摘除，以免移除已由新实例接替的路由。
        routes = getattr(self.context, "registered_web_apis", None)
        if isinstance(routes, list):
            owned = {id(handler) for handler in self._web_handlers}
            routes[:] = [entry for entry in routes if id(entry[1]) not in owned]
        self._web_handlers.clear()
        if self._dashboard_upload_limits:
            dashboard = sys.modules.get("astrbot.dashboard.server")
            if dashboard is not None:
                dashboard._BODY_LIMIT_OVERRIDES = tuple(
                    entry for entry in dashboard._BODY_LIMIT_OVERRIDES
                    if not any(entry is owned for owned in self._dashboard_upload_limits)
                )
            self._dashboard_upload_limits = ()

    async def _shutdown(self) -> None:
        """先取消任务，再卸载卡带、关闭通道、SQLite，最后刷新日志。"""
        # 装配也可能停在 setup 或迁移中。等待它响应取消后再清理，
        # 以免仍在登记资源。initialize 的外层会共享这个清理任务。
        if self._startup_task is not None and not self._startup_task.done():
            self._startup_task.cancel()
            with suppress(Exception, asyncio.CancelledError):
                await self._startup_task

        tasks = self._background_tasks | self._request_tasks
        for task in tasks:
            task.cancel()
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=_SHUTDOWN_TIMEOUT_SECONDS)
            if pending:
                self._log_failure("shutdown.tasks.timeout", TimeoutError(), count=str(len(pending)))
        await self._clean_up("shutdown.web_routes.failed", self._unregister_web_routes)

        while self._modules:
            cartridge = self._modules.pop()
            if not await self._clean_up("shutdown.cartridge.failed", cartridge.teardown):
                # 自定义 teardown 即使在调用基类前失败，也要执行已登记的撤销动作。
                await self._clean_up("shutdown.cartridge.cleanup.failed", lambda: module_base.WorldModule.teardown(cartridge))
            if self.registry.get_module(cartridge.id) is cartridge:
                await self._clean_up("shutdown.cartridge.unregister.failed", lambda: self.registry.unregister_module(cartridge.id))
        if self.registry is not None:
            await self._clean_up("shutdown.panel.failed", lambda: self.registry.unregister_ui_panel("settings"))

        channels = list(self.registry.get_channels()) if self.registry is not None else []
        if self.channel is not None and self.channel not in channels:
            channels.append(self.channel)
        for channel in reversed(channels):
            await self._clean_up("shutdown.channel.unregister.failed", lambda: self.registry.unregister_channel(channel.channel_type))
            await self._clean_up("shutdown.channel.failed", channel.close)
        # VoceChat 连接池由通道关闭，卡带自有 HTTP 会话已在 teardown 关闭。
        if self.db is not None:
            await self._clean_up("shutdown.database.failed", self.db.close)
        self.travel_service = None
        self.route_service = None
        self.map_catalog = None
        self.map_status = MapLoadStatus(
            ready=False, requested_version=self.map_status.requested_version,
            error_message=self.map_status.error_message,
        )
        if self.world_logger is not None:
            await self._clean_up("shutdown.logger.failed", self.world_logger.aclose)
