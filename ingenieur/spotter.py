"""Spotter : annonce les voitures à côté de la nôtre, à partir de CarLeftRight d'iRacing.

Logique pure (sans iRacing ni son) : update() reçoit l'état et l'heure, renvoie les messages à dire.
"""
from .irsdk import LR_BOTH, LR_CLEAR, LR_LEFT, LR_RIGHT, LR_TWO_LEFT, LR_TWO_RIGHT

# état → (voitures à gauche, voitures à droite)
SIDES = {LR_CLEAR: (0, 0), LR_LEFT: (1, 0), LR_RIGHT: (0, 1), LR_BOTH: (1, 1), LR_TWO_LEFT: (2, 0), LR_TWO_RIGHT: (0, 2)}

MIN_SPEED = 8.0        # m/s (~30 km/h) : en dessous (puits, départ arrêté), le spotter se tait
STABLE = 0.05          # s : un nouvel état doit tenir ce temps (CarLeftRight oscille parfois une image)
STILL_THERE = 4.0      # s : rappel « toujours là » si la voiture reste à côté


class Spotter:
    def __init__(self):
        self.sides = None          # état annoncé (gauche, droite), None = inactif
        self.candidate = None      # nouvel état en attente de stabilité
        self.candidate_since = 0.0
        self.announced_at = 0.0

    def reset(self):
        self.sides = self.candidate = None

    def update(self, car_left_right, now, on_track=True, speed=99.0, on_pit_road=False):
        """Renvoie la liste des clés de message (voir voice.PHRASES)."""
        sides = SIDES.get(car_left_right)
        if not on_track or on_pit_road or speed < MIN_SPEED or sides is None:
            self.reset()
            return []
        if self.sides is None:            # activation : on part de l'état courant sans rien dire s'il est dégagé
            self.sides, self.announced_at = (0, 0), now
        if sides == self.sides:
            self.candidate = None
            if sides != (0, 0) and now - self.announced_at >= STILL_THERE:
                self.announced_at = now
                return ["still_there"]
            return []
        if sides != self.candidate:
            self.candidate, self.candidate_since = sides, now
        if now - self.candidate_since < STABLE:
            return []
        old, self.sides, self.candidate, self.announced_at = self.sides, sides, None, now
        msg = transition(old, sides)
        return [msg] if msg else []


def transition(old, new):
    (l0, r0), (l, r) = old, new
    if (l, r) == (0, 0):
        return "clear_all" if l0 and r0 else "clear_left" if l0 else "clear_right"
    if l and r:
        return "three_wide_middle"
    if l == 2:
        return "three_wide_right"      # deux voitures à gauche : on est à droite des trois
    if r == 2:
        return "three_wide_left"
    return one_side(l0, r0, "left") if l else one_side(r0, l0, "right")


def one_side(same0, other0, side):
    """Une seule voiture, d'un seul côté. same0 / other0 : voitures avant, de ce côté et de l'autre."""
    other = "right" if side == "left" else "left"
    if same0 and other0:
        return f"clear_{other}"        # trois de front → il ne reste que ce côté
    if same0:
        return None                    # 2 → 1 de ce côté : toujours une voiture là, on ne répète pas
    return f"car_{side}"
