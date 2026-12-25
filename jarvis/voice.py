"""Speech to text (Groq's free Whisper) and the word list that helps it spell the user's own names."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from openai import OpenAI, RateLimitError

from .config import DATA

COUNT_FILE = DATA / "stt_day.json"        # what each speech model has left: Groq says it with every answer
_LOCK = threading.Lock()
_quiet_until = 0.0                        # Groq said "too many this minute": the laptop's own model until then


def _models(v: dict) -> list[str]:
    return [m for m in (v.get("stt_model", "whisper-large-v3"), v.get("stt_fallback_model")) if m]


def _saved() -> dict:
    try:
        d = json.loads(COUNT_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d.get("left"), dict) else {"left": {}}
    except (OSError, ValueError, AttributeError):
        return {"left": {}}


def _left(model: str, daily: int) -> float:
    """The allowance fills up again bit by bit (100 a day = one every 14.4 minutes)."""
    left, at = _saved()["left"].get(model, (daily, time.time()))
    return min(daily, left + max(0.0, time.time() - at) * daily / 86400)


def _note_left(model: str, left: float):
    with _LOCK:
        d = _saved()
        d["left"][model] = (max(0.0, left), time.time())
        try:
            COUNT_FILE.write_text(json.dumps(d), encoding="utf-8")
        except OSError:
            pass


def stt_left(cfg: dict) -> int:
    """How many recordings may still go to Groq now, all speech models together (0 = use the laptop's own model)."""
    if time.time() < _quiet_until:
        return 0
    v = cfg.get("voice", {})
    return sum(int(_left(m, int(v.get("stt_daily", 100)))) for m in _models(v))


_client: tuple[str, OpenAI] | None = None      # kept open: a new connection costs ~0.5 s on every request


def transcribe(wav: bytes, cfg: dict, raw: bool = False) -> str:
    """raw: exactly as the speech model wrote it, without the corrections (for practice.py)."""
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
    daily, last = int(v.get("stt_daily", 100)), None
    _how_it_sounded(wav)
    for model in [m for m in _models(v) if _left(m, daily) >= 1]:
        try:
            r = _client[1].audio.transcriptions.with_raw_response.create(
                model=model, file=("speech.wav", wav), language=v.get("language", "en"), prompt=speech_hint(cfg), temperature=0)
        except RateLimitError as e:
            last = e
            if re.search(r"per day|\(RPD\)|\(ASD\)", str(e), re.I):
                _note_left(model, 0)
                continue                      # the other model has recordings of its own
            _quiet_until = time.time() + 60
            raise
        told = str(r.headers.get("x-ratelimit-remaining-requests", ""))
        _note_left(model, float(told) if told.isdigit() else _left(model, daily) - 1)
        return (r.parse().text or "").strip() if raw else tidy(r.parse().text or "")
    raise last or RuntimeError("today's free recordings are used up")


def _how_it_sounded(wav: bytes):
    """One line in the log: how loud the voice was and how far above the room's noise, so "is it my microphone?" has an answer."""
    import numpy as np
    x = np.frombuffer(wav[44:], np.int16).astype(np.float32) / 32768
    x = x[:len(x) // 480 * 480].reshape(-1, 480)
    if len(x) < 10:
        return
    db = 20 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1e-7)
    voice, room = np.percentile(db, 90), np.percentile(db, 8)
    clipped = float((np.abs(x) > 0.985).mean())
    logging.getLogger("junior.listen").info("sound: voice %.0f dB, room %.0f dB, %.1f s%s", voice, room, len(x) * 0.03, f", too loud ({clipped:.1%} cut off)" if clipped > 0.002 else "")


_CLOCK = re.compile(r"\b(1[0-2]|0?[1-9])[ .:]?([0-5]\d)[\s.,]*([aeip])[\s.\-]*m\b\.?", re.I)
_ALARM = re.compile(r"(\b(?:alarm|remind|wake|timer|schedule)\w*\b[^.?!\n]{0,60}?\b(?:for|at|by|to)\s+)(1[0-2]|0?[1-9])[ .]?([0-5]\d)\b(?![\d:%])", re.I)


def tidy(text: str) -> str:
    """Times the way they were meant: "251 E.M." is 2:51 a.m., "an alarm for 2.51" is 2:51."""
    text = _CLOCK.sub(lambda m: f"{int(m[1])}:{m[2]} {'p' if m[3].lower() == 'p' else 'a'}.m.", text.strip())
    from . import heard
    return heard.fix(_ALARM.sub(lambda m: f"{m[1]}{int(m[2])}:{m[3]}", text))


_hint_cache: tuple[float, str] = (0.0, "")
SPOKEN = ("A Nigerian man talks to his assistant Junior. Junior, are you there? I said, are you there? Talk to me. How far? Can you hear me? "
          "Junior, abeg open Chrome. What are you doing there? Speak British English. Speak Nigerian English.")


def speech_hint(cfg: dict) -> str:
    """A short 'what you might hear' note for Whisper: Junior's name, the user's own folder/app names and words
    they use. Whisper spells these correctly far more often when it's told about them first."""
    global _hint_cache
    if time.time() - _hint_cache[0] < 600:
        return _hint_cache[1]
    # the way he is really spoken to comes last: Whisper follows the end of the note most, and copies its style (whole words, no made-up initials)
    v, me = cfg.get("voice", {}), str((cfg.get("assistant") or {}).get("user_name") or "")
    words = ["AAT Junior", me] + list(v.get("vocabulary", []))
    for folder in (Path.home() / "Desktop", Path.home() / "Documents"):
        try:
            items = sorted((p for p in folder.iterdir() if p.is_dir()), key=lambda p: -p.stat().st_mtime)
            # folder names only (never file names), and nothing that sounds private
            words += [p.name for p in items if not re.search(r"pass|secret|recover|backup code|token|key|bank|wallet|private|crack|activator|^\$|^\.", p.name, re.I)][:5]
        except OSError:
            pass
    seen, out = set(), []
    for w in words:
        w = re.sub(r"[_\-]+", " ", str(w)).strip()
        if w and len(w) < 40 and w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    hint = ("Names: " + ", ".join(out))[:330] + ". " + SPOKEN
    _hint_cache = (time.time(), hint)
    return hint
