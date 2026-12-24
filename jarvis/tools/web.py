"""Live internet: search and reading pages."""
from __future__ import annotations

import httpx

from ..util import truncate
from . import tool

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


@tool("web_search", "Search the internet right now (DuckDuckGo). Returns titles, links and snippets. Use "
      "read_webpage to read a result in full.",
      {"query": {"type": "string"}, "max_results": {"type": "integer", "description": "Default 6"},
       "news": {"type": "boolean", "description": "Search recent news instead"}},
      ["query"])
def web_search(ctx, query: str, max_results: int = 6, news: bool = False):
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException
    try:
        with DDGS() as d:
            results = list((d.news if news else d.text)(query, max_results=max_results))
    except DDGSException as e:
        if "no results" not in str(e).lower():
            return f"Error: the search didn't work just now ({str(e)[:160]}). Nothing was found out: don't answer from memory as if it had been."
        results = []
    if not results:
        return "No results. Try other or fewer words."
    lines = []
    for i, r in enumerate(results, 1):
        url = r.get("href") or r.get("url") or r.get("link", "")
        date = f" ({r['date']})" if r.get("date") else ""
        lines.append(f"{i}. {r.get('title', '')}{date}\n   {url}\n   {r.get('body', '')}")
    return "\n".join(lines)


@tool("read_webpage", "Read a web page or an online PDF: the main text without menus and ads. Several pages can be read "
      "at once.",
      {"url": {"type": "string"}, "max_chars": {"type": "integer", "description": "Default 8000"}},
      ["url"])
def read_webpage(ctx, url: str, max_chars: int = 8000):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        r = httpx.get(url, headers={"User-Agent": UA, "Accept-Language": "en"}, follow_redirects=True, timeout=25)
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        return f"Error: {url} can't be reached ({type(e).__name__}: {str(e)[:120]}). Its content is unknown: don't quote it."
    if r.status_code in (404, 410):
        return f"Error: there is no page at {url} (the site answered {r.status_code}). Don't give this link as a source: search for the right one."
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype or r.content[:5] == b"%PDF-":
        import io

        from pypdf import PdfReader
        pages = PdfReader(io.BytesIO(r.content)).pages
        return f"PDF, {len(pages)} pages\n{r.url}\n\n" + truncate("\n".join(p.extract_text() or "" for p in pages[:60]),
                                                                  max_chars)
    if "html" not in ctype and "text" not in ctype and "json" not in ctype and "xml" not in ctype:
        return f"{url} is not a web page ({ctype}, {len(r.content)} bytes)."
    status = f" (the site answered {r.status_code})" if r.status_code >= 400 else ""
    title, text = "", r.text
    if "html" in ctype or "<html" in text[:2000].lower():
        title, text = _readable(text, str(r.url))
    if len(text) < 200 and "html" in ctype:
        status += " (almost no text: it's probably built by scripts, so open it in your browser instead)"
    return f"{title}{status}\n{r.url}\n\n{truncate(text, max_chars)}"


def _readable(html: str, url: str) -> tuple[str, str]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    try:
        import trafilatura            # finds the article itself and keeps its headings, lists and tables
        text = trafilatura.extract(html, url=url, include_tables=True, include_links=False, favor_recall=True,
                                   output_format="markdown") or ""
    except Exception:
        text = ""
    if len(text) < 300:               # not an article (a listing, a small page): all the visible text
        for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav", "form"]):
            tag.decompose()
        plain = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
        text = plain if len(plain) > len(text) else text
    return title, text
