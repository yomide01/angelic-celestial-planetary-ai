"""Junior's browser without its window, for tests: the same class and the same code (jarvis/browser_pane.py), but the page lives in a
headless Edge that Playwright starts with a throw-away profile. Nothing appears on the screen, no mouse or keyboard is touched.

    with pages() as url, HeadlessBrowser() as b:  b.open(url("golf.html"))
"""
from __future__ import annotations

import contextlib
import functools
import http.server
import queue
import threading
import time
from pathlib import Path

from jarvis import browser_pane as bp

PAGES = Path(__file__).resolve().parent / "game_pages"


class HeadlessBrowser(bp.JuniorBrowser):
    def __init__(self, width: int = 1000, height: int = 700):      # (never the real __init__: that one opens a window)
        self.player, self.docked, self._zoomed, self.asleep = False, False, False, False
        self.form, self._cur, self.frames, self._frame_ids = object(), None, [], {}
        self.last_visual, self.last_text_len, self.last_board, self.downloads = 0.0, 0, None, []
        self.used, self.keystroke_limit, self.automation = time.time(), 400, False
        self._q: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._work, args=(width, height), daemon=True)
        self._thread.start()
        self._ui(lambda: None)

    def _work(self, width, height):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            br = pw.chromium.launch(channel="msedge", headless=True, args=bp.AWAKE.split(" ") + ["--mute-audio"])
            self.page = br.new_page(viewport={"width": width, "height": height})
            self.page.add_init_script(bp.AUTOPILOT_JS.replace("%COOKIES%", "reject"))
            self.page.add_init_script(bp.CURSOR_JS)
            self._cdp = self.page.context.new_cdp_session(self.page)
            while True:
                try:
                    job = self._q.get(timeout=0.05)
                except queue.Empty:
                    self.page.wait_for_timeout(1)              # lets Playwright see new frames and pages
                    continue
                if job is None:
                    br.close()
                    return
                fn, box, done = job
                try:
                    box["v"] = fn()
                except BaseException as e:      # noqa: BLE001 - handed back to the caller
                    box["e"] = e
                done.set()

    def _ui(self, fn):
        if threading.current_thread() is self._thread:
            return fn()
        box, done = {}, threading.Event()
        self._q.put((fn, box, done))
        if not done.wait(40):
            raise bp.BrowserError("the page took too long to respond")
        if "e" in box:
            raise box["e"]
        return box.get("v")

    def js(self, script: str, timeout: float = 30.0):
        r = self._ui(lambda: self._cdp.send("Runtime.evaluate", {"expression": script, "returnByValue": True}))
        return None if r.get("exceptionDetails") else r["result"].get("value")

    def cdp(self, method: str, params: dict | None = None, timeout: float = 30.0):
        return self._ui(lambda: self._cdp.send(method, params or {}))

    def _live_frames(self) -> list:
        return self._ui(lambda: [f for f in self.page.frames if f is not self.page.main_frame])

    def _frame_js(self, fr, script: str, timeout: float = 8.0):
        return self._ui(lambda: fr.evaluate(script))

    def open(self, text: str):
        self._ui(lambda: self.page.goto(self.to_url(text), wait_until="commit"))
        self.wait_loaded()

    def back(self):
        self._ui(lambda: self.page.go_back(wait_until="commit"))
        self.wait_loaded()

    def show(self, activate: bool = False):
        pass

    def hide(self):
        pass

    def visible(self) -> bool:
        return True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._q.put(None)
        self._thread.join(15)


@contextlib.contextmanager
def pages():
    """The test pages from a server on this laptop; url(name, other=True) = the same page as if from another site."""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(PAGES)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield lambda name, other=False: f"http://{'localhost' if other else '127.0.0.1'}:{srv.server_port}/{name}"
    finally:
        srv.shutdown()
