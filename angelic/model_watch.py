"""Keeps Angelic's brains on current models.

Every day (or on /refresh) it lists each provider's models, notices when the model
a brain uses disappears, gets marked deprecated, or is silently redirected by the
provider, and picks the best current replacement. It also moves a brain up to a
newer model when one that ranks higher appears.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import httpx

from .brains import LEDGER, Brain, classify, is_free

_DUMMY_LOCK = threading.RLock()

CHECK_EVERY = 24 * 3600
BAD_FOR = 24 * 3600
def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _version(model_id: str) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)", model_id)
    return float(m.group(1)) if m else 0.0


class ModelWatcher:
    def __init__(self, data_dir: Path, notify=print):
        self.cache_file = data_dir / "models_cache.json"
        self.notice_file = data_dir / "notices.json"
        self.cache: dict = _load(self.cache_file, {})
        self.notices: list = _load(self.notice_file, [])
        self.notify = notify
        self._lock = threading.RLock()
        self._redirects_seen: set[tuple[str, str]] = set()
        self._asked_left = 0.0

    # ── notices (what he knows about his own models) ──
    def add_notice(self, text: str, level: str = "info"):
        if not any(n["text"] == text for n in self.notices[-30:]):
            self.notices.append({"ts": time.time(), "level": level, "text": text})
            self.notices = self.notices[-200:]
            self._save()
        self.notify(text)

    def recent_warnings(self, n: int = 5, days: int = 7) -> list[str]:
        cutoff = time.time() - days * 86400
        return [x["text"] for x in self.notices if x["level"] == "warn" and x["ts"] >= cutoff][-n:]

    def _save(self):
        import os
        with getattr(self, "_lock", None) or _DUMMY_LOCK:
            for p, obj in ((self.cache_file, self.cache), (self.notice_file, self.notices)):
                tmp = p.with_suffix(".tmp")
                tmp.write_text(json.dumps(obj, indent=2), encoding="utf-8")
                os.replace(tmp, p)

    # ── model listing per provider ──
    def list_models(self, brain: Brain) -> list[dict]:
        if brain.provider == "gemini":
            return self._list_gemini(brain)
        if brain.provider == "openrouter":
            return self._list_openrouter(brain)
        return self._list_generic(brain)

    def _list_gemini(self, brain: Brain) -> list[dict]:
        out, token = [], None
        while True:
            params = {"pageSize": 1000}
            if token:
                params["pageToken"] = token
            r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models", params=params,
                          headers={"x-goog-api-key": brain.api_key or ""}, timeout=30)
            r.raise_for_status()
            data = r.json()
            for m in data.get("models", []):
                if "generateContent" not in m.get("supportedGenerationMethods", []):
                    continue
                desc = str(m.get("description") or "").lower()
                name_l = str(m.get("displayName") or "").lower()
                is_dep = bool(re.search(r"\b(deprecated|discontinued|shut ?down|will be retired|has been retired)\b", f"{desc} {name_l}"))
                out.append({
                    "id": m["name"].removeprefix("models/"),
                    "context": m.get("inputTokenLimit"),
                    "deprecated": is_dep,
                    "vision": True,
                })
            token = data.get("nextPageToken")
            if not token:
                return out

    def _list_openrouter(self, brain: Brain) -> list[dict]:
        r = httpx.get("https://openrouter.ai/api/v1/models", timeout=30)
        r.raise_for_status()
        out = []
        for m in r.json().get("data", []):
            if not is_free(brain.base_url, m["id"]) or m["id"].startswith("openrouter/"):
                continue
            params = m.get("supported_parameters")
            if params is not None and "tools" not in params:
                continue  # Angelic needs tool calling
            mods = (m.get("architecture") or {}).get("input_modalities") or []
            exp = m.get("expiration_date")
            expiring = False
            if isinstance(exp, str) and exp.strip():
                try:
                    import datetime as _dt
                    dt = _dt.datetime.fromisoformat(exp.strip().replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=_dt.timezone.utc)
                    expiring = dt.timestamp() <= time.time() + 7 * 86400
                except ValueError:
                    expiring = False
            out.append({
                "id": m["id"],
                "context": m.get("context_length"),
                "deprecated": bool(m.get("deprecated") or expiring),
                "vision": "image" in mods,
            })
        return out

    def _list_generic(self, brain: Brain) -> list[dict]:
        out = []
        if brain.provider == "anthropic":            # (its list wants the key in a header of its own)
            r = httpx.get("https://api.anthropic.com/v1/models", params={"limit": 100}, timeout=30,
                          headers={"x-api-key": brain.api_key or "", "anthropic-version": "2023-06-01"})
            r.raise_for_status()
            return [{"id": m["id"], "context": m.get("max_input_tokens"), "deprecated": False, "vision": True} for m in r.json().get("data", [])]
        for m in brain.client.models.list().data:
            d = m.model_dump()
            out.append({
                "id": m.id,
                "context": d.get("context_window") or d.get("context_length"),
                "deprecated": d.get("active") is False or bool(
                    d.get("deprecated") or d.get("deprecation_date") or d.get("sunset")),
                "vision": self._sees(m.id, d),
            })
        return out

    @staticmethod
    def _sees(mid: str, d: dict) -> bool:
        """The service says so in one of its ways, or the family is known to see."""
        from .providers import SEES
        told = (d.get("architecture") or {}).get("input_modalities") if isinstance(d.get("architecture"), dict) else None
        told = told or d.get("input_modalities") or (d.get("modalities") or {}).get("input") if isinstance(d.get("modalities") or {}, dict) else told
        if isinstance(told, list) and told:
            return "image" in told
        can = d.get("capabilities")
        if isinstance(can, dict) and isinstance(can.get("vision"), bool):
            return can["vision"]
        return bool(SEES.search(mid))

    # ── ranking & picking ──
    def rank(self, brain: Brain, models: list[dict]) -> list[dict]:
        avoid = [re.compile(a, re.I) for a in brain.avoid]
        prefer = [re.compile(p, re.I) for p in brain.prefer]
        usable = [m for m in models if is_free(brain.base_url, m["id"])
                  and not any(a.search(m["id"]) for a in avoid) and (m.get("vision") or not brain.name.endswith("-eyes"))]

        def score(m):
            mid = m["id"].lower()
            pref = next((i for i, p in enumerate(prefer) if p.search(mid)), len(prefer))
            unstable = any(w in mid for w in ("preview", "exp", "beta"))
            return (m["deprecated"], pref, unstable, -_version(mid), -(m.get("context") or 0))

        return sorted(usable, key=score)

    def probe(self, brain: Brain, model_id: str) -> tuple[bool, str]:
        """One tiny request to check the model really answers on this key. None is spent on an allowance that is used up."""
        pool, now = LEDGER.pool(brain), time.time()
        with LEDGER.lock:
            if pool.zone and pool.wait(0, 0, now)[0] > 0 or brain.provider_rest(now):
                return True, "daily_quota"
            pool.log.append([now, 0, 0])
        try:
            brain.client.chat.completions.create(
                model=model_id, messages=[{"role": "user", "content": "Reply with: OK"}], **{"max_completion_tokens" if brain.provider == "openai" else "max_tokens": 32})
            return True, "ok"
        except Exception as e:
            kind, _, _ = classify(e)
            if kind in ("rate_limit", "daily_quota", "account_daily", "network", "server", "slow", "garbled"):
                return True, kind  # it exists; it's just busy right now
            return False, kind

    def check_key(self, brain: Brain) -> str:
        """One real request with this key, and what came of it in words. (A provider's list of models is no proof: some show it to anybody.)"""
        name = brain.provider.capitalize()
        if str(brain.disabled or "").startswith("API key rejected"):
            return f"{name}: the key was not accepted. Copy it again from their page"
        if not brain.model:
            return f"{name}: no model answered ({brain.disabled or 'try again later'})"
        ok, kind = self.probe(brain, brain.model)
        if kind == "auth":
            brain.disabled = "API key rejected: check it"
            return f"{name}: the key was not accepted. Copy it again from their page"
        return (f"{name}: works" if kind == "ok" else
                f"{name}: today's free allowance is used up, it works again tomorrow" if kind in ("daily_quota", "account_daily") else
                f"{name}: the key is fine, but it is busy for a minute" if kind == "rate_limit" else
                f"{name}: couldn't be reached, so the key isn't checked yet" if kind == "network" else
                f"{name}: has trouble right now, so the key isn't checked yet" if ok else f"{name}: {brain.model} doesn't answer ({kind})")

    def openrouter_left(self, brains: list[Brain]):
        """OpenRouter says how many of the account's free requests are used today; asking isn't a model request."""
        b = next((b for b in brains if "openrouter.ai" in b.base_url and b.api_key), None)
        if b is None or time.time() - self._asked_left < 1800:
            return
        self._asked_left = now = time.time()
        try:
            r = httpx.get(b.base_url + "/key", headers={"Authorization": f"Bearer {b.api_key}"}, timeout=15)
            r.raise_for_status()
            d = (r.json().get("data") or {}).get("free_model_daily_requests") or {}
            if d.get("limit"):
                LEDGER.pool(b).learn("rpd", float(d["limit"]), now, float(d.get("used") or 0))
        except Exception:
            pass                            # Angelic's own count goes on

    def refresh_all(self, brains: list[Brain], force: bool = False):
        self.openrouter_left(brains)
        for b in brains:
            if b.client is None:
                continue
            if b.disabled and not force:
                continue
            if force and b.disabled and not b.disabled.startswith("no API key"):
                b.disabled = None
            try:
                self.resolve(b, force=force)
            except Exception as e:
                self.add_notice(f"Couldn't check the models for brain '{b.name}': {e}", "warn")

    def resolve(self, brain: Brain, force: bool = False) -> str | None:
        entry = self.cache.setdefault(brain.name, {})
        now = time.time()
        bad = {m: t for m, t in entry.get("bad", {}).items() if t > now}
        entry["bad"] = bad
        same_cfg = entry.get("config") == [brain.provider, brain.configured_model]
        fresh = now - entry.get("checked_at", 0) < CHECK_EVERY
        if not force and fresh and same_cfg and entry.get("model") and entry["model"] not in bad:
            self._apply(brain, entry)
            return brain.model

        try:
            models = self.list_models(brain)
        except Exception as e:
            if classify(e)[0] == "auth":
                brain.disabled = "API key rejected: check it"
                return None
            if entry.get("model") and entry["model"] not in bad and same_cfg:       # (config.yaml names another one now: that one)
                self._apply(brain, entry)
                return brain.model
            if brain.configured_model != "auto":
                brain.model = brain.configured_model
                return brain.model
            brain.disabled = f"couldn't list models ({str(e)[:120]})"
            return None

        by_id = {m["id"]: m for m in models}
        current = entry.get("model") if same_cfg else None
        if current and current not in bad:
            if current not in by_id:
                self.add_notice(f"Brain '{brain.name}': {brain.provider} no longer offers {current}. "
                                f"Picking a replacement.", "warn")
            elif by_id[current]["deprecated"]:
                self.add_notice(f"Brain '{brain.name}': {brain.provider} marks {current} as deprecated "
                                f"or ending soon. Moving to a newer model.", "warn")

        if brain.configured_model != "auto":
            m = by_id.get(brain.configured_model)
            if m and not m["deprecated"] and brain.configured_model not in bad:
                return self._pick(brain, entry, m)
            if brain.fixed:
                brain.model = None
                brain.disabled = f"{brain.configured_model} isn't available any more"
                return None
            self.add_notice(f"Brain '{brain.name}': the model pinned in config.yaml ({brain.configured_model}) "
                            f"is missing or deprecated, so I'm choosing one automatically.", "warn")

        ranked = [m for m in self.rank(brain, models) if m["id"] not in bad]
        if current and ranked and ranked[0]["id"] == current:
            return self._pick(brain, entry, ranked[0])
        for m in ranked[:3]:
            ok, why = self.probe(brain, m["id"])
            if ok:
                return self._pick(brain, entry, m)
            if why == "auth":
                brain.disabled = "API key rejected: check it"
                return None
            bad[m["id"]] = now + BAD_FOR
        if current and current in by_id and current not in bad:
            return self._pick(brain, entry, by_id[current])
        brain.model = None
        entry["checked_at"] = now - CHECK_EVERY + 1800  # try again in 30 min
        self._save()
        self.add_notice(f"Brain '{brain.name}': no model answered (the free quota may be used up). "
                        f"I'll try again later.", "warn")
        return None

    def _pick(self, brain: Brain, entry: dict, m: dict) -> str:
        old = entry.get("model")
        entry.update(model=m["id"], context=m.get("context"), vision=m.get("vision"),
                     checked_at=time.time(), config=[brain.provider, brain.configured_model])
        self._save()
        self._apply(brain, entry)
        if old and old != m["id"]:
            self.add_notice(f"Brain '{brain.name}' moved from {old} to {m['id']}.", "warn")
        return m["id"]

    def _apply(self, brain: Brain, entry: dict):
        brain.model = entry["model"]
        brain.context_window = entry.get("context")
        if brain.vision_auto:
            brain.vision = bool(entry.get("vision"))

    def mark_bad(self, brain: Brain, model: str | None, reason: str):
        if not model:
            return
        entry = self.cache.setdefault(brain.name, {})
        entry.setdefault("bad", {})[model] = time.time() + BAD_FOR
        entry["checked_at"] = 0
        self._save()

    def note_redirect(self, brain: Brain, served: str):
        pair = (brain.model or "", served)
        if pair in self._redirects_seen:
            return
        self._redirects_seen.add(pair)
        self.add_notice(f"Brain '{brain.name}': I asked for {brain.model} but {brain.provider} answered with "
                        f"{served}. The old model is probably deprecated; I'll re-check at the next model check.",
                        "warn")
        self.cache.setdefault(brain.name, {})["checked_at"] = 0
        self._save()
