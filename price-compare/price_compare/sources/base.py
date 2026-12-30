"""数据源适配层基类。

设计要点
--------
1. :class:`BaseSource` 统一各平台适配器的接口 ``search(keyword, limit)``，
   上游管道不感知平台差异（开闭原则：新增平台只需新增一个适配器文件）。
2. :class:`LiveHTTPAdapter` 封装真实抓取所需的会话、请求头、编码处理与
   限流礼貌延时；具体平台实现 :meth:`parse_html` 完成响应解析。
3. 主流电商搜索接口普遍存在登录墙 / 风控签名（如淘宝 sign、拼多多 anti-content、
   京东价格 JS 异步化），因此真实适配器为 **最佳努力（best-effort）** 实现：
   抓不到结构化数据时抛出 :class:`LiveFetchError`，由工厂层提示改用模拟源，
   而不是伪造实时数据。
"""

from __future__ import annotations

import abc
import time
from urllib.parse import quote

from ..config import HTTP_TIMEOUT, USER_AGENT
from ..models import Product


class SourceError(RuntimeError):
    """数据源通用异常。"""


class LiveFetchError(SourceError):
    """真实在线抓取失败（网络 / 风控 / 解析为空）。"""


class BaseSource(abc.ABC):
    """平台数据源抽象基类。"""

    platform: str = ""
    platform_name: str = ""

    def __init__(self, mode: str = "simulated") -> None:
        self.mode = mode

    @abc.abstractmethod
    def search(self, keyword: str, limit: int = 8) -> list[Product]:
        """按关键词搜索商品，返回统一的 :class:`Product` 列表。"""

    # -- 工具方法 -------------------------------------------------
    def build_search_url(self, keyword: str, url_template: str) -> str:
        return url_template.format(kw=quote(keyword))


class LiveHTTPAdapter(BaseSource):
    """真实 HTTP 抓取适配器公共实现（可选依赖 requests）。"""

    search_url_template: str = ""

    def __init__(self, mode: str = "live", timeout: int = HTTP_TIMEOUT) -> None:
        super().__init__(mode=mode)
        self.timeout = timeout
        self._session = None

    # 延迟导入 requests，保证未安装 requests 时模拟模式与 Web 服务仍可运行
    def _get_session(self):
        if self._session is None:
            try:
                import requests
            except ImportError as exc:  # pragma: no cover
                raise LiveFetchError(
                    "live 模式需要 requests 库，请先执行: pip install requests"
                ) from exc
            self._session = requests.Session()
            self._session.headers.update(
                {
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                    "Connection": "keep-alive",
                }
            )
        return self._session

    def fetch(self, keyword: str) -> str:
        """请求搜索结果页并返回 HTML 文本。"""
        url = self.build_search_url(keyword, self.search_url_template)
        session = self._get_session()
        try:
            resp = session.get(url, timeout=self.timeout, allow_redirects=True)
            resp.encoding = resp.apparent_encoding or resp.encoding
            if resp.status_code != 200:
                raise LiveFetchError(
                    f"[{self.platform_name}] 搜索页返回 HTTP {resp.status_code}"
                )
            # 礼貌延时，降低触发风控概率
            time.sleep(0.4)
            return resp.text
        except LiveFetchError:
            raise
        except Exception as exc:  # requests.RequestException 等
            raise LiveFetchError(
                f"[{self.platform_name}] 无法访问搜索页（可能是网络受限或风控拦截）: {exc}"
            ) from exc

    def search(self, keyword: str, limit: int = 8) -> list[Product]:
        html = self.fetch(keyword)
        items = self.parse_html(html, keyword)
        if not items:
            raise LiveFetchError(
                f"[{self.platform_name}] 页面已获取但未解析到商品"
                "（搜索结果通常由 JS 异步加载或需要登录/签名），"
                "可改用默认模拟源体验完整流程：--mode simulated"
            )
        return items[:limit]

    @abc.abstractmethod
    def parse_html(self, html: str, keyword: str) -> list[Product]:
        """子类实现：把平台搜索结果 HTML/JSON 解析为 Product 列表。"""
