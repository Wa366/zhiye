"""Tests for update checks, downloads, installation handoff and helper utilities."""
from __future__ import annotations

import hashlib
import os
import ssl
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from zhiye import config, update, updater_helper

NEW_VERSION = "9.9.9"


@pytest.fixture(autouse=True)
def reset_update_state():
    update.reset_state()
    yield
    update.reset_state()


class _AssetHandler(BaseHTTPRequestHandler):
    payload = b""
    status = 200

    def do_GET(self):
        body = self.payload
        self.send_response(self.status)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


@contextmanager
def _asset_server(payload: bytes, status: int = 200):
    handler = type("AssetHandler", (_AssetHandler,), {"payload": payload, "status": status})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:{0}/zhiye-update".format(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _release(version=NEW_VERSION, *, asset_name="zhiye-android.apk", data=b"update", url=None, digest=None, size=None, name=None):
    if digest is None:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
    asset = {
        "name": asset_name,
        "size": len(data) if size is None else size,
        "digest": digest,
        "browser_download_url": url or ("https://github.com/Wa366/zhiye-download/releases/download/v{0}/{1}".format(version, asset_name)),
    }
    return {
        "tag_name": "v" + version,
        "name": "知页 " + version,
        "html_url": "https://github.com/Wa366/zhiye-download/releases/tag/v" + version,
        "body": "更新说明",
        "published_at": "2026-12-28T00:00:00Z",
        "assets": [asset],
    }


def _wait_for_download(timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        info = update.status()
        if info.get("state") in ("ready", "error", "available", "up_to_date"):
            return info
        time.sleep(0.02)
    raise AssertionError("下载状态没有在限定时间内结束：" + repr(update.status()))


def test_parse_version_accepts_one_to_four_parts():
    assert update.parse_version("1.2.1") == (1, 2, 1, 0)
    assert update.parse_version("v1.2") == (1, 2, 0, 0)
    assert update.parse_version("V1.2.3.4") == (1, 2, 3, 4)
    assert update.parse_version(" 2 ") == (2, 0, 0, 0)
    assert update.parse_version("1.2.3-beta") is None
    assert update.parse_version("1.2.3.4.5") is None
    assert update.parse_version("") is None
    assert update.parse_version(None) is None
    assert update.parse_version(config.APP_VERSION) is not None


def test_select_asset_requires_matching_name_and_valid_sha256_digest():
    digest = hashlib.sha256(b"update").hexdigest()
    release = _release(digest="sha256:" + digest.upper())
    asset = update._select_asset(release, "android")
    assert asset == {
        "name": "zhiye-android.apk",
        "size": 6,
        "sha256": digest,
        "url": release["assets"][0]["browser_download_url"],
    }
    assert update._select_asset(release, "windows") is None
    assert update._select_asset(release, "other") is None
    assert update._select_asset(_release(digest="sha512:" + "0" * 128), "android")["sha256"] == ""
    assert update._select_asset(_release(digest="sha256:abc"), "android")["sha256"] == ""
    assert update._select_asset(_release(size="not-a-size"), "android")["size"] == 0
    assert update._select_asset({"tag_name": "v9.9.9", "assets": "bad"}, "android") is None


def test_asset_url_whitelist_and_loopback_only():
    assert update._asset_url_is_safe("https://github.com/a/b")
    assert update._asset_url_is_safe("https://release-assets.githubusercontent.com/a")
    assert update._asset_url_is_safe("https://objects.githubusercontent.com/a")
    assert update._asset_url_is_safe("https://example.githubusercontent.com/a")
    assert update._asset_url_is_safe("http://127.0.0.1:8080/a")
    assert not update._asset_url_is_safe("https://evil.example/a")
    assert not update._asset_url_is_safe("http://github.com/a")
    assert not update._asset_url_is_safe("ftp://github.com/a")


def test_update_clients_use_system_ssl_context(monkeypatch, tmp_path):
    contexts = []
    real_client = update.httpx.Client

    class FakeResponse:
        status_code = 200
        headers = {}

        def json(self):
            return _release()

    class FakeClient:
        def __init__(self, **kwargs):
            contexts.append(kwargs.get("verify"))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return FakeResponse()

    monkeypatch.setattr(update.httpx, "Client", FakeClient)
    assert update._fetch_latest_release()["tag_name"] == "v" + NEW_VERSION
    assert isinstance(contexts[-1], ssl.SSLContext)

    def recording_client(*args, **kwargs):
        contexts.append(kwargs.get("verify"))
        return real_client(*args, **kwargs)

    monkeypatch.setattr(update.httpx, "Client", recording_client)
    update.reset_state()
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    payload = b"ssl download payload"
    with _asset_server(payload) as url:
        monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release(data=payload, url=url))
        update.start_download()
        ready = _wait_for_download()
    assert ready["state"] == "ready", ready.get("error")
    assert isinstance(contexts[-1], ssl.SSLContext)


def test_check_update_finds_android_update_and_caches(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    calls = []

    def fake_fetch():
        calls.append(1)
        return _release()

    monkeypatch.setattr(update, "_fetch_latest_release", fake_fetch)
    first = update.check_update()
    assert first["state"] == "available"
    assert first["has_update"] is True
    assert first["latest"] == NEW_VERSION
    assert first["platform"] == "android"
    assert first["install_mode"] == "apk"
    assert first["can_install"] is True
    assert first["asset"]["name"] == "zhiye-android.apk"
    assert len(calls) == 1

    cached = update.check_update()
    assert cached["state"] == "available"
    assert len(calls) == 1

    update.check_update(force=True)
    assert len(calls) == 2


def test_check_update_reports_up_to_date_and_failure(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release(config.APP_VERSION))
    current = update.check_update(force=True)
    assert current["state"] == "up_to_date"
    assert current["has_update"] is False
    assert current["latest"] == config.APP_VERSION

    def fail():
        raise update.UpdateError("无法连接 GitHub 检查更新，请检查网络后重试。")

    monkeypatch.setattr(update, "_fetch_latest_release", fail)
    failed = update.check_update(force=True)
    assert failed["state"] == "error"
    assert "无法连接 GitHub" in failed["error"]
    assert failed["checked_at"]


def test_check_update_without_digest_cannot_install(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    monkeypatch.setattr(
        update,
        "_fetch_latest_release",
        lambda: _release(digest="", url="https://github.com/a/b"),
    )
    info = update.check_update(force=True)
    assert info["state"] == "available"
    assert info["has_update"] is True
    assert info["can_install"] is False
    assert "官方下载网站" in info["install_hint"]


def test_check_update_rejects_bad_tag(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release("not-a-version"))
    info = update.check_update(force=True)
    assert info["state"] == "error"
    assert "无法识别最新版本号" in info["error"]


def test_start_download_rejects_manual_environment(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "other")
    monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release(asset_name="zhiye-windows-setup.exe"))
    info = update.check_update(force=True)
    assert info["has_update"] is True
    assert info["can_install"] is False
    assert info["install_mode"] == "manual"
    with pytest.raises(update.UpdateError) as excinfo:
        update.start_download()
    assert "官方下载网站" in str(excinfo.value)


def test_start_download_rejects_unsafe_url(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    monkeypatch.setattr(
        update,
        "_fetch_latest_release",
        lambda: _release(url="https://evil.example/zhiye-android.apk"),
    )
    info = update.check_update(force=True)
    assert info["can_install"] is True
    with pytest.raises(update.UpdateError) as excinfo:
        update.start_download()
    assert "下载地址不安全" in str(excinfo.value)


def test_start_download_when_up_to_date(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release(config.APP_VERSION))
    with pytest.raises(update.UpdateError) as excinfo:
        update.start_download()
    assert "已经是最新版本" in str(excinfo.value)


def test_download_verifies_sha256_and_offers_android_install(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    payload = b"zhiye-apk-payload" * 2000
    with _asset_server(payload) as url:
        monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release(data=payload, url=url))
        started = update.start_download()
        assert started["state"] in ("downloading", "ready")
        ready = _wait_for_download()
        assert ready["state"] == "ready", ready.get("error")
        target = tmp_path / "data" / "updates" / "zhiye-android.apk"
        assert target.read_bytes() == payload
        assert ready["downloaded_path"] == str(target)
        assert ready["progress"] == {"downloaded": len(payload), "total": len(payload), "percent": 100}
        assert not target.with_name(target.name + ".part").exists()

        installed = update.install_update()
        assert installed["state"] == "ready"
        assert installed["action"] == "android"
        assert installed["install_path"] == str(target)


def test_download_rejects_sha256_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    payload = b"tampered update"
    bad_digest = "sha256:" + hashlib.sha256(b"expected update").hexdigest()
    with _asset_server(payload) as url:
        monkeypatch.setattr(
            update,
            "_fetch_latest_release",
            lambda: _release(data=payload, url=url, digest=bad_digest),
        )
        update.start_download()
        failed = _wait_for_download()
    assert failed["state"] == "error"
    assert "SHA-256 不一致" in failed["error"]
    assert failed["downloaded_path"] == ""
    target = tmp_path / "data" / "updates" / "zhiye-android.apk"
    assert not target.exists()
    assert not target.with_name(target.name + ".part").exists()


def test_download_reports_http_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    payload = b"not found"
    with _asset_server(payload, status=500) as url:
        monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release(data=payload, url=url))
        update.start_download()
        failed = _wait_for_download()
    assert failed["state"] == "error"
    assert "HTTP 500" in failed["error"]


def test_install_update_requires_ready_download(monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    update.reset_state()
    with pytest.raises(update.UpdateError) as excinfo:
        update.install_update()
    assert "已经是最新版本" in str(excinfo.value)

    with update._lock:
        update._state.update(has_update=True, state="available", latest=NEW_VERSION)
    with pytest.raises(update.UpdateError) as excinfo:
        update.install_update()
    assert "尚未准备好" in str(excinfo.value)


def test_install_update_starts_windows_helper(monkeypatch, tmp_path):
    monkeypatch.setenv("ZHIYE_PLATFORM", "windows")
    monkeypatch.setattr(update, "_platform_mode", lambda platform: ("nsis", True))
    update.reset_state()
    payload = b"windows setup payload"
    installer = tmp_path / "downloads" / "zhiye-windows-setup.exe"
    installer.parent.mkdir(parents=True)
    installer.write_bytes(payload)
    resources = tmp_path / "resources"
    resources.mkdir()
    helper = resources / update.HELPER_NAME
    helper.write_bytes(b"helper-binary")
    monkeypatch.setattr(config, "resource_dir", lambda: resources)
    monkeypatch.setattr(update.subprocess, "Popen", lambda *args, **kwargs: None)
    started_timers = []
    monkeypatch.setattr(update, "_start_exit_timer", lambda: started_timers.append(1))

    with update._lock:
        update._state.update(
            state="ready",
            latest=NEW_VERSION,
            latest_tag="v" + NEW_VERSION,
            has_update=True,
            downloaded_path=str(installer),
            downloaded_version=NEW_VERSION,
            asset={"sha256": hashlib.sha256(payload).hexdigest()},
            install_mode="nsis",
            can_install=True,
        )
    result = update.install_update()
    assert result["state"] == "installing"
    assert result["action"] == "windows"
    assert result["restarting"] is True
    assert result["install_path"] == str(installer)
    helper_copy = installer.parent / ("zhiye-updater-{0}.exe".format(os.getpid()))
    assert helper_copy.read_bytes() == b"helper-binary"
    assert started_timers == [1]


def test_updater_helper_parser_and_hash(tmp_path):
    payload = tmp_path / "pkg.exe"
    payload.write_bytes(b"zhiye update")
    assert updater_helper.sha256_file(payload) == hashlib.sha256(b"zhiye update").hexdigest()
    parser = updater_helper.build_parser()
    args = parser.parse_args(
        [
            "--pid", "123",
            "--installer", str(payload),
            "--sha256", "abc",
            "--app", "C:/Zhiye/知页.exe",
            "--log", str(tmp_path / "updater.log"),
        ]
    )
    assert args.pid == 123
    assert args.installer == str(payload)
    assert args.version == ""
    with pytest.raises(SystemExit):
        parser.parse_args([])


def test_update_api_check_download_and_android_install(api, monkeypatch):
    monkeypatch.setenv("ZHIYE_PLATFORM", "android")
    update.reset_state()
    payload = b"api update payload" * 1000
    with _asset_server(payload) as url:
        monkeypatch.setattr(update, "_fetch_latest_release", lambda: _release(data=payload, url=url))
        checked = api.get("/api/update/check?force=1")
        assert checked.status_code == 200
        info = checked.json()
        assert info["state"] == "available"
        assert info["has_update"] is True
        assert info["can_install"] is True

        status = api.get("/api/update/status")
        assert status.status_code == 200
        assert status.json()["latest"] == NEW_VERSION

        premature = api.post("/api/update/install")
        assert premature.status_code == 400
        assert "尚未准备好" in premature.json()["detail"]

        download = api.post("/api/update/download")
        assert download.status_code == 200
        assert download.json()["state"] in ("downloading", "ready")
        ready = _wait_for_download()
        assert ready["state"] == "ready", ready.get("error")

        installed = api.post("/api/update/install")
        assert installed.status_code == 200
        data = installed.json()
        assert data["action"] == "android"
        assert data["install_path"].endswith("zhiye-android.apk")


def test_update_ui_markup_is_present(api):
    page = api.get("/")
    assert page.status_code == 200
    for marker in (
        'id="update-banner"',
        'id="update-banner-primary"',
        'id="update-banner-close"',
        'id="update-panel"',
        'id="update-status"',
        'id="update-progress"',
        'id="update-progress-fill"',
        'id="update-check-btn"',
        'id="update-install-btn"',
        'id="update-release-link"',
    ):
        assert marker in page.text
    script = api.get("/static/app.js")
    assert script.status_code == 200
    for name in (
        "checkForUpdate",
        "startUpdateFlow",
        "installUpdateNow",
        "ZhiyeAndroid",
        "installUpdate",
        "openExternalUrl",
    ):
        assert name in script.text
