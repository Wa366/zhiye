"""局域网双端同步：快照合并、文件传输与配对服务。

同步只在本机与配对设备之间传输学习数据；AI 设置和 API Key 不参与同步。
"""
from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import db
from .config import (
    APP_NAME,
    APP_VERSION,
    MAX_UPLOAD_BYTES,
    db_path,
    ensure_data_dirs,
    library_dir,
    temp_dir,
)

PROTOCOL_VERSION = 1
DEFAULT_HOST_PORT = 23862
TOKEN_HEADER = "X-Zhiye-Sync-Code"
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAX_SYNC_BODY = 512 * 1024 * 1024

TABLE_SPECS: dict[str, dict[str, Any]] = {
    "folders": {
        "columns": ("id", "name", "created_at", "updated_at"),
        "pk": ("id",),
    },
    "documents": {
        "columns": (
            "id", "title", "filename", "ext", "size", "format", "blocks_json",
            "outline_json", "meta_json", "char_count", "progress", "furthest_progress",
            "created_at", "last_opened_at", "folder_id", "source_hash", "updated_at",
        ),
        "pk": ("id",),
    },
    "annotations": {
        "columns": (
            "id", "doc_id", "block_id", "start_offset", "end_offset", "quote",
            "note", "color", "created_at", "updated_at",
        ),
        "pk": ("id",),
    },
    "questions": {
        "columns": (
            "id", "doc_id", "source_title", "type", "question", "options_json",
            "answer", "explanation", "difficulty", "origin", "source_url",
            "fingerprint", "created_at",
        ),
        "pk": ("id",),
    },
    "attempts": {
        "columns": ("id", "question_id", "answer", "correct", "created_at"),
        "pk": ("id",),
    },
    "dialogues": {
        "columns": (
            "id", "topic", "scenario", "level", "ai_role", "user_role",
            "created_at", "updated_at",
        ),
        "pk": ("id",),
    },
    "messages": {
        "columns": ("id", "dialogue_id", "role", "content", "extra_json", "created_at"),
        "pk": ("id",),
    },
    "document_ink": {
        "columns": ("doc_id", "pages_json", "updated_at"),
        "pk": ("doc_id",),
    },
    "mindmaps": {
        "columns": ("doc_id", "title", "nodes_json", "source", "created_at", "updated_at"),
        "pk": ("doc_id",),
    },
    "notes": {
        "columns": ("id", "title", "content", "doc_id", "created_at", "updated_at"),
        "pk": ("id",),
    },
    "vocab_progress": {
        "columns": (
            "word", "level", "seen_count", "correct_count", "wrong_count",
            "stage", "due_at", "first_asked_at", "last_asked_at", "last_mode",
            "updated_at",
        ),
        "pk": ("word",),
    },
}
TABLE_ORDER = (
    "folders", "documents", "annotations", "questions", "attempts",
    "dialogues", "messages", "document_ink", "mindmaps", "notes",
    "vocab_progress",
)
UNIQUE_TABLES = ("folders", "questions")

_host_lock = threading.RLock()
_operation_lock = threading.RLock()
_host_server: ThreadingHTTPServer | None = None
_host_thread: threading.Thread | None = None
_host_port: int | None = None
_host_code: str = ""


class _HTTPError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = int(status)
        self.detail = str(detail)


# ----------------------------------------------------------------- helpers


def _now() -> str:
    return db.now_iso()


def _ts(value: Any) -> float:
    if not value:
        return float("-inf")
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return float("-inf")


def _canonical(row: dict) -> str:
    clean = {key: value for key, value in row.items() if not str(key).startswith("_")}
    return json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _pick(row_a: dict | None, row_b: dict | None, *, ts_field: str) -> dict | None:
    if row_a is None:
        return dict(row_b) if row_b is not None else None
    if row_b is None:
        return dict(row_a)
    time_a = _ts(row_a.get(ts_field))
    time_b = _ts(row_b.get(ts_field))
    if time_a != time_b:
        return dict(row_a if time_a > time_b else row_b)
    return dict(row_a if _canonical(row_a) >= _canonical(row_b) else row_b)


def _float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _compact_code(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _normalize_code(value: Any) -> str:
    return _compact_code(value)


def _format_code(code: str) -> str:
    compact = _normalize_code(code)
    if len(compact) == 8:
        return compact[:4] + "-" + compact[4:]
    return compact


def _new_pair_code() -> str:
    return "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))


def _device_name() -> str:
    raw = os.environ.get("ZHIYE_DEVICE_NAME") or socket.gethostname() or "知页设备"
    name = " ".join(str(raw).split()).strip() or "知页设备"
    return name[:80]


def _local_get(key: str, default: Any = None) -> Any:
    with db.connect() as conn:
        row = conn.execute("SELECT value FROM sync_local WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value"])
    except (TypeError, ValueError):
        return row["value"]


def _local_set(key: str, value: Any) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO sync_local (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )


def _ensure_device_id() -> str:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT value FROM sync_local WHERE key = 'device_id'"
        ).fetchone()
        if row is not None:
            try:
                value = json.loads(row["value"])
            except (TypeError, ValueError):
                value = row["value"]
            if isinstance(value, str) and value.strip():
                return value.strip()
        value = uuid.uuid4().hex
        conn.execute(
            "INSERT INTO sync_local (key, value) VALUES ('device_id', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(value),),
        )
        return value


def _ensure_host_code() -> str:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT value FROM sync_local WHERE key = 'host_code'"
        ).fetchone()
        if row is not None:
            try:
                value = json.loads(row["value"])
            except (TypeError, ValueError):
                value = row["value"]
            compact = _normalize_code(value)
            if len(compact) == 8:
                return compact
        value = _new_pair_code()
        conn.execute(
            "INSERT INTO sync_local (key, value) VALUES ('host_code', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(value),),
        )
        return value


def device_identity() -> dict:
    return {"id": _ensure_device_id(), "name": _device_name()}


def _record_last_sync(role: str, peer: dict, *, files_uploaded: int = 0, files_downloaded: int = 0) -> None:
    _local_set("last_sync", {
        "at": _now(),
        "role": role,
        "peer": {
            "name": str((peer or {}).get("name") or "另一台设备")[:80],
            "id": str((peer or {}).get("id") or ""),
        },
        "files_uploaded": int(files_uploaded),
        "files_downloaded": int(files_downloaded),
    })


# ------------------------------------------------------------------ files


def _sha256_path(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _stage_dir() -> Path:
    path = temp_dir() / "sync-incoming"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _inside_library(path: Path) -> bool:
    try:
        path.resolve().relative_to(library_dir().resolve())
        return True
    except (OSError, ValueError):
        return False


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _copy_atomic(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(destination.name + ".sync-tmp")
    shutil.copy2(source, tmp)
    os.replace(tmp, destination)


def _doc_storage_path(doc: dict) -> Path:
    filename = str(doc.get("filename") or "").strip()
    if not filename:
        filename = "file" + str(doc.get("ext") or "")
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[:120].strip("._-") or "file"
    return library_dir() / (str(doc.get("id")) + "_" + safe)


def _ensure_hashes(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT id, path, size, source_hash FROM documents"
    ).fetchall()
    for row in rows:
        path_text = str(row["path"] or "").strip()
        if not path_text:
            continue
        path = Path(path_text)
        if not path.is_file():
            continue
        current = str(row["source_hash"] or "")
        try:
            actual_size = path.stat().st_size
        except OSError:
            continue
        if current and actual_size == int(row["size"] or 0):
            continue
        digest = _sha256_path(path)
        if digest != current:
            conn.execute(
                "UPDATE documents SET source_hash = ? WHERE id = ?",
                (digest, row["id"]),
            )


def _local_file_map() -> dict[str, Path]:
    with db.connect() as conn:
        _ensure_hashes(conn)
        rows = conn.execute(
            "SELECT id, path, source_hash FROM documents ORDER BY id"
        ).fetchall()
    result: dict[str, Path] = {}
    for row in rows:
        hash_value = str(row["source_hash"] or "")
        if not hash_value:
            continue
        path = Path(str(row["path"] or ""))
        if path.is_file():
            result.setdefault(hash_value, path)
    return result


def _file_manifest() -> dict:
    files = _local_file_map()
    return {
        "protocol": PROTOCOL_VERSION,
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "device": device_identity(),
        "hashes": sorted(files),
        "generated_at": _now(),
    }


def _ping_payload() -> dict:
    return {
        "ok": True,
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "protocol": PROTOCOL_VERSION,
        "device": device_identity(),
    }


def _lan_addresses() -> list[str]:
    addresses: set[str] = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(item[4][0])
    except OSError:
        pass
    for target in (("8.8.8.8", 80), ("1.1.1.1", 80), ("192.168.1.1", 80)):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.settimeout(0.2)
                sock.connect(target)
                addresses.add(sock.getsockname()[0])
            finally:
                sock.close()
        except OSError:
            pass
    result = []
    for raw in addresses:
        try:
            ip = ipaddress_ipv4(raw)
        except ValueError:
            continue
        if ip:
            result.append(ip)
    return sorted(set(result))


def ipaddress_ipv4(raw: str) -> str | None:
    """Return a usable LAN IPv4 without importing ipaddress at module import time."""
    import ipaddress

    try:
        parsed = ipaddress.ip_address(str(raw))
    except ValueError:
        return None
    if parsed.version != 4 or parsed.is_loopback or parsed.is_link_local or parsed.is_unspecified or parsed.is_multicast:
        return None
    return str(parsed)


# ---------------------------------------------------------------- snapshot


def _table_rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    spec = TABLE_SPECS[table]
    columns = ", ".join(spec["columns"])
    if table == "messages":
        sql = f"SELECT rowid AS _rowid, {columns} FROM {table}"
    else:
        sql = f"SELECT {columns} FROM {table}"
    rows = [dict(row) for row in conn.execute(sql).fetchall()]
    rows.sort(key=lambda row: tuple(str(row.get(key, "")) for key in spec["pk"]))
    return rows


def build_snapshot() -> dict:
    ensure_data_dirs()
    with db.connect() as conn:
        _ensure_hashes(conn)
        tables = {table: _table_rows(conn, table) for table in TABLE_ORDER}
        tombstones = [
            dict(row)
            for row in conn.execute(
                "SELECT kind, id, deleted_at FROM sync_tombstones ORDER BY kind, id"
            ).fetchall()
        ]
    files = []
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, path, source_hash FROM documents ORDER BY id"
        ).fetchall()
    for row in rows:
        hash_value = str(row["source_hash"] or "")
        if not hash_value:
            continue
        path = Path(str(row["path"] or ""))
        if not path.is_file():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        files.append({"doc_id": row["id"], "hash": hash_value, "size": size})
    return {
        "protocol": PROTOCOL_VERSION,
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "device": device_identity(),
        "generated_at": _now(),
        "tables": tables,
        "tombstones": tombstones,
        "files": files,
    }


def _snapshot_tables(snapshot: dict) -> dict:
    tables = snapshot.get("tables") if isinstance(snapshot, dict) else None
    if not isinstance(tables, dict):
        raise ValueError("同步数据格式不正确。")
    result = {}
    for table in TABLE_ORDER:
        rows = tables.get(table, [])
        if not isinstance(rows, list):
            raise ValueError("同步数据格式不正确。")
        result[table] = [dict(row) for row in rows if isinstance(row, dict)]
    return result


def _snapshot_tombstones(snapshot: dict) -> list[dict]:
    raw = snapshot.get("tombstones") if isinstance(snapshot, dict) else None
    if not isinstance(raw, list):
        return []
    result = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        record_id = str(item.get("id") or "")
        if kind not in TABLE_SPECS or not record_id:
            continue
        result.append({
            "kind": kind,
            "id": record_id,
            "deleted_at": str(item.get("deleted_at") or _now()),
        })
    return result


def _tombstone_map(snapshot: dict) -> dict[tuple[str, str], dict]:
    result: dict[tuple[str, str], dict] = {}
    for item in _snapshot_tombstones(snapshot):
        key = (item["kind"], item["id"])
        previous = result.get(key)
        if previous is None or _ts(item["deleted_at"]) > _ts(previous["deleted_at"]):
            result[key] = item
    return result


def _rows_by_key(rows: list[dict], table: str) -> dict[tuple, dict]:
    pk = TABLE_SPECS[table]["pk"]
    result: dict[tuple, dict] = {}
    for row in rows:
        key = tuple(row.get(field) for field in pk)
        if any(value is None or value == "" for value in key):
            continue
        result[key] = row
    return result


def _merge_simple(
    table: str,
    left_rows: list[dict],
    right_rows: list[dict],
    tombstones: dict[tuple[str, str], dict],
    ts_field: str,
) -> list[dict]:
    combined: dict[tuple, dict] = {}
    for row in left_rows + right_rows:
        key = tuple(row.get(field) for field in TABLE_SPECS[table]["pk"])
        if any(value is None or value == "" for value in key):
            continue
        previous = combined.get(key)
        combined[key] = _pick(previous, row, ts_field=ts_field)
    result = []
    for row in combined.values():
        key = (table, str(row.get(TABLE_SPECS[table]["pk"][0])))
        if key in tombstones:
            continue
        result.append(row)
    return result


def _add_tombstone(tombstones: dict[tuple[str, str], dict], kind: str, record_id: str) -> None:
    key = (kind, record_id)
    if key not in tombstones:
        tombstones[key] = {"kind": kind, "id": record_id, "deleted_at": _now()}


def merge_snapshots(local_snapshot: dict, remote_snapshot: dict) -> dict:
    local_tables = _snapshot_tables(local_snapshot)
    remote_tables = _snapshot_tables(remote_snapshot)
    tombstones = _tombstone_map(local_snapshot)
    for key, item in _tombstone_map(remote_snapshot).items():
        previous = tombstones.get(key)
        if previous is None or _ts(item["deleted_at"]) > _ts(previous["deleted_at"]):
            tombstones[key] = item

    # Folders: merge by id, then unify case-insensitive duplicate names.
    folder_by_id: dict[str, dict] = {}
    for row in local_tables["folders"] + remote_tables["folders"]:
        folder_id = str(row.get("id") or "")
        if not folder_id:
            continue
        folder_by_id[folder_id] = _pick(folder_by_id.get(folder_id), row, ts_field="updated_at") or row
    folder_by_id = {
        key: value for key, value in folder_by_id.items()
        if ("folders", key) not in tombstones
    }
    name_groups: dict[str, list[dict]] = {}
    for row in folder_by_id.values():
        name_groups.setdefault(str(row.get("name") or "").casefold(), []).append(row)
    folder_map: dict[str, str] = {}
    merged_folders: list[dict] = []
    for rows in name_groups.values():
        canonical = min(rows, key=lambda row: (_ts(row.get("created_at")), str(row.get("id"))))
        canonical_id = str(canonical["id"])
        folder_map[canonical_id] = canonical_id
        merged_folders.append(canonical)
        for row in rows:
            if row is canonical:
                continue
            dropped_id = str(row.get("id"))
            folder_map[dropped_id] = canonical_id
            _add_tombstone(tombstones, "folders", dropped_id)

    # Documents: metadata/progress are merged separately so a recent read does not
    # overwrite a title or folder change made on another device.
    doc_groups: dict[str, list[dict]] = {}
    for row in local_tables["documents"] + remote_tables["documents"]:
        doc_id = str(row.get("id") or "")
        if not doc_id:
            continue
        if ("documents", doc_id) in tombstones:
            continue
        doc_groups.setdefault(doc_id, []).append(row)
    merged_docs: list[dict] = []
    for doc_id, rows in doc_groups.items():
        base = rows[0]
        for row in rows[1:]:
            base = _pick(base, row, ts_field="updated_at") or base
        base = dict(base)
        if not str(base.get("source_hash") or ""):
            for row in rows:
                if row is base:
                    continue
                source_hash = str(row.get("source_hash") or "")
                if source_hash:
                    base["source_hash"] = source_hash
                    break
        progress_rows = [row for row in rows if row.get("last_opened_at")]
        progress_row = base
        if progress_rows:
            progress_row = max(
                progress_rows,
                key=lambda row: (_ts(row.get("last_opened_at")), _canonical(row)),
            )
        base["furthest_progress"] = max(_float(row.get("furthest_progress")) for row in rows)
        if progress_row is not base:
            base["progress"] = progress_row.get("progress")
            base["last_opened_at"] = progress_row.get("last_opened_at")
        else:
            base["last_opened_at"] = base.get("last_opened_at")
        base["folder_id"] = folder_map.get(str(base.get("folder_id") or ""))
        merged_docs.append(base)

    doc_ids = {str(row.get("id")) for row in merged_docs}

    # Annotations: newest edit wins; drop rows for documents that no longer exist.
    annotations = _merge_simple(
        "annotations", local_tables["annotations"], remote_tables["annotations"],
        tombstones, "updated_at",
    )
    annotations = [row for row in annotations if str(row.get("doc_id")) in doc_ids]

    # Questions: fingerprint collisions are canonicalised deterministically, and
    # attempts are remapped to the surviving question id.
    question_candidates: dict[str, dict] = {}
    for row in local_tables["questions"] + remote_tables["questions"]:
        question_id = str(row.get("id") or "")
        if not question_id or ("questions", question_id) in tombstones:
            continue
        previous = question_candidates.get(question_id)
        question_candidates[question_id] = _pick(previous, row, ts_field="created_at") or row
    question_groups: dict[str, list[dict]] = {}
    for row in question_candidates.values():
        fingerprint = str(row.get("fingerprint") or "")
        key = fingerprint if fingerprint else "id:" + str(row.get("id"))
        question_groups.setdefault(key, []).append(row)
    question_map: dict[str, str] = {}
    merged_questions: list[dict] = []
    for rows in question_groups.values():
        canonical = min(rows, key=lambda row: (_ts(row.get("created_at")), str(row.get("id"))))
        canonical_id = str(canonical["id"])
        question_map[canonical_id] = canonical_id
        question = dict(canonical)
        if str(question.get("doc_id") or "") not in doc_ids:
            question["doc_id"] = None
        merged_questions.append(question)
        for row in rows:
            if row is canonical:
                continue
            dropped_id = str(row.get("id"))
            question_map[dropped_id] = canonical_id
            _add_tombstone(tombstones, "questions", dropped_id)

    # Attempts are append-only but need their question ids remapped.
    attempts: list[dict] = []
    seen_attempts: dict[str, dict] = {}
    for row in local_tables["attempts"] + remote_tables["attempts"]:
        attempt_id = str(row.get("id") or "")
        if not attempt_id or ("attempts", attempt_id) in tombstones:
            continue
        mapped_question = question_map.get(str(row.get("question_id") or ""))
        if mapped_question is None:
            continue
        candidate = dict(row)
        candidate["question_id"] = mapped_question
        previous = seen_attempts.get(attempt_id)
        seen_attempts[attempt_id] = _pick(previous, candidate, ts_field="created_at") or candidate
    attempts = list(seen_attempts.values())

    dialogues = _merge_simple(
        "dialogues", local_tables["dialogues"], remote_tables["dialogues"],
        tombstones, "updated_at",
    )
    dialogue_ids = {str(row.get("id")) for row in dialogues}

    # Messages: keep append-only union; retain the source rowid only as an ordering
    # hint when importing a whole conversation onto a fresh device.
    messages_by_id: dict[str, dict] = {}
    for row in local_tables["messages"] + remote_tables["messages"]:
        message_id = str(row.get("id") or "")
        if not message_id or ("messages", message_id) in tombstones:
            continue
        if str(row.get("dialogue_id")) not in dialogue_ids:
            continue
        previous = messages_by_id.get(message_id)
        messages_by_id[message_id] = _pick(previous, row, ts_field="created_at") or row
    messages = list(messages_by_id.values())
    messages.sort(key=lambda row: (
        str(row.get("dialogue_id") or ""),
        _ts(row.get("created_at")),
        int(row.get("_rowid") or 0),
        str(row.get("id") or ""),
    ))

    ink = _merge_simple(
        "document_ink", local_tables["document_ink"], remote_tables["document_ink"],
        tombstones, "updated_at",
    )
    ink = [row for row in ink if str(row.get("doc_id")) in doc_ids]
    mindmaps = _merge_simple(
        "mindmaps", local_tables["mindmaps"], remote_tables["mindmaps"],
        tombstones, "updated_at",
    )
    mindmaps = [row for row in mindmaps if str(row.get("doc_id")) in doc_ids]
    # Notes may be standalone or link to a document. A note whose linked document
    # was deleted on either device survives as an unlinked note.
    notes = _merge_simple(
        "notes", local_tables["notes"], remote_tables["notes"],
        tombstones, "updated_at",
    )
    for row in notes:
        if str(row.get("doc_id") or "") and str(row.get("doc_id")) not in doc_ids:
            row["doc_id"] = None
    # Vocabulary progress is keyed by the word itself. The most recently
    # reviewed side wins; older records simply do not have this table.
    vocab_progress = _merge_simple(
        "vocab_progress", local_tables["vocab_progress"], remote_tables["vocab_progress"],
        tombstones, "updated_at",
    )

    def sort_rows(table: str, rows: list[dict]) -> list[dict]:
        pk = TABLE_SPECS[table]["pk"]
        return sorted(rows, key=lambda row: tuple(str(row.get(field) or "") for field in pk))

    return {
        "protocol": PROTOCOL_VERSION,
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "tables": {
            "folders": sort_rows("folders", merged_folders),
            "documents": sort_rows("documents", merged_docs),
            "annotations": sort_rows("annotations", annotations),
            "questions": sort_rows("questions", merged_questions),
            "attempts": sort_rows("attempts", attempts),
            "dialogues": sort_rows("dialogues", dialogues),
            "messages": messages,
            "document_ink": sort_rows("document_ink", ink),
            "mindmaps": sort_rows("mindmaps", mindmaps),
            "notes": sort_rows("notes", notes),
            "vocab_progress": sort_rows("vocab_progress", vocab_progress),
        },
        "tombstones": sorted(tombstones.values(), key=lambda item: (item["kind"], item["id"])),
    }


# ------------------------------------------------------------------- apply


def _prepare_document_paths(merged_docs: list[dict]) -> tuple[dict[str, str], set[str], set[str], list[Path]]:
    ensure_data_dirs()
    stage = _stage_dir()
    with db.connect() as conn:
        _ensure_hashes(conn)
        old_rows = conn.execute(
            "SELECT id, path, source_hash FROM documents"
        ).fetchall()
    old_docs = {row["id"]: (str(row["path"] or ""), str(row["source_hash"] or "")) for row in old_rows}
    existing_by_hash: dict[str, Path] = {}
    for path_text, hash_value in old_docs.values():
        if not hash_value:
            continue
        path = Path(path_text)
        if path.is_file() and hash_value not in existing_by_hash:
            existing_by_hash[hash_value] = path

    new_paths: dict[str, str] = {}
    used_stage_hashes: set[str] = set()
    for doc in merged_docs:
        doc_id = str(doc.get("id") or "")
        if not doc_id:
            continue
        hash_value = str(doc.get("source_hash") or "")
        old_path, old_hash = old_docs.get(doc_id, ("", ""))
        if hash_value and old_path and old_hash == hash_value:
            old_path_obj = Path(old_path)
            if old_path_obj.is_file():
                new_paths[doc_id] = old_path
                continue
        destination = _doc_storage_path(doc)
        source_path: Path | None = None
        if hash_value:
            staged = stage / hash_value
            if staged.is_file():
                source_path = staged
                used_stage_hashes.add(hash_value)
            elif hash_value in existing_by_hash:
                source_path = existing_by_hash[hash_value]
        if source_path is not None:
            try:
                if source_path.resolve() != destination.resolve():
                    _copy_atomic(source_path, destination)
                new_paths[doc_id] = str(destination)
            except OSError:
                new_paths[doc_id] = ""
        else:
            new_paths[doc_id] = ""

    merged_ids = set(new_paths)
    keep_paths = {path for path in new_paths.values() if path}
    cleanup: list[Path] = []
    for doc_id, (old_path, _old_hash) in old_docs.items():
        if not old_path:
            continue
        if doc_id in merged_ids and new_paths.get(doc_id):
            if new_paths[doc_id] == old_path:
                continue
        if doc_id in merged_ids and new_paths.get(doc_id) == "":
            # Do not destroy a file we still have just because hash metadata is absent.
            continue
        path = Path(old_path)
        if path in keep_paths:
            continue
        if _inside_library(path):
            cleanup.append(path)
    return new_paths, used_stage_hashes, set(), cleanup


def _apply_database(merged: dict, new_paths: dict[str, str]) -> None:
    tables = _snapshot_tables(merged)
    tombstones = _snapshot_tombstones(merged)
    merged_keys = {
        table: {
            tuple(str(row.get(field) or "") for field in TABLE_SPECS[table]["pk"])
            for row in tables[table]
        }
        for table in TABLE_ORDER
    }
    conn = sqlite3.connect(str(db_path()), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        for table in TABLE_ORDER:
            if table in UNIQUE_TABLES:
                conn.execute(f"DELETE FROM {table}")
                continue
            pk = TABLE_SPECS[table]["pk"]
            current = conn.execute(
                "SELECT " + ", ".join(pk) + f" FROM {table}"
            ).fetchall()
            for row in current:
                key = tuple(str(row[field] or "") for field in pk)
                if key not in merged_keys[table]:
                    where = " AND ".join(f"{field} = ?" for field in pk)
                    conn.execute(f"DELETE FROM {table} WHERE {where}", [row[field] for field in pk])
        for table in TABLE_ORDER:
            rows = tables[table]
            if table == "messages":
                rows = sorted(rows, key=lambda row: (
                    str(row.get("dialogue_id") or ""),
                    _ts(row.get("created_at")),
                    int(row.get("_rowid") or 0),
                    str(row.get("id") or ""),
                ))
            spec = TABLE_SPECS[table]
            columns = list(spec["columns"])
            extra_values = False
            if table == "documents":
                columns.append("path")
                extra_values = True
            pk = spec["pk"]
            placeholders = ", ".join("?" for _ in columns)
            if table in UNIQUE_TABLES:
                sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
            else:
                updates = [column for column in columns if column not in pk]
                update_clause = ", ".join(
                    f"{column} = excluded.{column}" for column in updates
                )
                sql = (
                    f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
                    f"ON CONFLICT ({', '.join(pk)}) DO UPDATE SET {update_clause}"
                )
            for row in rows:
                values = [row.get(column) for column in spec["columns"]]
                if extra_values:
                    values.append(new_paths.get(str(row.get("id") or ""), ""))
                conn.execute(sql, values)
        conn.execute("DELETE FROM sync_tombstones")
        for item in tombstones:
            conn.execute(
                "INSERT INTO sync_tombstones (kind, id, deleted_at) VALUES (?, ?, ?)",
                (item["kind"], item["id"], item["deleted_at"]),
            )
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError("同步后的数据引用关系不完整，已取消本次同步。")
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def apply_snapshot(snapshot: dict) -> dict:
    with _operation_lock:
        protocol = snapshot.get("protocol") if isinstance(snapshot, dict) else None
        if protocol is not None and int(protocol) != PROTOCOL_VERSION:
            raise ValueError("同步协议版本不一致，请把两台设备都更新到最新版。")
        tables = _snapshot_tables(snapshot)
        new_paths, used_stage_hashes, _unused, cleanup = _prepare_document_paths(
            tables["documents"]
        )
        _apply_database(snapshot, new_paths)
        for path in cleanup:
            _safe_unlink(path)
        stage = _stage_dir()
        for hash_value in used_stage_hashes:
            _safe_unlink(stage / hash_value)
        return {
            "documents": len(tables["documents"]),
            "annotations": len(tables["annotations"]),
            "questions": len(tables["questions"]),
            "dialogues": len(tables["dialogues"]),
            "mindmaps": len(tables["mindmaps"]),
            "notes": len(tables["notes"]),
            "vocab_progress": len(tables["vocab_progress"]),
        }


# --------------------------------------------------------------- host HTTP


def _current_host_code() -> str:
    with _host_lock:
        return _host_code


def _auth_required(handler: BaseHTTPRequestHandler) -> None:
    supplied = _normalize_code(handler.headers.get(TOKEN_HEADER, ""))
    current = _current_host_code()
    if not supplied or not current or not hmac.compare_digest(supplied, current):
        raise _HTTPError(401, "配对码不正确或已失效，请在同步中心查看最新配对码。")


def _read_body(handler: BaseHTTPRequestHandler, max_bytes: int) -> bytes:
    try:
        length = int(handler.headers.get("Content-Length") or "0")
    except ValueError:
        raise _HTTPError(400, "请求长度不正确。") from None
    if length <= 0:
        raise _HTTPError(400, "请求内容为空。")
    if length > max_bytes:
        raise _HTTPError(413, "同步内容过大，无法处理。")
    data = handler.rfile.read(length)
    if len(data) != length:
        raise _HTTPError(400, "同步内容没有接收完整，请重试。")
    return data


def _read_json(handler: BaseHTTPRequestHandler) -> dict:
    data = _read_body(handler, MAX_SYNC_BODY)
    try:
        if (handler.headers.get("Content-Encoding") or "").lower() == "gzip":
            data = gzip.decompress(data)
        payload = json.loads(data.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise _HTTPError(400, "同步数据格式不正确。") from None
    if not isinstance(payload, dict):
        raise _HTTPError(400, "同步数据格式不正确。")
    return payload


def _send_bytes(handler: BaseHTTPRequestHandler, status: int, body: bytes, content_type: str, *, encoding: str = "") -> None:
    try:
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        if encoding:
            handler.send_header("Content-Encoding", encoding)
        handler.end_headers()
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass


def _send_json(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    accepts_gzip = "gzip" in (handler.headers.get("Accept-Encoding") or "").lower()
    if accepts_gzip:
        _send_bytes(handler, status, gzip.compress(raw), "application/json; charset=utf-8", encoding="gzip")
    else:
        _send_bytes(handler, status, raw, "application/json; charset=utf-8")


def _file_for_hash(hash_value: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{64}", hash_value or ""):
        return None
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT path FROM documents WHERE source_hash = ?", (hash_value,)
        ).fetchall()
    for row in rows:
        path = Path(str(row["path"] or ""))
        if path.is_file():
            return path
    return None


class _SyncHandler(BaseHTTPRequestHandler):
    server_version = "ZhiyeSync/1"

    def log_message(self, fmt: str, *args: Any) -> None:  # keep server stdout quiet
        return

    def _handle_error(self, exc: Exception) -> None:
        if isinstance(exc, _HTTPError):
            _send_json(self, exc.status, {"detail": exc.detail})
        else:
            _send_json(self, 500, {"detail": "同步服务内部错误，请重试。"})

    def do_GET(self) -> None:
        try:
            _auth_required(self)
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/sync/ping":
                _send_json(self, 200, _ping_payload())
                return
            if path == "/api/sync/manifest":
                _send_json(self, 200, _file_manifest())
                return
            prefix = "/api/sync/file/"
            if path.startswith(prefix):
                hash_value = urllib.parse.unquote(path[len(prefix):]).strip()
                file_path = _file_for_hash(hash_value)
                if file_path is None:
                    raise _HTTPError(404, "找不到这个文件。")
                try:
                    size = file_path.stat().st_size
                    handle = file_path.open("rb")
                except OSError:
                    raise _HTTPError(404, "找不到这个文件。") from None
                with handle:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(size))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    try:
                        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                            self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                return
            raise _HTTPError(404, "接口不存在。")
        except Exception as exc:
            self._handle_error(exc)

    def do_POST(self) -> None:
        try:
            _auth_required(self)
            path = urllib.parse.urlsplit(self.path).path
            prefix = "/api/sync/file/"
            if path.startswith(prefix):
                hash_value = urllib.parse.unquote(path[len(prefix):]).strip()
                if not re.fullmatch(r"[0-9a-f]{64}", hash_value or ""):
                    raise _HTTPError(400, "文件校验值不正确。")
                data = _read_body(self, MAX_UPLOAD_BYTES)
                if hashlib.sha256(data).hexdigest() != hash_value:
                    raise _HTTPError(400, "接收到的文件校验失败，请重试。")
                stage = _stage_dir()
                destination = stage / hash_value
                tmp = destination.with_name(destination.name + ".uploading")
                try:
                    tmp.write_bytes(data)
                    os.replace(tmp, destination)
                except OSError:
                    _safe_unlink(tmp)
                    raise _HTTPError(500, "保存接收到的文件失败。") from None
                _send_json(self, 200, {"ok": True, "hash": hash_value, "size": len(data)})
                return
            if path == "/api/sync/apply":
                payload = _read_json(self)
                remote_snapshot = payload.get("snapshot")
                if not isinstance(remote_snapshot, dict):
                    raise _HTTPError(400, "同步数据格式不正确。")
                if int(remote_snapshot.get("protocol") or 0) != PROTOCOL_VERSION:
                    raise _HTTPError(400, "两台设备的知页版本不一致，请都更新到最新版后再同步。")
                with _operation_lock:
                    local_snapshot = build_snapshot()
                    merged = merge_snapshots(local_snapshot, remote_snapshot)
                    apply_snapshot(merged)
                    final_snapshot = build_snapshot()
                    peer = remote_snapshot.get("device") if isinstance(remote_snapshot.get("device"), dict) else {}
                    _record_last_sync("host", peer)
                _send_json(self, 200, {
                    "ok": True,
                    "snapshot": final_snapshot,
                    "peer": _ping_payload().get("device"),
                })
                return
            raise _HTTPError(404, "接口不存在。")
        except Exception as exc:
            self._handle_error(exc)


class _SyncServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _host_status() -> dict:
    with _host_lock:
        running = _host_server is not None and _host_thread is not None
        port = _host_port if running else None
        code = _ensure_host_code()
        addresses = _lan_addresses()
    return {
        "running": running,
        "port": port,
        "addresses": addresses,
        "urls": [f"http://{addr}:{port}" for addr in addresses] if port else [],
        "code": _format_code(code),
        "protocol": PROTOCOL_VERSION,
    }


def start_host(port: int = DEFAULT_HOST_PORT) -> dict:
    global _host_server, _host_thread, _host_port, _host_code
    with _host_lock:
        if _host_server is not None:
            return _host_status()
        code = _ensure_host_code()
        chosen: _SyncServer | None = None
        if port == 0:
            candidates = [0]
        else:
            candidates = list(range(int(port), int(port) + 10))
        last_error: Exception | None = None
        for candidate in candidates:
            try:
                chosen = _SyncServer(("0.0.0.0", int(candidate)), _SyncHandler)
                break
            except OSError as exc:
                last_error = exc
        if chosen is None:
            raise ValueError("同步端口被占用，无法开启同步中心。请关闭占用端口的程序后重试。")
        _host_server = chosen
        _host_port = int(chosen.server_address[1])
        _host_code = code
        thread = threading.Thread(target=chosen.serve_forever, name="zhiye-sync-host", daemon=True)
        _host_thread = thread
        thread.start()
        del last_error
    return _host_status()


def stop_host() -> dict:
    global _host_server, _host_thread, _host_port
    with _host_lock:
        server = _host_server
        thread = _host_thread
        _host_server = None
        _host_thread = None
        _host_port = None
    if server is not None:
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass
    if thread is not None:
        thread.join(timeout=3)
    return _host_status()


def refresh_host_code() -> dict:
    global _host_code
    with _host_lock:
        code = _new_pair_code()
        _local_set("host_code", code)
        if _host_server is not None:
            _host_code = code
    return _host_status()


def info() -> dict:
    host = _host_status()
    with db.connect() as conn:
        stats = {
            "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
            "annotations": conn.execute("SELECT COUNT(*) FROM annotations").fetchone()[0],
            "mindmaps": conn.execute("SELECT COUNT(*) FROM mindmaps").fetchone()[0],
            "questions": conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0],
            "notes": conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0],
        }
    return {
        "protocol": PROTOCOL_VERSION,
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "device": device_identity(),
        "host": host,
        "last_sync": _local_get("last_sync"),
        "stats": stats,
    }


# ------------------------------------------------------------- remote client


def _normalize_base_url(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        raise ValueError("请填写另一台设备的地址，例如 192.168.1.10:23862。")
    if "://" not in text:
        text = "http://" + text
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("地址格式不正确，请填写对方同步中心显示的地址。")
    return f"{parsed.scheme}://{parsed.netloc}"


_HTTP_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _read_remote_json(response: Any) -> dict:
    data = response.read()
    if (response.headers.get("Content-Encoding") or "").lower() == "gzip":
        data = gzip.decompress(data)
    payload = json.loads(data.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("另一台设备返回了无法识别的同步数据。")
    return payload


def _remote_json(method: str, base_url: str, path: str, code: str, payload: dict | None = None, *, timeout: float = 120.0) -> dict:
    raw = None
    headers = {
        "Accept-Encoding": "gzip",
        "X-Zhiye-Sync-Code": code,
        "User-Agent": "ZhiyeSync/1",
    }
    if payload is not None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Content-Encoding"] = "gzip"
        raw = gzip.compress(raw)
    request = urllib.request.Request(base_url + path, data=raw, headers=headers, method=method)
    try:
        with _HTTP_OPENER.open(request, timeout=timeout) as response:
            return _read_remote_json(response)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = exc.read()
            if (exc.headers.get("Content-Encoding") or "").lower() == "gzip":
                body = gzip.decompress(body)
            parsed = json.loads(body.decode("utf-8"))
            if isinstance(parsed, dict):
                detail = str(parsed.get("detail") or parsed.get("message") or "")
        except (OSError, UnicodeDecodeError, ValueError):
            detail = ""
        if exc.code == 401:
            raise ValueError("配对码不正确或已失效，请在对方的同步中心查看最新配对码。") from None
        if detail:
            raise ValueError(detail) from None
        raise ValueError(f"另一台设备返回错误（{exc.code}）。") from None
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
            raise ValueError("连接另一台设备超时，请确认两台设备在同一 Wi-Fi 且对方已开启同步中心。") from None
        raise ValueError("无法连接到另一台设备，请确认两台设备在同一 Wi-Fi、对方已开启同步中心，并检查地址。") from None
    except TimeoutError:
        raise ValueError("连接另一台设备超时，请重试。") from None


def _download_file(base_url: str, code: str, hash_value: str, timeout: float = 600.0) -> Path:
    stage = _stage_dir()
    destination = stage / hash_value
    request = urllib.request.Request(
        base_url + "/api/sync/file/" + urllib.parse.quote(hash_value),
        headers={"X-Zhiye-Sync-Code": code, "User-Agent": "ZhiyeSync/1"},
        method="GET",
    )
    try:
        with _HTTP_OPENER.open(request, timeout=timeout) as response:
            tmp = destination.with_name(destination.name + ".downloading")
            hasher = hashlib.sha256()
            try:
                with tmp.open("wb") as handle:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        hasher.update(chunk)
                        handle.write(chunk)
                if hasher.hexdigest() != hash_value:
                    _safe_unlink(tmp)
                    raise ValueError("下载到的文件校验失败，请重试。")
                os.replace(tmp, destination)
            except BaseException:
                _safe_unlink(tmp)
                raise
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ValueError("另一台设备缺少一个同步文件，请让它重新同步一次。") from None
        if exc.code == 401:
            raise ValueError("配对码不正确或已失效，请在对方的同步中心查看最新配对码。") from None
        raise ValueError(f"下载文件失败（{exc.code}）。") from None
    except urllib.error.URLError:
        raise ValueError("下载文件时连接中断，请保持两台设备在同一 Wi-Fi 后重试。") from None
    return destination


def _upload_file(base_url: str, code: str, hash_value: str, path: Path, timeout: float = 600.0) -> int:
    data = path.read_bytes()
    request = urllib.request.Request(
        base_url + "/api/sync/file/" + urllib.parse.quote(hash_value),
        data=data,
        headers={
            "X-Zhiye-Sync-Code": code,
            "Content-Type": "application/octet-stream",
            "User-Agent": "ZhiyeSync/1",
        },
        method="POST",
    )
    try:
        with _HTTP_OPENER.open(request, timeout=timeout) as response:
            response.read()
        return len(data)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = exc.read()
            if (exc.headers.get("Content-Encoding") or "").lower() == "gzip":
                body = gzip.decompress(body)
            parsed = json.loads(body.decode("utf-8"))
            if isinstance(parsed, dict):
                detail = str(parsed.get("detail") or "")
        except (OSError, UnicodeDecodeError, ValueError):
            detail = ""
        if exc.code == 401:
            raise ValueError("配对码不正确或已失效，请在对方的同步中心查看最新配对码。") from None
        raise ValueError(detail or f"上传文件失败（{exc.code}）。") from None
    except urllib.error.URLError:
        raise ValueError("上传文件时连接中断，请保持两台设备在同一 Wi-Fi 后重试。") from None


def run_sync(raw_url: str, raw_code: str) -> dict:
    with _operation_lock:
        base_url = _normalize_base_url(raw_url)
        code = _normalize_code(raw_code)
        if len(code) != 8:
            raise ValueError("请输入同步中心显示的 8 位配对码，例如 ABCD-EFGH。")
        ping = _remote_json("GET", base_url, "/api/sync/ping", code)
        if int(ping.get("protocol") or 0) != PROTOCOL_VERSION:
            raise ValueError("两台设备的知页版本不一致，请都更新到最新版后再同步。")
        own = device_identity()
        peer = ping.get("device") if isinstance(ping.get("device"), dict) else {}
        if str(peer.get("id") or "") == own["id"]:
            raise ValueError("不能连接到本机的同步中心，请填写另一台设备的地址。")
        manifest = _remote_json("GET", base_url, "/api/sync/manifest", code)
        remote_hashes = {str(item) for item in (manifest.get("hashes") or [])}
        local_snapshot = build_snapshot()
        local_files = _local_file_map()
        uploaded = 0
        uploaded_bytes = 0
        for hash_value in sorted(set(local_files) - remote_hashes):
            uploaded += 1
            uploaded_bytes += _upload_file(base_url, code, hash_value, local_files[hash_value])
        response = _remote_json(
            "POST", base_url, "/api/sync/apply", code,
            {"snapshot": local_snapshot}, timeout=300.0,
        )
        merged = response.get("snapshot")
        if not isinstance(merged, dict):
            raise ValueError("另一台设备返回了无法识别的同步数据。")
        if int(merged.get("protocol") or 0) != PROTOCOL_VERSION:
            raise ValueError("两台设备的知页版本不一致，请都更新到最新版后再同步。")
        remote_files = {}
        for item in merged.get("files") or []:
            if isinstance(item, dict) and item.get("hash"):
                remote_files[str(item["hash"])] = item
        have_hashes = set(_local_file_map())
        downloaded = 0
        downloaded_bytes = 0
        for hash_value in sorted(set(remote_files) - have_hashes):
            path = _download_file(base_url, code, hash_value)
            downloaded += 1
            try:
                downloaded_bytes += path.stat().st_size
            except OSError:
                pass
        apply_snapshot(merged)
        _record_last_sync(
            "client", peer,
            files_uploaded=uploaded, files_downloaded=downloaded,
        )
        tables = merged.get("tables") or {}
        summary = {
            "documents": len(tables.get("documents") or []),
            "annotations": len(tables.get("annotations") or []),
            "mindmaps": len(tables.get("mindmaps") or []),
            "questions": len(tables.get("questions") or []),
            "dialogues": len(tables.get("dialogues") or []),
            "notes": len(tables.get("notes") or []),
            "files_uploaded": uploaded,
            "files_downloaded": downloaded,
            "bytes_uploaded": uploaded_bytes,
            "bytes_downloaded": downloaded_bytes,
        }
        return {
            "ok": True,
            "peer": {"name": str(peer.get("name") or "另一台设备"), "id": str(peer.get("id") or "")},
            "app_version": str(merged.get("app_version") or ""),
            "summary": summary,
        }
