"""Orders about Angelic's own body: "go to a corner, stay put and meditate for 2 hours before you can move freely".

He understands these himself, without a model: a place, a pose, whether he has to stay, and for how long. The character keeps an order until
its time is up or the user lets him go; his body goes back to it after everything else it does (hud/body.py). Every part of the sentence has
to be about him, else it isn't an order and a brain gets it.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from .core import when

POSES = {"sit": "sitting", "read": "sitting and reading", "meditate": "meditating", "sleep": "sleeping", "lean": "leaning back"}

_LEAD = (r"(?:(?:hey|hi|ok(?:ay)?|please|pls|angelic|now|can (?:you|u)|could you|will you|abeg|oya|just|you can|i (?:said|say|told you to|meant?)|i (?:want|need) (?:you|u) to|"
         r"i'?d like you to|you (?:should|must|have to)|no+|so|and|then|but|go ahead and|let'?s|bro|better|you|go(?: on)? and|also|again|for me)\b[\s,.!:-]*)*")
_MOVING = r"(?:mov(?:e|ing)|fly(?:ing)?|float(?:ing)?|walk(?:ing)?|roam(?:ing)?|wander(?:ing)?|leav(?:e|ing)|stand(?:ing)? up|get(?:ting)? up|go(?:ing)? anywhere|fidget(?:ing)?)"
_SPOT = r"(?:(?:in |at |on |to )?(?:one|the same|that|this|a|your) (?:single )?(?:place|spot|position))"
_STAY = (rf"(?:stay|remain|keep|be|stand|stick|hold|wait)(?: (?:still|put|there|here|in place|where (?:you|u) are|like (?:that|this)|that way|{_SPOT}))+|(?:do not|don'?t|dont|never|no|no more|stop|quit|without)(?: you)? {_MOVING}"
         rf"(?: (?:around|about|at all|anywhere|again|away|from (?:there|here|that (?:place|spot|corner))|(?:or|and) {_MOVING}))*|freeze|hold still")
_SIT = r"(?:(?:stay |keep |remain |be |go )?(?:sit(?:ting)?|seated)(?: down)?(?: (?:still|there|here|put|quietly))*|(?:take|have) a seat)"
_READ = r"(?:(?:pretend(?:ing)? to )?read(?:ing)?(?: (?:a|your|some) (?:book|pdf|newspaper|magazine|novel))?(?: (?:from|on|off) (?:the|my) screen)?)"
_MEDITATE = r"(?:(?:keep |keep on |stay |start |continue |be |do (?:some )?)?meditat(?:e|ing|ion))"
_SLEEP = r"(?:(?:go to |go |take a |have a )?(?:sleep(?:ing)?|nap)|lie down|doze off)"
_LEAN = r"(?:lean(?:ing)?(?: back)?)"
_VERB = (r"(?:(?:go|move|fly|float|walk|get|come|return|head|stay|stand|be|remain|wait|park|hang|settle|sit)(?: your ?self)?(?: (?:back|over|down|up|straight|right(?= (?:to|in|at|on))|again|out|off|there))*)")
_SIDE = (r"(?P<where>(?:(?:top|bottom|upper|lower|far|other|opposite) ?)*(?:(?:left|right)(?:[- ]hand)? ?)?(?:corner|side|edge)|(?:bottom |top )?(?:left|right|middle|cent(?:re|er))|top|bottom)")
_PLACE = rf"(?:(?P<verb>{_VERB}) )?(?P<prep>(?:to|in|into|inside|at|on|near|by|towards?) )?(?:(?:a|an|the|your|my|one|that|this|any|some) )?{_SIDE}(?: (?:of|on|in) (?:the|my) (?:screen|desktop|laptop|display|monitor))?"
_CLAUSE = re.compile(rf"(?:(?P<stay>{_STAY})|(?P<sit>{_SIT})|(?P<meditate>{_MEDITATE})|(?P<read>{_READ})|(?P<sleep>{_SLEEP})|(?P<lean>{_LEAN})|(?P<place>{_PLACE}))(?=[\s,.;!?&]|$)", re.I)
_GAP = re.compile(r"(?:[\s,.;!?&:-]|\b(?:and|then|while|but|also|just|please|now|ok(?:ay)?|angelic|lol|you|go(?= and\b)|again|for me|with|by|o+|sha|abeg|there)\b)*", re.I)

_AMOUNT = rf"(?:\b(?:about|at least|exactly|like|around|up to|another|the next|next|whole|full|a|an|half|and|\d+(?:\.\d+)?|{when._ONE}|{'|'.join(when.TENS)})(?:\s+|(?<=\d)))+(?:{when._UNIT})\b(?:\s+and\s+(?:a half|half))?"
_FOR = re.compile(rf"\b(?:for |in )?({_AMOUNT})", re.I)
_FOREVER = re.compile(r"\b(?:(?:until|till|unless|til) (?:i|we) (?:say|tell|call|come|ask|let|need|wake|get|return|want)\b[^,.;]*|until further notice|forever|all day(?: long)?|(?:for )?(?:the )?rest of the day)", re.I)
_UNTIL = re.compile(r"\b(?:until|till|til) ((?:at )?\d[\w:. ]{0,12}?(?:am|pm)?|noon|midnight)(?=[,.;!?]|$| (?:and|before|then)\b)", re.I)
# "...before you can stand or move freely", "and after that you can move": what comes afterwards, no part of the order
_AFTER = re.compile(r"[\s,.;]*\b(?:and |then |only )*(?:before|after(?: that| which)?|then|until)?,? ?(?:you|u) (?:can|may|could|are allowed to|are free to|will be free to)\b.*$|[\s,.;]*\b(?:and )?(?:until|till) then\b.*$|"
                    r"[\s,.;]*\bbefore (?:standing|moving|flying|getting|you (?:stand|move|fly|get))\b.*$", re.I)

FREE = re.compile(rf"^\W*{_LEAD}(?:(?:(?:you|u) (?:can|may|are (?:allowed|free) to) (?:now )?)?(?:move|fly|walk|roam|float)(?: (?:and|or) (?:move|fly|walk|roam|float))*(?: (?:around|about))?(?: (?:freely|free|again|now|anywhere|wherever you (?:want|like)))+|"
                  r"(?:you|u) (?:can|may|are (?:allowed|free) to) (?:now )?(?:stand(?: up)?|get up|move|fly|walk|roam|float)(?: (?:and|or) (?:stand|move|fly|walk|roam|float)(?: up)?)*(?: (?:around|about|freely|free|again|now))*|"
                  r"(?:stop|quit|enough|no more|that'?s enough)(?: of)? (?:meditat(?:ing|ion)|sitting|sleeping|leaning|reading)|(?:you'?re|you are|u are) free(?: (?:now|again|to go))*|be free|i release you|at ease|stand(?: up)?|get up|wake up)"
                  r"(?:\W+(?:please|now|angelic|abeg|again))*\W*$", re.I)
LEFT = re.compile(rf"^\W*{_LEAD}(?:how (?:long|much (?:time|longer)|many (?:more )?(?:minutes|hours))(?: (?:is|do you have|have you got|more|will you (?:stay|be) (?:there|like that|here)))?(?: (?:left|more|remaining|to go))*|"
                  r"are (?:you|u) (?:still )?(?:meditating|sitting|there|in (?:the|your|a) corner|staying put|free))\W*$", re.I)
OBJECT = re.compile(r"^\W*(?:(?:no+|but|angelic|nah|wtf|idiot|liar)\W+)*(?:(?:you'?re|you are|u are|ur|you) (?:not|lying|a liar|still (?:moving|flying|there|standing|floating))\b.{0,40}|you (?:did not|didn'?t|never|have not|haven'?t|keep|kept)\b.{0,40}|"
                    r"(?:that'?s|that is|it'?s) (?:not true|a lie|false)|liar|stop lying|(?:(?:please|then|just|so|now) )*do (?:it|that|as i say|what i (?:said|told you|asked))(?: (?:now|then|please|again))*|(?:please )?obey(?: me)?|"
                    r"why (?:are|did) you (?:still |not |n't )?(?:moving|flying|move|fly|obeying|stand(?:ing)?)(?: (?:around|up|away))?|why (?:aren'?t|didn'?t) you\b.{0,40})\W*$", re.I)

# "I'm in the corner, staying put", "I'm on high alert": something he says he does with his body or his eyes
_POSING = re.compile(r"\bi(?:'|\u2019)?(?:m| am) (?:now |already |back |still |just |right )*(?:in (?:the|a|my) (?:\w+ )?corner|sitting|seated|meditating|staying (?:put|still|here)|standing guard|on (?:high )?alert|turning (?:back )?(?:in)?to|"
                     r"moving to|flying|watching (?:over|the door|for)|keeping (?:watch|an eye))\b|^\W*(?:sitting|staying (?:put|still)|meditating|turning (?:back )?(?:in)?to|going to (?:the|a) corner|moving to (?:the|a) corner)\b|"
                     r"\bi(?:'|\u2019)?(?:ll| will) (?:stay (?:put|right|here|there|still|in)|keep (?:watch|an eye|meditating|sitting)|alert you|warn you|wake you|make a \w*\s?\w*\s?noise|sound (?:the|an) alarm|notify you)", re.I)


@dataclass
class Order:
    place: str = ""             # corner, top left corner, left, middle...; "" where he is
    pose: str = ""              # one of POSES; "" as he likes
    stay: bool = False          # he was told to stay, not only to go or sit
    seconds: float | None = None
    forever: bool = False       # "until I say so"


def _place(words: str) -> str:
    w = re.sub(r"[- ]hand|\bedge\b|\bside\b", " ", words.lower()).replace("upper", "top").replace("lower", "bottom").replace("centre", "middle").replace("center", "middle").replace("opposite", "other").replace("far", "other")
    return " ".join(x for x in ("other", "top", "bottom", "left", "right", "middle", "corner") if re.search(rf"\b{x}\b", w))


def _parse(t: str, now=None) -> Order | None:
    o = Order()
    t = _AFTER.sub("", t)
    m = _FOREVER.search(t)
    if m:
        o.forever = o.stay = True
        t = t[:m.start()] + " " + t[m.end():]
    m = _UNTIL.search(t)
    if m:
        try:
            at = when.parse("at " + m.group(1).removeprefix("at "), now)
        except ValueError:
            return None
        o.seconds, o.stay = (at - (now or when.datetime.now())).total_seconds(), True
        t = t[:m.start()] + " " + t[m.end():]
    m = _FOR.search(t)
    if m:
        o.seconds = when.duration(re.sub(r"\b(?:about|at least|exactly|like|around|up to|another|the next|next|whole|full)\s+", "", m.group(1), flags=re.I))
        if not o.seconds:
            return None
        o.stay = True
        t = t[:m.start()] + " " + t[m.end():]
    t = re.sub(rf"^\W*{_LEAD}", "", t, flags=re.I)
    at, parts = 0, 0
    while True:
        at = _GAP.match(t, at).end()
        if at >= len(t):
            break
        m = _CLAUSE.match(t, at)
        if not m:
            return None
        kind = next(k for k in ("stay", "sit", "meditate", "read", "sleep", "lean", "place") if m.group(k))
        if kind == "stay":
            o.stay = True
        elif kind == "place":
            if not m.group("verb") and "corner" not in m.group("where").lower() and not (parts and m.group("prep")):
                return None                                    # "left" alone could be anything
            o.place = _place(m.group("where"))
            if re.match(r"sit\b", m.group("verb") or "", re.I):
                o.pose = o.pose or "sit"
            o.stay = o.stay or bool(re.match(r"(?:stay|stand|remain|wait|be)\b", m.group("verb") or "", re.I))
        elif not (kind == "sit" and o.pose == "read"):
            o.pose = kind
        parts += 1
        at = m.end()
    if not parts or o.pose in ("read", "sleep") and parts == 1 and not (o.pose == "read" and o.place):
        return None                                            # "read a pdf" and "sleep" alone are other requests
    return o


_WORDS = ("angel", "corner", "meditate", "meditating", "stay", "still", "sitting", "figure", "character", "yourself", "stand", "freely", "change", "turn", "transform", "stretch", "dance", "freeze")
_KNOWN = {"say", "stop", "start", "state", "store", "story", "study", "steal", "style", "steel", "till", "skill", "chance", "burn", "torn", "angle", "angles", "corners", "storey", "stays", "tray", "stray", "hill", "fill", "still", "charge",
          "changes", "changed", "exchange", "sand", "stands", "standard", "brand", "setting", "settings", "dancer", "enhance", "train", "rung", "stage", "corned", "corer", "characters", "figures", "turns"}


def tidy(text: str) -> str:
    """The words he was surely meant to get: "change tp an angel", "turn back to the hub" (the orb, misheard)."""
    t = re.sub(r"\b(?:tp|ot|t0)\b", "to", text or "", flags=re.I)
    t = re.sub(r"\bteh\b", "the", t, flags=re.I)
    t = re.sub(r"\b((?:turn|change|transform|go) (?:\w+ ){0,3}?(?:in)?to (?:the |an? |your )?)(?:hub|orbit|urb|herb|oub|arb|orbs?)\b", r"\1orb", t, flags=re.I)

    t = re.sub(r"\b(?:trun|tunr|tern|truns)\b", "turn", t, flags=re.I)

    def fix(m):
        w = m.group(0)
        if len(w) < 4 or w.lower() in _WORDS or w.lower() in _KNOWN:
            return w
        near = difflib.get_close_matches(w.lower(), _WORDS, 1, 0.83)
        return near[0] if near else w
    return re.sub(r"[A-Za-z]+", fix, t)


def parse(text: str, now=None) -> Order | None:
    text = (text or "").replace("\u2019", "'").strip()
    return _parse(text, now) if 0 < len(text) <= 200 else None


def poses(answer: str) -> bool:
    """Does this reply say that he is doing something with his body, or keeping watch?"""
    return bool(_POSING.search(answer or "")) and not re.search(r"\b(?:can(?:'|\u2019)?t|cannot|unable|not able)\b", answer or "", re.I)
