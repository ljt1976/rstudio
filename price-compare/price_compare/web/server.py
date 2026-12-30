"""演示网页服务器（仅使用 Python 标准库，零额外依赖）。

路由
----
``GET /``                 演示单页
``GET /styles.css`` 等    静态资源
``GET /api/example``      内置示例（无线蓝牙耳机）的原始数据 + 结果
``GET /api/search``       输入关键词后 **以子进程现场运行 CLI 脚本**
                          ``python -m price_compare search ... --format json``

网页端把后端返回的 JSON 用原生 JS + 内联 SVG 渲染成图表与对比表。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..config import DEFAULT_LIMIT_PER_PLATFORM, DEFAULT_PLATFORMS

STATIC_DIR = Path(__file__).resolve().parent / "static"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def _run_cli(args: list[str], timeout: int = 90) -> dict:
    """以子进程方式现场运行命令行脚本并解析其 JSON 输出。"""
    cmd = [sys.executable, "-m", "price_compare", *args, "--format", "json"]
    env = dict(os.environ)
    # 确保未安装为包时也能从项目根目录导入 price_compare
    env["PYTHONPATH"] = str(PROJECT_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(
        cmd,
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "脚本执行失败").strip()[-1200:]
        raise RuntimeError(detail)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"脚本输出不是合法 JSON：{exc}; 输出片段：{proc.stdout[:500]}") from exc


class PriceRadarHandler(BaseHTTPRequestHandler):
    server_version = "PriceRadar/1.0"

    # -- 工具 ------------------------------------------------------
    def _send_json(self, payload: dict | list, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.is_file():
            self._send_json({"error": "not found"}, status=404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", _CONTENT_TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:  # 精简日志
        sys.stderr.write(f"[web] {self.address_string()} - {fmt % args}\n")

    # -- 路由 ------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path
        query = parse_qs(parsed.query)

        try:
            if route == "/" or route == "/index.html":
                self._send_file(STATIC_DIR / "index.html")
            elif route in ("/styles.css", "/app.js"):
                self._send_file(STATIC_DIR / route.lstrip("/"))
            elif route == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            elif route == "/api/example":
                data = _run_cli(["search", "--example"])
                self._send_json(data)
            elif route == "/api/search":
                self._handle_search(query)
            else:
                self._send_json({"error": f"未知路径: {route}"}, status=404)
        except subprocess.TimeoutExpired:
            self._send_json({"error": "采集脚本执行超时（90s）"}, status=504)
        except Exception as exc:  # noqa: BLE001 - API 层兜底，向前端展示错误
            self._send_json({"error": str(exc)}, status=500)

    def _handle_search(self, query: dict[str, list[str]]) -> None:
        keyword = (query.get("keyword", [""])[0] or "").strip()
        if not keyword:
            self._send_json({"error": "keyword 参数不能为空"}, status=400)
            return
        platforms = query.get("platforms", [",".join(DEFAULT_PLATFORMS)])[0]
        limit = query.get("limit", [str(DEFAULT_LIMIT_PER_PLATFORM)])[0]
        mode = query.get("mode", ["simulated"])[0]

        args = [
            "search", keyword,
            "--platforms", platforms,
            "--limit", str(int(limit)),
            "--mode", mode,
        ]
        data = _run_cli(args)
        self._send_json(data)


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), PriceRadarHandler)
    actual_port = server.server_address[1]
    url = f"http://{host if host != '0.0.0.0' else '127.0.0.1'}:{actual_port}/"
    print("=" * 64)
    print("  PriceRadar 电商价格采集对比工具 · 演示网页已启动")
    print(f"  访问地址: {url}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 64)
    # 自动打开浏览器（本地环境；无 DISPLAY 时静默跳过）
    try:
        if sys.platform.startswith(("darwin", "win")):
            threading.Timer(0.8, lambda: __import__("webbrowser").open(url)).start()
    except Exception:  # noqa: BLE001
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[web] 正在关闭服务...")
        server.shutdown()
