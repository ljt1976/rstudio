"""离线确定性模拟数据源。

为什么需要它
------------
京东 / 淘宝 / 拼多多的搜索接口均有登录态、风控签名与 JS 渲染壁垒，
在无浏览器、无账号授权的环境里无法稳定、合规地实时抓取。为了让整条
「采集 -> 清洗 -> 分析 -> 可视化」管道 *开箱即可运行*，本模块按照真实
采集结果的数据形态生成 **确定性模拟数据**：

* 同一 ``关键词 + 平台 + 序号`` 生成结果完全一致（MD5 派生随机种子）；
* 价格带、销量分布、评分区间、店铺命名均贴近各平台定位
  （京东偏自营高评分、淘宝居中、拼多多低价走量）；
* 刻意注入跨平台同款（用于横向对比）与平台内重复/近似重复记录
  （用于演示清洗去重）。

如已获得合法的数据接口授权，可将本模块替换为真实 API 适配器，
下游管道无需任何改动。
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timezone

from ..config import PLATFORMS
from ..models import Product
from .base import BaseSource

# ---------------------------------------------------------------------------
# 品类知识库：识别关键词所属品类，给出贴近真实的品牌 / 型号 / 价格带
# 价格单位为人民币元，(最低价, 最高价) 为该型号的典型价位区间
# ---------------------------------------------------------------------------
CATEGORY_PRESETS: list[tuple[tuple[str, ...], list[tuple[str, str, float, float]]]] = [
    (
        ("耳机", "耳麦", "耳塞", "airpods", "buds"),
        [
            ("漫步者", "LolliPods Pro 无线降噪耳机", 199, 329),
            ("小米", "Redmi Buds 5 入耳式降噪耳机", 159, 249),
            ("华为", "FreeBuds SE 2 真无线耳机", 129, 199),
            ("QCY", "ArcBuds Lite 主动降噪耳机", 89, 149),
            ("苹果", "AirPods 4 无线蓝牙耳机", 899, 1199),
            ("索尼", "WF-1000XM5 旗舰降噪豆", 1499, 1999),
            ("倍思", "M2s Pro 降噪蓝牙耳机", 169, 269),
            ("OPPO", "Enco Air4 真无线耳机", 139, 229),
        ],
    ),
    (
        ("手机",),
        [
            ("小米", "Redmi K70 5G 智能手机", 1999, 2799),
            ("华为", "nova 12 全网通手机", 2699, 3999),
            ("苹果", "iPhone 15 128GB 手机", 4999, 5999),
            ("OPPO", "Reno11 5G 拍照手机", 2299, 3199),
            ("vivo", "S18 柔光拍照手机", 2299, 3099),
            ("荣耀", "Magic6 旗舰手机", 3999, 5699),
        ],
    ),
    (
        ("笔记本", "电脑", "轻薄本", "游戏本"),
        [
            ("联想", "小新 Pro14 锐龙版轻薄本", 4199, 5299),
            ("华为", "MateBook 14 触控笔记本", 5299, 6999),
            ("苹果", "MacBook Air 13 M3 芯片", 7999, 9499),
            ("戴尔", "灵越 14 Plus 高性能本", 5499, 7299),
            ("华硕", "天选5 游戏笔记本电脑", 6799, 8999),
            ("惠普", "战66 七代商务轻薄本", 3999, 5199),
        ],
    ),
    (
        ("键盘",),
        [
            ("罗技", "K380 多设备蓝牙键盘", 149, 219),
            ("樱桃", "MX3.0S 机械键盘", 399, 699),
            ("雷柏", "V500PRO 机械键盘", 99, 199),
            ("珂芝", "K75 三模机械键盘", 249, 399),
            ("IKBC", "C87 樱桃轴机械键盘", 229, 379),
        ],
    ),
    (
        ("鼠标",),
        [
            ("罗技", "MX Master 3S 无线鼠标", 499, 699),
            ("雷蛇", "炼狱蝰蛇 V3 游戏鼠标", 299, 499),
            ("双飞燕", "血手幽灵有线鼠标", 59, 129),
            ("微软", "精巧便携蓝牙鼠标", 129, 199),
        ],
    ),
    (
        ("手表", "手环", "watch"),
        [
            ("华为", "WATCH GT4 智能手表", 1288, 1588),
            ("小米", "手环 8 Pro 运动手环", 329, 399),
            ("苹果", "Watch SE 2024 款", 1799, 2199),
            ("荣耀", "手表 4 Pro eSIM", 899, 1199),
        ],
    ),
    (
        ("鞋", "跑鞋", "运动鞋"),
        [
            ("安踏", "氢跑 5 代轻质跑步鞋", 269, 399),
            ("李宁", "赤兔 7 PRO 竞速跑鞋", 399, 599),
            ("耐克", "Pegasus 41 公路跑步鞋", 699, 969),
            ("阿迪达斯", "Ultraboost Light 跑鞋", 899, 1299),
            ("特步", "160X 5.0 碳板跑鞋", 699, 999),
        ],
    ),
]

# 未命中品类时使用的通用品牌 / 型号词
GENERIC_BRANDS = ["京造", "网易严选", "名创优品", "绿联", "倍思", "小米有品", "京东京造", "安克"]
GENERIC_MODELS = ["尊享版", "旗舰款", "青春版", "经典款", "Pro 升级版", "Max 套装"]

# 各平台的价格系数 / 评分倾向 / 店铺后缀 —— 模拟平台定位差异
PLATFORM_PROFILE: dict[str, dict[str, float | str]] = {
    "jd":  {"price_mul": 1.00, "rating_bias": 0.18, "shop_suffix": "京东自营旗舰店", "id_prefix": "100"},
    "taobao": {"price_mul": 0.86, "rating_bias": 0.05, "shop_suffix": "淘宝官方旗舰店", "id_prefix": "6"},
    "pdd": {"price_mul": 0.68, "rating_bias": -0.08, "shop_suffix": "拼多多品牌专营店", "id_prefix": "9"},
}

PROMO_PREFIXES = ["【爆款热卖】", "【限时秒杀】", "【官方正品】", "【今日特价】", "【新品冲量】"]
LOCATIONS = ["广东深圳", "浙江杭州", "上海", "江苏苏州", "广东广州", "北京", "福建厦门", "四川成都"]


def _seed(*parts: object) -> int:
    """由任意字符串/数字派生稳定的 64bit 随机种子。"""
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return int(hashlib.md5(raw).hexdigest()[:15], 16)


def _fmt_sales(sales: int) -> str:
    if sales >= 10000:
        return f"{sales / 10000:.1f}万+人付款"
    return f"{sales}+人付款"


def _money(x: float) -> float:
    """让价格贴近真实标价习惯（以 .9 / .0 结尾）。"""
    base = round(x)
    candidates = [base - 0.1, base - 1, base + 0.9, float(base)]
    return round(random.Random(_seed("money", x)).choice(candidates), 2)


class SimulatedSource(BaseSource):
    """生成指定平台的确定性模拟搜索结果。"""

    def __init__(self, platform: str, mode: str = "simulated") -> None:
        super().__init__(mode=mode)
        if platform not in PLATFORMS:
            raise ValueError(f"未知平台: {platform}，可选: {list(PLATFORMS)}")
        self.platform = platform
        self.platform_name = PLATFORMS[platform]["name"]

    # ------------------------------------------------------------------
    def _preset_items(self, keyword: str) -> list[tuple[str, str, float, float]]:
        kw_lower = keyword.lower()
        for keys, items in CATEGORY_PRESETS:
            if any(k in kw_lower for k in keys):
                return items
        # 通用品类：用关键词 + 通用品牌构造若干条目
        return [
            (b, f"{keyword} {m}", 39.0, 599.0)
            for b, m in zip(GENERIC_BRANDS, GENERIC_MODELS * 2)
        ]

    def _make_product(
        self,
        keyword: str,
        index: int,
        brand: str,
        model_title: str,
        low: float,
        high: float,
        shared_title: str | None = None,
    ) -> Product:
        profile = PLATFORM_PROFILE[self.platform]
        rng = random.Random(_seed("item", keyword, self.platform, index, model_title))

        base_price = rng.uniform(low, high)
        price = _money(base_price * float(profile["price_mul"]))
        original_price = _money(price * rng.uniform(1.18, 1.62))

        # 销量：对数正态分布，拼多多走量更大
        sales_mu = {"jd": 8.2, "taobao": 8.8, "pdd": 9.6}[self.platform]
        sales = min(200000, max(37, int(rng.lognormvariate(sales_mu, 1.35))))

        rating = round(min(4.99, max(4.35, rng.uniform(4.55, 4.82) + float(profile["rating_bias"]))), 2)
        pid = f"{profile['id_prefix']}{_seed('pid', keyword, self.platform, index) % 10**10:010d}"
        title = shared_title or f"{brand} {model_title}".strip()
        shop = f"{brand}{profile['shop_suffix']}"
        collected = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

        return Product(
            platform=self.platform,
            platform_name=self.platform_name,
            platform_product_id=pid,
            title=title,
            price=price,
            original_price=original_price,
            sales=sales,
            sales_text=_fmt_sales(sales),
            shop_name=shop,
            shop_rating=rating,
            url=PLATFORMS[self.platform]["item_url"].format(pid=pid),
            location=rng.choice(LOCATIONS),
            collected_at=collected,
            source_mode="simulated",
            extra={"brand": brand},
        )

    # ------------------------------------------------------------------
    def search(self, keyword: str, limit: int = 8) -> list[Product]:
        preset = self._preset_items(keyword)
        items: list[Product] = []

        # 1) 前 3 条为跨平台同款（相同标题、不同平台价格/销量/评分），
        #    这是「横向对比」与价格趋势图的主要分析对象
        hero_count = min(3, limit, len(preset))
        for i in range(hero_count):
            brand, model, low, high = preset[i]
            shared_title = f"{brand} {model}"
            items.append(self._make_product(keyword, i, brand, model, low, high, shared_title))

        # 2) 其余为平台各自的常规结果
        for j in range(limit - hero_count):
            idx = hero_count + j
            brand, model, low, high = preset[idx % len(preset)]
            suffix = "" if idx < len(preset) else f" 第{idx // len(preset) + 1}代"
            items.append(self._make_product(keyword, idx, brand, model + suffix, low, high))

        # 3) 注入脏数据：平台内完全重复记录（相同 ID）
        if items:
            dup_exact = Product.from_dict(items[0].to_dict())
            items.append(dup_exact)

        # 4) 注入近似重复：营销前缀 + 同标题同价但不同商品 ID（模拟重复铺货）
        if len(items) >= 2:
            donor = items[1]
            rng = random.Random(_seed("neardup", keyword, self.platform))
            near = Product.from_dict(donor.to_dict())
            near.platform_product_id = (
                f"{PLATFORM_PROFILE[self.platform]['id_prefix']}"
                f"{_seed('neardup-pid', keyword, self.platform) % 10**10:010d}"
            )
            near.title = f"{rng.choice(PROMO_PREFIXES)}{donor.title}"
            near.url = PLATFORMS[self.platform]["item_url"].format(pid=near.platform_product_id)
            near.sales_text = _fmt_sales(near.sales)
            items.append(near)

        return items
