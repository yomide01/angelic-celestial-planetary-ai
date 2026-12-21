"""Opening, listing and closing applications."""
from __future__ import annotations

import difflib
import json
import os
import subprocess
import time

import psutil

from ..util import run_powershell
from . import ask_if, tool

_start_apps: list[dict] | None = None
_start_apps_at = 0.0
PROTECTED = {"system", "csrss.exe", "winlogon.exe", "lsass.exe", "services.exe", "svchost.exe", "smss.exe",
             "wininit.exe", "dwm.exe", "fontdrvhost.exe", "registry", "memcompression"}
RISKY_EXT = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".msi", ".js", ".jar", ".scr", ".com", ".reg"}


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


def _match(name: str) -> tuple[dict | None, list[str]]:
    apps = start_apps()
    n = name.casefold().strip()
    for test in (lambda a: a.casefold() == n, lambda a: a.casefold().startswith(n), lambda a: n in a.casefold()):
        hits = [a for a in apps if test(a["Name"])]
        if hits:
            return min(hits, key=lambda a: len(a["Name"])), []
    close = difflib.get_close_matches(name, [a["Name"] for a in apps], n=5, cutoff=0.5)
    return None, close


@tool("open_app", "Open an application by name (anything in the Start menu: e.g. Chrome, Word, Spotify, Settings, "
      "Calculator, File Explorer).", {"name": {"type": "string"}}, ["name"])
def open_app(ctx, name: str):
    app, close = _match(name)
    if app:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"])
        return f"Opened {app['Name']}."
    try:
        os.startfile(name)  # e.g. "notepad", "calc", "msedge"
        return f"Opened {name}."
    except OSError:
        pass
    hint = f" Closest matches: {', '.join(close)}." if close else ""
    return f"I couldn't find an app called {name!r}.{hint}"


def _confirm_target(a, ctx):
    t = a.get("target", "")
    if os.path.splitext(t.split("?")[0])[1].lower() in RISKY_EXT and not t.lower().startswith("http"):
        return ask_if(ctx, "ask_before_shell_commands", f"Run the program/script {t}?")
    return None


@tool("open_target", "Open a file, folder or web address with its default program (e.g. a PDF, a folder in "
      "File Explorer, or a URL in the user's normal browser).", {"target": {"type": "string"}}, ["target"],
      confirm=_confirm_target)
def open_target(ctx, target: str):
    from .files import resolve
    t = target.strip().strip('"')
    if t.lower().startswith(("http://", "https://", "mailto:")):
        os.startfile(t)
        return f"Opened {t} in the default browser."
    p = resolve(t)
    if not p.exists():
        return f"Not found: {p}"
    os.startfile(str(p))
    return f"Opened {p}."


@tool("list_open_apps", "List the application windows that are open right now.")
def list_open_apps(ctx):
    _, out = run_powershell("Get-Process | Where-Object { $_.MainWindowTitle } | "
                            "ForEach-Object { \"$($_.ProcessName) (pid $($_.Id)): $($_.MainWindowTitle)\" }")
    return out or "No app windows are open."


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


def _procs(name: str) -> list[psutil.Process]:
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


def _windows_titled(name: str) -> list[tuple[int, int]]:
    """(hwnd, pid) of visible windows whose title contains name."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    n, out, mine = name.lower(), [], _own_tree()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(300)
            user32.GetWindowTextW(hwnd, buf, 300)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if buf.value and n in buf.value.lower() and pid.value not in mine:
                out.append((hwnd, pid.value))
        return True
    user32.EnumWindows(each, 0)
    return out


@tool("close_app", "Close one of the USER's applications by name or window title (e.g. chrome, notepad, "
      "spotify, Films & TV). Not for your own browser: close that with `browser` action hide.",
      {"name": {"type": "string"}}, ["name"],
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_closing_apps",
                                    f"Close {a.get('name')}? Unsaved work in it may be lost. "
                                    f"({len(_procs(a.get('name', '')))} matching processes)"))
def close_app(ctx, name: str):
    import re as _re
    if _re.search(r"\b(your|ur|junior'?s?|own)\b.*\bbrowser\b|^browser$", name, _re.I):
        from ..browser_pane import get_browser
        get_browser().hide()
        return "Closed my browser window."
    procs = _procs(name)
    if not procs:
        wins = _windows_titled(name)
        if wins:
            import ctypes
            for hwnd, _ in wins:
                ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: like clicking X
            return f"Closed {len(wins)} window(s) titled like {name!r}."
        return f"No running app matches {name!r}."
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    gone, alive = psutil.wait_procs(procs, timeout=5)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    return f"Closed {len(procs)} process(es) matching {name!r}."
