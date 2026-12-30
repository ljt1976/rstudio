"""拼多多适配器（最佳努力）。

拼多多 Web 搜索页（mobile.yangkeduo.com）的商品数据通过带 anti-content
签名的 XHR 接口加载，直接请求 HTML 通常只有壳页面。这里保留对页面内
``window.rawData`` / ``__INITIAL_STATE__`` 以及商品 JSON 片段的解析尝试；
在需要签名或登录的环境下会返回空结果并由基类给出明确提示。

如需生产级实时采集，合规路径是接入拼多多开放平台（多多进宝/商品查询 API）
或获得授权的数据服务，然后在本适配器内替换 :meth:`parse_html` 的数据来源。
"""

from __future__ import annotations

import json
import re

from ..config import PLATFORMS
from ..models import Product
from .base import LiveHTTPAdapter
from .simulated import SimulatedSource


class PDDSource(LiveHTTPAdapter):
    platform = "pdd"
    platform_name = PLATFORMS["pdd"]["name"]
    search_url_template = PLATFORMS["pdd"]["search_url"]

    def __init__(self, mode: str = "simulated") -> None:
        super().__init__(mode=mode)
        self._sim = SimulatedSource("pdd")

    def search(self, keyword: str, limit: int = 8) -> list[Product]:
        if self.mode != "live":
            return self._sim.search(keyword, limit)
        return super().search(keyword, limit)

    # ------------------------------------------------------------------
    def parse_html(self, page: str, keyword: str) -> list[Product]:
        # 路径 A：页面内注入的完整 JSON 状态
        for marker in ("window.rawData =", "__INITIAL_STATE__ =", "window.__INITIAL_STATE__="):
            pos = page.find(marker)
            if pos >= 0:
                eq = page.find("{", pos)
                if eq >= 0:
                    try:
                        data, _ = json.JSONDecoder().raw_decode(page[eq:])
                        items = list(_walk_goods(data))
                        if items:
                            return items
                    except json.JSONDecodeError:
                        pass

        # 路径 B：直接从 HTML/JSON 片段中正则提取商品三元组
        products: list[Product] = []
        pattern = re.compile(
            r'"goods_id"\s*:\s*"?(\d+)"?[^{}]{0,600}?'
            r'"goods_name"\s*:\s*"((?:[^"\\]|\\.)+)"[^{}]{0,600}?'
            r'"(?:min_group_price|min_on_sale_group_price|price)"\s*:\s*(\d+)',
            re.S,
        )
        for gid, name, price_cent in pattern.findall(page):
            try:
                price = int(price_cent) / 100.0  # 拼多多价格单位通常为分
            except ValueError:
                continue
            title = json.loads(f'"{name}"')
            products.append(
                Product(
                    platform="pdd",
                    platform_name=self.platform_name,
                    platform_product_id=gid,
                    title=title,
                    price=price,
                    shop_name="拼多多店铺",
                    url=PLATFORMS["pdd"]["item_url"].format(pid=gid),
                    source_mode="live",
                )
            )
        return products


def _walk_goods(obj: object):
    """递归遍历注入的状态树，寻找形似商品的 dict。"""
    if isinstance(obj, dict):
        if "goods_id" in obj and ("goods_name" in obj or "goodsName" in obj):
            gid = str(obj.get("goods_id"))
            name = obj.get("goods_name") or obj.get("goodsName") or ""
            price = obj.get("min_group_price") or obj.get("minOnSaleGroupPrice") or 0
            try:
                price = float(price)
                if price > 1000:  # 以分为单位
                    price /= 100.0
            except (TypeError, ValueError):
                price = 0.0
            sales = int(obj.get("sales_tip") and 0 or obj.get("sold_quantity") or 0)
            yield Product(
                platform="pdd",
                platform_name=PLATFORMS["pdd"]["name"],
                platform_product_id=gid,
                title=str(name),
                price=price,
                sales=sales,
                sales_text=str(obj.get("sales_tip") or ""),
                shop_name=str(obj.get("mall_name") or "拼多多店铺"),
                url=PLATFORMS["pdd"]["item_url"].format(pid=gid),
                source_mode="live",
            )
        for value in obj.values():
            yield from _walk_goods(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk_goods(value)
