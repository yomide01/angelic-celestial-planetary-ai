"""What an action in the browser really did, worked out on the laptop from the page before and after (no model is asked).

- `snap` / `effect`: the page before and after a click, drag, key or scroll, and in words what is different: another page, a pop-up, new words,
  which part of the picture; what moves by itself all the time (an advert, water in a game) doesn't count as an effect.
- `Repeats`: remembers actions that did nothing. The same one, or nearly the same, is refused the third time.
- `loading` / `wait_ready`: is this still a loading screen? Waits for its end instead of a fixed time.
"""
from __future__ import annotations

import logging
import re
import time

log = logging.getLogger("angelic.browser")

_STATE_JS = """(() => ({u: location.href, y: Math.round(scrollY), t: document.body ? document.body.innerText : '',
  f: document.activeElement ? document.activeElement.tagName + (document.activeElement.id || '') : '',
  e: document.querySelectorAll('*').length, w: innerWidth, h: innerHeight}))()"""
# something lying over the middle of the page (a dialog, an advert): its words
_OVER_JS = """(() => { let e = document.elementFromPoint(innerWidth / 2, innerHeight / 2), top = null;
  for (; e && e !== document.body && e !== document.documentElement; e = e.parentElement) { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    if ((s.position === 'fixed' || (s.position === 'absolute' && +s.zIndex > 9)) && r.width * r.height > innerWidth * innerHeight * 0.1) top = e; }
  return top ? (top.innerText || top.getAttribute('aria-label') || top.tagName).trim().replace(/\\s+/g, ' ').slice(0, 160) : ''; })()"""
SMALL = (160, 100)                 # the page as he compares it: across, down
STEP = 14                          # a grey level apart that counts as different


def eye(b, width: int = 0, height: int = 0):
    """(a small grey picture of the page, the spot around the mouse at full size): shows changes the text doesn't tell (games, drawings,
    colours, toggles), and a mark in a small cell."""
    import cv2
    import numpy as np
    full = cv2.cvtColor(b.picture(quality=70), cv2.COLOR_RGB2GRAY)                # (Angelic's own arrow is no change)
    spot, cur = None, getattr(b, "_cur", None)
    if cur and width:
        x = int(cur[0] * full.shape[1] / width)
        y = int(cur[1] * full.shape[0] / (height or width))
        spot = full[max(0, y - 20):y + 20, max(0, x - 20):x + 20].astype(np.int16)
    return cv2.resize(full, SMALL, interpolation=cv2.INTER_AREA).astype(np.int16), spot


def snap(b, twice: bool = False) -> dict:
    """The page as it is now. twice: also find out what moves on it by itself (a tenth of a second longer)."""
    try:
        s = b.js(_STATE_JS) or {}
        if s:
            s["over"] = b.js(_OVER_JS) or ""
            s["pic"], s["spot"] = eye(b, s.get("w") or 0, s.get("h") or 0)
            if twice:
                time.sleep(0.12)
                s["alive"] = _apart(s["pic"], eye(b)[0])
        return s
    except Exception as e:
        log.debug("couldn't take the page in: %s", e)
        return {}


def _apart(a, z):
    """Where two small pictures differ, a little wider than it is (what moves by itself moves on)."""
    import cv2
    import numpy as np
    return cv2.dilate((np.abs(a - z) > STEP).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0


def where_changed(was: dict, now: dict, cur=None) -> dict | None:
    """{share: how much of the picture, box: x1, y1, x2, y2 on the 0-1000 grid, near: at the mouse?, tiny}; None = it looks the same."""
    import numpy as np
    a, z = was.get("pic"), now.get("pic")
    if a is None or z is None or a.shape != z.shape:
        return None
    diff = np.abs(a - z) > STEP
    if was.get("alive") is not None and was["alive"].mean() < 0.6:
        diff &= ~was["alive"]
    if diff.sum() < 5:
        old, new = was.get("spot"), now.get("spot")
        if old is not None and new is not None and old.shape == new.shape and was.get("y") == now.get("y") and (np.abs(old - new) > 40).sum() >= 12:
            return {"share": 0.0, "box": None, "near": True, "tiny": True}
        return None
    ys, xs = np.nonzero(diff)
    w, h = SMALL
    near = False
    if cur and now.get("w"):
        cx, cy = int(cur[0] / now["w"] * w), int(cur[1] / now["h"] * h)
        near = bool(diff[max(0, cy - 12):cy + 13, max(0, cx - 12):cx + 13].sum() >= 4)
    return {"share": float(diff.mean()), "box": tuple(int(v) for v in (xs.min() * 1000 / w, ys.min() * 1000 / h, (xs.max() + 1) * 1000 / w, (ys.max() + 1) * 1000 / h)),
            "near": near, "tiny": False}


def new_words(before: str, after: str) -> str:
    from .games import _changed_words
    return _changed_words(before, after)


def effect(b, was: dict, now: dict | None = None, did: str = "click") -> tuple[bool, str]:
    """(did it do anything?, one line for the front of the result: what it really did to the page)."""
    now = now or snap(b)
    if not was or not now:
        return True, ""
    if was.get("u") != now.get("u"):
        return True, f"[Page changed: {was.get('u')} -> {now.get('u')}]\n"
    if now.get("over") and now["over"] != was.get("over"):
        return True, f"[Something opened on top of the page: {now['over'][:140]!r}. Deal with it first (read it, or close it).]\n"
    seen = where_changed(was, now, getattr(b, "_cur", None))
    if was.get("t") != now.get("t") or abs(was.get("e", 0) - now.get("e", 0)) > 2:
        said = new_words(was.get("t") or "", now.get("t") or "")
        gone = " What lay on top is gone." if was.get("over") and not now.get("over") else ""
        return True, f"[Still at {now.get('u')}; something on the page changed{f': new: {said}' if said else ''}.{gone}]\n"
    if was.get("y") != now.get("y"):
        return True, f"[The page moved {'down' if now['y'] > was['y'] else 'up'} by {abs(now['y'] - was['y'])} pixels.]\n"
    if seen:
        if seen["tiny"]:
            where = "a little, right where the mouse is"
        elif seen["share"] > 0.55:
            where = f"almost everywhere ({seen['share']:.0%} of it): this is another screen now"
        else:
            x1, y1, x2, y2 = seen["box"]
            where = (("right where you clicked" if seen["near"] else "but not where you clicked") if did == "click" else "in one part") + \
                f" (changed area {x1}-{x2} across, {y1}-{y2} down, on the 0-1000 grid; {seen['share']:.0%} of the picture)"
        return seen["near"] or seen["share"] > 0.03, f"[Still at {now.get('u')}. The text is the same but the PICTURE of the page changed {where}.]\n"
    only = " (only what moves by itself moved on)" if was.get("alive") is not None and was["alive"].any() else ""
    return False, (f"[NOTHING HAPPENED: still at {now.get('u')}, same content{only}. That wasn't the right thing to {did}, or it does "
                   "nothing. Don't report it as done: pick the right element.]\n")


class Repeats:
    """Actions on this page that did nothing. Nearly the same = within 3% of the page (a drag: from the same spot, wherever it went)."""
    NEAR = 30

    def __init__(self):
        self.page, self.dead, self.done = "", [], []

    def _same(self, a: tuple, z: tuple) -> bool:
        if a[0] != z[0] or len(a) != len(z):
            return False
        return all(abs(p - q) <= self.NEAR if isinstance(p, (int, float)) and isinstance(q, (int, float)) else p == q for p, q in zip(a[1:], z[1:]))

    def at(self, url: str):
        url = (url or "").split("#")[0]
        if url != self.page:
            self.page, self.dead, self.done = url, [], []

    def refuse(self, act: tuple) -> str:
        """Words when this has already changed nothing twice ("" = go on)."""
        if sum(self._same(act, d) for d in self.dead) < 2:
            return ""
        tried = len({d for d in self.dead})
        more = (" Several different things did nothing here: it may be waiting for something else (still loading, an advert, a pop-up, a sign-in). "
                "If one more look gives no new idea, stop and tell the user plainly what is in the way." if tried >= 5 else "")
        return (f"NOT DONE: this same {act[0]} has already changed nothing twice, a third time won't either. Do something different: `look` and choose "
                "another element by its tag number; an element inside an embedded frame (numbers like f1-3); `scroll` to what isn't in view; close "
                f"what lies on top; `wait` if it is still loading. A game: `play_game` plays it by itself.{more}")

    def note(self, act: tuple, worked: bool) -> str:
        """Remember how it went; a warning when the same thing is done again and again."""
        self.done = [*self.done[-30:], act]
        if worked:
            self.dead = []                      # the page is different now: what did nothing before may work
        else:
            self.dead = [*self.dead[-20:], act]
        n = 0
        for d in reversed(self.done):
            if not self._same(act, d):
                break
            n += 1
        return f"[That was the same {act[0]} {n} times in a row: is it getting you closer to what was asked? If not, do something else.]\n" if n >= 5 else ""


def repeats(b) -> Repeats:
    r = getattr(b, "_repeats", None)
    if r is None:
        r = b._repeats = Repeats()
    r.at(str(b.js("location.href") or ""))
    return r


# ── looked at before it is clicked ──
def looked(b, given: bool = False) -> None:
    """Whoever decides has a picture of the page as it is now."""
    try:
        b._looked = (str(b.js("location.href") or "").split("#")[0], b.js("scrollY"), eye(b)[0], given)
    except Exception as e:
        log.debug("looked: %s", e)


def unseen(b, px: float, py: float) -> str:
    """Why a position mustn't be clicked yet: nobody has looked at this page, or it is different there now ("" = go on)."""
    import numpy as np
    url, y, pic, given = getattr(b, "_looked", None) or ("", 0, None, False)
    if str(b.js("location.href") or "").split("#")[0] != url:
        return "this page hasn't been looked at yet"
    if given:                                   # just shown because of this very rule: that look counts, even if things move on it
        b._looked = (url, y, pic, False)
        return ""
    if b.js("scrollY") != y:
        return "the page was scrolled since you looked"
    now = eye(b)[0]
    vw, vh = b.js("[innerWidth, innerHeight]") or [1200, 800]
    cx, cy = int(px / vw * SMALL[0]), int(py / vh * SMALL[1])
    part = (slice(max(0, cy - 10), cy + 11), slice(max(0, cx - 14), cx + 15))
    return "the page looks different there since you looked" if (np.abs(now[part] - pic[part]) > STEP).mean() > 0.5 else ""


# ── loading screens ──
_LOADING = re.compile(r"^\W*(loading|please wait|initiali[sz]ing|preparing|downloading|starting)\b.{0,24}$|^\s*\d{1,3}(\.\d+)? ?%\s*$", re.I | re.M)


def loading(before, now, words: str = "") -> str:
    """'blank' (one colour), 'loading' (a spinner or bar on an empty screen, or it says so), 'moving' or 'still'."""
    import numpy as np
    level = int(np.bincount(np.clip(now, 0, 255).ravel().astype(int), minlength=256).argmax())
    plain = float((np.abs(now - level) <= 10).mean())
    if plain > 0.985 and not (before is not None and (np.abs(before - now) > STEP).any()):
        return "blank"
    if words and _LOADING.search(words):
        return "loading"
    if before is None:
        return "still"
    diff = np.abs(before - now) > STEP
    if not diff.any():
        return "still"
    ys, xs = np.nonzero(diff)
    size = (xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1) / diff.size
    return "loading" if plain > 0.9 and size < 0.25 else "moving"


def wait_ready(b, most: float = 12.0, box=None) -> str:
    """Wait until the page's drawn part has finished loading; says how it looks then (see `loading`)."""
    import cv2
    import numpy as np

    from ..core import runtime
    before, good, end, how = None, 0, time.time() + most, "blank"
    while True:
        now = cv2.resize(cv2.cvtColor(b.picture(box, quality=60), cv2.COLOR_RGB2GRAY), SMALL, interpolation=cv2.INTER_AREA).astype(np.int16)
        how = loading(before, now, b.words(3000))
        good = good + 1 if how in ("still", "moving") and before is not None else 0
        before = now
        if good >= 2 or time.time() > end:
            return how
        runtime.sleep(0.25)
