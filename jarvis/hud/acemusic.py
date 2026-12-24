"""Junior's recording studio: ACE Music, through its own connection for assistants (MCP, https://acemusic.ai/mcp).

The owner signs in once (`python -m jarvis.mcp_link signin ace-music https://acemusic.ai/mcp`). ACE Music v1 makes a whole song, singer and band, in
about a minute; the free plan gives a few songs a day (its credits come back every day: get_account says when). On the free plan a song is
played on its own page and can't be downloaded, so that is what Junior does: he opens the page in a browser nobody sees and presses its Play
button, and his figure sings along to it. He never copies it from there.
Only the words, the title and the description of the sound are sent.
"""
from __future__ import annotations

import logging
import random
import re
import time
from datetime import datetime

from .. import mcp_link
from ..net import net
from . import studio

log = logging.getLogger("junior.studio")
NAME = "ace-music"
MODEL = "acemusic-v1"
PATIENCE = 300
_VOICE = "warm male vocal, natural Nigerian accent"
# what each style is made of, as a producer would say it: groove, who plays what, how it is sung
SOUND = {
    "pop": f"Modern pop, 104 bpm, tight drums and warm bass, clean electric guitar carries the riff, piano under the chorus, {_VOICE}, stacked harmonies in the chorus",
    "hiphop": "Hip hop, 90 bpm, boom bap drums with swing, dusty piano loop, deep sub bass, confident male rap vocal with a natural Nigerian accent, rhythmic spoken flow with clear words and doubled punchlines, sung hook",
    "trap": "Trap, 140 bpm in half time, deep 808 bass, rolling hi-hats, dark bells, male rap vocal with a natural Nigerian accent, tight flow, ad-libs in the gaps, melodic hook",
    "drill": "UK drill, 142 bpm in half time, sliding 808 bass, syncopated hi-hats and off-beat snares, dark strings and piano, cold confident male rap vocal, clipped London-Lagos flow, clear words, no singing in the verses",
    "phonk": "Drift phonk, 130 bpm, distorted cowbell melody, heavily saturated 808 bass, hard four-on-the-floor kick, gritty low male rap vocal with short chanted lines, dark night-drive energy",
    "afrobeats": f"Modern Nigerian Afrobeats, 104 bpm, bouncy syncopated groove, log drum and round bass carry the rhythm, shekere and congas on top, clean plucked highlife guitar answers the singer, {_VOICE}, relaxed and joyful, group backing vocals answer in the chorus",
    "amapiano": f"Amapiano, 112 bpm, deep log drum bass leads, shakers, jazzy electric piano chords, laid back groove, smooth {_VOICE}, chanted group hook",
    "afro-amapiano": f"Afrobeats and amapiano fusion, 111 bpm, log drum bass, shakers and congas, plucked guitar, {_VOICE}, street choir chants the hook",
    "rnb": f"Contemporary R&B, 74 bpm, electric piano, deep bass, soft drums, silky {_VOICE}, close and intimate, layered harmonies",
    "highlife": f"Nigerian highlife, 116 bpm, two interlocking clean electric guitars, horns, congas, walking bass, joyful {_VOICE}, call and response",
    "gospel": f"Nigerian gospel praise, 82 bpm, hammond organ and piano, live drums, bass guitar, powerful heartfelt {_VOICE}, full choir answers and lifts the chorus, claps",
    "reggae": f"Roots reggae, 76 bpm, one drop drums, off-beat guitar skank, deep round bass, organ bubble, {_VOICE}, harmony trio in the chorus",
    "ballad": f"Piano ballad, 70 bpm, grand piano, strings enter in the chorus, soft drums, emotional {_VOICE}, close mic",
    "lullaby": f"Gentle lullaby, 66 bpm, soft nylon guitar, music box, very quiet and tender {_VOICE}, no drums",
}
BEATBOX = ("Solo human beatboxer performance, 100 bpm, the whole beat is made with the mouth only: deep vocal kicks, crisp lip snares, tongue hi-hats, throat bass and vocal scratches, "
           "male performer, dry close microphone, no instruments, no drum machine, starts simple, adds layers, ends with a fast solo",
           "[Intro - Simple kick and hi-hat pattern, mouth only]\n[Beat - Full beatbox groove, throat bass enters]\n[Break - Vocal scratches and lip rolls]\n[Beat - Double-time beatbox groove]\n[Outro - Fast solo, one last kick]")


def ready() -> bool:
    return mcp_link.signed_in(NAME) and not net.offline() and studio.resting(NAME) <= 0


def caption(song: dict, style: str, manner: str = "") -> str:
    """The sound of this song in words: the style's own, with what the song's writer and the artist's manner add."""
    if song.get("beatbox") and not song.get("lyrics"):
        return BEATBOX[0]
    said = str(song.get("style") or "").lower().strip()
    s = SOUND.get(said) or SOUND.get(style) or SOUND["pop"]
    if song.get("delivery") == "sing" and "rap vocal" in s:
        s = s.replace("rap vocal", "vocal") + ", melodic singing"
    elif song.get("delivery") == "rap" and " rap " not in s:
        s += ", the verses are rapped"
    more = [x.strip(" .") for x in (manner, str(song.get("sound") or "")) if x and x.strip(" .")]
    return ". ".join([s, *more, "Clear pronunciation of every word and name. Clean modern mix"])[:990] + "."


def words(lyrics: str) -> str:
    """The words with the section names the studio knows."""
    return re.sub(r"^\s*\[\s*hook\b", "[Chorus", lyrics, flags=re.I | re.M)


def make(song: dict, style: str, manner: str = "", stopped=lambda: False) -> dict | None:
    """{"page", "seconds"} of the finished song, or None when the studio can't make one now."""
    if not ready():
        return None
    t0 = time.time()
    try:
        s = mcp_link.Server(NAME).open()
        lyrics = words(str(song.get("lyrics") or "")) or (BEATBOX[1] if song.get("beatbox") else "")
        got = s.call("create_song", {"style": caption(song, style, manner), "lyrics": lyrics, "title": str(song.get("title") or "A song")[:80], "model": MODEL})
        ids = [x["id"] for x in ((got["data"] or {}).get("songs") or [])]
        if not ids:
            raise RuntimeError(got["text"][:200] or "no song was started")
        while time.time() - t0 < PATIENCE:
            for _ in range(40):
                if stopped():
                    return None
                time.sleep(0.5)
            now = (s.call("get_song", {"ids": ids})["data"] or {}).get("songs") or []
            done = [x for x in now if x.get("status") == "ready"]
            if done and len(done) + sum(x.get("status") == "failed" for x in now) == len(ids):
                best = max(done, key=lambda x: x.get("duration_sec") or 0)               # (two versions come back: the more complete one)
                log.info("ACE Music made a song of %ss in %.0fs", best.get("duration_sec"), time.time() - t0)
                return {"page": best["song_page"], "seconds": float(best.get("duration_sec") or 180)}
            if now and all(x.get("status") == "failed" for x in now):
                raise RuntimeError("the song failed")
        raise RuntimeError("it took too long")
    except mcp_link.NeedsSignIn:
        studio._rest(NAME, 6 * 3600, "it wants to be signed in again")
    except Exception as e:
        if re.search(r"insufficient.?credits|not enough credits|out of credits", str(e), re.I):
            studio._rest(NAME, _refill(), "today's free songs are used up")
        else:
            studio._rest(NAME, 900, f"{type(e).__name__}: {e}")
    return None


def _refill() -> float:
    """Seconds until the free credits come back."""
    try:
        at = (mcp_link.Server(NAME).open().call("get_account")["data"] or {})["credits_refill_at"]
        return max(60.0, datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() - time.time() + 60)
    except Exception:
        return 6 * 3600


_NOW = "(()=>{const a=document.querySelector('audio');return a?{t:a.currentTime,on:!a.paused&&!a.ended,ended:a.ended}:null})()"
# the page's own Play button; the sound comes up from silence, so he starts like a singer and not like a switch
_PRESS = """(()=>{const b=[...document.querySelectorAll('main button')].find(b=>b.getAttribute('aria-label')==='Play'),a=document.querySelector('audio');
if(!b||!a)return false;let v=0;a.addEventListener('playing',()=>{if(v)return;a.volume=0;const up=setInterval(()=>{v=Math.min(1,v+0.05);a.volume=v;if(v>=1)clearInterval(up)},80)});
b.click();return true})()"""
_PAUSE = "(()=>{const a=document.querySelector('audio');if(a)a.pause()})()"


def load(page: str):
    """The song's page, open in a browser nobody sees and ready to play (None: it can't be opened)."""
    if not re.match(r"https://acemusic\.ai/song/[\w-]+$", page):
        return None
    from ..browser_pane import JuniorBrowser
    b = None
    try:
        b = JuniorBrowser(player=True)
        b.open(page)
        for i in range(30):                              # the sound is there before he announces it (at most 12 seconds; then it goes on loading)
            if (b.js("(()=>{const a=document.querySelector('audio');if(!a)return 0;if(a.preload!=='auto')a.preload='auto';return a.readyState})()", 5) or 0) >= 3:
                break
            time.sleep(0.4)
        return b
    except Exception as e:
        log.info("the song's page didn't open: %s", e)
        if b is not None:
            b.close()
        return None


def loudness():
    """How loud the laptop sounds at this moment (0 to 1), as a function: it moves his mouth."""
    try:
        import comtypes
        comtypes.CoInitialize()
        from ctypes import POINTER, cast

        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        dev = AudioUtilities.GetSpeakers()
        dev = getattr(dev, "_dev", dev)
        meter = cast(dev.Activate(IAudioMeterInformation._iid_, comtypes.CLSCTX_ALL, None), POINTER(IAudioMeterInformation))
        meter.GetPeakValue()
        return lambda: min(1.0, float(meter.GetPeakValue()) ** 0.7)
    except Exception as e:
        log.info("no loudness meter: %s", e)
        return lambda: 0.35 + random.random() * 0.45


def play(browser, seconds: float, stopped, level=lambda v: None) -> str:
    """Play the song on the loaded page. "all" (to the end), "stopped" (by the owner) or "silent" (it never started)."""
    if browser is None:
        return "silent"
    loud = loudness()

    def pause(n: int):
        for _ in range(n):
            level(loud())
            time.sleep(0.08)
    began = False
    for _ in range(3):
        browser.js(_PRESS, 5)
        for _ in range(20):
            now = browser.js(_NOW, 5) or {}
            if stopped() or now.get("on") and now.get("t", 0) > 0.05:
                break
            time.sleep(0.4)
        began = bool(now.get("on"))
        if began or stopped():
            break
    end, last, still, far = time.time() + seconds + 60, -1.0, 0, 0.0
    while began and time.time() < end and not stopped():
        now = browser.js(_NOW, 5) or {}
        t = now.get("t", 0)
        if now.get("ended") or not now or far >= seconds - 4 and (not now.get("on") or t < far - 5):     # (at the end the page goes back to 0:00)
            if now.get("on"):
                browser.js(_PAUSE, 5)
            return "all"
        far = max(far, t)
        still = still + 1 if t == last else 0
        if still > 40:                                   # the internet went away for 20 seconds
            break
        last = t
        pause(6)
    try:
        browser.js(_PAUSE, 5)
    except Exception:
        pass
    return "stopped" if began or stopped() else "silent"
