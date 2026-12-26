"""Opening, listing and closing applications."""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import time

import psutil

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
    close = difflib.get_close_matches(name, [a["Name"] for a in apps], n=5, cutoff=0.5)
    return None, close


def _is_window_of(w, label: str) -> bool:
    n = label.casefold()
    exe = w.process.casefold().removesuffix(".exe")
    if n == "file explorer":
        return exe == "explorer"
    return (exe == ALIASES.get(n, n.replace(" ", "")) or w.title.casefold() == n
            or w.title.casefold().endswith((f"- {n}", f"\u2014 {n}")))


_mine: dict[str, set] = {}        # app name -> windows (and programs) that appeared when Junior opened it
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
            # a page of YOUR writing is never handed to Junior to type in by accident: it gets a fresh one of its own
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


@tool("open_target", "Open a file, folder or web address with its default program (e.g. a PDF, a folder in "
      "File Explorer, or a URL in the user's normal browser).", {"target": {"type": "string"}}, ["target"],
      confirm=_confirm_target)
def open_target(ctx, target: str):
    from .files import meant, resolve
    t = target.strip().strip('"')
    if t.lower().startswith(("http://", "https://", "mailto:")):
        from ..core.orchestrator import LOCAL_URL, answers
        here = LOCAL_URL.match(t)
        if here and not answers(here.group(1), int(here.group(2) or 80)):
            return (f"Error: nothing is running at {here.group(0)}, so there's no page to open. Start the server first (code_run with "
                    "background=true) and use the address it prints.")
        os.startfile(t)
        return f"Opened {t} in the default browser."
    p = meant(resolve(t))
    if not p.exists():
        return f"Not found: {p}"
    shown = _already_showing(p)
    if shown:
        return f"{p} was already open; it's in front now ({shown!r})."
    os.startfile(str(p))
    return f"Opened {p}."


ALIASES = {"edge": "msedge", "microsoft edge": "msedge", "chrome": "chrome", "google chrome": "chrome",
           "word": "winword", "microsoft word": "winword", "excel": "excel", "powerpoint": "powerpnt",
           "vs code": "code", "vscode": "code", "visual studio code": "code", "mt5": "terminal64",
           "metatrader": "terminal64", "metatrader 5": "terminal64", "headway": "terminal64",
           "spotify": "spotify", "whatsapp": "whatsapp", "telegram": "telegram", "notepad": "notepad",
           "films & tv": "video.ui", "films and tv": "video.ui", "movies & tv": "video.ui", "photos": "photos",
           "calculator": "calculatorapp", "settings": "systemsettings", "task manager": "taskmgr"}
# Never closed: Windows itself, the web engine other apps (and Junior's own face) are drawn with, and Junior.
NEVER = PROTECTED | {"explorer.exe", "msedgewebview2.exe", "searchhost.exe", "startmenuexperiencehost.exe",
                     "shellexperiencehost.exe", "sihost.exe", "ctfmon.exe", "audiodg.exe", "conhost.exe"}


def _own_tree() -> set[int]:
    me = psutil.Process()
    pids = {me.pid}
    try:
        pids |= {p.pid for p in me.children(recursive=True)}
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
    """(hwnd, pid, title) of every visible, titled top-level window that isn't Junior's."""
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
    if re.search(r"\b(your|ur|junior'?s?|own)\b.*\bbrowser\b|^browser$", name, re.I):
        from ..browser_pane import current_browser
        b = current_browser()
        if b is not None:
            b.hide()
        return "Closed my browser window."
    procs = running(name)
    pids = {p.pid for p in procs}
    wins = [w for w in _top_windows() if (w[1] in pids if pids else name.lower() in w[2].lower())]
    if not procs and not wins:
        return f"No running app matches {name!r}."
    if force and procs:
        _end(procs)
        return f"Forced {name} to close."
    before = {h for h, _, _ in wins}
    owners = pids | {pid for _, pid, _ in wins} if pids else set()
    for h in before:
        ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)   # WM_CLOSE: the same as clicking X
    end, left = time.time() + 6, wins
    while left and time.time() < end:
        runtime.sleep(0.3)
        # anything of that app still showing: the window itself, or its "Save changes?" question
        left = [w for w in _top_windows() if w[0] in before or w[1] in owners]
    if left:
        return (f"{name} is still open: it's probably asking about unsaved work ({left[0][2][:80]!r}). Nothing was "
                "lost. Tell the user, or answer its question if they said what to do.")
    # its windows are gone (or it never had one): end what still sits in the background
    _, alive = psutil.wait_procs(procs, timeout=1.5)
    _end(alive)
    return f"Closed {name}" + (f" ({len(wins)} windows)." if len(wins) > 1 else ".")
