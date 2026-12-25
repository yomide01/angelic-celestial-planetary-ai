"""What was really said: small repairs to what speech-to-text wrote, for a Nigerian accent and for the owner's own names and corrections.

Quick speech comes out as made-up initials: "Junior, are you there?" ("ah-yu-deh") was written as "Junior, AIDI" and "Junior, ASTDA", "my name is
Ayomide" as "my name is IMD". Only things nobody would say are changed, and a pair the owner corrected ("I said X, but you wrote Y") is remembered.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import re

from .config import DATA

log = logging.getLogger("junior.listen")
FILE = DATA / "heard.json"
names: list[str] = []                   # the owner's own name first, then people they told him about (set by the app; stays on this laptop)
_pairs: dict[str, str] | None = None

# initials that sound like "are you there": A, a gliding sound, T or D, perhaps a last vowel. Real ones are left alone
_THERE = r"(?:A[IYUESRAH]{0,3}[TD]{1,2}[AEIYH]{0,2}|AYT|IUD[AE]?|R\.?U\.?D\.?E?)"
_REAL = {"AT", "AD", "ADA", "AIDS", "AID", "ATE", "ADD", "AIDE", "ADHD", "AUDI", "AUD"}
_AFTER_NAME = re.compile(rf"\b(Junior)\b[\s,.!?]*\b({_THERE})\b(?!\s+Junior)(?P<end>[?.!]*)")
_ALONE = re.compile(rf"^\W*({_THERE})\b(?P<rest>[,.!?]*\s+(?:talk|speak|answer|reply|come|please|can|do you|hello|I)\b.*|\W*)$", re.S)
_CUE = re.compile(r"\b((?i:(?:my|his|her|the) (?:full |real |first |own )?name is(?: not)?|call me|I am called|they call me|this is|I'm|I am))\s+((?:[A-Z][\w.'-]*)(?:\s+[A-Z]?[\w'-]+)?)")
_TAUGHT = re.compile(r"\b(?:I said|I'm saying|I meant|it's|when I say)\s+[\"'“]?(?P<x>[\w' .]{2,40}?)[\"'”?]?\s*[,.;]?\s*(?:but |and |not |then )*(?:you|junior|he)\s+(?:said|heard|wrote|write|hear|typed|put|say)\s+[\"'“]?(?P<y>[\w.' ]{2,30}?)[\"'”]?(?=[,.!?]|$)", re.I)


def _load() -> dict[str, str]:
    global _pairs
    if _pairs is None:
        try:
            _pairs = {str(k): str(v) for k, v in json.loads(FILE.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            _pairs = {}
    return _pairs


def bones(word: str) -> str:
    """How a word sounds without its vowels, as this accent has it: "Ayomide" and "IMD" are both "md"."""
    w = re.sub(r"[^a-z]", "", word.lower())
    for a, b in (("th", "t"), ("ph", "f"), ("ck", "k"), ("sh", "s"), ("ch", "s"), ("gb", "b"), ("kp", "p"), ("c", "k"), ("q", "k"), ("z", "s"), ("v", "f"), ("j", "g")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouywh]", "", w))


def _name_like(said: str, after_cue: bool) -> str:
    """The known name that was probably said, or ""."""
    low = re.sub(r"[^a-z]", "", said.lower())
    for n in names:
        if low == n.lower():
            return ""
        same = len(bones(n)) >= 2 and bones(said) == bones(n)
        near = difflib.SequenceMatcher(None, low, n.lower()).ratio()
        if after_cue and same and (said.isupper() or near >= 0.72) or same and len(low) >= 5 and near >= 0.72:
            return n
    return ""


def fix(text: str) -> str:
    """The same text with what was surely misheard put right."""
    if not text:
        return text
    for wrong, right in _load().items():
        text = re.sub(rf"(?<!\w){re.escape(wrong)}(?!\w)", lambda m, r=right: r, text)

    def there(m):
        return m[0] if m[2] in _REAL else f"{m[1]}, are you there" + ("." if m["end"] == "." and m.end() < len(text) else "?" if m.end() == len(text) or m["end"] else "")
    text = _AFTER_NAME.sub(there, text)
    m = _ALONE.match(text)
    if m and m[1] not in _REAL:
        rest = m["rest"].strip(" ,.!?")
        text = "Are you there?" + (f" {rest[0].upper()}{rest[1:]}" + ("" if rest[-1] in ".!?" else ".") if rest else "")

    def cue(m):
        first = m[2].split()[0].strip(".'-") if m[2] else ""
        n = _name_like(first, True) or (_name_like(m[2].replace(" ", ""), True) if " " in m[2] else "")
        if not n:
            return m[0]
        return f"{m[1]} {n}" + ("" if " " in m[2] and not _name_like(first, True) else m[2][len(m[2].split()[0]):])
    text = _CUE.sub(cue, text)
    if names:                           # "Ayomede", "Adewalle": nearly right anywhere
        text = re.sub(r"\b[A-Z][a-z]{4,}\b", lambda m: _name_like(m[0], False) or m[0], text)
    return text


def learn(text: str) -> tuple[str, str] | None:
    """"I said are you there, but you said AIDI": remembered as (wrong, right). Only for words that aren't ordinary ones."""
    m = _TAUGHT.search(text or "")
    if not m:
        return None
    right, wrong = (m[g].strip(" .'") for g in ("x", "y"))
    right = re.sub(r"^junior\W+(?=\w)", "", right, flags=re.I)
    if not right or right.lower() == wrong.lower() or len(wrong.split()) > 3 or not re.search(r"[A-Z]", wrong) or wrong in _REAL or wrong.lower() in ("i", "junior", "it", "that", "this") \
            or re.search(r"[A-Z]{2,}", right) and right not in names:            # (a right side that is initials too was misheard itself)
        return None
    pairs = _load()
    pairs[wrong] = right
    while len(pairs) > 200:
        pairs.pop(next(iter(pairs)))
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(pairs, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, FILE)
    log.info("learned how you say something (%d corrections)", len(pairs))
    return wrong, right
