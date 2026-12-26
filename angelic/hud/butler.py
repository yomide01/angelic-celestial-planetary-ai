"""A butler doesn't vanish into his work: when a job takes longer than a moment he says what he is doing, now and then where he is,
and at the end what came of it. The lines are made here, without a model, so they cost nothing and are never late.

Quick jobs are left alone: their answer is there before a remark would be over.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from urllib.parse import urlparse

log = logging.getLogger("angelic.butler")
FIRST = 4.0                      # seconds before the first word about a job
GAPS = (30.0, 45.0, 60.0, 120.0)  # then a line after this long, less and less often
_DOING = {
    "web_search": "looking that up", "read_webpage": "reading a page about it", "look_at_screen": "looking at your screen", "computer": "working on the screen",
    "ui_act": "working in the app", "list_folder": "going through the folder", "find_files": "looking for the file", "scan_folder": "going through the folder",
    "read_file": "reading the file", "write_file": "writing it down", "make_document": "writing the document", "run_powershell": "working on the laptop",
    "code_project": "working on the project", "code_run": "running the code", "code_check": "testing the code", "code_agent": "writing the code", "edit_file": "changing the code",
    "install": "installing what's needed", "market": "studying the chart", "play_game": "playing the game", "game_move": "thinking about my move", "video": "working on the video",
    "blender": "working on the 3D scene", "subagents": "my helpers are on it", "eyes": "having a look", "google": "checking your Google account", "play_music": "finding the music",
}


def doing(name: str, args: dict) -> str:
    """What this action is, as he would say it; "" for the small ones nobody needs to hear about."""
    args = args or {}
    if name in ("open_app", "close_app") and args.get("name"):
        return f"{'opening' if name == 'open_app' else 'closing'} {str(args['name'])[:40]}"
    if name in ("browser", "open_target"):
        site = urlparse(str(args.get("url") or args.get("target") or "")).netloc.removeprefix("www.")
        if site and (name == "open_target" or args.get("action") == "open"):
            return f"opening {site}"
        return "working on the page" if name == "browser" else "opening it"
    return _DOING.get(name, "")


class Reporter:
    """Speaks up while a job is running. `say` takes one short sentence and may refuse it (he is listening, or it is quiet time)."""

    def __init__(self, say, title=lambda: "sir"):
        self.say, self.title = say, title
        self.now, self.told, self.at = "", "", 0.0
        self._end = threading.Event()
        self._end.set()

    @property
    def running(self) -> bool:
        return not self._end.is_set()

    def begin(self):
        self.done()
        self.now = self.told = ""
        self.at = time.time()
        self._end = end = threading.Event()
        threading.Thread(target=self._run, args=(end,), name="butler", daemon=True).start()

    def done(self):
        self._end.set()

    def on_tool(self, name: str, args: dict):
        self.now = doing(name, args) or self.now

    def heard(self):
        """Something was said about this job already (the game tool tells its own story): the next line can wait."""
        self.at = time.time()

    def line(self, first: bool) -> str:
        sir = self.title()
        sir = f", {sir}" if sir and sir != "name" else ""
        if not self.now:
            return f"One moment{sir}." if first else ""
        text = re.sub(r"^my helpers are", "My helpers are", self.now)
        what = text if text != self.now else f"I'm {text}"
        if first:
            return f"{what}{sir}."
        return f"Still on it{sir}: {what}." if self.now != self.told else f"Still on it{sir}. This one takes a while."

    def _run(self, end: threading.Event):
        n, wait = 0, FIRST
        while not end.wait(max(0.2, wait - (time.time() - self.at)) if n else wait):
            if n and time.time() - self.at < wait - 0.5:
                continue                                  # something was said meanwhile
            text = self.line(n == 0)
            if text:
                self.told = self.now
                try:
                    self.say(text)
                except Exception:
                    log.exception("couldn't say how it's going")
            self.at = time.time()
            wait = GAPS[min(n, len(GAPS) - 1)]
            n += 1
