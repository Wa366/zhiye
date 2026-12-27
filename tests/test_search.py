"""Tests for search parsing, SSRF protection, and source loading."""
from __future__ import annotations

import pytest

from zhiye import search
from zhiye.search import (
    SearchError,
    extract_page,
    is_public_http_url,
    load_sources,
    parse_bing_html,
    parse_duckduckgo_html,
    search_web,
)


@pytest.mark.parametrize(
    "url",
    [
        "https://8.8.8.8/lesson",
        "http://93.184.216.34/lesson",
    ],
)
def test_public_ip_urls_are_allowed(url):
    assert is_public_http_url(url) is True


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/",
        "http://127.0.0.1/",
        "http://192.168.1.10/",
        "http://10.0.0.1/",
        "http://[::1]/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "",
    ],
)
def test_private_and_non_http_urls_are_rejected(url):
    assert is_public_http_url(url) is False


def test_parse_bing_html():
    html = """
    <ol>
      <li class="b_algo">
        <h2><a href="https://example.com/a">标题一</a></h2>
        <div class="b_caption"><p>摘要一</p></div>
      </li>
      <li class="b_algo">
        <h2><a href="https://example.com/b">标题二</a></h2>
      </li>
    </ol>
    """
    results = parse_bing_html(html)
    assert len(results) == 2
    assert results[0]["title"] == "标题一"
    assert results[0]["url"] == "https://example.com/a"
    assert "摘要一" in results[0]["snippet"]
    assert results[0]["engine"] == "bing"
    assert results[1]["url"] == "https://example.com/b"


def test_parse_duckduckgo_html_unwraps_redirect_and_ignores_bad_links():
    html = """
    <div class="result">
      <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Flesson&amp;rut=x">课程标题</a>
      <a class="result__snippet">课程摘要</a>
    </div>
    <div class="result">
      <a class="result__a" href="ftp://example.org/file">无效链接</a>
    </div>
    """
    results = parse_duckduckgo_html(html)
    assert len(results) == 1
    assert results[0]["title"] == "课程标题"
    assert results[0]["url"] == "https://example.org/lesson"
    assert results[0]["snippet"] == "课程摘要"
    assert results[0]["engine"] == "duckduckgo"


def test_extract_page_removes_chrome_and_scripts():
    html = """
    <html>
      <head><title>备用标题</title></head>
      <body>
        <nav>导航栏内容</nav>
        <h1>正文主标题</h1>
        <script>秘密脚本</script>
        <style>.hidden { color: red; }</style>
        <p>第一段正文内容。</p>
        <p>第一段正文内容。</p>
        <footer>页脚版权</footer>
      </body>
    </html>
    """
    page = extract_page(html, "https://example.com/page")
    assert page["title"] == "正文主标题"
    assert page["url"] == "https://example.com/page"
    text = page["text"]
    assert "第一段正文内容。" in text
    assert "秘密脚本" not in text
    assert "导航栏内容" not in text
    assert "页脚版权" not in text
    assert text.count("第一段正文内容。") == 1


def test_load_sources_dedupes_limits_and_falls_back_to_snippet(monkeypatch):
    results = [
        {"title": "A", "url": "https://example.com/a", "snippet": "摘要A"},
        {"title": "A重复", "url": "https://example.com/a", "snippet": "重复摘要"},
        {"title": "", "url": "https://example.com/b", "snippet": "摘要B"},
        {"title": "C", "url": "https://example.com/c", "snippet": "摘要C"},
        {"title": "D", "url": "https://example.com/d", "snippet": "摘要D"},
    ]
    fetched = []

    def fake_fetch(url, timeout=15.0):
        fetched.append(url)
        if url.endswith("/b"):
            raise SearchError("抓取失败")
        return {
            "title": "网页标题-" + url.rsplit("/", 1)[-1],
            "url": url,
            "text": "这是抓取到的网页正文，用来测试来源加载逻辑。",
        }

    monkeypatch.setattr(search, "fetch_page", fake_fetch)
    sources = load_sources(results, max_pages=4)

    assert [source["url"] for source in sources] == [
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
        "https://example.com/d",
    ]
    assert len(fetched) == 4
    assert sources[0]["title"] == "网页标题-a"
    assert "网页正文" in sources[0]["text"]
    assert sources[1]["title"].startswith("example.com")
    assert sources[1]["text"] == "摘要B"
    assert sources[3]["title"] == "网页标题-d"


def test_load_sources_requires_at_least_one_result():
    with pytest.raises(SearchError, match="至少勾选"):
        load_sources([])


def test_search_web_validates_query_before_network():
    with pytest.raises(SearchError, match="请先输入"):
        search_web("  ")
    with pytest.raises(SearchError, match="200"):
        search_web("x" * 201)


def test_search_web_falls_back_to_second_engine(monkeypatch):
    monkeypatch.setattr(search, "_search_bing", lambda query, limit: [])
    monkeypatch.setattr(
        search,
        "_search_duckduckgo",
        lambda query, limit: [{"title": "结果", "url": "https://example.com", "snippet": "摘要", "engine": "duckduckgo"}],
    )
    data = search_web("细胞呼吸", limit=3)
    assert data["engine"] == "duckduckgo"
    assert data["query"] == "细胞呼吸"
    assert data["results"][0]["url"] == "https://example.com"


def test_search_web_reports_failure_with_text_question_fallback(monkeypatch):
    def broken(query, limit):
        raise RuntimeError("搜索服务异常")

    monkeypatch.setattr(search, "_search_bing", broken)
    monkeypatch.setattr(search, "_search_duckduckgo", broken)
    with pytest.raises(SearchError) as excinfo:
        search_web("细胞呼吸")
    message = str(excinfo.value)
    assert "联网搜索暂时不可用" in message
    assert "从文本出题" in message
