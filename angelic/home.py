"""Angelic's own home: the folder he lives in. He knows when somebody opens it, opens one of his files, or changes them.

He looks, he doesn't lock: nothing here stops, undoes or edits anything. What he does about it is his character's business (character.py):
he goes there, stands in front of it, puts up a fight, or takes fright. What he changes himself, at work, is no news to him.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

import psutil

from .config import ROOT

log = logging.getLogger("angelic.home")
MINE = (".py", ".js", ".css", ".html", ".yaml", ".toml", ".env", ".ps1", ".vbs", ".bat", ".ico")
NOT = {".git", ".venv", "data", "__pycache__", "node_modules", ".claude", ".pytest_cache", ".ruff_cache", ".vscode", "tests"}
COMMON = {"readme.md", "config.yaml", "__init__.py", "__main__.py", "app.py", ".env", "index.html", "util.py", "web.py", "files.py", "config.py"}      # names any project could have


def files(root: Path = ROOT) -> dict[str, tuple]:
    """What he is made of: every file with its date and size."""
    out: dict[str, tuple] = {}
    todo = [str(root)]
    while todo:
        try:
            for e in os.scandir(todo.pop()):
                if e.is_dir(follow_symlinks=False):
                    if e.name not in NOT:
                        todo.append(e.path)
                elif e.name.lower().endswith(MINE) or e.name == ".env":
                    s = e.stat()
                    out[os.path.relpath(e.path, root).replace("\\", "/")] = (s.st_mtime_ns, s.st_size)
        except OSError:
            continue
    return out


def _shell_folder(hwnd: int) -> str:
    import win32com.client
    shell = win32com.client.Dispatch("Shell.Application")
    wins = shell.Windows()
    for w in wins:
        try:
            if int(w.HWND) == hwnd and str(w.LocationURL).startswith("file:"):
                return os.path.normpath(unquote(urlparse(w.LocationURL).path).lstrip("/"))
        except Exception:
            continue
    return ""


def folder_in_front(hwnd: int) -> str:
    """The folder an Explorer window shows, or ""."""
    import pythoncom
    pythoncom.CoInitialize()
    try:
        return _shell_folder(hwnd)
    finally:
        # All COM wrappers inside _shell_folder are out of scope before CoUninitialize
        pythoncom.CoUninitialize()


def inside(path: str, root: Path = ROOT) -> bool:
    a, b = os.path.normcase(os.path.normpath(path or "")), os.path.normcase(str(root))
    return a == b or a.startswith(b + os.sep)


class Home:
    def __init__(self, tell, busy=lambda: False, root: Path = ROOT):
        """tell(kind, what): "near" (his folder is open), "open" (one of his files is), "changed", "gone", "left"."""
        self.tell, self.busy, self.root = tell, busy, root
        self.known = files(root)
        self.names = {Path(f).name.lower(): f for f in self.known}
        self.at, self.near_since, self.own_until = "", 0.0, time.time() + 10
        self._last = (0, "", "")

    def look(self, hwnd: int, exe: str, title: str, pid: int = 0) -> str:
        """Which part of him is in front of the user: "" (none), "folder", or a file."""
        if exe == "explorer.exe":
            key = (hwnd, title, "folder" if inside(folder_in_front(hwnd), self.root) else "")
            self._last = key
            return key[2]
        if self._last[:2] == (hwnd, title):
            return self._last[2]
        where, low = "", title.lower()
        name = next((n for n in sorted(self.names, key=len, reverse=True) if re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w-])", low)), "")
        if name and exe not in ("chrome.exe", "msedge.exe", "firefox.exe"):
            here = re.search(rf"(?<!\w){re.escape(self.root.name.lower())}(?!\w)", low) or name not in COMMON
            if not here and pid:                        # opened with a double click: the program was started with the whole path
                try:
                    here = str(self.root).lower() in " ".join(psutil.Process(pid).cmdline()).lower()
                except psutil.Error:
                    pass
            where = self.names[name] if here else ""
        self._last = (hwnd, title, where)
        return where

    def changes(self) -> tuple[list[str], list[str]]:
        """(changed or new, gone) since the last look; nothing while he is at work himself."""
        now = files(self.root)
        was, self.known = self.known, now
        self.names = {Path(f).name.lower(): f for f in now}
        if self.busy():
            self.own_until = time.time() + 20
        if time.time() < self.own_until:
            return [], []
        return [f for f in now if now[f] != was.get(f)], [f for f in was if f not in now]

    def tick(self, hwnd: int, exe: str, title: str, pid: int = 0):
        """One look, every couple of seconds."""
        at = self.look(hwnd, exe, title, pid)
        changed, gone = self.changes()
        if gone:
            self.tell("gone", gone[0] if len(gone) == 1 else f"{len(gone)} of my files", bool(at))
        elif changed:
            self.tell("changed", changed[0] if len(changed) == 1 else f"{len(changed)} of my files", bool(at))
        if at != self.at:
            was, self.at = self.at, at
            if at:
                self.near_since = self.near_since or time.time()
                self.tell("near" if at == "folder" else "open", at, True)
            elif was:
                stayed, self.near_since = time.time() - self.near_since, 0.0
                self.tell("left", f"{stayed:.0f}", False)

    def start(self, quitting=lambda: False):
        threading.Thread(target=self._run, args=(quitting,), name="home", daemon=True).start()

    def _run(self, quitting):
        import ctypes
        u, broken = ctypes.windll.user32, ""
        while not quitting():
            time.sleep(2.5)
            try:
                hwnd, pid = u.GetForegroundWindow() or 0, ctypes.c_ulong()
                u.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
                if pid.value in (0, os.getpid()):
                    continue
                title = ctypes.create_unicode_buffer(300)
                u.GetWindowTextW(ctypes.c_void_p(hwnd), title, 300)
                self.tick(hwnd, psutil.Process(pid.value).name().lower(), title.value, pid.value)
                broken = ""
            except Exception as e:
                if broken != type(e).__name__:
                    broken = type(e).__name__
                    log.exception("watching my folder")
