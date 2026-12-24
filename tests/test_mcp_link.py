"""Signing in to a remote MCP server and using it, against a small pretend server on this laptop."""
import base64
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest

from jarvis import mcp_link


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_link, "STORE", tmp_path / "mcp.json")
    s = {"key": "key-1", "calls": [], "sessions": 0, "stream": False, "challenge": "", "form": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def out(self, d, code=200, head=None, kind="application/json"):
            body = d if isinstance(d, bytes) else json.dumps(d).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), **(head or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/.well-known/oauth-protected-resource/mcp":
                return self.out({"resource": s["base"] + "/mcp", "authorization_servers": [s["base"]], "scopes_supported": ["songs:create"]})
            if self.path == "/.well-known/oauth-authorization-server":
                return self.out({"issuer": s["base"], "authorization_endpoint": s["base"] + "/authorize", "token_endpoint": s["base"] + "/token",
                                 "registration_endpoint": s["base"] + "/register", "code_challenge_methods_supported": ["S256"]})
            self.out({}, 404)

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
            if self.path == "/register":
                return self.out({"client_id": "app-1"}, 201)
            if self.path == "/token":
                f = {k: v[0] for k, v in parse_qs(raw).items()}
                s["form"].append(f)
                if f["grant_type"] == "authorization_code":
                    good = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode() == s["challenge"]
                    return self.out({"access_token": s["key"], "refresh_token": "again-1", "expires_in": 3600}) if good and f["code"] == "once" else self.out({}, 400)
                if f["refresh_token"] != "again-1":
                    return self.out({}, 400)
                s["key"] = "key-2"
                return self.out({"access_token": "key-2", "expires_in": 3600})
            m = json.loads(raw)
            if self.headers.get("Authorization") != "Bearer " + s["key"]:
                return self.out({"error": "sign in"}, 401)
            if m["method"] == "initialize":
                s["sessions"] += 1
                return self.out({"jsonrpc": "2.0", "id": m["id"], "result": {"serverInfo": {"name": "songs"}}}, head={"Mcp-Session-Id": f"s{s['sessions']}"})
            if self.headers.get("Mcp-Session-Id") != f"s{s['sessions']}":
                return self.out({}, 404)
            if "id" not in m:
                return self.out(b"", 202)
            s["calls"].append(m)
            if m["method"] == "tools/list":
                r = {"tools": [{"name": "b"}]} if m["params"].get("cursor") else {"tools": [{"name": "a"}], "nextCursor": "2"}
            elif m["params"]["name"] == "bad":
                r = {"isError": True, "content": [{"type": "text", "text": "no credits"}]}
            else:
                r = {"content": [{"type": "text", "text": '{"song": "x"}'}]}
            a = {"jsonrpc": "2.0", "id": m["id"], "result": r}
            if s["stream"]:
                note = {"jsonrpc": "2.0", "method": "notifications/progress"}
                return self.out(f"event: message\ndata: {json.dumps(note)}\n\nevent: message\ndata: {json.dumps(a)}\n\n".encode(), kind="text/event-stream")
            self.out(a)

    web = ThreadingHTTPServer(("127.0.0.1", 0), H)
    s["base"] = f"http://127.0.0.1:{web.server_port}"
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield s
    web.shutdown()


def press_allow(s, **change):
    """What the owner does in the browser."""
    def show(url):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        s["challenge"], s["asked"] = q["code_challenge"], q
        back = {"code": "once", "state": q["state"], **change}
        threading.Thread(target=lambda: httpx2.get(q["redirect_uri"], params=back), daemon=True).start()
    return show


def test_sign_in_and_use(service):
    assert mcp_link.sign_in("songs", service["base"] + "/mcp", 10, press_allow(service))
    assert service["asked"]["scope"] == "songs:create" and mcp_link.signed_in("songs")
    m = mcp_link.Server("songs").open()
    assert [t["name"] for t in m.tools()] == ["a", "b"]
    assert m.call("make", {"style": "drill"})["data"] == {"song": "x"}
    service["stream"] = True
    assert m.call("make")["data"] == {"song": "x"}
    with pytest.raises(RuntimeError, match="no credits"):
        m.call("bad")


def test_a_stranger_cannot_answer_for_the_owner(service):
    assert not mcp_link.sign_in("songs", service["base"] + "/mcp", 2, press_allow(service, state="guess"))
    assert not mcp_link.signed_in("songs")
    assert not mcp_link.sign_in("songs", service["base"] + "/mcp", 5, press_allow(service, iss="https://elsewhere.example"))


def test_an_old_key_is_renewed_and_a_lost_session_reopened(service):
    mcp_link.sign_in("songs", service["base"] + "/mcp", 10, press_allow(service))
    m = mcp_link.Server("songs").open()
    service["key"] = "changed"                       # the service no longer takes the old key
    assert m.call("make")["data"] and mcp_link._all()["songs"]["access"] == "key-2" and mcp_link._all()["songs"]["refresh"] == "again-1"
    service["sessions"] += 1                         # ...and has forgotten the session
    assert m.call("make")["data"]


def test_needs_the_owner(service):
    with pytest.raises(mcp_link.NeedsSignIn):
        mcp_link.Server("songs").open()
    mcp_link._keep("songs", {"url": service["base"] + "/mcp", "client": "app-1", "token_at": service["base"] + "/token", "resource": "", "access": "old", "refresh": "gone", "until": 0})
    with pytest.raises(mcp_link.NeedsSignIn):
        mcp_link.Server("songs").open()


def test_keys_only_travel_encrypted():
    with pytest.raises(ValueError):
        mcp_link._safe("http://example.com/mcp")
