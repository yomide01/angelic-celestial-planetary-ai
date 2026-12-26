"""Proving that a project works: syntax, names that don't exist, imports that lead nowhere, the right tests (a hanging one is
stopped and named), and the app itself started on a free port and asked for its pages. Failures come back short: which test,
which line, why. Everything started here ends here, whatever happens.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import code_map as cm
from . import code_text as ct
from . import coding

log = logging.getLogger("angelic.code")
EACH = 30              # seconds one test may take before it counts as hanging
ALL = 420              # seconds for all tests: code_check itself is given up on after 600
NODE_OWN = set("assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel dns domain events fs http http2 "
               "https inspector module net os path perf_hooks process punycode querystring readline repl stream string_decoder sys timers tls "
               "trace_events tty url util v8 vm wasi worker_threads zlib sqlite test sea".split())


@dataclass
class Fail:
    name: str
    file: str = ""
    line: int = 0
    why: str = ""
    at: list = field(default_factory=list)       # (file, line, code) in the project, the deepest last


@dataclass
class Tests:
    how: str
    ran: int = 0
    failed: list = field(default_factory=list)
    skipped: int = 0
    seconds: float = 0.0
    trouble: str = ""                            # the run itself went wrong (not one test)
    asked: bool = False

    @property
    def ok(self) -> bool:
        return not self.failed and not self.trouble and self.ran > 0


# ── running things that must end ──
def tie(p):
    """A Windows job: the process and all it starts end when the job is closed, or when Angelic does."""
    from .code_agent import _tie
    return _tie(p)


def go(args: list, cwd: Path, env: dict, limit: float, quiet: float = 0) -> tuple[int, str, bool]:
    """(exit code, output, was it stopped for taking too long). Its children end with it."""
    from ..core import runtime
    from ..util import kill_tree
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen([str(a) for a in args], cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             creationflags=ct.NO_WINDOW)
        job, end, late = tie(p), time.time() + limit, False
        try:
            while p.poll() is None:
                runtime.sleep(0.1)
                if time.time() > end:
                    late = True
                    break
        finally:
            if p.poll() is None:
                kill_tree(p.pid)
            if job is not None:
                job.Close()
        out.seek(0)
        text = out.read().decode("utf-8", errors="replace").replace("\r\n", "\n")
    return (124 if late else p.returncode if p.returncode is not None else 1), text, late


def python_of(root: Path) -> str:
    for v in (".venv", "venv"):
        exe = root / v / "Scripts" / "python.exe"
        if exe.is_file():
            return str(exe)
    return coding._python()


def _rel(root: Path, f: str) -> str:
    f = re.sub(r"^file:/+", "", str(f)).replace("%20", " ")
    try:
        return Path(f).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return ""


def _code(root: Path, rel: str, line: int) -> str:
    rows = ct.text_of(root / rel).split("\n")
    return rows[line - 1].strip()[:140] if 0 < line <= len(rows) else ""


# ── tests ──
def python_tests(root: Path) -> list[Path]:
    return [f for f in ct.walk(root, {".py"}) if f.name.startswith("test_") or f.name.endswith("_test.py")]


def run_python(root: Path, only: list[str], names: list[str]) -> Tests:
    py, env = python_of(root), coding._env_for(root)
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1", PYTHONUTF8="1")
    files = python_tests(root)
    here = py.lower().startswith(str(root).lower())
    has = go([py, "-c", "import pytest"], root, env, 60)[0] == 0
    texts = [ct.text_of(f) for f in files]
    needs = any(re.search(r"^\s*(import pytest|from pytest)|^\s*(async )?def test_\w+\((?!self|\)|tmp_path\))", t, re.M) for t in texts)
    if not has and needs and here:             # into the project's own environment only
        go([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", "pytest"], root, env, 240)
        has = go([py, "-c", "import pytest"], root, env, 60)[0] == 0
    fd, notes = tempfile.mkstemp(prefix="angelic_tests_", suffix=".jsonl")
    os.close(fd)
    runner = Path(__file__).with_name("code_runner.py")
    wanted = list(only)
    if names:
        wanted += ["-k", " or ".join(n.split("::")[-1].split(".")[-1] for n in names)] if has else names
    res = Tests("pytest" if has else "unittest", asked=bool(only or names))
    t0, skip = time.time(), []
    try:
        for _ in range(3):                     # a hanging test ends the run: once more without it, so the others are known too
            Path(notes).write_text("", encoding="utf-8")
            left = ALL - (time.time() - t0)
            code, out, late = go([py, "-u", runner, notes, EACH, "auto" if has else "unittest", *wanted], root,
                                 {**env, "ANGELIC_SKIP": json.dumps(skip)}, max(10, left))
            hung = _read_python(root, notes, res, out, code, late)
            if not hung or late or time.time() - t0 > ALL - 30:
                break
            skip.append(hung)
    finally:
        for f in (notes, notes + ".stacks"):
            Path(f).unlink(missing_ok=True)
    res.seconds = time.time() - t0
    return res


def _read_python(root: Path, notes: str, res: Tests, out: str, code: int, late: bool) -> str:
    """The notes of one run into `res`. Returns the name of a test that hung."""
    rows = []
    for x in Path(notes).read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(x))
        except ValueError:
            continue
    ends = [r for r in rows if r.get("event") == "end"]
    hung_before = [f for f in res.failed if "hung" in f.why]
    res.failed, res.skipped = list(hung_before), sum(r["outcome"] == "skipped" for r in ends)
    res.ran = len({r["name"] for r in ends if r["outcome"] != "skipped"}) + len(hung_before)
    res.trouble = ""
    files = {r["name"]: r.get("file", "") for r in rows if r.get("event") == "start"}
    for r in ends:
        if r["outcome"] in ("failed", "error"):
            at = [(w[0].replace("\\", "/"), w[1], w[3] or "") for w in r["where"] if not w[0].startswith("<")]
            inside = [a for a in at if cm.is_test(a[0])]
            f, ln = (inside[-1][0], inside[-1][1]) if inside else (files.get(r["name"], "").replace("\\", "/"), 0)
            why = r["text"] or "failed"
            if not at and "\n" in why:         # pytest's own report of a file it couldn't load
                m = re.findall(r"^E\s+(.*)$", why, re.M)
                w = re.findall(r"^([\w./\\ -]+\.py):(\d+):", why, re.M)
                why = " ".join(m) or why[-400:]
                at = [(a.replace("\\", "/"), int(b), _code(root, a, int(b))) for a, b in w if (root / a).is_file()]
            res.failed.append(Fail(r["name"].replace("\\", "/"), f, ln, why + (f"\nprinted: {r['said'].strip()[-300:]}" if r.get("said", "").strip() else ""), at))
    finished = any(r.get("event") == "finished" for r in rows)
    if finished:
        if not ends:
            res.trouble = "" if code in (0, 5) else out.strip()[-600:]
        return ""
    done = {r["name"] for r in rows if r.get("event") in ("end", "loaded")}
    going = [r["name"] for r in rows if r.get("event") == "start" and r["name"] not in done]
    stack = ""
    try:
        stack = Path(notes + ".stacks").read_text(encoding="utf-8", errors="replace")
        Path(notes + ".stacks").write_text("")
    except OSError:
        pass
    if going and ("Timeout" in stack or late):
        at = [(_rel(root, f), int(n), "") for f, n in re.findall(r'File "([^"]+)", line (\d+)', stack)]
        at = [(f, n, _code(root, f, n)) for f, n, _ in at if f and ".venv" not in f][:3][::-1]
        res.failed.append(Fail(going[-1].replace("\\", "/"), files.get(going[-1], "").replace("\\", "/"), 0,
                               f"hung: no end after {EACH} s, so I stopped it", at))
        res.ran += 1
        return going[-1]
    if going:
        res.failed.append(Fail(going[-1], files.get(going[-1], ""), 0, f"it took the whole Python process down (exit code {code}). {out.strip()[-300:]}"))
    elif not ends:
        res.trouble = f"the tests never started (exit code {code}): {out.strip()[-700:]}"
    return ""


_versions: dict[str, tuple] = {}


def node_version() -> tuple:
    node = shutil.which("node")
    if not node:
        return ()
    if node not in _versions:
        try:
            r = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=20, creationflags=ct.NO_WINDOW)
            _versions[node] = tuple(int(x) for x in re.findall(r"\d+", r.stdout)[:3])
        except (OSError, subprocess.SubprocessError):
            return ()
    return _versions[node]


def run_node(root: Path, only: list[str], names: list[str]) -> Tests | None:
    """The project's own `npm test`, or node's test runner when it has test files. None: there are none."""
    script = str((cm.package(root).get("scripts") or {}).get("test") or "")
    script = "" if "no test specified" in script else script
    mine = [f.relative_to(root).as_posix() for f in coding._node_tests(root)]
    env = {**coding._env_for(root), "NO_COLOR": "1", "FORCE_COLOR": "0", "CI": "1"}
    node, own = shutil.which("node"), re.fullmatch(r"\s*node\s+([^&|;<>]*--test\b[^&|;<>]*)", script)
    if not node or not (script or mine or only):
        return None
    t0 = time.time()
    if own or not script or only and all(o.endswith((".js", ".mjs", ".cjs")) for o in only) and not re.search(r"jest|vitest|mocha", script):
        flags = [x for x in (own.group(1).split() if own else []) if x.startswith("--") and not x.startswith(("--test", "--watch"))]
        files = [x.strip("'\"") for x in own.group(1).split() if not x.startswith("-")] if own else []
        v = node_version()
        args = [node, *flags, "--test", "--test-reporter=tap"] + ([f"--test-timeout={EACH * 1000}"] if v >= (20,) else []) + \
            (["--test-force-exit"] if v >= (22,) else []) + [f"--test-name-pattern={re.escape(n)}" for n in names] + (only or files)
        code, out, late = go(args, root, env, ALL)
        res = _read_tap(root, out)
        res.how = "node --test"
        if late:
            res.trouble = f"the tests didn't end after {ALL} s; the last that began: " + (re.findall(r"^# Subtest: (.+)$", out, re.M) or ["?"])[-1]
        elif code and not res.failed:
            res.trouble = _why(out) or f"exit code {code}: {out.strip()[-500:]}"
    else:
        npm = shutil.which("npm.cmd") or shutil.which("npm") or "npm"
        extra = [*(only or []), *(x for n in names for x in ("-t", n))]
        code, out, late = go([npm, "test", "--silent", *(["--", *extra] if extra else [])], root, env, ALL)
        out = re.sub(r"\x1b\[[0-9;]*m", "", out)
        res = _read_any(root, out, code)
        res.how = "npm test"
        if late:
            res.trouble = f"npm test didn't end after {ALL} s (a watcher, or a test that hangs?): {out.strip()[-300:]}"
    res.asked, res.seconds = bool(only or names), time.time() - t0
    return res


def _read_tap(root: Path, out: str) -> Tests:
    res = Tests("")
    lines, said, i = out.split("\n"), [], 0
    parents = {}
    while i < len(lines):
        x = lines[i]
        m = re.match(r"^(\s*)(not )?ok \d+ - (.*?)(?: # (SKIP|TODO).*)?$", x)
        if x.startswith("# ") and not re.match(r"# (Subtest|tests|suites|pass|fail|cancelled|skipped|todo|duration_ms)\b", x):
            said.append(x[2:])
        if not m:
            i += 1
            continue
        info, key = {}, ""
        if i + 1 < len(lines) and lines[i + 1].strip() == "---":
            i += 2
            pad = len(m.group(1)) + 2
            while i < len(lines) and lines[i].strip() != "...":
                row = lines[i][pad:]
                k = re.match(r"([\w]+):(?: (.*))?$", row)
                if k and not row.startswith(" "):
                    key = k.group(1)
                    info[key] = "" if (k.group(2) or "") in ("|-", "|", ">-") else (k.group(2) or "")
                elif key:
                    info[key] += ("\n" if info[key] else "") + row.strip()
                i += 1
        i += 1
        info = {k: re.sub(r"^'(.*)'$", r"\1", v, flags=re.S).replace("\\\\", "\\").replace("''", "'") for k, v in info.items()}
        if info.get("type") == "suite" or info.get("failureType") == "subtestsFailed":
            parents[m.group(3)] = 1
            said = [] if not m.group(1) else said
            continue
        if m.group(4) == "SKIP":
            res.skipped += 1
            continue
        res.ran += 1
        if not m.group(2) or m.group(4) == "TODO":
            continue
        frames = [(_rel(root, f), int(n)) for f, n in re.findall(r"\(?((?:file:/+)?[A-Za-z]:[^():\n]+|/[^():\n]+):(\d+):\d+\)?", info.get("stack", ""))]
        at = [(f, n, _code(root, f, n)) for f, n in frames if f and "node_modules" not in f][::-1]
        loc = re.match(r"(.+):(\d+):\d+$", info.get("location", ""))
        file, line = (_rel(root, loc.group(1)), int(loc.group(2))) if loc else ("", 0)
        why = info.get("error", "failed")
        name = m.group(3).replace("\\\\", "\\")
        if info.get("failureType") == "testTimeoutFailure":
            why = f"hung: no end after {EACH} s, so I stopped it"
        elif info.get("exitCode") or "test failed" == why.strip():        # the file itself didn't run to the end
            text = "\n".join(said)
            why = _why(text) or text.strip()[-400:] or why
            name = _rel(root, name) or name
            f2 = re.search(r"((?:file:/+)?[A-Za-z]:[^\n()]+?\.[cm]?[jt]sx?):(\d+)", text)
            at = at or ([(_rel(root, f2.group(1)), int(f2.group(2)), _code(root, _rel(root, f2.group(1)), int(f2.group(2))))] if f2 and _rel(root, f2.group(1)) else [])
        elif info.get("expected") is not None and info.get("actual") is not None and "\n" not in info["expected"] + info["actual"] \
                and not (info["expected"] in why and info["actual"] in why):
            why += f" (expected {info['expected'][:120]}, got {info['actual'][:120]})"
        said = [] if not m.group(1) else said
        inside = [a for a in at if cm.is_test(a[0])]
        res.failed.append(Fail(name, inside[-1][0] if inside else file, inside[-1][1] if inside else line, why, at))
    return res


def _why(text: str) -> str:
    """The error in a pile of output, in one or two lines."""
    m = re.findall(r"^\s*((?:\w+(?:\.\w+)*)?(?:Error|Exception|Interrupt)(?: \[\w+\])?: .+)$", text, re.M)
    return m[-1].strip()[:400] if m else ""


def _read_any(root: Path, out: str, code: int) -> Tests:
    """jest, vitest, mocha and others: their names for what failed, then the first place in the project."""
    res = Tests("")
    n = re.search(r"Tests?:?\s+(?:.*?(\d+) failed)?.*?(\d+) (?:passed|total)", out)
    res.ran = int(n.group(2)) + int(n.group(1) or 0) if n else len(re.findall(r"^\s*(?:\u2713|\u2714|\u221a)", out, re.M))
    m = re.search(r"(\d+) passing", out)
    res.ran = int(m.group(1)) if m else res.ran
    blocks = re.split(r"^\s*(?:\u25cf|FAIL |\u00d7|\u2716|\d+\))\s*", out, flags=re.M)[1:]
    if code == 0:
        res.ran = res.ran or 1
        return res
    seen = set()
    for b in blocks:
        name = b.split("\n", 1)[0].strip()[:160]
        why = _why(b) or next((x.strip() for x in b.split("\n")[1:] if x.strip()), "")
        at = [(_rel(root, str(root / f) if not re.match(r"[A-Za-z]:|file:", f) else f), int(ln)) for f, ln in
              re.findall(r"((?:file:/+)?(?:[A-Za-z]:)?[\w./\\ @-]+\.[cm]?[jt]sx?):(\d+)", b)]
        at = [(f, ln, _code(root, f, ln)) for f, ln in at if f and "node_modules" not in f][:4][::-1]
        if name and name not in seen and (at or why):
            seen.add(name)
            res.failed.append(Fail(name, at[-1][0] if at else "", at[-1][1] if at else 0, why, at))
    if not res.failed:
        res.trouble = _why(out) or f"exit code {code}: {out.strip()[-600:]}"
    return res


def _hint(root: Path, why: str) -> str:
    """What usually fixes this kind of failure, when it's plain."""
    m = re.search(r"No module named '([\w.]+)'", why)
    if m:
        top = m.group(1).split(".")[0]
        if any(f.stem == top or f.parent.name == top for f in ct.walk(root, {".py"})):
            return f"{top} is in the project but not found from there: check the import path"
        return f"{top} isn't installed in this project (install manager=pip package={top}, or its real package name)"
    m = re.search(r"Cannot find (?:module|package) '([^'./][^']*)'", why)
    if m:
        name = "/".join(m.group(1).split("/")[:2 if m.group(1).startswith("@") else 1])
        return f"{name} isn't installed (" + ("npm install" if name in (cm.package(root).get("dependencies") or {}) else f"install manager=npm package={name}") + ")"
    if "EADDRINUSE" in why or "WinError 10048" in why:
        return "that port is taken; tests should listen on port 0 (any free one)"
    return ""


def told(root: Path, t: Tests, most: int = 8) -> str:
    """The failures as a person would jot them down: test, place, reason, the line of the project it came from."""
    out = []
    for f in t.failed[:most]:
        why = re.sub(r"\n\s*\n+", "\n", f.why.strip())
        why = why if len(why) <= 420 else why[:200] + " ... " + why[-200:]
        name = f.name if not f.file or f.file not in f.name else f.name.replace(f.file + "::", "")
        out.append(f"- {name}" + (f" ({f.file}{':' + str(f.line) if f.line else ''})" if f.file else "") + ": " + why.replace("\n", "\n    "))
        deep = [a for a in f.at if not cm.is_test(a[0])]
        for a in (deep[-2:] or f.at[-1:]):
            out.append(f"    at {a[0]}:{a[1]}  {a[2][:120]}")
        hint = _hint(root, why)
        if hint:
            out.append(f"    -> {hint}")
    if len(t.failed) > most:
        out.append(f"- and {len(t.failed) - most} more")
    return "\n".join(out + ([t.trouble] if t.trouble else []))


# ── looking without running ──
def ruff() -> str | None:
    exe = Path(sys.executable).with_name("ruff.exe")
    return str(exe) if exe.is_file() else shutil.which("ruff")


def names_missing(root: Path, files: list[Path]) -> list[str] | None:
    """Python names that are used but exist nowhere, and code that can't be right (my own ruff, no project settings)."""
    exe = ruff()
    if not exe or not files:
        return None
    try:
        rows = []
        for i in range(0, min(len(files), 1000), 150):               # a long list doesn't fit one command line
            r = subprocess.run([exe, "check", "--isolated", "--no-cache", "--select", "E9,F63,F7,F82", "--output-format", "json",
                                *(str(f.relative_to(root)) for f in files[i:i + 150])],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=ct.NO_WINDOW, cwd=root)
            rows += json.loads(r.stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return [f"{_rel(root, x['filename'])}:{x['location']['row']}: {x['message']}" for x in rows][:30]


def imports_missing(root: Path) -> tuple[list[str], list[str]]:
    """(imports of the project's own files that aren't there, packages that nobody installed or listed)."""
    lost, unlisted = [], {}
    pkg = cm.package(root)
    listed = {k for part in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies") for k in (pkg.get(part) or {})}
    for rel, f in cm.index(root).items():
        if not rel.endswith(tuple(ct.SCRIPT)):
            continue
        for im in f["imports"]:
            if im.startswith("."):
                p = Path(os.path.normpath((root / rel).parent / im.split("?")[0]))
                tries = [p, *(p.with_name(p.name + e) for e in (".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".json", ".vue", ".svelte", ".node", ".css")),
                         *(p / ("index" + e) for e in (".js", ".ts", ".tsx", ".jsx", ".mjs"))]
                if p.suffix in (".js", ".jsx", ".mjs"):
                    tries += [p.with_suffix(".ts"), p.with_suffix(".tsx"), p.with_suffix(".mts")]
                if not any(t.exists() for t in tries):
                    lost.append(f"{rel}: '{im}' isn't there")
            elif re.fullmatch(r"(?:@[\w.-]+/)?[\w.-]+(?:/.*)?", im) and not im.startswith("node:"):
                name = "/".join(im.split("/")[:2 if im.startswith("@") else 1])
                if name not in NODE_OWN and name not in listed and name != pkg.get("name") and not (root / "node_modules" / name).exists():
                    unlisted.setdefault(name, rel)
    return lost[:20], [f"{k} (used in {v})" for k, v in unlisted.items()][:15]


# ── starting the app ──
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def holder(port: int) -> str:
    """Who has this port."""
    import psutil
    try:
        for c in psutil.net_connections("tcp"):
            if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid:
                return f"{psutil.Process(c.pid).name()} (process {c.pid})"
    except (psutil.Error, OSError):
        pass
    return "another program"


def _also_there(port: int, pid: int) -> str:
    """Another program on the same port number."""
    import psutil
    try:
        mine = {pid, *(q.pid for q in psutil.Process(pid).children(recursive=True))}
        for c in psutil.net_connections("tcp"):
            if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid and c.pid not in mine:
                return f"{psutil.Process(c.pid).name()} (process {c.pid})"
    except (psutil.Error, OSError):
        pass
    return ""


def how_to_start(root: Path, port: int) -> tuple[list[str] | None, str]:
    """(command, how it reads). None: only pages, no server of its own; "" too: nothing to start."""
    pkg, py = cm.package(root), python_of(root)
    scripts = pkg.get("scripts") or {}
    node, npm = shutil.which("node"), shutil.which("npm.cmd") or shutil.which("npm")
    for k in ("start", "dev", "serve"):
        s = str(scripts.get(k) or "").strip()
        if s and node:
            m = re.fullmatch(r"node\s+((?:--[\w=.-]+\s+)*[\w./\\-]+(?:\s+[\w=./-]+)*)", s)
            if m and "--watch" not in s:
                return [node, *m.group(1).split()], s
            if npm:
                own = ["--", "--port", str(port), "--strictPort"] if re.search(r"\bvite\b", s) else ["--", "-p", str(port)] if re.search(r"\bnext\b", s) else []
                return [npm, "run", k, *own], f"npm run {k}"
    files = cm.index(root)
    if node:
        for rel in ("server.js", "app.js", "index.js", "src/server.js", "src/index.js", "server.mjs", str(pkg.get("main") or "")):
            if rel in files and files[rel].get("main") and re.search(r"createServer|express\(|fastify|koa", ct.text_of(root / rel)):
                return [node, rel], f"node {rel}"
    if (root / "manage.py").is_file():
        return [py, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"], "python manage.py runserver"
    for rel, f in files.items():
        if not rel.endswith(".py") or cm.is_test(rel):
            continue
        text = ct.text_of(root / rel)
        m = re.search(r"^(\w+)\s*(?::[^=\n]+)?=\s*(?:\w+\.)?(Flask|FastAPI|Starlette)\(", text, re.M)
        mod = rel[:-3].replace("/", ".").removesuffix(".__init__")
        if m and m.group(2) == "Flask":
            return [py, "-m", "flask", "--app", f"{mod}:{m.group(1)}", "run", "--port", str(port), "--no-reload"], f"flask --app {mod} run"
        if m:
            return [py, "-m", "uvicorn", f"{mod}:{m.group(1)}", "--port", str(port)], f"uvicorn {mod}:{m.group(1)}"
        if f.get("main") and re.search(r"serve_forever|HTTPServer\(|\.run\(.*port|run_app|make_server\(", text):
            return [py, "-u", rel], f"python {rel}"
    if any((root / d / "index.html").is_file() for d in (".", "public", "dist", "docs", "src")):
        return None, "pages only"
    return None, ""


def _ask(port: int, path: str, host: str = "127.0.0.1", method: str = "GET", body: bytes | None = None) -> tuple[int, dict, bytes]:
    import http.client
    c = http.client.HTTPConnection(host, port, timeout=10)
    try:
        c.request(method, path, body=body, headers={"Host": f"localhost:{port}", "Accept": "text/html,*/*",
                                                    **({"Content-Type": "application/json"} if body is not None else {})})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read(2_000_000)
    finally:
        c.close()


def listening(pid: int) -> list[tuple[str, int]]:
    """(address, port) this process or one of its children listens on."""
    import psutil
    out = []
    try:
        p = psutil.Process(pid)
        for q in [p, *p.children(recursive=True)]:
            try:
                out += [(c.laddr.ip, c.laddr.port) for c in q.net_connections("tcp") if c.status == psutil.CONN_LISTEN]
            except psutil.Error:
                continue
    except psutil.Error:
        pass
    return out


def try_app(root: Path) -> list[tuple[str, bool | None, str]]:
    """Start it on a free port, ask for its pages and what they link to, and end it again."""
    from ..core import runtime
    from ..util import kill_tree
    port = free_port()
    cmd, reads = how_to_start(root, port)
    if cmd is None and not reads:
        return [("start the app", None, "there's no server or page to start; run it with code_run")]
    if cmd is None:
        return _pages_only(root)
    env = {**coding._env_for(root), "PORT": str(port), "HOST": "127.0.0.1", "BROWSER": "none", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1", "CI": "1"}
    fd, name = tempfile.mkstemp(prefix="angelic_app_", suffix=".txt")
    t0, job, p, where = time.time(), None, None, None
    try:
        with os.fdopen(fd, "wb") as out:
            p = subprocess.Popen(cmd, cwd=root, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=ct.NO_WINDOW)
        job = tie(p)
        said = lambda: re.sub(r"\x1b\[[0-9;]*m", "", Path(name).read_text(encoding="utf-8", errors="replace")).strip()
        while time.time() - t0 < 45 and p.poll() is None:
            runtime.sleep(0.25)
            got = listening(p.pid)
            if got:
                where = next((g for g in got if g[1] == port), got[0])
                break
        if where is None:
            text = said()
            taken = re.search(r"EADDRINUSE[^\n]*?:(\d{2,5})\b|port (\d{2,5})[^\n]*in use|WinError 10048|Errno 98|only one usage of each socket", text, re.I)
            if taken:
                number = int(taken.group(1) or taken.group(2) or 0)
                fixed = next((f"{r}:{i}: {x.strip()[:100]}" for r in cm.index(root) if not cm.is_test(r) for i, x in enumerate(ct.text_of(root / r).split("\n"), 1)
                              if number and re.search(rf"\b{number}\b", x) and re.search(r"port|listen|serve|run\(", x, re.I)), "")
                return [(f"it starts ({reads})", False, f"port {number or ''} is already used by {holder(number) if number else 'another program'}, which I leave alone. "
                         "The app doesn't listen to the PORT setting" + (f" ({fixed})" if fixed else "") +
                         ": let it read PORT first and keep its number as the fallback (Node: Number(process.env.PORT) || " + str(number or 3000) + ").")]
            if p.poll() is None:
                return [(f"it starts ({reads})", False, f"it runs but listens on no port after {time.time() - t0:.0f} s. It said: {text[-500:] or '(nothing)'}")]
            why = _why(text)
            hint = _hint(root, text)
            line = re.search(r"((?:file:/+)?[A-Za-z]:[^\n()\"]+?\.(?:[cm]?[jt]sx?|py))(?::|\", line )(\d+)", text)
            spot = f"\n    at {_rel(root, line.group(1))}:{line.group(2)}" if line and _rel(root, line.group(1)) else ""
            return [(f"it starts ({reads})", False, f"it ended at once with exit code {p.returncode}: {why or text[-600:] or '(it said nothing)'}{spot}"
                     + (f"\n    -> {hint}" if hint else ""))]
        other = _also_there(where[1], p.pid)
        if other:                              # Windows lets two programs share a port number: visitors get one or the other
            return [(f"it starts ({reads})", False, f"port {where[1]} is already used by {other}, which I leave alone: some visitors would reach that instead. "
                     "Let the app read the PORT setting (Node: Number(process.env.PORT) || " + str(where[1]) + ").")]
        host = "::1" if where[0] in ("::1",) else "127.0.0.1"
        rows = [(f"it starts ({reads}) and listens after {time.time() - t0:.1f} s", True, "")]
        rows += _visit(root, where[1], host, own=True)
        if where[1] != port:
            rows.append((f"it chose port {where[1]} by itself", None, "it ignores the PORT setting, so it can't start when that port is taken"))
        if p.poll() is not None:
            rows.append(("it stays up", False, f"it fell over while I asked for its pages: {_why(said()) or said()[-400:]}"))
        else:
            err = _why(said())
            if err:
                rows.append(("errors it printed while running", False, err))
        return rows
    finally:
        if p is not None and p.poll() is None:
            kill_tree(p.pid)
        if job is not None:
            job.Close()
        if p is not None:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                log.warning("the app I started (%s) is still there", p.pid)
        for _ in range(20):
            try:
                os.unlink(name)
                break
            except PermissionError:
                time.sleep(0.1)
            except OSError:
                break


def _pages_only(root: Path) -> list[tuple[str, bool | None, str]]:
    """Plain pages: served here for a moment, only to this laptop."""
    import functools
    import http.server
    import threading
    folder = next(root / d for d in (".", "public", "dist", "docs", "src") if (root / d / "index.html").is_file())

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=srv.serve_forever, name="page-check", daemon=True).start()
    try:
        return _visit(root, srv.server_address[1], "127.0.0.1", own=False)
    finally:
        srv.shutdown()
        srv.server_close()


def _private(root: Path) -> list[tuple[str, bytes]]:
    """Addresses of the project's own files that no visitor may have, each with words that prove it was really handed over."""
    out = [("/.env", b"="), ("/.git/HEAD", b"ref:"), ("/package.json", b'"name"'), ("/..%2fpackage.json", b'"name"'), ("/%2e%2e/package.json", b'"name"')]
    for f in sorted(root.glob("*"))[:200]:
        if f.is_file() and (f.suffix in (".py", ".db", ".sqlite", ".sqlite3") or f.suffix in (".js", ".mjs", ".cjs") and re.search(r"\brequire\(|createServer", ct.text_of(f))):
            out.append(("/" + f.name.replace(" ", "%20"), f.read_bytes()[:40] or b"\0"))
    return out[:15]


def _visit(root: Path, port: int, host: str, own: bool) -> list[tuple[str, bool | None, str]]:
    from urllib.parse import urljoin, urlsplit
    rows: list[tuple[str, bool | None, str]] = []
    try:
        status, heads, body = _ask(port, "/", host)
    except (OSError, ValueError) as e:
        return [("it answers", False, f"/ gave no answer: {e or type(e).__name__}")]
    is_page = "html" in heads.get("content-type", "")
    text = body.decode("utf-8", errors="replace")
    title = re.search(r"<title[^>]*>([^<]*)", text, re.I)
    rows.append((f"/ answers {status}" + (f" \"{html.unescape(title.group(1)).strip()[:60]}\"" if title else ""), status < 400 or status in (401, 403, 404) and not is_page, 
                 "" if status < 400 else f"/ answers {status}: {text[:200]}"))
    seen, dead, failing, todo, count = {"/"}, [], [], [("/", text)] if is_page else [], 0
    end = time.time() + 40
    while todo and count < 60 and time.time() < end:
        page, doc = todo.pop(0)
        doc = re.sub(r"<!--.*?-->|(<script\b[^>]*>).*?</script>", r"\1", doc, flags=re.S | re.I)
        for ref in re.findall(r"<(?:a|link|script|img|source|iframe|video|audio)\b[^>]*?\b(?:href|src)\s*=\s*[\"']([^\"']+)[\"']", doc, re.I):
            ref = html.unescape(ref.strip())
            u = urlsplit(urljoin(f"http://localhost:{port}{page}", ref))
            if u.scheme != "http" or u.hostname != "localhost" or u.port != port or not ref or ref[0] == "#" or "${" in ref or "{{" in ref:
                continue
            path = u.path + (f"?{u.query}" if u.query else "")
            if u.path in {s.split("?")[0] for s in seen} or re.search(r"log-?out|sign-?out|delete|remove", path, re.I):
                continue
            seen.add(path)
            count += 1
            try:
                st, h, b = _ask(port, path, host)
            except (OSError, ValueError) as e:
                dead.append(f"{path} (from {page}): no answer, {e}")
                continue
            if st >= 500:
                failing.append(f"{path}: {st}")
            elif st >= 400 and st not in (401, 403):
                dead.append(f"{path} (from {page}): {st}")
            elif "html" in h.get("content-type", "") and len(seen) < 25:
                todo.append((u.path, b.decode("utf-8", errors="replace")))
    if own:
        for rel, f in cm.index(root).items():
            for r in f.get("routes", []) + [d[5] for d in f["defs"] if d[5]]:
                m = re.match(r"(?:GET )?(/api/[^\s@:*<{]*|/[^\s@:*<{]*)(?:@|$)", r)
                if m and m.group(1) not in seen and not re.search(r"log-?out|sign-?out|delete|reset", r, re.I) and time.time() < end:
                    seen.add(m.group(1))
                    try:
                        st = _ask(port, m.group(1), host)[0]
                    except (OSError, ValueError):
                        st = 599
                    if st >= 500:
                        failing.append(f"{m.group(1)}: {st if st < 599 else 'no answer'}")
        for odd in ("/%", "/%E0%A4%A", "/no-such-page-angelic"):
            try:
                st = _ask(port, odd, host)[0]
                if st >= 500:
                    failing.append(f"{odd}: {st} (a wrong address must give 400 or 404)")
            except (OSError, ValueError):
                failing.append(f"{odd}: no answer (a wrong address mustn't break it)")
        open_ = []
        for secret, sign in _private(root):
            try:
                st, h, b = _ask(port, secret, host)
                if st == 200 and sign in b and "html" not in h.get("content-type", ""):
                    open_.append(secret)
            except (OSError, ValueError):
                pass
        if open_:
            rows.append(("its own files are private", False, f"anybody can download {', '.join(open_)}: serve only a public folder"))
        if is_page:
            miss = [n for n, ok in (("Content-Security-Policy", "content-security-policy" in heads),
                                    ("X-Content-Type-Options: nosniff", "x-content-type-options" in heads)) if not ok]
            if miss:
                rows.append(("security headers", None, "missing on /: " + ", ".join(miss)))
    if failing:
        rows.append(("no page fails", False, "\n".join(failing[:12])))
    if dead:
        rows.append(("every link leads somewhere", False, "\n".join(dead[:15])))
    if count:
        rows.append((f"{count - len(dead)} of {count} linked files and pages load", True if not dead else None, ""))
    return rows
