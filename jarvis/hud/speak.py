"""Jarvis's voice: a natural Microsoft neural voice (online), or the offline Windows voice as a fallback.

While speaking it reports the loudness of the speech so the face can move with it.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import threading
import time
from typing import Callable

import numpy as np

log = logging.getLogger("jarvis.speak")


def clean_for_speech(text: str, limit: int = 520) -> str:
    """Only the human part is spoken: never code, commands, file paths or links."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"`[^`\n]{18,}`", " ", t)                      # long inline code / commands
    t = re.sub(r"`([^`\n]*)`", r"\1", t)                      # short inline names stay, without ticks
    t = re.sub(r"(?m)^\s*(PS [A-Z]:\\.*|[>$] .*|(Start-Process|Get-|Set-|New-|winget|pip|npm|python|cd) .*)$", " ", t)
    t = re.sub(r"\b[A-Za-z]:\\[^\s,;)]*", "", t)              # C:\... paths
    t = re.sub(r"\s*\(\s*\)", "", t)
    t = re.sub(r"https?://\S+", "the link on screen", t)
    t = re.sub(r"[*_#>`|\[\]{}]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= limit:
        return t
    out = ""
    for sentence in re.split(r"(?<=[.!?])\s+", t):
        if len(out) + len(sentence) > limit:
            break
        out += sentence + " "
    return (out.strip() or t[:limit]) + " The rest is on screen."


def _chunks(text: str) -> list[str]:
    """First sentence alone (so speech starts quickly), then the rest in a couple of bigger pieces."""
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if len(sentences) <= 1:
        return [text]
    out, cur = [sentences[0]], ""
    for s in sentences[1:]:
        if cur and len(cur) + len(s) > 260:
            out.append(cur.strip())
            cur = ""
        cur += s + " "
    if cur.strip():
        out.append(cur.strip())
    return out


def _backing(n: int, sr: int, beat: float, sad: bool) -> np.ndarray:
    """Soft chords (I-V-vi-IV, or a minor progression) plus a gentle kick on each beat."""
    t = np.arange(n) / sr
    root = 220.0
    prog = [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]] if not sad else [[0, 3, 7], [8, 12, 15], [3, 7, 10], [10, 14, 17]]
    bar = beat * 4
    out = np.zeros(n, np.float32)
    for k in range(int(np.ceil(n / sr / bar))):
        a, b = int(k * bar * sr), min(n, int((k + 1) * bar * sr))
        seg = t[a:b] - t[a]
        env = np.minimum(1, seg / 0.25) * np.minimum(1, (bar - seg) / 0.3)
        for s in prog[k % 4]:
            f = root * 2 ** (s / 12)
            out[a:b] += (np.sin(2 * np.pi * f * seg) + 0.3 * np.sin(4 * np.pi * f * seg)) * env * 0.18
    if not sad:
        kick_len = int(sr * 0.12)
        kt = np.arange(kick_len) / sr
        kick = np.sin(2 * np.pi * (60 + 90 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 25)
        for i in range(int(n / sr / beat)):
            a = int(i * beat * sr)
            m = min(kick_len, n - a)
            out[a:a + m] += kick[:m] * 0.9
    return out


def chime(up: bool = True):
    """A short two-note sound for 'listening' (up) or 'done listening' (down)."""
    try:
        import sounddevice as sd
        sr = 24000
        notes = (880, 1318.5) if up else (1318.5, 880)
        parts = []
        for f in notes:
            n = int(sr * 0.075)
            tt = np.arange(n) / sr
            env = np.minimum(1, np.arange(n) / (sr * 0.006)) * np.exp(-tt * 18)
            parts.append(np.sin(2 * np.pi * f * tt) * env)
        sd.play((np.concatenate(parts) * 0.22).astype(np.float32), sr)
    except Exception as e:
        log.debug("chime failed: %s", e)


class Speaker:
    def __init__(self, cfg: dict, on_level: Callable[[float], None]):
        h = cfg.get("hud", {})
        self.voice = h.get("voice", "en-GB-RyanNeural")
        self.rate = str(h.get("voice_rate", "+4%"))
        self.offline_rate = int(cfg.get("voice", {}).get("tts_rate", 185))
        self.on_level = on_level
        self._stop = threading.Event()
        self._engine = None
        self.speaking = False
        self.now_saying = ""
        self.fish = dict(h.get("fish_voice") or {})
        self.fish_used: dict[str, int] = {}     # day -> replies spoken with Fish
        self.fish_off_until = 0.0

    def stop(self):
        self._stop.set()
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        if self._engine is not None:
            try:
                self._engine.stop()
            except Exception:
                pass

    def say(self, text: str):
        """Speak (blocking). Returns early if stop() is called."""
        text = clean_for_speech(text)
        if not text:
            return
        self._stop.clear()
        self.speaking = True
        self.now_saying = text          # so the ears can tell my own words (echo) from yours
        try:
            fish = self._fish(text)
            if fish is not None:
                self._play(*fish)
                return
            # Start speaking after the first sentence is ready, while the rest is still being made.
            chunks = _chunks(text)
            ready: list = [None] * len(chunks)
            events = [threading.Event() for _ in chunks]

            def make():
                for i, c in enumerate(chunks):
                    if self._stop.is_set():
                        break
                    try:
                        ready[i] = self._neural(c)
                    except Exception as e:
                        log.info("neural voice unavailable (%s); using offline voice", e)
                    events[i].set()
                for ev in events:
                    ev.set()

            threading.Thread(target=make, daemon=True).start()
            for i, c in enumerate(chunks):
                events[i].wait(25)
                if self._stop.is_set():
                    break
                if ready[i] is not None:
                    self._play(*ready[i])
                else:
                    self._offline(c)
        finally:
            self.speaking = False
            self.now_saying = ""
            self.on_level(0.0)

    def sing(self, lyrics: str, mood: str = "happy"):
        """Sing: each line on its own note of a simple melody, over a soft backing of chords and a beat."""
        lines = [ln.strip() for ln in re.split(r"[\n/]+", clean_for_speech(lyrics, 2000).replace(". ", ".\n"))
                 if ln.strip()][:24]
        if not lines:
            return
        self._stop.clear()
        self.speaking = True
        try:
            sad = mood.lower() in ("sad", "slow", "calm", "soft", "lullaby", "love")
            melody = [0, 4, 7, 4, 5, 9, 7, 2] if not sad else [0, -3, 2, 0, -5, -3, 0, -7]
            from concurrent.futures import ThreadPoolExecutor

            def voice_line(i_ln):
                i, ln = i_ln
                pitch = f"{melody[i % len(melody)] * 9:+d}Hz"
                return self._neural(ln, rate="-12%" if not sad else "-22%", pitch=pitch)[0]
            try:
                with ThreadPoolExecutor(6) as pool:  # all lines at once: the song starts sooner
                    voices = [p.astype(np.float32) / 32768.0 for p in pool.map(voice_line, enumerate(lines))]
            except Exception as e:
                log.info("singing voice unavailable: %s", e)
                return self.say(lyrics)
            if self._stop.is_set():
                return
            sr = 24000
            beat = 60 / (96 if not sad else 72)
            gap = np.zeros(int(sr * beat * 0.5), np.float32)
            vocal = np.concatenate([np.concatenate([v, gap]) for v in voices])
            backing = _backing(len(vocal), sr, beat, sad)
            mix = vocal * 0.9 + backing * 0.22
            mix /= max(1.0, float(np.abs(mix).max()) / 0.95)
            self._play((mix * 32767).astype(np.int16), sr)
        finally:
            self.speaking = False
            self.on_level(0.0)

    def _fish(self, text: str):
        """Fish Audio S3 Pro through OpenRouter, within its small daily share; None = use the usual voice."""
        import os
        day = time.strftime("%Y-%m-%d")
        cap = int(self.fish.get("fish_daily", 0) or 0)
        key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
        if not (cap and key and str(self.fish.get("model") or "").endswith(":free")) or self.fish_used.get(day, 0) >= cap or len(text) > 400:
            return None       # (long replies: the usual voice starts sooner, sentence by sentence)
        from ..brains import PROVIDER_REST
        base = "https://openrouter.ai/api/v1"
        if time.time() < self.fish_off_until or (PROVIDER_REST.get(base) or (0,))[0] > time.time():
            return None      # OpenRouter's free requests are used up for now: don't waste one finding out
        try:
            import httpx
            import miniaudio
            body = {"model": self.fish["model"], "input": text, "response_format": "mp3"}
            if self.fish.get("voice") and str(self.fish["voice"]).lower() != "default":
                body["voice"] = self.fish["voice"]      # a Fish voice id; none = the model's own voice
            r = httpx.post(base + "/audio/speech", timeout=8, headers={"Authorization": f"Bearer {key}"}, json=body)
            ctype = r.headers.get("content-type", "")
            if r.status_code != 200 or "json" in ctype or len(r.content) < 500:
                body = r.text[:200] if "json" in ctype else ""
                self.fish_off_until = time.time() + (6 * 3600 if r.status_code == 429 else 1800)
                log.info("Fish voice unavailable (%s %s); using the usual voice", r.status_code, body)
                return None
            dec = miniaudio.decode(r.content, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1,
                                   sample_rate=24000)
            self.fish_used[day] = self.fish_used.get(day, 0) + 1
            return np.frombuffer(dec.samples.tobytes(), dtype=np.int16), 24000
        except Exception as e:
            self.fish_off_until = time.time() + 1800
            log.info("Fish voice failed (%s); using the usual voice", e)
            return None

    def _neural(self, text: str, rate: str | None = None, pitch: str = "+0Hz"):
        import edge_tts
        import miniaudio

        async def fetch() -> bytes:
            buf = bytearray()
            comm = edge_tts.Communicate(text, self.voice, rate=rate or self.rate, pitch=pitch)
            async for chunk in comm.stream():
                if chunk.get("type") == "audio":
                    buf += chunk["data"]
            return bytes(buf)

        mp3 = asyncio.run(asyncio.wait_for(fetch(), timeout=20))
        if not mp3:
            raise RuntimeError("no audio returned")
        dec = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=24000)
        return np.frombuffer(dec.samples.tobytes(), dtype=np.int16), 24000

    def _play(self, pcm: np.ndarray, sr: int):
        import sounddevice as sd
        hop = int(sr * 0.05)
        f = pcm.astype(np.float32) / 32768.0
        env = np.array([np.sqrt(np.mean(f[i:i + hop] ** 2)) for i in range(0, len(f), hop)] or [0.0])
        peak = max(float(np.percentile(env, 95)), 1e-4)
        env = np.clip(np.sqrt(env / peak) * 0.95, 0, 1)
        sd.play(pcm, sr)
        t0, dur = time.time(), len(pcm) / sr
        while not self._stop.is_set():
            el = time.time() - t0
            if el > dur + 0.1:
                break
            i = int(el / 0.05)
            self.on_level(float(env[i]) if i < len(env) else 0.0)
            time.sleep(0.04)
        sd.stop()

    def _offline(self, text: str):
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        import pyttsx3
        if self._engine is None:
            self._engine = pyttsx3.init()
            self._engine.setProperty("rate", self.offline_rate)
        done = threading.Event()

        def wobble():  # no loudness data offline: animate gently
            while not done.is_set() and not self._stop.is_set():
                self.on_level(0.35 + random.random() * 0.45)
                time.sleep(0.09)

        threading.Thread(target=wobble, daemon=True).start()
        try:
            self._engine.say(text)
            self._engine.runAndWait()
        finally:
            done.set()
