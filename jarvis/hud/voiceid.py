"""Junior knows your voice: offline speaker recognition (a "voiceprint"), on this laptop only.

A small neural network (WeSpeaker ResNet34, run with sherpa-onnx) turns a few seconds of speech into a
256-number fingerprint of the voice. Your voiceprint is the average of fingerprints from things you've said
to Junior; a new phrase is "you" when its fingerprint is close enough to it. Nothing is sent anywhere.

It learns by itself: every request you make by name adds to your voiceprint (once it's confident it's you),
so it gets better the more you use it. Say "Junior, learn my voice" for a quick explicit enrolment.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np

log = logging.getLogger("junior.voiceid")
SR = 16000
# The model file: github.com/k2-fsa/sherpa-onnx, release "speaker-recongition-models",
# wespeaker_en_voxceleb_resnet34_LM.onnx


class VoiceID:
    def __init__(self, model_path: Path, store: Path, threshold: float = 0.5, keep: int = 40):
        import sherpa_onnx
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model_path), num_threads=1, provider="cpu")
        self.ex = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        self.store = store
        self.threshold = threshold
        self.keep = keep
        self._lock = threading.Lock()
        self.prints: list[np.ndarray] = []
        if store.exists():
            try:
                self.prints = list(np.load(store)["prints"])
            except Exception as e:
                log.warning("couldn't read voiceprint: %s", e)

    @property
    def enrolled(self) -> bool:
        return len(self.prints) >= 3

    def embed(self, audio: np.ndarray) -> np.ndarray | None:
        """audio: int16 or float32 mono at 16 kHz. Needs about a second of speech."""
        x = audio.astype(np.float32)
        if audio.dtype == np.int16:
            x /= 32768.0
        if len(x) < SR * 0.8:
            return None
        with self._lock:
            s = self.ex.create_stream()
            s.accept_waveform(sample_rate=SR, waveform=x)
            s.input_finished()
            if not self.ex.is_ready(s):
                return None
            e = np.asarray(self.ex.compute(s), dtype=np.float32)
        n = float(np.linalg.norm(e))
        return e / n if n else None

    def score(self, emb: np.ndarray | None) -> float | None:
        """Similarity to your voiceprint: about 0.6-0.9 for you, below ~0.4 for other people."""
        if emb is None or not self.prints:
            return None
        with self._lock:
            P = np.stack(self.prints)
        centroid = P.mean(axis=0)
        centroid /= np.linalg.norm(centroid) or 1
        sims = P @ emb
        best = float(np.sort(sims)[-3:].mean())  # robust to a mic/room change: closest few samples
        return max(float(centroid @ emb), best)

    def is_owner(self, audio: np.ndarray) -> tuple[bool | None, float | None, np.ndarray | None]:
        """(True/False, score, fingerprint); None when there's no voiceprint yet."""
        emb = self.embed(audio)
        sc = self.score(emb)
        if sc is None or not self.enrolled:
            return None, sc, emb
        return sc >= self.threshold, sc, emb

    def learn(self, emb: np.ndarray | None):
        if emb is None:
            return
        with self._lock:
            self.prints.append(emb.astype(np.float32))
            self.prints = self.prints[-self.keep:]
            self.store.parent.mkdir(parents=True, exist_ok=True)
            np.savez(self.store, prints=np.stack(self.prints))
        log.info("voiceprint updated (%d samples)", len(self.prints))

    def forget(self):
        with self._lock:
            self.prints = []
            try:
                self.store.unlink()
            except FileNotFoundError:
                pass
