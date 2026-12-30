"""核心数据模型：商品记录。

采集层产出统一的 :class:`Product`，处理层与展示层只依赖该结构，
从而保证「不同平台适配器 -> 同一清洗/分析管道 -> CLI/Web/报告」的一致性。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Product:
    """一条跨平台统一的商品快照。"""

    platform: str                 # 平台 key：jd / taobao / pdd
    platform_name: str            # 平台展示名
    platform_product_id: str      # 平台侧商品 ID（用于精确去重）
    title: str                    # 商品名称
    price: float                  # 当前价（元）
    url: str                      # 商品详情链接
    original_price: float | None = None   # 划线价 / 原价
    sales: int = 0                        # 月销量（件）
    sales_text: str = ""                  # 平台原始销量文案，如 "2万+人付款"
    shop_name: str = ""
    shop_rating: float | None = None      # 店铺评分 0-5
    location: str = ""
    collected_at: str = ""                # ISO8601 采集时间
    source_mode: str = "simulated"        # simulated / live

    # ---- 处理阶段回填字段 ----
    value_score: float | None = None
    badges: list[str] = field(default_factory=list)
    price_trend: list[dict[str, Any]] = field(default_factory=list)
    normalized_title: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Product":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})
