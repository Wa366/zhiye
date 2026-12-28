"""Tests for LAN synchronization: merge rules, local API and end-to-end sync."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.helpers import upload_text
from zhiye import db, sync

PROJECT_ROOT = Path(__file__).resolve().parents[1]
QUESTION_TEXT = "细胞呼吸的主要场所是哪里？"
TEMP_TEXT = "临时资料\n\n这条资料会被删除，用来验证墓碑。"


def _snapshot(tables=None, tombstones=None):
    all_tables = {name: [] for name in sync.TABLE_ORDER}
    if tables:
        all_tables.update(tables)
    return {
        "protocol": sync.PROTOCOL_VERSION,
        "tables": all_tables,
        "tombstones": list(tombstones or []),
    }


def _doc(doc_id, **extra):
    row = {
        "id": doc_id,
        "title": "文档",
        "filename": doc_id + ".txt",
        "ext": ".txt",
        "size": 2,
        "format": "txt",
        "blocks_json": "[]",
        "outline_json": "[]",
        "meta_json": "{}",
        "char_count": 2,
        "progress": 0.0,
        "furthest_progress": 0.0,
        "created_at": "2026-01-01T00:00:00",
        "last_opened_at": None,
        "folder_id": None,
        "source_hash": "a" * 64,
        "updated_at": "2026-01-01T00:00:00",
    }
    row.update(extra)
    return row


def _folder(folder_id, name, created):
    return {
        "id": folder_id,
        "name": name,
        "created_at": created,
        "updated_at": created,
    }


def _question(question_id, created):
    return {
        "id": question_id,
        "doc_id": None,
        "fingerprint": "shared-fingerprint",
        "created_at": created,
    }


def _attempt(attempt_id, question_id):
    return {
        "id": attempt_id,
        "question_id": question_id,
        "answer": "A",
        "correct": 1,
        "created_at": "2026-01-01T00:00:00",
    }


def _note(note_id, title, updated, *, doc_id=None, content="记事内容"):
    return {
        "id": note_id,
        "title": title,
        "content": content,
        "doc_id": doc_id,
        "created_at": "2026-01-01T00:00:00",
        "updated_at": updated,
    }


def _seed_question(doc_id):
    inserted = db.insert_questions(
        [
            {
                "type": "single_choice",
                "question": QUESTION_TEXT,
                "options": ["线粒体", "细胞核"],
                "answer": "A",
                "explanation": "有氧呼吸主要在线粒体中进行。",
            }
        ],
        doc_id=doc_id,
        source_title="同步题",
        origin="manual",
    )
    assert inserted
    db.record_attempt(inserted[0]["id"], "A", True)
    return inserted[0]["id"]


def test_sync_info_and_local_host_lifecycle(api):
    initial = api.get("/api/sync/info")
    assert initial.status_code == 200, initial.text
    info = initial.json()
    assert info["protocol"] == sync.PROTOCOL_VERSION
    assert info["host"]["running"] is False
    assert info["host"]["port"] is None
    assert info["stats"] == {
        "documents": 0,
        "annotations": 0,
        "mindmaps": 0,
        "questions": 0,
        "notes": 0,
    }

    try:
        started = api.post("/api/sync/host/start", json={"port": 0})
        assert started.status_code == 200, started.text
        host = started.json()
        assert host["running"] is True
        assert host["port"] > 0
        assert len(host["code"]) == 9
        port = host["port"]
        code = host["code"]

        refreshed = api.post("/api/sync/host/refresh")
        assert refreshed.status_code == 200, refreshed.text
        new_code = refreshed.json()["code"]
        assert new_code != code
        assert len(new_code) == 9

        wrong = api.post(
            "/api/sync/connect",
            json={"url": f"http://127.0.0.1:{port}", "code": "ZZZZ-ZZZZ"},
        )
        assert wrong.status_code == 400
        assert "配对码" in wrong.json()["detail"]

        own = api.post(
            "/api/sync/connect",
            json={"url": f"http://127.0.0.1:{port}", "code": new_code},
        )
        assert own.status_code == 400
        assert "本机" in own.json()["detail"]
    finally:
        stopped = api.post("/api/sync/host/stop")
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["running"] is False
    assert api.get("/api/sync/info").json()["host"]["running"] is False


def test_merge_keeps_newer_metadata_and_newer_progress_separately():
    left = _snapshot(
        {
            "documents": [
                _doc(
                    "d1",
                    title="本机新标题",
                    updated_at="2026-01-03T00:00:00",
                    last_opened_at="2026-01-01T00:00:00",
                    progress=0.1,
                    furthest_progress=0.1,
                )
            ]
        }
    )
    right = _snapshot(
        {
            "documents": [
                _doc(
                    "d1",
                    title="另一台旧标题",
                    updated_at="2026-01-01T00:00:00",
                    last_opened_at="2026-01-04T00:00:00",
                    progress=0.8,
                    furthest_progress=0.6,
                )
            ]
        }
    )

    merged = sync.merge_snapshots(left, right)
    document = merged["tables"]["documents"][0]
    assert document["title"] == "本机新标题"
    assert document["progress"] == pytest.approx(0.8)
    assert document["last_opened_at"] == "2026-01-04T00:00:00"
    assert document["furthest_progress"] == pytest.approx(0.6)
    assert sync.merge_snapshots(right, left)["tables"] == merged["tables"]


def test_merge_dedupes_folders_case_insensitively_and_remaps_documents():
    left = _snapshot(
        {
            "folders": [_folder("f1", "English", "2026-01-01T00:00:00")],
            "documents": [_doc("d1", folder_id="f1")],
        }
    )
    right = _snapshot(
        {
            "folders": [_folder("f2", "english", "2026-01-02T00:00:00")],
            "documents": [_doc("d2", folder_id="f2")],
        }
    )

    merged = sync.merge_snapshots(left, right)
    assert [row["id"] for row in merged["tables"]["folders"]] == ["f1"]
    assert merged["tables"]["folders"][0]["name"] == "English"
    documents = {row["id"]: row for row in merged["tables"]["documents"]}
    assert documents["d1"]["folder_id"] == "f1"
    assert documents["d2"]["folder_id"] == "f1"
    tombstones = {(item["kind"], item["id"]) for item in merged["tombstones"]}
    assert ("folders", "f2") in tombstones
    assert sync.merge_snapshots(right, left)["tables"] == merged["tables"]


def test_merge_dedupes_questions_and_remaps_attempts():
    left = _snapshot(
        {
            "questions": [_question("q1", "2026-01-01T00:00:00")],
            "attempts": [_attempt("a1", "q1")],
        }
    )
    right = _snapshot(
        {
            "questions": [_question("q2", "2026-01-02T00:00:00")],
            "attempts": [_attempt("a2", "q2")],
        }
    )

    merged = sync.merge_snapshots(left, right)
    assert [row["id"] for row in merged["tables"]["questions"]] == ["q1"]
    attempts = {row["id"]: row for row in merged["tables"]["attempts"]}
    assert attempts["a1"]["question_id"] == "q1"
    assert attempts["a2"]["question_id"] == "q1"
    tombstones = {(item["kind"], item["id"]) for item in merged["tombstones"]}
    assert ("questions", "q2") in tombstones
    assert sync.merge_snapshots(right, left)["tables"] == merged["tables"]


def test_merge_tombstone_wins_and_drops_children_of_deleted_document():
    annotation = {
        "id": "a1",
        "doc_id": "d1",
        "block_id": "b1",
        "start_offset": 0,
        "end_offset": 1,
        "quote": "文",
        "note": "",
        "color": "red",
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
    }
    mindmap = {
        "doc_id": "d1",
        "title": "导图",
        "nodes_json": "[]",
        "source": "manual",
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
    }
    left = _snapshot(
        {
            "documents": [_doc("d1"), _doc("d2")],
            "annotations": [
                annotation,
                {**annotation, "id": "a2", "doc_id": "d2"},
            ],
            "mindmaps": [mindmap, {**mindmap, "doc_id": "d2"}],
        }
    )
    right = _snapshot(
        tombstones=[
            {
                "kind": "documents",
                "id": "d1",
                "deleted_at": "2026-01-05T00:00:00",
            }
        ]
    )

    merged = sync.merge_snapshots(left, right)
    assert [row["id"] for row in merged["tables"]["documents"]] == ["d2"]
    assert [row["id"] for row in merged["tables"]["annotations"]] == ["a2"]
    assert [row["doc_id"] for row in merged["tables"]["mindmaps"]] == ["d2"]
    tombstones = {(item["kind"], item["id"]) for item in merged["tombstones"]}
    assert ("documents", "d1") in tombstones
    assert sync.merge_snapshots(right, left)["tables"] == merged["tables"]


def test_merge_notes_last_write_wins_and_respects_tombstones():
    left = _snapshot(
        {
            "notes": [
                _note("n1", "旧标题", "2026-01-01T00:00:00"),
                _note("n2", "本机较新", "2026-01-04T00:00:00"),
                _note("n3", "已删除", "2026-01-02T00:00:00"),
            ]
        },
        tombstones=[
            {
                "kind": "notes",
                "id": "n3",
                "deleted_at": "2026-01-05T00:00:00",
            }
        ],
    )
    right = _snapshot(
        {
            "notes": [
                _note("n1", "另一台新标题", "2026-01-03T00:00:00"),
                _note("n2", "另一台旧内容", "2026-01-02T00:00:00"),
                _note("n3", "另一端也还有", "2026-01-06T00:00:00"),
            ]
        }
    )

    merged = sync.merge_snapshots(left, right)
    notes = {row["id"]: row for row in merged["tables"]["notes"]}
    assert set(notes) == {"n1", "n2"}
    assert notes["n1"]["title"] == "另一台新标题"
    assert notes["n2"]["title"] == "本机较新"
    tombstones = {(item["kind"], item["id"]) for item in merged["tombstones"]}
    assert ("notes", "n3") in tombstones
    assert sync.merge_snapshots(right, left)["tables"] == merged["tables"]


def test_merge_note_survives_when_linked_document_is_deleted():
    left = _snapshot(
        {
            "documents": [_doc("d1")],
            "notes": [
                _note("n1", "关联记事", "2026-01-02T00:00:00", doc_id="d1"),
                _note("n2", "独立记事", "2026-01-01T00:00:00"),
            ],
        }
    )
    right = _snapshot(
        tombstones=[
            {
                "kind": "documents",
                "id": "d1",
                "deleted_at": "2026-01-03T00:00:00",
            }
        ]
    )

    merged = sync.merge_snapshots(left, right)
    assert merged["tables"]["documents"] == []
    notes = {row["id"]: row for row in merged["tables"]["notes"]}
    assert set(notes) == {"n1", "n2"}
    assert notes["n1"]["doc_id"] is None
    assert notes["n1"]["title"] == "关联记事"
    assert notes["n2"]["doc_id"] is None
    assert sync.merge_snapshots(right, left)["tables"] == merged["tables"]


def test_deleted_note_is_recorded_for_future_sync(api):
    created = api.post(
        "/api/notes",
        json={"title": "待删除记事", "content": "删除后不能因同步复活。"},
    )
    assert created.status_code == 200, created.text
    note_id = created.json()["note"]["id"]
    assert api.delete("/api/notes/" + note_id).status_code == 200

    snapshot = sync.build_snapshot()
    tombstones = {(item["kind"], item["id"]) for item in snapshot["tombstones"]}
    assert ("notes", note_id) in tombstones
    assert all(row["id"] != note_id for row in snapshot["tables"]["notes"])


def test_sync_end_to_end_between_two_data_directories(api, tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_DEVICE_NAME", "设备A")
    a_text = "A端资料\n\n这是 A 端上传的正文，用于验证双端同步。"
    b_text = "B端资料\n\n这是 B 端上传的正文，用于验证双端同步。"

    doc_a = upload_text(api, text=a_text, filename="A端资料.txt")
    doc_a_id = doc_a["id"]
    folder_a = api.post("/api/folders", json={"name": "同步测试"})
    assert folder_a.status_code == 200, folder_a.text
    folder_a_id = folder_a.json()["folder"]["id"]
    moved = api.patch(
        "/api/documents/" + doc_a_id + "/folder",
        json={"folder_id": folder_a_id},
    )
    assert moved.status_code == 200, moved.text
    detail = api.get("/api/documents/" + doc_a_id).json()["document"]
    block = next(item for item in detail["blocks"] if item.get("text"))
    annotated = api.post(
        "/api/documents/" + doc_a_id + "/annotations",
        json={
            "block_id": block["id"],
            "start": 0,
            "end": min(5, len(block["text"])),
            "note": "A端批注",
            "color": "red",
        },
    )
    assert annotated.status_code == 200, annotated.text
    mindmap = api.put(
        "/api/documents/" + doc_a_id + "/mindmap",
        json={
            "title": "A端资料导图",
            "nodes": [
                {
                    "id": "root",
                    "parent_id": None,
                    "text": "A端资料",
                    "color": "green",
                    "x": 0,
                    "y": 0,
                }
            ],
            "source": "manual",
        },
    )
    assert mindmap.status_code == 200, mindmap.text
    progress = api.post(
        "/api/documents/" + doc_a_id + "/progress",
        json={"progress": 0.33, "furthest_progress": 0.66},
    )
    assert progress.status_code == 200, progress.text
    _seed_question(doc_a_id)
    note_a = api.post(
        "/api/notes",
        json={
            "title": "A端资料笔记",
            "content": "关联 A 端资料的记事。",
            "doc_id": doc_a_id,
        },
    )
    assert note_a.status_code == 200, note_a.text

    temp = upload_text(api, text=TEMP_TEXT, filename="临时资料.txt")
    assert api.delete("/api/documents/" + temp["id"]).status_code == 200

    try:
        started = api.post("/api/sync/host/start", json={"port": 0})
        assert started.status_code == 200, started.text
        host = started.json()
        port = host["port"]
        code = host["code"]

        script = r'''
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from zhiye import db, sync
from zhiye.web import app

b_text = "B端资料\n\n这是 B 端上传的正文，用于验证双端同步。"
with TestClient(app) as client:
    response = client.post(
        "/api/documents",
        files={"file": ("B端资料.txt", b_text.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    doc_id = response.json()["document"]["id"]

    folder = client.post("/api/folders", json={"name": "同步测试"})
    assert folder.status_code == 200, folder.text
    folder_id = folder.json()["folder"]["id"]
    moved = client.patch(
        "/api/documents/" + doc_id + "/folder",
        json={"folder_id": folder_id},
    )
    assert moved.status_code == 200, moved.text

    detail = client.get("/api/documents/" + doc_id).json()["document"]
    block = next(item for item in detail["blocks"] if item.get("text"))
    annotated = client.post(
        "/api/documents/" + doc_id + "/annotations",
        json={
            "block_id": block["id"],
            "start": 0,
            "end": min(5, len(block["text"])),
            "note": "B端批注",
            "color": "red",
        },
    )
    assert annotated.status_code == 200, annotated.text
    mindmap = client.put(
        "/api/documents/" + doc_id + "/mindmap",
        json={
            "title": "B端资料导图",
            "nodes": [
                {
                    "id": "root",
                    "parent_id": None,
                    "text": "B端资料",
                    "color": "green",
                    "x": 0,
                    "y": 0,
                }
            ],
            "source": "manual",
        },
    )
    assert mindmap.status_code == 200, mindmap.text
    progress = client.post(
        "/api/documents/" + doc_id + "/progress",
        json={"progress": 0.33, "furthest_progress": 0.66},
    )
    assert progress.status_code == 200, progress.text

    inserted = db.insert_questions(
        [
            {
                "type": "single_choice",
                "question": "细胞呼吸的主要场所是哪里？",
                "options": ["线粒体", "细胞核"],
                "answer": "A",
                "explanation": "有氧呼吸主要在线粒体中进行。",
            }
        ],
        doc_id=doc_id,
        source_title="同步题",
        origin="manual",
    )
    assert inserted
    db.record_attempt(inserted[0]["id"], "A", True)

    note = client.post(
        "/api/notes",
        json={
            "title": "B端独立记事",
            "content": "B 端独立记事内容。",
            "doc_id": None,
        },
    )
    assert note.status_code == 200, note.text

    temp = client.post(
        "/api/documents",
        files={"file": ("临时资料.txt", "临时资料\n\n这条资料会被删除，用来验证墓碑。".encode("utf-8"), "text/plain")},
    )
    assert temp.status_code == 200, temp.text
    assert client.delete("/api/documents/" + temp.json()["document"]["id"]).status_code == 200

first = sync.run_sync(sys.argv[1], sys.argv[2])
second = sync.run_sync(sys.argv[1], sys.argv[2])

with TestClient(app) as client:
    docs = [
        {"id": item["id"], "title": item["title"]}
        for item in client.get("/api/documents").json()["documents"]
    ]
    folders = [
        {
            "id": item["id"],
            "name": item["name"],
            "count": item["document_count"],
        }
        for item in client.get("/api/folders").json()["folders"]
    ]
    questions = [
        {
            "attempts": item["attempts"],
            "correct_attempts": item["correct_attempts"],
        }
        for item in client.get("/api/questions").json()["questions"]
    ]
    annotations = []
    mindmaps = []
    for doc in docs:
        detail = client.get("/api/documents/" + doc["id"]).json()["document"]
        annotations.extend(
            {"doc_id": doc["id"], "note": ann["note"]}
            for ann in detail["annotations"]
        )
        mm = client.get("/api/documents/" + doc["id"] + "/mindmap").json()["mindmap"]
        if mm:
            mindmaps.append({"doc_id": doc["id"], "title": mm["title"]})
    notes = [
        {
            "title": item["title"],
            "content": item["content"],
            "doc_id": item["doc_id"],
            "doc_title": item["doc_title"],
        }
        for item in client.get("/api/notes").json()["notes"]
    ]

with db.connect() as conn:
    rows = conn.execute("SELECT title, path FROM documents").fetchall()
files = {row["title"]: Path(row["path"]).read_text(encoding="utf-8") for row in rows}

print("RESULT_JSON:" + json.dumps(
    {
        "first": first,
        "second": second,
        "docs": docs,
        "folders": folders,
        "questions": questions,
        "annotations": annotations,
        "mindmaps": mindmaps,
        "notes": notes,
        "files": files,
    },
    ensure_ascii=False,
))
'''
        env = os.environ.copy()
        env["ZHIYE_DATA_DIR"] = str(tmp_path / "data-b")
        env["ZHIYE_DEVICE_NAME"] = "设备B"
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-c",
                script,
                f"http://127.0.0.1:{port}",
                code,
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        assert result.returncode == 0, (
            "同步客户端子进程失败\nSTDOUT:\n" + result.stdout + "\nSTDERR:\n" + result.stderr
        )
        marker = "RESULT_JSON:"
        line = next(
            (item for item in reversed(result.stdout.splitlines()) if item.startswith(marker)),
            None,
        )
        assert line is not None, result.stdout
        payload = json.loads(line[len(marker):])

        first = payload["first"]
        second = payload["second"]
        assert first["peer"]["name"] == "设备A"
        assert first["summary"]["documents"] == 2
        assert first["summary"]["annotations"] == 2
        assert first["summary"]["mindmaps"] == 2
        assert first["summary"]["questions"] == 1
        assert first["summary"]["notes"] == 2
        assert first["summary"]["files_uploaded"] == 1
        assert first["summary"]["files_downloaded"] == 1
        assert second["summary"]["documents"] == 2
        assert second["summary"]["notes"] == 2
        assert second["summary"]["files_uploaded"] == 0
        assert second["summary"]["files_downloaded"] == 0

        assert {item["title"] for item in payload["docs"]} == {"A端资料", "B端资料"}
        assert len(payload["folders"]) == 1
        assert payload["folders"][0]["name"] == "同步测试"
        assert payload["folders"][0]["count"] == 2
        assert len(payload["questions"]) == 1
        assert payload["questions"][0]["attempts"] == 2
        assert payload["questions"][0]["correct_attempts"] == 2
        assert {item["note"] for item in payload["annotations"]} == {"A端批注", "B端批注"}
        assert {item["title"] for item in payload["mindmaps"]} == {"A端资料导图", "B端资料导图"}
        payload_notes = {item["title"]: item for item in payload["notes"]}
        assert set(payload_notes) == {"A端资料笔记", "B端独立记事"}
        assert payload_notes["A端资料笔记"]["doc_title"] == "A端资料"
        assert payload_notes["A端资料笔记"]["content"] == "关联 A 端资料的记事。"
        assert payload_notes["B端独立记事"]["doc_id"] is None
        assert payload_notes["B端独立记事"]["content"] == "B 端独立记事内容。"
        assert payload["files"]["A端资料"] == a_text
        assert payload["files"]["B端资料"] == b_text

        host_docs = {
            item["title"]: item
            for item in api.get("/api/documents").json()["documents"]
        }
        assert set(host_docs) == {"A端资料", "B端资料"}
        host_folders = api.get("/api/folders").json()["folders"]
        assert len(host_folders) == 1
        assert host_folders[0]["document_count"] == 2

        host_questions = api.get("/api/questions").json()["questions"]
        assert len(host_questions) == 1
        assert host_questions[0]["attempts"] == 2
        assert host_questions[0]["correct_attempts"] == 2

        for title, expected_note, expected_map in (
            ("A端资料", "A端批注", "A端资料导图"),
            ("B端资料", "B端批注", "B端资料导图"),
        ):
            host_doc = host_docs[title]
            detail = api.get("/api/documents/" + host_doc["id"]).json()["document"]
            assert detail["progress"] == pytest.approx(0.33)
            assert detail["furthest_progress"] == pytest.approx(0.66)
            assert detail["folder_id"] == host_folders[0]["id"]
            assert {item["note"] for item in detail["annotations"]} == {expected_note}
            mm = api.get("/api/documents/" + host_doc["id"] + "/mindmap").json()["mindmap"]
            assert mm["title"] == expected_map

        host_notes = {item["title"]: item for item in api.get("/api/notes").json()["notes"]}
        assert set(host_notes) == {"A端资料笔记", "B端独立记事"}
        assert host_notes["A端资料笔记"]["doc_id"] == host_docs["A端资料"]["id"]
        assert host_notes["A端资料笔记"]["doc_title"] == "A端资料"
        assert host_notes["A端资料笔记"]["content"] == "关联 A 端资料的记事。"
        assert host_notes["B端独立记事"]["doc_id"] is None
        assert host_notes["B端独立记事"]["doc_title"] == ""
        assert host_notes["B端独立记事"]["content"] == "B 端独立记事内容。"

        with db.connect() as conn:
            host_rows = conn.execute("SELECT title, path FROM documents").fetchall()
        host_files = {
            row["title"]: Path(row["path"]).read_text(encoding="utf-8")
            for row in host_rows
        }
        assert host_files["A端资料"] == a_text
        assert host_files["B端资料"] == b_text

        info = api.get("/api/sync/info").json()
        assert info["last_sync"]["role"] == "host"
        assert info["last_sync"]["peer"]["name"] == "设备B"
        assert info["stats"] == {
            "documents": 2,
            "annotations": 2,
            "mindmaps": 2,
            "questions": 1,
            "notes": 2,
        }
    finally:
        stopped = api.post("/api/sync/host/stop")
    assert stopped.status_code == 200, stopped.text
