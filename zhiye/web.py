"""FastAPI 应用：本地阅读、批注、AI 出题、联网题目与英语情景对话。"""
from __future__ import annotations

import hashlib
import math
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from functools import partial
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import VERSION as PYDANTIC_VERSION, BaseModel, Field, conlist
from starlette.concurrency import run_in_threadpool

from . import ai, db, exports, mindmap, parsers, quiz, search, sync, update, vocab
from .config import (
    ALLOWED_COLORS,
    APP_NAME,
    APP_SUBTITLE,
    APP_VERSION,
    MAX_UPLOAD_BYTES,
    RESOURCE_DIR,
    PROVIDER_PRESETS,
    QUESTION_TYPES,
    ensure_data_dirs,
    library_dir,
)

STATIC_DIR = RESOURCE_DIR / "zhiye" / "static"
COLOR_LABELS = {"red": "红色", "amber": "琥珀色", "green": "绿色", "blue": "蓝色"}
LEVEL_OPTIONS = ("A2", "B1", "B2", "C1")
INK_COLORS = ("ink", "red", "amber", "green", "blue")
INK_MAX_STROKES_PER_PAGE = 3000
INK_MAX_POINTS_PER_STROKE = 2000
INK_MAX_TOTAL_POINTS = 200000


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_data_dirs()
    db.init_db()
    yield


app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def _revalidate_app_shell(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/":
        response.headers["Cache-Control"] = "no-store, max-age=0"
    elif path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# ------------------------------------------------------------------- helpers

def _client_filename(name: str | None) -> str:
    base = (name or "").replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r"[\x00-\x1f]", "", base)
    return base[:240]


def _require_doc(doc_id: str) -> dict:
    doc = db.get_document(doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在，可能已经被删除。")
    return doc


def _safe_unlink_library_file(path_text: str) -> None:
    try:
        path = Path(path_text).resolve()
        library = library_dir().resolve()
        path.relative_to(library)
        path.unlink(missing_ok=True)
    except (ValueError, OSError):
        pass


def _settings_view(settings: dict) -> dict:
    cfg = ai.effective_config(settings)
    saved_key = str(settings.get("api_key") or "").strip()
    env = ai.env_ai_overrides()
    source = "env" if env.get("api_key") else ("settings" if saved_key else "none")
    return {
        "provider": settings.get("provider", "deepseek"),
        "base_url": settings.get("base_url", ""),
        "chat_model": settings.get("chat_model", ""),
        "translate_model": settings.get("translate_model", ""),
        "temperature": settings.get("temperature", 0.7),
        "timeout": settings.get("timeout", 60),
        "api_key": "",
        "api_key_masked": ai.mask_key(cfg["api_key"]),
        "api_key_source": source,
        "has_api_key": source != "none",
        "env_override_keys": sorted(env.keys()),
        "ai_configured": ai.is_configured(settings),
        "effective_base_url": cfg["base_url"],
        "effective_chat_model": cfg["chat_model"],
    }


def _build_form_settings(body: SettingsForm, *, for_test: bool = False) -> tuple[dict, dict]:
    """返回 (数据库当前设置, 合并表单后的设置)。空 Key 表示保持原值。"""
    current = db.load_settings()
    merged = dict(current)
    for field in ("provider", "base_url", "chat_model", "translate_model"):
        value = getattr(body, field)
        if value is not None:
            merged[field] = str(value).strip()
    if body.api_key:
        merged["api_key"] = body.api_key.strip()
    elif body.clear_api_key:
        merged["api_key"] = ""
    if body.temperature is not None:
        merged["temperature"] = body.temperature
    if body.timeout is not None:
        merged["timeout"] = body.timeout
    if merged.get("provider") not in PROVIDER_PRESETS:
        merged["provider"] = "custom"
    base_url = str(merged.get("base_url") or "").strip()
    if base_url:
        parsed = ai.urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("API 地址格式不正确，应以 https:// 或 http:// 开头。")
    if len(merged.get("api_key", "")) > 500:
        raise ValueError("API Key 过长，请检查是否粘贴了多余内容。")
    for field, label in (("chat_model", "对话模型"), ("translate_model", "翻译模型")):
        if len(str(merged.get(field) or "")) > 200:
            raise ValueError(label + "名称太长了。")
    return current, merged


def _question_payload(question: dict) -> dict:
    return question


def _build_export_markdown(doc: dict, annotations: list[dict]) -> str:
    lines = [
        "# " + doc["title"],
        "",
        "- 原文件：" + doc["filename"],
        "- 导出时间：" + datetime.now().strftime("%Y-%m-%d %H:%M"),
        "- 批注数量：" + str(len(annotations)),
        "",
        "## 批注列表",
        "",
    ]
    if not annotations:
        lines.append("这份文档还没有批注。")
        return "\n".join(lines)
    block_order = {block["id"]: index for index, block in enumerate(doc.get("blocks") or [])}
    ordered = sorted(annotations, key=lambda a: (block_order.get(a["block_id"], 10 ** 9), a["start"], a["created_at"]))
    for index, ann in enumerate(ordered, start=1):
        color = COLOR_LABELS.get(ann["color"], ann["color"])
        lines.append(f"{index}. **[{color}]** {ann['quote']}")
        if ann.get("note"):
            note = "   ".join(ann["note"].splitlines())
            lines.append(f"   - 批注：{note}")
        else:
            lines.append("   - 批注：（未填写文字批注）")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------- API models

class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ProgressRequest(BaseModel):
    progress: float = Field(ge=0, le=1)
    furthest_progress: float | None = Field(default=None, ge=0, le=1)


class AnnotationCreate(BaseModel):
    block_id: str = Field(min_length=1, max_length=64)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    note: str = ""
    color: str = "red"


class AnnotationUpdate(BaseModel):
    note: str | None = None
    color: str | None = None


class TranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    direction: str = "auto"


class QuestionGenerateRequest(BaseModel):
    text: str = Field(max_length=40000)
    doc_id: str | None = None
    count: int = Field(default=5, ge=1, le=10)
    difficulty: str = "medium"
    mode: str = "ai"
    source_title: str = ""


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=6, ge=1, le=10)


class WebResult(BaseModel):
    title: str = ""
    url: str = Field(min_length=1, max_length=2000)
    snippet: str = ""


if PYDANTIC_VERSION.startswith("1."):
    # Pydantic v1 uses min_items/max_items for list constraints (Android build).
    WebResults = conlist(WebResult, min_items=1, max_items=8)
else:
    WebResults = conlist(WebResult, min_length=1, max_length=8)


class WebQuestionRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    results: WebResults
    count: int = Field(default=4, ge=1, le=8)
    difficulty: str = "medium"
    doc_id: str | None = None


class InkUpdate(BaseModel):
    pages: dict[str, list[dict]] = Field(default_factory=dict)


class MindmapUpdate(BaseModel):
    title: str = ""
    nodes: list[dict] = Field(default_factory=list)
    source: str = "manual"


class FolderRequest(BaseModel):
    name: str = ""


class DocumentFolderRequest(BaseModel):
    folder_id: str | None = None


class AttemptRequest(BaseModel):
    answer: str = Field(default="", max_length=2000)


class SettingsForm(BaseModel):
    provider: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    chat_model: str | None = None
    translate_model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    timeout: int | None = Field(default=None, ge=5, le=300)
    clear_api_key: bool = False


class DialogueCreate(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    scenario: str = ""
    level: str = "B1"
    ai_role: str = ""
    user_role: str = ""


class DialogueMessage(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


class SyncHostStartRequest(BaseModel):
    port: int = Field(default=23862, ge=0, le=65535)


class SyncConnectRequest(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    code: str = Field(min_length=1, max_length=32)


class NoteCreate(BaseModel):
    title: str = Field(default="", max_length=200)
    content: str = Field(default="", max_length=50000)
    doc_id: str | None = None


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    content: str | None = Field(default=None, max_length=50000)
    doc_id: str | None = None


class VocabQuestionRequest(BaseModel):
    level: str = Field(default="junior", max_length=20)
    mode: str = Field(default="en2zh", max_length=20)
    review: bool = False


class VocabAnswerRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=64)
    answer: str = Field(default="", max_length=2000)


def _model_fields_set(model: BaseModel) -> set[str]:
    """Pydantic v2 uses model_fields_set; v1 (Android) only has __fields_set__."""
    fields = getattr(model, "model_fields_set", None)
    if fields is None:
        fields = getattr(model, "__fields_set__", set())
    return fields


def _model_dump(model: BaseModel) -> dict:
    """Pydantic v2 uses model_dump(); v1 (Android) only has dict()."""
    dumper = getattr(model, "model_dump", None)
    if dumper is not None:
        return dumper()
    return model.dict()


def _normalize_ink_pages(doc_id: str, raw_pages: dict) -> dict:
    """Validate freehand strokes and keep them relative to each page."""
    doc = _require_doc(doc_id)
    page_ids = [
        str(block.get("id"))
        for block in doc.get("blocks", [])
        if block.get("type") == "page" and block.get("id")
    ]
    allowed_pages = set(page_ids) if page_ids else {"doc"}
    normalized: dict[str, list[dict]] = {}
    total_points = 0
    for raw_page, raw_strokes in raw_pages.items():
        page_key = str(raw_page)
        if page_key not in allowed_pages:
            raise HTTPException(status_code=400, detail="签批页面不存在或与文档不匹配。")
        if not isinstance(raw_strokes, list):
            raise HTTPException(status_code=400, detail="签批笔迹格式不正确。")
        if len(raw_strokes) > INK_MAX_STROKES_PER_PAGE:
            raise HTTPException(status_code=400, detail="签批笔迹过多，请分批保存。")
        strokes = []
        for raw_stroke in raw_strokes:
            if not isinstance(raw_stroke, dict):
                raise HTTPException(status_code=400, detail="签批笔迹格式不正确。")
            color = raw_stroke.get("color")
            if color not in INK_COLORS:
                raise HTTPException(status_code=400, detail="不支持的签批颜色。")
            try:
                width = float(raw_stroke.get("width", 2))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="签批笔迹宽度不正确。")
            if not math.isfinite(width) or not (1.0 <= width <= 20.0):
                raise HTTPException(status_code=400, detail="签批笔迹宽度超出范围。")
            raw_points = raw_stroke.get("points")
            if not isinstance(raw_points, list) or not raw_points:
                raise HTTPException(status_code=400, detail="签批笔迹缺少坐标。")
            if len(raw_points) > INK_MAX_POINTS_PER_STROKE:
                raise HTTPException(status_code=400, detail="单条签批笔迹过长。")
            points = []
            for raw_point in raw_points:
                if not isinstance(raw_point, (list, tuple)) or len(raw_point) != 2:
                    raise HTTPException(status_code=400, detail="签批坐标格式不正确。")
                try:
                    x = float(raw_point[0])
                    y = float(raw_point[1])
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail="签批坐标格式不正确。")
                if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                    raise HTTPException(status_code=400, detail="签批坐标超出范围。")
                points.append([round(x, 4), round(y, 4)])
            total_points += len(points)
            if total_points > INK_MAX_TOTAL_POINTS:
                raise HTTPException(status_code=400, detail="签批内容过大，请减少笔迹后再保存。")
            strokes.append({"color": color, "width": round(width, 2), "points": points})
        if strokes:
            normalized[page_key] = strokes
    return normalized


# ------------------------------------------------------------------ errors

@app.exception_handler(ai.AIError)
async def _handle_ai_error(request: Request, exc: ai.AIError):
    return JSONResponse(status_code=502, content={"detail": str(exc), "error": "ai"})


@app.exception_handler(parsers.ParseError)
async def _handle_parse_error(request: Request, exc: parsers.ParseError):
    return JSONResponse(status_code=400, content={"detail": str(exc), "error": "parse"})


@app.exception_handler(search.SearchError)
async def _handle_search_error(request: Request, exc: search.SearchError):
    return JSONResponse(status_code=502, content={"detail": str(exc), "error": "search"})


@app.exception_handler(ValueError)
async def _handle_value_error(request: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc), "error": "invalid"})


# ------------------------------------------------------------------- meta

@app.get("/api/meta")
def get_meta() -> dict:
    return {
        "app_name": APP_NAME,
        "subtitle": APP_SUBTITLE,
        "version": APP_VERSION,
        "provider_presets": PROVIDER_PRESETS,
        "colors": list(ALLOWED_COLORS),
        "question_types": list(QUESTION_TYPES),
        "levels": list(LEVEL_OPTIONS),
        "formats": parsers.EXT_LABELS,
        "supported_extensions": list(parsers.SUPPORTED_EXTENSIONS),
        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
        "ai_configured": ai.is_configured(db.load_settings()),
    }


@app.get("/api/stats")
def get_stats() -> dict:
    stats = db.get_stats()
    stats["ai_configured"] = ai.is_configured(db.load_settings())
    return stats


# -------------------------------------------------------------- documents

# ---------------------------------------------------------------- folders

@app.get("/api/folders")
def list_folders() -> dict:
    return {"folders": db.list_folders()}


@app.post("/api/folders")
def create_folder(body: FolderRequest) -> dict:
    return {"folder": db.create_folder(body.name)}


@app.patch("/api/folders/{folder_id}")
def rename_folder(folder_id: str, body: FolderRequest) -> dict:
    folder = db.rename_folder(folder_id, body.name)
    if folder is None:
        raise HTTPException(status_code=404, detail="文件夹不存在，可能已经被删除。")
    return {"folder": folder}


@app.delete("/api/folders/{folder_id}")
def delete_folder(folder_id: str) -> dict:
    result = db.delete_folder(folder_id)
    if result is None:
        raise HTTPException(status_code=404, detail="文件夹不存在，可能已经被删除。")
    return result


# -------------------------------------------------------------- documents

@app.get("/api/documents")
def list_documents() -> dict:
    return {"documents": db.list_documents()}


@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...), folder_id: str = Form("")) -> dict:
    folder_id = (folder_id or "").strip() or None
    if folder_id is not None and db.get_folder(folder_id) is None:
        raise HTTPException(status_code=400, detail="文件夹不存在，可能已经被删除。")
    filename = _client_filename(file.filename)
    if not filename:
        raise HTTPException(status_code=400, detail="请选择要导入的文件。")
    ext = Path(filename).suffix.lower()
    if ext not in parsers.SUPPORTED_EXTENSIONS:
        supported = "、".join(parsers.SUPPORTED_EXTENSIONS)
        raise HTTPException(status_code=400, detail=f"暂不支持 {ext or '这种'} 格式。支持：{supported}")
    ensure_data_dirs()
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    if not safe or safe.startswith("."):
        safe = "upload" + ext
    target = library_dir() / (uuid.uuid4().hex + "_" + safe)
    size = 0
    hasher = hashlib.sha256()
    try:
        with target.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                hasher.update(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"文件太大，单个文件不能超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB。",
                    )
                handle.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="这个文件是空的，无法导入。")
        parsed = await run_in_threadpool(parsers.parse_document, target, ext)
        meta = parsed.get("meta") or {}
        title = str(meta.get("title") or Path(filename).stem).strip()[:200] or Path(filename).stem[:200]
        document = await run_in_threadpool(
            partial(
                db.create_document,
                title=title,
                filename=filename,
                ext=ext,
                path=str(target),
                size=size,
                fmt=parsed.get("format") or parsers.EXT_LABELS.get(ext, ext),
                blocks=parsed.get("blocks") or [],
                outline=parsed.get("outline") or [],
                meta=meta,
                char_count=int(parsed.get("char_count") or 0),
                folder_id=folder_id,
                source_hash=hasher.hexdigest(),
            )
        )
        return {"document": document}
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str) -> dict:
    doc = _require_doc(doc_id)
    db.touch_document(doc_id)
    doc = db.get_document(doc_id) or doc
    doc["annotations"] = db.list_annotations(doc_id)
    return {"document": doc}


@app.patch("/api/documents/{doc_id}")
def rename_document(doc_id: str, body: RenameRequest) -> dict:
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空。")
    if not db.rename_document(doc_id, title):
        raise HTTPException(status_code=404, detail="文档不存在。")
    return {"document": db.get_document(doc_id)}


@app.patch("/api/documents/{doc_id}/folder")
def move_document(doc_id: str, body: DocumentFolderRequest) -> dict:
    if db.get_document(doc_id, with_blocks=False) is None:
        raise HTTPException(status_code=404, detail="文档不存在，可能已经被删除。")
    folder_id = (body.folder_id or "").strip() or None
    if not db.set_document_folder(doc_id, folder_id):
        raise HTTPException(status_code=404, detail="文档不存在，可能已经被删除。")
    return {"ok": True, "folder_id": folder_id}


@app.post("/api/documents/{doc_id}/progress")
def save_progress(doc_id: str, body: ProgressRequest) -> dict:
    saved = db.update_progress(doc_id, body.progress, body.furthest_progress)
    if saved is None:
        raise HTTPException(status_code=404, detail="文档不存在。")
    return {
        "ok": True,
        "progress": saved["progress"],
        "furthest_progress": saved["furthest_progress"],
    }


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str) -> dict:
    doc = db.get_document(doc_id, with_blocks=False)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在。")
    path = db.delete_document(doc_id)
    if path:
        _safe_unlink_library_file(path)
    return {"ok": True}


@app.get("/api/documents/{doc_id}/export")
def export_annotations(doc_id: str) -> Response:
    doc = _require_doc(doc_id)
    annotations = db.list_annotations(doc_id)
    content = _build_export_markdown(doc, annotations)
    filename = f"{doc['title'][:60]}-批注.md"
    headers = {
        "Content-Disposition": "attachment; filename=annotations.md; filename*=UTF-8''" + quote(filename)
    }
    return Response(content=content.encode("utf-8"), media_type="text/markdown; charset=utf-8", headers=headers)


# -------------------------------------------------------------- ink

@app.get("/api/documents/{doc_id}/ink")
def get_document_ink(doc_id: str) -> dict:
    _require_doc(doc_id)
    return db.get_document_ink(doc_id)


@app.put("/api/documents/{doc_id}/ink")
def save_document_ink(doc_id: str, body: InkUpdate) -> dict:
    pages = _normalize_ink_pages(doc_id, body.pages)
    return db.save_document_ink(doc_id, pages)


# -------------------------------------------------------------- mindmap

@app.get("/api/mindmaps/export.zip")
def export_mindmaps_zip() -> Response:
    payload = exports.build_mindmaps_zip(db.list_mindmaps())
    filename = f"知页-知识导图-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    headers = {
        "Content-Disposition": "attachment; filename=mindmaps.zip; filename*=UTF-8''" + quote(filename)
    }
    return Response(content=payload, media_type="application/zip", headers=headers)


@app.get("/api/documents/{doc_id}/mindmap")
def get_document_mindmap(doc_id: str) -> dict:
    _require_doc(doc_id)
    return {"mindmap": db.get_mindmap(doc_id)}


@app.put("/api/documents/{doc_id}/mindmap")
def save_document_mindmap(doc_id: str, body: MindmapUpdate) -> dict:
    doc = _require_doc(doc_id)
    nodes = mindmap.normalize_nodes(body.nodes)
    title = mindmap.normalize_title(body.title, doc["title"])
    source = mindmap.normalize_source(body.source)
    return {"mindmap": db.save_mindmap(doc_id, title, nodes, source)}


@app.post("/api/documents/{doc_id}/mindmap/generate")
def generate_document_mindmap(doc_id: str) -> dict:
    doc = _require_doc(doc_id)
    settings = db.load_settings()
    if not ai.is_configured(settings):
        raise HTTPException(status_code=400, detail="生成知识导图需要 AI，请先到设置页填写 API Key。")
    return {"mindmap": mindmap.generate_mindmap(settings, doc)}


# -------------------------------------------------------------- annotations

@app.get("/api/documents/{doc_id}/annotations")
def list_annotations(doc_id: str) -> dict:
    _require_doc(doc_id)
    return {"annotations": db.list_annotations(doc_id)}


@app.post("/api/documents/{doc_id}/annotations")
def create_annotation(doc_id: str, body: AnnotationCreate) -> dict:
    _require_doc(doc_id)
    if body.color not in ALLOWED_COLORS:
        raise HTTPException(status_code=400, detail="不支持的标记颜色。")
    annotation = db.create_annotation(doc_id, body.block_id, body.start, body.end, body.note, body.color)
    return {"annotation": annotation}


@app.patch("/api/annotations/{annotation_id}")
def update_annotation(annotation_id: str, body: AnnotationUpdate) -> dict:
    fields = _model_fields_set(body)
    kwargs = {}
    if "note" in fields:
        kwargs["note"] = body.note or ""
    if "color" in fields and body.color:
        kwargs["color"] = body.color
    if not kwargs:
        annotation = db.get_annotation(annotation_id)
    else:
        annotation = db.update_annotation(annotation_id, **kwargs)
    if annotation is None:
        raise HTTPException(status_code=404, detail="批注不存在。")
    return {"annotation": annotation}


@app.delete("/api/annotations/{annotation_id}")
def delete_annotation(annotation_id: str) -> dict:
    if not db.delete_annotation(annotation_id):
        raise HTTPException(status_code=404, detail="批注不存在。")
    return {"ok": True}


# ------------------------------------------------------------------ notes

@app.get("/api/notes")
def list_notes() -> dict:
    return {"notes": db.list_notes()}


@app.get("/api/notes/export.zip")
def export_notes_zip() -> Response:
    payload = exports.build_notes_zip(db.list_notes())
    filename = f"知页-记事本-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    headers = {
        "Content-Disposition": "attachment; filename=notes.zip; filename*=UTF-8''" + quote(filename)
    }
    return Response(content=payload, media_type="application/zip", headers=headers)


@app.get("/api/notes/{note_id}")
def get_note(note_id: str) -> dict:
    note = db.get_note(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="记事不存在，可能已经被删除。")
    return {"note": note}


@app.post("/api/notes")
def create_note(body: NoteCreate) -> dict:
    note = db.create_note(title=body.title, content=body.content, doc_id=body.doc_id)
    return {"note": note}


@app.put("/api/notes/{note_id}")
def update_note(note_id: str, body: NoteUpdate) -> dict:
    fields = _model_fields_set(body)
    kwargs = {}
    if "title" in fields:
        kwargs["title"] = body.title if body.title is not None else ""
    if "content" in fields:
        kwargs["content"] = body.content if body.content is not None else ""
    if "doc_id" in fields:
        kwargs["doc_id"] = body.doc_id
    note = db.update_note(note_id, **kwargs)
    if note is None:
        raise HTTPException(status_code=404, detail="记事不存在，可能已经被删除。")
    return {"note": note}


@app.delete("/api/notes/{note_id}")
def delete_note(note_id: str) -> dict:
    if not db.delete_note(note_id):
        raise HTTPException(status_code=404, detail="记事不存在，可能已经被删除。")
    return {"ok": True}


# --------------------------------------------------------------- translate

@app.post("/api/translate")
def translate_text(body: TranslateRequest) -> dict:
    return ai.translate(db.load_settings(), body.text, body.direction)


# --------------------------------------------------------------- questions

@app.post("/api/questions/generate")
def generate_questions(body: QuestionGenerateRequest) -> dict:
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先在文档里选中一段文字，或提供要出题的文本。")
    if body.mode not in {"ai", "local"}:
        raise HTTPException(status_code=400, detail="不支持的出题方式。")
    difficulty = body.difficulty if body.difficulty in {"easy", "medium", "hard"} else "medium"
    doc = None
    if body.doc_id:
        doc = db.get_document(body.doc_id, with_blocks=False)
        if doc is None:
            raise HTTPException(status_code=404, detail="文档不存在，可能已经被删除。")
    source_title = body.source_title.strip() or (doc["title"] if doc else "手动输入文本")
    if body.mode == "ai":
        items = ai.generate_fill_blanks(db.load_settings(), text, body.count, difficulty)
        origin = "ai"
    else:
        items = quiz.generate_local_fill_blanks(text, body.count, difficulty)
        origin = "local"
    inserted = db.insert_questions(
        items,
        doc_id=doc["id"] if doc else None,
        source_title=source_title[:300],
        origin=origin,
        difficulty=difficulty,
    )
    return {
        "questions": inserted,
        "generated": len(items),
        "saved": len(inserted),
        "skipped_duplicates": max(0, len(items) - len(inserted)),
        "mode": body.mode,
        "source_title": source_title,
    }


@app.post("/api/search")
def api_search(body: SearchRequest) -> dict:
    return search.search_web(body.query, body.limit)


@app.post("/api/questions/from-web")
def questions_from_web(body: WebQuestionRequest) -> dict:
    query = body.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="请填写学习主题。")
    settings = db.load_settings()
    if not ai.is_configured(settings):
        raise HTTPException(status_code=400, detail="联网搜题需要用 AI 整理网页内容，请先到设置页填写 API Key。")
    doc = None
    if body.doc_id:
        doc = db.get_document(body.doc_id, with_blocks=False)
        if doc is None:
            raise HTTPException(status_code=404, detail="文档不存在，可能已经被删除。")
    results = [_model_dump(item) for item in body.results]
    for item in results:
        if not search.is_public_http_url(item.get("url", "")):
            raise HTTPException(status_code=400, detail="所选链接不是公开网页地址，无法读取。")
    sources = search.load_sources(results, max_pages=4)
    items = ai.collect_questions_from_web(settings, query, sources, body.count)
    inserted = db.insert_questions(
        items,
        doc_id=doc["id"] if doc else None,
        source_title=query[:300],
        origin="web",
        difficulty=body.difficulty if body.difficulty in {"easy", "medium", "hard"} else "medium",
    )
    return {
        "questions": inserted,
        "generated": len(items),
        "saved": len(inserted),
        "skipped_duplicates": max(0, len(items) - len(inserted)),
        "sources": [
            {"title": source.get("title", ""), "url": source.get("url", ""), "chars": len(source.get("text", ""))}
            for source in sources
        ],
    }


@app.get("/api/questions")
def list_questions(doc_id: str | None = None, type: str | None = None, search: str = "") -> dict:
    return {"questions": db.list_questions(doc_id=doc_id, qtype=type, search=search)}


@app.delete("/api/questions/{question_id}")
def delete_question(question_id: str) -> dict:
    if not db.delete_question(question_id):
        raise HTTPException(status_code=404, detail="题目不存在。")
    return {"ok": True}


@app.post("/api/questions/{question_id}/attempt")
def attempt_question(question_id: str, body: AttemptRequest) -> dict:
    question = db.get_question(question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="题目不存在。")
    correct = quiz.grade_answer(question, body.answer)
    db.record_attempt(question_id, body.answer, correct)
    latest = db.get_question(question_id) or question
    return {
        "correct": correct,
        "answer": question["answer"],
        "explanation": question["explanation"],
        "attempts": latest.get("attempts", 0),
        "correct_attempts": latest.get("correct_attempts", 0),
    }


# ---------------------------------------------------------------- dialogues

@app.get("/api/dialogues")
def list_dialogues() -> dict:
    return {"dialogues": db.list_dialogues()}


@app.get("/api/dialogues/{dialogue_id}")
def get_dialogue(dialogue_id: str) -> dict:
    dialogue = db.get_dialogue(dialogue_id)
    if dialogue is None:
        raise HTTPException(status_code=404, detail="对话不存在，可能已经被删除。")
    return {"dialogue": dialogue}


@app.post("/api/dialogues")
def create_dialogue(body: DialogueCreate) -> dict:
    topic = body.topic.strip()
    if not topic:
        raise HTTPException(status_code=400, detail="请填写情景主题。")
    level = body.level if body.level in LEVEL_OPTIONS else "B1"
    settings = db.load_settings()
    profile = {
        "topic": topic,
        "scenario": body.scenario.strip()[:2000],
        "level": level,
        "ai_role": body.ai_role.strip()[:100],
        "user_role": body.user_role.strip()[:100],
    }
    opening = ai.make_dialogue_opening(settings, profile)
    ai_role = profile["ai_role"] or opening.get("ai_role", "")
    user_role = profile["user_role"] or opening.get("user_role", "")
    extra = {
        "reply_zh": opening.get("reply_zh", ""),
        "corrections": opening.get("corrections", []),
        "suggestions": opening.get("suggestions", []),
    }
    dialogue = db.create_dialogue(
        topic=topic,
        scenario=profile["scenario"],
        level=level,
        ai_role=ai_role,
        user_role=user_role,
        opening_content=opening["reply"],
        opening_extra=extra,
    )
    return {"dialogue": dialogue}


@app.post("/api/dialogues/{dialogue_id}/messages")
def send_dialogue_message(dialogue_id: str, body: DialogueMessage) -> dict:
    dialogue = db.get_dialogue(dialogue_id)
    if dialogue is None:
        raise HTTPException(status_code=404, detail="对话不存在，可能已经被删除。")
    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="请输入你想说的英文。")
    history = [{"role": m["role"], "content": m["content"]} for m in dialogue["messages"]]
    history.append({"role": "user", "content": content})
    reply = ai.make_dialogue_reply(db.load_settings(), dialogue, history)
    updated = db.append_exchange(dialogue_id, content, reply["reply"], {
        "reply_zh": reply.get("reply_zh", ""),
        "corrections": reply.get("corrections", []),
        "suggestions": reply.get("suggestions", []),
    })
    if updated is None:
        raise HTTPException(status_code=404, detail="对话不存在，可能已经被删除。")
    return {"dialogue": updated}


@app.delete("/api/dialogues/{dialogue_id}")
def delete_dialogue(dialogue_id: str) -> dict:
    if not db.delete_dialogue(dialogue_id):
        raise HTTPException(status_code=404, detail="对话不存在。")
    return {"ok": True}


# ----------------------------------------------------------------- settings

@app.get("/api/settings")
def get_settings() -> dict:
    return _settings_view(db.load_settings())


@app.put("/api/settings")
def save_settings(body: SettingsForm) -> dict:
    _current, merged = _build_form_settings(body)
    settings = db.save_settings(merged)
    return _settings_view(settings)


@app.post("/api/settings/test")
def test_settings(body: SettingsForm) -> dict:
    _current, merged = _build_form_settings(body, for_test=True)
    if not ai.is_configured(merged):
        raise HTTPException(status_code=400, detail="请先填写 API Key、API 地址和模型名称，再测试连接。")
    return ai.test_connection(merged)


# ------------------------------------------------------------------- sync

@app.get("/api/sync/info")
def sync_info() -> dict:
    return sync.info()


@app.post("/api/sync/host/start")
def sync_host_start(body: SyncHostStartRequest | None = None) -> dict:
    port = body.port if body is not None else sync.DEFAULT_HOST_PORT
    return sync.start_host(port)


@app.post("/api/sync/host/stop")
def sync_host_stop() -> dict:
    return sync.stop_host()


@app.post("/api/sync/host/refresh")
def sync_host_refresh() -> dict:
    return sync.refresh_host_code()


@app.post("/api/sync/connect")
def sync_connect(body: SyncConnectRequest) -> dict:
    return sync.run_sync(body.url, body.code)


# ---------------------------------------------------------------- update


@app.get("/api/update/check")
def update_check(force: bool = False) -> dict:
    return update.check_update(force=force)


@app.get("/api/update/status")
def update_status() -> dict:
    return update.status()


@app.post("/api/update/download")
def update_download() -> dict:
    return update.start_download()


@app.post("/api/update/install")
def update_install() -> dict:
    return update.install_update()


# ----------------------------------------------------------------- vocab

@app.get("/api/vocab/overview")
def vocab_overview() -> dict:
    return vocab.overview()


@app.post("/api/vocab/question")
def vocab_question(body: VocabQuestionRequest) -> dict:
    return vocab.start_question(level=body.level, mode=body.mode, review=body.review)


@app.post("/api/vocab/answer")
def vocab_answer(body: VocabAnswerRequest) -> dict:
    return vocab.answer_question(body.question_id, body.answer)


# --------------------------------------------------------------- static app

@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "app": APP_NAME, "version": APP_VERSION}


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def index() -> Response:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return Response(
            content="<h1>知页</h1><p>静态资源尚未生成，请先完成前端文件。</p>",
            media_type="text/html; charset=utf-8",
        )
    return FileResponse(index_path, media_type="text/html; charset=utf-8")


@app.get("/favicon.ico")
def favicon() -> Response:
    return Response(status_code=204)
