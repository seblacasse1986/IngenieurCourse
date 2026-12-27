"""Position d'un pilote demandé par son nom ou son numéro (« position de Tremblay », « où est le 42 »).

La liste des phrases change avec les pilotes de la séance. Vosk ne reconnaît que les mots de son
vocabulaire : un nom inconnu est écrit autrement (accents, découpage en deux mots connus : « lacasse » →
« la casse ») ou laissé de côté. Le numéro, lui, marche toujours.
"""
import re
import unicodedata

from .commands import sound
from .gaps import is_race, lap_ref, relative, short_name
from .pit import num

BY_NAME = {"fr": ["position de {}", "où est {}"], "en": ["position of {}", "where is {}"]}
BY_NUMBER = {"fr": ["position du {}", "position du numéro {}", "où est le {}", "où est le numéro {}"],
             "en": ["position of number {}", "where is number {}", "where is car {}"]}
MAX_SAME_NAME = 3      # homonymes : au-delà, on demande le numéro

FR = ("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize "
      "dix-sept dix-huit dix-neuf").split()
FR_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante", 8: "quatre-vingt"}
EN = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
      "seventeen eighteen nineteen").split()
EN_TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
ACCENTS = {"e": "éèêë", "a": "àâ", "i": "îï", "o": "ôö", "u": "ûü", "c": "ç"}


def below_100(n, lang):
    if lang == "en":
        if n < 20:
            return EN[n]
        return EN_TENS[n // 10] + (f" {EN[n % 10]}" if n % 10 else "")
    if n < 20:
        return FR[n]
    ten, unit = divmod(n, 10)
    if ten in (7, 9):                       # soixante-dix, quatre-vingt-dix
        ten, unit = ten - 1, unit + 10
    if n == 80:
        return "quatre-vingts"
    if not unit:
        return FR_TENS[ten]
    return FR_TENS[ten] + ("-et-" if unit in (1, 11) and ten != 8 else "-") + FR[unit]


def spoken_numbers(number, lang):
    """Façons de dire un numéro de voiture : « 123 » → cent vingt-trois, un vingt-trois, un deux trois."""
    digits = FR if lang == "fr" else EN
    one_by_one = " ".join(digits[int(d)] for d in number)
    if number.startswith("0") and len(number) > 1:      # 07, 007 : distincts du 7 dans iRacing
        return [one_by_one]
    n = int(number)
    if n < 100:
        return list(dict.fromkeys([below_100(n, lang), one_by_one]))
    if n > 999:
        return [one_by_one]
    h, rest = divmod(n, 100)
    tail = f" {below_100(rest, lang)}" if rest else ""
    if lang == "fr":
        forms = [("cent" if h == 1 else f"{FR[h]} cents" if not rest else f"{FR[h]} cent") + tail]
    else:
        forms = [f"{EN[h]} hundred{tail}"]
    # « quatre vingt-trois » (423) s'entend comme 83 en français : pas de forme courte
    if rest >= 10 and not (lang == "fr" and h == 4 and 20 <= rest < 30):
        forms.append(digits[h] + tail)
    return forms + [one_by_one]


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def spell(word, knows):
    """Écriture d'un nom avec des mots connus du reconnaisseur; None si impossible."""
    word = word.lower()
    plain = fold(word)
    accented = (plain[:i] + a + plain[i + 1:] for i, c in enumerate(plain) for a in ACCENTS.get(c, ""))
    for w in (word, plain, *accented):
        if knows(w):
            return w
    cuts = [(plain[:i], plain[i:]) for i in range(2, len(plain) - 1)]
    cuts = [c for c in cuts if knows(c[0]) and knows(c[1])]
    return " ".join(max(cuts, key=lambda c: min(map(len, c)))) if cuts else None   # découpage le plus équilibré


def spoken_names(full, knows):
    """Façons de dire un pilote : nom, prénom, prénom et nom (seulement ce que le reconnaisseur connaît)."""
    words = re.findall(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", full)
    words = [w for w in words if len(w) > 1]
    if not words:
        return []
    first, last = spell(words[0], knows), spell(words[-1], knows)
    both = f"{first} {last}" if first and last and len(words) > 1 else None
    return [n for n in dict.fromkeys((last, first, both)) if n]


def phrasebook(cars, lang, knows=lambda word: True):
    """Phrases de la séance → CarIdx visés (plusieurs si homonymes)."""
    book = {}
    for idx, car in cars.items():
        said = [t.format(n) for n in spoken_names(car["name"], knows) for t in BY_NAME[lang]]
        if car["number"].isdecimal():
            said += [t.format(n) for n in spoken_numbers(car["number"], lang) for t in BY_NUMBER[lang]]
        for phrase in dict.fromkeys(said):
            if all(knows(w) for w in phrase.split()):
                book.setdefault(phrase, []).append(idx)
    return book


def find(heard, book):
    """CarIdx visés par la phrase entendue; [] si le pilote n'est pas compris; None si ce n'est pas cette commande."""
    if heard in book:
        return book[heard]
    s = sound(heard)
    hit = next((idx for phrase, idx in book.items() if sound(phrase) == s), None)
    if hit is None and re.match(r"(position (de|du|of|\[unk\])|où est|where is)( |$)", heard):
        return []
    return hit


def gap(idx, snap, session, lang):
    """Écart en course avec un pilote de ma catégorie : [(phrase, paramètres)], vide si inconnu."""
    me, classes = snap.get("PlayerCarIdx"), snap.get("CarIdxClass") or []
    if me is None or idx == me or "CarIdxLap" not in snap or not is_race(snap, session):
        return []
    if classes and classes[idx] != classes[me]:
        return []                   # le temps estimé dépend de la catégorie : pas comparable
    ref = lap_ref(snap, session)
    rel = relative(snap, idx, ref)
    if rel is None:
        return []
    side, laps = "ahead" if rel > 0 else "behind", int(abs(rel) / ref)
    if laps >= 2:
        return [(f"driver_laps_{side}", {"n": laps})]
    if laps == 1:
        return [(f"driver_lap_{side}", {})]
    return [(f"driver_gap_{side}", {"gap": num(abs(rel), lang)})]


def answer(indexes, snap, session, lang="fr"):
    """Position des pilotes visés (dans leur catégorie), et écart avec moi → liste de (phrase, paramètres)."""
    pos = None if snap is None else snap.get("CarIdxClassPosition") or snap.get("CarIdxPosition")
    if not pos:
        return [("no_data", {})]
    if not indexes:
        return [("driver_unknown", {})]
    cars = session.get("cars", {})
    indexes = [i for i in indexes if i in cars and i < len(pos)]
    if not indexes:
        return [("no_data", {})]
    if len(indexes) > MAX_SAME_NAME:
        return [("driver_many", {"n": len(indexes)})]
    classes = snap.get("CarIdxClass") or []
    multi = len({classes[i] for i in cars if i < len(classes)}) > 1
    out = []
    for i in indexes:
        full = re.sub(r"\d+$", "", cars[i]["name"])
        params = {"name": full if len(indexes) > 1 else short_name(full), "num": cars[i]["number"] or "?"}
        if pos[i] <= 0:
            out.append(("driver_pos_none", params))
        else:
            out.append(("driver_pos_class" if multi else "driver_pos", {**params, "p": pos[i]}))
            out += gap(i, snap, session, lang)
    return out
