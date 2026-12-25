"""Junior's ears: hands-free "Junior ..." detection (offline), then recording until you stop talking.

How the trigger works: the microphone is watched for speech. Each short phrase you say is checked on this
laptop by a tiny offline Whisper model; nothing leaves the laptop at this stage. Only if the phrase starts with
"Junior" (or "Hey Junior", "AAT Junior") is it treated as a request: then it is transcribed properly (Groq's
free Whisper when a key is set, otherwise the local model) and handed to Junior.
"""
from __future__ import annotations

import collections
import io
import logging
import queue
import re
import threading
import time
import wave

import numpy as np

from ..config import DATA
from .speak import chime

log = logging.getLogger("junior.listen")
SR = 16000
FRAME = 1280  # 80 ms
HALLUCINATIONS = {"", "you", "thank you.", "thank you", "thanks for watching!", "thanks for watching.", ".", "bye.",
                  "thank you for watching.", "subtitles by the amara.org community"}
TRIGGER = re.compile(r"\b(jun(?:ior|iour|iors|ia|io|yer|ya)|jr)\b", re.I)
LEADING = re.compile(r"^\W*(?:(?:hey|hi|hello|ok|okay|yo|oh)\W+)?(?:(?:a\W*a\W*t|aat|ait|a\.?t\.?)\W+)?"
                     r"jun(?:ior|iour|iors|ia|io|yer|ya)\b\W*", re.I)


# Said in YOUR voice, phrases that start like a request don't need "Junior" first.
COMMAND = re.compile(
    r"^\W*(?:(?:hey|ok|okay|so|and|now|also|please|can you|could you|would you|will you|i want you to|"
    r"i need you to|let'?s)\W+)*"
    r"(open|close|launch|start|stop|play|pause|resume|search|google|find|look|show|tell|give|what|what'?s|whats|"
    r"who|who'?s|where|when|why|how|is|are|do|does|did|check|set|turn|put|shut|restart|reboot|sleep|lock|"
    r"update|install|uninstall|download|upload|create|make|build|write|read|send|email|reply|remind|schedule|"
    r"go|navigate|browse|take|analy[sz]e|trade|buy|sell|code|run|explain|summari[sz]e|translate|call|text|"
    r"mute|unmute|volume|increase|decrease|delete|move|copy|rename|save|print|record|scroll|click|type|"
    r"cancel|minimi[sz]e|maximi[sz]e|switch|connect|disconnect|learn|remember|forget|sing|rap|dance|wave|sit|stand|come|"
    r"help|add|edit|draw|design|fix|change|use|watch|listen|say|repeat|continue|carry|finish|test|compare|calculate|solve|"
    r"count|clean|clear|empty|zip|unzip|extract|follow|wake|wait|let me|teach|clip|render|transform|become|be|which|whose|"
    r"should|have you|i want|i need|i'?d like|good (?:morning|afternoon|evening|night)|hello|hi)\b", re.I)

# In your voice but not after an answer and not starting like a request: is it said to Junior?
# Judged on this laptop, on the whole phrase: what you say to other people never leaves it.
TO_JUNIOR = re.compile(r"\b(jun(?:ior|iour|io|yer|ya)|you|your|you'?re|yourself|u|ur)\b|\?\s*$", re.I)


def addressed(text: str) -> bool:
    return bool(COMMAND.match(text) or TO_JUNIOR.search(text))


# While Junior is working, these (in YOUR voice) are heard without "Junior" first: you're correcting or stopping it.
CORRECTION = re.compile(
    r"^\W*(?:(?:oh|ah|um|uh|hey|sorry|wait|no|nope|ok(?:ay)?)\W+)*"
    r"(no|nope|wait|stop|cancel|abort|halt|actually|sorry|i meant|i mean|not that|instead|hold on|hang on|"
    r"never ?mind|forget (?:it|that)|change|make it|rather|correction|my bad|wrong|that'?s wrong|not\b)", re.I)


# Said over Junior while it talks: words that mean "stop talking / listen to me".
BARGE_WORDS = re.compile(r"\b(stop|wait|hold on|hang on|cancel|pause|enough|junior|no)\b", re.I)


def find_trigger(text: str) -> str | None:
    """If the phrase starts with Junior (within its first 4 words), return what follows it; else None."""
    words = re.findall(r"[\w']+", text.lower())[:4]
    if not any(TRIGGER.fullmatch(w) for w in words):
        return None
    m = LEADING.match(text)
    if m:
        return text[m.end():].strip()
    m = TRIGGER.search(text)
    return text[m.end():].lstrip(" ,.!?").strip()


def voice_part(audio: np.ndarray) -> np.ndarray:
    """The talking in it, without the silence around it (that blurs the voiceprint); never under 0.9 s."""
    n = len(audio) // FRAME
    if n < 13:
        return audio
    loud = np.sqrt((audio[:n * FRAME].astype(np.float32).reshape(n, FRAME) ** 2).mean(axis=1)) > 40
    at = np.nonzero(loud)[0]
    if not len(at):
        return audio
    a, z = max(0, at[0] - 1), min(n, at[-1] + 2)
    if z - a < 12:
        a, z = max(0, z - 12), max(z, min(n, 12))
    return audio[a * FRAME:z * FRAME]


class Listener:
    def __init__(self, hud, cfg: dict):
        h = cfg.get("hud", {})
        self.hud = hud
        self.cfg = cfg
        self.wake_enabled = bool(h.get("voice_trigger", True))
        if h.get("debug_listen"):
            log.setLevel(logging.DEBUG)
        self.local_model_name = h.get("local_speech_model", "base.en")
        self.trigger_model_name = h.get("trigger_model", "tiny.en")
        self.mic_ok = False
        self.mode = "off"          # off | wake | record | busy
        self.q: queue.Queue = queue.Queue(maxsize=300)
        self.checks: queue.Queue = queue.Queue(maxsize=1)
        self.noise = 0.004
        self._whisper = None
        self._trigger = None
        self._lock = threading.Lock()
        self.unclear = False                  # the laptop's own model wasn't sure what it heard
        self._early: tuple | None = None      # (speech frames so far, box): a transcript started during your pause
        self.stats = {"frames": 0, "loud": 0, "peak": 0.0, "phrases": 0, "checked": 0, "names": 0,
                      "you": 0, "others": 0}
        self.vid = None                       # voiceprint (VoiceID), when available
        self.use_voice_id = bool(h.get("voice_id", True))
        self.only_my_voice = bool(h.get("only_my_voice", True))
        self.commands_without_name = bool(h.get("commands_without_name", True))
        self.convo_seconds = float(h.get("conversation_seconds", 60))
        self.others_at = 0.0                  # when somebody else was last heard talking in the room
        self.told_at = -1e9                   # when I last said that I heard my name in another voice
        self.convo_until = 0.0                # until then, you can keep talking without saying "Junior"
        self.cap: list[np.ndarray] | None = None
        self.ring: collections.deque = collections.deque(maxlen=400)   # last ~32 s of audio: (index, frame, loud)
        self.fidx = 0
        self.seg_start = 0
        self.strip_name = False
        self.how = "mic"                      # what made me listen: "name", "mic", "over", "talk" or "request" (forme.py)
        self.name_only = False                # you asked me to answer only to my name
        self.live_words = bool(h.get("live_words", True))
        self.end_silence = float(h.get("end_of_speech_seconds", 1.4))  # pause that means "I've finished"
        self.early_after = min(0.7, self.end_silence)     # ...and after this much, start transcribing already
        self.max_request = float(h.get("max_request_seconds", 40))
        self.use_vad = bool(h.get("vad", True))           # Silero speech detection (else loudness)
        self.vad = None
        self.speech_prev = False
        self.barge_in = bool(h.get("barge_in", True))     # your voice interrupts me while I'm talking
        # ~0.9 s of your speech: the voiceprint needs that much to tell you from my own voice (measured: mine
        # scores 0.02-0.09, yours 0.52-0.67, threshold 0.5)
        self.barge_frames = int(h.get("barge_in_frames", 11))
        self.barging = False                              # I stopped talking because you did: recording you
        self.barge_q: queue.Queue = queue.Queue(maxsize=1)
        self._reset_barge()
        self._reset_segment()

    # ── lifecycle ──
    def start(self):
        threading.Thread(target=self._run, name="listener", daemon=True).start()
        threading.Thread(target=self._checker, name="trigger", daemon=True).start()
        threading.Thread(target=self._barge_checker, name="barge-in", daemon=True).start()
        if self.live_words:
            threading.Thread(target=self._live, name="live-words", daemon=True).start()

    def _live(self):
        """While you talk: about every second the small model on this laptop writes down what it has heard so far, so you see your
        words at once. Only for show: what I act on is the exact transcript at the end."""
        turn, at, kept, seen, shown = None, 0, "", 0, ""
        while True:
            time.sleep(0.25)
            if self.mode != "record" or self._trigger is None:
                turn = None
                continue
            with self._lock:
                t0, buf, voiced, early = self.t0, list(self.buf), self.voiced, self._early
            if t0 != turn:
                turn, at, kept, seen, shown = t0, 0, "", 0, ""
            if voiced < 5 or voiced == seen:
                continue
            seen = voiced
            better = early and early[1] and early[1].get("text")          # the exact words of everything up to your last pause
            try:
                if better and early[0] == voiced:
                    text = better
                else:
                    audio = np.concatenate(buf[at:]).astype(np.float32) / 32768.0
                    segs, _ = self._trigger.transcribe(audio, beam_size=1, language="en", without_timestamps=True, condition_on_previous_text=False, hotwords="Junior")
                    piece = " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.7).strip()
                    text = f"{kept} {piece}".strip()
                    if len(buf) - at > 9 * SR // FRAME:                    # long talk: what is written stays, only the new part is heard again
                        at, kept = len(buf), text
            except Exception:
                log.exception("live words failed")
                return
            if self.strip_name:
                rest = find_trigger(text)
                text = rest if rest is not None else text
            if self.mode == "record" and self.t0 == turn and text != shown and text.lower() not in HALLUCINATIONS:
                shown = text
                self.hud.on_words(text)

    def _model(self, name: str):
        from faster_whisper import WhisperModel
        kw = dict(device="cpu", compute_type="int8", cpu_threads=2, download_root=str(DATA / "models"))
        try:
            return WhisperModel(name, local_files_only=True, **kw)
        except Exception:
            return WhisperModel(name, **kw)

    def _run(self):
        import sounddevice as sd
        if self.wake_enabled:
            try:
                self._trigger = self._model(self.trigger_model_name)
            except Exception as e:
                log.warning("voice trigger unavailable: %s", e)
                self.hud.notice("I can't listen for my name right now. Click the dot to type, or use the mic button.")
        if self.use_voice_id:
            try:
                from .voiceid import VoiceID
                model = DATA / "models" / "speaker" / "wespeaker_en_voxceleb_resnet34_LM.onnx"
                self.vid = VoiceID(model, DATA / "voiceprint.npz",
                                   threshold=float(self.hud.hcfg.get("voice_id_threshold", 0.55)))
                log.info("voice ID ready (%d samples in your voiceprint)", len(self.vid.prints))
            except Exception as e:
                log.warning("voice ID unavailable: %s", e)
        if self.use_vad:
            from .vad import load
            self.vad = load()
        try:
            stream = sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=FRAME, callback=self._cb)
            stream.start()
            self.mic_ok = True
        except Exception as e:
            log.error("microphone unavailable: %s", e)
            self.hud.notice("I can't reach the microphone. Check Windows Settings > Privacy > Microphone.")
            return
        self.mode = "wake"
        self.hud.config_changed()
        while True:
            frame = self.q.get()
            try:
                self._process(frame)
            except Exception:
                log.exception("audio processing error")

    def _cb(self, indata, frames, t, status):
        if getattr(self, "test_feed", False):
            return  # a debug test is feeding audio instead of the microphone
        try:
            self.q.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    @property
    def wake_ready(self) -> bool:
        return self.mic_ok and self._trigger is not None and self.wake_enabled

    def set_wake(self, enabled: bool):
        self.wake_enabled = enabled
        if enabled and self._trigger is None:
            def load():
                self._trigger = self._model(self.trigger_model_name)
                self.hud.config_changed()
            threading.Thread(target=load, daemon=True).start()
        self.hud.config_changed()

    # ── control from the HUD ──
    def begin(self, follow_up: bool = False, sound: bool = True):
        if not self.mic_ok:
            self.hud.notice("No microphone available.")
            return False
        with self._lock:
            while not self.q.empty():
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    break
            self.buf: list[np.ndarray] = []
            self.t0 = time.time()
            self.voiced = 0
            self.silent = 0.0
            self._early = None
            self.follow_up = follow_up
            self.how = "mic"
            self.no_speech_timeout = float(self.hud.hcfg.get("follow_up_seconds", 5)) if follow_up else 7.0
            self.mode = "record"
        if sound:
            chime(True)
        self.hud.set_state("listening")
        return True

    def cancel(self):
        if self.mode == "record":
            self.mode = "wake"

    def keep_open(self):
        """We are talking (by voice or typing): for a while everything you say is for me, without my name."""
        if self.convo_seconds > 0:
            self.convo_until = time.time() + self.convo_seconds

    def after_reply(self) -> bool:
        """After a spoken answer: keep the conversation open. Returns True if it started a recording."""
        if self.vid is not None and self.vid.enrolled and self.convo_seconds > 0:
            self.keep_open()                                     # just keep talking (in your voice)
            self.resume()
            return False
        self.begin(follow_up=True, sound=False)                # no voiceprint yet: short follow-up window
        return True

    def capture(self, seconds: float) -> np.ndarray:
        """Record straight from the mic for a fixed time (used to learn your voice)."""
        self.cap = []
        time.sleep(seconds)
        audio, self.cap = np.concatenate(self.cap) if self.cap else np.zeros(0, np.int16), None
        self.hud.level(0.0)
        return audio

    def pause(self):
        self.mode = "busy"

    def resume(self):
        if self.barging and self.mode == "record":
            return          # you're talking over me: keep recording you
        if self.mic_ok:
            self._reset_segment()
            self.mode = "wake"

    def barge(self):
        """I'm about to talk: listen for YOUR voice only, so you can interrupt me (my own voice is ignored).
        Needs your voiceprint: it's what tells your voice from mine coming out of the speakers."""
        enrolled = self.vid is not None and self.vid.enrolled
        if not (self.mic_ok and self.barge_in and enrolled and self.hud.wake_allowed_while_speaking()):
            self.pause()
            return
        self._reset_barge()
        self.mode = "barge"

    def _reset_barge(self):
        self.b_start = None
        self.b_run = 0
        self.b_quiet = 0
        self.b_sent = False

    # ── per-frame work ──
    def _reset_segment(self):
        self.pre = collections.deque(maxlen=4)
        self.seg: list[np.ndarray] | None = None
        self.seg_voiced = 0
        self.seg_silent = 0
        self.run = 0
        self.peeked = False

    def _is_speech(self, frame: np.ndarray, rms: float, threshold: float) -> bool:
        """Silero says it's speech (with a little hysteresis so short gaps between words don't split it).
        Without Silero: loud enough above the room's noise."""
        if self.vad is None:
            return rms > threshold
        try:
            p = self.vad.feed(frame)
        except Exception:
            log.exception("VAD failed; using loudness from now on")
            self.vad = None
            return rms > threshold
        speech = rms > 0.001 and (p > 0.5 or (self.speech_prev and p > 0.3))
        self.speech_prev = speech
        return speech

    def _process(self, frame: np.ndarray):
        rms = float(np.sqrt(np.mean((frame.astype(np.float32) / 32768.0) ** 2)))
        self.stats["frames"] += 1
        self.stats["peak"] = max(self.stats["peak"] * 0.999, rms)
        self.fidx += 1
        threshold = max(self.noise * 3.0, 0.010)
        speech = self._is_speech(frame, rms, threshold)
        self.ring.append((self.fidx, frame, speech))
        if self.cap is not None:
            self.cap.append(frame)
            self.hud.level(min(1.0, rms * 14))
        elif self.mode == "wake":
            self._wake_frame(frame, rms, speech)
        elif self.mode == "record":
            self._record_frame(frame, rms, speech)
        elif self.mode == "barge":
            self._barge_frame(speech)

    # ── talking over me ──
    def _barge_frame(self, speech: bool):
        if speech:
            if self.b_start is None:
                self.b_start = self.fidx - 1        # keep the frame before, so the first word isn't clipped
            self.b_run += 1
            self.b_quiet = 0
            if self.b_run >= self.barge_frames and not self.b_sent:
                self._send_barge()                  # a longer stretch of talking
            return
        if self.b_start is None:
            return
        self.b_quiet += 1
        if self.b_quiet == 4 and self.b_run >= 3 and not self.b_sent:
            self._send_barge()                      # a short word, then quiet: "stop!", "wait!"
        if self.b_quiet > 4:
            self._reset_barge()

    def _send_barge(self):
        need = int(0.85 * SR / FRAME) + 1           # the voiceprint needs about 0.8 s of audio
        first = min(self.b_start, self.fidx - need + 1)
        audio = np.concatenate([f for i, f, _ in list(self.ring) if i >= first])
        try:
            self.barge_q.put_nowait((audio, self.b_start))
            self.b_sent = True
        except queue.Full:
            pass

    def _barge_checker(self):
        """Is the voice talking over me yours (not my own voice from the speakers, not someone else)?
        Yes if the voiceprint says so; or, for a short word the voiceprint can't judge, if the offline model
        hears a control word ("stop", "wait", "Junior"...) in a voice that isn't clearly mine - stricter when I'm
        saying that very word myself right now."""
        while True:
            audio, start = self.barge_q.get()
            if self.mode != "barge":
                continue
            owner, score, why = None, None, ""
            try:
                owner, score, _ = self.vid.is_owner(audio)
            except Exception:
                log.exception("voice ID failed during barge-in")
            singing = getattr(self.hud, "singing", False) is True       # people sing along and talk to each other during a song
            yours = owner is True and not singing
            why = f"voice score {score:.2f}" if score is not None else "voice score n/a"
            if not yours and self._trigger is not None:
                try:
                    segs, _ = self._trigger.transcribe(audio.astype(np.float32) / 32768.0, beam_size=1,
                                                       language="en", without_timestamps=True,
                                                       condition_on_previous_text=False,
                                                       hotwords="Junior stop wait")
                    text = " ".join(s.text for s in segs).strip()
                except Exception:
                    log.exception("barge-in word check failed")
                    text = ""
                ctrl = BARGE_WORDS.search(text)
                if singing and ctrl and ctrl.group(1).lower() in ("no", "enough"):       # words people sing
                    ctrl = None
                if ctrl:
                    mine = ctrl.group(1).lower() in (self.hud.now_saying() or "").lower()
                    need = 0.4 if mine else 0.2       # my own voice scores ~0.05
                    yours = score is None and not mine or (score is not None and score >= need)
                    why += f", heard {text[:30]!r}" + (" (a word I'm saying too)" if mine else "")
            if self.mode != "barge":
                continue
            if not yours:
                log.debug("speech while I talk, not yours (%s): ignored", why)
                self._reset_barge()
                continue
            log.info("you talked over me (%s): stopping and listening", why)
            self.barging = True
            self.hud.on_barge_in()
            self._continue(start, strip_name=False, how="over")

    def _wake_frame(self, frame, rms, speech: bool):
        if not (self._trigger is not None and self.wake_enabled and self.hud.wake_allowed()):
            self._reset_segment()
            self.noise = 0.98 * self.noise + 0.02 * min(rms, 0.05)
            return
        loud = speech
        self.stats["loud"] += loud
        if self.seg is None:
            self.noise = 0.98 * self.noise + 0.02 * min(rms, 0.05)
            self.pre.append(frame)
            self.run = self.run + 1 if loud else 0
            if self.run >= 2:  # 160 ms of speech starts a phrase
                self.seg = list(self.pre)
                self.seg_start = self.fidx - len(self.pre) + 1
                self.seg_voiced, self.seg_silent = self.run, 0
            return
        self.seg.append(frame)
        if loud:
            self.seg_voiced += 1
            self.seg_silent = 0
        else:
            self.seg_silent += 1
        length = len(self.seg) * FRAME / SR
        if self.seg_voiced >= 24 and not self.peeked:       # 2 s of talking: is it for me? Then your words show while you talk
            self.peeked = True
            try:
                self.checks.put_nowait((np.concatenate(self.seg), self.seg_start, False))
            except queue.Full:
                pass
        if self.seg_silent >= 8 or length >= 10:  # 0.64 s pause, or 10 s of talking
            seg, voiced = self.seg, self.seg_voiced
            self._reset_segment()
            log.debug("phrase ended: %.1fs, %d loud frames, noise %.4f", length, voiced, self.noise)
            self.stats["phrases"] += 1
            if voiced >= 4 and length >= 0.45:
                try:
                    self.checks.put_nowait((np.concatenate(seg), self.seg_start, True))
                except queue.Full:
                    log.debug("still checking the previous phrase; skipped")

    def _checker(self):
        while True:
            audio, start, ended = self.checks.get()
            if self.mode != "wake" or not self.hud.wake_allowed():
                log.debug("phrase ignored (mode %s, state %s, busy %s)", self.mode, self.hud.state, self.hud.busy)
                continue
            try:
                head = audio[: SR * 2].astype(np.float32) / 32768.0
                # hotwords nudges the model towards hearing the name (tested: 1/6 -> 5/6 caught over the air)
                segs, _ = self._trigger.transcribe(head, beam_size=1, language="en", without_timestamps=True,
                                                   condition_on_previous_text=False, hotwords="Junior")
                text = " ".join(s.text for s in segs).strip()
            except Exception:
                log.exception("trigger check failed")
                continue
            rest = find_trigger(text)
            self.stats["checked"] += 1
            self.stats["names"] += rest is not None
            owner, score, emb = None, None, None
            if self.vid is not None:
                try:
                    owner, score, emb = self.vid.is_owner(voice_part(audio))
                except Exception:
                    log.exception("voice ID failed")
            if owner is False and score < 0.3 and len(audio) > SR * 1.5:
                self.others_at = time.time()
            if owner is not None and ended:
                self.stats["you" if owner else "others"] += 1
            log.debug("phrase check: %r (voice score %s)", text, None if score is None else round(score, 2))
            if self.mode != "wake" or not self.hud.wake_allowed():
                continue
            if owner is False and self.only_my_voice:
                if rest is not None:
                    log.info("heard my name, but not in my owner's voice (score %.2f): ignored", score)
                    if time.time() - self.told_at > 600:
                        self.told_at = time.time()
                        self.hud.on_other_voice()
                elif time.time() < self.convo_until:
                    log.info("another voice (score %.2f) while we talk: ignored", score)
                continue
            if rest is None and self.name_only and not self.hud.busy:
                continue
            talking = time.time() < self.convo_until
            in_convo = talking and (owner is True or score is None and self.vid is not None and self.vid.enrolled)     # (a word too short to judge: "yes")
            command = owner is True and self.commands_without_name and COMMAND.match(text) is not None
            unsure = owner is True and self.commands_without_name and not command and rest is None and len(re.findall(r"\w+", text)) >= 2 \
                and (not in_convo or time.time() - self.others_at < 20 or self.since() > 60)          # you may be talking to somebody else
            if self.hud.busy:
                # mid-task, only "Junior ..." or a clear correction ("no wait, I meant...", "stop") interrupts,
                # so chatting with someone else in the room doesn't cancel the work
                from .. import instant
                in_convo = unsure = False
                command = owner is True and (CORRECTION.match(text) is not None or instant.is_side_request(text))
            if unsure and not ended:
                continue                                                       # judged on the whole phrase, when you pause
            if unsure:
                try:
                    in_convo, command = False, addressed(self._local(audio))
                except Exception:
                    log.exception("couldn't tell whether that was for me")
                if not command:
                    log.info("you were talking, but not to me")            # (what was said isn't kept)
            if rest is None and not in_convo and not command:
                continue
            if rest is not None and self.vid is not None and (owner is True or not self.vid.enrolled):
                self.vid.learn(emb)  # every request by name sharpens the voiceprint
            self.mode = "busy"
            if rest is None:
                # your voice, mid-conversation or clearly a request: no name needed
                log.info("heard my owner (%s, score %s)", "conversation" if in_convo else "request",
                         "too short" if score is None else round(score, 2))
                self._continue(start, strip_name=False, how="talk" if in_convo else "request")
                continue
            log.info("heard my name (%r)", text[:60])
            if len(re.findall(r"\w+", rest)) >= 2 or len(audio) > SR * 2:
                # "Junior, open Chrome...": the request has started - keep listening until you've finished
                self._continue(start, strip_name=True)
            else:
                self.hud.on_trigger(with_request=False)
                self.begin()

    def since(self) -> float:
        """Seconds since the two of us last spoke."""
        return max(0.0, time.time() - (self.convo_until - self.convo_seconds)) if self.convo_until else 1e6

    def _continue(self, start: int, strip_name: bool, how: str = "name"):
        """A request has begun: carry on recording from where the phrase started (nothing said meanwhile is lost)
        until you pause for end_of_speech_seconds."""
        with self._lock:
            items = [(f, loud) for i, f, loud in list(self.ring) if i >= start]
            trailing = 0
            for _, loud in reversed(items):
                if loud:
                    break
                trailing += 1
            self.buf = [f for f, _ in items]
            self.t0 = time.time() - len(self.buf) * FRAME / SR
            self.voiced = max(3, sum(1 for _, loud in items if loud))
            self.silent = trailing * FRAME / SR
            self._early = None
            self.follow_up = False
            self.how = how
            self.strip_name = strip_name
            self.no_speech_timeout = 7.0
            self.mode = "record"
        self.hud.set_state("listening")

    def _record_frame(self, frame, rms, speech: bool):
        with self._lock:
            self.buf.append(frame)
            elapsed = time.time() - self.t0
            self.hud.level(min(1.0, rms * 14))
            if elapsed < 0.3:  # ignore our own chime
                return
            if speech:
                self.voiced += 1
                self.silent = 0.0
            else:
                self.silent += FRAME / SR
            heard = self.voiced >= 3
            if heard and self.silent >= self.early_after and (self._early is None or self._early[0] != self.voiced):
                # a pause: probably the end. Start turning it into text now; if you go on talking, it's redone.
                # (Every pause costs one of the day's free recordings: with few left, only the finished request is sent.)
                from ..voice import stt_left
                self._early = (self.voiced, self._start_early(np.concatenate(self.buf)) if stt_left(self.cfg) > 25 else None)
            ready = self._early[1] if self._early and self._early[0] == self.voiced else None
            done = ((heard and ready is not None and ready.get("complete")) or (heard and self.silent >= self.end_silence) or elapsed >= self.max_request
                    or (not heard and elapsed >= self.no_speech_timeout))
            if not done:
                return
            self.mode = "busy"
            audio = np.concatenate(self.buf)
            follow, strip = self.follow_up, self.strip_name
            self.strip_name = False
            self.barging = False
            self._early = None
        self.hud.level(0.0)
        threading.Thread(target=self._finish, args=(audio, heard, follow, strip, ready), daemon=True).start()

    def _start_early(self, audio: np.ndarray) -> dict:
        box: dict = {"done": threading.Event()}

        def run():
            try:
                box["text"] = self._cloud(audio)
                from .. import instant
                words = find_trigger(box["text"])
                box["complete"] = instant.is_complete(words if words is not None else box["text"])
            except Exception as e:
                log.info("early transcript failed: %s", e)
            finally:
                box["done"].set()
        threading.Thread(target=run, name="early-stt", daemon=True).start()
        return box

    def _finish(self, audio: np.ndarray, heard: bool, follow_up: bool, strip_name: bool = False,
                early: dict | None = None):
        if not heard:
            self.hud.on_heard_nothing(follow_up)
            return
        chime(False)
        self.hud.set_state("thinking", "Understanding")
        self.unclear = False
        try:
            if early is not None:
                early["done"].wait(12)
            text = early["text"] if early and early.get("text") else self.transcribe(audio)
        except Exception as e:
            log.exception("transcription failed")
            self.hud.on_heard_error(str(e))
            return
        if strip_name:
            rest = find_trigger(text)
            text = rest if rest is not None else text
        if text.strip().lower() in HALLUCINATIONS or not text.strip():
            self.hud.on_heard_nothing(follow_up)
            return
        if self.unclear:                                 # better to ask again than to do something you never said
            self.hud.on_unclear(text)
            return
        if not self.hud.meant_for_me(text, self.how, self.since(), time.time() - self.others_at):
            log.info("you were talking, but not to me (%s)", self.how)          # (what was said isn't kept)
            self.hud.on_not_for_me()
            return
        self.keep_open()
        self.hud.on_heard(text)

    # ── speech to text ──
    def transcribe(self, audio: np.ndarray) -> str:
        try:
            return self._cloud(audio)
        except Exception as e:
            log.info("cloud speech-to-text unavailable (%s); using local Whisper", e)
        return self._local(audio)

    def _cloud(self, audio: np.ndarray) -> str:
        """Groq's Whisper. The audio is sent from memory; nothing is written to disk."""
        from ..voice import transcribe
        x = audio[: len(audio) // FRAME * FRAME].astype(np.float32).reshape(-1, FRAME) / 32768.0
        if not len(x) or float(np.sqrt((x ** 2).mean(axis=1)).max()) < 0.002:
            return ""                     # nothing but silence: no recording spent, and no words made up by the model
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(audio.astype(np.int16).tobytes())
        return transcribe(out.getvalue(), self.cfg)

    def _local(self, audio: np.ndarray) -> str:
        if self._whisper is None:
            self._whisper = self._model(self.local_model_name)
        # hand Whisper the samples directly: its file decoder breaks with newer PyAV versions
        samples = audio.astype(np.float32) / 32768.0
        from ..voice import tidy
        segments, _ = self._whisper.transcribe(samples, beam_size=2, vad_filter=True, condition_on_previous_text=False,
                                               initial_prompt="Junior, open Chrome. Set an alarm for 2:51 a.m. Write a note in Notepad.",
                                               language="en" if self.local_model_name.endswith(".en") else None)
        got = list(segments)
        size = sum(s.end - s.start for s in got) or 1
        self.unclear = bool(got) and sum(s.avg_logprob * (s.end - s.start) for s in got) / size < -0.85
        return tidy(" ".join(s.text.strip() for s in got))
