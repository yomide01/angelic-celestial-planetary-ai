"""The butler: accents, manners, choosing a brain, the map of himself, voices, MCP. No sound is played and nothing leaves the laptop."""
import types

import numpy as np
import pytest

from jarvis import accent, instant, manners, mcp_link, mind
from jarvis.hud import fish, piper, tone
from jarvis.hud.speak import Speaker


@pytest.mark.parametrize("said, want", [
    ("speak British", "british"), ("I want British accent", "british"), ("speak British, not Nigerian", "british"), ("Junior speak Brittish English", "british"),
    ("talk like Jarvis", "british"), ("switch from British to Nigerian", "nigerian"), ("speak nija English", "nigerian"), ("switch to American English", "american"),
    ("open the British Airways website", None), ("write in British English", None), ("talk to me about America", None), ("Jarvis, what is the time", None), ("I need a Nigerian passport", None)])
def test_accents(said, want):
    assert accent.parse(said) == want


def test_old_voices_keep_their_accent():
    assert accent.of("en-GB-RyanNeural") == "british" and all(accent.of(v) == k for k, v in accent.VOICES.items())


@pytest.mark.parametrize("said, want", [
    ("call me sir", ("sir", "")), ("call me ma", ("ma", "")), ("call me by my name", ("name", "")), ("call me Tunde", ("name", "Tunde")), ("stop calling me sir", ("name", "")),
    ("call me back later", None), ("call me when it is done", None), ("call me a taxi", None)])
def test_how_to_address(said, want):
    assert manners.parse(said) == want


def test_sir_once_and_never_the_name():
    p = lambda t: manners.polite(t, "sir", "Tunde")
    assert p("Done.") == "Done, sir."
    assert p("Good morning, Tunde. What do you need?") == "Good morning, sir. What do you need?"
    assert p("Right away, sir. It is open.") == "Right away, sir. It is open."
    assert p("Here:\n- a\n- b\n- c\n- d") == "Here:\n- a\n- b\n- c\n- d"
    assert p(p("Done.")) == p("Done.")
    assert manners.polite("Done, Tunde.", "name", "Tunde") == "Done, Tunde."


@pytest.mark.parametrize("said, fn", [
    ("what AI brain model are you currently using for your brain", "_model"), ("which AI model are you using right now", "_model"), ("switch your brain to Groq", "_brain"),
    ("add my Fish Audio key", "_key_page"), ("change my API keys", "_key_page"), ("show me the Windows product key", None), ("open my keys folder", None), ("switch to gemini", "_brain"), ("use your local brain", "_brain"), ("go back to automatic", "_brain"), ("show me your internal workflow on my laptop screen, full view", "_brain"),
    ("show me your AI internal system architecture", "_brain"), ("switch to Chrome", None), ("show me the architecture of the Eiffel tower", None), ("what laptop model are you running on", None)])
def test_brain_questions(said, fn):
    hit = instant.find(said)
    assert (hit and hit[0].__name__) == fn


def _router():
    from jarvis.brains import Brain, BrainRouter
    made = [Brain(name=n, provider=p, base_url="https://example.invalid/v1", api_key="x", model=m) for n, p, m in
            (("a", "nvidia", "nvidia/nemotron-x"), ("b", "groq", "qwen/qwen-y"), ("c", "gemini", "gemini-z"))]
    return BrainRouter(made)


def test_a_chosen_brain_is_used_and_given_back():
    try:
        r = _router()
    except TypeError:
        pytest.skip("Brain is built differently")
    kept = {}
    hud = types.SimpleNamespace(agent=None, _state_set=lambda k, v: kept.update({k: v}))
    assert "gemini-z" in mind.answer(hud, r, "switch to gemini", instant._model_name) and r.pinned == "c" == kept["brain"]
    assert r._next(False, set(), role="executor").name == "c"
    assert r._next(False, {"c"}, role="executor").name != "c"                 # it failed: another one stands in
    assert "don't have" in mind.answer(hud, r, "switch your brain to Claude Opus", instant._model_name) and r.pinned == "c"
    mind.answer(hud, r, "go back to automatic", instant._model_name)
    assert r.pinned == "" == kept["brain"]


def test_only_the_free_fish_voice(monkeypatch):
    import httpx
    sent = {}

    def post(self, url, **k):
        sent.update(k, url=url)
        return httpx.Response(402, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx.Client, "post", post)
    monkeypatch.setenv("FISH_API_KEY", "made-up")
    fish.wake()
    assert fish.make("Good evening.", "british") is None
    assert sent["headers"]["model"] == "s3-pro-free" and sent["url"].startswith("https://api.fish.audio/")
    assert not fish.ready() and fish.resting()                     # not asked again for hours
    fish.wake()
    monkeypatch.delenv("FISH_API_KEY")
    assert not fish.ready()


def test_the_machine_tone_keeps_the_words():
    sr = 24000
    x = (np.sin(2 * np.pi * 220 * np.arange(sr) / sr) * 9000).astype(np.int16)
    y = tone.machine(x, sr)
    assert y.dtype == np.int16 and 0 <= len(y) - len(x) < sr * 0.1 and np.abs(y.astype(int)).max() < 32700
    assert 0.8 < np.sqrt(np.mean(y[:len(x)].astype(float) ** 2)) / np.sqrt(np.mean(x.astype(float) ** 2)) < 1.2


def test_the_accents_sound_different_offline():
    try:
        said = {a: piper.written("The last car was not there.", a)[0] for a in accent.VOICES}
    except Exception as e:
        pytest.skip(f"no Windows voice here: {e}")
    assert len(set(said.values())) == 3
    assert "lˈɑːst" in said["british"] and "kˈɑːɹ" in said["american"] and "kˈɑːɹ" not in said["british"]
    assert "ð" not in said["nigerian"] and "æ" not in "".join(said.values())


def test_a_reply_never_changes_voice_midway(monkeypatch):
    s = Speaker({"hud": {}}, lambda v: None)
    heard = []
    monkeypatch.setattr(s, "_fish", lambda t: (np.ones(10, np.int16), 24000) if t.startswith("One") else None)
    monkeypatch.setattr(s, "_first_voice", lambda t, patience=3.0: (np.zeros(10, np.int16), 24000))
    monkeypatch.setattr(s, "_play", lambda pcm, sr: heard.append(int(pcm[0])))
    monkeypatch.setattr("jarvis.hud.speak.net", types.SimpleNamespace(offline=lambda: False))
    s.say("One is here. " + "Two is a longer sentence that fills the piece. " * 7)
    assert heard[0] == 1 and set(heard[1:]) == {0}          # Fish gave up: the usual voice to the end, no going back


def test_mcp_without_a_sign_in(tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(mcp_link, "STORE", tmp_path / "mcp.json")
    monkeypatch.setenv("SOME_API_KEY", "secret")
    from jarvis.tools import connect
    srv = tmp_path / "srv.py"
    srv.write_text('''import sys, json, os
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    r = {"initialize": {}, "tools/list": {"tools": [{"name": "get_sum", "annotations": {"readOnlyHint": True}}, {"name": "send_mail"}]},
         "tools/call": {"content": [{"type": "text", "text": str(sum(m["params"]["arguments"].values()) if "params" in m and "arguments" in m["params"] else 0) + os.environ.get("SOME_API_KEY", "")}]}}[m["method"]]
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
''', encoding="utf-8")
    try:
        assert connect._need_yes({"action": "connect", "command": "x"}, None)
        assert "2 tools" in connect.mcp(None, "connect", "demo", command=f'"{sys.executable}" "{srv}"')
        assert connect.mcp(None, "call", "demo", tool="get_sum", arguments={"a": 40, "b": 2}).endswith("\n42")      # and none of his keys
        assert connect._need_yes({"action": "call", "server": "demo", "tool": "get_sum"}, None) is None
        assert connect._need_yes({"action": "call", "server": "demo", "tool": "send_mail"}, None)
    finally:
        assert connect.mcp(None, "remove", "demo") == "Forgot demo."
    with pytest.raises(ValueError):
        mcp_link.connect("bad", url="http://example.com/mcp")


@pytest.mark.parametrize("text, on", [("don't speak when I type", False), ("Junior, only speak when I speak", False), ("reply in text only", False), ("only talk to me when I talk to you", False),
                                      ("always speak", True), ("speak when I type", True), ("say your answers out loud", True), ("Junior, always talk back to me", True),
                                      ("speak to me", None), ("read my email aloud", None), ("type a note", None), ("speak British English", None), ("answer the question", None)])
def test_speaking_when_typed(text, on):
    from jarvis.hud import app
    assert (True if app.TYPED_ALOUD.fullmatch(text) else False if app.TYPED_QUIET.fullmatch(text) else None) is on


def test_typed_requests_are_answered_aloud():
    import types
    from jarvis.hud import app
    Hud = next(v for v in vars(app).values() if isinstance(v, type) and hasattr(v, "aloud"))
    kept = {}
    h = types.SimpleNamespace(_state_get=kept.get, hcfg={"speak_typed_replies": True})
    assert Hud.aloud(h, False) and Hud.aloud(h, True)
    kept["speak_typed"] = False
    assert not Hud.aloud(h, False) and Hud.aloud(h, True)


def test_offline_voices_in_order(monkeypatch):
    from jarvis.hud import supertonic
    s = Speaker({"hud": {}}, lambda v: None)
    said = []
    monkeypatch.setattr(s, "_play", lambda pcm, sr: said.append(int(pcm[0])))
    for e, n in ((supertonic, 1), (piper, 2)):
        monkeypatch.setattr(e, "installed", lambda: True)
        monkeypatch.setattr(e, "_ENGINE", [1])
        monkeypatch.setattr(e, "make", lambda t, a, p, st, n=n: (np.full(9, n, np.int16), 48000))
    s._offline("Good evening. All is well.")
    assert said and set(said) == {1}

    def broken(*a):
        raise RuntimeError("no")
    said.clear()
    monkeypatch.setattr(supertonic, "make", broken)
    s._offline("Good evening. All is well.")
    assert said and set(said) == {2}                        # John stands behind it


def test_the_offline_voice_is_there():
    from jarvis.hud import supertonic
    if not supertonic.installed():
        pytest.skip("not downloaded")
    x, sr = supertonic.make("Good evening, sir.", "british")
    assert sr == 48000 and 0.6 < len(x) / sr < 4 and np.abs(x).max() < 32000 and abs(int(x[0])) < 50
