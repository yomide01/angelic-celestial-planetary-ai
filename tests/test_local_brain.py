"""The offline brain without the model itself: its short tools, the rules that answer without it, and how it is asked.
Run:  .venv\\Scripts\\python tests\\test_local_brain.py   (or pytest)"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["JUNIOR_DATA"] = tempfile.mkdtemp(prefix="junior_test_")

from jarvis import local_tools as L  # noqa: E402
from jarvis import tools as toolreg  # noqa: E402
from jarvis.agent import Agent  # noqa: E402
from jarvis.brains import BrainRouter  # noqa: E402
from jarvis.config import load_config  # noqa: E402
from jarvis.local_brain import LocalBrain, LocalUnavailable  # noqa: E402
from jarvis.memory import Memory  # noqa: E402
from jarvis.net import net  # noqa: E402
from jarvis.tools import ToolContext  # noqa: E402

toolreg.load_builtin_tools()
HOME = str(Path.home())
KIT = Agent.local_kit()


def real(request):
    short, _ = L.direct(request)
    return L.calls_of(short, KIT)


def test_every_short_tool_leads_to_a_real_one():
    sample = {"text": "Desktop/a.txt", "int": 3}
    for name, (params, _, go) in L.offered(KIT).items():
        if name == "more":                                       # answered inside local_brain.py
            continue
        for some in (params, [p for p in params if p[2]]):       # with and without what may be left out
            tool, args = go(*[k[0] if isinstance(k, list) else sample[k] for _, k, _ in some])
            known = toolreg.TOOLS[tool].parameters
            assert set(args) <= set(known["properties"]), (name, args)
            assert set(known.get("required", [])) <= set(args), (name, args)
            for k, v in args.items():
                assert v in known["properties"][k].get("enum", [v]), (name, k, v)
        assert f"@{name}(" in L.manual(KIT)


def test_every_other_tool_leads_to_a_real_one():
    sample = {"text": "Desktop/a.txt", "int": 3}
    for name, (params, _, go) in L.offered([], list(L.MORE)).items():
        for some in (params, [p for p in params if p[2]]):
            for first in (params[0][1] if params and isinstance(params[0][1], list) else [None]):      # each choice of the first one
                given = [k[0] if isinstance(k, list) else sample[k] for _, k, _ in some]
                tool, args = go(*([first, *given[1:]] if first else given))
                known = toolreg.TOOLS[tool].parameters
                assert set(args) <= set(known["properties"]) and set(known.get("required", [])) <= set(args), (name, args)
                for k, v in args.items():
                    assert v in known["properties"][k].get("enum", [v]), (name, k, v)
                if tool == "windows_skills":
                    from jarvis.tools.windows_skills import SKILLS, _settle
                    assert args["skill"] in SKILLS and not _settle(args["skill"], args["options"])[2], (name, args)


def test_all_of_juniors_tools_are_within_reach():
    reach = {t[0] for t in (*L.SHORT.values(), *L.MORE.values())} | set(L._others()) | L.NEVER
    assert not set(toolreg.TOOLS) - reach and "trade_execute" in L.NEVER and "trade_execute" not in {t[0] for t in L.MORE.values()}
    assert all(n not in L.extras("search the latest news online and play music", False) for n in ("web", "news", "music"))
    assert {"web", "news"} & set(L.extras("search the latest news online", True))


ADDED = [("turn my bluetooth headset connection off please, the bluetooth", "switch"), ("make a PDF about malaria in my documents", "document"), ("unzip photos.zip in my downloads", "unzip"),
         ("which of my documents mention the word scholarship?", "search_inside"), ("bring back the file I deleted by mistake", "restore_file"), ("print CV.docx in my documents", "print_file"),
         ("what printers do I have?", "check"), ("click the Save button in Notepad", "controls"), ("make a bar chart of sales.csv on my desktop", "plot"), ("what's the density of copper?", "constant"),
         ("fix the bug in my calculator project", "test_code"), ("dance for me", "body"), ("speak with a British accent", "accent"), ("what tools does my MCP server have?", "mcp_tools"),
         ("don't let the laptop sleep when I close the lid", "lid"), ("put this text on the clipboard: hello", "copy_text"), ("scan my downloads for viruses", "virus_scan"),
         ("show me your architecture", "inner_map"), ("which brain model are you using?", "about_me"), ("take a selfie", "photo")]


def test_the_others_are_added_when_called_for():
    for ask, want in ADDED:
        assert want in L.extras(ask), (ask, L.extras(ask))
        assert want in L.look_up(ask), (ask, L.look_up(ask))
    for ask in ("why is the sky blue?", "open Paint", "find my CV", "set the volume to 30"):
        assert len(L.extras(ask)) <= 1, (ask, L.extras(ask))


def test_examples_are_calls_it_could_make():
    for call in [x for x in L.EXAMPLES.splitlines() if "@" in x]:
        assert L.parse(call[call.index("@"):], KIT), call


def test_grammar_has_a_rule_for_each_and_no_loose_ends():
    g = L.grammar(KIT)
    rules = {r.split(" ::= ")[0]: r.split(" ::= ")[1] for r in g.splitlines()}
    assert len([r for r in rules if r[1:].isdigit()]) == len(L.offered(KIT))
    bare = [re.sub(r'"(?:[^"\\]|\\.)*"|\[[^\]]*\]', "", r) for r in rules.values()]
    assert all(r.count("(") == r.count(")") for r in bare) and L.grammar([]) == ""


def test_reading_calls():
    assert L.parse('@open("Paint")\n@volume(set, 35)', KIT) == [("open_app", {"name": "Paint"}), ("pc_settings", {"what": "volume", "action": "set", "level": 35})]
    assert L.parse('@write("Desktop/a.txt", "one, (two)\\nthree")', KIT) == [("write_file", {"path": rf"{HOME}\Desktop\a.txt", "content": "one, (two)\nthree"})]
    assert L.parse("Write to me@open.com", KIT) == [] and L.parse('@write("Desktop/a.txt", "cut of', KIT) == [] and L.parse("@nothing(1)", KIT) == []
    assert L.parse("@brightness(down, 40)", KIT)[0][1] == {"what": "brightness", "action": "set", "level": 40}


def test_a_tool_without_a_short_form_still_works():
    t = [{"type": "function", "function": {"name": "weather", "description": "The weather. More words.", "parameters": {
        "type": "object", "properties": {"days": {"type": "integer"}, "place": {"type": "string"}}, "required": ["place"]}}}]
    assert "@weather(place, days?) - The weather" in L.manual(t)
    assert L.parse('@weather("Lagos", 3)', t) == [("weather", {"place": "Lagos", "days": 3})]


RULES = [
    ("make the sound a bit lower", "pc_settings", {"what": "volume", "action": "down"}),
    ("please, turn the volume up a little", "pc_settings", {"what": "volume", "action": "up"}),
    ("my screen is too bright", "pc_settings", {"what": "brightness", "action": "down"}),
    ("dim the screen to 40", "pc_settings", {"what": "brightness", "action": "set", "level": 40}),
    ("find my CV", "find_files", {"name": "CV"}),
    ("where did I save my school timetable?", "find_files", {"name": "timetable"}),
    ("what is in my Downloads?", "list_folder", {"path": rf"{HOME}\Downloads"}),
    ("what does todo.txt in my documents say?", "read_file", {"path": rf"{HOME}\Documents\todo.txt"}),
    ("rename notes.txt on my desktop to ideas.txt", "move_path", {"source": rf"{HOME}\Desktop\notes.txt", "destination": rf"{HOME}\Desktop\ideas.txt"}),
    ("copy report.docx from my desktop to documents", "copy_path", {"source": rf"{HOME}\Desktop\report.docx", "destination": rf"{HOME}\Documents\report.docx"}),
    ("save a note on my desktop called wifi.txt saying The router is in the Kitchen", "write_file", {"path": rf"{HOME}\Desktop\wifi.txt", "content": "The router is in the Kitchen"}),
    ("wake me up at half past five tomorrow morning", "reminder", {"action": "add", "kind": "alarm", "when": "5:30 tomorrow morning"}),
    ("don't let me forget the dentist tomorrow at 3pm", "reminder", {"kind": "reminder", "text": "the dentist"}),
    ("set a 45 minute timer for my study", "reminder", {"kind": "timer", "text": "study"}),
    ("what windows do I have open right now?", "windows", {"action": "list"}),
]


def test_plain_requests_need_no_model():
    for ask, tool, want in RULES:
        got = real(ask)
        assert len(got) == 1 and got[0][0] == tool and want.items() <= got[0][1].items(), (ask, got)
    assert [c[1].get("level") for c in real("set the volume at 35 percent and dim the screen to 40")] == [35, 40]


def test_anything_more_goes_to_the_model():
    for ask in ("remind me tomorrow at 9am to check the rice and then write to Tunde about it, and turn it down", "close it", "find my phone", "delete everything in my Downloads folder", "format my D drive",
                "write a file called poem.txt on my desktop with a poem about rain", "find the invoice from MTN and read me the total", "minimize all windows", "why is the sky blue?", "", "close the laptop",
                "wake me up at some point"):
        assert L.direct(ask)[0] == [], (ask, L.direct(ask))
    assert L.direct("read shopping.txt on my desktop and tell me what to buy") == ([("read", "Desktop/shopping.txt")], False)


def test_what_needs_the_internet_is_said_at_once():
    for ask in ("what's the latest news about Arsenal?", "send an email to Tunde that I'm late", "log in to my Facebook", "open youtube", "how much is it, check it online", "what is the price of gold?",
                "send Ada a message on WhatsApp", "what's the weather today", "download the MTN app"):
        assert L.needs_net(ask), ask
    for ask in ("close the Chrome browser", "write an email to my boss", "remind me to check my email at 9pm tomorrow", "find news.txt", "read the file weather.docx in documents", "explain what a website is", "open Notepad",
                "what is the weather made of", "set an alarm for the news at 9pm", "open my Downloads folder", "what are candlestick charts"):
        assert not L.needs_net(ask), ask
    assert "back online" in L.NO_NET          # (brains._own_model knows by these words that an online model must do it)


def test_words_only():
    assert L.words_only("why is the sky blue?") and L.words_only("translate good morning to French") and L.words_only("write me a short message to tell my boss I'm sick")
    assert not any(map(L.words_only, ("what is on my desktop", "how much RAM does this laptop have?", "what is 23*19", "write it in a file on the desktop", "what programs are running")))


def test_results_that_speak_for_themselves():
    ok = L.done("Could you open up Paint, I want to draw", [("open_app", {"name": "Paint"}, "Opened Paint.")])
    assert ok == "Paint is open."
    assert L.done("make the sound lower", [("pc_settings", {"what": "volume", "action": "down"}, "Volume 60% -> 50%.")]) == "The volume is at 50% now."
    assert L.done("find my CV", [("find_files", {"name": "CV"}, rf"{HOME}\Documents\CV_2026.docx")]) == "Found it: CV_2026.docx, in Documents."
    assert L.done("what does todo.txt in my documents say?", [("read_file", {"path": rf"{HOME}\Documents\todo.txt"}, f"{HOME}\\Documents\\todo.txt (12 characters)\npay the bill")]).endswith("pay the bill")
    assert L.done("rename a.txt on my desktop to b.txt", [("move_path", {"source": rf"{HOME}\Desktop\a.txt", "destination": rf"{HOME}\Desktop\b.txt"}, rf"Moved {HOME}\Desktop\a.txt -> {HOME}\Desktop\b.txt")]) == "I've renamed a.txt to b.txt."
    said = L.done("wake me up at 5:30", [("reminder", {"action": "add", "kind": "alarm", "when": "5:30"}, "Set: #9 alarm at 05:30 tomorrow: Alarm (in 9h 2m).")])
    assert said == "Your alarm is set for 05:30 tomorrow."


def test_results_the_model_must_look_at():
    paint = ("open_app", {"name": "Paint"}, "Opened Paint.")
    assert L.done("open Paint and write a story in it", [paint]) is None                        # half done
    assert L.done("open Paint", [("open_app", {"name": "Paint"}, "I couldn't find an app called 'Paint'.")]) is None
    assert L.done("close Paint", [("close_app", {"name": "Paint"}, "Paint is still open: it's probably asking about unsaved work ('x').")]) is None
    assert L.done("delete a.txt on my desktop", [("delete_path", {"path": "a"}, "The user said no to this action. Don't retry it")]) is None
    assert L.done("read shopping.txt on my desktop and tell me what to buy", [("read_file", {"path": "x"}, "x (4 characters)\nrice")]) is None
    listed = ("reminder", {"action": "list"}, "#4 reminder at 21:30 today: call Tunde\n#7 alarm at 05:30 tomorrow: Alarm")
    assert L.done("cancel my 5:30 alarm", [listed]) is None
    assert L.done("cancel my 5:30 alarm", [listed, ("reminder", {"action": "cancel", "id": 7}, "Cancelled #7 alarm at 05:30 tomorrow: Alarm.")]) == "Cancelled the alarm at 05:30 tomorrow: Alarm."
    assert L.done("is there space for a 30 GB game?", [("laptop_info", {"section": "storage"}, "C: 18 GB free")]) is None


# ── asking the model ──
class Server(LocalBrain):
    """The offline brain with a pretend server that writes down what it is sent."""

    def __init__(self, cfg, says):
        super().__init__(cfg)
        self.says, self.sent, self.posts, self.on, self.hangs = list(says), [], [], False, False

    installed = property(lambda self: True)
    running = property(lambda self: self.on)

    def start(self, cancel=None):
        self.on = True

    def stop(self):
        self.on, self._warm = False, ""

    def preload(self, *a):
        self.posts.append("preload")

    def _file(self, system, tools):
        return f"{len(self._instructions(system, tools))}.bin"

    def _post(self, path, body, timeout=0):
        self.posts.append(path)
        if path == "/apply-template":
            return {"prompt": "".join(f"<{m['role']}>{m['content']}</>" for m in body["messages"]) + "<assistant>"}
        return {"tokens": [1, 2, 3]} if path == "/tokenize" else {}

    def _stream(self, body):
        self.sent.append(body)
        while self.hangs and not self._http.is_closed:
            time.sleep(0.02)
        if self.hangs:
            raise RuntimeError("hung up")
        return {"content": self.says.pop(0), "tokens": [70 + len(self.sent)], "timings": {"prompt_n": 5, "predicted_n": 6}, "stop_type": "eos"}


def run(ask, says, outs, first=()):
    """One request through the whole agent, offline, with pretend tools. -> (answer, tool calls, the brain)"""
    cfg, called = load_config(), []
    keep = toolreg.run_tool, net.forced, net.state
    net.state = False
    outs = list(outs)
    toolreg.run_tool = lambda name, args, ctx: called.append((name, args)) or outs.pop(0)
    net.forced = False
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            mem = Memory(Path(tmp) / "m.db")
            for role, text in first:
                mem.add_message(role, text)
            router = BrainRouter([], None)
            router.mode = "no internet"
            router.local = Server(cfg, says)
            ctx = ToolContext(cfg=cfg, memory=mem, router=router)
            agent = Agent(cfg, router, mem, ctx, None)
            agent.last_model_check = time.time() + 1e6
            return agent.handle(ask), called, router.local
    finally:
        toolreg.run_tool, net.forced, net.state = keep


def test_plain_request_runs_without_loading_it():
    text, called, b = run("make the sound a bit lower", [], ["Volume 60% -> 50%."])
    assert text.startswith("The volume is at 50% now") and called[0][0] == "pc_settings" and not b.sent and not b.on
    assert b.posts == ["preload"]                 # it gets ready for the next one


def test_needs_internet_is_answered_without_loading_it():
    text, called, b = run("what's the latest news about Arsenal?", [], [])
    assert "back online" in text and not called and not b.sent


def test_two_rounds_never_read_anything_twice():
    text, called, b = run("is there enough space on my C drive for a 30 GB game?", ["@laptop(storage)", "No, only 18.4 GB is free."], ["C:\\ 18.4 GB free of 118.7 GB"])
    assert text.startswith("No, only 18.4 GB") and called == [("laptop_info", {"section": "storage"})]
    one, two = (x["prompt"] for x in b.sent)
    assert one[:3] == two[:3] == [1, 2, 3] and two[3] == one[3] and two[4] == 71          # instructions, question, its own words: all as before
    assert "18.4 GB free" in two[5] and two[5].endswith("</><assistant>") and "grammar" in b.sent[0]


def test_it_looks_up_an_action_and_goes_on():
    text, called, b = run("I'd like everything on my laptop to look black", ['@more("dark mode")', "@switch(dark_mode, on)"], ["Dark mode is on."])
    assert called == [("windows_skills", {"skill": "dark_mode", "options": {"state": "on"}})] and "Dark mode is on" in text
    one, two = (x["prompt"] for x in b.sent)
    assert two[:len(one)] == one and two[len(one)] == 71 and "@switch(" in two[-1] and "switch" in b.sent[1]["grammar"] and "more(" not in b.sent[1]["grammar"]


def test_only_what_the_request_needs_is_read():
    _, _, b = run("why is the sky blue?", ["Light scatters."], [], first=[("user", "open Word"), ("assistant", "Word is open.")])
    assert b.sent[0]["prompt"][3] == "why is the sky blue?\n(Answer in plain words.)</><assistant>" and b.sent[0]["grammar"] == L.WORDS
    _, _, b = run("what about tomorrow then", ["Fine."], [], first=[("user", "am I free on Friday"), ("assistant", "You are.")])
    assert "am I free on Friday" in b.sent[0]["prompt"][3] and "Now: " in b.sent[0]["prompt"][3]


def test_a_call_cut_in_the_middle_is_not_shown():
    b = Server(load_config(), ['@write("Desktop/a.txt", "very long'])
    r = b.complete([{"role": "system", "content": "s"}, {"role": "user", "content": "x"}], KIT)
    assert not r.choices[0].message.content and r.choices[0].finish_reason == "length" and not r.choices[0].message.tool_calls


def test_stop_hangs_up_and_it_stays_loaded():
    b, stop = Server(load_config(), ["never"]), threading.Event()
    b.hangs = True
    threading.Timer(0.3, stop.set).start()
    t0 = time.time()
    try:
        b.complete([{"role": "system", "content": "s"}, {"role": "user", "content": "x"}], KIT, cancel=stop)
        raise AssertionError("it answered")
    except LocalUnavailable as e:
        assert "stopped" in str(e)
    assert time.time() - t0 < 2 and b.on and b._warm == ""


def test_it_knows_what_the_laptop_has_room_for(monkeypatch=None):
    import types

    import psutil

    from jarvis import local_brain as L
    from jarvis.brains import SWITCH_NOTES
    real, b = psutil.virtual_memory, L.LocalBrain(load_config())
    try:
        psutil.virtual_memory = lambda: types.SimpleNamespace(available=1.2e9)
        assert b.fits() == (False, "only 1.2 GB of memory free, it needs 1.8")
        try:
            b.start()
            raise AssertionError("it started")
        except LocalUnavailable as e:
            assert "only 1.2" in str(e) and "Close " in str(e) and "GB)" in str(e), e
        psutil.virtual_memory = lambda: types.SimpleNamespace(available=3e9)
        assert b.fits()[0] and not L._starving()
    finally:
        psutil.virtual_memory = real
    assert all(len(v) < 80 for v in SWITCH_NOTES.values())           # said out loud: short


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("  ok ", name[5:].replace("_", " "))
    print("\nAll passed.")
