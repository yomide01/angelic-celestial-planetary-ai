"""How Nigerian names, places, food and Pidgin sound. The voice reads by English spelling ("Babajid", "Kehind", "Alife" for Ile-Ife); here
such words are written the way they are said, for the voice only: what is shown on the screen stays as it was.

Yoruba, Igbo and Hausa are written as they sound: every vowel is said, also the last one. So a word needs no entry of its own as long as it is
known to be Nigerian: by the lists below, or by how a name begins (Olu-, Ade-, Chukwu-...). Only where the spelling hides the sound (the dotted
s of Segun and Osogbo is a "sh") is that written out.
"""
from __future__ import annotations

import re
import unicodedata

# said as written
_PLAIN = """
abiodun abiola abisola adaeze adanna adaobi ade adeola adeolu adetola ajayi akin akinola akinwale akintola amaka amarachi amina aminu anuoluwa asake ayinde ayo ayobami ayodele ayodeji ayomide ayomikun ayotunde
babajide babangida babatunde bamidele bisi biodun bola bolaji bolanle bolu bukola buhari chiamaka chibueze chibuzo chidera chidi chidinma chidiebere chidubem chigozie chijioke chika chike chikodi chima chimamanda chinedu chinelo chinenye
chinonso chinwe chioma chisom chizoba chuka chukwudi chukwuebuka chukwuemeka chuks dangote davido dayo dele deola desola dolapo dotun ebele ebere ebuka efe efosa eghosa ekene emeka emenike enitan enyinnaya eze ezinne fela
femi fisayo fola folake folarin folashade funke funmi funmilayo gbemi gbemisola gbenga gbolahan habiba hadiza halima hauwa ibrahim idowu idris ifeanyi ifeoluwa ifeoma ifunanya ifunaya ijeoma ikechukwu ikenna iyabo iyanu jide jumoke kabiru kanu kayode
kehinde kelechi kemi kikelomo kola kolawole korede kunle ladi lanre lekan lola lolade makinde mojisola modupe morenike murtala musa nkechi nkem nkiru nnamdi nneka nnenna nonso nwachukwu nwankwo ngozi obafemi obasanjo obi obiageli obinna
obioma odunayo ogechi ogonna okafor okeke okonkwo okechukwu okocha okoro okoye okwudili ola olabisi oladele oladipo olajide olakunle olamide olanrewaju olatunji olawale olayinka ololade olu olufemi olukayode olumide oluwa oluwadamilare oluwadamilola
oluwafemi oluwakemi oluwatobi oluwatobiloba oluwatoyin omolara omotola omotayo onome onyeka onyekachi onyinye orji osagie osaze oyinkansola oyindamola ozioma remi rotimi rukayat sade sani simi somto sunmi tade taiwo tayo tejumola temi temidayo temilade
temiloluwa temitope tinubu titi titilayo tiwa tobi tobiloba tokunbo tola tolani tolu tolulope tomiwa tope toyin tunde tunji uchenna uche ugo ugochi ugochukwu umar uzoma uzo wale wande wizkid wole yakubu yemi yemisi yetunde yewande yinka yusuf zainab zikora
abeokuta aba abakaliki ado ekiti agege ajah ajegunle akure amuwo apapa asaba auchi awka badagry bauchi bida borno calabar daura delta ebonyi ede edo egbeda egbe ejigbo ekpoma eleme enugu epe festac funtua gbagada gboko gombe gusau gwarinpa ibadan ife
ijebu ijesha ikeja ikorodu ikot ikotun ikoyi ikirun ikwerre ila ilaro ile ilesa ilorin ilupeju iseyin isolo iwo jalingo jebba jigawa jos kaduna kano katsina kebbi kogi kubwa kwara lafia lekki lokoja maiduguri makurdi minna mokola mowe mushin nasarawa nembe
nnewi nsukka obalende obudu ode offa ogba ogbomoso ogbomosho ogoja ogudu ogun ojo ojodu ojota ojuelegba okene okigwe okitipupa omole ondo onitsha ore orlu oron ota owerri owo oyo sapele saki sokoto suleja surulere ughelli umuahia uromi uyo warri wukari
yaba yenagoa yobe zaria zamfara
abula adire afang agbada agidi agbo akamu akara amala asaro ata atama aso ashoke asoebi ayamase banga boli dodo dundun eba edikang efo egusi ewedu ewa eko ofada ofe onugbu oha ogbono ogi fufu fura gari garri gele gbegiri ikokore iro isi ewu jollof kilishi
kokoro kunu kulikuli moinmoin nkwobi nono nsala ogiri okpa oporo riro semo suya tuwo shinkafa ukwa ukodo zobo
abi abeg ajebo ajebutter akpors alhaji alhaja babalawo biko chai danfo egbon ehn ekaaro ekaabo ekaasan ekuse eyin gbas gbos gbedu gbege gbese ibeji igbo inu iya jagaban japa jare joor kampe keke kia mumu naija ndi nna nne nwanne nwa odogwu oba obodo oga ogbanje
okada omo onye ooni oriki orisha owambe oyibo oyinbo pele sef shakara shebi sha una wahala wetin wuruwuru yahoo yanga yawa yoruba
""".split()

# where the spelling hides the sound: written as it is said (sh for the dotted s; a dash where the word is taken apart)
_SAID = {"segun": "shegun", "seun": "sheun", "oluwaseun": "oluwasheun", "oluwasegun": "oluwashegun", "seyi": "sheyi", "oluwaseyi": "oluwasheyi", "sola": "shola", "adesola": "adeshola", "sina": "shina", "simisola": "simisola", "bosede": "boshede",
         "busola": "bushola", "gbemisola": "gbemisola", "mosunmola": "moshunmola", "osogbo": "oshogbo", "osun": "oshun", "ogbomoso": "ogbomosho", "ijesa": "ijesha", "ilesa": "ilesha", "iseyin": "isheyin", "saki": "shaki", "osodi": "oshodi", "oshodi": "oshodi",
         "isolo": "isholo", "musin": "mushin", "aso-ebi": "asho-ebi", "asoebi": "asho-ebi", "asoke": "asho-oke", "ashoke": "asho-oke", "sango": "shango", "esu": "eshu", "orisa": "orisha", "sade": "shade", "folasade": "folashade", "ebe": "ebe",
         "ibrahim": "ibrahim", "yahoo": "yahoo", "moimoi": "moyin-moyin", "moinmoin": "moyin-moyin", "badagry": "badagiri", "festac": "festak", "awka": "oka", "okafor": "okafo", "warri": "wari", "kilode": "ki-lo-de", "kilonsele": "ki-lon-shele",
         "ekaaro": "eka-aro", "ekaasan": "eka-asan", "ekaabo": "eka-abo", "nyash": "nyansh", "saworoide": "shaworo-ide", "tiwa": "tiwa", "asa": "asha", "wole": "wole", "soyinka": "shoyinka", "achebe": "achebe", "adichie": "adichie", "fagunwa": "fagunwa",
         "sowore": "showore", "sanwo-olu": "sanwo-olu", "shettima": "shetima", "osinbajo": "oshinbajo", "tinubu": "tinubu"}

# English also reads these right, or they are English words too: only as part of a Nigerian phrase or never
_LEAVE = {"delta", "yahoo", "sha", "ode", "sef", "una", "wizkid", "ibrahim", "yusuf", "umar", "idris", "festac", "calabar", "ata", "ore", "boli", "chai", "offa", "aba", "nono", "ila", "ede", "ado", "aso", "edo", "eba", "jos", "kano", "ota", "ogun", "apapa",
          "dele", "inu", "ndi", "nna", "simi", "ola", "keke", "kia", "sani", "ladi", "isi", "remi", "banga", "dodo", "semo", "gele", "kola", "efe", "sina", "asa", "ebe", "iro", "tola", "bola", "lola", "jare", "owo", "saki", "ade", "ewa", "uche"}
_NAMES = set(_PLAIN) | set(_SAID)
_CAPITAL = {"ade", "ola", "bola", "lola", "tola", "kola", "remi", "dele", "simi", "sina", "ladi", "uche", "saki", "ede", "owo", "ota", "aba", "ogun", "ado", "edo", "ila", "ode", "efe", "ore", "offa", "keke", "eba", "ewa", "asa"}      # names, if written with a capital
# how a name begins, when all of it is made of open syllables and it has a capital
_BEGINS = re.compile(r"(?:oluwa|olu|ola|ade|ayo|ife|iyan|temi|tolu|folu|fola|baba|akin|chukwu|chi(?=[^aeiou])|nne|nwa|nke|onye|ogo|ugo|uzo|amara|omo|abio|bolu|bola|dami|oye|oyin|kola|remi|mofe|moyo|titi|tobi|tiwa|ikech|ikenn|emek|kele|ifeo|ifun|obia|obin|ogbon|"
                     r"olor|olori|oba(?=[fsj])|osa(?=[gzhr])|eghos|efo(?=s)|ibuk|jesu|gbol|gbem|gbad|kpor|nku|nkem|okwu|okon)", re.I)
_NOT = {"adequate", "adele", "olive", "oliver", "olivia", "china", "chicago", "chile", "chinese", "chimera", "adelaide", "adeline", "adelina", "adenine", "adenosine", "adenoma", "akin", "folate", "damien", "olanzapine", "titicaca", "chili", "chilean", "chicane", "chicana", "chihuahua", "olaf", "remit", "remedy", "tolerate", "obama", "osaka", "chico", "chino", "chips", "chime", "babe", "temporary"}

_OPEN = re.compile(r"(?:n(?=[kgdnws]))?(?:(?:gb|kp|ch|sh|gh|gw|kw|nw|ny|nn|kk|[bcdfghjklmnprstvwyz])?[aeiou]n?)+", re.I)
_DOTS = re.compile("[seoSEO]\u0323")


def is_ours(word: str) -> bool:
    """A Nigerian word or name, as far as he knows?"""
    w = plain(word)
    if _DOTS.search(unicodedata.normalize("NFD", word)):
        return True                                                # written the Yoruba (or Igbo) way: Ṣẹ́gun
    if w in _LEAVE:
        return word[:1].isupper() and w in _CAPITAL
    if w in _NAMES:
        return True
    return word[:1].isupper() and len(w) > 4 and w not in _NOT and bool(_BEGINS.match(w)) and bool(_OPEN.fullmatch(w))


def plain(word: str) -> str:
    """Without tone marks and dots, except that a dotted s is a sh: Ṣẹ́gun is Shegun."""
    d = unicodedata.normalize("NFD", word)
    d = re.sub("([sS])\u0323", r"\1h", d)
    return "".join(c for c in d if not unicodedata.combining(c)).lower()


def sound(word: str) -> str:
    """The word as an English voice has to see it to say it right."""
    w = _SAID.get(plain(word), plain(word))
    out = " ".join(light(p) for p in w.split("-"))
    return out[:1].upper() + out[1:] if word[:1].isupper() else out


def light(w: str) -> str:
    """Only what English would get wrong is changed: the rest of the word keeps its natural flow."""
    w = re.sub(r"dele$", "daylay", w)
    w = re.sub(r"([dl])e$", r"\1ay", w)                              # -de (has come), -ade (crown) and -le (house): Ayomiday, Adewalay
    w = re.sub(r"e$", "eh", w)
    w = re.sub(r"^i", "ee", w)
    w = re.sub(r"^e(?=[^aeiou]+[aeiou])", "eh", w)
    w = re.sub(r"u(?=[^aeiou]+[aeiou]h?$)", "oo", w)
    return re.sub(r"i(?=[^aeiouy]+[aeiou]h?)", "ee", w)


# Pidgin and Yoruba phrases, as they are said
_PHRASES = [(re.compile(p, re.I), r) for p, r in (
    (r"\bmo[iy]n?[ -]?mo[iy]n?\b", "moy moy"), (r"\baso[ -]?ebi\b", "asho ehbee"), (r"\baso[ -]?oke\b", "asho okeh"), (r"\be ka[a ]+[ -]?ro\b", "eh kah aro"), (r"\be ?se\b(?= |[.,!?]|$)(?!-)", "eh shay"), (r"\bil[eé][ -]if[eẹ]̀?(?!\w)", "Eelay Eefeh"),
    (r"\u20a6\s?([\d,.]*\d)(\s?(?:k|m|bn|b)\b)?", lambda m: f"{m[1]}{ {'k': ' thousand', 'm': ' million', 'b': ' billion', 'bn': ' billion'}.get((m[2] or '').strip().lower(), '')} naira"), (r"\bNGN\s?([\d,.]*\d)", r"\1 naira"))]
_WORD = re.compile(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff][A-Za-z\u00c0-\u024f\u1e00-\u1eff\u0300-\u036f]*")


def spoken(text: str) -> str:
    """The text for the voice: Nigerian words written as they sound, everything else untouched."""
    for pat, to in _PHRASES:
        text = pat.sub(to, text)
    return _WORD.sub(lambda m: sound(m[0]) if is_ours(m[0]) else m[0], text)
