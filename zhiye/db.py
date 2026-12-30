"""SQLite 存储层：文档、批注、题库、对话与设置。"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable

from .config import ALLOWED_COLORS, DEFAULT_SETTINGS, QUESTION_TYPES, db_path, ensure_data_dirs

UNSET = object()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


@contextmanager
def connect():
    ensure_data_dirs()
    conn = sqlite3.connect(db_path(), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_folders_name ON folders(name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS documents (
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
    furthest_progress REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_opened_at TEXT,
    folder_id TEXT REFERENCES folders(id) ON DELETE SET NULL,
    source_hash TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    doc_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_doc ON notes(doc_id);
CREATE TABLE IF NOT EXISTS annotations (
    id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    block_id TEXT NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    quote TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT 'red',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_annotations_doc ON annotations(doc_id);
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    doc_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
    source_title TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL DEFAULT 'fill_blank',
    question TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    answer TEXT NOT NULL DEFAULT '',
    explanation TEXT NOT NULL DEFAULT '',
    difficulty TEXT NOT NULL DEFAULT 'medium',
    origin TEXT NOT NULL DEFAULT 'local',
    source_url TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_questions_doc ON questions(doc_id);
CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    answer TEXT NOT NULL DEFAULT '',
    correct INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_question ON attempts(question_id);
CREATE TABLE IF NOT EXISTS dialogues (
    id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    scenario TEXT NOT NULL DEFAULT '',
    level TEXT NOT NULL DEFAULT 'B1',
    ai_role TEXT NOT NULL DEFAULT '',
    user_role TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    dialogue_id TEXT NOT NULL REFERENCES dialogues(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_dialogue ON messages(dialogue_id, created_at);
CREATE TABLE IF NOT EXISTS document_ink (
    doc_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    pages_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mindmaps (
    doc_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    nodes_json TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_local (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_tombstones (
    kind TEXT NOT NULL,
    id TEXT NOT NULL,
    deleted_at TEXT NOT NULL,
    PRIMARY KEY (kind, id)
);
CREATE TABLE IF NOT EXISTS vocab_progress (
    word TEXT PRIMARY KEY,
    level TEXT NOT NULL,
    seen_count INTEGER NOT NULL DEFAULT 0,
    correct_count INTEGER NOT NULL DEFAULT 0,
    wrong_count INTEGER NOT NULL DEFAULT 0,
    stage INTEGER NOT NULL DEFAULT 0,
    due_at TEXT,
    first_asked_at TEXT NOT NULL,
    last_asked_at TEXT NOT NULL,
    last_mode TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vocab_progress_due ON vocab_progress(due_at);
"""


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
        if "folder_id" not in columns:
            conn.execute(
                "ALTER TABLE documents ADD COLUMN folder_id TEXT "
                "REFERENCES folders(id) ON DELETE SET NULL"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_folder ON documents(folder_id)"
        )
        if "furthest_progress" not in columns:
            conn.execute(
                "ALTER TABLE documents ADD COLUMN furthest_progress REAL NOT NULL DEFAULT 0"
            )
            conn.execute("UPDATE documents SET furthest_progress = progress")
        if "source_hash" not in columns:
            conn.execute(
                "ALTER TABLE documents ADD COLUMN source_hash TEXT NOT NULL DEFAULT ''"
            )
        if "updated_at" not in columns:
            conn.execute(
                "ALTER TABLE documents ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''"
            )
        conn.execute(
            "UPDATE documents SET updated_at = created_at "
            "WHERE updated_at IS NULL OR updated_at = ''"
        )


def _row(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def _json(value: str, fallback: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _record_tombstone(conn: sqlite3.Connection, kind: str, record_id: str) -> None:
    """记录一次本地删除，供双端同步时传播删除操作。"""
    conn.execute(
        "INSERT INTO sync_tombstones (kind, id, deleted_at) VALUES (?, ?, ?) "
        "ON CONFLICT(kind, id) DO UPDATE SET deleted_at = excluded.deleted_at",
        (kind, record_id, now_iso()),
    )


# ---------------------------------------------------------------- documents

def create_document(
    *,
    title: str,
    filename: str,
    ext: str,
    path: str,
    size: int,
    fmt: str,
    blocks: list[dict],
    outline: list[dict],
    meta: dict,
    char_count: int,
    folder_id: str | None = None,
    source_hash: str = "",
) -> dict:
    doc_id = new_id()
    stamp = now_iso()
    folder_id = (folder_id or "").strip() or None
    with connect() as conn:
        if folder_id is not None:
            folder = conn.execute(
                "SELECT 1 FROM folders WHERE id = ?", (folder_id,)
            ).fetchone()
            if folder is None:
                raise ValueError("文件夹不存在，可能已经被删除。")
        conn.execute(
            """INSERT INTO documents
            (id, title, filename, ext, path, size, format, blocks_json, outline_json, meta_json,
             char_count, progress, furthest_progress, created_at, last_opened_at, folder_id,
             source_hash, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?)""",
            (
                doc_id, title, filename, ext, path, size, fmt,
                json.dumps(blocks, ensure_ascii=False),
                json.dumps(outline, ensure_ascii=False),
                json.dumps(meta, ensure_ascii=False),
                char_count, stamp, stamp, folder_id, source_hash, stamp,
            ),
        )
    return get_document(doc_id)  # type: ignore[return-value]


def _doc_list_row(row: sqlite3.Row, *, counts: dict | None = None) -> dict:
    item = {
        "id": row["id"],
        "title": row["title"],
        "filename": row["filename"],
        "ext": row["ext"],
        "format": row["format"],
        "size": row["size"],
        "char_count": row["char_count"],
        "progress": row["progress"],
        "furthest_progress": row["furthest_progress"] if "furthest_progress" in row.keys() else row["progress"],
        "created_at": row["created_at"],
        "last_opened_at": row["last_opened_at"],
        "folder_id": row["folder_id"] if "folder_id" in row.keys() else None,
        "meta": _json(row["meta_json"], {}),
    }
    if counts is not None:
        item["annotation_count"] = counts.get(row["id"], {}).get("annotations", 0)
        item["question_count"] = counts.get(row["id"], {}).get("questions", 0)
    return item


def list_documents() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY COALESCE(last_opened_at, created_at) DESC"
        ).fetchall()
        stats: dict[str, dict] = {}
        for row in conn.execute("SELECT doc_id, COUNT(*) AS n FROM annotations GROUP BY doc_id"):
            stats.setdefault(row["doc_id"], {})["annotations"] = row["n"]
        for row in conn.execute(
            "SELECT doc_id, COUNT(*) AS n FROM questions WHERE doc_id IS NOT NULL GROUP BY doc_id"
        ):
            stats.setdefault(row["doc_id"], {})["questions"] = row["n"]
    return [_doc_list_row(row, counts=stats) for row in rows]


def get_document(doc_id: str, *, with_blocks: bool = True) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            return None
        result = _doc_list_row(row)
        result["annotation_count"] = conn.execute(
            "SELECT COUNT(*) FROM annotations WHERE doc_id = ?", (doc_id,)
        ).fetchone()[0]
        result["question_count"] = conn.execute(
            "SELECT COUNT(*) FROM questions WHERE doc_id = ?", (doc_id,)
        ).fetchone()[0]
        if with_blocks:
            result["blocks"] = _json(row["blocks_json"], [])
            result["outline"] = _json(row["outline_json"], [])
        return result


def update_progress(
    doc_id: str, progress: float, furthest_progress: float | None = None
) -> dict | None:
    """保存当前位置；furthest_progress 只会向前推进，不会回退。"""
    progress = max(0.0, min(1.0, float(progress)))
    with connect() as conn:
        if furthest_progress is None:
            cur = conn.execute(
                "UPDATE documents SET progress = ?, last_opened_at = ? WHERE id = ?",
                (progress, now_iso(), doc_id),
            )
        else:
            furthest_progress = max(0.0, min(1.0, float(furthest_progress)))
            cur = conn.execute(
                "UPDATE documents SET progress = ?, "
                "furthest_progress = MAX(furthest_progress, ?), last_opened_at = ? WHERE id = ?",
                (progress, furthest_progress, now_iso(), doc_id),
            )
        if cur.rowcount <= 0:
            return None
        row = conn.execute(
            "SELECT progress, furthest_progress FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "progress": row["progress"],
            "furthest_progress": row["furthest_progress"],
        }


def touch_document(doc_id: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE documents SET last_opened_at = ? WHERE id = ?", (now_iso(), doc_id))


def rename_document(doc_id: str, title: str) -> bool:
    title = title.strip()
    if not title:
        return False
    with connect() as conn:
        cur = conn.execute(
            "UPDATE documents SET title = ?, updated_at = ? WHERE id = ?",
            (title[:200], now_iso(), doc_id),
        )
        return cur.rowcount > 0


def get_blocks(doc_id: str) -> list[dict]:
    with connect() as conn:
        row = conn.execute("SELECT blocks_json FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return _json(row["blocks_json"], []) if row else []


def delete_document(doc_id: str) -> str | None:
    """删除文档记录，返回原文件路径供调用方清理。"""
    with connect() as conn:
        row = conn.execute("SELECT path FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            return None
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        _record_tombstone(conn, "documents", doc_id)
        return row["path"]


# ------------------------------------------------------------------- notes

NOTE_TITLE_MAX = 200
NOTE_CONTENT_MAX = 50000

NOTE_SELECT = """
    SELECT n.id, n.title, n.content, n.doc_id, n.created_at, n.updated_at,
           COALESCE(d.title, '') AS doc_title
    FROM notes n
    LEFT JOIN documents d ON d.id = n.doc_id
"""


def _note_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "doc_id": row["doc_id"],
        "doc_title": row["doc_title"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _clean_note_title(title: str | None) -> str:
    cleaned = " ".join(str(title or "").split())
    if not cleaned:
        cleaned = "未命名记事"
    if len(cleaned) > NOTE_TITLE_MAX:
        raise ValueError(f"记事标题不能超过 {NOTE_TITLE_MAX} 个字。")
    return cleaned


def _clean_note_content(content: str | None) -> str:
    cleaned = str(content or "")
    if len(cleaned) > NOTE_CONTENT_MAX:
        raise ValueError(f"记事内容不能超过 {NOTE_CONTENT_MAX} 个字。")
    return cleaned


def _clean_note_doc(conn: sqlite3.Connection, doc_id: str | None) -> str | None:
    cleaned = (doc_id or "").strip() or None
    if cleaned is not None:
        exists = conn.execute(
            "SELECT 1 FROM documents WHERE id = ?", (cleaned,)
        ).fetchone()
        if exists is None:
            raise ValueError("链接的资料不存在，可能已经被删除。")
    return cleaned


def list_notes() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            NOTE_SELECT + " ORDER BY n.updated_at DESC, n.rowid DESC"
        ).fetchall()
    return [_note_dict(row) for row in rows]


def get_note(note_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(NOTE_SELECT + " WHERE n.id = ?", (note_id,)).fetchone()
    return _note_dict(row) if row is not None else None


def create_note(*, title: str = "", content: str = "", doc_id: str | None = None) -> dict:
    clean_title = _clean_note_title(title)
    clean_content = _clean_note_content(content)
    note_id = new_id()
    stamp = now_iso()
    with connect() as conn:
        clean_doc = _clean_note_doc(conn, doc_id)
        conn.execute(
            """INSERT INTO notes (id, title, content, doc_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (note_id, clean_title, clean_content, clean_doc, stamp, stamp),
        )
    return get_note(note_id)  # type: ignore[return-value]


def update_note(
    note_id: str,
    *,
    title: str | None = None,
    content: str | None = None,
    doc_id: str | None | object = UNSET,
) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT title, content, doc_id FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
        if row is None:
            return None
        new_title = _clean_note_title(row["title"] if title is None else title)
        new_content = _clean_note_content(row["content"] if content is None else content)
        if doc_id is UNSET:
            new_doc = row["doc_id"]
        else:
            new_doc = _clean_note_doc(conn, doc_id)  # type: ignore[arg-type]
        conn.execute(
            "UPDATE notes SET title = ?, content = ?, doc_id = ?, updated_at = ? WHERE id = ?",
            (new_title, new_content, new_doc, now_iso(), note_id),
        )
    return get_note(note_id)


def delete_note(note_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        if cur.rowcount > 0:
            _record_tombstone(conn, "notes", note_id)
        return cur.rowcount > 0


# ---------------------------------------------------------------- folders

FOLDER_NAME_MAX = 30


def _clean_folder_name(name: str | None) -> str:
    cleaned = " ".join(str(name or "").split())
    if not cleaned:
        raise ValueError("文件夹名称不能为空。")
    if len(cleaned) > FOLDER_NAME_MAX:
        raise ValueError(f"文件夹名称不能超过 {FOLDER_NAME_MAX} 个字。")
    return cleaned


def _folder_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "document_count": row["document_count"] if "document_count" in row.keys() else 0,
    }


def list_folders() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT f.*, COALESCE(c.n, 0) AS document_count
               FROM folders f
               LEFT JOIN (
                   SELECT folder_id, COUNT(*) AS n FROM documents
                   WHERE folder_id IS NOT NULL GROUP BY folder_id
               ) c ON c.folder_id = f.id
               ORDER BY f.created_at ASC, f.name COLLATE NOCASE ASC"""
        ).fetchall()
    return [_folder_dict(row) for row in rows]


def get_folder(folder_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """SELECT f.*, COALESCE((
                   SELECT COUNT(*) FROM documents d WHERE d.folder_id = f.id
               ), 0) AS document_count
               FROM folders f WHERE f.id = ?""",
            (folder_id,),
        ).fetchone()
    return _folder_dict(row) if row is not None else None


def create_folder(name: str) -> dict:
    cleaned = _clean_folder_name(name)
    folder_id = new_id()
    stamp = now_iso()
    try:
        with connect() as conn:
            duplicate = conn.execute(
                "SELECT 1 FROM folders WHERE name = ? COLLATE NOCASE", (cleaned,)
            ).fetchone()
            if duplicate is not None:
                raise ValueError("已有同名文件夹，请换一个名称。")
            conn.execute(
                "INSERT INTO folders (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (folder_id, cleaned, stamp, stamp),
            )
    except sqlite3.IntegrityError:
        raise ValueError("已有同名文件夹，请换一个名称。") from None
    return get_folder(folder_id)  # type: ignore[return-value]


def rename_folder(folder_id: str, name: str) -> dict | None:
    cleaned = _clean_folder_name(name)
    try:
        with connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM folders WHERE id = ?", (folder_id,)
            ).fetchone()
            if exists is None:
                return None
            duplicate = conn.execute(
                "SELECT 1 FROM folders WHERE name = ? COLLATE NOCASE AND id != ?",
                (cleaned, folder_id),
            ).fetchone()
            if duplicate is not None:
                raise ValueError("已有同名文件夹，请换一个名称。")
            conn.execute(
                "UPDATE folders SET name = ?, updated_at = ? WHERE id = ?",
                (cleaned, now_iso(), folder_id),
            )
    except sqlite3.IntegrityError:
        raise ValueError("已有同名文件夹，请换一个名称。") from None
    return get_folder(folder_id)


def delete_folder(folder_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id FROM folders WHERE id = ?", (folder_id,)).fetchone()
        if row is None:
            return None
        count = conn.execute(
            "SELECT COUNT(*) FROM documents WHERE folder_id = ?", (folder_id,)
        ).fetchone()[0]
        conn.execute(
            "UPDATE documents SET folder_id = NULL, updated_at = ? WHERE folder_id = ?",
            (now_iso(), folder_id),
        )
        conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        _record_tombstone(conn, "folders", folder_id)
    return {"ok": True, "id": folder_id, "moved_documents": count}


def set_document_folder(doc_id: str, folder_id: str | None) -> bool:
    cleaned = (folder_id or "").strip() or None
    with connect() as conn:
        if cleaned is not None:
            folder = conn.execute(
                "SELECT 1 FROM folders WHERE id = ?", (cleaned,)
            ).fetchone()
            if folder is None:
                raise ValueError("文件夹不存在，可能已经被删除。")
        cur = conn.execute(
            "UPDATE documents SET folder_id = ?, updated_at = ? WHERE id = ?",
            (cleaned, now_iso(), doc_id),
        )
        return cur.rowcount > 0


# -------------------------------------------------------------- ink

def get_document_ink(doc_id: str) -> dict:
    """Return freehand ink strokes for a document, keyed by page block id."""
    with connect() as conn:
        row = conn.execute(
            "SELECT pages_json, updated_at FROM document_ink WHERE doc_id = ?", (doc_id,)
        ).fetchone()
    if row is None:
        return {"pages": {}, "updated_at": None}
    pages = _json(row["pages_json"], {})
    if not isinstance(pages, dict):
        pages = {}
    return {"pages": pages, "updated_at": row["updated_at"]}


def save_document_ink(doc_id: str, pages: dict) -> dict:
    """Replace all ink pages for a document. Raises ValueError when the document is missing."""
    timestamp = now_iso()
    payload = json.dumps(pages, ensure_ascii=False, separators=(",", ":"))
    with connect() as conn:
        exists = conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if exists is None:
            raise ValueError("文档不存在")
        conn.execute(
            "INSERT INTO document_ink (doc_id, pages_json, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(doc_id) DO UPDATE SET pages_json = excluded.pages_json, "
            "updated_at = excluded.updated_at",
            (doc_id, payload, timestamp),
        )
    return {"pages": pages, "updated_at": timestamp}


# -------------------------------------------------------------- mindmaps

def get_mindmap(doc_id: str) -> dict | None:
    """Return the saved knowledge mindmap for a document, or None."""
    with connect() as conn:
        row = conn.execute(
            "SELECT title, nodes_json, source, created_at, updated_at "
            "FROM mindmaps WHERE doc_id = ?",
            (doc_id,),
        ).fetchone()
    if row is None:
        return None
    nodes = _json(row["nodes_json"], [])
    if not isinstance(nodes, list):
        nodes = []
    return {
        "title": row["title"],
        "nodes": nodes,
        "source": row["source"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def save_mindmap(doc_id: str, title: str, nodes: list, source: str) -> dict:
    """Create or replace a document's mindmap. Raises ValueError when the document is missing."""
    timestamp = now_iso()
    payload = json.dumps(nodes, ensure_ascii=False, separators=(",", ":"))
    with connect() as conn:
        exists = conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if exists is None:
            raise ValueError("文档不存在")
        conn.execute(
            "INSERT INTO mindmaps (doc_id, title, nodes_json, source, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(doc_id) DO UPDATE SET title = excluded.title, "
            "nodes_json = excluded.nodes_json, source = excluded.source, "
            "updated_at = excluded.updated_at",
            (doc_id, title, payload, source, timestamp, timestamp),
        )
        row = conn.execute(
            "SELECT title, nodes_json, source, created_at, updated_at "
            "FROM mindmaps WHERE doc_id = ?",
            (doc_id,),
        ).fetchone()
    return {
        "title": row["title"],
        "nodes": _json(row["nodes_json"], []),
        "source": row["source"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_mindmaps() -> list[dict]:
    """List every saved mindmap together with its document title for batch export."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT m.doc_id, m.title, m.nodes_json, m.source, m.created_at, m.updated_at, "
            "COALESCE(d.title, '') AS doc_title "
            "FROM mindmaps m LEFT JOIN documents d ON d.id = m.doc_id"
        ).fetchall()
    result = []
    for row in rows:
        nodes = _json(row["nodes_json"], [])
        if not isinstance(nodes, list):
            nodes = []
        result.append(
            {
                "doc_id": row["doc_id"],
                "doc_title": row["doc_title"],
                "title": row["title"],
                "nodes": nodes,
                "source": row["source"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    result.sort(
        key=lambda item: (
            (item["doc_title"] or "未命名资料").casefold(),
            (item["title"] or "知识导图").casefold(),
            str(item["doc_id"] or ""),
        )
    )
    return result


# -------------------------------------------------------------- annotations

def create_annotation(doc_id: str, block_id: str, start: int, end: int, note: str, color: str) -> dict:
    color = color if color in ALLOWED_COLORS else "red"
    note = (note or "").strip()[:5000]
    start, end = int(start), int(end)
    with connect() as conn:
        doc = conn.execute("SELECT blocks_json FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if doc is None:
            raise ValueError("文档不存在")
        blocks = _json(doc["blocks_json"], [])
        block = next((b for b in blocks if b.get("id") == block_id), None)
        if block is None:
            raise ValueError("找不到对应段落，请刷新页面后重试")
        text = block.get("text", "")
        if start < 0 or end > len(text) or end <= start:
            raise ValueError("选区超出段落范围，请重新选择")
        quote = text[start:end]
        if not quote.strip():
            raise ValueError("不能标记空白内容")
        overlap = conn.execute(
            """SELECT id FROM annotations
               WHERE doc_id = ? AND block_id = ? AND start_offset < ? AND end_offset > ? LIMIT 1""",
            (doc_id, block_id, end, start),
        ).fetchone()
        if overlap:
            raise ValueError("这段文字已经有标记了，可以点击已有标记修改")
        ann_id = new_id()
        stamp = now_iso()
        conn.execute(
            """INSERT INTO annotations
            (id, doc_id, block_id, start_offset, end_offset, quote, note, color, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ann_id, doc_id, block_id, start, end, quote, note, color, stamp, stamp),
        )
        row = conn.execute("SELECT * FROM annotations WHERE id = ?", (ann_id,)).fetchone()
    return annotation_to_dict(row)


def annotation_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "doc_id": row["doc_id"],
        "block_id": row["block_id"],
        "start": row["start_offset"],
        "end": row["end_offset"],
        "quote": row["quote"],
        "note": row["note"],
        "color": row["color"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_annotations(doc_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM annotations WHERE doc_id = ? ORDER BY created_at, id", (doc_id,)
        ).fetchall()
    return [annotation_to_dict(row) for row in rows]


def get_annotation(ann_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM annotations WHERE id = ?", (ann_id,)).fetchone()
    return annotation_to_dict(row) if row else None


def update_annotation(ann_id: str, *, note: Any = UNSET, color: Any = UNSET) -> dict | None:
    fields: list[str] = []
    values: list[Any] = []
    if note is not UNSET:
        fields.append("note = ?")
        values.append((note or "").strip()[:5000])
    if color is not UNSET:
        if color not in ALLOWED_COLORS:
            raise ValueError("不支持的标记颜色")
        fields.append("color = ?")
        values.append(color)
    if not fields:
        return get_annotation(ann_id)
    fields.append("updated_at = ?")
    values.append(now_iso())
    values.append(ann_id)
    with connect() as conn:
        cur = conn.execute(f"UPDATE annotations SET {', '.join(fields)} WHERE id = ?", values)
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM annotations WHERE id = ?", (ann_id,)).fetchone()
    return annotation_to_dict(row)


def delete_annotation(ann_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM annotations WHERE id = ?", (ann_id,))
        if cur.rowcount > 0:
            _record_tombstone(conn, "annotations", ann_id)
        return cur.rowcount > 0


# ------------------------------------------------------------------ questions

def question_fingerprint(question: str) -> str:
    normalized = re.sub(r"\s+", "", question or "").lower()
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()


def normalize_question_item(item: dict) -> dict | None:
    """把 AI 或本地生成的题目整理成可入库的结构，返回 None 表示无效。"""
    qtype = item.get("type") or "fill_blank"
    if qtype not in QUESTION_TYPES:
        qtype = "fill_blank"
    question = str(item.get("question") or "").strip()
    if not question:
        return None
    if qtype == "fill_blank" and "____" not in question:
        question = question.replace("（ ）", "____").replace("( )", "____")
        if "____" not in question:
            return None
    options = item.get("options") or []
    if not isinstance(options, list):
        options = []
    options = [str(opt).strip() for opt in options if str(opt).strip()][:8]
    if qtype == "single_choice" and len(options) < 2:
        return None
    if qtype == "single_choice":
        # 保证选项带 A/B/C... 前缀，方便统一判分
        normalized_options = []
        for idx, opt in enumerate(options):
            letter = chr(65 + idx)
            if not re.match(r"^[A-H][\.、:：)）]\s*", opt):
                opt = f"{letter}. {opt}"
            normalized_options.append(opt)
        options = normalized_options
    answer = str(item.get("answer") or "").strip()
    if not answer:
        return None
    if qtype == "true_false":
        answer = normalize_true_false(answer) or answer
    return {
        "type": qtype,
        "question": question[:5000],
        "options": options,
        "answer": answer[:1000],
        "explanation": str(item.get("explanation") or "").strip()[:3000],
    }


def normalize_true_false(value: str) -> str | None:
    text = (value or "").strip().lower()
    if text in {"对", "正确", "true", "t", "yes", "y", "√", "是", "1"}:
        return "正确"
    if text in {"错", "错误", "false", "f", "no", "n", "×", "否", "0"}:
        return "错误"
    return None


def insert_questions(
    items: Iterable[dict],
    *,
    doc_id: str | None,
    source_title: str,
    origin: str,
    difficulty: str = "medium",
    source_url: str = "",
) -> list[dict]:
    inserted_ids: list[str] = []
    seen: set[str] = set()
    with connect() as conn:
        for raw in items:
            item = normalize_question_item(raw)
            if item is None:
                continue
            fp = question_fingerprint(item["question"])
            if fp in seen:
                continue
            seen.add(fp)
            qid = new_id()
            stamp = now_iso()
            item_source_url = str(raw.get("source_url") or source_url or "").strip()
            cur = conn.execute(
                """INSERT OR IGNORE INTO questions
                (id, doc_id, source_title, type, question, options_json, answer, explanation,
                 difficulty, origin, source_url, fingerprint, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    qid, doc_id, source_title[:300], item["type"], item["question"],
                    json.dumps(item["options"], ensure_ascii=False), item["answer"],
                    item["explanation"], difficulty, origin, item_source_url[:1000], fp, stamp,
                ),
            )
            if cur.rowcount:
                inserted_ids.append(qid)
    return [q for q in (get_question(qid) for qid in inserted_ids) if q is not None]


def _question_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "doc_id": row["doc_id"],
        "source_title": row["source_title"],
        "type": row["type"],
        "question": row["question"],
        "options": _json(row["options_json"], []),
        "answer": row["answer"],
        "explanation": row["explanation"],
        "difficulty": row["difficulty"],
        "origin": row["origin"],
        "source_url": row["source_url"],
        "created_at": row["created_at"],
        "attempts": row["attempts"] if "attempts" in row.keys() else 0,
        "correct_attempts": row["correct_attempts"] if "correct_attempts" in row.keys() else 0,
    }


def get_question(question_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """SELECT q.*,
                      (SELECT COUNT(*) FROM attempts a WHERE a.question_id = q.id) AS attempts,
                      (SELECT COUNT(*) FROM attempts a WHERE a.question_id = q.id AND a.correct = 1) AS correct_attempts
               FROM questions q WHERE q.id = ?""",
            (question_id,),
        ).fetchone()
    return _question_dict(row) if row else None


def list_questions(*, doc_id: str | None = None, qtype: str | None = None, search: str = "") -> list[dict]:
    sql = """SELECT q.*,
                    (SELECT COUNT(*) FROM attempts a WHERE a.question_id = q.id) AS attempts,
                    (SELECT COUNT(*) FROM attempts a WHERE a.question_id = q.id AND a.correct = 1) AS correct_attempts
             FROM questions q WHERE 1=1"""
    params: list[Any] = []
    if doc_id:
        sql += " AND q.doc_id = ?"
        params.append(doc_id)
    if qtype:
        sql += " AND q.type = ?"
        params.append(qtype)
    if search.strip():
        sql += " AND (q.question LIKE ? OR q.answer LIKE ? OR q.source_title LIKE ?)"
        like = f"%{search.strip()}%"
        params.extend([like, like, like])
    sql += " ORDER BY q.created_at DESC, q.id DESC"
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_question_dict(row) for row in rows]


def delete_question(question_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM questions WHERE id = ?", (question_id,))
        if cur.rowcount > 0:
            _record_tombstone(conn, "questions", question_id)
        return cur.rowcount > 0


def record_attempt(question_id: str, answer: str, correct: bool) -> dict:
    attempt_id = new_id()
    with connect() as conn:
        conn.execute(
            "INSERT INTO attempts (id, question_id, answer, correct, created_at) VALUES (?, ?, ?, ?, ?)",
            (attempt_id, question_id, answer[:2000], 1 if correct else 0, now_iso()),
        )
    return {"id": attempt_id, "correct": correct}


# ------------------------------------------------------------------ dialogues

def dialogue_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "topic": row["topic"],
        "scenario": row["scenario"],
        "level": row["level"],
        "ai_role": row["ai_role"],
        "user_role": row["user_role"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def message_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "dialogue_id": row["dialogue_id"],
        "role": row["role"],
        "content": row["content"],
        "extra": _json(row["extra_json"], {}),
        "created_at": row["created_at"],
    }


def create_dialogue(
    *, topic: str, scenario: str, level: str, ai_role: str, user_role: str,
    opening_content: str, opening_extra: dict,
) -> dict:
    dialogue_id = new_id()
    stamp = now_iso()
    with connect() as conn:
        conn.execute(
            """INSERT INTO dialogues (id, topic, scenario, level, ai_role, user_role, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (dialogue_id, topic[:200], scenario[:2000], level[:10], ai_role[:100], user_role[:100], stamp, stamp),
        )
        conn.execute(
            "INSERT INTO messages (id, dialogue_id, role, content, extra_json, created_at) VALUES (?, ?, 'assistant', ?, ?, ?)",
            (new_id(), dialogue_id, opening_content, json.dumps(opening_extra, ensure_ascii=False), stamp),
        )
    return get_dialogue(dialogue_id)  # type: ignore[return-value]


def get_dialogue(dialogue_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM dialogues WHERE id = ?", (dialogue_id,)).fetchone()
        if row is None:
            return None
        messages = conn.execute(
            "SELECT * FROM messages WHERE dialogue_id = ? ORDER BY created_at, rowid", (dialogue_id,)
        ).fetchall()
    result = dialogue_dict(row)
    result["messages"] = [message_dict(m) for m in messages]
    return result


def list_dialogues() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT d.*,
                      (SELECT COUNT(*) FROM messages m WHERE m.dialogue_id = d.id) AS message_count
               FROM dialogues d ORDER BY d.updated_at DESC, d.rowid DESC"""
        ).fetchall()
    result = []
    for row in rows:
        item = dialogue_dict(row)
        item["message_count"] = row["message_count"]
        result.append(item)
    return result


def append_exchange(dialogue_id: str, user_content: str, assistant_content: str, assistant_extra: dict) -> dict | None:
    stamp = now_iso()
    with connect() as conn:
        exists = conn.execute("SELECT id FROM dialogues WHERE id = ?", (dialogue_id,)).fetchone()
        if exists is None:
            return None
        user_id = new_id()
        assistant_id = new_id()
        conn.execute(
            "INSERT INTO messages (id, dialogue_id, role, content, extra_json, created_at) VALUES (?, ?, 'user', ?, '{}', ?)",
            (user_id, dialogue_id, user_content, stamp),
        )
        conn.execute(
            "INSERT INTO messages (id, dialogue_id, role, content, extra_json, created_at) VALUES (?, ?, 'assistant', ?, ?, ?)",
            (assistant_id, dialogue_id, assistant_content, json.dumps(assistant_extra, ensure_ascii=False), stamp),
        )
        conn.execute("UPDATE dialogues SET updated_at = ? WHERE id = ?", (stamp, dialogue_id))
        rows = conn.execute(
            "SELECT * FROM messages WHERE id IN (?, ?)", (user_id, assistant_id)
        ).fetchall()
    return get_dialogue(dialogue_id)


def delete_dialogue(dialogue_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM dialogues WHERE id = ?", (dialogue_id,))
        if cur.rowcount > 0:
            _record_tombstone(conn, "dialogues", dialogue_id)
        return cur.rowcount > 0


# ------------------------------------------------------------------- settings

def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    with connect() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    for row in rows:
        if row["key"] in settings:
            settings[row["key"]] = _json(row["value"], settings[row["key"]])
    return settings


def save_settings(updates: dict) -> dict:
    allowed = set(DEFAULT_SETTINGS)
    with connect() as conn:
        for key, value in updates.items():
            if key not in allowed:
                continue
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )
    return load_settings()


# ---------------------------------------------------------------------- stats

def get_stats() -> dict:
    with connect() as conn:
        totals = {
            "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
            "annotations": conn.execute("SELECT COUNT(*) FROM annotations").fetchone()[0],
            "questions": conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0],
            "dialogues": conn.execute("SELECT COUNT(*) FROM dialogues").fetchone()[0],
            "attempts": conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0],
            "correct_attempts": conn.execute("SELECT COUNT(*) FROM attempts WHERE correct = 1").fetchone()[0],
            "notes": conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0],
        }
    return totals
