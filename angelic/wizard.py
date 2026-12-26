"""The first start: an intro, then a few questions (who you are, the brain, the voice, what is allowed), while the parts he needs are fetched.

  pythonw -m angelic.wizard            the setup; he starts when it is done
  pythonw -m angelic.wizard --again    the same with what was chosen before filled in
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import accent, config, naming, parts, providers, services
from .config import DATA, ROOT

log = logging.getLogger("angelic.wizard")
WEB = Path(__file__).parent / "hud" / "web"
SHORTCUT = "Angelic AI.lnk"

# connected without a choice of their own: who hears and who speaks, best first (Google's and Groq's voices have tiny free allowances: only when chosen)
EARS = ["groq", "openai", "deepgram", "elevenlabs", "fireworks", "together", "deepinfra", "mistral", "xai", "scaleway", "ovh", "assemblyai", "gemini"]
VOICES = ["elevenlabs", "fish", "openai", "cartesia", "deepgram", "xai", "venice", "deepinfra", "together"]


def shortcuts(autostart: bool, desktop: bool = True) -> None:
    """Start menu always; desktop and "start with Windows" as chosen."""
    import pythoncom
    from win32com.client import Dispatch
    pythoncom.CoInitialize()
    shell = Dispatch("WScript.Shell")
    for place, want in (("Programs", True), ("Desktop", desktop), ("Startup", autostart)):
        at = Path(shell.SpecialFolders(place)) / SHORTCUT
        if not want:
            at.unlink(missing_ok=True)
            continue
        s = shell.CreateShortcut(str(at))
        s.TargetPath, s.Arguments = str(Path(sys.executable).with_name("pythonw.exe")), "-m angelic.hud"
        s.WorkingDirectory, s.IconLocation = str(ROOT), str(WEB / "angelic.ico")
        s.Description = f"{naming.PRODUCT}, your AI assistant"
        s.Save()


def _state(change: dict) -> None:
    """The app's own small settings (hud_state.json); None takes one out."""
    f = DATA / "hud_state.json"
    try:
        now = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        now = {}
    now = {k: v for k, v in {**now, **change}.items() if v is not None}
    tmp = f.with_name(f.name + ".new")
    tmp.write_text(json.dumps(now), encoding="utf-8")
    os.replace(tmp, f)


class Api:
    def __init__(self, again: bool = False):
        self._again, self._window, self._chosen = again, None, {}
        self._works: dict[str, list[str]] = {}           # service -> what it gave when its key was tried
        self._progress = {"at": "", "done": 0.0, "log": [], "error": "", "ready": False}
        self._lock, self._wanted, self._basics = threading.Lock(), [], threading.Event()
        self._talking = None
        self._hurry = False

    # ── what the page asks ──
    def begin(self) -> dict:
        cfg, mine = config.load_config(), config.settings()
        threading.Thread(target=self._fetch_basics, daemon=True, name="parts").start()
        a, h, have = cfg["assistant"], cfg["hud"], config.keys()
        return {"services": providers.for_page(), "jobs": providers.SPOKEN_OF, "ollama": [list(x) for x in parts.OLLAMA], "again": self._again,
                "saved": {p["id"]: p["gives"] for p in providers.ALL if have.get(p["env"]) and p["id"] != "custom"},
                "was": {"assistant": a.get("short_name") if mine.get("done") else "", "user": a.get("user_name") or "", "gender": a.get("gender") or "", "call": a.get("owner_title") if mine.get("done") else "",
                        "voice": h.get("voice_gender") or "male", "accent": accent.of(h.get("voice", "")), "allowed": mine.get("allowed") or {}, "use": mine.get("use") or {}, "local": (mine.get("config") or {}).get("local_brain") or {}}}

    def scan(self) -> dict:
        return parts.scan()

    def open_url(self, url: str) -> None:
        if any(url and url == p["url"] for p in providers.ALL):
            webbrowser.open(url)

    def try_key(self, service: str, key: str, base_url: str = "", model: str = "", pay: bool = False) -> dict:
        """Does this key really work, and for what? Then it is kept, encrypted. {"ok", "said", "gives": [...], "models", "model"}"""
        p = providers.BY_ID.get(service)
        if not p:
            return {"ok": False, "said": "Unknown service."}
        key = str(key or "").strip().strip("\"'") or config.keys().get(p["env"], "") or ("none" if p.get("nokey") else "")
        if not key or len(key) > 4000 or any(c.isspace() for c in key):
            return {"ok": False, "said": "That doesn't look like a key. Copy it from their page and paste it here."}
        base = str(base_url or "").strip() or p["base_url"]
        if not base.startswith("https://") and not any(base.startswith(f"http://{h}") for h in ("127.0.0.1", "localhost")) or "YOUR-" in base:
            return {"ok": False, "said": "Fill in the service's address. It begins with https://"}
        before = config.keys().get(p["env"])
        os.environ[p["env"]] = key
        services.wake(service)
        out = {"ok": False, "said": "It didn't answer.", "gives": [], "models": [], "model": ""}
        try:
            with ThreadPoolExecutor(3) as pool:                  # all its abilities at the same time
                brain = pool.submit(self._try_brain, p, key, base, model, pay) if "brain" in p["gives"] else None
                sound = pool.submit(self._try_sound, p) if {"ears", "voice"} & set(p["gives"]) else None
                if brain:
                    out |= brain.result()
                if sound:
                    got, trouble = sound.result()
                    if not brain:
                        out |= {"ok": bool(got), "said": "It works." if got else trouble}
                    if out["ok"]:
                        out["gives"] += got
            if service == "hf" and out["ok"]:
                out["gives"].append("songs")
        except Exception as e:
            log.warning("key check for %s: %s", service, type(e).__name__)
            out = {"ok": False, "said": f"It couldn't be checked ({type(e).__name__}). Is the internet on? Try again.", "gives": []}
        if out["ok"]:
            config.save_keys({p["env"]: key})
            with self._lock:
                self._works[service] = out["gives"]
        elif before:
            os.environ[p["env"]] = before
        else:
            os.environ.pop(p["env"], None)
        return out

    def _try_brain(self, p: dict, key: str, base: str, model: str, pay: bool) -> dict:
        from .brains import build_brains
        from .model_watch import ModelWatcher
        w, own = ModelWatcher(DATA, notify=lambda *a: None), not p.get("yaml") or pay
        if own:
            entries = [providers.entry(p, base, model or p.get("model", "") if not p.get("needs_model") else model, pay)]
        else:
            entries = [b for b in config.load_config()["brains"] if b.get("provider") == p["id"] and not b["name"].startswith("own-")]
            os.environ[p["env"]] = key                          # (loading the settings brought the saved one back)
        b = build_brains({"brains": entries})[0]
        w.resolve(b, force=True)
        said = w.check_key(b)
        ok = said.endswith(("works", "tomorrow", "for a minute"))
        said = said.split(": ", 1)[-1]
        out = {"ok": ok, "said": said[:1].upper() + said[1:] + ".", "gives": ["brain"], "model": b.model or "", "models": []}
        if not ok:
            return out
        if "live" in p["gives"]:
            out["gives"].append("live")
        if own:
            try:
                out["models"] = [m["id"] for m in w.rank(b, w.list_models(b))][:60]
            except Exception:
                pass
            mine = [entries[0]]
            if "eyes" in p["gives"] and not b.vision and out["models"]:
                eye = providers.eyes_entry(p, base, pay)
                e = build_brains({"brains": [eye]})[0]
                w.resolve(e, force=True)
                if e.model:
                    mine.append(eye)
                    out["gives"].append("eyes")
            elif b.vision:
                out["gives"].append("eyes")
            self._chosen[p["id"]] = mine
        elif "eyes" in p["gives"]:
            out["gives"].append("eyes")
        return out

    @staticmethod
    def _try_sound(p: dict) -> tuple[list[str], str]:
        """It says two words, and listens to them (or to a voice from this computer)."""
        got, trouble, sid = [], "", p["id"]
        words = None
        if "voice" in p["gives"]:
            try:
                if sid == "fish":
                    from .hud import fish
                    fish.wake()
                    words = fish.make("Good morning.", "british")
                    if words is None:
                        raise RuntimeError(fish.resting() or "no voice")
                else:
                    words = services.speak(sid, "Good morning.", accent.GENDER, "british")
                got.append("voice")
            except Exception as e:
                trouble = str(e)
        if "ears" in p["gives"]:
            try:
                if words is None:
                    from .hud import offline_voice
                    words = offline_voice.raw("Good morning.")
                if words is None:                                # (his own voice isn't fetched yet: the key itself is what counts)
                    got.append("ears")
                    return got, trouble
                import io
                import wave
                box = io.BytesIO()
                with wave.open(box, "wb") as f:
                    f.setnchannels(1)
                    f.setsampwidth(2)
                    f.setframerate(int(words[1]))
                    pcm = words[0]
                    f.writeframes((pcm if pcm.dtype.kind == "i" else (pcm * 32767).astype("int16")).astype("int16").tobytes())
                services.hear(sid, "speech.wav", box.getvalue())
                got.append("ears")
            except Exception as e:
                trouble = trouble or str(e)
        return got, trouble

    def works(self) -> dict:
        return dict(self._works)

    def hear_voice(self, gender: str, english: str, name: str) -> str:
        """A sample of the voice, as it will sound."""
        def go():
            from .hud.speak import Speaker
            if self._talking is None:
                self._talking = Speaker(config.load_config(), on_level=lambda v: self._tell_page("voice", v))
            accent.use(gender)
            naming.use(name)
            self._talking.set_voice(accent.VOICES.get(english, accent.VOICES["british"]))
            self._talking.stop()
            self._talking.say(f"Hello. I am {naming.NAME}. I am ready when you are.")
        threading.Thread(target=go, daemon=True).start()
        return "ok"

    def progress(self) -> dict:
        with self._lock:
            return dict(self._progress)

    def finish(self, d: dict) -> str:
        """Everything is answered: keep it, fetch what is missing, and start him."""
        name, user = naming.tidy(d.get("assistant")) or naming.CODE, naming.tidy(d.get("user"))
        gender = d.get("gender") if d.get("gender") in ("man", "woman") else ""
        call = naming.tidy(d.get("call")) or "name"
        voice, english = "female" if d.get("voice") == "female" else "male", d.get("accent") if d.get("accent") in accent.MEN else "british"
        allowed = {k: bool((d.get("allowed") or {}).get(k)) for k in ("microphone", "notice", "screen", "camera", "autostart")}
        local, engine = d.get("local") or "none", {}
        cores = os.cpu_count() or 4
        if local == "light":
            engine = {"enabled": True, "engine": "own"}
        elif local != "none":
            engine = {"enabled": True, "engine": "ollama", "ollama_model": local}
        else:
            engine = {"enabled": False, "engine": "own"}
        engine |= {"threads": max(2, cores // 2), "reading_threads": max(2, cores)}
        over = {"assistant": {"name": naming.PRODUCT if name == naming.CODE else name, "short_name": name, "user_name": user, "owner_title": call, "gender": gender},
                "hud": {"voice": (accent.WOMEN if voice == "female" else accent.MEN)[english], "voice_gender": voice, "voice_trigger": True, "initiative": allowed["notice"], "character_thoughts": allowed["notice"]},
                "local_brain": engine}
        use = {k: str(v) for k, v in (d.get("use") or {}).items() if k in ("brain", "eyes", "ears", "voice", "songs") and isinstance(v, str)}
        have = [p["id"] for p in providers.ALL if config.keys().get(p["env"])]

        def order(what: str, auto: list[str], none: str) -> list[str]:
            """The chosen one first, then the other connected ones; `none` = nobody online."""
            pick = use.get(what)
            return [] if pick == none else ([pick] if pick in have else []) + [x for x in auto if x in have and x != pick and (what in self._works.get(x, [what]))]
        over["voice"] = {"ears": order("ears", EARS, "offline")}
        over["hud"]["voices"] = order("voice", VOICES, "microsoft") if use.get("voice") not in have else [use["voice"]]
        chosen = {b["name"] for some in self._chosen.values() for b in some}
        for sid, model in (d.get("models") or {}).items():
            if sid in self._chosen and model:
                self._chosen[sid][0]["model"] = str(model)
        had = [b for b in config.settings().get("brains") or [] if b["name"] not in chosen and b["name"].removesuffix("-eyes").removeprefix("own-") not in self._chosen]
        config.save_settings({"config": over, "allowed": allowed, "brains": had + [b for some in self._chosen.values() for b in some], "use": {k: use.get(k, "") for k in ("brain", "eyes", "ears", "voice", "songs")}})
        with self._lock:
            self._wanted = [x for x in (("light",) if local == "light" else (("ollama", local),) if local != "none" else ()) if x]
            coder = d.get("coder") if d.get("coder") in ("angelic", "opencode") else ""
            if coder == "opencode":
                self._wanted.append("opencode")
            self._progress.update(error="", ready=False)
        _state({"accent": english, "coder": coder, "reads_along_agreed": allowed["screen"], "reads_along_told": True, "title": None, "called": None, "voice_gender": None, "ears_off": None})
        self._about(user, gender, call)
        threading.Thread(target=self._last_steps, args=(allowed["autostart"],), daemon=True, name="last-steps").start()
        return "ok"

    @staticmethod
    def _about(user: str, gender: str, call: str) -> None:
        """The same in his memory (encrypted), so he can tell what he knows about them."""
        try:
            from .memory import Memory
            m = Memory(DATA / "memory.db")
            if user:
                m.remember(f"The user's name is {user}", "identity", "name")
            if gender:
                m.remember(f"The user is a {gender}", "identity", "gender")
            m.remember("The user wants to be called by name" if call == "name" else f'The user wants to be addressed as "{call}"', "preference", "address")
            for end in ("flush", "close"):
                if hasattr(m, end):
                    getattr(m, end)()
        except Exception:
            log.exception("telling the memory")

    def without(self) -> str:
        """Start now; what couldn't be fetched is tried again another day."""
        self._hurry = True
        return self.launch()

    def launch(self) -> str:
        config.save_settings({"done": True})
        subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), "-m", "angelic.hud"], cwd=str(ROOT), creationflags=0x00000008 | 0x00000200, close_fds=True)
        threading.Timer(1.5, lambda: os._exit(0)).start()
        return "ok"

    def leave(self) -> None:
        os._exit(0)

    # ── the work behind it ──
    def _tell_page(self, what: str, value) -> None:
        if self._window is not None:
            try:
                self._window.evaluate_js(f"window.setup && setup.{what}({json.dumps(value)})")
            except Exception:
                pass

    def _tell(self, what: str, part: float) -> None:
        with self._lock:
            self._progress.update(at=what[:1].upper() + what[1:], done=round(part, 3))

    def _note(self, line: str) -> None:
        with self._lock:
            self._progress["log"] = [*self._progress["log"], line][-12:]

    def _fetch_basics(self) -> None:
        """While the questions are answered: what everybody needs."""
        failed = []
        for name in parts.BASIC:
            try:
                parts.get(name, self._tell)
            except Exception as e:
                log.warning("%s: %s", name, e)
                failed.append(parts.FILES[name][0])
        try:
            parts.get_ears(self._tell)
        except Exception as e:
            log.warning("ears: %s", e)
            failed.append("the offline ears")
        if failed:
            self._note("Not fetched: " + ", ".join(failed))
        self._basics.set()

    def _last_steps(self, autostart: bool) -> None:
        troubles = []

        def step(what: str, work) -> None:
            try:
                self._tell(what, 0.02)
                work()
                self._note(f"\u2713 {what}")
            except Exception as e:
                log.exception(what)
                troubles.append(f"{what}: {str(e)[:160]}")
                self._note(f"\u2717 {what}")
        step("Shortcuts", lambda: shortcuts(autostart))
        self._basics.wait(3600)
        self._note("\u2713 His ears, voice and eyes")
        for want in list(self._wanted):
            if want == "light":
                step("The offline brain", lambda: (parts.get("engine", self._tell), parts.get("brain", self._tell, lambda: self._hurry)))
            elif want == "opencode":
                step("OpenCode", lambda: parts.get_opencode(self._tell))
            else:
                step(f"Ollama with {want[1]}", lambda want=want: (parts.get_ollama(self._tell, lambda: self._hurry), parts.pull(want[1], self._tell, lambda: self._hurry)))
        with self._lock:
            self._progress.update(at="Ready", done=1.0, error=". ".join(troubles), ready=True)


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    from .core.redact import RedactingFilter
    handler = logging.FileHandler(DATA / "setup.log", encoding="utf-8")
    handler.addFilter(RedactingFilter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Angelic.CelestialPlanetaryAI")
    except Exception:
        pass
    again = "--again" in sys.argv
    if again:
        time.sleep(3)                                # (he is closing)
    import webview
    api = Api(again)
    api._window = webview.create_window(naming.PRODUCT, url=str(WEB / "wizard.html"), js_api=api, width=1220, height=800, min_size=(760, 580), background_color="#02060b")
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(DATA / "webview"), icon=str(WEB / "angelic.ico"))
    os._exit(0)


if __name__ == "__main__":
    main()
