"""The owner's own sentences of 25 December 2026, each of which went wrong that evening. Nothing is opened, closed or spoken here."""
import datetime
import time
import types

import pytest

from jarvis import everyday, instant, manners, reader
from jarvis.core import orchestrator as orch
from jarvis.hud import forme


def name_of(text):
    hit = instant.find(text)
    return hit and hit[0].__name__


class Clock:
    def __init__(self, *items):
        self.items = list(items)

    def pending(self):
        return self.items


def runner(clock=None, **answers):
    calls = []

    def run(name, args):
        calls.append((name, args))
        out = answers.get(name, "Done")
        return out(args) if callable(out) else out
    run.ctx = types.SimpleNamespace(extra={"scheduler": clock or Clock()}, cfg={"assistant": {"user_name": "Tunde"}})
    run.calls = calls
    return run


@pytest.fixture(autouse=True)
def clean():
    reader._state.clear()
    everyday._quit_ctx.clear()
    yield
    reader._state.clear()
    everyday._quit_ctx.clear()


@pytest.mark.parametrize("said,fn", [
    ("open my report.docs and read it out to me.", "_reader"),
    ("open my report.docs on the screen and read it out to me.", "_reader"),
    ("Close all browsers and hidden browser pane or any browser running in the background.", "_close_browsers"),
    ("pull up the person picture", "_guard_picture"),
    ("Not mine, i said the person that came near my laptop. let me see the person picture you took. Pull it up to the screen", "_guard_picture"),
    ("Do you still remeber to wake me up at 12:20am tho", "_wake_again"),
    ("first of all, my name is Nol Junior and why do you keep calling me Junior?", "_name"),
    ("I said, my name is not Junior.", "_name"),
    ("Close yourself junior.I no longer need you for the day.", "_self_exit"),
    ("Close my claude app", "_close"),
    ("I said, why is my laptop hot? As in HOT.", "go"),
    ("Listen to my voice back", "_listen"),
    ("Abeg, which files did I download last?", "_downloads"),
    ("Junior, hi.", "_hello"),
])
def test_these_need_no_model(said, fn):
    assert name_of(said) == fn


@pytest.mark.parametrize("said", [
    "close all browsers and open notepad", "close all browsers except chrome", "take a picture of the person in front of you", "show me a picture of a person on google and save it",
    "read my emails to me", "read the news", "open my report", "I am back", "next page", "what is the next page about in general", "my name is Junior Adeyemi's brother",
    "how do browsers work", "close the deal with my brother", "yes",
])
def test_and_these_stay_with_the_model(said):
    fn = name_of(said)
    assert fn in (None, "_close") and (fn is None or "deal" in said)


def test_the_name_rule_is_understood_in_every_wording():
    for s in ("Starting from now on, you only listen to me when I say Junior.", "But I told you to only answer me when I said Junior.", "Only respond to me when I say Junior first.",
              "listen to me only when I say Junior", "From now on don't answer unless I say your name"):
        assert forme.NAME_ONLY.match(s), s
    for s in ("only answer the first question", "you listen to me when I say so", "tell me when I said that"):
        assert not forme.NAME_ONLY.match(s), s


def test_junior_is_never_the_owners_name():
    assert manners.polite("Junior, please let me know how you'd like to proceed.", "sir", "Tunde").startswith("Sir, please")
    assert "Junior" not in manners.polite("I apologise, Nol Junior, for the mix-up.", "sir", "Tunde")
    assert manners.polite("Okay. Say Junior when you need me.", "sir", "Tunde").count("Junior") == 1


def test_wake_me_and_keep_watch_are_both_done(monkeypatch):
    said = "I am going to bed, once its 12:20 am, wake me up. Also keep watch of my laptop till then, if someone else that is not me comes near you, please shout, raise a very loud alarm."
    hit = instant.find(said)
    assert hit[0].__name__ == "_guard"
    run = runner(reminder="Set: #1 alarm", eyes="I'm on guard until 00:20.")
    run.text = said
    out = hit[0](run, hit[1])
    made = dict(run.calls)
    assert made["reminder"]["kind"] == "alarm" and made["reminder"]["when"].endswith("00:20")
    assert made["eyes"]["action"] == "guard" and 0 < made["eyes"]["seconds"] <= 24 * 3600
    assert "wake you" in out and "guard" in out


def test_a_forgotten_wake_up_is_set_at_once():
    run = runner(reminder="Set: #1 alarm")
    run.text = "Do you still remember to wake me up at 12:20am"
    assert "It is now" in everyday._wake_again(run, None) and run.calls[0][1]["kind"] == "alarm"
    due = everyday.wake_time("wake me up at 12:20am").timestamp()
    run = runner(Clock({"due": due, "kind": "alarm"}))
    run.text = "Do you still remember to wake me up at 12:20am"
    assert everyday._wake_again(run, None).startswith("Yes") and not run.calls


def test_closing_him_before_an_alarm_is_worth_one_question():
    ctx = types.SimpleNamespace(extra={"scheduler": Clock({"due": time.time() + 3600, "kind": "alarm"})})
    assert "can't ring" in everyday.before_quit(ctx)
    assert everyday.before_quit(ctx) is None                                   # said again: he goes
    assert everyday.before_quit(types.SimpleNamespace(extra={"scheduler": Clock({"due": time.time() + 90000, "kind": "alarm"})})) is None
    assert name_of("close anyway") != "_quit_now"
    everyday._quit_ctx["at"] = time.time()
    assert name_of("close anyway") == "_quit_now"


def test_the_right_report_is_found(tmp_path):
    files = [tmp_path / n for n in ("REPORT.md", "My Report.docx.pdf", "IT_Report (1).docx", "shopping.txt")]
    for p in files:
        p.write_text("x")
    assert [p.name for p in reader.find("my report.docs", files)] == ["My Report.docx.pdf"]
    assert [p.name for p in reader.find("the report", files)] == ["My Report.docx.pdf"]
    assert [p.name for p in reader.find("report.md", files)] == ["REPORT.md"]
    assert reader.find("my thesis", files) == []


def test_pages_are_read_and_turned(tmp_path, monkeypatch):
    p = tmp_path / "Story book.txt"
    p.write_text("\n\n".join(f"Paragraph {i}. " + "words " * 60 for i in range(12)), encoding="utf-8")
    monkeypatch.setattr(reader, "candidates", lambda: [p])
    run = runner(open_target=lambda a: f"Opened {a['target']}.")
    first = reader.do(run, "open", "my story book")
    assert first.startswith("Story book.txt is open. Part 1 of") and "Paragraph 0" in first
    assert reader.aloud() and not reader.aloud()
    assert reader.wanted("turn to the next page.") == ("next", "") and name_of("next page") == "_reader"
    second = reader.do(run, "next", "")
    assert second.startswith("Part 2 of") and "Paragraph 0" not in second
    assert reader.do(run, "back", "").startswith("Part 1 of") and reader.do(run, "back", "").startswith("This is the first")
    assert "last page" in reader.do(run, "page", "99")


def test_a_sentence_given_as_the_action_is_understood():
    from jarvis.tools.computer import understood
    assert understood("press Page Down in the Microsoft Edge window showing My Report.docx.pdf", {}) == ("key", {"keys": "pagedown", "window": "Microsoft Edge"})
    assert understood('click on the page number edit showing "2" in the PDF toolbar', {})[1]["on"] == "page number"
    assert understood('click the "Page view" button (collapsed) in the PDF toolbar', {}) == ("click", {"on": "Page view"})
    assert understood("press ctrl + a", {})[1]["keys"] == "ctrl+a"
    assert understood("screenshot", {}) == ("screenshot", {})


def test_a_name_without_its_real_ending_is_found(tmp_path):
    from jarvis.tools.files import meant
    real = tmp_path / "My Report.docx.pdf"
    real.write_text("x")
    assert meant(tmp_path / "My Report.doc") == real
    assert meant(tmp_path / "Other.doc") == tmp_path / "Other.doc"
    (tmp_path / "My Report.txt").write_text("x")
    assert meant(tmp_path / "My Report.doc").name == "My Report.doc"             # two could be meant: not guessed


def test_questions_are_not_checked_like_jobs():
    acts = [{"tool": "computer", "tier": "act", "status": "ok"}] * 4
    assert not orch.should_verify([], acts, "Department of food science at the university?wtf?")
    assert orch.should_verify([], acts, "rename my three photos and move them to Documents")
    u = orch.Until(None, 0.05)
    assert not u.is_set() and u.wait(1)


def test_the_last_job_is_not_mixed_into_a_new_order():
    from jarvis.agent import FOLLOWS_ON, Agent
    old = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "Done.\n[task done; actions: done: read_file(path=x)]"},
           {"role": "user", "content": "b"}, {"role": "assistant", "content": "Closed.\n[task done; actions: done: open_target(target=y)]"}]
    msgs, note = Agent._history(old, 3000)
    assert "read_file" not in str(msgs) and "open_target" in note and "over" in note
    assert not FOLLOWS_ON.search("find the biggest folder on drive D and tell me its size")
    assert FOLLOWS_ON.search("now add yam to it")


def test_wake_time():
    now = datetime.datetime.now()
    t = everyday.wake_time("once its 12:20 am, wake me up")
    assert (t.hour, t.minute) == (0, 20) and t > now
    assert everyday.wake_time("wake me up by 6 am").hour == 6 and everyday.wake_time("keep watch of my laptop") is None
