"""Whole songs from a free music model: real instruments, a real-sounding singer.

ACE-Step (open, MIT licence) on Hugging Face's free shared computers. Nothing is paid; there is a small daily allowance: about
one song a day without an account, more with a free Hugging Face token (HF_TOKEN in .env). Only the lyrics and a description of
the style are sent. When it's used up, busy or offline, `make` returns None and Junior sings by itself (see singer.py).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

import numpy as np

from ..config import DATA
from ..net import net

log = logging.getLogger("junior.studio")
SPACE = "victor/ace-step-jam"
STATE = DATA / "studio.json"
SR = 48000
VOICE = "deep warm male vocal, baritone, close and natural"
SOUND = {
    "pop": "modern pop, 104 bpm, tight drums, warm bass, clean electric guitar, piano, catchy chorus",
    "hiphop": "hip hop, rap, boom bap drums, 90 bpm, dusty piano loop, sub bass, confident male rapper, rhythmic spoken flow",
    "trap": "trap, rap, 140 bpm half time, deep 808 bass, rolling hi-hats, dark bells, male rapper",
    "drill": "drill, rap, 142 bpm half time, sliding 808 bass, syncopated hi-hats, dark strings, male rapper",
    "afrobeats": "Afrobeats, Nigerian afropop, Lagos, danceable 104 bpm groove, syncopated afro percussion, congas, shekere, plucked "
                 "highlife guitar, bouncy bassline, upbeat",
    "amapiano": "amapiano, South African house, 112 bpm, deep log drum bass, shakers, jazzy piano chords, laid back groove",
    "afro-amapiano": "afrobeats amapiano fusion, 110 bpm, log drum bass, shakers, congas, plucked guitar, smooth afropop melody",
    "rnb": "contemporary R&B, 74 bpm, electric piano, deep bass, soft drums, silky harmonies",
    "gospel": "gospel, 78 bpm, hammond organ, piano, live drums, choir harmonies, uplifting",
    "reggae": "roots reggae, 76 bpm, one drop drums, offbeat guitar skank, deep round bass, organ bubble",
    "ballad": "piano ballad, 70 bpm, grand piano, strings, soft drums, emotional",
    "lullaby": "gentle lullaby, 66 bpm, soft nylon guitar, music box, very quiet and tender",
}


def resting() -> float:
    """Seconds until the free allowance is back (0 = ready)."""
    try:
        return max(0.0, float(json.loads(STATE.read_text(encoding="utf-8"))["until"]) - time.time())
    except Exception:
        return 0.0


def _rest(seconds: float, why: str):
    log.info("song studio resting %.0f min: %s", seconds / 60, why[:200])
    try:
        STATE.write_text(json.dumps({"until": time.time() + seconds, "why": why[:200]}), encoding="utf-8")
    except OSError:
        pass


def make(sections: list[tuple[str, str]], style: str, delivery: str = "auto", stopped=lambda: False) -> np.ndarray | None:
    """The song as stereo int16 at 48 kHz, or None when it can't be made right now. sections = [("verse"|"hook", line)]."""
    if net.offline() or resting() > 0:
        return None
    words, part = [], ""
    for p, line in sections:
        if p != part:
            words.append(("\n" if words else "") + ("[chorus]" if p == "hook" else "[verse]"))
            part = p
        words.append(line)
    sound = SOUND.get(style, SOUND["pop"])
    if sections:
        sound += ", male rapper, rhythmic rap flow" if delivery == "rap" and "rapper" not in sound else "" if "rapper" in sound and delivery != "sing" else ", " + VOICE
    else:
        sound += ", instrumental, no vocals"
    t0 = time.time()
    try:
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
        from gradio_client import Client
        import miniaudio
        token = (os.getenv("HF_TOKEN") or "").strip() or None
        job = Client(SPACE, token=token, verbose=False, analytics_enabled=False).submit(
            prompt=sound, lyrics="\n".join(words) or "[instrumental]", audio_duration=float(np.clip(13 + 4 * len(sections), 30, 100)),
            api_name="/generate")
        while not job.done():
            if stopped() or time.time() - t0 > 110:
                job.cancel()
                if not stopped():
                    _rest(900, "it took too long")
                return None
            time.sleep(0.2)
        out = str(job.result())
        if not out.startswith("data:audio"):
            raise ValueError(f"no audio in the answer: {out[:120]}")
        import base64
        dec = miniaudio.decode(base64.b64decode(out.split(",", 1)[1]), output_format=miniaudio.SampleFormat.SIGNED16, nchannels=2, sample_rate=SR)
        x = np.frombuffer(dec.samples.tobytes(), np.int16).reshape(-1, 2).astype(np.float32)
        peak = float(np.abs(x).max())
        if len(x) < 8 * SR or peak < 300:
            raise ValueError("the song came back empty")
        log.info("studio song in %.0fs: %s, %.0fs long", time.time() - t0, style, len(x) / SR)
        return (x * (30000 / peak)).astype(np.int16)
    except Exception as e:
        m = re.search(r"quota.*?try again in (?:(\d+) days?,? *)?(\d+):(\d+):(\d+)", str(e), re.I | re.S)
        if m:
            d, h, mi, s = (int(v or 0) for v in m.groups())
            _rest(d * 86400 + h * 3600 + mi * 60 + s + 30, "today's free songs are used up")
        else:
            _rest(900, f"{type(e).__name__}: {e}")
        return None
