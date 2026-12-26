"""Ears and voice of any service in providers.py: a recording in, words out; words in, a voice out. The same key as for the brain.

hear(id, name, sound, language, hint) -> text        speak(id, text, gender, accent) -> (samples, rate)
Both raise when it didn't work. A service that refuses rests for a while (`ready`), and the next one takes over.
"""
from __future__ import annotations

import base64
import logging
import os
import threading
import time

import numpy as np

from .providers import BY_ID

log = logging.getLogger("angelic.services")
SR = 24000
_rest: dict[tuple[str, str], tuple[float, str]] = {}
_model: dict[tuple[str, str], str] = {}                 # the model that answered: asked first next time
_lock = threading.Lock()
_line: list = []


class Refused(RuntimeError):
    pass


def _http():
    with _lock:
        if not _line:
            import httpx
            _line.append(httpx.Client(timeout=20, limits=httpx.Limits(keepalive_expiry=120)))
        return _line[0]


def key(sid: str) -> str:
    return (os.getenv(BY_ID[sid]["env"]) or "").strip() if sid in BY_ID else ""


def ready(sid: str, what: str) -> bool:
    """what: "ears" or "voice"."""
    return bool(key(sid)) and what in BY_ID[sid]["gives"] and time.time() >= _rest.get((sid, what), (0, ""))[0]


def why(sid: str, what: str) -> str:
    return _rest.get((sid, what), (0, ""))[1]


def wake(sid: str = "") -> None:
    for k in [k for k in _rest if not sid or k[0] == sid]:
        _rest.pop(k, None)


def _check(r, sid: str, what: str):
    if r.status_code < 300:
        return r
    said = {401: "the key was not accepted", 403: "the key may not do this", 402: "there is no credit on the account", 429: "its allowance is used up for the moment"}.get(r.status_code, f"it answered {r.status_code}")
    _rest[sid, what] = (time.time() + {401: 6 * 3600, 403: 6 * 3600, 402: 3600, 429: 120}.get(r.status_code, 300), said)
    log.info("%s of %s rests: %s", what, sid, said)
    raise Refused(f"{BY_ID[sid]['name']}: {said}")


def _guard(sid: str, what: str, work):
    try:
        return work()
    except Refused:
        raise
    except Exception as e:
        _rest[sid, what] = (time.time() + 45, f"no answer ({type(e).__name__})")
        raise Refused(f"{BY_ID[sid]['name']}: no answer ({type(e).__name__})") from e


def _each_model(sid: str, what: str, models: list[str], ask):
    """The first model that this key may use."""
    known, last = _model.get((sid, what)), None
    for m in ([known] if known else []) + [m for m in models if m != known]:
        last = ask(m)
        if last.status_code < 300:
            _model[sid, what] = m
            return last
        if last.status_code not in (400, 404, 403):          # (this one isn't open to them: the next may be)
            break
    return _check(last, sid, what)


def _gemini(sid: str, what: str, wanted: str, fallback: list[str], body: dict):
    """Google's own address: its OpenAI-like one has no ears or voice."""
    head, root = {"x-goog-api-key": key(sid)}, "https://generativelanguage.googleapis.com/v1beta/"
    models = list(fallback)
    if (sid, what) not in _model:
        import re
        r = _check(_http().get(root + "models?pageSize=1000", headers=head), sid, what)
        have = [m["name"].removeprefix("models/") for m in r.json().get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
        models = sorted((m for m in have if re.search(wanted, m)), key=lambda m: (-float((re.findall(r"\d+(?:\.\d+)?", m) or ["0"])[0]), "pro" in m, len(m)))[:4] or models
    return _each_model(sid, what, models, lambda m: _http().post(f"{root}models/{m}:generateContent", headers=head, json=body, timeout=30))


# ── ears ──
def hear(sid: str, name: str, sound: bytes, language: str = "en", hint: str = "") -> str:
    p = BY_ID[sid]
    how, auth = p.get("hear") or {}, {"Authorization": f"Bearer {key(sid)}"}
    mime = "audio/ogg" if name.endswith("ogg") else "audio/wav"

    def work() -> str:
        kind = how.get("kind", "openai")
        if kind == "openai":
            url = (how.get("base_url") or p["base_url"]).rstrip("/") + "/audio/transcriptions"
            form = {"language": language, "response_format": "json"} | ({"prompt": hint[:800]} if hint and sid != "mistral" else {})
            return _each_model(sid, "ears", how["models"], lambda m: _http().post(url, headers=auth, data={"model": m, **form}, files={"file": (name, sound, mime)})).json().get("text", "")
        if kind == "gemini":
            ask = "Write down exactly what is said in this recording, in its own language, and nothing else. If nobody speaks, answer with an empty line." + (f" Names that may occur: {hint[:300]}" if hint else "")
            r = _gemini(sid, "ears", r"^gemini-[\d.]+-flash(-lite)?$", ["gemini-3.5-flash-lite"], {"contents": [{"parts": [{"text": ask}, {"inline_data": {"mime_type": mime, "data": base64.b64encode(sound).decode()}}]}], "generationConfig": {"temperature": 0}}).json()
            return "".join(x.get("text", "") for c in r.get("candidates", [])[:1] for x in (c.get("content") or {}).get("parts", []) if not x.get("thought"))
        if kind == "deepgram":
            r = _check(_http().post("https://api.deepgram.com/v1/listen", params={"model": "nova-3", "smart_format": "true", "language": language}, headers={"Authorization": f"Token {key(sid)}", "Content-Type": mime}, content=sound), sid, "ears")
            return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
        if kind == "elevenlabs":
            return _each_model(sid, "ears", ["scribe_v2", "scribe_v1"], lambda m: _http().post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": key(sid)}, data={"model_id": m, "language_code": language, "tag_audio_events": "false"},
                                                                                              files={"file": (name, sound, mime)})).json().get("text", "")
        if kind == "xai":
            return _check(_http().post("https://api.x.ai/v1/stt", headers=auth, data={"language": language}, files={"file": (name, sound, mime)}), sid, "ears").json().get("text", "")
        if kind == "assemblyai":
            head, root = {"Authorization": key(sid)}, "https://api.assemblyai.com/v2/"
            up = _check(_http().post(root + "upload", headers=head, content=sound), sid, "ears").json()["upload_url"]
            job = _check(_http().post(root + "transcript", headers=head, json={"audio_url": up, "language_code": language}), sid, "ears").json()["id"]
            for _ in range(60):
                r = _check(_http().get(root + "transcript/" + job, headers=head), sid, "ears").json()
                if r["status"] in ("completed", "error"):
                    break
                time.sleep(0.4)
            if r["status"] != "completed":
                raise RuntimeError(r.get("error") or "too slow")
            return r.get("text") or ""
        raise RuntimeError("no ears")
    return str(_guard(sid, "ears", work) or "").strip()


# ── voice ──
_ELEVEN = {"british": ("JBFqnCBsd6RMkjVDRZzb", "Xb7hH8MSUJpSbSDYk0k2"), "american": ("nPczCjzI2devNBz1zQrb", "EXAVITQu4vr4xnSDxMaL")}
_AURA = {"british": ("aura-2-draco-en", "aura-2-pandora-en"), "american": ("aura-2-apollo-en", "aura-2-thalia-en")}
_cartesia: dict[str, str] = {}


def _sound(data: bytes) -> tuple[np.ndarray, int]:
    import miniaudio
    dec = miniaudio.decode(data, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=SR)
    return np.frombuffer(dec.samples.tobytes(), np.int16), SR


def speak(sid: str, text: str, gender: str = "male", accent: str = "british") -> tuple[np.ndarray, int]:
    """In the chosen voice. (A Nigerian accent exists only at Microsoft and Fish: here it is the British voice, told to sound so where that is possible.)"""
    p, woman = BY_ID[sid], int(gender == "female")
    how, auth = p.get("speak") or {}, {"Authorization": f"Bearer {key(sid)}"}

    def work():
        kind = how.get("kind", "openai")
        if kind == "openai":
            url, voice, form = p["base_url"].rstrip("/") + "/audio/speech", how["voices"].get(accent, how["voices"]["british"])[woman], how.get("format", "mp3")

            def ask(m):
                body = {"model": m, "voice": voice, "input": text, "response_format": form}
                if how.get("manner") and "gpt" in m:
                    body["instructions"] = f"A calm, warm assistant with a natural {accent.title()} English accent. Clear and unhurried."
                return _http().post(url, headers=auth, json=body)
            return _sound(_each_model(sid, "voice", how["models"], ask).content)
        if kind == "gemini":
            body = {"contents": [{"parts": [{"text": f"Say in a calm, warm {accent.title()} English accent: {text}"}]}],
                    "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore" if woman else "Charon"}}}}}
            r = _gemini(sid, "voice", r"tts", ["gemini-2.5-flash-preview-tts"], body).json()
            part = next(x["inlineData"] for x in r["candidates"][0]["content"]["parts"] if "inlineData" in x)
            rate = int((str(part.get("mimeType")).split("rate=") + ["24000"])[1].split(";")[0])
            return np.frombuffer(base64.b64decode(part["data"]), np.int16), rate
        if kind == "elevenlabs":
            voice = _ELEVEN.get(accent, _ELEVEN["british"])[woman]
            return _sound(_check(_http().post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}", params={"output_format": "mp3_44100_128"}, headers={"xi-api-key": key(sid)}, json={"text": text, "model_id": "eleven_flash_v2_5"}), sid, "voice").content)
        if kind == "deepgram":
            return _sound(_check(_http().post("https://api.deepgram.com/v1/speak", params={"model": _AURA.get(accent, _AURA["british"])[woman]}, headers={"Authorization": f"Token {key(sid)}"}, json={"text": text}), sid, "voice").content)
        if kind == "xai":
            return _sound(_check(_http().post("https://api.x.ai/v1/tts", headers=auth, json={"text": text, "voice_id": "ara" if woman else "rex", "language": "en"}), sid, "voice").content)
        if kind == "cartesia":
            head, sex = {**auth, "Cartesia-Version": "2025-04-16"}, "feminine" if woman else "masculine"
            if sex not in _cartesia:
                got = _check(_http().get("https://api.cartesia.ai/voices", params={"gender": sex, "limit": 100}, headers=head), sid, "voice").json()
                rows = [v for v in (got.get("data") if isinstance(got, dict) else got) or [] if str(v.get("language", "en")).startswith("en")]
                rows.sort(key=lambda v: "british" not in (str(v.get("name")) + str(v.get("description"))).lower())
                _cartesia[sex] = rows[0]["id"]
            return _sound(_check(_http().post("https://api.cartesia.ai/tts/bytes", headers=head, json={"model_id": "sonic-3", "transcript": text, "voice": {"mode": "id", "id": _cartesia[sex]}, "language": "en",
                                                                                                       "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": SR}}), sid, "voice").content)
        raise RuntimeError("no voice")
    pcm, sr = _guard(sid, "voice", work)
    if len(pcm) < sr // 10:
        raise Refused(f"{p['name']}: no sound came back")
    from .hud.offline_voice import _level               # (as loud as his other voices)
    return (_level(pcm.astype(np.float64) / 32768) * 32767).astype(np.int16), sr
