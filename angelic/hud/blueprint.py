"""The map of how Angelic works inside, full screen and live (web/blueprint.html)."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("angelic.hud")
TITLE = "Angelic: how I work"
_window: list = []
closed_at = 0.0
_lock = threading.Lock()


def _brains(router) -> list[dict]:
    from ..instant import _model_name
    out, seen = [], set()
    now = time.time()
    for b in router.brains:
        name = _model_name(b) if b.model else b.name
        if b.disabled or not b.model or name in seen:
            continue
        seen.add(name)
        a = b.allowance(now)
        out.append({"name": name.split(" (")[0], "by": name.split("(")[-1].rstrip(")"), "helper": bool(b.reserve), "sees": bool(b.vision),
                    "on": b.name == router.active_name and router.mode == "online", "ready": b.ready(now), "left": round(a[0], 2) if a else None,
                    "wait": 0 if b.ready(now) else round(b.rest_left(now)), "chosen": b.name == router.pinned})
    return out


def job(hud) -> dict | None:
    """What he is doing now, or did last: the request, the plan, and each action with its time. (Keys and the like are taken out when it is recorded.)"""
    import json
    db = getattr(getattr(hud, "agent", None), "db", None)
    if db is None:
        return None
    from .app import TOOL_LABELS
    busy, t, acts = bool(hud.busy), None, []
    for t in db.recent_tasks(8):
        acts = db.actions(t["id"])
        if busy or acts:                         # (resting: the last one in which he really did something)
            break
    else:
        return None
    did = []
    for a in acts[-7:]:
        try:
            args = a["args"] if isinstance(a["args"], dict) else json.loads(a["args"] or "{}")
        except ValueError:
            args = {}
        did.append({"what": TOOL_LABELS.get(a["tool"], a["tool"].replace("_", " ").capitalize()), "about": hud._detail(a["tool"], args)[:70], "ok": a["status"] == "ok", "secs": round(a["seconds"] or 0, 1)})
    with hud._dock_lock:
        now = [{"what": TOOL_LABELS.get(n, "Working"), "about": w[-1][1][:70]} for n, w in hud._tools_open.items() if w] if busy else []
    return {"ask": str(t["request"])[:150], "busy": busy, "status": t["status"], "secs": round((time.time() if busy else t["updated"] or t["created"]) - t["created"]), "more": max(0, len(acts) - 7),
            "did": did, "now": now[-2:], "steps": [{"text": s["text"][:90], "status": s["status"]} for s in db.steps(t["id"])][:12]}


def state(hud) -> dict:
    """Everything the page shows, measured now. It stays in this window on this laptop."""
    from .. import accent, mcp_link, tools
    from ..net import net
    r, groups = hud.router, {}
    for t in tools.TOOLS.values():
        groups.setdefault(t.group, []).append(t.name)
    about = {g: d for g, (d, _) in tools.GROUPS.items()}
    try:
        kept = hud.memory.stats()
    except Exception:
        kept = {}
    try:
        servers = list(mcp_link.servers())
    except Exception:
        servers = []
    ears = hud.listener
    try:
        doing = job(hud)
    except Exception as e:
        log.info("the map doesn't know the job: %s", e)
        doing = None
    return {"name": hud.name, "state": hud.state, "job": doing, "online": not net.offline(), "mode": r.mode, "pinned": r.pinned, "effort": r.effort,
            "brains": _brains(r), "local": {"name": r.local.brain.model, "on": r.mode != "online" or r.pinned == "local"} if r.local is not None and r.local.installed else None,
            "tools": [{"group": g, "about": about.get(g, "always at hand: files, apps, web, memory, plans"), "names": sorted(n)} for g, n in sorted(groups.items(), key=lambda x: -len(x[1]))],
            "mcp": servers, "memory": {k: v for k, v in kept.items() if isinstance(v, (int, float, str))} if isinstance(kept, dict) else {},
            "voice": {"accent": accent.of(hud.speaker.voice), "speaking": bool(hud.speaker.speaking)},
            "ears": {"on": bool(ears.wake_enabled), "mode": str(ears.mode)}, "trading": str((hud.cfg.get("trading") or {}).get("execution") or "off"),
            "asks": list((hud.cfg.get("policy") or {}).get("ask_for") or ["destructive", "external", "financial"])}


class _Api:
    def __init__(self, hud):
        self._hud = hud

    def state(self):
        try:
            return state(self._hud)
        except Exception as e:
            log.info("the map couldn't be filled in: %s", e)
            return None

    def close(self):
        threading.Thread(target=close, daemon=True).start()


def is_open() -> bool:
    return bool(_window)


def _front():
    from . import winutil
    hwnd = winutil.find_window(TITLE)
    if hwnd:
        import ctypes
        for where in (-1, -2):                   # above the rest for a moment: seen even when Windows refuses it the keyboard (you are typing)
            winutil.user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(where), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
        winutil.bring_to_front(hwnd)


def show(hud) -> bool:
    import webview
    if hud is None:
        return False
    with _lock:
        if _window:
            _front()
            return True
        w = webview.create_window(TITLE, url=str(Path(__file__).parent / "web" / "blueprint.html"), js_api=_Api(hud), fullscreen=True, background_color="#05070c", frameless=True)
        _window.append(w)

        def gone():
            global closed_at
            closed_at = time.time()
            if w in _window:                     # (not the next one, when this one goes slowly)
                _window.remove(w)
            hud.update_dot()
        w.events.closed += gone

        def seen():
            try:
                hud.hide_panel()                 # the whole screen is for the map
                hud.update_dot()                 # (and he steps out of the picture)
                _front()                         # (Windows opens it behind the app you are in otherwise)
            except Exception:
                log.exception("hiding the panel for the map")
        w.events.loaded += seen
    return True


def close() -> bool:
    with _lock:
        if not _window:
            return False
        w = _window.pop()
    try:
        w.evaluate_js("over = true")             # no more questions from the page; the last answer still finds it there
        time.sleep(0.3)
        w.destroy()
    except Exception as e:
        log.info("the map didn't close: %s", e)
    return True
