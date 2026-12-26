"""Opening, listing and closing applications."""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import time

import psutil

from ..config import DATA
from ..core import runtime
from ..util import run_powershell
from . import ask_if, request_of, tool

_start_apps: list[dict] | None = None
_start_apps_at = 0.0
PROTECTED = {"system", "csrss.exe", "winlogon.exe", "lsass.exe", "services.exe", "svchost.exe", "smss.exe",
             "wininit.exe", "dwm.exe", "fontdrvhost.exe", "registry", "memcompression"}
RISKY_EXT = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".js", ".jar", ".scr", ".com", ".reg",
             ".lnk", ".url", ".hta", ".wsf", ".wsh", ".pif", ".cpl", ".msc", ".inf", ".py", ".pyw", ".docm", ".xlsm", ".pptm"}


def start_apps() -> list[dict]:
    """Every app in the Start menu (desktop programs and Store apps)."""
    global _start_apps, _start_apps_at
    if _start_apps is None or time.time() - _start_apps_at > 600:
        _, out = run_powershell("Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress", timeout=30)
        try:
            data = json.loads(out[out.index("["):out.rindex("]") + 1])
        except ValueError:
            data = []
        _start_apps = [d for d in data if d.get("Name") and d.get("AppID")]
        _start_apps_at = time.time()
    return _start_apps


def match(name: str) -> tuple[dict | None, list[str]]:
    apps = start_apps()
    n = name.casefold().strip()
    for test in (lambda a: a.casefold() == n, lambda a: a.casefold().startswith(n), lambda a: n in a.casefold()):
        hits = [a for a in apps if test(a["Name"])]
        if hits:
            return min(hits, key=lambda a: len(a["Name"])), []
    said = set(re.findall(r"\w+", n))                       # "Headway MT5 Terminal": every word of "Headway MT5" is in it
    whole = [a for a in apps if len(w := set(re.findall(r"\w+", a["Name"].casefold()))) >= 2 and w <= said]
    if whole:
        return max(whole, key=lambda a: len(a["Name"])), []
    close = difflib.get_close_matches(name, [a["Name"] for a in apps], n=5, cutoff=0.5)
    return None, close


def _is_window_of(w, label: str) -> bool:
    n = label.casefold()
    exe = w.process.casefold().removesuffix(".exe")
    if n == "file explorer":
        return exe == "explorer"
    return (exe == ALIASES.get(n, n.replace(" ", "")) or w.title.casefold() == n
            or w.title.casefold().endswith((f"- {n}", f"\u2014 {n}")))


_mine: dict[str, set] = {}        # app name -> windows (and programs) that appeared when Angelic opened it
WRITING = r"notepad|wordpad|word|excel|powerpoint|paint"


@tool("open_app", "Open an application by name (anything in the Start menu: e.g. Chrome, Word, Spotify, Settings, "
      "Calculator, File Explorer). If it's already open, that window comes to the front instead: don't open it again. "
      "new_window=true only when a second, fresh window is really wanted.",
      {"name": {"type": "string"}, "new_window": {"type": "boolean"}}, ["name"])
def open_app(ctx, name: str, new_window: bool | None = None):
    from . import request_of
    asked = request_of(ctx)
    if re.search(r"\balarms?\b|\bclock\b", name, re.I) and re.search(r"\b(?:wake|remind\w*|alarm|timer)\b", asked, re.I) and not re.search(r"\b(?:clock|alarms?) app|windows|alarms? (?:&|and) clock", asked, re.I):
        return "Error: they want YOU to wake or remind them, not a Windows app: use `reminder` (action add, kind alarm, when = the time). It rings by itself."
    if re.search(r"\bcamera\b", name, re.I) and re.search(r"\b(?:picture|photo|pic|selfie|snap)\b", asked, re.I):
        return "Error: you have eyes of your own: use `eyes` (action photo) for a picture of them, not the Camera app."
    if re.search(r"\brecorder\b", name, re.I) and re.search(r"\bvoices?\b", asked, re.I):
        return "Error: you learn voices through your own ears: `guest_voice` for another person, `learn_my_voice` for your owner. No recorder app is needed."
    app, close = match(name)
    if app:
        from ..env import desktop
        label = app["Name"]
        before = desktop.windows()
        mine = _mine.setdefault(label, set())
        there = [w for w in before if _is_window_of(w, label) or w.hwnd in mine or w.process in mine]
        if there and not new_window:
            # a page of YOUR writing is never handed to Angelic to type in by accident: it gets a fresh one of its own
            usable = [w for w in there if w.hwnd in mine] if new_window is None and re.search(WRITING, label, re.I) else there
            if usable:
                w = usable[0]
                desktop.focus(w)
                note = " It may still hold earlier work: new_window=true opens a fresh one." if re.search(WRITING, label, re.I) else ""
                return f"{label} was already open; it's in front now ({w.title!r}).{note}"
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"])
        old, programs = {w.hwnd for w in before}, {w.process for w in before}
        end = time.time() + 12
        while time.time() < end:              # "opened" means its window is really there
            runtime.sleep(0.25)
            new = next((w for w in desktop.windows() if w.hwnd not in old), None)
            if new is not None:
                if _is_window_of(new, label) or new.process not in programs:
                    mine.add(new.hwnd)
                    if new.process.lower() not in ("applicationframehost.exe", "explorer.exe") and not re.search(WRITING, label, re.I):
                        mine.add(new.process)
                also = f" ({len(there)} other {label} window{'s were' if len(there) > 1 else ' was'} open already.)" if there else ""
                return f"Opened {label}." + also
            front = desktop.find_window("") if desktop.windows() else None
            if front is not None and _is_window_of(front, label):
                return f"{label} is open and in front."
        return f"Started {label}, but its window hasn't appeared yet (it may still be loading): look again in a few seconds (windows list), don't open it again."
    if re.fullmatch(r"[\w .+&-]+", name) and os.path.splitext(name)[1].lower() not in RISKY_EXT - {".exe"}:
        try:
            os.startfile(name)  # e.g. "notepad", "calc", "msedge" (a path or script goes through open_target)
            return f"Opened {name}."
        except OSError:
            pass
    hint = f" Closest matches: {', '.join(close)}." if close else ""
    return f"I couldn't find an app called {name!r}.{hint}"


def _confirm_target(a, ctx):
    t = str(a.get("target") or "").strip().strip('"')
    ext = os.path.splitext(t.split("?")[0])[1].lower()
    if ext in RISKY_EXT and not t.lower().startswith(("http://", "https://", "mailto:")):
        return ask_if(ctx, "ask_before_shell_commands", f"Run the program/script {t}?")
    return None


def _explorer_hwnds_for(p) -> set[int]:
    import win32com.client
    from urllib.parse import unquote, urlparse
    hwnds = set()
    shell = win32com.client.Dispatch("Shell.Application")
    for w in shell.Windows():
        at = unquote(urlparse(str(w.LocationURL or "")).path).lstrip("/").replace("/", "\\")
        if at and os.path.normcase(at) == os.path.normcase(str(p)):
            hwnds.add(int(w.HWND))
    return hwnds


def _already_showing(p) -> str:
    """The title of the window that already shows this folder or file (brought to the front), or ""."""
    from ..env import desktop
    try:
        hwnds = set()
        if p.is_dir():
            import pythoncom
            pythoncom.CoInitialize()
            try:
                hwnds = _explorer_hwnds_for(p)
            finally:
                pythoncom.CoUninitialize()
        for w in desktop.windows():
            same = w.hwnd in hwnds if p.is_dir() else p.name.casefold() in w.title.casefold()
            # a file changed since that program started may be shown out of date there: open it afresh
            if same and (p.is_dir() or psutil.Process(w.pid).create_time() > p.stat().st_mtime) and desktop.focus(w):
                return w.title
    except Exception:
        pass
    return ""


# Programs that would run a file instead of showing it: never through `with_app`
_RUNS = re.compile(r"^(?:cmd|powershell|pwsh|wsl|bash|python\w*|node|wscript|cscript|mshta|rundll32|regsvr32|msiexec|java\w*|terminal|windows ?terminal|wt|command prompt|forfiles|explorer|regedit|schtasks|certutil|bitsadmin)$", re.I)
_VIEWERS = {"edge": "msedge", "microsoft edge": "msedge", "chrome": "chrome", "google chrome": "chrome", "firefox": "firefox", "brave": "brave", "word": "winword", "microsoft word": "winword", "wordpad": "wordpad",
            "word pad": "wordpad", "write": "wordpad", "notepad": "notepad", "note pad": "notepad", "notepad++": "notepad++", "paint": "mspaint", "excel": "excel", "powerpoint": "powerpnt", "vs code": "code", "vscode": "code",
            "visual studio code": "code", "vlc": "vlc", "acrobat": "acrord32", "adobe reader": "acrord32", "libreoffice": "soffice"}
_BROWSERS = ("msedge", "chrome", "firefox", "brave")


def _program(name: str) -> str:
    """The .exe of a program that is really installed, by the name people use for it; "" = not here."""
    import shutil
    import winreg
    n = name.lower().strip().removesuffix(".exe")
    if n in ("browser", "my browser", "default browser", "pdf reader", "pdf viewer"):
        n = "edge"
    exe = _VIEWERS.get(n, n) + ".exe"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = os.path.expandvars(winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}")).strip('"')
            if os.path.isfile(path):
                return path
        except OSError:
            pass
    return shutil.which(exe) or ""


def usual_program(ext: str) -> str:
    """The .exe that opens such files on this laptop ("" = none, or a Store app)."""
    import ctypes
    from ctypes import wintypes
    n = wintypes.DWORD(600)
    buf = ctypes.create_unicode_buffer(600)
    ok = ctypes.windll.shlwapi.AssocQueryStringW(0, 2, ext, "open", buf, ctypes.byref(n)) == 0       # ASSOCSTR_EXECUTABLE
    return os.path.basename(buf.value).lower() if ok else ""


def _what_opened(p, before: set, most: float = 7.0) -> tuple[str, str, bool]:
    """(program, window title, frozen) of the window that shows this file now; ("", "", False) = none came up."""
    import ctypes

    from ..env import desktop
    stem, end, found = p.stem.casefold(), time.time() + most, None
    while time.time() < end:
        runtime.sleep(0.4)
        wins = desktop.windows()
        found = next((w for w in wins if stem in w.title.casefold()), None) or next((w for w in wins if w.hwnd not in before and w.title and time.time() > end - most / 2), None)
        if found:
            break
    if not found:
        return "", "", False
    hung = False
    for _ in range(8):                          # it may still be loading: frozen counts only when it stays so
        hung = bool(ctypes.windll.user32.IsHungAppWindow(found.hwnd)) or "(not responding)" in found.title.lower()
        if not hung:
            break
        runtime.sleep(0.8)
    return found.process, found.title, hung


def reading_copy(p):
    """A Word document as a simple page that any browser shows, for a laptop without Word. The original stays as it is."""
    import hashlib
    import html

    import docx

    from ..config import DATA
    d, out = docx.Document(str(p)), []
    for block in d.element.body.iterchildren():
        if block.tag.endswith("}p"):
            par = docx.text.paragraph.Paragraph(block, d)
            text, style = html.escape(par.text), (par.style.name if par.style is not None else "").lower()
            if text.strip():
                h = re.match(r"(?:heading (\d)|title)", style)
                tag = f"h{min(6, int(h[1] or 1))}" if h else "p"
                out.append(f"<{tag}>{'&bull; ' if 'list' in style else ''}{text}</{tag}>")
        elif block.tag.endswith("}tbl"):
            rows = "".join("<tr>" + "".join(f"<td>{html.escape(c.text)}</td>" for c in r.cells) + "</tr>" for r in docx.table.Table(block, d).rows)
            out.append(f"<table>{rows}</table>")
    folder = DATA / "captures" / "reading"          # (cleared by the caretaker after two weeks)
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / f"{p.stem} {hashlib.sha1(str(p).encode()).hexdigest()[:6]}.html"
    page.write_text("<!doctype html><meta charset=utf-8><title>" + html.escape(p.stem) + "</title><style>body{max-width:760px;margin:40px auto;padding:0 20px;font:17px/1.6 Georgia,serif;color:#222}"
                    "table{border-collapse:collapse;margin:1em 0}td{border:1px solid #bbb;padding:6px 10px}</style>" + "\n".join(out), encoding="utf-8")
    return page


def _twin(p):
    """The same document as a PDF beside it, if there is one: "Report.docx" -> "Report.pdf"."""
    from ..reader import bones
    try:
        return next((e for e in p.parent.iterdir() if e.suffix.lower() == ".pdf" and bones(e.stem) == bones(p.stem)), None)
    except OSError:
        return None


@tool("open_target", "Open a file, folder or web address (e.g. a PDF, a folder in File Explorer, or a URL in the user's normal browser). It uses the usual program for it, or `with_app` "
      "(edge, chrome, notepad, word...) when the user names one or the usual one doesn't show the file properly. It tells you which program really opened it.",
      {"target": {"type": "string"}, "with_app": {"type": "string", "description": "program to open it with, only if needed"}}, ["target"],
      confirm=_confirm_target)
def open_target(ctx, target: str, with_app: str = ""):
    from .files import meant, resolve
    t = target.strip().strip('"')
    if t.lower().startswith(("http://", "https://", "mailto:")):
        from ..core.orchestrator import LOCAL_URL, answers
        here = LOCAL_URL.match(t)
        if here and not answers(here.group(1), int(here.group(2) or 80)):
            return (f"Error: nothing is running at {here.group(0)}, so there's no page to open. Start the server first (code_run with "
                    "background=true) and use the address it prints.")
        exe = _program(with_app) if with_app and not _RUNS.match(with_app.strip()) else ""
        if os.path.basename(exe).lower().removesuffix(".exe") in _BROWSERS:
            subprocess.Popen([exe, t])
            return f"Opened {t} in {with_app}."
        os.startfile(t)
        return f"Opened {t} in the default browser." + (f" ({with_app} isn't a browser that is installed here: tell the user.)" if with_app else "")
    p = meant(resolve(t))
    if not p.exists():
        return f"Not found: {p}"
    ext, asked, note = p.suffix.lower(), request_of(ctx), ""
    if p.is_dir() or ext in RISKY_EXT:
        shown = _already_showing(p)
        if shown:
            return f"{p} was already open; it's in front now ({shown!r})."
        os.startfile(str(p))
        return f"Opened {p}."
    exe = ""
    if with_app:
        exe = "" if _RUNS.match(re.sub(r"\.exe$", "", with_app.strip(), flags=re.I)) else _program(with_app)
        if not exe:
            return f"Error: nothing was opened. {with_app} isn't installed here, or it isn't a program for looking at files. The usual program for {ext or 'this'} files is {usual_program(ext) or 'a Windows app'}; choose another, or leave with_app out."
    word_missing = ext in (".doc", ".docx", ".odt", ".rtf") and usual_program(ext) in ("", "wordpad.exe", "openwith.exe")
    if ext != ".pdf" and (not exe and word_missing and ext != ".rtf" or re.search(r"\bpdf\b", asked, re.I)):
        pdf = _twin(p)                       # WordPad shows such a file badly or not at all, and there is a proper one
        if pdf:
            p, ext, note = pdf, ".pdf", f" (That is the PDF of the same name: {p.name} has no proper program on this laptop.)" if word_missing else " (The PDF, as asked.)"
    if not exe:
        shown = _already_showing(p)
        if shown:
            return f"{p} was already open; it's in front now ({shown!r}). If they say it isn't showing properly, open it again with another program (with_app)."
    from ..env import desktop
    before = {w.hwnd for w in desktop.windows()}
    show = p
    if ext == ".docx" and exe and os.path.basename(exe).lower().removesuffix(".exe") in _BROWSERS:
        show, note = reading_copy(p), " (As a reading copy: a browser can't show a Word file itself. The original is unchanged.)"
    if exe:
        subprocess.Popen([exe, str(show)])
    else:
        os.startfile(str(show))
    prog, title, hung = _what_opened(show, before)
    if hung and ext == ".docx" and show is p:
        edge = _program("edge")
        if edge:
            show = reading_copy(p)
            subprocess.Popen([edge, str(show)])
            return f"Opened {p} as a reading copy in Edge, because {prog} froze on it and doesn't respond (its window is still there; close_app {prog} if the user wants it gone). Layout and pictures are missing in the copy; the original is unchanged. Tell the user."
    if hung:
        return f"Error: {prog} came up for {p.name}, but it doesn't respond, so the user can't see the file. Open it with another program (with_app)."
    if not prog:
        return f"Opened {p}{note} But no window for it has come up yet: look at the screen before you say it is open."
    return f"Opened {p} in {prog} (window: {title[:90]!r}).{note}"


ALIASES = {"edge": "msedge", "microsoft edge": "msedge", "chrome": "chrome", "google chrome": "chrome",
           "word": "winword", "microsoft word": "winword", "excel": "excel", "powerpoint": "powerpnt",
           "vs code": "code", "vscode": "code", "visual studio code": "code", "mt5": "terminal64",
           "metatrader": "terminal64", "metatrader 5": "terminal64", "headway": "terminal64",
           "spotify": "spotify", "whatsapp": "whatsapp", "telegram": "telegram", "notepad": "notepad",
           "films & tv": "video.ui", "films and tv": "video.ui", "movies & tv": "video.ui", "photos": "photos",
           "calculator": "calculatorapp", "settings": "systemsettings", "task manager": "taskmgr"}
# Never closed: Windows itself, the web engine other apps (and Angelic's own face) are drawn with, and Angelic.
NEVER = PROTECTED | {"explorer.exe", "msedgewebview2.exe", "searchhost.exe", "startmenuexperiencehost.exe",
                     "shellexperiencehost.exe", "sihost.exe", "ctfmon.exe", "audiodg.exe", "conhost.exe"}


# What runs under him and is a part of him. Anything else he started ("open WordPad") is the user's program, and can be closed like any other
_PARTS = {"python.exe", "pythonw.exe", "msedgewebview2.exe", "llama-server.exe", "ffmpeg.exe", "ffplay.exe", "node.exe", "opencode.exe", "cmd.exe", "powershell.exe", "conhost.exe", "uv.exe", "git.exe"}


def _part_of_me(p: psutil.Process) -> bool:
    try:
        if p.name().lower() in _PARTS:
            return True
        return "--user-data-dir" in (line := " ".join(p.cmdline()).lower()) and ("--remote-debugging" in line or str(DATA).lower() in line)      # (his own browser)
    except psutil.Error:
        return True


def _own_tree() -> set[int]:
    me = psutil.Process()
    pids = {me.pid}
    try:
        todo = me.children()
        while todo:
            p = todo.pop()
            if _part_of_me(p):
                pids.add(p.pid)
                try:
                    todo += p.children()
                except psutil.Error:
                    pass
        pids |= {p.pid for p in me.parents()}
    except psutil.Error:
        pass
    return pids


def running(name: str) -> list[psutil.Process]:
    n = name.lower().strip().removesuffix(".exe")
    n = ALIASES.get(n, n)
    mine = _own_tree()
    exact, loose = [], []
    for p in psutil.process_iter(["name", "pid"]):
        pname = (p.info["name"] or "").lower()
        if p.info["pid"] in mine or pname in NEVER:
            continue
        base = pname.removesuffix(".exe")
        if base == n:
            exact.append(p)
        elif len(n) >= 4 and base.startswith(n):
            loose.append(p)
    return exact or loose


def _top_windows() -> list[tuple[int, int, str]]:
    """(hwnd, pid, title) of every visible, titled top-level window that isn't Angelic's."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    out, mine = [], _own_tree()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(300)
            user32.GetWindowTextW(hwnd, buf, 300)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if buf.value and pid.value not in mine:
                out.append((hwnd, pid.value, buf.value))
        return True
    user32.EnumWindows(each, 0)
    return out


def _end(procs: list[psutil.Process]) -> None:
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=4)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass


# File Explorer is part of Windows' own program (it draws the taskbar and the desktop too): only its folder windows can be closed
EXPLORER = re.compile(r"\W*(?:(?:the|that|this|my|windows|file|files)\s+)*explorer(?:\.exe)?(?:\s+windows?)?\W*|\W*(?:the |my )?file manager\W*", re.I)
_ONE = re.compile(r"\b(?:that|this|the|one|current)\b[^.,;]{0,30}\bwindow\b(?!s)", re.I)
_ALL = re.compile(r"\b(?:all|every\w*|both|each|windows)\b(?! explorer)", re.I)


def _win_class(hwnd: int) -> str:
    import ctypes
    buf = ctypes.create_unicode_buffer(128)
    ctypes.windll.user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _folder_windows() -> list[tuple[int, int, str]]:
    """File Explorer's open folder windows, front first (never the desktop or the taskbar)."""
    return [w for w in _top_windows() if _win_class(w[0]) in ("CabinetWClass", "ExploreWClass")]


def _post_close(hwnd: int) -> None:
    import ctypes
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE: the same as clicking X


def _titles(wins: list) -> str:
    return "; ".join(repr(w[2][:60]) for w in wins[:5]) + (f" and {len(wins) - 5} more" if len(wins) > 5 else "")


def _close_folders(asked: str) -> str:
    """Close File Explorer: the one they mean ("that window"), or every folder window. It counts as closed when the windows are gone."""
    wins = _folder_windows()
    if not wins:
        return "No File Explorer window is open."
    mean = wins[:1] if _ONE.search(asked) and not _ALL.search(asked) else wins
    for h, _, _ in mean:
        _post_close(h)
    ids, end = {w[0] for w in mean}, time.time() + 3
    while True:
        now = _folder_windows()
        left = [w for w in now if w[0] in ids]
        if not left or time.time() > end:
            break
        runtime.sleep(0.2)
    others = [w for w in now if w[0] not in ids]
    if left:
        return f"File Explorer is still open: {_titles(left)} didn't close when asked. Tell the user; don't say it is closed."
    if others:
        return f"I closed the File Explorer window {_titles(mean)}. {len(others)} other File Explorer window{'s are' if len(others) > 1 else ' is'} still open: {_titles(others)}."
    return "Closed File Explorer" + (f" ({len(mean)} windows)." if len(mean) > 1 else ".")


@tool("close_app", "Close one of the USER's applications by name or window title (e.g. chrome, notepad, "
      "spotify, Films & TV). It closes the normal way, so an app with unsaved work asks about saving: then tell the "
      "user. force=true only if they say to discard the work. Not for your own browser (`browser` hide), and never for yourself: "
      "\"switch yourself off\", \"close your application\" is `self_control` quit.",
      {"name": {"type": "string"}, "force": {"type": "boolean"}}, ["name"],
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_closing_apps", f"Close {a.get('name')}?"))
def close_app(ctx, name: str, force: bool = False):
    import ctypes

    from .. import leave
    from ..core import runtime
    asked = request_of(ctx)
    act = leave.asked(asked)
    if leave.is_me(name) or act:                         # they mean HIM; the app in front has nothing to do with it
        from .selftools import self_control
        return self_control(ctx, act or "quit")
    if not leave.named(name, asked):
        return f"Error: nothing was closed. The user didn't ask to close {name}. If the job really needs it, ask them first."
    if re.search(r"\b(your|ur|angelic'?s?|own)\b.*\bbrowser\b|^browser$", name, re.I):
        from ..browser_pane import current_browser
        b = current_browser()
        if b is None or not (b.docked or b.visible()):
            return "My own browser window isn't open, so nothing was closed. If they mean Chrome, Edge or another browser of theirs, close that one by its name."
        b.hide()
        end = time.time() + 2
        while b.visible() and time.time() < end:
            runtime.sleep(0.1)
        return "My browser window is still open: it didn't close when asked." if b.visible() else "Closed my browser window."
    if EXPLORER.fullmatch(name):
        return _close_folders(asked)
    procs = running(name)
    pids = {p.pid for p in procs}
    wins = [w for w in _top_windows() if (w[1] in pids if pids else name.lower() in w[2].lower())
            and _win_class(w[0]) not in ("Progman", "WorkerW", "Shell_TrayWnd")]          # (the desktop itself: closing that asks to shut Windows down)
    if not procs and not wins:
        return f"No running app matches {name!r}."
    if force and procs:
        _end(procs)
        if [p for p in procs if p.is_running()]:
            return f"{name} is still open: Windows didn't let me end it (it may run as administrator). Tell the user."
        return f"Forced {name} to close."
    before = {h for h, _, _ in wins}
    owners = pids | {pid for _, pid, _ in wins} if pids else set()
    for h in before:
        _post_close(h)

    def showing() -> list:
        # anything of that app still showing: the window itself, or its "Save changes?" question
        return [w for w in _top_windows() if w[0] in before or w[1] in owners or user32.GetWindow(w[0], 4) in before]
    user32 = ctypes.windll.user32
    end, left = time.time() + 6, wins
    while left and time.time() < end:
        runtime.sleep(0.3)
        left = showing()
    if left:
        # a question of its own (a new window), or a window that can't be used until its question is answered
        asks = [w for w in left if w[0] not in before] or [w for w in left if not user32.IsWindowEnabled(w[0])]
        why = f"it is asking something first, probably whether to save changes ({_titles(asks)})" if asks else \
            f"I asked it to close and it didn't ({_titles(left)}); it may be asking about unsaved work inside its window"
        return f"{name} is still open: {why}. Nothing was lost. Tell the user, or answer its question if they said what to do."
    # its windows are gone (or it never had one): end what still sits in the background
    _, alive = psutil.wait_procs(procs, timeout=1.5)
    _end(alive)
    again = [w for w in _top_windows() if w[1] in {p.pid for p in running(name)}] if pids else []       # (some programs start themselves again)
    if again:
        return f"{name} is still open: its window closed, but another one is there ({_titles(again)}). Tell the user."
    return f"Closed {name}" + (f" ({len(wins)} windows)." if len(wins) > 1 else ".")
