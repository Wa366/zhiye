"""Tests for local blank generation and answer grading."""
from __future__ import annotations

import pytest

from tests.helpers import SAMPLE_TEXT
from zhiye.quiz import generate_local_fill_blanks, grade_answer


def test_fill_blank_grading_normalizes_spacing_case_and_punctuation():
    question = {"type": "fill_blank", "answer": "线粒体"}
    assert grade_answer(question, " 线 粒 体。") is True
    assert grade_answer(question, "线粒体") is True
    assert grade_answer(question, "细胞质") is False

    acronym = {"type": "fill_blank", "answer": "ATP"}
    assert grade_answer(acronym, "atp") is True
    assert grade_answer(acronym, " ATP ") is True
    assert grade_answer(acronym, "ADP") is False


def test_fill_blank_accepts_slash_separated_alternatives():
    question = {"type": "fill_blank", "answer": "线粒体/线粒体内膜"}
    assert grade_answer(question, "线粒体") is True
    assert grade_answer(question, "线粒体内膜") is True
    assert grade_answer(question, "细胞质基质") is False


def test_single_choice_accepts_letter_or_option_text():
    question = {
        "type": "single_choice",
        "options": ["A. 细胞核", "B. 线粒体", "C. 细胞质基质"],
        "answer": "B",
    }
    assert grade_answer(question, "B") is True
    assert grade_answer(question, "b") is True
    assert grade_answer(question, "B. 线粒体") is True
    assert grade_answer(question, "线粒体") is True
    assert grade_answer(question, "A") is False
    assert grade_answer(question, "") is False


def test_single_choice_without_options_falls_back_to_text():
    question = {"type": "single_choice", "options": [], "answer": "线粒体"}
    assert grade_answer(question, "线粒体") is True
    assert grade_answer(question, "细胞核") is False


@pytest.mark.parametrize(
    "user_answer, expected",
    [
        ("对", True),
        ("正确", True),
        ("true", True),
        ("√", True),
        ("是", True),
        ("1", True),
        ("错", False),
        ("错误", False),
        ("false", False),
        ("×", False),
        ("否", False),
        ("0", False),
        ("", False),
    ],
)
def test_true_false_accepts_common_variants(user_answer, expected):
    question = {"type": "true_false", "answer": "正确"}
    assert grade_answer(question, user_answer) is expected


def test_local_fill_blanks_from_sample():
    questions = generate_local_fill_blanks(SAMPLE_TEXT, count=4, difficulty="easy")
    assert 1 <= len(questions) <= 4
    seen = set()
    for question in questions:
        assert question["type"] == "fill_blank"
        assert "____" in question["question"]
        assert question["options"] == []
        assert question["answer"] and question["answer"] in SAMPLE_TEXT
        assert question["explanation"].startswith("根据原文填空：")
        assert question["question"] not in seen
        seen.add(question["question"])


def test_local_fill_blanks_rejects_short_text():
    with pytest.raises(ValueError, match="太短"):
        generate_local_fill_blanks("太短了", count=2, difficulty="easy")


def test_local_fill_blanks_rejects_text_without_usable_sentences():
    text = "短句。短句。短句。短句。短句。短句。短句。短句。"
    with pytest.raises(ValueError, match="完整句子"):
        generate_local_fill_blanks(text, count=2, difficulty="easy")


def test_local_fill_blanks_rejects_text_without_keywords():
    text = "12345678901234567890。12345678901234567890。"
    with pytest.raises(ValueError, match="关键词"):
        generate_local_fill_blanks(text, count=2, difficulty="easy")
