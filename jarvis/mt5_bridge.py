"""Talking to JuniorBridge, Junior's helper inside MetaTrader 5 (jarvis/mt5/JuniorBridge.mq5).

The bridge is an Expert Advisor WITHOUT any trading code: it switches the chart's symbol/timeframe, draws
Junior's analysis (levels, zones, entry/SL/TP) and saves chart pictures. Commands go through a small text file
in MetaTrader's shared "Common\\Files\\aat_junior" folder.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

SRC = Path(__file__).resolve().parent / "mt5" / "JuniorBridge.mq5"
COMMON = Path(os.environ.get("APPDATA", "")) / "MetaQuotes" / "Terminal" / "Common" / "Files" / "aat_junior"
ATTACH_HELP = ("To let me switch charts and draw in MetaTrader, add my chart helper once: in MT5 press Ctrl+N "
               "(Navigator), open Expert Advisors > AAT Junior, drag JuniorBridge onto your chart and press OK. "
               "It has no trading code, so it can never place or change an order. It stays on that chart after "
               "restarts.")


def status() -> dict | None:
    """The bridge's chart (symbol, period...) if it's running, else None."""
    f = COMMON / "bridge.txt"
    try:
        if time.time() - f.stat().st_mtime > 8:
            return None
        return dict(l.split("=", 1) for l in f.read_text(encoding="ascii", errors="replace").splitlines() if "=" in l)
    except OSError:
        return None


def send(lines: list[str], timeout: float = 6.0) -> str:
    if status() is None:
        raise RuntimeError(ATTACH_HELP)
    COMMON.mkdir(parents=True, exist_ok=True)
    rid = uuid.uuid4().hex[:8]
    reply = COMMON / "reply.txt"
    try:
        reply.unlink()
    except OSError:
        pass
    tmp = COMMON / f"cmd_{rid}.tmp"
    clean = [l.replace("\n", " ").replace("\r", " ") for l in lines]
    # bytes, not write_text: on Windows text mode would turn "\r\n" into "\r\r\n", and MetaTrader would then read
    # every command with a stray "\r" on the end ("unknown command clear\r", an id that never matches)
    tmp.write_bytes(("\r\n".join([f"id|{rid}", *clean]) + "\r\n").encode("ascii", errors="replace"))
    os.replace(tmp, COMMON / "cmd.txt")   # appears all at once: the bridge never reads half a command
    end = time.time() + timeout
    while time.time() < end:
        try:
            text = reply.read_text(encoding="ascii", errors="replace")
            if text.startswith(rid + "|"):
                return text.split("|", 1)[1]
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError("MetaTrader didn't answer (is the terminal frozen or the chart closed?)")


def rgb(name: str) -> str:
    return {"red": "220,60,60", "green": "40,180,90", "blue": "60,140,230", "gray": "140,140,140",
            "orange": "240,150,40", "zone_buy": "30,90,60", "zone_sell": "100,40,40",
            "zone": "40,70,110"}.get(name, name)


def install(data_path: str, terminal_dir: str) -> str:
    """Copy the bridge into MT5 and compile it with MetaEditor. Returns a short status."""
    dest_dir = Path(data_path) / "MQL5" / "Experts" / "AAT Junior"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "JuniorBridge.mq5"
    shutil.copyfile(SRC, dest)
    editor = Path(terminal_dir) / "MetaEditor64.exe"
    if not editor.exists():
        return "copied, but MetaEditor wasn't found to compile it"
    log = dest_dir / "compile.log"
    # MetaEditor wants  /compile:"path with spaces"  (quotes after the colon), so the line is built by hand
    subprocess.run(f'"{editor}" /compile:"{dest}" /log:"{log}"', timeout=120, creationflags=0x08000000)
    text = log.read_text(encoding="utf-16", errors="replace") if log.exists() else ""
    ex5 = dest.with_suffix(".ex5")
    ok = ex5.exists() and ex5.stat().st_mtime >= dest.stat().st_mtime - 5 and " 0 errors" in text.replace(",", " ")
    return "ready" if ok else f"compile problem: {text[-600:]}"
