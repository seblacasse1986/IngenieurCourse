"""Temps perdu à un arrêt au stand, et endroit où on ressort : position, voitures devant et derrière.

Temps perdu = voie des stands à la vitesse limite + service - le temps normal sur ce bout de piste.
Mesuré sur la Ferrari 296 GT3 (télémétries de l'utilisateur, 2026) : 43 L puis quatre pneus = 37,8 s;
Zandvoort, 20 L sans pneus = 30,4 s perdues en tout (modèle : 29).

Essence et pneus ensemble, ou l'un après l'autre? Ça dépend de la série (IMSA et DTM : ensemble; endurance
SimCube : l'un après l'autre). iRacing ne donne que le numéro de série : on retient la réponse par série,
dite à la voix ou mesurée au premier arrêt. Par défaut : l'un après l'autre.

L'entrée et la sortie de la voie (fraction du tour) viennent de pitlanes.json, puis s'apprennent en
regardant les voitures passer.
"""
import json
import os
import re
import statistics

from .gaps import is_race, lap_ref, relative, short_name
from .pit import F_FUEL, F_LF, F_LR, F_RF, F_RR, num
from .settings import path as settings_path

FUEL_RATE = 2.5         # L/s (GT3, donné par l'utilisateur; mesuré 2,6)
FUEL_FIXED = 1.25       # s : brancher et débrancher
TIRE_TIME = 5.0         # s par pneu (quatre pneus : 20 s)
MANOEUVRE = 3.7         # s : ralentir vers son emplacement, attendre l'équipe, repartir
OUTSIDE = 7.0           # s perdues hors de la voie : freinage avant l'entrée, relance après la sortie
DEFAULT_LOSS = 22.0     # s : passage sans service, quand la voie n'est pas connue
CLEAR_AHEAD, CLEAR_BEHIND = 3.0, 2.0    # s : au-delà, c'est libre
TIRES = (F_LF, F_RF, F_LR, F_RR)
MAX_JUMP = 0.01         # tour : un déplacement plus grand entre deux images = remorquage
SAMPLES = 9
SERIES = "séries"       # clé du fichier : {numéro de série: essence et pneus ensemble?}
SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pitlanes.json")


def parse_session(info):
    """Circuit, longueur (m), vitesse limite aux stands (m/s) et série."""
    ids = [re.search(rf"\n\s*{k}:\s*(\d+)", info) for k in ("SeriesID", "LeagueID")]
    name = re.search(r"\n\s*TrackName:\s*\"?([^\"\n]+)", info)
    length = re.search(r"TrackLength:\s*([\d.]+)\s*km", info)
    limit = re.search(r"TrackPitSpeedLimit:\s*([\d.]+)\s*(kph|mph)", info)
    return {"track": name[1].strip() if name else None, "series": "/".join(m[1] if m else "0" for m in ids),
            "track_len": float(length[1]) * 1000 if length else None,
            "pit_limit": float(limit[1]) / (3.6 if limit[2] == "kph" else 2.23694) if limit else None}


def fuel_time(liters):
    return liters / FUEL_RATE + FUEL_FIXED if liters > 0 else 0.0


class PitLanes:
    def __init__(self, file=None):
        self.file = file or os.path.join(os.path.dirname(settings_path()), "pitlanes.json")
        self.lanes = {}
        for f in (SEED, self.file):
            try:
                with open(f, encoding="utf-8") as fh:
                    self.lanes.update(json.load(fh))
            except (OSError, ValueError):
                pass
        self.stop = None        # mon arrêt en cours : (début, essence, pneus cochés, réparation?)
        self.prev = None        # (OnPitRoad, LapDistPct) de l'image précédente

    def observe(self, snap, session):
        """Relève où les voitures entrent dans la voie des stands et en sortent."""
        road, pct = snap.get("CarIdxOnPitRoad"), snap.get("CarIdxLapDistPct")
        prev, self.prev = self.prev, (road, pct)
        track = session.get("track")
        if not track or not road or not pct or not prev or not prev[0] or not prev[1] or road == prev[0]:
            return
        for was, now, p0, p1 in zip(prev[0], road, prev[1], pct):
            if was != now and p0 >= 0 and p1 >= 0 and 0 < (p1 - p0) % 1 < MAX_JUMP:
                marks = self.lanes.setdefault(track, {}).setdefault("entry" if now else "exit", [])
                marks.append(round(p1, 4))
                del marks[:-SAMPLES]
                self.save()

    # --- essence et pneus ensemble? ----------------------------------------------
    def together(self, session):
        """True, False, ou None si on ne sait pas encore pour cette série."""
        return self.lanes.get(SERIES, {}).get(session.get("series"))

    def set_together(self, session, value):
        if session.get("series") and self.together(session) != value:
            self.lanes.setdefault(SERIES, {})[session["series"]] = value
            self.save()

    def watch_stop(self, snap, session):
        """Mesure mon arrêt : sa durée dit si l'essence et les pneus se sont faits ensemble."""
        now, active = snap.get("SessionTime", 0.0), snap.get("PitstopActive", False)
        if active and self.stop is None:
            flags = snap.get("PitSvFlags", 0)
            repair = snap.get("PitRepairLeft", 0) > 0 or snap.get("PitOptRepairLeft", 0) > 0
            self.stop = now, snap.get("FuelLevel", 0.0), sum(bool(flags & f) for f in TIRES), repair
        elif not active and self.stop is not None:
            (start, fuel0, tires, repair), self.stop = self.stop, None
            fuel, rubber = fuel_time(snap.get("FuelLevel", 0.0) - fuel0), tires * TIRE_TIME
            took = now - start
            if repair or min(fuel, rubber) < 5:
                return                  # trop court pour trancher
            both, split = abs(took - max(fuel, rubber)), abs(took - fuel - rubber)
            if min(both, split) < 2:
                self.set_together(session, both < split)

    def service_time(self, session, liters, tires):
        fuel, rubber = fuel_time(liters), tires * TIRE_TIME
        return max(fuel, rubber) if self.together(session) else fuel + rubber

    def tire_cost(self, session, liters):
        """Temps ajouté à l'arrêt par quatre pneus."""
        return self.service_time(session, liters, 4) - self.service_time(session, liters, 0)

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.file), exist_ok=True)
            with open(self.file, "w", encoding="utf-8") as fh:
                json.dump(self.lanes, fh)
        except OSError:
            pass                # pas grave : on réapprendra

    def drive_loss(self, session, lap_time):
        """(secondes perdues sans service, voie connue?)."""
        lane = self.lanes.get(session.get("track")) or {}
        if not lane.get("entry") or not lane.get("exit") or not session.get("track_len") or not session.get("pit_limit"):
            return DEFAULT_LOSS, False
        # médiane autour de la ligne : une entrée à 0,99 et une à 0,01 sont voisines
        mid = lambda v: statistics.median((x + 0.5) % 1 for x in v) - 0.5
        frac = (mid(lane["exit"]) - mid(lane["entry"])) % 1
        if not 0 < frac < 0.35:
            return DEFAULT_LOSS, False
        return frac * session["track_len"] / session["pit_limit"] + MANOEUVRE + OUTSIDE - frac * lap_time, True

    def service(self, snap, session, planned_liters, planned_tires, room):
        """Durée du service, selon l'arrêt coché dans iRacing; sinon selon l'arrêt conseillé."""
        flags = snap.get("PitSvFlags", 0)
        liters, tires = planned_liters, 4 if planned_tires else 0
        if flags:
            tires = sum(bool(flags & f) for f in TIRES)
            if flags & F_FUEL and snap.get("PitSvFuel", 0) > 0:
                liters = min(snap["PitSvFuel"], room)
            elif not flags & F_FUEL:
                liters = 0
        return self.service_time(session, liters, tires)

    def rejoin(self, snap, session, loss):
        """Après avoir perdu loss secondes : (position, (CarIdx devant, écart), (CarIdx derrière, écart))."""
        me, ref = snap["PlayerCarIdx"], lap_ref(snap, session)
        laps, est = snap["CarIdxLap"], snap["CarIdxEstTime"]
        cls = snap.get("CarIdxClass") or [0] * len(laps)
        road = snap.get("CarIdxOnPitRoad") or [False] * len(laps)
        surface = snap.get("CarIdxTrackSurface") or [3] * len(laps)
        pct = snap.get("CarIdxLapDistPct")
        position, ahead, behind = 1, None, None
        for i in session.get("cars") or range(len(laps)):
            if i == me or i >= len(laps) or laps[i] < 0:
                continue
            same = cls[i] == cls[me]
            if same and relative(snap, i, ref) + loss > 0:
                position += 1
            if road[i] or surface[i] < 0:
                continue            # aux stands ou au garage : pas sur la piste
            if same or not pct:
                gap = est[i] - est[me]
            else:                   # le temps estimé dépend de la catégorie : on compare l'endroit
                gap = (pct[i] - pct[me]) * ref
            gap = (gap + loss + ref / 2) % ref - ref / 2
            if gap >= 0 and (ahead is None or gap < ahead[1]):
                ahead = i, gap
            elif gap < 0 and (behind is None or -gap < behind[1]):
                behind = i, -gap
        return position, ahead, behind

    def phrases(self, snap, session, lap_time, service, lang):
        """« Tu perds environ 45 secondes, tu ressors P8 », puis le trafic."""
        if not is_race(snap, session) or "CarIdxLap" not in snap or snap.get("PlayerCarIdx") is None:
            return []
        if snap["CarIdxLap"][snap["PlayerCarIdx"]] < 0:
            return []
        drive, known = self.drive_loss(session, lap_time)
        loss = drive + service
        position, ahead, behind = self.rejoin(snap, session, loss)
        out = [("exit_pos" if known else "exit_pos_rough", {"s": round(loss), "p": position})]
        free_ahead = ahead is None or ahead[1] >= CLEAR_AHEAD
        free_behind = behind is None or behind[1] >= CLEAR_BEHIND
        if free_ahead and free_behind:
            return out + [("exit_clear", {})]
        for side, car, free in (("ahead", ahead, free_ahead), ("behind", behind, free_behind)):
            if free:
                out.append((f"exit_clear_{side}", {}))
            else:
                name = short_name(session.get("drivers", {}).get(car[0]))
                out.append((f"gap_{side}", {"name": name, "gap": num(car[1], lang)}))
        return out
