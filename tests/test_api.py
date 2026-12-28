"""End-to-end tests for the FastAPI endpoints (no real network or AI calls)."""
from __future__ import annotations

import pytest

from tests.helpers import SAMPLE_TEXT, upload_text
from zhiye import ai, search


def configure_ai(client, **overrides):
    payload = {
        "provider": "custom",
        "base_url": "https://api.example.com/v1",
        "api_key": "sk-test-1234567890abcdef",
        "chat_model": "test-model",
        "translate_model": "",
        "temperature": 0.7,
        "timeout": 60,
    }
    payload.update(overrides)
    response = client.put("/api/settings", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_health_meta_and_empty_library(api):
    home = api.get("/")
    assert home.status_code == 200
    assert "知页" in home.text
    assert "no-store" in home.headers.get("cache-control", "")
    static = api.get("/static/styles.css")
    assert static.status_code == 200
    assert "no-cache" in static.headers.get("cache-control", "")

    assert api.get("/api/health").json() == {
        "ok": True,
        "app": "知页",
        "version": "1.2.1",
    }

    meta = api.get("/api/meta").json()
    assert meta["app_name"] == "知页"
    assert meta["levels"] == ["A2", "B1", "B2", "C1"]
    assert "deepseek" in meta["provider_presets"]
    assert ".txt" in meta["supported_extensions"]
    assert meta["ai_configured"] is False

    assert api.get("/api/documents").json()["documents"] == []
    stats = api.get("/api/stats").json()
    assert stats["documents"] == 0
    assert stats["questions"] == 0
    assert stats["ai_configured"] is False


def test_document_upload_reading_progress_and_deletion(api):
    doc = upload_text(api)
    doc_id = doc["id"]
    assert doc["title"] == "细胞呼吸"
    assert doc["ext"] == ".txt"
    assert len(api.get("/api/documents").json()["documents"]) == 1

    detail = api.get("/api/documents/" + doc_id).json()["document"]
    assert detail["blocks"]
    assert any(block["type"] == "paragraph" for block in detail["blocks"])
    assert "outline" in detail
    assert detail["annotations"] == []

    saved = api.post(
        "/api/documents/" + doc_id + "/progress",
        json={"progress": 0.42, "furthest_progress": 0.58},
    )
    assert saved.status_code == 200
    assert saved.json() == {"ok": True, "progress": 0.42, "furthest_progress": 0.58}
    detail = api.get("/api/documents/" + doc_id).json()["document"]
    assert detail["progress"] == pytest.approx(0.42)
    assert detail["furthest_progress"] == pytest.approx(0.58)

    # 往回翻不会让“已读最远”跟着回退；不传 furthest_progress 的旧客户端也不会清零。
    regressed = api.post(
        "/api/documents/" + doc_id + "/progress",
        json={"progress": 0.2, "furthest_progress": 0.2},
    )
    assert regressed.status_code == 200
    assert regressed.json() == {"ok": True, "progress": 0.2, "furthest_progress": 0.58}
    oldest = api.post(
        "/api/documents/" + doc_id + "/progress",
        json={"progress": 0.3},
    )
    assert oldest.status_code == 200
    assert oldest.json() == {"ok": True, "progress": 0.3, "furthest_progress": 0.58}
    detail = api.get("/api/documents/" + doc_id).json()["document"]
    assert detail["progress"] == pytest.approx(0.3)
    assert detail["furthest_progress"] == pytest.approx(0.58)

    renamed = api.patch("/api/documents/" + doc_id, json={"title": "细胞呼吸笔记"})
    assert renamed.status_code == 200
    assert renamed.json()["document"]["title"] == "细胞呼吸笔记"

    unsupported = api.post(
        "/api/documents",
        files={"file": ("程序.exe", b"MZ", "application/octet-stream")},
    )
    assert unsupported.status_code == 400
    assert "暂不支持" in unsupported.json()["detail"]

    empty = api.post(
        "/api/documents",
        files={"file": ("空.txt", b"", "text/plain")},
    )
    assert empty.status_code == 400
    assert "空的" in empty.json()["detail"]

    assert api.delete("/api/documents/" + doc_id).json() == {"ok": True}
    assert api.get("/api/documents/" + doc_id).status_code == 404
    assert api.get("/api/documents").json()["documents"] == []
    assert api.get("/api/stats").json()["documents"] == 0


def test_annotations_edit_and_markdown_export(api):
    doc = upload_text(api)
    doc_id = doc["id"]
    detail = api.get("/api/documents/" + doc_id).json()["document"]
    block = next(b for b in detail["blocks"] if "细胞呼吸是细胞" in b["text"])
    text = block["text"]
    quote = "细胞呼吸是细胞"
    start = text.index(quote)
    end = start + len(quote)
    base = {
        "block_id": block["id"],
        "start": start,
        "end": end,
        "note": "重点：线粒体",
        "color": "red",
    }

    created = api.post("/api/documents/" + doc_id + "/annotations", json=base)
    assert created.status_code == 200, created.text
    annotation = created.json()["annotation"]
    assert annotation["quote"] == quote
    assert annotation["note"] == "重点：线粒体"
    assert annotation["color"] == "red"
    ann_id = annotation["id"]

    bad_color = api.post(
        "/api/documents/" + doc_id + "/annotations",
        json=dict(base, color="purple"),
    )
    assert bad_color.status_code == 400
    assert bad_color.json()["detail"] == "不支持的标记颜色。"

    out_of_range = api.post(
        "/api/documents/" + doc_id + "/annotations",
        json=dict(base, start=0, end=len(text) + 5, color="red"),
    )
    assert out_of_range.status_code == 400
    assert "选区超出段落范围" in out_of_range.json()["detail"]

    overlap = api.post(
        "/api/documents/" + doc_id + "/annotations",
        json=dict(base, start=start + 1, end=end + 1, color="red"),
    )
    assert overlap.status_code == 400
    assert "已经有标记" in overlap.json()["detail"]

    patched = api.patch(
        "/api/annotations/" + ann_id,
        json={"note": "改过的备注", "color": "amber"},
    )
    assert patched.status_code == 200
    assert patched.json()["annotation"]["note"] == "改过的备注"
    assert patched.json()["annotation"]["color"] == "amber"

    listed = api.get("/api/documents/" + doc_id + "/annotations").json()["annotations"]
    assert len(listed) == 1
    assert listed[0]["id"] == ann_id

    exported = api.get("/api/documents/" + doc_id + "/export")
    assert exported.status_code == 200
    assert "text/markdown" in exported.headers["content-type"]
    assert "# 细胞呼吸" in exported.text
    assert "- 批注数量：1" in exported.text
    assert "1. **[琥珀色]** " + quote in exported.text
    assert "- 批注：改过的备注" in exported.text
    assert "attachment" in exported.headers["content-disposition"]

    assert api.delete("/api/annotations/" + ann_id).json() == {"ok": True}
    assert api.get("/api/documents/" + doc_id + "/annotations").json()["annotations"] == []
    assert "这份文档还没有批注" in api.get("/api/documents/" + doc_id + "/export").text


def test_init_db_migrates_legacy_documents_without_folders(tmp_path, monkeypatch):
    import sqlite3

    from zhiye import config, db

    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "legacy"))
    config.ensure_data_dirs()
    conn = sqlite3.connect(config.db_path())
    conn.executescript(
        """
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            filename TEXT NOT NULL,
            ext TEXT NOT NULL,
            path TEXT NOT NULL,
            size INTEGER NOT NULL DEFAULT 0,
            format TEXT NOT NULL DEFAULT '',
            blocks_json TEXT NOT NULL DEFAULT '[]',
            outline_json TEXT NOT NULL DEFAULT '[]',
            meta_json TEXT NOT NULL DEFAULT '{}',
            char_count INTEGER NOT NULL DEFAULT 0,
            progress REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            last_opened_at TEXT
        );
        INSERT INTO documents
            (id, title, filename, ext, path, size, format, created_at, progress)
        VALUES ('legacy-doc', '旧资料', '旧资料.txt', '.txt', 'legacy.txt', 4, 'TXT', '2025-01-01T00:00:00+08:00', 0.35);
        """
    )
    conn.commit()
    conn.close()

    db.init_db()

    conn = sqlite3.connect(config.db_path())
    columns = {row[1] for row in conn.execute("PRAGMA table_info(documents)")}
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    conn.close()
    assert "folder_id" in columns
    assert "furthest_progress" in columns
    assert "folders" in tables

    legacy_doc = db.get_document("legacy-doc", with_blocks=False)
    assert legacy_doc["progress"] == pytest.approx(0.35)
    assert legacy_doc["furthest_progress"] == pytest.approx(0.35)

    folder = db.create_folder("旧库分类")
    assert db.set_document_folder("legacy-doc", folder["id"])
    documents = db.list_documents()
    assert documents[0]["folder_id"] == folder["id"]
    assert db.get_folder(folder["id"])["document_count"] == 1


def test_document_ink_roundtrip_validation_and_cascade(api):
    doc = upload_text(api)
    doc_id = doc["id"]
    url = "/api/documents/" + doc_id + "/ink"

    initial = api.get(url)
    assert initial.status_code == 200
    assert initial.json() == {"pages": {}, "updated_at": None}

    pages = {
        "doc": [
            {
                "color": "ink",
                "width": 2.5,
                "points": [[0.1, 0.2], [0.3, 0.4]],
            }
        ]
    }
    saved = api.put(url, json={"pages": pages})
    assert saved.status_code == 200, saved.text
    saved_json = saved.json()
    assert saved_json["pages"] == pages
    assert saved_json["updated_at"]

    loaded = api.get(url).json()
    assert loaded["pages"] == pages
    assert loaded["updated_at"] == saved_json["updated_at"]

    bad_page = api.put(url, json={"pages": {"no-such-page": pages["doc"]}})
    assert bad_page.status_code == 400
    assert "签批页面" in bad_page.json()["detail"]

    bad_color = api.put(
        url,
        json={"pages": {"doc": [{"color": "purple", "width": 2, "points": [[0.1, 0.2]]}]}},
    )
    assert bad_color.status_code == 400
    assert bad_color.json()["detail"] == "不支持的签批颜色。"

    bad_point = api.put(
        url,
        json={"pages": {"doc": [{"color": "ink", "width": 2, "points": [[1.2, 0.2]]}]}},
    )
    assert bad_point.status_code == 400
    assert "坐标超出范围" in bad_point.json()["detail"]

    cleared = api.put(url, json={"pages": {"doc": []}})
    assert cleared.status_code == 200
    assert cleared.json()["pages"] == {}

    assert api.delete("/api/documents/" + doc_id).json() == {"ok": True}
    assert api.get(url).status_code == 404


def test_generate_mindmap_supports_more_than_the_old_node_limit(api, monkeypatch):
    doc = upload_text(api)
    doc_id = doc["id"]
    configure_ai(api)
    payload = {
        "title": "大导图",
        "root": {
            "text": "根",
            "children": [{"text": f"分支{i}", "children": []} for i in range(100)],
        },
    }
    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: payload)
    response = api.post("/api/documents/" + doc_id + "/mindmap/generate")
    assert response.status_code == 200, response.text
    generated = response.json()["mindmap"]
    assert len(generated["nodes"]) == 101
    assert generated["truncated"] is False

    saved = api.put(
        "/api/documents/" + doc_id + "/mindmap",
        json={"title": generated["title"], "nodes": generated["nodes"], "source": "ai"},
    )
    assert saved.status_code == 200, saved.text
    assert len(saved.json()["mindmap"]["nodes"]) == 101


def test_document_mindmap_crud_generation_and_cascade(api, monkeypatch):
    doc = upload_text(api)
    doc_id = doc["id"]
    url = "/api/documents/" + doc_id + "/mindmap"

    assert api.get(url).json() == {"mindmap": None}

    nodes = [
        {"id": "root", "parent_id": None, "text": "细胞呼吸", "color": "green", "x": 10, "y": 20},
        {"id": "a", "parent_id": "root", "text": "有氧呼吸", "color": "blue", "x": 200, "y": 80},
        {"id": "b", "parent_id": "root", "text": "无氧呼吸", "color": "amber", "x": 200, "y": 200},
    ]
    saved = api.put(url, json={"title": "", "nodes": nodes, "source": "manual"})
    assert saved.status_code == 200, saved.text
    mindmap = saved.json()["mindmap"]
    assert mindmap["title"] == doc["title"]
    assert mindmap["source"] == "manual"
    assert mindmap["nodes"] == nodes
    created_at = mindmap["created_at"]
    assert created_at and mindmap["updated_at"]

    update_nodes = nodes[:2]
    updated = api.put(url, json={"title": "呼吸作用", "nodes": update_nodes, "source": "ai"})
    assert updated.status_code == 200, updated.text
    updated_map = updated.json()["mindmap"]
    assert updated_map["title"] == "呼吸作用"
    assert updated_map["source"] == "ai"
    assert updated_map["nodes"] == update_nodes
    assert updated_map["created_at"] == created_at
    assert api.get(url).json()["mindmap"] == updated_map

    long_text = api.put(
        url,
        json={"title": "x", "nodes": [dict(nodes[0], text="长" * 121)], "source": "manual"},
    )
    assert long_text.status_code == 400
    assert "不能超过 120 字" in long_text.json()["detail"]

    bad_source = api.put(url, json={"title": "x", "nodes": nodes, "source": "other"})
    assert bad_source.status_code == 400
    assert "来源无效" in bad_source.json()["detail"]

    bad_tree = api.put(
        url,
        json={
            "title": "x",
            "nodes": [
                nodes[0],
                {"id": "x", "parent_id": "y", "text": "X", "color": "blue", "x": 0, "y": 0},
                {"id": "y", "parent_id": "x", "text": "Y", "color": "blue", "x": 0, "y": 0},
            ],
            "source": "manual",
        },
    )
    assert bad_tree.status_code == 400
    assert "断开的节点" in bad_tree.json()["detail"]

    not_configured = api.post(url + "/generate")
    assert not_configured.status_code == 400
    assert "生成知识导图需要 AI" in not_configured.json()["detail"]

    configure_ai(api)
    generated_payload = {
        "title": "AI 导图",
        "root": {
            "text": "呼吸作用",
            "children": [
                {"text": "有氧", "children": []},
                {"text": "无氧", "children": []},
            ],
        },
    }
    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: generated_payload)
    generated = api.post(url + "/generate")
    assert generated.status_code == 200, generated.text
    generated_map = generated.json()["mindmap"]
    assert generated_map["title"] == "AI 导图"
    assert generated_map["source"] == "ai"
    assert [item["text"] for item in generated_map["nodes"]] == ["呼吸作用", "有氧", "无氧"]
    assert [item["color"] for item in generated_map["nodes"]] == ["green", "blue", "amber"]
    # Generation only previews; the old saved map stays until the frontend arranges and PUTs it.
    assert api.get(url).json()["mindmap"] == updated_map

    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: {"title": "bad"})
    bad_ai = api.post(url + "/generate")
    assert bad_ai.status_code == 502
    assert bad_ai.json()["error"] == "ai"

    assert api.delete("/api/documents/" + doc_id).json() == {"ok": True}
    assert api.get(url).status_code == 404
    from zhiye import db

    assert db.get_mindmap(doc_id) is None


def test_folders_crud_move_upload_and_delete(api):
    assert api.get("/api/folders").json()["folders"] == []

    created = api.post("/api/folders", json={"name": "  专业课  "})
    assert created.status_code == 200, created.text
    folder = created.json()["folder"]
    folder_id = folder["id"]
    assert folder["name"] == "专业课"
    assert folder["document_count"] == 0
    assert folder["created_at"]

    empty_name = api.post("/api/folders", json={"name": "   "})
    assert empty_name.status_code == 400
    assert "不能为空" in empty_name.json()["detail"]
    too_long = api.post("/api/folders", json={"name": "字" * 31})
    assert too_long.status_code == 400
    assert "不能超过" in too_long.json()["detail"]
    duplicate = api.post("/api/folders", json={"name": "专业课"})
    assert duplicate.status_code == 400
    assert "同名" in duplicate.json()["detail"]

    first = upload_text(api)
    assert first["folder_id"] is None
    moved = api.patch(
        "/api/documents/" + first["id"] + "/folder", json={"folder_id": folder_id}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json() == {"ok": True, "folder_id": folder_id}
    detail = api.get("/api/documents/" + first["id"]).json()["document"]
    assert detail["folder_id"] == folder_id

    second = api.post(
        "/api/documents",
        files={"file": ("分类导入.txt", SAMPLE_TEXT.encode("utf-8"), "text/plain")},
        data={"folder_id": folder_id},
    )
    assert second.status_code == 200, second.text
    second_doc = second.json()["document"]
    assert second_doc["folder_id"] == folder_id
    listed = api.get("/api/folders").json()["folders"]
    assert [(item["id"], item["document_count"]) for item in listed] == [(folder_id, 2)]

    bad_folder = api.post(
        "/api/documents",
        files={"file": ("坏目录.txt", SAMPLE_TEXT.encode("utf-8"), "text/plain")},
        data={"folder_id": "no-such-folder"},
    )
    assert bad_folder.status_code == 400
    assert "文件夹不存在" in bad_folder.json()["detail"]
    bad_move = api.patch(
        "/api/documents/" + first["id"] + "/folder",
        json={"folder_id": "no-such-folder"},
    )
    assert bad_move.status_code == 400
    assert "文件夹不存在" in bad_move.json()["detail"]
    missing_move = api.patch(
        "/api/documents/no-such-doc/folder", json={"folder_id": folder_id}
    )
    assert missing_move.status_code == 404

    renamed = api.patch("/api/folders/" + folder_id, json={"name": "考研"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["folder"]["name"] == "考研"
    assert renamed.json()["folder"]["document_count"] == 2
    other = api.post("/api/folders", json={"name": "英语"}).json()["folder"]
    duplicate_rename = api.patch("/api/folders/" + folder_id, json={"name": "英语"})
    assert duplicate_rename.status_code == 400
    assert "同名" in duplicate_rename.json()["detail"]

    deleted = api.delete("/api/folders/" + folder_id)
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "id": folder_id, "moved_documents": 2}
    docs = {item["id"]: item for item in api.get("/api/documents").json()["documents"]}
    assert docs[first["id"]]["folder_id"] is None
    assert docs[second_doc["id"]]["folder_id"] is None
    assert [item["id"] for item in api.get("/api/folders").json()["folders"]] == [other["id"]]

    assert api.patch("/api/folders/" + folder_id, json={"name": "已删"}).status_code == 404
    assert api.delete("/api/folders/" + folder_id).status_code == 404


def test_settings_masking_saving_and_connection_tests(api, monkeypatch):
    initial = api.get("/api/settings").json()
    assert initial["provider"] == "deepseek"
    assert initial["base_url"] == "https://api.deepseek.com/v1"
    assert initial["api_key"] == ""
    assert initial["api_key_source"] == "none"
    assert initial["has_api_key"] is False
    assert initial["ai_configured"] is False
    assert initial["env_override_keys"] == []

    saved = api.put(
        "/api/settings",
        json={
            "provider": "custom",
            "base_url": "https://api.example.com/v1",
            "api_key": "sk-test-1234567890abcdef",
            "chat_model": "test-model",
            "translate_model": "translate-model",
            "temperature": 0.8,
            "timeout": 45,
        },
    )
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data["provider"] == "custom"
    assert data["base_url"] == "https://api.example.com/v1"
    assert data["chat_model"] == "test-model"
    assert data["translate_model"] == "translate-model"
    assert data["temperature"] == 0.8
    assert data["timeout"] == 45
    assert data["api_key"] == ""
    assert data["api_key_masked"] == ai.mask_key("sk-test-1234567890abcdef")
    assert "sk-test-1234567890abcdef" not in saved.text
    assert data["api_key_source"] == "settings"
    assert data["has_api_key"] is True
    assert data["ai_configured"] is True
    assert data["effective_base_url"] == "https://api.example.com/v1"
    assert data["effective_chat_model"] == "test-model"

    kept = api.put("/api/settings", json={"temperature": 0.95}).json()
    assert kept["has_api_key"] is True
    assert kept["temperature"] == 0.95
    assert kept["base_url"] == "https://api.example.com/v1"

    calls = []

    def fake_chat_completion(settings, messages, *, temperature=None, model=None, max_tokens=None):
        calls.append(
            {
                "settings": dict(settings),
                "messages": messages,
                "temperature": temperature,
                "model": model,
                "max_tokens": max_tokens,
            }
        )
        return "pong"

    monkeypatch.setattr(ai, "chat_completion", fake_chat_completion)
    tested = api.post(
        "/api/settings/test",
        json={"temperature": 1.1, "chat_model": "override-model"},
    )
    assert tested.status_code == 200, tested.text
    test_data = tested.json()
    assert test_data["ok"] is True
    assert test_data["reply"] == "pong"
    assert test_data["model"] == "override-model"
    assert test_data["elapsed"] >= 0
    assert calls
    assert calls[0]["settings"]["api_key"] == "sk-test-1234567890abcdef"
    assert calls[0]["settings"]["temperature"] == 1.1
    assert calls[0]["settings"]["chat_model"] == "override-model"
    assert calls[0]["max_tokens"] == 16

    after_test = api.get("/api/settings").json()
    assert after_test["temperature"] == 0.95
    assert after_test["chat_model"] == "test-model"

    cleared = api.put("/api/settings", json={"clear_api_key": True}).json()
    assert cleared["has_api_key"] is False
    assert cleared["api_key_source"] == "none"
    assert cleared["ai_configured"] is False
    assert cleared["api_key_masked"] == ""

    no_key_test = api.post("/api/settings/test", json={})
    assert no_key_test.status_code == 400
    assert "请先填写 API Key" in no_key_test.json()["detail"]

    invalid_url = api.put("/api/settings", json={"base_url": "ftp://example.com/v1"})
    assert invalid_url.status_code == 400
    assert "API 地址格式不正确" in invalid_url.json()["detail"]
    assert api.get("/api/settings").json()["base_url"] == "https://api.example.com/v1"

    mapped = api.put("/api/settings", json={"provider": "unknown-provider"})
    assert mapped.status_code == 200
    assert mapped.json()["provider"] == "custom"


def test_environment_variables_override_saved_settings(api, monkeypatch):
    configure_ai(api)
    env_key = "sk-env-1234567890abcdef"
    monkeypatch.setenv("ZHIYE_API_KEY", env_key)
    monkeypatch.setenv("ZHIYE_BASE_URL", "https://env.example.com/v1")
    monkeypatch.setenv("ZHIYE_CHAT_MODEL", "env-model")
    monkeypatch.setenv("ZHIYE_TRANSLATE_MODEL", "env-translate-model")

    view = api.get("/api/settings").json()
    assert view["api_key"] == ""
    assert view["api_key_source"] == "env"
    assert view["has_api_key"] is True
    assert view["api_key_masked"] == ai.mask_key(env_key)
    assert view["env_override_keys"] == [
        "api_key",
        "base_url",
        "chat_model",
        "translate_model",
    ]
    assert view["base_url"] == "https://api.example.com/v1"
    assert view["effective_base_url"] == "https://env.example.com/v1"
    assert view["effective_chat_model"] == "env-model"

    api.put("/api/settings", json={"clear_api_key": True})
    still_env = api.get("/api/settings").json()
    assert still_env["api_key_source"] == "env"
    assert still_env["has_api_key"] is True

    monkeypatch.delenv("ZHIYE_API_KEY")
    no_key = api.get("/api/settings").json()
    assert no_key["api_key_source"] == "none"
    assert no_key["has_api_key"] is False
    assert no_key["ai_configured"] is False
    assert no_key["env_override_keys"] == [
        "base_url",
        "chat_model",
        "translate_model",
    ]


def test_local_question_generation_practice_filters_and_deletion(api):
    doc = upload_text(api)
    doc_id = doc["id"]
    body = {
        "text": SAMPLE_TEXT,
        "doc_id": doc_id,
        "count": 4,
        "difficulty": "medium",
        "mode": "local",
    }

    first = api.post("/api/questions/generate", json=body)
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["mode"] == "local"
    assert data["source_title"] == "细胞呼吸"
    assert data["generated"] > 0
    assert data["saved"] == len(data["questions"])
    assert data["skipped_duplicates"] == 0
    questions = data["questions"]
    assert len(questions) == data["saved"]
    for question in questions:
        assert question["type"] == "fill_blank"
        assert question["origin"] == "local"
        assert question["difficulty"] == "medium"
        assert question["doc_id"] == doc_id
        assert question["source_title"] == "细胞呼吸"
        assert "____" in question["question"]
        assert question["answer"] in SAMPLE_TEXT
        assert question["options"] == []

    duplicate = api.post("/api/questions/generate", json=body)
    assert duplicate.status_code == 200, duplicate.text
    duplicate_data = duplicate.json()
    assert duplicate_data["saved"] == 0
    assert duplicate_data["questions"] == []
    assert duplicate_data["skipped_duplicates"] == duplicate_data["generated"]

    listed = api.get("/api/questions", params={"doc_id": doc_id}).json()["questions"]
    assert len(listed) == len(questions)
    assert {item["id"] for item in listed} == {item["id"] for item in questions}

    by_type = api.get("/api/questions", params={"type": "fill_blank"}).json()["questions"]
    assert len(by_type) == len(questions)
    searched = api.get("/api/questions", params={"search": questions[0]["answer"]}).json()["questions"]
    assert any(item["id"] == questions[0]["id"] for item in searched)

    question = questions[0]
    correct = api.post(
        "/api/questions/" + question["id"] + "/attempt",
        json={"answer": question["answer"]},
    )
    assert correct.status_code == 200, correct.text
    correct_data = correct.json()
    assert correct_data["correct"] is True
    assert correct_data["answer"] == question["answer"]
    assert correct_data["attempts"] == 1
    assert correct_data["correct_attempts"] == 1

    wrong = api.post(
        "/api/questions/" + question["id"] + "/attempt",
        json={"answer": "完全错误的答案"},
    )
    assert wrong.status_code == 200
    wrong_data = wrong.json()
    assert wrong_data["correct"] is False
    assert wrong_data["attempts"] == 2
    assert wrong_data["correct_attempts"] == 1

    refreshed = api.get("/api/questions", params={"doc_id": doc_id}).json()["questions"]
    refreshed_question = next(item for item in refreshed if item["id"] == question["id"])
    assert refreshed_question["attempts"] == 2
    assert refreshed_question["correct_attempts"] == 1
    stats = api.get("/api/stats").json()
    assert stats["questions"] == len(questions)
    assert stats["attempts"] == 2
    assert stats["correct_attempts"] == 1

    assert api.delete("/api/questions/" + question["id"]).json() == {"ok": True}
    assert api.delete("/api/questions/" + question["id"]).status_code == 404
    assert api.post(
        "/api/questions/" + question["id"] + "/attempt",
        json={"answer": question["answer"]},
    ).status_code == 404

    too_short = api.post("/api/questions/generate", json={"text": "太短", "mode": "local"})
    assert too_short.status_code == 400
    assert "太短" in too_short.json()["detail"]

    missing_doc = api.post(
        "/api/questions/generate",
        json={"text": SAMPLE_TEXT, "doc_id": "missing-doc", "mode": "local"},
    )
    assert missing_doc.status_code == 404

    bad_mode = api.post(
        "/api/questions/generate",
        json={"text": SAMPLE_TEXT, "mode": "bogus"},
    )
    assert bad_mode.status_code == 400


def test_ai_question_mode_uses_mocked_generator_and_maps_ai_errors(api, monkeypatch):
    configure_ai(api)
    captured = {}

    def fake_generate(settings, text, count, difficulty):
        captured.update(
            {
                "api_key": settings.get("api_key"),
                "text": text,
                "count": count,
                "difficulty": difficulty,
            }
        )
        return [
            {
                "type": "fill_blank",
                "question": "线粒体是有氧呼吸的主要场所，能生成____。",
                "answer": "ATP",
                "explanation": "细胞呼吸产生 ATP。",
            },
            {
                "type": "fill_blank",
                "question": "线粒体是有氧呼吸的主要场所，能生成____。",
                "answer": "ATP",
                "explanation": "重复题。",
            },
        ]

    monkeypatch.setattr(ai, "generate_fill_blanks", fake_generate)
    response = api.post(
        "/api/questions/generate",
        json={
            "text": SAMPLE_TEXT,
            "count": 2,
            "difficulty": "hard",
            "mode": "ai",
            "source_title": "AI 小测",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "ai"
    assert data["source_title"] == "AI 小测"
    assert data["generated"] == 2
    assert data["saved"] == 1
    assert data["skipped_duplicates"] == 1
    assert len(data["questions"]) == 1
    question = data["questions"][0]
    assert question["origin"] == "ai"
    assert question["difficulty"] == "hard"
    assert question["source_title"] == "AI 小测"
    assert question["doc_id"] is None
    assert captured == {
        "api_key": "sk-test-1234567890abcdef",
        "text": SAMPLE_TEXT.strip(),
        "count": 2,
        "difficulty": "hard",
    }

    def fail_generate(*args, **kwargs):
        raise ai.AIError("模拟 AI 出题失败")

    monkeypatch.setattr(ai, "generate_fill_blanks", fail_generate)
    failed = api.post(
        "/api/questions/generate",
        json={"text": SAMPLE_TEXT, "count": 2, "mode": "ai"},
    )
    assert failed.status_code == 502
    assert failed.json()["detail"] == "模拟 AI 出题失败"
    assert failed.json()["error"] == "ai"


def test_translate_and_search_endpoints_forward_arguments_and_map_errors(api, monkeypatch):
    translate_calls = []

    def fake_translate(settings, text, direction):
        translate_calls.append({"text": text, "direction": direction})
        return {"translation": "Cell respiration", "direction": "zh-en", "model": "test-model"}

    monkeypatch.setattr(ai, "translate", fake_translate)
    translated = api.post("/api/translate", json={"text": "细胞呼吸", "direction": "auto"})
    assert translated.status_code == 200
    assert translated.json() == {
        "translation": "Cell respiration",
        "direction": "zh-en",
        "model": "test-model",
    }
    assert translate_calls == [{"text": "细胞呼吸", "direction": "auto"}]

    search_calls = []

    def fake_search(query, limit):
        search_calls.append({"query": query, "limit": limit})
        return {
            "query": query,
            "results": [
                {
                    "title": "细胞呼吸",
                    "url": "https://8.8.8.8/respiration",
                    "snippet": "细胞呼吸简介",
                    "engine": "test",
                }
            ],
            "engine": "test",
        }

    monkeypatch.setattr(search, "search_web", fake_search)
    found = api.post("/api/search", json={"query": "细胞呼吸", "limit": 3})
    assert found.status_code == 200
    assert found.json()["results"][0]["url"] == "https://8.8.8.8/respiration"
    assert search_calls == [{"query": "细胞呼吸", "limit": 3}]

    def fail_translate(*args, **kwargs):
        raise ai.AIError("模拟翻译失败")

    monkeypatch.setattr(ai, "translate", fail_translate)
    failed_translate = api.post("/api/translate", json={"text": "hello"})
    assert failed_translate.status_code == 502
    assert failed_translate.json()["detail"] == "模拟翻译失败"
    assert failed_translate.json()["error"] == "ai"

    def fail_search(*args, **kwargs):
        raise search.SearchError("模拟搜索失败")

    monkeypatch.setattr(search, "search_web", fail_search)
    failed_search = api.post("/api/search", json={"query": "细胞呼吸"})
    assert failed_search.status_code == 502
    assert failed_search.json()["detail"] == "模拟搜索失败"
    assert failed_search.json()["error"] == "search"


def test_web_questions_require_between_one_and_eight_results(api):
    for results in (
        [],
        [{"title": "x", "url": "https://8.8.8.8/x", "snippet": ""}] * 9,
    ):
        response = api.post(
            "/api/questions/from-web",
            json={"query": "细胞呼吸", "results": results},
        )
        assert response.status_code == 422


def test_web_questions_require_ai_and_key_and_block_private_urls(api, monkeypatch):
    public_result = {
        "title": "细胞呼吸",
        "url": "https://8.8.8.8/respiration",
        "snippet": "细胞呼吸简介",
    }
    payload = {"query": "细胞呼吸", "results": [public_result], "count": 1}

    no_key = api.post("/api/questions/from-web", json=payload)
    assert no_key.status_code == 400
    assert "填写 API Key" in no_key.json()["detail"]

    configure_ai(api)

    def should_not_fetch(*args, **kwargs):
        raise AssertionError("load_sources should not run for a private URL")

    monkeypatch.setattr(search, "load_sources", should_not_fetch)
    private_url = api.post(
        "/api/questions/from-web",
        json={
            "query": "细胞呼吸",
            "results": [
                {
                    "title": "本机页面",
                    "url": "http://127.0.0.1:8080/secret",
                    "snippet": "不该被访问",
                }
            ],
            "count": 1,
        },
    )
    assert private_url.status_code == 400
    assert "公开网页地址" in private_url.json()["detail"]


def test_web_questions_success_with_mocked_sources_and_ai(api, monkeypatch):
    configure_ai(api)
    doc = upload_text(api)
    captured = {}
    sources = [
        {
            "title": "网页一",
            "url": "https://8.8.8.8/respiration",
            "snippet": "网页一摘要",
            "text": "第一段网页正文",
        },
        {
            "title": "网页二",
            "url": "https://1.1.1.1/biology",
            "snippet": "网页二摘要",
            "text": "第二段网页正文，内容稍长一些。",
        },
    ]

    def fake_load_sources(results, max_pages=4):
        captured["load"] = {"results": results, "max_pages": max_pages}
        return sources

    def fake_collect(settings, query, loaded_sources, count):
        captured["collect"] = {
            "query": query,
            "sources": loaded_sources,
            "count": count,
            "api_key": settings.get("api_key"),
        }
        return [
            {
                "type": "fill_blank",
                "question": "网页挖空____。",
                "answer": "答案一",
                "explanation": "解释一",
                "source_url": "https://8.8.8.8/respiration",
            },
            {
                "type": "true_false",
                "question": "网页判断题。",
                "answer": "正确",
                "explanation": "解释二",
                "source_url": "https://1.1.1.1/biology",
            },
        ]

    monkeypatch.setattr(search, "load_sources", fake_load_sources)
    monkeypatch.setattr(ai, "collect_questions_from_web", fake_collect)
    payload = {
        "query": " 细胞呼吸 ",
        "results": [
            {
                "title": "网页一",
                "url": "https://8.8.8.8/respiration",
                "snippet": "网页一摘要",
            },
            {
                "title": "网页二",
                "url": "https://1.1.1.1/biology",
                "snippet": "网页二摘要",
            },
        ],
        "count": 2,
        "difficulty": "hard",
        "doc_id": doc["id"],
    }
    response = api.post("/api/questions/from-web", json=payload)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["generated"] == 2
    assert data["saved"] == 2
    assert data["skipped_duplicates"] == 0
    assert len(data["questions"]) == 2
    assert data["sources"] == [
        {"title": "网页一", "url": "https://8.8.8.8/respiration", "chars": len(sources[0]["text"])},
        {"title": "网页二", "url": "https://1.1.1.1/biology", "chars": len(sources[1]["text"])},
    ]
    for question in data["questions"]:
        assert question["origin"] == "web"
        assert question["difficulty"] == "hard"
        assert question["doc_id"] == doc["id"]
        assert question["source_title"] == "细胞呼吸"
        assert question["source_url"].startswith("https://")
    assert data["questions"][0]["source_url"] == "https://8.8.8.8/respiration"
    assert data["questions"][1]["source_url"] == "https://1.1.1.1/biology"
    assert captured["load"]["max_pages"] == 4
    assert [item["url"] for item in captured["load"]["results"]] == [
        "https://8.8.8.8/respiration",
        "https://1.1.1.1/biology",
    ]
    assert captured["collect"]["query"] == "细胞呼吸"
    assert captured["collect"]["sources"] == sources
    assert captured["collect"]["count"] == 2
    assert captured["collect"]["api_key"] == "sk-test-1234567890abcdef"

    listed = api.get("/api/questions", params={"doc_id": doc["id"]}).json()["questions"]
    assert len(listed) == 2
    assert all(item["origin"] == "web" for item in listed)


def test_dialogue_creation_reply_and_deletion_with_mocked_ai(api, monkeypatch):
    configure_ai(api)
    opening_calls = []
    reply_calls = []
    opening_reply = "Good morning! How can I help you today?"

    def fake_opening(settings, profile):
        opening_calls.append(dict(profile))
        return {
            "reply": opening_reply,
            "reply_zh": "早上好！今天我能帮你什么？",
            "corrections": [],
            "suggestions": ["I would like to borrow a book."],
            "ai_role": "图书管理员",
            "user_role": "学生",
        }

    def fake_reply(settings, dialogue, history):
        reply_calls.append(
            {
                "dialogue": dict(dialogue),
                "history": [dict(item) for item in history],
            }
        )
        return {
            "reply": "Sure. Here is your book.",
            "reply_zh": "好的。这是你的书。",
            "corrections": [
                {
                    "original": "I want borrow",
                    "corrected": "I want to borrow",
                    "why": "want to do something",
                }
            ],
            "suggestions": ["Thank you very much."],
        }

    monkeypatch.setattr(ai, "make_dialogue_opening", fake_opening)
    monkeypatch.setattr(ai, "make_dialogue_reply", fake_reply)

    blank_topic = api.post("/api/dialogues", json={"topic": "   "})
    assert blank_topic.status_code == 400
    assert blank_topic.json()["detail"] == "请填写情景主题。"

    created = api.post(
        "/api/dialogues",
        json={
            "topic": " 图书馆 ",
            "scenario": " 在借阅台 ",
            "level": "B1",
            "ai_role": "",
            "user_role": "",
        },
    )
    assert created.status_code == 200, created.text
    dialogue = created.json()["dialogue"]
    dialogue_id = dialogue["id"]
    assert dialogue["topic"] == "图书馆"
    assert dialogue["scenario"] == "在借阅台"
    assert dialogue["level"] == "B1"
    assert dialogue["ai_role"] == "图书管理员"
    assert dialogue["user_role"] == "学生"
    assert len(dialogue["messages"]) == 1
    opening = dialogue["messages"][0]
    assert opening["role"] == "assistant"
    assert opening["content"] == opening_reply
    assert opening["extra"]["reply_zh"] == "早上好！今天我能帮你什么？"
    assert opening["extra"]["suggestions"] == ["I would like to borrow a book."]
    assert opening_calls == [
        {"topic": "图书馆", "scenario": "在借阅台", "level": "B1", "ai_role": "", "user_role": ""}
    ]

    listed = api.get("/api/dialogues").json()["dialogues"]
    assert len(listed) == 1
    assert listed[0]["id"] == dialogue_id
    assert listed[0]["message_count"] == 1

    blank_message = api.post(
        "/api/dialogues/" + dialogue_id + "/messages",
        json={"content": "   "},
    )
    assert blank_message.status_code == 400
    assert blank_message.json()["detail"] == "请输入你想说的英文。"

    replied = api.post(
        "/api/dialogues/" + dialogue_id + "/messages",
        json={"content": " I want borrow a book. "},
    )
    assert replied.status_code == 200, replied.text
    updated = replied.json()["dialogue"]
    messages = updated["messages"]
    assert [message["role"] for message in messages] == ["assistant", "user", "assistant"]
    assert messages[1]["content"] == "I want borrow a book."
    assert messages[1]["extra"] == {}
    assert messages[2]["content"] == "Sure. Here is your book."
    assert messages[2]["extra"]["reply_zh"] == "好的。这是你的书。"
    assert messages[2]["extra"]["corrections"] == [
        {
            "original": "I want borrow",
            "corrected": "I want to borrow",
            "why": "want to do something",
        }
    ]
    assert len(reply_calls) == 1
    captured_dialogue = reply_calls[0]["dialogue"]
    assert captured_dialogue["topic"] == "图书馆"
    assert captured_dialogue["scenario"] == "在借阅台"
    assert captured_dialogue["level"] == "B1"
    assert captured_dialogue["ai_role"] == "图书管理员"
    assert captured_dialogue["user_role"] == "学生"
    assert reply_calls[0]["history"] == [
        {"role": "assistant", "content": opening_reply},
        {"role": "user", "content": "I want borrow a book."},
    ]

    listed_after = api.get("/api/dialogues").json()["dialogues"]
    assert listed_after[0]["message_count"] == 3
    detail = api.get("/api/dialogues/" + dialogue_id).json()["dialogue"]
    assert len(detail["messages"]) == 3

    assert api.delete("/api/dialogues/" + dialogue_id).json() == {"ok": True}
    assert api.get("/api/dialogues/" + dialogue_id).status_code == 404
    assert api.get("/api/dialogues").json()["dialogues"] == []


def test_notes_crud_linking_validation_and_document_deletion(api):
    created = api.post("/api/notes", json={"title": "  ", "content": "第一条记事"})
    assert created.status_code == 200, created.text
    note = created.json()["note"]
    note_id = note["id"]
    assert note["title"] == "未命名记事"
    assert note["content"] == "第一条记事"
    assert note["doc_id"] is None
    assert note["doc_title"] == ""

    assert api.get("/api/stats").json()["notes"] == 1
    assert api.get("/api/notes").json()["notes"][0]["id"] == note_id

    doc = upload_text(api)
    linked = api.put(
        "/api/notes/" + note_id,
        json={"title": "  关联\n资料  ", "doc_id": doc["id"]},
    )
    assert linked.status_code == 200, linked.text
    linked_note = linked.json()["note"]
    assert linked_note["title"] == "关联 资料"
    assert linked_note["content"] == "第一条记事"
    assert linked_note["doc_id"] == doc["id"]
    assert linked_note["doc_title"] == doc["title"]

    standalone = api.post(
        "/api/notes", json={"title": "独立记事", "content": "不关联资料"}
    )
    assert standalone.status_code == 200, standalone.text
    standalone_id = standalone.json()["note"]["id"]
    assert standalone.json()["note"]["doc_id"] is None
    assert {item["id"] for item in api.get("/api/notes").json()["notes"]} == {
        note_id,
        standalone_id,
    }

    unlinked = api.put("/api/notes/" + note_id, json={"doc_id": None})
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["note"]["doc_id"] is None
    assert unlinked.json()["note"]["doc_title"] == ""
    assert unlinked.json()["note"]["content"] == "第一条记事"

    missing_doc = api.put(
        "/api/notes/" + note_id, json={"doc_id": "missing-document"}
    )
    assert missing_doc.status_code == 400
    assert "链接的资料不存在" in missing_doc.json()["detail"]

    too_long_title = api.put(
        "/api/notes/" + note_id, json={"title": "长" * 201}
    )
    assert too_long_title.status_code == 422
    too_long_content = api.put(
        "/api/notes/" + note_id, json={"content": "字" * 50001}
    )
    assert too_long_content.status_code == 422
    assert api.get("/api/notes/" + note_id).json()["note"]["title"] == "关联 资料"

    linked_again = api.put(
        "/api/notes/" + note_id, json={"doc_id": doc["id"]}
    )
    assert linked_again.status_code == 200, linked_again.text
    assert api.delete("/api/documents/" + doc["id"]).status_code == 200
    after_delete = api.get("/api/notes/" + note_id).json()["note"]
    assert after_delete["id"] == note_id
    assert after_delete["doc_id"] is None
    assert after_delete["doc_title"] == ""
    assert after_delete["content"] == "第一条记事"

    assert api.get("/api/notes/nope").status_code == 404
    assert api.put("/api/notes/nope", json={"title": "x"}).status_code == 404
    assert api.delete("/api/notes/nope").status_code == 404
    assert api.delete("/api/notes/" + standalone_id).json() == {"ok": True}
    assert api.get("/api/notes/" + standalone_id).status_code == 404
    assert api.get("/api/notes").json()["notes"][0]["id"] == note_id
    assert api.get("/api/stats").json()["notes"] == 1


def test_ai_settings_about_card_has_author_and_download_site(api):
    home = api.get("/")
    assert home.status_code == 200
    assert "关于知页" in home.text
    assert "任君言" in home.text
    assert "91494020253" in home.text
    assert "https://wa366.github.io/zhiye-download/" in home.text
    assert "官方下载网站" in home.text
    assert home.text.index("关于知页") > home.text.index('id="settings-form"')
