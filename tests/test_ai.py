"""Tests for JSON extraction, translation, question generation, and dialogue prompts."""
from __future__ import annotations

import pytest

from zhiye.config import DEFAULT_SETTINGS
from zhiye import ai

BASE_SETTINGS = dict(
    DEFAULT_SETTINGS,
    api_key="sk-test-1234567890abcdef",
    base_url="https://api.example.com/v1",
    chat_model="test-model",
    translate_model="",
)


def test_environment_variable_overrides_saved_key(monkeypatch):
    monkeypatch.setenv("ZHIYE_API_KEY", "env-secret")
    cfg = ai.effective_config(BASE_SETTINGS)
    assert cfg["api_key"] == "env-secret"
    assert ai.is_configured(BASE_SETTINGS) is True


def test_mask_key():
    assert ai.mask_key("") == ""
    assert ai.mask_key("12345678") == "••••••••"
    assert ai.mask_key("sk-1234567890abcdef") == "sk-••••••cdef"


def test_extract_json_handles_fences_and_surrounding_text():
    fence = chr(96) * 3
    assert ai.extract_json(fence + "json\n" + '{"questions": []}' + "\n" + fence) == {"questions": []}
    assert ai.extract_json('前面的说明 {"a": 1, "b": [2, 3]} 后面的说明') == {"a": 1, "b": [2, 3]}


def test_ask_json_retries_once_after_invalid_json(monkeypatch):
    calls = []
    responses = iter(["not json", '{"ok": true}'])

    def fake_chat_completion(settings, messages, *, temperature=None, model=None):
        calls.append(messages)
        return next(responses)

    monkeypatch.setattr(ai, "chat_completion", fake_chat_completion)
    result = ai.ask_json(BASE_SETTINGS, [{"role": "user", "content": "hi"}])
    assert result == {"ok": True}
    assert len(calls) == 2
    assert calls[1][-1]["role"] == "user"
    assert "上一次输出不是合法 JSON" in calls[1][-1]["content"]


def test_ask_json_raises_ai_error_after_two_invalid_replies(monkeypatch):
    monkeypatch.setattr(ai, "chat_completion", lambda *args, **kwargs: "still not json")
    with pytest.raises(ai.AIError, match="不是有效的 JSON"):
        ai.ask_json(BASE_SETTINGS, [{"role": "user", "content": "hi"}])


def test_translate_auto_detects_chinese_and_uses_translate_model(monkeypatch):
    captured = {}

    def fake_chat_completion(settings, messages, *, temperature=None, model=None):
        captured["messages"] = messages
        captured["temperature"] = temperature
        captured["model"] = model
        return "Hello world"

    monkeypatch.setattr(ai, "chat_completion", fake_chat_completion)
    result = ai.translate(dict(BASE_SETTINGS, translate_model="translate-model"), "你好", "auto")
    assert result == {"translation": "Hello world", "direction": "zh-en", "model": "translate-model"}
    assert captured["model"] == "translate-model"
    assert captured["temperature"] == 0.2
    assert "中文翻译成自然、准确的英文" in captured["messages"][0]["content"]


def test_translate_rejects_empty_text_and_invalid_direction():
    with pytest.raises(ai.AIError, match="请先输入"):
        ai.translate(BASE_SETTINGS, "   ", "auto")
    with pytest.raises(ai.AIError, match="翻译方向"):
        ai.translate(BASE_SETTINGS, "hello", "xx-xx")


def test_generate_fill_blanks_normalizes_blanks_and_drops_invalid_items(monkeypatch):
    payload = {
        "questions": [
            {"question": "线粒体是（ ）的主要场所", "answer": "有氧呼吸", "explanation": "第一题"},
            {"question": "没有空位的题干", "answer": "无效", "explanation": ""},
            {"question": "答案缺失____", "answer": "", "explanation": ""},
            {"type": "single_choice", "question": "X 是____", "answer": "答案", "explanation": "第四题"},
        ]
    }
    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: payload)
    questions = ai.generate_fill_blanks(BASE_SETTINGS, "线粒体是有氧呼吸的主要场所，细胞呼吸释放能量。", 10, "easy")
    assert len(questions) == 2
    assert questions[0]["question"] == "线粒体是____的主要场所"
    assert all(item["type"] == "fill_blank" for item in questions)
    assert all(item["options"] == [] for item in questions)
    assert questions[1]["question"] == "X 是____"


def test_generate_fill_blanks_rejects_short_text():
    with pytest.raises(ai.AIError, match="太短"):
        ai.generate_fill_blanks(BASE_SETTINGS, "太短", 3, "easy")


def test_collect_questions_from_web_maps_sources_and_skips_invalid_items(monkeypatch):
    sources = [
        {"title": "来源一", "url": "https://example.com/1", "text": "光合作用的内容"},
        {"title": "来源二", "url": "https://example.com/2", "text": "呼吸作用的内容"},
    ]
    payload = {
        "questions": [
            {"type": "fill_blank", "question": "光合作用发生在____。", "answer": "叶绿体", "source": "1"},
            {
                "type": "single_choice",
                "question": "以下哪项正确？",
                "options": ["A. 甲", "B. 乙"],
                "answer": "A",
                "source": "2",
            },
            {"type": "single_choice", "question": "选项不足？", "options": ["A. 只有一个"], "answer": "A"},
            {"type": "true_false", "question": "呼吸作用释放能量。", "answer": "正确", "source": "9"},
            {"type": "unknown", "question": "未知类型没有空位？", "answer": "x"},
        ]
    }
    monkeypatch.setattr(ai, "ask_json", lambda *args, **kwargs: payload)
    questions = ai.collect_questions_from_web(BASE_SETTINGS, "生物学", sources, 5)
    assert len(questions) == 3
    assert questions[0]["type"] == "fill_blank"
    assert questions[0]["source_url"] == "https://example.com/1"
    assert questions[1]["type"] == "single_choice"
    assert questions[1]["options"] == ["A. 甲", "B. 乙"]
    assert questions[1]["source_url"] == "https://example.com/2"
    assert questions[2]["type"] == "true_false"
    assert questions[2]["source_url"] == ""


def test_collect_questions_from_web_requires_sources_with_text():
    with pytest.raises(ai.AIError, match="没有可用于整理题目的网页内容"):
        ai.collect_questions_from_web(BASE_SETTINGS, "主题", [{"title": "空", "url": "https://example.com", "text": ""}], 3)


def test_test_connection_returns_reply_and_model(monkeypatch):
    monkeypatch.setattr(ai, "chat_completion", lambda *args, **kwargs: "ok")
    result = ai.test_connection(BASE_SETTINGS)
    assert result["ok"] is True
    assert result["reply"] == "ok"
    assert result["model"] == "test-model"
    assert result["elapsed"] >= 0


def test_make_dialogue_opening_returns_roles(monkeypatch):
    def fake_ask_json(*args, **kwargs):
        return {
            "reply": "Welcome to the library!",
            "reply_zh": "欢迎来到图书馆！",
            "corrections": [],
            "suggestions": ["I would like to borrow a book."],
            "ai_role": "图书管理员",
            "user_role": "学生",
        }

    monkeypatch.setattr(ai, "ask_json", fake_ask_json)
    result = ai.make_dialogue_opening(
        BASE_SETTINGS,
        {"topic": "图书馆", "scenario": "", "level": "B1", "ai_role": "", "user_role": ""},
    )
    assert result["reply"] == "Welcome to the library!"
    assert result["ai_role"] == "图书管理员"
    assert result["user_role"] == "学生"
    assert result["corrections"] == []


def test_make_dialogue_reply_normalizes_payload_and_builds_history(monkeypatch):
    calls = []

    def fake_ask_json(settings, messages, *, temperature=None, model=None):
        calls.append(messages)
        return {
            "reply": "Of course. What would you like?",
            "reply_zh": "当然。你想要什么？",
            "corrections": [
                {"original": "I goes", "corrected": "I go", "why": "主谓一致"},
                {"original": "", "corrected": "ignored", "why": "缺少原句"},
                {"original": "a", "corrected": "b", "why": "c"},
                {"original": "d", "corrected": "e", "why": "f"},
            ],
            "suggestions": ["One", "Two", "Three", "Four"],
        }

    monkeypatch.setattr(ai, "ask_json", fake_ask_json)
    dialogue = {
        "topic": "点餐",
        "scenario": "在餐厅",
        "level": "B1",
        "ai_role": "服务员",
        "user_role": "顾客",
    }
    history = [
        {"role": "assistant", "content": "Welcome!"},
        {"role": "user", "content": "I goes to a restaurant."},
    ]
    result = ai.make_dialogue_reply(BASE_SETTINGS, dialogue, history)
    assert result["reply"] == "Of course. What would you like?"
    assert len(result["corrections"]) == 3
    assert result["corrections"][0] == {"original": "I goes", "corrected": "I go", "why": "主谓一致"}
    assert result["suggestions"] == ["One", "Two", "Three"]
    assert "ai_role" not in result
    assert calls[0][1] == {"role": "assistant", "content": "Welcome!"}
    assert calls[0][2] == {"role": "user", "content": "I goes to a restaurant."}
    assert "历史中的 assistant 消息是你的英文台词" in calls[0][0]["content"]
