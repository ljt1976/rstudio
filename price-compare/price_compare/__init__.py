"""PriceRadar - 电商商品价格自动化采集与对比工具.

模块划分::

    sources      数据源适配层（京东 / 淘宝 / 拼多多 / 离线模拟源）
    processing   数据清洗去重、排序、性价比评分、价格趋势分析
    visualize    独立 HTML 可视化报告
    web          演示网页与 JSON API
    core         CLI 与 Web 共用的用例编排入口
    cli          命令行入口

所有默认数据均由确定性模拟源生成（同一关键词结果可复现），
切换 ``--mode live`` 后各平台适配器会尝试真实 HTTP 抓取（最佳努力）。
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
