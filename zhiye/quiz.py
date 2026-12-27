"""本地快速挖空出题：不需要 API Key 也能根据原文生成填空题。"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter

DIFFICULTY_LABELS = {"easy": "基础", "medium": "中等", "hard": "进阶"}

EN_STOPWORDS = {
    "about", "above", "after", "again", "against", "almost", "along", "already", "although", "always",
    "among", "another", "answer", "because", "before", "being", "below", "between", "both", "cannot",
    "could", "describe", "different", "during", "each", "either", "example", "explain", "first",
    "following", "found", "from", "further", "given", "have", "having", "however", "into", "itself",
    "least", "less", "many", "might", "more", "most", "much", "must", "never", "next", "only",
    "other", "others", "ought", "over", "perhaps", "question", "rather", "really", "right", "same",
    "should", "since", "some", "such", "than", "that", "their", "theirs", "them", "themselves", "then",
    "there", "these", "they", "thing", "things", "this", "those", "though", "through", "thus", "together",
    "under", "until", "upon", "used", "using", "very", "what", "when", "where", "which", "while", "with",
    "within", "without", "would", "your", "yours", "yourself", "yourselves", "shown", "figure", "table",
    "text", "passage", "according", "statement", "following", "correct", "incorrect", "true", "false",
    "choose", "best", "option", "options", "above", "below", "section", "chapter", "unit", "lesson",
    "material", "based", "read", "reading", "write", "writing", "answer", "answers", "complete",
    "sentence", "sentences", "word", "words", "blank", "blanks", "fill", "article", "author", "paragraph",
}

ZH_GENERIC = {
    "我们", "他们", "她们", "它们", "你们", "自己", "这个", "那个", "这些", "那些", "这里", "那里", "这种", "那种",
    "一个", "一些", "一种", "一种", "可以", "可能", "应该", "需要", "能够", "必须", "不能", "不是", "就是", "没有",
    "因为", "所以", "但是", "然而", "而且", "并且", "或者", "如果", "虽然", "尽管", "由于", "因此", "所以", "同时",
    "然后", "接着", "最后", "首先", "其次", "此外", "另外", "其中", "关于", "对于", "根据", "通过", "进行", "具有",
    "存在", "出现", "发生", "产生", "形成", "成为", "作为", "属于", "包括", "使用", "利用", "采用", "研究", "发现",
    "表明", "显示", "说明", "证明", "认为", "指出", "提到", "介绍", "描述", "分析", "回答", "问题", "答案", "选项",
    "下列", "如下", "如图", "所示", "材料", "下面", "上面", "正确", "错误", "什么", "怎么", "为什么", "哪些", "哪个",
    "时候", "情况", "过程", "方面", "内容", "方法", "作用", "特点", "意义", "影响", "关系", "主要", "重要", "非常",
    "很多", "许多", "大量", "少量", "已经", "正在", "将要", "或者", "以及", "还是", "并且", "而且", "可是", "不过",
    "只有", "只是", "不仅", "而是", "不是", "一样", "同样", "这样", "那样", "这里", "那里", "本文", "本章", "本节",
}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def split_sentences(text: str) -> list[str]:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    paragraphs = [p.strip() for p in re.split(r"\n+", text) if p.strip()]
    sentences: list[str] = []
    for paragraph in paragraphs:
        # 中文按句末标点切分；英文按句号后跟大写字母/引号切分。
        parts = re.split(r"(?<=[。！？!?；;])|(?<=\.)\s+(?=[A-Z0-9\"“])", paragraph)
        for part in parts:
            cleaned = _clean(part)
            if cleaned:
                sentences.append(cleaned)
    return sentences


def _is_chinese(sentence: str) -> bool:
    return bool(re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]", sentence))


def _zh_keywords(text: str) -> list[tuple[str, int]]:
    """用 jieba 词性标注筛出名词、动词、形容词等实词；失败时退回普通分词。"""
    general = {"n", "nr", "nrfg", "nrt", "ns", "nt", "nz", "ng", "vn", "v", "an", "a", "j", "l", "eng"}
    counter: Counter[str] = Counter()
    try:
        import jieba.posseg as pseg
        for word, flag in pseg.cut(text):
            word = word.strip()
            if len(word) < 2 or len(word) > 12 or word in ZH_GENERIC:
                continue
            if flag in general and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9·\-]+", word):
                counter[word] += 1
    except Exception:
        try:
            import jieba
            for word in jieba.cut(text):
                word = word.strip()
                if 2 <= len(word) <= 12 and word not in ZH_GENERIC and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9·\-]+", word):
                    counter[word] += 1
        except Exception:
            counter.update(re.findall(r"[\u4e00-\u9fff]{2,6}|[A-Za-z]{4,}", text))
    if not counter:
        counter.update(re.findall(r"[\u4e00-\u9fff]{2,6}|[A-Za-z]{4,}", text))
    ranked = []
    for word, freq in counter.items():
        if word in ZH_GENERIC or len(word) < 2:
            continue
        # 单字重复成词（如“人人”）价值较低。
        if len(set(word)) == 1:
            continue
        ranked.append((word, freq))
    return ranked


def _en_keywords(text: str) -> list[str]:
    counter: Counter[str] = Counter()
    original_form: dict[str, str] = {}
    for match in re.finditer(r"[A-Za-z][A-Za-z'-]{2,}", text):
        word = match.group(0).strip("'-")
        lower = word.lower()
        if len(word) < 4 or lower in EN_STOPWORDS:
            continue
        counter[lower] += 1
        original_form.setdefault(lower, word)
    return [original_form[word] for word, _ in counter.most_common()]


def _rank_keywords(keywords: list[tuple[str, int]], difficulty: str) -> list[str]:
    if difficulty == "easy":
        ordered = sorted(keywords, key=lambda item: (-item[1], -len(item[0])))
    elif difficulty == "hard":
        # 进阶题优先选择出现次数较少、较长的术语，但仍要求能在原文中定位。
        ordered = sorted(keywords, key=lambda item: (item[1], -len(item[0])))
    else:
        ordered = sorted(keywords, key=lambda item: (-(item[1] * min(len(item[0]), 8)), -len(item[0])))
    return [word for word, _ in ordered]


def _make_zh_question(sentence: str, keyword: str) -> tuple[str, str] | None:
    if "____" in sentence:
        return None
    if keyword not in sentence:
        return None
    question = sentence.replace(keyword, "____", 1)
    if "____" not in question or question.count("____") != 1:
        return None
    if len(question.replace("____", "")) < 8:
        return None
    return question, keyword


def _make_en_question(sentence: str, keyword: str) -> tuple[str, str] | None:
    if "____" in sentence:
        return None
    pattern = re.compile(r"\b" + re.escape(keyword) + r"\b", re.IGNORECASE)
    match = pattern.search(sentence)
    if match is None:
        return None
    original = match.group(0)
    question = sentence[: match.start()] + "____" + sentence[match.end():]
    if len(question.replace("____", "")) < 12:
        return None
    return question, original


def _norm_answer(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold().strip()
    text = re.sub(r"\s+", "", text)
    return text.strip("。．.!！?？,，;；、:：'\"“”‘’（）()[]【】")


def _choice_letter(question: dict, value: str) -> str:
    """把选项字母或选项正文映射为 A-H 字母，无法识别时返回空字符串。"""
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    options = question.get("options") or []
    if re.fullmatch(r"[A-Ha-h]", text):
        return text.upper()
    match = re.match(r"^([A-Ha-h])[\.、:：)）]\s*", text)
    if match:
        return match.group(1).upper()
    if re.fullmatch(r"^[A-Ha-h][\.、:：)）].*", text) and not options:
        return text[0].upper()
    target = _norm_answer(re.sub(r"^[A-Ha-h][\.、:：)）]\s*", "", text))
    for index, option in enumerate(options):
        body = re.sub(r"^[A-Ha-h][\.、:：)）]\s*", "", str(option))
        if _norm_answer(body) == target and target:
            return chr(65 + index)
    return ""


def grade_answer(question: dict, user_answer: str) -> bool:
    """在本地判定答案是否正确；选择题支持字母或选项正文。"""
    qtype = question.get("type") or "fill_blank"
    expected = str(question.get("answer") or "")
    user = str(user_answer or "")
    if not user.strip():
        return False
    if qtype == "single_choice":
        expected_letter = _choice_letter(question, expected)
        if not expected_letter:
            # AI 可能直接返回选项正文，而选项列表为空，此时按正文比较。
            return _norm_answer(expected.removeprefix("答案：").removeprefix("答案:")) == _norm_answer(user)
        return _choice_letter(question, user) == expected_letter
    if qtype == "true_false":
        from .db import normalize_true_false
        expected_tf = normalize_true_false(expected)
        user_tf = normalize_true_false(user)
        if expected_tf and user_tf:
            return expected_tf == user_tf
        return _norm_answer(expected) == _norm_answer(user)
    expected_clean = re.sub(r"^(答案|参考答案|answer)\s*[:：]\s*", "", expected, flags=re.IGNORECASE).strip()
    variants = [part for part in re.split(r"[/／|｜;；]", expected_clean) if part.strip()]
    if not variants:
        variants = [expected_clean]
    normalized_user = _norm_answer(user)
    return any(_norm_answer(variant) == normalized_user for variant in variants)


def generate_local_fill_blanks(text: str, count: int = 5, difficulty: str = "medium") -> list[dict]:
    text = _clean(text)
    if len(text) < 20:
        raise ValueError("选中的文字太短了，至少需要 20 个字符才能出题。")
    count = max(1, min(10, int(count)))
    difficulty = difficulty if difficulty in DIFFICULTY_LABELS else "medium"
    sentences = [s for s in split_sentences(text) if 12 <= len(s) <= 260]
    if not sentences:
        raise ValueError("没有找到适合挖空的完整句子，请换一段内容更丰富的文字。")
    zh_sentences = [s for s in sentences if _is_chinese(s)]
    en_sentences = [s for s in sentences if not _is_chinese(s)]

    questions: list[dict] = []
    seen_questions: set[str] = set()

    def add_questions(candidates: list[dict]) -> None:
        for item in candidates:
            key = re.sub(r"\s+", "", item["question"]).lower()
            if key in seen_questions:
                continue
            seen_questions.add(key)
            questions.append(item)

    if zh_sentences:
        zh_text = " ".join(zh_sentences)
        keywords = _rank_keywords(_zh_keywords(zh_text), difficulty)
        generated = []
        for keyword in keywords:
            # 选择能包含该关键词的最佳原句；每个句子最多用两次，避免题目过度集中。
            matches = [s for s in zh_sentences if keyword in s]
            matches.sort(key=lambda s: (abs(len(s) - 55), -len(keyword)))
            for sentence in matches[:2]:
                made = _make_zh_question(sentence, keyword)
                if made is None:
                    continue
                question, answer = made
                generated.append(
                    {
                        "type": "fill_blank",
                        "question": question,
                        "options": [],
                        "answer": answer,
                        "explanation": "根据原文填空：" + _clean(sentence)[:200],
                    }
                )
                break
            if len(generated) >= count * 2:
                break
        add_questions(generated[: count * 2])

    if len(questions) < count and en_sentences:
        en_text = " ".join(en_sentences)
        keywords = _en_keywords(en_text)
        if difficulty == "hard":
            keywords = keywords[::-1]
        generated = []
        for keyword in keywords:
            for sentence in en_sentences:
                made = _make_en_question(sentence, keyword)
                if made is None:
                    continue
                question, answer = made
                generated.append(
                    {
                        "type": "fill_blank",
                        "question": question,
                        "options": [],
                        "answer": answer,
                        "explanation": "根据原文填空：" + _clean(sentence)[:200],
                    }
                )
                break
            if len(generated) >= count * 2:
                break
        add_questions(generated[: count * 2])

    if not questions:
        raise ValueError("没能找到适合挖空的关键词，请换一段文字或试试 AI 出题。")
    return questions[:count]
