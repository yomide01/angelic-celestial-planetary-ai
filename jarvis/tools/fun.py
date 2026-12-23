"""Singing and music."""
from __future__ import annotations

import time
import urllib.parse

from . import tool


@tool("sing",
      "Sing out loud with your own voice: write the lyrics yourself (an original song, a short verse or a "
      "birthday song), 4-16 short lines, one per line. mood: happy or sad/slow. To play a real recorded song "
      "use play_music instead. When asked to sing or give the lyrics of a real artist's song, don't refuse: "
      "use play_music with sing_along=true (the artist sings while the words show on screen), and if they want to "
      "read them, open a lyrics page for that song in your browser and leave it on screen. Don't write out or "
      "sing a real song's full lyrics yourself; you may sing an original song in that style. After singing, reply "
      "briefly; don't repeat the lyrics.",
      {"lyrics": {"type": "string"}, "mood": {"type": "string", "enum": ["happy", "sad"]}}, ["lyrics"], group="media")
def sing(ctx, lyrics: str, mood: str = "happy"):
    hud = ctx.extra.get("hud")
    if hud is None:
        return "I can only sing in my on-screen mode."
    prev = hud.state
    hud.set_state("speaking")
    try:
        hud.speaker.sing(lyrics, mood)
    finally:
        hud.set_state(prev)
    return "Sung out loud."


@tool("play_music",
      "Play a song, artist, playlist or kind of music (e.g. 'Burna Boy Last Last', 'lofi beats') from YouTube "
      "in your own browser, so it plays out loud. sing_along=true plays the song's LYRIC VIDEO and shows it, so "
      "the user sees the words while the artist sings: use it when they want the lyrics of a real song or want "
      "you to 'sing' one. action stop pauses it.",
      {"query": {"type": "string"}, "action": {"type": "string", "enum": ["play", "stop"]},
       "sing_along": {"type": "boolean"}}, [], group="media")
def play_music(ctx, query: str = "", action: str = "play", sing_along: bool = False):
    from ..browser_pane import get_browser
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
