"""Tests for the vocabulary trainer and Ebbinghaus review schedule."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from zhiye import db, sync, vocab


@pytest.fixture(autouse=True)
def vocab_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIYE_DATA_DIR", str(tmp_path / "vocab-data"))
    vocab.reset_state()
    db.init_db()
    yield
    vocab.reset_state()


def _pending_for(question):
    return vocab._pending[question["question_id"]]


def _sync_snapshot(vocab_rows):
    tables = {name: [] for name in sync.TABLE_ORDER}
    tables["vocab_progress"] = list(vocab_rows)
    return {
        "protocol": sync.PROTOCOL_VERSION,
        "tables": tables,
        "tombstones": [],
    }


def _progress_row(word: str, updated_at: str, **overrides):
    row = {
        "word": word,
        "level": "cet4",
        "seen_count": 2,
        "correct_count": 2,
        "wrong_count": 0,
        "stage": 1,
        "due_at": "2026-01-02T00:00:00+00:00",
        "first_asked_at": "2026-01-01T00:00:00+00:00",
        "last_asked_at": "2026-01-01T00:00:00+00:00",
        "last_mode": "en2zh",
        "updated_at": updated_at,
    }
    row.update(overrides)
    return row


def test_vocabulary_data_is_complete():
    bundle = vocab._bundle()
    levels = {item["id"]: item for item in bundle["levels"]}

    assert set(levels) == set(vocab.LEVEL_IDS)
    counts = [levels[level_id]["count"] for level_id in vocab.LEVEL_IDS]
    assert counts == [1500, 3500, 3812, 5370]
    assert [len(levels[level_id]["words"]) for level_id in vocab.LEVEL_IDS] == counts
    assert len(bundle["words"]) == 6936

    tatoeba = 0
    fallback = 0
    for word, entry in bundle["words"].items():
        assert word == word.lower()
        assert entry["meaning"], word
        assert entry["brief"], word
        assert entry["example"], word
        assert chr(92) + "n" not in entry["meaning"], word
        assert chr(10) not in entry["meaning"], word
        assert vocab._sentence_problem(entry["example"], vocab._forms(word, entry)) == "", word
        if entry.get("example_id") is None:
            fallback += 1
        else:
            tatoeba += 1
    assert tatoeba >= 6000
    assert fallback >= 1

    attribution = bundle["attribution"]
    assert "ECDICT" in attribution
    assert "MIT" in attribution
    assert "Tatoeba" in attribution
    assert "CC BY 2.0" in attribution


def test_overview_starts_empty_and_has_expected_shape():
    overview = vocab.overview()

    assert overview["data_version"] == 1
    assert [item["id"] for item in overview["levels"]] == list(vocab.LEVEL_IDS)
    assert [item["count"] for item in overview["levels"]] == [1500, 3500, 3812, 5370]
    for item in overview["levels"]:
        assert item["seen"] == 0
        assert item["mastered"] == 0
        assert item["due"] == 0
        assert item["new"] == item["count"]

    review = overview["review"]
    assert review["learned"] == 0
    assert review["due"] == 0
    assert review["mastered"] == 0
    assert review["learning"] == 0
    assert review["next_due_at"] is None
    assert review["due_words"] == []
    assert review["due_words_truncated"] is False
    assert review["total_words"] == 6936
    assert len(review["stages"]) == len(vocab.INTERVALS) == 9
    assert all(item["count"] == 0 for item in review["stages"])

    assert [item["id"] for item in overview["modes"]] == [
        "en2zh", "zh2en", "spelling", "sentence", "mixed",
    ]
    assert len(overview["intervals"]) == 9


def test_question_modes_answer_flow():
    expected_input = {
        "en2zh": "choice",
        "zh2en": "choice",
        "spelling": "text",
        "sentence": "sentence",
    }
    for mode in vocab.MODE_IDS:
        question = vocab.start_question("junior", mode)
        pending = _pending_for(question)
        word = pending["word"]
        entry = vocab._bundle()["words"][word]

        assert "word" not in question
        assert "correct_id" not in question
        assert "correct_text" not in question
        assert question["mode"] == mode
        assert question["mode_name"] == vocab.MODES[mode]
        assert question["level"] == "junior"
        assert question["review"] is False
        assert question["is_new"] is True
        assert question["input_type"] == expected_input[mode]
        assert question["hint"] == entry["example"]
        assert question["hint_label"] == "英文整句提示"

        if mode == "en2zh":
            assert question["prompt"] == {"word": word, "phonetic": entry["phonetic"]}
            assert len(question["options"]) == 4
            assert {item["id"] for item in question["options"]} == set("abcd")
            assert len({item["text"] for item in question["options"]}) == 4
            assert pending["correct_text"] == entry["brief"]
            answer = pending["correct_id"]
        elif mode == "zh2en":
            assert question["prompt"] == {"meaning": entry["meaning"]}
            assert len(question["options"]) == 4
            assert {item["text"] for item in question["options"]} >= {word}
            assert pending["correct_text"] == word
            answer = word
        elif mode == "spelling":
            assert question["prompt"] == {
                "meaning": entry["meaning"],
                "phonetic": entry["phonetic"],
                "length": len(word),
            }
            assert question["options"] == []
            answer = word.upper()
        else:
            assert question["prompt"] == {
                "word": word,
                "phonetic": entry["phonetic"],
                "meaning": entry["meaning"],
            }
            assert question["options"] == []
            answer = f"The word {word} is useful here."

        result = vocab.answer_question(question["question_id"], answer)
        assert result["correct"] is True
        assert result["word"] == word
        assert result["meaning"] == entry["meaning"]
        assert result["example"] == entry["example"]
        assert result["correct_answer"] == pending["correct_text"]
        assert result["progress"]["seen_count"] == 1
        assert result["progress"]["correct_count"] == 1
        assert result["progress"]["stage"] == 0
        assert result["progress"]["level"] == "junior"
        assert result["next_interval_label"] == "5 分钟"
        assert result["mastered"] is False
        assert question["question_id"] not in vocab._pending


def test_invalid_and_mixed_question_selection():
    with pytest.raises(vocab.VocabError, match="词库等级"):
        vocab.start_question(level="not-a-level")
    with pytest.raises(vocab.VocabError, match="提问方式"):
        vocab.start_question(mode="not-a-mode")

    question = vocab.start_question("junior", "mixed")
    assert question["mode"] in vocab.MODE_IDS
    assert question["mode_name"] == vocab.MODES[question["mode"]]
    assert "word" not in question

    with pytest.raises(vocab.VocabError, match="题目已失效"):
        vocab.answer_question("missing-question", "a")


def test_spelling_ignores_case_and_wrong_answer_is_recorded():
    question = vocab.start_question("senior", "spelling")
    word = _pending_for(question)["word"]
    result = vocab.answer_question(question["question_id"], word.upper())
    assert result["correct"] is True
    assert result["answer"] == word

    question = vocab.start_question("senior", "spelling")
    word = _pending_for(question)["word"]
    result = vocab.answer_question(question["question_id"], "zzzz")
    assert result["correct"] is False
    assert result["correct_answer"] == word
    assert result["your_answer"] == "zzzz"
    assert result["progress"]["seen_count"] == 1
    assert result["progress"]["wrong_count"] == 1
    assert result["progress"]["stage"] == 0
    assert "回答错误" in result["feedback"]

    question = vocab.start_question("senior", "spelling")
    with pytest.raises(vocab.VocabError, match="请先输入单词"):
        vocab.answer_question(question["question_id"], "")


def test_sentence_check_accepts_basic_sentence_and_reports_problems():
    question = vocab.start_question("junior", "sentence")
    word = _pending_for(question)["word"]
    good = vocab.answer_question(
        question["question_id"],
        f"The word {word} is useful here.",
    )
    assert good["correct"] is True
    assert good["mode"] == "sentence"
    assert "基础检查通过" in good["feedback"]

    question = vocab.start_question("junior", "sentence")
    word = _pending_for(question)["word"]
    chinese = vocab.answer_question(question["question_id"], f"我 {word} is here.")
    assert chinese["correct"] is False
    assert "不要出现中文" in chinese["feedback"]

    question = vocab.start_question("junior", "sentence")
    word = _pending_for(question)["word"]
    short = vocab.answer_question(question["question_id"], word)
    assert short["correct"] is False
    assert "至少需要 3 个英文单词" in short["feedback"]

    question = vocab.start_question("junior", "sentence")
    missing = vocab.answer_question(question["question_id"], "Qwzx vbnm plkj.")
    assert missing["correct"] is False
    assert "需要使用目标单词" in missing["feedback"]

    question = vocab.start_question("junior", "sentence")
    with pytest.raises(vocab.VocabError, match="请先写一个英文句子"):
        vocab.answer_question(question["question_id"], "   ")


def test_ebbinghaus_stage_progression_and_reset():
    start = datetime(2026, 3, 1, 8, 0, tzinfo=timezone.utc)
    progress = vocab._record_answer("abandon", "cet4", "en2zh", True, start)

    assert progress["seen_count"] == 1
    assert progress["correct_count"] == 1
    assert progress["wrong_count"] == 0
    assert progress["stage"] == 0
    assert progress["mastered"] is False
    assert progress["due_at"] == (start + vocab.INTERVALS[0]).isoformat(timespec="seconds")
    assert progress["first_asked_at"] == start.isoformat(timespec="seconds")

    for expected_stage in range(1, vocab.MASTERED_STAGE + 1):
        now = start + timedelta(days=expected_stage)
        progress = vocab._record_answer("abandon", "cet4", "en2zh", True, now)
        assert progress["stage"] == expected_stage
        assert progress["due_at"] == (now + vocab.INTERVALS[expected_stage]).isoformat(
            timespec="seconds"
        )
        assert progress["mastered"] is (expected_stage >= vocab.MASTERED_STAGE)

    later = start + timedelta(days=12)
    progress = vocab._record_answer("abandon", "cet4", "en2zh", True, later)
    assert progress["stage"] == vocab.MASTERED_STAGE
    assert progress["mastered"] is True
    assert progress["due_at"] == (
        later + vocab.INTERVALS[vocab.MASTERED_STAGE]
    ).isoformat(timespec="seconds")

    wrong_at = start + timedelta(days=13)
    progress = vocab._record_answer("abandon", "cet4", "en2zh", False, wrong_at)
    assert progress["stage"] == 0
    assert progress["mastered"] is False
    assert progress["wrong_count"] == 1
    assert progress["due_at"] == (wrong_at + vocab.INTERVALS[0]).isoformat(timespec="seconds")
    assert progress["first_asked_at"] == start.isoformat(timespec="seconds")
    assert progress["seen_count"] == 11
    assert progress["correct_count"] == 10


def test_overview_and_due_review(monkeypatch):
    start = datetime(2026, 4, 1, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(vocab, "_utc_now", lambda: start)

    initial = vocab.overview()
    assert initial["review"]["learned"] == 0
    assert initial["review"]["due"] == 0
    assert initial["review"]["next_due_at"] is None

    question = vocab.start_question("junior", "en2zh")
    pending = _pending_for(question)
    word = pending["word"]
    result = vocab.answer_question(question["question_id"], pending["correct_id"])
    assert result["correct"] is True

    learned = vocab.overview()
    review = learned["review"]
    assert review["learned"] == 1
    assert review["due"] == 0
    assert review["learning"] == 1
    assert review["mastered"] == 0
    assert review["next_due_at"] == result["next_due_at"]
    assert review["due_words"] == []
    assert review["stages"][0]["count"] == 1
    junior = next(item for item in learned["levels"] if item["id"] == "junior")
    assert junior["seen"] == 1
    assert junior["new"] == 1499
    assert junior["due"] == 0

    before_due = start + vocab.INTERVALS[0] - timedelta(seconds=1)
    monkeypatch.setattr(vocab, "_utc_now", lambda: before_due)
    with pytest.raises(vocab.VocabError, match="没有到期的复习单词"):
        vocab.start_question(review=True)

    due_time = start + vocab.INTERVALS[0]
    monkeypatch.setattr(vocab, "_utc_now", lambda: due_time)
    due_overview = vocab.overview()
    assert due_overview["review"]["due"] == 1
    assert due_overview["review"]["next_due_at"] is None
    assert due_overview["review"]["due_words"][0]["word"] == word
    assert due_overview["review"]["due_words"][0]["stage"] == 0
    junior = next(item for item in due_overview["levels"] if item["id"] == "junior")
    assert junior["due"] == 1

    review_question = vocab.start_question(level="cet6", mode="mixed", review=True)
    assert review_question["review"] is True
    assert review_question["level"] == "all"
    assert review_question["level_name"] == "综合复习"
    assert review_question["mode"] in vocab.MODE_IDS
    assert review_question["is_new"] is False
    assert "word" not in review_question
    review_pending = _pending_for(review_question)
    assert review_pending["word"] == word


def test_vocab_api_and_validation(api):
    overview = api.get("/api/vocab/overview")
    assert overview.status_code == 200
    data = overview.json()
    assert [item["id"] for item in data["levels"]] == list(vocab.LEVEL_IDS)
    assert data["review"]["total_words"] == 6936
    assert [item["id"] for item in data["modes"]] == [
        "en2zh", "zh2en", "spelling", "sentence", "mixed",
    ]

    invalid_level = api.post(
        "/api/vocab/question",
        json={"level": "bad", "mode": "en2zh"},
    )
    assert invalid_level.status_code == 400
    assert "词库等级" in invalid_level.json()["detail"]

    invalid_mode = api.post(
        "/api/vocab/question",
        json={"level": "junior", "mode": "bad"},
    )
    assert invalid_mode.status_code == 400
    assert "提问方式" in invalid_mode.json()["detail"]

    no_due = api.post(
        "/api/vocab/question",
        json={"level": "junior", "mode": "en2zh", "review": True},
    )
    assert no_due.status_code == 400
    assert "没有到期的复习单词" in no_due.json()["detail"]

    created = api.post(
        "/api/vocab/question",
        json={"level": "junior", "mode": "en2zh"},
    )
    assert created.status_code == 200
    question = created.json()
    assert "word" not in question
    assert len(question["options"]) == 4
    pending = _pending_for(question)

    empty_answer = api.post(
        "/api/vocab/answer",
        json={"question_id": question["question_id"], "answer": ""},
    )
    assert empty_answer.status_code == 400
    assert "请选择一个选项" in empty_answer.json()["detail"]

    missing = api.post(
        "/api/vocab/answer",
        json={"question_id": "missing", "answer": "a"},
    )
    assert missing.status_code == 400
    assert "题目已失效" in missing.json()["detail"]

    created = api.post(
        "/api/vocab/question",
        json={"level": "junior", "mode": "zh2en"},
    )
    assert created.status_code == 200
    question = created.json()
    pending = _pending_for(question)

    answered = api.post(
        "/api/vocab/answer",
        json={"question_id": question["question_id"], "answer": pending["correct_id"]},
    )
    assert answered.status_code == 200
    result = answered.json()
    assert result["correct"] is True
    assert result["progress"]["seen_count"] == 1
    assert result["next_interval_label"] == "5 分钟"

    after = api.get("/api/vocab/overview").json()
    assert after["review"]["learned"] == 1
    assert after["review"]["due"] == 0
    assert after["review"]["stages"][0]["count"] == 1


def test_sync_snapshot_merges_and_applies_vocab_progress():
    start = datetime(2026, 5, 1, 9, 0, tzinfo=timezone.utc)
    vocab._record_answer("abandon", "cet4", "en2zh", True, start)

    snapshot = sync.build_snapshot()
    rows = snapshot["tables"]["vocab_progress"]
    assert len(rows) == 1
    assert rows[0]["word"] == "abandon"
    assert rows[0]["seen_count"] == 1
    assert rows[0]["stage"] == 0

    older = _progress_row("abandon", "2026-01-01T00:00:00+00:00", stage=1, seen_count=2)
    newer = _progress_row(
        "abandon",
        "2026-02-01T00:00:00+00:00",
        stage=3,
        seen_count=5,
        due_at="2026-02-02T00:00:00+00:00",
    )
    left = _sync_snapshot([older])
    right = _sync_snapshot([newer])
    merged = sync.merge_snapshots(left, right)
    merged_rows = {row["word"]: row for row in merged["tables"]["vocab_progress"]}
    assert merged_rows["abandon"]["stage"] == 3
    assert merged_rows["abandon"]["seen_count"] == 5
    assert sync.merge_snapshots(right, left)["tables"] == merged["tables"]

    applied = sync.apply_snapshot(_sync_snapshot([newer]))
    assert applied["vocab_progress"] == 1
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM vocab_progress WHERE word = ?", ("abandon",)
        ).fetchone()
    assert row is not None
    assert row["stage"] == 3
    assert row["seen_count"] == 5
    assert row["updated_at"] == "2026-02-01T00:00:00+00:00"
