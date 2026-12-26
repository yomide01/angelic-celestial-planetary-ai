"""The voice without internet: Supertonic 3 (sherpa-onnx's small version), a neural voice that runs on this laptop.

It reads letters, so it works out for itself how a word sounds. piper.py (John) and the Windows voice stand behind it.
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

from ..config import DATA

log = logging.getLogger("angelic.speak")
FOLDER = DATA / "models" / "supertonic"
SR = 48000
STEPS = 5                       # more steps = cleaner and slower
VOICES = {"british": 9, "nigerian": 6, "american": 7}       # of its ten people (0 to 4 are women, 5 to 9 men), the one most like the online voice in that accent
WOMEN = {"british": 1, "nigerian": 2, "american": 0}
_LOCK = threading.Lock()
_ENGINE: list = []


def _files() -> dict | None:
    """Where each part of the model is, or None if one is missing."""
    out = {}
    for name, look in (("duration_predictor", "duration_predictor*.onnx"), ("text_encoder", "text_encoder*.onnx"), ("vector_estimator", "vector_estimator*.onnx"),
                       ("vocoder", "vocoder*.onnx"), ("tts_json", "tts.json"), ("unicode_indexer", "unicode_indexer.*"), ("voice_style", "voice*.bin")):
        hit = next(FOLDER.rglob(look), None) if FOLDER.is_dir() else None
        if hit is None:
            return None
        out[name] = str(hit)
    return out


def installed() -> bool:
    return _files() is not None


def load(threads: int = 2):
    """The voice in memory (once)."""
    with _LOCK:
        if not _ENGINE:
            import sherpa_onnx as so
            t = time.time()
            model = so.OfflineTtsModelConfig(supertonic=so.OfflineTtsSupertonicModelConfig(**_files()), num_threads=threads)
            _ENGINE.append(so.OfflineTts(so.OfflineTtsConfig(model=model)))
            log.info("offline voice Supertonic loaded in %.1fs", time.time() - t)
    return _ENGINE[0]


def raw(text: str, sid: int = 9, steps: int = STEPS, pace: float = 1.0) -> tuple[np.ndarray, int]:
    import sherpa_onnx as so
    g = so.GenerationConfig()
    g.sid, g.num_steps, g.speed = sid, steps, float(pace)
    g.extra = {"lang": "en"}
    a = load().generate(text, g)
    x = np.asarray(a.samples, np.float64)
    if len(x) < a.sample_rate // 10:
        raise RuntimeError("the offline voice made no sound")
    return x, a.sample_rate


def make(text: str, accent: str = "american", pace: float = 1.0, stopped=lambda: False) -> tuple[np.ndarray, int]:
    """(sound, 48000), or raises. The accent only chooses who speaks: real British and Nigerian English need the online voice."""
    from . import piper
    if stopped():
        raise RuntimeError("stopped")
    from ..accent import GENDER
    return piper.finish(*raw(text, (VOICES if GENDER == "male" else WOMEN).get(accent, 9), pace=pace)), SR
