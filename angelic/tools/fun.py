"""Singing and music."""
from __future__ import annotations

import time
import urllib.parse

from . import tool


@tool("sing",
      "Really sing, rap or beatbox out loud with your own voice, over a beat you make. Write the lyrics yourself (original), "
      "4-16 short lines that rhyme, one per line: 6-9 syllables each to sing (10-13 to rap), lines that answer each other equally long, plain words "
      "and real pictures, open vowels at the line ends; mark sections with [Verse] and [Hook] on "
      "their own line and repeat the hook (hooks are always sung; hiphop, trap and drill verses are rapped). style: the genre asked "
      "for. delivery: auto, or force sing / rap. beatbox=true makes the beat with your mouth: ONLY when they ask for beatboxing or mouth sounds, else leave it out; for only a beat or only "
      "beatboxing leave lyrics empty: never write sounds like 'boots and cats' as lyrics. To play a real recorded song use play_music. When "
      "asked to sing or give the lyrics of a real artist's song, don't refuse: use play_music with sing_along=true, and if they "
      "want to read the words open a lyrics page in your browser. Don't write out or sing a real song's lyrics yourself; you may "
      "sing an original song in that style. Afterwards reply briefly; don't repeat the lyrics.",
      {"lyrics": {"type": "string"},
       "style": {"type": "string", "enum": ["pop", "hiphop", "trap", "drill", "afrobeats", "amapiano", "afro-amapiano", "rnb", "gospel",
                                            "reggae", "ballad", "lullaby", "highlife"]},
       "delivery": {"type": "string", "enum": ["auto", "sing", "rap"]}, "beatbox": {"type": "boolean"},
       "like": {"type": "string", "description": "an artist to sound like in rhythm and phrasing, e.g. Rema"},
       "own_voice": {"type": "boolean", "description": "only when they want your own voice rather than a studio singer"}}, ["style"], group="media")
def sing(ctx, style: str = "pop", lyrics: str = "", delivery: str = "auto", beatbox: bool = False, own_voice: bool = False, mood: str = "", like: str = ""):
    hud = ctx.extra.get("hud")
    if hud is None:
        return "I can only sing in my on-screen mode."
    from .. import config
    from ..hud import acemusic, studio
    if not beatbox and not own_voice and not (config.keys().get("HF_TOKEN") or studio.ready() or acemusic.ready()):
        return ("No studio singing API key (HF_TOKEN) is set up yet. Ask the user whether they want to add a free "
                "Hugging Face API key for studio vocals, or use the pre-installed built-in singing voice right now "
                "(if they choose the built-in voice, call `sing` again with own_voice=true).")
    from ..songs import feel
    known = feel(like)
    if known:
        style, differs = known[0], known[2]
        delivery = known[1] if delivery == "auto" else delivery
    prev = hud.state
    hud.set_state("thinking", "Making the song")
    try:
        return "Done out loud: " + hud.speaker.sing(lyrics or "", style or mood or "pop", delivery, bool(beatbox), bool(own_voice),
                                                    lambda: hud.set_state("speaking"), differs if known else None) + "."
    finally:
        hud.set_state(prev)


@tool("play_music",
      "Play a song, artist, playlist or kind of music (e.g. 'Burna Boy Last Last', 'lofi beats') from YouTube "
      "in your own browser, so it plays out loud. sing_along=true plays the song's LYRIC VIDEO and shows it, so "
      "the user sees the words while the artist sings: use it when they want the lyrics of a real song or want "
      "you to 'sing' one. action stop pauses it.",
      {"query": {"type": "string"}, "action": {"type": "string", "enum": ["play", "stop"]},
       "sing_along": {"type": "boolean"}}, [], group="media")
def play_music(ctx, query: str = "", action: str = "play", sing_along: bool = False):
    from ..browser_pane import get_browser
    db, tid = ctx.extra.get("taskdb"), ctx.extra.get("task_id")
    if action != "stop" and db is not None and tid and any(a["tool"] == "sing" and a["status"] == "ok" for a in db.actions(tid)):
        return "Not done: they asked you to sing, you sang, and that was all they asked for. Just answer."
    b = get_browser()
    if action == "stop":
        b.js("document.querySelectorAll('video,audio').forEach(v => v.pause()); 'ok'")
        return "Music paused."
    if not query:
        return "What should I play?"
    if sing_along and "lyric" not in query.lower():
        query += " lyrics video"
    b.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote(query))
    b.wait_loaded()
    href = None
    for _ in range(20):
        href = b.js("(() => { const a = document.querySelector('ytd-video-renderer a#video-title, a#video-title');"
                    " return a ? a.href : null; })()")
        if href:
            break
        time.sleep(0.5)
    if not href:
        return "I couldn't find that on YouTube."
    b.open(href)
    b.wait_loaded()
    for _ in range(12):
        state = b.js("(() => { const v = document.querySelector('video'); if (!v) return 'none';"
                     " if (v.paused) v.play(); return v.paused ? 'paused' : 'playing'; })()")
        if state == "playing":
            break
        time.sleep(0.5)
    title = str(b.js("document.title") or query).removesuffix(" - YouTube")
    if sing_along:
        b.show(activate=True)   # on screen, so the words can be read along
        return f"Playing the lyric video on screen: {title}"
    return f"Playing: {title}"
