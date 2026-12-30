"""PriceRadar 命令行入口。

用法示例::

    # 关键词搜索，终端表格输出（默认离线模拟数据，开箱即跑）
    python -m price_compare search "无线蓝牙耳机"

    # 指定平台 / 每个平台采集条数 / 输出 JSON
    python -m price_compare search "机械键盘" --platforms jd,taobao --limit 10 --format json

    # 导出 CSV 与可视化 HTML 报告
    python -m price_compare search "跑步鞋" --format csv -o shoes.csv --html report.html

    # 运行内置示例（无线蓝牙耳机）
    python -m price_compare search --example

    # 启动演示网页（页面输入关键词后现场调用本工具采集）
    python -m price_compare web --host 127.0.0.1 --port 8000

    # 真实在线抓取（最佳努力，受平台风控/登录限制）
    python -m price_compare search "充电宝" --mode live
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import unicodedata

from . import __version__
from .config import DEFAULT_LIMIT_PER_PLATFORM, DEFAULT_PLATFORMS
from .core import run_example, run_search
from .sources import SourceError
from .visualize.report import write_html_report


# ---------------------------------------------------------------------------
# 终端表格（兼容中文宽字符对齐）
# ---------------------------------------------------------------------------
def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1 for ch in str(text))


def _pad(text: str, width: int, align: str = "left") -> str:
    text = str(text)
    gap = max(0, width - _width(text))
    return (" " * gap + text) if align == "right" else (text + " " * gap)


def _truncate(text: str, max_width: int) -> str:
    text = str(text)
    if _width(text) <= max_width:
        return text
    out = ""
    used = 0
    for ch in text:
        w = _width(ch)
        if used + w > max_width - 1:
            break
        out += ch
        used += w
    return out + "…"


def render_table(result: dict) -> str:
    products = result["products"]
    headers = ["#", "平台", "商品名称", "价格", "原价", "月销量", "评分", "性价比", "推荐标注"]
    rows = []
    for i, p in enumerate(products, 1):
        rows.append([
            i,
            p["platform_name"],
            _truncate(p["title"], 46),
            f"¥{p['price']:.2f}",
            f"¥{p['original_price']:.2f}" if p.get("original_price") else "-",
            p.get("sales_text") or str(p.get("sales", 0)),
            f"{p['shop_rating']:.2f}" if p.get("shop_rating") else "-",
            f"{p.get('value_score', 0):.1f}",
            " ".join(p.get("badges", [])),
        ])

    widths = []
    for col, h in enumerate(headers):
        widths.append(max([_width(h)] + [_width(r[col]) for r in rows]))
    # 限制名称列最大宽度
    widths[2] = min(widths[2], 48)

    def fmt_row(cells: list, head: bool = False) -> str:
        aligns = ["right", "left", "left", "right", "right", "left", "right", "right", "left"]
        parts = []
        for c, w, a in zip(cells, widths, aligns):
            c = _truncate(c, w) if not head else c
            parts.append(_pad(c, w, a if not head else "left"))
        return "| " + " | ".join(parts) + " |"

    line = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    out = [line, fmt_row(headers, head=True), line]
    out.extend(fmt_row(r) for r in rows)
    out.append(line)

    # 汇总信息
    report = result["clean_report"]
    out.append("")
    out.append(
        f"关键词「{result['query']['keyword']}」  采集原始记录 {report['raw_count']} 条 → "
        f"清洗后 {report['clean_count']} 条"
        f"（精确去重 {report['removed_exact_dup']} / 近似去重 {report['removed_near_dup']} / "
        f"非法 {report['dropped_invalid']}）  耗时 {result['elapsed_ms']} ms"
    )
    out.append("平台横向对比（按平均价升序）：")
    for s in result["platform_summary"]:
        rating = f"均分{s['avg_rating']:.2f}" if s["avg_rating"] else "评分缺失"
        out.append(
            f"  · {s['platform_name']:<4} 商品{s['count']:>2}件  "
            f"最低 ¥{s['min_price']:<8.2f} 均价 ¥{s['avg_price']:<8.2f} "
            f"中位 ¥{s['median_price']:<8.2f} {rating}"
        )
    rec = result["recommendations"]
    by_id = {p["platform_product_id"]: p for p in products}
    if rec.get("best_value") and rec["best_value"] in by_id:
        p = by_id[rec["best_value"]]
        out.append(f"性价比之选：{p['platform_name']}｜{p['title']}｜¥{p['price']:.2f}（评分 {p['value_score']}）")
    if result.get("errors"):
        out.append("")
        for e in result["errors"]:
            out.append(f"[警告] {e['platform_name']} 采集失败：{e['error']}")
    return "\n".join(out)


def render_csv(result: dict) -> str:
    products = result["products"]
    fields = [
        "platform_name", "title", "price", "original_price", "sales", "sales_text",
        "shop_name", "shop_rating", "value_score", "badges", "url",
        "platform_product_id", "normalized_title",
    ]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for p in products:
        row = dict(p)
        row["badges"] = "|".join(p.get("badges", []))
        writer.writerow(row)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# 参数解析与入口
# ---------------------------------------------------------------------------
def _add_search_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("keyword", nargs="?", help="搜索关键词，例如：无线蓝牙耳机")
    parser.add_argument("--example", action="store_true", help="运行内置示例（无线蓝牙耳机）")
    parser.add_argument(
        "--platforms", default=",".join(DEFAULT_PLATFORMS),
        help="平台列表，逗号分隔：jd,taobao,pdd（默认全部）",
    )
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT_PER_PLATFORM, help="每个平台采集条数（默认 8）")
    parser.add_argument("--mode", choices=["simulated", "live"], default="simulated",
                        help="simulated=确定性离线数据（默认，开箱可跑）；live=真实 HTTP 抓取（最佳努力）")
    parser.add_argument("--format", choices=["table", "json", "csv"], default="table", help="输出格式")
    parser.add_argument("--output", "-o", help="将结构化结果写入文件（json/csv 对应格式）")
    parser.add_argument("--html", dest="html_report", help="生成可视化 HTML 报告到指定路径")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="price_compare",
        description="电商商品价格自动化采集与对比工具（京东 / 淘宝 / 拼多多）",
    )
    parser.add_argument("--version", action="version", version=f"PriceRadar {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_search = sub.add_parser("search", help="按关键词采集、清洗并对比商品")
    _add_search_args(p_search)

    p_web = sub.add_parser("web", help="启动演示网页（输入关键词现场运行采集脚本）")
    p_web.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    p_web.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # 支持 `price_compare "关键词"` / `price_compare --example` 省略 search 子命令
    if raw_argv and raw_argv[0] not in ("search", "web", "-h", "--help", "--version"):
        raw_argv = ["search", *raw_argv]

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.command == "web":
        from .web.server import run_server
        run_server(host=args.host, port=args.port)
        return 0

    if args.command != "search":
        parser.print_help()
        return 0

    try:
        if args.example or not args.keyword:
            result = run_example()
        else:
            platforms = [p.strip() for p in args.platforms.split(",") if p.strip()]
            result = run_search(
                args.keyword,
                platforms=platforms,
                limit=args.limit,
                mode=args.mode,
            )
    except (SourceError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    # HTML 报告
    if args.html_report:
        path = write_html_report(result, args.html_report)
        print(f"可视化报告已生成：{path}", file=sys.stderr)

    # 主输出
    if args.format == "json":
        payload = json.dumps(result, ensure_ascii=False, indent=2)
    elif args.format == "csv":
        payload = render_csv(result)
    else:
        payload = render_table(result)

    if args.output:
        # CSV 加 UTF-8 BOM，保证 Excel 直接打开中文不乱码；JSON 等使用标准 UTF-8
        is_csv = args.format == "csv" or args.output.lower().endswith(".csv")
        encoding = "utf-8-sig" if is_csv else "utf-8"
        with open(args.output, "w", encoding=encoding, newline="" if is_csv else None) as f:
            f.write(payload)
        print(f"结果已写入：{args.output}", file=sys.stderr)
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
