"""His own brain, on request: which model he thinks with, thinking with another one, and the map of how he works inside."""
from __future__ import annotations

import re
import time

_LEAD = r"^\W*(?:(?:angelic|hey|ok(?:ay)?|please|abeg|now|then|so|and|can you|could you|will you|i want you to|you (?:should|can)|let'?s|just|try to|for now)\b\W*)*"
_END = r"(?:\W+(?:please|now|instead|angelic|for now|from now on|for me|again|today|sir|abeg))*\W*$"
_B = r"(?:ai |main |thinking |brain |language )*(?:brains?|models?|ai|llm)"
_AUTO = re.compile(_LEAD + rf"(?:(?:go|switch|change|move|set)\b(?: your {_B}| it)? ?(?:back )?to (?:the |your |an? )?(?:auto(?:matic)?|normal|default|usual|best|own choice|(?:online|internet|cloud|fast(?:er|est)?)(?= {_B}| mode| ones?))(?: {_B}| mode| ones?){{0,2}}|(?:use|think with) (?:the |your )?(?:online|internet|cloud) {_B}(?: {_B})?|"
                   rf"(?:choose|pick|decide) (?:your own|the best) {_B}(?: yourself| by yourself)?|(?:unpin|stop using) (?:that|this|the) {_B})" + _END, re.I)
_LOCAL = re.compile(_LEAD + rf"(?:switch|change|go|move|use|run|think|work)\b(?: your {_B})? ?(?:over )?(?:to |on |with |from )?(?:your |the |my )?(?:own )?(?:local|offline|on.?device|laptop'?s?(?: own)?)(?: {_B})+" + _END, re.I)
_OTHER = re.compile(_LEAD + rf"(?:(?:switch|change)(?: to)? (?:your |the |to )?(?:another |a different |a new |the next )?{_B}|(?:use|try) (?:another|a different|the next) {_B})" + _END, re.I)
_NAMED = re.compile(_LEAD + rf"(?:(?:switch|change|move|set|go)\b(?: over)?(?: (?:your |the )?{_B})?(?: from [\w .:-]+?)? to (?:the )?(?P<a>[\w][\w .:/-]{{1,40}}?)(?P<w1> {_B})?|"
                    rf"(?:use|try|think with|run on)(?: the)? (?P<b>[\w][\w .:/-]{{1,40}}?)(?: (?:as|for) (?:your |the )?{_B}| {_B}))" + _END, re.I)
_MAP = re.compile(_LEAD + r"(?:(?:show|open|bring up|display|draw|let me see|pull up|give me|see|view)\b(?: me)?(?: up)? (?:a |an |the )?(?:full |whole |complete |entire )?(?:view |picture |map |diagram |chart )?(?:of )?)"
                  r"(?:(?:your|angelic'?s|his) (?:own )?(?:\w+ ){0,3}?(?:architecture|work ?flow|system map|inner workings|blueprint|insides?|internals?|system design|system diagram|structure|brain map)\b.*"
                  r"|(?:how you work|how you are built|the inside of you)(?: inside| internally)?)" + r"(?:\W+(?:on (?:the |my )?(?:screen|laptop)(?: screen)?|in full(?: view| screen)?|full ?screen|please|now))*\W*$", re.I)
# ...and said in any other way ("your workflow, let me see it", "join me your live work flow on the screen"): his own workings are named, and nothing is to be made
_INNER = r"(?:(?:work|walk)[ -]?(?:flow|floor|float)s?|architectures?|inner workings?|internal workings?|blueprints?|system (?:map|design|diagram|structure)|brain map|internals|insides)"
_HIS = re.compile(rf"\b(?:(?:your|you're|ur|angelic'?s?|his)\b(?: own)?(?:[ ,]+(?!(?:my|the|this|that|for|of|in|on|to|and|project|code|website|app)\b)[\w'-]+){{0,5}}?|live(?: ai| system| internal)*|ai (?:internal |system )+) *{_INNER}\b(?! (?:lectures?|videos?|course|lessons?|class|songs?|show|news|jobs?|firm)\b)|"
                  r"\bhow (?:do )?you (?:really |actually )?(?:work|think|function|are built)(?: on the)? ?(?:inside|internally|under the hood|behind the scenes?|live)\b", re.I)
_NOT_HIS = re.compile(rf"\b(?:build|create|write|design|make|fix|improve|update|upgrade|change|edit|draft|automate|delete|save|send|push|commit|github|git|n8n|zapier|yaml|word|pdf|power ?point|document)\b|"
                      rf"\b{_INNER} (?:for|of|in|to) (?:my|the|this|a|an|our)\b(?! (?:full|whole|big|screen|laptop))|\bmy (?:\w+ ){{0,2}}{_INNER}", re.I)
_MAP_OFF = re.compile(_LEAD + r"(?:close|hide|remove|take away|exit|leave)\b (?:the |your |this |that )?(?:live |system |ai )*(?:map|architecture|work ?flow|blueprint|diagram)(?: (?:view|screen|map|page))?" + _END, re.I)
_IT_OFF = re.compile(_LEAD + r"(?:(?:close|hide|remove|exit|leave)(?: (?:it|this|that|the (?:screen|page|window|view)))?|go back|i'?ve seen (?:it|enough))" + _END, re.I)


_MAKES = re.compile(r"\b(?:gemini|gemma|groq|nemo ?tron|nvidia|gpt|oss|qwen|llama|open ?router|kimi|deep ?seek|mistral|glm|minimax|samba ?nova|helium|hydrogen)\b", re.I)


def _flat(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def named(router, said: str):
    """The brain meant by "gemini flash", "Nemotron", "Groq"...; a ready one before a resting one. None = he has none like it."""
    want = [_flat(w) for w in re.split(r"[\s/:_-]+", said) if _flat(w) and _flat(w) not in ("the", "model", "brain", "ai", "google", "googles", "version")]
    if not want and "google" in said.lower():
        want = ["gemini"]
    have = [b for b in router.usable() if not getattr(b, "local", False)]
    hits = [b for b in have if want and all(w in _flat(f"{b.model}{b.provider}{b.name}") for w in want)]
    if not hits and want:                       # "nemo tron", "gemini 4 helium"
        whole = "".join(want)
        hits = [b for b in have if whole in _flat(b.model) or whole in _flat(f"{b.provider}{b.model}")]
    return next((b for b in hits if b.ready()), hits[0] if hits else None)


def parse(text: str) -> tuple[str, str] | None:
    """("auto"|"local"|"other"|"named"|"map"|"map off", the name) or None."""
    t = (text or "").strip()
    if not t or len(t) > 140:
        return None
    if _IT_OFF.match(t):                           # "close it" with the map in front means the map
        from .hud import blueprint
        return ("map off", "") if blueprint.is_open() else None
    for what, p in (("map off", _MAP_OFF), ("map", _MAP), ("auto", _AUTO), ("local", _LOCAL), ("other", _OTHER)):
        if p.match(t) and not (what == "map" and _NOT_HIS.search(t)):
            return what, ""
    if _HIS.search(t) and not _NOT_HIS.search(t):
        return "map", ""
    m = _NAMED.match(t)
    if not m:
        return None
    sure = m["w1"] or m["b"] or re.search(rf"\b(?:your|the) {_B}\b", t, re.I)
    name = (m["a"] or m["b"]).strip()
    if not sure and not _MAKES.search(name):            # "switch to dark mode", "switch to Chrome"
        return None
    return ("named" if sure else "maybe"), name


def answer(hud, router, text: str, nice) -> str | None:
    """Do what they ask about his brain and say so. None = it wasn't about that after all. `nice(brain)` names a model for people."""
    got = parse(text)
    if got is None:
        return None
    what, name = got

    def pin(to: str):
        router.pinned = to
        if hud is not None:
            hud._state_set("brain", to)
            hud.agent and hud.agent._now.clear()
    if what == "map":
        from .hud import blueprint
        return "This is how I work, live. Give me a job and watch it go through. Press Esc to close it." if blueprint.show(hud) else None
    if what == "map off":
        from .hud import blueprint
        return "Closed." if blueprint.close() else "It is closed already." if re.search(rf"{_INNER}|\byour\b", text, re.I) or time.time() - blueprint.closed_at < 600 else None
    if what == "auto":
        pin("")
        return "I choose the best brain for each job myself again."
    if what == "local":
        if router.local is None or not router.local.installed:
            return "I have no brain on this laptop yet, so I stay online."
        pin("local")
        return (f"From now on I think with {router.local.brain.model}, on this laptop itself. It is private and needs no internet, but it is much slower and simpler. "
                "Say \"go back to automatic\" to undo it.")
    if what == "other":
        now = next((b for b in router.brains if b.name == router.active_name), None)
        ready = [b for b in router.usable() if not b.reserve and b.ready() and (now is None or b.model != now.model) and b.name != router.pinned]
        if not ready:
            return "None of my other brains is free at the moment, so I stay with this one."
        b = ready[0]
    else:
        b = named(router, name)
        if b is None:
            if what == "maybe":
                return None                     # "switch to Chrome"
            have = list(dict.fromkeys(nice(x) for x in router.usable() if not x.reserve))
            return f"I don't have a brain called {name}. I can use {', '.join(have[:7])}, or my own one on this laptop."
    pin(b.name)
    if not b.ready():
        left = b.rest_left(time.time())
        return f"I'll think with {nice(b)} as soon as it is free again, in about {max(1, round(left / 60))} minutes. Until then the others stand in."
    return f"Now I think with {nice(b)}. When it is used up the others stand in. Say \"go back to automatic\" to let me choose."
