"""Being told to go: "switch yourself off", "off yourself for the day", "close your application".

One place decides whether somebody means Angelic himself. The order must be the whole message (with the small talk round it);
"close yourself at ten" and "close Chrome, then yourself" are left to the brain, which has the `self_control` tool.
"""
from __future__ import annotations

import re

_APP = r"(?:app(?:lication)?|program|software|process|system|bot)"
# himself, in the words people use for him
ME = (rf"(?:(?:your|ur) ?sel(?:f|ve)|you|(?:your|ur)(?: own)? {_APP}|(?:the |this |my )?(?:aat[ -]?|iat |80 )?(?:angelic)(?:'s)?(?: own)?(?: ai)?(?: (?:assistant|{_APP}))*|"
      rf"(?:the |this |my )?(?:ai|a\.i\.) assistant(?: {_APP})*)(?: ?\(you\)| itself| which is you| that is you)?")
_OFF = r"(?:close|quit|exit|kill|terminate|end|stop|off|on off|turn off|switch off|shut ?down|shut off|power off|power down|log off|deactivate|disable)"
_LEAD = (r"(?:(?:hey|hi|ok(?:ay)?|please|abeg|now|so|alright|oya|angelic|like|just|but|no|and|then|sir|i mean(?:t)?|i said|i told you to|i want you to|i need you to|go and|you can(?: now)?|you may(?: now)?|"
         r"you should|you need to|can you|could you|will you|would you|kindly|not \w+)\W+)*")
_TAIL = (r"(?:\W+(?:please|now|right now|angelic|sir|for me|abeg|o+|jare|then|again|for today|for now|for the (?:day|night)|for tonight|completely|entirely|fully|okay|ok|thanks|thank you|"
         r"(?:because|since|as)\b.*|i (?:no longer|don'?t) need you.*|you(?:'re| are) (?:no longer|not|done).*))*")
_QUIT = re.compile(rf"{_LEAD}(?:{_OFF} {ME}|(?:turn|switch|shut|power|log) (?:yourself|your ?self|ur ?self|{ME}) (?:off|down|out)|(?:go|be) off(?:line)?|leave my (?:laptop|screen|computer)|stand down){_TAIL}\W*", re.I)
_AGAIN = re.compile(rf"{_LEAD}(?:restart|reboot|relaunch|reload) {ME}{_TAIL}\W*", re.I)
_NOT = re.compile(r"\b(?:don'?t|do not|never)\b[^.?!]{0,20}\b(?:close|quit|exit|shut|turn|switch|off|restart|reboot|kill|end)\b", re.I)
# what may stand beside the order without being a job of its own
_TALK = re.compile(r"\W*(?:(?:hey|hi|hello|ok(?:ay)?|alright|thanks?|thank you|bye|good ?(?:night|bye|job|work)|that'?s all|i'?m (?:done|tired|going).*|see you.*|angelic|sir|"
                   r"(?:i|we) (?:no longer|don'?t) need you.*|you(?:'re| are) (?:no longer|not|done).*|for (?:the|to)(?: ?day| ?night).*|please|now|not \w+)\W*)+", re.I)
# "not Claude, I mean Angelic": only an order if the last one was to close something
_MEANT = re.compile(rf"\W*(?:(?:no|not|angelic)\b[^.!?]{{0,30}}?\W+)?i (?:mean|meant|am talking about|was talking about) {ME}\W*", re.I)
_CLOSING = re.compile(rf"\b{_OFF}\b", re.I)


def asked(text: str) -> str:
    """"quit", "restart" or "" (it isn't about him going)."""
    t = (text or "").replace("\u2019", "'").strip()
    if not t or len(t) > 200 or _NOT.search(t):
        return ""
    parts = [p.strip() for p in re.split(r"[.!?;\n]+", t) if p.strip()]
    for i, p in enumerate(parts):
        act = "quit" if _QUIT.fullmatch(p) else "restart" if _AGAIN.fullmatch(p) else ""
        if act and (i == 0 or all(_TALK.fullmatch(x) or asked(x) for x in parts[:i])):
            return act
    return ""


def meant_me(text: str, before: str) -> bool:
    """"Not Claude, I mean Angelic Celestial Planetary AI", right after something was to be closed."""
    return bool(_MEANT.fullmatch((text or "").replace("\u2019", "'").strip()) and _CLOSING.search(before or ""))


def is_me(name: str) -> bool:
    """Is this app's name his own?"""
    return bool(re.fullmatch(ME, re.sub(r"\.(?:exe|py)$", "", (name or "").strip(), flags=re.I), re.I))


def named(app: str, text: str) -> bool:
    """Did they say this app's name, or at least that something is to be closed or cleared? A short "yes" answers his own question."""
    t = (text or "").lower()
    words = [w for w in re.findall(r"[a-z0-9]{3,}", (app or "").lower()) if w not in ("exe", "the", "app")]
    return not t or any(w in t for w in words) or bool(re.search(r"\b(?:clos\w*|quit\w*|exit\w*|kill\w*|end|stop\w*|shut\w*|off|free\w*|clear\w*|clean\w*|leave|minimi[sz]e|remove|get rid)\b", t)) or len(t.split()) <= 4
