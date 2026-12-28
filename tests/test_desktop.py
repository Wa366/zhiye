"""桌面启动器与冻结路径的测试。"""
from __future__ import annotations

import os
import sys
import tempfile

from zhiye import config, desktop


def test_frozen_data_dir_uses_localappdata(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("ZHIYE_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert desktop.data_dir() == (tmp_path / "Zhiye").resolve()


def test_frozen_data_dir_falls_back_when_localappdata_is_unwritable(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("ZHIYE_DATA_DIR", raising=False)
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(blocked))
    portable_exe = tmp_path / "portable" / "知页.exe"
    portable_exe.parent.mkdir()
    monkeypatch.setattr(sys, "executable", str(portable_exe))
    expected = (tmp_path / "portable" / "zhiye-data").resolve()
    assert config.data_dir() == expected
    assert expected.is_dir()


def test_existing_portable_data_is_preferred(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("ZHIYE_DATA_DIR", raising=False)
    local = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    portable_exe = tmp_path / "portable" / "知页.exe"
    portable_exe.parent.mkdir()
    monkeypatch.setattr(sys, "executable", str(portable_exe))
    portable_data = tmp_path / "portable" / "zhiye-data"
    portable_data.mkdir()
    (portable_data / "zhiye.db").write_text("test", encoding="utf-8")
    assert config.data_dir() == portable_data.resolve()
    assert not (local / "Zhiye").exists()


def test_data_dir_env_override_wins(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "custom"))
    assert desktop.data_dir() == (tmp_path / "custom").resolve()


def test_resource_dir_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_RESOURCE_DIR", str(tmp_path))
    assert config.resource_dir() == tmp_path.resolve()


def test_source_data_dir_defaults_to_project_data(monkeypatch):
    monkeypatch.delenv("ZHIYE_DATA_DIR", raising=False)
    if getattr(sys, "frozen", False):
        return
    assert config.data_dir() == (config.BASE_DIR / "data").resolve()


def test_url_for_wildcard_hosts():
    assert desktop.url_for("127.0.0.1", 8000) == "http://127.0.0.1:8000"
    assert desktop.url_for("0.0.0.0", 8000) == "http://127.0.0.1:8000"
    assert desktop.url_for("::", 8000) == "http://[::1]:8000"


def test_browser_url_appends_the_app_version():
    expected = "http://127.0.0.1:8000/?v=" + config.APP_VERSION
    assert desktop.browser_url("http://127.0.0.1:8000") == expected
    assert desktop.browser_url("http://127.0.0.1:8000/") == expected


def test_icon_asset_is_available():
    path = desktop._asset_path("zhiye.ico")
    assert path is not None
    assert path.is_file()


def test_process_temp_environment_uses_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "data"))
    config.ensure_data_dirs()
    target = (tmp_path / "data" / "temp").resolve()
    assert target.is_dir()
    saved_env = {key: os.environ.get(key) for key in ("TEMP", "TMP", "TMPDIR")}
    saved_tempdir = tempfile.tempdir
    try:
        desktop._prepare_temp_environment()
        assert os.environ["TEMP"] == str(target)
        assert os.environ["TMP"] == str(target)
        assert os.environ["TMPDIR"] == str(target)
        assert tempfile.gettempdir() == str(target)
    finally:
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        tempfile.tempdir = saved_tempdir
