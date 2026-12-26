"""`computer`: use any app on the screen like a person - look, point, click, drag, hover, scroll, type - and look
again to check. The engine is env/computer.py; trading terminals get extra guards (env/trade_guard.py)."""
from __future__ import annotations

import re
import time

from ..core import runtime, trust
from . import ask_if, tool

STEP_ACTS = ["click", "double_click", "right_click", "hover", "drag", "select", "format", "type", "key", "scroll",
             "menu", "wait"]
ACTS = ["screenshot", "zoom", *STEP_ACTS, "do", "read", "done"]
MAX_STEPS = 25


def _target(args) -> tuple[int, int, str]:
    from ..env import computer as pc
    if args.get("on"):
        return pc.locate(str(args["on"]))
    if args.get("mark"):
        x, y, what = pc.mark(int(args["mark"]))
        return x, y, f"[{args['mark']}] {what}"
    if args.get("x") is None or args.get("y") is None:
        raise ValueError("give on (a name), a mark number, or x and y from the screenshot's grid (0-1000)")
    return int(args["x"]), int(args["y"]), pc.pos(args["x"], args["y"])


_VERB = re.compile(r"\s*(?:please )?(?P<v>double[- ]?click|right[- ]?click|left[- ]?click|click|tap|press|hit|push|type|write|enter|hover)\b(?: on| over)?\s+(?P<rest>.+)", re.I | re.S)
_KEY = re.compile(r"(?:(?:ctrl|control|alt|shift|win|windows)\s*[+ -]\s*)*(?:page ?(?:down|up)|(?:left|right|up|down)(?: arrow)?|arrow (?:left|right|up|down)|enter|return|esc(?:ape)?|tab|space(?: ?bar)?|"
                  r"back ?space|del(?:ete)?|home|end|insert|f\d{1,2}|[a-z0-9])", re.I)


def understood(action: str, a: dict) -> tuple[str, dict]:
    """"press Page Down in the Edge window" given as the action, all in one sentence: taken apart into the action and its details."""
    m = _VERB.fullmatch(action or "")
    if not m:
        return action, a
    verb, rest = re.sub(r"[- ]", "_", m["v"].lower()), m["rest"].strip().rstrip(".")
    verb = {"doubleclick": "double_click", "rightclick": "right_click", "left_click": "click", "leftclick": "click", "tap": "click", "write": "type"}.get(verb, verb)
    out = {k: v for k, v in a.items() if v not in (None, "")}
    win = re.search(r"\b(?:in|on|of) the (.{2,60}?) window\b", rest, re.I)
    if win and not out.get("window"):
        out["window"] = win[1]
    if verb in ("press", "hit", "push", "enter"):
        k = _KEY.match(re.sub(r"^(?:the )?", "", rest, flags=re.I))
        after = re.sub(r"^(?:the )?", "", rest, flags=re.I)[k.end():] if k else ""
        if k and re.match(r"(?: key)?(?:\s+(?:in|on|to|while|inside|twice)\b.*)?$", after, re.I | re.S):
            keys = re.sub(r"\s*\+\s*", "+", k[0].lower())
            keys = re.sub(r"page ?(down|up)", r"page\1", re.sub(r" arrow|arrow ", "", keys)).replace("control", "ctrl").replace("escape", "esc").replace("return", "enter").replace("space bar", "space").replace("spacebar", "space").replace("back space", "backspace")
            return "key", {**out, "keys": out.get("keys") or keys}
        verb = "click" if verb != "enter" else "type"
    quoted = re.match(r"(?:the )?[\"'\u201c\u2018](.+?)[\"'\u201d\u2019]", rest)
    if verb == "type":
        return "type", {**out, "text": out.get("text") or (quoted[1] if quoted else rest)}
    name = quoted[1] if quoted else re.split(r"\s+(?:showing|labell?ed|called|that|which|in|on|at|near|\(.*|button|icon|link|field|box|edit|tab|menu item|checkbox)\b", re.sub(r"^the ", "", rest, flags=re.I), maxsplit=1)[0]
    return verb, {**out, "on": out.get("on") or name.strip()}


def _pixels(pc, a: dict) -> dict:
    """The same action with its positions turned from the models' 0-1000 scale into screen pixels."""
    a = dict(a)
    for kx, ky in (("x", "y"), ("x2", "y2")):
        if a.get(kx) is not None and a.get(ky) is not None:
            a[kx], a[ky] = pc.to_px(a[kx], a[ky])
    return a


def _describe(a: dict) -> str:
    act = a.get("action")
    if act == "do":
        return "; ".join(_describe(s) for s in (a.get("steps") or [])[:8] if isinstance(s, dict))
    if act == "menu":
        return f"choose {a.get('path')}"
    if act == "type":
        return f"type {str(a.get('text', ''))[:80]!r}"
    if act == "key":
        return f"press {a.get('keys')}"
    if act == "drag":
        return f"drag from ({a.get('x')}, {a.get('y')}) to ({a.get('x2')}, {a.get('y2')})"
    where = f"'{a['on']}'" if a.get("on") else f"[{a['mark']}]" if a.get("mark") else f"({a.get('x')}, {a.get('y')})"
    return f"{str(act).replace('_', ' ')} at {where}"


def _ask(a, ctx):
    if a.get("action") in ("screenshot", "zoom", "wait", "done", "read"):
        return None
    return ask_if(ctx, "ask_before_mouse_keyboard", f"Use your mouse/keyboard to {_describe(a)}?")


@tool("computer",
      "Use the computer like a person, in ANY app on the screen (desktop apps, dialogs, the MetaTrader terminal, "
      "games, canvases): YOU see the screen and act with your own pointer. Loop: look -> act -> check the new "
      "screenshot that comes back -> next. "
      "window: the app you're working in (part of its title, e.g. 'Notepad', 'Headway'); give it on your first call "
      "and whenever you switch apps. "
      "do: SEVERAL actions in one go, the fast way to work: steps=[{action:'click',on:'Four'},{action:'click',"
      "on:'Multiply by'},{action:'type',text:'hello'},{action:'key',keys:'enter'}]. They run in order, each target is "
      "found fresh (it waits for a dialog or page to appear), and it stops at the first one that fails. Use it "
      "whenever you already know the next few actions; look again when you don't. "
      "on: the name or visible text of what to act on ('Save', 'Bold', 'File name'): works for click, double_click, "
      "right_click, hover, scroll and is the surest target; otherwise mark=n from the screenshot, or x,y. Positions "
      "are always on a 0-1000 scale of the whole screen (0,0 = top left, 1000,1000 = bottom right), as the grid labels. For type, `on` = the box to click first. select: on = the exact text to select (before Bold, copy, "
      "delete...; never guess a drag over text). format: on = the exact text, text = the wanted look, e.g. 'bold, "
      "center' or 'not bold' (also italic, underline, left, right): it selects it, sets it and checks it, in Word, "
      "WordPad and similar. "
      "screenshot: the whole screen with a grid (0-1000) and numbered controls. zoom "
      "(x,y,x2,y2): close-up for small text or exact positions. read: all the text in the window with positions. "
      "menu: path='Charts > Timeframes > H4' opens menus and picks the item by name. drag: x,y -> x2,y2 (sliders, "
      "drawing, selecting, moving). key: 'enter', 'ctrl+s', 'alt+tab', 'f5'. scroll: amount (negative = down). "
      "wait: seconds. done: hand the screen back when the whole job is finished.",
      {"action": {"type": "string", "enum": ACTS},
       "steps": {"type": "array", "description": "For do: the actions, in order", "items": {
           "type": "object", "properties": {
               "action": {"type": "string", "enum": STEP_ACTS}, "on": {"type": "string"},
               "mark": {"type": "integer"}, "x": {"type": "integer"}, "y": {"type": "integer"},
               "x2": {"type": "integer"}, "y2": {"type": "integer"}, "text": {"type": "string"},
               "keys": {"type": "string"}, "path": {"type": "string"}, "amount": {"type": "integer"},
               "seconds": {"type": "number"}}, "required": ["action"]}},
       "on": {"type": "string"},
       "x": {"type": "integer"}, "y": {"type": "integer"}, "x2": {"type": "integer"}, "y2": {"type": "integer"},
       "window": {"type": "string"}, "path": {"type": "string"}, "mark": {"type": "integer"},
       "text": {"type": "string"}, "keys": {"type": "string"},
       "amount": {"type": "integer"}, "seconds": {"type": "number"}},
      ["action"], group="computer", confirm=_ask)
def computer(ctx, action: str = "", **a):
    from ..env import computer as pc
    if not action:                  # left out: what else was given says what's meant
        action = ("do" if a.get("steps") else "type" if a.get("text") else "key" if a.get("keys") else
                  "menu" if a.get("path") else "click" if a.get("on") or a.get("mark") else "screenshot")
    action = {"press": "key", "hotkey": "key", "shortcut": "key", "keypress": "key", "keys": "key",
              "look": "screenshot", "capture": "screenshot", "tap": "click", "move": "hover"}.get(action.strip().lower(), action.strip().lower())
    if action not in ACTS and " " in action:
        action, a = understood(action, a)
    a["action"] = action
    raw = a
    hud = ctx.extra.get("hud")
    if hud is not None and hasattr(hud, "stop"):
        pc.on_stop = hud.stop
    _banner(ctx, pc)
    task = ctx.extra.get("task_id")
    if ctx.extra.get("pc_task") != task:         # a new request starts without a window of its own
        ctx.extra["pc_task"], pc._state["target"], pc._state["first"] = task, None, {}
    try:
        if action != "do":
            a = _pixels(pc, raw)
        if a.get("window"):
            pc.set_target(str(a["window"]))
        if action == "screenshot":
            if pc._state.get("target"):
                pc.bring_target()
            data, legend = pc.screenshot()
            ctx.extra["attach_image"] = data
            return ("Screenshot attached (grid labels: 0-1000 across and down the screen). " +
                    (f"Controls in the front window:\n{legend}" if legend else
                     "No numbered controls here (canvas/chart/custom app): use x,y from the grid, zoom for detail."))
        if action == "zoom":
            x, y, x2, y2 = (int(a.get(k) or 0) for k in ("x", "y", "x2", "y2"))
            ctx.extra["attach_image"] = pc.zoom(x, y, x2, y2)
            return (f"Close-up of {pc.pos(x, y)}-{pc.pos(x2, y2)} attached; its grid labels are positions on the whole "
                    "screen (0-1000), ready to use.")
        if action == "read":
            from ..env import ocr
            if pc._state.get("target"):
                pc.bring_target()
            pc.begin()
            texts = ocr.read_screen(pc.front_rect())
            return "Text in the window, with positions:\n" + ("\n".join(
                f"{pc.pos(*t.center)} {t.text}" for t in texts[:250]) or "(no readable text)")
        if action == "done":
            pc.end()
            return "Handed the screen back to the user."
        if action == "do":
            return _did_nothing(ctx, pc, a, pc.glimpse()) or _do(ctx, a.get("steps") or [], a)
        before = pc.glimpse()
        no = _did_nothing(ctx, pc, a, before)
        if no:
            return no
        out = _one(ctx, a)
        return _after(ctx, out, before, a) if out.startswith("Done") else out
    except ValueError as e:
        return f"Error: {e}"
    except Exception as e:
        from ..env.desktop import DesktopError
        if isinstance(e, DesktopError):
            return f"Error: {e}"
        raise


@tool("show_where", "Point things out on the user's own screen: a ring round each with a short note beside it, for \"where is...\", \"how do I...\", \"show me "
      "where to click\" and for teaching an app step by step. Nothing is clicked. window = the app; things = [{on: the words on it or its name, note: a few words}]. "
      "It opens nothing: get the app and the page in front first.",
      {"window": {"type": "string"}, "things": {"type": "array", "items": {"type": "object", "properties": {
          "on": {"type": "string"}, "x": {"type": "integer"}, "y": {"type": "integer"}, "note": {"type": "string"}}}}, "seconds": {"type": "number"}}, ["things"], group="computer")
def show_where(ctx, things: list, window: str = "", seconds: float = 25):
    from ..env import computer as pc
    from ..env.desktop import DesktopError
    found, missed = [], []
    try:
        if window:
            pc.set_target(window)
            pc.bring_target()
        for t in [t for t in things if isinstance(t, dict)][:9]:
            try:
                x, y = pc.locate(str(t["on"]), wait=1.0)[:2] if t.get("on") else pc.to_px(t["x"], t["y"])
                found.append({"box": pc.box_at(x, y), "text": str(t.get("note") or t.get("on") or "")})
            except (ValueError, KeyError) as e:
                missed.append(f"{t.get('on') or 'a spot'} ({str(e)[:160]})")
    except (ValueError, DesktopError) as e:
        return f"Error: {e}"
    if found:
        pc.point_out(found, max(5.0, min(120.0, float(seconds or 25))))
    out = f"Ringed {len(found)} of {len(things)} on the user's screen: " + "; ".join(f["text"] for f in found) if found else "Error: nothing could be ringed"
    return out + (f". Not found: {'; '.join(missed)}" if missed else ".")


@tool("live_mode", "Your live mode: you see the user's screen, hear them and act within a second or two, in one flowing conversation. It sends their screen and voice "
      "to Google, so turn it on ONLY when the user's own words in this request ask for it (\"turn on live mode\", \"watch my screen and help me as I go\"), never as your own idea. action: on, off, or speed (deliberate, balanced, fast: how quickly your hand moves and types, in every mode).",
      {"action": {"type": "string", "enum": ["on", "off", "speed"]}, "speed": {"type": "string", "enum": ["deliberate", "balanced", "fast"]}}, ["action"], group="computer")
def live_mode(ctx, action: str, speed: str = ""):
    from ..env import computer as pc
    hud = ctx.extra.get("hud")
    if action == "on" and not (hud is not None and hud.live.on):
        from ..live import asked
        if not asked(trust.words(ctx)):
            return ("Refused: the user didn't ask for live mode in this request, and it sends their screen and voice to Google. Do the job the normal way. "
                    "If live mode would really help, tell them they can say \"go live\".")
    if speed:
        now = pc.set_speed(speed)
        if hud is not None:
            hud._state_set("hand_speed", now)
        if action == "speed":
            return f"Your hand is now {now}."
    if action == "speed":
        return "Error: say which speed: deliberate, balanced or fast."
    if hud is None:
        return "Error: live mode needs the desktop app."
    return hud.live.start(True, by_tool=True) if action == "on" else hud.live.end("you asked")


def _banner(ctx, pc) -> None:
    """The sign on the screen says which step Angelic is on (its panel is out of the way meanwhile)."""
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    try:
        steps = db.steps(tid) if db and tid else []
        now = next((s for s in steps if s["status"] == "running"), None)
        pc._state["banner"] = (f"Angelic Celestial Planetary AI \u00b7 step {now['idx']} of {len(steps)}: {now['text'][:70]} \u00b7 Esc = stop"
                               if now else None)
    except Exception:
        pc._state["banner"] = None


def _do(ctx, steps: list, call: dict | None = None) -> str:
    """Several actions in a row, stopping at the first that fails; one look at the end."""
    steps = [s for s in steps if isinstance(s, dict)]
    if not steps:
        return "Error: give steps, e.g. [{'action': 'click', 'on': 'Save'}]."
    from ..env import computer as pc
    done, before = [], pc.glimpse()
    for i, s in enumerate(steps[:MAX_STEPS], 1):
        runtime.check()
        try:
            if s.get("action") not in STEP_ACTS:
                raise ValueError(f"'{s.get('action')}' can't be part of do; use one of {', '.join(STEP_ACTS)}")
            out = _one(ctx, _pixels(pc, s))
        except ValueError as e:
            out = f"Error: {e}"
        if not out.startswith("Done"):
            return _after(ctx, f"Error: stopped at action {i} of {len(steps)} ({_describe(s)}): "
                               f"{out.removeprefix('Error: ')}" + (f"\nDone before it: {'; '.join(done)}." if done else
                                                                  "\nNothing was done before it."), before)
        done.append(out.removeprefix("Done: ").rstrip("."))
        runtime.sleep(0.12)
    more = f" (only the first {MAX_STEPS} ran: send the rest next)" if len(steps) > MAX_STEPS else ""
    return _after(ctx, f"Done: all {len(done)} actions{more}: " + "; ".join(done) + ".", before, call)


def _allowed(ctx, act: str, what: str) -> bool:
    """A click on something that sends, buys, posts or deletes asks the user first (once per thing and request)."""
    from ..core.policy import speaks_or_pays
    said = re.search(r"'(.*)'", what)
    label = (said.group(1) if said else what).strip()
    if act not in ("click", "double_click") or len(label) > 60 or not speaks_or_pays(label) or (
            label.lower() == "delete" and re.search(r"explorer|recycle|program manager", _window_name() or "", re.I)):
        return True
    return _agreed(ctx, label, f"Click \"{label}\" in {(_window_name() or 'this app')}? It may send, buy, post or delete something.")


def _agreed(ctx, label: str, question: str) -> bool:
    from .browser import asked_to_send
    key = (ctx.extra.get("task_id"), label.lower())
    ok = ctx.extra.setdefault("pc_allowed", set())
    if key in ok:
        return True
    if asked_to_send(ctx, label) or trust.confirm(ctx, question):
        ok.add(key)
        return True
    return False


_TERMINALS = re.compile(r"^(?:cmd|powershell|pwsh|windowsterminal|wt|conhost|openconsole|bash|wsl|ubuntu|mintty|python|py|node|powershell_ise|regedit)(?:\.exe)?$", re.I)


def _takes_commands(hwnd: int) -> bool:
    """Is this a terminal, or Windows' Run box? What is typed there is run."""
    import ctypes
    from ctypes import wintypes

    import psutil
    try:
        u, pid = ctypes.windll.user32, wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        app = psutil.Process(pid.value).name()
        if _TERMINALS.match(app):
            return True
        # the Run box: a small dialog of Explorer's with one combo box to type in and no address bar
        kind = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(hwnd, kind, 64)
        return app.lower() == "explorer.exe" and kind.value == "#32770" and bool(u.FindWindowExW(hwnd, None, "ComboBox", None))
    except Exception:
        return False


def command_box(ctx, text: str, hwnd: int = 0) -> str:
    """The question before text goes into a terminal or the Run box ("" = none needed): typing a command there is running it."""
    from ..env import computer as pc
    if not text.strip():
        return ""
    import ctypes
    places = {hwnd} if hwnd else {(pc._state.get("target") or (0,))[0], ctypes.windll.user32.GetForegroundWindow()}
    if not any(h and _takes_commands(h) for h in places):
        return ""
    from ..core import policy
    told = trust.of(ctx)
    d = policy.decide("run_powershell", {"command": text.strip()}, ctx.cfg, trust.words(ctx), told.tainted)
    if d.refuse:
        return f"Type this into a terminal? I would not run it myself: {d.refuse}\n  {text[:700]}"
    if not d.ask or told.allows(f"typed:{text.strip()}"):
        return ""
    return f"Type this command into {_window_name() or 'the terminal'}?\n  {text[:700]}" + (f"\n{trust.why(ctx)}" if told.tainted else "")


def _may_type(ctx, text: str) -> bool:
    """A command typed or pasted into a terminal has had its yes, or needs none. Asked once for the same text."""
    ask = command_box(ctx, text)
    if ask and not trust.confirm(ctx, ask):
        return False
    if ask:
        trust.of(ctx).grant(f"typed:{text.strip()}")
    return True


def _may_enter(ctx, keys: str) -> bool:
    """Enter in a chat box sends it to someone: that needs the user's word, like a click on Send. Search boxes and documents don't."""
    from ..env import desktop
    from .browser import COMPOSER, MAIL_BODY, SEARCHES
    window = _window_name()

    @desktop.on_uia_thread
    def probe():
        with desktop.uia() as auto:
            c = auto.GetFocusedControl()
            return ((c.Name or "").strip(), c.IsPassword) if c is not None else ("", False)
    try:
        name, secret = probe()
    except Exception:
        return True
    if secret or not COMPOSER.search(name) or SEARCHES.search(name) or re.search(r"chatgpt|claude|gemini|copilot", f"{name} {window}", re.I) \
            or (MAIL_BODY.search(name) and "ctrl" not in keys):
        return True
    return _agreed(ctx, "Send", f"Send what's typed in \"{name[:60]}\" in {window or 'this app'}?")


def _window_name() -> str:
    from ..env import computer as pc
    t = pc._state.get("target")
    return t[2][:50] if t else ""


def _one(ctx, a: dict) -> str:
    """One action. Returns "Done: ..." or why it wasn't done."""
    from ..env import computer as pc
    from ..env import trade_guard
    action = a["action"]
    if action == "wait":
        runtime.sleep(max(0.2, min(30.0, float(a.get("seconds") or 2))))
        return "Done: waited."
    if action in ("click", "double_click", "right_click", "hover", "scroll"):
        if a.get("on"):
            pc.bring_target()
        if action == "scroll" and not a.get("on") and not a.get("mark") and a.get("x") is None:
            pc.bring_target()
            l, t, r, b = pc.front_rect()
            x, y, what = (l + r) // 2, (t + b) // 2, "the middle of the window"
        else:
            x, y, what = _target(a)
        pc.require_point(x, y)
        refusal = trade_guard.check_point(action, x, y)
        if refusal:
            return refusal
        if action != "scroll" and not a.get("on") and not a.get("mark") and not a.get("sure"):
            kind, name = pc.under(x, y)
            if name and kind not in ("DocumentControl", "EditControl", "PaneControl", "WindowControl", "CustomControl"):
                if action != "hover":
                    return (f"Error: not clicked. {what} is the {kind.replace('Control', '')} '{name[:60]}'. If that's "
                            f"the one you want, use on='{name[:60]}'. If not, use the name or text of the right one; don't "
                            "guess positions.")
            what += (f" on {name[:60]}" if name.startswith(("the word", "empty space")) else
                     f" in {kind.replace('Control', '')} '{name[:40]}'" if name else "")
        if a.get("sure"):                       # live_hands.py found the spot: what the app calls it, what is printed there and what it was taken for all count
            named = pc.name_at(x, y)
            labels = [f"'{n}'" for n in dict.fromkeys((named, "" if named else pc.printed_at(x, y), str(a.get("label") or ""))) if n]
            what = labels[0][:62] if labels else what
        else:
            labels = [what if a.get("on") or a.get("mark") else f"'{pc.name_at(x, y)}'"]
        if not all(_allowed(ctx, action, n) for n in labels):
            return "The user said no to this click. Don't retry it."
        if action == "click":
            pc.click(x, y)
        elif action == "double_click":
            pc.click(x, y, count=2)
        elif action == "right_click":
            pc.click(x, y, button="right")
        elif action == "hover":
            pc.hover(x, y, float(a.get("seconds") or 1.0))
        else:
            pc.scroll(x, y, int(a.get("amount") or -5))
        return f"Done: {action.replace('_', ' ')} at {what}."
    if action == "format":
        return _format(ctx, pc, str(a.get("on") or ""), str(a.get("text") or ""))
    if action == "select":
        text = str(a.get("on") or a.get("text") or "")
        if not text:
            return "Error: give on = the text to select."
        pc.bring_target()
        from ..env import desktop
        if desktop.select_text(pc._state["target"][0], text):
            pc.begin()
            return f"Done: selected the text '{text[:50]}'."
        from ..env import ocr                      # no text access: drag across the words where they are printed
        spot = ocr.find(text, ocr.read_screen(pc.front_rect()))
        if spot is None:
            return f"Error: the text '{text[:50]}' isn't showing in the window."
        l, t, r, b = spot.rect
        return _one(ctx, {"action": "drag", "x": l - 1, "y": (t + b) // 2, "x2": r + 2, "y2": (t + b) // 2})
    if action == "drag":
        x, y, _ = _target(a)
        if a.get("x2") is None or a.get("y2") is None:
            return "Error: drag needs x2 and y2 (where to drop)."
        x2, y2 = int(a["x2"]), int(a["y2"])
        pc.require_point(x, y)
        pc.require_point(x2, y2)
        refusal = trade_guard.check_point("drag", x, y) or trade_guard.check_point("drag", x2, y2)
        if refusal:
            return refusal
        pc.drag(x, y, x2, y2)
        return f"Done: dragged from {pc.pos(x, y)} to {pc.pos(x2, y2)}."
    if action == "type":
        text = str(a.get("text") or "")
        if not text:
            return "Error: nothing to type."
        if a.get("on") or a.get("mark") or a.get("x") is not None:       # click into the box first
            clicked = _one(ctx, {**a, "action": "click"})
            if not clicked.startswith("Done"):
                return clicked
            runtime.sleep(0.15)
        pc.require_focus()
        refusal = trade_guard.check_keys(text=text)
        if refusal:
            return refusal
        if pc.password_at(None, None):
            return ("Not typed: the box with the keyboard focus is a password field. I never type passwords - "
                    "ask the user to type it themselves.")
        if not _may_type(ctx, text):
            return "The user said no to that command, so nothing was typed. Don't retry it."
        trust.of(ctx).typed = text
        if "\n" in text and not _may_enter(ctx, "enter"):
            return "The user said no to sending it, so nothing was typed. Don't retry."
        pc.type_human(text)
        return f"Done: typed {len(text)} characters."
    if action == "key":
        keys = str(a.get("keys") or a.get("text") or "")
        pc.require_focus()
        refusal = trade_guard.check_keys(keys=keys)
        if refusal:
            return refusal
        chosen = _chosen_file(pc, keys)
        if chosen is not None:                 # renaming / deleting acts on whatever is selected: be sure what that is
            if not chosen:
                return "Error: no file or folder is selected, so nothing was pressed. Click the right one first (on='its name')."
            if keys.lower().startswith("shift") and not trust.confirm(ctx, f"Delete '{chosen[:80]}' for good? It skips the Recycle Bin."):
                return "The user said no to deleting it. Don't retry."
            return f"Done: pressed {pc.key(keys)} on '{chosen[:80]}' (check that this is the one you meant)."
        pressed = keys.lower().replace(" ", "")
        if pressed in ("ctrl+v", "control+v", "shift+insert", "ctrl+shift+v"):
            import pyperclip
            pasted = pyperclip.paste() or ""
            if not _may_type(ctx, pasted):
                return "The user said no to that command, so nothing was pasted. Don't retry it."
            trust.of(ctx).typed = pasted
        if re.fullmatch(r"(ctrl\+|control\+)?(enter|return)", pressed) and not _may_enter(ctx, pressed):
            return "The user said no to sending it: Enter was not pressed. Don't retry."
        return f"Done: pressed {pc.key(keys)}."
    if action == "menu":
        return _menu(ctx, pc, trade_guard, str(a.get("path") or ""))
    return "Error: unknown action."


def _chosen_file(pc, keys: str) -> str | None:
    """In File Explorer (or on the desktop), before a key that renames or deletes: the names of the selected items ("" =
    none). None when this isn't such a moment, e.g. while a name is being typed."""
    if keys.lower().replace(" ", "") not in ("f2", "delete", "del", "shift+delete", "shift+del"):
        return None
    from ..env import desktop

    @desktop.on_uia_thread
    def probe():
        with desktop.uia() as auto:
            c = auto.GetFocusedControl()
            if c is None or c.ControlTypeName == "EditControl":
                return None
            for _ in range(4):
                if c is None or c.ClassName == "UIItemsView":
                    break
                c = c.GetParentControl()
            if c is None or c.ClassName != "UIItemsView":
                return None
            return ", ".join(i.Name for i in c.GetPattern(auto.PatternId.SelectionPattern).GetSelection())
    try:
        return probe()
    except Exception:
        return None


FORMAT_KEYS = {"bold": "ctrl+b", "italic": "ctrl+i", "underline": "ctrl+u", "left": "ctrl+l", "center": "ctrl+e",
               "right": "ctrl+r", "justify": "ctrl+j"}


def _format(ctx, pc, text: str, want: str) -> str:
    """Give exactly this text the wanted look, changing only what differs, and read the result back."""
    from ..env import desktop
    if not text or not want:
        return "Error: format needs on = the exact text and text = the look, e.g. 'bold, center'."
    pc.bring_target()
    hwnd = pc._state["target"][0]
    wanted: dict = {}
    for w in re.split(r"[,;]| and ", want.lower().replace("centre", "center").replace("centered", "center")
                      .replace("centerd", "center").replace("aligned", "").replace("align", "")):
        w = " ".join(w.split())
        off = re.match(r"(not|no|un|remove|without)[ -]?(bold|italic|underline)d?", w)
        if off:
            wanted[off.group(2)] = False
        elif w.rstrip("d") in ("bold", "italic", "underline") or w in ("bold", "bolded"):
            wanted["bold" if w.startswith("bold") else w.rstrip("d") if w != "underlined" else "underline"] = True
        elif w in ("left", "center", "right", "justify"):
            wanted["align"] = w
        elif w:
            return f"Error: format can't do '{w}' (it does bold, italic, underline, left, center, right, justify)."
    now = desktop.format_of(hwnd, text)
    if not now:
        return (f"Error: the exact text '{text[:50]}' isn't in a document I can read here. Check the spelling with read, "
                "or select it and use the app's buttons.")
    if not desktop.select_text(hwnd, text):
        return f"Error: couldn't select '{text[:50]}'."
    pc.require_focus()
    for k, v in wanted.items():
        if k == "align":
            if now.get("align") != v:
                pc.key(FORMAT_KEYS[v])
        elif now.get(k) != v:
            pc.key(FORMAT_KEYS[k])
            time.sleep(0.15)
            if desktop.format_of(hwnd, text).get(k) not in (v, None):    # it was partly on: the first press evened it out
                pc.key(FORMAT_KEYS[k])
    time.sleep(0.2)
    got = desktop.format_of(hwnd, text)
    wrong = {k: v for k, v in wanted.items() if got.get(k) is not None and got.get(k) != v}
    if wrong:
        return f"Error: '{text[:50]}' didn't take that look: it is {got}."
    return f"Done: '{text[:50]}' is now " + ", ".join(
        (v if k == "align" else k if v else f"not {k}") for k, v in wanted.items()) + " (checked)."


def _menu(ctx, pc, trade_guard, path: str) -> str:
    """Open the app's menus one after another and pick the last item, each found by its name."""
    steps = [p.strip() for p in path.replace("›", ">").split(">") if p.strip()]
    if len(steps) < 2:
        return "Error: give the whole path, e.g. 'Charts > Timeframes > H4'."
    pc.bring_target()
    for i, name in enumerate(steps):
        m = pc.pick(pc._front_marks(200), name)
        why = None
        if m is None:
            why = f"Error: there's no '{name}' " + ("in the menu bar." if i == 0 else f"under {' > '.join(steps[:i])}.")
        elif "disabled" in m.state:
            why = f"Error: '{name}' is greyed out."
        else:
            x, y = (m.rect[0] + m.rect[2]) // 2, (m.rect[1] + m.rect[3]) // 2
            pc.require_point(x, y)
            why = trade_guard.check_point("click", x, y)
        if why:
            for _ in range(i):                # close what was opened
                pc.key("esc")
            return why
        pc.click(x, y, keep=i + 1 < len(steps))    # the pointer stays while a submenu is open
        time.sleep(0.5)
    return f"Done: chose {' > '.join(steps)}."


def _same_act(a: dict, z: dict) -> bool:
    """The same action on the same thing; positions a few pixels apart are the same one."""
    keys = {k for k in (*a, *z) if k not in ("window", "seconds")}
    return all(abs(a[k] - z[k]) <= 8 if k in ("x", "y", "x2", "y2") and isinstance(a.get(k), (int, float)) and isinstance(z.get(k), (int, float)) else a.get(k) == z.get(k) for k in keys)


def _did_nothing(ctx, pc, a: dict, now: dict) -> str:
    """This very action has just changed nothing, and the screen is still as it was: a second time won't either."""
    task, idle = ctx.extra.get("pc_idle") or (None, [])
    if task != ctx.extra.get("task_id") or a.get("action") in ("wait", "hover") or re.search(r"volume|media", str(a.get("keys") or ""), re.I):
        return ""
    if any(_same_act(a, was) and pc.what_changed(then, now).startswith("NOTHING") for was, then in idle):
        return ("Error: not done again. This same action changed nothing just now, and the screen is still the same. Do something else: "
                "`read` or `zoom` to see what is really there, another target by its name, a key or the menu, or `wait` if it is still loading. "
                "If nothing else is left, tell the user plainly what doesn't work.")
    return ""


def _after(ctx, text: str, before: dict | None = None, call: dict | None = None) -> str:
    """Look again after acting, so the next decision is made on what's really on the screen now."""
    from ..env import computer as pc
    time.sleep(0.6)
    if before is not None:
        now = pc.glimpse()
        said = pc.what_changed(before, now)
        text += "\n" + said
        if call is not None and said.startswith("NOTHING"):
            task, idle = ctx.extra.get("pc_idle") or (None, [])
            ctx.extra["pc_idle"] = (ctx.extra.get("task_id"), [*(idle if task == ctx.extra.get("task_id") else [])[-7:], (dict(call), now)])
    data, legend = pc.screenshot()
    ctx.extra["attach_image"] = data
    if pc._state.get("target") and not pc.in_target():
        text += (" NOTE: another app came to the front, so nothing is numbered. If the user switched to it, leave it "
                 "to them.")
    return text + " New screenshot attached - check it shows what you expected." + (
        f"\nControls now:\n{legend}" if legend else "")
