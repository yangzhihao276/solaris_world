"""卡带及其对外能力的注册、查询和清单投影。"""

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Generic, Literal, Protocol, TypeVar

if '.' in __package__:
    from ..modules.base import WorldModule
else:
    from modules.base import WorldModule
from .contracts import CONTRACT_VERSION, ChannelAdapter, ContentSource, MediaProvider
from .models import PersonaMode, SettingFieldSpec, UIPanelSpec


@dataclass(frozen=True)
class PromptInterceptContext:
    character_id: str
    session_umo: str
    persona_mode: PersonaMode
    is_face_to_face: bool
    location_id: str = ''
    trace_id: str = ''


class PromptInterceptor(Protocol):
    id: str
    priority: int

    async def intercept_system_prompt(self, ctx: PromptInterceptContext, system_prompt: str) -> str: ...


T = TypeVar('T')


def _require_free(entries: dict, key: str) -> None:
    if key in entries:
        raise ValueError(f'注册键已存在：{key}')


class _Capabilities(Generic[T]):
    """运行实例与公共声明成对注册和注销。仅复制声明，避免导出客户端内部状态。"""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[T, dict[str, Any]]] = {}

    def _register(self, key: str, instance: T, **metadata: Any) -> None:
        _require_free(self._entries, key)
        self._entries[key] = instance, deepcopy(metadata)

    def get(self, key: str) -> T:
        return self._entries[key][0]

    def unregister(self, key: str) -> None:
        self._entries.pop(key, None)

    def set_enabled(self, key: str, enabled: bool) -> None:
        self._entries[key][1]['enabled'] = enabled

    def declarations(self) -> list[dict[str, Any]]:
        return [deepcopy(metadata) for _, metadata in self._entries.values()]


class Registry:
    def __init__(self) -> None:
        self.modules: _Capabilities[WorldModule] = _Capabilities()
        self.channels: _Capabilities[ChannelAdapter] = _Capabilities()
        self.media_providers: _Capabilities[MediaProvider] = _Capabilities()
        self.content_sources: _Capabilities[ContentSource] = _Capabilities()
        self._interceptors: dict[str, PromptInterceptor] = {}
        self._panels: dict[str, UIPanelSpec] = {}
        self.register_panel(UIPanelSpec(id='map', title='交互地图', icon='map', order=10,
                                        module_js='./js/panels/map.js'))
        self.register_panel(UIPanelSpec(id='settings', title='设置中心', icon='settings', order=50,
                                        module_js='./js/panels/settings.js', badge_key='recent_errors'))

    def register_module(self, module: WorldModule, *, enabled: bool = True) -> None:
        self.modules._register(module.id, module, id=module.id, route_namespace=module.route_namespace,
                               name=module.name, desc=module.description, enabled=enabled)

    def register_prompt_interceptor(self, interceptor: PromptInterceptor) -> None:
        _require_free(self._interceptors, interceptor.id)
        self._interceptors[interceptor.id] = interceptor

    def unregister_prompt_interceptor(self, interceptor_id: str) -> None:
        self._interceptors.pop(interceptor_id, None)

    def get_prompt_interceptors(self) -> tuple[PromptInterceptor, ...]:
        # 字典保持注册顺序，稳定排序保留同优先级次序。元组在调用期间独立于注销操作。
        return tuple(sorted(self._interceptors.values(), key=lambda item: item.priority, reverse=True))

    def register_channel(self, channel_type: str, adapter: ChannelAdapter, *, label: str, desc: str,
                         supports_image: bool, enabled: bool = True) -> None:
        self.channels._register(channel_type, adapter, channel_type=channel_type, label=label,
                                desc=desc, supports_image=supports_image, enabled=enabled)

    def register_media_provider(self, provider_id: str, provider: MediaProvider, *, label: str, desc: str,
                                media_types: list[str], enabled: bool = True) -> None:
        self.media_providers._register(provider_id, provider, provider_id=provider_id, label=label,
                                      desc=desc, media_types=media_types, enabled=enabled)

    def register_content_source(self, source_type: str, source: ContentSource, *, label: str, desc: str,
                                input_kind: Literal['query', 'url', 'text'], enabled: bool = True) -> None:
        if input_kind not in ('query', 'url', 'text'):
            raise ValueError('未知的采集源输入类型')
        self.content_sources._register(source_type, source, source_type=source_type, label=label,
                                      desc=desc, input_kind=input_kind, enabled=enabled)

    def register_panel(self, panel: UIPanelSpec) -> None:
        _require_free(self._panels, panel.id)
        self._panels[panel.id] = panel.model_copy(deep=True)

    def unregister_panel(self, panel_id: str) -> None:
        self._panels.pop(panel_id, None)

    def manifest(self) -> dict[str, Any]:
        # 每次从当前卡带读取声明，卸载即移除它贡献的面板、用途和设置。
        # 仅投影协议公开的字段；多个卡带可以声明同一用途或面板，但定义须一致。
        modules = self.modules.declarations()
        panels = dict(self._panels)
        purposes: dict[str, dict[str, str]] = {}
        for row in modules:
            module = self.modules.get(row['id'])
            row['settings_schema'] = []
            for field in module.settings_schema():
                setting = field.model_dump(mode='json', include=set(SettingFieldSpec.model_fields))
                setting['options'] = [{key: option[key] for key in ('value', 'label')} for option in field.options]
                row['settings_schema'].append(setting)
            for panel in module.ui_panels():
                if panel.id in panels and panels[panel.id] != panel:
                    raise ValueError(f'面板声明冲突：{panel.id}')
                panels[panel.id] = panel
            for declaration in module.llm_purposes():
                purpose = {key: declaration[key] for key in ('key', 'label', 'desc')}
                key = purpose['key']
                if key in purposes and purposes[key] != purpose:
                    raise ValueError(f'模型用途声明冲突：{key}')
                purposes[key] = purpose

        return {
            'contract_version': CONTRACT_VERSION,
            'panels': [panel.model_dump(mode='json', include=set(UIPanelSpec.model_fields))
                       for panel in sorted(panels.values(), key=lambda item: item.order)],
            'modules': modules,
            'llm_purposes': list(purposes.values()),
            'channels': self.channels.declarations(),
            'media_providers': self.media_providers.declarations(),
            'content_sources': self.content_sources.declarations(),
        }
