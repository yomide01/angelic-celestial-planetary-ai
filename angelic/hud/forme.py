"""Was that said to Angelic, or to somebody else in the room, on the phone, or to nobody?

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
NOT_YOU = re.compile(r"^\W*(?:(?:angelic|no|nah|sorry|oh|hey|stop|wait|shh+|abeg)\W+)*(?:i(?:'?m| am| was|wasn'?t| was ?n[o']?t)?\W+(?:not |never )?(?:talking|speaking|referring) (?:to|with) (?:(?:you|u)|(?:my|some|a|the)\b[\w ]{2,30}|him|her|them)|"
                     r"(?:that|this|it) (?:was ?n[o']?t|is ?n[o']?t|isn'?t|wasn'?t|is not|was not) (?:meant )?(?:for|to) (?:you|u)|not (?:talking to )?(?:you|u)|(?:i'?m|i am) on (?:the phone|a call)|nobody (?:is )?(?:called|calling|talking to) (?:you|u))"
                     r"(?:\W+(?:angelic|abeg|please|now|o+|jare|joor|right now|at the moment))*\W*$", re.I)
_BEFORE = (r"^\W*(?:(?:angelic|please|abeg|but|and|now|ok(?:ay)?|on|i (?:said|told you|want you)(?: to| that)?|(?:starting |as )?from (?:now(?: on)?|today|this moment)(?: on)?(?: wards?)?|"
           r"you(?: should| must| can| will|'?re to)?|just|always)\W+)*")
_SPEAK = r"(?:listen|answer|respond|reply|talk)"
NAME_ONLY = re.compile(_BEFORE + rf"(?:only {_SPEAK}(?:ing)?(?: to)?(?: me)?(?: back)?|{_SPEAK}(?: to)?(?: me)? only|(?:don'?t|do not|never|stop) {_SPEAK}(?:ing)?(?: to)?(?: me)?(?: back)?)\W+"
                       r"(?:when|if|unless|until|except(?: when| if)?)\W+(?:i|you hear me)\W+(?:say|call|mention|said|called)\W+(?:your name|the name|angelic|you)\b.*$", re.I)
NAME_FREE = re.compile(r"^\W*(?:(?:angelic|please|abeg|ok(?:ay)?)\W+)*(?:you (?:can|may|should)|i want you to)?\W*(?:listen|answer|respond|reply|talk)(?: to me| back)? (?:even )?without (?:me |my )?(?:saying |calling |using |hearing )?(?:your name|the name|angelic|my saying your name)\b.*$", re.I)

_CALL = r"(?:(?:always |specifically |even |first |keep |to )*(?:say|saying|mention|mentioning|call|calling|use|using|start with|begin with|add|include) (?:out )?(?:the |your |ur |you )?(?:(?:name|word)\b ?)?(?:(?:of )?angelic|by (?:your |the )?name)?)"
# the same said in other ways: "I don't need to mention Angelic before you listen to me", "listen to me even when I don't say your name"
NAME_NOT_NEEDED = re.compile(
    rf"\b(?:i|we)\b (?:really |also )?(?:do ?n[o']?t|do not|should ?n[o']?t|need ?n[o']?t|no longer|never|must ?n[o']?t)(?: have| need| want| wan| like| (?:be|being))*(?: to)? {_CALL}\W*(?:\w+ ){{0,3}}?(?:before|for you to|so (?:that )?you|to (?:get|make|have|talk|speak)|when|first|every|each|any ?more|again|all the time|always|$)|"
    rf"\b(?:listen|answer|respond|reply|talk|hear)\b[^.!?]{{0,30}}\b(?:even )?(?:if|when|without)\b (?:i |me |my )?(?:do ?n[o']?t |did ?n[o']?t |have ?n[o']?t |not )?{_CALL}|"
    rf"\bstop (?:needing|waiting for|expecting) (?:me to |your name|the name|angelic)", re.I)


def name_free(text: str) -> bool:
    """Do they want to be heard without his name?"""
    t = re.sub(r"\s+", " ", (text or "").replace("\u2019", "'")).strip()
    if NAME_ONLY.match(t) or t.endswith("?") or len(t) > 260 or re.match(r"\W*(?:why|do|did|does|what|how|when|if)\b", t, re.I):
        return False
    m = NAME_FREE.match(t) or NAME_NOT_NEEDED.search(t)
    return bool(m) and re.search(r"\b(?:angelic|name)\b", t, re.I) is not None and not re.search(r"\b(?:only|unless|until|don'?t) (?:listen|answer|respond|reply)|\bunless\b", t, re.I)


_ABOUT = re.compile(r"\b(?:tell|told|ask|asked|with|to|for|about|from|that|this|my|the|call(?:ed)?|named|like|and|use|using|show|make|made|build|built) angelic\b|"
                    r"\bangelic(?:'s| is| was| has| had| does| did| doesn'?t| didn'?t| can'?t| will| won'?t| just| said| says| keeps| never| always)\b", re.I)


def called(text: str) -> bool | None:
    """Is he being called by his name? True: it comes first or last, as one calls somebody. None: his name is only mentioned, or it stands in the
    middle of other talk. False: no name."""
    words = re.findall(r"[\w']+", (text or "").lower())
    at = [i for i, w in enumerate(words) if w in ("angelic", "angelic's")]
    if not at:
        return False
    if at[0] > 0 and _ABOUT.search(text) or re.match(r"\W*angelic(?:'s| is| was| has| does| did| doesn'?t| didn'?t| can'?t| won'?t| said| says| keeps| never| always)\b(?!.*\?\W*$)", text, re.I):
        return None
    greeting = all(re.fullmatch(r"hey|hi|hello|ok|okay|yo|oh|um+|uh+|please|abeg|oya|so|now|and|but|well|good|morning|afternoon|evening|night|thanks|thank|you|stop|wait|no|yes|listen|look|my|friend", w)
                   for w in words[:at[0]])
    return True if greeting or at[0] <= 1 or at[-1] == len(words) - 1 else None


def judge(text: str, how: str, since: float, others: float, command) -> bool | None:
    """True = said to him, False = not, None = can't tell from here.

    how: "name", "mic" (you pressed the button or answered him), "over" (you talked over him), "talk" (you two are talking) or "request".
    since: seconds since the two of you last spoke; others: seconds since another voice was heard; command: does it start like a request?"""
    t = (text or "").strip()
    by_name = called(t)
    if how in ("mic", "over") or by_name or how == "name" and by_name is False:        # (heard as his name, then written down differently)
        return True
    if NOT_YOU.match(t) or NAME_ONLY.match(t) or name_free(t):
        return True                                                    # (said to him: it is about him)
    if _OTHERS.match(t + " ") or _PHONE.match(t):
        return False
    if by_name is None:
        return None                                                    # talked about, perhaps to somebody else
    crowd = others < 25
    words = len(re.findall(r"[\w']+", t))
    if command(t):
        return None if crowd or words > 45 or since > 300 else True    # (out of nowhere: "open the door" is an order too)
    if _YOU.search(t) or t.endswith("?"):
        return True if since < 45 and not crowd and words <= 40 else None
    if words <= 4 and since < 25 and not crowd:
        return True                                                    # "the second one", "yes, that"
    return None


def question(text: str, last: str, since: float, others: float, asked: bool = False) -> list[dict]:
    """The unclear ones, for a small model."""
    return [{"role": "user", "content":
             "Angelic is a voice assistant on a laptop. Its microphone is always open and also picks up its owner talking to other people, on the phone, or to nobody, and speech that was misheard into nonsense.\n"
             + (f"Angelic is waiting for the answer to its question: \"{last[-300:]}\"\n" if asked else
                f"Angelic last said ({since:.0f} seconds ago): \"{last[-300:]}\"\n" if since < 900 else "The two haven't spoken for a long while.\n")
             + (f"Another person's voice was heard {others:.0f} seconds ago.\n" if others < 60 else "")
             + f"Now the owner said: \"{text[:400]}\"\n"
             "Was that meant for Angelic: a request a laptop assistant can do, a question to it, an answer or a remark to it that makes sense? Talk about Angelic to somebody else, orders for a "
             "person in the room (food, doors, children, phones) and text that makes no sense were not. Reply with one word: ANGELIC or OTHER."}]


def verdict(answer: str) -> bool | None:
    a = (answer or "").upper()
    return None if ("ANGELIC" in a) == ("OTHER" in a) else "ANGELIC" in a
