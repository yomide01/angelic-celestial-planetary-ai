"""The English he speaks: American, British or Nigerian, switched by asking ("speak British English", "go back to the Nigerian voice")."""
from __future__ import annotations

import re

# (Microsoft's voices, all men; the choice is kept in hud_state.json until it is changed again)
VOICES = {"american": "en-US-BrianMultilingualNeural", "british": "en-GB-OliverNeural", "nigerian": "en-NG-AbeoNeural"}
_BEFORE = {"en-GB-RyanNeural": "british", "en-GB-ThomasNeural": "british", "en-US-BrianNeural": "american"}
# how each is spoken: (speed, pitch). The British one is the calm butler: a little lower and unhurried
MANNERS = {"british": ("-3%", "-16Hz"), "american": ("+0%", "+0Hz"), "nigerian": ("+0%", "+0Hz")}
MANNER = {"american": "American English: American spelling and everyday words.", "british": "British English: British spelling and everyday words.",
          "nigerian": "Nigerian English: clear and correct, the way an educated Nigerian speaks; pidgin only when the user uses it."}
_WORDS = {"american": r"american|america|(?-i:US|USA)|u\.s\.a?\.?|usa|us(?= (?:english|accent|voice))|yankee", "british": r"british|britt?ish|brutish|bridish|britishy?|brit|britain|u\.?k\.?|england|london|butler|jarvis", "nigerian": r"nigerian?s?|niger(?:ia|ian)?|naija|nija|9ja|lagos"}
_ONE = {k: re.compile(rf"\b(?:{v})(?![\w])", re.I) for k, v in _WORDS.items()}
_ANY = "|".join(_WORDS.values())
_LEAD = r"^\W*(?:(?:junior|hey|ok(?:ay)?|oya|abeg|pls|plz|please|now|so|and|then|can (?:you|u)|could you|would you|will you|i want (?:you|u) to|i need you to|i(?:'d| would)? (?:want|need|prefer|like)(?: a| the)?|i said|give me|let'?s|just|try to|start)\b\W*)*"
_VOICE = r"(?:english|accents?|voices?|tone|intonation|ascent|assent)"
_TAIL = r"(?:\W+(?:accent|english|voice|people|person|does|do|one|style|please|abeg|now|again|instead|to me|with me|when you (?:talk|speak)|from now on|junior|mode|for me|person|man|guy|way))*\W*$"
_SWITCH = re.compile(_LEAD + rf"(?:(?:switch|change|go|turn|come|get|put|set|move|convert|revert|return)\b[\w' ]{{0,40}}?\b(?:{_ANY})(?![\w]){_TAIL}|"
                     rf"(?:speak|speaking|talk|talking|reply|respond|answer|use|sound|be)\b[\w' ]{{0,40}}?\b(?:{_ANY})(?![\w]){_TAIL}|"
                     rf"(?:in )?(?:a |an |the |your )?(?:{_ANY})\W+{_VOICE}{_TAIL})", re.I)
_BARE = re.compile(rf"\b{_VOICE}\b|\b(?:speak|talk|sound|switch|change|go back|reply|respond|answer)\b", re.I)
_ELSE = re.compile(r"\b(?:about|translate|keyboard|essay|write|type|news|song|sing|rap|music|market|session|time ?zone|time|dollars?|pounds?|naira|currency|website|site|visa|shipping|store|open|play|search|vpn|location|region)\b", re.I)
_WHICH = re.compile(_LEAD + rf"(?:(?:what|which) (?:\w+ )?{_VOICE} (?:are you|do you|can you|did you|have you)\b.*|(?:what|which) {_VOICE} is (?:this|that)|what (?:{_VOICE}) do you have|how many {_VOICE} .*)$", re.I)


def parse(text: str) -> str | None:
    """"american" / "british" / "nigerian" when that is what they ask for, "which" for a question about it, else None."""
    t = re.sub(r"[,;]?\s*\b(?:not|and not|no more|instead of|rather than)\s+(?:the |a |an |in )?\w+(?: (?:english|accent|voice))?(?=\W*$)", "", (text or "").strip(), flags=re.I)
    if not t or len(t) > 110 or _ELSE.search(t):
        return None
    if _WHICH.match(t):
        return "which"
    if not _SWITCH.match(t) or not _BARE.search(t):
        return None
    hits = [(m.start(), k) for k, p in _ONE.items() for m in p.finditer(t)]
    return max(hits)[1] if hits else None                    # "from American to British": the last one


def of(voice: str) -> str:
    """Which English a voice speaks."""
    return next((k for k, v in VOICES.items() if v == voice), _BEFORE.get(voice, "american"))
