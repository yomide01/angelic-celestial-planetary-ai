"""Voice activity detection: is this bit of microphone audio someone speaking?

Silero VAD (v6), the small neural model that ships inside faster-whisper (already installed, nothing to
download), run frame by frame on the live microphone. It tells speech apart from fans, typing, music and room
noise far better than loudness alone, which is what the ears used before. If it can't load, loudness is used.
"""
from __future__ import annotations

import logging
import os

import numpy as np

log = logging.getLogger("angelic.vad")
CHUNK = 512        # Silero works on 32 ms windows at 16 kHz
CONTEXT = 64


class StreamVAD:
    def __init__(self):
        import onnxruntime
        import faster_whisper.vad as fwv
        path = os.path.join(os.path.dirname(fwv.__file__), "assets", "silero_vad_v6.onnx")
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self.session = onnxruntime.InferenceSession(path, providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self):
        self.h = np.zeros((1, 1, 128), np.float32)
        self.c = np.zeros((1, 1, 128), np.float32)
        self.ctx = np.zeros(CONTEXT, np.float32)
        self.buf = np.zeros(0, np.float32)
        self.last = 0.0

    def feed(self, frame: np.ndarray) -> float:
        """Speech probability (0..1) for this frame of 16 kHz int16 audio (the highest of its 32 ms windows)."""
        x = frame.astype(np.float32) / 32768.0
        self.buf = np.concatenate([self.buf, x])
        best = None
        while len(self.buf) >= CHUNK:
            chunk, self.buf = self.buf[:CHUNK], self.buf[CHUNK:]
            inp = np.concatenate([self.ctx, chunk])[None, :]
            prob, self.h, self.c = self.session.run(None, {"input": inp, "h": self.h, "c": self.c})
            self.ctx = chunk[-CONTEXT:]
            p = float(np.asarray(prob).reshape(-1)[0])
            best = p if best is None else max(best, p)
        if best is not None:
            self.last = best
        return self.last


def load() -> StreamVAD | None:
    try:
        v = StreamVAD()
        v.feed(np.zeros(1280, np.int16))
        log.info("Silero voice detection ready")
        return v
    except Exception as e:  # pragma: no cover - depends on the install
        log.warning("Silero VAD unavailable (%s): using loudness to spot speech", e)
        return None
