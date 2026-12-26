"""The WHOLE instruction: not only what to do, but how, what not to do, and what you already told him.

"Keep guard, but make no noise, just take their picture" is one order with three parts. Fast shortcuts and weaker models tend to hear the first
part only. Everything here answers one of these questions, in one place for every tool and for live mode:

  how(text)            the conditions in a request ("without...", "don't...", "only...", "using Edge"): each one is part of the job
  again(...)           he is asked the same once more, or told that it didn't work: then the same way again is no answer
  about_him(text)      an instruction about how HE works; agreeing to it isn't doing it
  refuses(text)        "I can't do that", said before anything was tried
  guard_quiet(...)     guarding with or without noise: this request first, then the newest rule about it
"""
from __future__ import annotations

import json
import re
import time

_VERB = r"(?!worry\b|mind\b|forget\b|know\b|think\b|understand\b|see\b|care\b|have\b|need\b|want\b)[a-z]+"
_HOW = re.compile(
    rf"\bwithout\s+[^,.;!?\n]{{2,80}}|\b(?:don'?t|do not|never|not to|avoid|must ?n[o']?t|should ?n[o']?t)\s+(?:ever\s+|even\s+)?{_VERB}[^,.;!?\n]{{0,80}}|"
    r"\b(?:quietly|silently|secretly|by hand|by yourself|by itself|on your own)\b|\bno (?:noise|sounds?|siren|talking|music|text|pictures?|images?|code)\b|"
    r"\b(?:instead of|rather than|except(?: for)?|but not|not (?:with|in|using|on|by|from|the))\s+[^,.;!?\n]{2,60}|"
    r"\b(?:using|with|in|via|through) (?:the |my |your )?(?:(?:microsoft |ms |google )?(?:edge|chrome|firefox|brave|word ?pad|word|excel|note ?pad(?:\+\+)?|paint|vs ?code|browser|terminal|power ?shell|mt5|metatrader|trading ?view|pdf|photos|vlc)|mouse|keyboard|camera)\b|"
    r"\b(?:only|just)\s+(?:take|use|tell|show|report|answer|say|give|write|do|the|one|two|three|when|if|until|after)\b[^,.;!?\n]{0,80}", re.I)


def how(text: str) -> list[str]:
    """The conditions in a request, in their own words (at most 5)."""
    t = (text or "").replace("’", "'")[:1500]
    return list(dict.fromkeys(m.group(0).strip() for m in _HOW.finditer(t)))[:5]


def binding(text: str) -> list[str]:
    """Those of them that forbid or limit something: worth a second look before he says it's done."""
    return [h for h in how(text) if not re.match(r"(?:using|with|in|via|through|by)\b", h, re.I)]


# ── said before ──
_COMPLAINT = re.compile(
    r"\b(?:i (?:just |already |have )?(?:said|told (?:you|u)|asked (?:you|u))|(?:that'?s|this is|it'?s) (?:not|wrong)\b|not what i (?:said|asked|meant|want)|you (?:did ?n[o']?t|have ?n[o']?t|are ?n[o']?t|still|keep|kept|failed)\b|"
    r"(?:is|are|was|does|do|did|has|have)(?: ?n[o']?t| not) (?:work|open|show|respond|load|play|happen|do(?:ing|ne)?|chang|sav|right|correct|there)\w*|still (?:not|is ?n[o']?t|does ?n[o']?t|did ?n[o']?t|can'?t|the same|wrong|using)|"
    r"nothing (?:happened|changed|opened)|(?:try|do it) (?:again|another way|differently)|same (?:thing|mistake|error|problem) again)", re.I)
_SMALL = frozenset("the and for you your please angelic now can could will would that this with from have has had was were are not don didn doesn isn just again said told asked want need".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", (text or "").lower()) if w not in _SMALL}


def alike(a: str, b: str) -> bool:
    x, y = _words(a), _words(b)
    return min(len(x), len(y)) >= 4 and len(x & y) >= 0.8 * max(len(x), len(y))


def again(text: str, tasks: list[dict], actions, now: float | None = None) -> str:
    """What to tell the model when this was asked before, or the last result was no good. tasks: newest first, without this one."""
    now = now or time.time()
    fresh = [t for t in tasks if t and now - float(t.get("created") or t.get("started") or t.get("updated") or 0) < 1800][:4]
    before = next((t for t in fresh if alike(text, t.get("request") or "")), None)
    if before is None and fresh and _COMPLAINT.search((text or "").replace("’", "'")) and not re.match(r"\W*(?:what|when|who) ", text or "", re.I):
        before = fresh[0]
    if before is None:
        return ""
    did = []
    for a in actions(before["id"]):
        if a.get("tool") in ("step", "plan", "ask_user", "use_tools"):
            continue
        try:
            args = json.dumps({k: str(v)[:60] for k, v in json.loads(a.get("args") or "{}").items()}, ensure_ascii=False)
        except (ValueError, AttributeError):
            args = ""
        did.append(f"{a['tool']} {args[:140]} -> {a.get('status')}")
    return ("They are coming back to an earlier request (\"" + re.sub(r"\s+", " ", before.get("request") or "")[:200] + "\"), so the last result did not satisfy them. "
            + ("What was done then: " + "; ".join(did[-6:]) + ". " if did else "No tool was used then: nothing was really done. ")
            + "Work out what was wrong with that. Do not simply do the same again: check what really happened, then use another tool, program or way, and say briefly what is different now.")


# ── agreed, and nothing changed ──
_ABOUT_HIM = re.compile(
    r"\b(?:you (?:do ?n[o']?t|should(?: ?n[o']?t)?|must(?: ?n[o']?t)?|can(?:'?t| ?not)?|may|need(?: ?n[o']?t)?|have|are) (?:not |to |only |always |never |just |no longer )*(?:need |have |allowed |supposed )?(?:to )?"
    r"(?:speak|talk|listen|answer|respond|reply|say|tell|ask|wait|make|use|open|show|call|warn|ring|sound|report|wake|interrupt|greet|read|keep|do|stop)\b|"
    r"\bi (?:do ?n[o']?t|should ?n[o']?t|no longer|need ?n[o']?t) (?:have to|need to|want to|want you to|need you to|must|like (?:it )?when you|wan)\b|"
    r"\b(?:from now on|next time|every ?time|each time|whenever|any ?time|when) (?:i|you|we|someone|somebody|anyone)\b|\bfrom now on\b|"
    r"\b(?:stop|quit|no more) (?:saying|telling|asking|calling|using|opening|speaking|talking|making|being|repeating|interrupting)\b|\bbe (?:more|less|quieter|quiet|shorter|brief|louder|faster)\b)", re.I)
_AGREES = re.compile(r"^\W*(?:(?:yes|sure|okay|ok|alright|all right|right|very well|certainly|of course|absolutely|understood|noted|got it|will do|as you wish|my apologies|i apologi[sz]e|sorry)\b[\s,.!]*(?:sir|ma'?am|ma|boss|\w+)?[\s,.!]*)?"
                     r".{0,60}?(?:\b(?:understood|noted|got it|will do|as you wish)\b|\bi(?:'ll| will| shall| won'?t| will not| understand)\b|\byou (?:do ?n[o']?t|no longer) (?:need|have) to\b|\bfrom now on\b)", re.I | re.S)


def about_him(text: str) -> bool:
    """Is this about how he works or behaves (not a question, not a one-off job)?"""
    t = (text or "").replace("’", "'").strip()
    return bool(t) and not t.endswith("?") and not re.match(r"\W*(?:angelic\W+)?(?:why|what|how|who|where|when did|did|do|does|is|are|can|could)\b", t, re.I) and _ABOUT_HIM.search(t) is not None


def only_agreed(request: str, answer: str, acted: bool, ruled: bool) -> bool:
    """He said "understood" to an instruction about himself, and nothing was changed or kept: by the next request it is forgotten."""
    return not acted and not ruled and about_him(request) and _AGREES.search((answer or "").replace("’", "'")) is not None


_NEEDS_DOING = re.compile(r"\b(?:voice|louder|volume|accent|english|call me|name|brain|model|light|dark|theme|remind\w*|alarm|wake|every (?:day|morning|evening|night|hour|week)|daily|open|start|play|send|close|show|check|watch|orb|size|bigger|smaller|faster|slower|guard|stop (?:it|that|the))\b", re.I)


def just_a_rule(text: str, rule: str) -> bool:
    """Only an instruction for later, wholly kept, with nothing to set or to do now."""
    return bool(rule) and about_him(text) and not _NEEDS_DOING.search(text) and len(_words(rule)) >= 0.75 * len(_words(text))


# ── "I can't" ──
_CANT = re.compile(r"\b(?:i(?:'m| am)(?: afraid i)?(?: just)? (?:can'?t|cannot|unable to|not able to|not (?:capable|equipped))|i (?:can'?t|cannot|can not|am unable|don'?t have (?:the |a |any )?(?:ability|access|means|way|tools?|function)\w*)|"
                   r"(?:that|this|it)(?:'s| is) (?:beyond|outside|not something i|something i (?:can'?t|cannot)))\b(?P<rest>[^.!?]{0,90})", re.I)
_FAIR = re.compile(r"^\W*(?:to )?(?:quite |really |clearly |fully )?(?:see|hear|read|find|make (?:that |it |this )?out|tell|recall|remember|understand|catch|be sure|promise|say|confirm)\b|"
                   r"passwords?|\bpin\b|\bcodes?\b|card number|\btrades?\b|\border\b|\bbuy|\bsell|hidden|private|painted|financial advice|\bmoney\b", re.I)


def refuses(answer: str) -> bool:
    """A refusal that isn't one of the few rightful ones (passwords, trades, private windows, or simply not having heard)."""
    m = _CANT.search((answer or "").replace("’", "'"))
    return bool(m) and not _FAIR.search(m["rest"] or "")


CHART_WORK = re.compile(r"\b(?:analy[sz]e|analysis|draw|mark|plot|sketch)\b[^.?!\n]{0,60}\b(?:charts?|markets?|set ?ups?|trend ?lines?|zones?|levels?|support|resistance|gold|xau\w*|(?:eur|gbp|aud|nzd|usd|btc|eth)\w{0,4}|nasdaq|metatrader|mt5|trading ?view|entry|order blocks?)\b", re.I)


# ── guarding with or without noise ──
_LOUD = r"(?:nois\w*|sounds?|siren|alarm\w*|loud\w*|shout\w*|scream\w*|speak\w*|talk\w*|say(?:ing)? (?:anything|a word)|warn\w*|ring\w*|wak(?:e|ing) me)"
_NO_NOISE = re.compile(rf"\b(?:no|without|don'?t|do not|never|avoid|not)\b(?: (?:any|a|the|to|make|making|use|sound|ring|ever|even|your|my|raise|play|need|much|produce)){{0,4}} {_LOUD}\b", re.I)
_SILENT = re.compile(r"\b(?:quiet(?:ly)?|silent(?:ly)?|secretly|discreet(?:ly)?|muted?|noiseless(?:ly)?)\b", re.I)
_GUARD = re.compile(r"\b(?:guard\w*|keep(?:ing)? (?:an? )?(?:watch|eye)|watch(?:ing)? (?:over )?(?:my|the|this)|intruder|stranger|sleep(?:ing)?|cctv)\b", re.I)


def noise(text: str) -> bool | None:
    """True = with noise, False = without, None = nothing said about it."""
    t = (text or "").replace("’", "'")
    if _NO_NOISE.search(t):
        return False
    if re.search(r"\b(?:sound|ring|raise|set off|siren|alarm|loud\w*|scream|shout|make noise|wake me)\b", t, re.I):
        return True
    return False if _SILENT.search(t) else None


def guard_quiet(asked: bool | None = None, since: float = 0.0) -> bool:
    """Shall the guard keep quiet? asked: what was said when it began (at `since`); a rule given after that counts more, an older one less."""
    from . import lessons
    for it in reversed(lessons._load()):
        loud = noise(it.get("text") or "") if _GUARD.search(it.get("text") or "") else None
        if loud is not None:
            if asked is not None and float(it.get("at") or 0) <= since:
                break
            return not loud
    return bool(asked)
