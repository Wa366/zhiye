"""知页桌面启动器：Tkinter 控制窗 + 内嵌本机 Web 服务。"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
import webbrowser
from pathlib import Path

from . import update
from .config import (
    APP_NAME,
    APP_SUBTITLE,
    APP_VERSION,
    RESOURCE_DIR,
    data_dir,
    ensure_data_dirs,
    logs_dir,
    temp_dir,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
PORT_SCAN_LIMIT = 20

# 健康检查不经过系统代理，避免公司代理或系统代理劫持本机地址。
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 与服务端界面相同的配色，让桌面控制窗和浏览器里的「知页」保持一体。
COLOR_PAPER = "#f5f0e6"
COLOR_INK = "#1e2c26"
COLOR_ACCENT = "#c44b35"
COLOR_ACCENT_DARK = "#a93b28"
COLOR_GOLD = "#b88932"
COLOR_MUTED = "#6f7569"
COLOR_BORDER = "#e0d5c2"
COLOR_GREEN = "#4f7f5c"
COLOR_RED = "#c44b35"

UI_FONT = "Microsoft YaHei UI"
MONO_FONT = "Consolas"

_WINDOW_WIDTH = 660
_WINDOW_HEIGHT = 500

_STDIO_TO_LOG = False


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _default_host() -> str:
    return os.environ.get("ZHIYE_HOST") or DEFAULT_HOST


def _default_port() -> int:
    raw = os.environ.get("ZHIYE_PORT")
    if not raw:
        return DEFAULT_PORT
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_PORT
    return value if 0 <= value <= 65535 else DEFAULT_PORT


def _url_host(host: str) -> str:
    host = (host or DEFAULT_HOST).strip()
    if host in ("0.0.0.0", ""):
        return "127.0.0.1"
    if host == "::":
        return "[::1]"
    if ":" in host and not host.startswith("["):
        return "[" + host + "]"
    return host


def url_for(host: str, port: int) -> str:
    return "http://{0}:{1}".format(_url_host(host), int(port))


def browser_url(url: str) -> str:
    """给浏览器地址带上版本参数，避免升级后继续使用上一次缓存的旧界面。"""
    return (url or "").rstrip("/") + "/?v=" + APP_VERSION


def _log_path() -> Path:
    return logs_dir() / "zhiye.log"


def _append_log_line(line: str) -> None:
    try:
        logs_dir().mkdir(parents=True, exist_ok=True)
        with _log_path().open("a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass


def log(message: str) -> None:
    line = "{0}  {1}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), message)
    _append_log_line(line)
    if not _STDIO_TO_LOG:
        try:
            print(line, end="")
        except Exception:
            pass


def _prepare_temp_environment() -> None:
    """把本进程的临时目录放到数据目录，避免系统 TEMP 缺失或不可写时失败。"""
    target = temp_dir()
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    value = str(target)
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = value
    try:
        import tempfile

        tempfile.tempdir = None
    except Exception:
        pass


def _configure_output() -> None:
    """PyInstaller 的 windowed 程序没有控制台，把输出接到日志文件。"""
    global _STDIO_TO_LOG
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        logs_dir().mkdir(parents=True, exist_ok=True)
        handle = open(_log_path(), "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    if sys.stdout is None:
        sys.stdout = handle
    if sys.stderr is None:
        sys.stderr = handle
    _STDIO_TO_LOG = True


def _show_error_dialog(message: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        root.title(APP_NAME)
        try:
            messagebox.showerror(APP_NAME, message, parent=root)
        finally:
            root.destroy()
    except Exception:
        pass


def _fatal(message: str, headless: bool) -> None:
    try:
        print(message, file=sys.stderr)
    except Exception:
        pass
    log("错误：" + message)
    if not headless:
        _show_error_dialog(message)


def _instance_path() -> Path:
    return data_dir() / "instance.json"


def _read_instance() -> dict:
    try:
        raw = _instance_path().read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _as_port(value) -> int | None:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def _write_instance(runner: "ServerRunner") -> bool:
    payload = {
        "pid": os.getpid(),
        "token": runner.token,
        "host": runner.host,
        "port": runner.port,
        "url": runner.url,
        "version": APP_VERSION,
        "started_at": time.time(),
    }
    path = _instance_path()
    tmp = path.with_name(path.name + ".{0}.tmp".format(os.getpid()))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError as exc:
        log("无法写入实例标记：{0}".format(exc))
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def _remove_instance(token: str) -> None:
    path = _instance_path()
    try:
        data = _read_instance()
        if data.get("token") == token:
            path.unlink()
    except OSError:
        pass


def _existing_zhiye(host: str, port: int, timeout: float = 1.2) -> bool:
    url = url_for(host, port) + "/api/health"
    try:
        with _LOCAL_OPENER.open(url, timeout=timeout) as response:
            if getattr(response, "status", 0) != 200:
                return False
            payload = json.loads(response.read(8192).decode("utf-8", "replace"))
    except (OSError, ValueError, urllib.error.URLError):
        return False
    return bool(isinstance(payload, dict) and payload.get("ok") and payload.get("app") == APP_NAME)


def _find_existing_service_url() -> str | None:
    data = _read_instance()
    port = _as_port(data.get("port"))
    if port is None:
        return None
    host = str(data.get("host") or DEFAULT_HOST)
    if not _existing_zhiye(host, port):
        return None
    return url_for(host, port)


def _port_is_free(host: str, port: int) -> bool:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _find_next_port(host: str, start: int) -> int | None:
    stop = min(65536, start + PORT_SCAN_LIMIT)
    for candidate in range(max(1, start), stop):
        if _port_is_free(host, candidate):
            return candidate
    return None


def _open_url_in_browser(url: str) -> bool:
    try:
        if webbrowser.open(url):
            return True
    except Exception:
        pass
    try:
        import os as _os

        startfile = getattr(_os, "startfile", None)
        if startfile is not None:
            startfile(url)
            return True
    except Exception:
        pass
    return False


def _asset_path(name: str) -> Path | None:
    candidates = [
        RESOURCE_DIR / "assets" / name,
        Path(__file__).resolve().parent.parent / "packaging" / "assets" / name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


class ServerRunner:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = int(port)
        self.url = url_for(host, self.port)
        self.token = uuid.uuid4().hex
        self.server = None
        self.thread: threading.Thread | None = None
        self.error: BaseException | None = None
        self._requested_port = int(port)

    def start(self) -> None:
        from .web import app
        import uvicorn

        config = uvicorn.Config(
            app,
            host=self.host,
            port=self._requested_port,
            log_level="info",
            access_log=False,
            loop="asyncio",
            http="h11",
            ws="none",
            lifespan="on",
            use_colors=False,
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self._run, name="zhiye-server", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            if self.server is None:
                raise RuntimeError("服务尚未初始化")
            self.server.run()
        except BaseException as exc:  # uvicorn 启动失败时会 sys.exit
            self.error = exc
            try:
                traceback.print_exc()
            except Exception:
                pass
            log("服务线程异常：{0!r}".format(exc))

    def started(self) -> bool:
        return bool(self.server is not None and self.server.started)

    def running(self) -> bool:
        return bool(self.thread is not None and self.thread.is_alive())

    def resolve_address(self) -> None:
        """处理 --port 0 时由系统分配的随机端口。"""
        if self._requested_port != 0 or self.server is None:
            return
        try:
            servers = getattr(self.server, "servers", None) or []
            for item in servers:
                sockets = getattr(item, "sockets", None) or []
                if sockets:
                    self.port = int(sockets[0].getsockname()[1])
                    self.url = url_for(self.host, self.port)
                    return
        except Exception:
            pass

    def wait_started(self, timeout: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.started():
                return True
            if not self.running():
                return False
            time.sleep(0.08)
        return False

    def shutdown(self, timeout: float = 6.0) -> None:
        if self.server is not None:
            try:
                self.server.should_exit = True
            except Exception:
                pass
        thread = self.thread
        if thread is not None and thread is not threading.current_thread():
            try:
                thread.join(timeout=timeout)
            except Exception:
                pass


def _server_error_message(runner: ServerRunner) -> str:
    if runner.error is None:
        return "本地服务未能正常启动。"
    if isinstance(runner.error, SystemExit):
        code = getattr(runner.error, "code", None)
        return "本地服务启动失败（退出代码 {0}）。端口可能已被占用，或程序缺少必要组件。".format(code)
    return "本地服务启动失败：{0}".format(runner.error)


def _run_headless(runner: ServerRunner) -> int:
    if not runner.wait_started(timeout=30.0):
        message = _server_error_message(runner)
        log(message)
        try:
            print(message, file=sys.stderr)
        except Exception:
            pass
        runner.shutdown(timeout=2.0)
        return 1

    runner.resolve_address()
    log("知页后台服务已启动：" + runner.url)
    _write_instance(runner)
    try:
        print("知页后台服务已启动：" + runner.url, flush=True)
    except Exception:
        pass
    try:
        while runner.running() and not update.exit_requested():
            assert runner.thread is not None
            runner.thread.join(timeout=0.4)
    except KeyboardInterrupt:
        log("收到中断，正在停止服务。")
        runner.shutdown()
    finally:
        runner.shutdown(timeout=2.0)
        _remove_instance(runner.token)
        log("知页后台服务已停止。")

    if runner.error is not None:
        log(_server_error_message(runner))
        return 1
    return 0


class DesktopUI:
    def __init__(self, runner: ServerRunner, no_browser: bool, tk, messagebox, root) -> None:
        self.runner = runner
        self.no_browser = no_browser
        self.tk = tk
        self.messagebox = messagebox
        self.root = root
        self.ready = False
        self.failed = False
        self.closing = False
        self.exit_code = 0
        self._browser_launched = False
        self._cleaned = False
        self._logo_image = None
        self.deadline = time.monotonic() + 30.0
        self._configure_window()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.request_close)
        self.root.after(80, self._poll)

    def _configure_window(self) -> None:
        tk = self.tk
        self.root.title(APP_NAME)
        self.root.configure(bg=COLOR_PAPER)
        self.root.resizable(False, False)
        self.root.update_idletasks()
        width = _WINDOW_WIDTH
        height = _WINDOW_HEIGHT
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.root.geometry("{0}x{1}+{2}+{3}".format(width, height, x, y))

        ico = _asset_path("zhiye.ico")
        png = _asset_path("zhiye-64.png")
        if png is not None:
            try:
                self._logo_image = tk.PhotoImage(file=str(png))
            except Exception:
                self._logo_image = None
        if ico is not None:
            try:
                self.root.iconbitmap(str(ico))
            except Exception:
                pass
        if self._logo_image is not None:
            try:
                self.root.iconphoto(True, self._logo_image)
            except Exception:
                pass

    def _build(self) -> None:
        tk = self.tk
        root = self.root

        header = tk.Frame(root, bg=COLOR_INK, height=124)
        header.pack(fill="x")
        header.pack_propagate(False)
        header_inner = tk.Frame(header, bg=COLOR_INK)
        header_inner.pack(fill="both", expand=True, padx=28, pady=22)

        if self._logo_image is not None:
            logo = tk.Label(header_inner, image=self._logo_image, bg=COLOR_INK)
        else:
            logo = tk.Label(
                header_inner,
                text="知",
                width=2,
                height=1,
                bg=COLOR_ACCENT,
                fg="#fff8eb",
                font=(UI_FONT, 30, "bold"),
            )
        logo.pack(side="left", padx=(0, 16))

        title_box = tk.Frame(header_inner, bg=COLOR_INK)
        title_box.pack(side="left", anchor="w")
        tk.Label(
            title_box,
            text=APP_NAME,
            bg=COLOR_INK,
            fg="#fff8eb",
            font=(UI_FONT, 27, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text=APP_SUBTITLE,
            bg=COLOR_INK,
            fg="#d8c8a8",
            font=(UI_FONT, 10),
        ).pack(anchor="w", pady=(2, 0))

        tk.Label(
            header_inner,
            text="v" + APP_VERSION,
            bg=COLOR_INK,
            fg="#9fb0a3",
            font=(UI_FONT, 8),
        ).pack(side="right", anchor="ne")

        body = tk.Frame(root, bg=COLOR_PAPER)
        body.pack(fill="both", expand=True, padx=28, pady=(20, 18))

        status_row = tk.Frame(body, bg=COLOR_PAPER)
        status_row.pack(fill="x")
        self.status_dot = tk.Label(
            status_row,
            text="●",
            bg=COLOR_PAPER,
            fg=COLOR_GOLD,
            font=(UI_FONT, 12),
        )
        self.status_dot.pack(side="left")
        self.status_text = tk.Label(
            status_row,
            text="正在启动本地服务…",
            bg=COLOR_PAPER,
            fg=COLOR_INK,
            font=(UI_FONT, 11, "bold"),
        )
        self.status_text.pack(side="left", padx=(7, 0))

        tk.Label(
            body,
            text="访问地址",
            bg=COLOR_PAPER,
            fg=COLOR_MUTED,
            font=(UI_FONT, 9),
        ).pack(anchor="w", pady=(16, 0))

        entry_border = tk.Frame(body, bg=COLOR_BORDER)
        entry_border.pack(fill="x", pady=(5, 0))
        self.url_var = tk.StringVar(value="")
        self.url_entry = tk.Entry(
            entry_border,
            textvariable=self.url_var,
            state="readonly",
            readonlybackground="#fffdf8",
            fg=COLOR_INK,
            bd=0,
            highlightthickness=0,
            font=(MONO_FONT, 11),
        )
        self.url_entry.pack(fill="x", ipady=9, padx=1, pady=1)

        button_row = tk.Frame(body, bg=COLOR_PAPER)
        button_row.pack(fill="x", pady=(18, 0))
        self.open_button = self._button(
            button_row,
            "打开知页",
            self.open_browser,
            bg=COLOR_ACCENT,
            fg="#fffaf2",
            hover=COLOR_ACCENT_DARK,
            font=(UI_FONT, 11, "bold"),
            padx=26,
            pady=11,
        )
        self.open_button.pack(side="left")
        self.copy_button = self._button(
            button_row,
            "复制地址",
            self.copy_url,
            bg="#efe6d6",
            fg=COLOR_INK,
            hover="#e4d7c1",
            font=(UI_FONT, 10),
            padx=14,
            pady=11,
        )
        self.copy_button.pack(side="left", padx=(10, 0))
        self.exit_button = self._button(
            button_row,
            "退出知页",
            self.request_close,
            bg=COLOR_PAPER,
            fg=COLOR_MUTED,
            hover="#eadfce",
            font=(UI_FONT, 10),
            padx=10,
            pady=9,
        )
        self.exit_button.pack(side="right")

        tk.Label(
            body,
            text="关闭这个窗口会停止本地服务；资料与批注会自动保存。",
            bg=COLOR_PAPER,
            fg=COLOR_MUTED,
            font=(UI_FONT, 9),
            justify="left",
            anchor="w",
            wraplength=600,
        ).pack(fill="x", pady=(24, 0))

        tk.Label(
            body,
            text="数据目录：" + str(data_dir()),
            bg=COLOR_PAPER,
            fg=COLOR_MUTED,
            font=(UI_FONT, 8),
            justify="left",
            anchor="w",
            wraplength=600,
        ).pack(fill="x", pady=(6, 0))

        self._set_open_enabled(False)

    def _button(self, parent, text, command, *, bg, fg, hover, font, padx, pady):
        tk = self.tk
        button = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground="#b8b0a2",
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            padx=padx,
            pady=pady,
            font=font,
        )

        def on_enter(_event):
            if str(button.cget("state")) != "disabled":
                button.configure(bg=hover)

        def on_leave(_event):
            if str(button.cget("state")) != "disabled":
                button.configure(bg=bg)

        button.bind("<Enter>", on_enter)
        button.bind("<Leave>", on_leave)
        return button

    def _set_open_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for button in (self.open_button, self.copy_button):
            try:
                button.configure(state=state)
            except Exception:
                pass

    def _poll(self) -> None:
        if self.closing or self.failed or self.ready:
            return
        if self.runner.started():
            self._on_ready()
            return
        if not self.runner.running():
            self._on_failed(_server_error_message(self.runner))
            return
        if time.monotonic() > self.deadline:
            self._on_failed("本地服务启动超时。请查看日志了解详情。")
            return
        self.root.after(120, self._poll)

    def _on_ready(self) -> None:
        self.runner.resolve_address()
        self.ready = True
        self.url_var.set(self.runner.url)
        self.status_dot.configure(fg=COLOR_GREEN)
        self.status_text.configure(text="本地服务已启动")
        self._set_open_enabled(True)
        _write_instance(self.runner)
        log("知页桌面服务已启动：" + self.runner.url)
        if not self.no_browser and not self._browser_launched:
            self._browser_launched = True
            threading.Thread(target=self._launch_browser_silently, daemon=True).start()
        self.root.after(1000, self._watch_server)

    def _launch_browser_silently(self) -> None:
        if not _open_url_in_browser(browser_url(self.runner.url)):
            log("自动打开浏览器失败，请在窗口中复制地址后手动打开。")

    def _watch_server(self) -> None:
        if self.closing or self.failed:
            return
        if update.exit_requested():
            log("收到更新请求，正在关闭知页，由更新助手继续安装。")
            self.request_close()
            return
        if self.runner.error is not None or not self.runner.running():
            self._on_failed("本地服务已意外停止。请关闭窗口后重新启动知页。")
            return
        self.root.after(1000, self._watch_server)

    def _on_failed(self, detail: str) -> None:
        if self.failed or self.closing:
            return
        self.failed = True
        self.exit_code = 1
        self.status_dot.configure(fg=COLOR_RED)
        self.status_text.configure(text="本地服务启动失败")
        self._set_open_enabled(False)
        _remove_instance(self.runner.token)
        message = "本地服务未能启动。\n\n{0}\n\n日志文件：{1}".format(detail, _log_path())
        log(message.replace("\n", " "))
        try:
            self.messagebox.showerror(APP_NAME, message, parent=self.root)
        except Exception:
            pass

    def open_browser(self) -> None:
        if not self.ready or self.closing:
            return
        if not _open_url_in_browser(browser_url(self.runner.url)):
            self.messagebox.showinfo(
                APP_NAME,
                "无法自动打开浏览器，请点击“复制地址”，再粘贴到浏览器地址栏。",
                parent=self.root,
            )

    def copy_url(self) -> None:
        if not self.ready or self.closing:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.runner.url)
            self.root.update()
        except Exception:
            return
        try:
            self.copy_button.configure(text="已复制")
            self.root.after(1600, self._reset_copy_button)
        except Exception:
            pass

    def _reset_copy_button(self) -> None:
        if self.closing:
            return
        try:
            self.copy_button.configure(text="复制地址")
        except Exception:
            pass

    def request_close(self) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        self.closing = True
        try:
            if self.ready:
                self.status_text.configure(text="正在停止本地服务…")
            self.root.update_idletasks()
        except Exception:
            pass
        try:
            self.runner.shutdown(timeout=5.0)
        except Exception:
            pass
        _remove_instance(self.runner.token)
        log("知页桌面服务已停止。")
        try:
            self.root.destroy()
        except Exception:
            pass


def _run_window(runner: ServerRunner, no_browser: bool) -> int:
    try:
        import tkinter as tk
        from tkinter import messagebox
    except Exception as exc:
        _fatal("无法加载图形界面：{0}".format(exc), headless=False)
        runner.shutdown(timeout=2.0)
        return 1

    root = None
    app = None
    try:
        root = tk.Tk()
        app = DesktopUI(runner, no_browser, tk, messagebox, root)
        root.mainloop()
    except Exception as exc:
        log("图形界面异常：{0!r}".format(exc))
        try:
            traceback.print_exc()
        except Exception:
            pass
        _fatal("知页窗口无法工作：{0}".format(exc), headless=False)
    finally:
        if app is not None:
            app.cleanup()
        else:
            runner.shutdown(timeout=2.0)
            _remove_instance(runner.token)
            if root is not None:
                try:
                    root.destroy()
                except Exception:
                    pass
    return app.exit_code if app is not None else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="知页",
        description="知页：把读过的，变成会的。启动本机服务并打开浏览器使用。",
    )
    parser.add_argument("--host", default=_default_host(), help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=_default_port(), help="监听端口（默认 8000）")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--headless", action="store_true", help="无窗口运行（用于调试或自动化）")
    parser.add_argument("--version", action="version", version="{0} {1}".format(APP_NAME, APP_VERSION))
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)

    headless = bool(args.headless) or _env_flag("ZHIYE_HEADLESS")
    no_browser = bool(args.no_browser) or headless or _env_flag("ZHIYE_NO_BROWSER")
    if not (0 <= args.port <= 65535):
        _fatal("端口必须在 0 到 65535 之间。", headless)
        return 2

    try:
        ensure_data_dirs()
    except OSError as exc:
        _fatal(
            "无法准备知页的数据目录。请检查目录权限后重试，或设置 ZHIYE_DATA_DIR 到可写目录。\n\n{0}".format(exc),
            headless,
        )
        return 1

    _prepare_temp_environment()
    _configure_output()
    log("知页启动器 v{0}，数据目录：{1}".format(APP_VERSION, data_dir()))

    existing = _find_existing_service_url()
    if existing:
        log("已有知页实例在运行：" + existing)
        if not no_browser:
            _open_url_in_browser(browser_url(existing))
        return 0

    host = args.host or DEFAULT_HOST
    port = args.port
    if port != 0 and not _port_is_free(host, port):
        if _existing_zhiye(host, port):
            url = url_for(host, port)
            log("检测到端口上已有知页实例：" + url)
            if not no_browser:
                _open_url_in_browser(browser_url(url))
            return 0
        alternate = _find_next_port(host, port + 1)
        if alternate is None:
            _fatal(
                "端口 {0} 已被占用，且后面的备用端口也不可用。请关闭占用端口的程序后重试。".format(port),
                headless,
            )
            return 1
        log("端口 {0} 已被占用，改用 {1}。".format(port, alternate))
        port = alternate

    runner = ServerRunner(host, port)
    try:
        runner.start()
    except Exception as exc:
        _fatal("无法启动本地服务：{0}".format(exc), headless)
        return 1

    if headless:
        return _run_headless(runner)
    return _run_window(runner, no_browser)
