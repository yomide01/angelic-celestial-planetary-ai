"""`code_look`: understanding a project before touching it. A map small enough for a prompt (what it is, where it starts, what
is in which file, who uses whom, where the tests are), the exact text of a function, every place that uses a name.

Python is read with its own parser. JavaScript and TypeScript are read with a small scanner: comments, strings and regular
expressions are blanked first, so a name in a comment is never taken for a use. What was read is kept per file (by time and
size) in data/code_maps, so a second look at a big project takes a moment.
"""
from __future__ import annotations

import ast
import builtins
import difflib
import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path

from . import code_text as ct
from . import coding, tool

log = logging.getLogger("junior.code")
VERSION = 4
LANGS = {".py": "Python", ".pyw": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "React", ".ts": "TypeScript",
         ".mts": "TypeScript", ".cts": "TypeScript", ".tsx": "React + TypeScript", ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".vue": "Vue",
         ".svelte": "Svelte", ".sql": "SQL"}
WORDS = {"if", "for", "while", "switch", "catch", "function", "return", "typeof", "await", "new", "else", "do", "with", "super", "import", "require",
         "constructor", "void", "delete", "in", "of", "case", "throw", "yield", "async"}
_BUILTINS = set(dir(builtins))


def is_test(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0]
    return bool(re.fullmatch(r"(test_.+|.+_test|.+[.-](test|spec)|test(-.+)?|conftest)", stem)) or \
        bool({"tests", "test", "__tests__", "spec"} & set(rel.split("/")[:-1]))


# ── reading one file ──
def _python(text: str) -> dict:
    tree = ast.parse(text)
    defs, calls, imports = [], [], []

    def sig(f) -> str:
        a = f.args
        names = [x.arg for x in a.posonlyargs + a.args] + (["*" + a.vararg.arg] if a.vararg else []) + [x.arg for x in a.kwonlyargs] + \
            (["**" + a.kwarg.arg] if a.kwarg else [])
        return f"({', '.join(n for n in names if n not in ('self', 'cls'))})"

    def go(node, owner: str):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{owner}.{ch.name}" if owner else ch.name
                first = min([ch.lineno] + [d.lineno for d in ch.decorator_list])
                route = next((d.args[0].value for d in ch.decorator_list if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                              and d.func.attr in ("route", "get", "post", "put", "patch", "delete", "websocket") and d.args
                              and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str)), "")
                defs.append([name, "class" if isinstance(ch, ast.ClassDef) else "def", first, ch.end_lineno or ch.lineno,
                             "" if isinstance(ch, ast.ClassDef) else sig(ch), route])
                for d in ch.decorator_list:
                    visit(d, owner)
                go(ch, name)
            else:
                visit(ch, owner)
                go(ch, owner)

    def visit(n, owner):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if name:
                calls.append([name, n.lineno, owner])
        elif isinstance(n, ast.Import):
            imports.extend(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            base = "." * n.level + (n.module or "")
            imports.append(base)
            imports.extend(f"{base}{'' if base.endswith('.') else '.'}{a.name}" for a in n.names if a.name != "*")
    go(tree, "")
    for n in tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                if isinstance(t, ast.Name) and (t.id.isupper() or t.id in ("app", "api", "router", "bp")):
                    defs.append([t.id, "const", n.lineno, n.end_lineno or n.lineno, "", ""])
    main = any(isinstance(n, ast.If) and "__name__" in ast.dump(n.test) for n in tree.body)
    return {"defs": sorted(defs, key=lambda d: d[2]), "calls": calls, "imports": sorted(set(imports)), "main": main}


def bare_js(text: str) -> str:
    """The same text with comments, strings and regular expressions blanked out (same length, same lines); code inside
    `${...}` stays."""
    out, i, n = list(text), 0, len(text)
    depth: list[int] = []                 # open braces inside each `${`
    last = ""                             # the last solid character: tells a division from a regular expression

    def blank(a: int, b: int):
        for k in range(a, min(b, n)):
            if out[k] != "\n":
                out[k] = " "

    def template(j: int) -> int:
        """From inside a template string: to its end, or to the code in a ${ }."""
        a = j
        while j < n:
            if text[j] == "\\":
                j += 2
            elif text[j] == "`":
                blank(a, j)
                return j + 1
            elif text.startswith("${", j):
                blank(a, j)
                depth.append(0)
                return j + 2
            else:
                j += 1
        blank(a, n)
        return n
    while i < n:
        c = text[i]
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
        elif c in "'\"":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            blank(i + 1, j)
            i, last = j + 1, c
        elif c == "`":
            i, last = template(i + 1), "`"
        elif c == "/" and (not last or last in "(,=:[!&|?{};+-*%<>~^" or re.search(r"\b(return|typeof|case|in|of)\s*$", text[max(0, i - 12):i])):
            j, box = i + 1, False
            while j < n and text[j] != "\n" and (text[j] != "/" or box):
                box = text[j] == "[" or box and text[j] != "]"
                j += 2 if text[j] == "\\" else 1
            blank(i + 1, j)
            i, last = j + 1, ")"
        elif depth and c == "{":
            depth[-1] += 1
            i, last = i + 1, c
        elif depth and c == "}":
            if depth[-1] == 0:
                depth.pop()
                i, last = template(i + 1), "`"
            else:
                depth[-1] -= 1
                i, last = i + 1, c
        else:
            if not c.isspace():
                last = c
            i += 1
    return "".join(out)


_JS_DEF = re.compile(
    r"^(?P<ind>[ \t]*)(?:export\s+)?(?:default\s+)?(?:"
    r"(?:async\s+)?function\s*\*?\s*(?P<fn>[\w$]+)\s*(?:<[^>(]*>)?\((?P<a1>[^)]*)|"
    r"(?:abstract\s+)?class\s+(?P<cls>[\w$]+)|"
    r"(?:interface|enum|type)\s+(?P<typ>[\w$]+)\s*[={<]|"
    r"(?:const|let|var)\s+(?P<arrow>[\w$]+)\s*(?::[^=\n]+)?=\s*(?:async\s*)?(?:function\b[^(\n]*\((?P<a2>[^)]*)|\((?P<a3>[^)]*)\)\s*(?::[^=\n]+)?=>|(?P<a4>[\w$]+)\s*=>)|"
    r"(?:const|let|var)\s+(?P<const>[A-Z][A-Z0-9_]{2,}|app|router|server)\s*(?::[^=\n]+)?=|"
    r"(?P<obj>[\w$]+(?:\.[\w$]+)+)\s*=\s*(?:async\s*)?(?:function\b[^(\n]*\((?P<a5>[^)]*)|\((?P<a6>[^)]*)\)\s*=>)|"
    r"(?:(?:public|private|protected|static|async|get|set|readonly)\s+)*(?P<meth>[\w$#]+)\s*(?:<[^>(]*>)?\((?P<a7>[^)]*)\)\s*(?::[^{;\n]+)?\{)", re.M)
_ROUTE = re.compile(r"\b(?:app|router|api|server|fastify)\.(get|post|put|patch|delete|use|all)\(\s*(['\"`])(/[^'\"`]*)\2")
_PATHS = re.compile(r"(?:pathname|\burl|\bpath|\bp|route)\s*===?\s*(['\"`])(/[^'\"`]*)\1")


def _javascript(text: str) -> dict:
    bare = bare_js(text)
    starts = [0] + [m.end() for m in re.finditer("\n", bare)]
    from bisect import bisect_right
    line = lambda at: bisect_right(starts, at)
    ends = _block_ends(bare)
    defs: list[list] = []
    for m in _JS_DEF.finditer(bare):
        name = next((m.group(g) for g in ("fn", "cls", "typ", "arrow", "const", "obj", "meth") if m.group(g)), "")
        if not name or m.group("meth") and (name in WORDS or not m.group("ind")):
            continue
        kind = "class" if m.group("cls") else "type" if m.group("typ") else "const" if m.group("const") else "method" if m.group("meth") else "function"
        args = next((m.group(g) for g in ("a1", "a2", "a3", "a4", "a5", "a6", "a7") if m.group(g) is not None), None)
        a = line(m.start() + len(m.group("ind")))
        brace = bare.find("{", m.end() - 1 if kind == "method" else m.end())
        stop = bare.find(";", m.end())
        nxt = bare.find("\n", m.end())
        b = line(ends[brace]) if brace in ends and (kind == "class" or stop < 0 or brace < stop) and \
            (kind != "const" or 0 <= brace < (nxt if nxt >= 0 else len(bare))) else line(max(m.end(), min(x for x in (stop, len(bare)) if x >= 0)))
        defs.append([name, kind, a, max(a, b), "" if args is None else f"({' '.join(args.split())})"[:90], ""])
    for d in defs:                                 # a method belongs to the class around it
        if d[1] == "method":
            home = [c for c in defs if c[1] == "class" and c[2] < d[2] <= c[3]]
            if home:
                d[0] = f"{home[-1][0]}.{d[0]}"
    calls = []
    for m in re.finditer(r"([\w$]+)\s*\(", bare):
        if m.group(1) not in WORDS and not re.search(r"\bfunction\s*\*?\s*$", bare[max(0, m.start() - 12):m.start()]):
            ln = line(m.start())
            if not any(d[2] == ln and d[0].rsplit(".", 1)[-1] == m.group(1) and d[1] in ("method", "function") for d in _near(defs, ln)):
                calls.append([m.group(1), ln, _owner(defs, ln)])
    imports = [m.group(2) for m in re.finditer(r"(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)(['\"`])([^'\"`\n]+)\1", text)
               if bare[m.start()] == text[m.start()]]
    routes = [f"{m.group(1).upper()} {m.group(3)}@{line(m.start())}" for m in _ROUTE.finditer(text) if bare[m.start()] == text[m.start()]] + \
             [f"{m.group(2)}@{line(m.start())}" for m in _PATHS.finditer(text) if bare[m.start()] == text[m.start()]]
    return {"defs": defs, "calls": calls, "imports": sorted(set(imports)), "routes": routes[:60], "main": bool(re.search(r"\.listen\s*\(", bare) and re.search(r"createServer|express\s*\(|fastify|\bkoa\b|\bhono\b", bare, re.I))}


def _near(defs: list[list], ln: int) -> list[list]:
    return [d for d in defs if d[2] == ln]


def _owner(defs: list[list], ln: int) -> str:
    """The innermost function a line is in."""
    best = None
    for d in defs:
        if d[2] <= ln <= d[3] and d[1] != "const" and (best is None or d[2] >= best[2]):
            best = d
    return best[0] if best else ""


def _block_ends(bare: str) -> dict[int, int]:
    stack, ends = [], {}
    for m in re.finditer(r"[{}]", bare):
        if m.group(0) == "{":
            stack.append(m.start())
        elif stack:
            ends[stack.pop()] = m.start()
    return ends


def _html(text: str) -> dict:
    refs = re.findall(r"<(?:script|link|img|a|iframe|form)\b[^>]*?\b(?:src|href|action)\s*=\s*[\"']([^\"'#?]+)", text, re.I)
    title = re.search(r"<title[^>]*>([^<]*)", text, re.I)
    ids = [[m.group(1), "id", text.count("\n", 0, m.start()) + 1, 0, "", ""] for m in re.finditer(r"\bid\s*=\s*[\"']([\w-]+)[\"']", text)]
    return {"defs": [[i[0], i[1], i[2], i[2], "", ""] for i in ids[:80]], "calls": [], "imports": sorted(set(refs))[:60], "main": False,
            "title": title.group(1).strip()[:80] if title else ""}


def read_one(p: Path) -> dict:
    text = ct.text_of(p)
    ext, got = p.suffix.lower(), {"defs": [], "calls": [], "imports": [], "main": False}
    try:
        if ext in (".py", ".pyw"):
            got = _python(text)
        elif ext in ct.SCRIPT:
            got = _javascript(text)
        elif ext in (".html", ".htm"):
            got = _html(text)
    except (SyntaxError, ValueError, RecursionError) as e:
        got["broken"] = f"line {getattr(e, 'lineno', 0) or 0}: {getattr(e, 'msg', '') or e}"[:160]
    got["lines"] = text.count("\n") + 1 if text else 0
    return got


# ── the whole project, kept between looks ──
def _store(root: Path) -> Path:
    from ..config import DATA
    return DATA / "code_maps" / (hashlib.sha1(os.path.normcase(str(root)).encode()).hexdigest()[:16] + ".json")


def index(root: Path) -> dict[str, dict]:
    """rel path -> what is in it. Only files that changed since the last look are read again."""
    root = root.resolve()
    store = _store(root)
    try:
        kept = json.loads(store.read_text(encoding="utf-8"))
        kept = kept["files"] if kept.get("version") == VERSION else {}
    except (OSError, ValueError, KeyError):
        kept = {}
    out, fresh, end = {}, 0, time.time() + 40
    for p in ct.walk(root, set(LANGS), 4000):
        rel = p.relative_to(root).as_posix()
        try:
            st = p.stat()
        except OSError:
            continue
        stamp = [st.st_mtime_ns, st.st_size]
        if rel in kept and kept[rel].get("stamp") == stamp:
            out[rel] = kept[rel]
            continue
        if st.st_size > 1_500_000 or time.time() > end:
            out[rel] = {"defs": [], "calls": [], "imports": [], "main": False, "lines": 0, "stamp": [0, 0], "skipped": True}
            continue
        out[rel] = {**read_one(p), "stamp": stamp}
        fresh += 1
    if fresh or len(out) != len(kept):
        try:
            store.parent.mkdir(parents=True, exist_ok=True)
            tmp = store.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps({"version": VERSION, "root": str(root), "files": out}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, store)
        except OSError as e:
            log.info("couldn't keep the code map: %s", e)
    return out


def links(files: dict[str, dict]) -> dict[str, set[str]]:
    """file -> the project's own files it imports."""
    out: dict[str, set[str]] = {}
    mods: dict[str, str] = {}
    for rel in files:
        if rel.endswith(".py"):
            parts = rel[:-3].split("/")
            parts = parts[:-1] if parts[-1] == "__init__" else parts
            for k in range(len(parts)):
                mods.setdefault(".".join(parts[k:]), rel)       # "src/app/db.py" answers to app.db and db too
    for rel, f in files.items():
        mine: set[str] = set()
        here = rel.split("/")[:-1]
        for im in f["imports"]:
            if rel.endswith(".py"):
                up = len(im) - len(im.lstrip("."))
                name = im.lstrip(".")
                if up:
                    base = here[:len(here) - up + 1]
                    name = ".".join([*base, name]).strip(".")
                while name:
                    if name in mods:
                        mine.add(mods[name])
                        break
                    name = name.rpartition(".")[0]
            elif im.startswith((".", "/")) or rel.endswith((".html", ".htm")) and "://" not in im:
                base = [] if im.startswith("/") else list(here)
                for part in im.split("/"):
                    if part == "..":
                        base = base[:-1]
                    elif part not in (".", ""):
                        base.append(part)
                stem = "/".join(base)
                hit = next((c for c in (stem, *(stem + e for e in (".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".json", "/index.js", "/index.ts", "/index.tsx",
                                                                 "/index.html")), "public/" + stem, "static/" + stem) if c in files), None)
                if hit:
                    mine.add(hit)
        mine.discard(rel)
        out[rel] = mine
    return out


def entries(root: Path, files: dict[str, dict]) -> list[str]:
    """Where it starts, and how."""
    out = []
    pkg = package(root)
    for k in ("start", "dev"):
        if (pkg.get("scripts") or {}).get(k):
            out.append(f"npm run {k}: {pkg['scripts'][k]}")
    if pkg.get("main") and (root / str(pkg["main"])).is_file():
        out.append(str(pkg["main"]))
    for rel, f in files.items():
        if is_test(rel):
            continue
        if f.get("main"):
            out.append(f"python {rel}" if rel.endswith(".py") else f"node {rel} (server)")
        elif rel in ("index.html", "public/index.html", "src/main.tsx", "src/main.jsx", "src/index.js", "wsgi.py", "asgi.py"):
            out.append(rel)
    return list(dict.fromkeys(out))[:8]


def package(root: Path) -> dict:
    try:
        got = json.loads(ct.text_of(root / "package.json") or "{}")
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}


def _uses_count(files: dict[str, dict]) -> dict[str, int]:
    n: dict[str, int] = {}
    for f in files.values():
        for c in f["calls"]:
            n[c[0]] = n.get(c[0], 0) + 1
    return n


def project_map(root: Path, room: int = 3600, only: str = "") -> str:
    """The project on one page: the files that matter most first, cut to `room` characters."""
    files = index(root)
    if only:
        files = {r: f for r, f in files.items() if r.startswith(only.replace("\\", "/").strip("./"))}
    if not files:
        return f"{root.name}: no source files."
    langs: dict[str, int] = {}
    for rel, f in files.items():
        lang = LANGS[Path(rel).suffix.lower()]
        langs[lang] = langs.get(lang, 0) + f["lines"]
    tests = [r for r in files if is_test(r)]
    used, link = _uses_count(files), links(files)
    into: dict[str, int] = {}
    for a in link.values():
        for b in a:
            into[b] = into.get(b, 0) + 1
    head = [f"{root.name}: {len(files)} source files, {sum(langs.values())} lines ("
            + ", ".join(f"{k} {v}" for k, v in sorted(langs.items(), key=lambda x: -x[1])) + ")"]
    start = entries(root, files)
    if start:
        head.append("Starts with: " + "; ".join(start))
    scripts = package(root).get("scripts") or {}
    if scripts:
        head.append("npm scripts: " + ", ".join(scripts))
    deps = sorted({**(package(root).get("dependencies") or {}), **(package(root).get("devDependencies") or {})})
    if not deps and (root / "requirements.txt").is_file():
        deps = [re.split(r"[=<>~!\[; ]", x)[0] for x in ct.text_of(root / "requirements.txt").splitlines() if x.strip() and x[0] not in "#-"]
    if deps:
        head.append("Packages: " + ", ".join(deps[:25]))
    head.append("Tests: " + (", ".join(tests[:8]) + (f" and {len(tests) - 8} more" if len(tests) > 8 else "") if tests else "none"))
    broken = [f"{r} ({f['broken']})" for r, f in files.items() if f.get("broken")]
    if broken:
        head.append("Can't be read (syntax): " + "; ".join(broken[:5]))
    routes = [f"{x.split('@')[0]}" for f in files.values() for x in f.get("routes", [])] + \
             [d[5] for f in files.values() for d in f["defs"] if d[5]]
    if routes:
        head.append("Routes: " + ", ".join(dict.fromkeys(routes[:40])))
    names = [s.split(" ")[1] if s.startswith(("python ", "node ")) else s for s in start]

    def worth(rel: str) -> tuple:
        return (rel in names, not is_test(rel), into.get(rel, 0) * 3 + min(len(files[rel]["defs"]), 20))
    out, left = "\n".join(head) + "\n\nFile (lines) <- how many files use it: what's in it (line; xN = called N times)\n", 0
    for rel in sorted(files, key=worth, reverse=True):
        f = files[rel]
        top = [d for d in f["defs"] if d[1] not in ("id",)]
        rows = []
        for d in top[:14]:
            n = used.get(d[0].rsplit(".", 1)[-1], 0)
            rows.append(f"{d[0]}{d[4] if len(d[4]) < 45 else '(...)'}:{d[2]}" + (f" x{n}" if n > 1 and d[1] != "const" else ""))
        more = f", +{len(top) - 14} more" if len(top) > 14 else ""
        uses = sorted(link.get(rel, ()))
        text = (f"{rel} ({f['lines']})" + (f" <-{into[rel]}" if into.get(rel) else "") + (f" \"{f['title']}\"" if f.get("title") else "")
                + (": " + ", ".join(rows) + more if rows and not is_test(rel) else "") + (f" | uses {', '.join(uses[:8])}" if uses else "") + "\n")
        if len(out) + len(text) > room:
            left += 1
            continue
        out += text
    return out + (f"({left} smaller or less used files left out; give `path` to see a folder, or what=outline for one file)" if left else "")


# ── finding things ──
def find_symbol(root: Path, name: str) -> list[tuple[str, list]]:
    files = index(root)
    want = name.strip().strip("()").replace("::", ".").replace("#", ".")
    hits = [(r, d) for r, f in files.items() for d in f["defs"] if d[0] == want]
    hits = hits or [(r, d) for r, f in files.items() for d in f["defs"] if d[0].rsplit(".", 1)[-1] == want.rsplit(".", 1)[-1]]
    return hits or [(r, d) for r, f in files.items() for d in f["defs"] if d[0].rsplit(".", 1)[-1].lower() == want.rsplit(".", 1)[-1].lower()]


def _symbol(root: Path, name: str) -> str:
    hits = find_symbol(root, name)
    if not hits:
        files = index(root)
        every = sorted({d[0] for f in files.values() for d in f["defs"]})
        close = difflib.get_close_matches(name, every, 5, 0.55) or [x for x in every if name.lower() in x.lower()][:6]
        text = _search(root, name)
        return (f"Nothing called {name} is defined in {root.name}." + (f" Close: {', '.join(close)}." if close else "")
                + (f"\nThe text itself is here:\n{text}" if not text.startswith("Nothing") else ""))
    out = []
    for rel, d in sorted(hits, key=lambda h: is_test(h[0]))[:4]:
        lines = ct.text_of(root / rel).split("\n")
        a, b = d[2], max(d[2], d[3])
        cut = b - a > 80
        out.append(f"{rel}:{a}-{b} {d[1]} {d[0]}{d[4]}\n" + "\n".join(lines[a - 1:min(b, a + 60) if cut else b])
                   + (f"\n[... to line {b}: what=lines, path={rel}, line={a + 60}]" if cut else ""))
    more = f"\n({len(hits) - 4} more with that name)" if len(hits) > 4 else ""
    return "\n\n".join(out) + more + _callers(root, name)


def _callers(root: Path, name: str) -> str:
    files, short = index(root), name.rsplit(".", 1)[-1].strip("()")
    got = [f"{r}:{c[1]}" + (f" in {c[2]}" if c[2] else "") for r, f in files.items() for c in f["calls"] if c[0] == short]
    return f"\n\nCalled from {len(got)} place{'s' if len(got) != 1 else ''}: " + ", ".join(got[:12]) + (" ..." if len(got) > 12 else "") if got else "\n\nNobody calls it by this name."


def _bare_python(text: str) -> str:
    """Python with comments and strings blanked, same positions (f-string code stays: its names are uses)."""
    import io
    import tokenize
    rows = [list(x) for x in text.split("\n")]
    skip = {tokenize.COMMENT, tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1)}
    try:
        for t in tokenize.generate_tokens(io.StringIO(text).readline):
            if t.type in skip:
                (r1, c1), (r2, c2) = t.start, t.end
                for r in range(r1, r2 + 1):
                    row = rows[r - 1]
                    for k in range(c1 if r == r1 else 0, min(len(row), c2 if r == r2 else len(row))):
                        row[k] = " "
    except (tokenize.TokenError, IndentationError, SyntaxError, IndexError):
        return text
    return "\n".join("".join(r) for r in rows)


def _uses(root: Path, name: str) -> str:
    """Every place a name is really used: definitions, imports, calls and other uses; then where it only stands in text."""
    short = name.strip().strip("()").rsplit(".", 1)[-1]
    if not re.fullmatch(r"[\w$-]+", short):
        return _search(root, name)
    files = index(root)
    rx = re.compile(rf"(?<![\w$]){re.escape(short)}(?![\w$])")
    defined = {(r, d[2]) for r, f in files.items() for d in f["defs"] if d[0].rsplit(".", 1)[-1] == short}
    out, talk, total = [], [], 0
    for rel in sorted(files, key=lambda r: (is_test(r), r)):
        text = ct.text_of(root / rel)
        if short not in text:
            continue
        ext = Path(rel).suffix.lower()
        bare = _bare_python(text) if ext in (".py", ".pyw") else bare_js(text) if ext in ct.SCRIPT else text
        lines, rows = text.split("\n"), []
        for i, (b, x) in enumerate(zip(bare.split("\n"), lines, strict=False), 1):
            if not rx.search(x):
                continue
            if not rx.search(b):
                talk.append(f"{rel}:{i} {x.strip()[:110]}")
                continue
            kind = ("def" if (rel, i) in defined else "import" if re.match(r"\s*(from|import|export \{|(const|let|var)\s*[\w{][^=]*=\s*require)", x)
                    else "call" if re.search(rf"(?<![\w$]){re.escape(short)}\s*\(", b) else "use")
            owner = _owner(files[rel]["defs"], i)
            rows.append(f"  {i} {kind}" + (f" in {owner}" if owner and kind != "def" else "") + f": {x.strip()[:130]}")
        if rows:
            total += len(rows)
            out.append(rel + (" (test)" if is_test(rel) else "") + "\n" + "\n".join(rows[:14]) + (f"\n  ... {len(rows) - 14} more" if len(rows) > 14 else ""))
    if not out and not talk:
        return f"Nothing in {root.name} uses {name}."
    return (f"{short}: {total} place{'s' if total != 1 else ''} in {len(out)} file{'s' if len(out) != 1 else ''} of {root.name}\n" + "\n".join(out[:25])
            + (f"\nOnly in text or comments ({len(talk)}):\n  " + "\n  ".join(talk[:8]) if talk else ""))


def _search(root: Path, words: str) -> str:
    try:
        rx = re.compile(words, re.I)
    except re.error:
        rx = re.compile(re.escape(words), re.I)
    out, count = [], 0
    for p in ct.walk(root):
        if p.stat().st_size > 1_500_000 or p.name in ("package-lock.json", "yarn.lock"):
            continue
        for i, x in enumerate(ct.text_of(p).split("\n"), 1):
            if rx.search(x):
                count += 1
                if len(out) < 40:
                    out.append(f"{p.relative_to(root).as_posix()}:{i}: {x.strip()[:150]}")
    return "\n".join(out) + (f"\n({count - 40} more)" if count > 40 else "") if out else f"Nothing in {root.name} says {words!r}."


def tests_for(root: Path, changed: set[str]) -> list[str]:
    """The test files that reach these files, directly or through others."""
    files = index(root)
    link = links(files)
    out = []
    for t in files:
        if not is_test(t):
            continue
        seen, todo = set(), [t]
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            todo += link.get(x, ())
        stems = {Path(c).stem.lower() for c in changed}
        if seen & changed or any(s and s in Path(t).stem.lower() for s in stems):
            out.append(t)
    return out


@tool("code_look",
      "Understand a project without reading whole files. map (start here): files, functions, routes, tests. symbol: the code of a function or class and who calls "
      "it. uses: every place a name is used. lines: a file around `line`. text: search. outline: one file. review: your changes against the usual real faults, "
      "before you say it's done (path=all: everything).",
      {"project": {"type": "string"}, "what": {"type": "string", "enum": ["map", "symbol", "uses", "outline", "lines", "text", "review"]},
       "name": {"type": "string", "description": "the symbol or text"}, "path": {"type": "string"}, "line": {"type": "integer"}},
      ["project", "what"], group="coding")
def code_look(ctx, project: str, what: str = "map", name: str = "", path: str = "", line: int = 0):
    root = coding._project(project)
    if not root.is_dir():
        return f"Error: no project at {root}."
    root = root.resolve()
    ctx.extra["last_project"] = str(root)
    if what == "map":
        return project_map(root, only=path)
    if what == "review":
        from . import code_review
        return code_review.report(ctx, root, everything=path.strip().lower() == "all", only="" if path.strip().lower() == "all" else path)
    if what in ("symbol", "uses", "text"):
        if not (name or path):
            return f"Error: {what} of what? Give `name`."
        return {"symbol": _symbol, "uses": _uses, "text": _search}[what](root, name or path)
    p = (root / path).resolve()
    if root not in p.parents or not p.is_file():
        near = [f.relative_to(root).as_posix() for f in ct.walk(root) if f.name.lower() == Path(path or "?").name.lower()][:5]
        return f"Error: no file {path!r} in {root.name}." + (f" There is {', '.join(near)}." if near else "")
    lines = ct.text_of(p).split("\n")
    if what == "lines":
        at = max(1, int(line or 1))
        return f"{p.relative_to(root).as_posix()} ({len(lines)} lines)\n" + ct.numbered(lines, at - (20 if line else 0), at + (40 if line else 79), at if line else 0)
    f = index(root).get(p.relative_to(root).as_posix())
    if f is None:
        return f"{p.name}: {len(lines)} lines; I can't outline this kind of file. Use what=lines."
    rows = [f"  {d[2]}-{d[3]} {d[1]} {d[0]}{d[4]}" + (f"  [{d[5]}]" if d[5] else "") for d in f["defs"][:120]]
    return (f"{p.relative_to(root).as_posix()}: {f['lines']} lines" + (f". Broken: {f['broken']}" if f.get("broken") else "")
            + (f"\nImports: {', '.join(f['imports'][:25])}" if f["imports"] else "") + "\n" + ("\n".join(rows) or "  (no functions or classes)"))
