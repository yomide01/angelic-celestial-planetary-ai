"""The assistant's name belongs to its owner. Inside the program it is always "Angelic"; here the chosen name is put on what goes out (screen,
voice, the models' instructions) and taken off what comes in (typed or heard), also when the ears wrote it a little wrong."""
from __future__ import annotations

import difflib
import re

CODE = "Angelic"
PRODUCT = "Angelic Celestial Planetary AI"
NAME = CODE
# what speech recognition makes of names it was seen to miss
MISHEARD = {"junior": r"jun(?:ior|iour|iors|ia|io|yer|ya)|jr|jnr", "angelic": r"angel+i[ck]+|angelica|angelique|anjelic|angeli|angelik"}
_ALLOWED = re.compile(r"[^\w' -]")
_HEY = re.compile(r"^\W*(?:(?:hey|hi|hello|ok|okay|yo|oh|please|so|and|now|sorry|no|wait|stop|thanks|thank you)\W+){0,2}$", re.I)
# "my angelic voice", "a song called Nova": the word, not him
_NOT_HIM = re.compile(r"\b(?:my|his|her|our|their|an?|named?|called|type|write|say|spell|search|google|about)\s+[\"']?$", re.I)


def tidy(name: str) -> str:
    """A name as it can be used: letters, spaces, - and ', at most 24 characters. "" if nothing is left."""
    return " ".join(_ALLOWED.sub("", str(name or "")).replace("_", " ").split())[:24].strip(" -'")


def use(name: str) -> None:
    global NAME, _exact, _wrong
    NAME = tidy(name) or CODE
    _exact = re.compile(rf"\b{re.escape(NAME)}\b", re.I)
    wrong = MISHEARD.get(NAME.lower())
    _wrong = re.compile(rf"\b(?:{wrong})\b", re.I) if wrong else None


use(CODE)


def _bones(word: str) -> str:
    """How a word sounds, roughly: its consonants, those that sound alike written the same way."""
    w = re.sub(r"ph", "f", re.sub(r"[ck]+|q", "k", word.lower()))
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z]|[aeiouyhw]", "", w.replace("z", "s").replace("x", "ks").replace("j", "g")))


def _alike(said: str) -> bool:
    said, mine = re.sub(r"\W", "", said.lower()), re.sub(r"\W", "", NAME.lower())
    if said == mine:
        return True
    if len(mine) < 4 or abs(len(said) - len(mine)) > 2 or said[:1] != mine[:1] and _bones(said)[:1] != _bones(mine)[:1]:
        return False
    near = difflib.SequenceMatcher(None, said, mine).ratio()
    return near >= 0.86 or near >= 0.7 and _bones(said) == _bones(mine) and len(_bones(mine)) >= 2


def find(text: str, first: int = 4) -> tuple[int, int] | None:
    """Where his name stands among the first words of what was heard."""
    words = list(re.finditer(r"[\w']+", text or ""))[:first + 1]
    size = len(NAME.split())
    for i in range(min(first, len(words))):
        for n in (size, size + 1, size - 1):
            if not n or i + n > len(words):
                continue
            a, b = words[i].start(), words[i + n - 1].end()
            piece = text[a:b]
            if _wrong is not None and _wrong.fullmatch(piece) or _alike(re.sub(r"'s$", "", piece)):
                return a, b
    return None


def into(text: str) -> str:
    """What the owner typed or said, with the chosen name as the program knows it."""
    if not text or NAME == CODE:
        return text
    at = find(text, 3)
    if at and _HEY.match(text[:at[0]]):
        text = text[:at[0]] + CODE + ("'s" if text[at[0]:at[1]].lower().endswith("'s") else "") + text[at[1]:]
    return _exact.sub(lambda m: m[0] if _NOT_HIM.search(text[:m.start()]) else CODE, text)


_AN = re.compile(r"\b([Aa])n (?=Angelic\b(?! Celestial))")
_OUT = re.compile(r"\bAngelic\b(?! Celestial)")


def out(text: str) -> str:
    """Text for people and models: with the name the owner chose."""
    if NAME == CODE or not text or CODE not in text:
        return text
    if NAME[0].lower() not in "aeiou":
        text = _AN.sub(r"\1 ", text)
    return _OUT.sub(lambda _: NAME, text)


def deep(x):
    """The same through lists and dictionaries (their keys stay)."""
    if NAME == CODE:
        return x
    if isinstance(x, str):
        return out(x)
    if isinstance(x, dict):
        return {k: deep(v) for k, v in x.items()}
    return [deep(v) for v in x] if isinstance(x, list) else x
