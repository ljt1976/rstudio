"""全局配置：平台元数据、评分权重、采集默认值。"""

from __future__ import annotations

# 支持的电商平台注册表（适配器名称与展示元数据）
PLATFORMS: dict[str, dict[str, str]] = {
    "jd": {
        "name": "京东",
        "color": "#e1251b",
        "search_url": "https://search.jd.com/Search?keyword={kw}&enc=utf-8",
        "item_url": "https://item.jd.com/{pid}.html",
    },
    "taobao": {
        "name": "淘宝",
        "color": "#ff6a00",
        "search_url": "https://s.taobao.com/search?q={kw}",
        "item_url": "https://item.taobao.com/item.htm?id={pid}",
    },
    "pdd": {
        "name": "拼多多",
        "color": "#d63384",
        "search_url": "https://mobile.yangkeduo.com/search_result.html?search_key={kw}",
        "item_url": "https://mobile.yangkeduo.com/goods.html?goods_id={pid}",
    },
}

DEFAULT_PLATFORMS = ("jd", "taobao", "pdd")
DEFAULT_LIMIT_PER_PLATFORM = 8
HTTP_TIMEOUT = 8  # 秒
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# 性价比评分权重（合计 1.0）
SCORE_WEIGHTS = {
    "price": 0.50,   # 价格优势（越低分越高）
    "rating": 0.25,  # 店铺/商品评分
    "sales": 0.25,   # 销量热度（对数归一化，避免头部碾压）
}

TREND_DAYS = 30

# 演示网页初始化时展示的内置示例关键词（确定性数据）
EXAMPLE_KEYWORD = "无线蓝牙耳机"
