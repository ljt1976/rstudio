"""数据源工厂：按平台 key 与采集模式创建适配器实例。"""

from __future__ import annotations

from ..config import DEFAULT_PLATFORMS, PLATFORMS
from .base import BaseSource, SourceError
from .jd import JDSource
from .pdd import PDDSource
from .taobao import TaobaoSource

_REGISTRY = {
    "jd": JDSource,
    "taobao": TaobaoSource,
    "pdd": PDDSource,
}


def create_source(platform: str, mode: str = "simulated") -> BaseSource:
    if platform not in _REGISTRY:
        raise SourceError(f"不支持的平台: {platform}，可选 {sorted(_REGISTRY)}")
    if mode not in ("simulated", "live"):
        raise SourceError(f"不支持的采集模式: {mode}（可选 simulated / live）")
    return _REGISTRY[platform](mode=mode)


def create_sources(
    platforms: list[str] | tuple[str, ...] | None = None,
    mode: str = "simulated",
) -> list[BaseSource]:
    keys = list(platforms or DEFAULT_PLATFORMS)
    # 去重并保持顺序，同时校验平台名
    seen: set[str] = set()
    ordered: list[str] = []
    for key in keys:
        key = key.strip().lower()
        if key and key not in seen:
            if key not in PLATFORMS:
                raise SourceError(f"不支持的平台: {key}")
            seen.add(key)
            ordered.append(key)
    return [create_source(key, mode=mode) for key in ordered]
