"""Écarts avec les pilotes devant et derrière (même catégorie), et tendance : qui rattrape qui.

En course, l'écart est un temps sur la piste :
    écart = (tours de l'autre - mes tours) × temps au tour + (CarIdxEstTime de l'autre - le mien)
CarIdxEstTime est le temps estimé pour aller de la ligne jusqu'à la position de la voiture : la formule
reste juste quand l'un a passé la ligne et pas l'autre. La tendance compare les écarts relevés à chaque
passage de ma ligne (au plus les 3 derniers tours). Hors course (essais, qualif), l'écart est celui des
meilleurs tours.
"""
import re
from collections import deque

from .pit import num

TREND_LAPS = 3        # tendance sur les 3 derniers tours au plus
STABLE = 0.05         # s/tour : en dessous, l'écart est stable
ALERT_AHEAD = 3.0     # s : annonce si on rattrape la voiture devant à moins de ça
ALERT_BEHIND = 1.5    # s : annonce si la voiture derrière revient à moins de ça
ALERT_RATE = 0.15     # s/tour : rythme minimal pour une annonce automatique
ALERT_EVERY = 2       # tours entre deux annonces automatiques du même côté


def parse_session(info):
    """Noms des pilotes {CarIdx: nom}, fiches {CarIdx: {irating, lic, sr}}, types de séance {SessionNum: type},
    voitures en piste {CarIdx: {name, number}} (sans voiture de sécurité ni spectateurs), temps au tour estimé."""
    drivers, profiles, cars = {}, {}, {}
    for block in re.split(r"\n\s*- CarIdx:", info)[1:]:
        idx = re.match(r"\s*(\d+)", block)
        name = re.search(r"\n\s*UserName:\s*([^\n]*)", block)
        if not idx or not name:
            continue
        i = int(idx[1])
        drivers[i] = name[1].strip().strip('"')
        number = re.search(r"\n\s*CarNumber:\s*\"?([^\"\n]*)", block)
        if not re.search(r"\n\s*(?:CarIsPaceCar|IsSpectator):\s*1", block):
            cars[i] = {"name": drivers[i], "number": number[1].strip() if number else ""}
        ir = re.search(r"\n\s*IRating:\s*(\d+)", block)
        lic = re.search(r"\n\s*LicString:\s*([A-Z]+)\s+([\d.]+)", block)
        profiles[i] = {"irating": int(ir[1]) if ir else 0,
                       "lic": lic[1] if lic else None, "sr": float(lic[2]) if lic else None}
    types = {int(n): t.strip().strip('"') for n, t in
             re.findall(r"SessionNum:\s*(\d+)\s*\n(?:\s+\w+:[^\n]*\n)*?\s+SessionType:\s*([^\n]+)", info)}
    est = re.search(r"DriverCarEstLapTime:\s*([\d.]+)", info)
    return {"drivers": drivers, "profiles": profiles, "cars": cars, "session_types": types, "est_lap": float(est[1]) if est else None}


def short_name(full):
    """« Jean Tremblay2 » → « Tremblay » (iRacing ajoute un chiffre aux homonymes)."""
    words = re.sub(r"\d+$", "", full or "").split()
    return words[-1] if words else (full or "?")


def is_race(snap, session):
    t = session.get("session_types", {}).get(snap.get("SessionNum", -1), "")
    return "race" in t.lower()


def neighbours(snap):
    """(voiture devant, voiture derrière) au classement de ma catégorie; None si personne ou pas de classement."""
    me = snap.get("PlayerCarIdx")
    pos = snap.get("CarIdxClassPosition") or snap.get("CarIdxPosition")
    cls = snap.get("CarIdxClass") or [0] * len(pos or [])
    if me is None or not pos or pos[me] <= 0:
        return None, None, False
    p, c = pos[me], cls[me]
    find = lambda q: next((i for i, v in enumerate(pos) if v == q and cls[i] == c and i != me), None)
    return find(p - 1), find(p + 1), True


def lap_ref(snap, session):
    last = snap.get("LapLastLapTime", 0.0)
    return last if last and last > 0 else session.get("est_lap") or 90.0


def relative(snap, idx, ref):
    """Temps sur la piste de la voiture idx par rapport à moi (positif : devant)."""
    me = snap["PlayerCarIdx"]
    laps, est = snap["CarIdxLap"], snap["CarIdxEstTime"]
    if laps[idx] < 0 or laps[me] < 0:
        return None
    return (laps[idx] - laps[me]) * ref + (est[idx] - est[me])


class Gaps:
    def __init__(self):
        self.hist = {}          # CarIdx → deque[(mon tour, écart relatif)] relevés à ma ligne
        self.my_lap = None
        self.said = {"ahead": -99, "behind": -99}

    def closing(self, idx):
        """Rythme auquel l'écart avec idx se referme (s/tour, positif : on se rapproche); None si inconnu."""
        h = self.hist.get(idx)
        if not h or len(h) < 2:
            return None
        (l0, r0), (l1, r1) = h[0], h[-1]
        if l1 <= l0:
            return None
        rate = (r1 - r0) / (l1 - l0)        # variation de l'écart relatif par tour
        return -rate if r1 > 0 else rate    # devant : il faut qu'il baisse; derrière : qu'il monte vers 0

    def update(self, snap, session, lang="fr"):
        """À chaque passage de ma ligne en course : relève les écarts, annonce si ça se rapproche."""
        if "CarIdxLap" not in snap or snap.get("PlayerCarIdx") is None:
            return []
        me = snap["PlayerCarIdx"]
        lap = snap["CarIdxLap"][me]
        if lap == self.my_lap:
            return []
        self.my_lap = lap
        if not is_race(snap, session):
            return []
        pit_road = snap.get("CarIdxOnPitRoad") or [False] * len(snap["CarIdxLap"])
        if pit_road[me]:
            self.hist.clear()               # mon arrêt fausse tous les écarts
            return []
        ref = lap_ref(snap, session)
        cls = snap.get("CarIdxClass") or [0] * len(pit_road)
        for i in range(len(pit_road)):
            if i == me or cls[i] != cls[me]:
                continue
            rel = relative(snap, i, ref)
            if rel is None or pit_road[i]:
                self.hist.pop(i, None)
                continue
            self.hist.setdefault(i, deque(maxlen=TREND_LAPS + 1)).append((lap, rel))
        return self.alerts(snap, session, lap, lang)

    def alerts(self, snap, session, lap, lang):
        ahead, behind, _ = neighbours(snap)
        out = []
        for side, idx, limit in (("ahead", ahead, ALERT_AHEAD), ("behind", behind, ALERT_BEHIND)):
            if idx is None or idx not in self.hist or lap - self.said[side] < ALERT_EVERY:
                continue
            gap, rate = abs(self.hist[idx][-1][1]), self.closing(idx)
            if gap < limit and rate is not None and rate >= ALERT_RATE:
                self.said[side] = lap
                out.append(self.phrase(side, idx, gap, rate, session, lang))
        return out

    def phrase(self, side, idx, gap, rate, session, lang):
        params = {"name": short_name(session.get("drivers", {}).get(idx)), "gap": num(gap, lang)}
        if rate is None:
            return f"gap_{side}", params
        if abs(rate) < STABLE:
            return f"gap_{side}_stable", params
        params["d"] = max(1, round(abs(rate) * 10))
        return f"gap_{side}_{'closing' if rate > 0 else 'opening'}", params

    def profile(self, side, idx, session, lang):
        """« Devant, Martin : 2345 d'iRating, licence B, SR 3,4 »."""
        p = session.get("profiles", {}).get(idx, {})
        params = {"name": short_name(session.get("drivers", {}).get(idx))}
        if not p.get("irating") or not p.get("lic"):
            return f"driver_{side}_unknown", params
        return f"driver_{side}", {**params, "ir": p["irating"], "lic": p["lic"], "sr": num(p["sr"], lang)}

    def answer(self, key, snap, session, lang):
        """Commande vocale (gap_ahead, gap_behind, gaps, driver_ahead, driver_behind) → liste de (phrase, paramètres)."""
        if snap is None or "CarIdxLap" not in snap:
            return [("no_data", {})]
        ahead, behind, ranked = neighbours(snap)
        if not ranked:
            return [("gap_no_position", {})]
        if key in ("driver_ahead", "driver_behind"):
            side, idx = ("ahead", ahead) if key == "driver_ahead" else ("behind", behind)
            if idx is None:
                return [("gap_leader" if side == "ahead" else "gap_last", {})]
            return [self.profile(side, idx, session, lang)]
        sides = {"gap_ahead": ["ahead"], "gap_behind": ["behind"], "gaps": ["ahead", "behind"]}[key]
        out = []
        for side in sides:
            idx = ahead if side == "ahead" else behind
            if idx is None:
                out.append(("gap_leader" if side == "ahead" else "gap_last", {}))
            elif is_race(snap, session):
                rel = relative(snap, idx, lap_ref(snap, session))
                if rel is None:
                    out.append(("no_data", {}))
                else:
                    out.append(self.phrase(side, idx, abs(rel), self.closing(idx), session, lang))
            else:
                best = snap.get("CarIdxBestLapTime") or []
                me = snap["PlayerCarIdx"]
                if not best or best[idx] <= 0 or best[me] <= 0:
                    out.append(("no_lap_time", {}))
                else:
                    out.append((f"gap_best_{side}", {"name": short_name(session.get("drivers", {}).get(idx)),
                                                      "gap": num(abs(best[me] - best[idx]), lang)}))
        return out
