"""平台注册表：统一按平台 ID 获取适配器。"""

from __future__ import annotations

from .base import DraftResult, Platform, PlatformAdapter
from .maimai import MAIMAI_PLATFORM, MaimaiAdapter
from .x import X_PLATFORM, XAdapter
from .xiaohongshu import XHS_PLATFORM, XiaohongshuAdapter

_ADAPTERS: dict[str, PlatformAdapter] = {
    XHS_PLATFORM.id: XiaohongshuAdapter(),
    X_PLATFORM.id: XAdapter(),
    MAIMAI_PLATFORM.id: MaimaiAdapter(),
}

ALIASES: dict[str, str] = {
    "xhs": "xiaohongshu",
    "rednote": "xiaohongshu",
    "小红书": "xiaohongshu",
    "twitter": "x",
    "脉脉": "maimai",
}


def list_platforms() -> tuple[PlatformAdapter, ...]:
    """按稳定顺序返回所有平台适配器。"""
    return (_ADAPTERS[XHS_PLATFORM.id], _ADAPTERS[X_PLATFORM.id], _ADAPTERS[MAIMAI_PLATFORM.id])


def get_platform(platform_id: str) -> PlatformAdapter:
    from ..errors import PlatformError

    key = platform_id.strip().lower()
    key = ALIASES.get(key, key)
    adapter = _ADAPTERS.get(key)
    if adapter is None:
        choices = "、".join(adapter.id for adapter in list_platforms())
        raise PlatformError(f"不支持的平台：{platform_id}", f"可用平台：{choices}")
    return adapter


__all__ = [
    "ALIASES",
    "DraftResult",
    "Platform",
    "PlatformAdapter",
    "get_platform",
    "list_platforms",
]
