"""Seeing the screen, using the mouse and keyboard, and looking through the camera."""
from __future__ import annotations

import io
import time

from ..config import DATA
from . import ask_if, tool


def grab_screen() -> tuple[bytes, tuple[int, int], float]:
    import mss
    from PIL import Image
    with mss.mss() as s:
        shot = s.grab(s.monitors[1])
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    scale = 1.0
    if img.width > 1920:
        scale = img.width / 1920
        img = img.resize((1920, round(img.height / scale)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    data = buf.getvalue()
    (DATA / "captures" / "screen_latest.jpg").write_bytes(data)
    return data, img.size, scale


@tool("look_at_screen", "Take a screenshot of the user's screen and answer a question about it (what's open, "
      "what an error says, where a button is). Gives x,y coordinates when asked where things are.",
      {"question": {"type": "string"}}, ["question"])
def look_at_screen(ctx, question: str):
    data, (w, h), scale = grab_screen()
    prompt = (f"This is a screenshot of the user's Windows screen, {w}x{h} pixels. {question}\n"
              f"If anything needs clicking, give the x,y pixel coordinates of the centre of each relevant element "
              f"in this image.")
    answer, brain = ctx.router.vision(prompt, data)
    if scale != 1.0:
        answer += f"\n(Coordinates are in screenshot pixels; multiply by {scale:.3f} for real screen pixels.)"
    return answer


def _describe(a):
    act = a.get("action")
    if act in ("type",):
        return f"type {a.get('text', '')[:120]!r}"
    if act in ("hotkey", "press"):
        return f"press {a.get('keys')}"
    if act == "scroll":
        return f"scroll {a.get('amount', -5)}"
    return f"{act} at ({a.get('x')}, {a.get('y')})"


TRADING_EXES = {"terminal64.exe": "MetaTrader 5", "terminal.exe": "MetaTrader 4", "ctrader.exe": "cTrader"}


def _looked_first(ctx) -> bool:
    """Blind clicks/typing are allowed once the app's controls were read in this task (ui_tree / screen_marks /
    look_at_screen), or when the desktop tools aren't installed."""
    from . import TOOLS
    if "ui_tree" not in TOOLS:
        return True
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    if db is None or not tid:
        return True
    return any(a["tool"] in ("ui_tree", "screen_marks", "look_at_screen") for a in db.actions(tid))


def _trading_window(x=None, y=None) -> str | None:
    """The trading app under the click point (or in front, for typing), if any."""
    try:
        import ctypes
        from ctypes import wintypes

        import psutil
        u = ctypes.windll.user32
        if x is not None and y is not None:
            h = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
            h = u.GetAncestor(h, 2) or h   # GA_ROOT: the top-level window
        else:
            h = u.GetForegroundWindow()
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return TRADING_EXES.get(psutil.Process(pid.value).name().lower())
    except Exception:
        return None


@tool("mouse_keyboard",
      "Control the real mouse and keyboard. Actions: click, double_click, right_click, move (x,y in screen pixels, "
      "get them from look_at_screen first), type (text), press (one key, e.g. enter, esc, tab), hotkey (keys like "
      "ctrl+c, alt+tab, win+d), scroll (amount: negative = down). Moving the mouse to a screen corner aborts.",
      {"action": {"type": "string", "enum": ["click", "double_click", "right_click", "move", "type", "press",
                                             "hotkey", "scroll"]},
       "x": {"type": "integer"}, "y": {"type": "integer"}, "text": {"type": "string"},
       "keys": {"type": "string"}, "amount": {"type": "integer"}},
      ["action"],
      confirm=lambda a, ctx: ask_if(ctx, "ask_before_mouse_keyboard", f"Use your mouse/keyboard to {_describe(a)}?"))
def mouse_keyboard(ctx, action: str, x: int | None = None, y: int | None = None, text: str = "",
                   keys: str = "", amount: int = -5):
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.15
    needs_xy = action in ("click", "double_click", "right_click", "move")
    if needs_xy and (x is None or y is None):
        return "Error: this action needs x and y."
    trading = _trading_window(x, y) if action != "move" else None
    if action in ("click", "double_click", "right_click", "type") and not trading and not _looked_first(ctx):
        return ("Not run: read the app's controls first with ui_tree (window = the app) and use ui_act on them - "
                "that's reliable and verified. Use mouse_keyboard only if ui_tree shows no usable controls "
                "(e.g. a game or drawing canvas); it will work after you've tried ui_tree.")
    if trading:
        return (f"Refused: that would click/type in {trading}, a live-money trading app, where one wrong click "
                "can open or close a trade. Use the `market` tool instead (mt5_chart to switch symbol/timeframe, "
                "setup to analyse and draw). If it says the chart helper isn't attached, tell the user the "
                "one-time step and stop; don't click around the terminal.")
    if action == "click":
        pyautogui.click(x, y)
    elif action == "double_click":
        pyautogui.doubleClick(x, y)
    elif action == "right_click":
        pyautogui.rightClick(x, y)
    elif action == "move":
        pyautogui.moveTo(x, y, duration=0.2)
    elif action == "type":
        if text.isascii():
            pyautogui.write(text, interval=0.01)
        else:
            import pyperclip
            pyperclip.copy(text)
            pyautogui.hotkey("ctrl", "v")
    elif action == "press":
        pyautogui.press((keys or text).lower())
    elif action == "hotkey":
        pyautogui.hotkey(*[k.strip().lower() for k in (keys or text).split("+") if k.strip()])
    elif action == "scroll":
        pyautogui.scroll(int(amount) * 120)
    else:
        return "Unknown action."
    time.sleep(0.4)
    return f"Done: {_describe({'action': action, 'x': x, 'y': y, 'text': text, 'keys': keys, 'amount': amount})}."


def camera_frame() -> bytes:
    import cv2
    cam = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cam.isOpened():
        raise RuntimeError("the camera isn't available (another app may be using it, or camera access is off in "
                           "Windows Settings > Privacy > Camera)")
    try:
        frame = None
        for _ in range(10):  # let exposure settle
            ok, f = cam.read()
            if ok:
                frame = f
            time.sleep(0.05)
    finally:
        cam.release()
    if frame is None:
        raise RuntimeError("the camera returned no picture")
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    data = buf.tobytes()
    (DATA / "captures" / "camera_latest.jpg").write_bytes(data)
    return data


@tool("look_through_camera", "Take a photo with the laptop camera and answer a question about it (who or what is "
      "in front of the laptop, what the user is holding, etc.).", {"question": {"type": "string"}}, ["question"])
def look_through_camera(ctx, question: str):
    ctx.notify("Using the camera.")
    data = camera_frame()
    answer, brain = ctx.router.vision(f"This photo was just taken with the laptop's webcam. {question}", data)
    return answer
