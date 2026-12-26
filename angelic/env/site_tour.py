"""Go through a whole website like a careful visitor: every page from top to bottom, real clicks on its links and buttons,
and a plain record of what each one did. It only reports what was seen; what it means is for the model to say.

Nothing that could send, buy, delete, download or sign anyone out is clicked, and no form is filled in.
"""
from __future__ import annotations

import logging
import re
import time
from urllib.parse import urljoin, urlparse

from ..core import runtime

log = logging.getLogger("angelic.tour")
ACTS = re.compile(r"\b(send|submit|post|publish|tweet|reply|confirm|transfer|withdraw|deposit|sign up|register)\b", re.I)
LEAVE = re.compile(r"\b(log ?out|sign ?out|delete|remove|pay|buy|order|checkout|subscribe|donate|download|install|unsubscribe|"
                   r"report|block|cancel)\b", re.I)

# what can be clicked on this page, with where it is in the whole page
THINGS = r"""(() => {
  const seen = new Set(), out = [];
  for (const e of document.querySelectorAll('a[href],button,[role=button],[role=tab],summary')) {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width < 8 || r.height < 8 || s.visibility === 'hidden' || s.display === 'none' || e.disabled) continue;
    const name = (e.innerText || e.getAttribute('aria-label') || e.title || (e.querySelector('img') || {}).alt || '').trim()
        .replace(/\s+/g, ' ').slice(0, 70);
    const href = e.tagName === 'A' ? e.href : '';
    const key = (href || e.tagName) + '|' + name;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({i: out.length, name, href, tag: e.tagName, submit: e.type === 'submit' && !!e.form, out: e.target === '_blank'});
    e.setAttribute('data-jt', out.length - 1);
  }
  return out;
})()"""

# puts one of them in the middle of the window and says where it is, and whether something covers it
PLACE = r"""(() => {
  const e = document.querySelector('[data-jt="%d"]');
  if (!e) return null;
  e.scrollIntoView({block: 'center', behavior: 'instant'});
  const r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2, top = document.elementFromPoint(x, y);
  return {x, y, free: !!top && (e.contains(top) || top.contains(e))};
})()"""

FACTS = r"""(() => {
  const wide = innerWidth, off = [];
  for (const e of document.querySelectorAll('body *')) {
    const r = e.getBoundingClientRect();
    if (r.width && r.right > wide + 4 && r.left < wide && getComputedStyle(e).position !== 'fixed') {
      let p = e.parentElement, cut = false;
      while (p && p !== document.body) { if (getComputedStyle(p).overflowX !== 'visible') { cut = true; break; } p = p.parentElement; }
      if (!cut && off.length < 4) off.push((e.innerText || e.className || e.tagName).toString().trim().slice(0, 50));
    }
  }
  const nav = performance.getEntriesByType('navigation')[0] || {};
  const alt = [...document.images].filter(i => !i.hasAttribute('alt')).length;
  return {url: location.href, title: document.title, status: nav.responseStatus || 0, load: Math.round(nav.loadEventEnd || 0),
    heads: [...document.querySelectorAll('h1,h2,h3')].map(h => h.innerText.trim().replace(/\s+/g, ' ')).filter(Boolean).slice(0, 14),
    text: (document.querySelector('main') || document.body).innerText.replace(/\s+/g, ' ').slice(0, 900),
    broken: [...document.images].filter(i => i.complete && !i.naturalWidth && (i.currentSrc || i.src)).map(i => i.currentSrc || i.src).slice(0, 5),
    images: document.images.length, alt,
    failed: performance.getEntriesByType('resource').filter(r => r.responseStatus >= 400).map(r => r.responseStatus + ' ' + r.name).slice(0, 5),
    sideways: document.documentElement.scrollWidth > wide + 2, off,
    boxes: [...document.querySelectorAll('input:not([type=hidden]),textarea,select')].map(i => i.placeholder || i.name || i.type).slice(0, 8),
    errors: (window.__jt_errors || []).slice(0, 5)};
})()"""

HOOK = r"""(() => { if (window.__jt_errors) return; window.__jt_errors = [];
  addEventListener('error', e => { if (e.message) window.__jt_errors.push(e.message.slice(0, 160)); });
  addEventListener('unhandledrejection', e => window.__jt_errors.push(('' + (e.reason && e.reason.message || e.reason)).slice(0, 160))); })()"""

STATE = "({u: location.href, t: document.body.innerText, n: document.querySelectorAll('*').length, y: scrollY, d: !!document.querySelector('dialog[open],[role=dialog]')})"


def _plain(u: str) -> str:
    return u.split("#")[0].rstrip("/")


def _stop(cancel):
    runtime.check()
    if cancel is not None and cancel.is_set():
        raise RuntimeError("stopped")


def _scroll_through(b, cancel) -> int:
    """From the top to the end with the mouse wheel, so pictures and sections that load late do load. How many screens it was."""
    b.js("scrollTo(0, 0)")
    n = 0
    while n < 14:
        _stop(cancel)
        was = b.js("scrollY")
        b.scroll("down", 620)
        runtime.sleep(0.35)
        n += 1
        if abs((b.js("scrollY") or 0) - (was or 0)) < 5:
            break
    return n


def _click(b, i: int) -> bool:
    at = b.js(PLACE % i)
    runtime.sleep(0.25)
    at = b.js(PLACE % i) if at else None
    if not at or not at["free"]:
        return False
    b._mouse(at["x"], at["y"])
    runtime.sleep(0.5)
    b.wait_loaded(12)
    return True


def _what_changed(was: dict, now: dict) -> str:
    if _plain(was["u"]) != _plain(now["u"]):
        return f"went to {now['u']}"
    if now["d"] and not was["d"]:
        return "opened a dialog"
    if was["t"] != now["t"]:
        old = set(was["t"].split("\n"))
        new = [x.strip() for x in now["t"].split("\n") if x.strip() and x not in old]
        return "the page changed" + (f"; new text: {' / '.join(new)[:140]}" if new else "")
    if abs(was["y"] - now["y"]) > 40:
        return "jumped to another part of the page"
    if abs(was["n"] - now["n"]) > 1:
        return "the page changed a little"
    return "NOTHING visible happened"


def tour(b, cancel=None, pages: int = 6, seconds: float = 200, label=None) -> tuple[str, list[tuple[str, bytes]]]:
    """(the record as text, pictures of the pages)."""
    end = time.time() + seconds
    home = b.js("location.href")
    host = urlparse(home).netloc
    todo, done, out, shots, elsewhere = [(home, "where I started")], set(), [], [], set()
    tried = set()                                  # the same menu is on every page: its buttons are tried once
    while todo and len(done) < pages and time.time() < end:
        url, how = todo.pop(0)
        if _plain(url) in done:
            continue
        _stop(cancel)
        if _plain(b.js("location.href")) != _plain(url):
            b.open(url)
        done.add(_plain(url))
        b.js(HOOK)
        if label:
            label(f"Looking through {urlparse(url).path or '/'}")
        shots.append((urlparse(url).path or "/", b.screenshot()))
        screens = _scroll_through(b, cancel)
        f = b.js(FACTS)
        here = f["url"]
        done.add(_plain(here))
        lines = [f"PAGE {here} ({how}). Title: {f['title']}. Scrolled to the end ({screens} screens)."
                 + (f" HTTP {f['status']}." if f["status"] else "") + (f" Loaded in {f['load'] / 1000:.1f} s." if f["load"] else "")]
        if f["heads"]:
            lines.append("  Headings: " + " | ".join(f["heads"]))
        lines.append("  Text: " + f["text"])
        if f["boxes"]:
            lines.append("  Boxes to fill in (not tried): " + ", ".join(f["boxes"]))
        things = b.js(THINGS) or []
        for t in things:
            if t["href"].startswith("http") and _plain(t["href"]) != _plain(here):
                if urlparse(t["href"]).netloc != host:
                    elsewhere.add(t["href"])
        tries = 0
        for t in things:                            # its buttons and links, with the real mouse
            if tries >= (9 if len(done) <= 2 else 4) or time.time() > end:
                break
            key = (t["tag"], t["name"], _plain(t["href"]))
            link = t["href"].startswith("http")
            if key in tried or t["submit"] or t["out"] or not t["name"] or LEAVE.search(t["name"]) or (
                    not link and (ACTS.search(t["name"]) or t["href"])) or (link and urlparse(t["href"]).netloc != host):
                continue
            tried.add(key)
            _stop(cancel)
            was = b.js(STATE)
            if not _click(b, t["i"]):
                lines.append(f"  \"{t['name']}\": couldn't be clicked (covered or gone)")
                continue
            tries += 1
            now = b.js(STATE)
            did = _what_changed(was, now)
            lines.append(f"  Clicked \"{t['name']}\": {did}")
            if _plain(now["u"]) != _plain(here):
                if link and _plain(now["u"]) != _plain(t["href"]):
                    lines[-1] += f" (the link says {t['href']})"
                if urlparse(now["u"]).netloc == host and _plain(now["u"]) not in done:
                    todo.append((now["u"], f"by clicking \"{t['name']}\""))
                b.back()
                if _plain(b.js("location.href")) != _plain(here):
                    b.open(here)
                b.js(HOOK)
                b.js(THINGS)
            elif now["d"]:
                b.key("Escape")
                runtime.sleep(0.3)
        for t in things:
            if t["href"].startswith("http") and urlparse(t["href"]).netloc == host and _plain(t["href"]) not in done:
                todo.append((urljoin(here, t["href"]), f"linked as \"{t['name']}\""))
        bad = []
        f2 = b.js(FACTS)
        if f["status"] >= 400:
            bad.append(f"the page itself answers HTTP {f['status']}")
        if f["broken"]:
            bad.append("pictures that don't load: " + ", ".join(f["broken"]))
        if f["failed"]:
            bad.append("requests that failed: " + ", ".join(f["failed"]))
        if f2.get("errors"):
            bad.append("script errors: " + " | ".join(f2["errors"]))
        if f["sideways"]:
            bad.append("the page is wider than the window, it scrolls sideways" + (f" (sticking out: {', '.join(f['off'])})" if f["off"] else ""))
        if f["alt"]:
            bad.append(f"{f['alt']} of {f['images']} pictures have no description (alt)")
        lines.append("  Problems found: " + ("; ".join(bad) if bad else "none of the ones I can measure (broken pictures, failed "
                                             "requests, script errors, sideways scrolling)"))
        out.append("\n".join(lines))
    left = list(dict.fromkeys(_plain(u) for u, _ in todo if _plain(u) not in done))
    if left:
        out.append(f"Pages found but NOT visited ({len(left)}): " + ", ".join(left[:12]))
    if elsewhere:
        out.append("Links to other sites (not opened): " + ", ".join(sorted(elsewhere)[:8]))
    if _plain(b.js("location.href")) != _plain(home):
        b.open(home)
    return "\n\n".join(out), shots
