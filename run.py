#!/usr/bin/env python3
"""「知页」本地启动器：启动 FastAPI 服务并打开浏览器。"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "知页"
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def _missing_dependencies_message() -> str:
    return (
        "缺少运行依赖，请先安装依赖后再启动。\n"
        "请双击项目目录中的「安装依赖.bat」，或者在本目录执行：\n"
        "  .venv\\Scripts\\python.exe -m pip install -r requirements.txt\n"
    )


def _check_dependencies() -> bool:
    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
        import multipart  # noqa: F401
    except ModuleNotFoundError as exc:
        print(_missing_dependencies_message(), flush=True)
        print("缺少模块：" + exc.name, file=sys.stderr)
        return False
    return True


def _port_is_free(host: str, port: int) -> bool:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _existing_zhiye(host: str, port: int) -> bool:
    check_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    if ":" in check_host and not check_host.startswith("["):
        check_host = "[" + check_host + "]"
    url = "http://{0}:{1}/api/health".format(check_host, port)
    try:
        with urllib.request.urlopen(url, timeout=1.2) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("app") == APP_NAME
    except Exception:
        return False


def _find_next_port(host: str, start: int) -> int | None:
    for port in range(start, start + 20):
        if _port_is_free(host, port):
            return port
    return None


def _open_browser_when_ready(url: str, timeout: float = 20.0) -> None:
    def worker() -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(url + "/api/health", timeout=1.0) as resp:
                    if resp.status == 200:
                        break
            except Exception:
                time.sleep(0.25)
        else:
            return
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="启动本地复习软件「知页」")
    parser.add_argument(
        "--host",
        default=os.environ.get("ZHIYE_HOST", DEFAULT_HOST),
        help="监听地址，默认 127.0.0.1（仅本机可访问）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("ZHIYE_PORT", str(DEFAULT_PORT))),
        help="监听端口，默认 8000",
    )
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args(argv)

    if not _check_dependencies():
        return 1

    host = args.host
    port = args.port
    check_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = "http://{0}:{1}".format(check_host, port)

    if not _port_is_free(host, port):
        if _existing_zhiye(host, port):
            print("检测到「知页」已经在运行：" + url, flush=True)
            if not (args.no_browser or os.environ.get("ZHIYE_NO_BROWSER")):
                webbrowser.open(url)
            return 0
        next_port = _find_next_port(host, port + 1)
        if next_port is None:
            print(
                "端口 {0}-{1} 都被占用，请用 --port 指定其他端口。".format(port, port + 19),
                file=sys.stderr,
                flush=True,
            )
            return 1
        print("端口 {0} 已被占用，改用 {1}。".format(port, next_port), flush=True)
        port = next_port
        url = "http://{0}:{1}".format(check_host, port)

    no_browser = bool(args.no_browser or os.environ.get("ZHIYE_NO_BROWSER"))
    import uvicorn

    print("知页 · 把读过的，变成会的", flush=True)
    print("访问地址：" + url, flush=True)
    print("按 Ctrl+C 可以停止服务。", flush=True)
    if not no_browser:
        _open_browser_when_ready(url)

    try:
        uvicorn.run(
            "zhiye.web:app",
            host=host,
            port=port,
            log_level="info",
            access_log=False,
        )
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print("启动服务失败：" + str(exc), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
