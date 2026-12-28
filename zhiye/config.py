"""应用级配置与路径。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

APP_NAME = "知页"
APP_SUBTITLE = "把读过的，变成会的"
APP_VERSION = "1.1.1"

_PACKAGE_DIR = Path(__file__).resolve().parent
BASE_DIR = _PACKAGE_DIR.parent


def resource_dir() -> Path:
    """静态资源根目录；源码/PyInstaller 用项目根，Android 通过 ZHIYE_RESOURCE_DIR 指到私有目录。"""
    override = os.environ.get("ZHIYE_RESOURCE_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return Path(getattr(sys, "_MEIPASS", BASE_DIR))


# 源码运行时是项目根目录；PyInstaller 冻结运行时是临时解包目录。
RESOURCE_DIR = resource_dir()
MAX_UPLOAD_BYTES = 80 * 1024 * 1024
ALLOWED_COLORS = ("red", "amber", "green", "blue")
QUESTION_TYPES = ("fill_blank", "single_choice", "true_false")

DEFAULT_SETTINGS = {
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "",
    "chat_model": "deepseek-chat",
    "translate_model": "",
    "temperature": 0.7,
    "timeout": 60,
}

PROVIDER_PRESETS = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "chat_model": "deepseek-chat",
        "hint": "中文理解好，价格低，适合出题与阅读辅助。",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "chat_model": "gpt-4o-mini",
        "hint": "兼容 OpenAI 官方接口，需要可用的网络环境。",
    },
    "moonshot": {
        "label": "Moonshot · Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "chat_model": "moonshot-v1-8k",
        "hint": "月之暗面 Kimi 的 OpenAI 兼容接口。",
    },
    "siliconflow": {
        "label": "硅基流动",
        "base_url": "https://api.siliconflow.cn/v1",
        "chat_model": "Qwen/Qwen2.5-7B-Instruct",
        "hint": "聚合多种开源模型，模型名以控制台为准。",
    },
    "custom": {
        "label": "自定义 / 其他兼容服务",
        "base_url": "",
        "chat_model": "",
        "hint": "任何兼容 /chat/completions 的服务都可以接入。",
    },
}


def _default_data_dir() -> Path:
    """源码运行使用项目 data；安装版使用用户目录，避免写入 Program Files。"""
    if getattr(sys, "frozen", False):
        local = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "Zhiye"
    return BASE_DIR / "data"


_DATA_DIR_CACHE: dict[tuple[str, ...], Path] = {}


def _writable_data_dir(path: Path) -> bool:
    """创建目录并用临时文件确认真的可写（Windows 上 os.access 不可靠）。"""
    probe_name = None
    try:
        path.mkdir(parents=True, exist_ok=True)
        fd, probe_name = tempfile.mkstemp(prefix=".zhiye-write-", dir=str(path))
        os.close(fd)
        return True
    except OSError:
        return False
    finally:
        if probe_name:
            try:
                os.unlink(probe_name)
            except OSError:
                pass


def _frozen_data_dir_candidates() -> tuple[Path, ...]:
    """冻结程序的数据目录候选：用户目录、exe 旁的 zhiye-data、当前目录的 zhiye-data。"""
    raw = [_default_data_dir()]
    executable = getattr(sys, "executable", "")
    if executable:
        raw.append(Path(executable).parent / "zhiye-data")
    try:
        raw.append(Path.cwd() / "zhiye-data")
    except OSError:
        pass
    result: list[Path] = []
    seen: set[str] = set()
    for item in raw:
        candidate = Path(os.path.abspath(os.path.expanduser(str(item))))
        key = os.path.normcase(str(candidate))
        if key not in seen:
            seen.add(key)
            result.append(candidate)
    return tuple(result)


def _resolve_frozen_data_dir() -> Path:
    candidates = _frozen_data_dir_candidates()
    key = tuple(os.path.normcase(str(candidate)) for candidate in candidates)
    cached = _DATA_DIR_CACHE.get(key)
    if cached is not None:
        return cached
    chosen: Path | None = None
    # 已有数据优先，避免程序在不同启动方式下悄悄换了数据库。
    for candidate in candidates:
        if (candidate / "zhiye.db").is_file() and _writable_data_dir(candidate):
            chosen = candidate
            break
    if chosen is None:
        for candidate in candidates:
            if _writable_data_dir(candidate):
                chosen = candidate
                break
    if chosen is None:
        chosen = candidates[0]
    _DATA_DIR_CACHE[key] = chosen
    return chosen


def data_dir() -> Path:
    """数据目录，可通过 ZHIYE_DATA_DIR 覆盖（测试与便携使用）。"""
    override = os.environ.get("ZHIYE_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return _resolve_frozen_data_dir().expanduser().resolve()
    return _default_data_dir().expanduser().resolve()


def db_path() -> Path:
    return data_dir() / "zhiye.db"


def library_dir() -> Path:
    return data_dir() / "library"


def export_dir() -> Path:
    return data_dir() / "exports"


def logs_dir() -> Path:
    return data_dir() / "logs"


def temp_dir() -> Path:
    return data_dir() / "temp"


def ensure_data_dirs() -> None:
    for path in (data_dir(), library_dir(), export_dir(), logs_dir(), temp_dir()):
        path.mkdir(parents=True, exist_ok=True)


def env_ai_overrides() -> dict:
    """可选的环境变量覆盖，方便高级用户不把 Key 落盘。"""
    mapping = {
        "api_key": "ZHIYE_API_KEY",
        "base_url": "ZHIYE_BASE_URL",
        "chat_model": "ZHIYE_CHAT_MODEL",
        "translate_model": "ZHIYE_TRANSLATE_MODEL",
    }
    return {key: os.environ[env] for key, env in mapping.items() if os.environ.get(env)}
