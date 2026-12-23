"""Speech to text (Groq's free Whisper) and the word list that helps it spell the user's own names."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from openai import OpenAI

_client: tuple[str, OpenAI] | None = None      # kept open: a new connection costs ~0.5 s on every request


def transcribe(wav: bytes, cfg: dict) -> str:
    global _client
    v = cfg.get("voice", {})
    env = v.get("stt_api_key_env", "GROQ_API_KEY")
    key = os.getenv(env)
    if not key:
        raise RuntimeError(f"voice input needs {env} in .env (it's free)")
    if _client is None or _client[0] != key:
        _client = (key, OpenAI(api_key=key, base_url=v.get("stt_base_url", "https://api.groq.com/openai/v1"),
                               max_retries=1, timeout=12))
    r = _client[1].audio.transcriptions.create(
        model=v.get("stt_model", "whisper-large-v3"), file=("speech.wav", wav), language=v.get("language", "en"),
        prompt=speech_hint(cfg), temperature=0)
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
