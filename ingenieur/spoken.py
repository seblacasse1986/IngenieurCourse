"""Nombres en toutes lettres, pour les voix qui lisent mal les chiffres (Pocket TTS, en français)."""
import re

FEMININE = re.compile(r"\bun(?= (?:minute|seconde|sortie)s?\b)")
SPELLED = {"psi": "pé esse i", "SR": "esse erre", "iRating": "aï rétine", "iRatings": "aï rétine"}


def number(digits):
    """« 1250 » → « mille deux cent cinquante »; « 07 » → « zéro sept » (numéros de voiture)."""
    from .drivers import FR, below_100       # ici : drivers dépend de voice, qui dépend de ce module
    if len(digits) > 6 or (digits.startswith("0") and len(digits) > 1):
        return " ".join(FR[int(d)] for d in digits)
    n = int(digits)
    thousands, rest = divmod(n, 1000)
    hundreds, units = divmod(rest, 100)
    out = []
    if thousands:
        out.append("mille" if thousands == 1 else re.sub(r"(cent|vingt)s$", r"\1", number(str(thousands))) + " mille")
    if hundreds:
        plural = "s" if hundreds > 1 and not units else ""
        out.append(f"cent{plural}" if hundreds == 1 else f"{FR[hundreds]} cent{plural}")
    if units or not out:
        out.append(below_100(units, "fr"))
    return " ".join(out)


def french(text):
    """« Tu es P4, à 2,4 secondes » → « Tu es pé quatre, à deux virgule quatre secondes »."""
    text = re.sub(r"\bP(?=\d)", "pé ", text)
    text = re.sub(r"(\d+),(\d+)", lambda m: f"{number(m[1])} virgule {number(m[2])}", text)
    text = re.sub(r"(?<=\d) x\b", " ixe", text)
    text = re.sub(r"\d+", lambda m: number(m[0]), text)
    text = re.sub(r"\b(?:psi|SR|iRatings?)\b", lambda m: SPELLED[m[0]], text)
    return FEMININE.sub("une", text)
