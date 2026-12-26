"""Arrêt au stand : réglages envoyés à iRacing (pneus, pressions, essence, réparation, pare-brise).

iRacing accepte des commandes d'arrêt par message Windows diffusé (« broadcast » irsdk), comme les boutons
d'un Stream Deck. Python standard : ctypes. Les réglages en cours se lisent dans la télémétrie (PitSv…).
"""
import ctypes
import math
import re

KPA_PER_PSI = 6.894757
BROADCAST_PIT = 9      # irsdk_BroadcastPitCommand
# irsdk_PitCommandMode
CLEAR_ALL, WINDSHIELD, FUEL, LF, RF, LR, RR, CLEAR_TIRES, FAST_REPAIR, CLEAR_WS, CLEAR_FR, CLEAR_FUEL, COMPOUND = range(13)
# PitSvFlags
F_LF, F_RF, F_LR, F_RR, F_FUEL, F_WS, F_FR = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40
TIRES = {"all": (LF, RF, LR, RR), "left": (LF, LR), "right": (RF, RR), "front": (LF, RF), "rear": (LR, RR)}
PRESSURE_VARS = {LF: "PitSvLFP", RF: "PitSvRFP", LR: "PitSvLRP", RR: "PitSvRRP"}
FUEL_MARGIN_LAPS = 0.5          # marge pour « essence pour finir »
COMPOUNDS_FR = {"wet": "pluie", "hard": "durs", "soft": "tendres", "medium": "mediums", "dry": "secs"}


class Broadcaster:
    """Envoie une commande d'arrêt à iRacing (message Windows diffusé à toutes les fenêtres)."""

    def __init__(self):
        u32 = ctypes.windll.user32
        self.msg = u32.RegisterWindowMessageW("IRSDK_BROADCASTMSG")
        self.send_notify = u32.SendNotifyMessageW
        self.send_notify.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]

    def __call__(self, mode, value=0):
        wparam = (mode << 16) | BROADCAST_PIT          # MAKELONG(message, mode)
        self.send_notify(0xFFFF, self.msg, wparam, int(value))   # HWND_BROADCAST


def parse_session(info):
    """Infos utiles du YAML de session : capacité du réservoir, gommes disponibles {index: nom}."""
    m = re.search(r"DriverCarFuelMaxLtr:\s*([\d.]+)", info)
    pct = re.search(r"DriverCarMaxFuelPct:\s*([\d.]+)", info)
    tank = float(m[1]) * (float(pct[1]) if pct else 1.0) if m else None
    compounds = {int(i): name for i, name in re.findall(r"TireIndex:\s*(\d+)\s*\n\s*TireCompoundType:\s*\"?([^\"\n]+)", info)}
    return {"tank": tank, "compounds": compounds}


def psi(kpa):
    return kpa / KPA_PER_PSI


def num(x, lang):
    """32.4 → « 32,4 » en français."""
    s = f"{x:.1f}".rstrip("0").rstrip(".")
    return s.replace(".", ",") if lang == "fr" else s


def laps_to_go(snap):
    """Tours restants (course aux tours, ou au temps divisé par le temps au tour); None si inconnu."""
    laps = snap.get("SessionLapsRemainEx", 32767)
    if 0 <= laps < 32767:
        return laps
    secs, lap_t = snap.get("SessionTimeRemain", -1.0), snap.get("LapLastLapTime", 0.0)
    if 0 <= secs < 604800 and lap_t and lap_t > 0:
        return math.ceil(secs / lap_t) + 1        # +1 : le tour en cours au drapeau à damier
    return None


def handle(key, value, snap, fuel, session, lang, send):
    """Commande vocale de stand → envoie les commandes à iRacing, renvoie (phrase, paramètres) de confirmation."""
    if key == "pit_status":
        return status(snap, session, lang)
    if snap is None or send is None:
        return "pit_unavailable", {}
    if key.startswith("tires_"):
        side = key[6:]
        if side == "none":
            send(CLEAR_TIRES)
            return "pit_tires_none", {}
        send(CLEAR_TIRES)
        for t in TIRES[side]:
            send(t, 0)                            # 0 = garder la pression déjà réglée
        return f"pit_tires_{side}", {}
    if key in ("pressure_up", "pressure_down"):
        delta = value * KPA_PER_PSI * (1 if key == "pressure_up" else -1)
        new = {t: snap.get(v, 0.0) + delta for t, v in PRESSURE_VARS.items()}
        for t, kpa in new.items():
            send(t, round(kpa))                  # change aussi les quatre pneus (la pression s'applique au pneu neuf)
        return "pit_pressure", {"psi": num(psi(sum(new.values()) / 4), lang)}
    if key == "fuel_none":
        send(CLEAR_FUEL)
        return "pit_fuel_none", {}
    if key in ("fuel_fill", "fuel_add", "fuel_finish"):
        room = (session.get("tank") or 999.0) - snap.get("FuelLevel", 0.0)
        if key == "fuel_fill":
            liters = room
        elif key == "fuel_add":
            liters = value
        else:
            avg, togo = fuel.per_lap(), laps_to_go(snap)
            if avg is None:
                return "pit_no_avg", {}
            if togo is None:
                return "no_data", {}
            liters = (togo + FUEL_MARGIN_LAPS) * avg - snap.get("FuelLevel", 0.0)
            if liters <= 0:
                send(CLEAR_FUEL)
                return "pit_fuel_enough", {}
        liters = max(1, min(math.ceil(liters), math.floor(room))) if room >= 1 else 0
        if not liters:
            send(CLEAR_FUEL)
            return "pit_tank_full", {}
        send(FUEL, liters)
        return {"fuel_fill": "pit_fuel_fill", "fuel_add": "pit_fuel_add", "fuel_finish": "pit_fuel_finish"}[key], {"l": liters}
    if key == "repair":
        send(FAST_REPAIR)
        return "pit_repair", {}
    if key == "no_repair":
        send(CLEAR_FR)
        return "pit_no_repair", {}
    if key == "windshield":
        send(WINDSHIELD)
        return "pit_windshield", {}
    if key == "clear_stop":
        send(CLEAR_ALL)
        return "pit_clear", {}
    if key in ("wet_tires", "dry_tires"):
        comps = session.get("compounds") or {}
        wet = key == "wet_tires"
        pick = next((i for i, n in sorted(comps.items()) if ("wet" in n.lower()) == wet), None)
        if pick is None:
            return ("pit_no_wet" if wet else "pit_no_dry"), {}
        send(COMPOUND, pick)
        name = comps[pick]
        return "pit_compound", {"c": COMPOUNDS_FR.get(name.lower(), name) if lang == "fr" else name}
    return "not_understood", {}


STATUS_WORDS = {
    "fr": {"all": "quatre pneus", "left": "pneus gauche", "right": "pneus droite", "front": "pneus avant",
           "rear": "pneus arrière", "some": "{n} pneus", "psi": "à {p} psi", "fuel": "{l} litres",
           "repair": "réparation rapide", "ws": "pare-brise"},
    "en": {"all": "four tires", "left": "left side tires", "right": "right side tires", "front": "front tires",
           "rear": "rear tires", "some": "{n} tires", "psi": "at {p} psi", "fuel": "{l} litres",
           "repair": "fast repair", "ws": "tear-off"},
}


def status(snap, session, lang):
    """Résumé de l'arrêt prévu, d'après PitSvFlags et les valeurs demandées."""
    if snap is None:
        return "no_data", {}
    w, flags, parts = STATUS_WORDS[lang], snap.get("PitSvFlags", 0), []
    tires = tuple(t for t, f in ((LF, F_LF), (RF, F_RF), (LR, F_LR), (RR, F_RR)) if flags & f)
    if tires:
        side = next((s for s, ts in TIRES.items() if ts == tires), None)
        txt = w[side] if side else w["some"].format(n=len(tires))
        avg = sum(snap.get(PRESSURE_VARS[t], 0.0) for t in tires) / len(tires)
        parts.append(f'{txt} {w["psi"].format(p=num(psi(avg), lang))}')
    if flags & F_FUEL and snap.get("PitSvFuel", 0) > 0:
        parts.append(w["fuel"].format(l=num(snap["PitSvFuel"], lang)))
    if flags & F_FR:
        parts.append(w["repair"])
    if flags & F_WS:
        parts.append(w["ws"])
    if not parts:
        return "pit_nothing", {}
    return "pit_summary", {"details": ", ".join(parts)}
