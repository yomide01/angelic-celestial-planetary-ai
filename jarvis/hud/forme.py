"""Was that said to Junior, or to somebody else in the room, on the phone, or to nobody?

What counts: his name, a request, how long ago the two of you last spoke, whether other people are talking, and what was said. Clear cases are
decided here on the laptop. Only when it is really unclear a small model is asked, with the sentence and his own last words.
"""
from __future__ import annotations

import re

_ADDR = r"(?:mum(?:my)?|mama|mom|dad(?:dy)?|papa|bro(?:ther)?|sis(?:ter)?|aunty?|auntie|uncle|babe?|baby|honey|dear|guy|guys|boss|chairman|sir|ma|madam|pastor|doctor|grandma|grandpa)"
_OTHERS = re.compile(rf"^\W*(?:(?:hey|hello|hi|ah+|oh|ehn?|yes|no|good (?:morning|afternoon|evening)|come|listen|look)\W+){{0,2}}{_ADDR}\b\W", re.I)
_PHONE = re.compile(r"^\W*(?:hello\W+hello|hello\W+(?:who is this|can you hear me|yes sir|yes ma)|who'?s (?:this|calling)|i'?ll call you (?:back|later)|call me back|can you hear me(?: now)?\W*$)", re.I)
_YOU = re.compile(r"\b(?:you|your|you'?re|yourself|u|ur)\b", re.I)
# you tell him so yourself
NOT_YOU = re.compile(r"^\W*(?:(?:junior|no|nah|sorry|oh|hey|stop|wait|shh+|abeg)\W+)*(?:i(?:'?m| am| was|wasn'?t| was ?n[o']?t)?\W+(?:not |never )?(?:talking|speaking|referring) (?:to|with) (?:(?:you|u)|(?:my|some|a|the)\b[\w ]{2,30}|him|her|them)|"
                     r"(?:that|this|it) (?:was ?n[o']?t|is ?n[o']?t|isn'?t|wasn'?t|is not|was not) (?:meant )?(?:for|to) (?:you|u)|not (?:talking to )?(?:you|u)|(?:i'?m|i am) on (?:the phone|a call)|nobody (?:is )?(?:called|calling|talking to) (?:you|u))"
                     r"(?:\W+(?:junior|abeg|please|now|o+|jare|joor|right now|at the moment))*\W*$", re.I)
NAME_ONLY = re.compile(r"^\W*(?:(?:junior|please|abeg|from now on|ok(?:ay)?)\W+)*(?:only (?:listen|answer|respond|reply|talk)(?: to me| back)?|(?:don'?t|do not|never|stop) (?:listen|answer|respond|reply|answering|listening|responding|talking)(?:ing)?(?: to me| back)?)\W+"
                       r"(?:when|if|unless|until|except(?: when| if)?)\W+(?:i|you hear me)\W+(?:say|call|mention|said|called)\W+(?:your name|junior|you)\b.*$", re.I)
NAME_FREE = re.compile(r"^\W*(?:(?:junior|please|abeg|ok(?:ay)?)\W+)*(?:you (?:can|may|should)|i want you to)?\W*(?:listen|answer|respond|reply|talk)(?: to me| back)? (?:even )?without (?:me |my )?(?:saying |calling |using |hearing )?(?:your name|the name|junior|my saying your name)\b.*$", re.I)


def judge(text: str, how: str, since: float, others: float, command) -> bool | None:
    """True = said to him, False = not, None = can't tell from here.

    how: "name", "mic" (you pressed the button or answered him), "over" (you talked over him), "talk" (you two are talking) or "request".
    since: seconds since the two of you last spoke; others: seconds since another voice was heard; command: does it start like a request?"""
    t = (text or "").strip()
    if how in ("name", "mic", "over") or re.search(r"\bjunior\b", t, re.I):
        return True
    if NOT_YOU.match(t) or NAME_ONLY.match(t) or NAME_FREE.match(t):
        return True                                                    # (said to him: it is about him)
    if _OTHERS.match(t + " ") or _PHONE.match(t):
        return False
    crowd = others < 25
    words = len(re.findall(r"[\w']+", t))
    if command(t):
        return None if crowd or words > 45 else True
    if _YOU.search(t) or t.endswith("?"):
        return True if since < 45 and not crowd and words <= 40 else None
    if words <= 4 and since < 25 and not crowd:
        return True                                                    # "the second one", "yes, that"
    return None


def question(text: str, last: str, since: float, others: float) -> list[dict]:
    """The unclear ones, for a small model."""
    return [{"role": "user", "content":
             "Junior is a voice assistant on a laptop. Its microphone is always open and also picks up its owner talking to other people, on the phone, or to nobody, and speech that was misheard into nonsense.\n"
             f"Junior last said ({since:.0f} seconds ago): \"{last[-300:]}\"\n"
             + (f"Another person's voice was heard {others:.0f} seconds ago.\n" if others < 60 else "")
             + f"Now the owner said: \"{text[:400]}\"\n"
             "Was that meant for Junior: a request, a question, an answer or a remark to it that makes sense? Text that makes no sense was not. Reply with one word: JUNIOR or OTHER."}]


def verdict(answer: str) -> bool | None:
    a = (answer or "").upper()
    return None if ("JUNIOR" in a) == ("OTHER" in a) else "JUNIOR" in a
