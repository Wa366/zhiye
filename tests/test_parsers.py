"""Parser tests for TXT, Markdown, HTML, Word, PPT, EPUB, and PDF."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from docx import Document
from pptx import Presentation

from zhiye.parsers import ParseError, detect_heading, parse_document


def _write_epub(path: Path) -> None:
    container = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""
    opf = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="book-id">zhiye-test</dc:identifier>
    <dc:title>知页测试电子书</dc:title>
    <dc:language>zh-CN</dc:language>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
  </spine>
</package>
"""
    nav = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
  <head><title>目录</title></head>
  <body>
    <nav epub:type="toc">
      <ol><li><a href="ch1.xhtml">第一章 细胞呼吸</a></li></ol>
    </nav>
  </body>
</html>
"""
    chapter = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>第一章 细胞呼吸</title></head>
  <body>
    <h1>第一章 细胞呼吸</h1>
    <p>细胞呼吸是细胞释放能量的过程。</p>
  </body>
</html>
"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/nav.xhtml", nav)
        zf.writestr("OEBPS/ch1.xhtml", chapter)


def _write_simple_pdf(path: Path, text: str) -> None:
    stream = ("BT /F1 18 Tf 72 720 Td (" + text + ") Tj ET").encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += (str(index) + " 0 obj\n").encode("ascii") + body + b"\nendobj\n"
    xref_offset = len(out)
    out += ("xref\n0 " + str(len(objects) + 1) + "\n").encode("ascii")
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += (str(offset).zfill(10) + " 00000 n \n").encode("ascii")
    out += (
        "trailer\n<< /Size " + str(len(objects) + 1) + " /Root 1 0 R >>\n"
        "startxref\n" + str(xref_offset) + "\n%%EOF\n"
    ).encode("ascii")
    path.write_bytes(bytes(out))


def test_detect_headings():
    assert detect_heading("# 一级标题") == (1, "一级标题")
    assert detect_heading("### 三级标题") == (3, "三级标题")
    assert detect_heading("一、有氧呼吸") == (2, "一、有氧呼吸")
    assert detect_heading("Chapter 1 Overview") == (1, "Chapter 1 Overview")
    # Sentences that happen to start with a section number should stay paragraphs.
    assert detect_heading("一、有氧呼吸是细胞中的过程。") is None
    assert detect_heading("这只是一句普通正文。") is None


def test_parse_txt_and_outline(tmp_path: Path):
    path = tmp_path / "notes.txt"
    path.write_text(
        "细胞呼吸\n\n"
        "细胞呼吸是细胞将有机物氧化分解、释放能量的过程。\n\n"
        "一、有氧呼吸\n\n"
        "有氧呼吸主要在线粒体中进行。\n\n"
        "二、无氧呼吸\n\n"
        "无氧呼吸在细胞质基质中进行。\n",
        encoding="utf-8",
    )
    result = parse_document(path, ".txt")
    assert result["format"] == "TXT"
    assert result["char_count"] > 0
    heading_texts = [b["text"] for b in result["blocks"] if b["type"] == "heading"]
    assert "一、有氧呼吸" in heading_texts
    assert "二、无氧呼吸" in heading_texts
    outline_titles = [item["title"] for item in result["outline"]]
    assert "一、有氧呼吸" in outline_titles
    assert "二、无氧呼吸" in outline_titles


def test_parse_txt_without_headings_gets_start_outline(tmp_path: Path):
    path = tmp_path / "plain.txt"
    path.write_text("只有一段普通文字，没有任何小标题。", encoding="utf-8")
    result = parse_document(path, ".txt")
    assert result["outline"][0]["kind"] == "start"
    assert result["outline"][0]["title"] == "从头开始"


def test_empty_text_file_is_rejected(tmp_path: Path):
    path = tmp_path / "empty.txt"
    path.write_text("   \n\n", encoding="utf-8")
    with pytest.raises(ParseError):
        parse_document(path, ".txt")


def test_parse_markdown_headings(tmp_path: Path):
    path = tmp_path / "study.md"
    path.write_text("# 标题\n\n正文段落。\n\n## 小节\n\n- 第一项\n- 第二项\n", encoding="utf-8")
    result = parse_document(path, ".md")
    headings = [b for b in result["blocks"] if b["type"] == "heading"]
    assert [h["text"] for h in headings] == ["标题", "小节"]


def test_parse_html_blocks_and_script_removal(tmp_path: Path):
    path = tmp_path / "page.html"
    path.write_text(
        """<!doctype html>
<html>
  <head><title>网页标题</title></head>
  <body>
    <h1>主标题</h1>
    <h2>小节</h2>
    <p>第一段内容。</p>
    <ul><li>列表项</li></ul>
    <blockquote>引用文本</blockquote>
    <pre><code>print("hi")</code></pre>
    <script>秘密脚本</script>
  </body>
</html>
""",
        encoding="utf-8",
    )
    result = parse_document(path, ".html")
    texts = [b["text"] for b in result["blocks"]]
    assert result["format"] == "HTML"
    assert "第一段内容。" in texts
    assert any("列表项" in text for text in texts)
    assert any("引用文本" in text for text in texts)
    assert any("print" in text for text in texts)
    assert all("秘密脚本" not in text for text in texts)


def test_parse_docx_heading_paragraph_and_table(tmp_path: Path):
    path = tmp_path / "notes.docx"
    document = Document()
    document.add_heading("细胞呼吸", level=1)
    document.add_paragraph("细胞呼吸是细胞将有机物氧化分解的过程。")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "阶段"
    table.cell(0, 1).text = "场所"
    document.save(str(path))

    result = parse_document(path, ".docx")
    texts = [b["text"] for b in result["blocks"]]
    assert result["format"] == "Word"
    assert any(b["type"] == "heading" and b["text"] == "细胞呼吸" for b in result["blocks"])
    assert "细胞呼吸是细胞将有机物氧化分解的过程。" in texts
    assert any("阶段 | 场所" in text for text in texts)
    assert any(item["title"] == "细胞呼吸" for item in result["outline"])


def test_parse_pptx_title_body_and_notes(tmp_path: Path):
    path = tmp_path / "slides.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "细胞呼吸"
    slide.placeholders[1].text = "有氧呼吸主要在线粒体中进行"
    slide.notes_slide.notes_text_frame.text = "复习提示"
    presentation.save(str(path))

    result = parse_document(path, ".pptx")
    texts = [b["text"] for b in result["blocks"]]
    assert result["format"] == "PPT"
    assert "细胞呼吸" in texts
    assert "有氧呼吸主要在线粒体中进行" in texts
    assert any(b["type"] == "page" and b["text"] == "幻灯片 1" for b in result["blocks"])
    assert any("演讲者备注：复习提示" in text for text in texts)


def test_parse_epub_spine_and_toc(tmp_path: Path):
    path = tmp_path / "book.epub"
    _write_epub(path)

    result = parse_document(path, ".epub")
    texts = [b["text"] for b in result["blocks"]]
    assert result["format"] == "EPUB"
    assert result["meta"]["chapters"] == 1
    assert result["meta"]["title"] == "知页测试电子书"
    assert any(b["type"] == "heading" and b["text"] == "第一章 细胞呼吸" for b in result["blocks"])
    assert "细胞呼吸是细胞释放能量的过程。" in texts
    assert any(item["title"] == "第一章 细胞呼吸" for item in result["outline"])


def test_parse_pdf_text(tmp_path: Path):
    path = tmp_path / "sample.pdf"
    _write_simple_pdf(path, "Hello PDF World")

    result = parse_document(path, ".pdf")
    texts = [b["text"] for b in result["blocks"]]
    assert result["format"] == "PDF"
    assert result["meta"]["pages"] == 1
    assert any(b["type"] == "page" and b["text"] == "第 1 页" for b in result["blocks"])
    assert any("Hello PDF World" in text for text in texts)


def test_corrupt_pdf_and_unsupported_extension(tmp_path: Path):
    bad_pdf = tmp_path / "bad.pdf"
    bad_pdf.write_bytes(b"this is not a pdf")
    with pytest.raises(ParseError):
        parse_document(bad_pdf, ".pdf")
    with pytest.raises(ParseError):
        parse_document(tmp_path / "book.xyz", ".xyz")
