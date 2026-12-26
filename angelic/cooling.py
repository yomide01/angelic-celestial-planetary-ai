"""Heat: how warm the laptop is, and what a program can do about it.

No program can set the fan's speed on this HP: the laptop's own controller does that, by temperature. What works is Windows'
own cooling: "active" (fan first, instead of slowing down) and a lower top speed for the processor, which takes the heat away at
its source. Whatever was set before is written down first and put back afterwards, also after a crash.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time

from .config import DATA

log = logging.getLogger("angelic.care")
KEPT = DATA / "cooling.json"            # the settings from before, while cooling is on
HOT, TOO_HOT, COOL = 85.0, 94.0, 68.0   # degrees at the processor (this one slows itself down at 100)
CAP = 80                                # per cent of the top speed while cooling: no short sprints, which make most of the heat
NAMES = ("SYSCOOLPOL", "PROCTHROTTLEMAX")
_lock = threading.Lock()


def heat() -> dict[str, float]:
    """Degrees Celsius for each place that is measured ({} if this laptop doesn't tell). No extra program is started for it."""
    try:
        import win32pdh as p
        q, out = p.OpenQuery(), {}
        try:
            got = [(x, p.AddCounter(q, x)) for x in p.ExpandCounterPath(r"\Thermal Zone Information(*)\High Precision Temperature")]
            p.CollectQueryData(q)
            for path, c in got:
                t = p.GetFormattedCounterValue(c, p.PDH_FMT_LONG)[1] / 10 - 273.15
                if 5 < t < 125:
                    out[path.split("(", 1)[1].split(")")[0].rsplit(".", 1)[-1].strip("_").upper()] = round(t, 1)
        finally:
            p.CloseQuery(q)
        return out
    except Exception as e:
        log.debug("no temperatures: %s", e)
        return {}


def processor(now: dict | None = None) -> float | None:
    """How hot the processor is (the hottest place, if none is called that)."""
    now = heat() if now is None else now
    return next((t for k, t in now.items() if k.startswith("CPU")), max(now.values(), default=None))


def _powercfg(*a: str) -> str:
    r = subprocess.run(["powercfg", *a], capture_output=True, text=True, errors="replace", timeout=15, creationflags=0x08000000)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[:200] or "Windows refused the power setting")
    return r.stdout


def _read() -> dict:
    """{"plan": the power plan, setting: [plugged in, on battery]}"""
    was = {"plan": re.search(r"[0-9a-f-]{36}", _powercfg("/getactivescheme"), re.I)[0]}
    for n in NAMES:
        v = [int(x, 16) for x in re.findall(r"0x([0-9a-f]{8})\s*$", _powercfg("/qh", was["plan"], "SUB_PROCESSOR", n), re.I | re.M)][-2:]
        if len(v) != 2:
            raise RuntimeError(f"couldn't read {n}")
        was[n] = v
    return was


def _write(plan: str, values: dict):
    for n in NAMES:
        for how, v in zip(("/setacvalueindex", "/setdcvalueindex"), values[n], strict=True):
            _powercfg(how, plan, "SUB_PROCESSOR", n, str(v))
    if plan.lower() in _powercfg("/getactivescheme").lower():          # (only then it counts at once; another plan you chose since stays chosen)
        _powercfg("/setactive", plan)


def cooling() -> bool:
    return KEPT.is_file()


def cool(by_himself: bool = False) -> bool:
    """Fan first, and no sprints. False if it was on already."""
    with _lock:
        if cooling():
            return False
        was = _read()
        KEPT.write_text(json.dumps({**was, "own": by_himself, "at": time.time()}), encoding="utf-8")      # written down before anything changes
        try:
            _write(was["plan"], {"SYSCOOLPOL": [1, 1], "PROCTHROTTLEMAX": [min(v, CAP) for v in was["PROCTHROTTLEMAX"]]})
        except Exception:
            _undo()
            raise
        log.info("cooling on (%s): fan first, processor at %d%% at most", "by myself" if by_himself else "asked", CAP)
        return True


def _undo() -> bool:
    if not cooling():
        return False
    was = json.loads(KEPT.read_text(encoding="utf-8"))
    _write(was["plan"], was)
    KEPT.unlink()
    log.info("cooling off: the power settings are as they were")
    return True


def normal() -> bool:
    """Everything as it was before cooling. False if there was nothing to undo."""
    with _lock:
        return _undo()


def busiest(seconds: float = 1.5) -> tuple[str, float]:
    """(the program that works the processor hardest, its share of all of it in per cent)."""
    import psutil
    before = {}
    for p in psutil.process_iter(["name"]):
        try:
            before[p.pid] = (p, sum(p.cpu_times()[:2]))
        except psutil.Error:
            pass
    time.sleep(seconds)
    used: dict[str, float] = {}
    for pid, (p, t) in before.items():
        try:
            name = re.sub(r"\.exe$", "", p.info["name"] or "", flags=re.I)
            if pid and name.lower() not in ("system idle process", "system"):
                used[name] = used.get(name, 0) + sum(p.cpu_times()[:2]) - t
        except psutil.Error:
            pass
    name = max(used, key=used.get, default="")
    return name, 100 * used.get(name, 0) / seconds / (psutil.cpu_count() or 1)


def report() -> str:
    now = heat()
    t = processor(now)
    if t is None:
        return "This laptop doesn't tell programs its temperature."
    word = "far too hot" if t >= TOO_HOT else "hot" if t >= HOT else "warm, which is normal while it works" if t >= COOL else "fine"
    name, share = busiest()
    out = f"The processor is at {t:.0f} degrees: {word}."
    if share >= 8:
        out += f" {name} is working it hardest ({share:.0f}%)."
    if cooling():
        out += " Cooling is on."
    elif t >= COOL:
        out += " Say 'cool the laptop down' and I'll let the fan work first and slow the processor."
    return out


class Watch:
    """Looks every half minute. Hot for a whole minute: cooling on, until it has been cool for three."""

    def __init__(self, tell=lambda text, urgent: None, read=processor, clock=time.time):
        self.tell, self.read, self.clock = tell, read, clock
        self.hot = 0
        self.cool_since = None
        self.told = -1e9
        self.easy = False                   # Angelic himself takes it easy: hot, or on a battery that is running down

    def look(self):
        t = self.read()
        if t is None:
            return
        self.hot = self.hot + 1 if t >= HOT else 0
        now = self.clock()
        own = cooling() and json.loads(KEPT.read_text(encoding="utf-8")).get("own")
        if self.hot >= 2 and not cooling():
            cool(by_himself=True)
            if now - self.told > 1800:
                self.told = now
                name, share = busiest()
                self.tell(f"The laptop got hot, {t:.0f} degrees, so I turned cooling on: the fan first, and a slower processor until it's cool again."
                          + (f" {name} is working it hardest." if share >= 15 else ""), False)
        elif t >= TOO_HOT and self.hot >= 4 and now - self.told > 600:
            self.told = now
            self.tell(f"The laptop is at {t:.0f} degrees even with cooling on. Please close heavy programs, put it on something hard and keep its vents free.", True)
        if t > COOL:
            self.cool_since = None
        elif self.cool_since is None:
            self.cool_since = now
        elif own and now - self.cool_since >= 180:
            normal()
        try:
            import psutil
            b = psutil.sensors_battery()
            self.easy = t >= HOT or cooling() or bool(b and not b.power_plugged and b.percent <= 25)
        except Exception:
            self.easy = t >= HOT

    def start(self):
        def run():
            try:
                if cooling() and json.loads(KEPT.read_text(encoding="utf-8")).get("own"):
                    normal()                # left over from a crash or a power cut
            except Exception:
                log.exception("couldn't put the power settings back")
            while True:
                try:
                    self.look()
                except Exception:
                    log.exception("watching the heat")
                    time.sleep(600)
                time.sleep(30)
        threading.Thread(target=run, name="heat", daemon=True).start()


watch = Watch()
