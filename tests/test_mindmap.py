"""Tests for knowledge mindmap validation and AI generation."""
from __future__ import annotations

import pytest

from zhiye import ai, mindmap
from zhiye.config import DEFAULT_SETTINGS

BASE_SETTINGS = dict(
    DEFAULT_SETTINGS,
    api_key="sk-test-1234567890abcdef",
    base_url="https://api.example.com/v1",
    chat_model="test-model",
    translate_model="",
)


def node(node_id, parent_id, text="节点", color="green", x=0, y=0):
    return {
        "id": node_id,
        "parent_id": parent_id,
        "text": text,
        "color": color,
        "x": x,
        "y": y,
    }


def test_normalize_nodes_accepts_tree_and_puts_root_first():
    nodes = mindmap.normalize_nodes(
        [
            node("child", "root", "子节点", "blue", 200, 80),
            node("root", None, " 中心主题 ", "green", 10, 20),
            node("sibling", "root", "分支", "amber"),
        ]
    )
    assert [item["id"] for item in nodes] == ["root", "child", "sibling"]
    assert nodes[0]["text"] == "中心主题"
    assert nodes[1]["x"] == 200.0
    assert nodes[1]["y"] == 80.0


@pytest.mark.parametrize(
    "nodes, expected",
    [
        ([], "至少需要"),
        ([node("a", None), node("b", None)], "只能有一个根节点"),
        ([node("a", None), node("b", "missing")], "父节点无效"),
        ([node("a", None), node("a", "a")], "编号重复"),
        ([node("a", None), node("b", "a", color="pink")], "不支持的节点颜色"),
        ([node("a", None), node("b", "a", text="   ")], "文字不能为空"),
        ([node("a", None), node("b", "a", text="长" * 121)], "不能超过 120 字"),
        ([node("a", None), node("b", "c"), node("c", "b")], "断开的节点"),
        ([node("a", None, x=float("nan"))], "坐标无效"),
        ([node("a", None)] + [node(f"n{i}", "a") for i in range(200)], "最多支持 200 个节点"),
    ],
)
def test_normalize_nodes_rejects_invalid_trees(nodes, expected):
    with pytest.raises(ValueError, match=expected):
        mindmap.normalize_nodes(nodes)


def test_normalize_nodes_accepts_the_full_limit():
    nodes = [node("a", None)] + [node(f"n{i}", "a") for i in range(199)]
    normalized = mindmap.normalize_nodes(nodes)
    assert len(normalized) == 200


def test_generate_mindmap_flattens_tree_with_branch_colors(monkeypatch):
    payload = {
        "title": "细胞呼吸",
        "root": {
            "text": "细胞呼吸",
            "children": [
                {"text": "有氧呼吸", "children": [{"text": "场所", "children": []}]},
                {"text": "无氧呼吸", "children": []},
                {"text": "应用", "children": []},
            ],
        },
    }
    captured = {}

    def fake_ask_json(settings, messages, *, temperature=None, model=None):
        captured["messages"] = messages
        captured["temperature"] = temperature
        return payload

    monkeypatch.setattr(ai, "ask_json", fake_ask_json)
    doc = {
        "id": "doc-1",
        "title": "细胞呼吸讲义",
        "outline": [{"block_id": "b0", "title": "细胞呼吸", "kind": "heading", "level": 1}],
        "blocks": [
            {"id": "b0", "type": "heading", "text": "细胞呼吸"},
            {"id": "b1", "type": "page", "label": "第1页"},
            {"id": "b2", "type": "paragraph", "text": "有氧呼吸的场所是线粒体。"},
        ],
    }
    result = mindmap.generate_mindmap(BASE_SETTINGS, doc)
    assert result["title"] == "细胞呼吸"
    assert result["source"] == "ai"
    nodes = result["nodes"]
    assert [item["id"] for item in nodes] == ["n0", "n1", "n2", "n3", "n4"]
    assert [(item["text"], item["parent_id"]) for item in nodes] == [
        ("细胞呼吸", None),
        ("有氧呼吸", "n0"),
        ("无氧呼吸", "n0"),
        ("应用", "n0"),
        ("场所", "n1"),
    ]
    assert nodes[0]["color"] == "green"
    assert nodes[1]["color"] == "blue"
    assert nodes[2]["color"] == "amber"
    assert nodes[3]["color"] == "red"
    assert nodes[4]["color"] == "blue"
    assert all(item["x"] == 0 and item["y"] == 0 for item in nodes)
    assert len(captured["messages"]) == 2
    assert "细胞呼吸讲义" in captured["messages"][1]["content"]
    assert "有氧呼吸的场所是线粒体" in captured["messages"][1]["content"]
    assert "最多不能超过 200 个" in captured["messages"][1]["content"]
    assert "第1页" not in captured["messages"][1]["content"]
    assert result["truncated"] is False


def test_generate_mindmap_rejects_invalid_ai_payloads(monkeypatch):
    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: {"title": "缺少根"})
    with pytest.raises(ai.AIError, match="结构不完整"):
        mindmap.generate_mindmap(BASE_SETTINGS, {"title": "测试", "blocks": [], "outline": []})

    monkeypatch.setattr(
        ai,
        "ask_json",
        lambda *args, **kwargs: {"title": "只有一个", "root": {"text": "中心", "children": []}},
    )
    with pytest.raises(ai.AIError, match="内容太少"):
        mindmap.generate_mindmap(BASE_SETTINGS, {"title": "测试", "blocks": [], "outline": []})

    monkeypatch.setattr(
        ai,
        "ask_json",
        lambda *args, **kwargs: {
            "title": "坏结构",
            "root": {"text": "中心", "children": "不是列表"},
        },
    )
    with pytest.raises(ai.AIError, match="结构不正确"):
        mindmap.generate_mindmap(BASE_SETTINGS, {"title": "测试", "blocks": [], "outline": []})


def test_generate_mindmap_accepts_more_than_the_old_limit(monkeypatch):
    payload = {
        "title": "大导图",
        "root": {
            "text": "根",
            "children": [{"text": f"分支{i}", "children": []} for i in range(100)],
        },
    }
    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: payload)
    result = mindmap.generate_mindmap(
        BASE_SETTINGS, {"title": "大文档", "blocks": [], "outline": []}
    )
    assert len(result["nodes"]) == 101
    assert result["truncated"] is False


def test_generate_mindmap_trims_trees_over_the_limit(monkeypatch):
    payload = {
        "title": "超大导图",
        "root": {
            "text": "根",
            "children": [{"text": f"节点{i}", "children": []} for i in range(250)],
        },
    }
    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: payload)
    result = mindmap.generate_mindmap(
        BASE_SETTINGS, {"title": "大文档", "blocks": [], "outline": []}
    )
    assert len(result["nodes"]) == 200
    assert result["truncated"] is True
    normalized = mindmap.normalize_nodes(result["nodes"])
    assert len(normalized) == 200


def test_sample_text_uses_even_windows_and_skips_page_blocks():
    blocks = [
        {"type": "page", "text": "分页标记不要出现"},
        *[{"type": "paragraph", "text": f"段{i:05d}"} for i in range(5000)],
    ]
    excerpt = mindmap._sample_text(blocks, limit=600, windows=6)
    assert "段00000" in excerpt
    assert "段04999" in excerpt
    assert "分页标记不要出现" not in excerpt
    assert excerpt.count("……") == 5
