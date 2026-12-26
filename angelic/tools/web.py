"""Live internet: search and reading pages."""
from __future__ import annotations

import httpx

from ..util import truncate
from . import tool

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


# Asked one after the other the engines took 4-18 s (2026-12-25): most refuse programs without saying so. These answer in 1-3 s.
ENGINES = {False: (("yahoo", "brave"), ("bing page", "duckduckgo", "startpage", "mojeek")), True: (("bing", "yahoo"), ("duckduckgo",))}


def _clean_results(found: list) -> list:
    """Drop broken relative redirect paths (e.g. Yahoo's /go/v1/...) and normalize real http(s) links."""
    out = []
    for r in found or []:
        url = str(r.get("href") or r.get("url") or r.get("link") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        out.append(r)
    return out


def _bing(query: str, most: int) -> list[dict]:
    """Bing's own result page, read directly. It answers when the others refuse; what has nothing to do with the question is left out."""
    import base64
    import re
    from urllib.parse import parse_qs, urlsplit

    from bs4 import BeautifulSoup
    r = httpx.get("https://www.bing.com/search", params={"q": query, "count": 12, "setlang": "en"}, headers={"User-Agent": UA, "Accept-Language": "en"}, follow_redirects=True, timeout=6)
    words = {w for w in re.findall(r"\w{3,}", query.lower())} - {"the", "and", "for", "what", "how", "who", "when", "where", "play", "best", "online", "free", "latest", "new", "today", "search", "find", "with"}
    out = []
    for li in BeautifulSoup(r.text, "html.parser").select("li.b_algo"):
        a, body = li.select_one("h2 a"), li.select_one("p")
        if a is None:
            continue
        url = str(a.get("href") or "")
        hidden = parse_qs(urlsplit(url).query).get("u", [""])[0]
        if hidden.startswith("a1"):
            url = base64.urlsafe_b64decode(hidden[2:] + "=" * (-len(hidden[2:]) % 4)).decode("utf-8", "replace")
        text = body.get_text(" ", strip=True) if body else ""
        here = f"{a.get_text()} {text} {url}".lower()        # (to programs it often answers with a dictionary page for one of the words)
        if sum(w in here for w in words) >= 0.7 * len(words):
            out.append({"title": a.get_text(" ", strip=True), "href": url, "body": text})
    return out[:most]


def _search(query: str, most: int, news: bool, patience: float = 7.0) -> tuple[list, str]:
    """(results, what went wrong): the best engines at the same time, the first good answer counts; the others only if they found nothing."""
    import queue
    import threading

    from ddgs import DDGS
    trouble = ""
    for engines in ENGINES[bool(news)]:
        got: queue.Queue = queue.Queue()

        def ask(engine, got=got):
            try:
                if engine == "bing page":
                    got.put((_clean_results(_bing(query, most)), ""))
                    return
                d = DDGS(timeout=6)
                raw = list((d.news if news else d.text)(query, max_results=most, backend=engine))
                got.put((_clean_results(raw), ""))
            except Exception as e:
                got.put(([], "" if "no results" in str(e).lower() else str(e)))
        for e in engines:
            threading.Thread(target=ask, args=(e,), name="search", daemon=True).start()
        some: list = []
        for _ in engines:
            try:
                found, why = got.get(timeout=patience)
            except queue.Empty:
                trouble = trouble or "no answer in time"
                break
            trouble = trouble or why
            if len(found) >= min(3, most):
                return found, ""
            some = some or found
        if some:
            return some, ""
    return [], trouble


@tool("web_search", "Search the internet right now. Returns titles, links and snippets. Use "
      "read_webpage to read a result in full.",
      {"query": {"type": "string"}, "max_results": {"type": "integer", "description": "Default 6"},
       "news": {"type": "boolean", "description": "Search recent news instead"}},
      ["query"])
def web_search(ctx, query: str, max_results: int = 6, news: bool = False):
    results, trouble = _search(query, max_results, news)
    if not results and trouble:
        return f"Error: the search didn't work just now ({trouble[:160]}). Nothing was found out: don't answer from memory as if it had been."
    if not results:
        return "No results from the search engines just now. Try other or fewer words once; after that use your browser: open https://www.google.com/search?q=... and read it."
    lines = []
    for i, r in enumerate(results, 1):
        url = r.get("href") or r.get("url") or r.get("link", "")
        date = f" ({r['date']})" if r.get("date") else ""
        lines.append(f"{i}. {r.get('title', '')}{date}\n   {url}\n   {r.get('body', '')}")
    return "\n".join(lines)


_MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024  # 10 MB hard cap against OOM bombs


def _public_url(url: str) -> str | None:
    """Verify URL is public http(s) and does not resolve to loopback, RFC1918 LAN, link-local, or reserved IPs.
    Returns an error string if blocked, else None."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit

    u = urlsplit(url)
    if u.scheme.lower() not in ("http", "https"):
        return f"Refused: unsupported URL scheme {u.scheme!r}."
    host = (u.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return f"Refused: local/private address {host!r} is not allowed in read_webpage."
    try:
        infos = socket.getaddrinfo(host, u.port or (443 if u.scheme.lower() == "https" else 80), type=socket.SOCK_STREAM)
    except OSError:
        return None  # let httpx report the clean DNS error
    for info in infos:
        raw_ip = info[4][0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw_ip)
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
                return f"Refused: {host} resolves to private/local address ({ip}); read_webpage only accesses public sites."
        except ValueError:
            return f"Refused: invalid IP address {raw_ip!r}."
    return None


def _fetch_safe(url: str) -> tuple[httpx.Response | None, bytes, str]:
    """Fetch a public URL with validated redirects (max 5 hops) and a 10 MB streaming byte cap."""
    from urllib.parse import urljoin
    cur = url
    with httpx.Client(headers={"User-Agent": UA, "Accept-Language": "en"}, follow_redirects=False, timeout=25) as cli:
        for _ in range(6):
            if err := _public_url(cur):
                return None, b"", err
            with cli.stream("GET", cur) as r:
                if r.is_redirect and r.headers.get("location"):
                    cur = urljoin(str(r.url), r.headers["location"])
                    continue
                buf = bytearray()
                for chunk in r.iter_bytes(65536):
                    buf.extend(chunk)
                    if len(buf) > _MAX_DOWNLOAD_BYTES:
                        return None, b"", f"Error: {cur} is larger than {_MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB; stopped reading."
                return r, bytes(buf), ""
    return None, b"", f"Error: too many redirects for {url}."


@tool("read_webpage", "Read a web page or an online PDF: the main text without menus and ads. Several pages can be read "
      "at once.",
      {"url": {"type": "string"}, "max_chars": {"type": "integer", "description": "Default 8000"}},
      ["url"])
def read_webpage(ctx, url: str, max_chars: int = 8000):
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    try:
        r, body, err = _fetch_safe(url)
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        return f"Error: {url} can't be reached ({type(e).__name__}: {str(e)[:120]}). Its content is unknown: don't quote it."
    if err or r is None:
        return err or f"Error: {url} could not be fetched."
    if r.status_code in (404, 410):
        return f"Error: there is no page at {url} (the site answered {r.status_code}). Don't give this link as a source: search for the right one."
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype or body[:5] == b"%PDF-":
        import io

        from pypdf import PdfReader
        pages = PdfReader(io.BytesIO(body)).pages
        return f"PDF, {len(pages)} pages\n{r.url}\n\n" + truncate("\n".join(p.extract_text() or "" for p in pages[:60]),
                                                                  max_chars)
    if "html" not in ctype and "text" not in ctype and "json" not in ctype and "xml" not in ctype:
        return f"{url} is not a web page ({ctype}, {len(body)} bytes)."
    status = f" (the site answered {r.status_code})" if r.status_code >= 400 else ""
    enc = r.encoding or "utf-8"
    title, text = "", body.decode(enc, errors="replace")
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
