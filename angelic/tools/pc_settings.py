"""Everyday laptop settings, done the direct way (no clicking around): volume, mute, screen brightness, opening a
Windows Settings page, Wi-Fi / Bluetooth / airplane / night light pages, and media keys."""
from __future__ import annotations

import os
import queue
import re
import subprocess
import threading

from . import tool

PAGES = {
    "settings": "", "display": "display", "sound": "sound", "bluetooth": "bluetooth", "wifi": "network-wifi",
    "network": "network-status", "airplane": "network-airplanemode", "night light": "nightlight",
    "battery": "batterysaver", "power": "powersleep", "apps": "appsfeatures", "default apps": "defaultapps",
    "storage": "storagesense", "update": "windowsupdate", "privacy": "privacy", "camera": "privacy-webcam",
    "microphone": "privacy-microphone", "notifications": "notifications", "focus": "quiethours",
    "personalization": "personalization", "background": "personalization-background", "colors": "colors",
    "themes": "themes", "lock screen": "lockscreen", "mouse": "mousetouchpad", "touchpad": "devices-touchpad",
    "keyboard": "keyboard", "printers": "printers", "time": "dateandtime", "language": "regionlanguage",
    "accounts": "yourinfo", "vpn": "network-vpn", "hotspot": "network-mobilehotspot", "about": "about",
    "startup apps": "startupapps", "multitasking": "multitasking", "projector": "project",
}
ASKED = {"unmute": r"unmute", "mute": r"mute|silen", "down": r"down|quiet|soft|low|decreas|reduc|dim|dark|less",
         "up": r"up|loud|rais|increas|high|brighte|more", "get": r"status|current|level|check|read|show"}


KEYS_LIGHT = ("The light under the keys can't be switched by a program on this HP: the keyboard does it by itself. Press F3, or Fn and F3 together, and it goes off or on. "
              "I didn't change anything.")


class _VolThread:
    """Dedicated STA COM thread for pycaw EndpointVolume: eliminates cross-thread comtypes Release() access violations."""

    def __init__(self):
        self._q: queue.Queue = queue.Queue()
        self._started = False
        self._lock = threading.Lock()

    def _run(self):
        import comtypes
        comtypes.CoInitialize()
        ev = None
        try:
            while True:
                fn, done, box = self._q.get()
                try:
                    if ev is None:
                        ev = _open_volume()
                    box["v"] = fn(ev)
                except Exception:
                    ev = None       # device may have changed; re-open next call
                    try:
                        ev = _open_volume()
                        box["v"] = fn(ev)
                    except Exception as e2:
                        box["e"] = e2
                finally:
                    done.set()
        finally:
            ev = None
            comtypes.CoUninitialize()

    def call(self, fn):
        with self._lock:
            if not self._started:
                self._started = True
                threading.Thread(target=self._run, name="com-volume", daemon=True).start()
        done, box = threading.Event(), {}
        self._q.put((fn, done, box))
        done.wait(10.0)
        if "e" in box:
            raise box["e"]
        if "v" not in box:
            raise TimeoutError("volume COM call timed out")
        return box["v"]


_VOL = _VolThread()


def _open_volume():
    from pycaw.pycaw import AudioUtilities
    dev = AudioUtilities.GetSpeakers()
    ev = getattr(dev, "EndpointVolume", None)
    if ev is None:
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume
        ev = cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
    return ev


def volume_call(fn):
    return _VOL.call(fn)


def _volume():
    return _open_volume()


def _ps(cmd: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=20,
                       creationflags=0x08000000)
    return (r.stdout or r.stderr).strip()


def _brightness() -> int | None:
    out = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness")
    try:
        return int(out.split()[0])
    except (ValueError, IndexError):
        return None


def _set_brightness(v: int) -> None:
    _ps(f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
        f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={v}}} | Out-Null")


def _key(vk: int):
    import ctypes
    u = ctypes.windll.user32
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)


@tool("pc_settings",
      "Laptop settings and hardware, done directly. volume: get / set (level 0-100) / up / down (step, default 10) / mute / "
      "unmute. brightness: get / set / up / down (step default 10). open_settings: page (display, sound, "
      "bluetooth, wifi, network, airplane, night light, battery, power, apps, storage, update, privacy, camera, "
      "microphone, notifications, focus, background, themes, mouse, keyboard, printers, time, language, startup "
      "apps, about...). media: play_pause / next / previous. my_panel: Angelic's own chat panel, action dark / light / auto. "
      "home_screen: Angelic himself in place of the Windows desktop, action on / off (nothing in Windows is changed). "
      "cooling: on (fan first, slower processor) / off (as before) / get (how hot it is). keyboard_light: the light under the keys, which is NOT the screen's brightness. "
      "motion: is the laptop on a desk, held or carried (looks through the camera for 3 seconds). Use this instead of clicking for these.",
      {"what": {"type": "string", "enum": ["volume", "brightness", "open_settings", "media", "my_panel", "home_screen", "cooling", "keyboard_light", "motion"]},
       "action": {"type": "string", "description": "get, set, up, down, mute, unmute; media: play_pause/next/previous"},
       "level": {"type": "integer", "description": "0-100 for set"},
       "step": {"type": "integer", "description": "for up/down, default 10"},
       "page": {"type": "string", "description": "for open_settings"}},
      ["what"], group="pc")
def pc_settings(ctx, what: str, action: str = "get", level: int | None = None, step: int = 10, page: str = ""):
    action = (action or "get").lower().strip().replace(" ", "_")
    try:
        step = max(1, min(abs(int(step or 10)), 100))
    except (TypeError, ValueError):
        return f"Error: step must be a whole number, not {step!r}."
    if what in ("volume", "brightness"):
        known = ("get", "set", "up", "down") + (("mute", "unmute") if what == "volume" else ())
        if action not in known:          # "louder", "turn it down": clear enough; anything else is said, not passed over
            action = next((a for a, words in ASKED.items() if a in known and re.search(words, action)), action)
        if action not in known:
            return f"Error: I don't know the {what} action {action!r}; use {', '.join(known)}. Nothing was changed."
        if action == "set" and level is None:
            return "Error: set needs level (0-100). Nothing was changed."
    if what == "keyboard_light":
        return KEYS_LIGHT
    if what == "cooling":
        from .. import cooling
        if action in ("get", "status", "report", "check"):
            return cooling.report()
        if action in ("off", "normal", "stop", "restore", "down", "unset"):
            return "Cooling is off: the power settings are as they were." if cooling.normal() else "Cooling wasn't on."
        if cooling.cool():
            t = cooling.processor()
            return (f"Cooling is on: the fan works first and the processor stays at {cooling.CAP}% at most, so it may be a little slower." +
                    (f" It's at {t:.0f} degrees now." if t else "") + " The fan's speed itself is set by the laptop, no program can do that.")
        return "Cooling is on already. " + cooling.report()
    if what == "motion":
        from .. import motion
        return motion.look()[1]
    if what == "home_screen":
        hud = ctx.extra.get("hud")
        home = getattr(hud, "home", None)
        if home is None:
            return "Error: my window isn't open here."
        if action in ("get", "status", "check"):
            return "I'm your home screen now." if home.shown else "The normal Windows desktop is showing."
        if action in ("off", "stop", "leave", "close", "normal", "restore", "windows"):
            return "Your normal desktop is back." if home.off() else "The normal desktop was showing already."
        if action not in ("on", "set", "start", "open", "show", "replace"):
            return "Error: action must be on or off."
        return ("I'm your home screen now. The whole screen is mine; put the mouse at the bottom edge and the taskbar comes up. Say \"bring back my normal home screen\" to undo it."
                if home.on() else "I'm your home screen already.")
    if what == "my_panel":
        hud = ctx.extra.get("hud")
        look = "dark" if "dark" in action or "black" in action else "light" if "light" in action or "white" in action else \
            "auto" if action in ("auto", "windows", "system", "default") else ""
        if not look:
            return "Error: action must be dark, light or auto (as Windows has it)."
        if hud is None or not hasattr(hud, "set_theme"):
            return "Error: my panel isn't open here."
        hud.set_theme(look)
        return "My panel now follows Windows (light or dark)." if look == "auto" else f"My panel is {look} now."
    if what == "volume":
        def _do_vol(ev):
            now = round(ev.GetMasterVolumeLevelScalar() * 100)
            if action in ("mute", "unmute"):
                ev.SetMute(1 if action == "mute" else 0, None)
                return f"Sound {'muted' if action == 'mute' else 'unmuted'} (volume {now}%)."
            if action in ("set", "up", "down"):
                new = level if action == "set" and level is not None else now + (step if action == "up" else -step)
                new = max(0, min(100, int(new)))
                ev.SetMasterVolumeLevelScalar(new / 100, None)
                if new > 0 and ev.GetMute():
                    ev.SetMute(0, None)
                return f"Volume {now}% -> {new}%."
            return f"Volume is {now}%{' (muted)' if ev.GetMute() else ''}."
        return volume_call(_do_vol)
    if what == "brightness":
        now = _brightness()
        if now is None:
            return "This screen doesn't let Windows change its brightness (external monitors usually don't)."
        if action in ("set", "up", "down"):
            new = level if action == "set" and level is not None else now + (step if action == "up" else -step)
            new = max(0, min(100, int(new)))
            _set_brightness(new)
            got = _brightness()
            return f"Brightness {now}% -> {got if got is not None else new}%."
        return f"Brightness is {now}%."
    if what == "open_settings":
        key = (page or "").strip().lower()
        uri = PAGES.get(key)
        if uri is None:
            uri = next((v for k, v in PAGES.items() if key and (key in k or k in key)), None)
        if uri is None:
            uri = ""
        os.startfile("ms-settings:" + uri)
        if ctx.extra.get("screen"):
            ctx.extra["screen"].note_opened(f"Windows Settings ({page or 'home'})")
        return f"Opened Settings{' > ' + page if page else ''}."
    if what == "media":
        vk = {"play_pause": 0xB3, "play": 0xB3, "pause": 0xB3, "next": 0xB0, "previous": 0xB1, "prev": 0xB1}.get(action)
        if vk is None:
            return "media action must be play_pause, next or previous"
        _key(vk)
        return f"Pressed {action.replace('_', '/')}."
    return "Unknown setting."


@tool("clipboard", "The user's clipboard. get: the text they copied. set: put `text` there, ready to paste.",
      {"action": {"type": "string", "enum": ["get", "set"]}, "text": {"type": "string"}}, ["action"], group="pc")
def clipboard(ctx, action: str, text: str = ""):
    import pyperclip
    if action == "set":
        pyperclip.copy(text)
        return f"Copied to the clipboard ({len(text)} characters)."
    return pyperclip.paste() or "The clipboard has no text (it may hold a picture or files)."


@tool("take_screenshot", "Save a screenshot of the user's screen as a picture file (Pictures\\Screenshots). To SEE the "
      "screen yourself use look_at_screen.",
      {"path": {"type": "string", "description": "optional .png path"}}, [], group="pc")
def take_screenshot(ctx, path: str = ""):
    import time

    import mss
    import mss.tools

    from ..core import runtime
    from .documents import free_name
    from .files import resolve
    p = resolve(path) if path else resolve("pictures") / "Screenshots" / f"Screenshot {time.strftime('%Y-%m-%d %H%M%S')}.png"
    if p.suffix.lower() != ".png":
        p = p.with_suffix(".png")
    p = free_name(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    runtime.sleep(0.5)                # my own windows have just stepped aside
    with mss.mss() as s:
        shot = s.grab(s.monitors[0])
        mss.tools.to_png(shot.rgb, shot.size, output=str(p))
    return f"Saved the screenshot: {p} ({shot.size[0]}x{shot.size[1]})."


@tool("set_wallpaper", "Set the desktop background to a picture file.", {"path": {"type": "string"}}, ["path"], group="pc")
def set_wallpaper(ctx, path: str):
    import ctypes

    from .files import resolve
    p = resolve(path)
    if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".bmp") or not p.is_file():
        return f"Error: {p} isn't a picture I can use (jpg, png or bmp)."
    ok = ctypes.windll.user32.SystemParametersInfoW(20, 0, str(p), 3)
    return f"The wallpaper is now {p.name}." if ok else "Error: Windows didn't accept that picture."
