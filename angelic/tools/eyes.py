"""Angelic's eyes: the laptop camera, with offline face recognition and AI vision.

Faces are found and recognised ON THIS LAPTOP with OpenCV's YuNet (detection) and SFace (recognition)
models: a face becomes a 128-number fingerprint, compared with the faces Angelic has learned (stored in
data/faces.npz, never uploaded). For everything else - objects, what you're holding, the room, gestures,
text, movement - real video from the camera goes to a brain that can watch video (or, when none is free, a few
frames of it to one that sees pictures). A long watch is one continuous recording: no gaps between the clips. Video is
kept in memory only, never saved.
"""
from __future__ import annotations

import collections
import datetime
import logging
import threading
import time

import numpy as np

from ..config import DATA
from ..core import atrest
from . import request_of, tool

log = logging.getLogger("angelic.eyes")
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
                z = atrest.load_npz(STORE)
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
            atrest.save_npz(STORE, names=np.array(names), feats=np.stack(feats))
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


def open_camera():
    """The webcam at the best picture it has (up to 1280x720), or None. Call with _cam_lock held."""
    import cv2
    from ..config import load_config, settings
    if (settings().get("allowed") or {}).get("camera") is False:
        log.info("the camera is not allowed (setup)")
        return None
    try:
        which = int((load_config().get("hud") or {}).get("camera", 0) or 0)       # which camera, when there are several: 0 = the first
    except Exception:
        which = 0
    try:
        cam = cv2.VideoCapture(which, cv2.CAP_DSHOW)
    except Exception as e:
        log.warning("camera open failed: %s", e)
        return None
    if not cam.isOpened():
        cam.release()
        return None
    for prop, val in ((cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG")),
                      (cv2.CAP_PROP_FRAME_WIDTH, 1280),
                      (cv2.CAP_PROP_FRAME_HEIGHT, 720)):
        try:
            cam.set(prop, val)
        except Exception as e:
            log.debug("camera property %s rejected: %s", prop, e)
    return cam


def _jpg(img, quality: int = 85) -> bytes:
    import cv2
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()


def _img(jpg: bytes):
    import cv2
    return cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)


def _fit(img, width: int):
    import cv2
    h, w = img.shape[:2]
    if w > width:
        img = cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    return img[:img.shape[0] // 2 * 2, :img.shape[1] // 2 * 2]        # video needs even sizes


def make_mp4(frames: list, width: int = 960) -> bytes:
    """A real video, at the speed it happened, from [(time, frame or jpeg)]."""
    import io
    from fractions import Fraction

    import av
    buf, t0, last = io.BytesIO(), frames[0][0], -1
    with av.open(buf, "w", format="mp4") as box:
        st = box.add_stream("libx264", rate=30, options={"preset": "ultrafast", "crf": "27"})
        ctx = st.codec_context
        ctx.pix_fmt, ctx.time_base, ctx.thread_count = "yuv420p", Fraction(1, 1000), 1      # one core: the laptop stays quick
        for t, f in frames:
            img = _fit(_img(f) if isinstance(f, bytes) else f, width)
            if last < 0:
                ctx.width, ctx.height = img.shape[1], img.shape[0]
            vf = av.VideoFrame.from_ndarray(np.ascontiguousarray(img), format="bgr24")
            last = max(last + 1, int((t - t0) * 1000))
            vf.pts, vf.time_base = last, Fraction(1, 1000)
            for p in st.encode(vf):
                box.mux(p)
        for p in st.encode():
            box.mux(p)
    return buf.getvalue()


class LiveEyes:
    """The camera kept open during a watch or while on guard (live video). Frames are read continuously; twice a second
    faces are found and recognised offline. Recent frames are
    kept in memory (never saved) so Angelic can look at the last few seconds as video."""

    def __init__(self, fps: float = 4.0):
        self.fps = fps
        self.should_run = lambda: True
        self.enabled = True
        self.history: collections.deque = collections.deque(maxlen=int(fps * 12))  # (time, jpeg): raw frames would take 160 MB
        self.latest = None        # the newest frame, as it came
        self.faces: list[dict] = []
        self.owner_seen = 0.0
        self.owner_since = 0.0
        self.others_seen = 0.0
        self.error = ""
        self.running = False
        self._cond = threading.Condition()

    def start(self):
        threading.Thread(target=self._run, name="eyes", daemon=True).start()

    def next_frame(self, timeout: float = 3.0):
        """Wait for a fresh frame."""
        with self._cond:
            n = len(self.history) and self.history[-1][0]
            self._cond.wait_for(lambda: self.history and self.history[-1][0] != n, timeout)
            return self.latest if self.history else None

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

    def _on(self, running: bool):
        """The camera is open or closed, and the sign on the screen says so."""
        self.running = running
        try:
            from ..env import computer as pc
            pc.live_sign("\u25cf CAMERA ON \u00b7 say \u201cstop guarding\u201d or \u201cstop watching\u201d" if running else "", "camera")
        except Exception:
            log.exception("the camera sign")

    def _run(self):
        while True:
            try:
                self._loop()
            except Exception:
                log.exception("live eyes stopped; restarting in 10 s")
                self._on(False)
                time.sleep(10)

    def _loop(self):
        import cv2
        cam, last_face, retry_at = None, 0.0, 0.0
        try:
            while True:
                if not (self.enabled and self.should_run()):
                    if cam is not None:
                        cam.release()
                        cam = None
                        self._on(False)
                        log.info("eyes paused")
                    time.sleep(1.0)
                    continue
                if cam is None:
                    if time.time() < retry_at:
                        time.sleep(1.0)
                        continue
                    with _cam_lock:
                        cam = open_camera()
                    if cam is None:
                        self.error = "another app may be using it, or camera access is off in Windows Settings"
                        cam, retry_at = None, time.time() + 30
                        continue
                    self.error = ""
                    self._on(True)
                    log.info("eyes open (live camera, %dx%d)", cam.get(cv2.CAP_PROP_FRAME_WIDTH), cam.get(cv2.CAP_PROP_FRAME_HEIGHT))
                ok, frame = cam.read()
                if not ok:
                    cam.release()
                    cam, retry_at = None, time.time() + 10
                    self._on(False)
                    continue
                now = time.time()
                with self._cond:
                    self.latest = frame
                    self.history.append((now, _jpg(frame, 80)))
                    self._cond.notify_all()
                if now - last_face >= 0.5:
                    last_face = now
                    try:
                        self._see_faces(_fit(frame, 640), now)
                    except Exception:
                        log.exception("face check failed")
                time.sleep(max(0.0, 1.0 / self.fps - (time.time() - now)))
        finally:
            if cam is not None:
                try:
                    cam.release()
                except Exception:
                    pass
            self._on(False)

    def _see_faces(self, frame, now):
        faces = engine().faces(frame)
        self.faces = faces
        owner = any(d["name"] == "owner" for d in faces)
        if owner:
            if now - self.owner_seen > 60:
                self.owner_since = now
            self.owner_seen = now
            saw_owner(now)
        if any(d["name"] != "owner" for d in faces):
            self.others_seen = now


live: LiveEyes | None = None
on_owner = None              # called with the seconds since last time whenever a look that was happening anyway recognised the owner
_owner_at = 0.0


def saw_owner(now: float | None = None, again: float = 60.0):
    """A look recognised the owner's face. Told once a minute at most; the camera is never opened for this."""
    global _owner_at
    now = now or time.time()
    gap, before = now - _owner_at, _owner_at
    if gap < again:
        return
    _owner_at = now
    if on_owner is not None:
        try:
            on_owner(gap if before else 0.0)
        except Exception:
            log.exception("couldn't tell him you were seen")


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
    end = time.time() + 3
    while live is not None and live.running and time.time() < end:
        time.sleep(0.1)              # a watch that just ended is still closing the camera
    with _cam_lock:
        cam = open_camera()
        if cam is None:
            raise RuntimeError("the camera isn't available (it was not allowed at the setup: the menu next to the clock has \"Set me up again\"; or another app is using it, or camera access is off in "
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
    if not out:
        raise RuntimeError("the camera returned no picture")
    return out


def record(seconds: float, fps: float = 8.0) -> list:
    """[(time, frame)]: the next `seconds` of live video."""
    out: list = []
    if live is not None and live.enabled:
        grab(1)                      # waits for the camera, or explains why it isn't there
        end, seen = time.time() + seconds, 0.0
        while time.time() < end or not out:
            f = live.next_frame(3.0)
            if f is None or live.history[-1][0] == seen:
                break
            seen = live.history[-1][0]
            out.append((seen, f))
        return out
    end = time.time() + 3
    while live is not None and live.running and time.time() < end:
        time.sleep(0.1)
    with _cam_lock:
        cam = open_camera()
        if cam is None:
            raise RuntimeError("the camera isn't available (it was not allowed at the setup: the menu next to the clock has \"Set me up again\"; or another app is using it, or camera access is off in "
                               "Windows Settings > Privacy > Camera)")
        try:
            for _ in range(10):      # let the exposure settle
                cam.read()
            end, due = time.time() + seconds, 0.0
            while time.time() < end:
                ok, f = cam.read()
                now = time.time()
                if ok and now >= due:
                    out.append((now, f))
                    due = now + 1 / fps
        finally:
            cam.release()
    if not out:
        raise RuntimeError("the camera returned no picture")
    return out


def grid(frames: list, n: int = 6) -> bytes:
    """A few numbered frames in one picture, for models that can't take video."""
    import cv2
    picks = [frames[int(i * (len(frames) - 1) / max(1, n - 1))][1] for i in range(min(n, len(frames)))]
    tiles = []
    for i, f in enumerate(picks):
        t = cv2.resize(_img(f) if isinstance(f, bytes) else f, (480, 360))
        cv2.putText(t, f"{i + 1}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        tiles.append(t)
    while len(tiles) % 2:
        tiles.append(np.zeros_like(tiles[0]))
    return _jpg(np.vstack([np.hstack(tiles[i:i + 2]) for i in range(0, len(tiles), 2)]), 80)


def ask_video(ctx, prompt: str, frames: list, still: bytes | None = None, role: str = "vision") -> str:
    """What a model says about this stretch of video; with a few of its frames if no model that takes video is free."""
    from ..brains import AllBrainsBusy
    span = max(0.5, frames[-1][0] - frames[0][0])
    try:
        text, brain = ctx.router.video(prompt, make_mp4(frames), still, fps=min(5.0, max(0.5, len(frames) / span)), role=role)
        log.info("watched %.1fs of video (%d frames) with %s", span, len(frames), brain.model)
        return text
    except AllBrainsBusy as e:
        log.info("no video model free (%s); showing frames instead", str(e)[:160])
    if still and span < 5:
        return ctx.router.vision(prompt, still)[0]
    return ctx.router.vision("(You get numbered frames taken from the video, in order: 1 is the earliest.) " + prompt, grid(frames))[0]


_watch: dict = {}            # the long watch that's going on: {"stop": Event}
_watch_lock = threading.Lock()


def stop_watch() -> bool:
    """End the long watch, if there is one; it still gives its report."""
    with _watch_lock:
        ev = _watch.get("stop")
    if not ev:
        return False
    ev.set()
    return True


def _span(s: float) -> str:
    m, s = divmod(int(round(s)), 60)
    return " ".join(x for x in (f"{m} minute{'s' * (m != 1)}" if m else "", f"{s} second{'s' * (s != 1)}" if s else "") if x) or "0 seconds"


def long_watch(ctx, seconds: float, question: str = "") -> str:
    """Keep the camera open for minutes and really watch: who is there is followed all the time, offline; what is going on
    is looked at by an AI model every so often (at most 12 times, to spare the free allowance). Reports at the end."""
    global live
    with _watch_lock:
        if _watch:
            return "Error: I'm already on a watch. Use stop_watch first to start another."
        stop = threading.Event()
        _watch["stop"] = stop
    seconds = min(seconds, 7200.0)
    hud = ctx.extra.get("hud")
    if live is None:
        live = LiveEyes()
        live.start()
    live.should_run = lambda: not getattr(hud, "locked", False)
    live.enabled = True
    end = time.time() + 10
    while not live.running and time.time() < end:
        time.sleep(0.2)
    if not live.running:
        live.enabled = False
        with _watch_lock:
            _watch.clear()
        return f"Error: the camera isn't available ({live.error or 'it did not start'})."
    ctx.extra["eyes_live"] = live
    threading.Thread(target=_keep_watch, args=(ctx, hud, seconds, question, stop), name="long-watch",
                     daemon=True).start()
    return (f"The watch has started and goes on in the background for {_span(seconds)} (camera light on). The report comes by "
            "itself at the end. Tell the user it has begun, that they can say \"stop watching\" any time, and nothing about what "
            "you will see: you don't know that yet.")


def someone_else(faces: list[dict], width: int = 640) -> bool:
    """A face near the laptop that surely isn't the owner's: a second one, or one that looks nothing like theirs. Small ones are far away."""
    near = [d for d in faces if d["box"][2] >= width * 0.07]
    others = [d for d in near if d["name"] != "owner"]
    return bool(others) and (len(near) > 1 or others[0]["score"] < 0.24)


def guard(ctx, seconds: float = 0, again: bool = False, quiet: bool | None = None) -> str:
    """On guard (guard.py): the camera, the keys and the charger are watched, all on this laptop. again: carried on after a restart.
    quiet: no word and no siren, only pictures and a report when the owner is back; None = as the user's rules say."""
    from .. import guard as post
    from .. import wishes
    if again:
        quiet = post.quiet_before()
    else:                                    # their own words first; a model's "loud" without them saying so doesn't beat their rule
        said = wishes.noise(request_of(ctx) or "")
        quiet = not said if said is not None else True if quiet else None
    if _watch.get("guard") and quiet is not None:
        _watch.update(quiet=quiet, since=time.time())
        post.remember(time.time() + post.left(), quiet)
        return ("I'm on guard already, and from now on without any noise: I only take a picture when I notice somebody and tell the user when they are back." if quiet else
                "I'm on guard already, and from now on I warn out loud and sound the siren.")
    global live
    with _watch_lock:
        if _watch.get("guard"):
            return "I'm already guarding. Say \"stop guarding\" to end it."
        if _watch:
            return "Error: I'm already on a watch. Use stop_watch first to start another."
        stop = threading.Event()
        _watch.update(stop=stop, guard=True, quiet=quiet, since=time.time())
    known = "owner" in engine().known
    seconds = min(float(seconds or 0) or 10 * 3600.0, 12 * 3600.0)
    hud = ctx.extra.get("hud")
    if live is None:
        live = LiveEyes()
        live.start()
    live.should_run = lambda: True          # a guard doesn't stop because the screen is locked
    live.enabled = True
    end = time.time() + 10
    while not live.running and time.time() < end:
        time.sleep(0.2)
    seeing = live.running
    time.sleep(1.5 if seeing else 0)
    img = live.latest if seeing else None
    dark = img is not None and float(img.mean()) < 32
    ctx.extra["eyes_live"] = live
    threading.Thread(target=_stand_guard, args=(ctx, hud, seconds, stop, known, again), name="guard", daemon=True).start()
    until = f"{datetime.datetime.now() + datetime.timedelta(seconds=seconds):%H:%M}"
    if wishes.guard_quiet(quiet, _watch.get("since", 0)):
        return (f"I'm on guard until {until}, starting in 15 seconds so you can move away. No warning and no siren: "
                + ("when I notice somebody I take their picture without a sound, and I tell you all of it once I see or hear you again. " if seeing else
                   f"I would take pictures, but my camera isn't available ({live.error or 'it did not start'}), so I only note when somebody touches the laptop or pulls the charger, and tell you when I hear you again. ")
                + ("It's dark here: a picture may show little. " if dark else "") + ("" if known else "I don't know your face yet, so say \"learn my face\" some time. ")
                + "Leave the lid open. Say \"stop guarding\" to end it.")
    return (f"I'm on guard until {until}, starting in 15 seconds so you can move away. "
            + ("If somebody comes close I warn them out loud, and if they stay, or I see a face that isn't yours, or anyone touches the laptop or pulls the charger, I sound a siren at full volume. " if seeing else
               f"My camera isn't available ({live.error or 'it did not start'}), so I can only notice when somebody touches the laptop or pulls the charger. Then I sound a siren at full volume. ")
            + ("It's dark here: I may not see a face, but I still notice movement and touch. " if dark else "")
            + ("" if known else "I don't know your face yet, so say \"learn my face\" some time. ")
            + "Leave the lid open and unplug any earphones. Say \"stop guarding\" to end it.")


def _stand_guard(ctx, hud, seconds, stop, known, again):
    from .. import guard as post
    from .. import wishes

    def hushed() -> bool:
        return wishes.guard_quiet(_watch.get("quiet"), _watch.get("since", 0))
    t0, came, broke = time.time(), [], False
    try:
        came = post.stand(ctx, hud, live, seconds, stop, someone_else if known else lambda faces: False, _jpg, loudly, settle=not again, hushed=hushed)
    except Exception:
        broke = True
        log.exception("the guard broke off")
        if hud is not None:
            hud._announce("Something went wrong, so I'm not guarding any more.")
    finally:
        live.enabled = False
        ctx.extra.pop("eyes_live", None)
        quiet = hushed()
        _watch.clear()
        if not broke:
            text = f"I guarded your laptop for {_span(time.time() - t0)}. " + (f"{'I noticed somebody at' if quiet else 'The alarm rang at'} {'; '.join(came)}." + (" Say \"show me the guard picture\" to see the last picture." if quiet and post.pictures() else "") if came else "Nobody came near it.")
            log.info("guard over: %s", text)
            ctx.memory.add_message("assistant", text)
            if hud is not None:
                hud.emit(type="reply", text=text)


def loudly(ring):
    """Sound on and at full volume while it rings, then as it was."""
    try:
        from .pc_settings import volume_call
        was, muted = volume_call(lambda v: (v.GetMasterVolumeLevelScalar(), v.GetMute()))
        volume_call(lambda v: (v.SetMute(0, None), v.SetMasterVolumeLevelScalar(1.0, None)))
    except Exception as e:
        log.info("couldn't turn the volume up: %s", e)
        return ring()
    try:
        ring()
    finally:
        try:
            volume_call(lambda v: (v.SetMasterVolumeLevelScalar(was, None), v.SetMute(muted, None)))
        except Exception:
            pass


def _keep_watch(ctx, hud, seconds, question, stop):
    """One continuous recording, cut into clips that follow each other without a gap; each is watched by a model while the
    next is being recorded. At most 40 clips (long watches get longer clips), to spare the free allowance."""
    import concurrent.futures as cf
    t0 = last = time.time()
    seen_at, crowd_at, present, notes = 0.0, 0.0, 0.0, []
    part = max(25.0, seconds / 40)
    rate = min(3.0, 180 / part)              # frames a second kept: at most 180 a clip
    clip: list = []
    jobs: list = []
    pool = cf.ThreadPoolExecutor(1, thread_name_prefix="watch-look")

    def see(frames, first):         # (never show it the previous description: it then repeats that instead of looking)
        a, b = (datetime.datetime.fromtimestamp(frames[i][0]) for i in (0, -1))
        ask = (f"This is continuous live video ({(b - a).seconds} seconds) from a laptop webcam that is keeping watch at its owner's own "
               "request. Follow it from the first frame to the last and say in one to three short sentences what happens, in order: "
               "movements and their direction, what the hands do, which objects are held or moved (kind and colour; say so if you "
               "can't tell what it is), anyone coming, going or passing behind, anything that changes in the room. If someone "
               "leaves or arrives, say so, with how many seconds into this clip and to which side. "
               + ("Then one sentence about the surroundings. " if first else "")
               + "Only what is visible. The picture isn't mirrored: someone facing the camera has their right hand on the LEFT side of the "
               "picture. Write to the person as 'you'; don't guess age or gender. Turning away or covering the face "
               "isn't leaving. Only if the view is empty of people from the first frame to the last, say 'Nobody is there'."
               + (f" Pay special attention to: {question}" if question else ""))
        text = ask_video(ctx, ask, frames, role="fast").strip()
        log.info("watch %s-%s: %s", f"{a:%H:%M:%S}", f"{b:%H:%M:%S}", text)
        return f"{a:%H:%M:%S} to {b:%H:%M:%S}", text, frames[0][0] - t0
    try:
        while not stop.is_set() and time.time() - t0 < seconds:
            stop.wait(0.12)
            now = time.time()
            got = live.history[-1] if live.running and live.history else None
            if got and now - got[0] < 5:
                if not clip or got[0] - clip[-1][0] >= 1 / rate - 0.1:
                    clip.append(got)
                n = len(live.faces)
                seen_at = now if n else seen_at
                if now - seen_at < 15:               # a turned head isn't leaving
                    present += now - last
                if n > 1 and now - crowd_at > 60:
                    crowd_at = now
                    notes.append(f"{datetime.datetime.now():%H:%M:%S} {n} people in view")
            last = now
            if clip and clip[-1][0] - clip[0][0] >= part:
                jobs.append(pool.submit(see, clip, not jobs))
                clip = clip[-1:]                     # the next clip starts on the frame this one ended with
    except Exception:
        log.exception("the watch broke off")
    took = time.time() - t0
    live.enabled = False
    ctx.extra.pop("eyes_live", None)
    _watch.clear()
    if len(clip) > 5:
        jobs.append(pool.submit(see, clip, not jobs))
    parts, missed = [], 0
    for j in jobs:
        try:
            parts.append(j.result(timeout=90))
        except Exception as e:
            missed += 1
            log.info("watch: one stretch of video couldn't be described (%s)", str(e)[:160])
    pool.shutdown(wait=False)
    facts = (f"I watched live for {_span(took)}" + (" (stopped early)" if took < seconds - 3 else "") +
             f". A face was in view about {min(100, round(100 * present / max(1.0, took)))}% of the time.")
    if missed:
        facts += (" No AI service was free to describe what happened, so I can only say that." if not parts else
                  f" {missed} of {len(jobs)} stretches of video couldn't be described.")
    text = ""
    if parts:
        try:
            told = "\n".join(f"about {_span(at)} in: {t}" for _, t, at in parts)
            msgs = [{"role": "user", "content": "You kept watch over the user through the laptop camera, live, as they asked. Tell them in "
                     "two to five short, natural spoken sentences what you saw, in order, speaking to them as \"you\": what they did and "
                     "what changed, not what stayed the same. Say roughly when (\"about two minutes in\"), no clock times. Say someone left "
                     f"only if the notes say so. Seconds mentioned inside a note count from the start of that note's stretch. Use only these notes; no guesses, no advice.\n{facts}\n{told[:9000]}\n"
                     + "\n".join(notes) + (f"\nThey especially wanted: {question}" if question else "")}]
            text = (ctx.router.complete(lambda _b: msgs, max_tokens=1200, role="fast")[1].choices[0].message.content or "").strip()
        except Exception as e:
            log.info("watch summary by model failed: %s", e)
    report = (f"{text}\n\n" if text else "") + facts + "".join(f"\n• {when}: {t}" for when, t, _ in parts) + "".join(
        f"\n• {n}" for n in notes[:20])
    log.info("watch finished after %.0fs, %d clips, %d described", took, len(jobs), len(parts))
    ctx.memory.add_message("assistant", report)
    if hud is not None:
        hud.emit(type="reply", text=report)
        hud._announce(text or facts)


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


def photo(ctx, count: int = 1) -> str:
    """A photo with his own eyes: no app, no clicking. It stays on this laptop."""
    import os
    from pathlib import Path

    import cv2
    hud = ctx.extra.get("hud")
    if hud is not None:
        hud.speaker.say("Smile! Three, two, one.")
    count = max(1, min(int(count or 1), 5))
    folder = Path.home() / "Pictures" / "Camera Roll"
    folder.mkdir(parents=True, exist_ok=True)
    shots = grab(5 * count, 0.08 if count == 1 else 0.25)
    saved = []
    for i in range(0, len(shots), 5):                                    # of each five the sharpest: nobody holds quite still
        best = max(shots[i:i + 5], key=lambda f: cv2.Laplacian(cv2.cvtColor(_fit(f, 640), cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
        path = folder / f"Angelic {datetime.datetime.now():%Y-%m-%d %H-%M-%S}{f' {len(saved) + 1}' if count > 1 else ''}.jpg"
        path.write_bytes(_jpg(best, 95))                                 # (imwrite can't write a path with an accent in it)
        saved.append(path)
    if hud is not None:
        os.startfile(saved[-1])
    dark = float(np.mean(cv2.cvtColor(shots[-1], cv2.COLOR_BGR2GRAY))) < 35
    return (f"Took {'the photo' if len(saved) == 1 else f'{len(saved)} photos'} and saved {'it' if len(saved) == 1 else 'them'} in Pictures, Camera Roll: {saved[-1].name}. It's open on the screen."
            + (" It's quite dark: more light would help." if dark else ""))


@tool("eyes",
      "Angelic's eyes: live video from the laptop camera. photo = take a picture / selfie of the user (saved and shown; never the Camera app for that; `seconds` = how many photos). look = answer `question` about what it sees right now; watch = live video for `seconds`: "
      "up to 10 for a quick look at a movement, longer (e.g. 300 = 5 minutes, up to 2 hours) KEEPS WATCHING in the background "
      "and reports at the end. Use it whenever the user asks what you see, what they're doing / holding / wearing, 'look at "
      "this', 'who's here', 'keep watch of me'. guard = all night (`seconds` optional): notice when somebody other than the owner comes near or touches "
      "the laptop. quiet=false: warn them and sound a SIREN. quiet=true: NO noise at all, only take their picture and report when the owner is back (also changes a guard that is already on). Take what the user wants, also from their earlier rules. It is for 'alert / wake me if someone comes', 'be my CCTV', 'watch my things while I sleep'. Never promise an alert without it. The camera is off otherwise. Also: stop_watch (end a long watch now, with its "
      "report); who (offline: who is at the laptop); learn_face (name defaults to the owner); forget_face; faces (list "
      "learned faces).",
      {"action": {"type": "string", "enum": ["look", "photo", "watch", "guard", "who", "learn_face", "forget_face", "faces",
                                             "stop_watch"]},
       "question": {"type": "string"}, "name": {"type": "string", "description": "for learn/forget; default owner"},
       "seconds": {"type": "number", "description": "for watch: how long, default 4"},
       "quiet": {"type": "boolean", "description": "for guard: true = no sound at all"}},
      ["action"], group="camera")
def eyes(ctx, action: str, question: str = "", name: str = "", seconds: float = 4, quiet: bool | None = None):
    eng = engine()
    label = (name or "owner").strip().lower()
    if label in ("me", "my face", "myself", "master", owner_name(ctx).lower()):
        label = "owner"
    if action == "photo":
        return photo(ctx, int(seconds) if seconds and seconds != 4 else 1)
    if action == "stop_watch":
        return "Okay, the watch is ending; the report comes in a moment." if stop_watch() else "I'm not on a long watch right now."
    if action == "guard":
        return guard(ctx, float(seconds) if seconds and seconds > 60 else 0, quiet=quiet)
    if action == "watch" and float(seconds or 4) > 10:
        return long_watch(ctx, float(seconds), question)
    if action == "watch":
        seconds = max(2.0, min(float(seconds or 4), 10.0))
        frames = record(seconds, fps=6)
        who = describe_faces(eng.faces(_fit(frames[-1][1], 640)))
        return ask_video(ctx, f"This is live video, just now, from the laptop's webcam ({seconds:.0f} seconds). Offline face recognition: {who} "
                         f"('owner' = {owner_name(ctx)}). {question or 'What is happening? Describe movement and actions, in order.'} "
                         "Follow moving things and hands closely; name objects by kind and colour, and say when you aren't sure. Be specific and concise.", frames)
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
    frames = [(0.0, grab(1)[0])] if action == "who" else record(2.0)
    import cv2
    # of the last moments, the sharpest frame: for small details and text
    img = max((f for _, f in frames), key=lambda f: cv2.Laplacian(cv2.cvtColor(_fit(f, 640), cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    faces = eng.faces(img)
    if any(d["name"] == "owner" for d in faces):
        ctx.extra["owner_present"] = datetime.datetime.now().strftime("%H:%M")
        saw_owner()
    summary = describe_faces(faces)
    if action == "who":
        return summary + ("" if eng.known else " (I haven't learned anyone's face yet: say 'learn my face'.)")
    still = _jpg(eng.annotate(img, faces), 88)
    (DATA / "captures").mkdir(parents=True, exist_ok=True)
    (DATA / "captures" / "camera_latest.jpg").write_bytes(still)
    prompt = (f"You are looking through the laptop's webcam (Angelic's eyes), live, right now: a short video and its sharpest frame at full "
              f"size. Offline face recognition: {summary} Faces are boxed and labelled in the picture ('owner' = {owner_name(ctx)}, the "
              f"laptop's owner). {question or 'Describe who and what you see, near and far: people, what they do, objects, the room.'} "
              "Look at the whole view, background and edges too. Name objects by kind and colour; if you can't tell what something is, "
              "say what it looks like instead of guessing. Be specific and concise.")
    return f"[{summary}]\n{ask_video(ctx, prompt, frames, still)}"
