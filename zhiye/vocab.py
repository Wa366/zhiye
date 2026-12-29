"""百词斩：内置四档词库、四种题型，以及基于艾宾浩斯遗忘曲线的复习安排。

词库只随安装包发布，不依赖联网；答题记录保存在本机数据库，并参与局域网同步。
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import config, db

DATA_PATH = config.resource_dir() / "zhiye" / "static" / "vocab" / "words.json"

LEVEL_IDS = ("junior", "senior", "cet4", "cet6")
MODES = {"en2zh": "英译汉", "zh2en": "汉译英", "spelling": "拼写", "sentence": "造句"}
MODE_IDS = tuple(MODES)
MIXED_MODE = "mixed"
ALL_MODES = MODE_IDS + (MIXED_MODE,)

# 艾宾浩斯复习间隔。stage 表示当前下一次复习使用的间隔下标。
INTERVALS = (
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=12),
    timedelta(days=1),
    timedelta(days=2),
    timedelta(days=4),
    timedelta(days=7),
    timedelta(days=15),
    timedelta(days=30),
)
INTERVAL_LABELS = (
    "5 分钟", "30 分钟", "12 小时", "1 天", "2 天", "4 天", "7 天", "15 天", "30 天",
)
MASTERED_STAGE = len(INTERVALS) - 1
DUE_PREVIEW_LIMIT = 100
PENDING_TTL_SECONDS = 2 * 60 * 60
MAX_PENDING = 2000
MIN_SENTENCE_WORDS = 3
MAX_SENTENCE_WORDS = 80
WORD_TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
CJK_RE = re.compile(r"[\u3400-\u9fff]")


class VocabError(ValueError):
    """词库或答题请求不可用时向用户说明原因。"""


_data_lock = threading.RLock()
_data_cache: dict[str, Any] | None = None
_data_path: Path | None = None
_pending_lock = threading.RLock()
_pending: dict[str, dict[str, Any]] = {}
_progress_lock = threading.RLock()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(value: datetime | None = None) -> str:
    current = value or _utc_now()
    return current.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _bundle() -> dict[str, Any]:
    """Load the bundled vocabulary once and derive level membership indexes."""
    global _data_cache, _data_path
    path = Path(DATA_PATH)
    with _data_lock:
        if _data_cache is not None and _data_path == path:
            return _data_cache
        if not path.is_file():
            raise VocabError("词库数据文件缺失，请重新安装知页。")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise VocabError("词库数据无法读取，请重新安装知页。") from None
        if not isinstance(raw, dict) or not isinstance(raw.get("words"), dict):
            raise VocabError("词库数据格式不正确，请重新安装知页。")
        words: dict[str, dict] = {}
        for key, value in raw["words"].items():
            if isinstance(value, dict):
                words[str(key).lower()] = value
        levels: list[dict[str, Any]] = []
        for item in raw.get("levels") or []:
            if not isinstance(item, dict):
                continue
            level_id = str(item.get("id") or "")
            level_words: list[str] = []
            for word in item.get("words") or []:
                lowered = str(word).lower()
                if lowered in words and lowered not in level_words:
                    level_words.append(lowered)
            if not level_id or not level_words:
                continue
            levels.append({
                "id": level_id,
                "name": str(item.get("name") or level_id),
                "label": str(item.get("label") or item.get("name") or level_id),
                "description": str(item.get("description") or ""),
                "count": len(level_words),
                "words": level_words,
            })
        if not levels:
            raise VocabError("词库数据中没有可用的词表，请重新安装知页。")
        levels_by_id = {level["id"]: level for level in levels}
        word_levels: dict[str, list[str]] = {}
        for level in levels:
            for word in level["words"]:
                word_levels.setdefault(word, []).append(level["id"])
        bundle = {
            "version": raw.get("version"),
            "attribution": str(raw.get("attribution") or ""),
            "levels": levels,
            "levels_by_id": levels_by_id,
            "words": words,
            "word_levels": word_levels,
        }
        _data_cache = bundle
        _data_path = path
        return bundle


def reset_state() -> None:
    """Clear in-memory caches; used by tests and after replacing the data file."""
    global _data_cache, _data_path
    with _data_lock:
        _data_cache = None
        _data_path = None
    with _pending_lock:
        _pending.clear()


def _normalize_level(level: Any) -> str:
    value = str(level or "").strip().lower()
    if value not in LEVEL_IDS:
        raise VocabError("请选择有效的词库等级。")
    return value


def _normalize_mode(mode: Any) -> str:
    value = str(mode or "").strip().lower()
    if value not in ALL_MODES:
        raise VocabError("请选择有效的提问方式。")
    return value


def _forms(word: str, entry: dict) -> set[str]:
    result = {word.lower()}
    for form in entry.get("forms") or []:
        value = str(form).lower().strip()
        if value:
            result.add(value)
    return result


def _entry_for(bundle: dict[str, Any], word: str) -> dict:
    entry = bundle["words"].get(word)
    if not isinstance(entry, dict):
        raise VocabError("词库中找不到这个单词。")
    return entry


def _brief_for(entry: dict, word: str) -> str:
    return str(entry.get("brief") or entry.get("meaning") or word)


def _meaning_for(entry: dict, word: str) -> str:
    return str(entry.get("meaning") or _brief_for(entry, word))


def _distractor_texts(
    bundle: dict[str, Any],
    word: str,
    level_words: list[str],
    text_for,
    correct_text: str,
    count: int = 3,
) -> list[str]:
    """Pick distinct wrong option texts, preferring the current level."""
    chosen: list[str] = []
    used = {correct_text.casefold()}
    candidates = [item for item in level_words if item != word]
    random.shuffle(candidates)
    for candidate in candidates:
        text = str(text_for(candidate) or "").strip()
        key = text.casefold()
        if not text or key in used:
            continue
        used.add(key)
        chosen.append(text)
        if len(chosen) >= count:
            return chosen
    all_words = [item for item in bundle["words"] if item != word]
    random.shuffle(all_words)
    for candidate in all_words:
        text = str(text_for(candidate) or "").strip()
        key = text.casefold()
        if not text or key in used:
            continue
        used.add(key)
        chosen.append(text)
        if len(chosen) >= count:
            break
    return chosen


def _choose_options(
    bundle: dict[str, Any],
    word: str,
    level_words: list[str],
    mode: str,
) -> tuple[list[dict[str, str]], str, str]:
    entry = _entry_for(bundle, word)
    if mode == "en2zh":
        correct_text = _brief_for(entry, word)
        text_for = lambda item: _brief_for(_entry_for(bundle, item), item)
    else:
        correct_text = word
        text_for = lambda item: item
    distractors = _distractor_texts(bundle, word, level_words, text_for, correct_text)
    texts = [correct_text] + distractors
    random.shuffle(texts)
    options: list[dict[str, str]] = []
    correct_id = ""
    for index, text in enumerate(texts):
        option_id = "abcd"[index]
        if text == correct_text:
            correct_id = option_id
        options.append({"id": option_id, "text": text})
    return options, correct_id, correct_text


def _sentence_problem(text: str, forms: set[str]) -> str:
    """Return an explanation for an obviously incomplete sentence, or empty string."""
    if CJK_RE.search(text):
        return "请使用英文作答，句子中不要出现中文。"
    tokens = WORD_TOKEN_RE.findall(text)
    if len(tokens) < MIN_SENTENCE_WORDS:
        return f"句子至少需要 {MIN_SENTENCE_WORDS} 个英文单词。"
    if len(tokens) > MAX_SENTENCE_WORDS:
        return f"句子太长了，请控制在 {MAX_SENTENCE_WORDS} 个单词以内。"
    lowered = text.lower()
    for form in forms:
        if re.search(r"(?<![a-z])" + re.escape(form) + r"(?![a-z])", lowered):
            return ""
    return "句子中需要使用目标单词或其词形变化。"


def _prune_pending(now: float) -> None:
    for qid, item in list(_pending.items()):
        created = float(item.get("created") or 0)
        if now - created > PENDING_TTL_SECONDS:
            _pending.pop(qid, None)


def _public_question(pending: dict[str, Any]) -> dict[str, Any]:
    return {
        "question_id": pending["question_id"],
        "mode": pending["mode"],
        "mode_name": pending["mode_name"],
        "level": pending["level"],
        "level_name": pending["level_name"],
        "review": pending["review"],
        "is_new": pending["is_new"],
        "input_type": pending["input_type"],
        "instruction": pending["instruction"],
        "prompt": pending["prompt"],
        "options": pending["options"],
        "hint": pending["hint"],
        "hint_label": "英文整句提示",
    }


def _pick_practice_word(bundle: dict[str, Any], level_id: str, progress: dict[str, dict]) -> tuple[str, bool]:
    levels = bundle["levels_by_id"]
    if level_id not in levels:
        raise VocabError("请选择有效的词库等级。")
    level_words = list(levels[level_id]["words"])
    unseen = [
        word for word in level_words
        if word not in progress or int(progress[word].get("seen_count") or 0) == 0
    ]
    if unseen:
        return random.choice(unseen), True
    last_asked: list[tuple[str, str]] = []
    for word in level_words:
        row = progress.get(word) or {}
        last_asked.append((str(row.get("last_asked_at") or ""), word))
    earliest = min(item[0] for item in last_asked)
    candidates = [word for timestamp, word in last_asked if timestamp == earliest]
    return random.choice(candidates), False


def _pick_review_word(bundle: dict[str, Any], progress: dict[str, dict]) -> tuple[str, bool]:
    now = _utc_iso()
    due: list[dict] = []
    for word, row in progress.items():
        if word not in bundle["words"]:
            continue
        due_at = str(row.get("due_at") or "")
        if due_at and due_at <= now:
            due.append(row)
    if not due:
        raise VocabError("现在没有到期的复习单词。先做几道新词练习，稍后再来复习吧。")
    due.sort(key=lambda row: (
        str(row.get("due_at") or ""),
        int(row.get("stage") or 0),
        str(row.get("word") or ""),
    ))
    return str(due[0]["word"]), False


def _read_progress() -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM vocab_progress").fetchall()
    return {str(row["word"]): dict(row) for row in rows}


def _create_pending(
    bundle: dict[str, Any],
    *,
    word: str,
    origin_level: str,
    response_level: str,
    response_level_name: str,
    mode: str,
    review: bool,
    is_new: bool,
) -> dict[str, Any]:
    entry = _entry_for(bundle, word)
    phonetic = str(entry.get("phonetic") or "")
    meaning = _meaning_for(entry, word)
    brief = _brief_for(entry, word)
    hint = str(entry.get("example") or "")
    level = bundle["levels_by_id"].get(origin_level)
    level_words = list(level["words"]) if level else [word]

    if mode == "en2zh":
        prompt: dict[str, Any] = {"word": word, "phonetic": phonetic}
        instruction = "选出这个词最合适的中文意思。"
        input_type = "choice"
        options, correct_id, correct_text = _choose_options(bundle, word, level_words, mode)
    elif mode == "zh2en":
        prompt = {"meaning": meaning}
        instruction = "根据中文意思选出对应的英文单词。"
        input_type = "choice"
        options, correct_id, correct_text = _choose_options(bundle, word, level_words, mode)
    elif mode == "spelling":
        prompt = {"meaning": meaning, "phonetic": phonetic, "length": len(word)}
        instruction = "根据中文意思和音标拼写这个单词。"
        input_type = "text"
        options, correct_id, correct_text = [], "", word
    else:
        prompt = {"word": word, "phonetic": phonetic, "meaning": meaning}
        instruction = "用这个单词写一个英文句子。"
        input_type = "sentence"
        options, correct_id, correct_text = [], "", word

    qid = uuid.uuid4().hex
    compact = {
        "question_id": qid,
        "mode": mode,
        "mode_name": MODES[mode],
        "level": response_level,
        "level_name": response_level_name,
        "origin_level": origin_level,
        "review": bool(review),
        "is_new": bool(is_new),
        "input_type": input_type,
        "instruction": instruction,
        "prompt": prompt,
        "options": options,
        "hint": hint,
        "word": word,
        "correct_id": correct_id,
        "correct_text": correct_text,
        "created": time.time(),
        "created_at": _utc_iso(),
    }
    with _pending_lock:
        _prune_pending(time.time())
        while len(_pending) >= MAX_PENDING:
            oldest = min(_pending, key=lambda key: float(_pending[key].get("created") or 0))
            _pending.pop(oldest, None)
        _pending[qid] = compact
    return compact


def start_question(level: str = "junior", mode: str = "en2zh", review: bool = False) -> dict[str, Any]:
    bundle = _bundle()
    requested_mode = _normalize_mode(mode)
    review = bool(review)
    chosen_level = "all"
    if not review:
        chosen_level = _normalize_level(level)
    progress = _read_progress()
    if review:
        word, is_new = _pick_review_word(bundle, progress)
        memberships = bundle["word_levels"].get(word) or ([str(progress[word].get("level") or "junior")] if word in progress else [])
        origin_level = memberships[0] if memberships else "junior"
        response_level_name = "综合复习"
    else:
        word, is_new = _pick_practice_word(bundle, chosen_level, progress)
        origin_level = chosen_level
        response_level_name = bundle["levels_by_id"][chosen_level]["name"]
    actual_mode = requested_mode
    if actual_mode == MIXED_MODE:
        actual_mode = random.choice(MODE_IDS)
    pending = _create_pending(
        bundle,
        word=word,
        origin_level=origin_level,
        response_level=chosen_level,
        response_level_name=response_level_name,
        mode=actual_mode,
        review=review,
        is_new=is_new,
    )
    return _public_question(pending)


def _take_pending(question_id: str) -> dict[str, Any]:
    qid = str(question_id or "").strip()
    if not qid:
        raise VocabError("缺少题目编号。")
    with _pending_lock:
        item = _pending.pop(qid, None)
        if item is None:
            raise VocabError("题目已失效，请重新出题。")
        if time.time() - float(item.get("created") or 0) > PENDING_TTL_SECONDS:
            raise VocabError("题目已过期，请重新出题。")
        return item


def _record_answer(
    word: str,
    level: str,
    mode: str,
    correct: bool,
    now_dt: datetime,
) -> dict[str, Any]:
    now_iso = _utc_iso(now_dt)
    next_iso = lambda stage: _utc_iso(now_dt + INTERVALS[stage])
    with _progress_lock, db.connect() as conn:
        row = conn.execute("SELECT * FROM vocab_progress WHERE word = ?", (word,)).fetchone()
        if row is None:
            stage = 0
            seen_count = 1
            correct_count = 1 if correct else 0
            wrong_count = 0 if correct else 1
            first_asked_at = now_iso
        else:
            old_stage = int(row["stage"] or 0)
            stage = min(old_stage + 1, MASTERED_STAGE) if correct else 0
            seen_count = int(row["seen_count"] or 0) + 1
            correct_count = int(row["correct_count"] or 0) + (1 if correct else 0)
            wrong_count = int(row["wrong_count"] or 0) + (0 if correct else 1)
            first_asked_at = str(row["first_asked_at"] or now_iso)
        due_at = next_iso(stage)
        conn.execute(
            "INSERT INTO vocab_progress (word, level, seen_count, correct_count, wrong_count, "
            "stage, due_at, first_asked_at, last_asked_at, last_mode, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(word) DO UPDATE SET "
            "level = excluded.level, seen_count = excluded.seen_count, "
            "correct_count = excluded.correct_count, wrong_count = excluded.wrong_count, "
            "stage = excluded.stage, due_at = excluded.due_at, "
            "first_asked_at = excluded.first_asked_at, last_asked_at = excluded.last_asked_at, "
            "last_mode = excluded.last_mode, updated_at = excluded.updated_at",
            (
                word, level, seen_count, correct_count, wrong_count, stage,
                due_at, first_asked_at, now_iso, mode, now_iso,
            ),
        )
    return {
        "word": word,
        "level": level,
        "seen_count": seen_count,
        "correct_count": correct_count,
        "wrong_count": wrong_count,
        "stage": stage,
        "due_at": due_at,
        "first_asked_at": first_asked_at,
        "last_asked_at": now_iso,
        "last_mode": mode,
        "updated_at": now_iso,
        "next_interval_label": INTERVAL_LABELS[stage],
        "mastered": stage >= MASTERED_STAGE,
    }


def answer_question(question_id: str, answer: str) -> dict[str, Any]:
    pending = _take_pending(question_id)
    bundle = _bundle()
    word = str(pending["word"])
    entry = _entry_for(bundle, word)
    mode = str(pending["mode"])
    raw = str(answer or "").strip()
    correct_option = str(pending.get("correct_id") or "")
    user_option = ""
    correct_text = str(pending.get("correct_text") or word)

    if mode in ("en2zh", "zh2en"):
        raw_lower = raw.lower()
        selected = next(
            (option for option in pending["options"] if str(option["id"]) == raw_lower),
            None,
        )
        if selected is None:
            exact = [
                option for option in pending["options"]
                if str(option["text"]).casefold() == raw.casefold()
            ]
            if len(exact) == 1:
                selected = exact[0]
        if selected is None:
            raise VocabError("请选择一个选项再提交。")
        user_option = str(selected["id"])
        user_answer = str(selected["text"])
        correct = user_option == correct_option
    elif mode == "spelling":
        if not raw:
            raise VocabError("请先输入单词再提交。")
        user_answer = raw
        correct = raw.casefold() == word.casefold()
    else:
        normalized = " ".join(raw.split())
        if not normalized:
            raise VocabError("请先写一个英文句子再提交。")
        user_answer = normalized
        problem = _sentence_problem(normalized, _forms(word, entry))
        correct = not problem

    now_dt = _utc_now()
    progress = _record_answer(word, str(pending.get("origin_level") or "junior"), mode, correct, now_dt)
    if mode == "sentence":
        if correct:
            feedback = "句子基础检查通过。请对照参考例句，检查语法和表达是否自然。"
        else:
            feedback = problem
    else:
        feedback = "回答正确。" if correct else "回答错误，看看正确答案和例句。"

    return {
        "correct": bool(correct),
        "mode": mode,
        "mode_name": MODES.get(mode, mode),
        "word": word,
        "phonetic": str(entry.get("phonetic") or ""),
        "meaning": _meaning_for(entry, word),
        "brief": _brief_for(entry, word),
        "example": str(entry.get("example") or ""),
        "example_id": entry.get("example_id"),
        "answer": correct_text,
        "correct_answer": correct_text,
        "your_answer": user_answer,
        "correct_option": correct_option,
        "your_option": user_option,
        "feedback": feedback,
        "progress": progress,
        "next_due_at": progress["due_at"],
        "next_interval_label": progress["next_interval_label"],
        "mastered": progress["mastered"],
    }


def _overview_progress(bundle: dict[str, Any], progress: dict[str, dict]) -> dict[str, Any]:
    now = _utc_now()
    now_iso = _utc_iso(now)
    known = bundle["words"]
    learned = {
        word: row for word, row in progress.items()
        if word in known and int(row.get("seen_count") or 0) > 0
    }
    due_rows = [
        row for row in learned.values()
        if str(row.get("due_at") or "") and str(row.get("due_at")) <= now_iso
    ]
    due_rows.sort(key=lambda row: (
        str(row.get("due_at") or ""),
        int(row.get("stage") or 0),
        str(row.get("word") or ""),
    ))
    future_due = [
        str(row.get("due_at")) for row in learned.values()
        if str(row.get("due_at") or "") > now_iso
    ]
    level_stats: list[dict[str, Any]] = []
    for level in bundle["levels"]:
        seen = 0
        mastered = 0
        due = 0
        for word in level["words"]:
            row = learned.get(word)
            if row is None:
                continue
            seen += 1
            if int(row.get("stage") or 0) >= MASTERED_STAGE:
                mastered += 1
            if str(row.get("due_at") or "") and str(row.get("due_at")) <= now_iso:
                due += 1
        level_stats.append({
            "id": level["id"],
            "name": level["name"],
            "label": level["label"],
            "description": level["description"],
            "count": level["count"],
            "seen": seen,
            "mastered": mastered,
            "due": due,
            "new": level["count"] - seen,
        })
    stage_counts: list[dict[str, Any]] = []
    for stage, label in enumerate(INTERVAL_LABELS):
        count = sum(1 for row in learned.values() if int(row.get("stage") or 0) == stage)
        stage_counts.append({"stage": stage, "label": label, "count": count})
    due_preview: list[dict[str, Any]] = []
    for row in due_rows[:DUE_PREVIEW_LIMIT]:
        word = str(row["word"])
        entry = known.get(word) or {}
        memberships = bundle["word_levels"].get(word) or []
        due_preview.append({
            "word": word,
            "phonetic": str(entry.get("phonetic") or ""),
            "brief": _brief_for(entry, word),
            "stage": int(row.get("stage") or 0),
            "due_at": str(row.get("due_at") or ""),
            "level_names": [
                bundle["levels_by_id"][level_id]["name"]
                for level_id in memberships
                if level_id in bundle["levels_by_id"]
            ],
        })
    mastered_count = sum(1 for row in learned.values() if int(row.get("stage") or 0) >= MASTERED_STAGE)
    return {
        "learned": len(learned),
        "due": len(due_rows),
        "mastered": mastered_count,
        "learning": len(learned) - mastered_count,
        "next_due_at": min(future_due) if future_due else None,
        "due_words": due_preview,
        "stages": stage_counts,
        "total_words": len(known),
        "level_stats": level_stats,
    }


def overview() -> dict[str, Any]:
    bundle = _bundle()
    progress = _read_progress()
    review = _overview_progress(bundle, progress)
    levels = review.pop("level_stats")
    review["due_words_truncated"] = review["due"] > len(review["due_words"])
    return {
        "data_version": bundle["version"],
        "attribution": bundle["attribution"],
        "levels": levels,
        "review": review,
        "modes": [
            {"id": mode_id, "name": MODES[mode_id]} for mode_id in MODE_IDS
        ] + [{"id": MIXED_MODE, "name": "混合"}],
        "intervals": [
            {"stage": stage, "label": label} for stage, label in enumerate(INTERVAL_LABELS)
        ],
    }
