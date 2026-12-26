"""Talk to a remote MCP server (Model Context Protocol, "Streamable HTTP"), signed in the way it asks (OAuth 2.1 with PKCE).

`python -m angelic.mcp_link signin <name> <address>` opens the service's own page in your browser: you sign in and press Allow there. Angelic never
sees your password; he gets a key that only opens that service, kept in data/mcp.json (private, not in git). `tools <name>` lists what it offers.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx2 as httpx

from .config import DATA

log = logging.getLogger("angelic.mcp")
STORE = DATA / "mcp.json"
VERSION = "2025-06-18"
_LOCK = threading.RLock()


class NeedsSignIn(RuntimeError):
    """The service wants its owner to sign in (again)."""


def _all() -> dict:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _keep(name: str, entry: dict):
    with _LOCK:
        d = {**_all(), name: entry}
        STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STORE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        os.replace(tmp, STORE)


def servers() -> dict[str, str]:
    """The connected ones: {name: where it is}."""
    return {n: e.get("command") or urlparse(e.get("url", "")).netloc for n, e in _all().items()}


def forget(name: str) -> bool:
    with _LOCK:
        d = _all()
        if name not in d:
            return False
        close(name)
        del d[name]
        tmp = STORE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
        os.replace(tmp, STORE)
    return True


def signed_in(name: str) -> bool:
    return bool(_all().get(name, {}).get("access"))


def _safe(url: str, allow_local: bool = True) -> str:
    """Keys only travel encrypted (or inside this laptop when explicitly allowed). Blocks private/LAN SSRF on remote discovery."""
    import ipaddress
    u = urlparse(url)
    host = (u.hostname or "").strip().lower()
    if u.scheme == "http":
        if allow_local and host in ("127.0.0.1", "localhost"):
            return url
        raise ValueError(f"not a safe address: {url}")
    if u.scheme != "https" or not host:
        raise ValueError(f"not a safe address: {url}")
    if not allow_local:
        if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
            raise ValueError(f"refused local address in remote OAuth metadata: {url}")
        try:
            ip = ipaddress.ip_address(host.split("%", 1)[0])
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified:
                raise ValueError(f"refused private IP in remote OAuth metadata: {url}")
        except ValueError as e:
            if "refused" in str(e):
                raise
    return url


def _json(r) -> dict:
    if r.status_code >= 400:
        raise RuntimeError(f"{r.request.url.host} answered {r.status_code}")      # (never its text: it may hold a key)
    return r.json()


def discover(c, url: str) -> dict:
    """Where this server wants people to sign in."""
    u = urlparse(_safe(url))
    is_local_srv = (u.hostname or "").lower() in ("127.0.0.1", "localhost")
    base, meta = f"{u.scheme}://{u.netloc}", {}
    for at in (f"{base}/.well-known/oauth-protected-resource{u.path}", f"{base}/.well-known/oauth-protected-resource"):
        r = c.get(at)
        if r.status_code == 200:
            meta = r.json()
            break
    issuer = _safe((meta.get("authorization_servers") or [base])[0], allow_local=is_local_srv).rstrip("/")
    iu = urlparse(issuer)
    for at in (f"{iu.scheme}://{iu.netloc}/.well-known/oauth-authorization-server{iu.path}", f"{issuer}/.well-known/openid-configuration"):
        r = c.get(at)
        if r.status_code == 200:
            d = r.json()
            if "S256" not in d.get("code_challenge_methods_supported", ["S256"]):
                raise RuntimeError("this service has no safe sign-in (PKCE)")
            for k in ("authorization_endpoint", "token_endpoint"):
                _safe(d[k], allow_local=is_local_srv)
            if d.get("registration_endpoint"):
                _safe(d["registration_endpoint"], allow_local=is_local_srv)
            return {**d, "scopes": meta.get("scopes_supported") or d.get("scopes_supported") or [], "resource": meta.get("resource") or url}
    raise RuntimeError(f"{u.netloc} doesn't say how to sign in")


def sign_in(name: str, url: str, wait: float = 900, show=webbrowser.open) -> bool:
    """Open the service's page and wait for the owner to press Allow. True = connected."""
    got, state = {}, secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)

    class Back(BaseHTTPRequestHandler):
        def do_GET(self):
            u, q = urlparse(self.path), parse_qs(urlparse(self.path).query)
            ok = u.path == "/callback" and secrets.compare_digest(q.get("state", [""])[0], state)
            if ok:
                got.update({k: v[0] for k, v in q.items()})
            text = "Connected. You can close this page." if ok and "code" in got else "That didn't work. Go back and try again."
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<!doctype html><title>Angelic</title><p style='font:20px sans-serif;margin:3em'>{text}</p>".encode())

        def log_message(self, *a):          # the address holds the one-time code: it isn't written anywhere
            pass

    server = HTTPServer(("127.0.0.1", 0), Back)
    back = f"http://127.0.0.1:{server.server_port}/callback"
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as c:
            d = discover(c, url)
            if not d.get("registration_endpoint"):
                raise RuntimeError("this service doesn't let apps introduce themselves")
            app = _json(c.post(_safe(d["registration_endpoint"]), json={
                "client_name": "Desktop assistant", "redirect_uris": [back], "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"], "token_endpoint_auth_method": "none"}))
            ask = {"response_type": "code", "client_id": app["client_id"], "redirect_uri": back, "state": state, "resource": d["resource"],
                   "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
                   "code_challenge_method": "S256", **({"scope": " ".join(d["scopes"])} if d["scopes"] else {})}
            show(d["authorization_endpoint"] + ("&" if "?" in d["authorization_endpoint"] else "?") + urlencode(ask))
            server.timeout, end = 1, time.time() + wait
            while not got and time.time() < end:
                server.handle_request()
            if "code" not in got or got.get("iss", d.get("issuer")) != d.get("issuer"):
                return False
            k = _json(c.post(d["token_endpoint"], data={"grant_type": "authorization_code", "code": got["code"], "redirect_uri": back,
                                                        "client_id": app["client_id"], "code_verifier": verifier, "resource": d["resource"]}))
        _keep(name, {"url": url, "client": app["client_id"], "token_at": d["token_endpoint"], "resource": d["resource"], "access": k["access_token"],
                     "refresh": k.get("refresh_token", ""), "until": time.time() + float(k.get("expires_in") or 3600)})
        return True
    finally:
        server.server_close()


class Server:
    """One connected service: `tools()` and `call(tool, {...})`."""

    def __init__(self, name: str, timeout: float = 60):
        self.name, self.session, self.n = name, "", 0
        self._io_lock = threading.Lock()
        self.http = httpx.Client(timeout=timeout, follow_redirects=False)
        self.about: dict = {}

    def close(self):
        try:
            self.http.close()
        except Exception:
            pass

    def _key(self, renew: bool = False) -> dict:
        with _LOCK:
            e = _all().get(self.name) or {}
            if e.get("open"):               # everyone may use it: no key
                if renew:
                    raise NeedsSignIn(self.name)
                return e
            if not e.get("access"):
                raise NeedsSignIn(self.name)
            if renew or e["until"] < time.time() + 60:
                if not e.get("refresh"):
                    raise NeedsSignIn(self.name)
                r = self.http.post(_safe(e["token_at"]), data={"grant_type": "refresh_token", "refresh_token": e["refresh"], "client_id": e["client"], "resource": e["resource"]})
                if r.status_code in (400, 401):
                    raise NeedsSignIn(self.name)
                k = _json(r)
                e.update(access=k["access_token"], refresh=k.get("refresh_token") or e["refresh"], until=time.time() + float(k.get("expires_in") or 3600))
                _keep(self.name, e)
            return e

    def _send(self, method: str, params: dict | None = None, note: bool = False, again: bool = True):
        with self._io_lock:
            e = self._key()
            self.n += 1
            body = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({} if note else {"id": self.n})}
            head = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": VERSION,
                    **({"Authorization": f"Bearer {e['access']}"} if e.get("access") else {}), **({"Mcp-Session-Id": self.session} if self.session else {})}
            r = self.http.post(_safe(e["url"]), json=body, headers=head)
            if r.status_code == 401 and again:
                self._key(renew=True)
                return self._send_locked(method, params, note, False)
            if r.status_code == 404 and self.session and again and method != "initialize":      # the session ran out: start a new one
                self.session = ""
                self.about = self._send_locked("initialize", {"protocolVersion": VERSION, "capabilities": {}, "clientInfo": {"name": "desktop-assistant", "version": "1"}}, False, False)
                self._send_locked("notifications/initialized", None, True, False)
                return self._send_locked(method, params, note, False)
            return self._handle_resp(r, body, note)

    def _send_locked(self, method: str, params: dict | None, note: bool, again: bool):
        e = self._key()
        self.n += 1
        body = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({} if note else {"id": self.n})}
        head = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": VERSION,
                **({"Authorization": f"Bearer {e['access']}"} if e.get("access") else {}), **({"Mcp-Session-Id": self.session} if self.session else {})}
        r = self.http.post(_safe(e["url"]), json=body, headers=head)
        return self._handle_resp(r, body, note)

    def _handle_resp(self, r, body: dict, note: bool):
        if r.status_code == 401:
            raise NeedsSignIn(self.name)
        if r.status_code >= 400:
            raise RuntimeError(f"{self.name} answered {r.status_code}: {r.text[:200]}")
        self.session = r.headers.get("mcp-session-id") or self.session
        if note:
            return None
        for m in _messages(r):
            if m.get("id") == body["id"]:
                if "error" in m:
                    raise RuntimeError(str(m["error"].get("message") or m["error"])[:300])
                return m.get("result") or {}
        raise RuntimeError(f"{self.name} sent no answer")

    def open(self):
        self.about = self._send("initialize", {"protocolVersion": VERSION, "capabilities": {}, "clientInfo": {"name": "desktop-assistant", "version": "1"}})
        self._send("notifications/initialized", note=True)
        return self

    def tools(self) -> list[dict]:
        out, more = [], None
        while True:
            r = self._send("tools/list", {"cursor": more} if more else {})
            out += r.get("tools") or []
            more = r.get("nextCursor")
            if not more:
                return out

    def call(self, tool: str, args: dict | None = None) -> dict:
        """{"text": what it said, "data": the same as structured data when it gives that}. Raises RuntimeError when the tool failed."""
        r = self._send("tools/call", {"name": tool, "arguments": args or {}})
        text = "\n".join(str(x.get("text") or x.get("uri") or "") for x in r.get("content") or [] if x.get("type") in ("text", "resource_link")).strip()
        if r.get("isError"):
            raise RuntimeError(text[:300] or f"{tool} failed")
        data = r.get("structuredContent")
        if data is None:
            try:
                data = json.loads(text)
            except ValueError:
                data = None
        return {"text": text, "data": data}


class Program(Server):
    """A server that is a program on this laptop: it is spoken to through its input and output, one line of JSON at a time."""

    def __init__(self, name: str, timeout: float = 60):
        self.name, self.n, self.about, self.timeout = name, 0, {}, timeout
        self._io_lock = threading.Lock()
        import queue
        import shlex
        import shutil
        import subprocess
        from .core.redact import without_keys
        args = [a.strip('"') for a in shlex.split((_all().get(name) or {})["command"], posix=False)]
        args[0] = shutil.which(args[0]) or args[0]
        # (it gets none of Angelic's keys or credentials)
        env = {k: v for k, v in without_keys().items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD|PASS|CREDENTIAL", k, re.I)}
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, creationflags=0x08000000)
        self.got: "queue.Queue" = queue.Queue()
        threading.Thread(target=self._read, name=f"mcp-{name}", daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            try:
                self.got.put(json.loads(line.decode("utf-8", "replace")))
            except ValueError:
                pass
        self.got.put(None)

    def _send(self, method: str, params: dict | None = None, note: bool = False, again: bool = True):
        import queue
        with self._io_lock:
            self.n += 1
            body = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({} if note else {"id": self.n})}
            try:
                self.p.stdin.write((json.dumps(body) + "\n").encode())
                self.p.stdin.flush()
            except OSError:
                raise RuntimeError(f"{self.name} stopped") from None
            end = time.time() + self.timeout
            while not note:
                try:
                    m = self.got.get(timeout=max(0.1, end - time.time()))
                except queue.Empty:
                    raise RuntimeError(f"{self.name} didn't answer in time") from None
                if m is None:
                    raise RuntimeError(f"{self.name} stopped")
                if m.get("id") == body["id"] and "method" not in m:
                    if "error" in m:
                        raise RuntimeError(str(m["error"].get("message") or m["error"])[:300])
                    return m.get("result") or {}
                if "method" in m and "id" in m:         # it asks something of us: we offer nothing of that kind
                    self.p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "not supported"}}) + "\n").encode())
                    self.p.stdin.flush()

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(3)
        except Exception:
            self.p.kill()


_OPEN: dict[str, tuple[Server, list[dict]]] = {}          # connections in use, and what each one offers


def _link(name: str) -> tuple[Server, list[dict]]:
    with _LOCK:
        hit = _OPEN.get(name)
        if hit is not None:
            return hit
    s = (Program if (_all().get(name) or {}).get("command") else Server)(name).open()
    tools = s.tools()
    with _LOCK:
        _OPEN[name] = s, tools
        return _OPEN[name]


def close(name: str):
    with _LOCK:
        s = _OPEN.pop(name, (None,))[0]
    if s is not None:
        s.close()


def tools_of(name: str) -> list[dict]:
    return _link(name)[1]


def notes_of(name: str, tool: str) -> dict:
    """What a server says about one of its tools (readOnlyHint, destructiveHint); {} when it isn't known yet."""
    try:
        return next((t.get("annotations") or {} for t in tools_of(name) if t["name"] == tool), {}) if name in _all() else {}
    except Exception:
        return {}


def use(name: str, tool: str, args: dict) -> dict:
    s, offered = _link(name)
    if tool not in {t["name"] for t in offered}:
        raise RuntimeError(f"it has no tool called {tool}. It has: {', '.join(t['name'] for t in offered)}")
    try:
        return s.call(tool, args)
    except (httpx.HTTPError, NeedsSignIn, RuntimeError) as e:
        if isinstance(e, RuntimeError) and not isinstance(e, NeedsSignIn) and "stopped" not in str(e):
            raise
        close(name)                         # the line broke: once more on a new one
        return _link(name)[0].call(tool, args)


def connect(name: str, url: str = "", command: str = "") -> list[dict]:
    """Remember a server and say what it offers. Its own sign-in page opens only if it wants one."""
    before = _all().get(name)
    close(name)
    if before and before.get("access") and before.get("url") == url:
        return tools_of(name)
    _keep(name, {"command": command} if command else {"url": _safe(url), "open": True})
    try:
        return tools_of(name)
    except NeedsSignIn:
        forget(name)
        if before:
            _keep(name, before)
        if not sign_in(name, url):
            raise RuntimeError("nobody signed in on its page") from None
        return tools_of(name)
    except Exception:
        forget(name)
        if before:
            _keep(name, before)
        raise


def _messages(r) -> list[dict]:
    """The answers in a reply: plain JSON, or a stream of events."""
    if "event-stream" not in r.headers.get("content-type", ""):
        got = r.json()
        return got if isinstance(got, list) else [got]
    out = []
    for block in re.split(r"\r?\n\r?\n", r.text):
        data = "\n".join(ln[5:].lstrip() for ln in block.splitlines() if ln.startswith("data:"))
        if data:
            try:
                out.append(json.loads(data))
            except ValueError:
                pass
    return out


if __name__ == "__main__":
    what, who = (sys.argv + ["", ""])[1:3]
    if what == "signin":
        print("connected" if sign_in(who, sys.argv[3]) else "not connected", flush=True)
    elif what == "tools":
        for t in Server(who).open().tools():
            print(f"{t['name']}: {(t.get('description') or '')[:1500]}\n    {json.dumps(t.get('inputSchema') or {})[:3000]}")
