"""无状态通道接口，以及主动图文共用的目的地选择与复核。

控制台的诊断选择由 M1 ConsoleService 管理，可探测尚未填完整的绑定。
本模块的选择规则用于业务投递，同时保证投递后有确定的 AstrBot 会话可回写。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence

from ..contracts import ChannelAdapter, ChannelCheckResult, TargetBindingRef
from ..models import ChannelBinding


class BaseChannelAdapter(ABC):
    """结构上兼容 M1 的 ChannelAdapter 和 AsyncCloseable 协议。

    每个通道类型注册一个共享实例。实例可持有通用连接配置和连接池，
    每次调用必须显式传入 binding，角色凭据与目的地都只在本次调用内使用。
    """

    channel_type: str
    label: str
    desc: str
    supports_image: bool = False

    def binding_error(self, binding: ChannelBinding) -> str | None:
        """同步检查通道本身所需配置，返回可记录的中文原因；不访问网络。"""
        if not binding.enabled:
            return "目标绑定已停用"
        if binding.channel_type != self.channel_type:
            return "目标绑定的通道类型不匹配"
        if not binding.target_id.strip():
            return "目标绑定缺少收件人"
        return None

    @abstractmethod
    async def send_text(self, binding: ChannelBinding, text: str) -> bool:
        """按指定绑定投递文字，服务端接受后返回 True。"""

    @abstractmethod
    async def send_image(
        self, binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = ""
    ) -> bool:
        """按指定绑定投递图片，服务端接受后返回 True。"""

    @abstractmethod
    async def health_check(self, binding: ChannelBinding) -> ChannelCheckResult:
        """按指定绑定执行只读鉴权与连通性检测。"""

    @abstractmethod
    async def send_test_handshake(self, binding: ChannelBinding) -> ChannelCheckResult:
        """响应显式操作，按指定绑定发送一次握手消息。"""

    @abstractmethod
    async def close(self) -> None:
        """幂等释放自有资源，允许在部分初始化后调用。"""


def _delivery_error(
    binding: ChannelBinding,
    get_channel: Callable[[str], ChannelAdapter | None],
    require_image: bool,
    channel_type: str | None = None,
) -> str | None:
    """按已启用的注册通道、所需能力及发送和回写配置检查资格。"""
    if not binding.enabled:
        return "目标绑定已停用"
    if channel_type is not None and binding.channel_type != channel_type:
        return "目标绑定的通道类型不匹配"
    channel = get_channel(binding.channel_type)
    if channel is None:
        return "目标绑定的发送通道不可用"
    if require_image and not channel.supports_image:
        return "目标绑定的通道不支持图片"
    if not binding.bound_session_umo.strip():
        return "目标绑定缺少用于回写的 AstrBot 会话"
    if isinstance(channel, BaseChannelAdapter):
        return channel.binding_error(binding)
    # M1 注册表仍允许直接实现 Protocol 的适配器；这类实现只检查通用收件人配置。
    if not binding.target_id.strip():
        return "目标绑定缺少收件人"
    return None


def select_target_binding(
    bindings: Sequence[ChannelBinding],
    get_channel: Callable[[str], ChannelAdapter | None],
    target_binding_index: int | None = None,
    *,
    require_image: bool = False,
    channel_type: str | None = None,
) -> tuple[int | None, str]:
    """从角色最新绑定数组选择一次目标，返回（原始索引，跳过原因）。

    成功时原因为空字符串；失败时索引为 None。get_channel 可传入
    lambda kind: registry.get_channel(kind, enabled_only=True)。需要跨异步阶段保留目标时，
    用 TargetBindingRef.from_binding(bindings[index]) 投影无密钥引用。
    """
    if target_binding_index is not None:
        if type(target_binding_index) is not int or not 0 <= target_binding_index < len(bindings):
            return None, "目标绑定索引无效或已超出范围"
        error = _delivery_error(bindings[target_binding_index], get_channel, require_image, channel_type)
        if error is not None:
            return None, error
        return target_binding_index, ""

    first_eligible: int | None = None
    for index, binding in enumerate(bindings):
        if _delivery_error(binding, get_channel, require_image, channel_type) is not None:
            continue
        if binding.is_primary:
            return index, ""
        if first_eligible is None:
            first_eligible = index
    if first_eligible is not None:
        return first_eligible, ""
    return None, "未找到启用且满足投递条件的目标绑定"


def resolve_target_binding(
    bindings: Sequence[ChannelBinding],
    target_binding_index: int,
    target_binding_ref: TargetBindingRef,
    get_channel: Callable[[str], ChannelAdapter | None],
    *,
    require_image: bool = False,
) -> tuple[ChannelBinding | None, str]:
    """复核原索引上的四个目标字段，返回最新绑定或可记录的跳过原因。

    调用方在每次实际投递前传入最新数组。只读取原索引，目标变化或资格失效
    即拒绝投递。密钥热更新不改变目标标识，当前密钥随最新绑定交给发送通道。
    """
    if type(target_binding_index) is not int or not 0 <= target_binding_index < len(bindings):
        return None, "已锁定的目标绑定索引失效"
    binding = bindings[target_binding_index]
    if TargetBindingRef.from_binding(binding) != target_binding_ref:
        return None, "已锁定的目标绑定标识或索引已改变"
    error = _delivery_error(binding, get_channel, require_image)
    if error is not None:
        return None, error
    return binding, ""
