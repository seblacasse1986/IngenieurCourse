"""Rythme (mes temps s'améliorent ou se dégradent) et conseils de pilotage, freinage par freinage.

Chaque tour propre est ramené sur une grille de points tous les 5 m (temps, vitesse, frein, accélérateur).
Les freinages sont repérés sur mon meilleur tour. Pour chacun, la médiane des 3 derniers tours est comparée
à mon passage le plus rapide (tours récents, et record gardé sur disque par voiture, circuit, sec ou mouillé).
Après un conseil, chaque passage dans ce virage est jugé aussitôt : suivi ou non, et quoi corriger.
La référence, c'est donc toujours moi : ça montre ce que je sais déjà faire, pas la limite de la voiture.

    python -m ingenieur.coach      # reprend les records dans Documents\\iRacing\\telemetry
"""
import glob
import json
import os
import re
import statistics
from bisect import bisect_right
from collections import deque

from .commands import lap_time
from .pit import num
from .irsdk import IbtFile, Snapshot
from .settings import path as settings_path
from .turns import number, turn_map
from .voice import text

STEP = 5.0            # m entre deux points de la grille
BRAKING = 0.10        # frein : au-delà, on freine
ON, FULL = 0.20, 0.90 # accélérateur : reprise, plein gaz
MIN_DROP = 15 / 3.6   # m/s : ralentissement minimal pour compter comme un freinage
BEFORE, AFTER = 100.0, 50.0   # m ajoutés avant le freinage et après le plein gaz
RECENT, KEEP = 3, 12  # tours jugés; tours gardés pour trouver le meilleur passage
MIN_LOSS = 0.06       # s : en dessous, le freinage est bon
SLOW = 1.03           # tour écarté du rythme s'il dépasse la médiane de 3 % (trafic, erreur)
TREND_EVERY = 4       # tours entre deux annonces de tendance
WET = 4               # TrackWetness à partir de laquelle le record « mouillé » s'applique
# seuils à partir desquels un écart avec mon meilleur passage explique la perte
LIMITS = {"brake": 8.0, "peak": 0.12, "gas": 8.0, "speed": 3 / 3.6, "coast": 0.3}
# ce que chaque conseil change, et la précision demandée pour le juger suivi
TARGET = {"coach_brake_later": ("brake", 5.0), "coach_brake_earlier": ("brake", 5.0), "coach_brake_softer": ("peak", 0.06),
          "coach_brake_harder": ("peak", 0.06), "coach_gas_earlier": ("gas", 5.0), "coach_carry_speed": ("speed", 1.5 / 3.6),
          "coach_no_coasting": ("coast", 0.15), "coach_line": ("time", 0.05)}
OPPOSITE = {"coach_brake_later": "coach_brake_earlier", "coach_brake_earlier": "coach_brake_later",
            "coach_brake_softer": "coach_brake_harder", "coach_brake_harder": "coach_brake_softer"}
TRIES = 3             # passages commentés par conseil
HEAR = 5.0            # s entre le conseil et le virage : en dessous, je n'ai pas eu le temps de l'entendre
SPOILED = 1.0         # s perdues : virage raté ou gêné, on ne juge pas les pédales
GAIN = 0.05           # s : en dessous, ni gain ni perte
MAX_METERS, MAX_KPH = 15, 5     # par petites étapes : jamais « freine 40 m plus tard » d'un coup


def parse_session(info):
    """Ma voiture (CarPath) : les records sont gardés par voiture et par circuit. Et le nombre de virages."""
    count = re.search(r"TrackNumTurns:\s*(\d+)", info)
    out = {"car": None, "num_turns": int(count[1]) if count else None}
    me = re.search(r"DriverCarIdx:\s*(\d+)", info)
    for block in re.split(r"\n\s*- CarIdx:", info)[1:]:
        idx, car = re.match(r"\s*(\d+)", block), re.search(r"\n\s*CarPath:\s*([^\n]+)", block)
        if me and idx and car and idx[1] == me[1]:
            out["car"] = car[1].strip().strip('"')
    return out


def resample(rows, n, first, last):
    """Colonnes temps, vitesse, frein, gaz et courbure aux points first à last d'une grille de n points."""
    pcts, cols = [r[0] for r in rows], {c: [] for c in "tvbgk"}
    for i in range(first, last + 1):
        x = i / n
        j = min(max(bisect_right(pcts, x), 1), len(rows) - 1)
        a, b = rows[j - 1], rows[j]
        k = min(1.0, max(0.0, (x - a[0]) / (b[0] - a[0])))
        for col, c in zip("tvbgk", range(1, 6)):
            cols[col].append(a[c] + k * (b[c] - a[c]))
    return cols


def grid(samples, end, length):
    """[(pct, temps, vitesse, frein, gaz, courbure)] d'un tour, fini à l'instant end → colonnes tous les STEP mètres;
    None si le tour est incomplet."""
    if len(samples) < 100 or samples[0][0] > 0.01 or samples[-1][0] < 0.99:
        return None
    rows = [samples[0]]
    for s in samples[1:]:
        if s[0] > rows[-1][0]:
            rows.append(s)
        elif rows[-1][0] - s[0] > 0.002:
            return None               # reculé : tête-à-queue ou remorquage
    if any(b[0] - a[0] > 0.01 for a, b in zip(rows, rows[1:])):
        return None
    start = rows[0][1]
    n = round(length / STEP)
    cols = resample(rows, n, 0, n - 1)
    cols["t"] = [t - start for t in cols["t"]]
    cols["lap"] = end - start
    return cols


def corners(lap):
    """Freinages du tour : [{start, end}] en indices de grille. Deux coups de frein sans plein gaz entre
    les deux forment un seul freinage."""
    b, g, v = lap["b"], lap["g"], lap["v"]
    n, out, i = len(b), [], 0
    while i < n:
        if b[i] <= BRAKING:
            i += 1
            continue
        full = next((j for j in range(i, n) if g[j] > FULL and b[j] <= BRAKING), n - 1)
        if v[i] - min(v[i:full + 1]) >= MIN_DROP:
            out.append({"brake": i, "full": full})
        i = full + 1
    for k, c in enumerate(out):
        prev, nxt = out[k - 1]["full"] if k else 0, out[k + 1]["brake"] if k + 1 < len(out) else n
        c["start"] = max(prev, c["brake"] - round(BEFORE / STEP))
        c["end"] = min(nxt, n - 5, c["full"] + round(AFTER / STEP))
    return out


def measure(lap, c, first=0):
    """Ce que j'ai fait dans ce freinage : temps, point de freinage, pression, vitesse mini, reprise des gaz.
    first : point de la grille où commence lap (0 pour un tour entier)."""
    t, v, b, g = lap["t"], lap["v"], lap["b"], lap["g"]
    a, z = c["start"] - first, c["end"] - first
    apex = min(range(a, z + 1), key=v.__getitem__)
    brake = next((i for i in range(a, apex + 1) if b[i] > BRAKING), apex)
    gas = next((i for i in range(apex, z + 1) if g[i] > ON), z)
    full = next((i for i in range(apex, z + 1) if g[i] > FULL), z)
    coast = sum(t[i + 1] - t[i] for i in range(brake, full) if b[i] < 0.05 and g[i] < 0.05)
    return {"time": t[z] - t[a], "brake": (brake + first) * STEP, "peak": max(b[a:apex + 1]), "speed": v[apex],
            "gas": ((gas + full) / 2 + first) * STEP, "coast": coast}


def tenths(seconds, lang):
    """0,3 → « 3 dixièmes »; 1,1 → « 1,1 seconde »."""
    d = max(1, round(abs(seconds) * 10))
    if d < 10:
        return f"{d} {'dixième' if lang == 'fr' else 'tenth'}{'s' if d > 1 else ''}"
    plural = d >= 20 if lang == "fr" else d != 10
    return f"{num(d / 10, lang)} {'seconde' if lang == 'fr' else 'second'}{'s' if plural else ''}"


def diagnose(now, best):
    """Écart le plus marqué avec mon meilleur passage → (conseil, paramètres). Le frein d'abord : une vitesse
    trop basse au milieu du virage ou des gaz tardifs en sont souvent la conséquence."""
    d = {k: now[k] - best[k] for k in now}
    s = {k: d[k] / LIMITS[k] for k in LIMITS}
    m = lambda x: min(MAX_METERS, max(5, 5 * round(abs(x) / 5)))
    late_exit = s["gas"] >= 1 or s["speed"] <= -1
    brakes = [(-s["brake"], "coach_brake_later", {"m": m(d["brake"])}),
              (s["brake"] if late_exit else 0, "coach_brake_earlier", {"m": m(d["brake"])}),
              (s["peak"], "coach_brake_softer", {}),
              (-s["peak"] if s["brake"] <= 0 else 0, "coach_brake_harder", {})]
    others = [(s["gas"], "coach_gas_earlier", {"m": m(d["gas"])}),
              (-s["speed"], "coach_carry_speed", {"k": min(MAX_KPH, max(1, round(-d["speed"] * 3.6)))})]
    for causes in (brakes, others, [(s["coast"], "coach_no_coasting", {})]):
        score, key, params = max(causes, key=lambda c: c[0])
        if score >= 1:
            return key, params
    return "coach_line", {}


def amount(key, now, goal):
    """Paramètres d'un conseil : ce qu'il reste à changer."""
    if key in ("coach_brake_later", "coach_brake_earlier", "coach_gas_earlier"):
        return {"m": min(MAX_METERS, max(5, 5 * round(abs(now - goal) / 5)))}
    if key == "coach_carry_speed":
        return {"k": min(MAX_KPH, max(1, round(abs(now - goal) * 3.6)))}
    return {}


def judge(key, before, now, best):
    """Conseil key suivi? before : mes tours d'avant; now : ce passage; best : mon meilleur passage.
    Renvoie (verdict, conseil suivant ou None, paramètres) : good, same, slower, partly, no, over, spoiled."""
    gain = before["time"] - now["time"]
    if gain < -SPOILED:
        return "spoiled", None, {}
    if now["time"] <= best["time"]:
        return "good", None, {}            # jamais fait mieux : peu importe comment
    what, tol = TARGET[key]
    if what == "time":
        return ("good", None, {}) if gain >= GAIN else ("no", key, {})
    cap = {"brake": MAX_METERS, "gas": MAX_METERS, "speed": MAX_KPH / 3.6}.get(what, 99)
    way = 1 if best[what] > before[what] else -1
    need = min(cap, abs(best[what] - before[what]))
    done = (now[what] - before[what]) * way
    if key in OPPOSITE and (now[what] - best[what]) * way > LIMITS[what]:
        return "over", OPPOSITE[key], amount(OPPOSITE[key], now[what], best[what])
    if done < need - tol:
        return "partly" if done >= 0.4 * need else "no", key, amount(key, now[what], before[what] + way * need)
    if gain >= GAIN:
        return "good", None, {}
    other, params = diagnose(now, best)                 # suivi, mais autre chose coûte du temps
    if other in (key, "coach_line"):
        other, params = None, {}
    return "slower" if gain <= -GAIN else "same", other, params


class Records:
    """Mon meilleur tour par voiture, circuit et état de la piste (un fichier JSON chacun)."""

    def __init__(self, folder=None):
        self.folder = folder or os.path.join(os.path.dirname(settings_path()), "tours")

    def file(self, session, wet):
        if not session.get("car") or not session.get("track"):
            return None
        name = re.sub(r"[^\w-]+", "_", f"{session['car']}__{session['track']}__{'wet' if wet else 'dry'}")
        return os.path.join(self.folder, name + ".json")

    def load(self, session, wet):
        f = self.file(session, wet)
        try:
            with open(f, encoding="utf-8") as fh:
                lap = json.load(fh)
        except (OSError, ValueError, TypeError):
            return None
        return lap if len(lap.get("t", [])) == round((session.get("track_len") or 0) / STEP) else None

    def save(self, session, wet, lap):
        f = self.file(session, wet)
        if f is None:
            return
        try:
            os.makedirs(self.folder, exist_ok=True)
            with open(f, "w", encoding="utf-8") as fh:
                json.dump({k: [round(x, 5 if k == "k" else 3) for x in v] if isinstance(v, list) else round(v, 3) for k, v in lap.items()}, fh)
        except OSError:
            pass


class Coach:
    def __init__(self, records=None):
        self.records = records or Records()
        self.key, self.record = None, None
        self.auto = True                   # conseils donnés sans qu'on les demande
        self.reset()

    def reset(self):
        self.lap, self.samples, self.clean, self.incidents = None, [], False, 0
        self.laps = deque(maxlen=KEEP)     # tours propres récents (grilles)
        self.times = []                    # [(tour, temps)] propres
        self.best = None                   # meilleur temps de la séance
        self.trend_lap = self.best_lap = -99
        self.num, self.clock = None, 0.0
        self.follow = []                   # conseils donnés, à vérifier au prochain passage

    # --- suivi -----------------------------------------------------------------
    def update(self, snap, session, lang="fr"):
        num, now, lap = snap.get("SessionNum", 0), snap.get("SessionTime", 0.0), snap.get("Lap", 0)
        if num != self.num or now < self.clock - 5:
            self.reset()
            self.num = num
        self.clock = now
        if "LapDistPct" not in snap or not snap.get("IsOnTrack", True) or not session.get("track_len"):
            self.lap = None
            return []
        wet = snap.get("TrackWetness", 0) >= WET
        key = session.get("car"), session.get("track"), wet
        if key != self.key:                # autre voiture, autre circuit, ou piste devenue mouillée
            self.key, self.record = key, self.records.load(session, wet)
            self.laps.clear()
            self.follow = []
            self.times, self.best = [], None
            self.clean = False             # tour à cheval sur les deux : ne compte pas
        out = []
        incidents = snap.get("PlayerCarMyIncidentCount", 0)
        if lap != self.lap:
            if self.lap is not None and lap == self.lap + 1 and self.clean and incidents == self.incidents:
                done = grid(self.samples, now, session["track_len"])
                if done:
                    out = self.finished(self.lap, done, session, wet, lang)
            racing = snap.get("SessionState", 4) == 4
            self.lap, self.samples, self.incidents, self.clean = lap, [], incidents, racing and lap >= 1
        if snap.get("OnPitRoad", False):
            self.clean = False
        if self.clean:
            self.samples.append((snap["LapDistPct"], now, snap.get("Speed", 0.0), snap.get("Brake", 0.0),
                                 snap.get("Throttle", 0.0), snap.get("YawRate", 0.0) / max(snap.get("Speed", 0.0), 5.0), incidents))
        n = round(session["track_len"] / STEP)
        return out + self.check(lap, int(snap["LapDistPct"] * n), n, lang)

    # --- a-t-on suivi le conseil? --------------------------------------------------
    def check(self, lap, i, n, lang):
        """À la sortie d'un virage qui a reçu un conseil : commente mon passage."""
        for f in self.follow:
            c = f["corner"]
            if not c["end"] <= i <= c["end"] + 20 or f["seen"] == lap:
                continue
            f["seen"] = lap
            rows = [s for s in self.samples if (c["start"] - 4) <= s[0] * n <= (c["end"] + 4)]
            if len(rows) < 20 or rows[0][0] * n > c["start"] or rows[0][1] < f["given"] + HEAR or any(b[0] <= a[0] or b[0] - a[0] > 0.01 for a, b in zip(rows, rows[1:])):
                continue                   # passage incomplet, stands, ou conseil donné trop tard
            now = measure(resample(rows, n, c["start"], c["end"]), c, c["start"])
            verdict, tip, params = judge(f["key"], f["before"], now, f["best"])
            if rows[0][6] != rows[-1][6]:
                verdict, tip = "spoiled", None      # incident dans le virage
            f["tries"] += 1
            last = f["tries"] >= TRIES
            if last or tip is None and verdict != "spoiled":
                self.follow = [x for x in self.follow if x is not f]
            if last and verdict == "spoiled":
                return []
            said = {"where": f["where"], "d": tenths(f["before"]["time"] - now["time"], lang)}
            if tip and tip != f["key"]:    # nouveau conseil : on part de ce passage, mais le temps reste comparé à avant
                f["key"], f["before"] = tip, {**now, "time": f["before"]["time"]}
            if tip:
                return [(f"check_{verdict}_tip", {**said, "tip": text(tip, lang, **params)})]
            return [(f"check_{verdict}", said)]
        return []

    def finished(self, lap, done, session, wet, lang):
        """Tour propre terminé : le garde, et annonce un record de séance ou une tendance."""
        t = done["lap"]
        if self.times and t > SLOW * statistics.median(x for _, x in self.times[-8:]):
            return []                      # trafic ou erreur : ni rythme, ni conseils
        self.laps.append(done)
        self.times.append((lap, t))
        if self.record is None or t < self.record["lap"]:
            self.record = done
            self.records.save(session, wet, done)
        previous, self.best = self.best, min(t, self.best or t)
        if previous and t < previous - 0.05 and len(self.times) > 3 and lap - self.best_lap >= 2:
            self.best_lap = lap
            return [("pace_best", {"t": lap_time(t, lang)})]
        change = self.trend()
        if change is None or lap - max(self.trend_lap, self.best_lap) < TREND_EVERY:
            return []
        limit = max(0.15, 0.0015 * t)
        if abs(change) < limit:
            return []
        self.trend_lap = lap
        d = {"d": tenths(change, lang)}
        if change < 0:
            return [("pace_better", d)]
        return [("pace_worse", d)] + (self.advice(1, lang, session) if self.auto else [])

    def trend(self):
        """Médiane des 3 derniers tours propres moins celle des 3 d'avant (négatif : je vais plus vite)."""
        t = [x for _, x in self.times]
        if len(t) < 2 * RECENT:
            return None
        return statistics.median(t[-RECENT:]) - statistics.median(t[-2 * RECENT:-RECENT])

    # --- conseils ----------------------------------------------------------------
    def losses(self):
        """[(temps perdu, rang du freinage, mes derniers tours, mon meilleur passage, freinage)], du pire au meilleur."""
        laps = list(self.laps)
        if len(laps) < RECENT or self.record is None:
            return None
        out = []
        for n, c in enumerate(corners(self.record), 1):
            seen = [measure(l, c) for l in laps]
            now = {k: statistics.median(m[k] for m in seen[-RECENT:]) for k in seen[0]}
            best = min(seen + [measure(self.record, c)], key=lambda m: m["time"])
            out.append((now["time"] - best["time"], n, now, best, c))
        return sorted(out, key=lambda x: -x[0])

    def where(self, n, c, session, lang):
        """« Virage 5 », ou « Freinage 3 » si on ne connaît pas les numéros de ce circuit."""
        curve = self.record.get("k") or next((l["k"] for l in list(self.laps) if l.get("k")), None)
        size = len(self.record["t"])
        turn = number(turn_map(session.get("track"), session.get("num_turns"), curve, STEP), c["brake"] / size, c["full"] / size)
        return text("place_turn", lang, n=turn) if turn else text("place_braking", lang, n=n)

    def advice(self, count, lang, session):
        """Les count virages où je perds le plus, et quoi changer. Le prochain passage sera vérifié."""
        out, follow = [], []
        for loss, n, now, best, c in (self.losses() or [])[:count]:
            if loss < MIN_LOSS:
                break
            key, params = diagnose(now, best)
            where = self.where(n, c, session, lang)
            out.append(("coach_tip", {"where": where, "tip": text(key, lang, **params), "d": tenths(loss, lang)}))
            follow.append({"corner": c, "where": where, "key": key, "before": now, "best": best, "tries": 0, "seen": None,
                           "given": self.clock})
        self.follow = follow
        return out

    def answer(self, key, lang, session):
        if key == "coach":
            if self.losses() is None:
                return [("coach_wait", {})]
            return self.advice(2, lang, session) or [("coach_good", {})]
        if not self.times:
            return [("no_lap_time", {})]
        last = self.times[-1][1]
        gap = last - self.best
        out = [("pace_last_best" if gap < 0.05 else "pace_last", {"t": lap_time(last, lang), "d": tenths(gap, lang)})]
        change = self.trend()
        if change is not None:
            out.append(("pace_stable", {}) if abs(change) < 0.15 else
                       ("pace_better" if change < 0 else "pace_worse", {"d": tenths(change, lang)}))
        return out


# --- reprise des records dans les télémétries enregistrées -----------------------
def best_lap_in(path):
    """(infos de séance, mouillé?, grille) du meilleur tour propre d'un .ibt, ou None."""
    from .pitlane import parse_session as parse_track
    ibt = IbtFile(path)
    try:
        size, base = ibt.layout.buf_len, ibt.start_offset
        snap = lambda r: Snapshot(ibt.layout, ibt.data[base + r * size:base + (r + 1) * size])
        session = {**parse_track(ibt.session_info), **parse_session(ibt.session_info)}
        if not session["car"] or not session["track_len"] or not len(ibt):
            return None
        marks, prev, prev_r = [], snap(0)["Lap"], 0      # premières images de chaque tour
        for r in range(30, len(ibt), 30):
            lap = snap(r)["Lap"]
            if lap != prev:
                lo, hi = prev_r, r
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    lo, hi = (mid, hi) if snap(mid)["Lap"] == prev else (lo, mid)
                marks.append((hi, lap, prev))
            prev, prev_r = lap, r
        spans = [(snap(z)["SessionTime"] - snap(a)["SessionTime"], a, z) for (a, lap, _), (z, nxt, before)
                 in zip(marks, marks[1:]) if lap >= 1 and before == lap and nxt == lap + 1]
        for t, a, z in sorted(spans):
            if t < 20:
                continue
            rows = [snap(r) for r in range(a, z)]
            if (any(s["OnPitRoad"] or not s["IsOnTrack"] for s in rows)
                    or rows[0].get("PlayerCarMyIncidentCount", 0) != snap(z).get("PlayerCarMyIncidentCount", 0)):
                continue
            done = grid([(s["LapDistPct"], s["SessionTime"], s["Speed"], s["Brake"], s["Throttle"],
                          s.get("YawRate", 0.0) / max(s["Speed"], 5.0)) for s in rows],
                        snap(z)["SessionTime"], session["track_len"])
            if done:
                return session, rows[len(rows) // 2].get("TrackWetness", 0) >= WET, done
        return None
    finally:
        ibt.close()


def import_records(files, records, log=print):
    kept = 0
    for f in files:
        try:
            found = best_lap_in(f)
        except (OSError, ValueError, KeyError, IndexError, ZeroDivisionError) as e:
            log(f"{os.path.basename(f)} : illisible ({type(e).__name__})")
            continue
        if found:
            session, wet, lap = found
            old = records.load(session, wet)
            if old is None or lap["lap"] < old["lap"] or "k" not in old and lap["lap"] < old["lap"] + 0.02:
                records.save(session, wet, lap)
                kept += 1
    return kept


if __name__ == "__main__":
    folder = os.path.join(os.path.expanduser("~"), "Documents", "iRacing", "telemetry", "*.ibt")
    found = glob.glob(folder)
    print(f"{len(found)} télémétries à lire…", flush=True)
    print(import_records(found, Records()), "records gardés")
