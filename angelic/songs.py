"""Asked to sing: he writes the words and really sings, straight away.

Models handled this badly by themselves: twice one answered "I've sung a special Christmas song for Eunice" without having sung a note.
So the request goes a fixed way: a model writes only the words (`write`), and the singing is done here, whatever it says.

"Like Rema": the rhythm, the pace and the way of phrasing that artist is known for (`LIKE`), with new words and Angelic's own voice. A real
person's voice isn't copied, and he says so once.
"""
from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("angelic.songs")

_LEAD = r"^\W*(?:(?:angelic|jnr|hey|ok(?:ay)?|oya|abeg|pls|plz|please|biko|now|so|then|and|but|you know what|um+|uh+|can (?:you|u)|could you|would you|will you|i want you to|i need you to|i said(?: you should)?|just|kindly|go ahead and)\b\W*)*"
_SING = re.compile(_LEAD + r"(?:(?:sing|rap|freestyle|serenade|beat ?box)\b.*|"
                   r"(?:compose|write|make|create|give|do) (?:me |us |him |her |them |my [\w ]{2,30}? )?(?:a|an|another|one|some)? ?[\w' -]{0,40}\b(?:song|rap|freestyle|lullaby|jingle|tune)\b.*\b(?:sing|rap|perform)\b.*|"
                   r"(?:record|produce|make|create|compose|drop|do|give) (?:me |us |him |her |them |my [\w ]{2,30}? )?(?:a|an|another|one|some) (?:(?!(?:for|about|of|with|on|in|that|to|from)\b)[\w'-]+ ){0,5}?(?:song|lullaby|jingle|anthem|(?:drill|phonk|afrobeats?|amapiano|gospel|hip ?hop|trap|rap|highlife|reggae) (?:track|tune|banger|beat))\b(?! ?(?:list|book|player|file|app|website|site|folder|quiz|game|lyrics|title|name|idea|video)).*|"
                   r"(?:give|do) (?:me |us |him |her )?(?:a|an|another|one|some) (?:[\w-]+ ){0,3}(?:freestyle|rap|beatbox)\b.*|(?:let me|let us|let's) hear (?:you|u) (?:sing|rap)\b.*)$", re.I | re.S)
_DIDNT = re.compile(_LEAD + r"(?:no\W+)?(?:you|u) (?:did ?n[o']?t|did not|didnt|never|have ?n[o']?t|have not|are not|aren'?t|were not) (?:even |really |actually )?(?:sing|sang|sung|rap|rapped|singing|rapping|sing anything)\b.*$", re.I)
# a recorded song, the words on paper, or a job with more in it: not this
_NOT = re.compile(r"\b(?:sing along|lyrics? video|on youtube|on spotify|the lyrics|karaoke|national anthem)\b|\b(?:and|then) (?:then )?(?:open|send|play|search|email|post|upload|record|save|tell|show|write)\b", re.I)
_REAL = re.compile(r"\bsing\b(?: me| us)? (?P<song>.{2,40}?) by (?P<who>[\w .'&-]{2,30})\W*$", re.I)              # "sing Calm Down by Rema": the real song

# what each artist's songs are like: (style, delivery, what differs from that style, what to write like)
_A, _AP, _RNB, _HH, _G, _HL, _B, _P, _RG, _T, _D = "afrobeats", "afro-amapiano", "rnb", "hiphop", "gospel", "highlife", "ballad", "pop", "reggae", "trap", "drill"
LIKE: dict[str, tuple[str, str, dict, str]] = {
    "rema": (_A, "sing", dict(bpm=100, key=3, runs=.6, scoop=.65), "playful, sweet and a little strange; short melodic lines, soft repeated syllables, love and confidence"),
    "burna boy": (_A, "sing", dict(bpm=98, key=-3, runs=.2, fall=2.2, late=.024), "deep, proud and streetwise; pidgin and English mixed, struggle, victory, big simple hook"),
    "wizkid": (_A, "sing", dict(bpm=96, key=1, late=.028, vib=.18), "relaxed and smooth, few words, much space, romance and good life, a hook of three or four words"),
    "davido": (_AP, "sing", dict(bpm=112, key=-1, choir="choir", runs=.1), "loud, happy party song, call and answer, money, love and friends, a chant for a hook"),
    "asake": (_AP, "sing", dict(bpm=113, key=0, choir="choir", scoop=.6), "crowd chant like a street choir, fast short phrases, gratitude and hustle, some Yoruba words"),
    "tems": (_RNB, "sing", dict(bpm=78, key=-2, runs=.5, vib=.5), "slow, honest and moody; long held notes, inner strength, few words"),
    "ayra starr": (_A, "sing", dict(bpm=106, key=4), "young, bold and confident, catchy hook, self-belief"),
    "omah lay": (_A, "sing", dict(bpm=95, key=2, late=.03, scoop=.6), "soft, intimate and a bit sad, late night thoughts, simple words"),
    "fireboy": (_A, "sing", dict(bpm=100, key=2, vib=.42), "tender love song, clear melody, romantic pictures"),
    "olamide": (_HH, "auto", dict(bpm=96), "Lagos street rap with a sung hook, Yoruba and pidgin punchlines, humour"),
    "phyno": (_HH, "rap", dict(bpm=92, key=-2), "hard, rhythmic rap with some Igbo words, pride and hustle"),
    "kizz daniel": (_A, "sing", dict(bpm=108, key=1), "funny, catchy love song with a very simple hook everyone can shout"),
    "tiwa savage": (_A, "sing", dict(bpm=102, key=3, runs=.55, vib=.4), "elegant, grown-up love song, smooth runs"),
    "simi": (_HL, "sing", dict(bpm=100, key=4, vib=.2), "light, sweet and clear, everyday love, some Yoruba words"),
    "adekunle gold": (_HL, "sing", dict(bpm=104, key=1), "warm storytelling, love and gratitude"),
    "yemi alade": (_A, "sing", dict(bpm=114, key=3), "high energy dance song, call and answer"),
    "flavour": (_HL, "sing", dict(bpm=118, key=1, vib=.4), "joyful Igbo highlife, wedding dance, love, some Igbo words"),
    "fela": (_A, "sing", dict(bpm=108, key=-3, choir="choir"), "long groove, pidgin, sharp words about society, choir answers each line"),
    "sunny ade": (_HL, "sing", dict(bpm=108, key=-1), "calm juju praise singing, Yoruba proverbs, blessings"),
    "sinach": (_G, "sing", dict(bpm=74, key=3), "worship, thanksgiving, simple strong lines a church can sing"),
    "nathaniel bassey": (_G, "sing", dict(bpm=68, key=-1, vib=.6), "slow, deep worship, a line repeated like a prayer"),
    "mercy chinwo": (_G, "sing", dict(bpm=80, key=4, runs=.75), "powerful thankful praise with big runs"),
    "moses bliss": (_G, "sing", dict(bpm=82, key=0), "warm thankful worship, easy to sing along"),
    "psquare": (_A, "sing", dict(bpm=110, key=1), "2000s Naija love and dance song, clear catchy chorus"), "2baba": (_RG, "sing", dict(bpm=84, key=-1), "gentle love song with a reggae feel, sincere"),
    "tyla": ("amapiano", "sing", dict(bpm=112, key=5, late=.02), "soft, breathy, sensual but clean dance song, short hook"),
    "drake": (_HH, "auto", dict(bpm=84, key=0), "half sung, half rapped, reflective, loyalty, success and doubts"),
    "kendrick": (_HH, "rap", dict(bpm=94), "dense storytelling rap, inner rhymes, conscience and pride"), "eminem": (_HH, "rap", dict(bpm=96), "fast, tight multi-syllable rhymes, anger, humour and determination"),
    "2pac": (_HH, "rap", dict(bpm=90, key=-2), "passionate storytelling rap, struggle, mother, hope"), "jay z": (_HH, "rap", dict(bpm=88), "calm, clever hustler rap with wordplay"),
    "kanye": (_HH, "auto", dict(bpm=90, choir="choir"), "bold rap with a soulful choir hook"), "travis scott": (_T, "auto", dict(bpm=74, key=-2), "dark, dreamy trap, short ad-lib like phrases"),
    "central cee": (_D, "rap", {}, "British drill, calm confident flow, London everyday detail"), "stormzy": (_D, "rap", {}, "proud London rap, faith and family"),
    "michael jackson": (_P, "sing", dict(bpm=116, key=5, vib=.4, scoop=.2), "tight, rhythmic and dramatic pop, sharp short phrases, unity or mystery"),
    "beyonce": (_RNB, "sing", dict(bpm=88, key=4, runs=.9, choir="choir"), "powerful, confident, rich runs, strength"), "rihanna": (_P, "sing", dict(bpm=100, key=2), "cool, bold island pop, simple hook"),
    "whitney houston": (_B, "sing", dict(bpm=68, key=5, runs=.7, vib=.7), "grand love ballad that grows, long high notes"), "celine dion": (_B, "sing", dict(bpm=66, key=5, vib=.7), "huge heartfelt ballad"),
    "adele": (_B, "sing", dict(bpm=68, key=2, vib=.5), "honest heartbreak ballad, big chorus"), "sam smith": (_B, "sing", dict(bpm=66, key=3, choir="choir"), "soulful, vulnerable, gospel choir behind"),
    "ed sheeran": (_P, "sing", dict(bpm=96, key=1, vib=.2), "simple acoustic love story with small everyday details"), "bruno mars": (_P, "sing", dict(bpm=110, key=4, runs=.5), "funky, romantic, showy and fun"),
    "the weeknd": (_P, "sing", dict(bpm=112, key=4, vib=.35), "dark 80s night drive, longing"), "justin bieber": (_P, "sing", dict(bpm=100, key=4), "light, sweet love pop"),
    "taylor swift": (_P, "sing", dict(bpm=108, key=4, vib=.15), "a story with names, places and weather, clever last line"), "billie eilish": (_B, "sing", dict(bpm=76, key=2, vib=.12), "quiet, close and eerie, dry humour"),
    "chris brown": (_RNB, "sing", dict(bpm=86, key=3, runs=.8), "smooth romantic R&B with fast runs"), "usher": (_RNB, "sing", dict(bpm=78, key=3, runs=.7), "smooth, pleading love song"),
    "bob marley": (_RG, "sing", dict(bpm=74, key=0), "peace, freedom and love, a hook that comforts"), "lucky dube": (_RG, "sing", dict(bpm=78, key=2, choir="choir"), "reggae with a message, respect and unity, choir answers"),
}
_ALSO = {"p square": "psquare", "p-square": "psquare", "tuface": "2baba", "2face": "2baba", "burna": "burna boy", "wiz kid": "wizkid", "mj": "michael jackson", "micheal jackson": "michael jackson", "tupac": "2pac", "jay-z": "jay z", "kanye west": "kanye",
         "kendrick lamar": "kendrick", "ye": "kanye", "the weekend": "the weeknd", "beyoncé": "beyonce", "whitney": "whitney houston", "fireboy dml": "fireboy", "tyler": "", "king sunny ade": "sunny ade", "fela kuti": "fela", "remy": "rema", "rima": "rema", "bnxn": "fireboy",
         "omale": "omah lay", "omalay": "omah lay", "ed sheran": "ed sheeran", "celine": "celine dion", "bieber": "justin bieber", "marley": "bob marley"}
_NAMES = re.compile(r"\b(" + "|".join(sorted(map(re.escape, [*LIKE, *(k for k, v in _ALSO.items() if v and k != "ye")]), key=len, reverse=True)) + r")\b", re.I)


def artist(text: str) -> str:
    """The artist meant in "like Rema", "Burna Boy style", "in the style of Adele" ("" = none he knows)."""
    m = _NAMES.search(text or "")
    if not m:
        return ""
    name = m[1].lower()
    name = _ALSO.get(name, name)
    if name == "simi" and not re.search(r"\blike simi\b|\bsimi(?:'s)? (?:style|vibe|way|type)\b|style of simi\b", text, re.I):      # also a girl's name: "sing for my sister Simi"
        return ""
    return name


def wanted(text: str) -> bool:
    """Is this whole request: sing something of your own, now?"""
    t = (text or "").strip()
    if not t or len(t) > 500 or _NOT.search(t):
        return False
    if _DIDNT.match(t):
        return True
    return bool(_SING.match(t)) and not _REAL.search(t)


_SHORT = "The song: [Verse] 4 lines, [Hook] 2 lines, [Verse] 4 new lines, [Hook] the same 2 lines again; the tags stand on lines of their own. "
_WHOLE = ("The song is a whole one, for a recording studio: [Intro], [Verse 1] 4 lines, [Pre-Chorus] 2 lines, [Chorus] 4 lines, [Verse 2] 4 new lines, [Chorus] the same 4 lines again, [Bridge] 2 or 4 lines, [Chorus] the same 4 lines, [Outro] 1 or 2 lines. "
          "(Rap: 8 lines in each verse and no pre-chorus.) Each tag stands on a line of its own and says in a few words what the music does there, like [Verse 1 - Tight log drum groove, close vocal] or [Bridge - Drop to piano and voice]. An [Intro - ...] has no words. "
          "The backing singers may answer in brackets at the end of a line: only in the chorus, on two lines at most, with words that fit this song. ")


def _prompt(text: str, history: str, owner: str, who: str, whole: bool = False) -> str:
    like = LIKE.get(who)
    return (
        "You write the words of a short original song that a computer voice will sing over a beat right now.\n"
        f"The person asking is {owner}, a Nigerian. Their request: \"{text[:500]}\"\n"
        + (f"What was said before (only to understand who and what it is about):\n{history}\n" if history else "")
        + (f"They want it like {who.title()}: write in that manner: {like[3]}. Style: {like[0]}, delivery: {like[1]}. Completely new words: no line, title or catchphrase of a real song.\n" if like else
           "If they name an artist, write in that artist's manner with completely new words, and pick the style that fits the artist.\n")
        + (_WHOLE if whole else _SHORT) + "To sing: 6 to 9 syllables a line; to rap: 10 to 13.\n"
        "Lines 1 and 2 rhyme, lines 3 and 4 rhyme, and the two hook lines rhyme: real rhymes at the line ends (you / true, light / night). Every line is a natural sentence somebody would really say, with one clear picture; "
        "no lists of nouns, no stage directions. The hook is simple enough to remember after hearing it once. Never rhyme a word with itself, and never add stray sounds to a line.\n"
        "You are the singer, so \"I\" is you. If it is FOR somebody, sing TO that person as \"you\", put their name in the hook and once in a verse, and say what was asked (love, birthday, Christmas, praise). No snow or fireplaces for people in Nigeria: harmattan, jollof, new clothes, family. "
        "If they name several people, every one of them is sung, spelled as they wrote it, in the order they gave, Dad and Mom too, each with a warm line of their own that says who they are if you were told (the first child, the last born); share them out over the verses. "
        "Never guess whether somebody is a man or a woman, a boy or a girl: if you weren't told, sing to them as \"you\". "
        "If it is for nobody in particular, name nobody. Never write the artist's name in the song. Only facts you were told: invent nothing about a real person. Nothing rude or sexual.\n"
        "style is one of pop, hiphop, trap, drill, phonk, afrobeats, amapiano, afro-amapiano, rnb, gospel, reggae, ballad, lullaby, highlife; take the one that was asked for, else what suits the occasion" + (" (two styles mixed: the main one here, and say in \"sound\" what the other brings, like a gospel choir and organ)" if whole else "") + ". beatbox is true only if beatboxing was asked for.\n"
        'Reply with only JSON: {"title": "...", "for": "the person it is sung to if they asked for one, else empty", "names": ["every person or family to be named, in their order, with Dad and Mom if they are in it"], "artist": "the artist they named, or empty", "style": "...", ' + ('"sound": "one line for the producer: mood, special instruments, how the song grows and ends; no artist names", ' if whole else "") + '"delivery": "auto|sing|rap", "beatbox": false, "lyrics": "[Verse]\\nline\\nline..."}')


def write(router, text: str, history: str = "", owner: str = "the owner", cancel=None, whole: bool = False) -> dict | None:
    """The song as {title, for, artist, style, delivery, beatbox, lyrics}, or None when no model wrote a usable one."""
    from .core.orchestrator import _json_from
    who, ask = artist(text) or (artist(history) if _DIDNT.match(text) or len(text.split()) <= 6 else ""), None
    ask = _prompt(text, history, owner, who, whole)
    avoid: frozenset = frozenset()
    best = None
    for _ in range(2):
        brain, resp = router.complete(lambda b: [{"role": "user", "content": ask}], role="executor", max_tokens=2600 if whole else 1400, prefer_not=avoid, cancel=cancel)
        song = _json_from(resp.choices[0].message.content or "") or {}
        words = str(song.get("lyrics") or "").replace("\\n", "\n").strip()
        lines = [ln for ln in words.splitlines() if ln.strip() and not ln.strip().startswith("[")]
        name = who or str(song.get("artist") or "").strip().lower()
        if name and re.search(rf"\b{re.escape(name)}\b", words, re.I) and not re.search(rf"\bfor {re.escape(name)}\b", text, re.I):
            lines = []                                                   # a song about the artist instead of one in their manner
        if song.get("beatbox") is True and not words or len(lines) >= 4:
            song["lyrics"] = words
            song["artist"] = name
            song["style"] = (not name and asked_style(text)) or song.get("style")
            gone = missing(song.get("names"), text, words) if words else []
            if not gone:
                return song
            log.info("%s left out %s", brain.model, ", ".join(gone))
            if best is None or len(gone) < best[0]:
                best = (len(gone), song)
            ask = _prompt(text, history, owner, who, whole) + "\nBe sure these are sung, in the order that was asked: " + ", ".join(gone) + "."
            continue
        log.info("%s wrote no usable song", brain.model)
        avoid = avoid | {brain.model}
    return best and best[1]


_STYLES = [(s, re.compile(rf"\b(?:{p})\b", re.I)) for s, p in (
    ("afro-amapiano", r"afro[- ]?(?:amapiano|piano)"), ("afrobeats", r"afro[- ]?beats?"), ("amapiano", "amapiano"), ("drill", "drill"), ("phonk", "phonk"), ("trap", "trap"), ("hiphop", r"hip[- ]?hop|boom bap"), ("gospel", "gospel|worship song|praise song"),
    ("highlife", r"high ?life|juju"), ("reggae", "reggae|dancehall"), ("rnb", r"r ?(?:&|n|and) ?b|rnb"), ("lullaby", "lullaby"), ("ballad", "ballad"), ("pop", "pop song"))]
_KIN = {"dad": "dad|daddy|papa|father", "mom": "mom|mum|mommy|mummy|mama|mother"}


STYLE_WORDS = "(?:" + "|".join(p.pattern[5:-3] for _, p in _STYLES) + ")"


def asked_styles(text: str) -> list[str]:
    """The styles they named themselves, in their order ("afrobeats mixed with gospel")."""
    hits = sorted((m.start(), -len(m[0]), m.end(), s) for s, p in _STYLES for m in [p.search(text or "")] if m)
    out, end = [], -1
    for at, _, stop, s in hits:
        if at >= end:                                                       # ("afro amapiano" isn't also amapiano)
            out.append(s)
            end = stop
    return out


def asked_style(text: str) -> str:
    return (asked_styles(text) or [""])[0]


def missing(names, text: str, words: str) -> list[str]:
    """The people who were to be named and aren't, or not in the order asked. (Only names that really stand in the request count.)"""
    sung = " ".join(re.findall(r"[\w']+", words.lower()))
    at, out = -1, []
    names = [x for x in names if isinstance(x, str)] if isinstance(names, list) else []
    of = re.search(r"\b([A-Z][\w'-]+)(?:'s)? [Ff]amily\b", text)                # the family's own name, if the writer didn't list it
    if of and of[1].lower() not in ("the", "my", "our", "a", "for", "whole", "sing") and not any(of[1].lower() in n.lower() for n in names):
        names.append(of[0])
    if len(names) > 2:                                                     # "from Dad to Mom, to ...": they are to be sung too
        out += [k.title() for k, p in _KIN.items() if re.search(rf"\b(?:{p})\b", text, re.I) and not re.search(rf"\b(?:{p})\b", sung)]
        names = [n for n in names if not re.fullmatch("|".join(_KIN.values()), n.strip(), re.I)]
    for n in names:
        key = re.sub(r"^(?:the|my|our)\s+|\s+family$|'s$", "", n.strip(), flags=re.I).lower()
        if not key or not re.search(rf"\b{re.escape(key)}\b", text, re.I):
            continue
        spot = re.search(rf"\b{re.escape(key)}\b", sung)
        if spot is None:
            out.append(n.strip())
        elif len(names) > 2 and not re.search(r"\bfamily\b", n, re.I):       # (the family's own name belongs in the chorus: anywhere)
            later = [m.start() for m in re.finditer(rf"\b{re.escape(key)}\b", sung) if m.start() > at]
            if later:
                at = later[0]
            else:
                out.append(n.strip())
    return out


def brief(router, text: str, history: str = "", owner: str = "the owner", cancel=None) -> dict:
    """The song as a description for a studio that writes the words and the music itself: {idea, for, style}. Never fails."""
    from .core.orchestrator import _json_from
    from .hud import acemusic
    who, styles = artist(text) or (artist(history) if _DIDNT.match(text) or len(text.split()) <= 6 else ""), asked_styles(text)
    got: dict = {}
    if re.search(r"beat ?box", text, re.I):
        return {"idea": acemusic.BEATBOX[0], "for": "", "style": "beatbox"}
    try:
        _, resp = router.complete(lambda b: [{"role": "user", "content": (
            "Turn this request for a song into a description for a music studio that writes the words and sings it.\n"
            f"The person asking is {owner}, a Nigerian. Their request: \"{text[:500]}\"\n" + (f"What was said before (only to understand who and what it is about):\n{history}\n" if history else "")
            + (f"They want it like {who.title()}: describe that manner ({LIKE[who][0]}: {LIKE[who][3]}) without the name.\n" if who else "Name no real artist: describe the manner instead.\n")
            + "The description says in 2 to 5 plain sentences: what the song is about and what it should make people feel; who it is for, with everybody's name in the order given and who they are; the genre or mix, tempo, instruments and voice; the language "
            "(English with natural Nigerian touches unless they asked for another). Only facts you were told. Christmas in Nigeria has harmattan, jollof and church, no snow.\n"
            "style is the main one of pop, hiphop, trap, drill, phonk, afrobeats, amapiano, afro-amapiano, rnb, gospel, reggae, ballad, lullaby, highlife.\n"
            'Reply with only JSON: {"idea": "...", "for": "the person or family it is sung to, else empty", "style": "..."}')}], role="executor", max_tokens=700, cancel=cancel)
        got = _json_from(resp.choices[0].message.content or "") or {}
    except Exception as e:
        log.info("no description from a model (%s): the request goes as it is", e)
    style = (styles or [str(got.get("style") or "").lower().strip()])[0]
    idea = str(got.get("idea") or "").strip()[:620] or ("A song. " + acemusic.SOUND.get(style, "") + ".")
    voice = "" if re.search(r"\b(?:female|woman|girl'?s? voice|lady|choir only|duet)\b", text, re.I) else " Male singer with a natural Nigerian accent."
    return {"idea": f"{idea}{voice} Every name is pronounced clearly. As they asked for it: \"{re.sub(chr(34), '', text.strip())[:260]}\"", "for": str(got.get("for") or "").strip()[:60], "style": style or "pop"}


def polish(router, song: dict, text: str, cancel=None) -> dict:
    """A second look at the words of a whole song before it is recorded (there are only a few recordings a day): the same song, better written."""
    old = calm(str(song.get("lyrics") or ""))
    song = {**song, "lyrics": old}
    ask = ("You are a hit songwriter improving a young writer's song before it is recorded. The song was asked for like this: \"" + text[:500] + "\"\n\nTheir words:\n" + old + "\n\n"
           "Write the same song again, better, with the same feeling and message. What makes it good: "
           "(1) Every line, or pair of lines, is a whole, natural sentence that means something to the people it is for; nothing is there only to rhyme, no odd objects, no broken grammar. "
           "(2) Lines 1 and 2 rhyme and lines 3 and 4 rhyme, with real rhymes on the last words (tonight / light, sing / bring). Lines of one section are about equally long, 8 to 12 syllables. "
           "(3) The chorus says in one simple, catchy, heartfelt phrase what the song is about, so that everybody can shout it; it isn't a list of names. If it is for a family, their family name is sung in every chorus. "
           "(4) Everybody who is named stays, spelled the same, in the same order, with who they are if it was said (first child, second child, last born), and gets a full line or two of thanks, blessing or love. Say nothing else about them as a fact, "
           "and don't guess whether anyone is a man or a woman. "
           "(5) The world is Nigeria: harmattan, jollof, church, drums, neighbours; no snow, no fireplaces. A little pidgin is welcome if it comes naturally. "
           "Keep the section tags in square brackets with their short directions. Backing singers answer in brackets on two chorus lines at most.\nReply with only the words of the song.")
    try:
        brain, resp = router.complete(lambda b: [{"role": "user", "content": ask}], role="planner", max_tokens=2600, cancel=cancel)
        new = calm(re.sub(r"^```\w*|```$", "", (resp.choices[0].message.content or "").strip(), flags=re.M).strip())
    except Exception as e:
        log.info("the words stay as they are: %s", e)
        return song
    lines = [x for x in new.splitlines() if x.strip() and not x.strip().startswith("[")]
    if "[" not in new or not 10 <= len(lines) <= 60 or len(missing(song.get("names"), text, new)) > len(missing(song.get("names"), text, old)):
        log.info("%s's version isn't better: the words stay as they are", brain.model)
        return song
    return {**song, "lyrics": new[new.index("["):]}


def calm(lyrics: str) -> str:
    """An answer of the backing singers that stands behind nearly every line is kept on two lines of each chorus only.
    And nothing is left that isn't meant to be sung: counted syllables "(8)", notes in odd brackets, typesetter's marks."""
    lyrics = lyrics.translate({0x2010: "-", 0x2011: "-", 0x2012: "-", 0x2013: "-", 0x2014: "-", 0x2018: "'", 0x2019: "'", 0x201c: '"', 0x201d: '"', 0xa0: " ", 0x202f: " "})
    lyrics = re.sub(r"\s*\n\s*[\[(](?:backing|choir|response|all|backup)[\w ]*:\s*\"?([^\"\])\n]+)\"?[\])]", r" (\1)", lyrics, flags=re.I)
    lyrics = re.sub(r"[ \t]*\(\s*\d+(?:\s*syllables?)?\s*\)|\*\*|[ \t]+$", "", lyrics, flags=re.I | re.M)
    said = re.findall(r"\(([^)]*)\)\s*$", lyrics, re.M)
    worn = {a for a in said if said.count(a) > 6}
    out, chorus, n = [], False, 0
    for ln in lyrics.splitlines():
        if ln.strip().startswith("["):
            chorus, n = bool(re.match(r"\s*\[\s*(?:final |last )?(?:chorus|hook)", ln, re.I)), 0
        m = re.search(r"\s*\(([^)]*)\)\s*$", ln)
        if m and m[1] in worn:
            n += 1
            if not chorus or n > 2:
                ln = ln[:m.start()]
        out.append(ln)
    return "\n".join(out)


def short(lyrics: str) -> str:
    """A whole song cut down to what Angelic sings by himself: verse, two lines of the chorus, verse, the chorus again."""
    from .hud import singer
    parts: list[list] = []
    only = re.sub(r"^\s*\[(?:pre|intro|bridge|outro)[^\]]*\][^\[]*", "", re.sub(r"\([^)]*\)", "", lyrics), flags=re.I | re.M)
    for p, line in singer._sections(only):
        if not parts or parts[-1][0] != p or p == "verse" and len(parts[-1][1]) >= 4:
            parts.append([p, []])
        parts[-1][1].append(line)
    verses, hook = [x for p, x in parts if p == "verse" and len(x) >= 2][:2], next((x[:2] for p, x in parts if p == "hook"), [])
    if not verses or not hook:
        return lyrics
    return "\n".join("[Verse]\n" + "\n".join(v[:4]) + "\n[Hook]\n" + "\n".join(hook) for v in verses)


def feel(name: str) -> tuple[str, str, dict] | None:
    """(style, delivery, what differs) for an artist he knows."""
    got = LIKE.get(_ALSO.get((name or "").lower().strip(), (name or "").lower().strip()))
    return got[:3] if got else None


def manner(name: str) -> str:
    """An artist's way of singing in words, for the studio (never the name)."""
    got = LIKE.get(_ALSO.get((name or "").lower().strip(), (name or "").lower().strip()))
    return re.split(r"[;,]", got[3])[0].strip() + (f", {got[2]['bpm']} bpm" if got[2].get("bpm") else "") if got else ""


def in_a_hurry(text: str) -> bool:
    if re.search(r"\b(?:no (?:rush|hurry)|take your time|record(?:ed|ing)?|studio|properly)\b", text or "", re.I):
        return False
    return re.search(r"\b(?:now now|right now|immediately|quick(?:ly)?|sharp sharp|short(?: one)?|your own voice|with your voice|acapella|a cappella|beat ?box)\b", text or "", re.I) is not None


def record(hud, text: str, history: str = "", owner: str = "the owner"):
    """The song is made in the background, by the best singer that is free now, and Angelic performs it when it is there:
    ACE Music composes it from a description (no limit); else he writes the words himself for one of the studios; else he sings it himself."""
    import threading

    from .hud import acemusic, naija, singer, studio
    quit_ = hud.recording = threading.Event()
    studios, ace = hud.speaker.sing_studio, hud.speaker.sing_ace      # the singer chosen at the setup

    def run():
        song, style, pcm, page = None, "pop", None, None
        try:
            if ace and acemusic.composes():
                plan = brief(hud.router, text, history, owner, quit_)
                page = None if quit_.is_set() else acemusic.compose(plan["idea"], quit_.is_set)
                if page:
                    style = singer.style_name(plan["style"])
                    song = {"title": page["title"], "lyrics": page["lyrics"], "for": plan["for"], "style": plan["style"], "artist": artist(text), "beatbox": plan["style"] == "beatbox"}
            if page is None and not quit_.is_set():
                song = write(hud.router, text, history, owner, quit_, whole=ace and acemusic.ready())
                style = singer.style_name(str((song or {}).get("style") or "pop"))
            if song and page is None and not quit_.is_set():
                if ace and song.get("lyrics") and acemusic.ready():
                    song.update(polish(hud.router, song, text, quit_))
                page = acemusic.make(song, style, manner(song.get("artist") or ""), quit_.is_set) if ace else None
                if studios and page is None and song.get("lyrics") and not quit_.is_set():
                    song["lyrics"] = short(song["lyrics"])
                    pcm = studio.make(singer._sections(naija.spoken(song["lyrics"])), style, str(song.get("delivery") or "auto"), quit_.is_set, studio.LONG, manner(song.get("artist") or ""))
        except Exception:
            log.exception("recording failed")
        if song and not quit_.is_set():
            hud.jobs.put({"kind": "song", "song": song, "text": text, "pcm": pcm, "page": page, "sr": studio.SR, "style": style, "quit": quit_})
        elif not quit_.is_set():
            hud.emit(type="reply", text="I couldn't make the song: neither the studio nor my own songwriting answered. Ask me again in a few minutes.")
        if hud.recording is quit_:
            hud.recording = None
    threading.Thread(target=run, name="recording", daemon=True).start()


def _book() -> list[dict]:
    """The recorded songs he has made, the newest last."""
    from .config import DATA
    try:
        return json.loads((DATA / "songbook.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _keep(job: dict):
    from .config import DATA
    page, song = job["page"], job["song"]
    book = [x for x in _book() if x["page"] != page["page"]]
    book.append({**page, "song": {k: song.get(k) for k in ("title", "for", "lyrics", "style", "artist", "beatbox")}, "text": job.get("text") or "", "style": job["style"]})
    (DATA / "songbook.json").write_text(json.dumps(book[-60:], ensure_ascii=False, indent=1), encoding="utf-8")


_AGAIN = re.compile(_LEAD + r"(?:(?:sing|play|perform|repeat|do|rap)(?: (?:me|us))? (?P<what>(?:it|that|this)(?: (?:song|one|track|rap))?|(?:the|that|my|your|our|this) [^.?!]{0,70}?(?:song|one|track|rap)(?: (?:for|about) [^.?!]{1,40}?)?)(?: (?:for|to) (?:me|us))? "
                    r"(?:again|once more|one more time|from the (?:start|beginning|top))|replay (?P<what2>it|that|(?:the |that |my |our )?[^.?!]{0,70}?(?:song|one|track|rap)))(?:,? please)?\W*$", re.I)


def again(text: str) -> dict | None:
    """"Sing it again", "sing my family's Christmas song again": that recorded song, not a new one."""
    m = _AGAIN.match(text.strip())
    book = _book() if m else []
    if not book:
        return None
    said = {w for w in re.findall(r"[a-z]{3,}", (m["what"] or m["what2"] or "").lower().replace("'s", ""))} - {"the", "that", "this", "song", "one", "track", "rap", "your", "our", "you", "for", "about", "made", "sang"}
    if not said:
        return book[-1]
    fits = [(sum(w in f"{x['song'].get('title')} {x['song'].get('for')} {x['text']} {x['style']}".lower() for w in said), i) for i, x in enumerate(book)]
    best = max(fits)
    return book[best[1]] if best[0] else None


def sing_again(hud, kept: dict):
    import threading
    hud.jobs.put({"kind": "song", "song": kept["song"], "text": kept["text"], "pcm": None, "page": {"page": kept["page"], "seconds": kept["seconds"]}, "style": kept["style"], "quit": threading.Event()})


def perform(hud, job: dict):
    """The recorded song (or his own singing, when the studio couldn't) is played now."""
    song, who = job["song"], str(job["song"].get("for") or "").strip()
    title = str(song.get("title") or "").strip(' "')
    page = job.get("page")
    from .hud import acemusic
    stage = acemusic.load(page["page"]) if page else None                    # out of sight, and before he speaks: then he starts singing at once
    again = None
    try:
        again = _perform(hud, job, song, who, title, page, stage)
    finally:
        if stage is not None:
            stage.close()
    if again and not job.get("second"):                                       # the internet was too slow for it: the song is there, so once more, a little later
        import threading
        threading.Timer(20, lambda: job["quit"].is_set() or hud.jobs.put({**job, "second": True})).start()


def _perform(hud, job: dict, song: dict, who: str, title: str, page: dict | None, stage):
    hud.emit(type="reply", text=f"{'It is ready' if job['pcm'] is not None or page else 'The studio was not free, so I sing it myself' if hud.speaker.sing_studio else 'Here it is, in my own voice'}: \"{title}\"" + (f", for {who}." if who else "."))
    hud.speaker.say(f"{who}, this one is for you." if who else "Here is your song.")
    if hud.speaker._stop.is_set() or job["quit"].is_set():
        return
    known = feel(song.get("artist") or "")
    moves, pace = "+".join(asked_styles(job.get("text") or "")[:2]) or ("beatbox" if song.get("beatbox") else str(song.get("style") or job["style"])), known[2].get("bpm", 0) if known else 0
    how = hud.speaker.play_page(stage, page["seconds"], re.sub(r"\[[^\]]*\]", "", str(song.get("lyrics") or "")), moves, pace) if page else ""
    if page:
        _keep(job)
    if page and how != "silent":
        said = f"[sang the recorded song \"{title}\"" + (f" for {who}" if who else "") + (", all of it" if how == "all" else ", stopped before the end") + f"; it can be heard again at {page['page']}]"
    elif page and not job.get("second"):
        hud.speaker.say("My song is loading slowly. I'll try again in a moment.")
        return True
    elif page:
        said = f"[the song \"{title}\" is recorded, but its page didn't play]"
        hud.emit(type="reply", text=f"Its page didn't start playing. You can hear it here: {page['page']}")
    elif job["pcm"] is not None:
        done = hud.speaker.play_song(job["pcm"], job["sr"], moves, pace)
        said = f"[sang the recorded song \"{title}\"" + (f" for {who}" if who else "") + (", all of it" if done else ", stopped before the end") + "]"
    else:
        got = feel(song.get("artist") or "")
        said = "[" + hud.speaker.sing(song["lyrics"], got[0] if got else job["style"], str(song.get("delivery") or "auto"), beatbox=song.get("beatbox") is True, like=got[2] if got else None) + "]"
    hud.memory.add_message("assistant", said)
    return False


def said_after(song: dict, result: str, text: str) -> str:
    """What he says when it's over: from what really happened."""
    if "stopped" in result and "before" in result:
        return "Okay, I stopped."
    title, who, like = str(song.get("title") or "").strip(' "'), str(song.get("for") or "").strip(), str(song.get("artist") or "")
    sorry = "You're right, I hadn't sung. " if _DIDNT.match(text) else ""
    if "no voice could be reached" in result:
        return sorry + "The music played, but my singing voice couldn't be reached over the internet, so there were no words. Ask me again in a minute."
    out = sorry + "That was " + (f"\"{title}\"" if title else "my song") + (f", for {who}." if who else ".")
    if like:
        out += f" I took {like.title()}'s rhythm and way of phrasing, with my own words and my own voice."
    if "had no words" in result:
        out += " Some lines came without words because the internet was slow."
    return out
