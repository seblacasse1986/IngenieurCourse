"""Commandes vocales : phrases reconnues (fr / en) → réponse de l'ingénieur.

Chaque commande a plusieurs façons de la dire. answer() lit la dernière image de télémétrie
et renvoie (clé de phrase, paramètres) pour voice.say().
"""

COMMANDS = {
    "fuel": {"fr": ["combien d'essence", "essence", "niveau d'essence", "carburant"],
             "en": ["how much fuel", "fuel", "fuel status"]},
    "position": {"fr": ["position", "ma position", "quelle position"],
                 "en": ["position", "my position", "what position"]},
    "last_lap": {"fr": ["dernier tour", "temps du dernier tour"],
                 "en": ["last lap", "last lap time"]},
    "best_lap": {"fr": ["meilleur tour", "temps du meilleur tour"],
                 "en": ["best lap", "best lap time"]},
    "remaining": {"fr": ["tours restants", "combien de tours", "temps restant"],
                  "en": ["laps remaining", "how many laps", "time remaining"]},
    "radio": {"fr": ["radio", "test radio", "tu m'entends"],
              "en": ["radio check", "can you hear me"]},
}
NO_LAPS = 32767        # SessionLapsRemainEx quand la course est au temps


def phrases(lang):
    return [p for c in COMMANDS.values() for p in c[lang]]


def match(heard, lang):
    """Texte reconnu → clé de commande (ou None)."""
    heard = heard.strip().lower()
    for key, c in COMMANDS.items():
        if heard in c[lang]:
            return key
    return None


def lap_time(seconds, lang):
    """83.24 → « 1 minute 23 virgule 2 » / « 1 23 point 2 »."""
    m, s = divmod(round(seconds, 1), 60)
    s_txt = f"{s:.1f}".replace(".", " virgule " if lang == "fr" else " point ")
    if not m:
        return s_txt
    return f"{int(m)} minute {s_txt}" if lang == "fr" else f"{int(m)} {s_txt}"


def answer(key, snap, fuel, lang):
    """Réponse à une commande, à partir de la dernière image (None si iRacing n'est pas en session)."""
    if key == "radio":
        return "radio_ok", {}
    if snap is None:
        return "no_data", {}
    if key == "fuel":
        liters = round(snap.get("FuelLevel", 0.0), 1)
        l_txt = f"{liters:.1f}".replace(".", ",") if lang == "fr" else f"{liters:.1f}"
        laps = fuel.laps_left(liters)
        if laps is None:
            return "fuel_liters", {"l": l_txt}
        return "fuel_status", {"l": l_txt, "n": int(laps)}
    if key == "position":
        p = snap.get("PlayerCarPosition", 0)
        return ("position_is", {"p": p}) if p else ("no_position", {})
    if key in ("last_lap", "best_lap"):
        t = snap.get("LapLastLapTime" if key == "last_lap" else "LapBestLapTime", 0.0)
        if not t or t <= 0:
            return "no_lap_time", {}
        return key, {"t": lap_time(t, lang)}
    if key == "remaining":
        laps = snap.get("SessionLapsRemainEx", NO_LAPS)
        if 0 <= laps < NO_LAPS:
            return "laps_left", {"n": laps}
        secs = snap.get("SessionTimeRemain", -1.0)
        if 0 <= secs < 604800:
            return "time_left", {"m": int(secs // 60)}
        return "no_data", {}
    return "not_understood", {}
