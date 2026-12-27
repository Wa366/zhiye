"""联网搜索公开网页，并抽取正文，供 AI 整理练习题。"""
from __future__ import annotations

import ipaddress
import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 ZhiyeStudy/1.0"
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
}
MAX_PAGE_BYTES = 2 * 1024 * 1024
MAX_PAGE_CHARS = 9000


class SearchError(Exception):
    """可以直接展示给用户的联网搜索错误。"""


def _clean(text: str, limit: int = 500) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:limit]


def _host_is_public(hostname: str) -> bool:
    host = (hostname or "").strip().lower().rstrip(".")
    if not host or host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return False
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
        return literal.is_global
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return True
    for info in infos:
        address = info[4][0]
        try:
            if not ipaddress.ip_address(address).is_global:
                return False
        except ValueError:
            continue
    return True


def is_public_http_url(url: str) -> bool:
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    return _host_is_public(parsed.hostname)


def _check_public(url: str) -> None:
    if not is_public_http_url(url):
        raise SearchError("只能访问互联网上的公开网页地址，不能访问本机或内网地址。")


def _unwrap_duckduckgo(url: str) -> str:
    parsed = urlparse(url)
    if parsed.netloc.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return target[0]
    if url.startswith("//"):
        return "https:" + url
    return url


def parse_duckduckgo_html(html: str | bytes) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    results = []
    for block in soup.select(".result"):
        link = block.select_one("a.result__a")
        if link is None:
            continue
        href = _unwrap_duckduckgo(link.get("href") or "")
        title = _clean(link.get_text(" ", strip=True), 200)
        snippet_el = block.select_one(".result__snippet")
        snippet = _clean(snippet_el.get_text(" ", strip=True)) if snippet_el else ""
        if href.startswith(("http://", "https://")) and title:
            results.append({"title": title, "url": href, "snippet": snippet, "engine": "duckduckgo"})
    return results


def parse_bing_html(html: str | bytes) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    results = []
    for block in soup.select("li.b_algo"):
        link = block.select_one("h2 a") or block.select_one("a")
        if link is None:
            continue
        href = link.get("href") or ""
        title = _clean(link.get_text(" ", strip=True), 200)
        caption = block.select_one(".b_caption") or block
        snippet = _clean(caption.get_text(" ", strip=True), 500)
        if href.startswith(("http://", "https://")) and title:
            results.append({"title": title, "url": href, "snippet": snippet, "engine": "bing"})
    return results


def _dedupe_results(results: list[dict], limit: int) -> list[dict]:
    seen: set[str] = set()
    cleaned = []
    for item in results:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        key = urlparse(url)._replace(fragment="").geturl().rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(
            {
                "title": _clean(item.get("title") or "", 200) or url,
                "url": url,
                "snippet": _clean(item.get("snippet") or "", 500),
                "engine": item.get("engine") or "",
            }
        )
        if len(cleaned) >= limit:
            break
    return cleaned


def _search_bing(query: str, limit: int) -> list[dict]:
    params = {"q": query, "count": str(max(limit + 2, 8)), "setlang": "zh-Hans", "mkt": "zh-CN"}
    with httpx.Client(timeout=httpx.Timeout(15, connect=8), follow_redirects=True, headers=DEFAULT_HEADERS) as client:
        response = client.get("https://www.bing.com/search", params=params)
        response.raise_for_status()
        return _dedupe_results(parse_bing_html(response.text), limit)


def _search_duckduckgo(query: str, limit: int) -> list[dict]:
    with httpx.Client(timeout=httpx.Timeout(15, connect=8), follow_redirects=True, headers=DEFAULT_HEADERS) as client:
        response = client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query, "kl": "cn-zh", "lr": "zh-CN"},
        )
        response.raise_for_status()
        return _dedupe_results(parse_duckduckgo_html(response.text), limit)


def search_web(query: str, limit: int = 6) -> dict:
    query = (query or "").strip()
    if not query:
        raise SearchError("请先输入要搜索的主题，例如「光合作用 练习题」。")
    if len(query) > 200:
        raise SearchError("搜索关键词太长了，请精简到 200 个字符以内。")
    limit = max(1, min(10, int(limit)))
    errors = []
    for name, func in (("Bing", _search_bing), ("DuckDuckGo", _search_duckduckgo)):
        try:
            results = func(query, limit)
            if results:
                return {"query": query, "results": results, "engine": name.lower()}
            errors.append(f"{name} 没有返回结果")
        except httpx.TimeoutException:
            errors.append(f"{name} 超时")
        except httpx.HTTPStatusError as exc:
            errors.append(f"{name} 返回 {exc.response.status_code}")
        except httpx.HTTPError:
            errors.append(f"{name} 网络不可用")
        except Exception:
            errors.append(f"{name} 解析失败")
    raise SearchError(
        "联网搜索暂时不可用（" + "；".join(errors) + "）。"
        "你可以稍后重试，或直接在浏览器中搜索，再把题目内容复制粘贴到「从文本出题」里使用。"
    )


def extract_page(raw: str | bytes, url: str = "") -> dict:
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup(["script", "style", "noscript", "template", "svg", "nav", "footer", "aside", "form", "iframe"]):
        tag.decompose()
    title_tag = soup.find("title")
    h1 = soup.find("h1")
    title = _clean(
        (h1.get_text(" ", strip=True) if h1 else "") or (title_tag.get_text(" ", strip=True) if title_tag else ""),
        200,
    )
    body = soup.body or soup
    lines = []
    for line in body.get_text("\n", strip=True).split("\n"):
        text = _clean(line, 2000)
        if not text:
            continue
        if lines and lines[-1] == text:
            continue
        lines.append(text)
        if sum(len(item) for item in lines) >= MAX_PAGE_CHARS:
            break
    return {"title": title or url, "url": url, "text": "\n".join(lines)[:MAX_PAGE_CHARS]}


def fetch_page(url: str, timeout: float = 15.0) -> dict:
    url = (url or "").strip()
    _check_public(url)
    chunks: list[bytes] = []
    total = 0
    try:
        with httpx.Client(
            timeout=httpx.Timeout(timeout, connect=min(8, timeout)),
            follow_redirects=True,
            headers=DEFAULT_HEADERS,
        ) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if content_type and not any(
                    allowed in content_type for allowed in ("text/html", "application/xhtml", "text/plain")
                ):
                    raise SearchError("这个链接不是可阅读的网页（可能是 PDF、图片或压缩包）。")
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > MAX_PAGE_BYTES:
                        break
                    chunks.append(chunk)
    except SearchError:
        raise
    except httpx.TimeoutException as exc:
        raise SearchError("读取网页超时，可以取消勾选该结果。") from exc
    except httpx.HTTPStatusError as exc:
        raise SearchError(f"网页返回错误（{exc.response.status_code}），可以取消勾选该结果。") from exc
    except httpx.HTTPError as exc:
        raise SearchError("无法打开这个网页，可以取消勾选该结果。") from exc
    raw = b"".join(chunks)
    if not raw.strip():
        raise SearchError("网页没有内容。")
    page = extract_page(raw, url)
    if len(page["text"]) < 30:
        raise SearchError("没有从网页中读取到足够的正文。")
    return page


def load_sources(results: list[dict], max_pages: int = 4) -> list[dict]:
    """并发抓取搜索结果正文；抓取失败的网页用搜索摘要兜底。"""
    selected = []
    seen = set()
    for item in results or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        selected.append(
            {
                "title": _clean(str(item.get("title") or ""), 200),
                "url": url,
                "snippet": _clean(str(item.get("snippet") or ""), 500),
            }
        )
        if len(selected) >= max_pages:
            break
    if not selected:
        raise SearchError("请至少勾选一条搜索结果。")

    def work(item: dict) -> tuple[dict, str, str]:
        try:
            page = fetch_page(item["url"])
            text = (page.get("text") or "").strip()
            title = page.get("title") or item["title"]
            return item, text, title
        except SearchError as exc:
            return item, item["snippet"], item["title"] or urlparse(item["url"]).netloc + "（摘要：" + str(exc) + "）"

    sources: list[dict] = []
    with ThreadPoolExecutor(max_workers=min(4, len(selected))) as pool:
        futures = [pool.submit(work, item) for item in selected]
        for future in as_completed(futures):
            item, text, title = future.result()
            sources.append(
                {
                    "title": title or item["title"],
                    "url": item["url"],
                    "snippet": item["snippet"],
                    "text": text or item["snippet"],
                }
            )
    order = {item["url"]: index for index, item in enumerate(selected)}
    sources.sort(key=lambda item: order.get(item["url"], 999))
    if not any((s.get("text") or "").strip() for s in sources):
        raise SearchError("所选网页都没有可用的正文，请换几条结果或直接用浏览器复制内容。")
    return sources
