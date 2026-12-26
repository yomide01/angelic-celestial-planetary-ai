"""The hands inside Angelic's own browser: accessibility snapshots with element refs, checked actions, CAPTCHA hand-off.

Everything goes through the DevTools calls WebView2 offers inside this program (AngelicBrowser.cdp). No port is opened, so
no other program on this laptop can steer the signed-in browser through one.

- snapshot(): the page as an accessibility tree (roles, names, values, states) with refs like e12, inside
  iframes too (f1e3). That's what the model reads to pick what to act on.
- prepare(ref, ...): finds the element by ref and waits until it can really be used (attached, visible, stable, enabled,
  not covered by something else). Clicks are then made with Angelic's own visible mouse at the checked spot;
  text boxes are filled and read back; drop-downs and checkboxes are set and read back.
- captcha(): spots reCAPTCHA / hCaptcha / Cloudflare / "verify you're human" checks so Angelic hands them to the
  user and waits, instead of trying to get past them.

The part that reads the tree and checks elements is Playwright's own page script (web_injected.js, from Playwright 1.66.1,
Apache License 2.0). It runs in a separate script world of each frame, which the page itself can't see or change.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("angelic.web")

REF = re.compile(r"^(f\d+)?e\d+$")
SECRET_FIELD = re.compile(r"cc-number|cc-csc|cc-exp|one-time-code|cvv|cvc|\botp\b|card.?number|security.?code", re.I)
SCRIPT = Path(__file__).with_name("web_injected.js")
MOST_FRAMES = 40                 # frames read in one snapshot


class WebError(RuntimeError):
    pass


class _Moved(WebError):
    """The document went away while it was being asked (the page is moving on): ask again."""


# What Angelic keeps in his own script world of each frame. `own`: the <iframe> elements of the frames below this one, by number.
HANDS_JS = r"""
  const inj = new (module.exports.InjectedScript())(globalThis, {isUnderTest: false, sdkLanguage: 'python', frameSeq: %d,
    testIdAttributeName: 'data-testid', stableRafCount: 1, browserName: 'chromium', shouldPrependErrorPrefix: false,
    isUtilityWorld: true, customEngines: []});
  const later = (ms, v) => new Promise(done => setTimeout(() => done(v), ms));
  globalThis.__hands = {
    own: {},
    find: ref => inj.querySelectorAll(inj.parseSelector('aria-ref=' + ref), document)[0] || null,
    tree() {
      const root = document.querySelector('body,frameset') || document.documentElement;
      if (!root) return null;
      const s = inj.ariaSnapshotJSON(root, {mode: 'ai'});
      return {json: s.json, base: s.baseURI, frames: s.iframeRefs.filter(r => r in s.iframeDepths)};
    },
    yaml: json => renderAriaSnapshotAsYaml(json),
    async states(el, states) {
      const bad = await inj.checkElementStates(el, states, true);
      return !bad ? '' : bad === 'error:notconnected' ? 'gone' : bad.missingState;
    },
    // can it be pressed now, and where? {why} or {x, y} in this frame's own pixels
    async spot(ref, turn) {
      const el = this.find(ref); if (!el) return {why: 'gone'};
      const bad = await this.states(el, ['visible', 'enabled', 'non-inert']) ||
        await Promise.race([this.states(el, ['stable']), later(1500, '')]);      // (a page that isn't painted has no "stable")
      if (bad) return {why: bad};
      if (!turn) el.scrollIntoViewIfNeeded(true);
      else { const at = ['end', 'center', 'start'][(turn - 1) %% 3]; el.scrollIntoView({block: at, inline: at, behavior: 'instant'}); }
      for (const r of el.getClientRects()) {
        const l = Math.max(0, r.left), t = Math.max(0, r.top), w = Math.min(innerWidth, r.right) - l, h = Math.min(innerHeight, r.bottom) - t;
        if (w <= 0 || h <= 0 || w * h < 1) continue;
        const p = {x: l + w / 2, y: t + h / 2}, hit = inj.expectHitTarget(p, inj.retarget(el, 'button-link'));
        return hit === 'done' ? p : {why: 'covered', by: hit.hitTargetDescription};
      }
      return {why: 'in view'};
    },
    // a spot inside frame n, in the pixels of this frame (which holds it)
    lift(n, x, y) {
      const el = this.own[n]; if (!el || !el.isConnected) return {why: 'gone'};
      const at = () => { const r = el.getBoundingClientRect(), s = getComputedStyle(el), k = el.offsetWidth ? r.width / el.offsetWidth : 1;
        return {x: r.left + k * (el.clientLeft + parseFloat(s.paddingLeft) + x), y: r.top + k * (el.clientTop + parseFloat(s.paddingTop) + y)}; };
      const out = p => p.x < 0 || p.y < 0 || p.x >= innerWidth || p.y >= innerHeight;
      let p = at();
      if (out(p)) { scrollBy({left: p.x - innerWidth / 2, top: p.y - innerHeight / 2, behavior: 'instant'}); p = at(); }
      if (out(p)) return {why: 'in view'};
      const hit = inj.expectHitTarget(p, el);
      return hit === 'done' ? p : {why: 'covered', by: hit.hitTargetDescription};
    },
    async fill(ref, text) {
      const el = this.find(ref); if (!el) return 'gone';
      return await this.states(el, ['visible', 'enabled', 'editable', 'non-inert']) || inj.fill(el, text);
    },
    async pick(ref, label) {
      const el = this.find(ref); if (!el) return 'gone';
      return await this.states(el, ['visible', 'enabled', 'non-inert']) || inj.selectOptions(el, [{label}]);
    },
    checked(ref) {
      const el = this.find(ref); if (!el) return null;
      const s = inj.elementState(el, 'checked');
      return {on: s.matches, radio: !!s.isRadio};
    },
  };
"""


class _Frames:
    """The frames of one browser window, by the number in their refs (0 = the page itself), and how to reach each."""

    def __init__(self, b):
        self.b = b
        self.ids: dict[str, int] = {}              # DevTools' frame id -> number
        self.at: dict[int, tuple[str, int]] = {}   # number -> (frame id, number of the frame that holds it)
        self.sessions: dict[str, str] = {}         # frames of another site live in a process of their own: frame id -> session
        self.lock = threading.RLock()
        self._awake("")

    def _awake(self, session: str):
        """Pages think they have the keyboard while the user works in another window: their menus stay open, their timers run."""
        try:
            self.b.cdp("Emulation.setFocusEmulationEnabled", {"enabled": True}, 8, session)
        except Exception as e:
            self._stopped(e)
            log.debug("focus: %s", e)

    def _world(self, n: int) -> tuple[str, int]:
        """(session, script world) of a frame, with Angelic's hands in it."""
        if n == 0:
            fid, tries = self.b.cdp("Page.getFrameTree")["frameTree"]["frame"]["id"], [""]
        else:
            if n not in self.at:
                raise WebError("that frame is gone (take a new snapshot)")
            fid, holder = self.at[n]
            tries = list(dict.fromkeys(["", *([self.sessions[self.at[holder][0]]] if holder and self.at[holder][0] in self.sessions else []),
                                        *([self.sessions[fid]] if fid in self.sessions else [])]))
        for session in [*tries, None]:
            try:
                if session is None:                # not reachable from the page's own process: its own session
                    if n == 0:
                        break
                    session = self.b.cdp("Target.attachToTarget", {"targetId": fid, "flatten": True}, 8)["sessionId"]
                    self.sessions[fid] = session
                    self._awake(session)
                world = self.b.cdp("Page.createIsolatedWorld", {"frameId": fid, "worldName": "angelic"}, 8, session)["executionContextId"]
            except Exception as e:
                self._stopped(e)
                log.debug("frame %s through %r: %s", n, session, e)
                continue
            if not self._eval(session, world, "typeof __hands === 'object'"):
                self._eval(session, world, "(() => { const module = {};\n" + SCRIPT.read_text(encoding="utf-8") + HANDS_JS % n + "})()")
            return session, world
        raise _Moved("that frame can't be reached now (take a new snapshot)")

    @staticmethod
    def _stopped(e: Exception):
        """The user's "stop" is not an error of the page: it goes through."""
        from ..core import runtime
        if isinstance(e, runtime.Cancelled):
            raise e

    def _eval(self, session: str, world: int, js: str, timeout: float = 15.0, value: bool = True):
        try:
            r = self.b.cdp("Runtime.evaluate", {"expression": js, "contextId": world, "awaitPromise": True, "returnByValue": value,
                                                "userGesture": True}, timeout, session)
        except Exception as e:
            self._stopped(e)
            raise _Moved(f"the page moved on or didn't answer: {str(e).splitlines()[0] if str(e) else 'no answer'}")
        bad = r.get("exceptionDetails")
        if bad:
            raise WebError(((bad.get("exception") or {}).get("description") or bad.get("text") or "failed").splitlines()[0])
        return r["result"].get("value") if value else r["result"].get("objectId")

    def ask(self, n: int, js: str, timeout: float = 15.0):
        """Run `js` in Angelic's world of frame n."""
        with self.lock:
            where = self._world(n)
        return self._eval(*where, js, timeout)

    def below(self, n: int, ref: str) -> int | None:
        """The number of the frame shown by the <iframe> `ref` of frame n (known from now on)."""
        session, world = self._world(n)
        el = self._eval(session, world, f"__hands.find({json.dumps(ref)})", value=False)
        if not el:
            return None
        fid = self.b.cdp("DOM.describeNode", {"objectId": el}, 8, session)["node"].get("frameId")
        if not fid:
            return None
        m = self.ids.setdefault(fid, len(self.ids) + 1)
        self.at[m] = (fid, n)
        self._eval(session, world, f"void (__hands.own[{m}] = __hands.find({json.dumps(ref)}))")
        return m

    def tree(self, n: int, room: list) -> dict:
        """The accessibility tree of a frame, with the trees of the frames in it hung where they belong."""
        t = self.ask(n, "__hands.tree()")
        if t is None:
            raise _Moved("the page has nothing on it yet")
        inside = {}
        for ref in t["frames"]:
            if room[0] <= 0:
                break
            room[0] -= 1
            try:
                m = self.below(n, ref)
                if m is not None:
                    inside[ref] = self.tree(m, room)
            except Exception as e:                 # a frame that is still loading, or gone: the rest is still worth reading
                self._stopped(e)
                log.debug("frame %s of %s not read: %s", ref, n, e)

        def hang(node):
            if not isinstance(node, dict):
                return
            sub = inside.get(node.get("ref")) if node.get("role") == "iframe" else None
            if sub is None:
                for k in node.get("children") or []:
                    hang(k)
                return
            node["baseURI"] = sub["base"]
            if sub["json"]:
                node.pop("text", None)
                node["children"] = sub["json"]
        for node in t["json"]:
            hang(node)
        return t


def _here() -> _Frames:
    from ..browser_pane import get_browser
    b = get_browser()
    if getattr(b, "_frames_by_ref", None) is None:
        b._frames_by_ref = _Frames(b)
    return b._frames_by_ref


def _again(fn, seconds: float):
    """fn() until it works: a page on its way to another one is asked again."""
    from ..core import runtime
    end = time.time() + seconds
    while True:
        try:
            return fn()
        except _Moved:
            if time.time() > end:
                raise
        runtime.sleep(0.3)


# ── reading ──
def snapshot(max_chars: int = 9000) -> str:
    f = _here()

    def read():
        t = f.tree(0, [MOST_FRAMES])
        return f.ask(0, f"[document.title, location.href, __hands.yaml({json.dumps(t['json'])})]")
    title, url, tree = _again(read, 15)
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


def _frame_of(ref: str) -> tuple[int, str]:
    """(number of the frame, the ref as it goes into a script)."""
    ref = ref.strip()
    if not REF.match(ref):
        raise WebError(f"{ref!r} isn't a snapshot ref (like e12): take a snapshot first")
    return int(ref[1:ref.index("e")]) if ref.startswith("f") else 0, json.dumps(ref)


def _info(ref: str) -> dict:
    n, r = _frame_of(ref)
    info = _here().ask(n, f"(el => el && ({INFO_JS})(el))(__hands.find({r}))", 6)
    if not info:
        raise WebError(f"{ref} isn't on the page any more (take a new snapshot)")
    return info


def _is_secret(info: dict) -> bool:
    return info.get("type") == "password" or bool(SECRET_FIELD.search(info.get("id") or ""))


def _in_captcha(info: dict) -> bool:
    return bool(CAPTCHA_SRC.search(info.get("doc") or ""))


def _why(ref: str, got: dict) -> str:
    why = got.get("why")
    if why == "gone":
        return f"{ref} isn't on the page any more (take a new snapshot)"
    said = {"covered": f"something is covering it ({(got.get('by') or '')[:80]}; a pop-up, banner or overlay): deal with that first",
            "stable": "it keeps moving", "non-inert": "the page has switched it off (is a dialog open?)"}.get(why, f"it is not {why}")
    return f"{ref} can't be used right now: {said}"


def _until(ref: str, ask, seconds: float):
    """ask(turn) until it doesn't say {why}; what never gets usable is an error in words."""
    from ..core import runtime
    end, turn = time.time() + seconds, 0
    while True:
        got = ask(turn)
        if not (isinstance(got, dict) and got.get("why")):
            return got
        if got["why"] == "gone" or time.time() > end:
            raise WebError(_why(ref, got))
        runtime.sleep((0.02, 0.1, 0.1, 0.5)[min(turn, 3)])
        turn += 1


def _spot(ref: str, seconds: float = 8.0) -> tuple[float, float]:
    """Where on the page (in page pixels) it can be pressed, once it really can be."""
    f, (n, r) = _here(), _frame_of(ref)

    def ask(turn):
        got, k = f.ask(n, f"__hands.spot({r}, {turn})", 8), n
        while k and not got.get("why"):            # out of its frame, into the one that holds it, up to the page
            up = f.at[k][1]
            got, k = f.ask(up, f"__hands.lift({k}, {got['x']}, {got['y']})", 8), up
        return got
    got = _until(ref, ask, seconds)
    return got["x"], got["y"]


def prepare(ref: str, action: str) -> dict:
    """Find the element, wait until it can really be used, scroll it into view; returns its state and where to press."""
    info = _info(ref)
    if _in_captcha(info):
        raise WebError("that's part of a CAPTCHA / human check: the user does those, not me")
    if action in ("fill", "type") and _is_secret(info):
        raise WebError("that's a password / card / code box: I never type those. Ask the user to type it "
                       "(the browser stays signed in afterwards).")
    info["x"], info["y"] = _spot(ref)
    return info


def state(ref: str) -> str:
    try:
        return _describe(_info(ref))
    except Exception as e:
        _Frames._stopped(e)
        return "(the element is gone now - the page changed)"


def fill(ref: str, text: str) -> str:
    """Replace the box's text and read it back."""
    f, (n, r) = _here(), _frame_of(ref)
    if _is_secret(_info(ref)):
        raise WebError("that's a password / card / code box: I never type those.")

    def ask(_turn):
        f.b._acted = time.time()                   # (a box the page puts up about it is his to answer)
        got = f.ask(n, f"__hands.fill({r}, {json.dumps(text)})")
        return got if got in ("done", "needsinput") else {"why": got}
    if _until(ref, ask, 8) == "needsinput":        # its text is selected now: typed over like a person would
        if text:
            f.b.cdp("Input.insertText", {"text": text})
        else:
            f.b.key("Delete")
    after = _info(ref)
    got = (after.get("value") if after.get("value") is not None else after.get("text")) or ""
    if got.strip() != text.strip()[:300 if after.get("value") is not None else 80].strip():
        return f"Filled {ref}, but it now reads {got!r} (the page changed or limited what I typed)."
    return f"Filled {ref}; it reads back {got[:200]!r}."


def select(ref: str, option: str) -> str:
    f, (n, r) = _here(), _frame_of(ref)

    def pick(label):
        def ask(_turn):
            f.b._acted = time.time()
            got = f.ask(n, f"__hands.pick({r}, {json.dumps(label)})")
            return got if isinstance(got, list) or got == "error:optionsnotfound" else \
                {"why": "enabled (that option is switched off)" if got == "error:optionnotenabled" else got}
        return _until(ref, ask, 5)
    chosen = pick(option)
    if chosen == "error:optionsnotfound":
        labels = f.ask(n, f"[...((__hands.find({r}) || {{}}).options || [])].map(o => o.label)") or []
        near = next((lb for lb in labels if option.lower() in lb.lower()), None)
        if near is None:
            raise WebError(f"no option like {option!r}; the options are: {', '.join(labels[:30])}")
        chosen = pick(near)
    shown = f.ask(n, f"(el => el && el.options[el.selectedIndex] ? el.options[el.selectedIndex].label : '')(__hands.find({r}))")
    return f"Selected {shown!r} in {ref} (read back)." if chosen and chosen != "error:optionsnotfound" else f"Nothing was selected in {ref}."


def set_checked(ref: str, on: bool) -> str:
    f, (n, r) = _here(), _frame_of(ref)

    def now() -> dict:
        got = f.ask(n, f"__hands.checked({r})")
        if got is None:
            raise WebError(f"{ref} isn't on the page any more (take a new snapshot)")
        return got
    was = now()
    if was["on"] != on:
        if was["radio"] and not on:
            raise WebError("a radio button can't be unchecked: choose another one of its group")
        f.b._mouse(*_spot(ref))
        from ..core import runtime
        for _ in range(10):                        # some pages set it a moment later
            if now()["on"] == on:
                break
            runtime.sleep(0.1)
        else:
            raise WebError(f"pressing {ref} did not change it")
    return f"{ref} is now {'checked' if on else 'unchecked'} (read back)."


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
    b = b or _here().b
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
