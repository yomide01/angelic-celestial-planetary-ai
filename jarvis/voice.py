"""Speech to text (Groq's free Whisper) and the word list that helps it spell the user's own names."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from openai import OpenAI, RateLimitError

from .config import DATA

COUNT_FILE = DATA / "stt_day.json"        # how many recordings Groq has written out today (about 100 a day are free)
_LOCK = threading.Lock()
_quiet_until = 0.0                        # Groq said "too many this minute": the laptop's own model until then


def _count(add: int = 0, at_least: int = 0) -> int:
    """Today's number, after adding to it. Kept on disk: a restart doesn't give new ones."""
    with _LOCK:
        day = time.strftime("%Y-%m-%d")
        try:
            d = json.loads(COUNT_FILE.read_text(encoding="utf-8"))
            used = int(d["used"]) if d.get("day") == day else 0
        except (OSError, ValueError, KeyError, TypeError):
            used = 0
        now = max(used + add, at_least)
        if now != used:
            try:
                COUNT_FILE.write_text(json.dumps({"day": day, "used": now}), encoding="utf-8")
            except OSError:
                pass
        return now


def stt_left(cfg: dict) -> int:
    """How many recordings may still go to Groq today (a few are kept back, 0 = use the laptop's own model)."""
    if time.time() < _quiet_until:
        return 0
    return max(0, int(cfg.get("voice", {}).get("stt_daily", 100)) - 5 - _count())


_client: tuple[str, OpenAI] | None = None      # kept open: a new connection costs ~0.5 s on every request


def transcribe(wav: bytes, cfg: dict) -> str:
    global _client, _quiet_until
    v = cfg.get("voice", {})
    env = v.get("stt_api_key_env", "GROQ_API_KEY")
    key = os.getenv(env)
    if not key:
        raise RuntimeError(f"voice input needs {env} in .env (it's free)")
    if stt_left(cfg) <= 0:
        raise RuntimeError("today's free recordings are nearly used up, or too many this minute")
    if _client is None or _client[0] != key:
        _client = (key, OpenAI(api_key=key, base_url=v.get("stt_base_url", "https://api.groq.com/openai/v1"),
                               max_retries=0, timeout=12))
    _count(add=1)
    try:
        r = _client[1].audio.transcriptions.create(
            model=v.get("stt_model", "whisper-large-v3"), file=("speech.wav", wav), language=v.get("language", "en"),
            prompt=speech_hint(cfg), temperature=0)
    except RateLimitError as e:
        if re.search(r"per day|\(RPD\)|\(ASD\)", str(e), re.I):
            _count(at_least=int(v.get("stt_daily", 100)))
        else:
            _quiet_until = time.time() + 60
        raise
    return (r.text or "").strip()


_hint_cache: tuple[float, str] = (0.0, "")


def speech_hint(cfg: dict) -> str:
    """A short 'what you might hear' note for Whisper: Junior's name, the user's own folder/app names and words
    they use. Whisper spells these correctly far more often when it's told about them first."""
    global _hint_cache
    if time.time() - _hint_cache[0] < 600:
        return _hint_cache[1]
    words = ["Junior", "AAT Junior"]
    for folder in (Path.home() / "Desktop", Path.home() / "Documents", Path.home() / "Downloads"):
        try:
            items = sorted(folder.iterdir(), key=lambda p: -p.stat().st_mtime)
            # folder names only (never file names), and nothing that sounds private
            words += [p.name for p in items if p.is_dir() and not re.search(
                r"pass|secret|recover|backup code|token|key|bank|wallet|private|crack|activator|^\$|^\.", p.name, re.I)][:20]
        except OSError:
            pass
    words += cfg.get("voice", {}).get("vocabulary", [])
    seen, out = set(), []
    for w in words:
        w = re.sub(r"[_\-]+", " ", str(w)).strip()
        if w and len(w) < 40 and w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    hint = ("Junior, a laptop assistant, hears requests in Nigerian English. Names it may hear: "
            + ", ".join(out))[:700]
    _hint_cache = (time.time(), hint)
    return hint
