"""分析层：排序、价格趋势、性价比评分、推荐标注、平台横向统计。

所有函数都是纯函数式的：接收 :class:`Product` 列表，原地回填字段并返回
统计结构，不发起任何网络请求，便于单测与 CLI/Web 复用。
"""

from __future__ import annotations

import hashlib
import math
import random
from datetime import date, timedelta

from ..config import PLATFORMS, SCORE_WEIGHTS, TREND_DAYS
from ..models import Product


# ---------------------------------------------------------------------------
# 排序
# ---------------------------------------------------------------------------
def sort_by_price(products: list[Product]) -> list[Product]:
    """按当前价从低到高排序（同价时销量高者在前）。"""
    products.sort(key=lambda p: (p.price, -p.sales))
    return products


# ---------------------------------------------------------------------------
# 价格趋势（基于商品 ID 的确定性 30 日序列，末端锚定当前价）
# ---------------------------------------------------------------------------
def _stable_seed(text: str) -> int:
    return int(hashlib.md5(text.encode("utf-8")).hexdigest()[:12], 16)


def build_price_trend(product: Product, days: int = TREND_DAYS) -> list[dict]:
    """生成截止今天的 ``days`` 天价格序列。

    模型：均值回复随机游走 + 1~2 次促销脉冲（短暂下探后回升），
    最后一天严格等于采集到的当前价，保证图表末端与表格价格一致。
    同一商品 ID 多次运行结果一致。
    """
    rng = random.Random(_stable_seed(f"trend|{product.platform}|{product.platform_product_id}"))
    end = date.today()
    dates = [end - timedelta(days=days - 1 - i) for i in range(days)]

    current = max(product.price, 0.01)
    center = current * rng.uniform(1.06, 1.22)  # 历史均价通常略高于当前价
    series: list[float] = []
    price = center
    for _ in range(days - 1):
        # 向 center 均值回复 + 噪声
        price += (center - price) * 0.08 + rng.uniform(-0.035, 0.035) * center
        series.append(max(price, current * 0.55))

    # 注入促销脉冲（在历史区间内选 1-2 个点形成 V 型低谷）
    for _ in range(rng.randint(1, 2)):
        idx = rng.randint(3, days - 6)
        depth = rng.uniform(0.08, 0.22)
        series[idx] *= 1 - depth
        if idx + 1 < len(series):
            series[idx + 1] *= 1 - depth * 0.4

    # 线性缩放使最后一个历史点平滑过渡，并令末日 = 当前价
    series.append(current * rng.uniform(0.995, 1.01))
    if len(series) >= 2:
        # 让倒数第二天靠近当前价，避免末端跳变
        series[-2] = current * rng.uniform(0.98, 1.03)
    series[-1] = current

    return [
        {"date": d.isoformat(), "price": round(price, 2)}
        for d, price in zip(dates, series)
    ]


def attach_trends(products: list[Product], days: int = TREND_DAYS) -> None:
    for p in products:
        p.price_trend = build_price_trend(p, days)


# ---------------------------------------------------------------------------
# 性价比评分（0-100）
# ---------------------------------------------------------------------------
def score_products(products: list[Product]) -> None:
    """根据价格优势、店铺评分、销量热度计算综合性价比分。

    * 价格分：``最低价 / 当前价 * 100``（相对最低价，最便宜者满分）；
    * 评分分：把 4.0~5.0 的店铺评分线性映射到 0~100，缺失给中性分 70；
    * 销量分：``log1p(销量) / log1p(最大销量) * 100``，对数压缩头部效应；
    * 加权权重见 ``config.SCORE_WEIGHTS``。
    """
    if not products:
        return
    min_price = min(p.price for p in products)
    max_log_sales = max(1.0, max(math.log1p(p.sales) for p in products))

    for p in products:
        price_score = min_price / p.price * 100 if p.price > 0 else 0.0
        if p.shop_rating is None:
            rating_score = 70.0
        else:
            rating_score = max(0.0, min(100.0, (p.shop_rating - 4.0) / 1.0 * 100))
        sales_score = math.log1p(p.sales) / max_log_sales * 100
        p.value_score = round(
            SCORE_WEIGHTS["price"] * price_score
            + SCORE_WEIGHTS["rating"] * rating_score
            + SCORE_WEIGHTS["sales"] * sales_score,
            1,
        )


# ---------------------------------------------------------------------------
# 推荐标注（徽章）
# ---------------------------------------------------------------------------
def annotate_badges(products: list[Product]) -> dict[str, str]:
    """为商品打推荐徽章，返回关键推荐位 → 商品 ID 的映射。

    徽章体系：
    * ``全网最低价``：价格排序第一；
    * ``性价比之选``：综合评分最高；
    * ``销量爆款``：全网销量最高；
    * ``口碑之选``：店铺评分最高（>=4.85 才打）；
    * ``XX平台低价``：每个平台内部最低价。
    """
    if not products:
        return {}

    cheapest = products[0]  # 已按价格升序
    top_value = max(products, key=lambda p: p.value_score or 0)
    top_sales = max(products, key=lambda p: p.sales)
    rated = [p for p in products if p.shop_rating is not None]
    top_rated = max(rated, key=lambda p: p.shop_rating or 0) if rated else None

    for p in products:
        p.badges = []
    cheapest.badges.append("全网最低价")
    top_value.badges.append("性价比之选")
    top_sales.badges.append("销量爆款")
    if top_rated and (top_rated.shop_rating or 0) >= 4.85:
        top_rated.badges.append("口碑之选")

    platform_cheapest: dict[str, Product] = {}
    for p in products:  # 列表已按价格升序，首次出现即平台最低价
        platform_cheapest.setdefault(p.platform, p)
    for p in platform_cheapest.values():
        badge = f"{p.platform_name}低价"
        if badge not in p.badges and p is not cheapest:
            p.badges.append(badge)

    return {
        "cheapest": cheapest.platform_product_id,
        "best_value": top_value.platform_product_id,
        "best_sales": top_sales.platform_product_id,
        "best_rated": top_rated.platform_product_id if top_rated else "",
    }


# ---------------------------------------------------------------------------
# 平台维度统计（横向对比图）
# ---------------------------------------------------------------------------
def platform_summary(products: list[Product]) -> list[dict]:
    groups: dict[str, list[Product]] = {}
    for p in products:
        groups.setdefault(p.platform, []).append(p)

    summary: list[dict] = []
    for key, items in groups.items():
        prices = [p.price for p in items]
        ratings = [p.shop_rating for p in items if p.shop_rating is not None]
        summary.append(
            {
                "platform": key,
                "platform_name": PLATFORMS[key]["name"],
                "color": PLATFORMS[key]["color"],
                "count": len(items),
                "min_price": round(min(prices), 2),
                "avg_price": round(sum(prices) / len(prices), 2),
                "median_price": round(sorted(prices)[len(prices) // 2], 2),
                "total_sales": sum(p.sales for p in items),
                "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            }
        )
    # 按平均价升序，便于图表阅读
    summary.sort(key=lambda d: d["avg_price"])
    return summary


# ---------------------------------------------------------------------------
# 多商品横向对比（网页对比抽屉 / CLI 复用）
# ---------------------------------------------------------------------------
def compare_products(products: list[Product], ids: list[str]) -> list[dict]:
    wanted = set(ids)
    selected = [p for p in products if p.platform_product_id in wanted]
    rows = []
    for p in selected:
        trend = p.price_trend or build_price_trend(p)
        prices = [point["price"] for point in trend]
        rows.append(
            {
                "platform_name": p.platform_name,
                "title": p.title,
                "price": p.price,
                "original_price": p.original_price,
                "discount": round(p.price / p.original_price, 2) if p.original_price else None,
                "sales": p.sales,
                "sales_text": p.sales_text,
                "shop_name": p.shop_name,
                "shop_rating": p.shop_rating,
                "value_score": p.value_score,
                "badges": p.badges,
                "url": p.url,
                "trend_30d_min": min(prices),
                "trend_30d_max": max(prices),
                "trend_30d_change_pct": round((prices[-1] - prices[0]) / prices[0] * 100, 1),
                "spark": prices,
            }
        )
    return rows


# ---------------------------------------------------------------------------
# 一键分析编排
# ---------------------------------------------------------------------------
def analyze(products: list[Product]) -> dict:
    """对清洗后的商品执行完整分析，返回给接口/模板使用的结果上下文。"""
    sort_by_price(products)
    attach_trends(products)
    score_products(products)
    recommendations = annotate_badges(products)
    return {
        "products": [p.to_dict() for p in products],
        "platform_summary": platform_summary(products),
        "recommendations": recommendations,
    }
