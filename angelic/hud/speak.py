"""Angelic's voice: Fish Audio or Microsoft's neural voice online; without internet Supertonic, Piper's John, or the Windows voice.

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

log = logging.getLogger("angelic.speak")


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


def _chunks(text: str, room=(70, 100, 150), most: int = 170) -> list[str]:
    """Pieces that grow: a short first one, so that speech starts quickly, and each next one small enough to be ready before the last is over
    (a second of speech takes about a third of a second to make, and half a second for the way)."""
    parts: list[str] = []
    for s in re.split(r"(?<=[.!?])\s+", text):
        while len(s) > most:                                 # a very long sentence: at a comma, or between two words
            a, b = most // 4, most - 20
            cut = max(s.rfind(", ", a, b), s.rfind("; ", a, b), s.rfind(": ", a, b)) + 1 or (s.rfind(" ", 50, b) if len(s) > 170 else 0)
            if cut <= 0:
                break
            parts.append(s[:cut].strip())
            s = s[cut:].strip()
        if s.strip():
            parts.append(s.strip())
    out: list[str] = []
    for s in parts:
        if out and len(out[-1]) + len(s) < room[min(len(out) - 1, 2)]:
            out[-1] += " " + s
        else:
            out.append(s)
    return out or [text]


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


from .. import accent, naming  # noqa: E402
from ..net import net  # noqa: E402


class Speaker:
    def __init__(self, cfg: dict, on_level: Callable[[float], None]):
        h = cfg.get("hud", {})
        self.voice = h.get("voice", "en-US-BrianMultilingualNeural")
        # the same man in Microsoft's other set of voices: when one set has a bad moment, the voice stays the same
        self.twin = self.voice.replace("Multilingual", "") or self.voice
        self.style = str(h.get("voice_style", "machine"))          # "machine": hud/tone.py; "plain": the voices as they come
        self._voices, self._windows_only = set(), False
        self.sing_studio = bool(h.get("sing_studio", True))
        self.sing_ace = self.sing_studio and bool(h.get("sing_ace", True))
        self.rate = str(h.get("voice_rate", "+4%"))
        self.offline_voice = str(h.get("offline_voice") or accent.WINDOWS)
        self.offline_rate = int(cfg.get("voice", {}).get("tts_rate", 185))
        self.on_level = on_level
        self.on_song = lambda style, bpm=0: None         # a song starts (its style and beats a minute) or is over (""): he dances to it
        self.polish = lambda text: text                 # (the app adds "sir" here, the same as on the screen)
        self._stop = threading.Event()
        from .echo import Player
        self.player = Player()                          # plays, goes quiet, holds and carries on; the ears read what it plays (echo.py)
        self.reference = self.player.reference
        self._engine = None
        net.on_gone.append(self._get_ready)
        self._sing_lock = threading.Lock()
        self.speaking = False
        self.now_saying = ""
        self.fish = dict(h.get("fish_voice") or {})
        self.services = list(h.get("voices", ["fish"]))         # connected voices, the first that answers speaks
        threading.Thread(target=self._warm, name="voice-warm", daemon=True).start()

    def set_voice(self, voice: str):
        """Another voice from now on (accent.py)."""
        self.voice, self.twin = voice, voice.replace("Multilingual", "") or voice

    @staticmethod
    def _warm():
        """Load what speaking needs before the first reply: from a cold disk this took up to 20 seconds, in the middle of an answer."""
        time.sleep(2)
        try:
            import edge_tts  # noqa: F401
            import miniaudio  # noqa: F401
        except Exception as e:
            log.info("voice not loaded early: %s", e)
        try:
            from . import offline_voice
            offline_voice.raw("Yes.")           # made, not played: the first words without internet come at once
            if net.offline():
                Speaker._get_ready()
        except Exception as e:
            log.info("offline voice not loaded early: %s", e)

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
        from .. import reader
        text = self.polish(clean_for_speech(naming.out(text), limit=6000 if reader.aloud() else 520))      # (a page to be read out is read to its end)
        if not text:
            return
        self._stop.clear()
        self.player.resume()            # a hold from the last reply never silences this one
        self.speaking = True
        holes = 0.0
        self.now_saying, began = text, time.time()          # so the ears can tell my own words (echo) from yours
        try:
            # Start speaking after the first sentence is ready, while the rest is still being made.
            chunks = _chunks(text)
            ready: list = [None] * len(chunks)
            events = [threading.Event() for _ in chunks]

            early: dict = {}

            def second():
                early["pcm"] = self._connected(chunks[1])       # at the same time as the first: that one is often over before the next is made
                early["done"].set()

            def make():
                fish = not net.offline()        # its voice from the first sentence on, or not at all in this reply
                if fish and len(chunks) > 1:
                    early["done"] = threading.Event()
                    threading.Thread(target=second, daemon=True).start()
                for i, c in enumerate(chunks):
                    if self._stop.is_set():
                        break
                    if i == 1 and fish and early:
                        early["done"].wait(12)
                        ready[i] = early.get("pcm")
                    else:
                        ready[i] = self._connected(c) if fish and not net.offline() else None
                    if ready[i] is None:
                        fish = False
                        ready[i] = self._first_voice(c)
                    if ready[i] is None:
                        break                       # the rest of this reply stays in the offline voice: no switching back
                    events[i].set()
                for ev in events:
                    ev.set()

            threading.Thread(target=make, daemon=True).start()
            holes = 0.0
            for i, c in enumerate(chunks):
                t = time.time()
                events[i].wait(25)
                holes += time.time() - t if i else 0.0
                if self._stop.is_set():
                    break
                if ready[i] is not None:
                    self._play(*ready[i])
                else:
                    self._offline(c)
        finally:
            log.info("spoke for %.1fs (%d characters%s%s)", time.time() - began, len(text), f", {holes:.1f}s of silence between" if holes > 0.3 else "", ", cut short" if self._stop.is_set() else "")
            self.speaking = False
            self.now_saying = ""
            self.on_level(0.0)

    def say_feed(self, feed):
        """Speak what live mode's model says itself, while it is still arriving. Returns early if stop() is called."""
        self._stop.clear()
        self.player.resume()
        self.speaking, self.now_saying, began = True, feed.words, time.time()
        over = threading.Event()

        def follow():                                   # so the ears know his words from yours
            while not over.wait(0.1):
                self.now_saying = feed.words
        threading.Thread(target=follow, name="live-words", daemon=True).start()
        try:
            self.player.play_feed(feed, self._stop, self.on_level)
        finally:
            over.set()
            log.info("live voice: %.1fs%s", time.time() - began, " (cut short)" if self._stop.is_set() else "")
            self.speaking, self.now_saying = False, ""
            self.on_level(0.0)

    def _first_voice(self, text: str, patience: float = 3.0):
        """Spoken by the usual voice. Not there in 3 seconds, or it failed: its twin is asked as well (then the first once
        more), and whichever is ready first speaks. None = no internet voice at all."""
        import queue
        got: queue.Queue = queue.Queue()
        tries, running = [(self.voice, 9), (self.twin, 8), (self.voice, 9)], 0

        def ask(v, limit, n):
            try:
                got.put(self._toned(*self._neural(text, timeout=limit, voice=v)))
            except Exception as e:
                log.info("neural voice failed, try %d (%s: %s)", n, type(e).__name__, str(e)[:100])
                got.put(None)
        for n, (v, limit) in enumerate(tries, 1):
            if self._stop.is_set() or net.offline():
                return None
            threading.Thread(target=ask, args=(v, limit, n), name="voice", daemon=True).start()
            running += 1
            try:
                res = got.get(timeout=patience)
                running -= 1
                if res is not None:
                    return res
            except queue.Empty:
                pass
        end = time.time() + 9
        while running and time.time() < end and not self._stop.is_set():
            try:
                res = got.get(timeout=0.25)
            except queue.Empty:
                continue
            running -= 1
            if res is not None:
                return res
        return None

    @staticmethod
    def _timed(text: str, voice: str, patience: float, rate: int = -14, pitch: int = 0) -> tuple[np.ndarray, list]:
        """Spoken by Microsoft's voice, `rate` % quicker and `pitch` Hz higher: (audio at 24 kHz, [(start, end, word)])."""
        import edge_tts
        import miniaudio

        async def fetch():
            buf, words = bytearray(), []
            async for c in edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz", boundary="WordBoundary").stream():
                if c["type"] == "audio":
                    buf += c["data"]
                elif c["type"] == "WordBoundary":
                    a = c["offset"] / 1e7
                    words.append((a, a + c["duration"] / 1e7, c["text"]))
            return bytes(buf), words
        mp3, words = asyncio.run(asyncio.wait_for(fetch(), timeout=patience))
        if not mp3 or not words:
            raise RuntimeError("no audio returned")
        dec = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=24000)
        return np.frombuffer(dec.samples.tobytes(), np.int16).astype(np.float64) / 32768, words

    def _words(self, text: str, rate: int = -14, pitch: int = 0) -> tuple[np.ndarray, list] | None:
        """One line spoken, with when each word starts and ends: (audio at 24 kHz, [(start, end, word)]). For singing."""
        import miniaudio
        if not net.offline() and not self._windows_only:
            for attempt, (v, patience) in enumerate(((self.voice, 7), (self.twin, 7), (self.voice, 12))[:1 if "internet" in self._voices else 3], 1):
                try:
                    out = self._timed(text, v, patience, rate, pitch)
                    self._voices.add("internet")
                    return out
                except Exception as e:
                    log.info("singing voice failed, try %d (%s: %s)", attempt, type(e).__name__, str(e)[:100])
        if "internet" in self._voices:
            return None                                 # the voice never changes in the middle of a song: the music plays on without this line
        # no internet: the Windows voice, with the words' places estimated from their length
        self._voices.add("windows")
        self._windows_only = True
        import os
        import tempfile
        with self._sing_lock, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            path = os.path.join(folder, "line.wav")
            self._windows_voice_to_file(text, path, rate)
            dec = miniaudio.decode_file(path, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=24000)
        x = np.frombuffer(dec.samples.tobytes(), np.int16).astype(np.float64) / 32768
        loud = np.flatnonzero(np.abs(x) > 0.02)
        a, b = (loud[0] / 24000, loud[-1] / 24000) if len(loud) else (0.0, len(x) / 24000)
        ws = re.findall(r"[\w']+", text) or [text]
        edges = a + (b - a) * np.cumsum([0] + [len(w) + 1.5 for w in ws]) / sum(len(w) + 1.5 for w in ws)
        return x, [(edges[k], edges[k + 1], w) for k, w in enumerate(ws)]

    def _all_lines(self, lines: list[str], rate: int = -14, pitch: int = 0) -> dict:
        """A song's lines a few at a time (quicker, and the voice service refuses many small requests), cut apart by their words."""
        if net.offline() or self._windows_only or not lines:
            return {}
        from concurrent.futures import ThreadPoolExecutor

        def plain(s):
            return re.sub(r"[\W_]+", "", s.lower())

        def block(some: list[str]) -> dict:
            text = "\n".join(ln if ln[-1] in ".!?" else ln.rstrip(",;:") + "." for ln in some)
            for attempt, v in enumerate((self.voice, self.twin), 1):
                try:
                    x, words = self._timed(text, v, 14 + 2 * len(some), rate, pitch)
                    break
                except Exception as e:
                    log.info("singing voice failed, lines together, try %d (%s: %s)", attempt, type(e).__name__, str(e)[:100])
            else:
                return {}
            out, k = {}, 0
            for ln in some:
                first, got, want = k, "", plain(ln)
                while k < len(words) and len(got) < len(want):
                    got += plain(words[k][2])
                    k += 1
                if got != want or not want:
                    break                              # words were written differently: the rest is spoken line by line
                a, b = max(0.0, words[first][0] - 0.05), min(len(x) / 24000, words[k - 1][1] + 0.25)
                out[ln] = (x[int(a * 24000):int(b * 24000)], [(s - a, e - a, w) for s, e, w in words[first:k]])
                self._voices.add("internet")
            return out
        found: dict = {}
        size = max(3, -(-len(lines) // 3))
        with ThreadPoolExecutor(3) as pool:
            for part in pool.map(block, [lines[i:i + size] for i in range(0, len(lines), size)]):
                found.update(part)
        return found

    def _windows_voice_to_file(self, text: str, path: str, rate: int = -14):
        """Straight through Windows' speech engine (pyttsx3 freezes when used from more than one thread)."""
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        voice, out = comtypes.client.CreateObject("SAPI.SpVoice"), comtypes.client.CreateObject("SAPI.SpFileStream")
        found = list(voice.GetVoices())
        pick = next((v for v in found if self.offline_voice.lower() in v.GetDescription().lower()), None) or next(
            (v for v in found if (v.GetAttribute("Gender") or "").lower() == accent.GENDER), None)
        if pick is not None:
            voice.Voice = pick
        voice.Rate = int(np.clip(round(np.log(max(.3, 1 + rate / 100)) / np.log(1.116)), -10, 10))      # its steps are about 12% each
        out.Format.Type = 26                  # 24 kHz, 16 bit, mono
        out.Open(path, 3)
        voice.AudioOutputStream = out
        voice.Speak(text)
        out.Close()

    def _keep_song(self, pcm: np.ndarray, sr: int, style: str) -> str:
        """Save the song (the last 20 are kept), so it can be played again."""
        import wave
        from ..config import DATA
        folder = DATA / "songs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{time.strftime('%Y-%m-%d %H-%M-%S')} {style}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(pcm.shape[1] if pcm.ndim > 1 else 1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(pcm.tobytes())
        for old in sorted(folder.glob("*.wav"))[:-20]:
            old.unlink(missing_ok=True)
        return str(path)

    def play_page(self, stage, seconds: float, lyrics: str = "", style: str = "pop", bpm: float = 0) -> str:
        """A recorded song on its own web page (acemusic.load), out of sight: "all", "stopped" or "silent"."""
        from . import acemusic
        self.speaking, self.now_saying = True, lyrics            # (his own words in his ears aren't yours)
        try:
            return acemusic.play(stage, seconds, self._stop.is_set, self.on_level, lambda: self.on_song(style, bpm))
        except Exception as e:
            log.info("the song's page didn't play: %s", e)
            return "silent"
        finally:
            self.on_song("")
            self.speaking, self.now_saying = False, ""
            self.on_level(0.0)

    def play_song(self, pcm: np.ndarray, sr: int, style: str, bpm: float = 0) -> bool:
        """A song that is ready. False = you stopped it."""
        self._stop.clear()
        self.player.resume()            # a hold from the last reply never silences this one
        self.speaking, self.now_saying = True, ""
        try:
            self._keep_song(pcm, sr, style.split("+")[0])
            self.on_song(style, bpm)
            self._play(pcm, sr)
            return not self._stop.is_set()
        finally:
            self.on_song("")
            self.speaking = False
            self.on_level(0.0)

    def sing(self, lyrics: str, style: str = "pop", delivery: str = "auto", beatbox: bool = False, own_voice: bool = False,
             on_start=lambda: None, like: dict | None = None) -> str:
        """Really sing (or rap, or beatbox): a studio song when the free one is available (hud/studio.py), else Angelic's own
        singing (hud/singer.py), which is made meanwhile and starts while its later lines are still being worked out. Says what
        was performed."""
        import queue
        from . import dances, naija, singer, studio
        self._stop.clear()
        self.player.resume()            # a hold from the last reply never silences this one
        self.speaking, self.now_saying = True, lyrics
        self._voices, self._windows_only = set(), False
        quit_own = threading.Event()
        try:
            t0 = time.time()
            song = singer.Song(naija.spoken(lyrics), style, delivery, beatbox, low=net.offline(), like=like)
            kind, pieces, box = song.style, queue.Queue(), {}

            def one(text, rate=-14, pitch=0):
                if song.missing > 1 and "internet" in self._voices:
                    return None                         # the voice service is gone: no waiting for each line in turn
                out = self._words(text, rate, pitch)
                song.alone = self._windows_only
                return out

            def make():
                try:
                    for piece in song.play(one, self._all_lines, lambda: self._stop.is_set() or quit_own.is_set()):
                        pieces.put(piece)
                except Exception as e:
                    log.warning("the song broke off: %s: %s", type(e).__name__, e)
                    box["error"] = e
                pieces.put(None)
            threading.Thread(target=make, name="song", daemon=True).start()
            if not (beatbox or own_voice) and self.sing_studio and studio.ready():
                def ask():
                    box["studio"] = studio.make(singer._sections(naija.spoken(lyrics)), kind, delivery, lambda: self._stop.is_set() or quit_own.is_set())
                asked = threading.Thread(target=ask, name="studio", daemon=True)
                asked.start()
                self._aside(random.choice(("Give me a moment, I'm putting the song together.", "Okay, let me get this one ready. It takes a little while.",
                                           "Hold on, I'm recording it now.")))
                while asked.is_alive() and not self._stop.is_set():
                    asked.join(0.2)
                full = box.get("studio")
                if full is not None and not self._stop.is_set():
                    quit_own.set()
                    saved = self._keep_song(full, studio.SR, kind)
                    on_start()
                    self.on_song(kind)
                    self._play(full, studio.SR)
                    return (f"performed a full {kind} studio song ({len(full) / studio.SR:.0f}s)" + (" (stopped before the end)" if self._stop.is_set() else "")
                            + f"; the user has heard it, so don't open or play anything (a copy is kept: {saved})")
            # its own song: the intro goes round until the first line is ready, then the rest as it comes
            told = bool(box)
            while song.vamp is None and pieces.empty() and not self._stop.is_set():
                time.sleep(0.1)
                if not told and time.time() - t0 > 4:
                    told = True
                    self._aside(random.choice(("One second, I'm finding the tune.", "Let me warm up my voice.", "Okay, counting myself in.")))
            if self._stop.is_set():
                return "was stopped before the song started"
            log.info("song starts after %.1fs: %s, %d bpm, %d lines", time.time() - t0, kind, song.about["bpm"], song.about["lines"])
            if song.vamp is not None or not box.get("error"):
                on_start()
                self.on_song("beatbox" if beatbox and not song.about["lines"] else style if style in dances.MOVES else kind, song.about["bpm"])
            whole = self._play_pieces(song.vamp, pieces, singer.SR)
            if not whole and not self._stop.is_set():
                raise RuntimeError(f"the song could not be made ({box.get('error') or 'no voice'})")
            stopped, saved = self._stop.is_set(), ""
            if not stopped and whole:
                saved = "; the user has heard it, so don't open or play anything (a copy is kept: " + self._keep_song((np.concatenate(whole) * 32767).astype(np.int16), singer.SR, kind) + ")"
            notes = song.about["notes"]
            sung = sum(1 for n in notes if n[2] is not None)
            what = "made a beat" if not song.about["lines"] else "sang" if sung == len(notes) else "rapped" if not sung else "rapped and sang"
            if song.about["lines"] and not notes and not stopped:
                what = "played only the music, because no voice could be reached for the words,"
            return (f"{what} in {kind} style at {song.about['bpm']} beats a minute" + (", with a beatbox beat" if beatbox else "")
                    + (" (stopped before the end)" if stopped else "")
                    + (f" ({song.missing} of its {song.about['lines']} lines had no words: the voice service stopped answering)" if song.missing and notes and not stopped else "")
                    + (" (it broke off early: something went wrong)" if box.get("error") else "") + saved)
        finally:
            quit_own.set()
            self.on_song("")
            self.speaking, self.now_saying = False, ""
            self.on_level(0.0)

    def _aside(self, text: str):
        """A few words while the song is being made (only in the usual voice, and never worth failing for)."""
        try:
            said = None if net.offline() else self._neural(text, timeout=5)
            if said is not None and not self._stop.is_set():
                self.now_saying = text + "\n" + self.now_saying
                self._play(*said)
        except Exception as e:
            log.info("nothing said before the song (%s)", type(e).__name__)

    def _play_pieces(self, vamp: np.ndarray | None, more, sr: int) -> list:
        """Play a song that is still being made, piece after piece without a gap; until the first piece is there, `vamp` (the intro)
        goes round. Returns the pieces played."""
        import queue
        import sounddevice as sd
        played, hop, waited, rounds = [], int(sr * 0.05), 0.0, 0
        with sd.OutputStream(samplerate=sr, channels=2, dtype="float32", latency="high") as out:
            while not self._stop.is_set():
                t = time.time()
                try:
                    piece = more.get(timeout=0.02 if vamp is not None and not played and rounds < 12 else 0.25)
                except queue.Empty:
                    if vamp is None or played or rounds >= 12:
                        waited += time.time() - t if played else 0
                        continue
                    piece, rounds = vamp, rounds + 1
                if piece is None:
                    break
                if piece is not vamp:
                    played.append(piece)
                x = np.ascontiguousarray(piece, np.float32)
                for i in range(0, len(x), hop):
                    if self._stop.is_set():
                        break
                    part = x[i:i + hop]
                    self.on_level(float(np.clip(np.sqrt(np.sqrt(np.mean(part ** 2)) / 0.22) * 0.95, 0, 1)))
                    out.write(part)
            if self._stop.is_set():
                out.abort()
        if waited > 0.4:
            log.info("the song had to wait %.1fs for its next lines", waited)
        return played

    def _accent(self) -> str:
        from .. import accent
        return accent.of(self.voice)

    def _toned(self, pcm: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
        """The British voice speaks as the calm machine butler (tone.py)."""
        if self.style != "machine" or self._accent() != "british":
            return pcm, sr
        from . import tone
        return tone.machine(pcm, sr), sr

    def _connected(self, text: str):
        """The voice of the service the owner connected (services.py; Fish Audio has its own file). None = Microsoft's voice speaks."""
        from . import fish, naija
        from .. import services
        t = time.time()
        for sid in self.services:
            if self._stop.is_set():
                return None
            try:
                if sid == "fish":
                    if not self.fish.get("on", True) or not fish.ready() or accent.GENDER != "male" and not self.fish.get("voice"):
                        continue
                    made = fish.make(naija.spoken(text), self._accent())
                elif services.ready(sid, "voice"):
                    made = services.speak(sid, text, accent.GENDER, self._accent())
                else:
                    continue
            except Exception as e:
                log.info("voice of %s: %s", sid, str(e)[:120])
                continue
            if made is not None:
                log.info("voice of %s: %.1fs of speech after %.1fs", sid, len(made[0]) / made[1], time.time() - t)
                return self._toned(*made)
        return None

    def _neural(self, text: str, rate: str | None = None, pitch: str = "+0Hz", timeout: float = 20, voice: str = ""):
        import edge_tts
        import miniaudio
        from . import naija

        pace, deep = accent.MANNERS[accent.of(voice or self.voice)]
        if self.style != "machine":
            pace, deep = "+0%", "+0Hz"

        async def fetch() -> bytes:
            buf = bytearray()
            comm = edge_tts.Communicate(naija.spoken(text), voice or self.voice, rate=rate or (self.rate if pace == "+0%" else pace), pitch=deep if pitch == "+0Hz" else pitch)
            async for chunk in comm.stream():
                if chunk.get("type") == "audio":
                    buf += chunk["data"]
            return bytes(buf)

        mp3 = asyncio.run(asyncio.wait_for(fetch(), timeout=timeout))
        if not mp3:
            raise RuntimeError("no audio returned")
        dec = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=24000)
        return np.frombuffer(dec.samples.tobytes(), dtype=np.int16), 24000

    def duck(self, on: bool = True):
        self.player.duck(on)

    def pause(self):
        self.player.pause()

    def resume(self):
        self.player.resume()

    def _play(self, pcm: np.ndarray, sr: int):
        """Everything he says goes through here: a sound played another way can't be taken out of what the microphone hears."""
        self.player.play(pcm, sr, self._stop, self.on_level)

    @staticmethod
    def _get_ready():
        """The internet went: the voice is in memory before it's needed."""
        engine = Speaker._best_offline()
        if engine:
            engine.load()

    @staticmethod
    def _best_offline(skip=()):
        """The best voice on this laptop that there is memory for now: Supertonic, then John. None = only Windows' own."""
        import psutil
        from . import piper, supertonic
        free = psutil.virtual_memory().available
        return next((e for e, need in ((supertonic, 600e6), (piper, 450e6)) if e not in skip and (e is supertonic or accent.GENDER == "male") and e.installed() and (e._ENGINE or free > need)), None)

    def _john(self, text: str, engine):
        """Sentence by sentence: the next one is made while this one is heard. Raises only if nothing was said yet."""
        import queue
        parts, accent = [p for p in _chunks(text, (50, 60, 110), 80) if re.search(r"\w", p)], self._accent()
        made: queue.Queue = queue.Queue()

        def work():
            for p in parts:
                if self._stop.is_set():
                    break
                try:
                    made.put(engine.make(p, accent, 1.0, self._stop.is_set))       # as it is: effects only make it worse
                except Exception as e:
                    made.put(e)
                    break
            made.put(None)
        threading.Thread(target=work, name="john", daemon=True).start()
        said = False
        while not self._stop.is_set():
            try:
                x = made.get(timeout=0.1)
            except queue.Empty:
                continue
            if x is None:
                return
            if isinstance(x, Exception):
                if not said:
                    raise x
                log.info("the offline voice stopped early (%s)", x)
                return
            self._play(*x)
            said = True

    def _offline_engine(self):
        """The Windows voice, always the same one (a man's), whatever this laptop's own default is."""
        import pyttsx3
        e = pyttsx3.init()
        e.setProperty("rate", self.offline_rate)
        voices = e.getProperty("voices") or []
        pick = next((v for v in voices if self.offline_voice.lower() in str(v.name).lower()), None) or next(
            (v for v in voices if str(getattr(v, "gender", "")).lower() == accent.GENDER), None) or next(
            (v for v in voices if accent.WINDOWS.lower() in str(v.name).lower()), None)
        if pick is not None:
            e.setProperty("voice", pick.id)
        return e

    def _offline(self, text: str):
        """Without internet: Supertonic (supertonic.py); John, in the accent that is set (piper.py); then the Windows voice, smoothed (offline_voice.py); straight
        from Windows only if that fails."""
        from . import naija
        failed = []
        while (engine := self._best_offline(failed)) is not None and not self._stop.is_set():
            try:
                self._john(naija.spoken(text), engine)
                return
            except Exception as e:
                log.info("offline voice %s failed (%s: %s)", engine.__name__.rsplit(".", 1)[-1], type(e).__name__, str(e)[:100])
                failed.append(engine)
        try:
            from . import naija, offline_voice
            made = offline_voice.make(naija.spoken(text), self.offline_voice, self.offline_rate, self._stop.is_set)
            if made is not None and not self._stop.is_set():
                self._play(*made)
            return
        except Exception as e:
            log.info("smoothed offline voice failed (%s: %s); using it as it is", type(e).__name__, str(e)[:100])
        if self._stop.is_set():
            return
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        if self._engine is None:
            self._engine = self._offline_engine()
        done = threading.Event()

        def wobble():  # no loudness data offline: animate gently
            while not done.is_set() and not self._stop.is_set():
                self.on_level(0.35 + random.random() * 0.45)
                time.sleep(0.09)

        threading.Thread(target=wobble, daemon=True).start()
        try:
            from . import naija
            self._engine.say(naija.spoken(text))
            self._engine.runAndWait()
        finally:
            done.set()
