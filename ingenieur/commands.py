"""Commandes vocales : phrases reconnues (fr / en) → réponse de l'ingénieur.

Chaque commande a plusieurs façons de la dire. answer() lit la dernière image de télémétrie
et renvoie (clé de phrase, paramètres) pour voice.say().
"""
from difflib import SequenceMatcher

COMMANDS = {
    "fuel": {"fr": ["combien d'essence", "essence", "niveau d'essence", "carburant", "il me reste combien d'essence",
                    "combien d'essence il me reste", "j'ai combien d'essence"],
             "en": ["how much fuel", "fuel", "fuel status", "how much fuel do i have", "how much fuel is left"]},
    "gap_ahead": {"fr": ["écart devant", "l'écart devant", "combien devant", "il est à combien devant"],
                  "en": ["gap ahead", "gap in front", "how far ahead", "what is the gap ahead"]},
    "gap_behind": {"fr": ["écart derrière", "l'écart derrière", "combien derrière", "il est à combien derrière"],
                   "en": ["gap behind", "how far behind", "what is the gap behind"]},
    "driver_ahead": {"fr": ["qui est devant", "info devant", "pilote devant", "c'est qui devant", "qui est devant moi"],
                     "en": ["who is ahead", "who is in front", "driver ahead", "who is ahead of me"]},
    "driver_behind": {"fr": ["qui est derrière", "info derrière", "pilote derrière", "c'est qui derrière",
                             "qui est derrière moi"],
                      "en": ["who is behind", "driver behind", "who is behind me"]},
    "gaps": {"fr": ["écarts", "les écarts", "c'est quoi les écarts"],
             "en": ["gaps", "what are the gaps"]},
    "position": {"fr": ["position", "ma position", "quelle position", "c'est quoi ma position",
                        "je suis en quelle position", "je suis combien"],
                 "en": ["position", "my position", "what position", "what is my position", "what position am i in"]},
    "last_lap": {"fr": ["dernier tour", "temps du dernier tour", "mon dernier tour", "c'est quoi mon dernier tour"],
                 "en": ["last lap", "last lap time", "my last lap", "what was my last lap"]},
    "best_lap": {"fr": ["meilleur tour", "temps du meilleur tour", "mon meilleur tour", "c'est quoi mon meilleur tour"],
                 "en": ["best lap", "best lap time", "my best lap", "what is my best lap"]},
    "remaining": {"fr": ["tours restants", "combien de tours", "temps restant", "il reste combien de tours",
                         "combien de tours il reste", "il reste combien de temps", "combien de temps il reste"],
                  "en": ["laps remaining", "how many laps", "time remaining", "how many laps left",
                         "how much time is left"]},
    "radio": {"fr": ["radio", "test radio", "tu m'entends", "est-ce que tu m'entends"],
              "en": ["radio check", "can you hear me", "do you hear me"]},
    # --- stratégie (strategy.py) ---
    "strategy": {"fr": ["stratégie", "quand je m'arrête", "quel tour pour l'arrêt", "je rentre quand",
                        "quand est-ce que je rentre", "je m'arrête quand", "c'est quoi la stratégie"],
                 "en": ["strategy", "when do i pit", "when should i box", "when do i stop", "what is the strategy"]},
    "pit_exit": {"fr": ["où je ressors", "sortie des stands", "où je ressors si je m'arrête", "je ressors où",
                        "si je m'arrête je ressors où"],
                 "en": ["where do i come out", "pit exit", "where do i rejoin", "where will i come out"]},
    "service_together": {"fr": ["essence et pneus ensemble"], "en": ["fuel and tires together"]},
    "service_split": {"fr": ["essence puis pneus"], "en": ["fuel then tires"]},
    "tire_advice": {"fr": ["conseil pneus", "état des pneus", "comment sont mes pneus", "mes pneus sont comment"],
                    "en": ["tire advice", "tire status", "how are my tires"]},
    "weather": {"fr": ["météo", "la météo", "est-ce qu'il pleut", "c'est quoi la météo", "quel temps il fait"],
                "en": ["weather", "is it raining", "how is the weather"]},
    "rain_in": {"fr": ["pluie dans {m} minutes"], "en": ["rain in {m} minutes"]},
    "rain_cancel": {"fr": ["annule la pluie"], "en": ["cancel the rain"]},
    "sof": {"fr": ["force du peloton", "niveau du peloton", "c'est quoi le niveau du peloton"],
            "en": ["strength of field", "field strength", "what is the strength of field"]},
    "incidents": {"fr": ["mes incidents", "combien d'incidents", "combien de sorties de piste", "j'ai combien d'incidents"],
                  "en": ["my incidents", "how many incidents", "incident count", "how many incidents do i have"]},
    # --- rythme et pilotage (coach.py) ---
    "pace": {"fr": ["mon rythme", "comment est mon rythme", "c'est quoi mon rythme", "je roule comment"],
             "en": ["my pace", "how is my pace", "what is my pace"]},
    "coach": {"fr": ["où je perds du temps", "où je peux m'améliorer", "conseil de pilotage",
                     "où est-ce que je perds du temps", "comment je peux m'améliorer"],
              "en": ["where am i losing time", "where can i improve", "driving advice", "how can i improve"]},
    "advice_on": {"fr": ["active les conseils"], "en": ["turn on advice"]},
    "advice_off": {"fr": ["coupe les conseils", "arrête les conseils"], "en": ["turn off advice", "stop the advice"]},
    # --- stand (pit.py) ---
    "tires_all": {"fr": ["quatre pneus", "change les pneus", "change les quatre pneus"],
                  "en": ["four tires", "change all tires", "all four tires"]},
    "tires_left": {"fr": ["pneus gauche", "pneus côté gauche"], "en": ["left side tires", "left tires"]},
    "tires_right": {"fr": ["pneus droite", "pneus côté droit"], "en": ["right side tires", "right tires"]},
    "tires_front": {"fr": ["pneus avant"], "en": ["front tires"]},
    "tires_rear": {"fr": ["pneus arrière"], "en": ["rear tires"]},
    "tires_none": {"fr": ["pas de pneus", "aucun pneu"], "en": ["no tires"]},
    "pressure_up": {"fr": ["pression plus {n}"], "en": ["pressure up {n}"]},
    "pressure_down": {"fr": ["pression moins {n}"], "en": ["pressure down {n}"]},
    "fuel_fill": {"fr": ["plein d'essence", "fais le plein"], "en": ["fill it up", "fill up"]},
    "fuel_finish": {"fr": ["essence pour finir", "assez d'essence pour finir"], "en": ["fuel to finish", "fuel to the end"]},
    "fuel_add": {"fr": ["ajoute {l} litres"], "en": ["add {l} liters"]},
    "fuel_none": {"fr": ["pas d'essence"], "en": ["no fuel"]},
    "repair": {"fr": ["réparation rapide"], "en": ["fast repair"]},
    "no_repair": {"fr": ["pas de réparation"], "en": ["no fast repair"]},
    "windshield": {"fr": ["pare-brise", "nettoie le pare-brise"], "en": ["tear off", "clean the windshield"]},
    "clear_stop": {"fr": ["annule l'arrêt", "rien au stand"], "en": ["clear the stop", "clear all"]},
    "wet_tires": {"fr": ["pneus pluie"], "en": ["wet tires"]},
    "dry_tires": {"fr": ["pneus secs"], "en": ["dry tires"]},
    "pit_status": {"fr": ["résumé de l'arrêt", "arrêt prévu"], "en": ["pit status", "pit plan"]},
}
# fenêtre « Commandes vocales » de gui.py : tout ce qu'on peut dire, par thème
GROUPS = [
    ("COURSE", {"position": "Ma position", "remaining": "Tours ou temps restants", "last_lap": "Dernier tour",
                "best_lap": "Meilleur tour", "fuel": "Essence", "incidents": "Incidents et total de x",
                "sof": "Force du peloton (SOF)", "radio": "Tester la radio"}),
    ("AUTRES PILOTES", {"gaps": "Écarts devant et derrière", "gap_ahead": "Écart devant", "gap_behind": "Écart derrière",
                        "driver_ahead": "Pilote devant", "driver_behind": "Pilote derrière"}),
    ("PILOTAGE", {"coach": "Où je perds du temps, quoi changer", "pace": "Mon rythme",
                  "advice_on": "Activer les conseils", "advice_off": "Couper les conseils"}),
    ("STRATÉGIE", {"strategy": "Tour d'arrêt", "pit_exit": "Où je ressors des stands", "tire_advice": "Conseil pneus",
                   "weather": "Météo", "rain_in": "Annoncer la pluie", "rain_cancel": "Annuler la pluie",
                   "service_together": "Essence et pneus en même temps", "service_split": "Essence, puis pneus"}),
    ("ARRÊT AUX STANDS", {"tires_all": "Quatre pneus", "tires_left": "Pneus gauches", "tires_right": "Pneus droits",
                          "tires_front": "Pneus avant", "tires_rear": "Pneus arrière", "tires_none": "Aucun pneu",
                          "wet_tires": "Pneus pluie", "dry_tires": "Pneus secs", "pressure_up": "Monter la pression (psi)",
                          "pressure_down": "Baisser la pression (psi)", "fuel_fill": "Faire le plein",
                          "fuel_finish": "Essence pour finir", "fuel_add": "Ajouter de l'essence", "fuel_none": "Pas d'essence",
                          "repair": "Réparation rapide", "no_repair": "Pas de réparation rapide", "windshield": "Pare-brise",
                          "clear_stop": "Annuler l'arrêt", "pit_status": "Résumé de l'arrêt"}),
]
PIT_COMMANDS = {k for k in COMMANDS if k.startswith(("tires_", "pressure_", "fuel_", "wet_", "dry_"))
                or k in ("repair", "no_repair", "windshield", "clear_stop", "pit_status")}
COACH_COMMANDS = {"pace", "coach"}
STRATEGY_COMMANDS = {"strategy", "pit_exit", "service_together", "service_split", "tire_advice", "weather", "rain_in", "rain_cancel"}
# celles qui changent quelque chose : phrase exacte exigée, mieux vaut faire répéter que changer les mauvais pneus
STRICT = PIT_COMMANDS | {"service_together", "service_split", "rain_in", "rain_cancel", "advice_on", "advice_off"}
CLOSE = 0.75           # part des mots en commun pour accepter une phrase presque exacte
MARGIN = 0.1           # avance exigée sur toute autre commande
MIN_WORDS = 3          # en dessous, on devine trop (« est devant » : l'écart ou le pilote?)
# nombres dits dans les commandes ({n} : psi, {l} : litres, {m} : minutes) — mots connus des modèles Vosk
NUMBERS = {
    "fr": {1: "un", 2: "deux", 3: "trois", 4: "quatre", 5: "cinq", 10: "dix", 15: "quinze", 20: "vingt",
           25: "vingt-cinq", 30: "trente", 35: "trente-cinq", 40: "quarante", 45: "quarante-cinq", 50: "cinquante",
           55: "cinquante-cinq", 60: "soixante", 65: "soixante-cinq", 70: "soixante-dix", 75: "soixante-quinze",
           80: "quatre-vingts", 85: "quatre-vingt-cinq", 90: "quatre-vingt-dix"},
    "en": {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 10: "ten", 15: "fifteen", 20: "twenty",
           25: "twenty five", 30: "thirty", 35: "thirty five", 40: "forty", 45: "forty five", 50: "fifty",
           55: "fifty five", 60: "sixty", 65: "sixty five", 70: "seventy", 75: "seventy five", 80: "eighty",
           85: "eighty five", 90: "ninety"},
}
SLOTS = {"{n}": range(1, 6), "{l}": range(5, 95, 5),   # psi 1 à 5; litres 5 à 90
         "{m}": (2, 3, 4, *range(5, 65, 5))}                 # minutes 2 à 60
NO_LAPS = 32767        # SessionLapsRemainEx quand la course est au temps


def phrasebook(lang):
    """Toutes les phrases reconnues → (clé de commande, nombre ou None). Les {n} / {l} sont développés."""
    book = {}
    for key, c in COMMANDS.items():
        for p in c[lang]:
            slot = next((s for s in SLOTS if s in p), None)
            if slot is None:
                book[p] = (key, None)
            else:
                for v in SLOTS[slot]:
                    book[p.replace(slot, NUMBERS[lang][v])] = (key, v)
    return book


def cheat_sheet(lang):
    """[(thème, [(à quoi ça sert, [phrases à dire])])], pour l'affichage : {n} devient [1 à 5]."""
    from .drivers import BY_NAME, BY_NUMBER
    def show(p):
        for slot, values in SLOTS.items():
            p = p.replace(slot, f"[{min(values)} {'à' if lang == 'fr' else 'to'} {max(values)}]")
        return p
    out = [(title, [(label, [show(p) for p in COMMANDS[key][lang]]) for key, label in keys.items()]) for title, keys in GROUPS]
    name, number = ("[nom]", "[numéro]") if lang == "fr" else ("[name]", "[number]")
    out[1][1].extend([("Un pilote, par son nom", [p.format(name) for p in BY_NAME[lang]]),
                      ("Un pilote, par son numéro", [p.format(number) for p in BY_NUMBER[lang]])])
    return out


def phrases(lang):
    return list(phrasebook(lang))


def sound(phrase):
    """« quatre vingt-huit » et « quatre-vingt-huit » se disent pareil : le reconnaisseur rend l'un ou l'autre."""
    words = phrase.replace("-", " ").split()
    return " ".join({"vingts": "vingt", "cents": "cent"}.get(w, w) for w in words)


def match(heard, lang):
    """Texte reconnu → (clé de commande, nombre ou None), ou (None, None)."""
    said = sound(heard.lower())
    return next((hit for phrase, hit in phrasebook(lang).items() if sound(phrase) == said), (None, None))


def close(heard, lang):
    """Comme match(), pour une phrase presque exacte : une seule commande doit y ressembler, et ne rien changer."""
    def words(s):
        return sound(s.lower()).replace("'", " ").split()
    said, best = words(heard), {}
    if len(said) < MIN_WORDS:
        return None, None
    for phrase, hit in phrasebook(lang).items():
        score = SequenceMatcher(None, said, words(phrase), autojunk=False).ratio()
        best[hit] = max(score, best.get(hit, 0.0))
    (first, s1), (_, s2) = sorted(best.items(), key=lambda b: -b[1])[:2]
    return first if s1 >= CLOSE and s1 - s2 >= MARGIN and first[0] not in STRICT else (None, None)


def understand(text, second, lang):
    """Commande fixe d'après les deux avis du reconnaisseur : la phrase exacte d'abord, puis une phrase proche."""
    key, value = match(text.replace("[unk]", ""), lang)
    if key is None and "[unk]" not in second:
        key, value = match(second, lang)
    for said in (text, second):
        if key is None:
            key, value = close(said, lang)
    return key, value


def label(key):
    return next(keys[key] for _, keys in GROUPS if key in keys)


def lap_time(seconds, lang):
    """83.24 → « 1 minute 23 virgule 2 » / « 1 23 point 2 »."""
    m, s = divmod(round(seconds, 1), 60)
    s_txt = f"{s:.1f}".replace(".", " virgule " if lang == "fr" else " point ")
    if not m:
        return s_txt
    return f"{int(m)} minute {s_txt}" if lang == "fr" else f"{int(m)} {s_txt}"


def answer(key, snap, fuel, lang, session=None):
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
        from .gaps import by_best_lap, positions
        p, me = snap.get("PlayerCarPosition", 0), snap.get("PlayerCarIdx")
        if me is not None and by_best_lap(snap, session):      # essais : rang de mon meilleur tour, dans ma catégorie
            pos = positions(snap, session)[0]
            p = pos[me] if me < len(pos) else 0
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
