"""Incidents : sorties de piste, contacts, total de « x » et limite de la course.

iRacing augmente PlayerCarMyIncidentCount; une fraction de seconde avant, PlayerIncidents dit pourquoi
(octet du bas : la cause). Un même incident peut monter en deux fois (1x puis 2x ou 4x) : on attend un
peu avant de l'annoncer.
"""
import re

SETTLE = 1.5          # s sans nouveau point avant d'annoncer
CAUSE_AGE = 1.0       # s : une cause plus vieille que ça ne va pas avec le nouveau point
OFF_TRACK = 0         # PlayerTrackSurface
NEAR = 4              # x restants à partir desquels on avertit
# irsdk_IncidentFlags & 0xFF → phrase; de la moins grave à la plus grave
CAUSES = {2: "inc_off", 3: "inc_off", 1: "inc_spin", 4: "inc_wall", 5: "inc_wall", 6: "inc_wall",
          7: "inc_car", 8: "inc_car"}
RANK = ["inc_other", "inc_off", "inc_spin", "inc_wall", "inc_car"]


def parse_session(info):
    """Limites d'incidents (None : illimité) et course en équipe."""
    def limit(name):
        m = re.search(rf"\n\s*{name}:\s*(\d+)", info)
        return int(m[1]) if m and int(m[1]) > 0 else None
    return {"inc_limit": limit("IncidentLimit"), "inc_warn": limit("IncidentWarningInitialLimit"),
            "inc_warn_next": limit("IncidentWarningSubsequentLimit"), "team": bool(limit("TeamRacing"))}


class Incidents:
    def __init__(self):
        self.num = self.count = None
        self.offs = 0                 # sorties de piste comptées depuis le début de la séance (ou de l'app)
        self.cause, self.cause_t = None, -99.0
        self.pending, self.kind, self.changed = 0, "inc_other", 0.0

    def update(self, snap, session, lang="fr"):
        count, now, num = snap.get("PlayerCarMyIncidentCount"), snap.get("SessionTime", 0.0), snap.get("SessionNum", 0)
        if count is None:
            return []
        if num != self.num or self.count is None or count < self.count or now < self.changed - 5:
            self.__init__()
            self.num, self.count, self.changed = num, count, now
            return []
        cause = CAUSES.get(snap.get("PlayerIncidents", 0) & 0xFF)
        if cause:
            self.cause, self.cause_t = cause, now
        if count > self.count:
            kind = self.cause if now - self.cause_t <= CAUSE_AGE else None
            if kind is None:
                kind = "inc_off" if snap.get("PlayerTrackSurface") == OFF_TRACK else "inc_other"
            self.kind = max(self.kind, kind, key=RANK.index) if self.pending else kind
            self.pending += count - self.count
            self.count, self.changed = count, now
        if not self.pending or now - self.changed < SETTLE:
            return []
        points, self.pending = self.pending, 0
        self.offs += self.kind == "inc_off"
        return [(self.kind, {"d": points, "t": self.total(snap, session, lang)})] + self.warning(snap, session, points)

    @staticmethod
    def counted(snap, session):
        """Points qui comptent pour la limite : ceux de l'équipe dans une course en équipe."""
        mine = snap.get("PlayerCarMyIncidentCount", 0)
        return max(mine, snap.get("PlayerCarTeamIncidentCount", 0)) if session.get("team") else mine

    def total(self, snap, session, lang):
        """« 5 x sur 17 »."""
        limit = session.get("inc_limit")
        out_of = {"fr": "sur", "en": "out of"}[lang]
        return f"{self.counted(snap, session)} x" + (f" {out_of} {limit}" if limit else "")

    def warning(self, snap, session, points=None):
        """Avertit près de la limite. points : ce qui vient de s'ajouter (None : sur demande)."""
        count, limit = self.counted(snap, session), session.get("inc_limit")
        if limit and 0 < limit - count <= NEAR:
            return [("inc_near_limit", {"n": limit - count})]
        first, step = session.get("inc_warn"), session.get("inc_warn_next")
        if first:
            nxt = first
            while step and nxt <= count:
                nxt += step
            if 0 < nxt - count <= NEAR and (not limit or nxt < limit):
                return [("inc_near_penalty", {"n": nxt - count})]
        return []

    def answer(self, snap, session, lang):
        if snap is None or snap.get("PlayerCarMyIncidentCount") is None:
            return [("no_data", {})]
        if not self.counted(snap, session):
            return [("inc_none", {})]
        out = [("inc_total", {"t": self.total(snap, session, lang)})]
        if self.offs:
            out.append(("inc_one_off", {}) if self.offs == 1 else ("inc_offs", {"n": self.offs}))
        return out + self.warning(snap, session)
