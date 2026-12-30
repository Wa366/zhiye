"""Tests for bulk ZIP exports of notes and mind maps."""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree

from tests.helpers import upload_text
from zhiye import exports


FIXED_NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
SVG_NS = "{http://www.w3.org/2000/svg}"


def _read_zip(data: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(data))


def test_safe_segment_cleans_cross_platform_names():
    assert exports._safe_segment("  a\tb\nc  ", "未命名") == "a b c"
    assert exports._safe_segment("A/B?*", "未命名") == "A_B__"
    assert exports._safe_segment("CON", "未命名") == "_CON"
    assert exports._safe_segment("...", "未命名") == "未命名"
    assert exports._safe_segment("长" * 200, "未命名") == "长" * 80


def test_build_notes_zip_groups_linked_and_unlinked_with_unique_files():
    notes = [
        {
            "id": "n1",
            "title": "第一条",
            "content": "内容一\n第二行",
            "doc_id": "d1",
            "doc_title": "细胞呼吸",
            "created_at": "2026-01-01T09:00:00+08:00",
            "updated_at": "2026-01-02T09:00:00+08:00",
        },
        {
            "id": "n2",
            "title": "第一条",
            "content": "内容二",
            "doc_id": "d1",
            "doc_title": "细胞呼吸",
            "created_at": "2026-01-01T10:00:00+08:00",
            "updated_at": "2026-01-03T10:00:00+08:00",
        },
        {
            "id": "n3",
            "title": "第二个",
            "content": "内容三",
            "doc_id": "d2",
            "doc_title": "同名资料",
            "created_at": "2026-01-01T11:00:00+08:00",
            "updated_at": "2026-01-03T11:00:00+08:00",
        },
        {
            "id": "n4",
            "title": "第三个",
            "content": "内容四",
            "doc_id": "d3",
            "doc_title": "同名资料",
            "created_at": "2026-01-01T12:00:00+08:00",
            "updated_at": "2026-01-03T12:00:00+08:00",
        },
        {
            "id": "n5",
            "title": "A/B?",
            "content": "独立一",
            "doc_id": None,
            "doc_title": "",
            "created_at": "2026-01-01T13:00:00+08:00",
            "updated_at": "2026-01-03T13:00:00+08:00",
        },
        {
            "id": "n6",
            "title": "CON",
            "content": "独立二",
            "doc_id": None,
            "doc_title": "",
            "created_at": "2026-01-01T14:00:00+08:00",
            "updated_at": "2026-01-03T14:00:00+08:00",
        },
        {
            "id": "n7",
            "title": "...",
            "content": "",
            "doc_id": None,
            "doc_title": "",
            "created_at": "2026-01-01T15:00:00+08:00",
            "updated_at": "2026-01-03T15:00:00+08:00",
        },
    ]
    data = exports.build_notes_zip(notes, now=FIXED_NOW)
    with _read_zip(data) as archive:
        names = set(archive.namelist())
        assert names == {
            "记事本/记事本索引.txt",
            "记事本/按资料分类/细胞呼吸/第一条.txt",
            "记事本/按资料分类/细胞呼吸/第一条 (2).txt",
            "记事本/按资料分类/同名资料/第二个.txt",
            "记事本/按资料分类/同名资料 (2)/第三个.txt",
            "记事本/未关联资料/A_B_.txt",
            "记事本/未关联资料/_CON.txt",
            "记事本/未关联资料/未命名记事.txt",
        }
        assert all(name.endswith(".txt") for name in names)
        index = archive.read("记事本/记事本索引.txt").decode("utf-8")
        assert "记事总数：7" in index
        assert "关联资料：3 份（4 条记事）" in index
        assert "未关联资料：3 条记事" in index
        assert "细胞呼吸（2 条）" in index
        assert "同名资料（1 条）" in index
        assert "未关联资料（3 条）" in index
        assert "# 记事本索引" not in index
        assert "## " not in index
        assert "### " not in index

        latest = archive.read("记事本/按资料分类/细胞呼吸/第一条.txt").decode("utf-8")
        older = archive.read(
            "记事本/按资料分类/细胞呼吸/第一条 (2).txt"
        ).decode("utf-8")
        assert latest.startswith("标题：第一条\n\n关联资料：细胞呼吸\n")
        assert "内容二" in latest
        assert "内容一" in older
        assert "关联资料：细胞呼吸" in older
        assert "原记事 ID：n1" in older
        assert "第二行" in older
        assert "# 第一条" not in older
        assert "- 关联资料：" not in older

        unlinked = archive.read("记事本/未关联资料/未命名记事.txt").decode("utf-8")
        assert "关联资料：未关联资料" in unlinked
        assert "（无正文）" in unlinked


def test_build_mindmaps_zip_renders_svg_and_outline():
    nodes = [
        {"id": "root", "parent_id": None, "text": "细胞呼吸 <总览>", "color": "green", "x": 10, "y": 20},
        {"id": "a", "parent_id": "root", "text": "有氧呼吸 & 线粒体", "color": "blue", "x": 260, "y": 100},
        {"id": "b", "parent_id": "root", "text": "无氧呼吸", "color": "red", "x": 260, "y": 220},
        {"id": "bad", "parent_id": "missing", "text": "孤立节点", "color": "not-a-color", "x": 260, "y": 320},
    ]
    mindmaps = [
        {
            "doc_id": "d1",
            "doc_title": "资料 <A&B>",
            "title": '导图 "一"',
            "nodes": nodes,
            "source": "ai",
            "created_at": "2026-01-01T09:00:00+08:00",
            "updated_at": "2026-01-02T09:00:00+08:00",
        }
    ]
    data = exports.build_mindmaps_zip(mindmaps, now=FIXED_NOW)
    with _read_zip(data) as archive:
        names = set(archive.namelist())
        folder = "知识导图/资料 _A&B_"
        assert names == {
            "知识导图/知识导图索引.md",
            folder + '/导图 _一_.svg',
            folder + "/导图 _一_.md",
        }
        svg = archive.read(folder + "/导图 _一_.svg").decode("utf-8")
        root = ElementTree.fromstring(svg.encode("utf-8"))
        assert root.tag == SVG_NS + "svg"
        assert root.find(SVG_NS + "title").text == '导图 "一" · 资料 <A&B>'
        text = "".join(root.itertext())
        assert "细胞呼吸 <总览>" in text
        assert "有氧呼吸 & 线粒体" in text
        assert "孤立节点" in text
        assert "#4d7b59" in svg
        assert "#e3edf3" in svg
        assert "#f6e2dc" in svg
        assert "#e4efe5" in svg
        assert 'rx="14"' in svg
        assert 'stroke-width="2.2"' in svg
        assert "<path " in svg
        assert "viewBox=" in svg

        markdown = archive.read(folder + "/导图 _一_.md").decode("utf-8")
        assert "# 导图 \"一\"" in markdown
        assert "- 关联资料：资料 <A&B>" in markdown
        assert "- 导图来源：AI 生成" in markdown
        assert "- 节点数量：4" in markdown
        assert "- 细胞呼吸 <总览>" in markdown
        assert "  - 有氧呼吸 & 线粒体" in markdown
        assert "  - 无氧呼吸" in markdown
        assert "- 孤立节点" in markdown

        index = archive.read("知识导图/知识导图索引.md").decode("utf-8")
        assert "- 导图数量：1" in index
        assert '导图：导图 "一"' in index
        assert "来源：AI 生成；节点：4 个" in index


def test_empty_exports_still_return_valid_zip():
    for builder, index_name, phrase in (
        (exports.build_notes_zip, "记事本/记事本索引.txt", "当前没有可以导出的记事。"),
        (exports.build_mindmaps_zip, "知识导图/知识导图索引.md", "当前没有可以导出的知识导图。"),
    ):
        with _read_zip(builder([], now=FIXED_NOW)) as archive:
            assert archive.namelist() == [index_name]
            assert phrase in archive.read(index_name).decode("utf-8")


def test_notes_export_api_returns_grouped_zip(api):
    doc = upload_text(api, filename="细胞呼吸.txt")
    first = api.post(
        "/api/notes",
        json={"title": "课堂笔记", "content": "有氧呼吸的主要场所是线粒体。", "doc_id": doc["id"]},
    )
    assert first.status_code == 200, first.text
    second = api.post(
        "/api/notes",
        json={"title": "复习要点", "content": "无氧呼吸不需要氧气。", "doc_id": doc["id"]},
    )
    assert second.status_code == 200, second.text
    standalone = api.post(
        "/api/notes", json={"title": "独立记事", "content": "不关联资料"}
    )
    assert standalone.status_code == 200, standalone.text

    response = api.get("/api/notes/export.zip")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    disposition = response.headers["content-disposition"]
    assert "attachment;" in disposition
    assert "filename=notes.zip" in disposition
    assert "filename*=UTF-8''%E7%9F%A5%E9%A1%B5-" in disposition

    with _read_zip(response.content) as archive:
        names = set(archive.namelist())
        folder = "记事本/按资料分类/" + doc["title"]
        assert names == {
            "记事本/记事本索引.txt",
            folder + "/课堂笔记.txt",
            folder + "/复习要点.txt",
            "记事本/未关联资料/独立记事.txt",
        }
        index = archive.read("记事本/记事本索引.txt").decode("utf-8")
        assert doc["title"] + "（2 条）" in index
        assert "独立记事" in index

    # The export route must win over the /api/notes/{note_id} route.
    assert api.get("/api/notes/" + first.json()["note"]["id"]).status_code == 200


def test_mindmaps_export_api_returns_svg_and_markdown(api):
    doc = upload_text(api)
    nodes = [
        {"id": "root", "parent_id": None, "text": "细胞呼吸", "color": "green", "x": 10, "y": 20},
        {"id": "a", "parent_id": "root", "text": "有氧呼吸", "color": "blue", "x": 260, "y": 100},
        {"id": "b", "parent_id": "root", "text": "无氧呼吸", "color": "amber", "x": 260, "y": 220},
    ]
    saved = api.put(
        "/api/documents/" + doc["id"] + "/mindmap",
        json={"title": "测试导图", "nodes": nodes, "source": "manual"},
    )
    assert saved.status_code == 200, saved.text

    response = api.get("/api/mindmaps/export.zip")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    disposition = response.headers["content-disposition"]
    assert "filename=mindmaps.zip" in disposition
    assert "filename*=UTF-8''%E7%9F%A5%E9%A1%B5-" in disposition
    folder = "知识导图/" + doc["title"]
    with _read_zip(response.content) as archive:
        assert set(archive.namelist()) == {
            "知识导图/知识导图索引.md",
            folder + "/测试导图.svg",
            folder + "/测试导图.md",
        }
        svg = archive.read(folder + "/测试导图.svg").decode("utf-8")
        root = ElementTree.fromstring(svg.encode("utf-8"))
        assert root.tag == SVG_NS + "svg"
        assert "细胞呼吸" in "".join(root.itertext())
        markdown = archive.read(folder + "/测试导图.md").decode("utf-8")
        assert "# 测试导图" in markdown
        assert "- 关联资料：" + doc["title"] in markdown
        assert "- 导图来源：手动整理" in markdown
        assert "- 细胞呼吸" in markdown
        assert "  - 有氧呼吸" in markdown

    # The mind map itself remains available through the existing route.
    loaded = api.get("/api/documents/" + doc["id"] + "/mindmap")
    assert loaded.status_code == 200
    assert loaded.json()["mindmap"]["title"] == "测试导图"


def test_android_client_downloads_batch_zips():
    root = Path(__file__).resolve().parents[1]
    source = (
        root
        / "android"
        / "app"
        / "src"
        / "main"
        / "java"
        / "com"
        / "zhiye"
        / "app"
        / "MainActivity.java"
    ).read_text(encoding="utf-8")
    assert 'NOTES_ZIP_NAME = "知页-记事本.zip"' in source
    assert 'MINDMAP_ZIP_NAME = "知页-知识导图.zip"' in source
    assert "private String zipExportName(String path)" in source
    assert 'path.endsWith("/export.zip")' in source
    assert 'path.startsWith("/api/notes/")' in source
    assert 'path.startsWith("/api/mindmaps/")' in source
    assert 'beginDownload(uri.toString(), null, "application/zip", zipName)' in source
    assert 'path.endsWith("/export")' in source
    assert '"text/markdown"' in source
