"""The `browser` tool: Junior's own browser window (see jarvis/browser_pane.py)."""
from __future__ import annotations

import logging
import threading
import time

from ..util import truncate
from . import ask_if, tool

log = logging.getLogger("junior.browser")


def _confirm(a, ctx):
    if a.get("action") == "type":
        enter = " and press Enter" if a.get("submit") else ""
        return ask_if(ctx, "ask_before_browser_typing",
                      f"Type {truncate(a.get('text', ''), 200)!r} into {a.get('target')} in my browser{enter}?")
    return None


def _look(ctx, b, question: str = "") -> str:
    from .helpers import helper_vision   # screenshots are described by a helper, saving the main brains
    shot = b.screenshot(marks=True)
    info = b.js("({u: location.href, t: document.title, w: innerWidth, h: innerHeight})") or {}
    answer = helper_vision(ctx,
        f"This is a screenshot ({info.get('w')}x{info.get('h')} pixels) of the web page '{info.get('t')}' "
        f"({info.get('u')}) in Junior's browser. Small yellow tags with numbers mark the clickable elements. "
        + (question or "Describe what's on it: charts (trend, prices), images, video, pop-ups, and anything the "
                       "page text alone wouldn't tell.")
        + " When pointing at something to click or type into, name its yellow tag number (e.g. 'tag 14'); "
          "only if it has no tag, give its position as x,y in pixels of this image.", shot)
    return answer


def _page(ctx, b, n: int = 3000) -> str:
    """The page as text; pages that are mostly pictures (charts, maps, video, canvas apps) get a look as well."""
    text = b.read(n)
    vis, tlen = getattr(b, "last_visual", 0), getattr(b, "last_text_len", 0)
    if vis >= 0.6 or (vis >= 0.35 and tlen < 800):
        try:
            text += "\n\nWhat the page looks like (screenshot):\n" + _look(ctx, b)
        except Exception as e:
            log.debug("auto-look failed: %s", e)
    return text


def _xy(x, y):
    return (float(x), float(y)) if x not in (None, "") and y not in (None, "") else (None, None)


@tool("browser",
      "Your own browser window (a real Edge browser with its own sign-ins; downloads go to Downloads\\Junior). "
      "Everything is done with your own mouse (a glowing pointer the user can watch) and real keyboard inside "
      "the page; move: glide the mouse to a target or x,y without clicking. "
      "open: url or search words -> page text + numbered elements (elements inside embedded frames are "
      "numbered like f1-3). read (more=true for longer text). "
      "click / double_click / right_click / hover: target = element number, visible text, or 'x,y' pixels "
      "from a look. type: target, text - typed key by key (paste=true for long text); submit=true presses Enter; "
      "drop-downs too. press: keys or combos separated by spaces (Enter, Tab, Escape, PageDown, ctrl+a, "
      "shift+Tab...). scroll: direction up/down/left/right/top/bottom, target = the panel/list/chat to scroll "
      "(default the middle of the page), amount in pixels. drag: target -> to (another element) or dx/dy pixels "
      "(sliders, maps, reordering). look: question answered from a screenshot (charts, images, layout, where to "
      "click). wait: `seconds` (max 120) or until `text` appears. watch: follow the page until something changes "
      "(`text` = wait for these words, `gone` = until these words disappear; seconds up to 1800; background=true "
      "keeps watching while you do other things and tells the user out loud when it happens). back, forward, "
      "reload, downloads, show (bring the window to the front), hide. Cookie banners and YouTube ads are handled "
      "automatically; anything else in the way (pop-ups, sign-in walls, dialogs) you deal with yourself by reading "
      "and clicking, like a person would. Act, then check the result, then decide the next step.",
      {"action": {"type": "string", "enum": ["open", "read", "click", "double_click", "right_click", "hover", "move",
                                             "type", "press", "scroll", "drag", "look", "wait", "watch", "back",
                                             "forward", "reload", "downloads", "show", "hide"]},
       "url": {"type": "string"}, "target": {"type": "string"}, "text": {"type": "string"},
       "to": {"type": "string"}, "submit": {"type": "boolean"}, "paste": {"type": "boolean"},
       "keys": {"type": "string"}, "direction": {"type": "string"}, "amount": {"type": "number"},
       "x": {"type": "number"}, "y": {"type": "number"}, "dx": {"type": "number"}, "dy": {"type": "number"},
       "question": {"type": "string"}, "more": {"type": "boolean"}, "seconds": {"type": "number"},
       "gone": {"type": "string"}, "background": {"type": "boolean"}},
      ["action"], confirm=_confirm)
def browser(ctx, action: str, url: str = "", target: str = "", text: str = "", to: str = "",
            submit: bool = False, paste: bool | None = None, keys: str = "", direction: str = "down",
            amount: float = 0, x: float | None = None, y: float | None = None, dx: float = 0, dy: float = 0,
            question: str = "", more: bool = False, seconds: float = 0, gone: str = "", background: bool = False):
    from ..browser_pane import get_browser
    b = get_browser()
    x, y = _xy(x, y)
    cancel = ctx.extra.get("cancel")
    if action == "hide":
        b.hide()
        return "Browser hidden (it keeps its pages and sign-ins)."
    if action == "wait":
        end = time.time() + min(float(seconds or (60 if text else 5)), 120)
        while time.time() < end:
            if cancel is not None and cancel.is_set():
                break
            if text and text.lower() in str(b.js("document.body ? document.body.innerText : ''") or "").lower():
                return f"'{text}' is on the page now.\n" + b.read(3000)
            time.sleep(1.0)
        return (f"Waited; '{text}' didn't appear.\n" if text else "Waited.\n") + b.read(3000)
    if action == "watch":
        secs = float(seconds or (600 if background else 60))
        if background:
            hud = ctx.extra.get("hud")
            title = b.js("document.title") or "the page"

            def run():
                try:
                    res = b.watch(secs, until=text, gone=gone)
                except Exception as e:
                    res = f"I stopped watching: {e}"
                log.info("background watch: %s", res)
                if hud is not None and not res.startswith("Watched for"):
                    hud.say(f"In my browser, on {title}: {res.splitlines()[0]}")
            threading.Thread(target=run, name="browser-watch", daemon=True).start()
            return (f"Watching '{title}' in the background for up to {int(secs)}s; I'll say it out loud when "
                    "something happens.")
        res = b.watch(secs, until=text, gone=gone, cancel=cancel)
        return res + "\n\n" + _page(ctx, b, 3000)
    b.show(activate=action == "show")
    if action == "show":
        return "The browser is in front now.\n" + b.read(1500)
    if action == "open":
        b.open(url or text or target)
        return _page(ctx, b, 4000)
    if action == "read":
        return b.read(20000 if more else 6000)
    if action in ("click", "double_click", "right_click"):
        b.click(target or text, double=action == "double_click", x=x, y=y,
                button="right" if action == "right_click" else "left")
        return _page(ctx, b, 3000)
    if action == "move":
        b.move(target or text, x=x, y=y)
        return "Mouse moved."
    if action == "hover":
        b.hover(target or text, x=x, y=y)
        return "Hovering. " + b.read(3000)
    if action == "type":
        b.type(target, text, submit=submit, paste=paste)
        return b.read(3000)
    if action == "press":
        for k in (keys or text or "Enter").replace(",", " ").split():
            b.key(k)
            time.sleep(0.08)
        b.wait_loaded(8)
        return b.read(3000)
    if action == "scroll":
        moved = b.scroll(direction or "down", int(amount or 700), target=target, x=x, y=y)
        return f"Scrolled {direction} ({moved}).\n" + _page(ctx, b, 4000)
    if action == "drag":
        b.drag(target or text, to, dx=dx, dy=dy, x=x, y=y)
        return "Dragged.\n" + _page(ctx, b, 3000)
    if action == "back":
        b.back()
        return _page(ctx, b, 3000)
    if action == "forward":
        b.forward()
        return _page(ctx, b, 3000)
    if action == "reload":
        b.reload()
        return _page(ctx, b, 3000)
    if action == "downloads":
        return b.download_status()
    if action == "look":
        return _look(ctx, b, question)
    return "Unknown browser action."
