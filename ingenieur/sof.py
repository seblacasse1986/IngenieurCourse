"""Force du peloton (SOF, strength of field), annoncée une fois avant le départ.

iRacing ne la donne pas dans la télémétrie : on la calcule à partir des iRating de ma catégorie, avec la
formule habituelle, 1600 / ln 2 × ln(N / somme de 2^(-iRating / 1600)). Elle est un peu sous la moyenne.
"""
import math
import re

from .gaps import is_race

PARADE, RACING = 3, 4       # irsdk_SessionState


def parse_session(info):
    """Catégorie de chaque voiture {CarIdx: CarClassID} et mon CarIdx."""
    classes = {}
    for block in re.split(r"\n\s*- CarIdx:", info)[1:]:
        idx, cls = re.match(r"\s*(\d+)", block), re.search(r"\n\s*CarClassID:\s*(\d+)", block)
        if idx and cls:
            classes[int(idx[1])] = int(cls[1])
    me = re.search(r"DriverCarIdx:\s*(\d+)", info)
    return {"classes": classes, "me": int(me[1]) if me else None}


def strength(ratings):
    return 1600 / math.log(2) * math.log(len(ratings) / sum(2 ** (-r / 1600) for r in ratings))


def field(session):
    """[(phrase, paramètres)] : SOF de ma catégorie et nombre de pilotes."""
    classes, me = session.get("classes", {}), session.get("me")
    mine = [i for i in session.get("cars", {}) if classes.get(i) == classes.get(me)]
    ratings = [r for r in (session.get("profiles", {}).get(i, {}).get("irating", 0) for i in mine) if r > 0]
    if len(ratings) < 2:
        return [("sof_unknown", {})]
    multi = len({classes.get(i) for i in session["cars"]}) > 1
    return [("sof_class" if multi else "sof", {"s": round(strength(ratings)), "n": len(ratings)})]


class FieldStrength:
    def __init__(self):
        self.said = None            # SessionNum déjà annoncée

    def update(self, snap, session):
        """Au tour de formation; sinon au tout début de la course (départ arrêté)."""
        num, state = snap.get("SessionNum", 0), snap.get("SessionState", 0)
        if num == self.said or not is_race(snap, session):
            return []
        if state != PARADE and not (state == RACING and snap.get("Lap", 0) <= 1):
            return []
        self.said = num
        out = field(session)
        return [] if out[0][0] == "sof_unknown" else out
