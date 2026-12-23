"""`computer`: use any app on the screen like a person - look, point, click, drag, hover, scroll, type - and look
again to check. The engine is env/computer.py; trading terminals get extra guards (env/trade_guard.py)."""
from __future__ import annotations

import time

from ..core import runtime
from . import ask_if, tool

ACTS = ["screenshot", "zoom", "click", "double_click", "right_click", "hover", "drag", "type", "key", "scroll",
        "menu", "wait", "done"]


def _target(args) -> tuple[int, int, str]:
    from ..env import computer as pc
    if args.get("mark"):
        x, y, what = pc.mark(int(args["mark"]))
        return x, y, f"[{args['mark']}] {what}"
    if args.get("x") is None or args.get("y") is None:
        raise ValueError("give x and y (real screen pixels from the screenshot grid) or a mark number")
    return int(args["x"]), int(args["y"]), f"({int(args['x'])}, {int(args['y'])})"


def _describe(a: dict) -> str:
    act = a.get("action")
    if act == "menu":
        return f"choose {a.get('path')}"
    if act == "type":
        return f"type {str(a.get('text', ''))[:80]!r}"
    if act == "key":
        return f"press {a.get('keys')}"
    if act == "drag":
        return f"drag from ({a.get('x')}, {a.get('y')}) to ({a.get('x2')}, {a.get('y2')})"
    where = f"[{a['mark']}]" if a.get("mark") else f"({a.get('x')}, {a.get('y')})"
    return f"{act.replace('_', ' ')} at {where}"


def _ask(a, ctx):
    if a.get("action") in ("screenshot", "zoom", "wait", "done"):
        return None
    return ask_if(ctx, "ask_before_mouse_keyboard", f"Use your mouse/keyboard to {_describe(a)}?")


@tool("computer",
      "Use the computer like a person, in ANY app on the screen (desktop apps, dialogs, the MetaTrader terminal, "
      "games, canvases): YOU see the screen and act with your own pointer. Loop: screenshot -> decide -> act -> "
      "look at the new screenshot that comes back -> next. "
      "window: the app you're working in (part of its title, e.g. 'Notepad', 'Headway') - give it on your first "
      "call; clicks and keys that would land in any other app are refused. "
      "menu: path='Charts > Timeframes > H4' opens the app's menus and picks the item by name (the surest way for "
      "anything in a menu). "
      "screenshot: the whole screen with a coordinate grid (labels are real screen pixels) and numbered boxes "
      "[n] on the front window's controls (legend in the result). zoom (x,y,x2,y2): close-up of an area for small "
      "text, chart details or exact positions. click / double_click / right_click / hover (seconds): at mark=n "
      "(best: exact) or x,y. drag: x,y -> x2,y2 (move windows, sliders, draw trend lines on charts, select). "
      "type: text at a human pace into whatever has the focus (click the field first). key: 'enter', 'ctrl+s', "
      "'alt+tab', 'f5'. scroll: amount (negative = down) at x,y. wait: seconds. done: hand the screen back. "
      "After every action you get a fresh screenshot: check it worked before moving on. Prefer ui_act (exact, "
      "verified) for standard controls when you already have their numbers; use this for everything else.",
      {"action": {"type": "string", "enum": ACTS},
       "x": {"type": "integer"}, "y": {"type": "integer"}, "x2": {"type": "integer"}, "y2": {"type": "integer"},
       "window": {"type": "string"}, "path": {"type": "string"}, "mark": {"type": "integer"}, "text": {"type": "string"}, "keys": {"type": "string"},
       "amount": {"type": "integer"}, "seconds": {"type": "number"}},
      ["action"], group="computer", confirm=_ask)
def computer(ctx, action: str, **a):
    from ..env import computer as pc
    from ..env import trade_guard
    a["action"] = action
    hud = ctx.extra.get("hud")
    if hud is not None and hasattr(hud, "stop"):
        pc.on_stop = hud.stop
    task = ctx.extra.get("task_id")
    if ctx.extra.get("pc_task") != task:         # a new request starts without a window of its own
        ctx.extra["pc_task"], pc._state["target"] = task, None
    try:
        if a.get("window"):
            pc.set_target(str(a["window"]))
        if action == "screenshot":
            if pc._state.get("target"):
                pc.bring_target()
            data, legend = pc.screenshot()
            ctx.extra["attach_image"] = data
            return ("Screenshot attached (grid labels = real screen pixels). " +
                    (f"Controls in the front window:\n{legend}" if legend else
                     "No numbered controls here (canvas/chart/custom app): use x,y from the grid, zoom for detail."))
        if action == "zoom":
            x, y, x2, y2 = (int(a.get(k) or 0) for k in ("x", "y", "x2", "y2"))
            ctx.extra["attach_image"] = pc.zoom(x, y, x2, y2)
            return f"Close-up of ({x},{y})-({x2},{y2}) attached; its grid labels are still real screen pixels."
        if action == "wait":
            runtime.sleep(max(0.2, min(30.0, float(a.get("seconds") or 2))))
            return _after(ctx, "Waited.")
        if action == "done":
            pc.end()
            return "Handed the screen back to the user."
        if action in ("click", "double_click", "right_click", "hover", "scroll"):
            x, y, what = _target(a)
            pc.require_point(x, y)
            refusal = trade_guard.check_point(action, x, y)
            if refusal:
                return refusal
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
            return _after(ctx, f"Done: {action.replace('_', ' ')} at {what}.")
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
            return _after(ctx, f"Done: dragged from ({x},{y}) to ({x2},{y2}).")
        if action == "type":
            text = str(a.get("text") or "")
            if not text:
                return "Error: nothing to type."
            pc.require_focus()
            refusal = trade_guard.check_keys(text=text)
            if refusal:
                return refusal
            if pc.password_at(None, None):
                return ("Not typed: the box with the keyboard focus is a password field. I never type passwords - "
                        "ask the user to type it themselves.")
            pc.type_human(text)
            return _after(ctx, f"Typed {len(text)} characters.")
        if action == "key":
            keys = str(a.get("keys") or a.get("text") or "")
            pc.require_focus()
            refusal = trade_guard.check_keys(keys=keys)
            if refusal:
                return refusal
            done = pc.key(keys)
            return _after(ctx, f"Pressed {done}.")
        if action == "menu":
            return _menu(ctx, pc, trade_guard, str(a.get("path") or ""))
        return "Unknown action."
    except ValueError as e:
        return f"Error: {e}"
    except Exception as e:
        from ..env.desktop import DesktopError
        if isinstance(e, DesktopError):
            return f"Error: {e}"
        raise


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
    return _after(ctx, f"Done: chose {' > '.join(steps)}.")


def _after(ctx, text: str) -> str:
    """Look again after acting, so the next decision is made on what's really on the screen now."""
    from ..env import computer as pc
    time.sleep(0.7)
    data, legend = pc.screenshot()
    ctx.extra["attach_image"] = data
    if pc._state.get("target") and not pc.in_target():
        text += (" NOTE: another app came to the front, so nothing is numbered. If the user switched to it, leave it "
                 "to them.")
    return text + " New screenshot attached - check it shows what you expected." + (
        f"\nControls now:\n{legend}" if legend else "")
