"""淘宝适配器（最佳努力）。

live 模式下解析搜索页内嵌的 ``g_page_config`` JSON（历史版本淘宝搜索页
会注入该变量；当前多数请求会被重定向到登录/验证页，解析为空时抛出
:class:`LiveFetchError`，请改用默认模拟源）。
"""

from __future__ import annotations

import json
import re

from ..config import PLATFORMS
from ..models import Product
from .base import LiveHTTPAdapter
from .jd import _parse_count, _strip_tags
from .simulated import SimulatedSource


class TaobaoSource(LiveHTTPAdapter):
    platform = "taobao"
    platform_name = PLATFORMS["taobao"]["name"]
    search_url_template = PLATFORMS["taobao"]["search_url"]

    def __init__(self, mode: str = "simulated") -> None:
        super().__init__(mode=mode)
        self._sim = SimulatedSource("taobao")

    def search(self, keyword: str, limit: int = 8) -> list[Product]:
        if self.mode != "live":
            return self._sim.search(keyword, limit)
        return super().search(keyword, limit)

    # ------------------------------------------------------------------
    def parse_html(self, page: str, keyword: str) -> list[Product]:
        marker = "g_page_config"
        pos = page.find(marker)
        if pos < 0:
            return []
        eq = page.find("{", pos)
        if eq < 0:
            return []
        try:
            data, _end = json.JSONDecoder().raw_decode(page[eq:])
        except json.JSONDecodeError:
            return []

        auctions = (
            data.get("mods", {})
            .get("itemlist", {})
            .get("data", {})
            .get("auctions", [])
        )
        products: list[Product] = []
        for a in auctions:
            nid = str(a.get("nid") or a.get("id") or "")
            title = _strip_tags(str(a.get("raw_title") or a.get("title") or ""))
            price = _to_float(a.get("view_price"))
            if not nid or not title or price is None:
                continue
            sales_text = str(a.get("view_sales") or "")
            shop = str(a.get("nick") or a.get("shopName") or "淘宝店铺")
            rating = None
            dsr = a.get("shopcard", {}).get("description") if isinstance(a.get("shopcard"), dict) else None
            if isinstance(dsr, list) and dsr:
                rating = _to_float(dsr[0])
            products.append(
                Product(
                    platform="taobao",
                    platform_name=self.platform_name,
                    platform_product_id=nid,
                    title=title,
                    price=price,
                    sales=_parse_count(sales_text),
                    sales_text=sales_text,
                    shop_name=shop,
                    shop_rating=rating,
                    url=PLATFORMS["taobao"]["item_url"].format(pid=nid),
                    location=str(a.get("item_loc") or ""),
                    source_mode="live",
                )
            )
        return products


def _to_float(value: object) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
