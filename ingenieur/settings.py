"""Réglages de l'utilisateur, dans %LOCALAPPDATA%\\IngenieurCourse\\settings.json."""
import json
import os
import tempfile

from .pocket import VOICES
from .radar import AUTO

DEFAULTS = {
    "lang": "fr",           # fr | en
    "ptt": "E",             # touche du push-to-talk (lettre ou chiffre)
    "voice_commands": True, # écoute au push-to-talk
    "mic": "",              # nom du micro (vide : celui par défaut de Windows)
    "keep_missed": False,   # garder sur ce PC les phrases non comprises
    "spotter": True,        # annonces voiture à gauche / à droite
    "fuel": True,           # annonces d'essence automatiques
    "gaps": True,           # alertes d'écart (on rattrape devant, on se fait rattraper)
    "strategy": True,       # annonces de stratégie (arrêt, pluie, température de piste)
    "pace": True,           # annonces de rythme (temps qui s'améliorent ou se dégradent)
    "coach": True,          # conseils de pilotage automatiques (sur demande, ils marchent toujours)
    "incidents": True,      # sorties de piste, contacts et total de x
    "sof": True,            # force du peloton avant le départ
    "radar": False,         # radar des voitures proches, par-dessus le jeu
    "radar_size": 240,      # pixels, 160-400
    "radar_x": AUTO,        # coin haut gauche à l'écran (AUTO : en bas au centre)
    "radar_y": AUTO,
    "voice": "tom",         # voix française : tom (Piper) ou une de pocket.VOICES
    "radio": False,         # effet radio sur la voix
    "volume": 100,          # 0-100
    "rate": 2,              # vitesse de la voix, -10 à 10
}


def path():
    base = os.environ.get("LOCALAPPDATA", tempfile.gettempdir())
    return os.path.join(base, "IngenieurCourse", "settings.json")


def clean(data):
    """Garde les clés connues, du bon type et dans les bornes; le reste prend la valeur par défaut."""
    out = dict(DEFAULTS)
    for k, default in DEFAULTS.items():
        v = data.get(k, default)
        if isinstance(default, bool):
            out[k] = v if isinstance(v, bool) else default
        elif isinstance(default, int):
            out[k] = v if isinstance(v, int) and not isinstance(v, bool) else default
        else:
            out[k] = v if isinstance(v, str) and v else default
    out["lang"] = out["lang"] if out["lang"] in ("fr", "en") else "fr"
    out["ptt"] = out["ptt"].upper() if len(out["ptt"]) == 1 and out["ptt"].isalnum() else "E"
    out["voice"] = out["voice"] if out["voice"] in VOICES else "tom"
    out["volume"] = max(0, min(100, out["volume"]))
    out["radar_size"] = max(160, min(400, out["radar_size"]))
    out["rate"] = max(-10, min(10, out["rate"]))
    return out


def load(file=None):
    try:
        with open(file or path(), encoding="utf-8") as fh:
            return clean(json.load(fh))
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)


def save(data, file=None):
    file = file or path()
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as fh:
        json.dump(clean(data), fh, indent=2)
