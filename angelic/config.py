"""Paths, settings and keys.

config.yaml is the same for everybody. What the owner chose (names, voice, brains, what is allowed) is in data/settings.sealed and the AI keys
are in data/keys.sealed: both encrypted (core/atrest.py), with a key that Windows opens only for this user on this computer."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path

import yaml
from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent.parent
# memory, logs, caches, browser profile (private, git-ignored). ANGELIC_DATA points a trial run at another folder, so it never touches the
# real memory, logs or settings.
os.environ.setdefault("CT2_USE_MKL", "0")     # the listening model then reserves 200 MB instead of 930, at the same speed
DATA = Path(os.environ["ANGELIC_DATA"]) if os.environ.get("ANGELIC_DATA") else ROOT / "data"
SKILLS = ROOT / "skills"      # skills Angelic wrote for itself (with your approval)
SETTINGS, KEYS = DATA / "settings.sealed", DATA / "keys.sealed"
_KEY_NAME = re.compile(r"[A-Z][A-Z0-9_]*(?:KEY|TOKEN)$")
_lock = threading.RLock()
log = logging.getLogger("angelic.config")


def _sealed(path: Path) -> dict:
    from .core.atrest import Locked, box
    try:
        return json.loads(box(DATA).read(path)) if path.exists() else {}
    except (OSError, ValueError, Locked) as e:
        log.error("%s can't be read: %s", path.name, e)
        return {}


def _seal(path: Path, what: dict) -> None:
    from .core.atrest import box
    DATA.mkdir(parents=True, exist_ok=True)
    box(DATA).write(path, json.dumps(what, ensure_ascii=False).encode("utf-8"), sure=True)


def merge(a: dict, b: dict) -> dict:
    """b over a, also inside dictionaries."""
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def settings() -> dict:
    """What the owner chose: {"done": bool, "allowed": {...}, "config": {what goes over config.yaml}, "brains": [their own services], "use": {what for: which service}}."""
    with _lock:
        return _sealed(SETTINGS)


def save_settings(change: dict) -> dict:
    with _lock:
        now = merge(_sealed(SETTINGS), change)
        _seal(SETTINGS, now)
        return now


def keys() -> dict[str, str]:
    with _lock:
        return {k: v for k, v in _sealed(KEYS).items() if isinstance(v, str) and v}


def save_keys(change: dict[str, str | None]) -> None:
    """New keys in, None takes one out. Encrypted on the disk, and in this program's memory while it runs."""
    with _lock:
        now = keys()
        for k, v in change.items():
            if v:
                now[k] = os.environ[k] = v
            else:
                now.pop(k, None)
                os.environ.pop(k, None)
        _seal(KEYS, now)


def _take_in_env() -> None:
    """Keys that still stand open in .env move into the encrypted file; they leave .env only when they could be read back from there."""
    env = ROOT / ".env"
    if DATA != ROOT / "data" or not env.exists():
        return
    open_ = {k: v for k, v in dotenv_values(env).items() if v and _KEY_NAME.search(k)}
    if not open_:
        return
    from .core.atrest import box
    if not box(DATA).on:
        return
    save_keys(open_)
    if any(keys().get(k) != v for k, v in open_.items()):
        log.error("the keys couldn't be encrypted: they stay in .env")
        return
    left = [x for x in env.read_text(encoding="utf-8").splitlines() if x.split("=", 1)[0].strip() not in open_]
    tmp = env.with_name(".env.new")
    tmp.write_text("\n".join(left) + "\n", encoding="utf-8")
    os.replace(tmp, env)
    log.info("%d key(s) moved from .env into the encrypted file", len(open_))


def load_config() -> dict:
    for d in (DATA, SKILLS, DATA / "captures"):
        d.mkdir(parents=True, exist_ok=True)
    with _lock:
        try:
            _take_in_env()
        except Exception:
            log.exception("moving the keys out of .env")
        load_dotenv(ROOT / ".env")
        for k, v in keys().items():
            os.environ[k] = v
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    for part in ("assistant", "safety", "voice", "hud"):
        cfg.setdefault(part, {})
    cfg.setdefault("brains", [])
    mine = settings()
    cfg = merge(cfg, mine.get("config") or {})
    cfg["allowed"] = mine.get("allowed") or {}
    own = {b["name"]: b for b in mine.get("brains") or []}
    cfg["brains"] = list(own.values()) + [b for b in cfg["brains"] if b["name"] not in own]
    use = mine.get("use") or {}                       # {"brain", "eyes", "ears", "voice"}: a service of providers.py; "" = whichever is best at the moment
    if use.get("brain"):                              # the one they chose goes first, the others stand behind it
        cfg["brains"].sort(key=lambda b: b.get("provider") != use["brain"])
    for b in cfg["brains"]:
        if b.get("provider") == use.get("brain") and not b.get("only_seeing"):
            b["roles"] = {**(b.get("roles") or {}), **dict.fromkeys(("planner", "executor", "coder", "fast"), 13)}
        if b.get("provider") == use.get("eyes") and b.get("vision"):
            b["roles"] = {**(b.get("roles") or {}), "vision": 13}
    if use.get("songs") == "builtin":                 # nothing about a song is sent to a studio
        cfg["hud"]["sing_studio"] = False
    elif use.get("songs") == "hf":                    # the Hugging Face studios only, not ACE Music
        cfg["hud"].update(sing_studio=True, sing_ace=False)
    from . import accent, naming
    naming.use(cfg["assistant"].get("short_name") or naming.CODE)
    accent.use(cfg["hud"].get("voice_gender") or "male")
    return cfg
