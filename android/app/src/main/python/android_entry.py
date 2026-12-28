"""Android 端入口：由 Chaquopy 中的 Java 调用，在 127.0.0.1 上启动知页后端。

模块顶层只依赖标准库，便于测试；第三方依赖与知页本体在 start_backend 内、
数据目录/静态资源/临时目录环境变量设置完成后再导入。
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path

TOKEN_COOKIE = "zhiye_token"
START_TIMEOUT_SECONDS = 120.0
# 固定端口让 WebView 的 localStorage（主题、翻页模式、字号）在应用重启后仍属于同一来源；
# 本地服务的安全边界是随机 Cookie token，端口被占用时会退回临时端口。
PREFERRED_PORT = 23861

_lock = threading.Lock()
_server = None
_thread = None
_port = None
_token = None
_start_error = None


def _configure_environment(data_dir: str, resource_dir: str) -> None:
    data_path = Path(data_dir).expanduser().resolve()
    resource_path = Path(resource_dir).expanduser().resolve()
    temp_path = data_path / "temp"
    data_path.mkdir(parents=True, exist_ok=True)
    temp_path.mkdir(parents=True, exist_ok=True)

    os.environ["ZHIYE_DATA_DIR"] = str(data_path)
    os.environ["ZHIYE_PLATFORM"] = "android"
    os.environ["ZHIYE_RESOURCE_DIR"] = str(resource_path)
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = str(temp_path)
    # tempfile 只在首次使用时读取环境变量，这里强制重新计算默认真实临时目录。
    tempfile.tempdir = None


def _cookie_token(scope: dict) -> str:
    for name, value in scope.get("headers") or []:
        if name.lower() != b"cookie":
            continue
        try:
            raw = value.decode("latin-1")
        except Exception:
            continue
        for part in raw.split(";"):
            key, sep, val = part.strip().partition("=")
            if sep and key == TOKEN_COOKIE:
                return val
    return ""


def _token_guard(app, token: str):
    from fastapi.responses import JSONResponse

    async def guarded(scope, receive, send):
        if scope.get("type") == "http" and scope.get("path") != "/api/health":
            supplied = _cookie_token(scope)
            if not hmac.compare_digest(supplied, token):
                response = JSONResponse({"detail": "Forbidden"}, status_code=403)
                await response(scope, receive, send)
                return
        await app(scope, receive, send)

    return guarded


def _serve(server) -> None:
    global _start_error
    try:
        server.run()
    except BaseException as exc:  # 让调用方能拿到除日志外的错误信息
        _start_error = f"{type(exc).__name__}: {exc}"


def _server_info() -> str:
    return json.dumps({"port": _port, "token": _token})


def _pick_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", PREFERRED_PORT))
        except OSError:
            return 0
    return PREFERRED_PORT


def start_backend(data_dir: str, resource_dir: str) -> str:
    """启动本地 HTTP 服务；重复调用时返回同一个端口和 token。"""
    global _server, _thread, _port, _token, _start_error

    with _lock:
        if _server is not None and _thread is not None and _thread.is_alive():
            return _server_info()

        _configure_environment(data_dir, resource_dir)

        from zhiye import config

        config.ensure_data_dirs()

        import uvicorn
        from zhiye.web import app

        token = secrets.token_urlsafe(32)
        server = uvicorn.Server(
            uvicorn.Config(
                _token_guard(app, token),
                host="127.0.0.1",
                port=_pick_port(),
                loop="asyncio",
                http="h11",
                ws="none",
                lifespan="on",
                log_level="warning",
                access_log=False,
                use_colors=False,
            )
        )
        _start_error = None
        thread = threading.Thread(
            target=_serve, args=(server,), name="zhiye-uvicorn", daemon=True
        )
        thread.start()

        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        try:
            while not server.started:
                if not thread.is_alive():
                    raise RuntimeError(_start_error or "知页服务启动失败")
                if time.monotonic() > deadline:
                    raise RuntimeError("知页服务启动超时")
                time.sleep(0.05)
        except BaseException:
            server.should_exit = True
            raise

        servers = getattr(server, "servers", [])
        sockets = getattr(servers[0], "sockets", []) if servers else []
        if not sockets:
            server.should_exit = True
            raise RuntimeError("知页服务没有监听端口")
        port = int(sockets[0].getsockname()[1])

        _server, _thread, _port, _token = server, thread, port, token
        return _server_info()


def stop_backend() -> None:
    """停止本地服务（主要供 CPython 冒烟测试使用）。"""
    server = _server
    if server is not None:
        server.should_exit = True
