"""可视化方案之一：生成单文件 HTML 分析报告。

报告直接复用演示网页的 ``index.html + styles.css + app.js``：
把 CSS/JS 全部内联，并将采集结果以 ``window.__INITIAL_DATA__`` 注入，
因此产出的单个 ``.html`` 文件可离线双击打开，包含：

* KPI 概览与推荐卡片
* 平台均价/最低价对比柱状图（内联 SVG）
* 30 天价格趋势多折线图（内联 SVG）
* 价格-评分-销量气泡图（内联 SVG）
* 可排序的商品对比表与多商品横向对比抽屉
"""

from __future__ import annotations

import json
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"


def render_html_report(result: dict) -> str:
    """把分析结果字典渲染为完整的单文件 HTML 字符串。"""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
    js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")

    html = html.replace(
        '<link rel="stylesheet" href="styles.css" />',
        f"<style>\n{css}\n</style>",
    )
    payload = json.dumps(result, ensure_ascii=False).replace("</", "<\\/")
    injected = (
        "<script>\n"
        f"window.__INITIAL_DATA__ = {payload};\n"
        "window.__STANDALONE_REPORT__ = true;\n"
        "</script>\n"
        f"<script>\n{js}\n</script>"
    )
    html = html.replace('<script src="app.js" defer></script>', injected)
    return html


def write_html_report(result: dict, output_path: str) -> str:
    """渲染并写入 HTML 文件，返回绝对路径。"""
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html_report(result), encoding="utf-8")
    return str(path)
