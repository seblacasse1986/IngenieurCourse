"""Stratégie de base : à quel tour s'arrêter, changer ou non les pneus, et la pluie.

Fenêtre d'arrêt = du premier tour où un plein suffit pour finir (sans arrêt de plus) au dernier tour
possible avec l'essence à bord. Dans cette fenêtre : le plus tard possible si on garde les pneus, au
milieu si on les change, au moment de la pluie si on en attend.

Limites d'iRacing : la télémétrie ne contient PAS les prévisions (le pilote les dit : « pluie dans vingt
minutes ») et l'usure des pneus n'est mise à jour qu'au stand. La dégradation vient donc surtout des
temps au tour. Les constantes ci-dessous sont des hypothèses à ajuster avec l'expérience.
"""
import math
import statistics

from .gaps import is_race
from .pit import F_FUEL
from .pitlane import PitLanes

RESERVE = 0.3            # tour d'essence gardé en réserve
FREE_TIRES = 4.0         # s : si les pneus ajoutent moins que ça à l'arrêt, on les change
FUEL_MARGIN = 0.5        # tour de marge dans l'essence à ajouter
FUEL_WEIGHT = 0.00028    # part du temps au tour gagnée par litre brûlé (~0,025 s/L sur un tour de 90 s)
MIN_LAPS = 6             # tours propres pour estimer la dégradation
SLOW_LAP = 1.03          # tour écarté s'il dépasse la médiane de 3 % (trafic, erreur)
MIN_WEAR = 0.55          # gomme restante à l'arrivée sous laquelle on change
HOT, COLD = 40.0, 15.0   # °C de piste : le chaud use plus, le froid moins (pneus neufs lents à chauffer)
TEMP_STEP = 6.0          # °C d'écart depuis le début du relais pour le signaler
RAIN = 0.01              # Precipitation (0 à 1) à partir de laquelle il pleut
RAIN_LATE = 600.0        # s : prévision oubliée si la pluie n'est pas venue
HOLD = 10.0              # s : l'état de la piste doit tenir avant une annonce
WET_TRACK, DAMP, DRYING = 4, 3, 2      # irsdk_TrackWetness : 1 sec … 3 à peine mouillé, 4 mouillé … 7 inondé
WHITE_FLAG = 0x02
RACING, CHECKERED = 4, 5               # irsdk_SessionState : avant 4, départ pas donné; dès 5, course finie
WEAR = [t + "wear" + s for t in ("LF", "RF", "LR", "RR") for s in "LMR"]
TIRES_USED = ("LFTiresUsed", "RFTiresUsed", "LRTiresUsed", "RRTiresUsed")
TRACK = {"fr": {1: "sèche", 2: "presque sèche", 3: "à peine mouillée", 4: "légèrement mouillée", 5: "mouillée",
                6: "très mouillée", 7: "détrempée"},
         "en": {1: "dry", 2: "mostly dry", 3: "very lightly wet", 4: "lightly wet", 5: "wet", 6: "very wet",
                7: "extremely wet"}}
SKY = {"fr": {True: "il pleut", False: "pas de pluie"}, "en": {True: "it's raining", False: "no rain"}}


def slope(points):
    """Pente (moindres carrés) de [(x, y)]."""
    mx, my = (statistics.fmean(c) for c in zip(*points))
    return sum((x - mx) * (y - my) for x, y in points) / sum((x - mx) ** 2 for x, _ in points)


class Strategy:
    def __init__(self, lanes=None):
        self.lanes = lanes or PitLanes()
        self.reset()

    def reset(self, num=None):
        self.num, self.clock = num, 0.0
        self.lap, self.lap_t0, self.lap_ok = None, None, False
        self.laps = []               # [(tour, temps)] du relais
        self.degradation = None      # s/tour perdues par l'usure (poids de l'essence retiré)
        self.tire_lap = None         # tour où les pneus actuels ont été montés
        self.tires_used = None
        self.wear = self.wear_lap = self.wear_rate = None
        self.stint_temp = None
        self.rain_at = None          # SessionTime de la pluie annoncée par le pilote
        self.said = set()
        self.sky, self.sky_since, self.sky_said = None, 0.0, "dry"

    # --- suivi -----------------------------------------------------------------
    def update(self, snap, session, fuel, lang="fr"):
        """À chaque image. Renvoie les annonces automatiques [(phrase, paramètres)]."""
        num, now = snap.get("SessionNum", 0), snap.get("SessionTime", 0.0)
        if num != self.num or now < self.clock - 5:
            self.reset(num)
        self.clock = now
        self.lanes.observe(snap, session)
        self.lanes.watch_stop(snap, session)
        racing = is_race(snap, session) and snap.get("SessionState", RACING) == RACING
        if not racing or not snap.get("IsOnTrack", True):
            self.lap = None
            return []
        lap, pit = snap.get("Lap", 0), snap.get("OnPitRoad", False)
        self.track_tires(snap, lap)
        if self.rain_at is not None and now > self.rain_at + RAIN_LATE:
            self.rain_at = None
        if pit:
            self.lap_ok, self.laps, self.stint_temp = False, [], None
            self.said.clear()
        out = [] if pit else self.weather_events(snap, session, fuel, now)
        if lap != self.lap:
            if self.lap is not None and lap == self.lap + 1 and self.lap_ok and lap > 2:   # sans le tour de départ
                self.laps.append((self.lap, now - self.lap_t0))
                self.learn(fuel)
            self.lap, self.lap_t0, self.lap_ok = lap, now, not pit
            if not pit and lap > 0:
                out += self.lap_events(snap, session, fuel, lap, lang)
        return out

    def track_tires(self, snap, lap):
        used = tuple(snap.get(v, 0) for v in TIRES_USED)
        if self.tire_lap is None or (self.tires_used is not None and used != self.tires_used):
            self.tire_lap = lap
        self.tires_used = used
        wear = min((snap.get(v, 1.0) for v in WEAR), default=1.0)
        if wear == self.wear:
            return
        if self.wear is not None and wear < self.wear and lap - self.wear_lap >= 3:
            self.wear_rate = (self.wear - wear) / (lap - self.wear_lap)
        self.wear, self.wear_lap = wear, lap

    def clean(self):
        if not self.laps:
            return []
        limit = statistics.median(t for _, t in self.laps) * SLOW_LAP
        return [(n, t) for n, t in self.laps if t <= limit]

    def learn(self, fuel):
        laps = self.clean()
        if len(laps) >= MIN_LAPS and fuel.per_lap():
            lighter = FUEL_WEIGHT * fuel.per_lap() * statistics.median(t for _, t in laps)
            self.degradation = max(0.0, slope(laps) + lighter)

    # --- calculs ---------------------------------------------------------------
    def lap_time(self, snap, session):
        laps = self.clean()
        if laps:
            return statistics.median(t for _, t in laps[-5:])
        last = snap.get("LapLastLapTime", 0.0)
        return last if last and last > 0 else session.get("est_lap") or 90.0

    def to_go(self, snap, lap_time):
        """Tours à faire, tour en cours compris."""
        if snap.get("SessionFlags", 0) & WHITE_FLAG or snap.get("SessionState", RACING) >= CHECKERED:
            return 1
        if 0 <= snap.get("SessionLapsRemainEx", 32767) < 32767:
            return max(1, snap["SessionLapsRemainEx"])
        secs = snap.get("SessionTimeRemain", -1.0)
        if not 0 <= secs < 604800:
            return None
        to_line = (1 - snap.get("LapDistPct", 0.0)) * lap_time
        return max(0, math.ceil((secs - to_line) / lap_time)) + 2      # un tour de plus après la fin du temps

    def plan(self, snap, session, fuel):
        """Fenêtre d'arrêt pour l'essence, en numéros de tour (on rentre à la fin du tour); None si inconnue."""
        avg = fuel.per_lap()
        lap_time = self.lap_time(snap, session)
        togo = self.to_go(snap, lap_time)
        if not avg or togo is None:
            return None
        lap, pct = snap.get("Lap", 0), snap.get("LapDistPct", 0.0)
        end = lap + togo - 1
        last = lap - 1 + math.floor(snap.get("FuelLevel", 0.0) / avg + pct - RESERVE)
        p = {"lap": lap, "end": end, "last": max(lap, last), "lap_time": lap_time, "stops": 0,
             "first": lap, "target": None, "tire_cost": self.lanes.tire_cost(session, 0), "rain_lap": self.rain_lap(snap, lap_time)}
        if last >= end or (togo == 1 and snap.get("FuelLevel", 0.0) / avg + pct >= 1):
            return p
        stint = max(1, math.floor((session.get("tank") or 999.0) / avg - RESERVE))
        p["stops"] = max(1, math.ceil((end - p["last"]) / stint))
        p["tire_cost"] = self.lanes.tire_cost(session, self.refuel(snap, session, fuel, p, max(lap, p["last"] - 1))[0])
        p["first"] = min(p["last"], max(lap, end - p["stops"] * stint))
        change = self.tires(snap, p)[0]
        ideal = (self.tire_lap or 0) + (end - (self.tire_lap or 0)) // (p["stops"] + 1) if change else p["last"] - 1
        p["target"] = min(p["last"], max(p["first"], ideal))
        return p

    @staticmethod
    def refuel(snap, session, fuel, p, target):
        """(litres à ajouter à la fin du tour visé, place dans le réservoir à ce moment-là)."""
        avg = fuel.per_lap()
        left = max(0.0, snap.get("FuelLevel", 0.0) - avg * (target + 1 - p["lap"] - snap.get("LapDistPct", 0.0)))
        room = max(0.0, (session.get("tank") or 999.0) - left)
        need = (p["end"] - target + FUEL_MARGIN) * avg - left
        return max(0, min(math.ceil(need), math.floor(room))), room

    def stop_details(self, snap, session, fuel, target, lang, check=False):
        """Pour un arrêt à la fin du tour target : [litres à mettre], [où on ressort].
        check : avertit si l'essence demandée dans iRacing ne suffit pas."""
        p = self.plan(snap, session, fuel)
        if p is None:
            return [], []
        target = max(p["lap"], p["lap"] if target is None else target)
        liters, room = self.refuel(snap, session, fuel, p, target)
        refuel = []
        if liters:
            asked = snap.get("PitSvFuel", 0.0) if snap.get("PitSvFlags", 0) & F_FUEL else 0.0
            short = check and "PitSvFlags" in snap and asked < liters - 1
            refuel = [("strat_fuel_short" if short else "strat_fuel", {"l": liters})]
        service = self.lanes.service(snap, session, liters, self.tires(snap, p)[0], room)
        return refuel, self.lanes.phrases(snap, session, p["lap_time"], service, lang)

    def rain_lap(self, snap, lap_time):
        if self.rain_at is None:
            return None
        wait = max(0.0, self.rain_at - snap.get("SessionTime", 0.0))
        return snap.get("Lap", 0) + math.floor(snap.get("LapDistPct", 0.0) + wait / lap_time)

    def tires(self, snap, p):
        """Changer les pneus à l'arrêt? (True, False ou None si on ne sait pas encore, phrase)."""
        stop = max(p["lap"], p["last"] - 1)
        after = p["end"] - stop
        temp = snap.get("TrackTempCrew", 25.0)
        if self.wear_rate and self.wear is not None:
            if self.wear - self.wear_rate * (p["end"] - self.wear_lap) < MIN_WEAR:
                return True, "tires_worn"
        if p["stops"] and after > 2 and p["tire_cost"] < FREE_TIRES:
            return True, "tires_free"
        if self.degradation is None:
            return (False, "tires_short") if after <= 5 else (None, "tires_unknown")
        cost = p["tire_cost"] * (0.75 if temp >= HOT else 1.25 if temp <= COLD else 1.0)
        if self.degradation * (stop - (self.tire_lap or 0)) * after > cost:
            return True, "tires_hot" if temp >= HOT else "tires_change"
        return False, "tires_cold" if temp <= COLD else "tires_keep"

    @staticmethod
    def compounds(snap, session):
        """(pneus pluie montés, pneus pluie disponibles)."""
        names = session.get("compounds") or {}
        wets = [i for i, n in names.items() if "wet" in n.lower()]
        return snap.get("PlayerTireCompound", 0) in wets, bool(wets) or not names

    def sky_state(self, snap, session):
        """Ce que la piste demande : wet_box, rain_started, dry_box ou dry (rien à faire)."""
        on_wets, have_wets = self.compounds(snap, session)
        wet, rain = snap.get("TrackWetness", 0), snap.get("Precipitation", 0.0) >= RAIN
        if on_wets:
            return "dry_box" if 0 < wet <= DRYING and not rain else "dry"
        if not have_wets:
            return "dry"
        return "wet_box" if wet >= WET_TRACK else "rain_started" if rain or wet == DAMP else "dry"

    def advice(self, snap, session, fuel):
        """Conseil d'arrêt : [(phrase, paramètres)], et le tour visé (None si aucun)."""
        p = self.plan(snap, session, fuel)
        if p is None:
            return [("pit_no_avg" if not fuel.per_lap() else "no_data", {})], None
        lap, end, last, stops = p["lap"], p["end"], p["last"], p["stops"]
        on_wets, have_wets = self.compounds(snap, session)
        state = self.sky_state(snap, session)
        if state in ("wet_box", "dry_box"):
            return ([("rain_stay_out", {})], None) if end - lap < 2 else ([(f"strat_{state}", {})], lap)
        if state == "rain_started":
            return ([("strat_rain_hold", {"b": last})], last) if stops else ([("strat_rain_ready", {})], None)
        r = p["rain_lap"]
        if r is not None and have_wets and not on_wets:
            if r >= end:
                return [("strat_rain_after", {})] + self.stop_phrases(snap, p), p["target"]
            if not stops:
                return [("strat_rain_no_fuel", {"r": r})], None
            if r > last:
                return [("strat_rain_late", {"r": r, "b": last})], last
            if r + 1 < p["first"]:
                return [("strat_rain_early", {"r": r})], None
            t = min(last, r + 1)          # laisse un tour à la piste pour se mouiller
            return [("strat_rain_sync", {"r": r, "t": t})], t
        return self.stop_phrases(snap, p, on_wets), p["target"]

    def stop_phrases(self, snap, p, on_wets=False):
        if not p["stops"]:
            return [("strat_no_stop", {})]
        if p["last"] <= p["lap"]:
            out = [("strat_now", {})]
        else:
            out = [("strat_stop" if p["stops"] == 1 else "strat_stops",
                    {"n": p["stops"], "t": p["target"], "a": p["first"], "b": p["last"]})]
        return out if on_wets else out + [(self.tires(snap, p)[1], {})]

    # --- annonces automatiques ---------------------------------------------------
    def weather_events(self, snap, session, fuel, now):
        state = self.sky_state(snap, session)
        if state != self.sky:
            self.sky, self.sky_since = state, now
        if state == self.sky_said or now - self.sky_since < HOLD:
            return []
        self.sky_said = state
        if state == "dry":
            return []
        if state in ("rain_started", "wet_box"):
            self.rain_at = None          # elle est là : la prévision ne sert plus
        phrases, _ = self.advice(snap, session, fuel)
        if phrases[0][0] in ("pit_no_avg", "no_data"):      # sans moyenne d'essence, on prévient quand même
            return [({"rain_started": "strat_rain_ready"}.get(state, f"strat_{state}"), {})]
        return phrases

    def once(self, key):
        new = key not in self.said
        self.said.add(key)
        return new

    def lap_events(self, snap, session, fuel, lap, lang="fr"):
        out = []
        temp = snap.get("TrackTempCrew")
        if temp is not None:
            if self.stint_temp is None:
                self.stint_temp = temp
            elif abs(temp - self.stint_temp) >= TEMP_STEP:
                out.append(("track_hotter" if temp > self.stint_temp else "track_colder",
                            {"d": round(abs(temp - self.stint_temp)), "c": round(temp)}))
                self.stint_temp = temp
        phrases, target = self.advice(snap, session, fuel)
        if target is None or self.sky in ("wet_box", "dry_box"):       # weather_events s'en charge
            return out
        if lap >= target:
            if self.once("box"):
                keep = [p for p in phrases if p[0].startswith("tires_") and p[0] != "tires_unknown"]
                refuel, rejoin = self.stop_details(snap, session, fuel, lap, lang, check=True)
                out += [("strat_box", {})] + refuel + keep + rejoin
        elif target - lap == 2 and self.once("soon"):
            refuel, rejoin = self.stop_details(snap, session, fuel, target, lang, check=True)
            out += [("strat_soon", {"t": target})] + refuel + rejoin
        return out

    # --- commandes vocales -------------------------------------------------------
    def answer(self, key, value, snap, session, fuel, lang):
        if snap is None:
            return [("no_data", {})]
        if key == "weather":
            return self.weather(snap, session, lang)
        if key in ("service_together", "service_split"):
            self.lanes.set_together(session, key == "service_together")
            return [(key, {})]
        if key == "rain_cancel":
            self.rain_at = None
            return [("rain_cancelled", {})]
        if key == "rain_in":
            self.rain_at = snap.get("SessionTime", 0.0) + value * 60
            self.said.clear()                      # l'arrêt visé change : on pourra le réannoncer
            noted = [("rain_noted", {"m": value})]
            if not is_race(snap, session) or not fuel.per_lap():
                return noted
            return noted + self.advice(snap, session, fuel)[0]
        if not is_race(snap, session):
            return [("strat_not_race", {})]
        if key == "strategy":
            phrases, target = self.advice(snap, session, fuel)
            return phrases + (self.stop_details(snap, session, fuel, target, lang)[0] if target else [])
        if key == "pit_exit":
            if snap.get("OnPitRoad", False):
                return [("exit_in_pit", {})]
            if not fuel.per_lap():
                return [("pit_no_avg", {})]
            # « si je m'arrêtais maintenant » : à la fin de ce tour
            out = self.stop_details(snap, session, fuel, None, lang)[1]
            if out and self.lanes.together(session) is None and self.once("service"):
                out.append(("service_unknown", {}))
            return out or [("no_data", {})]
        p = self.plan(snap, session, fuel)         # conseil pneus
        if p is None:
            return [("tires_unknown", {})]
        state = self.sky_state(snap, session)
        if state != "dry":
            return self.advice(snap, session, fuel)[0]
        if self.compounds(snap, session)[0]:
            return [("tires_stay_wet", {})]
        return [(self.tires(snap, p)[1], {})]

    def weather(self, snap, session, lang):
        wet = snap.get("TrackWetness", 0)
        if "TrackTempCrew" not in snap:
            return [("no_data", {})]
        out = [("weather_now", {"track": TRACK[lang].get(wet, TRACK[lang][1]), "c": round(snap["TrackTempCrew"]),
                                "a": round(snap.get("AirTemp", 0.0)),
                                "rain": SKY[lang][snap.get("Precipitation", 0.0) >= RAIN]})]
        if self.rain_at is not None:
            out.append(("rain_expected", {"m": max(1, round((self.rain_at - snap.get("SessionTime", 0.0)) / 60))}))
        return out
