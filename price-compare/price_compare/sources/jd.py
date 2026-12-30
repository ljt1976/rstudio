"""京东适配器。

* simulated 模式：委托 :class:`SimulatedSource` 产出确定性演示数据；
* live 模式：请求 ``search.jd.com`` 搜索结果页并解析服务端渲染的
  ``gl-item`` 列表块（最佳努力；京东价格/评论存在 JS 异步接口，
  未登录或被风控时解析结果可能为空，此时会给出明确错误）。
"""

from __future__ import annotations

import html
import re

from ..config import PLATFORMS
from ..models import Product
from .base import LiveFetchError, LiveHTTPAdapter
from .simulated import SimulatedSource

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_tags(text: str) -> str:
    return html.unescape(_TAG_RE.sub("", text)).strip()


class JDSource(LiveHTTPAdapter):
    platform = "jd"
    platform_name = PLATFORMS["jd"]["name"]
    search_url_template = PLATFORMS["jd"]["search_url"]

    def __init__(self, mode: str = "simulated") -> None:
        super().__init__(mode=mode)
        self._sim = SimulatedSource("jd")

    def search(self, keyword: str, limit: int = 8) -> list[Product]:
        if self.mode != "live":
            return self._sim.search(keyword, limit)
        return super().search(keyword, limit)

    # ------------------------------------------------------------------
    def parse_html(self, page: str, keyword: str) -> list[Product]:
        products: list[Product] = []
        # 每个商品位于 <li class="gl-item" data-sku="..."> ... </li>
        blocks = re.findall(
            r'<li[^>]*class="[^"]*gl-item[^"]*"[^>]*data-sku="(\d+)"[^>]*>(.*?)</li>',
            page,
            flags=re.S,
        )
        for sku, block in blocks:
            title_m = re.search(r'<div[^>]*class="p-name[^"]*".*?<em>(.*?)</em>', block, re.S)
            price_m = re.search(r'<div[^>]*class="p-price".*?<i[^>]*>([\d,.]+)</i>', block, re.S)
            if not (title_m and price_m):
                continue
            title = _strip_tags(title_m.group(1))
            try:
                price = float(price_m.group(1).replace(",", ""))
            except ValueError:
                continue
            shop_m = re.search(r'<a[^>]*class="[^"]*curr-shop[^"]*"[^>]*title="([^"]+)"', block)
            shop = html.unescape(shop_m.group(1)) if shop_m else "京东店铺"
            rating_m = re.search(r'data-score="([\d.]+)"', block)
            rating = float(rating_m.group(1)) if rating_m else None
            sales_m = re.search(r'<div[^>]*class="p-commit".*?<a[^>]*>(.*?)</a>', block, re.S)
            sales_text = _strip_tags(sales_m.group(1)) if sales_m else ""
            sales = _parse_count(sales_text)

            products.append(
                Product(
                    platform="jd",
                    platform_name=self.platform_name,
                    platform_product_id=sku,
                    title=title,
                    price=price,
                    sales=sales,
                    sales_text=sales_text,
                    shop_name=shop,
                    shop_rating=rating,
                    url=PLATFORMS["jd"]["item_url"].format(pid=sku),
                    source_mode="live",
                )
            )
        return products


def _parse_count(text: str) -> int:
    """把 "2万+" / "5000+" 之类的文案转为整数。"""
    m = re.search(r"([\d.]+)\s*(万|w|W)?", text)
    if not m:
        return 0
    value = float(m.group(1))
    if m.group(2):
        value *= 10000
    return int(value)
