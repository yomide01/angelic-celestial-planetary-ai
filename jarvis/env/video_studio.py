"""The machinery behind the `video` tool: getting a video (file or link), hearing it (transcript with times), seeing it
(frames with the time written on them), cutting it, and a real edit: several clips on a timeline with crops, zooms, speed,
looks, titles, transitions, captions, music that steps back when someone speaks, and even loudness.

FFmpeg does the heavy lifting (imageio-ffmpeg brings it along), at low priority so the laptop stays usable.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from ..config import DATA

log = logging.getLogger("junior.video")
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


def seconds(t, default: float = 0.0) -> float:
    """90, "90", "1:30", "0:01:30.5" or "1m30s" as seconds."""
    if t in (None, ""):
        return default
    if isinstance(t, (int, float)):
        return float(t)
    s = str(t).strip().lower()
    m = re.fullmatch(r"(?:(\d+)h)?\s*(?:(\d+)m(?:in)?)?\s*(?:([\d.]+)s?(?:ec)?)?", s)
    if ":" in s:
        out = 0.0
        for part in s.split(":"):
            out = out * 60 + float(part or 0)
        return out
    if m and any(m.groups()):
        return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3) or 0)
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
        dur = float(box.duration or 0) / 1e6
        return {"seconds": dur, "width": v.width if v else 0, "height": v.height if v else 0,
                "fps": round(float(v.average_rate or 0), 2) if v else 0, "sound": a is not None}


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
    import urllib.request
    for kind in ("subtitles", "automatic_captions"):
        subs = info.get(kind) or {}
        lang = next((k for k in ("en", "en-orig", "en-US", "en-GB") if k in subs), None) or (
            next(iter(subs), None) if kind == "subtitles" else None)
        url = next((f["url"] for f in subs.get(lang) or [] if f.get("ext") == "json3"), None)
        if not url:
            continue
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                ev = json.loads(r.read().decode("utf-8")).get("events") or []
        except (OSError, ValueError):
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
    import httpx2
    if not probe(path)["sound"]:
        return []
    out: list[tuple[float, float, str]] = []
    total = (end or probe(path)["seconds"]) - start
    with tempfile.TemporaryDirectory(prefix="junior_v") as tmp:
        for i in range(int(total // 600) + 1):
            off, long = start + i * 600, min(600, total - i * 600)
            if long < 0.3:
                break
            snd = Path(tmp) / f"s{i}.mp3"
            run(["-ss", off, "-t", long, "-i", path, "-vn", "-ac", 1, "-ar", 16000, "-b:a", "48k", snd])
            got = None
            if os.getenv("GROQ_API_KEY"):
                try:
                    r = httpx2.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=120,
                                    headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
                                    files={"file": ("a.mp3", snd.read_bytes(), "audio/mpeg")},
                                    data={"model": "whisper-large-v3-turbo", "response_format": "verbose_json",
                                          "timestamp_granularities[]": "word"})
                    if r.status_code == 200:
                        got = [(w["start"], w["end"], w["word"].strip()) for w in r.json().get("words") or []]
                    else:
                        log.info("cloud transcript: %s %s", r.status_code, r.text[:120])
                except Exception as e:
                    log.info("cloud transcript: %s", e)
            if got is None:
                got = _hear_here(snd)
            out += [(a + off, b + off, w) for a, b, w in got if w]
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
    out, span = [], max(0.1, end - start)
    gap = span / max(1, count)
    with av.open(str(path)) as box:
        v = box.streams.video[0]
        v.thread_type = "AUTO"
        base = float(v.start_time * v.time_base) if v.start_time else 0.0

        def add(fr, t):
            h = max(2, int(fr.height * width / fr.width) // 2 * 2)
            img = fr.to_ndarray(format="bgr24", width=width, height=h)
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
            want = start
            for fr in box.decode(v):
                t = (fr.time or 0) - base
                if t > end:
                    break
                if t >= want - 0.02:
                    add(fr, t)
                    want += gap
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
    run(["-ss", start, "-i", path, "-t", end - start, "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-pix_fmt", "yuv420p", "-c:a", "aac",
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
        for x in words:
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
                ev.append(f"Dialogue: 0,{t(x[0])},{t(max(till, x[0] + .05))},Main,{text}")
    return head + "\n".join(ev) + "\n"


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
    w, h = SIZES.get(shape, SIZES["16:9"])
    fps, gap = 30, 0.5 if transition != "cut" and len(clips) > 1 else 0.0
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="junior_edit"))
    try:
        for name in ("arialbd.ttf", "ariblk.ttf"):
            f = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
            if f.exists():
                shutil.copyfile(f, work / name)
        inputs, chain, lengths = [], [], []
        for i, c in enumerate(clips):
            pic = str(c["path"]).lower().endswith(PICTURES)
            speed = min(8.0, max(0.1, float(c.get("speed") or 1)))
            info = {"seconds": 1e9, "sound": False} if pic else probe(c["path"])
            a = seconds(c.get("start"))
            b = min(seconds(c.get("end"), a + 4 if pic else info["seconds"]), info["seconds"])
            if b - a < 0.1:
                raise ValueError(f"clip {i + 1} is empty: it runs from {clock(a)} to {clock(b)} (the video is {clock(info['seconds'])} long)")
            long = (b - a) / speed
            if gap and long < 2 * gap:
                raise ValueError(f"clip {i + 1} is too short for a transition ({long:.1f} s)")
            lengths.append(long)
            inputs += (["-loop", "1", "-framerate", fps, "-t", long, "-i", c["path"]] if pic else ["-ss", a, "-t", b - a, "-i", c["path"]])
            v = [f"[{i}:v]setpts=(PTS-STARTPTS)/{1 if pic else speed},fps={fps},setsar=1"]
            z = min(6.0, max(1.0, float(c.get("zoom") or 1)))
            if z > 1:       # look closer at a point (x, y in percent of the picture)
                x, y = (min(100, max(0, float(c.get(k) if c.get(k) not in (None, "") else 50))) / 100 for k in ("x", "y"))
                v.append(f"crop=iw/{z}:ih/{z}:(iw-iw/{z})*{x}:(ih-ih/{z})*{y}")
            if fill == "crop":
                v.append(f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}")
            elif fill == "bars":
                v.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
            else:           # the picture itself, large and blurred, fills what would be black bars
                v.append(f"split[a{i}][b{i}];[a{i}]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,crop={w // 4}:{h // 4},"
                         f"boxblur=8:2,scale={w}:{h},eq=brightness=-0.08[bg{i}];[b{i}]scale={w}:{h}:force_original_aspect_ratio=decrease"
                         f"[fg{i}];[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2")
            if str(c.get("move") or "") in ("in", "out"):       # a slow push in or out
                n = max(1, int(long * fps))
                zz = f"1+0.12*on/{n}" if c["move"] == "in" else f"1.12-0.12*on/{n}"
                v.append(f"zoompan=z='{zz}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps={fps}")
            style = LOOKS.get(str(c.get("look") or look or "none"), "")
            if style:
                v.append(style)
            text = title if i == 0 and title and not c.get("text") else str(c.get("text") or "")
            if text:
                size = int(min(w, h) * (0.085 if len(text) < 28 else 0.06))
                per = max(8, int(w * 0.86 / (size * 0.56)))
                rows: list[str] = []
                for word in text.split():
                    if rows and len(rows[-1]) + 1 + len(word) <= per:
                        rows[-1] += " " + word
                    else:
                        rows.append(word)
                top = {"top": h * 0.09, "bottom": h * 0.86 - len(rows) * size * 1.25}.get(str(c.get("position") or "center"),
                                                                                          (h - len(rows) * size * 1.25) / 2)
                show = min(long, float(c.get("text_seconds") or (3.5 if i == 0 and text == title else long)))
                for k, row in enumerate(rows):
                    (work / f"t{i}_{k}.txt").write_text(row, encoding="utf-8")
                    v.append(f"drawtext=fontfile=arialbd.ttf:textfile=t{i}_{k}.txt:expansion=none:fontsize={size}:fontcolor=white:borderw=4:"
                             f"bordercolor=black@0.75:x=(w-text_w)/2:y={top + k * size * 1.25:.0f}:enable='lte(t,{show:.2f})':"
                             f"alpha='if(lt(t,0.35),t/0.35,if(gt(t,{show - .35:.2f}),max(0,({show:.2f}-t)/0.35),1))'")
            chain.append(",".join(v) + f",trim=duration={long:.3f},setpts=PTS-STARTPTS,setsar=1,format=yuv420p,settb=AVTB[v{i}]")
            vol = float(c["volume"]) if c.get("volume") not in (None, "") else 1.0
            chain.append((f"[{i}:a]asetpts=PTS-STARTPTS,{_atempo(speed)},volume={vol},aresample=48000,aformat=channel_layouts=stereo,apad"
                          if info["sound"] else "anullsrc=r=48000:cl=stereo") + f",atrim=duration={long:.3f},asetpts=PTS-STARTPTS[a_{i}]")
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
        run([*inputs, "-filter_complex", ";".join(chain), "-map", "[vid]", "-map", "[snd]", "-c:v", "libx264", "-preset", "veryfast", "-crf", 18,
             "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", draft], cwd=work)
        # second pass: captions on the finished timing, music under the voice, even loudness, a soft ending
        filt, extra, spoken = [], [], []
        if captions:
            spoken = words_of(draft)
            if spoken:
                (work / "c.ass").write_text(_ass(spoken, w, h, captions), encoding="utf-8")
                filt.append("[0:v]ass=c.ass:fontsdir=.[v]")
        fade = f"afade=t=out:st={max(0, total - 1.2):.2f}:d=1.2"
        if music:
            extra = ["-stream_loop", "-1", "-i", music]
            filt.append(f"[0:a]asplit[say][key];[1:a]volume={music_volume},aresample=48000,aformat=channel_layouts=stereo[m];"
                        "[m][key]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=500[low];"
                        f"[say][low]amix=inputs=2:duration=first:normalize=0,{fade},loudnorm=I=-15:TP=-1.5:LRA=11[a]")
        else:
            filt.append(f"[0:a]{fade},loudnorm=I=-15:TP=-1.5:LRA=11[a]")
        run(["-i", draft, *extra, "-filter_complex", ";".join(filt), "-map", "[v]" if captions and spoken else "0:v", "-map", "[a]",
             *(["-c:v", "libx264", "-preset", "veryfast", "-crf", 20] if captions and spoken else ["-c:v", "copy"]), "-c:a", "aac", "-b:a", "192k",
             "-ar", 48000, "-movflags", "+faststart", "-t", f"{total:.3f}", out.resolve()], cwd=work)
        return {**probe(out), "expected": total, "spoken": len(spoken), "clips": len(clips)}
    finally:
        shutil.rmtree(work, ignore_errors=True)
