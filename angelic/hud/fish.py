"""Fish Audio's own service: a more human online voice, free ("s3-pro-free", within fair use), with the owner's key (FISH_API_KEY in .env).

Only the free model is ever asked for: a misspelt name would be billed as the paid one, so it is fixed here and not in the settings.
The voices were designed by AI from a description or belong to people who licensed them; nobody famous is copied.
"""
from __future__ import annotations

import logging
import os
import threading
import time

import numpy as np

log = logging.getLogger("angelic.speak")
_lock = threading.Lock()
URL, MODEL, SR = "https://api.fish.audio/v1/tts", "s3-pro-free", 24000
# a composed British butler of the machine age; a clear Nigerian assistant; a clear American one. Then a second choice for each.
VOICES = {"british": ("ddd4f7603e9b47ccb4c3cb22ec0e88bd", "264f4b16b61a4d63b00c5959ed55dbb9"),
          "nigerian": ("6d7a45828f6a432c9233cd93bb93e5be", "520a6fdeadbe4c83a5e86f7278659eb1"),
          "american": ("02e950ce577d4f008a2dfb4782789a3a", "2680da81de8348a68e1f4dbaa79272f1")}
_rest = {"until": 0.0, "why": ""}
_gone: set[str] = set()             # voices their makers took down
_line: list = []                    # one open line to the service: a new one for each sentence costs about a second


def _client():
    with _lock:
        if not _line:
            import httpx
            _line.append(httpx.Client(timeout=9, limits=httpx.Limits(keepalive_expiry=120)))
        return _line[0]


def key() -> str:
    return (os.getenv("FISH_API_KEY") or "").strip()


def ready() -> bool:
    return bool(key()) and time.time() >= _rest["until"]


def resting() -> str:
    return _rest["why"] if time.time() < _rest["until"] else ""


def wake():
    """A new key: try again at once."""
    _rest.update(until=0.0, why="")


def _pause(seconds: float, why: str):
    _rest.update(until=time.time() + seconds, why=why)
    log.info("Fish voice resting for %.0f min: %s", seconds / 60, why)


def make(text: str, accent: str, timeout: float = 9) -> tuple[np.ndarray, int] | None:
    """The words spoken, or None: the usual voice speaks instead."""
    import miniaudio
    if not ready() or not text.strip():
        return None
    for voice in [v for v in VOICES.get(accent, VOICES["british"]) if v not in _gone]:
        try:
            for again in (True, False):
                r = _client().post(URL, timeout=timeout, headers={"Authorization": f"Bearer {key()}", "model": MODEL},
                                   json={"text": text, "reference_id": voice, "format": "mp3", "sample_rate": 44100, "latency": "balanced", "normalize": True, "temperature": 0.6})
                if r.status_code != 429 or not again:
                    break
                time.sleep(0.8)                 # two sentences at the same moment: a breath, then once more
        except Exception as e:
            _pause(120, f"no answer ({type(e).__name__})")
            return None
        if r.status_code == 200 and len(r.content) > 500 and "json" not in r.headers.get("content-type", ""):
            dec = miniaudio.decode(r.content, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=SR)
            from .offline_voice import _level           # (some of its voices come out at half the loudness of others)
            return (_level(np.frombuffer(dec.samples.tobytes(), np.int16).astype(np.float64) / 32768) * 32767).astype(np.int16), SR
        if r.status_code in (400, 404):         # this voice is no longer there
            _gone.add(voice)
            continue
        _pause({401: 6 * 3600, 402: 6 * 3600, 403: 6 * 3600, 429: 90}.get(r.status_code, 600),
               {401: "the key was not accepted", 402: "the free allowance is not open for this account", 403: "the key was not accepted", 429: "too many requests at once"}.get(r.status_code, f"it answered {r.status_code}"))
        return None
    return None
