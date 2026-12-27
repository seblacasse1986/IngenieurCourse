"""Ingénieur de course : consommation d'essence et autonomie, annoncées à la ligne d'arrivée.

Logique pure : update() reçoit une image de télémétrie (ou un dict), renvoie [(clé, paramètres)].
"""
from collections import deque

AVG_LAPS = 3            # moyenne sur les derniers tours valides
REFUEL_JUMP = 0.5       # litres : une hausse plus grande = ravitaillement (tour non valide)
ANNOUNCE_EVERY = 5      # tours entre deux annonces quand il reste de la marge
ANNOUNCE_BELOW = 5      # sous ce nombre de tours d'essence : annonce à chaque tour
MIN_LAP_FUEL = 0.1      # litres : moins que ça = voiture arrêtée ou reset (tour non valide)
PARADE, CHECKERED = 3, 5   # irsdk_SessionState : tour de formation; dès 5, course finie
OUTLIER = 0.5           # un tour à ±50 % de la moyenne est écarté (reset, remorquage, ravitaillement partiel)


class FuelEngineer:
    def __init__(self):
        self.usage = deque(maxlen=AVG_LAPS)
        self.odd = None         # dernier tour écarté : si le suivant lui ressemble, c'est la moyenne qui était fausse
        self.lap = None
        self.lap_start_fuel = None
        self.lap_clean = False
        self.last_fuel = None
        self.laps_since_announce = 0
        self.announced = False

    def per_lap(self):
        return sum(self.usage) / len(self.usage) if self.usage else None

    def laps_left(self, fuel):
        avg = self.per_lap()
        return fuel / avg if avg else None

    def update(self, t):
        if not t.get("IsOnTrack", True):
            self.lap = None            # garage, menu : on repart de zéro au prochain tour
            return []
        lap, fuel, pit = t["Lap"], t["FuelLevel"], t.get("OnPitRoad", False)
        if self.last_fuel is not None and fuel - self.last_fuel > REFUEL_JUMP:
            self.lap_clean = False
        self.last_fuel = fuel
        if pit:
            self.lap_clean = False
        out = []
        if self.lap is not None and lap == self.lap + 1:
            self.laps_since_announce += 1
            used, avg = self.lap_start_fuel - fuel, self.per_lap()
            plausible = used > MIN_LAP_FUEL and (avg is None or abs(used - avg) <= OUTLIER * avg)
            if self.lap_clean and plausible:
                self.usage.append(used)
                self.odd = None
                out = self.announce(fuel)
            elif self.lap_clean and used > MIN_LAP_FUEL:
                if self.odd and abs(used - self.odd) <= 0.2 * self.odd:
                    self.usage.clear()
                    self.usage.extend((self.odd, used))
                    self.odd = None
                    out = self.announce(fuel)
                else:
                    self.odd = used
        elif self.lap is not None and lap == self.lap:
            return []
        if t.get("SessionState", 0) >= CHECKERED:
            out = []                   # après l'arrivée, l'essence n'importe plus
        # nouveau tour (ou premier tour vu, ou saut de tours : reprise, nouvelle session)
        self.lap, self.lap_start_fuel = lap, fuel
        # le « tour 0 » (grille) et le tour de formation ne comptent pas dans la consommation
        self.lap_clean = not pit and lap >= 1 and t.get("SessionState") != PARADE
        return out

    def announce(self, fuel):
        laps = self.laps_left(fuel)
        if laps is None:
            return []
        n = int(laps)
        if n < 1:
            return [("fuel_last_lap", {})]
        if n <= ANNOUNCE_BELOW or not self.announced or self.laps_since_announce >= ANNOUNCE_EVERY:
            self.announced, self.laps_since_announce = True, 0
            return [("fuel_laps", {"n": n, "per_lap": round(self.per_lap(), 2)})]
        return []
