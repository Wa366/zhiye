"""知页 Windows 更新助手：等待旧进程退出、校验更新包、静默安装并重启。"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence

APP_TITLE = "知页更新"
WAIT_TIMEOUT_SECONDS = 120.0
BUFFER_SIZE = 1024 * 1024


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(BUFFER_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _log(path: str | Path | None, message: str) -> None:
    if not path:
        return
    try:
        log_path = Path(path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        line = time.strftime("%Y-%m-%d %H:%M:%S") + " " + message + "\n"
        with log_path.open("a", encoding="utf-8", errors="replace") as handle:
            handle.write(line)
    except OSError:
        pass


def _message_box(message: str) -> None:
    if os.name != "nt":
        try:
            print(message, file=sys.stderr)
        except Exception:
            pass
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW(None, message, APP_TITLE, 0x10)
    except Exception:
        pass


def _wait_for_process_exit(pid: int, timeout: float = WAIT_TIMEOUT_SECONDS) -> bool:
    if pid <= 0:
        return True
    if os.name != "nt":
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                return True
            time.sleep(0.2)
        return False

    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    synchronize = 0x00100000
    handle = kernel32.OpenProcess(synchronize, False, int(pid))
    if not handle:
        error = ctypes.get_last_error()
        if error in (87, 1168):
            return True
        return False
    try:
        result = kernel32.WaitForSingleObject(handle, int(max(0.0, timeout) * 1000))
        return result == 0
    finally:
        kernel32.CloseHandle(handle)


def _run_installer(installer: Path) -> tuple[bool, int | None, int]:
    if os.name != "nt":
        return False, None, 0

    from ctypes import wintypes

    class ShellExecuteInfoW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfoW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    info = ShellExecuteInfoW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = str(installer)
    info.lpParameters = "/S"
    info.lpDirectory = str(installer.parent)
    info.nShow = 0  # SW_HIDE
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        return False, None, int(ctypes.get_last_error())
    handle = info.hProcess
    if not handle:
        return False, None, 0
    try:
        kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        code = wintypes.DWORD()
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True, int(code.value), 0
        return True, None, 0
    finally:
        kernel32.CloseHandle(handle)


def _restart_app(app: Path, log_path: str | Path | None) -> bool:
    if not app.is_file():
        _log(log_path, "找不到知页程序：" + str(app))
        return False
    try:
        flags = 0
        if os.name == "nt":
            flags = int(getattr(subprocess, "DETACHED_PROCESS", 0)) | int(
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
        subprocess.Popen([str(app)], cwd=str(app.parent), close_fds=True, creationflags=flags)
        _log(log_path, "已重新启动知页。")
        return True
    except OSError as exc:
        _log(log_path, "启动知页失败：" + str(exc))
        return False


def run_update(args: argparse.Namespace) -> int:
    log_path = args.log
    installer = Path(args.installer)
    app = Path(args.app)
    expected = str(args.sha256 or "").strip().lower()
    _log(
        log_path,
        "更新助手启动：目标版本 {0}，旧进程 {1}。".format(args.version or "未知", args.pid),
    )

    actual = ""
    if installer.is_file():
        try:
            actual = sha256_file(installer)
        except OSError as exc:
            _log(log_path, "读取更新包失败：" + str(exc))
    hash_ok = bool(actual) and actual == expected

    if not hash_ok:
        _log(log_path, "更新包 SHA-256 校验失败，已取消更新。")
        exited = _wait_for_process_exit(int(args.pid))
        _message_box("更新包校验失败，已取消本次更新。请重新下载后再试。")
        if exited:
            _restart_app(app, log_path)
        return 1

    _log(log_path, "等待旧进程退出。")
    if not _wait_for_process_exit(int(args.pid)):
        _log(log_path, "等待旧进程退出超时。")
        _message_box("知页没有及时退出，更新已取消。请关闭知页后重新点击更新。")
        return 1

    _log(log_path, "启动静默安装程序：" + str(installer))
    ok, code, error = _run_installer(installer)
    if not ok:
        if error == 1223:
            message = "更新已取消：需要管理员权限才能安装。"
        else:
            message = "无法启动更新安装程序（错误代码 {0}）。".format(error)
        _log(log_path, message)
        _message_box(message + "\n\n知页将以当前版本重新启动。")
        _restart_app(app, log_path)
        return 1

    if code not in (0, None):
        _log(log_path, "安装程序退出代码：" + str(code))
        _message_box(
            "更新安装没有完成（代码 {0}）。知页将以当前版本重新启动。".format(code)
        )
        _restart_app(app, log_path)
        return 1

    _log(log_path, "更新安装完成。")
    try:
        installer.unlink()
    except OSError:
        pass
    if not _restart_app(app, log_path):
        _message_box("更新已安装，但自动启动知页失败，请手动打开知页。")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="知页更新助手")
    parser.add_argument("--pid", type=int, required=True, help="旧知页进程号")
    parser.add_argument("--installer", required=True, help="已校验的安装包路径")
    parser.add_argument("--sha256", required=True, help="安装包 SHA-256")
    parser.add_argument("--app", required=True, help="知页程序路径")
    parser.add_argument("--log", required=True, help="更新日志路径")
    parser.add_argument("--version", default="", help="目标版本")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run_update(args)


if __name__ == "__main__":
    raise SystemExit(main())
