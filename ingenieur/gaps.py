"""Écarts avec les pilotes devant et derrière (même catégorie), et tendance : qui rattrape qui.

En course, l'écart est un temps sur la piste :
    écart = (tours de l'autre - mes tours) × temps au tour + (CarIdxEstTime de l'autre - le mien)
CarIdxEstTime est le temps estimé pour aller de la ligne jusqu'à la position de la voiture : la formule
reste juste quand l'un a passé la ligne et pas l'autre. La tendance compare les écarts relevés à chaque
passage de ma ligne (au plus les 3 derniers tours). Hors course (essais, qualif), l'écart est celui des
meilleurs tours.

« Écart devant / derrière » donne d'abord la voiture la plus proche sur la piste, toutes catégories (retardataires
compris), puis celle du classement si ce n'est pas la même. Hors course, le classement est celui des meilleurs tours.
"""
import re
from collections import deque

from .pit import num
from .voice import text

TREND_LAPS = 3        # tendance sur les 3 derniers tours au plus
STABLE = 0.05         # s/tour : en dessous, l'écart est stable
ALERT_AHEAD = 3.0     # s : annonce si on rattrape la voiture devant à moins de ça
ALERT_BEHIND = 1.5    # s : annonce si la voiture derrière revient à moins de ça
ALERT_RATE = 0.15     # s/tour : rythme minimal pour une annonce automatique
ALERT_EVERY = 2       # tours entre deux annonces automatiques du même côté


def parse_session(info):
    """Noms des pilotes {CarIdx: nom}, fiches {CarIdx: {irating, lic, sr}}, types de séance {SessionNum: type},
    voitures en piste {CarIdx: {name, number}} (sans voiture de sécurité ni spectateurs), temps au tour estimé (le mien,
    et celui de la catégorie de chacun)."""
    drivers, profiles, cars, class_est, classes = {}, {}, {}, {}, {}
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
        cls = re.search(r"\n\s*CarClassID:\s*(\d+)", block)
        if cls:
            classes[i] = int(cls[1])
        lap = re.search(r"\n\s*CarClassEstLapTime:\s*([\d.]+)", block)
        if lap and float(lap[1]) > 0:
            class_est[i] = float(lap[1])
        ir = re.search(r"\n\s*IRating:\s*(\d+)", block)
        lic = re.search(r"\n\s*LicString:\s*([A-Z]+)\s+([\d.]+)", block)
        profiles[i] = {"irating": int(ir[1]) if ir else 0,
                       "lic": lic[1] if lic else None, "sr": float(lic[2]) if lic else None}
    types = {int(n): t.strip().strip('"') for n, t in
             re.findall(r"SessionNum:\s*(\d+)\s*\n(?:\s+\w+:[^\n]*\n)*?\s+SessionType:\s*([^\n]+)", info)}
    est = re.search(r"DriverCarEstLapTime:\s*([\d.]+)", info)
    return {"drivers": drivers, "profiles": profiles, "cars": cars, "session_types": types, "class_est": class_est, "classes": classes,
            "best_laps": best_laps(info),
            "est_lap": float(est[1]) if est else None}


def best_laps(info):
    """{SessionNum: {CarIdx: meilleur tour}} des résultats du YAML : garde aussi les pilotes déjà partis."""
    out = {}
    for block in re.split(r"\n\s*- SessionNum:", info)[1:]:
        rows = re.findall(r"\n\s*CarIdx:\s*(\d+)\n(?:(?!\s*- |\s*CarIdx:).*\n)*?\s*FastestTime:\s*([\d.]+)",
                          block.split("ResultsFastestLap:")[0].split("\nDriverInfo:")[0])
        out[int(re.match(r"\s*(\d+)", block)[1])] = {int(i): float(t) for i, t in rows if float(t) > 0}
    return out


def short_name(full):
    """« Jean Tremblay2 » → « Tremblay » (iRacing ajoute un chiffre aux homonymes)."""
    words = re.sub(r"\d+$", "", full or "").split()
    return words[-1] if words else (full or "?")


def is_race(snap, session):
    t = session.get("session_types", {}).get(snap.get("SessionNum", -1), "")
    return "race" in t.lower()


def by_best_lap(snap, session):
    """Vrai en essais et en qualif : le classement est celui des meilleurs tours."""
    return bool((session or {}).get("session_types", {}).get(snap.get("SessionNum", -1))) and not is_race(snap, session)


def session_bests(snap, session):
    """Meilleur tour de chaque voiture dans cette séance (0 : aucun) : télémétrie et résultats du YAML réunis."""
    live = snap.get("CarIdxBestLapTime") or []
    known = session.get("best_laps", {}).get(snap.get("SessionNum", -1), {})
    out = []
    for i in range(max([len(live), *(k + 1 for k in known)])):
        times = [t for t in (live[i] if i < len(live) else 0, known.get(i, 0)) if t > 0]
        out.append(min(times, default=0))
    return out


def positions(snap, session):
    """(position dans sa catégorie, catégorie) de chaque voiture; position 0 : pas classée."""
    if not by_best_lap(snap, session):
        pos = snap.get("CarIdxClassPosition") or snap.get("CarIdxPosition") or []
        return pos, snap.get("CarIdxClass") or [0] * len(pos)
    best = session_bests(snap, session)
    live, known, cars = snap.get("CarIdxClass") or [], session.get("classes", {}), session.get("cars")
    cls = [known.get(i, live[i] if i < len(live) else 0) for i in range(len(best))]
    pos, count = [0] * len(best), {}
    for t, i in sorted((t, i) for i, t in enumerate(best) if t > 0 and (not cars or i in cars)):
        pos[i] = count[cls[i]] = count.get(cls[i], 0) + 1
    return pos, cls


def neighbours(snap, session):
    """(voiture devant, voiture derrière) au classement de ma catégorie; None si personne ou pas de classement."""
    me = snap.get("PlayerCarIdx")
    pos, cls = positions(snap, session)
    if me is None or me >= len(pos) or pos[me] <= 0:
        return None, None, False
    p, c = pos[me], cls[me]
    find = lambda q: next((i for i, v in enumerate(pos) if v == q > 0 and cls[i] == c and i != me), None)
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


def on_track(snap, session):
    """{"ahead", "behind" : (CarIdx, secondes)} : voiture la plus proche sur la piste de chaque côté, à moins d'un
    demi-tour, toutes catégories; None s'il n'y en a pas."""
    out = {"ahead": None, "behind": None}
    me, pct = snap.get("PlayerCarIdx"), snap.get("CarIdxLapDistPct")
    if me is None or not pct or pct[me] < 0:
        return out
    road = snap.get("CarIdxOnPitRoad") or [False] * len(pct)
    near = {"ahead": [], "behind": []}
    for i in session.get("cars") or range(len(pct)):
        if i == me or i >= len(pct) or pct[i] < 0 or road[i]:
            continue
        d = (pct[i] - pct[me] + 0.5) % 1 - 0.5          # juste aussi de part et d'autre de la ligne
        near["ahead" if d > 0 else "behind"].append((abs(d), i))
    for side, cars in near.items():
        if cars:
            d, i = min(cars)
            out[side] = i, track_time(snap, session, i, d)
    return out


def track_time(snap, session, idx, part):
    """Secondes entre idx et moi, séparés d'une fraction part du tour. Le temps estimé d'une autre catégorie
    est ramené au mien; sans cette donnée, part × temps au tour."""
    me, est, laps = snap["PlayerCarIdx"], snap.get("CarIdxEstTime"), session.get("class_est", {})
    cls = snap.get("CarIdxClass") or [0] * (max(me, idx) + 1)
    ref = laps.get(me) or session.get("est_lap") or lap_ref(snap, session)
    scale = 1.0 if cls[idx] == cls[me] else ref / laps[idx] if idx in laps and me in laps else None
    if not est or scale is None:
        return part * ref
    return abs((est[idx] * scale - est[me] + ref / 2) % ref - ref / 2)


def standings(snap, session):
    """neighbours(), mais à jour pendant le tour : iRacing ne refait le classement qu'à la ligne, et une voiture
    que je viens de dépasser y resterait devant moi."""
    ahead, behind, ranked = neighbours(snap, session)
    pct, laps, me = snap.get("CarIdxLapDistPct"), snap.get("CarIdxLap"), snap.get("PlayerCarIdx")
    if not ranked or not pct or not is_race(snap, session) or snap.get("SessionState", 4) != 4 or pct[me] < 0:
        return ahead, behind, ranked
    pos = snap.get("CarIdxClassPosition") or snap.get("CarIdxPosition")
    cls = snap.get("CarIdxClass") or [0] * len(pos)
    there = lambda i: laps[i] >= 0 and pct[i] >= 0
    gone = lambda i: laps[i] + pct[i] - laps[me] - pct[me]
    others = [i for i in range(len(pos)) if i != me and pos[i] > 0 and cls[i] == cls[me] and there(i)]
    front = min((i for i in others if gone(i) > 0), key=gone, default=None)
    back = max((i for i in others if gone(i) <= 0), key=gone, default=None)
    # une voiture au garage n'a plus de place sur la piste : on garde alors le classement d'iRacing
    if front is None and ahead is not None and not there(ahead):
        front = ahead
    if back is None and behind is not None and not there(behind):
        back = behind
    return front, back, ranked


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
        ahead, behind, _ = neighbours(snap, session)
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
        if key in ("driver_ahead", "driver_behind"):
            ahead, behind, ranked = neighbours(snap, session)
            if not ranked:
                return [("gap_no_position", {})]
            side, idx = ("ahead", ahead) if key == "driver_ahead" else ("behind", behind)
            if idx is None:
                return [("gap_leader" if side == "ahead" else "gap_last", {})]
            return [self.profile(side, idx, session, lang)]
        sides = {"gap_ahead": ["ahead"], "gap_behind": ["behind"], "gaps": ["ahead", "behind"]}[key]
        ahead, behind, ranked = standings(snap, session)
        near, out = on_track(snap, session), []
        if not ranked and not any(near[side] for side in sides):
            return [("gap_no_position", {})]
        for side in sides:
            idx = ahead if side == "ahead" else behind
            key, params, same = self.ranked(side, idx, snap, session, lang) if ranked else ("gap_no_position", {}, False)
            if near[side] is None or same and near[side][0] == idx:
                out.append((key, params))           # personne de proche, ou c'est la même voiture : une seule phrase
                continue
            name = short_name(session.get("drivers", {}).get(near[side][0]))
            out.append((f"gap_track_{side}", {"name": name, "gap": num(near[side][1], lang)}))
            if key in ("gap_leader", "gap_last"):
                out.append((f"{key}_ranked", {}))
            elif key not in ("no_data", "no_lap_time", "gap_no_position"):
                said = text(key, lang, **params)
                out.append(("gap_ranked", {"said": said[0].lower() + said[1:]}))
        return out

    def ranked(self, side, idx, snap, session, lang):
        """Écart avec la voiture idx du classement → (phrase, paramètres, dans le même tour que moi?)."""
        if idx is None:
            return "gap_leader" if side == "ahead" else "gap_last", {}, False
        if is_race(snap, session):
            ref = lap_ref(snap, session)
            rel = relative(snap, idx, ref)
            if rel is None:
                return "no_data", {}, False
            return *self.phrase(side, idx, abs(rel), self.closing(idx), session, lang), abs(rel) < 0.6 * ref
        best, me = session_bests(snap, session), snap["PlayerCarIdx"]
        if not best or best[idx] <= 0 or best[me] <= 0:
            return "no_lap_time", {}, False
        return f"gap_best_{side}", {"name": short_name(session.get("drivers", {}).get(idx)),
                                    "gap": num(abs(best[me] - best[idx]), lang)}, False
