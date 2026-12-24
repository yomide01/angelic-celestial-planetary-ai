"""Source files as they really are: their encoding and line endings are kept, writing is whole or not at all, and a change is
checked for syntax without starting anything of the project's."""
from __future__ import annotations

import ast
import codecs
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

NO_WINDOW = 0x08000000
SOURCE = {".py", ".pyw", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx", ".html", ".htm", ".css", ".vue", ".svelte", ".sql"}
SCRIPT = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx"}
_BROWSER_PROFILE = {"Last Version", "Local State", "DevToolsActivePort", "First Run"}


def walk(root: Path, exts: set[str] | None = None, limit: int = 5000) -> list[Path]:
    """The project's own files. Generated folders are not entered at all, nor the browser profiles that test runs leave behind."""
    from .coding import SKIP_DIRS
    out: list[Path] = []
    for here, dirs, files in os.walk(root):
        if _BROWSER_PROFILE & set(files):
            dirs[:] = []
            continue
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info"))
        for f in sorted(files):
            if exts is None or os.path.splitext(f)[1].lower() in exts:
                out.append(Path(here) / f)
                if len(out) >= limit:
                    return out
    return out


class NotText(ValueError):
    pass


def decode(raw: bytes) -> tuple[str, str]:
    """(text with its own line endings, encoding)."""
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")):
        if raw.startswith(bom):
            return raw[len(bom):].decode(enc.replace("-sig", "")), enc
    if b"\0" in raw[:8000]:
        raise NotText("it isn't a text file")
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="surrogateescape"), "cp1252"


def encode(text: str, enc: str) -> bytes:
    if enc == "utf-8-sig":
        return codecs.BOM_UTF8 + text.encode("utf-8")
    if enc == "utf-16-le":
        return codecs.BOM_UTF16_LE + text.encode(enc)
    if enc == "utf-16-be":
        return codecs.BOM_UTF16_BE + text.encode(enc)
    return text.encode(enc, errors="surrogateescape" if enc == "cp1252" else "strict")


def plain(text: str) -> str:
    return text.replace("\r\n", "\n")


def text_of(p: Path) -> str:
    """For looking and searching: plain line ends, "" when it can't be read as text."""
    try:
        return plain(decode(p.read_bytes())[0])
    except (OSError, UnicodeError, NotText):
        return ""


def with_old_ends(old: str, new: str) -> str:
    """`new` (plain line ends) written the way `old` is: every line that was there keeps its own ending, new ones get the
    file's usual one. A mixed file stays mixed: a small change must show as a small change."""
    if "\r\n" not in old:
        return new
    a, b = old.split("\n"), new.split("\n")
    crlf = sum(x.endswith("\r") for x in a) * 2 > len(a) - 1
    if crlf and all(x.endswith("\r") for x in a[:-1]):
        return "\r\n".join(b)
    start = 0
    while start < min(len(a), len(b)) - 1 and a[start].rstrip("\r") == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start - 1 and a[-1 - end].rstrip("\r") == b[-1 - end]:
        end += 1
    cr = "\r" if crlf else ""
    middle = [x + cr for x in b[start:len(b) - end]]
    if end == 0 and middle:
        middle[-1] = middle[-1].removesuffix("\r")        # the last line has no line end
    return "\n".join(a[:start] + middle + (a[len(a) - end:] if end else []))


def write_whole(p: Path, raw: bytes):
    """Whole or not at all: a crash or a full disk leaves the old file."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        tmp.write_bytes(raw)
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


# ── syntax ──
# One node process reads every file (starting node per file took half a second each). JSX can't be checked without packages.
_NODE = r"""
const vm=require('vm'),M=require('module'),fs=require('fs');
const out=[];
for(const f of JSON.parse(fs.readFileSync(0,'utf8'))){
  let src; try{src=fs.readFileSync(f,'utf8').replace(/^\uFEFF/,'').replace(/^#!.*/,'');}catch(e){continue}
  const say=(e,ln)=>out.push({file:f,line:ln||Number((/:(\d+)(?:\n|$|:)/.exec((e.stack||'').split('\n').slice(0,1).join(''))||[])[1])||0,error:e.message.split('\n')[0]});
  if(/\.[mc]?ts$/.test(f)){
    if(!M.stripTypeScriptTypes){continue}
    try{src=M.stripTypeScriptTypes(src,{mode:'transform'});}
    catch(e){const m=/\n?.*?:(\d+)(?::\d+)?\]?/.exec(e.snippet||e.message||'');say(e,m?Number(m[1]):0);continue}
  }
  try{new vm.Script('(function(exports,require,module,__filename,__dirname){'+src+'\n})',{filename:f});}
  catch(e){
    if(f.endsWith('.cjs')){say(e);continue}
    try{new vm.SourceTextModule(src,{identifier:f});}
    catch(e2){ say(/^\s*(import|export)\b/m.test(src)?e2:e); }
  }
}
console.log(JSON.stringify(out));
"""


def node_errors(files: list[Path]) -> list[dict] | None:
    """[{file, line, error}] of the JavaScript / TypeScript files, None when there is no node to ask."""
    node = shutil.which("node")
    files = [f for f in files if f.suffix.lower() in (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")]
    if not files:
        return []
    if not node:
        return None
    from ..core.redact import without_keys
    try:
        r = subprocess.run([node, "--no-warnings", "--experimental-vm-modules", "-e", _NODE], input=json.dumps([str(f) for f in files]),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, creationflags=NO_WINDOW,
                           env={k: v for k, v in without_keys().items() if k.upper() != "NODE_OPTIONS"})
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _blanked(text: str) -> str:
    """CSS / script text without strings and comments, same length: for counting brackets."""
    return re.sub(r"/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


def _html_error(text: str) -> tuple[int, str] | None:
    from html.parser import HTMLParser
    must = {"script", "style", "div", "form", "table", "ul", "ol", "main", "section", "header", "footer", "nav", "button", "select", "a", "h1", "h2"}

    class P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.open: list[tuple[str, int]] = []
            self.bad: tuple[int, str] | None = None

        def handle_starttag(self, tag, attrs):
            if tag in must:
                self.open.append((tag, self.getpos()[0]))

        def handle_endtag(self, tag):
            if tag not in must or self.bad:
                return
            if self.open and self.open[-1][0] == tag:
                self.open.pop()
            elif any(t == tag for t, _ in self.open):
                t, ln = self.open[-1]
                self.bad = (ln, f"<{t}> opened here is never closed (</{tag}> comes first on line {self.getpos()[0]})")
            else:
                self.bad = (self.getpos()[0], f"</{tag}> closes nothing")
    p = P()
    p.feed(text)
    p.close()
    return p.bad or ((p.open[-1][1], f"<{p.open[-1][0]}> is never closed") if p.open else None)


def syntax_error(p: Path, text: str | None = None) -> tuple[int, str] | None:
    """(line, what's wrong) in one file, None when it's fine or can't be checked. Nothing of the project is run."""
    ext = p.suffix.lower()
    text = text_of(p) if text is None else plain(text)
    try:
        if ext in (".py", ".pyw"):
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(text, str(p), "exec", ast.PyCF_ONLY_AST)
                compile(text, str(p), "exec", dont_inherit=True)      # "return outside function" and the like
        elif ext == ".json" and p.name not in ("tsconfig.json", "jsconfig.json") and not p.name.endswith(".code-workspace"):
            if text.strip():
                json.loads(text)
        elif ext == ".toml":
            import tomllib
            tomllib.loads(text)
        elif ext in (".yaml", ".yml"):
            import yaml
            for _ in yaml.parse(text):
                pass
        elif ext in (".html", ".htm"):
            return _html_error(text)
        elif ext == ".css":
            depth, bare = 0, _blanked(text)
            for i, line in enumerate(bare.split("\n"), 1):
                for c in line:
                    depth += (c == "{") - (c == "}")
                    if depth < 0:
                        return i, "} closes nothing"
            if depth:
                return bare.count("\n") + 1, f"{depth} {{ never closed"
        elif ext in SCRIPT and p.is_file():
            bad = node_errors([p])
            return (bad[0]["line"], bad[0]["error"]) if bad else None
    except SyntaxError as e:
        return e.lineno or 0, e.msg or "syntax error"
    except (ValueError, RecursionError) as e:                       # json, toml, null bytes in Python
        m = re.search(r"line (\d+)", str(e))
        return int(m.group(1)) if m else 0, str(e)[:200]
    except Exception as e:                                          # yaml's own error
        mark = getattr(e, "problem_mark", None)
        return (mark.line + 1 if mark else 0), str(getattr(e, "problem", e))[:200]
    return None


def checkable(p: Path) -> bool:
    return p.suffix.lower() in {".py", ".pyw", ".json", ".toml", ".yaml", ".yml", ".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}


def numbered(lines: list[str], first: int, last: int, mark: int = 0) -> str:
    """Lines first..last (from 1), with their numbers."""
    first, last = max(1, first), min(len(lines), last)
    return "\n".join(f"{'>' if i == mark else ' '}{i:5} {lines[i - 1][:220]}" for i in range(first, last + 1))
