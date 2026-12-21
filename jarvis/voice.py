"""Talking to Jarvis: microphone in (free Groq Whisper), voice out (offline Windows voices)."""
from __future__ import annotations

import os
import re
import wave
from pathlib import Path

from openai import OpenAI

_engine = None


def record_until_enter(path: Path, samplerate: int = 16000) -> float:
    """Record from the microphone until the user presses Enter. Returns seconds recorded."""
    import numpy as np
    import sounddevice as sd
    chunks = []

    def callback(indata, frames, t, status):
        chunks.append(indata.copy())

    with sd.InputStream(samplerate=samplerate, channels=1, dtype="int16", callback=callback):
        input()
    data = np.concatenate(chunks) if chunks else np.zeros((0, 1), dtype="int16")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(samplerate)
        w.writeframes(data.tobytes())
    return len(data) / samplerate


def transcribe(path: Path, cfg: dict) -> str:
    v = cfg.get("voice", {})
    env = v.get("stt_api_key_env", "GROQ_API_KEY")
    key = os.getenv(env)
    if not key:
        raise RuntimeError(f"voice input needs {env} in .env (it's free)")
    client = OpenAI(api_key=key, base_url=v.get("stt_base_url", "https://api.groq.com/openai/v1"), max_retries=1,
                    timeout=20)
    with open(path, "rb") as f:
        r = client.audio.transcriptions.create(
            model=v.get("stt_model", "whisper-large-v3"), file=f, language=v.get("language", "en"),
            prompt=speech_hint(cfg), temperature=0)
    return (r.text or "").strip()


_hint_cache: tuple[float, str] = (0.0, "")


def speech_hint(cfg: dict) -> str:
    """A short 'what you might hear' note for Whisper: Junior's name, the user's own folder/app names and words
    they use. Whisper spells these correctly far more often when it's told about them first."""
    import time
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


def speak(text: str, rate: int = 185):
    global _engine
    import pyttsx3
    if _engine is None:
        _engine = pyttsx3.init()
        _engine.setProperty("rate", rate)
    clean = re.sub(r"```.*?```", " (code shown on screen) ", text, flags=re.S)
    clean = re.sub(r"[`*_#>|\[\]]", "", clean)
    _engine.say(clean[:1500])
    _engine.runAndWait()
