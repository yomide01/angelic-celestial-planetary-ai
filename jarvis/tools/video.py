"""`video`: watch a video like a person (see it, hear it, remember when things happen), work the player, cut parts out of files
or links, and edit clips into a finished film. The machinery is in env/video_studio.py."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..config import DATA
from ..util import truncate
from . import tool

PLAYER = r"""(() => { const vs = [...document.querySelectorAll('video')].filter(v => v.clientWidth > 0 || v.readyState > 0);
  const v = vs.sort((a, b) => (b.clientWidth * b.clientHeight) - (a.clientWidth * a.clientHeight))[0];
  if (!v) return 'none'; const val = %s, op = %s; const j = window.__junior_zoom || (window.__junior_zoom = {z: 1, x: 50, y: 50});
  const draw = () => { v.style.transformOrigin = j.x + '%% ' + j.y + '%%'; v.style.transform = j.z > 1 ? `scale(${j.z})` : ''; };
  if (op === 'play') v.play(); else if (op === 'pause') v.pause(); else if (op === 'seek') v.currentTime = val.at;
  else if (op === 'forward') v.currentTime = Math.min(v.duration || 1e9, v.currentTime + val.by); else if (op === 'back') v.currentTime = Math.max(0, v.currentTime - val.by);
  else if (op === 'speed') v.playbackRate = val.by; else if (op === 'mute') v.muted = true; else if (op === 'unmute') v.muted = false;
  else if (op === 'volume') { v.muted = false; v.volume = Math.max(0, Math.min(1, val.by / 100)); }
  else if (op === 'zoom') { j.z = Math.max(1, Math.min(6, val.by)); j.x = val.x; j.y = val.y; draw(); }
  return JSON.stringify({at: v.currentTime, of: v.duration || 0, paused: v.paused, speed: v.playbackRate, muted: v.muted, volume: Math.round(v.volume * 100),
    zoom: j.z, title: document.title.slice(0, 120), ad: !!document.querySelector('.ad-showing')}); })()"""


def _folder() -> Path:
    from .files import resolve
    p = resolve("videos") / "Junior"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _out(name: str, fallback: str) -> Path:
    from .documents import free_name
    from .files import resolve
    if name and re.search(r"[\\/]", name):
        p = resolve(name)
    else:
        p = _folder() / (re.sub(r'[<>:"/\\|?*]+', "", name or fallback).strip()[:80] or "video")
    return free_name(p if p.suffix.lower() in (".mp4", ".mov", ".mkv") else p.with_name(p.name + ".mp4"))


def _get(source: str, start: float = 0, end: float = 0, height: int = 720):
    """A local file for this source, where its time 0 is in the original, and its title."""
    from ..env import video_studio as vs
    from .files import resolve
    if vs.is_link(source):
        path, info = vs.fetch(source, start, end, height)
        return path, start if end else 0.0, str(info.get("title") or "video"), info
    p = resolve(source)
    if not p.is_file():
        raise FileNotFoundError(f"there's no video at {p}")
    return p, 0.0, p.stem, {}


def _player(ctx, op: str, by: float = 0, at: float = 0, x: float = 50, y: float = 50) -> dict | None:
    from ..browser_pane import get_browser
    got = get_browser().js(PLAYER % (json.dumps({"by": by, "at": at, "x": x, "y": y}), json.dumps(op)))
    return None if not got or got == "none" else json.loads(got)


def _open(ctx, source: str) -> str:
    from ..browser_pane import get_browser
    from ..env import video_studio as vs
    from .files import resolve
    b = get_browser()
    if vs.is_link(source):
        b.open(source)
    else:
        p = resolve(source)
        if not p.is_file():
            raise FileNotFoundError(f"there's no video at {p}")
        b.open(p.as_uri())
    b.show()
    b.wait_loaded()
    return source


def _control(ctx, op: str, value: str, x: float, y: float) -> str:
    from ..browser_pane import get_browser
    from ..core import runtime
    from ..env import video_studio as vs
    op = {"skip": "forward", "fast_forward": "forward", "rewind": "back", "resume": "play", "stop": "pause", "where": "status"}.get(op, op)
    if op == "fullscreen":
        get_browser().key("f")
        runtime.sleep(1)
        op = "status"
    amount = vs.seconds(value) if op == "seek" or (op in ("forward", "back") and value) else 0.0
    if op in ("forward", "back"):
        amount = amount or 10
    if op in ("speed", "volume", "zoom"):
        m = re.search(r"[\d.]+", str(value or ""))
        amount = float(m.group(0)) if m else {"speed": 1, "volume": 50, "zoom": 2}[op]
        if op == "volume" and "%" not in str(value) and amount <= 1:
            amount *= 100
    before = _player(ctx, "status")
    if before is None:
        for _ in range(12):                 # the page may still be putting its player together
            runtime.sleep(0.7)
            before = _player(ctx, "status")
            if before:
                break
        else:
            return "Error: there's no video on the page in my browser. Open it first with action open."
    _player(ctx, op, by=amount, at=amount, x=x, y=y)
    runtime.sleep(1.1 if op in ("seek", "forward", "back", "play") else 0.4)
    s = _player(ctx, "status") or before
    state = f"{'paused' if s['paused'] else 'playing'} at {vs.clock(s['at'])} of {vs.clock(s['of'])}, speed {s['speed']:g}x, " + \
        ("muted" if s["muted"] else f"volume {s['volume']}%") + (f", zoomed in {s['zoom']:g}x" if s["zoom"] > 1 else "") + \
        (" (an advert is showing)" if s["ad"] else "")
    if op == "play" and s["paused"]:
        return f"Error: it's still {state}. Click the video itself to start it."
    return f"Done: {op}. The video '{s['title']}' is {state}."


def _look(ctx, question: str) -> str:
    """Pause on what's in the player now and really look at it."""
    from ..browser_pane import get_browser
    from ..env import video_studio as vs
    from .helpers import helper_vision
    s = _player(ctx, "status")
    if s is None:
        return "Error: there's no video on the page in my browser."
    seen = helper_vision(ctx, "This is a video player at " + vs.clock(s["at"]) + ". " + (question or "Describe exactly what the video shows.") +
                         " Speak about the video's picture, not the page around it. Say it if you can't tell.", get_browser().screenshot())
    return f"At {vs.clock(s['at'])} of '{s['title']}': {seen}"


WATCH = ("You are watching {part} of the video \"{title}\". The time in the video is written in the corner of every picture. What is said, with times:\n"
         "{said}\n\n{ask}\nUse what you SEE and what you hear, give the times (m:ss) of what you mention, and never invent anything: if it isn't "
         "there, say so.")


def _see(ctx, prompt: str, frames: list) -> str:
    from ..brains import AllBrainsBusy
    from ..env import video_studio as vs
    from .eyes import make_mp4
    from .helpers import helper_vision
    try:
        t0 = frames[0][0]
        span = max(1.0, frames[-1][0] - t0)
        squeeze = max(1.0, span / 100)              # far-apart frames play faster, so the model still sees every one
        clip = [((t - t0) / squeeze, f) for t, f in frames]
        return ctx.router.video(prompt, make_mp4(clip, 640), None, fps=min(5.0, max(0.5, len(frames) / (span / squeeze))))[0]
    except AllBrainsBusy:
        pass
    every = max(1, len(frames) // 16)
    return helper_vision(ctx, "(These are pictures from the video in order, left to right, top to bottom.) " + prompt, vs.sheet(frames[::every][:16]))


def _watch(ctx, source: str, question: str, start: float, end: float) -> str:
    from ..core import runtime
    from ..env import video_studio as vs
    words, info = [], {}
    if vs.is_link(source):
        info = vs.about_link(source)
        total = float(info.get("duration") or 0)
        if info.get("is_live"):
            return "Error: that's a live stream; open it in the player and look instead (action open, then look)."
        end = min(end or total, total) if total else end
        said = vs.captions_of(info)
        # only what's needed is fetched, small: enough to see, quick on a slow connection
        path, off, title, _ = _get(source, start, end if start or end < total else 0, 360)
    else:
        path, off, title, _ = _get(source)
        said, total = [], vs.probe(path)["seconds"]
        end = min(end or total, total)
    if end - start < 0.3:
        return f"Error: nothing to watch between {vs.clock(start)} and {vs.clock(end)} (it's {vs.clock(total)} long)."
    if not said:
        words = vs.words_of(path, start - off, end - off)
        said = [(a + off, b + off, w) for a, b, w in vs.lines(words)]
    said = [x for x in said if x[1] >= start and x[0] <= end]
    ask = question or "Tell what happens from beginning to end: who and what is seen, what they do, text on the screen, the key moments."
    span = end - start
    piece = 90 if span <= 180 else 240 if span <= 1200 else span / 6         # long videos are watched in parts, thinner
    parts, notes, a = [], [], start
    while a < end - 0.3:
        parts.append((a, min(end, a + piece)))
        a += piece
    for i, (a, b) in enumerate(parts):
        runtime.check()
        ctx.extra.get("hud") and ctx.extra["hud"].set_state("thinking", f"Watching {vs.clock(a)} to {vs.clock(b)}")
        count = int(max(8, min(120, (b - a) * (2 if b - a <= 30 else 1 if b - a <= 95 else 0.4))))
        fr = [(t + off, f) for t, f in vs.frames(path, a - off, b - off, count)]
        if not fr:
            continue
        text = "\n".join(f"[{vs.clock(x)}] {w}" for x, y, w in said if y >= a and x <= b) or "(nobody speaks)"
        notes.append((a, b, _see(ctx, WATCH.format(part=f"{vs.clock(a)} to {vs.clock(b)}", title=title, said=truncate(text, 9000), ask=ask), fr)))
    if not notes:
        return "Error: I couldn't get any pictures out of that video."
    head = f"Watched '{title}' from {vs.clock(start)} to {vs.clock(end)} (it's {vs.clock(total)} long), with sound" + \
        (" (nobody speaks)" if not said else "") + ".\n"
    body = notes[0][2] if len(notes) == 1 else "\n\n".join(f"[{vs.clock(a)}-{vs.clock(b)}] {t}" for a, b, t in notes)
    quotes = "" if not said or len(notes) > 3 else "\n\nWhat is said:\n" + truncate("\n".join(f"[{vs.clock(x)}] {w}" for x, _, w in said), 3500)
    return head + body + quotes


def _clip(source: str, start: float, end: float, output: str) -> str:
    from ..env import video_studio as vs
    if end <= start:
        return "Error: give start and end (like 1:20 and 1:45)."
    if vs.is_link(source):
        total = float(vs.about_link(source).get("duration") or 0)       # known before anything is fetched
        if total and start >= total:
            return f"Error: the video is only {vs.clock(total)} long."
        path, off, title, info = _get(source, max(0, start - 1), min(end + 1, total) if total else end + 1, 720)
    else:
        path, off, title, _ = _get(source)
        total = vs.probe(path)["seconds"]
    if total and start >= total:
        return f"Error: the video is only {vs.clock(total)} long."
    end = min(end, total) if total else end
    # a fetched part begins at (or, when the site only cuts at certain points, a little before) the asked time
    out = vs.cut(path, start - off, end - off, _out(output, f"{title} {vs.clock(start).replace(':', '.')}-{vs.clock(end).replace(':', '.')}"))
    got = vs.probe(out)
    if abs(got["seconds"] - (end - start)) > 1.5:
        return f"Error: the clip came out {got['seconds']:.1f} s long instead of {end - start:.1f} s ({out})."
    return f"Clip saved: {out} ({got['seconds']:.1f} s, {got['width']}x{got['height']}, {'with' if got['sound'] else 'no'} sound), from '{title}'."


def _edit(ctx, clips: list, output: str, shape: str, transition: str, captions: str, music: str, title: str, look: str, fill: str) -> str:
    from ..env import video_studio as vs
    from .files import resolve
    from .helpers import helper_vision
    if isinstance(clips, str):
        clips = json.loads(clips)
    ready = []
    for c in clips or []:
        c = dict(c) if isinstance(c, dict) else {"source": str(c)}
        src = str(c.get("source") or c.get("path") or "")
        a, b = vs.seconds(c.get("start")), vs.seconds(c.get("end"))
        if vs.is_link(src):
            path, off, _, _ = _get(src, max(0, a - 1), b + 1, 720) if b else _get(src)
            c.update(start=a - off, end=(b - off) if b else None)
        else:
            path = resolve(src)
            if not path.is_file():
                return f"Error: there's no file at {path}."
        c["path"] = str(path)
        ready.append(c)
    if not ready:
        return "Error: give me `clips`: a list of {source, start, end, ...}."
    tune = ""
    if music:
        tune = str(resolve(music)) if not vs.is_link(music) else str(_get(music, 0, 0, 360)[0])
        if not Path(tune).is_file():
            return f"Error: there's no music file at {tune}."
    cap = "" if str(captions or "").lower() in ("", "none", "no", "false") else "classic" if "classic" in str(captions).lower() else "pop"
    out = _out(output, title or "Edit")
    got = vs.edit(ready, out, shape or "16:9", (transition or "cut").lower(), cap, tune, title=title or "", look=(look or "none").lower(),
                  fill=(fill or "blur").lower())
    faults = []
    if abs(got["seconds"] - got["expected"]) > 1:
        faults.append(f"it's {got['seconds']:.1f} s long instead of {got['expected']:.1f} s")
    if cap and not got["spoken"]:
        faults.append("no captions, because nobody speaks in it")
    try:                                    # look at the finished film before calling it finished
        seen = helper_vision(ctx, "These are pictures from a video that was just edited, in order. In at most 4 short sentences: what does it show, "
                             "are titles and captions readable and inside the picture, and is anything wrong (black pictures, cut-off faces or "
                             "text, things covering each other)?", vs.sheet(vs.frames(out, 0, got["seconds"], 12, 480)))
    except Exception as e:
        seen = f"(I couldn't look at it: {e})"
    return (f"Edited video saved: {out} ({got['seconds']:.1f} s, {got['width']}x{got['height']}, {got['clips']} clips"
            + (f", {got['spoken']} words captioned" if cap and got["spoken"] else "") + ")."
            + (f"\nNot as asked: {'; '.join(faults)}." if faults else "") + f"\nLooking at the result: {seen}")


@tool("video",
      "Watch, control, cut and edit videos (files, YouTube and other links). watch: really see and hear a video (or start-end of it) and answer "
      "`question` with times. open: put it in the player in your browser; then control with op = play, pause, seek (value 1:30), forward / back "
      "(value seconds), speed (0.25-2), volume, mute, unmute, zoom (value 1-6, x y = where to look in %), fullscreen, status; look: describe what "
      "is on now. clip: save start-end of a file or link. edit: make a finished video from `clips` in order, each {source (video or picture), start, "
      "end, speed, volume, zoom, x, y, text, position (top, center, bottom), look, move (in, out)}, plus shape (16:9, 9:16 for TikTok/Reels, 1:1, "
      "4:5), transition, captions (pop or classic: made from the speech), music (file), title, look, fill. Results go to Videos\\Junior. To edit "
      "well: watch first, pick the strongest moments, open with the best one, cut the dead air, keep it moving.",
      {"action": {"type": "string", "enum": ["watch", "open", "control", "look", "clip", "edit", "info"]}, "source": {"type": "string"},
       "question": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
       "op": {"type": "string"}, "value": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"},
       "clips": {"type": "array", "items": {"type": "object"}}, "output": {"type": "string", "description": "file name"},
       "shape": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:5"]},
       "transition": {"type": "string", "enum": ["cut", "fade", "dissolve", "slide", "wipe", "zoom", "black", "circle", "up", "blur"]},
       "captions": {"type": "string", "enum": ["none", "pop", "classic"]}, "music": {"type": "string"}, "title": {"type": "string"},
       "look": {"type": "string", "enum": ["none", "warm", "cool", "vivid", "cinematic", "bw", "vintage"]},
       "fill": {"type": "string", "enum": ["blur", "crop", "bars"], "description": "when the shape differs: blurred sides, crop to fill, black bars"}},
      ["action"], group="video")
def video(ctx, action: str, source: str = "", question: str = "", start: str = "", end: str = "", op: str = "status", value: str = "",
          x: float = 50, y: float = 50, clips: list | None = None, output: str = "", shape: str = "16:9", transition: str = "cut",
          captions: str = "none", music: str = "", title: str = "", look: str = "none", fill: str = "blur"):
    from ..env import video_studio as vs
    DATA.mkdir(exist_ok=True)
    try:
        if action == "control":
            return _control(ctx, (op or "status").lower().replace(" ", "_"), value, x, y)
        if action == "look":
            return _look(ctx, question)
        if action == "edit":
            return _edit(ctx, clips or [], output, shape, transition, captions, music, title, look, fill)
        if not source:
            return "Error: which video? Give source: a file or a link."
        if action == "open":
            _open(ctx, source)
            return _control(ctx, "play", "", 50, 50).replace("Done: play.", "Opened it in my browser.")
        if action == "clip":
            return _clip(source, vs.seconds(start), vs.seconds(end), output)
        if action == "info":
            if vs.is_link(source):
                i = vs.about_link(source)
                return (f"'{i.get('title')}' by {i.get('uploader')}, {vs.clock(float(i.get('duration') or 0))} long, uploaded {i.get('upload_date')}, "
                        f"{i.get('view_count')} views.\n{truncate(str(i.get('description') or ''), 800)}" +
                        ("\nChapters: " + "; ".join(f"{vs.clock(c['start_time'])} {c['title']}" for c in i["chapters"]) if i.get("chapters") else ""))
            path, *_ = _get(source)
            g = vs.probe(path)
            return f"{path}: {vs.clock(g['seconds'])} long, {g['width']}x{g['height']}, {g['fps']} pictures a second, {'with' if g['sound'] else 'no'} sound."
        return _watch(ctx, source, question, vs.seconds(start), vs.seconds(end))
    except (ValueError, RuntimeError, FileNotFoundError, OSError) as e:
        return f"Error: {truncate(str(e), 700)}"
    except Exception as e:
        if type(e).__name__ in ("DownloadError", "ExtractorError"):
            return f"Error: that link wouldn't give me the video: {truncate(re.sub(chr(27) + r'.*?m', '', str(e)), 400)}"
        raise
