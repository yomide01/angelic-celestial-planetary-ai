"""The machinery behind the `video` tool: getting a video (file or link), hearing it (transcript with times), seeing it
(frames with the time written on them), cutting it, and a real edit: several clips on a timeline with crops, zooms, speed,
looks, titles, transitions, captions, music that steps back when someone speaks, and even loudness.

FFmpeg does the heavy lifting (imageio-ffmpeg brings it along), at low priority so the laptop stays usable.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from ..config import DATA

log = logging.getLogger("angelic.video")
CACHE = DATA / "video"
PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
SIZES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1080, 1080), "4:5": (864, 1080)}
LOOKS = {
    "none": "", "warm": "eq=saturation=1.12:contrast=1.04,colorbalance=rs=.06:gs=.01:bs=-.06:rm=.04:bm=-.04",
    "cool": "eq=saturation=1.05:contrast=1.05,colorbalance=rs=-.05:bs=.07:rm=-.03:bm=.04",
    "vivid": "eq=saturation=1.35:contrast=1.1:brightness=0.01,unsharp=5:5:0.5",
    "cinematic": "eq=contrast=1.12:saturation=0.92:gamma=0.96,colorbalance=rs=-.05:bs=.06:rh=.06:bh=-.05,vignette=PI/5",
    "bw": "hue=s=0,eq=contrast=1.15", "vintage": "curves=vintage,eq=saturation=0.85,vignette=PI/4.5",
}
TRANSITIONS = {"fade": "fade", "dissolve": "dissolve", "slide": "slideleft", "wipe": "wipeleft", "zoom": "zoomin", "black": "fadeblack",
               "circle": "circleopen", "up": "slideup", "blur": "hblur"}
WORDS = {"left": 15, "top": 15, "center": 50, "centre": 50, "middle": 50, "right": 85, "bottom": 85, "slow": 0.5, "normal": 1, "fast": 2}


def number(v, default: float, most: float = 0) -> float:
    """2, "2x", "1.5", "50%" or a word like "left" as a number. Above `most`, percent was meant (volume 80 = 0.8)."""
    if v in (None, "") or isinstance(v, bool):
        return default
    m = re.search(r"-?\d*\.?\d+", str(v))
    if not m and str(v).strip().lower() not in WORDS:
        raise ValueError(f"I can't read {v!r} as a number")
    n = float(m.group(0)) if m else float(WORDS[str(v).strip().lower()])
    return n / 100 if most and (n > most or "%" in str(v)) else n


def shape_of(name) -> str:
    s = re.sub(r"[x/ ]+", ":", str(name or "16:9").strip().lower())
    if s in SIZES:
        return s
    return ("9:16" if re.search(r"vert|portrait|tall|tiktok|reel|short|story", s) else "4:5" if "4:5" in s else "1:1" if "squ" in s else "16:9")


def look_of(name) -> str:
    s = str(name or "none").strip().lower()
    return "bw" if re.search(r"black|b&w|b/w|mono|gr[ae]y", s) else s if s in LOOKS else "none"


def seconds(t, default: float = 0.0) -> float:
    """90, "90", "1:30", "0:01:30.5" or "1m30s" as seconds."""
    if t in (None, ""):
        return default
    if isinstance(t, (int, float)):
        return float(t)
    s = str(t).strip().lower()
    if re.fullmatch(r"\d*(:\d*){1,2}(\.\d+)?", s):
        out = 0.0
        for part in s.split(":"):
            out = out * 60 + float(part or 0)
        return out
    m = re.fullmatch(r"(?:([\d.]+)\s*h(?:ours?|rs?)?)?[\s,]*(?:([\d.]+)\s*m(?:in(?:ute)?s?)?)?[\s,]*(?:(\d+\.?\d*|\.\d+)\s*(?:s(?:ec(?:ond)?s?)?)?)?", s)
    if m and any(m.groups()):
        return float(m.group(1) or 0) * 3600 + float(m.group(2) or 0) * 60 + float(m.group(3) or 0)
    raise ValueError(f"I can't read the time {t!r}: use 1:30 or 90")


def clock(s: float) -> str:
    s = max(0.0, s)
    h, m = int(s // 3600), int(s % 3600 // 60)
    return f"{h}:{m:02d}:{int(s % 60):02d}" if h else f"{m}:{int(s % 60):02d}"


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args: list, cwd=None, timeout: float = 1800) -> str:
    """FFmpeg at low priority; "stop" ends it. Raises with the real reason when it fails."""
    from ..core import runtime
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err:
        p = subprocess.Popen([ffmpeg(), "-hide_banner", "-loglevel", "warning", "-y", *map(str, args)], cwd=cwd, stdout=subprocess.DEVNULL,
                             stderr=err, stdin=subprocess.DEVNULL, creationflags=0x08000000 | 0x00004000)
        end = runtime.awake() + timeout
        try:
            while p.poll() is None:
                runtime.sleep(0.2)
                if runtime.awake() > end:
                    raise RuntimeError(f"the video work took more than {int(timeout / 60)} minutes")
        finally:
            if p.poll() is None:
                p.kill()
        err.seek(0)
        said = err.read()
    if p.returncode:
        raise RuntimeError(" ".join(re.sub(r"\[[^\]]*@ [^\]]*\] ", "", said).split())[:600] or f"FFmpeg stopped with code {p.returncode}")
    return said


def probe(path) -> dict:
    import av
    with av.open(str(path)) as box:
        v = next((s for s in box.streams if s.type == "video"), None)
        a = next((s for s in box.streams if s.type == "audio"), None)
        got = {"seconds": float(box.duration or 0) / 1e6, "width": v.width if v else 0, "height": v.height if v else 0,
               "fps": round(float(v.average_rate or 0), 2) if v else 0, "sound": a is not None}
        try:
            if v and next(box.decode(v)).rotation % 180:     # phones film sideways and say so in the file
                got["width"], got["height"] = got["height"], got["width"]
        except (av.FFmpegError, StopIteration):
            pass
    if got["seconds"] <= 0 and (v or a):                     # a recording that doesn't say how long it is: read to its end
        with av.open(str(path)) as box:
            for pk in box.demux(video=0) if v else box.demux(audio=0):
                if pk.pts is not None:
                    got["seconds"] = max(got["seconds"], float((pk.pts + (pk.duration or 0)) * pk.time_base))
    return got


# ── getting it ──
def is_link(source: str) -> bool:
    return bool(re.match(r"https?://", source or ""))


def _ydl(**more):
    import yt_dlp
    from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
    FFmpegPostProcessor._ffmpeg_location.set(ffmpeg())       # the option alone isn't seen by the part that fetches only a stretch
    return yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True, "ffmpeg_location": ffmpeg(), "retries": 10,
                             "fragment_retries": 20, "socket_timeout": 30, "logger": log, "js_runtimes": {"deno": {}, "node": {}}, **more})


def about_link(url: str) -> dict:
    CACHE.mkdir(parents=True, exist_ok=True)
    with _ydl(skip_download=True) as y:
        i = y.extract_info(url, download=False)
    return i["entries"][0] if i.get("entries") else i


def fetch(url: str, start: float = 0, end: float = 0, height: int = 720) -> tuple[Path, dict]:
    """The video behind a link, or only the part that's needed (small on a slow connection). Kept for reuse."""
    import yt_dlp
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.iterdir():
        if old.is_file() and time.time() - old.stat().st_mtime > 3 * 86400:
            old.unlink(missing_ok=True)
    info = about_link(url)
    part = f"_{int(start)}-{int(end)}" if end else ""
    stem = re.sub(r"[^\w-]+", "", str(info.get("id"))) + f"_{height}{part}"
    have = next((f for f in CACHE.glob(stem + ".*") if f.suffix in (".mp4", ".mkv", ".webm")), None)
    if have is None:
        opts = {"format": f"bv*[height<={height}][vcodec^=avc1]+ba[ext=m4a]/b[height<={height}][ext=mp4]/bv*[height<={height}]+ba/b",
                "outtmpl": str(CACHE / (stem + ".%(ext)s")), "merge_output_format": "mp4"}
        if end:
            opts.update(download_ranges=yt_dlp.utils.download_range_func(None, [(start, end)]), force_keyframes_at_cuts=True)
        with _ydl(**opts) as y:
            y.download([url])
        have = next((f for f in CACHE.glob(stem + ".*") if f.suffix in (".mp4", ".mkv", ".webm")), None)
        if have is None:
            raise RuntimeError("the video could not be fetched from that link")
    return have, info


# ── hearing it ──
def captions_of(info: dict) -> list[tuple[float, float, str]]:
    """The subtitles a site already has for a video: [(start, end, words)]."""
    import httpx
    for kind in ("subtitles", "automatic_captions"):
        subs = info.get(kind) or {}
        lang = next((k for k in ("en", "en-orig", "en-US", "en-GB") if k in subs), None) or (
            next(iter(subs), None) if kind == "subtitles" else None)
        url = next((f["url"] for f in subs.get(lang) or [] if f.get("ext") == "json3"), None)
        if not url or not str(url).lower().startswith(("http://", "https://")):
            continue
        try:
            r = httpx.get(url, timeout=30, follow_redirects=True)
            if r.status_code != 200 or len(r.content) > 10 * 1024 * 1024:
                continue
            ev = r.json().get("events") or []
        except (OSError, ValueError, httpx.HTTPError):
            continue
        out = []
        for e in ev:
            text = "".join(s.get("utf8", "") for s in e.get("segs") or []).strip()
            if text:
                a = e.get("tStartMs", 0) / 1000
                out.append((a, a + e.get("dDurationMs", 2000) / 1000, " ".join(text.split())))
        if out:
            return out
    return []


def words_of(path, start: float = 0, end: float = 0) -> list[tuple[float, float, str]]:
    """Every spoken word with its time. Groq's free Whisper first (fast), the laptop's own when it's not available."""
    import httpx
    if not probe(path)["sound"]:
        return []
    out: list[tuple[float, float, str]] = []
    total = (end or probe(path)["seconds"]) - start
    with tempfile.TemporaryDirectory(prefix="angelic_v") as tmp:
        for i in range(int(total // 600) + 1):
            off, long = start + i * 600, min(600, total - i * 600)
            if long < 0.3:
                break
            snd = Path(tmp) / f"s{i}.mp3"
            run(["-ss", off, "-t", long, "-i", path, "-vn", "-ac", 1, "-ar", 16000, "-b:a", "48k", snd])
            got = None
            if os.getenv("GROQ_API_KEY"):
                try:
                    r = httpx.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=120,
                                   headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
                                   files={"file": ("a.mp3", snd.read_bytes(), "audio/mpeg")},
                                   data={"model": "whisper-large-v3-turbo", "response_format": "verbose_json",
                                         "timestamp_granularities[]": ["word", "segment"]})
                    if r.status_code == 200:
                        said = r.json()         # in music and silence it "hears" a word or two, and is unsure of them itself
                        empty = [(s["start"], s["end"]) for s in said.get("segments") or []
                                 if len(s["text"].split()) <= 3 and s.get("avg_logprob", 0) < -0.7]
                        got = [(w["start"], w["end"], w["word"].strip()) for w in said.get("words") or []
                               if not any(a - 0.05 <= (w["start"] + w["end"]) / 2 <= b + 0.05 for a, b in empty)]
                    else:
                        log.info("cloud transcript: %s %s", r.status_code, r.text[:120])
                except Exception as e:
                    log.info("cloud transcript: %s", e)
            if got is None:
                got = _hear_here(snd)
            out += [(a + off, b + off, w) for a, b, w in got if re.search(r"\w", w)]
    return out


def _hear_here(snd: Path) -> list[tuple[float, float, str]]:
    import av
    import numpy as np
    from faster_whisper import WhisperModel
    pcm = []
    with av.open(str(snd)) as box:
        res = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for fr in box.decode(audio=0):
            pcm += [f.to_ndarray().ravel() for f in res.resample(fr)]
    if not pcm:
        return []
    model = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=2, download_root=str(DATA / "models"))
    segs, _ = model.transcribe(np.concatenate(pcm).astype(np.float32) / 32768, beam_size=1, vad_filter=True, word_timestamps=True)
    return [(w.start, w.end, w.word.strip()) for s in segs for w in s.words or []]


def lines(words: list[tuple[float, float, str]], most: int = 14) -> list[tuple[float, float, str]]:
    """Words joined into readable lines."""
    out: list[list] = []
    for a, b, w in words:
        if out and a - out[-1][1] < 0.9 and len(out[-1][2].split()) < most and not re.search(r"[.!?]$", out[-1][2]):
            out[-1][1], out[-1][2] = b, out[-1][2] + " " + w
        else:
            out.append([a, b, w])
    return [tuple(x) for x in out]


# ── seeing it ──
def frames(path, start: float, end: float, count: int, width: int = 640) -> list[tuple[float, object]]:
    """Frames spread over a part of the video, each with its time written in the corner: [(time, picture)]."""
    import av
    import cv2
    import numpy as np
    out, span = [], max(0.1, end - start)
    gap = span / max(1, count)
    with av.open(str(path)) as box:
        v = box.streams.video[0]
        v.thread_type = "AUTO"
        base = float(v.start_time * v.time_base) if v.start_time else 0.0

        def add(fr, t):
            side = fr.rotation % 180 != 0
            fw, fh = (fr.height, fr.width) if side else (fr.width, fr.height)
            h = max(2, int(fh * width / fw) // 2 * 2)
            img = fr.to_ndarray(format="bgr24", width=h if side else width, height=width if side else h)
            if fr.rotation:
                img = np.ascontiguousarray(np.rot90(img, round(fr.rotation / 90)))
            cv2.rectangle(img, (0, 0), (92, 26), (0, 0, 0), -1)
            cv2.putText(img, clock(t), (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            out.append((t, img))
        if gap > 4:                              # far apart: jump from one to the next
            for i in range(count):
                want = start + gap * (i + 0.5)
                box.seek(int((want + base) / v.time_base), stream=v)
                for fr in box.decode(v):
                    if fr.time is not None and fr.time - base >= want - 0.05:
                        add(fr, fr.time - base)
                        break
        else:
            box.seek(int((start + base) / v.time_base), stream=v)
            want, held = start, None                 # held = the picture on screen until the next one comes
            for fr in box.decode(v):
                t = (fr.time or 0) - base
                if t > end:
                    break
                if t >= want - 0.02:
                    add(fr, t)
                    while want <= t + 0.02:
                        want += gap
                held = fr
            if held is not None and not out:
                add(held, start)
    return out


def sheet(fr: list, across: int = 4) -> bytes:
    """All frames on one picture, in reading order."""
    import cv2
    import numpy as np
    if not fr:
        raise RuntimeError("no pictures could be read from the video")
    w = 1280 // across
    h = max(2, int(fr[0][1].shape[0] * w / fr[0][1].shape[1]))
    tiles = [cv2.resize(f, (w, h)) for _, f in fr]
    while len(tiles) % across:
        tiles.append(np.zeros_like(tiles[0]))
    return cv2.imencode(".jpg", np.vstack([np.hstack(tiles[i:i + across]) for i in range(0, len(tiles), across)]),
                        [cv2.IMWRITE_JPEG_QUALITY, 78])[1].tobytes()


# ── making it ──
def cut(path, start: float, end: float, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["-ss", start, "-i", path, "-t", end - start, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-b:a", "160k", "-movflags", "+faststart", out])
    return out


def _ass(words: list[tuple[float, float, str]], w: int, h: int, style: str) -> str:
    """Captions: "pop" = a few big words at a time with the spoken one lit up; "classic" = lines at the bottom."""
    pop = style != "classic"
    size, edge = (int(min(w, h) * 0.085), 5) if pop else (int(min(w, h) * 0.05), 3)
    margin = int(h * (0.24 if h > w else 0.12)) if pop else int(h * 0.06)

    def t(s):
        c = max(0, int(round(s * 100)))
        return f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"

    def safe(x):
        return x.replace("\\", "").replace("{", "(").replace("}", ")")
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, "
            "PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
            f"Style: Main,{'Arial Black' if pop else 'Arial'},{size},&H00FFFFFF,&H00000000,&H80000000,-1,1,{edge},{1 if pop else 0},2,"
            f"{int(w * .06)},{int(w * .06)},{margin}\n\n[Events]\nFormat: Layer, Start, End, Style, Text\n")
    ev = []
    for a, b, text in ([] if pop else lines(words, 9)):
        ev.append(f"Dialogue: 0,{t(a)},{t(b + .15)},Main,{safe(text)}")
    if pop:
        group: list = []
        groups = []
        last = -1.0
        for a, b, text in words:                # every word begins after the one before it, or two captions show at once
            last = max(a, last + 0.06)
            x = (last, max(b, last + 0.06), text)
            if group and (len(group) >= 3 or x[0] - group[-1][1] > 0.6 or re.search(r"[.!?,]$", group[-1][2])
                          or sum(len(g[2]) for g in group) + len(x[2]) > 18):
                groups.append(group)
                group = []
            group.append(x)
        if group:
            groups.append(group)
        for n, g in enumerate(groups):
            stop = min(g[-1][1] + 0.35, groups[n + 1][0][0] if n + 1 < len(groups) else 1e9)
            for i, x in enumerate(g):
                till = g[i + 1][0] if i + 1 < len(g) else stop
                text = " ".join((r"{\c&H00D7FF&\fscx108\fscy108}" + safe(y[2]).upper() + r"{\r}") if k == i else safe(y[2]).upper()
                                for k, y in enumerate(g))
                ev.append(f"Dialogue: 0,{t(x[0])},{t(till)},Main,{text}")
    return head + "\n".join(ev) + "\n"


def _write(text: str, w: int, h: int, position: str, low: float, out: Path) -> None:
    """Words on a see-through picture the size of the film: white with a black edge, wrapped and sized to fit, emoji in colour."""
    from PIL import Image, ImageDraw, ImageFont
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    text = re.sub("[\u200d\ufe0e\ufe0f\u200b]", "", text)

    def faces(size):
        return [ImageFont.truetype(str(fonts / f), size) for f in ("arialbd.ttf", "seguiemj.ttf", "seguisym.ttf", "msyhbd.ttc") if (fonts / f).exists()]
    probe_faces = faces(40)
    blank = [bytes(f.getmask("\uffff")) for f in probe_faces]
    which = {c: next((i for i, f in enumerate(probe_faces) if bytes(f.getmask(c)) != blank[i]), 0) for c in set(text) if not c.isspace()}

    def runs(row):
        """The row in pieces that one font can write."""
        got: list = []
        for c in row:
            i = which.get(c, got[-1][0] if got else 0)
            if got and got[-1][0] == i:
                got[-1][1] += c
            else:
                got.append([i, c])
        return got
    size, room, top_room = int(min(w, h) * (0.085 if len(text) < 28 else 0.06)), w * 0.88, h * 0.5
    while True:
        ff = faces(size)

        def wide(row):
            return sum(ff[i].getlength(t) for i, t in runs(row))
        rows: list[str] = []
        for word in text.split():
            if rows and wide(rows[-1] + " " + word) <= room:
                rows[-1] += " " + word
            else:
                rows.append(word)
        if size <= 14 or (len(rows) * size * 1.25 <= top_room and all(wide(r) <= room for r in rows)):
            break
        size = int(size * 0.92)
    img = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(img)
    tall = len(rows) * size * 1.25
    y = {"top": h * 0.09, "bottom": h * low - tall}.get(position, (h - tall) / 2)
    for row in rows:
        x = (w - wide(row)) / 2
        for i, t in runs(row):
            d.text((x, y + size), t, font=ff[i], anchor="ls", fill="white", stroke_width=0 if i == 1 else max(2, size // 14), stroke_fill=(0, 0, 0, 215),
                   embedded_color=i == 1)
            x += ff[i].getlength(t)
        y += size * 1.25
    img.save(out)


def _still(path, out: Path) -> Path:
    """A picture ready for the film: turned the right way, on white where it's see-through, and no larger than needed."""
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((2560, 2560))
        im = im.convert("RGBA")
        flat = Image.new("RGB", im.size, "white")
        flat.paste(im, mask=im.getchannel("A"))
        flat.save(out, quality=93)
    return out


def _atempo(speed: float) -> str:
    steps = []
    while speed > 2:
        steps.append("atempo=2")
        speed /= 2
    while speed < 0.5:
        steps.append("atempo=0.5")
        speed /= 0.5
    return ",".join([*steps, f"atempo={speed:.4f}"])


def edit(clips: list[dict], out: Path, shape: str = "16:9", transition: str = "cut", captions: str = "", music: str = "",
         music_volume: float = 0.18, title: str = "", look: str = "none", fill: str = "blur") -> dict:
    """Put clips on a timeline and render them. Each clip: path, start, end, speed, volume, zoom, x, y, text, position, look, move."""
    w, h = SIZES[shape_of(shape)]
    fps, transition, fill = 30, str(transition or "cut").lower(), str(fill or "blur").lower()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="angelic_edit"))
    try:
        f = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "ariblk.ttf"
        if f.exists():
            shutil.copyfile(f, work / f.name)
        plan = []
        for i, c in enumerate(clips):
            pic = str(c["path"]).lower().endswith(PICTURES)
            speed = min(8.0, max(0.1, number(c.get("speed"), 1, 16)))
            info = {"seconds": 1e9, "sound": False, "width": 1} if pic else probe(c["path"])
            if not info["width"]:
                raise ValueError(f"clip {i + 1} has only sound, no picture: give it as `music` instead")
            a = max(0.0, seconds(c.get("start")))
            b = min(seconds(c.get("end")) or (a + 4 if pic else info["seconds"]), info["seconds"])
            if b - a < 0.1:
                raise ValueError(f"clip {i + 1} is empty: it runs from {clock(a)} to {clock(b)}" + ("" if pic else f" (the video is {clock(info['seconds'])} long)"))
            plan.append((pic, speed, info["sound"], a, b, (b - a) / speed))
        lengths = [p[5] for p in plan]
        gap = min(0.5, min(lengths) / 2.2) if transition not in ("cut", "none", "no", "") and len(clips) > 1 else 0.0
        gap = gap if gap >= 0.1 else 0.0            # the shortest clip decides how long a transition can be
        inputs, chain, stills = [], [], []
        for i, (c, (pic, speed, sound, a, b, long)) in enumerate(zip(clips, plan)):
            inputs += (["-loop", 1, "-framerate", fps, "-t", f"{long:.3f}", "-i", _still(c["path"], work / f"p{i}.jpg")] if pic
                       else ["-ss", a, "-t", b - a, "-i", c["path"]])
            # times are kept as they are in the file, so sound that begins later than the picture stays in step; a short picture is held
            v = [f"[{i}:v]setpts=PTS/{1 if pic else speed},fps={fps}:start_time=0,tpad=stop=-1:stop_mode=clone,trim=duration={long:.3f},setsar=1"]
            z = min(6.0, max(1.0, number(c.get("zoom"), 1, 6)))
            if z > 1:       # look closer at a point (x, y in percent of the picture)
                x, y = (min(100, max(0, number(c.get(k), 50))) / 100 for k in ("x", "y"))
                v.append(f"crop=iw/{z}:ih/{z}:(iw-iw/{z})*{x}:(ih-ih/{z})*{y}")
            if fill in ("crop", "cover", "zoom"):
                v.append(f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}")
            elif fill in ("bars", "black", "fit", "contain"):
                v.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
            else:           # the picture itself, large and blurred, fills what would be black bars
                v.append(f"split[a{i}][b{i}];[a{i}]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,crop={w // 4}:{h // 4},"
                         f"boxblur=8:2,scale={w}:{h},eq=brightness=-0.08[bg{i}];[b{i}]scale={w}:{h}:force_original_aspect_ratio=decrease"
                         f"[fg{i}];[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2")
            v.append("setsar=1,format=yuv420p")
            move = str(c.get("move") or "").lower().replace("zoom", "").strip(" _-")
            if move in ("in", "out"):       # a slow push in or out, between the pixels so it doesn't shake
                n = max(1, int(long * fps))
                q = f"0.054*min(on/{n}\\,1)" if move == "in" else f"0.054*(1-min(on/{n}\\,1))"
                v.append(f"perspective=x0=W*{q}:y0=H*{q}:x1=W*(1-{q}):y1=H*{q}:x2=W*{q}:y2=H*(1-{q}):x3=W*(1-{q}):y3=H*(1-{q}):eval=frame")
            style = LOOKS[look_of(c.get("look") or look)]
            if style:
                v.append(style)
            texts = [(str(c["text"]), next((p for p in ("top", "bottom") if p in str(c.get("position")).lower()), "center"),
                      number(c.get("text_seconds"), long))] if c.get("text") else []
            if i == 0 and title and title != c.get("text"):
                texts.append((title, "top" if texts and texts[0][1] != "top" else "center", 3.5))
            step = ",".join(v)
            for k, (text, position, show) in enumerate(texts):
                show, png = min(long, max(0.5, show)), work / f"t{i}_{k}.png"
                soft = min(0.35, show / 4)
                # captions stand near the bottom, so other words stay above them
                _write(text, w, h, position, 0.9 if not captions else 0.66 if h > w else 0.74, png)
                stills.append(["-loop", 1, "-framerate", fps, "-t", f"{show:.3f}", "-i", png])
                chain.append(step + f"[u{i}_{k}]")
                chain.append(f"[{len(clips) + len(stills) - 1}:v]format=rgba,fade=t=in:d={soft:.2f}:alpha=1,"
                             f"fade=t=out:st={show - soft:.2f}:d={soft:.2f}:alpha=1[w{i}_{k}]")
                step = f"[u{i}_{k}][w{i}_{k}]overlay=eof_action=pass:format=auto"
            chain.append(step + f",trim=duration={long:.3f},setpts=PTS-STARTPTS,setsar=1,format=yuv420p,settb=AVTB[v{i}]")
            chain.append((f"[{i}:a]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo,{_atempo(speed)},"
                          f"volume={max(0.0, number(c.get('volume'), 1, 4))},apad"
                          if sound else "anullsrc=r=48000:cl=stereo") + f",atrim=duration={long:.3f},asetpts=PTS-STARTPTS[a_{i}]")
        inputs += [x for s in stills for x in s]
        if len(clips) == 1:
            chain.append("[v0]null[vid];[a_0]anull[snd]")
        elif gap:
            kind, last, at = TRANSITIONS.get(transition, "fade"), "v0", lengths[0] - gap
            snd = "a_0"
            for i in range(1, len(clips)):
                end = i == len(clips) - 1
                chain.append(f"[{last}][v{i}]xfade=transition={kind}:duration={gap}:offset={at:.3f}[{'vid' if end else f'x{i}'}]")
                chain.append(f"[{snd}][a_{i}]acrossfade=d={gap}[{'snd' if end else f'y{i}'}]")
                last, snd, at = f"x{i}", f"y{i}", at + lengths[i] - gap
        else:
            chain.append("".join(f"[v{i}][a_{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=1[vid][snd]")
        total = sum(lengths) - gap * (len(clips) - 1)
        draft = work / "draft.mp4"
        (work / "film.txt").write_text(";\n".join(chain), encoding="utf-8")       # in a file: many clips are too long for a command line
        slow = max(1800, total * 15)
        # yuv420p is asked for by name: transitions work in 4:4:4, which most phones and Windows' own player can't show
        run([*inputs, "-/filter_complex", "film.txt", "-map", "[vid]", "-map", "[snd]", "-c:v", "libx264", "-preset", "veryfast", "-crf", 18,
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", draft], cwd=work, timeout=slow)
        # second pass: captions on the finished timing, music under the voice, even loudness, a soft ending
        filt, extra, spoken = [], [], []
        if captions:
            spoken = words_of(draft)
            if spoken:
                (work / "c.ass").write_text(_ass(spoken, w, h, captions), encoding="utf-8")
                filt.append("[0:v]ass=c.ass:fontsdir=.[v]")
        soft = min(1.2, total / 4)
        # evening out the loudness needs a few seconds to measure, so a very short film gets silence behind it (cut off again by -t)
        fade = f"afade=t=out:st={total - soft:.2f}:d={soft:.2f},apad=whole_dur=5"
        if music:
            extra = ["-stream_loop", "-1", "-i", music]
            filt.append(f"[0:a]asplit[say][key];[1:a]volume={music_volume},aresample=48000,aformat=channel_layouts=stereo[m];"
                        "[m][key]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=500[low];"
                        f"[say][low]amix=inputs=2:duration=first:normalize=0,{fade},loudnorm=I=-15:TP=-1.5:LRA=11[a]")
        else:
            filt.append(f"[0:a]{fade},loudnorm=I=-15:TP=-1.5:LRA=11[a]")
        run(["-i", draft, *extra, "-filter_complex", ";".join(filt), "-map", "[v]" if captions and spoken else "0:v", "-map", "[a]",
             *(["-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-pix_fmt", "yuv420p"] if captions and spoken else ["-c:v", "copy"]), "-c:a", "aac", "-b:a", "192k",
             "-ar", 48000, "-movflags", "+faststart", "-t", f"{total:.3f}", out.resolve()], cwd=work, timeout=slow)
        return {**probe(out), "expected": total, "spoken": len(spoken), "clips": len(clips)}
    finally:
        shutil.rmtree(work, ignore_errors=True)
