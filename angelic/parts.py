"""What the assistant needs on a new computer beside its own program: the small offline models (ears, voice, faces), an offline brain, OpenCode.

Each file comes from its makers' own address, and one that isn't byte for byte the file that was tested is thrown away."""
from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import shutil
import subprocess
import tarfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

import httpx

from .config import DATA, ROOT

log = logging.getLogger("angelic.parts")
MODELS, LOCAL = DATA / "models", DATA / "local"
SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
OPENCV = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
QWEN = "Qwen3.5-4B-Q4_K_M.gguf"
# name: (what it is for, address, SHA-256, where it goes, MB, what shows that it is there)
FILES = {
    "voiceprint": ("knowing your voice", f"{SHERPA}/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
                   "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b", MODELS / "speaker", 27, "wespeaker_en_voxceleb_resnet34_LM.onnx"),
    "face_find": ("finding faces", f"{OPENCV}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                  "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4", MODELS / "face", 1, "face_detection_yunet_2023mar.onnx"),
    "face_know": ("knowing faces", f"{OPENCV}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
                  "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79", MODELS / "face", 39, "face_recognition_sface_2021dec.onnx"),
    "voice": ("the offline voice, a man's and a woman's", f"{SHERPA}/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2",
              "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427", MODELS / "supertonic", 129, "sherpa-onnx-supertonic-3-tts-int8-2026-05-11/voice.bin"),
    "voice2": ("a second offline voice", f"{SHERPA}/tts-models/vits-piper-en_US-john-medium-int8.tar.bz2",
               "2ea2f6cf88bba033be71c941d00cd4d2af35d23655b5d68b7fe8239d519f17b4", MODELS / "piper", 21, "vits-piper-en_US-john-medium-int8/tokens.txt"),
    "engine": ("the engine of the offline brain", "https://github.com/ggml-org/llama.cpp/releases/download/b13648/llama-b13648-bin-win-cpu-x64.zip",
               "7edfeb5d798100fd4ef02e4f739df2473acb46821c09a72fcd8cc6e798ba2884", LOCAL / "llama", 28, "llama-server.exe"),
    "brain": ("the offline brain", f"https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/{QWEN}",
              "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4", LOCAL / "models", 2741, QWEN),
}
BASIC = ("voiceprint", "face_find", "face_know", "voice", "voice2")
EARS = ("tiny.en", "base.en")
Tell = Callable[[str, float], None]          # (what is happening, how far: 0 to 1)


def there(name: str) -> bool:
    _, _, _, folder, _, proof = FILES[name]
    return (folder / proof).is_file()


def fetch(url: str, to: Path, sha: str = "", tell: Tell | None = None, label: str = "", stopped=lambda: False) -> Path:
    """A download that goes on where it stopped, tried again when the line breaks. Raises when it isn't the right file."""
    to.parent.mkdir(parents=True, exist_ok=True)
    part, last = to.with_name(to.name + ".part"), None
    for attempt in range(6):
        have = part.stat().st_size if part.exists() else 0
        try:
            with httpx.stream("GET", url, headers={"Range": f"bytes={have}-"} if have else {}, follow_redirects=True, timeout=httpx.Timeout(60, connect=20)) as r:
                if r.status_code == 416:                      # it is all there already
                    pass
                else:
                    r.raise_for_status()
                    if r.status_code != 206:
                        have = 0
                    whole = have + int(r.headers.get("content-length") or 0)
                    with open(part, "ab" if have else "wb") as f:
                        for piece in r.iter_bytes(1 << 17):
                            if stopped():
                                raise InterruptedError("stopped")
                            f.write(piece)
                            have += len(piece)
                            if tell and whole:
                                tell(label or to.name, have / whole)
            if sha:
                h = hashlib.sha256()
                with open(part, "rb") as f:
                    while b := f.read(1 << 20):
                        h.update(b)
                if h.hexdigest() != sha:
                    part.unlink()
                    raise ValueError(f"{to.name} isn't the file that was expected")
            os.replace(part, to)
            return to
        except (httpx.HTTPError, ValueError, OSError) as e:
            if isinstance(e, InterruptedError):
                raise
            last = e
            log.info("download of %s, attempt %d: %s", to.name, attempt + 1, str(e)[:150])
            time.sleep(min(20, 2 ** attempt))
    raise RuntimeError(f"couldn't download {label or to.name}: {last}")


def get(name: str, tell: Tell | None = None, stopped=lambda: False) -> None:
    if there(name):
        return
    label, url, sha, folder, _, proof = FILES[name]
    if name == "brain" and shutil.disk_usage(DATA).free < 4e9:
        raise RuntimeError("the offline brain needs 4 GB of free space on the disk")
    got = fetch(url, folder / url.rsplit("/", 1)[1], sha, tell, label, stopped)
    if got.suffix == ".zip":
        with zipfile.ZipFile(got) as z:
            for m in z.infolist():                            # (whatever folder they lie in: the programs side by side)
                if not m.is_dir():
                    (folder / Path(m.filename).name).write_bytes(z.read(m))
        got.unlink()
    elif got.name.endswith(".tar.bz2"):
        with tarfile.open(got) as t:
            t.extractall(folder, filter="data")
        got.unlink()
    if not (folder / proof).is_file():
        raise RuntimeError(f"{label}: something is missing after unpacking")


def get_ears(tell: Tell | None = None) -> None:
    """The two small speech models (they come from Hugging Face by themselves)."""
    from faster_whisper import download_model
    for i, name in enumerate(EARS):
        if tell:
            tell("the offline ears", (i + 0.3) / len(EARS))
        last = None
        for attempt in range(4):
            try:
                download_model(name, cache_dir=str(MODELS))
                break
            except Exception as e:
                last = e
                time.sleep(3 * (attempt + 1))
        else:
            raise RuntimeError(f"couldn't download the offline ears: {last}")
        if tell:
            tell("the offline ears", (i + 1) / len(EARS))


# ── programs of other makers ──
def _signed_by(path: Path, who: str) -> bool:
    """Windows itself says whether the signature is sound, and whose it is."""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "$s = Get-AuthenticodeSignature -LiteralPath $env:ANGELIC_FILE; \"$($s.Status)|$($s.SignerCertificate.Subject)\""],
                       env={**os.environ, "ANGELIC_FILE": str(path)}, capture_output=True, text=True, creationflags=0x08000000, timeout=120)
    state, _, name = r.stdout.strip().partition("|")
    return state == "Valid" and who.lower() in name.lower()


def get_ollama(tell: Tell | None = None, stopped=lambda: False) -> None:
    from . import local_ollama
    if local_ollama.program():
        return
    exe = fetch("https://ollama.com/download/OllamaSetup.exe", DATA / "local" / "OllamaSetup.exe", "", tell, "Ollama (2.1 GB)", stopped)
    if not _signed_by(exe, "Ollama"):
        exe.unlink()
        raise RuntimeError("the Ollama installer isn't signed by Ollama: not used")
    if tell:
        tell("installing Ollama", 0.99)
    subprocess.run([str(exe), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"], timeout=1200, check=True)
    exe.unlink(missing_ok=True)
    if not local_ollama.program():
        raise RuntimeError("Ollama's installer ended without installing it")


def pull(model: str, tell: Tell | None = None, stopped=lambda: False) -> None:
    """A model into Ollama."""
    import json

    from . import local_ollama
    if not local_ollama.wake(60):
        raise RuntimeError("Ollama didn't start")
    with httpx.stream("POST", f"{local_ollama.URL}/api/pull", json={"model": model}, timeout=httpx.Timeout(None, connect=10), trust_env=False) as r:
        for row in r.iter_lines():
            if stopped():
                raise InterruptedError("stopped")
            d = json.loads(row or "{}")
            if d.get("error"):
                raise RuntimeError(f"Ollama: {d['error']}")
            if tell and d.get("total"):
                tell(f"the offline brain {model}", d.get("completed", 0) / d["total"])


def get_opencode(tell: Tell | None = None) -> None:
    from .tools.code_agent import opencode_exe
    if opencode_exe():
        return
    if tell:
        tell("OpenCode, the coding agent", 0.2)
    npm = shutil.which("npm")
    if not npm:
        subprocess.run(["winget", "install", "--id", "OpenJS.NodeJS.LTS", "-e", "--silent", "--accept-source-agreements", "--accept-package-agreements"],
                       timeout=1200, check=True, creationflags=0x08000000)
        npm = str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "npm.cmd")
    if tell:
        tell("OpenCode, the coding agent", 0.6)
    env = {**os.environ, "PATH": f"{Path(npm).parent};{os.environ.get('PATH', '')}"}
    subprocess.run([npm, "install", "-g", "opencode-ai"], timeout=1200, check=True, creationflags=0x08000000, env=env)
    if not opencode_exe():
        raise RuntimeError("OpenCode didn't install")


# ── this computer ──
OLLAMA = [("qwen3.5:0.8b", 1.3, 4), ("qwen3.5:2b", 2.7, 7), ("qwen3.5:4b", 3.3, 11), ("qwen3.5:9b", 6.6, 15), ("gpt-oss:20b", 13.8, 23), ("qwen3.5:27b", 17.5, 31)]      # (name, GB to download, GB of memory it wants)


def recommend(ram: float) -> str:
    """The largest model that leaves room for everything else."""
    return next((m for m, _, need in reversed(OLLAMA) if ram >= need), OLLAMA[0][0])


def scan() -> dict:
    """What this computer is and has. Nothing leaves it."""
    import platform

    import psutil
    gpus = []
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        for i in range(8):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{i:04d}") as k:
                    name = winreg.QueryValueEx(k, "DriverDesc")[0]
                    try:
                        size = int(winreg.QueryValueEx(k, "HardwareInformation.qwMemorySize")[0]) / 2**30
                    except (OSError, TypeError, ValueError):
                        size = 0.0
                    if "basic" not in name.lower() and name not in [g[0] for g in gpus]:
                        gpus.append((name, round(size, 1)))
            except OSError:
                continue
    except Exception:
        log.exception("graphics")
    mic = speakers = camera = False
    try:
        import sounddevice as sd
        d = sd.query_devices()
        mic, speakers = any(x["max_input_channels"] for x in d), any(x["max_output_channels"] for x in d)
    except Exception:
        log.exception("sound devices")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "@(Get-PnpDevice -Class Camera,Image -Status OK -ErrorAction SilentlyContinue).Count"],
                           capture_output=True, text=True, timeout=25, creationflags=0x08000000)
        camera = int(r.stdout.strip() or 0) > 0
    except Exception:
        log.exception("camera")
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except OSError:
        cpu = platform.processor()
    ram = psutil.virtual_memory().total / 2**30
    apps = {"MetaTrader 5": False, "Git": bool(shutil.which("git")), "Node.js": bool(shutil.which("node")), "VS Code": bool(shutil.which("code")),
            "winget": bool(shutil.which("winget"))}
    try:
        apps["MetaTrader 5"] = next(Path(os.environ.get("ProgramFiles", "C:/Program Files")).glob("*MetaTrader*5*"), None) is not None
    except OSError:
        pass
    from . import local_ollama
    build = int(platform.version().split(".")[-1])
    return {"windows": f"Windows {'11' if build >= 22000 else platform.release()} (build {build})", "cpu": cpu, "cores": psutil.cpu_count(False) or 1, "threads": psutil.cpu_count() or 1,
            "ram": round(ram, 1), "disk": round(shutil.disk_usage(ROOT).free / 2**30), "gpus": gpus, "mic": mic, "speakers": speakers, "camera": camera,
            "screen": [ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)], "battery": psutil.sensors_battery() is not None,
            "apps": apps, "ollama": bool(local_ollama.program()), "recommend": recommend(round(ram)), "light": ram >= 6}
