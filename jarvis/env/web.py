"""Playwright on Junior's own browser: accessibility snapshots with element refs, checked actions, CAPTCHA hand-off.

Junior's browser (jarvis/browser_pane.py) is a WebView2 window started with a local-only DevTools port.
Playwright attaches to it with connect_over_cdp, so the same window - with its sign-ins and the glowing pointer
the user can watch - gets Playwright's strengths:

- snapshot(): the page as an accessibility tree (roles, names, values, states) with refs like e12, inside
  iframes too (f1e3). That's what the model reads to pick what to act on.
- act(ref, ...): Playwright finds the element by ref and waits until it can really be used (attached, visible,
  stable, enabled, not covered by something else). Clicks are then made with Junior's own visible mouse at the
  element's centre; text boxes are filled and read back; drop-downs and checkboxes are set and read back.
- captcha(): spots reCAPTCHA / hCaptcha / Cloudflare / "verify you're human" checks so Junior hands them to the
  user and waits, instead of trying to get past them.

Playwright's sync API objects belong to the thread that made them, so every call runs on one worker thread.
"""
from __future__ import annotations

import logging
import queue
import re
import threading

log = logging.getLogger("junior.web")

REF = re.compile(r"^(f\d+)?e\d+$")
SECRET_FIELD = re.compile(r"cc-number|cc-csc|cc-exp|one-time-code|cvv|cvc|\botp\b|card.?number|security.?code", re.I)


class WebError(RuntimeError):
    pass


# ── one thread for everything Playwright ──
class _PwThread:
    def __init__(self):
        self.q: queue.Queue = queue.Queue()
        self.t = threading.Thread(target=self._run, name="junior-playwright", daemon=True)
        self.t.start()

    def _run(self):
        while True:
            fn, box, done = self.q.get()
            try:
                box["v"] = fn()
            except BaseException as e:   # noqa: BLE001 - handed back to the caller
                box["e"] = e
            done.set()

    def call(self, fn, timeout: float = 60.0):
        from ..core import runtime
        if threading.current_thread() is self.t:
            return fn()
        box, done = {}, threading.Event()
        self.q.put((fn, box, done))
        waited = 0.0
        while not done.wait(0.1):
            waited += 0.1
            runtime.check()
            if waited > timeout:
                raise WebError("the page didn't answer in time")
        if "e" in box:
            raise box["e"]
        return box.get("v")


_worker: _PwThread | None = None
_state: dict = {}
_lock = threading.Lock()


def _call(fn, timeout: float = 60.0):
    global _worker
    with _lock:
        if _worker is None:
            _worker = _PwThread()
    return _worker.call(fn, timeout)


def _browser_pane():
    from ..browser_pane import get_browser
    return get_browser()


def available() -> bool:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    return True


def _page():
    """The Playwright page for Junior's browser (connects, or reconnects after the window was restarted)."""
    b = _browser_pane()
    endpoint = b.debug_endpoint()
    if not endpoint:
        raise WebError("browser automation is off (config: browser.playwright) or the browser has no debug port")
    br = _state.get("browser")
    if br is None or not br.is_connected() or _state.get("endpoint") != endpoint:
        from playwright.sync_api import sync_playwright
        if _state.get("pw") is None:
            _state["pw"] = sync_playwright().start()
        br = _state["pw"].chromium.connect_over_cdp(endpoint, timeout=15000)
        # Playwright takes over downloads when it attaches; give them back to the browser window, which saves
        # them to Downloads\Junior and tracks them (browser_pane's DownloadStarting handler).
        cdp = br.new_browser_cdp_session()
        cdp.send("Browser.setDownloadBehavior", {"behavior": "default"})
        _state.update(browser=br, endpoint=endpoint, cdp=cdp)
        log.info("Playwright attached to Junior's browser at %s", endpoint)
    pages = [p for c in br.contexts for p in c.pages]
    if not pages:
        raise WebError("the browser has no page open")
    if len(pages) > 1:     # the one showing in the window is the one the browser pane navigates
        try:
            here = b.js("location.href", 5)
            pages = [p for p in pages if p.url == here] or pages
        except Exception:
            pass
    page = pages[0]
    page.set_default_timeout(8000)
    return page


# ── reading ──
def snapshot(max_chars: int = 9000) -> str:
    def run():
        page = _page()
        tree = page.aria_snapshot(mode="ai", timeout=15000)
        return page.title(), page.url, tree
    title, url, tree = _call(run)
    if len(tree) > max_chars:
        tree = tree[:max_chars] + f"\n... [{len(tree) - max_chars} more characters: snapshot with more=true]"
    return (f"Page: {title}\nURL: {url}\n\nAccessibility snapshot (act on an element by its ref, e.g. target=e12):\n"
            + tree)


INFO_JS = """el => {
  const r = el.getBoundingClientRect(); const t = (el.type || '').toLowerCase();
  return {tag: el.tagName.toLowerCase(), type: t, role: el.getAttribute('role') || '',
          id: (el.autocomplete || '') + ' ' + (el.name || '') + ' ' + (el.id || '') + ' ' +
              (el.getAttribute('aria-label') || '') + ' ' + (el.placeholder || ''),
          value: ('value' in el && t !== 'password') ? String(el.value).slice(0, 300) : null,
          checked: ('checked' in el && (t === 'checkbox' || t === 'radio')) ? el.checked :
                   (el.getAttribute('aria-checked') || el.getAttribute('aria-pressed') || null),
          expanded: el.getAttribute('aria-expanded'), selected: el.getAttribute('aria-selected'),
          disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
          text: (el.innerText || el.getAttribute('aria-label') || el.value || '').trim().slice(0, 80),
          doc: el.ownerDocument.location.href, editable: el.isContentEditable};
}"""


def _describe(info: dict) -> str:
    bits = [info.get("role") or info.get("tag") or "element"]
    if info.get("text"):
        bits.append(repr(info["text"][:60]))
    if info.get("value") is not None:
        bits.append(f"value={info['value'][:120]!r}")
    for k in ("checked", "expanded", "selected"):
        if info.get(k) not in (None, "", "null"):
            bits.append(f"{k}={info[k]}")
    if info.get("disabled"):
        bits.append("disabled")
    return " ".join(str(b) for b in bits)


def _locator(page, ref: str):
    ref = ref.strip()
    if not REF.match(ref):
        raise WebError(f"{ref!r} isn't a snapshot ref (like e12): take a snapshot first")
    return page.locator(f"aria-ref={ref}")


def _is_secret(info: dict) -> bool:
    return info.get("type") == "password" or bool(SECRET_FIELD.search(info.get("id") or ""))


def _in_captcha(info: dict) -> bool:
    return bool(CAPTCHA_SRC.search(info.get("doc") or ""))


def prepare(ref: str, action: str) -> dict:
    """Find the element, wait until it can really be used, scroll it into view; returns its state and centre."""
    def run():
        page = _page()
        loc = _locator(page, ref)
        try:
            info = loc.evaluate(INFO_JS, timeout=5000)
        except Exception as e:
            raise WebError(f"{ref} isn't on the page any more (take a new snapshot): {str(e).splitlines()[0]}")
        if _in_captcha(info):
            raise WebError("that's part of a CAPTCHA / human check: the user does those, not me")
        if action in ("fill", "type") and _is_secret(info):
            raise WebError("that's a password / card / code box: I never type those. Ask the user to type it "
                           "(the browser stays signed in afterwards).")
        if action in ("click", "double_click", "right_click", "hover", "fill", "type", "check", "uncheck"):
            try:
                loc.click(trial=True, timeout=8000)   # Playwright's checks: visible, stable, enabled, not covered
            except Exception as e:
                msg = str(e).splitlines()[0]
                if "intercepts pointer events" in str(e):
                    msg = "something is covering it (a pop-up, banner or overlay): deal with that first"
                raise WebError(f"{ref} can't be used right now: {msg}")
        box = loc.bounding_box()
        if not box:
            raise WebError(f"{ref} has no size on screen (hidden)")
        info["x"], info["y"] = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        return info
    return _call(run)


def state(ref: str) -> str:
    def run():
        return _describe(_locator(_page(), ref).evaluate(INFO_JS, timeout=4000))
    try:
        return _call(run)
    except Exception:
        return "(the element is gone now - the page changed)"


def fill(ref: str, text: str) -> str:
    """Replace the box's text and read it back."""
    def run():
        loc = _locator(_page(), ref)
        info = loc.evaluate(INFO_JS, timeout=4000)
        if _is_secret(info):
            raise WebError("that's a password / card / code box: I never type those.")
        loc.fill(text, timeout=8000)
        after = loc.evaluate(INFO_JS, timeout=4000)
        got = after.get("value") if after.get("value") is not None else after.get("text")
        return got or ""
    got = _call(run)
    if (got or "").strip() != text.strip():
        return f"Filled {ref}, but it now reads {got!r} (the page changed or limited what I typed)."
    return f"Filled {ref}; it reads back {got[:200]!r}."


def select(ref: str, option: str) -> str:
    def run():
        loc = _locator(_page(), ref)
        try:
            chosen = loc.select_option(label=option, timeout=5000)
        except Exception:
            labels = loc.evaluate("el => [...(el.options || [])].map(o => o.label)", timeout=4000) or []
            pick = next((lb for lb in labels if option.lower() in lb.lower()), None)
            if pick is None:
                raise WebError(f"no option like {option!r}; the options are: {', '.join(labels[:30])}")
            chosen = loc.select_option(label=pick, timeout=5000)
        shown = loc.evaluate("el => el.options[el.selectedIndex] ? el.options[el.selectedIndex].label : ''")
        return chosen, shown
    chosen, shown = _call(run)
    return f"Selected {shown!r} in {ref} (read back)." if chosen else f"Nothing was selected in {ref}."


def set_checked(ref: str, on: bool) -> str:
    def run():
        loc = _locator(_page(), ref)
        loc.set_checked(on, timeout=8000)
        return loc.is_checked()
    now = _call(run)
    return f"{ref} is now {'checked' if now else 'unchecked'} (read back)."


# ── CAPTCHAs ──
CAPTCHA_SRC = re.compile(r"recaptcha/(api2|enterprise)/(anchor|bframe)|hcaptcha\.com|challenges\.cloudflare\.com|"
                         r"arkoselabs|funcaptcha|captcha-delivery\.com|geo\.captcha", re.I)
CAPTCHA_JS = r"""(() => {
  const vis = f => { const r = f.getBoundingClientRect(); const s = getComputedStyle(f);
                     return r.width > 30 && r.height > 30 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const srcs = [...document.querySelectorAll('iframe')].filter(vis).map(f => f.src || '');
  const kinds = [];
  if (srcs.some(s => /recaptcha\/(api2|enterprise)\/(anchor|bframe)/.test(s) && !/size=invisible/.test(s))) kinds.push('reCAPTCHA');
  if (srcs.some(s => /hcaptcha\.com/.test(s))) kinds.push('hCaptcha');
  if (srcs.some(s => /challenges\.cloudflare\.com/.test(s)) || /^just a moment/i.test(document.title)) kinds.push('Cloudflare check');
  if (srcs.some(s => /arkoselabs|funcaptcha/.test(s))) kinds.push('Arkose puzzle');
  if (srcs.some(s => /captcha-delivery\.com|geo\.captcha/.test(s))) kinds.push('DataDome check');
  const txt = ((document.body && document.body.innerText) || '').slice(0, 6000);
  if (/verify (that )?you are (a )?human|press (&|and) hold|unusual traffic from your computer|complete the security check|are you a robot/i.test(txt)) kinds.push('human check');
  const tok = [...document.querySelectorAll('textarea[name="g-recaptcha-response"],textarea[name="h-captcha-response"],input[name="cf-turnstile-response"]')];
  const solved = tok.length > 0 && tok.every(t => (t.value || '').length > 20);
  return kinds.length ? {kinds: [...new Set(kinds)], solved: solved} : null;
})()"""


def captcha(b=None) -> dict | None:
    """{'kinds': [...], 'solved': bool} when the page shows a CAPTCHA / human check, else None."""
    b = b or _browser_pane()
    try:
        return b.js(CAPTCHA_JS, 6)
    except Exception as e:
        log.debug("captcha probe failed: %s", e)
        return None


def blocking_captcha(b=None) -> str | None:
    c = captcha(b)
    if c and not c.get("solved"):
        return " / ".join(c.get("kinds") or ["human check"])
    return None
