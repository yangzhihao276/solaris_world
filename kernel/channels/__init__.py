"""微内核的通信通道公共入口。

由装配层按类型注册共享适配器。主动文字和媒体卡带由此导入共用的目标
选择与复核函数，通过 M1 的目标引用在事件中传递无密钥标识。
"""

from ..contracts import TargetBindingRef
from .base import BaseChannelAdapter, resolve_target_binding, select_target_binding
from .vocechat_dm import DEFAULT_VOCECHAT_BASE_URL, VoceChatDMChannel

__all__ = [
    "BaseChannelAdapter",
    "DEFAULT_VOCECHAT_BASE_URL",
    "TargetBindingRef",
    "VoceChatDMChannel",
    "resolve_target_binding",
    "select_target_binding",
]
