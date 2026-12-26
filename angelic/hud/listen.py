"""Angelic's ears: hands-free "Angelic ..." detection (offline), then recording until you stop talking.

How the trigger works: the microphone is watched for speech. Each short phrase you say is checked on this
laptop by a tiny offline Whisper model; nothing leaves the laptop at this stage. Only if the phrase starts with
"Angelic" (or "Hey Angelic", "Angelic Celestial Planetary AI") is it treated as a request: then it is transcribed properly (Groq's
free Whisper when a key is set, otherwise the local model) and handed to Angelic.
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
from .. import naming
from .speak import chime

log = logging.getLogger("angelic.listen")
SR = 16000
FRAME = 1280  # 80 ms
HALLUCINATIONS = {"", "you", "thank you.", "thank you", "thanks for watching!", "thanks for watching.", ".", "bye.",
                  "thank you for watching.", "subtitles by the amara.org community"}


# Said in YOUR voice, phrases that start like a request don't need "Angelic" first.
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

# In your voice but not after an answer and not starting like a request: is it said to Angelic?
# Judged on this laptop, on the whole phrase: what you say to other people never leaves it.
TO_ANGELIC = re.compile(r"\b(angelic|you|your|you'?re|yourself|u|ur)\b|\?\s*$", re.I)

# ... or about something he looks after: "the volume is too low", "my alarm didn't ring", "this chart looks wrong"
HIS_THINGS = re.compile(r"\b(?:the|my|this|that|these|those)\s+(?:\w+\s+){0,2}?(?:laptop|computer|pc|screen|volume|brightness|sound|music|songs?|video|charts?|alarms?|timers?|reminders?|files?|folders?|"
                        r"windows?|tabs?|browser|apps?|page|website|battery|wi-?fi|internet|keyboard|camera|guard|pdf|document|download|orb|panel|live mode)\b", re.I)


def addressed(text: str) -> bool:
    text = naming.into(text)
    return bool(COMMAND.match(text) or TO_ANGELIC.search(text) or HIS_THINGS.search(text))


# While Angelic is working, these (in YOUR voice) are heard without "Angelic" first: you're correcting or stopping it.
CORRECTION = re.compile(
    r"^\W*(?:(?:oh|ah|um|uh|hey|sorry|wait|no|nope|ok(?:ay)?)\W+)*"
    r"(no|nope|wait|stop|cancel|abort|halt|actually|sorry|i meant|i mean|not that|instead|hold on|hang on|"
    r"never ?mind|forget (?:it|that)|change|make it|rather|correction|my bad|wrong|that'?s wrong|not\b)", re.I)


# Said over Angelic while it talks: words that mean "stop talking / listen to me".
BARGE_WORDS = re.compile(r"\b(stop|wait|hold on|hang on|cancel|pause|silence|quiet|enough|angelic|no)\b", re.I)


KNOWS = "Angelic, open Chrome. Set an alarm for 2:51 a.m. Write a note in Notepad."        # how such things are written


def find_trigger(text: str) -> str | None:
    """If the phrase starts with Angelic (within its first 4 words), return what follows it; else None."""
    at = naming.find(text)
    return None if at is None else text[at[1]:].lstrip(" ,.!?").strip()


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


def loudness(audio: np.ndarray) -> float:
    """How loud the talking in it is, in dB below the loudest there is."""
    x = voice_part(audio).astype(np.float32) / 32768.0
    return 20 * float(np.log10(max(1e-6, np.sqrt((x ** 2).mean())))) if len(x) else -120.0


def unloop(text: str) -> str:
    """Given little sound, Whisper sometimes says the same thing over and over: only the first time counts."""
    said = [x.strip(" .!?,").lower() for x in re.split(r"(?<=[.!?])\s+", text)]
    if len(said) > 1 and len(set(said)) == 1:
        return re.split(r"(?<=[.!?])\s+", text)[0]
    at = [(m.group().lower(), m.start()) for m in re.finditer(r"[\w']+", text)]
    w = [x for x, _ in at]
    for i in range(len(w)):
        for p in range(1, (len(w) - i) // 2 + 1):
            rest = len(w) - i - p
            if rest >= (3 if p > 2 else 4 * p) and all(w[k] == w[k + p] for k in range(i, i + rest)):
                return text[:at[i + p][1]].strip()
    return text


def quick(model, audio: np.ndarray, hotwords: str = "", prompt: str = "", beam: int = 1) -> tuple[str, float]:
    """Whisper on a short piece of sound: (the words, how sure it is). Whisper always works through 30 seconds, mostly silence that was
    added; given only what was said it needs a tenth of the time (this laptop, tiny: 1.1-2 s -> 0.1-0.4 s; base: 3-4.8 -> 0.3-1.7)."""
    x = audio.astype(np.float32) / (32768.0 if audio.dtype == np.int16 else 1.0)
    try:
        from faster_whisper.tokenizer import Tokenizer
        if not hasattr(model, "feature_extractor") or len(x) > SR * 27:
            raise ValueError("as a whole")
        n = int(max(len(x) / SR + 1.0, 2.0) * 100)                     # its pictures of sound: 10 ms each, and it wants a little silence after
        feats = model.feature_extractor(np.pad(x, (0, n * 160 - len(x))))[:, :n]
        tok = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe", language="en")
        ask = model.get_prompt(tok, tok.encode(" " + prompt) if prompt else [], without_timestamps=True, hotwords=hotwords or None)
        most = min(448, 2 * (len(ask) + int(6 * len(x) / SR) + 10))      # (it counts double) nobody says more than 6 pieces of words a second
        got = model.model.generate(model.encode(feats), [ask], beam_size=beam, max_length=most, return_scores=True, return_no_speech_prob=True)[0]
        return ("" if got.no_speech_prob > 0.7 else unloop(tok.decode(got.sequences_ids[0]).strip())), float(got.scores[0]) * len(got.sequences_ids[0]) / (len(got.sequences_ids[0]) + 1)
    except Exception as e:
        if hasattr(model, "feature_extractor") and str(e) != "as a whole":
            log.debug("the quick way failed (%s): the usual one", e)
    segs, _ = model.transcribe(x, beam_size=beam, language="en", without_timestamps=True, condition_on_previous_text=False, hotwords=hotwords or None,
                               **({"initial_prompt": prompt} if prompt else {}))
    segs = [g for g in segs if getattr(g, "no_speech_prob", 0) < 0.7]
    size = sum(getattr(g, "end", 1) - getattr(g, "start", 0) for g in segs) or 1
    return (" ".join(g.text.strip() for g in segs).strip(),
            sum(getattr(g, "avg_logprob", 0) * (getattr(g, "end", 1) - getattr(g, "start", 0)) for g in segs) / size)


class Captions:
    """One phrase being written down while it is said. What is settled (up to a pause) stays; only the last few seconds are heard again."""
    LONG = 5 * SR // FRAME

    def __init__(self):
        self.pause = 0.1
        self.begin(None)

    def begin(self, utt):
        self.utt, self.at, self.kept, self.seen = utt, 0, "", 0

    def read(self, frames: list, loud: list, words) -> str:
        n = len(frames)
        if n - self.at > self.LONG:
            cut = self._gap(loud, n)
            if cut is None and n - self.at > 2 * self.LONG:
                cut = n                                                    # no pause for ten seconds: it can't be helped
            if cut is not None:
                self.kept = f"{self.kept} {words(np.concatenate(frames[self.at:cut]))}".strip()
                self.at = cut
        if n - self.at < 4:
            return self.kept
        piece = words(np.concatenate(frames[self.at:])).rstrip(" .\u2026")    # it isn't over: no full stop
        return f"{self.kept} {'' if piece.lower() + '.' in HALLUCINATIONS and self.kept else piece}".strip()

    def _gap(self, loud: list, n: int) -> int | None:
        """The middle of the last pause, at least half a second ago."""
        quiet = 0
        for i in range(min(n, len(loud)) - 6, self.at + 12, -1):
            quiet = 0 if loud[i] else quiet + 1
            if quiet == 2:
                return i + 1
        return None


class Listener:
    # talking over me: how much of your voice before I go nearly silent, and before I hold (x 80 ms)
    DUCK = 3
    _tiny = threading.Lock()
    echo = None                                   # takes my own voice out of the microphone's sound (echo.py), when I know what I play
    wary, rest, ring = 1.0, 0, ()
    b_stage, b_run, b_quiet, b_start, b_sent, b_sure = 0, 0, 0, None, False, False
    checking, shown, utt, cloud_off = None, "", 0, 0.0

    mic_off = False                 # True: not allowed at the setup

    def __init__(self, hud, cfg: dict):
        h = cfg.get("hud", {})
        self.hud = hud
        self.cfg = cfg
        self.mic_off = (cfg.get("allowed") or {}).get("microphone") is False
        self.wake_enabled = bool(h.get("voice_trigger", True)) and (cfg.get("allowed") or {}).get("microphone") is not False
        if h.get("debug_listen"):
            log.setLevel(logging.DEBUG)
        self.local_model_name = h.get("local_speech_model", "base.en")
        self.trigger_model_name = h.get("trigger_model", "tiny.en")
        self.mic_ok = False
        self.mode = "off"          # off | wake | live | record | barge | busy
        self.live_to = None                   # live mode (live.py) when it is on: what you say goes straight there
        self.live_at = 0.0                    # when your voice was last recognised for sure in live mode
        self.live_pause = max(3, round(float((h.get("live") or {}).get("end_of_speech_seconds", 0.55)) * SR / FRAME))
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
        self.usual_db: float | None = None    # how loud you are when you talk to me by name
        self.others_at = 0.0                  # when somebody else was last heard talking in the room
        self.told_at = -1e9                   # when I last said that I heard my name in another voice
        self.convo_until = 0.0                # until then, you can keep talking without saying "Angelic"
        self.cap: list[np.ndarray] | None = None
        self.ring: collections.deque = collections.deque(maxlen=400)   # last ~32 s of audio: (index, frame, loud)
        self._tiny = threading.Lock()         # the small model does one thing at a time
        self.who: tuple | None = None         # (start of the phrase, is it you, score): judged while you still talk
        from .echo import Echo, Reference
        ref = getattr(getattr(hud, "speaker", None), "reference", None)
        if isinstance(ref, Reference):
            self.echo = Echo(ref)
        self.fidx = 0
        self.seg_start = 0
        self.strip_name = False
        self.guest, self.guest_until = "", 0.0          # a guest I know is talking to me (guests.py), and until when without my name
        self.how = "mic"                      # what made me listen: "name", "mic", "over", "talk" or "request" (forme.py)
        self.name_only = False                # you asked me to answer only to my name
        self.live_words = bool(h.get("live_words", True))
        self.end_silence = float(h.get("end_of_speech_seconds", 1.4))  # pause that means "I've finished"
        self.early_after = min(0.7, self.end_silence)     # ...and after this much, start transcribing already
        self.max_request = float(h.get("max_request_seconds", 40))
        self.use_vad = bool(h.get("vad", True))           # Silero speech detection (else loudness)
        self.vad = None
        self._lost = False                                # frames of the microphone were dropped
        self.speech_prev = False
        self.barge_in = bool(h.get("barge_in", True))     # your voice interrupts me while I'm talking
        # ~0.9 s of your speech: the voiceprint needs that much to tell you from my own voice (measured: mine
        # scores 0.02-0.09, yours 0.52-0.67, threshold 0.5)
        self.barge_frames = int(h.get("barge_in_frames", 11))
        self.barging = False                              # I stopped talking because you did: recording you
        self.barge_q: queue.Queue = queue.Queue(maxsize=1)
        self.claps, self.clap_mode = None, "off"          # claps.py: "also" = two claps wake me too, "only" = nothing else does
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
        """Your words while you say them, about twice a second, from the small model on this laptop: from half a second into the phrase,
        before it is settled whether it is for me (then only in your voice, see _yours_to_see). Only for show: what I act on is the
        exact transcript at the end, which takes their place."""
        view = Captions()
        while True:
            time.sleep(view.pause)
            try:
                self._live_once(view)
            except Exception:
                log.exception("live words failed")
                view.pause = 2.0

    def _live_once(self, view: "Captions"):
        view.pause = 0.08
        if self._trigger is None:
            return
        with self._lock:
            sure = self.mode == "record"
            if sure:
                utt, frames, early = self.utt, list(self.buf), self._early
                loud = [x for _, _, x in list(self.ring)[-len(frames):]] if frames else []
                voiced = self.voiced
            else:
                seg = self.seg if self.mode == "wake" else None
                utt, frames, early = self.seg_start, list(seg or ()), None
                loud, voiced = [x for _, _, x in list(self.ring)[-len(frames):]] if frames else [], self.seg_voiced
        if not frames:
            if self.shown and self.mode == "wake" and self.checking is None:
                self._show("")                                 # it wasn't for me after all
            return
        if utt != view.utt:
            view.begin(utt)
        if voiced < 4 or voiced == view.seen:
            return
        view.seen, t = voiced, time.perf_counter()
        exact = early and early[0] == voiced and early[1] and early[1].get("text")     # the exact words of everything up to your pause
        text = exact or view.read(frames, loud, lambda a: self._tiny_words(a)[0])
        if sure:
            if self.strip_name:
                rest = find_trigger(text)
                text = rest if rest is not None else text
        elif not self._yours_to_see(text, utt, frames, voiced):
            return
        if (self.mode == "record" if sure else self.mode in ("wake", "record", "busy")) and text.lower() not in HALLUCINATIONS:
            self._show(text)
        view.pause = max(0.35, 1.5 * (time.perf_counter() - t))        # never more than two fifths of one core's time

    def _show(self, text: str):
        if text != self.shown:
            self.shown = text
            self.hud.on_words(text)

    def _tiny_words(self, audio: np.ndarray, hotwords: str = "Angelic") -> tuple[str, float]:
        with self._tiny:
            return quick(self._trigger, audio, naming.out(hotwords))

    def _yours_to_see(self, text: str, start: int, frames: list, voiced: int) -> bool:
        """It isn't settled yet that this is for me. Shown already if it is you and it looks like it; what others say never is."""
        if self.claps_only and self.hud.busy is not True:
            return False
        if self.only_my_voice and self.vid is not None and self.vid.enrolled:
            if self.who is None or self.who[0] != start or self.who[1] is False and voiced >= self.who[3] + 8:
                if voiced < 8:
                    return False
                try:
                    score = self.vid.is_owner(voice_part(np.concatenate(frames)))[1]
                except Exception:
                    return False
                # so little speech scores lower than a whole phrase does: seen from a little under the mark, acted on only above it
                self.who = (start, score is not None and score >= getattr(self.vid, "threshold", 0.4) - 0.08, score, voiced)
            if not self.who[1]:
                return False
        if find_trigger(text) is not None:
            return True
        if self.hud.busy is True:
            return CORRECTION.match(text) is not None or not self.name_only and COMMAND.match(text) is not None and time.time() - self.others_at > 20
        if self.name_only:
            return False
        return time.time() < self.convo_until and time.time() - self.others_at > 20 or self.commands_without_name and COMMAND.match(text) is not None

    def _model(self, name: str):
        from faster_whisper import WhisperModel
        kw = dict(device="cpu", compute_type="int8", cpu_threads=1 if name == self.trigger_model_name else 2,      # (the small one runs while you talk)
                  download_root=str(DATA / "models"))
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
        self._open_mic(sd)
        if not self.mic_ok:
            self._mic_told = True
            self.hud.say("I can't reach the microphone. Check Windows Settings, Privacy, Microphone. I keep trying, and you can type meanwhile.")
        self.mode = "wake"
        self.hud.config_changed()
        from .. import instant, voice  # noqa: F401 - now: loaded in the middle of your first request they kept the ears waiting for two seconds
        while True:
            try:
                item = self.q.get(timeout=1.0)         # (the frame, when it ended); a test may feed plain frames
            except queue.Empty:
                self._mind_mic(sd)
                continue
            try:
                self._process(*item if isinstance(item, tuple) else (item,))
            except Exception:
                log.exception("audio processing error")

    # ── a microphone that goes away (unplugged headset, a sleep, another program) and comes back ──
    def allow_mic(self) -> None:
        """The owner pressed the microphone or switched the listening on: now it may be opened."""
        if self.mic_off:
            import sounddevice as sd
            self.mic_off = False
            self._open_mic(sd)

    def _open_mic(self, sd) -> None:
        old, self._stream = getattr(self, "_stream", None), None
        if self.mic_off:                               # not allowed at the setup: it isn't even opened
            self.mic_ok = False
            return
        if old is not None:
            try:
                old.close()
            except Exception as e:
                log.debug("closing the old microphone: %s", e)
        try:
            self._stream = sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=FRAME, callback=self._cb)
            self._stream.start()
            self.mic_ok, self._heard_at = True, time.monotonic()
        except Exception as e:
            self.mic_ok = False
            log.log(logging.DEBUG if getattr(self, "_mic_tries", 0) else logging.ERROR, "microphone unavailable: %s", e)

    def _mind_mic(self, sd) -> None:
        """No sound has come in for a second. Four seconds: the microphone is gone. Open it again, soon at first, then every minute."""
        now = time.monotonic()
        if self.mic_ok and now - self._heard_at < 4 or getattr(self, "test_feed", False):
            return
        if self.mic_ok:
            self.mic_ok, self._mic_tries, self._mic_next = False, 0, now
            log.warning("the microphone stopped")
            self._reset_segment()
            if self.mode == "record":
                self.hud.on_heard_nothing(True)
        if now < getattr(self, "_mic_next", 0.0):
            return
        self._mic_tries = tries = getattr(self, "_mic_tries", 0) + 1
        if tries > 1 and not self._speaking():          # the list of devices is only read when the sound system starts; restarting that would cut off my voice
            try:
                sd._terminate()
                sd._initialize()
            except Exception as e:
                log.debug("restarting the sound system: %s", e)
        self._open_mic(sd)
        if self.mic_ok:
            log.info("the microphone is back (try %d)", tries)
            if self.mode not in ("busy", "barge"):
                self.mode = self.home()
            if getattr(self, "_mic_told", False):
                self._mic_told = False
                self.hud.say("I can hear you again.")
        else:
            self._mic_next = time.monotonic() + (1, 2, 5, 10, 30)[min(tries, 5) - 1] if tries < 8 else time.monotonic() + 60
            if tries == 3 and not getattr(self, "_mic_told", False):
                self._mic_told = True
                self.hud.say("I've lost the microphone, so I can't hear you. Plug it in again or check Windows' sound settings: I keep trying. You can type meanwhile.")
        self.hud.config_changed()

    def _speaking(self) -> bool:
        s = getattr(self.hud, "speaker", None)
        return any(bool(v() if callable(v) else v) for v in (getattr(s, k, False) for k in ("speaking", "busy", "playing")))

    def _cb(self, indata, frames, t, status):
        self._heard_at = time.monotonic()
        if getattr(self, "test_feed", False):
            return  # a debug test is feeding audio instead of the microphone
        try:
            self.q.put_nowait((indata[:, 0].copy(), time.perf_counter()))
        except queue.Full:
            self._lost = True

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
            self._lost = True
            self.buf: list[np.ndarray] = []
            self.t0 = time.time()
            self.utt, self.shown = -self.fidx - 1, ""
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

    def home(self) -> str:
        """How I listen when nothing else is going on."""
        return "live" if self.live_to is not None and self.live_to.on else "wake"

    def cancel(self):
        if self.mode == "record":
            self._reset_segment()
            self.mode = self.home()

    def go_live(self):
        self._reset_segment()
        self.mode = self.home()

    def leave_live(self):
        if self.mode == "live":
            self._reset_segment()
            self.mode = "wake"

    def _clapped(self, ago: float):
        """They clapped: I listen, as if they had pressed the microphone button. What they began to say right after it isn't lost."""
        since = [(f, loud) for _, f, loud in list(self.ring)[-max(1, int(ago * SR / FRAME)):]]
        self._reset_segment()
        with self._lock:
            self.buf = [f for f, _ in since]
            self.t0 = time.time()
            self.utt, self.shown = -self.fidx - 1, ""
            self.voiced = sum(loud for _, loud in since)
            self.silent, self._early, self.follow_up, self.how, self.strip_name = 0.0, None, False, "mic", False
            self.no_speech_timeout = 7.0
            self.mode = "record"
        chime(True)
        self.hud.set_state("listening")

    @property
    def claps_only(self) -> bool:
        return self.clap_mode == "only" and self.claps is not None

    def keep_open(self):
        """We are talking (by voice or typing): for a while everything you say is for me, without my name."""
        if self.convo_seconds > 0:
            self.convo_until = time.time() + self.convo_seconds

    def after_reply(self) -> bool:
        """After a spoken answer: keep the conversation open. Returns True if it started a recording."""
        if self.claps_only:
            self.resume()
            return False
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
        if self.mode == self.home():
            return          # I'm listening already: what you have begun to say isn't thrown away
        if self.mic_ok:
            start = self.b_start if self.mode == "barge" and self.b_run >= 2 else None
            self._reset_segment()
            if start is not None:                           # I had just finished when you began: nothing you said is lost
                items = [(f, x) for i, f, x in list(self.ring) if i >= start]
                self.seg, self.seg_start = [f for f, _ in items], start
                self.seg_voiced, self.seg_silent = sum(x for _, x in items), self.b_quiet
            if self.b_stage:
                self._mouth("resume")
            self._reset_barge()
            self.mode = self.home()

    def barge(self):
        """I'm about to talk: listen for YOUR voice only, so you can interrupt me (my own voice is ignored).
        Needs your voiceprint: it's what tells your voice from mine coming out of the speakers."""
        enrolled = self.vid is not None and self.vid.enrolled
        if not (self.mic_ok and self.barge_in and enrolled and self.hud.wake_allowed_while_speaking()):
            self.pause()
            return
        self._reset_barge()
        self.b_sure = False
        self.wary = max(1.0, self.wary * 0.8)
        self.mode = "barge"

    def _reset_barge(self):
        self.b_start = None
        self.b_run = 0
        self.b_quiet = 0
        self.b_sent = False
        self.b_emb = None
        self.b_score = None                               # how much the voice over mine is like yours
        self.b_stage = 0                                  # 1: I've gone nearly silent, 2: I hold until I know who that is

    def _mouth(self, what: str, *a):
        """My own voice, now: "duck", "pause", "resume" (when the speaker can)."""
        do = getattr(getattr(self.hud, "speaker", None), what, None)
        if callable(do):
            try:
                do(*a)
            except Exception:
                log.exception("couldn't %s my voice", what)

    # ── per-frame work ──
    def _reset_segment(self):
        self.pre = collections.deque(maxlen=4)
        self.seg: list[np.ndarray] | None = None
        self.seg_voiced = 0
        self.seg_silent = 0
        self.run = 0
        self.peeked = 0
        self.lv = 0                                       # live mode: is this phrase yours? 0 not known yet, 1 yes, 2 no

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

    def _process(self, frame: np.ndarray, when: float | None = None):
        heard = raw = frame
        if self.echo is not None and self.cap is None:
            if self._lost:
                self._lost = False
                self.echo.lost()
            left = self.echo.clean(frame, when or time.perf_counter())
            if self.echo.active and self.echo.found:
                frame = (np.clip(left, -1, 1) * 32767).astype(np.int16)
                heard = (np.clip(self.echo.sharp, -1, 1) * 32767).astype(np.int16)
        rms = float(np.sqrt(np.mean((frame.astype(np.float32) / 32768.0) ** 2)))
        self.stats["frames"] += 1
        self.stats["peak"] = max(self.stats["peak"] * 0.999, rms)
        self.fidx += 1
        threshold = max(self.noise * 3.0, 0.010)
        speech = self._is_speech(heard, rms, threshold)
        clapped = self.claps.feed(raw) if self.claps is not None else None
        self.ring.append((self.fidx, frame, speech))
        if self.cap is not None:
            self.cap.append(frame)
            self.hud.level(min(1.0, rms * 14))
        elif self.mode == "wake":
            if clapped is not None and self.wake_enabled and self.hud.wake_allowed():
                self._clapped(clapped)
            else:
                self._wake_frame(frame, rms, speech)
        elif self.mode == "record":
            self._record_frame(frame, rms, speech)
        elif self.mode == "barge":
            self._barge_frame(speech)
        elif self.mode == "live":
            self._live_frame(frame, rms, speech)

    # ── live mode (live.py) ──
    def _live_frame(self, frame, rms, speech: bool):
        """What you say goes to the live model while you are still saying it, from the moment the voiceprint knows that it is you. What anybody
        else says never leaves the laptop."""
        to = self.live_to
        if to is None or not to.on:
            self.leave_live()
            return
        if not self.wake_enabled or self.vid is None or not self.vid.enrolled:
            self._reset_segment()
            return
        if self.seg is None:
            self.noise = 0.98 * self.noise + 0.02 * min(rms, 0.05)
            self.pre.append(frame)
            self.run = self.run + 1 if speech else 0
            if self.run >= 2:
                self.seg, self.seg_start = list(self.pre), self.fidx - len(self.pre) + 1
                self.seg_voiced, self.seg_silent = self.run, 0
                to.someone()
            return
        self.seg.append(frame)
        self.seg_voiced += speech
        self.seg_silent = 0 if speech else self.seg_silent + 1
        if self.lv == 0 and speech and self.seg_voiced in (9, 13, 18, 26, 38):
            self._live_judge(final=False)
        elif self.lv == 1:
            to.audio(frame)
            self.hud.level(min(1.0, rms * 14))
        if self.seg_silent == 3 and self.seg_voiced <= 16:
            threading.Thread(target=self._live_stop, args=(np.concatenate(self.seg), to), name="live-stop", daemon=True).start()
        if self.seg_silent >= self.live_pause or len(self.seg) * FRAME / SR >= 45:
            if self.lv == 0 and self.seg_voiced >= 3:
                self._live_judge(final=True)
            if self.lv == 1:
                self.hud.level(0.0)
                to.finish()
            self._reset_segment()

    def _live_judge(self, final: bool):
        """Is it you? A word too short for the voiceprint ("yes", "that one") counts while the two of us are talking and nobody else is."""
        part = self.seg if len(self.seg) < 26 else self.seg[-22:]
        try:
            owner, score, _ = self.vid.is_owner(voice_part(np.concatenate(part)))
        except Exception:
            log.exception("voice ID failed in live mode")
            return
        now = time.time()
        talking = now - self.live_at < 40 and now - self.others_at > 12
        if owner is True or final and talking and self.seg_voiced < 10 and (score is None or score >= 0.2):
            if owner is True:
                self.live_at = now
            self.lv = 1
            self.live_to.begin(list(self.seg))
        elif final:
            if score is not None and score < 0.3 and self.seg_voiced >= 10:
                self.others_at = now
            log.info("live: a voice that isn't yours, or too short to tell (score %s): not sent", None if score is None else round(score, 2))

    def _live_stop(self, audio: np.ndarray, to):
        """"Stop!" while his hands are at work, and "stop live": heard here, on the laptop, so they work whatever the line does."""
        from ..live import HALT, OFF_WORD
        try:
            words = self._tiny_words(audio, "Angelic stop live wait pause silence turn it off")[0] if self._trigger is not None else ""
            if OFF_WORD.search(words) and to.on:
                log.info("live: you said stop live")
                self.hud._quick_reply(to.end("you asked"), True)
            elif HALT.search(words) and to.working():
                log.info("live: you said stop")
                to.halt()
        except Exception:
            log.exception("live: couldn't check for a stop")

    def _live_over(self, start: int):
        """You talked over me in live mode: your words go on to the live model from the first one."""
        with self._lock:
            items = [(f, loud) for i, f, loud in list(self.ring) if i >= start]
            self._reset_segment()
            self._reset_barge()
            self.seg, self.seg_start, self.lv = [f for f, _ in items], start, 1
            self.seg_voiced = max(3, sum(1 for _, loud in items if loud))
            self.seg_silent = next((n for n, (_, loud) in enumerate(reversed(items)) if loud), 0)
            self.barging, self.live_at = False, time.time()
            self.live_to.begin(list(self.seg))
            self.mode = "live"

    # ── talking over me ──
    def _barge_frame(self, speech: bool):
        """Two steps. First, within a quarter of a second of somebody else's voice, I go nearly silent, and soon after I hold: that costs
        nothing if it was a cough. Then _barge_checker finds out who it is, and I stop for good or go on where I was."""
        singing = getattr(self.hud, "singing", False) is True
        e = self.echo
        sure = e is not None and e.ready and not singing    # can I trust what is left after my own voice is taken out?
        clear = False
        if sure and speech and e.active:                    # louder than what may still be left of it? (less so while the room is new)
            most = (0.35 if e.learned > 25 else 0.7) * self.wary * (e.own + 0.002)
            speech, clear = e.left > max(0.004, most), e.left > max(0.012, 3 * most)
        if self.b_start is not None and self.b_sure != sure:
            if self.b_sure and e is not None and not singing and e.since <= 12:
                return                                      # my next sentence has just begun: a moment, until it is found in the sound
            if sure:                                        # what came before was perhaps my own voice: it doesn't count
                self.b_start = None
                self.b_run = self.b_quiet = 0
            self.b_sure = sure
        if speech:
            if self.b_start is None:
                self.b_start, self.b_sure = self.fidx - (3 if sure else 1), sure       # keep a little before it, so the first word isn't clipped
            self.b_run += 2 if clear and not self.b_run else 1         # beyond doubt: a twelfth of a second sooner
            self.b_quiet = 0
            if sure and not self.b_stage and self.fidx >= self.rest and self.b_run >= self.DUCK:
                self.b_stage = 1                            # a little quieter only: it may be anybody in the room
                self._mouth("duck", True)
            if self.b_run >= (7 if self.b_stage == 2 else self.barge_frames) and self.fidx - self.b_start >= 10 and not self.b_sent:
                self._send_barge()                  # a longer stretch of talking
            return
        if self.b_start is None:
            return
        self.b_quiet += 1
        if self.b_quiet == 4 and self.b_run >= 3 and not self.b_sent:
            self._send_barge()                      # a short word, then quiet: "stop!", "wait!"
        if self.b_quiet > (2 if self.b_run < 3 else 4) and not self.b_sent:
            if self.b_stage:
                self._mouth("resume")
            self._reset_barge()

    def _send_barge(self):
        try:
            self.barge_q.put_nowait((self._said_over(self.b_start), self.b_start))
            self.b_sent = True
        except queue.Full:
            pass

    def _said_over(self, start: int) -> np.ndarray:
        need = int(0.85 * SR / FRAME) + 1           # the voiceprint needs about 0.8 s of audio
        first = min(start, self.fidx - need + 1)
        return np.concatenate([f for i, f, _ in list(self.ring) if i >= first] or [np.zeros(FRAME, np.int16)])

    def _barge_checker(self):
        """Is the voice talking over me yours (not my own voice from the speakers, not someone else)?
        Yes if the voiceprint says so; or, for a short word the voiceprint can't judge, if the offline model
        hears a control word ("stop", "wait", "Angelic"...) in a voice that isn't clearly mine - stricter when I'm
        saying that very word myself right now."""
        while True:
            audio, start = self.barge_q.get()
            if self.mode != "barge":
                continue
            yours, unsure, why = self._judge(audio)
            if not yours and unsure and (self.b_score or 0) >= 0.3 and self.b_stage == 1 and self.mode == "barge":      # it sounds like you: now I hold
                self.b_stage = 2
                self._mouth("pause")
            for _ in range(3):                      # I'm silent and it is nearly you: a little more of it will tell
                if yours or not unsure or not self.b_stage or self.b_quiet > 8 or self.mode != "barge":
                    break
                time.sleep(0.25)
                yours, unsure, why = self._judge(self._said_over(start))
            if self.mode != "barge":
                continue
            guest = None if (self.b_score or 0) >= getattr(self.vid, "threshold", 0.4) else self._guest(self.b_emb, self.b_score, yours)
            if guest and yours and not (getattr(self.hud, "_with_guest", False) is True or time.time() < self.guest_until):
                yours = False                       # a guest saying "Angelic" or "stop" doesn't end what I'm doing for you
                log.info("a guest spoke while I was talking to you (score %.2f)", guest[1])
            elif guest and (yours or self.b_run >= 6) and time.time() < self.guest_until:
                log.info("a guest talked over me (score %.2f, yours %.2f): listening to them", guest[1], self.b_score or 0)
                self.barging, self.guest = True, guest[0]
                self.hud.on_barge_in()
                self._continue(start, strip_name=yours, how="guest")
                continue
            if not yours:
                log.info("somebody or something else while I talk (%s): I go on%s", why.split(", heard")[0], ["", " (had gone quieter)", " (had stopped for a moment)"][self.b_stage])
                if self.b_stage:                    # a needless pause: for a while it takes more to make me hold
                    self.wary = min(3.0, self.wary * 1.4)
                    self.rest = self.fidx + int((12 if unsure else 50) * self.wary ** 2)       # other people are talking: their next words don't lower my voice
                    self._mouth("resume")
                self._reset_barge()
                continue
            log.info("you talked over me (%s): stopping and listening", why)
            self.barging, self.wary = True, 1.0
            self.hud.on_barge_in()
            if self.home() == "live":
                self._live_over(start)
                continue
            self._continue(start, strip_name=False, how="over")

    def _judge(self, audio: np.ndarray) -> tuple[bool, bool, str]:
        """(is it you talking to me, could it still turn out to be, why)."""
        owner, score, emb = None, None, None
        try:
            owner, score, emb = self.vid.is_owner(voice_part(audio))
        except Exception:
            log.exception("voice ID failed during barge-in")
        self.b_score, self.b_emb = score, emb
        singing = getattr(self.hud, "singing", False) is True       # people sing along and talk to each other during a song
        yours = owner is True and not singing
        why = f"voice score {score:.2f}" if score is not None else "voice score n/a"
        held, short, text = self.b_stage > 0, self.b_run < 10, ""     # held: something louder than what is left of my own voice made me wait
        if not yours and self._trigger is not None:
            try:
                text = self._tiny_words(audio, "Angelic stop wait")[0]
            except Exception:
                log.exception("barge-in word check failed")
                text = ""
            ctrl = BARGE_WORDS.search(naming.into(text))
            if singing and ctrl and ctrl.group(1).lower() in ("no", "enough"):       # words people sing
                ctrl = None
            if ctrl:
                word = ctrl.group(1).lower()
                mine = word in (self.hud.now_saying() or "").lower() and not (held and not self._i_said(word, len(audio)))
                need = 0.4 if mine else 0.2       # my own voice scores ~0.05
                yours = score is None and not mine or (score is not None and score >= need)
                if held and short and not mine and word not in ("no", "enough"):
                    yours = True                  # one word is too short for the voiceprint (a "stop!" scores 0.1): better to stop once too often
                why += f", heard {text[:30]!r}" + (" (a word I'm saying too)" if mine else "")
        return yours, not singing and (score is not None and score >= 0.2 or held and short and len(text) > 1), why

    def _i_said(self, word: str, n: int) -> bool:
        """Did I say that word myself in the last n samples? Listened to what I played, not guessed from the text of my answer."""
        x = self.echo.played(n) if self.echo is not None else None
        if x is None:
            return True
        return float(np.abs(x).max()) > 0.01 and re.search(rf"\b{re.escape(word)}\b", self._tiny_words(x, "Angelic stop wait")[0], re.I) is not None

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
        if self.seg_voiced >= (24 if self.peeked else 12) and self.peeked < 2:       # 1 s of talking, and at 2 s: is it for me?
            try:
                self.checks.put_nowait((np.concatenate(self.seg), self.seg_start, False))
                self.peeked += 1
            except queue.Full:
                pass
        if self.seg_silent >= 8 or length >= 10:  # 0.64 s pause, or 10 s of talking
            seg, voiced = self.seg, self.seg_voiced
            self._reset_segment()
            log.debug("phrase ended: %.1fs, %d loud frames, noise %.4f", length, voiced, self.noise)
            self.stats["phrases"] += 1
            if voiced >= 4 and length >= 0.45:
                try:
                    self.checking = self.seg_start                  # your words stay on the screen until this is settled
                    self.checks.put_nowait((np.concatenate(seg), self.seg_start, True))
                except queue.Full:
                    self.checking = None
                    log.debug("still checking the previous phrase; skipped")

    def _far(self, audio: np.ndarray) -> bool:
        """Much quieter than when you talk to me: said across the room or in the next one, so without my name it isn't for me."""
        db = loudness(audio)
        return db < max(-58.0, (self.usual_db if self.usual_db is not None else -40.0) - 15)

    def _guest(self, emb, score: float | None, named: bool) -> tuple[str, float] | None:
        """The guest this is, if any. Less is asked for when they are talking with me already, or said my name."""
        find = getattr(getattr(self.hud, "guests", None), "match", None)
        return find(emb, score, named or time.time() < self.guest_until) if find and emb is not None else None

    def _checker(self):
        ended = False
        while True:
            if ended:
                self.checking = None
            audio, start, ended = self.checks.get()
            if self.mode != "wake" or not self.hud.wake_allowed():
                log.debug("phrase ignored (mode %s, state %s, busy %s)", self.mode, self.hud.state, self.hud.busy)
                continue
            if self.claps_only and not self.hud.busy:             # only a clap wakes me: what is said before one isn't even turned into words
                continue
            try:
                # hotwords nudges the model towards hearing the name (tested: 1/6 -> 5/6 caught over the air)
                text = self._tiny_words(audio[: SR * 2])[0]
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
            known = self._guest(emb, score, rest is not None)
            if known:                                       # somebody you let me know: they can talk with me, nothing more
                if self.hud.busy and ended and time.time() < self.guest_until:
                    until = time.time() + 6                 # my own last sentence is just ending
                    while self.hud.busy and time.time() < until:
                        time.sleep(0.1)
                if self.hud.busy:
                    if ended:
                        log.info("a guest spoke while I was busy (score %.2f): not answered", known[1])
                    continue
                if rest is None and (time.time() > self.guest_until or self._far(audio)):
                    if not ended:
                        continue                            # judged on the whole phrase
                    try:                                    # the small model misses my name in voices it isn't used to: the better one listens too
                        rest = find_trigger(self._local(audio))
                    except Exception:
                        log.exception("couldn't tell whether a guest meant me")
                    if rest is None:                        # (children talk all day: without my name it isn't for me)
                        log.info("a guest spoke, but not to me (score %.2f, %.0f dB)", known[1], loudness(audio))
                        continue
                self.hud.guests.sharpen(known[0], emb, known[1])
                log.info("a guest is talking to me (score %.2f, yours %s)", known[1], None if score is None else round(score, 2))
                self.guest, self.mode = known[0], "busy"
                self._continue(start, strip_name=rest is not None, how="guest")
                continue
            if owner is False and self.only_my_voice:
                if rest is not None:
                    log.info("heard my name, but not in my owner's voice (score %.2f): ignored", score)
                    if time.time() - self.told_at > 600:
                        self.told_at = time.time()
                        self.hud.on_other_voice()
                elif time.time() < self.convo_until:
                    near = getattr(getattr(self.hud, "guests", None), "nearest", lambda e: None)(emb)
                    log.info("another voice (score %.2f%s) while we talk: ignored", score, "" if near is None else f", nearest guest {near:.2f}")
                continue
            if rest is None and self.name_only and not self.hud.busy:
                continue
            if owner is True and rest is not None:
                db = loudness(audio)
                self.usual_db = db if self.usual_db is None else 0.8 * self.usual_db + 0.2 * db
            elif owner is True and self._far(audio) and not re.search(r"\b(?:stop|cancel|wait)\b", text, re.I):
                if ended:
                    log.info("you were talking far from me (%.0f dB): not to me", loudness(audio))
                continue
            talking = time.time() < self.convo_until
            # a word too short to judge ("yes") counts while we talk; it never allows anything: that needs a voice I can check (_finish) or a click
            in_convo = talking and (owner is True or score is None and self.vid is not None and self.vid.enrolled)
            command = owner is True and self.commands_without_name and COMMAND.match(text) is not None
            unsure = owner is True and self.commands_without_name and not command and rest is None and len(re.findall(r"\w+", text)) >= 2 \
                and (not in_convo or time.time() - self.others_at < 20 or self.since() > 60)          # you may be talking to somebody else
            if self.hud.busy:
                # mid-task, only "Angelic ..." or a clear correction ("no wait, I meant...", "stop") interrupts,
                # so chatting with someone else in the room doesn't cancel the work
                from .. import instant
                in_convo = unsure = False
                command = owner is True and (CORRECTION.match(text) is not None or instant.is_side_request(text))
                if owner is True and not command and self.commands_without_name and not self.name_only and time.time() - self.others_at > 20:
                    # nobody else has been talking here: what you ask or tell me now is an extra request, not chatter
                    if COMMAND.match(text) and len(re.findall(r"\w+", text)) >= 2:
                        command = True
                    elif ended and len(re.findall(r"\w+", text)) >= 3:
                        try:
                            command = addressed(self._local(audio))
                        except Exception:
                            log.exception("couldn't tell whether that was for me")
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
            if rest is not None and self.vid is not None and owner is True:
                self.vid.learn(emb)  # sharpen an already-enrolled owner's voiceprint (never silently auto-enroll strangers)
            self.mode = "busy"
            if rest is None:
                # your voice, mid-conversation or clearly a request: no name needed
                log.info("heard my owner (%s, score %s)", "conversation" if in_convo else "request",
                         "too short" if score is None else round(score, 2))
                self._continue(start, strip_name=False, how="talk" if in_convo else "request")
                continue
            log.info("heard my name (%r)", text[:60])
            if len(re.findall(r"\w+", rest)) >= 2 or len(audio) > SR * 2:
                # "Angelic, open Chrome...": the request has started - keep listening until you've finished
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
            self.utt = start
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
                self.cloud_off = time.time() + 15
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
        self.hud.set_state("thinking", "Understanding")      # (the panel keeps your words up meanwhile: panel.js)
        self.unclear = False
        try:
            text = self._exact(audio, early)
        except Exception as e:
            log.exception("transcription failed")
            self.hud.on_heard_error(str(e))
            return
        whole = text
        if strip_name:
            rest = find_trigger(text)
            text = rest if rest is not None else text
        if text.strip().lower() in HALLUCINATIONS or not text.strip():
            self.hud.on_heard_nothing(follow_up)
            return
        if self.unclear:                                 # better to ask again than to do something you never said
            self.hud.on_unclear(text)
            return
        if self.how == "guest":
            self.hud.on_guest(self.guest, text)          # never the way your own words go
            return
        # Security: verify speaker identity for mic / follow-up recordings (especially voice_perm approvals & ask_user!)
        if self.vid is not None and self.vid.enrolled and self.only_my_voice and self.how in ("mic", "over"):
            try:
                owner, score, _ = self.vid.is_owner(voice_part(audio))
            except Exception:
                owner, score = None, None
            if owner is False:
                log.warning("ignored non-owner voice on %s recording (score %.2f): %r", self.how, score or 0.0, text[:40])
                self.hud.on_heard_nothing(follow_up)
                return
            if owner is None and getattr(self.hud, "voice_perm", None):
                from .app import yes_or_no
                if yes_or_no(text) is True:
                    log.warning("voice_perm approval too short to verify owner voiceprint; asking for panel click or longer phrase")
                    self.hud.emit(type="reply", text="That was too short to confirm it's your voice — please say \"yes, go ahead\" or click Allow.")
                    self.hud.on_heard_nothing(follow_up)
                    return
        elif getattr(self.hud, "voice_perm", None) and self.how in ("mic", "over", "name", "talk") and not (self.vid is not None and self.vid.enrolled):
            from .app import yes_or_no
            if yes_or_no(text) is True:             # I don't know anybody's voice yet, so anyone in the room could have said it. (A no is always taken.)
                log.warning("a spoken yes without a voiceprint isn't enough")
                self.hud.emit(type="reply", text="I heard a yes, but I don't know your voice yet, so please click Allow. (Say \"learn my voice\" once, and your spoken yes counts.)")
                self.hud.on_heard_nothing(follow_up)
                return
        check_for_me = getattr(self.hud, "meant_for_me", None)
        if check_for_me is not None and not check_for_me(whole, self.how, self.since(), time.time() - self.others_at):
            log.info("you were talking, but not to me (%s)", self.how)          # (what was said isn't kept)
            self.hud.on_not_for_me()
            return
        self.keep_open()
        self.hud.on_heard(text)

    # ── speech to text ──
    def _exact(self, audio: np.ndarray, early: dict | None) -> str:
        """The transcript that was started during your pause; when the internet is slow or gone, the laptop's own (and the other one still,
        if it comes in meanwhile, or if the laptop isn't sure)."""
        if early is None:
            return self.transcribe(audio)
        early["done"].wait(5)
        if early.get("text"):
            return early["text"]
        if early["done"].is_set():                         # it came back empty (heard once more), or there is no internet
            return self.transcribe(audio)
        log.info("online speech-to-text is slow; using local Whisper")
        text = self._local(audio)
        if self.unclear and not early["done"].is_set():
            early["done"].wait(7)
        if early.get("text"):
            self.unclear, text = False, early["text"]
        return text

    def transcribe(self, audio: np.ndarray) -> str:
        try:
            if time.time() < self.cloud_off:
                raise ConnectionError("it failed a moment ago")    # (asked again it would keep you waiting for nothing)
            return self._cloud(audio)
        except Exception as e:
            log.info("cloud speech-to-text unavailable (%s); using local Whisper", e)
            if "used up" in str(e) and time.strftime("%j") != getattr(self, "_told_spent", ""):
                self._told_spent = time.strftime("%j")
                self.hud.emit(type="reply", text="Today's free online hearing is used up, so I hear with this laptop's own smaller model until tomorrow. I may mishear more, and the first time takes a little longer.")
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
        from ..voice import tidy
        if self.local_model_name.endswith(".en") and hasattr(self._whisper, "feature_extractor") and len(audio) < SR * 25:
            text, sure = quick(self._whisper, voice_part(audio), prompt=KNOWS, beam=2)       # (half a second instead of three)
            if text and (sure > -0.3 or BARGE_WORDS.fullmatch(naming.into(text.strip(" .!")))):
                self.unclear = False
                return tidy(text)                                        # else the slow way, which hears better in noise
        # hand Whisper the samples directly: its file decoder breaks with newer PyAV versions
        samples = audio.astype(np.float32) / 32768.0
        segments, _ = self._whisper.transcribe(samples, beam_size=2, vad_filter=True, condition_on_previous_text=False,
                                               initial_prompt=KNOWS,
                                               language="en" if self.local_model_name.endswith(".en") else None)
        got = list(segments)
        size = sum(s.end - s.start for s in got) or 1
        self.unclear = bool(got) and sum(s.avg_logprob * (s.end - s.start) for s in got) / size < -0.85
        return tidy(" ".join(s.text.strip() for s in got))
