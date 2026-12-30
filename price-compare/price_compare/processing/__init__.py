"""数据处理层：清洗去重 + 分析。"""

from .analyze import (
    analyze,
    annotate_badges,
    attach_trends,
    build_price_trend,
    compare_products,
    platform_summary,
    score_products,
    sort_by_price,
)
from .cleaner import CleanReport, clean_products, normalize_title

__all__ = [
    "analyze",
    "annotate_badges",
    "attach_trends",
    "build_price_trend",
    "compare_products",
    "platform_summary",
    "score_products",
    "sort_by_price",
    "CleanReport",
    "clean_products",
    "normalize_title",
]
