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
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS  # older package name
    with DDGS() as d:
        results = list((d.news if news else d.text)(query, max_results=max_results))
    if not results:
        return "No results."
    lines = []
    for i, r in enumerate(results, 1):
        url = r.get("href") or r.get("url") or r.get("link", "")
        date = f" ({r['date']})" if r.get("date") else ""
        lines.append(f"{i}. {r.get('title', '')}{date}\n   {url}\n   {r.get('body', '')}")
    return "\n".join(lines)


@tool("read_webpage", "Fetch a web page and return its readable text.",
      {"url": {"type": "string"}, "max_chars": {"type": "integer", "description": "Default 8000"}},
      ["url"])
def read_webpage(ctx, url: str, max_chars: int = 8000):
    from bs4 import BeautifulSoup
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    r = httpx.get(url, headers={"User-Agent": UA}, follow_redirects=True, timeout=25)
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype and "text" not in ctype:
        return f"{url} is not a web page ({ctype}, {len(r.content)} bytes)."
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav", "form"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
    return f"{title}\n{r.url}\n\n{truncate(text, max_chars)}"
