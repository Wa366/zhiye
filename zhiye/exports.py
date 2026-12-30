"""批量导出：记事本按资料分类的纯文本 ZIP 与知识导图 SVG/Markdown ZIP。

这里只负责把数据库已经整理好的字段转成字节流，不读写文件、不访问网络。
导出内容是完全自包含的文本文件：记事本为 .txt 纯文本，知识导图为树形 Markdown 大纲
和保留节点布局、配色与连线结构的 SVG。
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape as _xml_escape

NOTES_ROOT = "记事本"
MINDMAP_ROOT = "知识导图"
NOTES_INDEX_NAME = "记事本索引.txt"
MINDMAP_INDEX_NAME = "知识导图索引.md"
NOTES_DOCS_FOLDER = "按资料分类"
NOTES_UNLINKED_FOLDER = "未关联资料"

_FILENAME_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_SEGMENT_MAX = 80

# 与前端 styles.css 中浅色主题的节点色板保持一致；SVG 是静态导出，不随当前系统主题变化。
_MINDMAP_PALETTE = {
    "green": ("#4d7b59", "#e4efe5"),
    "blue": ("#3e6d8f", "#e3edf3"),
    "amber": ("#b9862e", "#f6ecd6"),
    "red": ("#c14a35", "#f6e2dc"),
    "purple": ("#74559a", "#ece3f5"),
    "teal": ("#2d8580", "#dcefed"),
}
_MINDMAP_FONT = "Microsoft YaHei, PingFang SC, Noto Sans CJK SC, Segoe UI, sans-serif"
_MINDMAP_SERIF = "Georgia, Songti SC, Noto Serif CJK SC, serif"


# ------------------------------------------------------------------ helpers

def _one_line(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _now(now: datetime | None) -> datetime:
    value = now or datetime.now().astimezone()
    if value.tzinfo is None:
        value = value.astimezone()
    return value


def _display_time(value, fallback: str = "未记录") -> str:
    text = str(value or "").strip()
    if not text:
        return fallback
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return text
    return parsed.strftime("%Y-%m-%d %H:%M")


def _export_time(value: datetime) -> str:
    return _now(value).astimezone().strftime("%Y-%m-%d %H:%M")


def _safe_segment(value, fallback: str) -> str:
    """把标题变成在 Windows/macOS/Linux 上都能安全使用的单个文件名或目录名。"""
    text = _one_line(value)
    text = _FILENAME_BAD.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(" .")
    if not text:
        text = fallback
    if len(text) > _SEGMENT_MAX:
        text = text[:_SEGMENT_MAX].rstrip(" .") or fallback
    if text.split(".", 1)[0].upper() in _WINDOWS_RESERVED:
        text = "_" + text
    return text


class _NameAllocator:
    """在同一目录下分配不区分大小写也不冲突的文件名。"""

    def __init__(self) -> None:
        self._used: set[str] = set()

    def take(self, base: str, extension: str = "") -> str:
        candidate = base + extension
        index = 2
        while candidate.casefold() in self._used:
            suffix = f" ({index}){extension}"
            trimmed = base[: max(1, _SEGMENT_MAX - len(suffix))].rstrip(" .")
            candidate = (trimmed or base[:1] or "未命名") + suffix
            index += 1
        self._used.add(candidate.casefold())
        return candidate


def _zip_text_files(files: list[tuple[str, str]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for arcname, text in files:
            archive.writestr(arcname, text.encode("utf-8"))
    return buffer.getvalue()


def _note_text(note: dict) -> str:
    """把一条记事写成可直接用记事本打开的 .txt 纯文本，不使用 Markdown 标记。"""
    title = _one_line(note.get("title")) or "未命名记事"
    has_doc = bool(note.get("doc_id"))
    doc_title = _one_line(note.get("doc_title"))
    if has_doc:
        linked = doc_title or "未命名资料"
    else:
        linked = "未关联资料"
    body = str(note.get("content") or "").replace("\r\n", "\n").replace("\r", "\n")
    if not body.strip():
        body = "（无正文）"
    lines = [
        f"标题：{title}",
        "",
        f"关联资料：{linked}",
        f"创建时间：{_display_time(note.get('created_at'))}",
        f"最后修改：{_display_time(note.get('updated_at'))}",
        f"原记事 ID：{note.get('id') or '未记录'}",
        "",
        "----------------------------------------",
        "",
        body.strip(),
        "",
    ]
    return "\n".join(lines)


def _sorted_notes(items: list[dict]) -> list[dict]:
    return sorted(
        items,
        key=lambda note: (
            str(note.get("updated_at") or ""),
            str(note.get("created_at") or ""),
        ),
        reverse=True,
    )


# ------------------------------------------------------------------- notes

def build_notes_zip(notes: list[dict], *, now: datetime | None = None) -> bytes:
    """返回按关联资料分文件夹的记事本 ZIP。数据为空时仍返回一份带索引的合法 ZIP。"""
    export_dt = _now(now)
    all_notes = [note for note in (notes or []) if isinstance(note, dict)]

    groups: dict[str | None, dict] = {}
    for note in all_notes:
        doc_id = note.get("doc_id")
        key = str(doc_id) if doc_id else None
        group = groups.setdefault(
            key,
            {
                "doc_id": key,
                "doc_title": _one_line(note.get("doc_title")) or "未命名资料",
                "notes": [],
            },
        )
        group["notes"].append(note)

    linked_groups = [
        group for key, group in groups.items() if key is not None
    ]
    linked_groups.sort(key=lambda group: (group["doc_title"].casefold(), str(group["doc_id"])))
    unlinked = groups.get(None)

    files: list[tuple[str, str]] = []
    index_lines = [
        "记事本索引",
        "==========",
        "",
        f"导出时间：{_export_time(export_dt)}",
        f"记事总数：{len(all_notes)}",
    ]
    if not all_notes:
        index_lines.extend(["", "当前没有可以导出的记事。", ""])
        files.append((f"{NOTES_ROOT}/{NOTES_INDEX_NAME}", "\n".join(index_lines)))
        return _zip_text_files(files)

    linked_count = sum(len(group["notes"]) for group in linked_groups)
    unlinked_count = len(unlinked["notes"]) if unlinked else 0
    index_lines.append(f"关联资料：{len(linked_groups)} 份（{linked_count} 条记事）")
    index_lines.append(f"未关联资料：{unlinked_count} 条记事")

    folder_allocator = _NameAllocator()
    folders: list[dict] = []
    for group in linked_groups:
        folder = folder_allocator.take(_safe_segment(group["doc_title"], "未命名资料"))
        name_allocator = _NameAllocator()
        rendered_notes = []
        for note in _sorted_notes(group["notes"]):
            base = _safe_segment(note.get("title"), "未命名记事")
            filename = name_allocator.take(base, ".txt")
            arcname = f"{NOTES_ROOT}/{NOTES_DOCS_FOLDER}/{folder}/{filename}"
            files.append((arcname, _note_text(note)))
            rendered_notes.append(
                (_one_line(note.get("title")) or "未命名记事", arcname)
            )
        folders.append({"title": group["doc_title"], "folder": folder, "notes": rendered_notes})

    unlinked_notes: list[tuple[str, str]] = []
    if unlinked:
        name_allocator = _NameAllocator()
        for note in _sorted_notes(unlinked["notes"]):
            base = _safe_segment(note.get("title"), "未命名记事")
            filename = name_allocator.take(base, ".txt")
            arcname = f"{NOTES_ROOT}/{NOTES_UNLINKED_FOLDER}/{filename}"
            files.append((arcname, _note_text(note)))
            unlinked_notes.append(
                (_one_line(note.get("title")) or "未命名记事", arcname)
            )

    if folders:
        index_lines.extend(["", f"{NOTES_DOCS_FOLDER}", "----------------", ""])
        for folder in folders:
            index_lines.append(f"{folder['title']}（{len(folder['notes'])} 条）")
            for title, arcname in folder["notes"]:
                index_lines.append(f"  {title} — {arcname}")
            index_lines.append("")
    if unlinked_notes:
        index_lines.extend(["", f"{NOTES_UNLINKED_FOLDER}（{len(unlinked_notes)} 条）", "----------------", ""])
        for title, arcname in unlinked_notes:
            index_lines.append(f"  {title} — {arcname}")

    files.insert(0, (f"{NOTES_ROOT}/{NOTES_INDEX_NAME}", "\n".join(index_lines).strip() + "\n"))
    return _zip_text_files(files)


# ---------------------------------------------------------------- mindmap

def _coord(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _mindmap_nodes(nodes) -> tuple[list[dict], str | None]:
    """复制、补齐并返回节点列表和根节点 id；数据库写入前已经校验过结构。"""
    cleaned: list[dict] = []
    seen: set[str] = set()
    for raw in nodes if isinstance(nodes, list) else []:
        if not isinstance(raw, dict):
            continue
        raw_id = str(raw.get("id") or "").strip()
        if not raw_id or raw_id in seen:
            continue
        seen.add(raw_id)
        parent = raw.get("parent_id")
        parent_id = str(parent).strip() if parent is not None and str(parent).strip() else None
        color = str(raw.get("color") or "green")
        if color not in _MINDMAP_PALETTE:
            color = "green"
        cleaned.append(
            {
                "id": raw_id,
                "text": _one_line(raw.get("text")) or "未命名节点",
                "parent_id": parent_id,
                "color": color,
                "x": _coord(raw.get("x")),
                "y": _coord(raw.get("y")),
            }
        )
    root_id = next(
        (node["id"] for node in cleaned if node["parent_id"] is None),
        cleaned[0]["id"] if cleaned else None,
    )
    return cleaned, root_id


def _children_by_parent(nodes: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    by_id = {node["id"]: node for node in nodes}
    children: dict[str, list[dict]] = {node["id"]: [] for node in nodes}
    roots: list[dict] = []
    for node in nodes:
        parent_id = node["parent_id"]
        if parent_id is None or parent_id not in by_id:
            roots.append(node)
        else:
            children[parent_id].append(node)
    for items in children.values():
        items.sort(key=lambda node: (node["y"], node["x"], node["id"]))
    return children, roots


def _mindmap_markdown(mindmap: dict, nodes: list[dict]) -> str:
    title = _one_line(mindmap.get("title")) or "知识导图"
    doc_title = _one_line(mindmap.get("doc_title")) or "未命名资料"
    source = mindmap.get("source")
    source_label = "AI 生成" if source == "ai" else ("手动整理" if source == "manual" else "未记录")
    lines = [
        f"# {title}",
        "",
        f"- 关联资料：{doc_title}",
        f"- 导图来源：{source_label}",
        f"- 节点数量：{len(nodes)}",
        f"- 创建时间：{_display_time(mindmap.get('created_at'))}",
        f"- 最后修改：{_display_time(mindmap.get('updated_at'))}",
        "",
        "## 节点结构",
        "",
    ]
    if not nodes:
        lines.append("（这张导图暂无节点。）")
    else:
        children, roots = _children_by_parent(nodes)
        if not roots:
            roots = [nodes[0]]
        visited: set[str] = set()

        def walk(node: dict, depth: int) -> None:
            if node["id"] in visited:
                return
            visited.add(node["id"])
            lines.append(f"{'  ' * depth}- {node['text']}")
            for child in children.get(node["id"], []):
                walk(child, depth + 1)

        for root in roots:
            walk(root, 0)
        for node in nodes:
            if node["id"] not in visited:
                walk(node, 0)
    lines.append("")
    return "\n".join(lines)


def _svg_number(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _wrap_node_text(text: str, limit: int) -> list[str]:
    clean = _one_line(text) or "未命名节点"
    lines: list[str] = []
    for start in range(0, len(clean), limit):
        lines.append(clean[start : start + limit])
    return lines or [clean]


def _shorten(text, limit: int) -> str:
    clean = _one_line(text)
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def render_mindmap_svg(title: str, doc_title: str, nodes: list[dict]) -> str:
    """把一张导图绘制为自包含 SVG：保留节点坐标、颜色、圆角连线和节点树文字。"""
    clean_nodes, root_id = _mindmap_nodes(nodes)
    map_title = _one_line(title) or "知识导图"
    linked_title = _one_line(doc_title) or "未命名资料"

    sized: list[dict] = []
    for node in clean_nodes:
        is_root = node["id"] == root_id
        width = 212 if is_root else 184
        per_line = 12 if is_root else 10
        lines = _wrap_node_text(node["text"], per_line)
        height = len(lines) * 22 + 28
        sized.append(
            {
                **node,
                "width": width,
                "height": height,
                "lines": lines,
                "is_root": is_root,
            }
        )

    if sized:
        min_x = min(node["x"] for node in sized)
        min_y = min(node["y"] for node in sized)
        max_x = max(node["x"] + node["width"] for node in sized)
        max_y = max(node["y"] + node["height"] for node in sized)
        content_width = max_x - min_x
        content_height = max_y - min_y
    else:
        min_x = min_y = 0.0
        content_width = content_height = 0.0
    canvas_width = max(860, int(math.ceil(content_width + 96)))
    canvas_height = max(560, int(math.ceil(content_height + 132 + 48)))
    offset_x = 48 - min_x
    offset_y = 132 - min_y

    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{canvas_width}" height="{canvas_height}" '
        f'viewBox="0 0 {canvas_width} {canvas_height}" font-family="{_MINDMAP_FONT}">',
        f"<title>{_xml_escape(map_title)} · {_xml_escape(linked_title)}</title>",
        f'<rect width="{canvas_width}" height="{canvas_height}" fill="#fffcf5"/>',
        '<text x="32" y="42" font-size="12" letter-spacing="2" fill="#8c7d66">知页 · 知识导图</text>',
        f'<text x="32" y="76" font-family="{_MINDMAP_SERIF}" font-size="24" font-weight="600" '
        f'fill="#2c2b24">{_xml_escape(_shorten(map_title, 28))}</text>',
        f'<text x="32" y="101" font-size="13" fill="#6f6557">关联资料：{_xml_escape(_shorten(linked_title, 46))}</text>',
        f'<line x1="32" y1="114" x2="{canvas_width - 32}" y2="114" stroke="#ddd1bd" stroke-width="1"/>',
    ]

    if not sized:
        panel_width = min(canvas_width - 96, 640)
        parts.extend(
            [
                f'<rect x="48" y="172" width="{panel_width}" height="180" rx="18" fill="#f2eadc" stroke="#d9cbb5" stroke-width="1"/>',
                '<text x="76" y="238" font-size="22" font-family="' + _MINDMAP_SERIF + '" fill="#51483b">这张导图暂无节点</text>',
                '<text x="76" y="274" font-size="14" fill="#7a6e5d">在知页中为它添加节点后重新导出，即可看到完整图形。</text>',
            ]
        )
    else:
        by_id = {node["id"]: node for node in sized}
        parts.append(f'<g transform="translate({_svg_number(offset_x)}, {_svg_number(offset_y)})">')
        # 连线先画在下层；颜色跟随子节点，和画布保持一致。
        for node in sized:
            if node["is_root"]:
                continue
            parent = by_id.get(node["parent_id"] or "")
            if parent is None:
                continue
            parent_mid = parent["x"] + parent["width"] / 2
            child_mid = node["x"] + node["width"] / 2
            direction = 1 if child_mid >= parent_mid else -1
            start_x = parent["x"] + parent["width"] if direction > 0 else parent["x"]
            end_x = node["x"] if direction > 0 else node["x"] + node["width"]
            start_y = parent["y"] + parent["height"] / 2
            end_y = node["y"] + node["height"] / 2
            control = max(36, abs(end_x - start_x) * 0.55)
            path = (
                f"M {_svg_number(start_x)} {_svg_number(start_y)} "
                f"C {_svg_number(start_x + direction * control)} {_svg_number(start_y)}, "
                f"{_svg_number(end_x - direction * control)} {_svg_number(end_y)}, "
                f"{_svg_number(end_x)} {_svg_number(end_y)}"
            )
            line_color, _ = _MINDMAP_PALETTE[node["color"]]
            parts.append(
                f'<path d="{path}" fill="none" stroke="{line_color}" stroke-width="2.2" '
                'stroke-linecap="round" opacity="0.62"/>'
            )
        for node in sized:
            line_color, soft_color = _MINDMAP_PALETTE[node["color"]]
            if node["is_root"]:
                fill = line_color
                stroke = line_color
                text_color = "#fffcf5"
            else:
                fill = soft_color
                stroke = line_color
                text_color = "#27271f"
            parts.append(
                f'<rect x="{_svg_number(node["x"])}" y="{_svg_number(node["y"])}" '
                f'width="{node["width"]}" height="{node["height"]}" rx="14" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
            )
            font_size = "15" if node["is_root"] else "13.5"
            baseline = 30 if node["is_root"] else 27
            x_text = node["x"] + 16
            for index, line in enumerate(node["lines"]):
                y_text = node["y"] + baseline + index * 22
                parts.append(
                    f'<text x="{_svg_number(x_text)}" y="{_svg_number(y_text)}" '
                    f'font-size="{font_size}" fill="{text_color}">{_xml_escape(line)}</text>'
                )
        parts.append("</g>")

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def build_mindmaps_zip(mindmaps: list[dict], *, now: datetime | None = None) -> bytes:
    """返回按资料分文件夹的知识导图 ZIP，每张导图同时包含 SVG 和 Markdown 大纲。"""
    export_dt = _now(now)
    maps = [item for item in (mindmaps or []) if isinstance(item, dict)]
    maps.sort(
        key=lambda item: (
            (_one_line(item.get("doc_title")) or "未命名资料").casefold(),
            (_one_line(item.get("title")) or "知识导图").casefold(),
            str(item.get("doc_id") or ""),
        )
    )

    files: list[tuple[str, str]] = []
    index_lines = [
        "# 知识导图索引",
        "",
        f"- 导出时间：{_export_time(export_dt)}",
        f"- 导图数量：{len(maps)}",
    ]
    if not maps:
        index_lines.extend(["", "当前没有可以导出的知识导图。", ""])
        files.append((f"{MINDMAP_ROOT}/{MINDMAP_INDEX_NAME}", "\n".join(index_lines)))
        return _zip_text_files(files)

    folder_allocator = _NameAllocator()
    entries: list[dict] = []
    for mindmap in maps:
        doc_title = _one_line(mindmap.get("doc_title")) or "未命名资料"
        map_title = _one_line(mindmap.get("title")) or "知识导图"
        folder = folder_allocator.take(_safe_segment(doc_title, "未命名资料"))
        base = _safe_segment(map_title, "知识导图")
        nodes, _ = _mindmap_nodes(mindmap.get("nodes"))
        svg_name = f"{base}.svg"
        md_name = f"{base}.md"
        svg_path = f"{MINDMAP_ROOT}/{folder}/{svg_name}"
        md_path = f"{MINDMAP_ROOT}/{folder}/{md_name}"
        files.append((svg_path, render_mindmap_svg(map_title, doc_title, nodes)))
        files.append((md_path, _mindmap_markdown(mindmap, nodes)))
        entries.append(
            {
                "doc_title": doc_title,
                "folder": folder,
                "title": map_title,
                "source": mindmap.get("source"),
                "node_count": len(nodes),
                "svg": svg_path,
                "md": md_path,
            }
        )

    index_lines.extend(["", "## 导图列表", ""])
    for entry in entries:
        source_label = "AI 生成" if entry["source"] == "ai" else ("手动整理" if entry["source"] == "manual" else "未记录")
        index_lines.extend(
            [
                f"### {entry['doc_title']}",
                "",
                f"- 导图：{entry['title']}",
                f"- 来源：{source_label}；节点：{entry['node_count']} 个",
                f"- 图形：{entry['svg']}",
                f"- 大纲：{entry['md']}",
                "",
            ]
        )
    files.insert(0, (f"{MINDMAP_ROOT}/{MINDMAP_INDEX_NAME}", "\n".join(index_lines).strip() + "\n"))
    return _zip_text_files(files)
