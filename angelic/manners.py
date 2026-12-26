"""How he addresses his owner: "sir" (or "ma"), not by name, until told otherwise ("call me ma", "call me by my name")."""
from __future__ import annotations

import re

NAME = "name"                   # the choice that means: by name, no title
_TITLES = {"sir": "sir", "ma": "ma", "maam": "ma", "madam": "ma", "ma'am": "ma", "mah": "ma", "boss": "boss", "chief": "chief", "oga": "oga", "madame": "ma", "mum": "ma"}
_ANY = "|".join(sorted(map(re.escape, _TITLES), key=len, reverse=True))
_LEAD = r"^\W*(?:(?:angelic|hey|ok(?:ay)?|please|abeg|now|from now on|always|just|and|you (?:should|can|may|must)|can you|i want you to|i said)\b\W*)*"
_CALL = re.compile(_LEAD + rf"(?:call|address|refer to) me (?:as |by )?(?P<what>(?:{_ANY})|(?:by )?(?:my )?(?:plain |real |first |own )?name|[a-z][\w'-]{{1,20}})"
                   r"(?:\W+(?:from now on|always|please|instead|not \w+|okay|angelic|again))*\W*$", re.I)
_STOP = re.compile(_LEAD + rf"(?:(?:don'?t|do not|stop|never|quit) (?:call(?:ing)?|address(?:ing)?) me (?:as )?|(?:drop|no more|stop saying|stop with) (?:the )?)\W*(?:{_ANY})\W*(?:any ?more|again|please|thing|angelic|\W)*$", re.I)
# "don't call me boss" (or a trailing "not boss") inside a longer sentence: taken out, what is left says what they want instead
_NOT = re.compile(rf"(?:\bi (?:don'?t|do not) want you to (?:call|address) me|\b(?:don'?t|do not|stop|never|quit) (?:call(?:ing)?|address(?:ing)?) me)(?: as)? (?:{_ANY})\b(?: any ?more| again)?", re.I)
_NOT_NAMES = {"back", "when", "if", "at", "in", "later", "tomorrow", "a", "an", "the", "on", "up", "now", "crazy", "names", "again", "anything", "what", "whatever", "something", "that", "this", "it"}


def parse(text: str) -> tuple[str, str] | None:
    """("sir", ""), ("name", "") or ("name", "Tunde") when they say how they want to be called, else None."""
    t = (text or "").replace("\u2019", "'").strip()      # phones and speech-to-text write a curly apostrophe
    if not t or len(t) > 90:
        return None
    rest, refused = _NOT.subn(" ", t)
    if refused:
        rest = re.sub(r"\b(?:but|instead|rather|and|then|i said)\b(?=\W+(?:call|address|refer)\b)", " ", rest, flags=re.I)
        wanted = _CALL.match(rest.strip(" ,.;:!-"))
        if wanted:
            t = wanted[0]
    if _STOP.match(t):
        return NAME, ""
    m = _CALL.match(t)
    if not m:
        return None
    what = m["what"].lower()
    if what in _TITLES:
        return _TITLES[what], ""
    if what.endswith("name"):
        return NAME, ""
    return None if what in _NOT_NAMES else (NAME, m["what"].capitalize())


def _sentence_end(line: str) -> int:
    m = re.search(r"[.!?](?=\s|$)", line)
    return m.start() if m else -1


def polite(text: str, title: str, name: str = "") -> str:
    """The same words to "sir": his name becomes the title, and an answer without one gets it at the end of its first sentence."""
    if not text:
        return text
    you = (name if title == NAME or not title else title) or "sir"          # Angelic is HIS name: he called his owner by it on 25 December
    text = re.sub(r"^\W*(?:nol )?angelic\s*[,:]\s+(?=\S)", f"{you[0].upper()}{you[1:]}, ", text, flags=re.I)
    text = re.sub(r"\b((?:hi|hello|hey|welcome back|good (?:morning|afternoon|evening|night)|thanks|thank you|sorry|apologi[sz]e|yes|no|okay|ok|sure|alright|understood)),? (?:nol )?angelic\b", rf"\1, {you}", text, flags=re.I)
    text = re.sub(r"\bnol angelic\b", you, text, flags=re.I)
    if not title or title == NAME:
        return text
    # a title he was told to drop (from an older line or the model's habit) becomes the one in use
    text = re.sub(r"(?<=, )(?:sir|ma'?am|ma|boss|chief|oga)(?=[.!?]|\s*$)", title, text, flags=re.I)
    if name:
        n = re.escape(name)
        text = re.sub(rf"(?<=, ){n}(?=[.,!?]|\s*$)", title, text)                                      # "Done, Ayomide."
        text = re.sub(rf"\b((?:hi|hello|hey|welcome back|good (?:morning|afternoon|evening|night)|thanks|thank you|sorry|yes|no|okay|ok|sure|alright)),? {n}\b", rf"\1, {title}", text, flags=re.I)
        text = re.sub(rf"^{n}(?=,)", title.capitalize(), text)                                           # "Ayomide, your alarm"
    if re.search(rf"\b(?:{_ANY})\b", text, re.I) or text.count("\n") > 3 or text.lstrip()[:1] in "[{`|#-*•>":
        return text
    line = text.split("\n", 1)[0]
    at = _sentence_end(line)
    if at < 1 or at > 150 or line[at - 1] in ".!?\"'”’)…:" or re.search(r"\b(?:e\.g|i\.e|etc|vs|mr|mrs|dr|no|a\.m|p\.m)$", line[:at], re.I):
        return text
    return text[:at] + f", {title}" + text[at:]


def brief(title: str, name: str) -> str:
    """For his brain: how to speak to them."""
    if title == NAME:
        who = f"Call them {name}, as they asked." if name else "Call them by name, as they asked."
    else:
        who = (f"Address them as \"{title}\", naturally, once in a reply (\"Right away, {title}.\"). Never use their plain name to them unless they tell you to; "
               "their name is only for things about them (a letter, a file).")
    return ("Manners: you are deeply respectful, like the finest personal butler who is also a brilliant engineer: composed, courteous, precise, quietly witty when it fits, never "
            f"slangy, curt, bossy or gushing. Own a mistake in one sentence and put it right. {who}")
