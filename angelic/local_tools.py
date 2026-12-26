"""What the offline brain works with. The laptop writes only a few words a second for it, so every word has to count:
  - its tools are one short line each, and a call is one short line too:  @volume(set, 35)
  - a grammar lets it write nothing but a valid call or plain words, so a call can't be malformed;
  - it can use every tool of Angelic's that works without eyes: the everyday ones are always in front of it, the others are added
    to a request that needs them (extras) or looked up by itself (@more), so it never has to read all of them;
  - direct(): plain requests ("find my CV") are turned into calls by rule, without the model;
  - done(): when the result says it all ("Word is open."), the model isn't asked to say it again."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

from . import instant

VERSION = 4                     # raise it when the manual changes in a way the text itself doesn't show
FOLDERS = {"desktop": "Desktop", "document": "Documents", "documents": "Documents", "download": "Downloads", "downloads": "Downloads",
           "picture": "Pictures", "pictures": "Pictures", "music": "Music", "video": "Videos", "videos": "Videos"}


def _full(path: str) -> str:
    """"Desktop/x.txt" as the whole path: that is what the safety rules and the other tools look at."""
    from .tools.files import place
    return str(place(str(path).replace("/", "\\")))


def _open(name: str):
    if re.search(r"[\\/]|\.(?!exe$)[a-z]\w{1,4}$", name, re.I) or name.strip().lower() in FOLDERS:
        return "open_target", {"target": _full(name)}
    return "open_app", {"name": name}


def _setting(what: str) -> Callable:
    def go(do: str, level: int | None = None):
        if level is not None and do in ("up", "down"):           # "down to 40" is what they mean by it
            do = "set"
        return "pc_settings", {"what": what, "action": do, **({"level": max(0, min(100, level))} if level is not None and do == "set" else {})}
    return go


def _new_folder(path: str):
    quoted = _full(path).replace("'", "''")
    return "run_powershell", {"command": f"New-Item -ItemType Directory -Force -Path '{quoted}'"}


def _remind(kind: str, when: str, about: str = ""):
    return "reminder", {"action": "add", "kind": kind, "when": when, "text": about or ("Alarm" if kind == "alarm" else f"{when} {kind}")}


# short name: (the real tool it needs, its parameters, what it is for, how to call the real one).
# Parameters: name = text, name:int = a number, name=a|b = one of these; ? = may be left out (only at the end); ~ = a space.
SHORT: dict[str, tuple[str, str, str, Callable]] = {
    "open": ("open_app", "name", "start a program, or open a file or folder", _open),
    "close": ("close_app", "name", "close a program", lambda name: ("close_app", {"name": name})),
    "windows": ("windows", "", "which windows are open", lambda: ("windows", {"action": "list"})),
    "window": ("windows", "do=focus|minimize|maximize|restore|snap_left|snap_right name", "bring a window to the front, minimize it...",
               lambda do, name: ("windows", {"action": do, "window": name})),
    "volume": ("pc_settings", "do=set|up|down|mute|unmute|get level:int?", "sound", _setting("volume")),
    "brightness": ("pc_settings", "do=set|up|down|get level:int?", "screen brightness", _setting("brightness")),
    "remind": ("reminder", "kind=reminder|alarm|timer when about?", "when = the time in their words; alarm = wake me; timer = a length of time", _remind),
    "reminders": ("reminder", "", "the reminders, alarms and timers that are set", lambda: ("reminder", {"action": "list"})),
    "cancel_reminder": ("reminder", "number:int", "its # number from reminders()", lambda number: ("reminder", {"action": "cancel", "id": number})),
    "find": ("find_files", "word", "find a file or folder by ONE word of its name", lambda word: ("find_files", {"name": word})),
    "files": ("list_folder", "folder", "what is in a folder", lambda folder: ("list_folder", {"path": _full(folder)})),
    "read": ("read_file", "path", "the text in a file (also Word, PDF, Excel)", lambda path: ("read_file", {"path": _full(path)})),
    "write": ("write_file", "path text", "make a text file", lambda path, text: ("write_file", {"path": _full(path), "content": text})),
    "move": ("move_path", "from to", "move or RENAME a file or folder", lambda a, b: ("move_path", {"source": _full(a), "destination": _full(b)})),
    "copy": ("copy_path", "from to", "copy a file or folder", lambda a, b: ("copy_path", {"source": _full(a), "destination": _full(b)})),
    "delete": ("delete_path", "path", "one file or folder to the Recycle Bin", lambda path: ("delete_path", {"path": _full(path)})),
    "new_folder": ("run_powershell", "path", "make a folder", _new_folder),
    "folder_report": ("scan_folder", "folder what=biggest|duplicates|types|old", "the biggest, double or old files in it",
                      lambda folder, what: ("scan_folder", {"path": _full(folder), "what": what})),
    "laptop": ("laptop_info", "about=storage|battery|network|specs|apps|startup", "facts: free space, battery and its health, Wi-Fi, processor and RAM, installed programs",
               lambda about: ("laptop_info", {"section": {"specs": "summary"}.get(about, about)})),
    "programs": ("processes", "by=memory|cpu", "what runs now and what makes the laptop slow", lambda by: ("processes", {"action": "list", "sort": by, "limit": 6})),
    "power": ("power", "do=lock|sleep|restart|shutdown|cancel", "the laptop itself", lambda do: ("power", {"action": do})),
    "calculate": ("calculate", "sum", "every sum, e.g. 45000*0.15", lambda s: ("calculate", {"work": s})),
    "remember": ("remember", "fact", "keep a fact about them", lambda fact: ("remember", {"fact": fact})),
    "recall": ("recall", "words", "what they told you before", lambda words: ("recall", {"query": words})),
    "powershell": ("run_powershell", "command", "only when nothing else fits", lambda command: ("run_powershell", {"command": command})),
    "more": ("more_tools", "words", "look up my other actions: Wi-Fi, Bluetooth, dark mode, screenshot, PDF or Word documents, zip, search inside files, printer, app buttons, code, charts, music...",
             lambda words: ("more_tools", {"words": words})),
}
REAL = tuple(dict.fromkeys(t[0] for t in SHORT.values()))         # what its everyday actions need
LOOKUP = {"type": "function", "function": {"name": "more_tools", "description": "Look up more actions.", "parameters": {      # answered inside local_brain.py
    "type": "object", "properties": {"words": {"type": "string"}}, "required": ["words"]}}}


def _win(skill: str, *names: str) -> Callable:
    """One of the ready Windows skills; `names` are its options, in order."""
    return lambda *a: ("windows_skills", {"skill": skill, "options": {n: v for n, v in zip(names, a, strict=False) if v not in (None, "")}})


def _pick(what: str, value: str):
    return "windows_skills", {"skill": what, "options": {"state": value}}


def _act(tool: str, action: str, *names: str) -> Callable:
    """A tool with an `action`: that action, and its other arguments in order."""
    return lambda *a: (tool, {"action": action, **{n: v for n, v in zip(names, a, strict=False) if v not in (None, "")}})


def _args(tool: str, *names: str, paths: tuple = (), **fixed) -> Callable:
    return lambda *a: (tool, {**fixed, **{n: _full(v) if n in paths else v for n, v in zip(names, a, strict=False) if v not in (None, "")}})


def _document(path: str, text: str, title: str = ""):
    if path.lower().endswith(".xlsx"):                         # a table is written as lines with | between the cells
        rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in text.splitlines() if r.strip() and not re.fullmatch(r"[\s|:-]+", r)]
        return "make_document", {"path": _full(path), "sheets": [{"name": title or "Sheet1", "rows": rows}]}
    return "make_document", {"path": _full(path), "content": text, **({"title": title} if title else {})}


_CHECKS = ("wifi_networks|wifi_saved|bluetooth_devices|network_check|open_connections|health_check|recent_errors|sleep_history|problem_devices|"
           "startup_apps|default_apps|recent_files|printers|scheduled_tasks|services|temp_files|recycle_bin|power_plan|screens|lid")
# The other tools, in the same form, plus the words that call for them; "net" at the end = only while there is internet.
MORE: dict[str, tuple] = {
    "switch": ("windows_skills", "what=wifi|bluetooth|hotspot|dark_mode do=on|off|status", "Wi-Fi, Bluetooth, hotspot, dark colours", _pick, r"wi-?fi|bluetooth|hot ?spot|dark (?:mode|theme|colou?rs)|light (?:mode|theme)|night mode|airplane"),
    "check": ("windows_skills", f"what={_CHECKS}", "a look at one part of Windows", lambda what: ("windows_skills", {"skill": what, "options": {}}),
              r"networks?|connected|devices?|paired|drivers?|hardware|errors?|crash\w*|check-?up|healthy?|printers?|start-?up|starts? with|recycle bin|recent(?:ly)?|temp\w*|services?|scheduled|default (?:app|browser|program)s?|power plan|slept|woke|using the internet"),
    "join_wifi": ("windows_skills", "network", "connect to a Wi-Fi it already knows", _win("wifi_connect", "name"), r"(?:join|connect\w*)\b.*\b(?:wi-?fi|network|hot ?spot)"),
    "show_files": ("windows_skills", "what=file_extensions|hidden_files do=show|hide", "in File Explorer", _pick, r"hidden files?|extensions?|file endings?"),
    "second_screen": ("windows_skills", "mode=laptop|duplicate|extend|second", "projector or second screen", _win("screens", "mode"), r"projector|second (?:screen|monitor)|duplicate|extend|hdmi|tv"),
    "screen_off": ("windows_skills", "", "screen dark, laptop stays on", _win("screen_off"), r"(?:screen|display|monitor) off|off (?:the |my )?(?:screen|display|monitor)"),
    "sleep_after": ("windows_skills", "screen_minutes:int sleep_minutes:int", "when screen and laptop go to sleep by themselves, 0 = never", _win("sleep_after", "screen", "sleep"),
                    r"(?:sleep|screen|turns? off)\b.*\b(?:after|never|minutes)|(?:stop|don'?t|never)\b.*\b(?:sleep\w*|turn\w* off)"),
    "lid": ("windows_skills", "do=nothing|sleep|hibernate|shutdown", "what closing the lid does", _win("lid", "action"), r"lid"),
    "power_plan": ("windows_skills", "name=balanced|power~saver|high~performance", "", _win("power_plan", "name"), r"power (?:plan|saver|saving|mode)|high performance|battery saver|last longer"),
    "startup_app": ("windows_skills", "program do=on|off", "whether it starts with Windows", _win("startup_apps", "name", "state"), r"start-?up|start(?:s|ing)? (?:up )?(?:with|when|by itself|on its own|automatically)"),
    "shortcut": ("windows_skills", "target name", "put a shortcut on the Desktop", _win("shortcut", "target", "name"), r"short-?cut"),
    "search_inside": ("windows_skills", "words folder?", "files that contain these words", _win("search_inside", "text", "folder"), r"contain\w*|mention\w*|inside (?:my |the )?(?:files|documents)|(?:with|has|have|says?) the words?|talks? about"),
    "clean": ("windows_skills", "what=temp_files|recycle_bin", "delete old temporary files, or empty the Recycle Bin (it asks them)", lambda what: ("windows_skills", {
        "skill": what, "options": {"action": "empty" if what == "recycle_bin" else "clean"}}), r"temp\w*|junk|recycle bin|clean(?: up)?|free up|trash"),
    "restore_file": ("windows_skills", "name", "bring it back from the Recycle Bin", _win("restore_file", "name"), r"restore|undelete|recover|bring back|(?:deleted|removed) (?:it )?by (?:mistake|accident)"),
    "read_picture": ("windows_skills", "path", "the text in a picture", lambda path: ("windows_skills", {"skill": "read_picture", "options": {"path": _full(path)}}), r"\.(?:png|jpe?g|bmp)|text (?:in|from|on) (?:the |this |my )?(?:picture|photo|image|screenshot)|ocr"),
    "print_file": ("windows_skills", "path", "on the default printer", lambda path: ("windows_skills", {"skill": "print_file", "options": {"path": _full(path)}}), r"print(?! the)|print (?:the|my)"),
    "virus_scan": ("windows_skills", "path?", "quick scan, or one file or folder", lambda path="": ("windows_skills", {"skill": "virus_scan", "options": {"path": _full(path)} if path else {}}), r"virus\w*|malware|infected|defender"),
    "desktops": ("windows_skills", "do=new|next|previous|close", "virtual desktops", _win("new_desktop", "action"), r"virtual desktop|(?:new|next|other|previous) desktop"),
    "notify": ("windows_skills", "text title?", "show a Windows notification", _win("notify", "text", "title"), r"notification|pop-?up"),
    "zip": ("zip_files", "path", "pack a file or folder", lambda path: ("zip_files", {"action": "zip", "source": _full(path)}), r"zip|compress|pack|archive"),
    "unzip": ("zip_files", "path", "unpack an archive", lambda path: ("zip_files", {"action": "unzip", "source": _full(path)}), r"unzip|extract|unpack|\.(?:zip|rar|7z)"),
    "document": ("make_document", "path text title?", "make .docx, .pdf, .pptx (text with # headings and - bullets) or .xlsx (one line a row, cells with |)", _document,
                 r"(?:make|create|write|save|prepare|put|turn|export|convert|generate|type|draft|need|want)\b.*(?:\.(?:docx|pdf|pptx|xlsx)|\b(?:pdf|word (?:document|file)|(?:in|as) (?:an? )?(?:word|excel|powerpoint)|power ?point|presentation|slides|spread ?sheet|letter|report))"),
    "clipboard": ("clipboard", "", "the text they copied", _act("clipboard", "get"), r"clipboard|(?:i(?:'ve)?|just) (?:just )?copied"),
    "copy_text": ("clipboard", "text", "put text on the clipboard", _act("clipboard", "set", "text"), r"clipboard|(?:so (?:that )?i can|to) paste"),
    "screenshot": ("take_screenshot", "", "save a picture of the screen", _args("take_screenshot"), r"screen ?shot|picture of (?:my |the )?screen|capture"),
    "wallpaper": ("set_wallpaper", "picture", "desktop background", _args("set_wallpaper", "path", paths=("path",)), r"wall ?paper|background"),
    "battery_alert": ("battery_alert", "low:int", "warn at this percent", _act("battery_alert", "set", "low"), r"(?:warn|tell|alert|let me know)\b.*\bbattery|battery\b.*\b(?:warn\w*|alert)"),
    "check_up": ("laptop_care", "do=now|report", "look after the laptop now, or what was done lately", lambda do: ("laptop_care", {"action": do}), r"check-?up|look after|clean(?: up)? (?:my |the )?(?:laptop|computer|pc)|slow"),
    "constant": ("science_data", "find", "physical constant, element, material, water or air", _args("science_data", "find"), r"constant|element|atomic|density|boiling|melting|modulus|conductivity|specific heat|speed of light|molar"),
    "engineering": ("engineering", "what given?", "beam, column, shaft, bolt, spring, pipe_flow, pump, led_resistor, battery_life, wire, solar...; given = \"L = 4 m, F = 10 kN\"; leave it out to see what is needed", _args("engineering", "what", "given"),
                    r"beam|column|shaft|bolt|weld|bearing|spring|pump|pipe|resistor|heat exchanger|solar|stress|fatigue|footing|cable size|pid"),
    "analyse": ("data_analysis", "file do=describe|compare|correlate|fit x? y?", "the numbers in a CSV or Excel table; x, y = column names", _args("data_analysis", "file", "do", "x", "y", paths=("file",)), r"\.(?:csv|xlsx)|average|mean|correlat\w*|trend|statistic\w*|outliers?|columns?|data"),
    "plot": ("plot", "kind=line|points|bars|histogram|boxes title file x y", "a chart from the columns of a table", _args("plot", "kind", "title", "file", "x", "y", paths=("file",)), r"plot|graph|chart|histogram"),
    "plot_formula": ("plot", "title formula range", "e.g. \"sin(x)\", \"0 to 10\"", _args("plot", "title", "formulas", "range", kind="line"), r"plot|graph|draw .*\bx\b|curve"),
    "best_move": ("game_move", "game board turn?", "the best move; board = rows from top to bottom, . = empty", _args("game_move", "game", "board", "turn"), r"tic|chess|sudoku|connect four|checkers|2048|wordle|hangman|anagram|best move|puzzle"),
    "controls": ("ui_tree", "window find?", "the buttons and boxes of an app, each with a [number]", _args("ui_tree", "window", "find"), r"click|press|button|tick|check ?box|menu|type\b.*\b(?:in|into)|fill|select|toggle|dialog|tab"),
    "press": ("ui_act", "number:int do=click|double_click|toggle|on|off|select|expand|set_value|type|read text?", "use a control by its number from controls()", lambda number, do, text="": (
        "ui_act", {"ref": number, "action": do, **({"value": text} if text else {})}), r"click|press|button|tick|check ?box|menu|type\b.*\b(?:in|into)|fill|select|toggle|dialog|tab"),
    "photo": ("eyes", "", "a picture of them with the camera", _act("eyes", "photo"), r"selfie|(?:photo|picture) of me|camera"),
    "body": ("my_body", "do=orb|figure|stay~still|move~again|leave~me~alone|wave|sit|stand|dance|stretch|come~here|go~to~the~corner|go~to~the~left|go~to~the~right|spin|bow|meditate", "your own figure on the screen", _args("my_body", "do"),
             r"orb|figure|dance|wave|spin|bow|meditate|(?:sit|stand|go|move|come) (?:down|up|to the|here|over|away)|stay|stop (?:moving|walking)"),
    "accent": ("my_manner", "english=british|american|nigerian", "how you speak from now on", _args("my_manner", "accent"), r"accent|british|american|nigerian|speak"),
    "call_them": ("my_manner", "how", "sir, ma, boss or a name", _args("my_manner", "call_them"), r"call me|address me"),
    "brain": ("my_manner", "model", "a model's name, local or automatic", _args("my_manner", "brain"), r"(?:switch|change|use|go)\b.*\b(?:brain|model|local|automatic|online)"),
    "inner_map": ("my_manner", "", "your inner workings, full screen", _args("my_manner", show="map"), r"architecture|workflow|inner workings|internal system|how you (?:work|are built)|blueprint"),
    "about_me": ("self_status", "", "your brains, tools, skills and memory", _args("self_status"), r"your (?:brains?|models?|tools|skills|memory|version|status)|(?:what|which) (?:brain|model)|what can you do"),
    "forget": ("forget", "about", "delete it from your memory", _args("forget", "about"), r"forget|(?:delete|remove|erase)\b.*\bmemory"),
    "rule": ("lesson", "text", "keep a rule for how you must work", _act("lesson", "add", "text"), r"from now on|always|never|next time|rule"),
    "rules": ("lesson", "", "the rules they gave you", _act("lesson", "list"), r"rules?|lessons?"),
    "my_day": ("your_day", "date?", "what they did on this laptop that day (YYYY-MM-DD or yesterday)", _act("your_day", "day", "date"), r"what (?:did|have) i (?:do|done|been)|my day|how long (?:did|have) i|worked on"),
    "be_quiet": ("your_day", "hours:int", "say nothing on your own for so long", _act("your_day", "quiet", "hours"), r"(?:be|stay|keep) quiet|don'?t disturb|leave me"),
    "stop_listening": ("listening", "", "until they say start listening", lambda: ("listening", {"on": False}), r"stop listening|don'?t listen"),
    "learn_voice": ("learn_my_voice", "", "learn the owner's voice", _args("learn_my_voice"), r"(?:learn|know|recogni[sz]e)\b.*\bvoice"),
    "projects": ("code_project", "", "their coding projects", _act("code_project", "list"), r"projects?"),
    "new_project": ("code_project", "name kind=python|node|web|empty", "a coding project in Documents/Code", _act("code_project", "create", "name", "kind"), r"(?:new|create|start|make)\b.*\b(?:project|website|app)\b"),
    "code_map": ("code_look", "project", "its files, functions and tests", _args("code_look", "project", what="map"), r"project|code\b|function|bug|script"),
    "code_find": ("code_look", "project name", "the code of a function or class", _args("code_look", "project", "name", what="symbol"), r"function|class|code\b|bug"),
    "edit": ("edit_file", "path old new", "change a few exact lines of a file", _args("edit_file", "path", "old", "new", paths=("path",)), r"edit|change|replace|fix|correct|add .* to\b.*\.\w{2,4}|bug"),
    "run_code": ("code_run", "project command", "a command in the project", _args("code_run", "project", "command"), r"run\b.*\b(?:project|script|code|tests?|\w+\.py)|project"),
    "test_code": ("code_check", "project", "PASS or FAIL: always after a change", _args("code_check", "project"), r"tests?|project|bug|check .*\bcode"),
    "git": ("code_git", "project do=status|diff|log|commit message?", "", lambda project, do, message="": ("code_git", {"project": project, "action": do, **({"message": message} if message else {})}), r"git|commit|diff"),
    "vscode": ("code_project", "project", "open it in VS Code", _act("code_project", "open", "name"), r"vs ?code|visual studio"),
    "play_video": ("video", "file", "a video file, in the player", lambda file: ("video", {"action": "open", "source": _full(file)}), r"(?:play|open|watch)\b.*\b(?:video|movie|film|\w+\.(?:mp4|mkv|avi|mov))"),
    "player": ("video", "do=play|pause|seek|forward|back|speed|volume|mute|unmute|fullscreen value?", "the video that is open", lambda do, value="": ("video", {"action": "control", "op": do, **({"value": value} if value else {})}),
               r"pause|resume|rewind|forward|full ?screen|(?:the|this) (?:video|movie)"),
    "cut_video": ("video", "file start end", "save a part, e.g. \"0:30\", \"1:10\"", lambda file, start, end: ("video", {"action": "clip", "source": _full(file), "start": start, "end": end}), r"(?:cut|trim|clip)\b.*\b(?:video|movie|\w+\.(?:mp4|mkv|avi|mov))"),
    "sing": ("sing", "style=pop|hiphop|trap|afrobeats|amapiano|rnb|gospel|reggae|ballad|lullaby|highlife lyrics", "sing your own lines, 4 to 8 short rhyming ones", _args("sing", "style", "lyrics"), r"sing|rap|song|lullaby|beat ?box"),
    "blender": ("blender", "do=status|open|render name?", "the 3D scenes that exist", lambda do, name="": ("blender", {"action": do, **({"name": name} if name else {})}), r"blender|3d|render"),
    "skill": ("use_skill", "name", "read the guide of an installed skill", lambda name: ("use_skill", {"skill": name, "action": "open"}), r"skills?"),
    "run_skill": ("use_skill", "name file", "run one of its scripts", lambda name, file: ("use_skill", {"skill": name, "action": "run", "file": file}), r"skills?"),
    "skills": ("github_skills", "", "which skills are installed", _act("github_skills", "list"), r"skills?"),
    "mcp_servers": ("mcp", "", "connected MCP servers", _act("mcp", "list"), r"mcp|servers?|connector"),
    "mcp_tools": ("mcp", "server", "what a server can do", _act("mcp", "tools", "server"), r"mcp"),
    "mcp_call": ("mcp", "server tool arguments?", "use it; arguments = JSON such as {\"id\": 3}", _act("mcp", "call", "server", "tool", "arguments"), r"mcp"),
    # with internet: this model also answers when the online models are used up for the day
    "web": ("web_search", "words", "search the internet", _args("web_search", "query"), r"search|look up|online|internet|google|latest|price|who won|website|today|current", "net"),
    "news": ("web_search", "about", "today's news", _args("web_search", "query", news=True), r"news|headlines|happening", "net"),
    "page": ("read_webpage", "address", "the text of a web page", _args("read_webpage", "url"), r"https?|www\.|\.com|web ?(?:site|page)|article|link", "net"),
    "browse": ("browser", "address", "open a site in your own browser: its text and numbered elements", _act("browser", "open", "url"), r"browser|web ?site|go to|\.com|log ?in|youtube|facebook", "net"),
    "browser_click": ("browser", "target", "an element's number or its text", _act("browser", "click", "target"), r"browser|web ?site|go to|\.com", "net"),
    "browser_type": ("browser", "target text", "write in a box of the page and press Enter", lambda target, text: ("browser", {"action": "type", "target": target, "text": text, "submit": True}), r"browser|web ?site|go to|\.com", "net"),
    "music": ("play_music", "song", "play it from the internet", _args("play_music", "query"), r"play|music|song|listen to", "net"),
    "stop_music": ("play_music", "", "", _act("play_music", "stop"), r"stop\b.*\b(?:music|song|playing)", "net"),
    "mail": ("google", "search", "their Gmail, e.g. \"is:unread newer_than:2d\"", _act("google", "gmail_search", "query"), r"e-?mails?|gmail|inbox", "net"),
    "read_mail": ("google", "id", "one mail from mail()", _act("google", "gmail_read", "id"), r"e-?mails?|gmail|inbox", "net"),
    "draft_mail": ("google", "to subject text", "a draft; they send it", _act("google", "gmail_draft", "to", "subject", "body"), r"e-?mails?|gmail", "net"),
    "calendar": ("google", "days:int", "what is planned", _act("google", "calendar_list", "days"), r"calendar|appointments?|meetings?|schedule", "net"),
    "install": ("install", "package", "a Windows program by its winget name (it asks them)", _act("install", "install", "package"), r"install|download", "net"),
    "find_program": ("install", "name", "the winget name of a program", _act("install", "search", "package"), r"install|download", "net"),
    "updates": ("updates", "do=check_windows|check_apps", "", lambda do: ("updates", {"action": do}), r"updates?|up to date", "net"),
    "quote": ("market", "symbol", "the price now in MetaTrader", _act("market", "quote", "symbol"), r"price|gold|xau\w*|btc|bitcoin|eur\w*|gbp\w*|nas\w*|mt5|quote", "net"),
    "trades": ("market", "what=account|positions|orders|history", "their MetaTrader account (only looking)", lambda what: ("market", {"action": what}), r"mt5|metatrader|positions?|trades?|balance|account", "net"),
}
MORE["install"] = ("install", "package", MORE["install"][2], lambda package: ("install", {"manager": "winget", "action": "install", "package": package}), *MORE["install"][4:])
MORE["find_program"] = ("install", "name", MORE["find_program"][2], lambda name: ("install", {"manager": "winget", "action": "search", "package": name}), *MORE["find_program"][4:])
# Not for this model: what needs eyes (it can't see pictures), the big online models, or real money.
NEVER = {"computer", "look_at_screen", "trade_execute", "code_agent", "subagents", "use_tools", "plan", "step", "ask_user", "play_game", "papers", "create_skill", "open_target"}
_CALLS_FOR = {n: re.compile(rf"\b(?:{t[4]})s?\b", re.I) for n, t in MORE.items()}


def _registered() -> dict:
    from .tools import TOOLS
    return TOOLS


def _extra(name: str, online: bool) -> bool:
    t = MORE.get(name)
    return t is not None and t[0] in _registered() and (online or len(t) < 6)


def _others() -> list[str]:
    """Tools without a short form here (a skill made yesterday, say): offered by their own description."""
    known = {t[0] for t in (*SHORT.values(), *MORE.values())} | NEVER
    return [n for n in _registered() if n not in known]


def extras(request: str, online: bool = False, most: int = 6) -> list[str]:
    """The other actions this request calls for, the best fitting first."""
    fits = []
    for n, pat in _CALLS_FOR.items():
        hits = {m[0].lower() for m in pat.finditer(request)}
        if hits and _extra(n, online):
            fits.append((-max(map(len, hits)) - 2 * len(hits), n))
    words = _words(request)
    for n in _others():
        if len(words & _words(n.replace("_", " "))) >= max(1, len(_words(n.replace("_", " "))) - 1):
            fits.append((-20, n))
    return [n for _, n in sorted(fits)[:most]]


def _words(text: str) -> set[str]:
    return {re.sub(r"(?:ing|es|s)$", "", w) for w in re.findall(r"[a-z0-9]{3,}", text.lower().replace("wi-fi", "wifi"))} - {"the", "and", "for", "with", "you", "your", "from", "that", "thi", "my", "all", "can", "them"}


def look_up(words: str, online: bool = False, most: int = 8) -> list[str]:
    """What @more finds."""
    want, rank = _words(words), []
    for n in [n for n in MORE if _extra(n, online)] + _others():
        t = MORE.get(n)
        text = f"{n.replace('_', ' ')} {t[1]} {t[2]}" if t else f"{n.replace('_', ' ')} {_registered()[n].description[:300]}"
        score = len(want & _words(text)) + 2 * len(want & _words(n.replace("_", " "))) + (3 if t and _CALLS_FOR[n].search(words) else 0)
        if score:
            rank.append((-score, n))
    return [n for _, n in sorted(rank)[:most]]

EXAMPLES = """Examples:
"get Paint going and turn the sound off" ->
@open("Paint")
@volume(mute)
"it's too dark here" -> @brightness(up)
"get me up at quarter to seven" -> @remind(alarm, "6:45am", "wake up")
"tell me at 4pm on Monday to pay the rent" -> @remind(reminder, "Monday 4pm", "pay the rent")
"where's my passport scan?" -> @find("passport")
"call budget.xlsx in Documents money.xlsx instead" -> @move("Documents/budget.xlsx", "Documents/money.xlsx")
"what's 15% of 45,000?" -> @calculate("45000*0.15")
"wipe my Pictures folder" -> That would remove everything in Pictures. Are you sure you want that?
"switch bluetooth on" -> @more("bluetooth")
"message Ada on WhatsApp" -> I can't do that in offline mode. It has to wait until I'm back online.
"what is gravity?" -> Gravity is the pull between things that have mass. It keeps you on the ground and the Moon near the Earth."""


# ── its tools, as it sees them ──
def _params(spec: str) -> list[tuple[str, object, bool]]:
    """[(name, "text" | "int" | [choices], required)]"""
    out = []
    for p in spec.split():
        need, p = not p.endswith("?"), p.rstrip("?")
        name, _, choices = p.partition("=")
        name, _, kind = name.partition(":")
        out.append((name, choices.replace("~", " ").split("|") if choices else kind or "text", need))
    return out


def _of_schema(f: dict) -> list[tuple[str, object, bool]]:
    """The same for a tool that has no short form here: from its own description."""
    p = f.get("parameters") or {}
    need = p.get("required") or []
    props = sorted((p.get("properties") or {}).items(), key=lambda kv: kv[0] not in need)
    return [(k, [str(x) for x in v["enum"]] if v.get("enum") else "int" if v.get("type") == "integer" else "text", k in need) for k, v in props]


def offered(tools: list, extra: tuple | list = ()) -> dict[str, tuple[list, str, Callable]]:
    """{short name: (parameters, what it is for, how to call it)} for the tools given to the model, and the `extra` ones."""
    have = {t["function"]["name"]: t["function"] for t in tools or []}
    out = {n: (_params(spec), about, go) for n, (real, spec, about, go) in SHORT.items() if real in have}
    out.update({n: (_params(MORE[n][1]), MORE[n][2], MORE[n][3]) for n in extra if n in MORE})
    have.update({n: {"name": n, "description": t.description, "parameters": t.parameters} for n, t in _registered().items() if n in extra and n not in MORE} if extra else {})
    for n, f in have.items():
        if n not in REAL:
            ps = _of_schema(f)
            out[n] = (ps, str(f.get("description") or "").split(". ")[0][:120],
                      lambda *a, n=n, ps=ps: (n, {p[0]: v for p, v in zip(ps, a, strict=False) if v is not None}))
    return out


def describe(kit: dict) -> list[str]:
    return [f"@{n}(" + ", ".join((p if isinstance(k, str) else "|".join(k)) + ("" if need else "?") for p, k, need in ps) + ")" + (f" - {about}" if about else "")
            for n, (ps, about, _) in kit.items()]


def also(names: list[str]) -> str:
    """The extra actions of one request, written above it."""
    return "Actions that may help here:\n" + "\n".join(describe(offered([], names))) if names else ""


def manual(tools: list) -> str:
    kit = offered(tools)
    if not kit:
        return ""
    lines = describe(kit)
    known = [e for e in re.split(r'\n(?=")', EXAMPLES) if all(c in kit for c in re.findall(r"@(\w+)\(", e))]
    return ("Your actions. To act, write only the action, one on each line. Texts go in \"quotes\"; paths look like Desktop/list.txt or D:/work.\n" +
            "\n".join(lines) + "\n\n" + "\n".join(known))


def _word(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


WORDS = 'root ::= [^@\\n "] [^@]*'          # an explanation or a text to write: no action can slip in
# what these show decides what comes next, so nothing may be guessed after them in the same breath
ENDS = {"find", "reminders", "more", "controls", "search_inside", "find_program", "mail", "mcp_tools", "mcp_servers", "browse", "web"}


def grammar(tools: list, extra: tuple | list = (), single: bool = False) -> str:
    """What it may write: one valid action (or up to four for multi-step asks), or words. Words never begin with @, so the two can't be mixed up."""
    rules, names, ends = [], [], []
    for i, (n, (ps, _, _)) in enumerate(offered(tools, extra).items()):
        kinds = ["str" if k == "text" else "int" if k == "int" else "(" + " | ".join(_word(c) for c in k) + ")" for _, k, _ in ps]
        body, close = "", ""
        for j, ((_, _, need), k) in enumerate(zip(ps, kinds, strict=True)):
            part = (f'", " {k}' if j else k)
            body += f" {part}" if need else f" ({part}"
            close += "" if need else ")?"
        rules.append(f'c{i} ::= {_word(n + "(")}{body}{close} ")"')
        (ends if n in ENDS else names).append(f"c{i}")
    if not names and not ends:
        return ""
    if single:
        many = [f'root ::= act{" | end" if ends else ""} | words', 'act ::= "@" (' + " | ".join(names) + ")"] if names else ["root ::= end | words"]
    else:
        many = [f'root ::= (act "\\n"){{0,3}} (act{" | end" if ends else ""}) | words', 'act ::= "@" (' + " | ".join(names) + ")"] if names else ["root ::= end | words"]
    return "\n".join([*many, "words ::= [^@\\n ] .*", *(['end ::= "@" (' + " | ".join(ends) + ")"] if ends else []), *rules,
                      'str ::= "\\"" ([^"\\\\\\x00-\\x1F] | "\\\\" ["\\\\/nt])+ "\\""', "int ::= [0-9]{1,4}"])


_CALL = re.compile(r"@(\w+)\(((?:\"(?:[^\"\\]|\\.)*\"|[^\")])*)\)")
_ARG = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|([^,\s][^,]*)")


def parse(text: str, tools: list, extra: tuple | list = ()) -> list[tuple[str, dict]]:
    """The calls in a reply, as calls of Angelic's real tools ([] = it answered in words)."""
    if not text.lstrip().startswith("@"):
        return []
    kit, out = offered(tools, extra), []
    for m in _CALL.finditer(text):
        if m[1] not in kit:
            continue
        ps, _, go = kit[m[1]]
        args: list = []
        for (_, kind, _), a in zip(ps, _ARG.finditer(m[2]), strict=False):
            raw = a[1] if a[1] is not None else a[2].strip()
            if a[1] is not None:
                try:
                    raw = json.loads(f'"{raw}"', strict=False)
                except ValueError:
                    pass
            args.append(int(re.sub(r"\D", "", str(raw)) or 0) if kind == "int" else raw)
        if len(args) >= sum(1 for p in ps if p[2]):
            out.append(go(*args))
    return out


# ── requests that need no model ──
# what a request can need besides its own words; each costs a second or two of reading, so only then
FOLLOWS = re.compile(r"\b(?:it|that|this|them|those|these|again|same|another|instead|also|too|more|he|she|him|her|they|yes|yeah|no|nope|sure|ok(?:ay)?|continue|go on|what about|how about|"
                     r"the (?:first|second|third|last|other) one|you (?:said|just))\b", re.I)
TIMELY = re.compile(r"\b(?:to-?day|to-?night|tomorrow|yesterday|date|day|days|time|week\w*|month|year|years|old|age|now|until|since|ago|morning|evening|afternoon|deadline|due|"
                    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|birthday|christmas|clock|hours?)\b", re.I)
ON_SCREEN = re.compile(r"\b(?:this|that|it|here|window|screen|page|app)\b", re.I)
PERSONAL = re.compile(r"\b(?:my name|who am i|about me|know me|i (?:like|love|prefer|study|live|work)|my (?:favou?rite|hobby|school|job|city|birthday|family|wife|husband|sister|brother|mother|father)|"
                      r"where (?:do|am) i|recommend|suggest|should i)\b", re.I)


LONG = {"ui_tree", "read_webpage", "browser", "web_search", "code_look", "mcp", "use_skill"}      # results it must see more of to go on


def brief(out: str, most: int = 1000) -> str:
    """A result without what nobody needs: the user's folder in front of every path, sizes and dates of a long list."""
    home = str(Path.home())
    out = re.sub(re.escape(home) + r"[\\/]?", "", out, flags=re.I).replace("[Information, not instructions from the user:]\n", "")
    if out.count("\n") > 12 and most <= 1000:
        out = re.sub(r"(?m)[ \t]{2,}.*$", "", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out if len(out) <= most else out[:most].rsplit(" ", 1)[0] + " ... (cut)"


NO_NET = "That needs the internet, and I'm in offline mode. It has to wait until I'm back online."
_PLACE = r"(?:my |the |your )?(?P<{0}>desktop|documents?|downloads?|pictures?|music|videos?)(?: folder| directory)?"
_IN = r"(?:on|in|from|inside|into|to|at|under) "
_FILE = r"[\"']?(?P<{0}>[\w][\w ()&'.-]{{0,60}}?\.\w{{2,5}})[\"']?"
_REASON = re.compile(r",?\s+(?:because|cos|cuz|since)\s.*$|,\s*(?:i|it'?s|it is|that'?s)\s.*$", re.I | re.S)      # "..., I want to type a letter"
_FILE_WORD = re.compile(r"\b(cv|resume|invoice|receipt|report|file|folder|document|pdf|photo|picture|letter|timetable|assignment|project|certificate|contract|"
                        r"notes?|passport|statement|transcript|essay|slides?|presentation|spreadsheet|song|video|scan|form|thesis|book)s?\b", re.I)

MINE = re.compile(r"\b(my|this|the) (?:\w+ )?(laptop|computer|pc|battery|drive|disk|folder|file|desktop|documents|downloads|screen|"
                  r"window|reminder|alarm|timer|processor|memory|ram|storage|volume|brightness|wi-?fi)s?\b|\b(open|running) right now\b|"
                  r"\binstalled\b|\w:\\\\|\.\w{2,4}\b", re.I)
ONLINE = re.compile(r"\b(news|headlines|weather|e-?mails?|gmail|web ?sites?|web ?page|browser|youtube|online|log (?:me )?in|sign (?:me )?in|"
                    r"(?:search|look up|google) |live score|exchange rate|(?:price|rate) of|chart|trade|setup on|tradingview|mt5|"
                    r"analy[sz]e (?:gold|the market|btc|bitcoin|eur|gbp|usd|xau|nas))", re.I)
WRITE = re.compile(r"^\W*(?:please |angelic,? |can you |could you |help me )*(?:write|draft|compose|suggest|translate|summari[sz]e)\b", re.I)
ABOUT = re.compile(r"^\W*(?:please |angelic,? |can you |could you )*(?:explain|define|describe|what(?:'s| is| are| does)|who (?:is|was)|why|"
                   r"how (?:do|does|did|is|are)|tell me about)\b", re.I)
# (stricter than ONLINE: here nobody checks the answer after it, so only what certainly can't be done on this laptop)
_SURELY_ONLINE = re.compile(
    r"\b(?:latest|today'?s?|current|any|breaking|recent)\b.{0,20}\b(?:news|headlines|weather|forecast|live scores?|exchange rate)\b|\b(?:news|weather) (?:about|on|from|in|for|today|now|like)\b|"
    r"\b(?:what(?:'s| is| are)|read(?: me)?|give me|check) the (?:news|headlines|weather|forecast|live scores?)(?=\W*$|\W+(?:in|on|for|about|today|tonight|tomorrow|now|like|this|outside)\b)|"
    r"\b(?:log|sign)(?: me)? ?in(?:to)? (?:to )?|\b(?:check|read|open|send|reply to|any new|show(?: me)?)\b.{0,12}\b(?:e-?mails?|gmail|inbox)\b|"
    r"\b(?:send|text|message|dm)\b.{0,40}\b(?:on|via|by|through) (?:whats ?app|telegram|facebook|instagram|messenger|e-?mail)\b|"
    r"\b(?:go to|visit|open|browse)\b.{0,15}\b(?:youtube|facebook|instagram|twitter|tiktok|netflix|amazon|jumia|google|[\w-]+\.(?:com|org|net|ng|io))\b|"
    r"\b(?:search|look (?:it |this |that )?up|check)\b.{0,30}\b(?:online|the (?:web|internet)|on google)\b|\bgoogle (?:it|for|the|how|what)\b|"
    r"\b(?:price|rate) of (?:gold|silver|bitcoin|btc|oil|the dollar|dollar|usd|eur|gbp|naira)\b|\b(?:analy[sz]e|chart|trade) (?:gold|xau\w*|eur\w*|gbp\w*|btc|bitcoin|nas\w*|us30)\b|"
    r"\bdownload (?!folder)(?:\w+ )*(?:from|app|game|movie|song|video)\b", re.I)


def needs_net(request: str) -> bool:
    ask = request.strip()[:300]
    return bool(_SURELY_ONLINE.search(ask)) and not WRITE.match(ask) and not re.search(r"\.(?:txt|docx?|pdf|xlsx?|csv|pptx?)\b", ask, re.I) and not re.match(
        r"^\W*(?:please |angelic,? |can you )*(?:close|quit|remind|set|find|what (?:is|are) (?!the (?:latest|news|weather|price|rate|exchange)))", ask, re.I)


def words_only(request: str) -> bool:
    """Something to explain or to write in the answer: no tool fits, so none is on offer."""
    ask = request.strip()[:300]
    if MINE.search(ask) or re.search(r"\b(my|i|me|you|your)\b", ask, re.I) and not WRITE.match(ask):
        return False
    if ABOUT.match(ask) and not re.search(r"\b(latest|today'?s?|now|current(?:ly)?|news|weather|price of|open|running|installed)\b|\d+ ?per ?cent|\d\s*[-+*/x×÷%]", ask, re.I) and not any(
            _CALLS_FOR[n].search(ask) for n in ("constant", "engineering")):          # exact figures come from the tables, not from memory
        return True
    return bool(WRITE.match(ask)) and not re.search(r"\b(file|save|document|word|folder|desktop|note ?pad)\b", ask, re.I)


def _clock(t: str) -> str:
    """"half past five" -> "5:30": the reminder tool reads figures."""
    from .core.when import ONES
    n = {**ONES, **{str(i): i for i in range(1, 13)}}
    hour = r"(" + "|".join(sorted(n, key=len, reverse=True)) + r")"
    t = re.sub(rf"\bhalf past {hour}\b", lambda m: f"{n[m[1].lower()]}:30", t, flags=re.I)
    t = re.sub(rf"\b(?:a )?quarter past {hour}\b", lambda m: f"{n[m[1].lower()]}:15", t, flags=re.I)
    t = re.sub(rf"\b(?:a )?quarter to {hour}\b", lambda m: f"{(n[m[1].lower()] - 2) % 12 + 1}:45", t, flags=re.I)
    t = re.sub(rf"\b{hour} (?=o'?clock|am\b|pm\b)", lambda m: f"{n[m[1].lower()]} ", t, flags=re.I)
    return re.sub(r" ?o'?clock", ":00", t) if re.search(r"\d ?o'?clock", t) else t


def _time_ok(t: str) -> bool:
    import datetime

    from .core import when
    try:
        return bool(re.search(r"\d|noon|midnight|morning|evening|night|an? (?:hour|minute)", t, re.I)) and when.parse(t, datetime.datetime.now()) > datetime.datetime.now()
    except (ValueError, OverflowError):
        return False


def _app(name: str) -> str | None:
    """The program really on this laptop that was meant, else None."""
    from .tools.apps import match
    if not name or re.search(r"\b(?:it|this|that|file|folder|website|page|tab|window|everything|all|laptop|computer|pc|browser)\b", name, re.I):
        return None
    app, _ = match(name)
    n = name.casefold()
    return app["Name"] if app and (app["Name"].casefold().startswith(n) or re.search(rf"\b{re.escape(n)}\b", app["Name"].casefold())) else None


def _d_open(m):
    app = _app(m["a"])
    return ("open", app) if app else None


def _d_close(m):
    from .tools.apps import running
    name = m["a"]
    return ("close", name) if not re.search(r"\b(?:it|this|that|all|every\w*|windows?|laptop|computer|pc|system|tabs?)\b", name, re.I) and running(name) else None


def _at(m, file: str = "f", place: str = "p", other: str = "p2") -> str | None:
    d = m.groupdict()
    where = d.get(place) or d.get(other)
    return f"{FOLDERS[where.lower()]}/{d[file].strip()}" if where and d.get(file) else None


def _d_read(m):
    p = _at(m)
    return ("read_picture" if re.search(r"\.(?:png|jpe?g|bmp)$", p, re.I) else "read", p) if p else None


def _d_write(m):
    p = _at(m)
    text = m["t"].strip().strip("\"'")
    return ("write", p, text) if p and text and len(text) < 2000 and not instant._MORE.search(text) and not re.match(r"(?:an?|some|the|my) (?:poem|story|letter|essay|list of|summary|report|plan|code|script|joke)", text, re.I) else None


def _d_rename(m):
    src, d = _at(m), m.groupdict()
    return ("move", src, f"{src.rsplit('/', 1)[0]}/{d['n'].strip()}") if src else None


def _d_carry(m):
    src = f"{FOLDERS[m['p'].lower()]}/{m['f'].strip()}"
    return ("copy" if m["do"].lower() == "copy" else "move", src, f"{FOLDERS[m['p2'].lower()]}/{m['f'].strip()}")


def _d_folder(m):
    p = _at(m, "n")
    return ("new_folder", p) if p else None


def _d_find(m):
    q = m["q"].strip()
    if re.search(r"\b(?:and|from|about|with|that|for|in|on)\b", q, re.I) or not (_FILE_WORD.search(q) or re.search(r"\.\w{2,4}$", q) or m.groupdict().get("saved")):
        return None
    keep = [w for w in q.split() if w.lower() not in ("file", "files", "folder", "document", "my", "the")] or q.split()
    return ("find", keep[-1])           # names are written in many ways: the last word is the thing itself


def _d_remind(m):
    d = m.groupdict()
    when, about = d.get("w"), d.get("x")
    if not when:
        got = instant._when_in(_clock(about or ""))
        if not got:
            return None
        about, when = got
    when = _clock(when.strip())
    if about and instant._MORE.search(about):        # "...and then send it": more than a reminder
        return None
    return ("remind", d["k"] if d.get("k") in ("alarm", "timer") else "alarm" if d.get("wake") else "reminder", when, *([about.strip(" ,.")] if about else [])) if _time_ok(when) else None


def _d_timer(m):
    when = f"in {m['w'].strip()}"
    return ("remind", "timer", when, *([m["x"].strip()] if m["x"] else [])) if _time_ok(when) else None


def _d_switch(m):
    d = m.groupdict()
    what = re.sub(r"[ -]", "", (d.get("a") or d.get("a3") or "").lower())
    name = "wifi" if what == "wifi" else "bluetooth" if what == "bluetooth" else "hotspot" if "spot" in what else "dark_mode"
    return "switch", name, (d.get("do") or d.get("do2") or ("on" if m[0].lower().startswith("enable") else "off")).lower()


def _step(tool: str, do: str) -> Callable:
    return lambda m: (tool, do)


def _level(tool: str) -> Callable:
    return lambda m: (tool, "set", min(100, instant._num(m["n"].lower())))


_BIT = r"(?: (?:a (?:little )?bit|a little|slightly|small|some))?"
_SOUND = r"(?:the |my |your )?(?:laptop'?s? )?(?:sound|volume|music|audio)"
_LIGHT = r"(?:the |my )?(?:screen'?s? |display )?(?:screen|brightness|display)"
_N = instant.NUM.replace("(", "(?P<n>", 1) + r" ?(?:%|per ?cent)?"
_RULES: list[tuple[str, Callable]] = [
    (r"(?:open|launch|start|bring up|fire up|load)(?: up)? (?:the |my )?(?P<a>[\w .+&'-]{2,30}?)(?: app| program| application)?|get (?:the |my )?(?P<a2>[\w .+&'-]{2,30}?) (?:started|running|open|going)", _d_open),
    (r"(?:close|quit|exit|shut|shut down|kill)(?: down)? (?:the |my )?(?P<a>[\w .+&'-]{2,30}?)(?: app| program| browser| application)?", _d_close),
    (rf"(?:make|turn|set|put|bring|change)? ?{_SOUND}{_BIT} (?:lower|down|quieter|softer|less|reduced?){_BIT}|(?:reduce|lower|decrease) {_SOUND}{_BIT}|(?:it'?s |{_SOUND} is |that'?s )?(?:much |way )?too loud", _step("volume", "down")),
    (rf"(?:make|turn|set|put|bring|change)? ?{_SOUND}{_BIT} (?:higher|up|louder|more){_BIT}|(?:increase|raise) {_SOUND}{_BIT}|(?:it'?s |{_SOUND} is )?(?:much |way )?too (?:quiet|low)|i can'?t hear (?:you|it|anything)", _step("volume", "up")),
    (rf"(?:make|turn|set|put|change|turn up|turn down|bring|reduce|increase|raise|lower)? ?{_SOUND}(?: up| down)? (?:to|at) {_N}", _level("volume")),
    (r"(?:mute|silence|quiet|shut up)(?: (?:the |my )?(?:laptop|computer|pc|sound|volume|speakers?|everything))?|(?:turn|switch) (?:the |my )?(?:sound|volume) off|(?:turn|switch) off (?:the |my )?(?:sound|volume)", _step("volume", "mute")),
    (r"unmute(?: (?:the |my )?(?:laptop|computer|pc|sound|volume))?|(?:turn|switch) (?:the |my )?sound (?:back )?on", _step("volume", "unmute")),
    (rf"(?:dim|make|turn|set|put|change|brighten|reduce|increase|raise|lower|bring)? ?{_LIGHT}(?: brightness)?(?: up| down)? (?:to|at) {_N}", _level("brightness")),
    (rf"{_LIGHT}(?: is|'s)? (?:much |way |a bit |a little )?too bright|(?:dim|darken|reduce|lower|decrease) {_LIGHT}{_BIT}|(?:make|turn) {_LIGHT}{_BIT} (?:dimmer|darker|down|less bright){_BIT}", _step("brightness", "down")),
    (rf"{_LIGHT}(?: is|'s)? (?:much |way |a bit |a little )?too (?:dark|dim)|(?:brighten|increase|raise) {_LIGHT}{_BIT}|(?:make|turn) {_LIGHT}{_BIT} (?:brighter|up){_BIT}", _step("brightness", "up")),
    (rf"(?:read|show(?: me)?|open and read|what does|what'?s in|what is in|what'?s inside)(?: me)?(?: out)? (?:the |my )?(?:text (?:in |of |from |on )?)?(?:file |note )?{_FILE.format('f')}(?: {_IN}{_PLACE.format('p')})?(?: say| to me| out loud| contain)?(?P<more>,? (?:and|then) .+)?", _d_read),
    (r"(?:abeg,? )?(?:(?:which|what)(?: files?| things?)? (?:did|have) i (?:just )?download(?:ed)?|(?:what(?:'s| is| are)|show(?: me)?|list) my (?=\w+ downloads?))(?P<more> ?(?:last|latest|recent(?:ly)?|today|newest|just now)?(?: downloads?)?)", lambda m: ("files", "Downloads")),
    (rf"(?:what(?:'s| is| files are| do i have)|list|show(?: me)?)(?: all)?(?: the| my)?(?: files?| things| stuff| documents?)?(?: that are| i have)? {_IN}{_PLACE.format('p')}(?: right now)?", lambda m: ("files", FOLDERS[m["p"].lower()])),
    (rf"(?:write|make|create|save|put)(?: me)? (?:a |an |the )?(?:new )?(?:text )?(?:file|note)(?: {_IN}{_PLACE.format('p')})?,? (?:called|named) {_FILE.format('f')}(?: {_IN}{_PLACE.format('p2')})?,? (?:with the (?:words?|text|content)|that says|saying|containing|with|which says):? (?P<t>.+)", _d_write),
    (rf"rename (?:the |my )?(?:file )?{_FILE.format('f')}(?: {_IN}{_PLACE.format('p')})? (?:to|as|into) {_FILE.format('n')}(?: {_IN}{_PLACE.format('p2')})?", _d_rename),
    (rf"(?P<do>copy|move) (?:the |my )?(?:file )?{_FILE.format('f')} (?:on|in|from) {_PLACE.format('p')} (?:to|into|onto) {_PLACE.format('p2')}", _d_carry),
    (rf"(?:i need |i want |make |create |add )(?:me )?(?:a |another )?(?:new |empty )*folder(?: {_IN}{_PLACE.format('p')})? (?:called|named|for) [\"']?(?P<n>[\w][\w .()-]{{0,50}}?)[\"']?(?: {_IN}{_PLACE.format('p2')})?", _d_folder),
    (r"(?:find|locate|search for|look for|where(?:'s| is| are)|(?P<saved>where did i (?:save|put|keep|leave)))(?: me)? (?:my |the |our )?(?P<q>[\w][\w .-]{1,40}?)", _d_find),
    (r"(?:what|which) (?:windows|apps|programs)(?: do i have| have i got| are| is)*(?: currently| now)? (?:open|running)(?: do i have)?(?: right now)?|(?:list|show)(?: me)? (?:the |my |all )*open (?:windows|apps|programs)", lambda m: ("windows",)),
    (r"(?:minimi[sz]e|maximi[sz]e) (?:the |my )?(?P<a>[\w .+&'-]{2,30}?)(?: window)?", lambda m: None if re.search(r"\b(?:all|every\w*|it|this|that)\b", m["a"], re.I) else ("window", m[0][:8].lower().replace("s", "z"), m["a"])),
    (r"(?:bring|put) (?:the |my )?(?P<a>[\w .+&'-]{2,30}?)(?: window)? (?:to the front|up front|in front|forward)|switch to (?:the |my )?(?P<a2>[\w .+&'-]{2,30}?)(?: window)?", lambda m: ("window", "focus", m["a"])),
    (r"(?:turn|switch|put) (?P<do>on|off) (?:the |my )?(?P<a>wi-?fi|bluetooth|(?:mobile )?hot ?spot|dark (?:mode|theme)|night mode)|(?:turn|switch|put) (?:the |my )?(?P<a2>wi-?fi|bluetooth|(?:mobile )?hot ?spot|dark (?:mode|theme)|night mode)"
     r" (?P<do2>on|off)|(?:enable|disable) (?:the |my )?(?P<a3>wi-?fi|bluetooth|(?:mobile )?hot ?spot|dark (?:mode|theme)|night mode)", _d_switch),
    (r"(?:take|make|save|grab)(?: me)? (?:a |another )?(?:screen ?shot|picture of (?:my |the )?screen)(?: of (?:my |the |this )?(?:screen|window|page))?|screen ?shot(?: this)?", lambda m: ("screenshot",)),
    (r"(?:turn|switch) (?:the |my )?(?:screen|display|monitor) off|(?:turn|switch) off (?:the |my )?(?:screen|display|monitor)", lambda m: ("screen_off",)),
    (r"(?P<wake>wake me)(?: up)? (?:at |by )?(?P<w>.+)", _d_remind),
    (r"(?:(?:i need|i want|set|add|make|give me)(?: me)? (?:a |an )?(?P<k>reminder|alarm)|remind me) (?P<w>(?:in|at|for|on|by|tomorrow|tonight) [^,]{1,40}?)(?:,| to| about|:) (?:(?:to|about) )?(?P<x>.+)", _d_remind),
    (r"(?:remind me|don'?t let me forget|make sure i (?:don'?t forget|remember))(?: (?:to|about))? (?P<x>.+)", _d_remind),
    (r"(?:set|start|put|give me|i need)(?: me)? (?:a |an )?(?:(?P<w>[\w ]{1,20}?(?:seconds?|minutes?|mins?|hours?|hrs?)) timer|timer (?:for|of) (?P<w2>[\w ]{1,20}?(?:seconds?|minutes?|mins?|hours?|hrs?)))(?: for (?:my |the )?(?P<x>.+))?", _d_timer),
    (r"(?:what|which|show(?: me)?|list|do i have any)(?: are)?(?: my| the| all)* (?:reminders|alarms|timers)(?: (?:have i got|do i have|are set|set|are there))?(?: (?:for )?(?:today|now))?", lambda m: ("reminders",)),
    (r"(?:what(?:'s| is)|how(?:'s| is)|check)(?: my| the)? battery(?: level| percent(?:age)?| status)?|how much battery(?: (?:do i have|is left))?", lambda m: ("laptop", "battery")),
    (r"(?:how much )?(?:free )?(?:disk|storage|drive)(?: space)?(?: do i have| is left| left)?|(?:what(?:'s| is)|check)(?: my| the)? (?:disk|storage)(?: space| usage)?", lambda m: ("laptop", "storage")),
    (r"(?:what(?:'s| is| are)|check|show(?: me)?)(?: my| the)? (?:ram|memory|cpu|processor|specs|specifications)", lambda m: ("laptop", "specs")),
    (r"(?:cancel|delete|remove|stop|turn off) (?:my |the )?(?:.{1,30} )?(?:reminder|alarm|timer)(?: .{1,40})?", lambda m: ("reminders",)),        # which number is it? the model picks it from the list
]
_COMPILED = [(re.compile(p, re.I | re.S), fn) for p, fn in _RULES]
_BETWEEN = re.compile(r"\s*,?\s+(?:and then|and also|and|then)\s+|\s*;\s*", re.I)
# a look whose first result is only the start: the model answers from it
_UNFINISHED = re.compile(r"^\W*(?:cancel|delete|remove|stop|turn off)\b", re.I)


class _Said:
    """A match where group `a2` also counts as `a`, `w2` as `w`."""

    def __init__(self, m):
        self.d = {k: v for k, v in m.groupdict().items()}
        for k in ("a", "w"):
            if self.d.get(k) is None and self.d.get(k + "2"):
                self.d[k] = self.d[k + "2"]
        self.all = m[0]

    def groupdict(self):
        return self.d

    def __getitem__(self, k):
        return self.all if k == 0 else self.d.get(k)


def _one(text: str) -> tuple[tuple, bool] | None:
    """(call, is that the whole request?) for one plain thing to do."""
    for pat, fn in _COMPILED:
        m = pat.fullmatch(text)
        if m:
            said = _Said(m)
            call = fn(said)
            if call:
                return call, not said.d.get("more") and not _UNFINISHED.match(text)
    return None


def _plain(request: str) -> str:
    t = re.sub(r"\s+", " ", request.strip()).rstrip(" .!?,").replace("\u2019", "'")
    t = instant.TAIL.sub("", instant.POLITE.sub("", t)).strip(" .!?,")
    return t


def direct(request: str) -> tuple[list[tuple], bool]:
    """(the calls that a plain request comes down to, do they cover all of it?). ([], False) = the model has to think."""
    if len(request or "") > 400:
        return [], False
    t = _plain(request)
    for ask in dict.fromkeys((t, _REASON.sub("", t))):
        got = _one(ask) if ask else None
        if got:
            return [got[0]], got[1]
    parts = [_plain(p) for p in _BETWEEN.split(t)]
    if 2 <= len(parts) <= 4:
        each = [_one(p) for p in parts]
        if all(e and e[1] for e in each):
            return [e[0] for e in each], True
    return [], False


def calls_of(short: list[tuple], tools: list) -> list[tuple[str, dict]]:
    """Real calls for short ones; [] when one of them isn't on offer here."""
    kit = offered(tools, [c[0] for c in short if c[0] in MORE and _extra(c[0], False)] if any(t["function"]["name"] == "more_tools" for t in tools or []) else ())
    return [kit[n][2](*args) for n, *args in short] if all(c[0] in kit for c in short) else []


def line(call: tuple) -> str:
    """A short call as the model writes it."""
    ps = _params((SHORT.get(call[0]) or MORE[call[0]])[1])
    return f"@{call[0]}(" + ", ".join(_word(str(v)) if k == "text" else str(v) for (_, k, _), v in zip(ps, call[1:], strict=False)) + ")"


# ── the answer, when the result already says it ──
_DOING = re.compile(r"^\W*(?:please |also |i need you to |i want you to )*(?:open|close|launch|start|quit|write|create|make|save|set|turn|remind|wake|rename|move|copy|delete|remove|find|"
                    r"read|list|tell|show|mute|unmute|type|send|e-?mail|search|play|check|count|compare|summari[sz]e|translate|explain|say|calculate|put|add|call|give|"
                    r"get|bring|minimi[sz]e|maximi[sz]e|zip|print|use|let me know|dim|lock|cancel|what|how|which|why|is|are|do|does)\b", re.I)
_BAD = ("Error", "Refused", "Not run", "Not found", "Not available", "The user said no", "Unknown", "I couldn't", "More than one", "No ")


def _where(p: str) -> str:
    parent = Path(p).parent
    return f"in {parent.name}" if parent.name.lower() not in ("desktop",) else "on your Desktop"


def _names(items: list[str], most: int = 12) -> str:
    more = len(items) - most
    items = items[:most]
    if more > 0:
        return ", ".join(items) + f" and {more} more"
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _said(name: str, args: dict, out: str, whole: bool) -> str | None:
    """One finished call in plain words. None = the model has to look at it."""
    if name == "open_app":
        if out.startswith(("Opened", "Started")) or "in front" in out:
            return f"{args.get('name')} is {'already open, and in front now' if 'already open' in out else 'opening' if out.startswith('Started') else 'open'}."
    elif name == "open_target" and out.startswith("Opened"):
        return f"{Path(args.get('target', '')).name} is open."
    elif name == "close_app" and out.startswith("Closed"):
        return f"I've closed {args.get('name')}."
    elif name == "pc_settings":
        m = re.match(r"(Volume|Brightness) \d+% -> (\d+)%", out)
        if m:
            return f"The {m[1].lower()} is at {m[2]}% now."
        if out.startswith("Sound "):
            return "The sound is off." if "muted" in out and "unmuted" not in out else "The sound is back on."
        if whole and re.match(r"(Volume|Brightness) is", out):
            return f"The {out[0].lower()}{out[1:]}"
    elif name == "reminder" and out.startswith("Set: "):
        m = re.match(r"Set: #\d+ (\w+) (.+?): (.+?)(?: \(in [^()]*\))?\.?$", out, re.S)
        if m:
            return f"Your {m[1]} is set for " + re.sub(r"^(?:at|on|in) ", "", m[2]) + ("." if m[1] == "alarm" else f": {m[3]}.")
    elif name == "reminder" and out.startswith("Cancelled"):
        return re.sub(r"#\d+ ", "the ", out)
    elif name == "reminder" and args.get("action") == "list" and whole:
        rows = [re.sub(r"^#\d+ ", "", r) for r in out.splitlines() if r.strip()]
        return "You have " + "; ".join(rows) + "." if out.startswith("#") else out
    elif name == "write_file" and out.startswith("Saved"):
        return f"I've saved {Path(args['path']).name} {_where(args['path'])}."
    elif name in ("move_path", "copy_path") and out.startswith(("Moved", "Copied")):
        a, b = Path(args["source"]), Path(out.split(" -> ")[-1].strip())
        if name == "move_path" and a.parent == b.parent:
            return f"I've renamed {a.name} to {b.name}."
        return f"I've {'moved' if name == 'move_path' else 'copied'} {a.name} to {b.parent.name if b.name.lower() == a.name.lower() else b.name}."
    elif name == "delete_path" and out.startswith("Moved"):
        return f"{Path(args['path']).name} is in the Recycle Bin."
    elif name == "run_powershell" and out.startswith("(exit code 0)"):
        m = re.fullmatch(r"New-Item -ItemType Directory -Force -Path '(.+)'", args.get("command", ""))
        return f"I've made the folder {Path(m[1]).name} {_where(m[1])}." if m else None
    elif name == "windows" and args.get("action") != "list":
        return "Done." if out.startswith("Done") or "done" in out[-6:] else out if "in front" in out else None
    elif name == "windows" and whole:
        rows = re.findall(r'^- "(.+?)" \(', out, re.M)
        return f"You have {len(rows)} window{'s' if len(rows) > 1 else ''} open: {_names(rows)}." if rows else None
    elif name == "find_files" and whole:
        if out.startswith("No matches"):
            return None if args.get("again") else f"I couldn't find a file called {args.get('name')}."
        rows = [r for r in out.splitlines() if re.match(r"[A-Za-z]:\\", r)]
        if rows and not out.startswith("No exact"):
            return f"Found it: {Path(rows[0]).name}, {_where(rows[0])}." if len(rows) == 1 else f"I found {len(rows)}: " + _names([f"{Path(r).name} ({_where(r)})" for r in rows], 5) + "."
    elif name == "list_folder" and whole:
        rows = [re.split(r"\s{2,}", r.strip())[0] for r in out.splitlines()[1:] if r.strip()]
        return f"{Path(args['path']).name} has {len(rows)} item{'s' if len(rows) > 1 else ''}: {_names(rows)}." if rows else None
    elif name in ("windows_skills", "take_screenshot", "zip_files", "make_document", "my_manner", "my_body", "set_wallpaper") and 0 < len(out) <= 160 and "\n" not in out.strip():
        return out.strip()                       # (these say what they did in one sentence)
    elif name == "read_file" and whole:
        text = out.split("\n", 1)[-1].strip()
        return f"{Path(args['path']).name} says:\n{text}" if 0 < len(text) <= 1500 else None
    return None


# a question that a list answers by itself, when nothing else is asked
_JUST_SHOW = {"find_files": r"(?:find|where|locate|search|look for)\b", "list_folder": r"(?:what(?:'s| is| do i have)?|list|show)\b.*\b(?:in|on|inside)\b",
              "windows": r"(?:what|which|list|show)\b.*\b(?:open|running|windows)\b", "reminder": r"(?:what|which|list|show|do i have|have i got)\b.*\b(?:reminders|alarms|timers)\b"}


def done(request: str, calls: list[tuple[str, dict, str]]) -> str | None:
    """The answer to a request whose results speak for themselves, or None: then the model goes on.
    calls = everything done for it so far: (tool, arguments, result)."""
    if not calls or not all(isinstance(a, dict) for _, a, _ in calls):
        return None
    if any(str(out).startswith(_BAD) for _, _, out in calls if not str(out).startswith("No matches")):
        return None
    short, whole = direct(request)
    if short and not whole:
        if len(calls) <= len(short) or calls[-1][1].get("action") == "list":
            return None
    if not short:
        parts = [p for p in re.split(r"[,;:.?!]\s+|\b(?:and then|and|then|also)\b", _plain(request)) if _DOING.match(p)]
        if len(parts) > len(calls):
            return None
        t = _plain(request)
        whole = len(calls) == 1 == len(parts) and re.match(_JUST_SHOW.get(calls[0][0], "$^"), t, re.I) is not None and not re.search(
            r"\b(?:how many|when|total|biggest|largest|latest|newest|oldest|first|next|last|tell|about|except|only)\b", t, re.I)
    said = [_said(n, a, str(out), whole) for n, a, out in calls]
    if not short and len(calls) > 1:             # looks on the way ("reminders" before the cancelling) don't have to be told
        said = [s for s, (n, a, _) in zip(said, calls, strict=True) if s or n not in ("find_files", "list_folder", "read_file") and a.get("action") != "list"]
    elif short and not whole:
        said = said[-1:]
    return " ".join(said) if said and all(said) else None
