"""Voice practice: the owner reads short sentences the way they normally talk, and Angelic learns how they sound to him.

Speech-to-text can't be retrained on a laptop, but for once the right words are known. So each sentence is compared with what was written:
  - made-up initials and names that came out wrong are put right from now on (heard.py),
  - ordinary words he mixes up ("tree" for "three") are only told to the brain, because "tree" is sometimes a tree,
  - how loud the voice is against the room says whether the microphone is the trouble,
  - every clear sentence sharpens the voiceprint.
The recordings stay on this laptop (data/practice/), so that later changes can be measured on the real voice.
"""
from __future__ import annotations

import difflib
import io
import json
import logging
import queue
import re
import threading
import time
import wave

import numpy as np

from .. import heard
from ..config import DATA

log = logging.getLogger("angelic.practice")
FOLDER = DATA / "practice"
SR = 16000
# real requests and small talk; together every vowel, and the sounds that go wrong most: th, v, z, h, r and l, ch and sh, and word endings
SENTENCES = [
    "Angelic, are you there?",
    "I said, are you there? Talk to me.",
    "Open the third folder on my desktop.",
    "Close that window and leave the other three open.",
    "What is the weather like this evening?",
    "Turn the volume up a little, then play the next video.",
    "Show me the price of gold and check the chart again.",
    "Please search for cheap flights and send me the results.",
    "Angelic, how far? Wetin dey happen for the house?",
    "Abeg, remind me to charge my phone before I sleep.",
    "She usually measures the size of the zip file.",
    "Write a short letter to my teacher about the school fees.",
    "Did you hear what I just asked you to do?",
    "Stop talking and listen to my voice.",
]
_ASK = re.compile(r"\W*(?:(?:angelic|please|okay|ok|hey|abeg|can we|can you|could you|let'?s|let us|i want to|i want you to|help me)\W+)*(?:"
                  r"(?:start |do |begin |open |run )?(?:the |a |my |our |some )?(?:voice|speech|accent|listening|hearing|ear) (?:practi[cs]e|training|lesson|exercise)|"
                  r"(?:train my (?:voice|speech|accent)|practi[cs]e (?:listening|hearing|my voice|talking|speaking)(?: (?:to|with) me)?)|train (?:your ears|your hearing|your listening|(?:you |yourself )?(?:to understand|on|with|to) (?:me|my (?:voice|accent|words|speech)))(?: better)?|"
                  r"(?:learn|get used to|practi[cs]e(?: with)?|train(?: on)?) (?:my accent|how i (?:talk|speak|sound)|the way i (?:talk|speak|sound)))"
                  r"(?:\W+(?:please|now|again|better|today|angelic))*\W*", re.I)


def wanted(text: str) -> bool:
    return bool(len(text or "") < 120 and _ASK.fullmatch(text or ""))


def sentences() -> list[str]:
    """The fixed ones, and one with the owner's own names in it."""
    own = [f"My name is {heard.names[0]}."] if heard.names else []
    if len(heard.names) > 1:
        own.append(f"Call {heard.names[1]}" + (f" and {heard.names[2]}." if len(heard.names) > 2 else " now."))
    return SENTENCES[:2] + own + SENTENCES[2:]


def _words(text: str) -> list[str]:
    return re.findall(r"[\w'\u2019]+", text.replace("\u2019", "'"))


_SAME = {"okay": "ok", "i'm": "im", "3": "three", "3rd": "third", "beg": "abeg"}


def _key(w: str) -> str:
    w = w.lower().strip("'")
    return _SAME.get(w, w).replace("'", "")


def compare(said: str, wrote: str) -> tuple[int, int, list[tuple[str, str]]]:
    """(right words, all words, [(written, meant), ...])"""
    a, b = _words(said), _words(re.sub(r"\bI beg\b", "Abeg", wrote))
    ka, kb = [_key(w) for w in a], [_key(w) for w in b]
    right, wrong = 0, []
    for op, i, j, k, m in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op == "equal":
            right += j - i
        elif op == "replace" and j - i <= 4 and m - k <= 3:
            wrong.append((" ".join(b[k:m]), " ".join(a[i:j])))
    return right, len(a), wrong


def sound(x: np.ndarray) -> tuple[float, float]:
    """(the voice, the room) in dB"""
    f = x[:len(x) // 480 * 480].astype(np.float32).reshape(-1, 480) / 32768
    if len(f) < 10:
        return -90.0, -90.0
    db = 20 * np.log10(np.sqrt((f ** 2).mean(axis=1)) + 1e-6)
    return float(np.percentile(db, 90)), float(np.percentile(db, 8))


def record(ears, words: int, clock=time) -> np.ndarray:
    """From the beep until you have been quiet for about a second."""
    longest, ears.cap = 3.5 + words * 0.75, []
    began, spoke = clock.time(), False
    while clock.time() - began < longest:
        clock.sleep(0.1)
        x = np.concatenate(list(ears.cap)) if ears.cap else np.zeros(0, np.int16)
        if len(x) < SR:
            continue
        level = np.sqrt((x[:len(x) // 1280 * 1280].astype(np.float32).reshape(-1, 1280) ** 2).mean(axis=1))
        mark = max(float(np.percentile(level, 10)) * 2.5, float(level.max()) * 0.12, 60.0)
        loud = np.flatnonzero(level > mark)
        spoke = spoke or len(loud) >= 4
        if spoke and len(loud) and len(level) - loud[-1] > 14:             # 1.1 s of quiet
            break
    x, ears.cap = np.concatenate(ears.cap) if ears.cap else np.zeros(0, np.int16), None
    ears.hud.level(0.0)
    return x


def _wav(x: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(x.astype(np.int16).tobytes())
    return out.getvalue()


def run(hud) -> str:
    """The whole practice (two to three minutes). Returns what he says at the end."""
    ears = hud.listener
    if not ears.mic_ok:
        return "I can't hear the microphone right now, so we can't practise."
    from ..voice import stt_left
    every = sentences()
    if stt_left(hud.cfg) < len(every) + 15:
        return "I've used up most of today's free listening, so let's practise tomorrow. Otherwise I couldn't hear you properly for the rest of the day."
    ears.pause()
    try:
        return _run(hud, ears, every)
    finally:
        ears.cap = None
        ears.resume()


def _run(hud, ears, every: list[str]) -> str:
    from ..voice import transcribe
    from .speak import chime
    done: list[dict] = []
    todo: queue.Queue = queue.Queue()

    def writer():
        """Written while you read the next one, with none of his own corrections."""
        last = 0.0
        while (item := todo.get()) is not None:
            for wait in (0, 30, 40):                       # (ten a minute are free: never faster than that)
                time.sleep(max(wait, 6.3 - (time.monotonic() - last)) if last else wait)
                last = time.monotonic()
                try:
                    item["wrote"] = transcribe(item.pop("wav"), hud.cfg, raw=True)
                    break
                except Exception as e:
                    log.info("practice sentence not written yet: %s", type(e).__name__)
                    item.setdefault("wav", _wav(item["x"]))
    t = threading.Thread(target=writer, name="practice", daemon=True)
    t.start()
    hud.show_panel(focus=False)
    hud.say_plain("Let's practise. After each beep, read the sentence on the screen the way you normally talk. Don't slow down for me.")
    silent = 0
    for i, s in enumerate(every, 1):
        for attempt in range(2):
            if hud.agent.cancel.is_set():
                break
            hud.emit(type="reply", text=f"({i}/{len(every)})  {s}", plain=True)
            hud.show_words(s, 12)
            time.sleep(0.5 if i > 1 else 1.0)
            chime(True)
            time.sleep(0.25)
            hud.set_state("listening", f"Read: {s}")
            x = record(ears, len(s.split()))
            voice, room = sound(x)
            if voice - room >= 6 and len(x) > SR * 0.8:
                silent = 0
                done.append({"said": s, "x": x, "wav": _wav(x), "voice": voice, "room": room})
                todo.put(done[-1])
                break
            silent += 1
            if silent >= 3:
                break
            hud.say_plain("I didn't hear that one. Once more, please.")
        if silent >= 3 or hud.agent.cancel.is_set():
            break
    hud.set_state("thinking", "Comparing what I heard")
    todo.put(None)
    if t.is_alive() and todo.qsize() > 3:
        hud.say_plain("Thank you. Give me half a minute to compare what I heard.")
        hud.set_state("thinking", "Comparing what I heard")
    t.join(110)
    return finish(hud, [d for d in done if d.get("wrote")], len(every))


def finish(hud, done: list[dict], asked: int) -> str:
    if len(done) < 3:
        return "I didn't get enough to learn from. Come closer to the laptop and say voice practice when you want to try again."
    right = total = 0
    wrong: list[tuple[str, str]] = []
    notes = []
    for d in done:
        a, b, w = compare(d["said"], d["wrote"])
        right, total, wrong = right + a, total + b, wrong + w
        notes.append({"said": d["said"], "wrote": d["wrote"], "voice_db": round(d["voice"]), "room_db": round(d["room"])})
    fixed = heard.teach(wrong)
    _keep(done, notes, right / total)
    vid = hud.listener.vid
    if vid is not None and vid.enrolled:
        from .listen import voice_part
        for d in done[2::3]:                              # a few, so that the way you talk on other days still counts
            try:
                yours, _, emb = vid.is_owner(voice_part(d["x"]))
                if yours:
                    vid.learn(emb)
            except Exception:
                log.exception("voiceprint from practice")
    gap = float(np.median([d["voice"] - d["room"] for d in done]))
    score = round(100 * right / total)
    log.info("practice: %d of %d sentences, %d%% of the words right, voice %.0f dB over the room, %d corrections learned", len(done), asked, score, gap, fixed)
    seen = list(dict.fromkeys(f"\u201c{m}\u201d came out as \u201c{w}\u201d" for w, m in wrong if w))[:5]
    said = f"Thank you, we're done. I got {score} percent of your words right"
    said += ". " if not seen else f", and I've learned from the ones I missed. For example: {'; '.join(seen)}. "
    loud = float(np.median([d["voice"] for d in done]))
    # (this laptop's microphone silences the room between words, so a very quiet room says nothing: then only the voice's own loudness counts)
    if gap < 15 or loud < -46:
        said += "Your voice was too quiet against the room, so the microphone is part of the trouble: sit closer, or use an earphone with a microphone."
    elif score >= 95:
        said += "I understand you well."
    else:
        said += "Your microphone is fine. Practise again in a few days and we'll see whether it went up."
    return said


def _keep(done: list[dict], notes: list[dict], score: float):
    """The newest practice, for measuring: older ones are replaced."""
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        for old in FOLDER.glob("*.wav"):
            old.unlink()
        for i, d in enumerate(done, 1):
            notes[i - 1]["file"] = f"{i:02}.wav"
            (FOLDER / f"{i:02}.wav").write_bytes(_wav(d["x"]))
        book = FOLDER / "scores.json"
        try:
            past = json.loads(book.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            past = []
        past.append({"at": time.strftime("%Y-%m-%d %H:%M"), "right": round(score, 3), "sentences": notes})
        book.write_text(json.dumps(past[-10:], ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        log.exception("the practice couldn't be kept")
