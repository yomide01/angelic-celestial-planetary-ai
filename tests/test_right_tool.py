"""The right tool the first time: every tool in sight, no home-made PowerShell for what has a tool, no "I'll do it" without doing it."""
import types

import pytest

from jarvis import agent as A
from jarvis import tools as T
from jarvis.core import orchestrator as orch
from jarvis.tools import shell

T.load_builtin_tools()


def _names(kit):
    return {s["function"]["name"] for s in kit}


def test_a_model_with_room_sees_every_everyday_tool_whatever_the_words():
    names = _names(T.wide(set()))
    assert {"reminder", "eyes", "sing", "play_music", "pc_settings", "power", "clipboard", "windows", "calculate", "install", "make_document", "blender", "video", "subagents", "run_powershell"} <= names
    assert "trade_execute" not in names and "trade_execute" in _names(T.wide({"trading"}))        # orders are never lying about
    assert len(names) == len(T.wide(set()))


def test_what_fits_comes_in_full_and_the_rest_in_short():
    size = lambda kit, n: len(next(s for s in kit if s["function"]["name"] == n)["function"]["description"])
    assert size(T.wide({"productivity"}), "reminder") > 2 * size(T.wide(set()), "reminder")


@pytest.mark.parametrize("command,tool", [
    ("schtasks /Create /SC ONCE /TN Wake /TR x /ST 00:20", "reminder"), ("Start-Sleep -Seconds 600; [console]::beep(800,900)", "reminder"), ("shutdown /s /t 60", "power"), ("Stop-Computer -Force", "power"),
    ("rundll32.exe powrprof.dll,SetSuspendState 0,1,0", "power"), ("(New-Object -ComObject SAPI.SpVoice).Speak('hi')", "voice"), ("Start-Process notepad", "open_app"), ("Stop-Process -Name chrome", "close_app"),
    ("Get-WmiObject -Namespace root/wmi -Class MSAcpi_ThermalZoneTemperature", "cooling"), ("[System.Windows.Forms.SendKeys]::SendWait('a')", "computer")])
def test_powershell_sends_him_to_the_tool(command, tool):
    assert tool in shell.covered(command, "do it for me")
    assert shell.covered(command, "run this PowerShell command for me") == ""                      # they asked for exactly that


@pytest.mark.parametrize("command", ["Get-ChildItem C:\\Users | Measure-Object", "Get-Process | Sort-Object CPU", "Start-Process code -ArgumentList 'x.py'", "Get-NetAdapter", "$x = Start-Process a -Wait; Get-Item b", "Start-Sleep 5; Get-Date"])
def test_real_powershell_still_runs(command):
    assert shell.covered(command, "") == ""


def test_the_camera_app_and_the_recorder_are_not_his_eyes_and_ears(monkeypatch):
    from jarvis.tools import apps
    ctx = types.SimpleNamespace(extra={}, cfg={})
    monkeypatch.setattr(apps, "match", lambda n: (None, []))
    monkeypatch.setattr(T, "request_of", lambda c: "Open my camera and take a picture of me")
    assert "`eyes`" in apps.open_app(ctx, "Camera")
    monkeypatch.setattr(T, "request_of", lambda c: "recognise my sister's voice")
    assert "`guest_voice`" in apps.open_app(ctx, "Voice Recorder")
    monkeypatch.setattr(T, "request_of", lambda c: "open the camera")
    assert "`eyes`" not in apps.open_app(ctx, "Camera")


@pytest.mark.parametrize("text", ["I'll send three workers, one to each site, right now.", "Sure, let me set that up for you.", "Okay sir, I will open it now.", "Opening the file now."])
def test_a_promise_is_seen(text):
    assert A.PROMISE.match(text) and not A.JUST_TALK.search(text)


@pytest.mark.parametrize("text", ["The biggest planet is Jupiter.", "I'll be here when you need me.", "I'll do better next time, sir.", "Let me know when you're ready.", "It's 5 o'clock.", "Done, Spotify is open."])
def test_talk_is_not_a_promise(text):
    assert not A.PROMISE.match(text) or A.JUST_TALK.search(text)


def test_noted_without_writing_it_down_is_made_up():
    said = "Understood, sir. I've noted that your exam is in June."
    assert orch.made_up("Note that my matric exam is in June", [], [], said)
    assert not orch.made_up("Note that my matric exam is in June", [], [{"tool": "remember", "status": "ok"}], said)
    assert not orch.made_up("Who wrote Things Fall Apart?", [], [], "Chinua Achebe, sir.")


@pytest.mark.parametrize("text,tool", [("Check on gold for me every hour", "reminder"), ("Shut down the system by 11pm", "power"), ("Note that my matric exam is in June", "remember"), ("remember my dog is called Max", "remember")])
def test_words_that_decide_the_tool(text, tool):
    assert f"`{tool}`" in A.first_tool(text)


@pytest.mark.parametrize("text", ["remember to call Tunde at 5", "Open Notepad", "How are you every one?", "shut down the laptop", "do you still remember me?"])
def test_and_words_that_do_not(text):
    assert A.first_tool(text) == ""


def test_the_quick_small_model_only_gets_what_is_clear():
    sure = lambda t: A.sure_of_tools(t, T.groups_for(t))
    assert sure("What is the capital of Kenya?") and sure("Set the volume to 30") and sure("hello") and sure("tell me a joke")
    assert not sure("Make this place cosy for reading") and not sure("Is my cousin allowed in here?")


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    from jarvis.core.scheduler import Scheduler
    from jarvis.tools import productivity
    s = Scheduler(tmp_path / "s.db")
    monkeypatch.setattr(productivity, "scheduler", lambda c: s)
    monkeypatch.setattr(T, "run_tool", lambda name, args, c: productivity.reminder(c, **args))
    return types.SimpleNamespace(extra={}, cfg={}, cancel=None, confirm=lambda *a, **k: True, policy=None), s


def test_that_one_is_the_one_just_set(ctx):
    from jarvis import instant
    c, s = ctx
    assert "go and sleep" in instant.answer("Remind me to go and sleep once its 1.20.", c)
    assert s.pending()[0]["text"].lower().rstrip(".") == "go and sleep"
    assert instant.answer("Change that 120 to 1:30 a.m.", c).startswith("Changed")
    import datetime
    assert len(s.pending()) == 1 and datetime.datetime.fromtimestamp(s.pending()[0]["due"]).strftime("%H:%M") == "01:30"
    assert instant.answer("Cancel that one", c).startswith("Cancelled the reminder") and not s.pending()
    assert instant.answer("Cancel that one", c) is None                 # nothing was just set: somebody has to think


def test_words_about_something_else_are_left_alone():
    from jarvis import instant
    assert instant.find("Buzz me when 20 minutes have passed")[0] is instant._timer and instant.find("ring me in 5 minutes")[0] is instant._timer
    assert instant.find("buzz me when the rice is done") is None and instant.find("call me when you finish") is None
    for text in ("change the title to Report", "change it to blue", "set it to 5 percent brightness", "delete that file", "move it to Documents"):
        hit = instant.find(text)
        assert hit is None or hit[0] not in (instant._undo_last, instant._move_last), text


def test_no_program_is_installed_for_a_question(monkeypatch):
    from jarvis.tools import coding
    want = {"manager": "winget", "action": "install", "package": "Disk Usage Analyzer"}
    def asked(text, args=want):
        monkeypatch.setattr(coding, "request_of", lambda c: text)
        return coding._nobody_asked(args, None)
    assert "scan_folder" in asked("Which of my folders is eating the most space in Downloads?")
    assert asked("Which of my folders is eating the most space?", {**want, "action": "search"}) is None
    for text in ("install VLC", "I need something to edit videos", "yes, go ahead", "Build me a website for my shop"):
        assert asked(text) is None, text


def test_back_to_the_online_brains_is_understood_at_once():
    from jarvis import mind
    for text in ("switch back to the online models brain.", "go back to automatic", "switch to the online brain", "use the online models", "go back to the fast ones"):
        assert (mind.parse(text) or ("",))[0] == "auto", text
    assert (mind.parse("switch to your local brain") or ("",))[0] == "local"
    for text in ("switch to the online banking tab", "go back to the best page", "use the online form"):
        assert (mind.parse(text) or ("",))[0] != "auto", text


def test_being_the_lock_screen_is_not_locking():
    assert "never call `power` lock" in A.first_tool("Take over my home screen and lock screen.")
    assert "never call" not in A.first_tool("lock the screen")
