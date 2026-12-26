"""Instant answers and actions: the everyday requests that need no AI model at all.

"What's my battery?", "volume up", "mute", "lock the laptop", "open Notepad", "set a timer for 10 minutes" are done
here directly in a few milliseconds, with the real value read from the laptop. They keep working when every AI
service is busy or the internet is down, and they never spend the free quotas.

The rule that keeps this safe: a pattern must match the WHOLE request (after polite words are removed). Anything
extra ("open Notepad and write a poem") doesn't match and goes to the thinking loop as usual. Actions go through
tools.run_tool, so the safety policy, the audit log and the task record apply exactly as when a model asks.
"""
from __future__ import annotations

import datetime
import re
import threading

from . import festive

POLITE = re.compile(r"^\W*(?:(?:please|angelic|hey|hi|ok(?:ay)?|so|now|um+|uh+|can you|could you|would you|will you|"
                    r"help me(?: to)?|i want you to|i need you to|just|kindly|quickly|tell me|do you know|"
                    r"let me know|i said|i mean|abeg|pls|plz|oya|biko|i want to know)\b\W*)+", re.I)
TAIL = re.compile(r"(?:\W+(?:please|angelic|now|rn|right now|for me|at the moment|currently|again|thanks?|thank you|abeg|pls|o+|jare|joor|sha|sir))+\W*$",
                  re.I)
NUMS = {"zero": 0, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "forty": 40,
        "fifty": 50, "half": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
        "a hundred": 100, "one hundred": 100, "full": 100, "max": 100, "maximum": 100}
NUM = r"(\d{1,3}|" + "|".join(sorted(NUMS, key=len, reverse=True)) + r")"
MY = r"(?:the |my |your |this )?"
PC = r"(?:(?:the |my |this )?(?:laptop|computer|pc|system|screen|machine))"


def _clean(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip()).rstrip(" .!?,")
    t = POLITE.sub("", t)
    return TAIL.sub("", t).strip(" .!?,").lower().replace("\u2019", "'")


def _num(s: str) -> int:
    return int(s) if s.isdigit() else NUMS[s]


def _battery(run, m):
    import psutil
    b = psutil.sensors_battery()
    if b is None:
        return "I can't find a battery on this laptop."
    left = ""
    if not b.power_plugged and 0 < b.secsleft < 86400:
        left = f", about {b.secsleft // 3600} h {b.secsleft % 3600 // 60} min left"
    return f"Your battery is at {b.percent:.0f}%, {'plugged in' if b.power_plugged else 'not charging' + left}."


def _time(run, m):
    return f"It's {datetime.datetime.now():%H:%M}."


def _date(run, m):
    d = datetime.datetime.now()
    return f"Today is {d:%A}, {d.day} {d:%B %Y}."


def _disk(run, m):
    import psutil
    parts = []
    for p in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:
            continue
        parts.append(f"{p.device.rstrip(chr(92))} has {u.free / 2**30:.0f} GB free of {u.total / 2**30:.0f} GB")
    return "Drive " + "; ".join(parts) + "." if parts else "I couldn't read the drives."


def _one_disk(run, m):
    import psutil
    d = m.group("d").upper()
    try:
        u = psutil.disk_usage(d + ":\\")
    except OSError:
        return f"I can't find a drive {d}."
    return f"Drive {d} has {u.free / 2**30:.0f} GB free of {u.total / 2**30:.0f} GB."


def _model_name(b) -> str:
    """'nvidia/nemotron-3-ultra-550b-a55b' -> 'nemotron-3-ultra-550b-a55b (NVIDIA)'"""
    who = {"gemini": "Google", "groq": "Groq", "openrouter": "OpenRouter", "nvidia": "NVIDIA", "sambanova": "SambaNova"}
    return f"{str(b.model).split('/')[-1].removesuffix(':free')} ({who.get(b.provider, b.provider)})"


def _model(run, m):
    """Facts from the running system: a model asked about itself guesses, dodges, or repeats an old answer."""
    r = run.ctx.router
    if r.mode != "online":
        return f"Right now I'm on my offline brain, {r.local.brain.model}, a small model running on this laptop."
    main = [b for b in r.brains if not b.reserve]
    now = next((b for b in main if b.name == r.active_name), None)
    ready = list(dict.fromkeys(_model_name(b) for b in main if b.ready() and b is not now))
    spent = list(dict.fromkeys(_model_name(b) for b in main if b.disabled is None and b.model and not b.ready()))
    parts = [f"Right now I'm thinking with {_model_name(now)}." if now else "I haven't needed a model yet since I started."]
    if ready:
        parts.append("Also ready: " + ", ".join(ready[:5]) + ".")
    if spent:
        parts.append(f"Resting for the moment: {', '.join(spent[:8])}.")
    if r.local is not None and r.local.installed:
        parts.append(f"Without internet, or when all of those are used up for the day, I use {r.local.brain.model} on this laptop.")
    return " ".join(parts) + " All of them are free."


_WHICH_BRAIN = re.compile(r"\W*(?:(?:angelic|hey|please|so|and|now|tell me|say)\W+)*(?:what|which)(?:'?s| is)? (?:your )?(?:\w+ ){0,4}?(?:brains?|models?|llm|ai)\b(?: \w+){0,2}? "
                          r"(?:(?:are|do|is|have) (?:you|angelic|it)|you(?:'re| are)?|powers? you|runs? you|(?:is )?(?:your|this))\b[\w' ]{0,60}\W*", re.I)


def _asks_brain(text: str) -> bool:
    """"What AI brain model are you currently using for your brain?" """
    return bool(len(text or "") < 130 and _WHICH_BRAIN.fullmatch(text) and re.search(r"\b(?:using|use|run(?:ning)?|on|with|power|brain|thinking|current\w*|behind|now)\b", text, re.I)
                and not re.search(r"\b(?:car|phone|laptop|train\w*|build\w*|image|video|song|sing\w*|voice|recommend\w*|best|should|speech|camera)\b", text, re.I))


_KEYS_LIGHT = re.compile(r"\b(?:key ?boards?|keys)(?:'s)?\b.{0,20}\b(?:back ?-?lights?|lights?|lighting)\b|\b(?:back ?-?lights?|lights?)\b.{0,20}\b(?:key ?board|keys)\b", re.I)


def _asks_keys_light(text: str) -> bool:
    """"switch off my keyboard backlight": not the screen."""
    return len(text or "") < 90 and bool(_KEYS_LIGHT.search(text or "")) and bool(re.search(r"\b(?:on|off|out|dim\w*|bright\w*|disable|enable|stop|kill|light up|control)\b", text, re.I)) \
        and not re.search(r"\b(?:buy|price|screen|and then|why|music)\b", text, re.I)


def _keys_light(run, m):
    return run("pc_settings", {"what": "keyboard_light"})


def _cooling(action):
    def go(run, m):
        out = run("pc_settings", {"what": "cooling", "action": action})
        return None if out.startswith("Error") else out
    return go


def _motion(run, m):
    out = run("pc_settings", {"what": "motion"})
    return "I'd need the camera for that, and it isn't available right now." if out.startswith("Error") else out


def _standing(run, m):
    return run.ctx.router.standing()


def _hello(run, m):
    import random
    h = datetime.datetime.now().hour
    day = "Good morning" if 4 <= h < 12 else "Good afternoon" if 12 <= h < 17 else "Good evening"
    return random.choice((f"{day}. What do you need?", "Hello. What are we doing?", "I'm here. What do you need?"))


_SOME_DAY = r"christ?mas|xmas|new ?year'?s?|valentine'?s?|easter|independence|eid|sallah|birthday"
_NEXT_DAY = re.compile(r"\W*(?:angelic\W+)?(?:(?:what(?:'s| is)|which is|when(?:'s| is)) (?:the )?next (?:public )?(?:holiday|celebration|festival|special day)|(?:is|are) (?:today|there) (?:a |any )?(?:public )?(?:holiday|special day)s?(?: today| coming(?: up)?| soon)?|"
                       r"what (?:day|holiday|celebration) is (?:it )?(?:being )?(?:celebrated )?today)\W*", re.I)
_DRESS = re.compile(rf"\W*(?:angelic\W+)?(?:please )?(?:(?P<off>(?:turn|switch) off|remove|stop|take (?:off|down)|disable)|(?P<on>(?:turn|switch) (?:back )?on|enable|bring back|put (?:on|up|back))|(?P<show>show(?: me)?|let me see|preview|try(?: on)?|wear|test))"
                    rf" (?:all )?(?:the |your |my |a |an )*(?:(?P<day>{_SOME_DAY})(?: day|'?s eve)? )?(?:holiday |festive |festival |seasonal |celebration )?(?:looks?|themes?|decorations?|mode|dress|outfit|lights|effects?|style|design)(?: off| on| again)?(?: please)?\W*", re.I)


def _next_day(run, m):
    day = festive.for_him(run.ctx.memory.vault.facts.copy().values()) if getattr(run.ctx, "memory", None) else festive.for_him()
    if not day:
        n = festive.coming(within=120)[:1]
        return f"Today is an ordinary day. The next one is {n[0][0]}, in {n[0][1]} days." if n else None
    return re.sub(r"\bthe user's own\b|\bthe user's\b", "your", day[:1].upper() + day[1:])


def _dress(run, m):
    """"Turn off the Christmas look", "show me the Valentine look"."""
    hud = run.ctx.extra.get("hud")
    if not hasattr(hud, "try_look"):
        return None
    look = festive.look_for(m.group("day") or "")
    if m.group("off"):
        if not (m.group("day") or re.search(r"holiday|festive|festival|season|celebrat|decoration", m.string, re.I)):
            return None                                    # ("turn off the lights" is about something else)
        hud.set_festive(False)
        return "Done. I'll stay in my everyday look, special day or not. Say \"turn on the festive look\" to bring it back."
    if look and m.group("show"):
        hud.try_look(look)
        return f"This is my {festive.SAMPLE[look][0].replace('Your birthday', 'birthday')} look. It goes back by itself in a minute."
    if not (look or re.search(r"holiday|festive|festival|season|celebrat|decoration", m.string, re.I)):
        return None
    hud.set_festive(True)
    now = hud.festive
    return f"Done. I'm dressed for {now['name']}." if now and now["look"] else "Done. I'll dress up when the next special day comes."


def _here(run, m):
    from .net import net
    return "Yes, I'm here" + (", but there's no internet right now, so I'm in offline mode." if net.offline() else ".")


def _heaviest(run, m):
    """The programs using the most memory, each one's processes added up (a browser has dozens)."""
    import collections

    import psutil
    use = collections.Counter()
    for p in psutil.process_iter(["name", "memory_info"]):
        if p.info["memory_info"] and p.info["name"] and p.info["name"].lower() not in ("memory compression", "system", "registry"):
            use[re.sub(r"\.exe$", "", p.info["name"], flags=re.I)] += p.info["memory_info"].rss
    top = [f"{n} ({b / 2**30:.1f} GB)" if b >= 2**30 else f"{n} ({b / 2**20:.0f} MB)" for n, b in use.most_common(4)]
    return f"The most memory goes to {', '.join(top[:-1])} and {top[-1]}. In all, {psutil.virtual_memory().percent:.0f}% is in use." if len(top) > 1 else None


def _reminders(run, m):
    out = run("reminder", {"action": "list"})
    return None if out.startswith(("Error", "Not run", "Refused")) else re.sub(r"(?m)^#\d+\s*", "", out)


def _folder(run, m):
    name = m.group("dir").lower().rstrip("s") + "s" if m.group("dir").lower() != "desktop" else "desktop"
    out = run("open_target", {"target": name})
    return f"Your {name.capitalize()} folder is open." if out.startswith("Opened") else f"Your {name.capitalize()} folder was already open; it's in front now." \
        if "already open" in out else None


def _stop_watch(run, m):
    import sys
    eyes = sys.modules.get("angelic.tools.eyes")
    if eyes is None:
        return None
    guard = eyes._watch.get("guard")
    return ("Okay, I've stopped guarding." if guard else "Okay, I've stopped watching. Here comes what I saw.") if eyes.stop_watch() else None


def _guard(run, m):
    """"Keep watch of my laptop while I sleep, sound me if anyone comes": he stands guard (guard.py), with or without noise as they say it."""
    from . import wishes
    if [h for h in wishes.binding(run.text) if wishes.noise(h) is None and not re.search(r"\b(?:pictures?|photos?|tell|report|snap|image)\b", h, re.I)]:
        return None                                    # a condition I don't know here: that needs thinking
    from .core import when
    from . import everyday
    due = everyday.wake_time(run.text)                 # "wake me at 12:20 and keep watch till then": two orders, and both are carried out
    woken = everyday.set_wake(run, due, " I'll also wake you {}.") if due else ""
    if due and re.search(r"\b(?:till|until|til) (?:then|that time|i wake|\d)", run.text, re.I):
        out = _told(run("eyes", {"action": "guard", "seconds": max(61, round(due.timestamp() - datetime.datetime.now().timestamp()))}))
        return out and out + woken
    span = re.search(r"\bfor (?:the next |about |like )?((?:an?|one|two|three|\d+)[\w ]{0,20}?(?:minutes?|mins?|hours?|hrs?))\b", run.text, re.I)
    return _told(run("eyes", {"action": "guard", **({"seconds": when.duration(span[1]) or 0} if span else {})})) + (woken or (" But I couldn't set your wake-up: please tell me the time again." if due else ""))


def _accent(run, m):
    """"Speak British English": his voice changes, for good."""
    from . import accent
    hud, which = run.ctx.extra.get("hud"), accent.parse(run.text)
    if hud is None or not which:
        return None
    now = accent.of(hud.speaker.voice)
    if which == "which":
        return f"I'm speaking {now.capitalize()} English. I can also do {' and '.join(k.capitalize() for k in accent.VOICES if k != now)}: just say \"speak British English\"."
    return hud.set_accent(which)


def _manners(run, m):
    """"Call me ma", "call me by my name": how he addresses you, for good."""
    from . import manners
    hud, got = run.ctx.extra.get("hud"), manners.parse(run.text)
    if hud is None or not got:
        return None
    return hud.set_title(*got)


_KEYS = re.compile(r"\W*(?:(?:angelic|please|hey|i want to|let me|can i|help me)\W+)*(?:add|enter|put(?: in)?|change|connect|open|show(?: me)?|paste|update|replace)\b[\w' ]{0,24}?\b(?:api )?keys?(?: page)?"
                   r"(?: (?:for|of|from) [\w ]{2,30})?(?:\W+(?:please|now|angelic|page))*\W*", re.I)


def _guest_voice(run, m):
    """"Recognise my sister Eunice's voice as well": his own ears learn it, there and then (hud/guests.py)."""
    from .hud import guests
    hud, (what, name) = run.ctx.extra.get("hud"), guests.wanted(run.text)
    if hud is None:
        return None
    if not name:                                     # "my sister": the name is known, or asked for
        kin = re.search(r"\b(sister|brother|mum|mom|mother|dad|father|wife|husband|friend|cousin|aunt|uncle|son|daughter|girlfriend|boyfriend|roommate)\b", run.text, re.I)
        named = [f[2].split(": ", 1)[1] for f in run.ctx.memory.profile_facts(200) if kin and re.search(rf"\b{kin[1]}'s name: \w+", f[2], re.I)]
        if len(named) != 1 and len(hud.guests.prints) == 1:          # "recognise her voice once more"
            named = list(hud.guests.prints)
        if len(named) != 1:
            return f"Of course. What is your {kin[1].lower() if kin else 'guest'}'s name? Say it like this: learn Mary's voice."
        name = named[0]
    return run("guest_voice", {"action": what, "name": name}).removeprefix("Error: ")


def _practice(run, m):
    """"Voice practice", "learn my accent": sentences read aloud, compared with what was heard (hud/practice.py)."""
    from .hud import practice
    hud = run.ctx.extra.get("hud")
    return practice.run(hud) if hud is not None else None


def _asks_keys(text: str) -> bool:
    return bool(len(text or "") < 90 and _KEYS.fullmatch(text) and re.search(r"\b(?:api|fish|gemini|groq|nvidia|open ?router|my|your|new)\b", text, re.I)
                and not re.search(r"\b(?:product|windows|house|car|short ?cut|registry|public|ssh|piano|answer|arrow|board)\b", text, re.I))


def _key_page(run, m):
    """"Add my Fish Audio key": the page where keys are typed; they never go through a chat or a model."""
    hud = run.ctx.extra.get("hud")
    if hud is None:
        return None
    hud.open_setup()
    return "The key page is open. Paste the key there and press Save: it stays on this laptop, and I never read it out."


def _brain(run, m):
    """"Switch to Gemini", "use your local brain", "show me your architecture"."""
    from . import mind
    return mind.answer(run.ctx.extra.get("hud"), run.ctx.router, run.text, _model_name)


def _song_again(run, m):
    from . import songs
    hud, kept = run.ctx.extra.get("hud"), songs.again(run.text)
    if hud is None or not kept:
        return None
    songs.sing_again(hud, kept)
    return "Once more, with pleasure."


def _song(run, m):
    """"Sing for my sister": the words are written, then really sung (songs.py)."""
    from . import songs
    ctx, router = run.ctx, run.ctx.router
    if ctx.extra.get("hud") is None or router is None or router.mode != "online":
        return None
    lately = [h for h in ctx.memory.recent_messages(8) if h["role"] == "user"][-4:]
    ctx.extra["hud"].set_state("thinking", "Writing the song")
    from .hud import acemusic, studio
    history, owner = "\n".join(f"- {str(h['content'])[:240]}" for h in lately), str(ctx.cfg.get("assistant", {}).get("user_name") or "the owner")
    box = re.search(r"beat ?box", run.text, re.I) is not None
    if ctx.extra["hud"].speaker.sing_studio and not songs.in_a_hurry(run.text) and (ctx.extra["hud"].speaker.sing_ace and (acemusic.composes() or acemusic.ready()) or studio.ready(slow=True) and not box):
        songs.record(ctx.extra["hud"], run.text, history, owner)
        return ("You're right, I hadn't sung. " if songs._DIDNT.match(run.text) else "") + "I'm on it. Give me a minute or two in the studio, and I'll sing it for you as soon as it's done. You can ask me other things meanwhile."
    song = songs.write(router, run.text, history, owner, cancel=ctx.cancel)
    if not song:
        return None
    if ctx.cancel is not None and ctx.cancel.is_set():
        return "Okay, I stopped."
    out = run("sing", {"lyrics": song["lyrics"], "style": str(song.get("style") or "pop"), "delivery": song.get("delivery") if song.get("delivery") in ("auto", "sing", "rap") else "auto",
                       "beatbox": song.get("beatbox") is True, "like": song.get("artist") or ""})
    if not out.startswith("Done out loud"):
        return "I tried to sing, but it didn't work: " + out.removeprefix("Error: ")[:200]
    return songs.said_after(song, out, run.text)


def _care(run, m):
    return _told(run("laptop_care", {"action": "now"}))


def _cared(run, m):
    return _told(run("laptop_care", {"action": "report"}))


def _told(out: str) -> str | None:
    return None if out.startswith(("Error", "Not run", "Refused", "Not available")) else out


def _saw(run, m):
    """What he read on the screen, as a short list: his own notes, not a model's memory of them."""
    eyes = run.ctx.extra.get("observer")
    return eyes.summary() if eyes else None


def _ram(run, m):
    import psutil
    v = psutil.virtual_memory()
    return (f"{v.used / 2**30:.1f} of {v.total / 2**30:.1f} GB of memory is in use ({v.percent:.0f}%), "
            f"and the processor is at {psutil.cpu_percent(0.3):.0f}%.")


def _wifi(run, m):
    from .laptop import wifi_name
    n = wifi_name()
    return f"You're connected to {n}." if n else "You're not connected to Wi-Fi."


def _volume(action, **kw):
    def go(run, m):
        out = run("pc_settings", {"what": "volume", "action": action, **kw})
        got = re.search(r"-> (\d+)%", out)
        if got:
            return f"Volume {got.group(1)}%."
        return {"mute": "Muted.", "unmute": "Sound is back on."}.get(action, out) if not out.startswith("Error") else None
    return go


def _level(what):
    def go(run, m):
        level = max(0, min(100, _num(m.group("n"))))
        out = run("pc_settings", {"what": what, "action": "set", "level": level})
        got = re.search(r"-> (\d+)%", out)
        return f"{what.capitalize()} {got.group(1)}%." if got else (None if out.startswith("Error") else out)
    return go


def _bright(action):
    def go(run, m):
        out = run("pc_settings", {"what": "brightness", "action": action, "step": 20})
        got = re.search(r"-> (\d+)%", out)
        return f"Brightness {got.group(1)}%." if got else (None if out.startswith("Error") else out)
    return go


def _any_sound() -> bool:
    """Does the laptop make a sound now? (Windows' sound meter wants a thread of its own.)"""
    from .live import _sounding
    got = []
    t = threading.Thread(target=lambda: got.append(_sounding()), name="sound-meter", daemon=True)
    t.start()
    t.join(3)
    return got[0] if got else True


def _media(action, said):
    def go(run, m):
        if action == "play_pause" and m.group(0).lower().startswith("pause") and not _any_sound():       # one key for both: in silence it would START the music
            return "Nothing is playing now."
        out = run("pc_settings", {"what": "media", "action": action})
        return said if out.startswith("Pressed") else None
    return go


def _power(action, said):
    def go(run, m):
        out = run("power", {"action": action})
        return said if out.startswith(("Locking", "The laptop will", "Cancelled", "Signing")) else out
    return go


def _open(run, m):
    name = m.group("app").strip()
    from .tools.apps import match
    app, _ = match(name)
    if not app or not app["Name"].casefold().startswith(name.casefold()):
        return None
    out = run("open_app", {"name": app["Name"], "new_window": False})
    if "already open" in out or "in front" in out:
        return f"{app['Name']} was already open, so I brought it to the front."
    return f"{app['Name']} is opening. What should I do in it?" if out.startswith(("Opened", "Started")) else None


def _close(run, m):
    from .tools.apps import running
    name = m.group("app").strip()
    if not running(name):
        return None
    out = run("close_app", {"name": name})
    return f"Closed {name}." if out.startswith("Closed") else out


def _timer(run, m):
    span = m.group("t").strip()
    out = run("reminder", {"action": "add", "kind": "timer", "when": f"in {span}", "text": f"{span} timer"})
    return f"Timer set for {span}." if out.startswith("Set:") else None


def _alarm(run, m):
    out = run("reminder", {"action": "add", "kind": "alarm", "when": m.group("t").strip(), "text": "Alarm"})
    got = re.search(r"alarm (.+?): Alarm", out)
    return f"Alarm set {got.group(1)}." if out.startswith("Set:") and got else None


def _when_in(rest: str):
    """("call Tunde", "tomorrow at 4pm") from "call Tunde tomorrow at 4pm": the longest end that is nothing but a time."""
    for m in re.finditer(r"\s(?=(?:in|at|by|on|the|this|next|today|tonight|tomorrow|\w+day|\d)\b)", rest, re.I):
        t = rest[m.end():]
        if _ONLY_TIME.fullmatch(t) and re.search(rf"\d|{_NUMBER}|noon|midnight|morning|evening|afternoon|tonight|\ban?\b", t, re.I) and \
                not re.search(rf"\b{_NUMBER} {_NUMBER}\b|and a half", t, re.I):
            return re.sub(r"\s+(?:once|when|as soon as|by the time)(?: it(?:'?s| is))?$", "", rest[:m.start()].strip(" ,"), flags=re.I), t       # "sleep once it's 1.20"
    return None


def _remind_what(m):
    if m.group("when"):
        return (m.group("rest"), m.group("when")) if _ONLY_TIME.fullmatch(m.group("when")) else None
    return _when_in(m.group("rest"))


def _remind(run, m):
    got = _remind_what(m)
    out = run("reminder", {"action": "add", "kind": "reminder", "when": got[1], "text": _as_said(run, got[0])})
    at = re.search(r"reminder (.+?): ", out)
    return (f"I'll remind you {at.group(1)}: {_as_said(run, got[0])}." if at else "I'll remind you.") if out.startswith("Set:") else None


def _last_set(run, within: float):
    """The reminder, alarm or timer set a moment ago, the one "that one" means."""
    import time
    from .tools.productivity import scheduler
    new = [i for i in scheduler(run.ctx).pending() if time.time() - (i["created"] or 0) < within]
    return max(new, key=lambda i: i["id"]) if new else None


def _undo_last(run, m):
    item = _last_set(run, 900 if m.group("kind") else 180)
    if item is None or m.group("kind") and m.group("kind") != item["kind"]:
        return None
    out = run("reminder", {"action": "cancel", "id": item["id"]})
    return f"Cancelled the {item['kind']}{'' if item['kind'] == 'timer' or item['text'] == 'Alarm' else ' to ' + item['text'].rstrip('.')}." if out.startswith("Cancelled") else None


def _move_last(run, m):
    """"Change that to 1:30 am": the one just set, at another time."""
    item = _last_set(run, 900)
    if item is None or item["kind"] == "timer":
        return None
    out = run("reminder", {"action": "change", "id": item["id"], "when": m.group("t").strip()})
    if not out.startswith("Changed:"):
        return None
    at = re.search(rf"{item['kind']} (.+?): ", out)
    return f"Changed: {'the alarm rings' if item['kind'] == 'alarm' else 'I will remind you'} {at.group(1) if at else 'then'}."


def _as_said(run, words: str) -> str:
    """The words with the capitals the user gave them."""
    at = run.text.lower().find(words)
    return run.text[at:at + len(words)] if at >= 0 else words


def _note(run, m):
    """"write I'm coming late in Notepad": the words in a real text file, open in Notepad."""
    from pathlib import Path
    words = _as_said(run, m.group("words").strip(" \"'"))
    name = re.sub(r"[^\w ]+", "", words)[:30].strip() or "note"
    folder = Path.home() / "Documents"
    path = next(p for n in range(1, 100) if not (p := folder / (f"{name}.txt" if n == 1 else f"{name} ({n}).txt")).exists())
    if not run("write_file", {"path": str(path), "content": words}).lower().startswith(("wrote", "saved", "created", "written")):
        return None
    run("open_target", {"target": str(path)})
    return f"Written in Notepad: \"{words}\". It's saved in your Documents as {path.name}."


def _literal(m) -> bool:
    """Words to put down as they are, not something to make up ("a poem", "my CV", "about dogs")."""
    w = m.group("words").strip()
    return len(w.split()) <= 25 and not _MORE.search(w) and not re.match(r"(?:an?|the|my|some|about|me|down|out|up|code|two|three|\d+|something|anything|it|this|that|what|how|why|to)\b", w, re.I)


_MORE = re.compile(r"\b(?:and|then|,)\s+(?:then\s+)?(?:save|send|e?mail|open|close|move|copy|put|add|write|create|make|remind|set|show|tell|search|play|delete|rename|"
                   r"print|share|call|use|download|upload|start|go|run|read|check|give|let)\b", re.I)


def _make(run, m):
    """A new folder, or an empty text file, by name."""
    from pathlib import Path
    name = _as_said(run, m.group("name").strip(" \"'"))
    where = Path.home() / {"downloads": "Downloads", "documents": "Documents", "document": "Documents", "download": "Downloads", "pictures": "Pictures"}.get(m.group("where") or "", "Desktop")
    file = m.group("kind").lower() != "folder"
    path = where / (name + ".txt" if file and "." not in name else name)
    if path.exists():
        return f"There's already a {'file' if path.is_file() else 'folder'} called {path.name} in {where.name}."
    if file:
        run("write_file", {"path": str(path), "content": ""})
    else:
        run("run_powershell", {"command": f"New-Item -ItemType Directory -Path '{path}'"})
    return f"Made the {'file' if file else 'folder'} {path.name} in {where.name}." if path.exists() else None


def _data(run, m):
    """Internet data used today, yesterday or this week: always measured, never from an earlier answer."""
    when = (m.group("when") or m.group("when2") or "today").lower()
    days = 1 if "today" in when else 2 if "yesterday" in when else 7
    out = run("windows_skills", {"skill": "data_days", "options": {"days": days}})
    rows = re.findall(r"^(\w{3} \d{1,2} \w{3}): ([\d ]+) MB", out.split("---")[0], re.M)
    if not rows:
        return None
    size = lambda mb: f"{mb / 1024:.1f} GB" if mb >= 1000 else f"{mb} MB"       # noqa: E731
    mbs = [int(n) for _, n in rows]
    net = re.search(r"--- per network\s+(.+?): ", out)
    on = f", mostly on {net[1]}" if net and days > 1 else f" on {net[1]}" if net else ""
    if days == 1:
        return f"You've used {size(mbs[-1])} of internet data today{on}."
    if days == 2:
        return f"You used {size(mbs[0])} yesterday, and {size(mbs[-1])} so far today."
    return f"You've used {size(sum(mbs))} in the last 7 days{on}: " + ", ".join(f"{d} {size(n)}" for (d, _), n in zip(rows, mbs, strict=True)) + "."


def _reader(run, m):
    """Opening a document and reading it out, page by page (reader.py)."""
    from . import reader
    return reader.do(run, *reader.wanted(run.text))


def _photo(run, m):
    """"Open my camera and take a picture of me": he has eyes of his own; the Camera app only stands in the way."""
    out = run("eyes", {"action": "photo"})
    if out.startswith("Took"):
        return out
    return "I couldn't take the picture: " + re.sub(r"^(?:Error: )?(?:\w+Error: )?", "", out)[:240]


def _look(run, m):
    want = m.group("look").lower()
    out = run("pc_settings", {"what": "my_panel", "action": {"black": "dark", "white": "light"}.get(want, want)})
    return out if out.startswith("My panel") else None


def _home_screen(run, m):
    """He takes the place of the desktop, or gives it back."""
    off = bool(m.group("off"))
    hud = run.ctx.extra.get("hud")
    if off and not (getattr(hud, "home", None) and hud.home.shown):
        return None                                   # "go back to my desktop" means something else then
    out = run("pc_settings", {"what": "home_screen", "action": "off" if off else "on"})
    return None if out.startswith("Error") else out


_HOME = r"(?:home ?screen|home ?page|desktop(?: ?screen)?)"
def _forget(run, m):
    """"Forget everything about Ada", "forget my test colour": done, not only said (he asks first, forget() sees to that)."""
    out = run("forget", {"about": m.group("what") or m.group("what2")})
    if out.startswith("Forgotten"):
        return "Done. That's gone from my memory for good."
    return "I had nothing about that in my memory." if out.startswith("There was nothing") else "Okay, I've kept it." if "said no" in out else None


RULES: list[tuple[str, object]] = [
    (r"forget (?:everything|all|anything|whatever)(?: that)?(?: you (?:know|have|remember|saved|kept)| i (?:told you|said)| we said)? about (?!(?:me|myself|us|it|this|that|them)$)(?P<what>[\w' -]{2,60})|"
     r"forget (?=my )(?!.*\b(?:alarm|reminder|timer|appointment|meeting|last|previous|earlier|password|request|order|question|and|but|if|when|because)s?\b)(?P<what2>my(?: [\w'-]+){1,5})", _forget),
    (rf"(?P<off>(?:bring|give|put|get|take)(?: me)? (?:back )?(?:to )?(?:my |the )?(?:normal |old |usual |real |original |windows )*{_HOME}(?: back)?|(?:restore|go back to|return to|switch back to) (?:my |the )?(?:normal |old |usual |real |original |windows )*{_HOME}|"
     rf"(?:stop being|leave|exit|turn off|switch off|remove|close) (?:my |the |your )?{_HOME}(?: mode)?)|"
     rf"(?:(?:replace|take over|be|become|act (?:as|like)|(?:turn|make|change)(?: yourself| urself)?(?: into)?|use yourself as|switch to|turn on|start|open|show(?: me)?)(?: to)? (?:my |the |your )?(?:whole |entire |new )?home ?screen(?: mode)?|replace (?:my |the )(?:whole |entire )?desktop|home ?screen mode)"
     rf"(?: on)?(?: completely| fully| entirely)?(?: with yourself)?(?: and (?:be|act|work|behave|become)(?: as| like)? (?:my |the )?(?:new )?{_HOME})?", _home_screen),
    (r"(?:change|turn|make|set|switch|put) (?:this |the |your |my |angelic'?s? )*(?:chat )?(?:panel|chat|window|theme) (?:to |into |in )?(?:a |the )?(?P<look>dark|black|light|white|auto|windows)(?: (?:panel|mode|theme|colou?r))?|"
     r"(?:use |go |switch to |turn on )?(?P<look2>dark|light) (?:panel|mode|theme)(?: for (?:this|the|your) (?:panel|chat))?", _look),
    (r"(?:what(?:'s| is)? (?:the )?time(?: is it)?|what time is it|(?:the )?(?:current )?time|"
     r"what does the clock say)", _time),
    (r"(?:what(?:'s| is)? (?:the |today'?s )?(?:date|day)(?: (?:is it|today|is today))?|what day is (?:it|today)(?: today)?|"
     r"(?:today'?s|the) date)", _date),
    (rf"(?:what(?:'s| is)?|how(?:'s| is)?|check|show)?\s*{MY}(?:current )?(?:laptop'?s? |computer'?s? |pc'?s? )?battery"
     r"(?: (?:level|percent(?:age)?|status|life|left|charge|like|at|doing))*", _battery),
    (r"how much (?:battery|charge|power) (?:do i have|is|have i got|have we got|does it have)(?: left| remaining)?", _battery),
    (r"(?:is|am) (?:my |the )?(?:laptop|battery|computer|pc|i) (?:plugged in|charging)", _battery),
    (rf"(?:how much )?(?:free )?(?:disk |storage |hard ?drive )?space (?:do i have|is|have i got)(?: left| free)?"
     rf"(?: on {PC})?", _disk),
    (r"how much (?:free |disk |storage )*(?:space|storage) (?:do i have|have i got|is (?:left|free|there)|is)(?: left| free)* "
     r"(?:on|in) (?:my |the )?(?:drive |disk )?(?P<d>[a-z])(?:[: ]*(?:drive|disk))?", _one_disk),
    (r"(?!what(?:'s| is| are) (?:the )?(?:ai |language )*(?:model|brain|llm)s?$)"        # "what is the brain?" is biology
     r"(?:(?:which|what)(?:'s| is| are)? (?:ai |language )?(?:model|brain|llm)s? (?:is|are) (?:you|your brain|u|ur brain)(?: (?:running|"
     r"using|thinking|working|on|with))*|(?:which|what)(?:'s| is| are)? (?:the )?(?:your |ur )?(?:current )?(?:ai |language )?(?:model|brain|"
     r"llm)s?(?: (?:do you use|do you run on|are you|you use|you are using|you're using|you run on|you're on))?(?: (?:right )?now)?|"
     r"what (?:are you running on|do you run on|powers you))", _model),
    (r"how much (?:internet |mobile |hotspot )?(?:data|internet|mb|megabytes)(?: data)? (?:have (?:i|we) (?:used|spent|consumed)|did (?:i|we) (?:use|spend|consume)|(?:has|did) (?:this |my |the )?laptop (?:used?|consumed?)|is used)(?: up)?(?: so far)?(?: (?P<when>today|yesterday|this week|in the last (?:7 days|week)))?(?: so far)?|"
     r"(?:what(?:'s| is)|check|show(?: me)?) my (?:internet )?data (?:usage|use)(?: (?:for )?(?P<when2>today|yesterday|this week))?", _data),
    (r"(?:(?:open|turn on|start|use) (?:up )?(?:my |the |your )?(?:camera|webcam)(?: app)?,? (?:and |to |then )+)?(?:take|snap|capture|shoot|get|click)(?: me)? (?:an? |another |one |my |some )?(?:new |nice |quick |good )?"
     r"(?:picture|photo|selfie|pic|snapshot|photograph)(?: (?:of|for|with) (?:me|us|myself|my face))?(?: (?:with|using|on|from) (?:my |the |your )?(?:camera|webcam|laptop))?(?: (?:right )?now)?|snap me", _photo),
    (r"stop (?:watching|the watch|your watch|guarding(?: my (?:laptop|room))?|the guard)(?: (?:me|us|the room|the door|my laptop))?|(?:end|cancel) the (?:watch|guard)|"
     r"(?:i'?m|i am) (?:back|awake|up)(?: now)?,? (?:you can )?stop (?:guarding|watching)", _stop_watch),
    (rf"(?:what(?:'s| is)?|check) {MY}(?:storage|disk space|free space)(?: (?:like|left|status))?", _disk),
    # not "what is RAM?" (a lesson) nor "what's your memory" (mine, not the laptop's)
    (r"(?:(?:what(?:'s| is)|check|show) )?(?:the |my |this |your )?(?:ram|memory|cpu) (?:usage|use)|(?:check|how much) (?:the |my )?(?:ram|memory|cpu)|"
     r"what(?:'s| is) (?:the |my )(?:ram|memory|cpu)|how much (?:ram|memory|cpu) (?:is in use|is used|am i using)", _ram),
    (r"(?:what|which)(?:'s)?(?: programs?| apps?| processes| process)?(?: is| are| uses?)? (?:using |eating |taking )?(?:up )?(?:the )?most (?:of )?(?:my |the )?"
     r"(?:memory|ram)", _heaviest),
    (r"(?:what|which|show(?: me)?|list|check|do i have any) ?(?:are )?(?:all )?(?:my |the )?(?:reminders|alarms|timers)"
     r"(?:(?:,? (?:and|or) |, )(?:reminders|alarms|timers))*(?: (?:do i have|have i got|i have|are set|set))?", _reminders),
    (r"(?:open|show)(?: me)? (?:the |my )?(?P<dir>downloads?|documents?|pictures?|desktop) folder|"
     r"(?:open|show)(?: me)? my (?P<dir2>downloads|documents|pictures)", _folder),
    (rf"(?:clean|tidy|maintain|service)(?: up)? {PC}(?: up)?(?:,? (?:and|then) (?:tell|show) me what (?:you did|you found|you cleaned))?|(?:give {PC} a|do a|run a) (?:full |quick )?(?:check-?up|clean-?up|health check)"
     rf"(?: (?:on|of) {PC})?|check {PC}(?:'s)? health", _care),
    (rf"what (?:have you done|did you do|did you clean|have you cleaned) (?:for|to|on|in|about) {PC}(?: (?:today|lately|recently))?|how(?:'s| is) {PC}(?:'s)? health|"
     r"(?:show me |what(?:'s| is) )?(?:the |your )?(?:laptop )?(?:care|cleaning|maintenance) report", _cared),
    (r"what (?:have you|did you) (?:seen?|read|notice[d]?|observed?)(?: me doing)? (?:on|in) (?:my|the) (?:screen|laptop)(?: (?:today|so far|lately|recently|just|in the last (?:few |couple of |\w+ )?(?:minutes|hour|half hour)))?", _saw),
    (r"(?:what|which) (?:wi-?fi|network) (?:am i|is it|are we|is my laptop) (?:on|connected to|using)", _wifi),
    (rf"cool (?:down )?{PC}(?: down| off)?|(?:turn|switch|put) (?:the |my )?(?:laptop(?:'s)? |cpu )?(?:fans?|cooling)(?: on| up)(?: to cool .{{2,30}})?|(?:turn|switch) on (?:the |my )?(?:laptop(?:'s)? )?(?:fans?|cooling)(?: to cool .{{2,30}})?|"
     rf"(?:run|start|speed up|use) (?:the |my )?(?:laptop(?:'s)? |cpu )?(?:fans?|cooling)(?: faster)?(?: (?:to|and) cool .{{2,30}})?|{PC} is (?:too |very |getting |over)?(?: ?hot|heating(?: up)?)(?:,? (?:please )?cool it(?: down)?)?", _cooling("on")),
    (r"(?:turn|switch) (?:the |my )?(?:laptop(?:'s)? )?(?:fan|cooling)(?: mode)? off|(?:turn|switch) off (?:the |my )?(?:laptop(?:'s)? )?(?:fan|cooling)(?: mode)?|stop (?:the )?cooling(?: .{2,20})?", _cooling("off")),
    (rf"how (?:hot|warm) is {PC}(?: running| getting)?(?: (?:right )?now)?|(?:what(?:'s| is) )?(?:the |my )?(?:laptop(?:'s)?|cpu|processor(?:'s)?|computer(?:'s)?) temperature|is {PC} (?:over ?heating|(?:too |very )?hot)(?: (?:right )?now)?", _cooling("get")),
    (rf"(?:can you (?:tell|see|feel) (?:if|whether) |is ){PC}(?: is)? (?:being )?(?:tilted|moving|carried|held|flat|(?:standing |lying )?on (?:a |the |my )?(?:desk|table|lap|bed|flat surface|flat))\b.{{0,60}}", _motion),
    (r"are you (?:thinking |running |working )?(?:online|offline)(?: or (?:online|offline))?(?: (?:right )?now)?|which side (?:of you |are you )?.{0,30}", _standing),
    (r"am i (?:online|connected(?: to (?:the )?(?:wi-?fi|internet))?)", _wifi),
    (r"(?:un-?mute|turn (?:the )?sound (?:back )?on)(?: (?:it|the sound|the volume|the laptop|my laptop))?", _volume("unmute")),
    (r"(?:mute|silence)(?: (?:it|the sound|the volume|the laptop|my laptop|sound))?|turn (?:the )?sound off",
     _volume("mute")),
    (rf"(?:(?:set|put|turn|change|make) )?{MY}(?:volume|sound) (?:to|at) {NUM.replace('(', '(?P<n>', 1)} ?(?:%|per ?cent)?",
     _level("volume")),
    (rf"(?:(?:turn|put|push|bring) )?{MY}(?:volume|sound) up|(?:turn|put) (?:it |up )(?:up |the volume|the sound)|"
     rf"(?:increase|raise) {MY}(?:volume|sound)|(?:make it )?louder", _volume("up", step=10)),
    (rf"(?:(?:turn|put|bring) )?{MY}(?:volume|sound) down|(?:turn|put) (?:it |down )(?:down |the volume|the sound)|"
     rf"(?:reduce|lower|decrease) {MY}(?:volume|sound)|(?:make it )?quieter", _volume("down", step=10)),
    (rf"(?:(?:set|put|turn|change|make) )?{MY}(?:screen )?brightness (?:to|at) "
     rf"{NUM.replace('(', '(?P<n>', 1)} ?(?:%|per ?cent)?", _level("brightness")),
    (rf"(?:(?:turn|put) )?{MY}(?:screen )?brightness up|(?:increase|raise) {MY}(?:screen )?brightness|"
     r"(?:make )?(?:the |my )?screen brighter|brighter", _bright("up")),
    (rf"(?:(?:turn|put) )?{MY}(?:screen )?brightness down|(?:reduce|lower|decrease) {MY}(?:screen )?brightness|"
     r"(?:make )?(?:the |my )?screen (?:dimmer|darker)|dim (?:the |my )?screen|dimmer", _bright("down")),
    (r"(?:pause|resume|unpause)(?: (?:the |my )?(?:music|song|video|media|it))|play/pause", _media("play_pause", "Done.")),
    (r"(?:play |skip (?:to )?)?(?:the )?next (?:song|track)|skip (?:this |the )?(?:song|track)",
     _media("next", "Next track.")),
    (r"(?:play |go back to )?(?:the )?previous (?:song|track)", _media("previous", "Previous track.")),
    (rf"lock (?:up )?{PC}|lock it", _power("lock", "Locking the laptop.")),
    (rf"(?:put {PC} to sleep|sleep {PC})", _power("sleep", "Going to sleep in a few seconds.")),
    (r"(?:cancel|stop|abort) (?:the |that )?(?:shut ?down|restart|reboot)", _power("cancel", "Cancelled the shutdown.")),
    (r"(?:set|start|give me|put) (?:a |an |me a )?(?:timer (?:for|of) (?P<t>.+)|(?P<t2>.+?) timer)|"
     r"(?:buzz|ring|ping|nudge|beep|alert|call) me (?:in|after|when|once) (?P<t3>.+?)(?: (?:have |has )?(?:passed|gone by|(?:is|are) up)|(?:'s)? time)?", _timer),
    (r"(?:set|put) (?:an? )?alarm (?:for|at) (?P<t>.+)|wake me (?:up )?(?:at|by) (?P<t2>.+)", _alarm),
    (r"(?:cancel|delete|remove|undo) (?:that(?: one)?|it|this one|the last one)|(?:cancel|delete|remove|undo|forget|stop) (?:the|that|this|my)(?: last)? (?P<kind>alarm|reminder|timer)", _undo_last),
    (r"(?:change|move|make|set|push|shift|switch) (?:it|that|this|(?:(?:the|that|this|my) )?(?:last )?(?:one|time|alarm|reminder|\d{1,2}[:. ]?\d{0,2}(?: ?[ap]\.?m\.?)?)(?: (?:one|alarm|reminder))?) (?:to|for|at) (?P<t>.+)", _move_last),
    (r"(?:set |add |create )?(?:a )?remind(?:er)?(?: me)?(?: (?P<when>(?:in|at|by|on|tomorrow|tonight|today) [^,]{1,30}?),?)? (?:to|about|that|for) (?P<rest>.+)", _remind),
    (r"(?:(?:open|launch|start)(?: up)? (?:a |the |my )?note ?pad(?: app)?,? and |in note ?pad,? )(?:write|type|put)(?: down)?:? (?P<words>.+)|"
     r"(?:write|type|put)(?: down)?:? (?P<words2>.+?) (?:in|on|into|inside)(?: (?:the|a|my))? note ?pad", _note),
    (r"(?:create|make|add)(?: me)? (?:a |an )?(?:new |empty )*(?P<kind>folder|text file|txt file|file)(?: (?:on|in|inside) (?:my |the )?(?P<where>desktop|documents?|downloads?|pictures)(?: folder)?)? "
     r"(?:called|named|with the name) (?P<name>[\w][\w .()-]{0,50}?)(?: (?:on|in|inside) (?:my |the )?(?P<where2>desktop|documents?|downloads?|pictures)(?: folder)?)?", _make),
    (r"(?:open|launch|start)(?: up)? (?P<app>[\w .+&'-]{2,40})", _open),
    (r"(?:open|launch|start)(?: up)? (?:my |the )?(?P<app>[\w .+&'-]{2,40}?) (?:app|application|program)", _open),
    (r"(?:close|quit|exit)(?: down)? (?:my |the )?(?P<app>[\w .+&'-]{2,40}?)(?: (?:app|application|program))?", _close),
]
# "open X and ...", a folder, a site, "close it": the thinking loop works those out
_NOT_AN_APP = re.compile(r"\b(and|then|in|on|with|to|from|for|folder|file|website|site|browser|page|window|tab|my|your|"
                         r"it|this|that|the|all|every\w*|current|new)\b|\.\w{2,4}$|/", re.I)


def _has_time(m) -> bool:
    from .core import when
    return bool(when.duration(m.group("t"))) and _just_time(m)


_NUMBER = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty)"
_ONLY_TIME = re.compile(rf"(?:\d{{1,2}}(?:[:.]\d{{2}})?|\d+(?:\.\d+)?|{_NUMBER}|an?|half|and|s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?|days?|am|pm|a\.m\.?|"
                        r"p\.m\.?|o'?clock|in|at|by|on|the|this|next|today|tonight|tomorrow|morning|afternoon|evening|night|noon|midday|midnight|"
                        r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|[\s,:-])+", re.I)


def _just_time(m) -> bool:
    """Nothing but a time: "6am and open my mail", "5am every day" and "10 minutes for the rice" say more than a clock
    can hold, and "forty five minutes" / "an hour and a half" are easily misread. A brain does those."""
    t = m.group("t").strip()
    return bool(_ONLY_TIME.fullmatch(t)) and not re.search(rf"\b{_NUMBER} {_NUMBER}\b|and a half", t, re.I)


def _is_app(m) -> bool:
    name = m.group("app")
    return name.strip().lower() == "file explorer" or len(name.split()) <= 4 and not _NOT_AN_APP.search(name)


WHOLE = {_open: _is_app, _close: _is_app, _timer: _has_time, _alarm: _just_time, _move_last: _just_time, _note: _literal, _make: lambda m: not _MORE.search(m.group("name")), _remind: lambda m: bool(_remind_what(m))}      # what the captured words must look like
_COMPILED = [(re.compile(p, re.I), fn) for p, fn in RULES]
# whole greetings (the polite words are taken off everything else first, so these are looked at as they were said)
_HELLO = re.compile(r"\W*(?:angelic\W+)?(?:(?:hello|hi|hey|yo|good (?:morning|afternoon|evening))\W*)+(?:(?:angelic|there|again|sir)\W*)*", re.I)
_THERE = re.compile(r"\W*(?:(?:hello|hi|hey|yo|angelic)\W+)*(?:are you (?:still )?(?:there|online|with me|awake)|(?:you|u) (?:still )?there|still (?:there|online))"
                    r"\W*(?:angelic\W*)?", re.I)


class _Match:
    """A regex match where the group `t` also covers its alternative `t2`."""

    def __init__(self, m):
        self.m, self.string = m, m.string

    def group(self, name):
        d = self.m.groupdict()
        return next((d[n] for n in (name, name + "2", name + "3") if d.get(n) is not None), None)


def _asks_self_exit(text: str) -> str:
    from . import leave
    return leave.asked(text)


def _meant_him(run, m):
    """"Not Claude, I mean Angelic": he goes, if the last thing you wanted was to have something closed."""
    from . import leave
    db, me = run.ctx.extra.get("taskdb"), run.ctx.extra.get("task_id")
    before = [t["request"] for t in (db.recent_tasks(4) if db else []) if t and t["id"] != me and t["request"] != run.text][:1]
    return run("self_control", {"action": "quit"}) if before and leave.meant_me(run.text, before[0]) else None


def _self_exit(run, m):
    act = _asks_self_exit(run.text)
    if act == "quit":
        from . import everyday
        wait = everyday.before_quit(run.ctx)
        if wait:
            everyday._quit_ctx["at"] = run.ctx.extra["quit_warned"]
            return wait
    return run("self_control", {"action": act}) if act else None


def find(text: str):
    """(handler, match) when the whole request is one of the instant ones, else None."""
    if len(text or "") > 500:
        return None
    if _asks_self_exit(text):
        return _self_exit, _Match(re.match(r"", ""))
    from . import leave
    if leave.meant_me(text, "close"):
        return _meant_him, _Match(re.match(r"", ""))
    for pat, fn in ((_HELLO, _hello), (_THERE, _here), (festive.GREETS, lambda run, m: festive.answer(m.group("wish"))), (_NEXT_DAY, _next_day), (_DRESS, _dress)):
        m = pat.fullmatch(text or "")
        if m:
            return fn, _Match(m)
    from . import accent, everyday, guard, manners, mind, reader, songs
    fn = everyday.wanted(text)
    if fn:
        return fn, _Match(re.match(r"", ""))
    if reader.wanted(text):
        return _reader, _Match(re.match(r"", ""))
    from .hud import guests, practice
    for asked, fn in ((practice.wanted, _practice), (guests.wanted, _guest_voice), (guard.wanted, _guard), (accent.parse, _accent), (manners.parse, _manners), (_asks_keys, _key_page), (_asks_brain, _model), (_asks_keys_light, _keys_light), (mind.parse, _brain), (songs.again, _song_again), (songs.wanted, _song)):
        if asked(text):
            return fn, _Match(re.match(r"", ""))
    t = re.sub(r"(\d)\s*e\.?\s?m\b\.?", r"\1 am", _clean(text))                  # "251 E.M.": a.m., misheard
    if not t or len(t) > 160 or "\n" in (text or "").strip():
        return None
    for pat, fn in _COMPILED:
        m = pat.fullmatch(t)
        if m and WHOLE.get(fn, lambda m: True)(_Match(m)):
            return fn, _Match(m)
    return None


def is_side_request(text: str) -> bool:
    """A quick question or setting that can be handled while another task keeps running. Opening, closing and
    locking things could be a correction of that task, so those aren't."""
    hit = find(text)
    if hit and hit[0] in (_song, _practice, _guest_voice, _reader):
        return False
    return hit is not None and not re.match(r"(open|launch|start|close|quit|exit|lock|put|sleep|play|skip)\b",
                                            _clean(text)) or bool(hit and hit[0] in (_timer, _alarm))


def is_complete(text: str) -> bool:
    """Nothing could sensibly follow ("what's the time", "mute"): no need to wait for more speech."""
    hit = find(text)
    return hit is not None and not hit[1].m.groupdict() and hit[0] not in (_hello, _song, _song_again, _guard)       # "hello..." and then the request comes


def several(text: str) -> list[str]:
    """"mute the sound and set an alarm for 6 am": its parts, when every one of them is an instant request of its own; else []."""
    parts = [p for p in re.split(r"\s*(?:,\s*(?:and\s+)?(?:then\s+)?|\s(?:and\s+then|and|then)\s)", (text or "").strip(" .!")) if p.strip()]
    return parts if 2 <= len(parts) <= 4 and all(find(p) for p in parts) else []


def answer(text: str, ctx) -> str | None:
    """Do it / answer it right away. None = not an instant request, or it didn't work out: let a brain handle it."""
    parts = several(text)
    hit = None if parts else find(text)
    if hit is None:
        said = []
        for part in parts:
            one = answer(part, ctx)
            if one is None:                                # (what is done already is said, so nothing is done twice)
                return " ".join(said) + f" But I couldn't do this part: {part}." if said else None
            said.append(one)
        return " ".join(said) or None
    from . import tools as toolreg
    fn, m = hit

    def run(name, args):
        out = toolreg.run_tool(name, args, ctx)
        done = ctx.extra.get("on_tool_done")        # the panel ticks the step off
        if done:
            try:
                done(name, args, out)
            except Exception:
                pass
        return out
    run.ctx, run.text = ctx, text
    try:
        out = fn(run, m)
    except Exception:
        import logging
        logging.getLogger("angelic.instant").exception("instant answer failed for %r", text[:60])
        return None
    return out or None
