"""Numéros de virage. iRacing donne leur nombre (TrackNumTurns), pas leur place : on les retrouve dans la
courbure de la trajectoire. Souvent juste (Spa, Monza, Mugello, Barcelone…); décalé quand un circuit numérote de
simples courbes ou regroupe des virages. Pour ces circuits-là, la numérotation officielle est écrite ici
(de mémoire, à corriger au besoin) : {circuit: {numéro: endroit du tour}}.
"""
import math

KNOWN = {
    "zandvoort 2023 gp": {1: .089, 2: .159, 3: .196, 7: .407, 8: .475, 9: .534, 10: .593, 11: .729, 12: .744, 13: .824, 14: .891},
    "cota gp": {1: .122, 2: .154, 3: .209, 4: .228, 5: .244, 6: .283, 7: .316, 8: .343, 9: .356, 10: .396, 11: .470,
                12: .688, 13: .730, 15: .779, 16: .837, 19: .914, 20: .970},
    "roadatlanta full": {1: .115, 2: .187, 3: .208, 4: .223, 5: .344, 6: .500, 7: .530, 10: .861, 12: .961},
    "lagunaseca 2026": {2: .134, 3: .211, 4: .284, 5: .425, 6: .537, 8: .681, 9: .751, 10: .828, 11: .904},
    "roadamerica 2026 full": {1: .096, 3: .173, 5: .359, 6: .404, 7: .433, 8: .502, 9: .569, 11: .660, 12: .790, 13: .838, 14: .891},
    "interlagos gp": {1: .084, 2: .104, 3: .144, 4: .323, 5: .378, 6: .483, 8: .547, 9: .570, 10: .641, 11: .696, 12: .757},
    "sebring international": {1: .076, 3: .164, 4: .176, 5: .191, 7: .343, 10: .475, 13: .557, 14: .657, 15: .697, 16: .731, 17: .929},
    "hockenheim gp": {1: .061, 2: .184, 3: .206, 6: .460, 7: .554, 8: .621, 9: .650, 12: .755, 13: .831, 16: .902, 17: .933},
    "silverstone 2019 gp": {1: .068, 2: .104, 3: .158, 4: .179, 5: .208, 6: .346, 7: .368, 8: .420, 9: .523, 10: .611, 11: .636,
                            12: .661, 13: .681, 14: .712, 15: .860, 16: .941, 17: .951},
    "spielberg gp": {1: .103, 3: .324, 4: .515, 6: .629, 7: .700, 8: .740, 9: .876, 10: .928},
    "imola gp": {2: .145, 3: .159, 4: .178, 5: .269, 6: .285, 7: .349, 9: .471, 11: .565, 12: .582, 14: .679, 15: .692,
                 17: .844, 18: .864},
}
STRAIGHT = 1 / 400            # courbure (1/m) sous laquelle on va tout droit
MIN_ANGLE = math.radians(8)   # changement de cap minimal d'un virage
MIN_PART = math.radians(10)   # et de chaque moitié quand on en sépare un en deux


def detect(curvature, count, step):
    """Endroits (fraction du tour) des count virages les plus marqués, dans l'ordre du tour."""
    n = len(curvature)
    k = [sum(curvature[(i + j) % n] for j in range(-2, 3)) / 5 for i in range(n)]
    angle = lambda part: sum(abs(k[x]) for x in range(part[0], part[1] + 1)) * step
    parts, i = [], 0
    while i < n:
        j = i
        if abs(k[i]) >= STRAIGHT:
            while j + 1 < n and abs(k[j + 1]) >= STRAIGHT and k[j + 1] * k[i] > 0:
                j += 1
            if angle((i, j)) > MIN_ANGLE:
                parts.append((i, j))
        i = j + 1
    while len(parts) > count:
        parts.remove(min(parts, key=angle))
    while len(parts) < count:                 # deux virages du même côté collés : on coupe au creux le plus net
        cuts = []
        for a, z in parts:
            for x in range(a + 4, z - 3):
                if min(angle((a, x)), angle((x, z))) >= MIN_PART:
                    dip = min(max(map(abs, k[a:x])), max(map(abs, k[x + 1:z + 1]))) / max(abs(k[x]), 1e-9)
                    if dip > 1.15:
                        cuts.append((dip, a, z, x))
        if not cuts:
            break
        _, a, z, x = max(cuts)
        parts.remove((a, z))
        parts += [(a, x), (x + 1, z)]
        parts.sort()
    return [max(range(a, z + 1), key=lambda x: abs(k[x])) / n for a, z in parts]


def turn_map(track, count, curvature, step):
    """{numéro: endroit}, vide si on ne sait pas."""
    if track in KNOWN:
        return KNOWN[track]
    if not count or not curvature:
        return {}
    return dict(enumerate(detect(curvature, count, step), 1))


def number(turns, brake, full):
    """Numéro du premier virage après le début du freinage (fractions du tour); None si aucun ne correspond."""
    after = [(p, n) for n, p in turns.items() if brake <= p <= full + 0.01]
    return min(after)[1] if after else None
