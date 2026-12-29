#!/usr/bin/env python3
"""Build the bundled vocabulary data for 知页百词斩.

Inputs (download separately; they are not committed):
  - ECDICT (https://github.com/skywind3000/ECDICT, MIT)
  - Tatoeba English sentences (https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences.tsv.bz2, CC BY 2.0 FR)

Usage:
  python scripts/build_vocab.py --ecdict .build-tools/tmp/vocab-build/ecdict.csv \
      --sentences .build-tools/tmp/vocab-build/eng_sentences.tsv --out zhiye/static/vocab/words.json
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

LEVELS = [
    {"id": "junior", "name": "初中", "label": "初中 1500", "tag": "zk", "limit": 1500,
     "expected": 1500, "description": "初中基础词汇，覆盖日常学习与生活表达。"},
    {"id": "senior", "name": "高中", "label": "高中 3500", "tag": "gk", "limit": 3500,
     "expected": 3500, "description": "高中阶段核心词汇，向阅读和写作进阶。"},
    {"id": "cet4", "name": "四级", "label": "四级", "tag": "cet4", "limit": None,
     "expected": 3812, "description": "大学英语四级词汇，适合四级备考与拓展阅读。"},
    {"id": "cet6", "name": "六级", "label": "六级", "tag": "cet6", "limit": None,
     "expected": 5370, "description": "大学英语六级词汇，适合进阶阅读与表达。"},
]

# Misspellings in ECDICT that would teach a wrong spelling. The correct entries
# (reservoir and up-to-date) are already present in the selected levels.
DROPPED_WORDS = {"reservior", "uptodate"}
EXPECTED_UNIQUE = 6936

# Tatoeba has no suitable simple sentence for these words (mostly rare words,
# hyphenated forms, and words filtered by our profanity block-list). These are
# original sentences written for 知页. Words dropped above are not included.
FALLBACK_SENTENCES = {
    "accessary": "The court treated him as an accessary to the crime.",
    "attent": "She remained attent to every sound in the hallway.",
    "by-product": "Cheese is a by-product of milk production.",
    "calibration": "The technician checked the calibration of the thermometer.",
    "conversely": "Some people love city life; conversely, others prefer the countryside.",
    "deformation": "The earthquake caused serious deformation of the bridge.",
    "dynamical": "The team studied the dynamical behavior of the system.",
    "equipe": "The equipe worked together to repair the old bridge.",
    "esthetic": "The building combines practical design with esthetic beauty.",
    "experimentally": "The new drug was tested experimentally in several hospitals.",
    "father-in-law": "Her father-in-law helped her repair the car.",
    "firmness": "She answered with quiet firmness.",
    "first-rate": "The hotel offers first-rate service at a fair price.",
    "hell": "The long walk through the pouring rain was sheer hell.",
    "ice-cream": "We bought ice-cream for the children on a hot afternoon.",
    "inasmuch": "Inasmuch as the road was closed, we had to take a longer route.",
    "lamentation": "Her lamentation could be heard through the thin walls.",
    "lattice": "A wooden lattice covered the small window.",
    "living-room": "The family gathered in the living-room after dinner.",
    "maturation": "The wine needs several years of maturation before it is ready.",
    "outskirt": "The old house stood on the outskirt of the village.",
    "pedlar": "A traveling pedlar sold ribbons and pots from door to door.",
    "photoelectric": "The photoelectric sensor turns the light on when someone enters the room.",
    "physiological": "Deep breathing can reduce the physiological signs of stress.",
    "pneumatic": "The workshop uses a pneumatic drill to shape the metal.",
    "protend": "The bird began to protend its neck when it sensed danger.",
    "reflexion": "The reflexion of the trees in the lake was perfectly clear.",
    "resultant": "The resultant force pushed the cart down the slope.",
    "second-hand": "She bought a second-hand bicycle for her daily commute.",
    "seminate": "The gardener will seminate the field with clover in spring.",
    "sitting-room": "We waited in the sitting-room until the doctor arrived.",
    "so-called": "The so-called shortcut turned out to be a dead end.",
    "strangler": "The strangler fig grows around the trunk of a host tree.",
    "subscript": "In the formula, the subscript indicates how many atoms of each element are present.",
    "tabulate": "She used a spreadsheet to tabulate the survey results.",
    "tensile": "Steel has great tensile strength.",
    "touchable": "The exhibit is designed so that the models are touchable.",
    "transverse": "A transverse wave moves at right angles to its direction of travel.",
    "ultrasonic": "The bat uses ultrasonic calls to locate insects in the dark.",
    "up-to-date": "Please make sure your contact details are up-to-date.",
    "upside-down": "The painting was hanging upside-down on the wall.",
    "vitamine": "Oranges are a rich source of vitamine C.",
    "well-known": "The well-known author visited our school last week.",
    "workpiece": "The lathe spins the workpiece while the tool cuts it.",
    "world-wide": "The company has a world-wide network of suppliers.",
    "x-ray": "The doctor used an x-ray to check his lungs.",
}

WORD_RE = re.compile(r"[a-z][a-z'-]*")
TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
BLOCK = set("fuck shit bitch cunt asshole dick piss slut whore rape suicide nigger faggot bastard damn hell sex porn".split())
CJK_RE = re.compile(r"[\u3400-\u9fff]")


def normalize_phonetic(value: str) -> str:
    return (value or "").strip().replace("\u04d9", "\u0259")


def clean_translation(raw: str) -> tuple[str, str]:
    # ECDICT stores line breaks as the two characters "\\n" in its CSV fields.
    text = (raw or "").replace("\\n", "\n")
    lines = []
    for line in text.splitlines():
        line = " ".join(line.strip().split())
        if not line or line.startswith("[网络]"):
            continue
        if line not in lines:
            lines.append(line)
    if not lines:
        lines = [" ".join((raw or "").strip().split())]
    if not lines or not CJK_RE.search(lines[0]):
        raise ValueError("missing Chinese translation")
    meaning = "；".join(lines[:2])
    if len(meaning) > 220:
        meaning = meaning[:219] + "…"
    brief = lines[0]
    if len(brief) > 100:
        brief = brief[:99] + "…"
    return meaning, brief


def exchange_forms(word: str, exchange: str) -> list[str]:
    forms = set()
    for part in (exchange or "").split("/"):
        if ":" not in part:
            continue
        value = part.split(":", 1)[1].strip().lower()
        if value and value != word and re.fullmatch(r"[a-z][a-z'-]*", value):
            forms.add(value)
    return sorted(forms)[:12]


def sentence_has_form(sentence: str, forms: set[str]) -> bool:
    low = sentence.lower()
    for form in forms:
        if re.search(r"(?<![a-z])" + re.escape(form) + r"(?![a-z])", low):
            return True
    return False


def load_records(path: Path) -> dict[str, dict]:
    records: dict[str, dict] = {}
    tags = {"zk", "gk", "cet4", "cet6"}
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            word = (row.get("word") or "").strip()
            if not WORD_RE.fullmatch(word):
                continue
            tagset = set((row.get("tag") or "").split())
            if not (tagset & tags):
                continue
            raw_frq = str(row.get("frq") or "").strip()
            records[word] = {
                "phonetic": normalize_phonetic(row.get("phonetic") or ""),
                "translation": row.get("translation") or "",
                "exchange": row.get("exchange") or "",
                "tagset": tagset,
                "frq": int(raw_frq) if raw_frq.isdigit() and int(raw_frq) > 0 else 10**9,
            }
    return records


def pick_level_words(records: dict[str, dict]) -> tuple[list[dict], set[str]]:
    out = []
    all_words: set[str] = set()
    for spec in LEVELS:
        pool = [w for w, row in records.items() if spec["tag"] in row["tagset"] and w not in DROPPED_WORDS]
        pool.sort(key=lambda w: (records[w]["frq"], w))
        if spec["limit"]:
            pool = pool[:spec["limit"]]
        if len(pool) != spec["expected"]:
            raise SystemExit(
                f"level {spec['id']} has {len(pool)} words, expected {spec['expected']}; "
                "check the ECDICT version or update the expected counts"
            )
        out.append({**{k: spec[k] for k in ("id", "name", "label", "description")}, "count": len(pool), "words": pool})
        all_words.update(pool)
    if len(all_words) != EXPECTED_UNIQUE:
        raise SystemExit(f"expected {EXPECTED_UNIQUE} unique words, got {len(all_words)}")
    return out, all_words


def pick_examples(records: dict[str, dict], all_words: set[str], sentence_path: Path) -> tuple[dict[str, tuple], set[str]]:
    form_to_words: dict[str, set[str]] = defaultdict(set)
    all_forms: dict[str, set[str]] = {}
    for word in all_words:
        fs = {word} | set(exchange_forms(word, records[word]["exchange"]))
        all_forms[word] = fs
        for form in fs:
            form_to_words[form].add(word)

    best: dict[str, tuple[float, str, str]] = {}
    total = 0
    started = time.time()
    with sentence_path.open(encoding="utf-8") as fh:
        for line in fh:
            total += 1
            if total % 200000 == 0:
                print(f"  sentences {total}: found {len(best)} / {len(all_words)}", flush=True)
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            sentence = parts[2].strip()
            if not sentence or len(sentence) > 160 or sentence[-1] not in ".!?":
                continue
            if any(ord(c) > 127 for c in sentence):
                continue
            low_sentence = sentence.lower()
            if "tatoeba" in low_sentence or "muiriel" in low_sentence:
                continue
            tokens = TOKEN_RE.findall(sentence)
            count = len(tokens)
            if count < 4 or count > 14:
                continue
            if any(c.isdigit() for c in sentence) or '"' in sentence:
                continue
            lower = [t.lower() for t in tokens]
            if any(t in BLOCK for t in lower):
                continue
            candidates: set[str] = set()
            for token in lower:
                if token in form_to_words:
                    candidates.update(form_to_words[token])
            if not candidates:
                continue
            wordset = set(lower)
            for word in candidates:
                penalty = 0.0 if word in wordset else 4.0
                if "?" in sentence:
                    penalty += 2
                if "!" in sentence:
                    penalty += 1
                if "tom" in wordset:
                    penalty += 0.5
                if not sentence[0].isupper():
                    penalty += 1
                score = count + penalty
                old = best.get(word)
                if old is None or score < old[0]:
                    best[word] = (score, sentence, parts[0])
    print(f"  scanned {total} sentences in {time.time() - started:.1f}s; found {len(best)}", flush=True)
    missing = all_words - set(best)
    unknown_fallback = set(FALLBACK_SENTENCES) - all_words
    if unknown_fallback:
        raise SystemExit(f"fallback sentences for words not in selected levels: {sorted(unknown_fallback)}")
    unusable = missing - set(FALLBACK_SENTENCES)
    if unusable:
        raise SystemExit(f"no suitable sentence and no fallback for: {sorted(unusable)}")
    for word in missing:
        sentence = FALLBACK_SENTENCES[word]
        best[word] = (0.0, sentence, "")
    for word in all_words:
        sentence = best[word][1]
        if not sentence_has_form(sentence, all_forms[word]):
            raise SystemExit(f"example for {word} does not contain a form: {sentence!r}")
    return best, missing


def build(args: argparse.Namespace) -> None:
    ecdict_path = Path(args.ecdict)
    sentence_path = Path(args.sentences)
    out_path = Path(args.out)
    if not ecdict_path.is_file():
        raise SystemExit(f"ECDICT csv not found: {ecdict_path}")
    if not sentence_path.is_file():
        raise SystemExit(f"Tatoeba sentences tsv not found: {sentence_path}")

    print(f"reading {ecdict_path}", flush=True)
    records = load_records(ecdict_path)
    levels, all_words = pick_level_words(records)
    print("levels: " + ", ".join(f"{lv['id']}={len(lv['words'])}" for lv in levels), flush=True)
    print(f"unique words: {len(all_words)}", flush=True)
    examples, missing = pick_examples(records, all_words, sentence_path)

    words: dict[str, dict] = {}
    for word in sorted(all_words):
        row = records[word]
        meaning, brief = clean_translation(row["translation"])
        score, sentence, sentence_id = examples[word]
        entry = {
            "phonetic": row["phonetic"],
            "meaning": meaning,
            "brief": brief,
            "example": sentence,
            "forms": exchange_forms(word, row["exchange"]),
        }
        # Only Tatoeba sentences have an id; our own fallback sentences have null.
        entry["example_id"] = sentence_id or None
        words[word] = entry

    payload = {
        "version": 1,
        "attribution": "词义与音标来自 ECDICT（MIT）；英语例句来自 Tatoeba（CC BY 2.0 FR），部分例句为知页原创。",
        "levels": levels,
        "words": words,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    print(f"missing from Tatoeba, used original fallback: {len(missing)}")
    print(f"wrote {out_path} ({out_path.stat().st_size:,} bytes)")
    print("word counts: " + ", ".join(f"{lv['label']}={len(lv['words'])}" for lv in levels))


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 知页百词斩 words.json from ECDICT and Tatoeba.")
    parser.add_argument("--ecdict", required=True, help="path to ecdict.csv")
    parser.add_argument("--sentences", required=True, help="path to eng_sentences.tsv (uncompressed)")
    parser.add_argument("--out", default="zhiye/static/vocab/words.json", help="output JSON path")
    build(parser.parse_args())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    main()
