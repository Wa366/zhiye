"""多格式文档解析：TXT / Markdown / EPUB / PDF / DOCX / PPTX / HTML，旧版 DOC/PPT 借助 LibreOffice。"""
from __future__ import annotations

import codecs
import posixpath
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree as ET

from .config import MAX_UPLOAD_BYTES

EXT_LABELS = {
    ".txt": "TXT",
    ".md": "Markdown",
    ".epub": "EPUB",
    ".pdf": "PDF",
    ".docx": "Word",
    ".pptx": "PPT",
    ".doc": "Word（旧版）",
    ".ppt": "PPT（旧版）",
    ".html": "HTML",
    ".htm": "HTML",
}
SUPPORTED_EXTENSIONS = tuple(EXT_LABELS)
_HTML_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre"}


class ParseError(Exception):
    """可以直接展示给用户的解析错误。"""


def clean_inline(text: str) -> str:
    text = (text or "").replace("\xa0", " ").replace("\u3000", " ").replace("\u200b", "")
    return re.sub(r"\s+", " ", text).strip()


def clean_multiline(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+$", "", line) for line in text.split("\n")]
    return "\n".join(lines).strip("\n").strip()


def decode_bytes(raw: bytes) -> str:
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig", errors="replace")
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    for encoding in ("utf-8", "gb18030", "big5", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


class BlockBuilder:
    def __init__(self) -> None:
        self.blocks: list[dict] = []
        self.outline: list[dict] = []
        self._counter = 0

    def _next_id(self) -> str:
        block_id = f"b{self._counter}"
        self._counter += 1
        return block_id

    def add(
        self,
        block_type: str,
        text: str,
        *,
        heading_level: int | None = None,
        label: str | None = None,
    ) -> dict | None:
        if block_type == "page":
            label = clean_inline(label or text)
            if not label:
                return None
            block_id = self._next_id()
            block = {"id": block_id, "type": "page", "text": label, "label": label}
            self.blocks.append(block)
            self.outline.append(
                {"block_id": block_id, "title": label, "kind": "page", "level": 1}
            )
            return block
        text = clean_multiline(text)
        if not text:
            return None
        block_id = self._next_id()
        block: dict = {"id": block_id, "type": block_type, "text": text}
        if block_type == "heading":
            level = max(1, min(4, int(heading_level or 1)))
            block["level"] = level
            self.outline.append(
                {"block_id": block_id, "title": clean_inline(text), "kind": "heading", "level": level}
            )
        self.blocks.append(block)
        return block

    def snapshot(self) -> tuple[int, int, int]:
        return len(self.blocks), len(self.outline), self._counter

    def rollback(self, snapshot: tuple[int, int, int]) -> None:
        n_blocks, n_outline, counter = snapshot
        del self.blocks[n_blocks:]
        del self.outline[n_outline:]
        self._counter = counter


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CHAPTER_HEADING = re.compile(
    r"^(第[零〇一二三四五六七八九十百千万两0-9]{1,8}[章节课单元篇部])(?:[\s:：·\-—、.].*)?$"
)
_EN_CHAPTER = re.compile(r"^(chapter|unit|lesson|part)\s+[0-9ivxlcdm]+\b.*$", re.IGNORECASE)
_CN_SECTION_HEADING = re.compile(r"^[一二三四五六七八九十百]{1,4}[、.．]\s*\S")


def detect_heading(line: str) -> tuple[int, str] | None:
    s = clean_inline(line)
    if not s or len(s) > 100:
        return None
    match = _MD_HEADING.match(s)
    if match:
        title = clean_inline(match.group(2))
        return (min(4, len(match.group(1))), title) if title else None
    if len(s) <= 60 and _CHAPTER_HEADING.match(s):
        return 1, s
    if len(s) <= 90 and _EN_CHAPTER.match(s):
        return 1, s
    if len(s) <= 60 and _CN_SECTION_HEADING.match(s) and not re.search(r"[。！？；]", s):
        return 2, s
    return None


def _parse_text(text: str) -> tuple[list[dict], dict]:
    builder = BlockBuilder()
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n\n")
    text = text.replace("\ufeff", "")
    raw_blocks = re.split(r"\n[ \t]*\n+", text)
    for raw_block in raw_blocks:
        lines = raw_block.split("\n")
        paragraph: list[str] = []

        def flush() -> None:
            nonlocal paragraph
            if paragraph:
                builder.add("paragraph", "\n".join(paragraph))
                paragraph = []

        for line in lines:
            stripped = line.strip()
            if not stripped:
                flush()
                continue
            heading = detect_heading(stripped)
            if heading:
                flush()
                builder.add("heading", heading[1], heading_level=heading[0])
            else:
                paragraph.append(line.rstrip())
        flush()
    meta = {"paragraphs": len([b for b in builder.blocks if b["type"] == "paragraph"])}
    return builder.blocks, {"outline": builder.outline, **meta}


def parse_txt(path: Path, ext: str) -> dict:
    raw = path.read_bytes()
    text = decode_bytes(raw)
    if not text.strip():
        raise ParseError("这个文本文件是空的。")
    blocks, info = _parse_text(text)
    if ext == ".md":
        info["markdown"] = True
    return _finish(EXT_LABELS.get(ext, "TXT"), blocks, info["outline"], info)


def _body_text_coverage(soup) -> str:
    body = soup.body or soup
    return clean_inline(body.get_text(" ", strip=True))


def _append_html_blocks(soup, builder: BlockBuilder) -> None:
    """从 BeautifulSoup 文档中抽取标题、段落、列表、引用、代码块与表格。"""
    body = soup.body or soup
    for tag in body.find_all(True):
        name = tag.name
        if name == "table":
            if tag.find_parent("table"):
                continue
            rows: list[str] = []
            for tr in tag.find_all("tr"):
                cells = [clean_inline(cell.get_text(" ", strip=True)) for cell in tr.find_all(["th", "td"])]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                builder.add("table", "\n".join(rows))
            continue
        if name not in _HTML_TAGS:
            continue
        if tag.find_parent("table"):
            continue
        if tag.find_parent(lambda parent: parent.name in _HTML_TAGS):
            continue
        if name == "pre":
            builder.add("code", tag.get_text("\n"))
            continue
        text = clean_inline(tag.get_text(" ", strip=True))
        if not text:
            continue
        if name.startswith("h") and name[1:].isdigit():
            builder.add("heading", text, heading_level=int(name[1]))
        elif name == "li":
            builder.add("list", "• " + text)
        elif name == "blockquote":
            builder.add("quote", text)
        else:
            builder.add("paragraph", text)


def _append_html_with_fallback(soup, builder: BlockBuilder, snapshot: tuple[int, int, int]) -> None:
    _append_html_blocks(soup, builder)
    body = soup.body or soup
    total = _body_text_coverage(soup)
    collected = clean_inline("".join(b["text"] for b in builder.blocks[snapshot[0]:]))
    # 有些网页/EPUB 用 div 排版，没有 p 标签；用纯文本按行兜底，避免漏读正文。
    if total and len(collected) < len(total) * 0.55:
        builder.rollback(snapshot)
        raw_text = body.get_text("\n", strip=True)
        for line in raw_text.split("\n"):
            text = clean_inline(line)
            if text:
                builder.add("paragraph", text)


def _soup_from_bytes(raw: bytes, *, is_html: bool = False):
    from bs4 import BeautifulSoup

    if is_html:
        soup = BeautifulSoup(decode_bytes(raw), "lxml")
    else:
        soup = BeautifulSoup(raw, "lxml")
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
    return soup


def parse_html(path: Path, ext: str) -> dict:
    raw = path.read_bytes()
    soup = _soup_from_bytes(raw, is_html=True)
    builder = BlockBuilder()
    title_tag = soup.find("title")
    title = clean_inline(title_tag.get_text(" ", strip=True)) if title_tag else ""
    has_heading = bool(soup.find(["h1", "h2", "h3", "h4"]))
    if title and not has_heading:
        builder.add("heading", title, heading_level=1)
    snapshot = builder.snapshot()
    _append_html_with_fallback(soup, builder, snapshot)
    meta = {"title": title}
    return _finish("HTML", builder.blocks, builder.outline, meta)


def _epub_href_map(zf: zipfile.ZipFile, opf_path: str):
    """返回 (manifest, spine_idrefs, opf_metadata, toc_by_path)。"""
    opf = ET.fromstring(zf.read(opf_path))
    manifest = {}
    for item in opf.findall(".//{*}manifest/{*}item"):
        manifest[item.attrib.get("id", "")] = {
            "href": item.attrib.get("href", ""),
            "media_type": item.attrib.get("media-type", ""),
            "properties": item.attrib.get("properties", ""),
        }
    spine_el = opf.find(".//{*}spine")
    idrefs = [ref.attrib.get("idref", "") for ref in spine_el.findall("{*}itemref")] if spine_el is not None else []
    metadata: dict[str, str] = {}
    for tag in ("title", "creator", "language", "publisher"):
        el = opf.find(f".//{{*}}metadata//{{*}}{tag}")
        if el is not None and el.text:
            metadata[tag] = clean_inline(el.text)

    opf_dir = posixpath.dirname(opf_path)
    toc_by_path: dict[str, str] = {}

    def add_label(path: str, label: str) -> None:
        label = clean_inline(label)
        if label and path:
            toc_by_path.setdefault(path, label)

    def resolve(base_dir: str, href: str) -> str:
        clean = href.split("#")[0]
        if not clean:
            return ""
        return posixpath.normpath(posixpath.join(base_dir, unquote(clean)))

    nav_items = [m for m in manifest.values() if "nav" in m["properties"].split()]
    for nav_item in nav_items:
        nav_path = resolve(opf_dir, nav_item["href"])
        if nav_path not in zf.namelist():
            continue
        try:
            nav_soup = _soup_from_bytes(zf.read(nav_path))
        except Exception:
            continue
        nav = nav_soup.find("nav", attrs={"epub:type": re.compile("toc", re.I)}) or nav_soup.find("nav")
        if nav is None:
            continue
        for link in nav.find_all("a", href=True):
            target = resolve(posixpath.dirname(nav_path), link["href"])
            add_label(target, link.get_text(" ", strip=True))

    ncx_items = [m for m in manifest.values() if m["media_type"] == "application/x-dtbncx+xml"]
    for ncx_item in ncx_items:
        ncx_path = resolve(opf_dir, ncx_item["href"])
        if ncx_path not in zf.namelist():
            continue
        try:
            ncx = ET.fromstring(zf.read(ncx_path))
        except Exception:
            continue
        for point in ncx.findall(".//{*}navPoint"):
            label_el = point.find(".//{*}navLabel/{*}text")
            content_el = point.find("{*}content")
            if label_el is None or content_el is None:
                continue
            target = resolve(posixpath.dirname(ncx_path), content_el.attrib.get("src", ""))
            add_label(target, label_el.text or "")
    return manifest, idrefs, metadata, toc_by_path, opf_dir


def parse_epub(path: Path) -> dict:
    if not zipfile.is_zipfile(path):
        raise ParseError("这个 EPUB 文件不是有效的电子书压缩包。")
    builder = BlockBuilder()
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile = next((el for el in container.iter() if el.tag.endswith("rootfile")), None)
            if rootfile is None or not rootfile.attrib.get("full-path"):
                raise ParseError("EPUB 缺少 OPF 文件信息，无法解析。")
            opf_path = rootfile.attrib["full-path"]
            manifest, idrefs, metadata, toc_by_path, opf_dir = _epub_href_map(zf, opf_path)
            chapters = 0
            for idref in idrefs:
                item = manifest.get(idref)
                if not item:
                    continue
                media = item["media_type"]
                if media and "html" not in media and "xml" not in media:
                    continue
                content_path = posixpath.normpath(posixpath.join(opf_dir, unquote(item["href"].split("#")[0])))
                if content_path not in names:
                    continue
                raw = zf.read(content_path)
                if len(raw) > 12 * 1024 * 1024:
                    continue
                soup = _soup_from_bytes(raw)
                title_tag = soup.find("title")
                doc_title = clean_inline(title_tag.get_text(" ", strip=True)) if title_tag else ""
                label = toc_by_path.get(content_path) or doc_title or None
                has_heading = bool(soup.find(["h1", "h2", "h3", "h4"]))
                if label and not has_heading:
                    builder.add("heading", label, heading_level=1)
                snapshot = builder.snapshot()
                _append_html_with_fallback(soup, builder, snapshot)
                chapters += 1
    except ParseError:
        raise
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise ParseError(f"EPUB 文件结构异常：{exc}") from exc
    meta = {"chapters": chapters, **metadata}
    return _finish("EPUB", builder.blocks, builder.outline, meta)


def parse_pdf(path: Path) -> dict:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ParseError("缺少 pypdf 依赖，无法解析 PDF。") from exc
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                result = reader.decrypt("")
            except Exception:
                result = 0
            if not result and reader.is_encrypted:
                raise ParseError("这个 PDF 有密码保护，请先解除密码后再导入。")
        builder = BlockBuilder()
        page_count = 0
        empty_pages = 0
        for index, page in enumerate(reader.pages, start=1):
            page_count = index
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            if not text.strip():
                try:
                    text = page.extract_text(extraction_mode="layout") or ""
                except Exception:
                    text = ""
            builder.add("page", f"第 {index} 页", label=f"第 {index} 页")
            text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text).replace("\r\n", "\n").replace("\r", "\n")
            chunks = [chunk for chunk in re.split(r"\n[ \t]*\n+", text) if chunk.strip()]
            if not chunks and text.strip():
                chunks = [text]
            wrote = False
            for chunk in chunks:
                lines = [line.rstrip() for line in chunk.split("\n") if line.strip()]
                if not lines:
                    continue
                # 单行且像章节标题时升级为标题；其余保留原有换行。
                if len(lines) == 1:
                    heading = detect_heading(lines[0])
                    if heading:
                        builder.add("heading", heading[1], heading_level=heading[0])
                        wrote = True
                        continue
                builder.add("paragraph", "\n".join(lines))
                wrote = True
            if not wrote:
                empty_pages += 1
                builder.add("empty", "（本页未提取到文字，可能是扫描图片或空白页）")
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"PDF 解析失败，文件可能已损坏：{exc}") from exc
    meta = {"pages": page_count, "empty_pages": empty_pages}
    return _finish("PDF", builder.blocks, builder.outline, meta)


def parse_docx(path: Path) -> dict:
    try:
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:  # pragma: no cover
        raise ParseError("缺少 python-docx 依赖，无法解析 Word 文档。") from exc
    try:
        document = Document(str(path))
    except Exception as exc:
        raise ParseError(f"Word 文档解析失败，文件可能已损坏：{exc}") from exc
    builder = BlockBuilder()
    paragraphs = 0
    for element in document.iter_inner_content():
        if isinstance(element, Paragraph):
            text = clean_inline(element.text)
            if not text:
                continue
            style = element.style
            style_name = (getattr(style, "name", "") or "").strip()
            style_id = (getattr(style, "style_id", "") or "").strip()
            lowered = style_name.lower()
            heading_match = re.search(r"(?:heading|标题)\s*([1-6])", lowered)
            if heading_match or style_id.lower().startswith("heading"):
                level = int(heading_match.group(1)) if heading_match else 1
                builder.add("heading", text, heading_level=level)
            elif "list" in lowered or "列表" in style_name:
                builder.add("list", "• " + text)
            elif "quote" in lowered or "引用" in style_name:
                builder.add("quote", text)
            else:
                heading = detect_heading(text) if len(text) <= 60 else None
                if heading:
                    builder.add("heading", heading[1], heading_level=heading[0])
                else:
                    builder.add("paragraph", text)
            paragraphs += 1
        elif isinstance(element, Table):
            rows: list[str] = []
            for row in element.rows:
                cells = [clean_inline(cell.text) for cell in row.cells]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                builder.add("table", "\n".join(rows))
    meta = {"paragraphs": paragraphs}
    return _finish("Word", builder.blocks, builder.outline, meta)


def parse_pptx(path: Path) -> dict:
    try:
        from pptx import Presentation
        from pptx.enum.shapes import PP_PLACEHOLDER
    except ImportError as exc:  # pragma: no cover
        raise ParseError("缺少 python-pptx 依赖，无法解析 PPT。") from exc
    try:
        presentation = Presentation(str(path))
    except Exception as exc:
        raise ParseError(f"PPT 解析失败，文件可能已损坏：{exc}") from exc
    builder = BlockBuilder()
    slide_count = 0
    for index, slide in enumerate(presentation.slides, start=1):
        slide_count = index
        builder.add("page", f"幻灯片 {index}", label=f"幻灯片 {index}")
        title_shape = slide.shapes.title
        for shape in slide.shapes:
            if getattr(shape, "has_table", False) and shape.has_table:
                rows: list[str] = []
                for row in shape.table.rows:
                    cells = [clean_inline(cell.text) for cell in row.cells]
                    if any(cells):
                        rows.append(" | ".join(cells))
                if rows:
                    builder.add("table", "\n".join(rows))
                continue
            if not getattr(shape, "has_text_frame", False) or not shape.has_text_frame:
                continue
            is_title = shape == title_shape
            for paragraph in shape.text_frame.paragraphs:
                text = clean_inline(paragraph.text)
                if not text:
                    continue
                if is_title:
                    builder.add("heading", text, heading_level=1)
                elif paragraph.level and paragraph.level > 0:
                    builder.add("list", "  " * (paragraph.level - 1) + "• " + text)
                else:
                    builder.add("paragraph", text)
        if getattr(slide, "has_notes_slide", False):
            notes = clean_inline(slide.notes_slide.notes_text_frame.text) if slide.has_notes_slide else ""
            if notes:
                builder.add("note", "演讲者备注：" + notes)
    meta = {"slides": slide_count}
    return _finish("PPT", builder.blocks, builder.outline, meta)


def _find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return None


def parse_legacy(path: Path, ext: str) -> dict:
    soffice = _find_soffice()
    if not soffice:
        raise ParseError(
            f"旧版 {ext} 文件需要本机安装 LibreOffice 才能读取。请将文件另存为 {ext}x 后再导入，"
            "或安装 LibreOffice 后重启知页。"
        )
    target = "docx" if ext == ".doc" else "pptx"
    with tempfile.TemporaryDirectory(prefix="zhiye-convert-") as tmp:
        try:
            completed = subprocess.run(
                [soffice, "--headless", "--convert-to", target, "--outdir", tmp, str(path)],
                capture_output=True, timeout=180, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ParseError("旧版 Office 文件转换超时，请尝试先另存为新版格式。") from exc
        except OSError as exc:
            raise ParseError(f"无法启动 LibreOffice 进行转换：{exc}") from exc
        converted = Path(tmp) / f"{path.stem}.{target}"
        if not converted.exists():
            candidates = list(Path(tmp).glob(f"*.{target}"))
            if not candidates:
                detail = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
                raise ParseError("LibreOffice 转换失败。" + (f" {detail[:300]}" if detail else ""))
            converted = candidates[0]
        result = parse_docx(converted) if target == "docx" else parse_pptx(converted)
        result["meta"]["converted_from"] = ext
        result["format"] = "Word" if target == "docx" else "PPT"
        return result


def _finish(fmt: str, blocks: list[dict], outline: list[dict], meta: dict) -> dict:
    char_count = sum(len(b["text"]) for b in blocks if b.get("type") not in {"page", "empty"})
    if not blocks or char_count == 0:
        raise ParseError("没有从文件中读取到文字内容。若是扫描版 PDF/图片，本软件暂不支持 OCR。")
    if not outline:
        outline = [{"block_id": blocks[0]["id"], "title": "从头开始", "kind": "start", "level": 1}]
    return {
        "format": fmt,
        "blocks": blocks,
        "outline": outline,
        "meta": meta,
        "char_count": char_count,
    }


def parse_document(path: Path, ext: str) -> dict:
    """解析文件，返回 format / blocks / outline / meta / char_count。"""
    ext = ext.lower()
    if ext not in EXT_LABELS:
        raise ParseError(f"暂不支持 {ext or '未知'} 格式。")
    if path.stat().st_size > MAX_UPLOAD_BYTES:
        raise ParseError("文件超过 80 MB，请压缩或拆分后再导入。")
    try:
        if ext in (".txt", ".md"):
            return parse_txt(path, ext)
        if ext in (".html", ".htm"):
            return parse_html(path, ext)
        if ext == ".epub":
            return parse_epub(path)
        if ext == ".pdf":
            return parse_pdf(path)
        if ext == ".docx":
            return parse_docx(path)
        if ext == ".pptx":
            return parse_pptx(path)
        if ext in (".doc", ".ppt"):
            return parse_legacy(path, ext)
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"文件解析失败，可能已损坏或格式不受支持：{exc}") from exc
    raise ParseError(f"暂不支持 {ext} 格式。")
