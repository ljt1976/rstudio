"""数据清洗与去重。

清洗流水线
----------
1. *字段规整*：去首尾空白、价格转 float、缺失关键字段（标题/价格/ID）丢弃；
2. *标题归一化*：去除营销括号标签（【爆款】等）、标点、空白与大小写差异，
   生成 ``normalized_title`` 作为近似去重键；
3. *精确去重*：同一 ``(平台, 平台商品ID)`` 只保留第一条；
4. *近似去重*：同一平台内 ``(平台, 归一化标题, 价格桶)`` 相同视为重复铺货，
   保留销量更高的一条。

注意：**跨平台的同款商品不做合并** —— 不同平台/店铺的报价正是横向对比
的对象，去重只针对同一平台内的重复记录。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import Product

# 各类括号包裹的营销标签：【...】〖...〗（...）[...] 里含促销词时整体移除
_PROMO_BRACKET_RE = re.compile(
    r"[【〖\[（(][^】〗\]）)]*(?:爆款|秒杀|特价|促销|包邮|正品|新款|热卖|冲量|旗舰|官方|限时|推荐)[^】〗\]）)]*[】〗\]）)]"
)
_PUNCT_SPACE_RE = re.compile(r"[\s\-_/\\|,，.。!！?？:：;；~～*×xX]+")


def normalize_title(title: str) -> str:
    """标题归一化：去营销标签、标点空白，英文小写，用于相似度/去重。"""
    text = _PROMO_BRACKET_RE.sub("", title or "")
    text = _PUNCT_SPACE_RE.sub("", text)
    return text.strip().lower()


@dataclass
class CleanReport:
    """清洗报告：记录每一步的输入/输出与被剔除原因，便于前端展示。"""

    raw_count: int = 0
    clean_count: int = 0
    dropped_invalid: int = 0
    removed_exact_dup: int = 0
    removed_near_dup: int = 0
    dropped_details: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "raw_count": self.raw_count,
            "clean_count": self.clean_count,
            "dropped_invalid": self.dropped_invalid,
            "removed_exact_dup": self.removed_exact_dup,
            "removed_near_dup": self.removed_near_dup,
            "removed_total": self.raw_count - self.clean_count,
            "dropped_details": self.dropped_details,
        }


def _is_valid(p: Product) -> bool:
    return bool(p.title and p.title.strip()) and bool(p.platform_product_id) and p.price > 0


def clean_products(raw: list[Product]) -> tuple[list[Product], CleanReport]:
    """执行完整清洗流水线，返回 ``(清洗后商品, 清洗报告)``。"""
    report = CleanReport(raw_count=len(raw))

    # Step 1: 字段规整 + 合法性过滤
    stage1: list[Product] = []
    for p in raw:
        p.title = (p.title or "").strip()
        p.shop_name = (p.shop_name or "").strip()
        p.normalized_title = normalize_title(p.title)
        if p.original_price is not None:
            p.original_price = round(float(p.original_price), 2)
        p.price = round(float(p.price), 2)
        if not _is_valid(p):
            report.dropped_invalid += 1
            report.dropped_details.append(
                {"title": p.title or "(空标题)", "reason": "缺少标题/商品ID或价格非法"}
            )
            continue
        stage1.append(p)

    # Step 2: 精确去重（平台 + 商品 ID），保留首次出现
    seen_ids: set[tuple[str, str]] = set()
    stage2: list[Product] = []
    for p in stage1:
        key = (p.platform, p.platform_product_id)
        if key in seen_ids:
            report.removed_exact_dup += 1
            report.dropped_details.append({"title": p.title, "reason": f"{p.platform_name}内商品ID重复"})
            continue
        seen_ids.add(key)
        stage2.append(p)

    # Step 3: 近似去重（同平台 + 归一化标题 + 0.1 元价格桶）
    # 同键冲突时保留销量更高（更可能是主链接）的记录
    best_by_key: dict[tuple[str, str, int], Product] = {}
    for p in stage2:
        price_bucket = int(round(p.price * 10))  # 0.1 元粒度
        key = (p.platform, p.normalized_title, price_bucket)
        incumbent = best_by_key.get(key)
        if incumbent is None:
            best_by_key[key] = p
        else:
            report.removed_near_dup += 1
            # 保留销量高者；若保留的是新记录，替换并登记旧记录被剔除
            if p.sales > incumbent.sales:
                report.dropped_details.append(
                    {"title": incumbent.title, "reason": "同平台标题与价格近似重复（保留销量更高链接）"}
                )
                best_by_key[key] = p
            else:
                report.dropped_details.append(
                    {"title": p.title, "reason": "同平台标题与价格近似重复（保留销量更高链接）"}
                )

    cleaned = list(best_by_key.values())
    report.clean_count = len(cleaned)
    return cleaned, report
