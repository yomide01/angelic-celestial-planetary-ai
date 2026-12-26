"""Desktop computer use: windows, the controls inside any app, and acting on them by name (UI Automation).

They read the app's real controls and verify every action; `computer` is for apps that expose no controls.
"""
from __future__ import annotations

from ..env import desktop
from ..env.desktop import DesktopError
from . import tool


def _err(e: Exception) -> str:
    return f"Error: {e}" if isinstance(e, DesktopError) else f"Error: {type(e).__name__}: {e}"


@tool("windows", "List and manage app windows: action list (all windows, which monitor, which is in front), focus, "
      "minimize, maximize, restore, close, snap_left, snap_right, top_left, top_right, bottom_left, bottom_right, center, move_to_monitor (monitor=2), move (x, y, width, "
      "height), arrange (windows=[2 to 4 titles]: all of them side by side at once). `window` = part of its title or the app's process name.",
      {"action": {"type": "string", "enum": ["list", "focus", "minimize", "maximize", "restore", "close", "snap_left",
                                              "snap_right", "top_left", "top_right", "bottom_left", "bottom_right", "center", "move_to_monitor", "move", "arrange"]},
       "windows": {"type": "array", "items": {"type": "string"}}, "window": {"type": "string"}, "monitor": {"type": "integer"},
       "x": {"type": "integer"}, "y": {"type": "integer"}, "width": {"type": "integer"}, "height": {"type": "integer"}},
      ["action"], group="desktop")
def windows_tool(ctx, action: str, window: str = "", monitor: int = 0, x: int = None, y: int = None,
                 width: int = None, height: int = None, windows: list | None = None):
    try:
        if action == "arrange":
            return desktop.arrange([str(n) for n in windows or []]) if windows else "Error: give windows = the titles, 2 to 4."
        if action == "list":
            wins = desktop.windows()
            mons = desktop.monitors()
            return (f"{len(mons)} monitor(s): " + "; ".join(f"{i}: {m[2]-m[0]}x{m[3]-m[1]}" for i, m in
                                                            enumerate(mons, 1)) + "\nWindows (front first):\n" +
                    "\n".join("- " + w.brief() for w in wins))
        w = desktop.find_window(window)
        return desktop.window_action(w, action, x, y, width, height, monitor or None)
    except Exception as e:
        return _err(e)


@tool("ui_tree", "Read the controls of an app window (buttons, text boxes, checkboxes, toggles, menus, lists, "
      "dialogs) with their names, values and on/off state, each with a [number] for ui_act. `window` = part of the "
      "title or process name (empty = the app in front). `find` = only controls whose name/value contains this "
      "(use it for big windows). `text`=true returns the window's readable text instead.",
      {"window": {"type": "string"}, "find": {"type": "string"}, "text": {"type": "boolean"}}, group="desktop")
def ui_tree(ctx, window: str = "", find: str = "", text: bool = False):
    try:
        w = desktop.find_window(window)
        desktop.trading_guard(w)
        if text:
            return f"Text of {w.brief()}:\n" + desktop.text_of(w)
        return desktop.outline(w, query=find)
    except Exception as e:
        return _err(e)


def _ui_act_confirm(args, ctx):
    import re

    from ..core.policy import speaks_or_pays
    from .browser import COMPOSER, SEARCHES, asked_to_send
    label = desktop.describe_ref(args.get("ref", 0)).lower()
    named = re.search(r"['\"](.*)['\"]", label)
    name = named.group(1) if named else label
    if args.get("action") in ("type", "set_value"):
        from .computer import command_box
        ask = command_box(ctx, str(args.get("value") or ""), desktop.window_of_ref(args.get("ref", 0)))
        if ask:
            return ask
    if args.get("action") == "type" and "\n" in str(args.get("value") or "") and COMPOSER.search(name) and not SEARCHES.search(name):
        return None if asked_to_send(ctx, written=str(args["value"])) else f"Send this in \"{name[:60]}\"?\n\"{str(args['value']).strip()[:160]}\""
    if (args.get("action") or "click") in ("click", "invoke", "press", "double_click") and speaks_or_pays(name) and \
            not asked_to_send(ctx, name):
        return f"Click {desktop.describe_ref(args.get('ref', 0))}? It may send, buy, delete or publish something."
    return None


@tool("ui_act", "Operate a control from ui_tree by its [number], then read it back (the result says what changed). "
      "Actions: click (presses a button/link/menu item), double_click, right_click, set_value (replace the text of a "
      "box), type (type text at the cursor; newlines = Enter), toggle / on / off (switches and checkboxes), "
      "select (a list item; for a dropdown give value = the option name), expand, collapse, focus, read. "
      "Run ui_tree again after the window changes (new dialog, new page).",
      {"ref": {"type": "integer"}, "action": {"type": "string", "enum": [
          "click", "double_click", "right_click", "set_value", "type", "toggle", "on", "off", "select", "expand",
          "collapse", "focus", "read", "press"]},
       "value": {"type": "string", "description": "Text for set_value/type, option name for select"}},
      ["ref", "action"], confirm=_ui_act_confirm, group="desktop")
def ui_act(ctx, ref: int, action: str, value: str = ""):
    from ..live_hands import glance, unchanged
    call, task = (int(ref), action, value or ""), ctx.extra.get("task_id")
    idle = ctx.extra.get("ui_idle") or {}
    then = idle.get((task, call))
    if then is not None and unchanged(then, glance()):
        return ("Error: not done again. This same action changed nothing just now, and the screen is still the same. Run ui_tree again and choose another "
                "control or action, or tell the user plainly what doesn't work.")
    try:
        before = glance()
        out = desktop.act(*call)
        if action not in ("read", "focus") and "(unchanged)" in out:
            now = glance()
            if unchanged(before, now):
                ctx.extra["ui_idle"] = {**{k: v for k, v in list(idle.items())[-7:] if k[0] == task}, (task, call): now}
                out += " NOTHING CHANGED on the screen either: that did nothing. Don't repeat it."
        return out
    except Exception as e:
        return _err(e)
