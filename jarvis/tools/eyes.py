"""Junior's eyes: the laptop camera, with offline face recognition and AI vision.

Faces are found and recognised ON THIS LAPTOP with OpenCV's YuNet (detection) and SFace (recognition)
models: a face becomes a 128-number fingerprint, compared with the faces Junior has learned (stored in
data/faces.npz, never uploaded). For everything else - objects, what you're holding, the room, gestures,
text - the picture (with the recognised names drawn on it) goes to a vision-capable brain.
"""
from __future__ import annotations

import collections
import datetime
import logging
import threading
import time

import numpy as np

from ..config import DATA
from . import TOOLS, tool

log = logging.getLogger("junior.eyes")
MODELS = DATA / "models" / "face"
STORE = DATA / "faces.npz"
MATCH = 0.363         # SFace cosine similarity: same person usually > 0.45, different people < 0.3
_lock = threading.Lock()
_cam_lock = threading.Lock()   # only one camera opening at a time
_engine = None


class FaceEngine:
    def __init__(self):
        import cv2
        self.cv2 = cv2
        self.det = cv2.FaceDetectorYN.create(str(MODELS / "face_detection_yunet_2023mar.onnx"), "", (320, 320),
                                             0.85, 0.3, 50)
        self.rec = cv2.FaceRecognizerSF.create(str(MODELS / "face_recognition_sface_2021dec.onnx"), "")
        self.known: dict[str, list[np.ndarray]] = {}
        if STORE.exists():
            try:
                z = np.load(STORE, allow_pickle=False)
                for name, feat in zip(z["names"], z["feats"]):
                    self.known.setdefault(str(name), []).append(feat.astype(np.float32))
            except Exception as e:
                log.warning("couldn't read faces: %s", e)

    def save(self):
        names, feats = [], []
        for n, fs in self.known.items():
            for f in fs:
                names.append(n)
                feats.append(f)
        if names:
            np.savez(STORE, names=np.array(names), feats=np.stack(feats))
        elif STORE.exists():
            STORE.unlink()

    def faces(self, img) -> list[dict]:
        with _lock:  # the live video and a tool may both look at once
            return self._faces(img)

    def _faces(self, img) -> list[dict]:
        h, w = img.shape[:2]
        self.det.setInputSize((w, h))
        _, found = self.det.detect(img)
        out = []
        for f in (found if found is not None else []):
            aligned = self.rec.alignCrop(img, f)
            feat = self.rec.feature(aligned).flatten().astype(np.float32)
            feat /= np.linalg.norm(feat) or 1
            name, best = "unknown", 0.0
            for n, fs in self.known.items():
                s = max(float(feat @ k) for k in fs)
                if s > best:
                    name, best = (n if s >= MATCH else "unknown"), s
            x, y, bw, bh = (int(v) for v in f[:4])
            out.append({"box": (x, y, bw, bh), "name": name, "score": round(best, 2), "feat": feat,
                        "where": "left" if x + bw / 2 < w / 3 else "right" if x + bw / 2 > 2 * w / 3 else "centre"})
        out.sort(key=lambda d: -d["box"][2] * d["box"][3])  # biggest (closest) first
        return out

    def annotate(self, img, faces):
        cv2 = self.cv2
        img = img.copy()
        for d in faces:
            x, y, bw, bh = d["box"]
            colour = (80, 220, 80) if d["name"] != "unknown" else (60, 160, 255)
            cv2.rectangle(img, (x, y), (x + bw, y + bh), colour, 2)
            cv2.putText(img, d["name"], (x, max(14, y - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 2)
        return img


def engine() -> FaceEngine:
    global _engine
    with _lock:
        if _engine is None:
            _engine = FaceEngine()
        return _engine


class LiveEyes:
    """The camera kept open all the time (live video). Frames are read continuously; a few times a second
    faces are found and recognised offline, so Junior always knows who's at the laptop. Recent frames are
    kept in memory (never saved) so Junior can look at the last few seconds as video."""

    def __init__(self, fps: float = 5.0, should_run=None, on_event=None):
        self.fps = fps
        self.should_run = should_run or (lambda: True)
        self.on_event = on_event or (lambda *a: None)
        self.enabled = True
        self.history: collections.deque = collections.deque(maxlen=int(fps * 12))  # (time, frame)
        self.faces: list[dict] = []
        self.owner_seen = 0.0
        self.owner_since = 0.0
        self.others_seen = 0.0
        self.error = ""
        self.running = False
        self._cond = threading.Condition()

    def start(self):
        threading.Thread(target=self._run, name="eyes", daemon=True).start()

    def latest(self, max_age: float = 1.5):
        with self._cond:
            if self.history and time.time() - self.history[-1][0] <= max_age:
                return self.history[-1][1]
        return None

    def next_frame(self, timeout: float = 3.0):
        """Wait for a fresh frame."""
        with self._cond:
            n = len(self.history) and self.history[-1][0]
            self._cond.wait_for(lambda: self.history and self.history[-1][0] != n, timeout)
            return self.history[-1][1] if self.history else None

    def clip(self, seconds: float = 3.0, frames: int = 4) -> list:
        """`frames` pictures spread over the last `seconds` (waits for them if needed)."""
        t_end = time.time() + seconds
        picks = []
        for i in range(frames):
            target = t_end - seconds + seconds * (i + 1) / frames
            while time.time() < target:
                time.sleep(0.05)
            f = self.next_frame(2.0)
            if f is not None:
                picks.append(f)
        return picks

    def status(self) -> str:
        if not self.enabled:
            return "Eyes closed (camera off)."
        if not self.running:
            return f"Camera not available{': ' + self.error if self.error else ''}."
        now = time.time()
        if now - self.owner_seen < 4:
            mins = int((now - self.owner_since) / 60)
            s = f"The owner is at the laptop (for {mins} min)" if mins else "The owner is at the laptop"
        elif self.owner_seen:
            s = f"The owner was last seen {int((now - self.owner_seen) / 60)} min ago"
        else:
            s = "The owner hasn't been seen yet (or their face isn't learned)"
        if now - self.others_seen < 4:
            s += "; someone else is in view"
        return s + "."

    def _run(self):
        while True:
            try:
                self._loop()
            except Exception:
                log.exception("live eyes stopped; restarting in 10 s")
                self.running = False
                time.sleep(10)

    def _loop(self):
        import cv2
        cam, last_face, retry_at = None, 0.0, 0.0
        while True:
            if not (self.enabled and self.should_run()):
                if cam is not None:
                    cam.release()
                    cam, self.running = None, False
                    log.info("eyes paused")
                time.sleep(1.0)
                continue
            if cam is None:
                if time.time() < retry_at:
                    time.sleep(1.0)
                    continue
                with _cam_lock:
                    cam = cv2.VideoCapture(0, cv2.CAP_DSHOW)
                if not cam.isOpened():
                    self.error = "another app may be using it, or camera access is off in Windows Settings"
                    cam.release()
                    cam, retry_at = None, time.time() + 30
                    continue
                self.running, self.error = True, ""
                log.info("eyes open (live camera)")
            ok, frame = cam.read()
            if not ok:
                cam.release()
                cam, self.running, retry_at = None, False, time.time() + 10
                continue
            now = time.time()
            with self._cond:
                self.history.append((now, frame))
                self._cond.notify_all()
            if now - last_face >= 0.5:
                last_face = now
                try:
                    self._see_faces(frame, now)
                except Exception:
                    log.exception("face check failed")
            time.sleep(max(0.0, 1.0 / self.fps - (time.time() - now)))

    def _see_faces(self, frame, now):
        faces = engine().faces(frame)
        self.faces = faces
        owner = any(d["name"] == "owner" for d in faces)
        if owner:
            if now - self.owner_seen > 300 and self.owner_seen:
                self.on_event("owner_back", now - self.owner_seen)
            if now - self.owner_seen > 60:
                self.owner_since = now
            self.owner_seen = now
        if any(d["name"] != "owner" for d in faces):
            self.others_seen = now


live: LiveEyes | None = None


def grab(frames: int = 1, gap: float = 0.0) -> list:
    """Frames from the camera: from the live video when it's on, else by opening the camera briefly.
    Never opens the camera while the live video owns it (two openings at once can crash the camera driver)."""
    if live is not None and live.enabled:
        end = time.time() + 6
        while not live.running and time.time() < end:
            time.sleep(0.2)
        if not live.running:
            raise RuntimeError(f"the camera isn't available ({live.error or 'still starting'})")
        out = []
        for i in range(frames):
            f = live.next_frame(3.0)
            if f is not None:
                out.append(f)
            if gap and i < frames - 1:
                time.sleep(gap)
        if out:
            return out
    import cv2
    _cam_lock.acquire()
    cam = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    if not cam.isOpened():
        _cam_lock.release()
        raise RuntimeError("the camera isn't available (another app may be using it, or camera access is off in "
                           "Windows Settings > Privacy > Camera)")
    out = []
    try:
        for _ in range(8):  # let exposure settle
            cam.read()
            time.sleep(0.04)
        for _ in range(frames):
            ok, f = cam.read()
            if ok:
                out.append(f)
            time.sleep(gap)
    finally:
        cam.release()
        _cam_lock.release()
    if not out:
        raise RuntimeError("the camera returned no picture")
    return out


def owner_name(ctx) -> str:
    return ctx.cfg.get("assistant", {}).get("user_name") or "owner"


def describe_faces(faces) -> str:
    if not faces:
        return "No faces in view."
    parts = []
    for d in faces:
        who = "the owner" if d["name"] == "owner" else d["name"]
        parts.append(f"{who} ({d['where']}, match {d['score']})" if d["name"] != "unknown"
                     else f"an unknown person ({d['where']})")
    return f"{len(faces)} face(s): " + "; ".join(parts)


def check_owner(ctx) -> bool | None:
    """Quick offline look for the owner's face (used to greet them). None if no face has been learned."""
    eng = engine()
    if "owner" not in eng.known:
        return None
    if live is not None and live.running:
        time.sleep(1.0)
        seen = time.time() - live.owner_seen < 3
        if seen:
            ctx.extra["owner_present"] = datetime.datetime.now().strftime("%H:%M")
        return seen
    faces = eng.faces(grab(2, 0.15)[-1])
    seen = any(d["name"] == "owner" for d in faces)
    if seen:
        ctx.extra["owner_present"] = datetime.datetime.now().strftime("%H:%M")
    return seen


@tool("eyes",
      "Junior's eyes: the laptop camera. It is OFF until you call this tool: use it whenever the user asks what "
      "you see, what they're doing/holding/wearing, 'look at this', 'what's this', who's here; the camera turns "
      "on for the look and off right after. Actions: look (answer `question` about what the camera sees "
      "right now - people, objects, what the user holds, the room, text; faces recognised offline first); watch "
      "(live video: look at the next `seconds` of video, for movement, gestures, what someone is doing); who "
      "(offline: who is at the laptop, and since when); learn_face (name defaults to the owner); forget_face; "
      "faces (list learned faces); close (turn the camera off); open (turn it back on).",
      {"action": {"type": "string", "enum": ["look", "watch", "who", "learn_face", "forget_face", "faces",
                                             "close", "open"]},
       "question": {"type": "string"}, "name": {"type": "string", "description": "for learn/forget; default owner"},
       "seconds": {"type": "number", "description": "for watch: 2-10, default 4"}},
      ["action"])
def eyes(ctx, action: str, question: str = "", name: str = "", seconds: float = 4):
    import cv2
    eng = engine()
    label = (name or "owner").strip().lower()
    if label in ("me", "my face", "myself", "master", owner_name(ctx).lower()):
        label = "owner"
    if action in ("close", "open"):
        if live is None:
            return ("My camera is off and only switches on for a moment when you ask me to look (that saves "
                    "battery and keeps your privacy). Just ask 'what do you see?' any time.")
        live.enabled = action == "open"
        return "Eyes open: I'm watching through the camera." if live.enabled else "Eyes closed: the camera is off."
    if action == "watch":
        n = 4 if seconds <= 6 else 6
        seconds = max(2.0, min(float(seconds or 4), 10.0))
        frames = live.clip(seconds, n) if live is not None and live.running else grab(n, seconds / n)
        if not frames:
            return "I couldn't get any video from the camera."
        tiles = []
        for i, f in enumerate(frames):
            t = cv2.resize(eng.annotate(f, eng.faces(f)), (480, 360))
            cv2.putText(t, f"{i + 1}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
            tiles.append(t)
        while len(tiles) % 2:
            tiles.append(np.zeros_like(tiles[0]))
        grid = np.vstack([np.hstack(tiles[i:i + 2]) for i in range(0, len(tiles), 2)])
        ok, buf = cv2.imencode(".jpg", grid, [cv2.IMWRITE_JPEG_QUALITY, 80])
        prompt = (f"These {len(frames)} numbered frames come from the laptop's live webcam over the last "
                  f"{seconds:.0f} seconds, in order (1 first; read left to right, top to bottom). Faces are boxed "
                  f"('owner' = {owner_name(ctx)}). {question or 'What is happening? Describe movement and actions.'} "
                  f"Be specific and concise.")
        answer, _ = ctx.router.vision(prompt, buf.tobytes())
        return answer
    if action == "who" and live is not None and live.running:
        return describe_faces(live.faces) + " " + live.status()
    if action == "faces":
        if not eng.known:
            return "I haven't learned any faces yet. Say 'learn my face'."
        return "Faces I know: " + ", ".join(f"{n} ({len(v)} views)" for n, v in eng.known.items())
    if action == "forget_face":
        if eng.known.pop(label, None) is None:
            return f"I don't know a face called {label}."
        eng.save()
        return f"Forgot {label}'s face."
    if action == "learn_face":
        hud = ctx.extra.get("hud")
        if hud is not None:
            hud.speaker.say("Look at the camera and turn your head slightly while I learn your face.")
        feats = []
        for img in grab(12, 0.25):
            fs = eng.faces(img)
            if len(fs) == 1:
                feats.append(fs[0]["feat"])
            elif len(fs) > 1:
                return "I see more than one face. Make sure only the person to learn is in view, then try again."
        if len(feats) < 4:
            return "I couldn't see a face clearly. Sit facing the camera in good light and try again."
        eng.known[label] = (eng.known.get(label, []) + feats)[-40:]
        eng.save()
        who = "your face as my owner" if label == "owner" else f"{label}'s face"
        return f"Learned {who} from {len(feats)} views. I'll recognise it from now on (offline, on this laptop)."
    img = grab(1)[0]
    faces = eng.faces(img)
    if any(d["name"] == "owner" for d in faces):
        ctx.extra["owner_present"] = datetime.datetime.now().strftime("%H:%M")
    summary = describe_faces(faces)
    if action == "who":
        return summary + ("" if eng.known else " (I haven't learned anyone's face yet: say 'learn my face'.)")
    ok, buf = cv2.imencode(".jpg", eng.annotate(img, faces), [cv2.IMWRITE_JPEG_QUALITY, 85])
    (DATA / "captures").mkdir(parents=True, exist_ok=True)
    (DATA / "captures" / "camera_latest.jpg").write_bytes(buf.tobytes())
    owner = owner_name(ctx)
    prompt = (f"This photo was just taken with the laptop webcam (Junior's eyes). Offline face recognition result: "
              f"{summary} Faces are boxed and labelled ('owner' = {owner}, the laptop's owner). "
              f"{question or 'Describe who and what you see: people, objects, setting.'} Be specific and concise.")
    answer, _ = ctx.router.vision(prompt, buf.tobytes())
    return f"[{summary}]\n{answer}"


# the old plain camera tool is replaced by `eyes`
TOOLS.pop("look_through_camera", None)
