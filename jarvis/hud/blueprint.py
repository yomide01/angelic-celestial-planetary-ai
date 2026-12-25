"""The map of how Junior works inside, full screen and live (web/blueprint.html)."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("junior.hud")
TITLE = "Junior: how I work"
_window: list = []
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


def state(hud) -> dict:
    """Everything the page shows, measured now. No conversation, key or file name is in it."""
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
    return {"name": hud.name, "state": hud.state, "online": not net.offline(), "mode": r.mode, "pinned": r.pinned, "effort": r.effort,
            "brains": _brains(r), "local": {"name": r.local.brain.model, "on": r.mode != "online" or r.pinned == "local"} if r.local is not None and r.local.installed else None,
            "tools": [{"group": g, "about": about.get(g, "always at hand: files, apps, web, memory, plans"), "names": sorted(n)} for g, n in sorted(groups.items(), key=lambda x: -len(x[1]))],
            "mcp": servers, "memory": {k: v for k, v in kept.items() if isinstance(v, (int, float, str))} if isinstance(kept, dict) else {},
            "voice": {"accent": accent.of(hud.speaker.voice), "speaking": bool(hud.speaker.speaking)},
            "ears": {"on": bool(ears.wake_enabled), "mode": str(ears.mode)}, "trading": str((hud.cfg.get("trading") or {}).get("execution") or "off"),
            "asks": list((hud.cfg.get("safety") or {}).get("ask_for") or ["destructive", "external", "financial"])}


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


def show(hud) -> bool:
    import webview
    if hud is None:
        return False
    with _lock:
        if _window:
            return True
        w = webview.create_window(TITLE, url=str(Path(__file__).parent / "web" / "blueprint.html"), js_api=_Api(hud), fullscreen=True, background_color="#05070c", frameless=True)
        _window.append(w)
        w.events.closed += lambda: _window.clear()

        def seen():
            try:
                hud.hide_panel()                 # the whole screen is for the map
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
        w.destroy()
    except Exception as e:
        log.info("the map didn't close: %s", e)
    return True
