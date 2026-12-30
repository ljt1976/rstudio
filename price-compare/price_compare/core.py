"""用例编排层：采集 -> 清洗 -> 分析 -> 组装可序列化结果。

CLI（``python -m price_compare search ...``）与 Web API 都调用
:func:`run_search`，保证网页上点击「开始采集」与在终端运行脚本走的是
**同一份核心逻辑**。
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from .config import DEFAULT_LIMIT_PER_PLATFORM, DEFAULT_PLATFORMS, EXAMPLE_KEYWORD
from .processing import analyze, clean_products
from .sources import LiveFetchError, create_sources


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def build_command(keyword: str, platforms: list[str], limit: int, mode: str, fmt: str = "json") -> str:
    plats = ",".join(platforms)
    return (
        f"python -m price_compare search \"{keyword}\" "
        f"--platforms {plats} --limit {limit} --mode {mode} --format {fmt}"
    )


def run_search(
    keyword: str,
    platforms: list[str] | tuple[str, ...] | None = None,
    limit: int = DEFAULT_LIMIT_PER_PLATFORM,
    mode: str = "simulated",
    include_raw: bool = True,
) -> dict:
    """执行一次完整的「搜索采集 + 清洗去重 + 分析」任务。

    返回 JSON 可直接序列化的结果字典；单个平台在线抓取失败会记录到
    ``errors`` 并继续处理其余平台，全部失败时抛出异常。
    """
    keyword = (keyword or "").strip()
    if not keyword:
        raise ValueError("关键词不能为空")
    limit = max(1, min(int(limit), 30))
    platform_keys = list(platforms or DEFAULT_PLATFORMS)

    started = time.perf_counter()
    sources = create_sources(platform_keys, mode=mode)

    raw_products = []
    errors: list[dict] = []
    for source in sources:
        try:
            raw_products.extend(source.search(keyword, limit=limit))
        except LiveFetchError as exc:
            errors.append({"platform": source.platform, "platform_name": source.platform_name, "error": str(exc)})

    if not raw_products and errors:
        raise LiveFetchError("所有平台采集均失败：" + "；".join(e["error"] for e in errors))

    cleaned, clean_report = clean_products(raw_products)
    analysis = analyze(cleaned)
    elapsed_ms = round((time.perf_counter() - started) * 1000)

    result = {
        "query": {
            "keyword": keyword,
            "platforms": platform_keys,
            "limit": limit,
            "mode": mode,
        },
        "command": build_command(keyword, platform_keys, limit, mode),
        "generated_at": _now_iso(),
        "elapsed_ms": elapsed_ms,
        "data_mode": mode,
        "errors": errors,
        "clean_report": clean_report.to_dict(),
        **analysis,
    }
    if include_raw:
        result["raw_products"] = [p.to_dict() for p in raw_products]
    return result


def run_example() -> dict:
    """网页初始化 / CLI --example 使用的内置确定性示例。"""
    return run_search(
        EXAMPLE_KEYWORD,
        platforms=list(DEFAULT_PLATFORMS),
        limit=DEFAULT_LIMIT_PER_PLATFORM,
        mode="simulated",
        include_raw=True,
    )
