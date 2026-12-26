"""`blender`: build 3D scenes from a script, look at them, fix them, render pictures and animations. Blender runs in the background, without
its window (less memory); env/blender_kit.py is the part that runs inside it."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..util import truncate
from . import tool

KIT = Path(__file__).resolve().parent.parent / "env" / "blender_kit.py"
SHAPES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (900, 900)}


def find() -> str | None:
    if shutil.which("blender"):
        return shutil.which("blender")
    spots = [Path("D:/Blender"), Path("C:/Blender"), Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Blender Foundation"]
    found = [e for s in spots if s.is_dir() for e in (*s.glob("blender.exe"), *s.glob("*/blender.exe"))]

    def newest(p: Path):
        return [int(x) for x in re.findall(r"\d+", p.parent.name)][:3]
    return str(max(found, key=newest)) if found else None


def _folder(name: str) -> Path:
    from .files import resolve
    p = resolve("documents") / "Blender" / (re.sub(r'[<>:"/\\|?*.]+', "", name or "scene").strip()[:60] or "scene")
    return p


def _run(job: dict, timeout: float) -> dict:
    from ..core import runtime
    from ..core.redact import without_keys
    exe = find()
    if not exe:
        raise RuntimeError("Blender isn't on this laptop yet (I look in D:\\Blender and Program Files)")
    with tempfile.TemporaryDirectory(prefix="angelic_bl") as tmp:
        job = {**job, "report": str(Path(tmp) / "report.json")}
        jf = Path(tmp) / "job.json"
        jf.write_text(json.dumps(job), encoding="utf-8")
        with open(Path(tmp) / "out.txt", "w+", encoding="utf-8", errors="replace") as out:
            p = subprocess.Popen([exe, "-b", "--factory-startup", "--disable-autoexec", "-P", str(KIT), "--", str(jf)],
                                 stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=without_keys(),
                                 creationflags=0x08000000 | 0x00004000)       # low priority, no API keys leaked
            end = runtime.awake() + timeout
            try:
                while p.poll() is None:
                    runtime.sleep(0.3)
                    if runtime.awake() > end:
                        raise RuntimeError(f"Blender took more than {int(timeout / 60)} minutes")
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait(10)
            out.seek(0)
            said = out.read()
        try:
            return json.loads(Path(job["report"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RuntimeError("Blender stopped before finishing: " + " ".join(said.split())[-500:]) from None


def _see(ctx, picture: str, ask: str) -> str:
    from .helpers import helper_vision
    try:
        return helper_vision(ctx, ask, Path(picture).read_bytes())
    except Exception as e:
        return f"(I couldn't look at it: {e})"


@tool("blender",
      "Make 3D scenes, pictures and animations with Blender. make: build a scene from `script` (Python; the scene starts empty, or from what `name` "
      "already has when keep=true), save it and SHOW you how it looks; read what is seen, fix the script and make again until it's right. render: the "
      "finished picture, or with animation=true the finished video. look: check a scene again from another side (angle, height). export: glb, stl, obj. "
      "open: open it in Blender's window for the user. The script has bpy, math, random, Vector and helpers (metres, degrees, z is up): "
      "mat(name, '#colour', metal, rough, glass, glow, coat, pattern = wood, cloth or stone); box(name, size, at, material, bevel, turn); ball(name, radius, at, material, size); "
      "cylinder(name, radius, height, at, material, top, turn); ring(name, radius, thick, at, material, turn); words(name, text, size, at, material); "
      "spin_shape(name, [(radius, height)...], at, material) for vases, bottles, lamps; light(name, at, power, size, colour, target); studio() = floor and "
      "soft lights, after building; camera(at, target, lens, angle, height) aims by itself; animate(object, 'location', {1: (0,0,0), 48: (2,0,0)}), 24 "
      "frames a second. Each returns the object. Build real things from many well-placed parts with real sizes, not one box.",
      {"action": {"type": "string", "enum": ["make", "render", "look", "export", "open", "status"]}, "name": {"type": "string"}, "script": {"type": "string"},
       "keep": {"type": "boolean"}, "wanted": {"type": "string", "description": "what it should look like, to check against"},
       "animation": {"type": "boolean"}, "quality": {"type": "string", "enum": ["draft", "good", "best"]},
       "shape": {"type": "string", "enum": ["16:9", "9:16", "1:1"]}, "angle": {"type": "number"}, "height": {"type": "number"},
       "format": {"type": "string", "enum": ["glb", "stl", "obj"]}}, ["action"], group="blender")
def blender(ctx, action: str, name: str = "scene", script: str = "", keep: bool = False, wanted: str = "", animation: bool = False,
            quality: str = "good", shape: str = "16:9", angle: float | None = None, height: float | None = None, format: str = "glb"):
    from .documents import free_name
    exe, action = find(), str(action or "").strip().lower()
    action = {"build": "make", "create": "make", "show": "look", "see": "look"}.get(action, action)
    if action not in ("make", "render", "look", "export", "open", "status"):        # (every other word used to open Blender's window)
        return f"Error: there's no action {action!r}: use make, render, look, export, open or status."
    format = str(format or "glb").lower().strip(" .")
    if action == "export" and format not in ("glb", "stl", "obj"):
        return f"Error: I can export glb, stl or obj, not {format!r}."
    if action == "status":
        return f"Blender is here: {exe}" if exe else "Blender isn't on this laptop yet."
    if not exe:
        return "Error: Blender isn't on this laptop yet (I look in D:\\Blender and Program Files)."
    home = _folder(name)
    blend, w_h = home / "scene.blend", SHAPES.get(shape, SHAPES["16:9"])
    small = {"width": w_h[0] // 2, "height": w_h[1] // 2, "samples": 24}
    if action != "make" and not blend.is_file():
        have = ", ".join(p.parent.name for p in home.parent.glob("*/scene.blend"))
        return f"Error: there's no scene called '{name}' yet. " + (f"There are: {have[:300]}." if have else "Use make first.")
    try:
        if action == "make":
            if not script.strip():
                return "Error: give the `script` that builds the scene."
            home.mkdir(parents=True, exist_ok=True)
            adding = keep and blend.is_file()
            r = _run({**small, "script": script, "base": str(blend) if adding else "", "blend": str(blend),
                      "picture": str(home / "preview.png")}, 900)
            if not r["ok"]:
                return f"Error: the scene wasn't built. {r['error']}"
            with open(home / "scene.py", "a" if adding else "w", encoding="utf-8") as f:
                f.write(("\n\n# added later\n" if adding else "") + script)
            seen = _see(ctx, str(home / "preview.png"), "This is a test render of a 3D scene." + (f" It should be: {wanted}." if wanted else "") +
                        " In at most 5 short sentences: what do you see, does it look like what it should be, and what's wrong (parts floating, "
                        "missing, inside each other, wrong size, too dark or bright, cut off)?")
            return (f"Built and saved: {blend} ({r['count']} parts, about {r['size']} m across" +
                    (f", frames {r['frames'][0]} to {r['frames'][1]}" if r["frames"][1] > 1 else "") + ").\nPreview: " + str(home / "preview.png") +
                    ("\nNote: " + "; ".join(r["notes"]) + "." if r["notes"] else "") + f"\nLooking at it: {seen}")
        if action == "look":
            view = f"camera(angle={35 if angle is None else float(angle)}, height={22 if height is None else float(height)})"
            r = _run({**small, "base": str(blend), "script": view, "picture": str(home / "look.png")}, 900)
            return f"Error: {r['error']}" if not r["ok"] else "From there: " + _see(ctx, str(home / "look.png"), "Describe this 3D render exactly, and "
                                                                                    "what looks wrong in it." + (f" It should be: {wanted}." if wanted else ""))
        if action == "render":
            samples = {"draft": 24, "good": 96, "best": 256}.get(quality, 96)
            if not animation:
                out = free_name(home / f"{home.name}.png")
                r = _run({"base": str(blend), "width": w_h[0], "height": w_h[1], "samples": samples, "picture": str(out)}, 5400)
                return f"Rendered: {out} ({w_h[0]}x{w_h[1]})." if r["ok"] and out.is_file() else f"Error: {r['error'] or 'no picture came out'}"
            from ..env import video_studio as vs
            step = 2 if quality == "draft" else 1
            with tempfile.TemporaryDirectory(prefix="angelic_frames") as fr:
                r = _run({"base": str(blend), "width": w_h[0] // 2 * 2 if quality == "best" else w_h[0] // 4 * 2, "height": w_h[1] // 2 * 2 if quality == "best"
                          else w_h[1] // 4 * 2, "samples": samples // 3, "frames_to": fr, "step": step}, 6 * 3600)
                if not r["ok"]:
                    return f"Error: {r['error']}"
                made = len(list(Path(fr).glob("*.png")))
                if made < 2:
                    return "Error: nothing moves in this scene, so there's no video to make. Use animate() in the script."
                out = free_name(home / f"{home.name}.mp4")
                vs.run(["-framerate", 24 // step, "-i", str(Path(fr) / "%05d.png"), "-c:v", "libx264", "-crf", 18, "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(out)])
            return f"Animation rendered: {out} ({made} pictures, {vs.probe(out)['seconds']:.1f} s)."
        if action == "export":
            out = free_name(home / f"{home.name}.{format}")
            r = _run({"base": str(blend), "export": str(out)}, 600)
            return f"Exported: {out}." if r["ok"] and out.is_file() else f"Error: {r['error'] or 'nothing was written'}"
        from ..core.redact import without_keys
        subprocess.Popen([exe, "--disable-autoexec", str(blend)], env=without_keys())
        return f"Opened {blend} in Blender."
    except (RuntimeError, OSError) as e:
        return f"Error: {truncate(str(e), 900)}"
