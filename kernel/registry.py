"""六类微内核能力插槽，以及控制台使用的公开能力清单。

宿主和卡带在同一事件循环内同步登记能力。注册表保存声明与启停状态，
卡带及宿主仍负责资源所有权、生命周期和持久化。清单按 HTTP 契约投影。
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic, TypeVar
from urllib.parse import unquote_plus

from .contracts import (
    CONTRACT_VERSION,
    ChannelAdapter,
    ContentSource,
    JsonObject,
    LoggerProtocol,
    LlmPurposeSpec,
    MediaProvider,
    PromptInterceptContext as PromptInterceptContext,
    PromptInterceptor as PromptInterceptor,
)
from .models import LogLevel, SettingFieldSpec, UIPanelSpec

if TYPE_CHECKING:
    # 基类位于卡带层，注册表运行时只通过声明接口读取实例。
    if "." in __package__:
        from ..modules.base import WorldModule
    else:
        from modules.base import WorldModule

_Capability = TypeVar("_Capability")

# 注册表独立于日志组件。两处分别在公开清单和日志的输出边界遮盖凭据。
_REDACTED = "***REDACTED***"
_CREDENTIAL_NAME = (
    r"(?:api|access|subscription|private)[-_ ]?key|client[-_ ]?secret|"
    r"credentials?|secret|password|passwd|passphrase|"
    r"(?:(?:access|refresh|auth|session|bot|id)[-_ ]?)?token|"
    r"(?:proxy[-_ ]?)?authorization|(?:set[-_ ]?)?cookies?|signature|sig"
)
_CREDENTIAL_FIELD = rf"(?:[a-z][a-z0-9]*[-_])*(?:{_CREDENTIAL_NAME})"
_PRIVATE_KEY = re.compile(_CREDENTIAL_FIELD, re.I | re.ASCII)
_KEY_BOUNDARY = r"(?<![A-Za-z0-9_.-])"
_QUOTED_VALUE = r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
_UNQUOTED_VALUE = r"""[^\s"'<>`,;)}\]&#，。；、！？）】]+"""
_ASSIGNMENT = re.compile(
    rf"""({_KEY_BOUNDARY}["']?{_CREDENTIAL_FIELD}["']?[ \t]*[:=][ \t]*)"""
    rf"""(?!Digest[ \t]+{re.escape(_REDACTED)})"""
    rf"""({_QUOTED_VALUE}|(?:Bearer|Basic)[ \t]+{_UNQUOTED_VALUE}|{_UNQUOTED_VALUE})""",
    re.I,
)
_HEADER_VALUE = r"""[^\s"'<>;,，。；、！？）】]+"""
_HEADER_PAIR = rf"[A-Za-z0-9!#$%&'*+.^_|~-]+[ \t]*=[ \t]*(?:{_QUOTED_VALUE}|{_HEADER_VALUE})"
# Set-Cookie 的日期属性包含逗号与空格，需先于普通字段匹配。
_COOKIE_EXPIRES = r"Expires[ \t]*=[ \t]*[A-Za-z]{3},[ \t]+[A-Za-z0-9: -]+[ \t]+GMT\b"
_COOKIE_HEADER = re.compile(
    rf"{_KEY_BOUNDARY}((?:Set-)?Cookie[ \t]*:[ \t]*){_HEADER_PAIR}"
    rf"(?:[ \t]*;[ \t]*(?:{_COOKIE_EXPIRES}|{_HEADER_PAIR}|Secure\b|HttpOnly\b|Partitioned\b))*",
    re.I,
)
_DIGEST_HEADER = re.compile(
    rf"{_KEY_BOUNDARY}((?:Proxy-)?Authorization[ \t]*:[ \t]*Digest[ \t]+)"
    rf"(?:{_HEADER_PAIR}(?:[ \t]*,[ \t]*{_HEADER_PAIR})*|{_UNQUOTED_VALUE})",
    re.I,
)
_AUTH_SCHEME = re.compile(rf"{_KEY_BOUNDARY}((?:Bearer|Basic)[ \t]+)[A-Za-z0-9._~+/=-]+", re.I)
_PROVIDER_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:sk-[A-Za-z0-9_-]{3,}|"
    r"(?:gh[pousr]_|github_pat_|xox[baprs]-)[A-Za-z0-9_-]{8,})"
)
_URL_USERINFO = re.compile(r"""(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]*://)[^/\s?#"'<>]+@""")
_URL_PARAMETER = re.compile(r"""([?&#])([%A-Za-z0-9_+.-]+)=([^&#\s"'<>，。；、！？）】]+)""")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _is_credential_field(key: str) -> bool:
    """按整个字段名分类，避免将 token_count 等业务字段当成凭据。"""
    normalized = _CAMEL_BOUNDARY.sub("_", key).replace(".", "_")
    return _PRIVATE_KEY.fullmatch(normalized) is not None


def _mask_query_value(match: re.Match[str]) -> str:
    """识别百分号编码的查询键，保留 URL 主机及其他参数。"""
    key = unquote_plus(match[2])
    if key.casefold() == "key" or _is_credential_field(key):
        return f"{match[1]}{match[2]}={_REDACTED}"
    return match[0]


def _mask_assignment(match: re.Match[str]) -> str:
    """只替换凭据值，保留字段名、分隔符和成对引号。"""
    value = match[2]
    quote = value[0] if value[0] in "\"'" else ""
    return f"{match[1]}{quote}{_REDACTED}{quote}"


@dataclass
class _EnabledEntry(Generic[_Capability]):
    """把运行实例与注册表的启停状态绑定，状态不依赖实例私有属性。"""

    value: _Capability
    enabled: bool


@dataclass(frozen=True)
class _ModuleDeclaration:
    """保留登记时的公开声明及面板归属，避免卸载时再次执行卡带代码。"""

    module: WorldModule
    route_namespace: str
    name: str
    desc: str
    settings: tuple[JsonObject, ...]
    purposes: tuple[LlmPurposeSpec, ...]
    panel_ids: tuple[str, ...]


@dataclass(frozen=True)
class _PanelEntry:
    """独立面板的归属为空，卡带面板在所属卡带注销时一并撤销。"""

    spec: UIPanelSpec
    module_id: str | None = None


def _public_text(value: str) -> str:
    """只遮盖能识别的凭据片段，保留其余公开说明及用量术语。"""
    if "://" in value and "@" in value:
        value = _URL_USERINFO.sub(rf"\g<1>{_REDACTED}@", value)
    if "=" in value and any(separator in value for separator in "?&#"):
        value = _URL_PARAMETER.sub(_mask_query_value, value)
    # 按头部的成对字段定位凭据，保留其后的中文和正常业务词。
    if ":" in value:
        value = _COOKIE_HEADER.sub(rf"\g<1>{_REDACTED}", value)
        value = _DIGEST_HEADER.sub(rf"\g<1>{_REDACTED}", value)
    if "=" in value or ":" in value:
        value = _ASSIGNMENT.sub(_mask_assignment, value)
    value = _AUTH_SCHEME.sub(rf"\g<1>{_REDACTED}", value)
    return _PROVIDER_TOKEN.sub(_REDACTED, value)


def _public_default(value: Any) -> Any:
    """递归清理默认值中的凭据并复制 JSON 容器。"""
    if isinstance(value, str):
        return _public_text(value)
    if isinstance(value, dict):
        return {
            key: _public_default(item)
            for key, item in value.items()
            if not _is_credential_field(key)
        }
    if isinstance(value, (list, tuple)):
        return [_public_default(item) for item in value]
    return value


def _setting_dto(field: SettingFieldSpec) -> JsonObject:
    """校验并固定控件字段、选项形状和可公开的 JSON 默认值。"""
    field = SettingFieldSpec.model_validate(dict(field), strict=True)
    is_private = _is_credential_field(field.key)
    if is_private:
        default = field.default if field.default is None or field.default == "" else _REDACTED
    else:
        try:
            default = _public_default(field.default)
            # HTTP 清单使用 JSON 值，拒绝不能序列化的对象与非有限数。
            json.dumps(default, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            raise ValueError("设置声明的默认值须为有效 JSON") from None
    return {
        "key": field.key,
        "label": _public_text(field.label),
        "description": _public_text(field.description),
        "field_type": field.field_type,
        "default": default,
        "options": [] if is_private else [
            {"value": option["value"], "label": _public_text(option["label"])}
            for option in field.options
        ],
        "min_val": field.min_val,
        "max_val": field.max_val,
    }


def _get_value(
    entries: dict[str, _EnabledEntry[_Capability]], key: str, enabled_only: bool
) -> _Capability | None:
    """按键读取实例，运行调用方可要求过滤停用项。"""
    entry = entries.get(key)
    if entry is None or (enabled_only and not entry.enabled):
        return None
    return entry.value


def _get_values(
    entries: dict[str, _EnabledEntry[_Capability]], enabled_only: bool
) -> tuple[_Capability, ...]:
    """按注册顺序读取快照，调用方无法通过它增删注册项。"""
    return tuple(entry.value for entry in entries.values() if entry.enabled or not enabled_only)


def _checked_enabled(enabled: bool) -> bool:
    """公开清单中的启停项必须是真正的布尔值。"""
    if type(enabled) is not bool:
        raise TypeError("启停状态须为布尔值")
    return enabled


class Registry:
    """管理卡带、Prompt 拦截器、通道、媒体、采集源和前端面板。"""

    def __init__(self, logger: LoggerProtocol | None = None) -> None:
        """创建六个空插槽，并保存可选的结构化日志接口。"""
        self._logger = logger
        self._modules: dict[str, _EnabledEntry[_ModuleDeclaration]] = {}
        self._prompt_interceptors: dict[str, PromptInterceptor] = {}
        self._channels: dict[str, _EnabledEntry[ChannelAdapter]] = {}
        self._media_providers: dict[str, _EnabledEntry[MediaProvider]] = {}
        self._content_sources: dict[str, _EnabledEntry[ContentSource]] = {}
        self._panels: dict[str, _PanelEntry] = {}

    def _log(
        self,
        level: LogLevel,
        event: str,
        message: str,
        *,
        trace_id: str = "",
        detail: JsonObject | None = None,
    ) -> None:
        """提交经过字段筛选的日志，隔离日志接口缺失或写入失败。"""
        if self._logger is None:
            return
        try:
            self._logger.log(level, "registry", event, message, trace_id=trace_id, detail=detail)
        except Exception:
            pass

    def _check_new_key(self, entries: dict[str, Any], key: str, slot: str) -> None:
        """检查插槽标识，拒绝时只记录内核预先定义的插槽名。"""
        if not isinstance(key, str) or not key.strip():
            self._log("WARNING", "registry.register", "注册标识为空或类型无效", detail={"slot": slot})
            raise ValueError(f"{slot}注册标识须为非空字符串")
        if key in entries:
            self._log("WARNING", "registry.register", "拒绝重复注册", detail={"slot": slot})
            raise ValueError(f"{slot}注册标识已存在")

    def _register_capability(
        self,
        entries: dict[str, _EnabledEntry[_Capability]],
        key: str,
        value: _Capability,
        enabled: bool,
        slot: str,
    ) -> None:
        """在唯一键约束下登记运行能力与初始状态。"""
        self._check_new_key(entries, key, slot)
        entries[key] = _EnabledEntry(value, _checked_enabled(enabled))

    def register_module(self, module: WorldModule, *, enabled: bool = True) -> None:
        """原子登记卡带及其面板、设置和用途，启停初值由宿主传入。"""
        module_id = module.id
        self._check_new_key(self._modules, module_id, "模组")
        enabled = _checked_enabled(enabled)

        # 先取得并验证全部声明，再一次发布，避免重复面板等错误留下半套注册。
        panels: dict[str, _PanelEntry] = {}
        for panel in module.ui_panels():
            spec = UIPanelSpec.model_validate(dict(panel), strict=True)
            self._check_new_key(panels, spec.id, "面板")
            panels[spec.id] = _PanelEntry(spec, module_id)
        settings = tuple(_setting_dto(field) for field in module.settings_schema())
        if len({field["key"] for field in settings}) != len(settings):
            raise ValueError("同一模组的设置键须唯一")
        purposes = tuple(
            LlmPurposeSpec(key=purpose["key"], label=purpose["label"], desc=purpose["desc"])
            for purpose in module.llm_purposes()
        )

        # 声明方法可能执行卡带代码。在写入前重新检查共享插槽。
        self._check_new_key(self._modules, module_id, "模组")
        namespaces = {entry.value.route_namespace: None for entry in self._modules.values()}
        route_namespace = module.route_namespace
        self._check_new_key(namespaces, route_namespace, "模组路由命名空间")
        for panel_id in panels:
            self._check_new_key(self._panels, panel_id, "面板")

        declaration = _ModuleDeclaration(
            module, route_namespace, module.name, module.description, settings, purposes, tuple(panels)
        )
        self._modules[module_id] = _EnabledEntry(declaration, enabled)
        self._panels.update(panels)

    def unregister_module(self, module_id: str) -> None:
        """幂等撤销卡带及其声明，已独立重注册的面板继续保留。"""
        entry = self._modules.pop(module_id, None)
        if entry is None:
            return
        for panel_id in entry.value.panel_ids:
            panel = self._panels.get(panel_id)
            if panel is not None and panel.module_id == module_id:
                del self._panels[panel_id]

    def get_module(self, module_id: str, *, enabled_only: bool = False) -> WorldModule | None:
        """按卡带 ID 查询，未知或被筛除时返回 None。"""
        declaration = _get_value(self._modules, module_id, enabled_only)
        return declaration.module if declaration is not None else None

    def get_modules(self, *, enabled_only: bool = False) -> tuple[WorldModule, ...]:
        """按装配顺序返回卡带实例快照，也可仅列启用项。"""
        return tuple(entry.module for entry in _get_values(self._modules, enabled_only))

    def get_module_by_namespace(self, route_namespace: str) -> WorldModule | None:
        """按路由命名空间查卡带，停用项仍可识别以返回对应业务错误。"""
        for entry in self._modules.values():
            if entry.value.route_namespace == route_namespace:
                return entry.value.module
        return None

    def is_module_enabled(self, module_id: str) -> bool:
        """判定已登记卡带是否启用，未知卡带返回 False。"""
        return _get_value(self._modules, module_id, True) is not None

    def set_module_enabled(self, module_id: str, enabled: bool) -> None:
        """同步已登记卡带的启停状态，生命周期由宿主协调。"""
        self._modules[module_id].enabled = _checked_enabled(enabled)

    def register_prompt_interceptor(self, interceptor: PromptInterceptor) -> None:
        """登记唯一拦截器 ID，保留同优先级的注册先后。"""
        interceptor_id = interceptor.id
        self._check_new_key(self._prompt_interceptors, interceptor_id, "Prompt 拦截器")
        if type(interceptor.priority) is not int:
            raise TypeError("拦截器优先级须为整数")
        self._prompt_interceptors[interceptor_id] = interceptor

    def unregister_prompt_interceptor(self, interceptor_id: str) -> None:
        """幂等撤销拦截器，正在运行的调用快照继续有效。"""
        self._prompt_interceptors.pop(interceptor_id, None)

    def _interceptor_snapshot(self) -> list[tuple[str, PromptInterceptor]]:
        """固定本次的拦截顺序和注册标识，同优先级保留字典的插入顺序。"""
        return sorted(self._prompt_interceptors.items(), key=lambda item: -item[1].priority)

    def get_prompt_interceptors(self) -> tuple[PromptInterceptor, ...]:
        """返回独立的调度快照，优先级降序，同级按注册顺序。"""
        return tuple(interceptor for _, interceptor in self._interceptor_snapshot())

    async def apply_prompt_interceptors(self, ctx: PromptInterceptContext, system_prompt: str) -> str:
        """运行一份拦截快照，供宿主写回请求后发布一次独立通知。"""
        for interceptor_id, interceptor in self._interceptor_snapshot():
            try:
                updated = await interceptor.intercept_system_prompt(ctx, system_prompt)
                if not isinstance(updated, str):
                    raise TypeError("拦截器须返回 Prompt 文本")
            except Exception:
                # 仅记录固定说明与拦截器标识，连未经验证的异常文本也不传给日志。
                self._log(
                    "ERROR",
                    "prompt.interceptor.failed",
                    "Prompt 拦截器执行失败，已保留上一阶段文本",
                    trace_id=ctx.trace_id,
                    detail={"interceptor_id": _public_text(interceptor_id), "error": "***REDACTED***"},
                )
            else:
                system_prompt = updated
        return system_prompt

    def register_channel(self, adapter: ChannelAdapter, *, enabled: bool = True) -> None:
        """按通道类型登记共享适配器，角色绑定由发送方按次传入。"""
        self._register_capability(self._channels, adapter.channel_type, adapter, enabled, "通道")

    def unregister_channel(self, channel_type: str) -> None:
        """撤销通道登记，资源拥有方负责等待适配器关闭。"""
        self._channels.pop(channel_type, None)

    def get_channel(self, channel_type: str, *, enabled_only: bool = False) -> ChannelAdapter | None:
        """按通道类型查询适配器，可过滤停用项。"""
        return _get_value(self._channels, channel_type, enabled_only)

    def get_channels(self, *, enabled_only: bool = False) -> tuple[ChannelAdapter, ...]:
        """返回供调试、发信或停机装配使用的适配器快照。"""
        return _get_values(self._channels, enabled_only)

    def is_channel_enabled(self, channel_type: str) -> bool:
        """查询指定通道当前是否启用。"""
        return _get_value(self._channels, channel_type, True) is not None

    def set_channel_enabled(self, channel_type: str, enabled: bool) -> None:
        """同步通道的运行开关，保留共享适配器。"""
        self._channels[channel_type].enabled = _checked_enabled(enabled)

    def register_media_provider(self, provider: MediaProvider, *, enabled: bool = True) -> None:
        """按供应商 ID 登记媒体生成能力。"""
        self._register_capability(self._media_providers, provider.provider_id, provider, enabled, "媒体")

    def unregister_media_provider(self, provider_id: str) -> None:
        """幂等撤销媒体供应商的登记。"""
        self._media_providers.pop(provider_id, None)

    def get_media_provider(self, provider_id: str, *, enabled_only: bool = False) -> MediaProvider | None:
        """按供应商 ID 查询实例，可过滤停用项。"""
        return _get_value(self._media_providers, provider_id, enabled_only)

    def get_media_providers(self, *, enabled_only: bool = False) -> tuple[MediaProvider, ...]:
        """返回媒体能力快照，调用方可按目标媒体类型挑选。"""
        return _get_values(self._media_providers, enabled_only)

    def is_media_provider_enabled(self, provider_id: str) -> bool:
        """查询指定媒体供应商当前是否启用。"""
        return _get_value(self._media_providers, provider_id, True) is not None

    def set_media_provider_enabled(self, provider_id: str, enabled: bool) -> None:
        """同步媒体供应商的运行开关。"""
        self._media_providers[provider_id].enabled = _checked_enabled(enabled)

    def register_content_source(self, source: ContentSource, *, enabled: bool = True) -> None:
        """按采集源类型登记能力，由调用方提供本次要采集的输入。"""
        self._register_capability(self._content_sources, source.source_type, source, enabled, "采集源")

    def unregister_content_source(self, source_type: str) -> None:
        """幂等撤销采集源的登记。"""
        self._content_sources.pop(source_type, None)

    def get_content_source(self, source_type: str, *, enabled_only: bool = False) -> ContentSource | None:
        """按类型查询采集源，可过滤停用项。"""
        return _get_value(self._content_sources, source_type, enabled_only)

    def get_content_sources(self, *, enabled_only: bool = False) -> tuple[ContentSource, ...]:
        """返回采集源快照，供编译器选择能力。"""
        return _get_values(self._content_sources, enabled_only)

    def is_content_source_enabled(self, source_type: str) -> bool:
        """查询指定采集源当前是否启用。"""
        return _get_value(self._content_sources, source_type, True) is not None

    def set_content_source_enabled(self, source_type: str, enabled: bool) -> None:
        """同步采集源的运行开关。"""
        self._content_sources[source_type].enabled = _checked_enabled(enabled)

    def register_ui_panel(self, panel: UIPanelSpec) -> None:
        """登记独立 UI 面板，与卡带声明的面板共享唯一 ID 空间。"""
        spec = UIPanelSpec.model_validate(dict(panel), strict=True)
        self._check_new_key(self._panels, spec.id, "面板")
        self._panels[spec.id] = _PanelEntry(spec)

    def unregister_ui_panel(self, panel_id: str) -> None:
        """幂等撤销面板登记。"""
        self._panels.pop(panel_id, None)

    def get_ui_panel(self, panel_id: str) -> UIPanelSpec | None:
        """读取面板声明副本，调用方的更改不会回写注册表。"""
        entry = self._panels.get(panel_id)
        return entry.spec.model_copy() if entry is not None else None

    def get_ui_panels(self) -> tuple[UIPanelSpec, ...]:
        """按面板 order 升序给出副本，同序号按注册顺序。"""
        return tuple(
            entry.spec.model_copy()
            for entry in sorted(self._panels.values(), key=lambda item: item.spec.order)
        )

    def get_llm_purposes(self) -> tuple[LlmPurposeSpec, ...]:
        """按声明顺序汇总模型用途，共用用途键取最早仍在册的声明。"""
        purposes: dict[str, LlmPurposeSpec] = {}
        for entry in self._modules.values():
            for purpose in entry.value.purposes:
                purposes.setdefault(purpose["key"], purpose)
        return tuple(purpose.copy() for purpose in purposes.values())

    def manifest(self) -> JsonObject:
        """导出 M1.5 和 M6 共享的七字段清单，每次返回独立的 JSON 数据。"""
        # 逐项投影公开字段。对象内部配置、绑定和拦截器不会随清单序列化。
        return {
            "contract_version": CONTRACT_VERSION,
            "panels": [
                {**panel.model_dump(), "title": _public_text(panel.title)}
                for panel in self.get_ui_panels()
            ],
            "modules": [
                {
                    "id": module_id,
                    "route_namespace": entry.value.route_namespace,
                    "name": _public_text(entry.value.name),
                    "desc": _public_text(entry.value.desc),
                    "enabled": entry.enabled,
                    "settings_schema": deepcopy(list(entry.value.settings)),
                }
                for module_id, entry in self._modules.items()
            ],
            "llm_purposes": [
                {"key": purpose["key"], "label": _public_text(purpose["label"]), "desc": _public_text(purpose["desc"])}
                for purpose in self.get_llm_purposes()
            ],
            "channels": [
                {
                    "channel_type": channel_type,
                    "label": _public_text(entry.value.label),
                    "desc": _public_text(entry.value.desc),
                    "enabled": entry.enabled,
                    "supports_image": entry.value.supports_image,
                }
                for channel_type, entry in self._channels.items()
            ],
            "media_providers": [
                {
                    "provider_id": provider_id,
                    "label": _public_text(entry.value.label),
                    "desc": _public_text(entry.value.desc),
                    "enabled": entry.enabled,
                    "media_types": list(entry.value.media_types),
                }
                for provider_id, entry in self._media_providers.items()
            ],
            "content_sources": [
                {
                    "source_type": source_type,
                    "label": _public_text(entry.value.label),
                    "desc": _public_text(entry.value.desc),
                    "enabled": entry.enabled,
                    "input_kind": entry.value.input_kind,
                }
                for source_type, entry in self._content_sources.items()
            ],
        }
