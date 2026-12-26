"""Scientific literature from free services that need no key (Crossref, OpenAlex, arXiv, PubMed, DataCite): search, and check that a
reference really exists. Only the search words or the reference itself are sent; no name, address or account."""
from __future__ import annotations

import difflib
import html
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import httpx

HEADERS = {"User-Agent": "paper-lookup/1.0"}
DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>,;]+", re.I)
ARXIV = re.compile(r"(?:arxiv\s*[:.]?\s*(?:org/(?:abs|pdf)/)?|10\.48550/arxiv\.)\s*([a-z-]+(?:\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(v\d+)?", re.I)
SMALL = {"the", "and", "for", "with", "from", "into", "its", "are", "was", "this", "that", "using", "via", "new", "their", "between", "under", "over", "than", "through"}


class Offline(RuntimeError):
    """The service didn't answer: says nothing about whether a paper exists."""


_TURN = {h: threading.Lock() for h in ("api.crossref.org", "export.arxiv.org", "eutils.ncbi.nlm.nih.gov")}      # these want one request at a time


def _get(url: str, params: dict | None = None, timeout: float = 15):
    turn = next((k for h, k in _TURN.items() if h in url), None)
    if turn is None:
        return _ask(url, params, timeout)
    with turn:
        try:
            return _ask(url, params, timeout)
        finally:
            time.sleep(0.25)


def _ask(url: str, params: dict | None, timeout: float):
    for tries in range(3):
        if tries:
            time.sleep(1.5 * tries)
        try:
            r = httpx.get(url, params=params, headers=HEADERS, follow_redirects=True, timeout=timeout)
        except httpx.HTTPError as e:
            if tries:
                raise Offline(type(e).__name__) from e
            continue
        if r.status_code == 404:
            return None
        if r.status_code < 400:
            return r
        if r.status_code not in (429, 500, 502, 503, 504) or tries == 2:
            raise Offline(f"answered {r.status_code}")
    raise Offline("no answer")


def _clean(t) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(str(t or "")))).strip()


def _paper(title, authors, year, venue="", doi="", url="", about="", cited=None, kind="", pulled=False, extra="") -> dict:
    title = _clean(title).rstrip(".")
    if m := re.match(r"(\W*(retracted|withdrawn)( article)?\W+)", title, re.I):        # journals put it in front of the title
        title, pulled = title[m.end():], True
    return {"title": title, "authors": [a for a in map(_clean, authors) if a], "year": int(year) if str(year or "").isdigit() else None, "venue": _clean(venue),
            "doi": (doi or "").lower().replace("https://doi.org/", ""), "url": url, "about": _clean(about), "cited": cited, "kind": kind, "pulled": pulled, "extra": extra}


# ── the services ──
def _from_crossref(m: dict) -> dict:
    date = next((d for k in ("published-print", "published", "published-online", "issued", "created") if (d := (m.get(k) or {}).get("date-parts", [[None]])[0]) and d[0]), [None])
    names = [" ".join(filter(None, (a.get("given"), a.get("family")))) or a.get("name", "") for a in m.get("author") or m.get("editor") or []]
    title = (m.get("title") or [""])[0]
    where = ", ".join(filter(None, [m.get("volume") and m["volume"] + (f"({m['issue']})" if m.get("issue") else ""), m.get("page") or m.get("article-number")]))
    return _paper(title, names, date[0], (m.get("container-title") or [m.get("publisher") or ""])[0], m.get("DOI", ""), about=m.get("abstract", ""), cited=m.get("is-referenced-by-count"),
                  kind=m.get("type", "").replace("posted-content", "preprint"), pulled=title.upper().startswith("RETRACTED") or any(u.get("type") == "retraction" for u in m.get("updated-by") or []), extra=where)


def crossref(q: str, n: int, since: int = 0) -> list[dict]:
    p = {"query.bibliographic": q[:400], "rows": n, "select": "DOI,title,author,issued,published,published-print,container-title,publisher,type,is-referenced-by-count,volume,issue,page,abstract"}
    if since:
        p["filter"] = f"from-pub-date:{since}"
    r = _get("https://api.crossref.org/works", p, 20)
    return [_from_crossref(m) for m in r.json()["message"]["items"] if m.get("title")] if r else []


def _from_openalex(m: dict) -> dict:
    w = sorted((i, w) for w, places in (m.get("abstract_inverted_index") or {}).items() for i in places)
    first = m.get("primary_location") or {}
    return _paper(m.get("display_name"), [a["author"].get("display_name", "") for a in m.get("authorships") or []], m.get("publication_year"), (first.get("source") or {}).get("display_name", ""),
                  m.get("doi") or "", first.get("landing_page_url") or "", " ".join(t for _, t in w[:60]), m.get("cited_by_count"), m.get("type", ""), bool(m.get("is_retracted")))


def openalex(q: str, n: int, since: int = 0) -> list[dict]:
    p = {"search": q[:400], "per-page": n}
    if since:
        p["filter"] = f"from_publication_date:{since}-01-01"
    r = _get("https://api.openalex.org/works", p)
    return [p for m in (r.json().get("results") or []) if (p := _from_openalex(m))["title"]] if r else []


def arxiv(q: str = "", n: int = 5, since: int = 0, ids: str = "") -> list[dict]:
    words = [w for w in re.findall(r"[\w-]+", q) if len(w) > 2 and w.lower() not in SMALL][:8]
    p = {"id_list": ids} if ids else {"search_query": " AND ".join(f"all:{w}" for w in words), "max_results": n, "sortBy": "relevance"}
    r = _get("https://export.arxiv.org/api/query", p, 20)
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    out = []
    try:
        feed = ET.fromstring(r.content) if r else []
    except ET.ParseError as e:
        raise Offline("unreadable answer") from e
    for e in feed.findall("a:entry", ns) if len(feed) else []:
        at = lambda k, e=e: e.findtext(k, "", ns)
        if at("a:title") in ("", "Error") or not e.findall("a:author", ns):
            continue
        code = at("a:id").rsplit("/abs/", 1)[-1]
        year = at("a:published")[:4]
        if since and int(year or 0) < since:
            continue
        out.append(_paper(at("a:title"), [x.findtext("a:name", "", ns) for x in e.findall("a:author", ns)], year, "arXiv:" + code, at("x:doi") or "10.48550/arxiv." + re.sub(r"v\d+$", "", code),
                          at("a:id"), at("a:summary"), None, "preprint"))
    return out


def pubmed(q: str, n: int, since: int = 0) -> list[dict]:
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    r = _get(base + "esearch.fcgi", {"db": "pubmed", "retmode": "json", "retmax": n, "sort": "relevance", "term": q[:300] + (f" AND {since}:3000[dp]" if since else "")})
    ids = r.json().get("esearchresult", {}).get("idlist", []) if r else []
    if not ids:
        return []
    r = _get(base + "esummary.fcgi", {"db": "pubmed", "retmode": "json", "id": ",".join(ids)})
    got = r.json().get("result", {}) if r else {}
    return [_paper(m.get("title"), [a["name"] for a in m.get("authors") or []], (m.get("pubdate") or "")[:4], m.get("source"), next((a["value"] for a in m.get("articleids") or [] if a["idtype"] == "doi"), ""),
                   f"https://pubmed.ncbi.nlm.nih.gov/{i}/", kind="article", pulled="Retracted Publication" in (m.get("pubtype") or []), extra=f"PMID {i}") for i in ids if (m := got.get(i)) and m.get("title")]


SERVICES = {"crossref": crossref, "openalex": openalex, "arxiv": arxiv, "pubmed": pubmed}


# ── search ──
def words(t: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", _fold(t)) if len(w) > 2 and w not in SMALL]


def _fold(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", t or "") if not unicodedata.combining(c)).lower().replace("\u2010", "-").replace("\u2011", "-")


def search(query: str, n: int = 8, since: int = 0, where: str = "") -> tuple[list[dict], list[str]]:
    """The papers all services together put highest, and which services didn't answer."""
    use = {k: f for k, f in SERVICES.items() if not where or k == where.lower()} or SERVICES
    down, found = [], {}
    asked = set(words(query))
    with ThreadPoolExecutor(4) as pool:
        jobs = {k: pool.submit(f, query, 12, since) for k, f in use.items()}
        for k, j in jobs.items():
            try:
                got = j.result()
            except (Offline, ValueError, KeyError, TypeError, AttributeError) as e:
                down.append(f"{k} ({e})")
                continue
            for i, p in enumerate(got):
                key = " ".join(words(p["title"]))[:90]
                old = found.setdefault(key, {**p, "score": 0.0})
                old["score"] += 1 / (i + 4)
                for f in ("doi", "about", "venue", "year", "authors", "extra", "url"):
                    old[f] = old[f] or p[f]
                if p["kind"] != "preprint" and old["kind"] == "preprint" and p["venue"]:       # the published version beats the preprint
                    old.update(kind=p["kind"], venue=p["venue"], doi=p["doi"] or old["doi"], year=p["year"] or old["year"], extra=p["extra"])
                old["cited"] = max(old["cited"] or 0, p["cited"] or 0) or old["cited"]
                old["pulled"] |= p["pulled"]
    for p in found.values():
        have = asked & set(words(p["title"] + " " + p["about"]))
        p["score"] *= 0.3 + len(have) / max(1, len(asked))
        p["score"] *= 0.4 if p["kind"] in ("component", "dataset", "peer-review", "grant") else 1
    best = sorted(found.values(), key=lambda p: -p["score"])
    return best[:n], down


def by(p: dict) -> str:
    a = p["authors"]
    return (", ".join(a[:3]) + (f" and {len(a) - 3} more" if len(a) > 3 else "")) if a else "no author given"


def link(p: dict) -> str:
    return "https://doi.org/" + p["doi"] if p["doi"] else p["url"]


def listed(papers: list[dict]) -> str:
    out = []
    for i, p in enumerate(papers, 1):
        about = p["about"][:220].rsplit(" ", 1)[0] + "..." if len(p["about"]) > 220 else p["about"]
        out.append(f"{i}. {p['title']}" + ("  ** RETRACTED: don't rely on it **" if p["pulled"] else "") + f"\n   {by(p)} ({p['year'] or 'no year'}). {p['venue'] or 'no journal given'}" +
                   (" [preprint, not peer-reviewed]" if p["kind"] == "preprint" else "") + (f"; cited {p['cited']} times" if p["cited"] else "") + f"\n   {link(p)}" + (f"\n   About: {about}" if about else ""))
    return "\n".join(out)


def styled(p: dict) -> str:
    """One reference written out properly."""
    def name(a):
        if "," in a or re.search(r"\s[A-Z]{1,3}$", a):
            return a
        parts = a.split()
        return parts[-1] + ", " + " ".join(x[0] + "." for x in parts[:-1]) if len(parts) > 1 else a
    a = [name(x) for x in p["authors"]]
    who = ", ".join(a[:6]) + (", et al." if len(a) > 6 else "")
    return f"{who} ({p['year'] or 'n.d.'}). {p['title']}. {', '.join(filter(None, [p['venue'], p['extra']])) or 'No journal given'}. {link(p)}".replace("..", ".")


# ── does this reference exist? ──
def by_doi(doi: str) -> dict | None:
    """The paper with this DOI; None = there is no such DOI."""
    doi = doi.rstrip(".)]}'\"").lower()
    if m := ARXIV.search(doi):
        got = arxiv(ids=m.group(1))
        return got[0] if got else None
    try:
        r = _get("https://api.crossref.org/works/" + quote(doi, safe="/"))
        if r is not None:
            return _from_crossref(r.json()["message"])
    except Offline:
        r = _get("https://api.openalex.org/works/doi:" + quote(doi, safe="/"))
        if r is None:
            raise
        return _from_openalex(r.json())
    r = _get("https://api.datacite.org/dois/" + quote(doi, safe="/"))
    if r is not None:
        m = r.json()["data"]["attributes"]
        return _paper((m.get("titles") or [{}])[0].get("title"), [c.get("name", "") for c in m.get("creators") or []], m.get("publicationYear"), m.get("publisher") if isinstance(m.get("publisher"), str) else "", doi)
    r = _get("https://doi.org/api/handles/" + quote(doi, safe="/"))
    return _paper("", [], None, "registered, but its details aren't public", doi) if r is not None and r.json().get("responseCode") == 1 else None


def claimed(ref: str) -> str:
    """The title inside a reference, as well as it can be found."""
    t = re.sub(r"^\s*(\[\d+\]|\d+[.)])\s*", "", ref)
    t = re.sub(r"https?://\S+", " ", DOI.sub(" ", t))
    t = re.sub(r"\b(doi|arxiv)\s*:?\s*[\w./]*", " ", t, flags=re.I)
    if m := re.search(r"[\"\u201c\u2018*]([^\"\u201d*]{12,})[\"\u201d\u2019*]", t):
        return m.group(1).strip(" .,")
    if m := re.search(r"\(?\b(1[89]|20)\d\d[a-z]?\)?[.,:]?\s+(.{12,})", t):
        return re.split(r"[.?!]\s+(?=[A-Z*_])|\s+In:\s", m.group(2))[0].strip(" .,*_")
    parts = [p.strip() for p in re.split(r"[.?!]\s+", t) if len(words(p)) >= 3]
    return max(parts, key=lambda p: len(words(p)), default=t.strip())


def alike(a: str, b: str) -> float:
    x, y = words(a), words(b)
    if not x or not y:
        return 0.0
    return max(difflib.SequenceMatcher(None, x, y).ratio(), difflib.SequenceMatcher(None, " ".join(x), " ".join(y)).ratio() if len(x) > 2 else 0)


def differs(ref: str, p: dict) -> list[str]:
    """What a reference says that the real paper doesn't."""
    out, low = [], _fold(ref)
    if p["authors"]:
        family = [_family(a) for a in p["authors"]]
        first = re.search(r"[a-z\u00c0-\uffff'-]{3,}", _fold(re.sub(r"^\s*(\[\d+\]|\d+[.)])\s*", "", ref)))
        if not any(f and re.search(rf"\b{re.escape(f)}\b", low) for f in family):
            out.append(f"the authors are {by(p)}")
        elif first and len(family) > 1 and first.group(0) in family[1:] and first.group(0) != family[0]:
            out.append(f"the first author is {p['authors'][0]}")
    years = [int(y) for y in re.findall(r"(?<![\d./:-])(1[6-9]\d\d|20\d\d)(?![\d/-])", re.sub(r"https?://\S+", " ", DOI.sub(" ", ref)))]
    if p["year"] and years and min(abs(y - p["year"]) for y in years) > 1:
        out.append(f"the year is {p['year']}")
    return out


def _family(a: str) -> str:
    a = _fold(a)
    if "," in a:
        return a.split(",")[0].strip()
    parts = a.split()
    return (parts[0] if len(parts) > 1 and re.fullmatch(r"[a-z]{1,3}", parts[-1]) and len(parts[0]) > 2 and len(parts) == 2 else parts[-1]) if parts else ""


def check_one(ref: str) -> tuple[str, str]:
    """("ok" | "wrong" | "missing" | "unknown", what was found) for one reference."""
    title = claimed(ref)
    try:
        doi, paper = DOI.search(ref), None
        arx = ARXIV.search(ref)
        if doi or arx:
            code = doi.group(0) if doi else "10.48550/arxiv." + arx.group(1)
            paper = by_doi(code)
            if paper is not None and not paper["title"]:
                return "unknown", f"the DOI {code} is registered, but its title can't be read here: open {link(paper)}"
            only_id = len(words(re.sub(r"https?://\S+|\b(doi|arxiv|see)\b", " ", DOI.sub(" ", ARXIV.sub(" ", ref)), flags=re.I))) < 2
            if paper is not None and (only_id or alike(title, paper["title"]) >= 0.75):
                bad = [] if only_id else differs(ref, paper)
                return ("wrong", f"the paper exists, but {'; '.join(bad)}. Correct: {styled(paper)}") if bad else _fine(paper)
            told = f"the {'DOI' if doi else 'arXiv number'} {code} doesn't exist" if paper is None else f"{code} belongs to another paper: {styled(paper)}"
            if only_id:
                return "missing", told
        else:
            told = ""
        got = _nearest(ref, title)
        if got and got[0] >= 0.85:
            p, bad = got[1], differs(ref, got[1])
            if len(words(p["title"])) < 4 and bad:
                return "missing", (told + "; " if told else "") + "no paper with this title by these authors was found"
            if told or bad:
                return "wrong", "; ".join([*([told] if told else []), *bad]) + f". Correct: {styled(p)}"
            return _fine(p)
        near = f". Nearest real one: {styled(got[1])}" if got and got[0] > 0.5 else ""
        return "missing", (told + ", and " if told else "") + "no such paper was found in Crossref, OpenAlex or arXiv" + near
    except (Offline, ValueError, KeyError, TypeError, AttributeError) as e:
        return "unknown", f"couldn't be checked (the service didn't answer: {str(e)[:80]})"


def _fine(p: dict) -> tuple[str, str]:
    return ("wrong", f"RETRACTED, don't rely on it: {styled(p)}") if p["pulled"] else ("ok", styled(p))


def _nearest(ref: str, title: str):
    best, errors = None, 0
    asks = [lambda: crossref(re.sub(r"https?://\S+", " ", DOI.sub(" ", ref))[:350], 6), lambda: openalex(title, 5), lambda: arxiv(title, 5)]
    for ask in asks:
        try:
            for p in ask():
                s = alike(title, p["title"])
                s2 = s - 0.06 * len(differs(ref, p)) - (0.03 if p["kind"] in ("component", "peer-review", "dataset") else 0)
                if best is None or s2 > best[2] + 1e-9:
                    best = (s, p, s2)
        except (Offline, ValueError, KeyError, TypeError, AttributeError):
            errors += 1
        if best and best[0] >= 0.95 and not differs(ref, best[1]):
            break
    if errors == len(asks) or errors and (best is None or best[0] < 0.85) and errors > 1:
        raise Offline("too few services answered to say it doesn't exist")
    return best


def split_references(text: str) -> list[str]:
    """One item per reference: numbered, one per line, or parted by empty lines; or every DOI in a text."""
    text = (text or "").replace("\\n", "\n").strip()
    if m := re.search(r"(?im)^\W*(references|bibliography|sources|works cited)\W*$", text):
        text = text[m.end():]
    items = [re.sub(r"\s+", " ", t).strip(" -*\u2022") for t in (re.split(r"\n\s*\n", text) if re.search(r"\n\s*\n", text) and not re.search(r"(?m)^\s*(\[\d+\]|\d+[.)]|[-*])\s", text) else text.split("\n"))]
    return [t for t in items if len(words(t)) >= 2 or DOI.search(t) or ARXIV.search(t)]


def check(text: str, most: int = 25) -> str:
    refs = split_references(text)
    if not refs:
        return "Error: give the references, one on each line (authors, year, title, journal, DOI if there is one)."
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(check_one, refs[:most]))
    mark = {"ok": "REAL", "wrong": "WRONG DETAILS", "missing": "NOT FOUND", "unknown": "NOT CHECKED"}
    out = [f"{i}. {mark[s]}: {t}" + (f"\n   (you gave: {r[:160]})" if s != "ok" else "") for i, (r, (s, t)) in enumerate(zip(refs, got, strict=False), 1)]
    count = {k: sum(s == k for s, _ in got) for k in mark}
    head = f"{len(got)} reference(s) checked: " + ", ".join(f"{n} {mark[k].lower()}" for k, n in count.items() if n)
    if count["missing"]:
        out.append("Don't cite what was NOT FOUND: leave it out or replace it with a paper from `papers` search. (Books, reports, standards and web pages may be real without being listed here.)")
    if count["ok"]:
        out.append("REAL means the paper exists, not that it says what it is cited for: read it (read_webpage) before you rely on it.")
    if len(refs) > most:
        out.append(f"Only the first {most} of {len(refs)} were checked: send the rest in another call.")
    return head + "\n" + "\n".join(out)
