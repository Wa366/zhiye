"""检查 GitHub Release 更新，并在支持的平台上下载、校验和安装更新。

更新检查、下载与安装都由本机后端发起，前端只负责展示状态。
Windows 安装版通过独立的更新助手在知页退出后运行 NSIS 安装包；
Android 由后端下载 APK，前端调用原生桥接交给系统安装界面确认。
"""
from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from . import config

RELEASE_API_URL = "https://api.github.com/repos/Wa366/zhiye-download/releases/latest"
DOWNLOAD_PAGE_URL = "https://wa366.github.io/zhiye-download/"
RELEASE_PAGE_URL = "https://github.com/Wa366/zhiye-download/releases/latest"
RELEASE_ASSET_NAMES = {
    "windows": "zhiye-windows-setup.exe",
    "android": "zhiye-android.apk",
}
UPDATE_CACHE_SECONDS = 300
DOWNLOAD_CHUNK_SIZE = 256 * 1024
CHECK_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
DOWNLOAD_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
EXIT_DELAY_SECONDS = 0.5
HELPER_NAME = "zhiye-updater.exe"
ALLOWED_ASSET_HOSTS = {
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "release-assets.githubusercontent.com",
}
LOCAL_ASSET_HOSTS = {"127.0.0.1", "localhost", "::1"}


class UpdateError(ValueError):
    """更新失败时向调用方说明原因。"""


_lock = threading.RLock()
_work_lock = threading.Lock()
_exit_event = threading.Event()
_exit_timer: threading.Timer | None = None
_state: dict[str, Any] = {}
_last_checked = 0.0


def current_platform() -> str:
    """返回当前更新平台：windows、android 或 other。

    Android 入口在导入知页前设置 ZHIYE_PLATFORM=android，避免依赖 sys.platform
    在 Chaquopy 下的具体取值。
    """
    override = str(os.environ.get("ZHIYE_PLATFORM") or "").strip().lower()
    if override in ("windows", "android", "other"):
        return override
    if os.name == "nt":
        return "windows"
    return "other"


def _windows_install_dir() -> Path | None:
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Zhiye") as key:
            install_dir, _kind = winreg.QueryValueEx(key, "InstallDir")
    except OSError:
        return None
    text = str(install_dir or "").strip()
    if not text:
        return None
    try:
        return Path(text).expanduser().resolve()
    except OSError:
        return None


def _windows_installed() -> bool:
    if current_platform() != "windows" or not getattr(sys, "frozen", False):
        return False
    install_dir = _windows_install_dir()
    if install_dir is None:
        return False
    try:
        executable = Path(sys.executable).resolve()
    except OSError:
        return False
    return os.path.normcase(str(executable.parent)) == os.path.normcase(str(install_dir))


def _platform_mode(platform: str) -> tuple[str, bool]:
    if platform == "android":
        return "apk", True
    if platform == "windows":
        if _windows_installed():
            return "nsis", True
        return "manual", False
    return "manual", False


def _install_hint(platform: str, mode: str) -> str:
    if mode == "apk":
        return "下载完成后会打开系统安装界面；首次更新需要允许知页安装未知应用。"
    if mode == "nsis":
        return "更新会退出知页，由 Windows 安装程序完成替换后自动重新启动。"
    if platform == "windows":
        return "当前为免安装或开发环境，无法一键安装；请前往官方下载网站下载新版安装包。"
    return "当前环境不支持一键更新，请前往官方下载网站下载。"


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_version(text: Any) -> tuple[int, int, int, int] | None:
    """解析 v1.2.3 形式版本号；无法解析时返回 None。"""
    match = re.fullmatch(r"[vV]?(\d+(?:\.\d+){0,3})", str(text or "").strip())
    if not match:
        return None
    parts = [int(item) for item in match.group(1).split(".")]
    parts.extend([0] * (4 - len(parts)))
    return tuple(parts[:4])


def _base_state() -> dict[str, Any]:
    platform = current_platform()
    mode, can_install = _platform_mode(platform)
    return {
        "current": config.APP_VERSION,
        "latest": None,
        "latest_tag": "",
        "has_update": False,
        "state": "idle",
        "message": "尚未检查更新。",
        "error": None,
        "platform": platform,
        "install_mode": mode,
        "can_install": can_install,
        "install_hint": _install_hint(platform, mode),
        "release_url": RELEASE_PAGE_URL,
        "release_name": "",
        "release_notes": "",
        "published_at": "",
        "download_page": DOWNLOAD_PAGE_URL,
        "checked_at": "",
        "asset": None,
        "progress": {"downloaded": 0, "total": 0, "percent": 0},
        "downloaded_path": "",
        "downloaded_version": None,
        "install_path": "",
        "action": "",
        "restarting": False,
    }


def reset_state() -> None:
    """重置更新状态（测试和重新加载状态时使用）。"""
    global _state, _last_checked, _exit_timer
    with _work_lock:
        with _lock:
            _state = _base_state()
            _last_checked = 0.0
            _cancel_exit()
            _exit_event.clear()


def _cancel_exit() -> None:
    global _exit_timer
    if _exit_timer is not None:
        try:
            _exit_timer.cancel()
        except Exception:
            pass
        _exit_timer = None


def _start_exit_timer() -> None:
    global _exit_timer
    _cancel_exit()

    def trigger() -> None:
        _exit_event.set()

    timer = threading.Timer(EXIT_DELAY_SECONDS, trigger)
    timer.daemon = True
    _exit_timer = timer
    timer.start()


def exit_requested() -> bool:
    """桌面启动器检查后应优雅退出，让更新助手继续安装。"""
    return _exit_event.is_set()


def status() -> dict[str, Any]:
    with _lock:
        return copy.deepcopy(_state)


def _friendly_http_error(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "连接 GitHub 超时，请检查网络后重试。"
    return "无法连接 GitHub 检查更新，请检查网络后重试。"


def _ssl_context() -> ssl.SSLContext:
    """创建更新请求使用的 TLS 校验上下文。

    系统信任库可能包含本机代理或企业网络使用的根证书，因此先使用
    ssl.create_default_context()，再合并 certifi 的公共根证书，兼容
    Windows 系统和 Android/Chaquopy 环境。
    """
    context = ssl.create_default_context()
    try:
        import certifi
    except Exception:
        certifi = None
    if certifi is not None:
        try:
            context.load_verify_locations(cafile=certifi.where())
        except (OSError, ssl.SSLError):
            pass
    return context


def _fetch_latest_release() -> dict[str, Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Zhiye/" + str(config.APP_VERSION),
    }
    try:
        with httpx.Client(
            timeout=CHECK_TIMEOUT,
            follow_redirects=True,
            headers=headers,
            verify=_ssl_context(),
        ) as client:
            response = client.get(RELEASE_API_URL)
    except httpx.HTTPError as exc:
        raise UpdateError(_friendly_http_error(exc)) from exc
    status_code = int(response.status_code)
    if status_code == 404:
        raise UpdateError("GitHub 上还没有可用的发布版本。")
    if status_code in (403, 429):
        if response.headers.get("x-ratelimit-remaining") == "0":
            raise UpdateError("GitHub 更新检查请求过于频繁，请稍后再试，或前往官方下载网站下载。")
        raise UpdateError("GitHub 暂时拒绝检查更新（HTTP {0}），请稍后再试。".format(status_code))
    if status_code != 200:
        raise UpdateError("检查更新失败（GitHub 返回 {0}）。".format(status_code))
    try:
        data = response.json()
    except ValueError as exc:
        raise UpdateError("GitHub 返回的更新信息格式不正确。") from exc
    if not isinstance(data, dict):
        raise UpdateError("GitHub 返回的更新信息格式不正确。")
    return data


def _select_asset(release: dict[str, Any], platform: str) -> dict[str, Any] | None:
    name = RELEASE_ASSET_NAMES.get(platform)
    if not name:
        return None
    assets = release.get("assets")
    if not isinstance(assets, list):
        return None
    for item in assets:
        if not isinstance(item, dict):
            continue
        if str(item.get("name") or "") != name:
            continue
        url = str(item.get("browser_download_url") or "")
        digest = str(item.get("digest") or "").strip().lower()
        sha256 = ""
        if digest.startswith("sha256:"):
            candidate = digest.split(":", 1)[1].strip()
            if re.fullmatch(r"[0-9a-f]{64}", candidate):
                sha256 = candidate
        return {
            "name": name,
            "size": _as_int(item.get("size")),
            "sha256": sha256,
            "url": url,
        }
    return None


def _state_from_release(release: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    raw_tag = str(release.get("tag_name") or "").strip()
    latest_version = parse_version(raw_tag)
    if latest_version is None:
        raise UpdateError("无法识别最新版本号：" + (raw_tag or "（空）"))
    current_version = parse_version(config.APP_VERSION)
    if current_version is None:
        raise UpdateError("无法识别当前版本号：" + str(config.APP_VERSION))
    latest = raw_tag.lstrip("vV")
    has_update = latest_version > current_version
    base = _base_state()
    asset = _select_asset(release, base["platform"])
    asset_ready = bool(
        asset
        and asset.get("url")
        and _as_int(asset.get("size")) > 0
        and asset.get("sha256")
    )
    can_install = bool(base["can_install"] and asset_ready)
    hint = base["install_hint"]
    if has_update and not asset_ready:
        hint = "这次发布没有提供适合当前平台且可校验的更新包，请前往官方下载网站手动下载。"

    release_url = str(release.get("html_url") or "").strip()
    if not release_url.startswith(("http://", "https://")):
        release_url = RELEASE_PAGE_URL
    notes = str(release.get("body") or "")
    if len(notes) > 2000:
        notes = notes[:2000] + "…"

    result = base
    result.update(
        {
            "latest": latest,
            "latest_tag": raw_tag,
            "has_update": has_update,
            "release_url": release_url,
            "release_name": str(release.get("name") or raw_tag),
            "release_notes": notes,
            "published_at": str(release.get("published_at") or ""),
            "checked_at": _now_iso(),
            "asset": asset if has_update else None,
            "can_install": can_install if has_update else bool(base["can_install"]),
            "install_hint": hint if has_update else base["install_hint"],
            "error": None,
        }
    )
    if not has_update:
        result.update(state="up_to_date", message="当前已是最新版本。")
        return result

    downloaded_version = previous.get("downloaded_version")
    downloaded_path = str(previous.get("downloaded_path") or "")
    if (
        previous.get("state") == "ready"
        and downloaded_version == latest
        and asset_ready
        and downloaded_path
        and Path(downloaded_path).is_file()
    ):
        result.update(
            state="ready",
            downloaded_path=downloaded_path,
            downloaded_version=latest,
            progress={"downloaded": asset["size"], "total": asset["size"], "percent": 100},
            message="新版本已下载并通过校验，可以安装。",
        )
    else:
        result.update(state="available", message="发现新版本 " + latest + "。")
    return result


def check_update(force: bool = False) -> dict[str, Any]:
    """检查 GitHub 最新发布；失败时返回带 error 的状态而不抛异常。"""
    global _state, _last_checked
    with _work_lock:
        with _lock:
            if _state.get("state") in ("downloading", "installing"):
                return copy.deepcopy(_state)
            if (
                not force
                and _last_checked > 0
                and time.monotonic() - _last_checked < UPDATE_CACHE_SECONDS
            ):
                return copy.deepcopy(_state)
            previous = copy.deepcopy(_state)
            _state = dict(_state)
            _state.update(state="checking", error=None, message="正在检查更新…")
        try:
            release = _fetch_latest_release()
            new_state = _state_from_release(release, previous)
        except UpdateError as exc:
            message = str(exc)
            with _lock:
                _state.update(
                    state="error",
                    error=message,
                    message=message,
                    checked_at=_now_iso(),
                )
            _last_checked = 0.0
            return copy.deepcopy(_state)
        with _lock:
            _state = new_state
        _last_checked = time.monotonic()
        return copy.deepcopy(_state)


def _asset_url_is_safe(url: str) -> bool:
    try:
        parsed = urlparse(str(url))
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https":
        if host in ALLOWED_ASSET_HOSTS or host.endswith(".githubusercontent.com"):
            return True
        return False
    if parsed.scheme == "http" and host in LOCAL_ASSET_HOSTS:
        return True
    return False


def _update_dir() -> Path:
    return config.data_dir() / "updates"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _fail_download(message: str) -> None:
    with _lock:
        _state.update(
            state="error",
            error=message,
            message=message,
            downloaded_path="",
            downloaded_version=None,
            progress={"downloaded": 0, "total": 0, "percent": 0},
        )


def _download_worker(asset: dict[str, Any], target: Path) -> None:
    part = target.with_name(target.name + ".part")
    url = str(asset.get("url") or "")
    expected_sha = str(asset.get("sha256") or "").lower()
    expected_size = _as_int(asset.get("size"))
    try:
        try:
            part.unlink()
        except OSError:
            pass
        total = expected_size
        downloaded = 0
        last_report = 0.0
        digest = hashlib.sha256()
        headers = {
            "Accept": "application/octet-stream",
            "User-Agent": "Zhiye/" + str(config.APP_VERSION),
        }
        with httpx.Client(
            timeout=DOWNLOAD_TIMEOUT,
            follow_redirects=True,
            headers=headers,
            verify=_ssl_context(),
        ) as client:
            with client.stream("GET", url) as response:
                if int(response.status_code) != 200:
                    raise UpdateError("更新包下载失败（HTTP {0}）。".format(response.status_code))
                content_length = _as_int(response.headers.get("content-length"))
                if total <= 0:
                    total = content_length
                with _lock:
                    _state["progress"] = {"downloaded": 0, "total": total, "percent": 0}
                with part.open("wb") as handle:
                    for chunk in response.iter_bytes(DOWNLOAD_CHUNK_SIZE):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        digest.update(chunk)
                        downloaded += len(chunk)
                        now = time.monotonic()
                        if now - last_report >= 0.08 or downloaded == total:
                            last_report = now
                            percent = int(downloaded * 100 / total) if total > 0 else 0
                            if percent > 100:
                                percent = 100
                            with _lock:
                                if _state.get("state") == "downloading":
                                    _state["progress"] = {
                                        "downloaded": downloaded,
                                        "total": total,
                                        "percent": percent,
                                    }
                    handle.flush()
                    try:
                        os.fsync(handle.fileno())
                    except OSError:
                        pass
        if total > 0 and downloaded != total:
            raise UpdateError("更新包大小不一致，下载可能没有完成，请重试。")
        actual_sha = digest.hexdigest().lower()
        if not expected_sha or actual_sha != expected_sha:
            raise UpdateError("更新包校验失败（SHA-256 不一致），已取消更新。")
        os.replace(part, target)
        with _lock:
            if _state.get("state") == "downloading":
                _state.update(
                    state="ready",
                    error=None,
                    message="新版本已下载并通过校验，可以安装。",
                    downloaded_path=str(target),
                    downloaded_version=_state.get("latest"),
                    progress={"downloaded": downloaded, "total": total, "percent": 100},
                )
    except UpdateError as exc:
        _fail_download(str(exc))
    except httpx.TimeoutException:
        _fail_download("下载更新包超时，请检查网络后重试。")
    except httpx.HTTPError:
        _fail_download("下载更新包失败，请检查网络后重试。")
    except OSError as exc:
        _fail_download("无法保存更新包：{0}".format(exc))
    except Exception as exc:
        _fail_download("下载更新包时发生错误：{0}".format(exc))
    finally:
        try:
            part.unlink()
        except OSError:
            pass


def start_download() -> dict[str, Any]:
    """重新确认最新发布，然后启动后台下载。"""
    with _lock:
        if _state.get("state") in ("downloading", "installing"):
            return copy.deepcopy(_state)
        if (
            _state.get("state") == "ready"
            and _state.get("downloaded_path")
            and Path(str(_state.get("downloaded_path"))).is_file()
        ):
            return copy.deepcopy(_state)

    check_update(force=True)

    with _work_lock:
        with _lock:
            if _state.get("state") in ("downloading", "installing"):
                return copy.deepcopy(_state)
            if _state.get("state") == "error":
                raise UpdateError(_state.get("error") or "检查更新失败，请稍后重试。")
            if _state.get("state") == "ready" and _state.get("downloaded_path") and Path(str(_state.get("downloaded_path"))).is_file():
                return copy.deepcopy(_state)
            if not _state.get("has_update"):
                raise UpdateError("当前已经是最新版本。")
            if not _state.get("can_install"):
                raise UpdateError(_state.get("install_hint") or "当前环境不支持一键更新，请前往官方下载网站。")
            asset = _state.get("asset") or {}
            if not isinstance(asset, dict) or not asset.get("url"):
                raise UpdateError("没有找到适合当前平台的更新包，请前往官方下载网站下载。")
            if not _asset_url_is_safe(str(asset.get("url"))):
                raise UpdateError("更新包下载地址不安全，已取消。")
            name = str(asset.get("name") or "")
            if not name or Path(name).name != name:
                raise UpdateError("更新包文件名不安全，已取消。")
            target = _update_dir() / name
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise UpdateError("无法创建更新目录：{0}".format(exc)) from exc
            sha256 = str(asset.get("sha256") or "").lower()
            expected_size = _as_int(asset.get("size"))
            if target.is_file():
                try:
                    matches = (
                        (not expected_size or target.stat().st_size == expected_size)
                        and _sha256_file(target) == sha256
                    )
                except OSError:
                    matches = False
                if matches:
                    _state.update(
                        state="ready",
                        error=None,
                        message="新版本已下载并通过校验，可以安装。",
                        downloaded_path=str(target),
                        downloaded_version=_state.get("latest"),
                        progress={"downloaded": expected_size, "total": expected_size, "percent": 100},
                    )
                    return copy.deepcopy(_state)
            _state.update(
                state="downloading",
                error=None,
                message="正在下载更新包…",
                downloaded_path="",
                downloaded_version=_state.get("latest"),
                install_path="",
                action="",
                restarting=False,
                progress={"downloaded": 0, "total": expected_size, "percent": 0},
            )
            thread = threading.Thread(
                target=_download_worker,
                args=(dict(asset), target),
                name="zhiye-update-download",
                daemon=True,
            )
            try:
                thread.start()
            except Exception as exc:
                _state.update(
                    state="error",
                    error="无法启动更新下载：{0}".format(exc),
                    message="无法启动更新下载：{0}".format(exc),
                )
                raise UpdateError("无法启动更新下载：{0}".format(exc)) from exc
            return copy.deepcopy(_state)


def _fail_install(message: str) -> None:
    with _lock:
        _state.update(
            state="error",
            error=message,
            message=message,
            downloaded_path="",
            downloaded_version=None,
            action="",
            restarting=False,
        )


def install_update() -> dict[str, Any]:
    """安装已经下载并通过校验的更新。"""
    global _exit_timer
    with _work_lock:
        with _lock:
            snapshot = copy.deepcopy(_state)
        if snapshot.get("state") == "downloading":
            raise UpdateError("更新包还在下载，请稍候。")
        if snapshot.get("state") == "installing":
            return snapshot
        if snapshot.get("state") != "ready":
            if not snapshot.get("has_update"):
                raise UpdateError("当前已经是最新版本。")
            raise UpdateError("更新包尚未准备好，请先下载更新。")
        asset = snapshot.get("asset") or {}
        path = Path(str(snapshot.get("downloaded_path") or ""))
        sha256 = str(asset.get("sha256") or "").lower()
        if not path.is_file():
            _fail_install("更新包文件不存在，请重新下载。")
            raise UpdateError("更新包文件不存在，请重新下载。")
        try:
            actual_sha = _sha256_file(path)
        except OSError as exc:
            _fail_install("无法读取更新包：{0}".format(exc))
            raise UpdateError("无法读取更新包：{0}".format(exc)) from exc
        if not sha256 or actual_sha != sha256:
            try:
                path.unlink()
            except OSError:
                pass
            _fail_install("更新包校验失败，请重新下载。")
            raise UpdateError("更新包校验失败，请重新下载。")

        mode = str(snapshot.get("install_mode") or "")
        if mode == "nsis":
            helper = config.resource_dir() / HELPER_NAME
            if not helper.is_file():
                raise UpdateError("更新助手缺失，请前往官方下载网站下载新版安装包。")
            helper_copy = path.parent / "zhiye-updater-{0}.exe".format(os.getpid())
            try:
                shutil.copy2(helper, helper_copy)
            except OSError as exc:
                raise UpdateError("无法准备更新助手：{0}".format(exc)) from exc
            app_exe = Path(sys.executable).resolve()
            log_path = path.parent / "updater.log"
            args = [
                str(helper_copy),
                "--pid",
                str(os.getpid()),
                "--installer",
                str(path.resolve()),
                "--sha256",
                sha256,
                "--app",
                str(app_exe),
                "--log",
                str(log_path),
                "--version",
                str(snapshot.get("latest") or ""),
            ]
            creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
            try:
                subprocess.Popen(
                    args,
                    cwd=str(path.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    creationflags=creationflags,
                )
            except OSError as exc:
                raise UpdateError("无法启动更新助手：{0}".format(exc)) from exc
            with _lock:
                _state.update(
                    state="installing",
                    error=None,
                    message="正在退出知页并安装更新，安装完成后会自动重新启动。",
                    install_path=str(path),
                    action="windows",
                    restarting=True,
                )
            _start_exit_timer()
            return copy.deepcopy(_state)

        if mode == "apk":
            with _lock:
                _state.update(
                    error=None,
                    message="已准备安装更新，请在系统界面确认。",
                    install_path=str(path),
                    action="",
                    restarting=False,
                )
                result = copy.deepcopy(_state)
            result["action"] = "android"
            result["install_path"] = str(path)
            return result

        raise UpdateError(
            snapshot.get("install_hint") or "当前环境不支持一键更新，请前往官方下载网站。"
        )


_state = _base_state()
