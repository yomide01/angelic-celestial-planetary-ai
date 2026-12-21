"""Everyday laptop settings, done the direct way (no clicking around): volume, mute, screen brightness, opening a
Windows Settings page, Wi-Fi / Bluetooth / airplane / night light pages, and media keys."""
from __future__ import annotations

import os
import subprocess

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


def _volume():
    from pycaw.pycaw import AudioUtilities
    dev = AudioUtilities.GetSpeakers()
    ev = getattr(dev, "EndpointVolume", None)
    if ev is None:
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import IAudioEndpointVolume
        ev = cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
    return ev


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
      "Laptop settings, done directly. volume: get / set (level 0-100) / up / down (step, default 10) / mute / "
      "unmute. brightness: get / set / up / down (step default 10). open_settings: page (display, sound, "
      "bluetooth, wifi, network, airplane, night light, battery, power, apps, storage, update, privacy, camera, "
      "microphone, notifications, focus, background, themes, mouse, keyboard, printers, time, language, startup "
      "apps, about...). media: play_pause / next / previous. Use this instead of clicking for these.",
      {"what": {"type": "string", "enum": ["volume", "brightness", "open_settings", "media"]},
       "action": {"type": "string", "description": "get, set, up, down, mute, unmute; media: play_pause/next/previous"},
       "level": {"type": "integer", "description": "0-100 for set"},
       "step": {"type": "integer", "description": "for up/down, default 10"},
       "page": {"type": "string", "description": "for open_settings"}},
      ["what"])
def pc_settings(ctx, what: str, action: str = "get", level: int | None = None, step: int = 10, page: str = ""):
    action = (action or "get").lower().replace(" ", "_")
    step = max(1, min(int(step or 10), 100))
    if what == "volume":
        ev = _volume()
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
