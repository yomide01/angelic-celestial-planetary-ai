"""GitHub without a key: finding skills, the facts about a repository, and fetching one exact commit into quarantine.

Only the search words leave the laptop. GitHub allows 10 searches a minute and 60 look-ups an hour per internet address, and a phone
hotspot shares its address with strangers: everything is kept, and when the allowance is gone what doesn't need it goes on working.
"""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import math
import re
import shutil
import stat
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import DefaultCookiePolicy
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

import requests
import yaml

from .. import config

HOSTS = {"api": "https://api.github.com", "raw": "https://raw.githubusercontent.com", "zip": "https://codeload.github.com", "git": "https://github.com"}
AGENT = {"User-Agent": "skill-finder", "Accept": "application/vnd.github+json"}
MAX_ZIP, MAX_OPEN, MAX_FILES, MAX_ONE = 40_000_000, 120_000_000, 3000, 30_000_000
FOLDER_FILES, FOLDER_BYTES = 80, 12_000_000            # a skill's own folder, fetched file by file out of a big repository
COLLECTIONS = ["anthropics/skills", "openai/skills", "vercel-labs/agent-skills"]
OWNERS = {"anthropics", "openai", "microsoft", "google", "vercel", "vercel-labs", "facebook", "facebookresearch", "github", "huggingface", "python",
          "pallets", "nodejs", "ollama", "langchain-ai", "ytdl-org", "yt-dlp", "ffmpeg", "blender", "mozilla", "apache", "aws", "cloudflare", "stripe"}
FAMOUS = {"requests": "psf", "flask": "pallets", "django": "django", "fastapi": "fastapi", "yt-dlp": "yt-dlp", "youtube-dl": "ytdl-org", "whisper": "openai",
          "ollama": "ollama", "langchain": "langchain-ai", "transformers": "huggingface", "playwright": "microsoft", "markitdown": "microsoft",
          "stable-diffusion-webui": "AUTOMATIC1111", "auto-gpt": "Significant-Gravitas", "superpowers": "obra", "pandas": "pandas-dev", "numpy": "numpy",
          "ripgrep": "BurntSushi", "tesseract": "tesseract-ocr", "pandoc": "jgm", "puppeteer": "puppeteer", "claude-code": "anthropics", "codex": "openai"}
_lock = threading.Lock()
_until: dict[str, float] = {}         # which allowance is used up, and until when
_cache: dict | None = None
_line = requests.Session()            # one open line for many small questions
_line.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))


class Unavailable(Exception):
    """GitHub can't be asked right now; the text says why and when again."""


class Refused(Exception):
    """What came is not something to unpack."""


# ── asking, and remembering ──
def _file() -> Path:
    return config.DATA / "github_cache.json"


def _remembered(key: str, age: float):
    global _cache
    with _lock:
        if _cache is None:
            try:
                _cache = json.loads(_file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _cache = {}
        got = _cache.get(key)
        return got[1] if got and time.time() - got[0] < age else None


def _remember(key: str, value):
    with _lock:
        _cache[key] = [time.time(), value]
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:-300]:
            del _cache[k]
        tmp = _file().with_suffix(".new")
        try:
            tmp.write_text(json.dumps(_cache), encoding="utf-8")
            tmp.replace(_file())
        except OSError:
            pass                       # not kept: only slower next time


def _get(url: str, **kw):
    from ..core import runtime
    runtime.check()
    try:
        # auth: a do-nothing one, so no sign-in stored on the laptop is ever sent along
        r = _line.get(url, headers={**AGENT, **kw.pop("headers", {})}, timeout=kw.pop("timeout", (10, 30)), auth=lambda q: q, **kw)
    except requests.RequestException as e:
        raise Unavailable(f"GitHub can't be reached ({type(e).__name__})") from None
    allowed = {urlsplit(h).hostname for h in HOSTS.values()}
    if urlsplit(r.url).hostname not in allowed:
        r.close()
        raise Unavailable("GitHub sent me on to another site, which I didn't follow")
    return r


def allowance(kind: str = "core") -> bool:
    return time.time() >= _until.get(kind, 0)


def ask(path: str, age: float, keep=lambda j, r: j, kind: str = "core"):
    """One question to GitHub's public API. `keep` picks what is worth remembering. None = there is no such thing."""
    got = _remembered(path, age)
    if got is not None:
        return got or None
    if not allowance(kind):
        raise Unavailable("GitHub's free allowance is used up until " + time.strftime("%H:%M", time.localtime(_until[kind] + 59)))
    r = _get(HOSTS["api"] + path)
    if r.headers.get("x-ratelimit-remaining") == "0" or r.status_code == 429:
        try:
            _until[kind] = min(float(r.headers.get("x-ratelimit-reset") or 0) or time.time() + float(r.headers.get("retry-after") or 60), time.time() + 3700)
        except ValueError:
            _until[kind] = time.time() + 60
    if r.status_code in (403, 429):
        _until.setdefault(kind, time.time() + 60)
        raise Unavailable("GitHub's free allowance is used up" + (" until " + time.strftime("%H:%M", time.localtime(_until[kind] + 59)) if not allowance(kind) else ""))
    if r.status_code in (404, 409, 422, 451):
        _remember(path, {})
        return None
    if r.status_code != 200:
        raise Unavailable(f"GitHub answered with an error ({r.status_code})")
    try:
        got = keep(r.json(), r)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Unavailable(f"GitHub's answer couldn't be read ({type(e).__name__})") from None
    _remember(path, got)
    return got


# ── naming a repository ──
def parse(source: str) -> tuple[str, str, str]:
    """(owner/repo, folder inside it, branch or commit) from a link or "owner/repo/folder"."""
    s = unquote(str(source or "").strip().strip("<>\"'"))
    m = re.match(r"(?:https?://|git@)?(?:www\.)?([\w.-]+\.[a-z]{2,})[:/](.*)", s, re.I)
    if m:
        if m.group(1).lower() not in ("github.com", "raw.githubusercontent.com"):
            raise ValueError(f"that is a link to {m.group(1)}, not to GitHub")
        s = m.group(2)
        if m.group(1).lower().startswith("raw"):
            p = s.split("/")
            s = "/".join([*p[:2], "blob", *p[2:]])
    s = re.split(r"[?#]", s)[0].strip("/")
    p = [x for x in s.split("/") if x]
    if len(p) < 2 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", p[0]) or not re.fullmatch(r"[\w.-]{1,100}", p[1]) or set(p[1]) == {"."}:
        raise ValueError("name it as owner/repository, or give its GitHub link")
    repo, ref, inside = f"{p[0]}/{re.sub(r'[.]git$', '', p[1])}", "", p[2:]
    if inside and inside[0] in ("tree", "blob") and len(inside) > 1:
        ref, inside = inside[1], inside[2:]
    if inside and inside[-1].lower() == "skill.md":
        inside = inside[:-1]
    if any(x in (".", "..") or "\\" in x or ":" in x for x in inside):
        raise ValueError("that folder name isn't possible")
    return repo, "/".join(inside), ref


def clean(query: str, private: tuple = ()) -> str:
    """The search words and nothing else: no addresses, paths, numbers or names of the user's."""
    from ..core.redact import redact
    s = re.sub(r"\S*[@\\]\S*|\bhttps?://\S+|\[[^\]]*\]|\b\w*\d{4,}\w*\b", " ", redact(query or ""))
    skip = {"a", "an", "the", "for", "to", "of", "my", "me", "i", "and", "or", "with", "that", "can", "skill", "skills", "github", "from", "please", "find",
            "install", "get", "some", "good", "best", "angelic", "in", "on", "is", "it", "you", "use", "using", *(w for p in private for w in re.findall(r"\w{2,}", (p or "").lower()))}
    words = [w for w in re.findall(r"[^\W_][\w+#.-]*", s) if w.lower() not in skip and len(w) > 1]
    return " ".join(dict.fromkeys(words[:6]))


# ── the facts ──
def _repo(j, _=None) -> dict:
    return {"name": j["full_name"], "about": (j.get("description") or "")[:300], "stars": j["stargazers_count"], "forks": j["forks_count"],
            "issues": j["open_issues_count"], "watchers": j.get("subscribers_count"), "size": j.get("size") or 0, "created": j["created_at"], "pushed": j["pushed_at"],
            "licence": (j.get("license") or {}).get("spdx_id") or "", "archived": bool(j.get("archived")), "fork": bool(j.get("fork")),
            "branch": j.get("default_branch") or "main", "language": j.get("language") or "", "owner_type": (j.get("owner") or {}).get("type") or ""}


def _count(j, r) -> dict:
    """How many there are, from the number of the last page (one per page)."""
    m = re.search(r"[?&]page=(\d+)>; rel=\"last\"", r.headers.get("link") or "")
    first = j[0] if isinstance(j, list) and j else {}
    return {"n": int(m.group(1)) if m else len(j), "last": first.get("published_at") or ""}


def facts(repo: str, deep: bool = True) -> dict | None:
    """What GitHub says about a repository; what couldn't be asked is simply missing. None = it doesn't exist."""
    f = ask(f"/repos/{repo}", 6 * 3600, _repo)
    if f is None:
        return None
    f = dict(f)
    if not deep:
        return f

    def safe(fn):
        try:
            return fn()
        except Unavailable:
            return None
    asks = [lambda: ask(f"/users/{repo.split('/')[0]}", 7 * 86400, lambda j, r: {"since": j["created_at"], "repos": j["public_repos"], "followers": j["followers"]}),
            lambda: ask(f"/repos/{repo}/contributors?per_page=1&anon=1", 86400, _count), lambda: ask(f"/repos/{repo}/releases?per_page=1", 86400, _count)]
    with ThreadPoolExecutor(3) as pool:
        f["owner"], f["people"], f["releases"] = pool.map(safe, asks)
    return f


def days(iso: str) -> int | None:
    try:
        return max(0, (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))).days)
    except (ValueError, AttributeError, TypeError):
        return None


def ago(iso: str) -> str:
    d = days(iso)
    return "unknown" if d is None else "today" if d < 1 else f"{d} day{'s' * (d > 1)}" if d < 14 else f"{d // 7} weeks" if d < 60 else \
        f"{d // 30} months" if d < 730 else f"{d // 365} years"


def star_doubts(f: dict) -> list[str]:
    """Signs that stars were bought: many of them without the forks, watchers, questions and age that come with real use."""
    s, why = f["stars"], []
    if s < 150:
        return []
    if f["forks"] < s * 0.015:
        why.append(f"only {f['forks']} forks")
    if f.get("watchers") is not None and f["watchers"] < s * 0.002:
        why.append(f"only {f['watchers']} watching")
    if f["issues"] == 0:
        why.append("no open questions")
    age = days(f["created"])
    if age is not None and (age < 21 or s / (age + 1) > 60 and s < 5000):
        why.append(f"{age} days old")
    if f.get("people") and f["people"]["n"] <= 1:
        why.append("one contributor")
    o = f.get("owner")
    if o and (days(o["since"]) or 999) < 90:
        why.append("a new account behind it")
    return why if len(why) >= 3 else []


def imitates(repo: str, stars: int, fork: bool = False) -> tuple[str, str]:
    """(level, reason) when the name borrows from a famous project or owner."""
    from .skill_scan import BAD, CAREFUL, near
    owner, name = repo.split("/")
    fake = near(owner, OWNERS)
    if fake:
        return BAD, f"the owner '{owner}' is named almost like the well-known '{fake}'"
    real = {k: v for k, v in FAMOUS.items()}
    same = real.get(name.lower())
    if same and same.lower() != owner.lower() and not fork:
        return CAREFUL, f"it has the name of the well-known {same}/{name}, but it isn't that project"
    fake = near(name, set(real))
    if fake and stars < 20000:
        return BAD if stars < 100 else CAREFUL, f"its name is almost that of the well-known {real[fake]}/{fake}"
    return "", ""


def reputation(repo: str, f: dict | None) -> list[tuple[str, str]]:
    """(level, reason) about the project itself. Many stars never take anything away from a finding in the code."""
    from .skill_scan import CAREFUL, NOTE
    if f is None:
        return [(CAREFUL, "GitHub's facts about it (stars, age, owner) couldn't be asked right now")]
    out = []
    level, why = imitates(repo, f["stars"], f["fork"])
    if level:
        out.append((level, why))
    doubts = star_doubts(f)
    if doubts:
        out.append((CAREFUL, f"its {f['stars']:,} stars look bought: " + ", ".join(doubts)))
    if f["stars"] < 10:
        out.append((CAREFUL, f"hardly anybody uses it ({f['stars']} stars)"))
    age, quiet = days(f["created"]), days(f["pushed"])
    if age is not None and age < 30:
        out.append((CAREFUL, f"it is only {age} days old"))
    if f["archived"]:
        out.append((CAREFUL, "its owner has closed it (archived): nothing gets fixed any more"))
    elif quiet is not None and quiet > 540:
        out.append((CAREFUL, f"abandoned: nothing has changed for {ago(f['pushed'])}"))
    if f["fork"]:
        out.append((NOTE, "it is a copy (fork) of another project"))
    o = f.get("owner")
    if o and (days(o["since"]) or 999) < 60:
        out.append((CAREFUL, f"its owner's account is only {days(o['since'])} days old"))
    return out


def in_short(f: dict | None) -> str:
    if not f:
        return "GitHub's facts about it aren't available right now"
    bits = [f"{f['stars']:,} stars", f"{f['forks']:,} forks", f"{f['issues']:,} open issues", f"{ago(f['created'])} old", f"last change {ago(f['pushed'])}" +
            ("" if ago(f["pushed"]) in ("today", "unknown") else " ago")]
    if f.get("people"):
        bits.append(f"{f['people']['n']} contributor{'s' * (f['people']['n'] != 1)}")
    if f.get("releases"):
        bits.append(f"{f['releases']['n']} releases" if f["releases"]["n"] else "no releases")
    if f.get("owner"):
        bits.append(f"owner: {f['owner']['followers']:,} followers, {f['owner']['repos']} projects, here for {ago(f['owner']['since'])}")
    return ", ".join(bits)


# ── finding ──
def tree(repo: str, ref: str) -> dict | None:
    """{"files": [[path, size, sha, mode]...], "cut": bool} of a commit."""
    return ask(f"/repos/{repo}/git/trees/{quote(ref, safe='')}?recursive=1", 86400 * (30 if re.fullmatch(r"[0-9a-f]{40}", ref) else 1), lambda j, r: {
        "files": [[x["path"], x.get("size") or 0, x["sha"], x.get("mode") or ""] for x in j["tree"] if x["type"] != "tree"][:6000], "cut": bool(j.get("truncated"))})


def front(text: str) -> tuple[dict, str]:
    """(the settings at the top of a SKILL.md, the rest)."""
    m = re.match(r"\ufeff?\s*---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)(.*)", text, re.S)
    if not m:
        return {}, text
    head = m.group(1)[:8000]
    try:
        got = yaml.safe_load(head)
    except yaml.YAMLError:           # a colon in the description: common, and harmless
        got = {k: v.strip().strip("\"'") for k, v in re.findall(r"^([\w-]+):[ \t]*(.+)$", head, re.M)}
    return (got if isinstance(got, dict) else {}), m.group(2)


def _about(repo: str, path: str, sha: str) -> str:
    """The description at the top of one SKILL.md (only the first bytes of it are fetched)."""
    key = f"about:{sha}"
    got = _remembered(key, 365 * 86400)
    if got is None:
        r = _get(f"{HOSTS['raw']}/{repo}/HEAD/{quote(path)}", headers={"Range": "bytes=0-2500"})
        if r.status_code not in (200, 206):
            return ""
        head = r.content[:2500].decode("utf-8", "ignore")
        got = str(front(head)[0].get("description") or front(head + "\n---\n")[0].get("description") or "")[:500]
        _remember(key, got)
    return got


VAGUE = set("convert converting create creating make making adding file files document documents write writing read reading tool tools work working automatic "
            "automatically help into across between up new nice simple easy data text".split())


def _hits(words: list[str], name: str, about: str) -> float:
    n, a = re.sub(r"[-_/.]", " ", name.lower()), about.lower()
    return sum(3 if re.search(rf"\b{re.escape(w[:max(4, len(w) - 2)])}", n) else 1.5 if re.search(rf"\b{re.escape(w[:max(4, len(w) - 2)])}", a) else 0 for w in words)


def find(query: str) -> tuple[list[dict], str]:
    """(the skills that fit best, a note about what couldn't be asked)."""
    words, found, notes = query.lower().split(), [], []

    def collection(repo):
        try:
            t = tree(repo, "HEAD")
            skills = [f for f in (t or {}).get("files", []) if f[0].lower().endswith("skill.md") and "template" not in f[0].lower()][:60]
            with ThreadPoolExecutor(6) as pool:
                texts = list(pool.map(lambda f: _about(repo, f[0], f[2]), skills))
            good = [(s, f, a) for f, a in zip(skills, texts, strict=True) if (s := _hits(words, f[0].rsplit("/", 1)[0].rsplit("/", 1)[-1], a)) >= min(3, 1.5 * len(words))]
            if not good:
                return
            f = facts(repo, deep=False)
            for s, file, about in sorted(good, key=lambda g: -g[0])[:3]:
                found.append({**f, "source": f"{repo}/{file[0].rsplit('/', 1)[0]}", "about": about, "fit": s + 2, "kind": "guide"})
        except Unavailable as e:
            notes.append(str(e))
    for repo in COLLECTIONS:
        collection(repo)

    def search(q):
        try:
            got = ask(f"/search/repositories?q={quote(q)}&per_page=15", 12 * 3600, lambda j, r: [_repo(x) for x in j["items"]], kind="search") or []
        except Unavailable as e:
            notes.append(str(e))
            return
        for f in got:
            if f["name"] in COLLECTIONS or any(f["name"] == x["name"] for x in found):
                continue
            s = _hits(words, f["name"].split("/")[1], f["about"])
            if s:
                found.append({**f, "source": f["name"], "fit": s, "kind": "project"})
    # GitHub only shows what has every word, so the words that say little are left out, and if need be all but two
    telling = [w for w in words if w not in VAGUE][:4] or words[:3]
    search(f"{' '.join(telling)} topic:agent-skills")
    if len(telling) > 2 and sum(x["kind"] == "project" for x in found) < 3:
        search(f"{' '.join(telling[:2])} topic:agent-skills")
    if sum(x["kind"] == "project" for x in found) < 4:
        search(f"{query} cli in:name,description language:python")

    def worth(f):
        quiet = days(f["pushed"]) or 0
        return (f["fit"] * 2 + math.log10(f["stars"] + 1) * 1.5 - (2 if quiet > 540 else 0) - (3 if f["archived"] else 0) - (1 if not f["licence"] and f["kind"] == "project" else 0)
                - (4 if star_doubts(f) else 0) - (6 if imitates(f["name"], f["stars"], f["fork"])[0] else 0))
    found.sort(key=worth, reverse=True)
    return found[:6], notes[0] if notes else ""


# ── one exact commit ──
def commit(repo: str, ref: str, branch: str = "") -> tuple[str, str, str]:
    """(full hash, its date, a doubt). Without GitHub's API the hash comes from git's own listing of the branches."""
    fixed = bool(re.fullmatch(r"[0-9a-f]{40}", ref or ""))
    want = ref or branch or "HEAD"
    try:
        got = ask(f"/repos/{repo}/commits/{quote(want, safe='')}", 600, lambda j, r: {"sha": j["sha"], "date": j["commit"]["committer"]["date"]})
        if got is None:
            raise ValueError(f"{repo} has no branch or commit called {want}")
        sha, date = got["sha"], got["date"]
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("GitHub gave no proper commit")
        if fixed:                      # GitHub also serves commits of other people's copies under the original's name
            c = ask(f"/repos/{repo}/compare/{quote(branch or 'HEAD', safe='')}...{sha}", 86400, lambda j, r: {"status": j["status"]})
            if not c or c["status"] not in ("behind", "identical"):
                return sha, date, "that commit isn't part of the project's own main branch"
        return sha, date, ""
    except Unavailable:
        if fixed:
            return ref, "", "I couldn't check that this commit belongs to the project"
        r = _get(f"{HOSTS['git']}/{repo}/info/refs?service=git-upload-pack", headers={"Accept": "*/*"})
        if r.status_code != 200:
            raise Unavailable(f"{repo} can't be opened on GitHub ({r.status_code})") from None
        names = dict((n, s) for s, n in re.findall(r"([0-9a-f]{40}) (HEAD|refs/(?:heads|tags)/[^\x00\n]+)", r.text))
        sha = names.get("HEAD" if want == "HEAD" else f"refs/heads/{want}") or names.get(f"refs/tags/{want}")
        if not sha:
            raise ValueError(f"{repo} has no branch or commit called {want}") from None
        return sha, "", ""


BAD_NAME = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)


def safe_name(name: str) -> PurePosixPath:
    """A path from an archive or listing that may be used, or Refused."""
    p = PurePosixPath(name)
    parts = name.rstrip("/").split("/")
    if (not name or name.startswith("/") or "\\" in name or ":" in name or "\x00" in name or len(name) > 240 or any(ord(c) < 32 or c in '<>"|?*' for c in name)
            or any(x in ("", ".", "..") or x != x.rstrip(". ") or BAD_NAME.match(x) for x in parts)):
        raise Refused(f"it has a file with a name that tries to get out of its folder or can't exist here: {name[:80]!r}")
    return p


def unpack(raw: bytes, to: Path, inside: str = "") -> list[str]:
    """Take a zip apart by hand: every name checked, no links, nothing bigger than it says. Returns what was left out."""
    left = []
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError, RuntimeError) as e:
        raise Refused(f"the archive is damaged ({e})") from None
    if len(infos) > MAX_FILES * 3:
        raise Refused(f"it holds {len(infos):,} files")
    total, seen, n = 0, set(), 0
    base = to.resolve()
    for i in infos:
        p = safe_name(i.filename)
        if len(p.parts) < 2 or i.is_dir():
            continue
        rel = PurePosixPath(*p.parts[1:])                 # GitHub puts everything in one folder
        if i.file_size > 1_000_000 and i.file_size > i.compress_size * 100 or i.file_size > MAX_OPEN:
            raise Refused(f"{rel} grows more than a hundredfold when unpacked (a zip bomb)")
        total += i.file_size
        if total > MAX_OPEN:
            raise Refused(f"it would take more than {MAX_OPEN // 1_000_000} MB unpacked")
        if inside:
            if not rel.is_relative_to(inside) or rel == PurePosixPath(inside):
                continue
            rel = rel.relative_to(inside)
        if stat.S_ISLNK(i.external_attr >> 16):
            left.append(f"{rel} is a link to somewhere else")
            continue
        n += 1
        if n > MAX_FILES:
            raise Refused(f"it has more than {MAX_FILES:,} files")
        if i.file_size > MAX_ONE:
            left.append(f"{rel} is too big ({i.file_size // 1_000_000} MB)")
            continue
        if str(rel).lower() in seen:
            raise Refused(f"two of its files have the same name on Windows: {rel}")
        seen.add(str(rel).lower())
        target = (base / rel).resolve()
        if base not in target.parents:
            raise Refused(f"{rel} tries to get out of its folder")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with z.open(i) as src, open(target, "xb") as dst:
                got = 0
                while chunk := src.read(65536):
                    got += len(chunk)
                    if got > i.file_size:
                        raise Refused(f"{rel} is bigger than it says (a zip bomb)")
                    dst.write(chunk)
        except (zipfile.BadZipFile, RuntimeError, EOFError, NotImplementedError, OSError) as e:
            raise Refused(f"{rel} can't be unpacked ({type(e).__name__})") from None
    return left


def _download(url: str, most: int) -> bytes:
    from ..core import runtime
    r = _get(url, stream=True, timeout=(10, 60), headers={"Accept": "*/*"})
    if r.status_code != 200:
        raise Unavailable(f"GitHub didn't hand it over ({r.status_code})")
    got, parts, end = 0, [], time.time() + 420
    with r:
        for chunk in r.iter_content(65536):
            got += len(chunk)
            if got > most:
                raise Refused(f"it is bigger than {most // 1_000_000} MB")
            if time.time() > end:
                raise Unavailable("the download took too long")
            runtime.check()
            parts.append(chunk)
    return b"".join(parts)


def quarantine(repo: str, sha: str, inside: str) -> Path:
    p = config.DATA / "quarantine" / hashlib.sha256(f"{repo.lower()}@{sha}/{inside}".encode()).hexdigest()[:20]
    if p.exists():
        shutil.rmtree(p)
    p.mkdir(parents=True)
    return p


def fetch(repo: str, sha: str, inside: str, size_kb: int = 0) -> tuple[Path, list[str]]:
    """The files of this commit (or of one folder in it) in quarantine: nothing of it is run, or loaded from there."""
    to = quarantine(repo, sha, inside)
    try:
        listed = None
        if inside:                     # one folder of a bigger project: only that, each file checked against the commit's own listing
            try:
                listed = tree(repo, sha)
            except Unavailable:
                pass
        own = [f for f in (listed or {}).get("files", []) if f[0].startswith(inside + "/")] if inside else []
        if own and not listed["cut"] and len(own) <= FOLDER_FILES and sum(f[1] for f in own) <= FOLDER_BYTES:
            left, base = [], to.resolve()
            real = [f for f in own if f[3] in ("100644", "100755", "100664")]
            left += [f"{f[0]} is a link to somewhere else" for f in own if f not in real]
            for f in real:
                safe_name(f[0])

            def one(f):
                raw = _download(f"{HOSTS['raw']}/{repo}/{sha}/{quote(f[0])}", FOLDER_BYTES)
                if hashlib.sha1(b"blob %d\x00" % len(raw) + raw).hexdigest() != f[2]:
                    raise Refused(f"{f[0]} isn't the file that belongs to this commit")
                return raw
            with ThreadPoolExecutor(5) as pool:
                for f, raw in zip(real, pool.map(one, real), strict=True):
                    target = (base / f[0][len(inside) + 1:]).resolve()
                    if base not in target.parents:
                        raise Refused(f"{f[0]} tries to get out of its folder")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw)
            return to, left
        if size_kb > 400_000:
            raise Refused(f"the whole project is about {size_kb // 1000:,} MB, too much for a skill")
        raw = _download(f"{HOSTS['zip']}/{repo}/zip/{sha}", MAX_ZIP)
        try:
            note = zipfile.ZipFile(io.BytesIO(raw)).comment.decode("ascii", "replace")
        except zipfile.BadZipFile:
            raise Refused("what GitHub sent isn't a zip") from None
        if re.fullmatch(r"[0-9a-f]{40}", note) and note != sha:       # GitHub writes the commit into the zip
            raise Refused("what GitHub sent is another commit than the one I asked for")
        return to, unpack(raw, to, inside)
    except BaseException:
        shutil.rmtree(to, ignore_errors=True)
        raise
