"""Which commands may run without a question.

A list of dangerous words can always be got around: a delete can be spelled in two halves, sit in a script file or be a line of
Python. So it is the other way round here: a command runs silently when every part of it is KNOWN to be harmless. Anything else is
"unclear", and the user is asked. Nothing in this file runs anything; it only reads the text.
"""
from __future__ import annotations

import fnmatch
import re

# Harmless, or easily taken back. Quoted text has been emptied ('') before these are tried.
_ARGS = r"(?:\s+[^|;]*)?"
SAFE = re.compile(
    r"^(?:"
    r"''|-?\d[\d.\s+*/-]*|\d+\.\.\d+|"                                                      # a text or a number
    r"(?:echo|write-output|write-host)\b[^|;]*|"
    r"(?:cd|chdir|sl|set-location|push-location|pushd)\s+[^|;]+|pop-location|popd|"
    r"(?:mkdir|md)\s+[^|;]+|"
    r"(?:new-item|ni)\b(?=[^|;]*\s-(?:itemtype|type)\s+['\"]?directory\b)(?![^|;]*\s-(?:value|target)\b)[^|;]*|"
    r"(?:start-sleep|sleep)\s+(?:-s\w*\s+|-m\w*\s+)?\d+|"
    r"(?:python|py|node|npm|npx|pnpm|yarn|pip|git|dotnet|cargo|go|java|code)(?:\.exe|\.cmd)?\s+(?:--version|-v|version)|"
    r"git\s+(?:init|status|log|diff|show|add|commit|rev-parse|ls-files|remote\s+-v|remote|tag|stash(?:\s+(?:push|list|show))?|"
    r"checkout\s+-b|switch\s+-c|branch(?!\s+(?:-d|--delete)\b))\b(?![^|;]*\s--(?:output|ext-diff|exec|upload-pack|receive-pack)\b)" + _ARGS + r"|"
    r"npm\s+(?:ls|list|init\s+-y)\b" + _ARGS + r"|pip\s+(?:list|show|freeze|check)\b" + _ARGS + r"|"
    r"powercfg(?:\.exe)?(?:\s+[/-](?:waketimers|a|q|query|l|list|requests|lastwake|getactivescheme))\b(?:\s+\w+)*|"
    r"exit(?:\s+\d+)?|\$\w+\s*=\s*(?:''|-?[\d.]+)|\$\w+"
    r")$", re.I)
# The tools a programming project is built, run and tested with (from its own folder too: .venv\Scripts\python.exe)
DEV = re.compile(
    r"^(?:\.?[\\/]?(?:[\w.-]+[\\/]+)*)?(?:python|pythonw|py|node|npm|npx|pnpm|yarn|bun|deno|pip3?|uv|poetry|pytest|ruff|mypy|black|flake8|eslint|prettier|"
    r"tsc|tsx|vite|next|jest|vitest|playwright|cargo|rustc|go|dotnet|javac?|mvn|gradlew?|php|composer|ruby|bundle|flutter|dart|git|make|cmake|gcc|g\+\+|uvicorn|"
    r"flask|django-admin|streamlit)(?:\.exe|\.cmd|\.bat)?(?=\s|$)[^|;]*$", re.I)
# These print what is in a file; with a wildcard, or fed by a list of files, the file could be one that holds keys
_PRINTS = re.compile(r"^\s*\(?\s*(?:get-content|gc|cat|type|select-string|sls|format-hex|import-\w+)\b(.*)$", re.I | re.S)
_LISTS = re.compile(r"^\s*\(?\s*(?:get-childitem|gci|ls|dir|get-item|gi|resolve-path)\b", re.I)
SECRET_NAMES = (".env", "control.token", "mcp.json", "google_token.json", "google_client.json", "memory.key", "memory.vault", "private.key", "private.spare.key", "voice_mem.key", "voice_mem.vault",
                "credentials.json", "secrets.json", "secrets.yaml", "secrets.toml", "passwords.txt", "id_rsa", "id_ed25519", "server.pem", ".npmrc", ".git-credentials")
_NETWORK = re.compile(r"\b(?:ping|tracert|nslookup|pathping|test-(?:netconnection|connection|wsman)|resolve-dnsname|tnc)\b|\bwinget\s+(?:search|show)\b", re.I)
_QUOTED = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"`]|`.|\"\")*\"", re.S)
# Where a script may be going to with what it knows, or what it may be calling by a made-up name
_TRICKS = re.compile(r"[`&<>{}()@]|::|(?<![\w:\\])\\\\|\.\w+\(|\$env:\w+\s*=|\$(?!env:)\w+:", re.I)


def statements(cmd: str) -> list[list[str]] | None:
    """The command as statements, each a list of its pipe parts. None when it can't be read with certainty."""
    if "@'" in cmd or '@"' in cmd or "\x00" in cmd or "--%" in cmd:
        return None
    out, part, pipe, quote, i = [], "", [], "", 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            part += c
            if c == "`" and quote == '"' and i + 1 < len(cmd):
                part += cmd[i + 1]
                i += 1
            elif c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
            part += c
        elif c in "\u2018\u2019\u201a\u201b\u201c\u201d\u201e":           # PowerShell takes these for quotes as well
            return None
        elif cmd[i:i + 2] in ("&&", "||") or c in ";\n\r":
            out.append([*pipe, part])
            part, pipe = "", []
            i += cmd[i:i + 2] in ("&&", "||")
        elif c == "|":
            pipe.append(part)
            part = ""
        else:
            part += c
        i += 1
    if quote:
        return None
    out.append([*pipe, part])
    return [[p.strip() for p in s] for s in out if any(p.strip() for p in s)]


def bare(text: str) -> str:
    """Without what stands between quotes, except where a quoted text itself runs something: "$(...)"."""
    return _QUOTED.sub(lambda m: "''" if m.group(0)[0] == "'" or not re.search(r"\$\(|`", m.group(0)) else m.group(0), text)


def _quiet(cmd: str) -> str:
    """Without the harmless redirections (2>$null, 2>&1)."""
    return re.sub(r"[\d*]?>\s*\$null\b|\d>&\d", " ", cmd, flags=re.I)


def prints_secrets(cmd: str) -> bool:
    """Could this print a file it doesn't name (a wildcard, or whatever a list of files brings along) that holds keys?"""
    for pipe in statements(cmd) or [[cmd]]:
        for i, part in enumerate(pipe):
            m = _PRINTS.match(part)
            if not m:
                continue
            if i and any(_LISTS.match(p) for p in pipe[:i]) and not re.search(r"\s-(?:filter|include)\s+['\"]?\*\.(?!env|json|token|key|vault)\w+", " ".join(pipe[:i]), re.I):
                return True
            for word in re.findall(r"'[^']*'|\"[^\"]*\"|[^\s,]+", m.group(1)):
                name = re.split(r"[\\/]", word.strip("'\""))[-1].lower()
                if re.search(r"[*?\[]", name) and any(fnmatch.fnmatch(s, name) for s in SECRET_NAMES):
                    return True
    return False


def joined(cmd: str) -> bool:
    """A name put together from pieces ('con' + 'trol.token'), so the text doesn't show what it is about."""
    b = bare(cmd)
    return bool(re.search(r"''\s*\+|\+\s*''|-join\b|''\s*-f\b|-replace\b|\[char\]|\[string\]|\[convert\]|\$\(", b, re.I))


def on_the_network(cmd: str) -> bool:
    """A look-up that tells an outside computer what was looked up."""
    return bool(_NETWORK.search(cmd) or re.search(r"(?<![\w:])\\\\[\w.$-]+\\", cmd))


def _each(cmd: str, fits) -> bool:
    from ..tools.shell import is_read_only
    parts = statements(_quiet(cmd))
    if not parts:
        return False
    for pipe in parts:
        if is_read_only(" | ".join(pipe)):
            continue
        for i, part in enumerate(pipe):
            b = bare(part)
            if i and (is_read_only(part) or re.fullmatch(r"out-(?:null|string)(?:\s+-\w+(?:\s+\d+)?)*", part, re.I)):
                continue
            if _TRICKS.search(b) or not fits(b):
                return False
    return True


def known_safe(cmd: str) -> bool:
    """Every part of it is known to be harmless."""
    return _each(cmd, lambda b: bool(SAFE.match(b)))


def project_work(cmd: str) -> bool:
    """Only the ordinary tools of a programming project: running, testing, building, its packages."""
    return _each(cmd, lambda b: bool(SAFE.match(b) or DEV.match(b)))


def kind(cmd: str) -> tuple[str, str]:
    """(a key, what it is in words) for "the same sort of command again": running one named script or one test tool. ("", "") = only this very command."""
    parts = statements(_quiet(cmd)) or []
    named = [p for s in parts for p in s if not SAFE.match(bare(p))]
    if len(named) != 1 or not project_work(cmd):
        return "", ""
    m = re.match(r"(?:[\w.\\/-]*[\\/])?(python|py|node)(?:\.exe)?\s+(-m\s+(?:pytest|unittest)\b|(?!-)[\w.\\/-]+\.(?:py|m?js))", named[0], re.I)
    if m:
        what = f"{m.group(1).lower()} {m.group(2)}"
        return f"run:{what.lower()}", what
    m = re.match(r"(?:[\w.\\/-]*[\\/])?(pytest|npm (?:test|run [\w:-]+)|cargo (?:build|test|check)|dotnet (?:build|test))\b", named[0], re.I)
    return (f"run:{m.group(1).lower()}", m.group(1)) if m else ("", "")
