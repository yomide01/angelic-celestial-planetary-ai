"""Speech to text (Groq's free Whisper, or the ears of any service the owner connected: services.py) and the word list that helps it spell the user's own names."""
from __future__ import annotations

import json
import io
import logging
import os
import re
import threading
import time
from pathlib import Path

from openai import OpenAI, RateLimitError

from .config import DATA
from . import naming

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
    from . import services
    if any(s != "groq" and services.ready(s, "ears") for s in v.get("ears") or []):
        return 500                          # (they have no small daily number to save)
    if "groq" not in v.get("ears", ["groq"]):
        return 0
    return sum(int(_left(m, int(v.get("stt_daily", 100)))) for m in _models(v))


_client: tuple[str, OpenAI] | None = None      # kept open: a new connection costs ~0.5 s on every request


def small(wav: bytes) -> tuple[str, bytes]:
    """The same recording without the silence around it and packed as Opus: on a slow line the plain one took seconds to send."""
    try:
        import av
        import numpy as np
        x = np.frombuffer(wav[44:], np.int16)
        n = 320
        loud = np.sqrt((x[:len(x) // n * n].reshape(-1, n).astype(np.float32) ** 2).mean(axis=1)) if len(x) >= n else np.zeros(0)
        if len(loud):
            floor = max(60.0, float(np.percentile(loud, 10)) * 2.5)
            on = np.flatnonzero(loud > floor)
            if len(on):                                    # 0.3 s is left on both sides: a soft beginning or end is speech too
                x = x[max(0, (on[0] - 15) * n):(on[-1] + 16) * n]
        box = io.BytesIO()
        with av.open(box, "w", format="ogg") as f:
            s = f.add_stream("libopus", rate=16000, layout="mono")
            s.bit_rate = 32000
            frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(x).reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = 16000
            for p in s.encode(frame):
                f.mux(p)
            for p in s.encode(None):
                f.mux(p)
        out = box.getvalue()
        if 200 < len(out) < len(wav):
            return "speech.ogg", out
    except Exception as e:
        logging.getLogger("angelic.listen").info("recording sent as it is (%s: %s)", type(e).__name__, str(e)[:80])
    return "speech.wav", wav


def transcribe(wav: bytes, cfg: dict, raw: bool = False) -> str:
    """The words, from the first of the owner's services that answers."""
    from . import services
    last, v = None, cfg.get("voice", {})
    for s in v.get("ears", ["groq"]):
        try:
            if s == "groq":
                return _groq(wav, cfg, raw)
            if services.ready(s, "ears"):
                text = services.hear(s, *small(wav), language=v.get("language", "en"), hint=naming.out(speech_hint(cfg)))
                return text if raw else tidy(text)
        except Exception as e:
            last = e
            logging.getLogger("angelic.listen").info("ears of %s: %s", s, str(e)[:120])
    raise last or RuntimeError("no online ears are ready")


def _groq(wav: bytes, cfg: dict, raw: bool = False) -> str:
    """raw: exactly as the speech model wrote it, without the corrections (for practice.py)."""
    global _client, _quiet_until
    v = cfg.get("voice", {})
    env = v.get("stt_api_key_env", "GROQ_API_KEY")
    key = os.getenv(env)
    if not key:
        raise RuntimeError(f"voice input needs a key for {env.split('_')[0].title()}")
    if time.time() < _quiet_until or sum(int(_left(m, int(v.get("stt_daily", 100)))) for m in _models(v)) <= 0:
        raise RuntimeError("today's free recordings are nearly used up" if time.time() >= _quiet_until else "too many recordings this minute")
    if _client is None or _client[0] != key:
        _client = (key, OpenAI(api_key=key, base_url=v.get("stt_base_url", "https://api.groq.com/openai/v1"),
                               max_retries=0, timeout=12))
    daily, last = int(v.get("stt_daily", 100)), None
    _how_it_sounded(wav)
    sent = small(wav)
    second = None if raw else _second_opinion(sent, cfg, daily)
    for model in [m for m in _models(v) if _left(m, daily) >= 1]:
        try:
            r = _client[1].audio.transcriptions.with_raw_response.create(
                model=model, file=sent, language=v.get("language", "en"), prompt=naming.out(speech_hint(cfg)), temperature=0)
        except RateLimitError as e:
            last = e
            if re.search(r"per day|\(RPD\)|\(ASD\)", str(e), re.I):
                _note_left(model, 0)
                continue                      # the other model has recordings of its own
            _quiet_until = time.time() + 60
            raise
        told = str(r.headers.get("x-ratelimit-remaining-requests", ""))
        _note_left(model, float(told) if told.isdigit() else _left(model, daily) - 1)
        if raw:
            return (r.parse().text or "").strip()
        text = tidy(r.parse().text or "")
        _compare(text, model, second)
        return text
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
    logging.getLogger("angelic.listen").info("sound: voice %.0f dB, room %.0f dB, %.1f s%s", voice, room, len(x) * 0.03, f", too loud ({clipped:.1%} cut off)" if clipped > 0.002 else "")


_other: tuple[float, str, str] = (0.0, "", "")            # when, what was heard, and what the other model heard instead


def _second_opinion(sent: tuple[str, bytes], cfg: dict, daily: int) -> dict | None:
    """The other free speech model hears the same recording at the same time. Each says it is just as sure when it is wrong, but they are
    seldom wrong in the same way (measured on the owner's voice). Only while it has recordings to spare."""
    models = _models(cfg.get("voice", {}))
    if len(models) < 2 or not cfg.get("voice", {}).get("second_opinion", True) or _left(models[0], daily) < 1:
        return None
    # The second model's recordings are the reserve for when the first has none left: only what the rest of the day won't need is spent on checking
    now = time.localtime()
    if _left(models[1], daily) < max(25.0, daily * (0.3 + 0.6 * (24 - now.tm_hour - now.tm_min / 60) / 24)):
        return None
    box: dict = {"model": models[1], "done": threading.Event()}
    client = _client[1]

    def ask():
        try:
            r = client.audio.transcriptions.with_raw_response.create(model=models[1], file=sent, language=cfg.get("voice", {}).get("language", "en"),
                                                                     prompt=naming.out(speech_hint(cfg)), temperature=0)
            told = str(r.headers.get("x-ratelimit-remaining-requests", ""))
            _note_left(models[1], float(told) if told.isdigit() else _left(models[1], daily) - 1)
            box["text"] = tidy(r.parse().text or "")
        except Exception as e:
            logging.getLogger("angelic.listen").info("no second opinion: %s", type(e).__name__)
        finally:
            box["done"].set()
    threading.Thread(target=ask, name="second-opinion", daemon=True).start()
    return box


def _compare(text: str, model: str, second: dict | None):
    global _other
    _other = (0.0, "", "")
    if second is None or second["model"] == model:
        return
    second["done"].wait(0.7)                                # (it is usually there first; never worth a longer wait)
    alt = second.get("text", "")
    if alt and _plain(alt) != _plain(text):
        _other = (time.time(), text, alt)
        logging.getLogger("angelic.listen").info("the two speech models heard it differently")


def _plain(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", s.lower().replace("'", "")))


def other_hearing(text: str) -> str:
    """What the other model heard, when it wasn't the same as this request ("" otherwise)."""
    at, first, alt = _other
    said = _plain(text)
    return alt if said and time.time() - at < 90 and _plain(first).endswith(said) and _plain(alt) != said else ""


_CLOCK = re.compile(r"\b(1[0-2]|0?[1-9])[ .:]?([0-5]\d)[\s.,]*([aeip])[\s.\-]*m\b\.?", re.I)
_ALARM = re.compile(r"(\b(?:alarm|remind|wake|timer|schedule)\w*\b[^.?!\n]{0,60}?\b(?:for|at|by|to)\s+)(1[0-2]|0?[1-9])[ .]?([0-5]\d)\b(?![\d:%])", re.I)


def tidy(text: str) -> str:
    """Times the way they were meant: "251 E.M." is 2:51 a.m., "an alarm for 2.51" is 2:51."""
    text = _CLOCK.sub(lambda m: f"{int(m[1])}:{m[2]} {'p' if m[3].lower() == 'p' else 'a'}.m.", text.strip())
    from . import heard
    return heard.fix(_ALARM.sub(lambda m: f"{m[1]}{int(m[2])}:{m[3]}", text))


_hint_cache: tuple[float, str] = (0.0, "")
SPOKEN = ("A Nigerian man talks to his assistant Angelic. Angelic, are you there? I said, are you there? Talk to me. How far? Can you hear me? "
          "Angelic, abeg open Chrome. Abeg, no wahala. Wetin dey happen? How una dey? What are you doing there? Why is my laptop hot? Check the gold chart. "
          "Speak British English. Speak Nigerian English.")


def speech_hint(cfg: dict) -> str:
    """A short 'what you might hear' note for Whisper: Angelic's name, the user's own folder/app names and words
    they use. Whisper spells these correctly far more often when it's told about them first."""
    global _hint_cache
    if time.time() - _hint_cache[0] < 600:
        return _hint_cache[1]
    # the way he is really spoken to comes last: Whisper follows the end of the note most, and copies its style (whole words, no made-up initials)
    v, me = cfg.get("voice", {}), str((cfg.get("assistant") or {}).get("user_name") or "")
    words = ["Angelic", me] + list(v.get("vocabulary", []))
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
