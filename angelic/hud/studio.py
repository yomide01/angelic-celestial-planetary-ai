"""Whole songs from free music models: real instruments, a real-sounding singer.

HeartMuLa (open source) sings best: on 24 Dec 2026 a two-minute Afrobeats song came back in three minutes, with "Babatunde" sung clearly. So it
gets the songs that may take a while (`LONG`): Angelic says he is recording and plays it when it is there.
ACE-Step (open: MIT / Apache licence) is quicker. Both run on Hugging Face's free shared computers. Nothing is paid and no account is used, unless the
user put a free Hugging Face token in .env (HF_TOKEN). Without one a day's allowance is 2 minutes of their computer
(huggingface.co/docs/hub/spaces-zerogpu); a song really uses a few seconds of it, but a page only starts when the time it sets aside
is still there. The best-sounding page sets aside all 2 minutes, so it can only be the first song of the day; ACE-Step's own page sets
aside one, so more could follow (on 23 Dec 2026 it answered with an error of its own: it is then left alone for half a day). Only the lyrics and a description of the style are sent. When both are used up, busy or offline, `make`
returns None and Angelic performs by itself (see singer.py).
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

log = logging.getLogger("angelic.studio")
SLOW = "HeartMuLa/heartmula"
SECOND = "mrfakename/HeartMuLa"        # the same singer on somebody else's page: 34 s of song in 38 s, with the time it reserves
PAGES = {SLOW: "/generate", SECOND: "/generate_music", "victor/ace-step-jam": "/generate", "ACE-Music/ACE-Step": "/__call__"}       # tried in this order
PATIENCE = 75          # seconds for the whole try: after that Angelic's own song, made meanwhile, is played
LONG = 330             # ...and for a song he records while you do something else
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
    "highlife": "Ghanaian and Nigerian highlife, 116 bpm, two interlocking clean electric guitars, horns, congas, walking bass, joyful",
    "gospel": "gospel, 78 bpm, hammond organ, piano, live drums, choir harmonies, uplifting",
    "reggae": "roots reggae, 76 bpm, one drop drums, offbeat guitar skank, deep round bass, organ bubble",
    "ballad": "piano ballad, 70 bpm, grand piano, strings, soft drums, emotional",
    "lullaby": "gentle lullaby, 66 bpm, soft nylon guitar, music box, very quiet and tender",
}


def _state() -> dict:
    """{page: when it can be asked again}"""
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        if "until" in d:                                    # how it was kept when there was one page
            d = {"victor/ace-step-jam": d["until"]}
        return {k: float(v) for k, v in d.items() if k in PAGES or k in ("ace-music", "ace-site")}
    except Exception:
        return {}


def resting(page: str = "") -> float:
    """Seconds until this page (or any) can be asked again (0 = ready)."""
    st = _state()
    return max(0.0, min(st.get(p, 0) for p in ([page] if page else PAGES)) - time.time())


def _rest(page: str, seconds: float, why: str):
    log.info("song studio %s resting %.0f min: %s", page, seconds / 60, why[:200])
    try:
        STATE.write_text(json.dumps({**_state(), page: time.time() + seconds}), encoding="utf-8")
    except OSError:
        pass


def ready(slow: bool = False) -> bool:
    """Can a song be made now? slow: by the best singer, which takes minutes."""
    return not net.offline() and min(resting(p) for p in PAGES if (p in (SLOW, SECOND)) == slow) <= 0


def make(sections: list[tuple[str, str]], style: str, delivery: str = "auto", stopped=lambda: False,
         patience: float = PATIENCE, manner: str = "") -> np.ndarray | None:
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
    lyrics, secs, end = "\n".join(words) or "[instrumental]", float(np.clip(13 + 4 * len(sections), 30, 100)), time.time() + patience
    if manner:
        sound += ", " + manner
    for page in PAGES:
        left = end - time.time()
        if resting(page) > 0 or stopped() or page in (SLOW, SECOND) and left < 150:
            continue
        if left < 20:
            break
        out = _ask(page, sound, lyrics, secs, left, stopped)
        if out is not None:
            return out
    return None


def _ask(page: str, sound: str, lyrics: str, secs: float, patience: float, stopped) -> np.ndarray | None:
    t0, job, box = time.time(), None, {}
    try:
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
        import threading

        def go():                                          # connecting can hang too, so all of it is watched from outside
            try:
                from gradio_client import Client
                c = Client(page, token=(os.getenv("HF_TOKEN") or "").strip() or False, verbose=False, analytics_enabled=False)
                if page == SLOW:
                    box["job"] = c.submit(style=sound.replace("baritone, close and natural", "Nigerian singer, clear words"), lyrics=lyrics.replace("[verse]", "[Verse]").replace("[chorus]", "[Chorus]"), api_name=PAGES[page])
                    box["out"] = box["job"].result()
                    return
                if page == SECOND:                         # (its "tags" are short words with commas between them)
                    tags = ",".join(w.strip().lower() for w in sound.split(",") if len(w.split()) <= 3)
                    box["job"] = c.submit(lyrics=lyrics.replace("[verse]", "[Verse]").replace("[chorus]", "[Chorus]"), tags="male vocal," + tags, max_duration_seconds=min(secs + 15, 90), api_name=PAGES[page])
                    box["out"] = box["job"].result()
                    return
                more = {"infer_step": 60.0} if page == "ACE-Music/ACE-Step" else {}
                box["job"] = c.submit(prompt=sound, lyrics=lyrics, audio_duration=secs, api_name=PAGES[page], **more)
                box["out"] = box["job"].result()
            except BaseException as e:
                box["error"] = e
        threading.Thread(target=go, name="song-studio", daemon=True).start()
        while "out" not in box and "error" not in box:
            if stopped() or time.time() - t0 > patience:
                job = box.get("job")
                if job is not None:
                    job.cancel()
                if not stopped():
                    _rest(page, 900, "it took too long")
                return None
            time.sleep(0.2)
        if "error" in box:
            raise box["error"]
        x = _sound(box["out"])
        peak = float(np.abs(x).max()) if len(x) else 0.0
        if len(x) < 8 * SR or peak < 300:
            raise ValueError("the song came back empty")
        log.info("studio song in %.0fs from %s, %.0fs long", time.time() - t0, page, len(x) / SR)
        return (x * (30000 / peak)).astype(np.int16)
    except Exception as e:
        m = re.search(r"quota.*?try again in (?:(\d+) days?,? *)?(\d+):(\d+):(\d+)", str(e), re.I | re.S)
        if m:
            d, h, mi, s = (int(v or 0) for v in m.groups())
            _rest(page, d * 86400 + h * 3600 + mi * 60 + s + 30, "today's free songs are used up")
        elif re.search(r"today'?s \d+ (?:demo |free )?songs", str(e), re.I):
            _rest(page, 86400 - time.time() % 86400 + 300, "today's free songs are used up")       # (its day ends at midnight UTC, as far as known)
        else:
            broken = "AppError" in type(e).__name__          # the page itself is at fault: no use asking again soon
            _rest(page, 12 * 3600 if broken else 900, f"{type(e).__name__}: {e}")
        return None


def _sound(out) -> np.ndarray:
    """What a page sent back (an address with the sound inside it, or a file fetched to this laptop) as stereo numbers."""
    import base64
    import miniaudio
    told = str(out[1])[:300] if isinstance(out, (tuple, list)) and len(out) > 1 and out[0] is None else ""
    out = out[0] if isinstance(out, (tuple, list)) else out
    if told:
        raise ValueError(told)                              # the page's own words: "You have made today's 2 demo songs"
    out = str(out.get("path") or out.get("url") or "") if isinstance(out, dict) else str(out)
    if out.startswith("data:audio"):
        raw = base64.b64decode(out.split(",", 1)[1])
    elif os.path.isfile(out):
        with open(out, "rb") as f:
            raw = f.read()
        try:
            os.remove(out)                                  # the song is kept in data/songs, not twice
        except OSError:
            pass
    else:
        raise ValueError(f"no audio in the answer: {out[:120]}")
    dec = miniaudio.decode(raw, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=2, sample_rate=SR)
    return np.frombuffer(dec.samples.tobytes(), np.int16).reshape(-1, 2).astype(np.float32)
