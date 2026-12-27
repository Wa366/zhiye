"""Pytest fixtures for Zhiye."""
from __future__ import annotations

import pytest

ENV_KEYS = (
    "ZHIYE_API_KEY",
    "ZHIYE_BASE_URL",
    "ZHIYE_CHAT_MODEL",
    "ZHIYE_TRANSLATE_MODEL",
)


@pytest.fixture(autouse=True)
def clean_zhiye_env(monkeypatch):
    """Keep tests deterministic even if the shell exports ZHIYE_* variables."""
    for name in ENV_KEYS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def api(tmp_path, monkeypatch):
    """Give every test its own data directory and a fresh FastAPI TestClient."""
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "data"))

    from fastapi.testclient import TestClient

    from zhiye.web import app

    with TestClient(app) as client:
        yield client
