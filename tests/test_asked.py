"""Songs for somebody, accents, the guard, whether something was said to him, and how hard to think: with the owner's own sentences."""
import numpy as np
import pytest

from jarvis import accent, guard, instant, songs
from jarvis.core import effort
from jarvis.hud import forme, singer
from jarvis.hud.listen import COMMAND


@pytest.mark.parametrize("text", [
    "sing for me", "sing my little sister Eunice a merry christmas song, tell her she's loved. Make her feel special and festive", "You did not sing at all",
    "Rap for my brother, his name is Abiola, rap for him with a mix of Afrobeats.", "Sing about the heavens, Rema style", "write a birthday song for my mum and sing it"])
def test_a_request_to_sing_is_a_song(text):
    assert songs.wanted(text) and instant.find(text)[0] is instant._song


@pytest.mark.parametrize("text", ["sing Calm Down by Rema", "why did you not sing?", "who sings this song", "write a song and save it on my desktop", "play Last Last by Burna Boy"])
def test_other_things_about_songs_are_not(text):
    assert not songs.wanted(text)


def test_like_an_artist():
    assert songs.artist("sing like Burna") == "burna boy" and songs.artist("sing for my sister Simi") == ""
    for name in songs.LIKE:
        style, how, differs = songs.feel(name)
        assert style in singer.STYLES and how in ("auto", "sing", "rap")
        song = singer.Song("[Verse]\nI walk the road at night\nI hold you in the light\n[Hook]\nstay with me today\nnever go away", style, how, like=differs)
        assert 40 <= song.key <= 52 and song.s["bpm"] == differs.get("bpm", singer.STYLES[style]["bpm"])
        assert "vib" not in song.s                                  # how it is sung goes to the voice, not to the music
    assert singer.STYLES["afrobeats"]["bpm"] == 104                # nobody's style is changed for the next song


def test_what_he_says_after_a_song():
    song = {"title": "Star Eunice", "for": "Eunice", "artist": "rema"}
    said = songs.said_after(song, "Done out loud: sang in gospel style at 78 beats a minute.", "You did not sing at all")
    assert "hadn't sung" in said and "Eunice" in said and "my own voice" in said
    assert "couldn't be reached" in songs.said_after(song, "Done out loud: played only the music, because no voice could be reached for the words, in pop style", "sing")


@pytest.mark.parametrize("text, which", [
    ("speak british english", "british"), ("switch to american english", "american"), ("change your accent to Nigerian", "nigerian"), ("switch from American to British accent", "british"),
    ("speak in a US accent", "american"), ("what accent are you using", "which"), ("Can you switch to Nigerian", "nigerian"), ("talk to us", None), ("come to us", None), ("help us", None),
    ("what time is it in London", None), ("sing a nigerian song", None), ("tell me about british history", None), ("translate this to british english", None)])
def test_accents(text, which):
    assert accent.parse(text) == which


@pytest.mark.parametrize("text", [
    "Watch over my environment as I sleep. Be my cctv", "Alert me when someone else comes close to my laptop with very loud noise", "keep watch of my laptop, I want to sleep, sound me with loud noise if anyone comes",
    "guard my laptop", "Junior please look after my laptop while I'm away", "if anybody touches my laptop wake me up", "I'm going to bed, watch my room and sound an alarm if someone enters"])
def test_guard_is_understood(text):
    assert guard.wanted(text) and instant.find(text)[0] is instant._guard


@pytest.mark.parametrize("text", [
    "why did you not alert me when my brother came close to my laptop?", "watch this video with me", "watch the gold price while I sleep and alert me", "alert me when someone sends me an email", "stop guarding my laptop",
    "how do I guard my laptop against thieves", "take care of my laptop battery", "wake me up at 6", "did anyone come close to my laptop?"])
def test_other_things_are_not_guarding(text):
    hit = instant.find(text)
    assert not guard.wanted(text) and (hit is None or hit[0] is not instant._guard)


def _run(signs, start, seconds, **seen):
    out = []
    for i in range(int(seconds * 2)):
        got = signs.look(start + i / 2, **{k: v(i) if callable(v) else v for k, v in seen.items()})
        if got[0]:
            out.append(got[0])
    return out


def _picture(shift, dark=False):
    x = np.random.default_rng(1).normal(100, 40, (24, 32))
    x[:, shift % 20:shift % 20 + 14] += 90
    x = x * (0.08 if dark else 1)
    return x - x.mean()


def test_the_guard_rings_for_a_stranger_touch_and_charger():
    assert _run(guard.Signs(0), 20, 3, stranger=True)[0] == "ring"
    assert _run(guard.Signs(0), 20, 5, touched=lambda i: i == 2) == ["ring"]
    assert _run(guard.Signs(0), 20, 4, plugged=lambda i: i < 3) == ["ring"]
    assert _run(guard.Signs(0), 1, 10, stranger=True, touched=True) == []         # the owner is still walking away
    assert _run(guard.Signs(0), 20, 60, picture=lambda i: _picture(3), plugged=True) == []


@pytest.mark.parametrize("dark", [False, True])
def test_movement_is_warned_first_then_the_siren(dark):
    got = _run(guard.Signs(0), 20, 14, picture=lambda i: _picture(i * 7, dark))
    assert got[:2] == ["warn", "ring"]


def test_the_owner_never_rings_it():
    assert _run(guard.Signs(0), 20, 20, owner=True, touched=True, plugged=lambda i: i < 9, picture=lambda i: _picture(i * 7)) == []
    assert _run(guard.Signs(0), 20, 8, touched=lambda i: i > 1, owner=lambda i: i > 4) == []      # touched first, seen a second later


def test_a_lamp_is_not_a_person():
    room = np.random.default_rng(2).normal(100, 30, (240, 320, 3)).clip(0, 255)
    assert guard.moved(guard.small(room * .6), guard.small(room * .75)) < .3


c = lambda t: bool(COMMAND.match(t))  # noqa: E731


@pytest.mark.parametrize("text, how, since, others, want", [
    ("I'm gonna be a lot of me lot of them", "talk", 20, 999, None), ("open chrome", "talk", 100, 999, True), ("Mummy, I'm coming", "talk", 5, 999, False), ("what did you just call me?", "talk", 60, 999, True),
    ("yes, that one", "talk", 5, 999, True), ("My brother just came over and you did nothing", "talk", 30, 999, True), ("what are you eating", "talk", 50, 6, None), ("hello hello can you hear me", "talk", 90, 999, False),
    ("Junior stop", "talk", 200, 1, True), ("he said the food is finished", "mic", 1e6, 999, True)])
def test_said_to_him_or_not(text, how, since, others, want):
    assert forme.judge(text, how, since, others, c) is want


def test_told_whom_to_listen_to():
    assert forme.NOT_YOU.match("I'm not talking to you") and forme.NOT_YOU.match("that wasn't for you") and not forme.NOT_YOU.match("I want to talk to you")
    assert forme.NAME_ONLY.match("only answer when I say your name") and forme.NAME_FREE.match("you can answer without your name")
    assert forme.verdict("OTHER.") is False and forme.verdict("JUNIOR") is True and forme.verdict("") is None


def test_how_hard_to_think():
    for easy in ("open notepad", "what's the time", "send my brother a message", "remind me at 5", "what is the capital of France", "rename the file on my desktop to notes"):
        assert effort.level(easy) == "low", easy
    for hard in ("build me a website for my shop", "analyse the gold market now for me", "why is my laptop so slow, find the root cause", "fix the bug in my python script", "compare these three phones in detail for me"):
        assert effort.level(hard) == "medium", hard
    assert effort.fields("groq", "openai/gpt-oss-120b", "low") == {"reasoning_effort": "low"} and effort.fields("groq", "whisper", "low") == {}
    assert effort.fields("openrouter", "x:free", "medium") == {"reasoning": {"effort": "medium"}}
    assert effort.fields("local", "qwen", "low") == {}


class _Writer:
    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def complete(self, build, **k):
        from types import SimpleNamespace as N
        self.asked.append(k.get("prefer_not"))
        return N(model=f"m{len(self.asked)}"), N(choices=[N(message=N(content=self.replies.pop(0)))])


def test_a_bad_song_is_written_again_by_another_model():
    good = '{"title": "Up", "for": "", "artist": "", "style": "afrobeats", "delivery": "sing", "lyrics": "[Verse]\\nI wake before the light\\nI work into the night\\nmy mama prays for me\\nI know what I will be"}'
    w = _Writer(good.replace("I wake", "like Burna Boy I wake"), good)
    song = songs.write(w, "sing about big dreams like Burna Boy")
    assert song["artist"] == "burna boy" and "Burna" not in song["lyrics"] and w.asked[1] == {"m1"}
    assert songs.write(_Writer("no", "{}"), "sing for me") is None


def test_only_what_was_asked():
    from types import SimpleNamespace as N
    from jarvis.core import orchestrator as orch
    from jarvis.tools import fun
    assert not orch.needs_plan("Use your team of agents, all at the same time: one finds the 3 biggest files, one checks which programs use the most memory, and one finds today's dollar rate. Then give me one short summary.")
    assert orch.needs_plan("Create a folder on my desktop, then download the picture and put it in there, then send me the list")
    db = N(actions=lambda tid: [{"tool": "sing", "status": "ok"}])
    assert "Not done" in fun.play_music(N(extra={"taskdb": db, "task_id": 5}), query="We Wish You a Merry Christmas", sing_along=True)      # he sang: no video on top of it


def test_a_recorded_song(monkeypatch):
    import queue
    import time
    from types import SimpleNamespace as N
    from jarvis.hud import studio
    asked, said = [], []
    song = {"title": "Rise", "for": "Eunice", "artist": "burna boy", "style": "afrobeats", "delivery": "sing", "lyrics": "[Verse]\nEunice my dear\nI sing for you here\n[Hook]\nEunice my star\nshine where you are"}
    from jarvis.hud import acemusic
    monkeypatch.setattr(acemusic, "ready", lambda: False)
    monkeypatch.setattr(acemusic, "composes", lambda: False)
    monkeypatch.setattr(songs, "write", lambda *a, **k: song)
    monkeypatch.setattr(studio, "make", lambda sections, style, delivery, stopped, patience, manner: asked.append((sections, patience, manner)) or np.zeros((studio.SR, 2), np.int16))
    sp = N(say=said.append, _stop=N(is_set=lambda: False), play_song=lambda pcm, sr, style, bpm=0: said.append("song") or True)
    hud = N(jobs=queue.Queue(), recording=None, emit=lambda **e: None, speaker=sp, router=None, memory=N(add_message=lambda who, t: said.append(t)))
    songs.record(hud, "sing for my sister")
    job = hud.jobs.get(timeout=5)
    songs.perform(hud, job)
    assert asked[0][1] == studio.LONG and "Burna" not in asked[0][2] and "98 bpm" in asked[0][2]
    assert said[:2] == ["Eunice, this one is for you.", "song"] and "all of it" in said[2]
    time.sleep(.05)
    assert hud.recording is None


def test_the_slow_singer_is_only_asked_when_there_is_time(monkeypatch):
    from jarvis.hud import studio
    tried = []
    monkeypatch.setattr(studio, "_state", dict)
    monkeypatch.setattr(studio, "_ask", lambda page, *a: tried.append(page))
    monkeypatch.setattr(studio.net, "offline", lambda: False)
    studio.make([("verse", "la la")], "pop")
    assert studio.SLOW not in tried and studio.SECOND not in tried
    tried.clear()
    studio.make([("verse", "la la")], "pop", patience=studio.LONG)
    assert tried[0] == studio.SLOW


def test_added_text_starts_on_a_new_line(tmp_path):
    from types import SimpleNamespace as N
    from jarvis.tools import files
    p = tmp_path / "list.txt"
    p.write_bytes(b"rice\r\ngarri")
    files.write_file(N(), str(p), "yam", append=True)
    files.write_file(N(), str(p), "\r\nbeans\r\n", append=True)
    files.write_file(N(), str(p), "salt", append=True)
    assert p.read_bytes() == b"rice\r\ngarri\r\nyam\r\nbeans\r\nsalt"
    q = tmp_path / "wide.txt"
    q.write_bytes(b"\xff\xfe" + "one".encode("utf-16-le"))
    files.write_file(N(), str(q), "two", append=True)
    assert q.read_bytes().decode("utf-16") == "one\ntwo"
    new = tmp_path / "new.txt"
    files.write_file(N(), str(new), "first", append=True)
    assert new.read_bytes() == b"first"


def test_a_rest_follows_the_model_not_its_place(tmp_path, monkeypatch):
    import json
    import time
    from types import SimpleNamespace as N
    from jarvis import brains
    f = tmp_path / "rests.json"
    f.write_text(json.dumps({"main": {"model": "old-model", "until": time.time() + 9999, "reason": "daily free quota used up"}}))
    monkeypatch.setattr(brains, "REST_FILE", f)
    b = [N(name="main", model="", configured_model="new-model", cooldown_until=0.0, cooldown_reason=""),
         N(name="backup-3", model="", configured_model="old-model", cooldown_until=0.0, cooldown_reason="")]
    brains.BrainRouter._load_rests(N(brains=b))
    assert b[0].cooldown_until == 0 and b[1].cooldown_until > time.time()


def test_hurry():
    assert songs.in_a_hurry("sing me a short song") and songs.in_a_hurry("sing for me now now")
    assert not songs.in_a_hurry("sing a short song for my friend, no rush, record it properly")
    assert not songs.in_a_hurry("sing for my sister")


WHOLE = """[Intro - Guitar]
[Verse 1 - Close vocal]
one a
one b
one c
one d
[Pre-Chorus]
pre a
pre b
[Chorus - Full band]
hook a (yeah)
hook b
hook c
hook d
[Verse 2]
two a
two b
two c
two d
[Chorus]
hook a
hook b
hook c
hook d
[Outro]
bye"""


def test_a_whole_song_cut_down_for_his_own_voice():
    assert songs.short(WHOLE) == "[Verse]\none a\none b\none c\none d\n[Hook]\nhook a\nhook b\n[Verse]\ntwo a\ntwo b\ntwo c\ntwo d\n[Hook]\nhook a\nhook b"
    assert "phonk" in songs._prompt("phonk please", "", "x", "", True) and "[Bridge]" in songs._prompt("sing", "", "x", "", True) and "[Bridge]" not in songs._prompt("sing", "", "x", "")


def _studio(monkeypatch, answers):
    from jarvis.hud import acemusic, studio
    sent, rested = [], []

    class S:
        def __init__(self, name): pass
        def open(self): return self

        def call(self, tool, args=None):
            sent.append((tool, args))
            a = answers[tool].pop(0) if isinstance(answers[tool], list) else answers[tool]
            if isinstance(a, Exception):
                raise a
            return {"text": a["text"], "data": None} if "text" in a else {"text": "", "data": a}
    monkeypatch.setattr(acemusic.mcp_link, "Server", S)
    monkeypatch.setattr(acemusic.mcp_link, "signed_in", lambda n: True)
    monkeypatch.setattr(acemusic.net, "offline", lambda: False)
    monkeypatch.setattr(studio, "resting", lambda p="": 0)
    monkeypatch.setattr(studio, "_rest", lambda p, s, why: rested.append((p, s, why)))
    monkeypatch.setattr(acemusic.time, "sleep", lambda s: None)
    return acemusic, sent, rested


def test_ace_music_makes_the_song(monkeypatch):
    a, sent, rested = _studio(monkeypatch, {"create_song": {"songs": [{"id": "1"}, {"id": "2"}]}, "get_song": [
        {"songs": [{"id": "1", "status": "ready", "duration_sec": 90, "song_page": "p1"}, {"id": "2", "status": "rendering"}]},
        {"songs": [{"id": "1", "status": "ready", "duration_sec": 90, "song_page": "p1"}, {"id": "2", "status": "ready", "duration_sec": 140, "song_page": "p2"}]}]})
    got = a.make({"title": "Rise", "style": "drill", "delivery": "rap", "lyrics": "[Hook - Loud]\nI go rise"}, "drill", "calm confident flow")
    assert got == {"page": "p2", "seconds": 140.0} and not rested
    ask = sent[0][1]
    assert ask["lyrics"].startswith("[Chorus - Loud]") and "drill" in ask["style"] and "calm confident flow" in ask["style"] and len(ask["style"]) <= 1000


def test_ace_music_out_of_credits_rests_until_they_are_back(monkeypatch):
    import datetime
    at = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5)).isoformat().replace("+00:00", "Z")
    for refused in (RuntimeError("insufficient_credits"), {"text": "Not enough credits, so nothing was made and nothing was charged"}):
        a, _, rested = _studio(monkeypatch, {"create_song": refused, "get_account": {"credits_refill_at": at}})
        assert a.make({"lyrics": "[Verse]\nla", "style": "pop"}, "pop") is None
        assert rested[0][0] == "ace-music" and abs(rested[0][1] - 5 * 3600) < 120


def test_every_style_has_a_sound():
    from jarvis.hud import acemusic
    for s in ("pop", "hiphop", "trap", "drill", "phonk", "afrobeats", "amapiano", "afro-amapiano", "rnb", "gospel", "reggae", "ballad", "lullaby", "highlife"):
        c = acemusic.caption({"style": s, "delivery": "auto"}, "pop")
        assert len(c) < 1000 and "vocal" in c, s
    assert "no instruments" in acemusic.caption({"beatbox": True}, "hiphop")


def test_a_song_plays_on_its_page_until_it_ends_or_is_stopped(monkeypatch):
    from jarvis.hud import acemusic
    monkeypatch.setattr(acemusic.time, "sleep", lambda s: None)
    monkeypatch.setattr(acemusic, "loudness", lambda: lambda: 0.5)

    class B:
        def __init__(self, seen): self.seen, self.did = list(seen), []

        def js(self, s, timeout=5):
            if s in (acemusic._PRESS, acemusic._PAUSE):
                return self.did.append("press" if s == acemusic._PRESS else "pause")
            return self.seen.pop(0) if len(self.seen) > 1 else self.seen[0]
    b, mouth = B([{"t": 0.5, "on": True}, {"t": 1, "on": True}, {"t": 90, "on": False, "ended": True}]), []
    assert acemusic.play(b, 90, lambda: False, mouth.append) == "all" and b.did == ["press"] and mouth and set(mouth) == {0.5}
    for back in ({"t": 0, "on": False}, {"t": 0.4, "on": True}):                   # at the end the page goes back to the start
        assert acemusic.play(B([{"t": 0.5, "on": True}, {"t": 50, "on": True}, {"t": 88.9, "on": True}, back]), 90, lambda: False) == "all"
    b, n = B([{"t": 0.5, "on": True}]), []
    assert acemusic.play(b, 90, lambda: n.append(1) or len(n) > 4) == "stopped" and b.did[-1] == "pause"
    assert acemusic.play(B([{"t": 0, "on": False}]), 90, lambda: False) == "silent"
    assert acemusic.play(None, 90, lambda: False) == "silent" and acemusic.load("https://elsewhere.example/song/abc") is None


def test_the_song_is_performed_out_of_sight_and_the_player_goes_away(monkeypatch):
    monkeypatch.setattr(songs, "_keep", lambda job: None)
    import threading
    from types import SimpleNamespace as N
    from jarvis.hud import acemusic
    did = []
    monkeypatch.setattr(acemusic, "load", lambda p: did.append("load " + p) or N(close=lambda: did.append("close")))
    hud = N(emit=lambda **k: did.append(k["text"]), character=None, memory=N(add_message=lambda r, t: did.append(t)),
            speaker=N(_stop=threading.Event(), say=lambda t: did.append(t), play_page=lambda s, n, words, style, bpm: did.extend((words.strip(), style)) or "all"))
    songs.perform(hud, {"song": {"title": "Rise", "for": "Babatunde", "lyrics": "[Verse]\nI go rise", "style": "afrobeats"}, "style": "afrobeats", "text": "an afrobeats song mixed with gospel", "pcm": None, "page": {"page": "p", "seconds": 9}, "quit": threading.Event()})
    assert did[0] == "load p" and did[-1] == "close" and "I go rise" in did and "http" not in did[1] and "afrobeats+gospel" in did


def test_record_a_song_is_a_song():
    for t in ("Record a proper UK drill song about hustle and never giving up, for my friend Babatunde", "make me a phonk track", "Junior, make a gospel song for my mum", "produce an afrobeats banger for me", "create me a birthday song"):
        assert songs.wanted(t), t
    for t in ("make a song list of my favourites", "record the song that is playing", "make a playlist of ten songs", "create a song lyrics file on my desktop", "write me a song", "make a website for my song", "record a video of my screen"):
        assert not songs.wanted(t), t


def test_a_line_that_starts_like_a_title_is_still_sung():
    from jarvis.hud import singer
    got = singer._sections("Verse 1:\nBridge over the river\n(Chorus)\nHook me up tonight\n[Verse 2 - soft]\nVerse by verse we go")
    assert got == [("verse", "Bridge over the river"), ("hook", "Hook me up tonight"), ("verse", "Verse by verse we go")]


def test_everybody_is_named_in_the_order_asked():
    ask = "a song for the Obi Family, from Dad to Mom, to Chidi the first child, then Ada"
    names = ["Obi Family", "Dad", "Mom", "Chidi", "Ada"]
    assert songs.missing(names, ask, "Daddy sings\nDad you lead us\nMom you hold us\nChidi our first\nAda our joy\nObi rejoice") == []
    assert songs.missing(names, ask, "Obi rejoice\nDad you lead us\nChidi our first\nAda our joy") == ["Mom"]
    assert songs.missing(names, ask, "Obi\nDad\nMom\nAda\nChidi") == ["Ada"]
    assert songs.missing(["Someone Else"], "a song for Ada", "la la") == [] and songs.missing(None, "a song for Ada", "la") == []


def test_the_style_they_asked_for():
    assert songs.asked_style("a christmas afrobeat mixed with gospel song") == "afrobeats" and songs.asked_style("gospel with afrobeats drums") == "gospel"
    assert songs.asked_style("a UK drill song") == "drill" and songs.asked_style("afro amapiano banger") == "afro-amapiano" and songs.asked_style("sing for my sister") == ""


def test_dad_and_mom_are_sung_even_when_the_writer_forgets_them():
    ask = "for the Obi Family, from Dad to Mom, to Chidi, then Ada"
    assert songs.missing(["Obi Family", "Chidi", "Ada"], ask, "Obi rejoice Chidi and Ada") == ["Dad", "Mom"]
    assert songs.missing(["Chidi", "Ada"], ask, "Dad Mom Chidi and Ada") == ["Obi Family"]
    assert songs.missing(["Obi Family", "Chidi", "Ada"], ask, "Obi rejoice Daddy and Mummy Chidi and Ada") == []


def test_the_words_are_polished_but_nobody_is_lost():
    from types import SimpleNamespace as N
    old = "[Verse 1]\n" + "\n".join(f"line {i} for Ada (e go better)" for i in range(8)) + "\n[Chorus]\n" + "\n".join(f"hook {i} (e go better)" for i in range(4))
    assert songs.calm(old).count("(e go better)") == 2 and songs.calm("[Verse]\nla (oh)") == "[Verse]\nla (oh)"
    assert songs.calm("[Chorus \u2013 Full beat]  \nWe\u2019re blessed tonight! (12)  \n[Backing: \u201cWe\u2019re blessed!\u201d]  \nGod is good (8)") == "[Chorus - Full beat]\nWe're blessed tonight! (We're blessed!)\nGod is good"
    good = "Here it is:\n[Verse 1]\n" + "\n".join(["Ada, come and eat the rice"] * 12)
    song = {"lyrics": old, "names": ["Ada", "x"], "title": "T"}

    def by(reply):
        def complete(ask, **k):
            if isinstance(reply, Exception):
                raise reply
            return N(model="m"), N(choices=[N(message=N(content=reply))])
        return songs.polish(N(complete=complete), song, "a song for Ada")
    assert by(good)["lyrics"].startswith("[Verse 1]\nAda, come") and by(good)["title"] == "T"
    for bad in (good.replace("Ada", "You"), "I can't", RuntimeError("busy")):
        assert by(bad)["lyrics"] == songs.calm(old)


def test_the_unlimited_singer_composes_from_a_description(monkeypatch):
    """He only says what song and how; the studio writes the words. His own writing isn't needed then."""
    import queue
    from types import SimpleNamespace as N
    from jarvis.hud import acemusic
    ideas = []
    monkeypatch.setattr(acemusic, "composes", lambda: True)
    monkeypatch.setattr(acemusic, "compose", lambda idea, stopped: ideas.append(idea) or {"page": "https://acemusic.ai/song/x1", "seconds": 200.0, "title": "Joy", "lyrics": "[verse]\nTunde"})
    monkeypatch.setattr(acemusic, "make", lambda *a: 1 / 0)
    monkeypatch.setattr(songs, "write", lambda *a, **k: 1 / 0)
    reply = '{"idea": "A happy birthday song for Tunde.", "for": "Tunde", "style": "gospel"}'
    router = N(complete=lambda build, **k: (None, N(choices=[N(message=N(content=reply))])))
    hud = N(jobs=queue.Queue(), recording=None, emit=lambda **e: None, router=router)
    songs.record(hud, 'sing an afrobeats song mixed with gospel for "Tunde"')
    job = hud.jobs.get(timeout=5)
    assert job["page"]["seconds"] == 200 and job["song"]["for"] == "Tunde" and job["style"] == "afrobeats"      # the style he asked for wins
    assert ideas[0].startswith("A happy birthday song for Tunde.") and "afrobeats song mixed with gospel" in ideas[0] and len(ideas[0]) < 1000


def test_a_description_is_there_without_a_model_too():
    plan = songs.brief(None, "sing a uk drill song for my friend Babatunde")
    assert plan["style"] == "drill" and "Babatunde" in plan["idea"] and "drill" in plan["idea"]
    assert songs.brief(None, "beatbox for me")["style"] == "beatbox"


def test_composing_never_uses_a_model_that_costs_credits():
    from jarvis.hud import acemusic
    step = acemusic._STEP % '"a song"'
    assert step.index("ACE-?Step") < step.index("go.click()") and "'signin'" in step and "\\\\" not in step


def test_a_picture_of_me_needs_no_camera_app():
    for t in ("Open my camera and take a picture of me.", "take a selfie", "Junior, take my picture", "take a photo of us", "snap a quick pic of me now"):
        hit = instant.find(t)
        assert hit and hit[0] is instant._photo, t
    for t in ("take a picture of the screen", "open my camera", "take a picture of me and send it to Mary", "how do I take a picture"):
        hit = instant.find(t)
        assert not hit or hit[0] is not instant._photo, t


def test_a_photo_is_the_sharpest_moment_and_is_kept(monkeypatch, tmp_path):
    from pathlib import Path
    from types import SimpleNamespace as N
    from jarvis.tools import eyes
    blur, sharp = np.full((90, 160, 3), 90, np.uint8), np.full((90, 160, 3), 90, np.uint8)
    sharp[::2] = 200
    kept = []
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(eyes, "grab", lambda n, gap: [blur, blur, sharp, blur, blur])
    monkeypatch.setattr(eyes, "_jpg", lambda img, q: kept.append(img) or b"jpg")
    out = eyes.photo(N(extra={}))
    assert kept[0] is sharp and out.startswith("Took the photo") and len(list((tmp_path / "Pictures" / "Camera Roll").glob("Junior *.jpg"))) == 1


def test_windows_question_about_the_app_is_the_apps_own():
    from jarvis.env import computer
    assert computer._asks_for("Let Camera access your microphone?", "Camera") and computer._asks_for("Allow Voice Recorder to use your microphone?", "Voice Recorder")
    for q in ("Let Zoom access your camera?", "Camera", "Do you want to save changes?", ""):
        assert not computer._asks_for(q, "Camera")


def test_a_song_whose_page_loads_slowly_is_tried_once_more(monkeypatch):
    import queue
    import threading
    from types import SimpleNamespace as N
    from jarvis.hud import acemusic
    monkeypatch.setattr(acemusic, "load", lambda page: None)
    monkeypatch.setattr(songs, "_keep", lambda job: None)
    monkeypatch.setattr(threading, "Timer", lambda s, go: N(start=go))
    said, kept = [], []
    sp = N(say=said.append, _stop=N(is_set=lambda: False), play_page=lambda *a: "silent")
    hud = N(jobs=queue.Queue(), emit=lambda **e: None, speaker=sp, memory=N(add_message=lambda who, t: kept.append(t)))
    songs.perform(hud, {"song": {"title": "Joy", "lyrics": "la"}, "style": "pop", "text": "", "pcm": None, "page": {"page": "p", "seconds": 9}, "quit": threading.Event()})
    again = hud.jobs.get_nowait()
    assert again["second"] and not kept
    songs.perform(hud, again)
    assert hud.jobs.empty() and "didn't play" in kept[0]


def test_sing_it_again_is_the_same_song(monkeypatch, tmp_path):
    import queue
    from types import SimpleNamespace as N
    from jarvis import config
    monkeypatch.setattr(config, "DATA", tmp_path)
    assert songs.again("sing it again") is None                                 # nothing made yet
    for title, who, text, style in (("Christmas Joy", "the Bello Family", "a christmas song for the Bello Family", "afrobeats"), ("Hustle Up", "Tunde", "a uk drill song", "drill")):
        songs._keep({"page": {"page": f"https://acemusic.ai/song/{style}", "seconds": 200.0}, "song": {"title": title, "for": who, "lyrics": "la"}, "text": text, "style": style})
    for t, style in (("sing it again", "drill"), ("Junior, sing my family's Christmas song again please", "afrobeats"), ("replay the drill song", "drill"), ("play that song one more time", "drill"), ("sing the song for the Bello family once more", "afrobeats")):
        assert songs.again(t)["style"] == style, t
        assert instant.find(t)[0] is instant._song_again, t
    for t in ("sing a new christmas song", "play Essence by Wizkid again", "sing for my sister", "say it again"):
        assert songs.again(t) is None, t
    hud = N(jobs=queue.Queue())
    songs.sing_again(hud, songs.again("sing it again"))
    assert hud.jobs.get_nowait()["page"]["page"].endswith("/drill")


def test_data_used_is_the_real_count_per_day():
    from jarvis.tools.windows_skills import SKILLS
    assert SKILLS["data_used"] is SKILLS["data_days"] and "today" in SKILLS["data_used"][0]


def test_data_used_today_is_measured_every_time():
    asked = []

    def run(out):
        def go(tool, args):
            asked.append(args["options"]["days"])
            return out
        return go
    for t, days, out, want in (
            ("How much internet data have I used today?", 1, "Fri 25 Dec: 1536 MB\n--- per network\nMTN 4G: 1536 MB", "You've used 1.5 GB of internet data today on MTN 4G."),
            ("how much data did I use yesterday", 2, "Thu 24 Dec: 900 MB\nFri 25 Dec: 40 MB\n--- per network\nMTN 4G: 940 MB", "You used 900 MB yesterday, and 40 MB so far today."),
            ("check my data usage", 1, "Fri 25 Dec: 12 MB\n--- per network\nMTN 4G: 12 MB", "You've used 12 MB of internet data today on MTN 4G.")):
        fn, m = instant.find(t)
        assert fn is instant._data and fn(run(out), getattr(m, "m", m)) == want and asked[-1] == days, t
