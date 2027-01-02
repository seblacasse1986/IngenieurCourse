"""Voix : phrases en français et en anglais, rendues une fois en WAV (Pocket TTS, Piper ou
voix Windows SAPI), puis jouées sans délai.

Deux canaux : say_now() (spotter) coupe tout et parle tout de suite; say() (ingénieur) attend son tour.
"""
import hashlib
import json
import os
import queue
import subprocess
import tempfile
import threading
import time
import winsound

from . import piper, pocket, radio

PHRASES = {
    "car_left": {"fr": "Voiture à gauche", "en": "Car left"},
    "car_right": {"fr": "Voiture à droite", "en": "Car right"},
    "clear_left": {"fr": "Dégagé à gauche", "en": "Clear left"},
    "clear_right": {"fr": "Dégagé à droite", "en": "Clear right"},
    "clear_all": {"fr": "Dégagé", "en": "Clear all round"},
    "three_wide_middle": {"fr": "Trois de front, tu es au milieu", "en": "Three wide, you're in the middle"},
    "three_wide_left": {"fr": "Trois de front, tu es à gauche", "en": "Three wide, you're on the left"},
    "three_wide_right": {"fr": "Trois de front, tu es à droite", "en": "Three wide, you're on the right"},
    "still_there": {"fr": "Toujours là", "en": "Still there"},
    "fuel_laps": {"fr": "Essence pour {n} tours", "en": "Fuel for {n} laps"},
    "fuel_last_lap": {"fr": "Dernier tour d'essence, rentre au stand", "en": "Last lap of fuel, box this lap"},
    "connected": {"fr": "Radio en ligne", "en": "Radio check, I'm here"},
    # réponses aux commandes vocales
    "radio_ok": {"fr": "Je t'entends cinq sur cinq", "en": "Loud and clear"},
    "not_understood": {"fr": "Pas compris, répète", "en": "Say again?"},
    "no_data": {"fr": "Pas encore de données", "en": "No data yet"},
    "fuel_status": {"fr": "{l} litres, pour {n} tours", "en": "{l} litres, good for {n} laps"},
    "fuel_liters": {"fr": "{l} litres, pas encore de moyenne", "en": "{l} litres, no average yet"},
    "position_is": {"fr": "Tu es P{p}", "en": "You're P{p}"},
    "no_position": {"fr": "Pas de position pour l'instant", "en": "No position yet"},
    "last_lap": {"fr": "Dernier tour, {t}", "en": "Last lap, {t}"},
    "best_lap": {"fr": "Meilleur tour, {t}", "en": "Best lap, {t}"},
    "no_lap_time": {"fr": "Pas encore de temps au tour", "en": "No lap time yet"},
    "laps_left": {"fr": "Encore {n} tours", "en": "{n} laps to go"},
    "time_left": {"fr": "Encore {m} minutes", "en": "{m} minutes to go"},
    # arrêt au stand (pit.py)
    "pit_tires_all": {"fr": "Compris, quatre pneus", "en": "Copy, four tires"},
    "pit_tires_left": {"fr": "Compris, pneus côté gauche", "en": "Copy, left side tires"},
    "pit_tires_right": {"fr": "Compris, pneus côté droit", "en": "Copy, right side tires"},
    "pit_tires_front": {"fr": "Compris, pneus avant", "en": "Copy, front tires"},
    "pit_tires_rear": {"fr": "Compris, pneus arrière", "en": "Copy, rear tires"},
    "pit_tires_none": {"fr": "Compris, pas de pneus", "en": "Copy, no tires"},
    "pit_pressure": {"fr": "Quatre pneus à {psi} psi", "en": "Four tires at {psi} psi"},
    "pit_fuel_fill": {"fr": "Plein d'essence, {l} litres", "en": "Fill up, {l} litres"},
    "pit_fuel_add": {"fr": "On ajoute {l} litres", "en": "Adding {l} litres"},
    "pit_fuel_finish": {"fr": "{l} litres pour finir", "en": "{l} litres to the finish"},
    "pit_fuel_enough": {"fr": "Tu as assez d'essence pour finir", "en": "You have enough fuel to finish"},
    "pit_tank_full": {"fr": "Le réservoir est plein", "en": "The tank is full"},
    "pit_fuel_none": {"fr": "Compris, pas d'essence", "en": "Copy, no fuel"},
    "pit_no_avg": {"fr": "Pas encore de moyenne de consommation", "en": "No fuel average yet"},
    "pit_repair": {"fr": "Réparation rapide demandée", "en": "Fast repair requested"},
    "pit_no_repair": {"fr": "Pas de réparation rapide", "en": "No fast repair"},
    "pit_windshield": {"fr": "Pare-brise demandé", "en": "Tear-off requested"},
    "pit_clear": {"fr": "Arrêt annulé, rien de coché", "en": "Pit stop cleared"},
    "pit_compound": {"fr": "Compris, pneus {c}", "en": "Copy, {c} tires"},
    "pit_no_wet": {"fr": "Pas de pneus pluie pour cette voiture", "en": "No wet tires for this car"},
    "pit_no_dry": {"fr": "Pas de pneus secs pour cette voiture", "en": "No dry tires for this car"},
    "pit_summary": {"fr": "Arrêt prévu : {details}", "en": "Pit plan: {details}"},
    "pit_nothing": {"fr": "Rien de prévu au stand", "en": "Nothing planned for the stop"},
    "gap_ahead": {"fr": "Devant, {name} à {gap} secondes", "en": "Ahead, {name}, {gap} seconds"},
    "gap_ahead_closing": {"fr": "Devant, {name} à {gap} secondes. Tu reprends {d} dixièmes au tour",
                          "en": "Ahead, {name}, {gap} seconds. You're gaining {d} tenths a lap"},
    "gap_ahead_opening": {"fr": "Devant, {name} à {gap} secondes. Il te prend {d} dixièmes au tour",
                          "en": "Ahead, {name}, {gap} seconds. He's pulling away, {d} tenths a lap"},
    "gap_ahead_stable": {"fr": "Devant, {name} à {gap} secondes. Écart stable",
                         "en": "Ahead, {name}, {gap} seconds. Gap is steady"},
    "gap_behind": {"fr": "Derrière, {name} à {gap} secondes", "en": "Behind, {name}, {gap} seconds"},
    "gap_behind_closing": {"fr": "Derrière, {name} à {gap} secondes. Il te reprend {d} dixièmes au tour",
                           "en": "Behind, {name}, {gap} seconds. He's gaining {d} tenths a lap"},
    "gap_behind_opening": {"fr": "Derrière, {name} à {gap} secondes. Tu le distances de {d} dixièmes au tour",
                           "en": "Behind, {name}, {gap} seconds. You're pulling away, {d} tenths a lap"},
    "gap_behind_stable": {"fr": "Derrière, {name} à {gap} secondes. Écart stable",
                          "en": "Behind, {name}, {gap} seconds. Gap is steady"},
    "gap_track_ahead": {"fr": "Sur la piste, devant, {name} à {gap} secondes",
                        "en": "On track, ahead, {name}, {gap} seconds"},
    "gap_track_behind": {"fr": "Sur la piste, derrière, {name} à {gap} secondes",
                         "en": "On track, behind, {name}, {gap} seconds"},
    "gap_ranked": {"fr": "Au classement, {said}", "en": "In the standings, {said}"},
    "gap_leader_ranked": {"fr": "Au classement, tu es en tête", "en": "In the standings, you're leading"},
    "gap_last_ranked": {"fr": "Au classement, personne derrière", "en": "In the standings, nobody behind"},
    "gap_best_ahead": {"fr": "Devant, {name}, plus rapide de {gap} secondes au meilleur tour",
                       "en": "Ahead, {name}, {gap} seconds quicker on best lap"},
    "gap_best_behind": {"fr": "Derrière, {name}, plus lent de {gap} secondes au meilleur tour",
                        "en": "Behind, {name}, {gap} seconds slower on best lap"},
    "driver_ahead": {"fr": "Devant, {name} : {ir} d'iRating, licence {lic}, SR {sr}",
                     "en": "Ahead, {name}: {ir} iRating, {lic} license, safety {sr}"},
    "driver_behind": {"fr": "Derrière, {name} : {ir} d'iRating, licence {lic}, SR {sr}",
                      "en": "Behind, {name}: {ir} iRating, {lic} license, safety {sr}"},
    "driver_ahead_unknown": {"fr": "Devant, {name}. Pas d'iRating connu", "en": "Ahead, {name}. No rating known"},
    "driver_behind_unknown": {"fr": "Derrière, {name}. Pas d'iRating connu", "en": "Behind, {name}. No rating known"},
    "driver_pos": {"fr": "{name}, numéro {num}, est P{p}", "en": "{name}, number {num}, is P{p}"},
    "driver_pos_class": {"fr": "{name}, numéro {num}, est P{p} dans sa catégorie",
                         "en": "{name}, number {num}, is P{p} in class"},
    "driver_pos_none": {"fr": "{name}, numéro {num}, pas encore de position", "en": "{name}, number {num}, no position yet"},
    "driver_unknown": {"fr": "Pas compris le pilote, donne-moi son numéro", "en": "Didn't catch the driver, give me the number"},
    "driver_many": {"fr": "{n} pilotes portent ce nom, donne-moi le numéro", "en": "{n} drivers have that name, give me the number"},
    # stratégie (strategy.py) et écart avec un pilote (drivers.py)
    "driver_gap_ahead": {"fr": "À {gap} secondes devant toi",
                         "en": "{gap} seconds ahead of you"},
    "driver_gap_behind": {"fr": "À {gap} secondes derrière toi",
                          "en": "{gap} seconds behind you"},
    "driver_lap_ahead": {"fr": "Un tour devant toi",
                         "en": "One lap ahead of you"},
    "driver_lap_behind": {"fr": "Un tour derrière toi",
                          "en": "One lap behind you"},
    "driver_laps_ahead": {"fr": "{n} tours devant toi",
                          "en": "{n} laps ahead of you"},
    "driver_laps_behind": {"fr": "{n} tours derrière toi",
                           "en": "{n} laps behind you"},
    "strat_not_race": {"fr": "La stratégie, c'est seulement en course",
                       "en": "Strategy is for the race only"},
    "strat_no_stop": {"fr": "Pas d'arrêt nécessaire, tu as assez d'essence pour finir",
                      "en": "No stop needed, you have enough fuel to finish"},
    "strat_stop": {"fr": "Arrête-toi à la fin du tour {t}. Fenêtre du tour {a} au tour {b}",
                   "en": "Pit at the end of lap {t}. Window is lap {a} to lap {b}"},
    "strat_stops": {"fr": "Encore {n} arrêts. Le prochain à la fin du tour {t}. Fenêtre du tour {a} au tour {b}",
                    "en": "{n} more stops. Next one at the end of lap {t}. Window is lap {a} to lap {b}"},
    "strat_now": {"fr": "Rentre à la fin de ce tour, tu es à la limite d'essence",
                  "en": "Box this lap, you're on the fuel limit"},
    "strat_box": {"fr": "Rentre au stand à la fin de ce tour",
                  "en": "Box this lap"},
    "strat_soon": {"fr": "Arrêt prévu dans deux tours, à la fin du tour {t}",
                   "en": "Planned stop in two laps, end of lap {t}"},
    "strat_wet_box": {"fr": "Piste mouillée, rentre pour les pneus pluie",
                      "en": "Track is wet, box for wet tires"},
    "strat_dry_box": {"fr": "La piste sèche, rentre pour les pneus secs",
                      "en": "Track is drying, box for dry tires"},
    "rain_stay_out": {"fr": "C'est presque fini, reste en piste avec tes pneus",
                      "en": "It's almost over, stay out on these tires"},
    "strat_rain_hold": {"fr": "La pluie commence. Retarde l'arrêt si la piste tient, tu as de l'essence jusqu'au tour {b}",
                        "en": "Rain is starting. Delay the stop if the track holds, you have fuel to lap {b}"},
    "strat_rain_ready": {"fr": "La pluie commence. Reste en piste, on rentre si ça mouille",
                         "en": "Rain is starting. Stay out, we box if the track gets wet"},
    "strat_rain_after": {"fr": "La pluie arriverait après la fin de la course",
                         "en": "The rain should come after the finish"},
    "strat_rain_no_fuel": {"fr": "Pluie vers le tour {r}. Pas besoin d'essence, on rentre seulement si la piste est mouillée",
                           "en": "Rain around lap {r}. No fuel needed, we box only if the track gets wet"},
    "strat_rain_sync": {"fr": "Pluie vers le tour {r}. Vise l'arrêt à la fin du tour {t}, pour mettre les pneus pluie en même temps",
                        "en": "Rain around lap {r}. Aim to pit at the end of lap {t} and take wet tires on the same stop"},
    "strat_rain_late": {"fr": "Pluie vers le tour {r}, trop tard pour ton essence. Étire jusqu'au tour {b}, et prévois un autre arrêt pour la pluie",
                        "en": "Rain around lap {r}, too late for your fuel. Stretch it to lap {b}, and expect another stop for the rain"},
    "strat_rain_early": {"fr": "Pluie vers le tour {r}, avant ta fenêtre d'essence. Si la piste est mouillée, mets les pneus pluie et fais le plein, avec un autre arrêt ensuite",
                         "en": "Rain around lap {r}, before your fuel window. If the track gets wet, take wet tires and fill up, with another stop later"},
    "rain_noted": {"fr": "Noté, pluie dans {m} minutes",
                   "en": "Copy, rain in {m} minutes"},
    "rain_cancelled": {"fr": "Compris, on oublie la pluie",
                       "en": "Copy, forget the rain"},
    "rain_expected": {"fr": "Pluie attendue dans {m} minutes",
                      "en": "Rain expected in {m} minutes"},
    "weather_now": {"fr": "Piste {track}, {c} degrés. Air {a} degrés, {rain}",
                    "en": "Track {track}, {c} degrees. Air {a} degrees, {rain}"},
    "track_hotter": {"fr": "La piste a chauffé de {d} degrés, {c} maintenant. Ménage tes pneus",
                     "en": "Track is up {d} degrees, {c} now. Look after your tires"},
    "track_colder": {"fr": "La piste a refroidi de {d} degrés, {c} maintenant",
                     "en": "Track is down {d} degrees, {c} now"},
    "tires_worn": {"fr": "Change les pneus, ils ne tiendront pas jusqu'à la fin",
                   "en": "Change the tires, they won't last to the end"},
    "tires_change": {"fr": "Change les pneus, tu y gagneras du temps",
                     "en": "Change the tires, it's worth the time"},
    "tires_hot": {"fr": "Change les pneus, la piste est chaude et ils s'usent",
                  "en": "Change the tires, the track is hot and they're wearing"},
    "tires_keep": {"fr": "Garde tes pneus, les changer coûterait plus de temps",
                   "en": "Keep your tires, changing them would cost more time"},
    "tires_cold": {"fr": "Garde tes pneus, la piste est froide et ils tiennent bien",
                   "en": "Keep your tires, the track is cold and they're holding up"},
    "tires_short": {"fr": "Garde tes pneus, il reste trop peu de tours",
                    "en": "Keep your tires, there are too few laps left"},
    "tires_unknown": {"fr": "Pas encore assez de tours pour juger les pneus",
                      "en": "Not enough laps yet to judge the tires"},
    "tires_stay_wet": {"fr": "Garde les pneus pluie pour l'instant",
                       "en": "Stay on the wet tires for now"},
    "strat_fuel": {"fr": "Mets {l} litres",
                   "en": "Take {l} litres"},
    "strat_fuel_short": {"fr": "Attention à l'essence, il te faut {l} litres. Dis : essence pour finir",
                         "en": "Check your fuel, you need {l} litres. Say: fuel to finish"},
    "exit_pos": {"fr": "Tu perds environ {s} secondes et tu ressors P{p}",
                 "en": "You lose about {s} seconds and come out P{p}"},
    "exit_pos_rough": {"fr": "À peu près {s} secondes perdues, tu ressortirais vers P{p}. Je ne connais pas encore ces stands",
                       "en": "Roughly {s} seconds lost, you'd come out around P{p}. I don't know this pit lane yet"},
    "exit_clear": {"fr": "Champ libre devant et derrière",
                   "en": "Clear track ahead and behind"},
    "exit_clear_ahead": {"fr": "Libre devant",
                         "en": "Clear ahead"},
    "exit_clear_behind": {"fr": "Libre derrière",
                          "en": "Clear behind"},
    "exit_in_pit": {"fr": "Tu es déjà aux stands",
                    "en": "You're already in the pits"},
    "tires_free": {"fr": "Change les pneus, ça ne rallonge presque pas l'arrêt",
                   "en": "Change the tires, it barely adds to the stop"},
    "service_together": {"fr": "Noté, essence et pneus en même temps pour cette série",
                         "en": "Copy, fuel and tires together in this series"},
    "service_split": {"fr": "Noté, l'essence puis les pneus pour cette série",
                      "en": "Copy, fuel first then tires in this series"},
    "service_unknown": {"fr": "Je compte l'essence puis les pneus. Si c'est en même temps, dis : essence et pneus ensemble",
                        "en": "I'm assuming fuel then tires. If they're done at the same time, say: fuel and tires together"},
    # rythme et pilotage (coach.py)
    "pace_best": {"fr": "Ton meilleur tour, {t}",
                  "en": "Your best lap, {t}"},
    "pace_better": {"fr": "Tes temps s'améliorent, de {d} au tour",
                    "en": "Your pace is improving, {d} a lap"},
    "pace_worse": {"fr": "Tes temps se dégradent, de {d} au tour",
                   "en": "Your pace is dropping, {d} a lap"},
    "pace_stable": {"fr": "Ton rythme est stable",
                    "en": "Your pace is steady"},
    "pace_last": {"fr": "Dernier tour propre {t}, à {d} de ton meilleur",
                  "en": "Last clean lap {t}, {d} off your best"},
    "pace_last_best": {"fr": "Dernier tour propre {t}, c'est ton meilleur",
                       "en": "Last clean lap {t}, that's your best"},
    "advice_on": {"fr": "Conseils de pilotage activés", "en": "Driving advice on"},
    "advice_off": {"fr": "Conseils coupés. Tu peux encore me les demander", "en": "Driving advice off. You can still ask me"},
    "coach_wait": {"fr": "Il me faut trois tours propres pour te conseiller",
                   "en": "I need three clean laps to advise you"},
    "coach_good": {"fr": "Tu es à ton meilleur niveau partout, continue",
                   "en": "You're at your best everywhere, keep going"},
    "coach_tip": {"fr": "{where} : {tip}. {d} à gagner",
                  "en": "{where}: {tip}. {d} to gain"},
    "place_turn": {"fr": "Virage {n}",
                   "en": "Turn {n}"},
    "place_braking": {"fr": "Freinage {n}",
                      "en": "Braking zone {n}"},
    "coach_brake_later": {"fr": "freine {m} mètres plus tard",
                          "en": "brake {m} meters later"},
    "coach_brake_earlier": {"fr": "freine {m} mètres plus tôt, pour mieux sortir",
                            "en": "brake {m} meters earlier, for a better exit"},
    "coach_brake_softer": {"fr": "freine moins fort, mais plus longtemps",
                           "en": "brake softer, but for longer"},
    "coach_brake_harder": {"fr": "freine plus fort dès le début",
                           "en": "brake harder from the start"},
    "coach_gas_earlier": {"fr": "remets les gaz {m} mètres plus tôt",
                          "en": "get on the throttle {m} meters earlier"},
    "coach_carry_speed": {"fr": "garde {k} kilomètres à l'heure de plus au milieu",
                          "en": "carry {k} k p h more mid corner"},
    "coach_no_coasting": {"fr": "passe plus vite du frein à l'accélérateur",
                          "en": "go from brake to throttle sooner"},
    "coach_line": {"fr": "rien de net aux pédales, travaille ta trajectoire",
                   "en": "nothing clear on the pedals, work on your line"},
    "check_good": {"fr": "{where} : bien joué, {d} de gagné",
                   "en": "{where}: well done, {d} gained"},
    "check_same": {"fr": "{where} : conseil suivi, même temps",
                   "en": "{where}: you did it, same time"},
    "check_same_tip": {"fr": "{where} : conseil suivi, même temps. Maintenant, {tip}",
                       "en": "{where}: you did it, same time. Now {tip}"},
    "check_slower": {"fr": "{where} : conseil suivi, mais {d} de perdu",
                     "en": "{where}: you did it, but lost {d}"},
    "check_slower_tip": {"fr": "{where} : conseil suivi, mais {d} de perdu. Maintenant, {tip}",
                         "en": "{where}: you did it, but lost {d}. Now {tip}"},
    "check_partly_tip": {"fr": "{where} : c'est mieux, continue, {tip}",
                         "en": "{where}: better, keep going, {tip}"},
    "check_no_tip": {"fr": "{where} : pas encore, {tip}",
                     "en": "{where}: not yet, {tip}"},
    "check_over_tip": {"fr": "{where} : un peu trop, {tip}",
                       "en": "{where}: a bit too much, {tip}"},
    "check_spoiled": {"fr": "{where} : passage raté ou gêné, on réessaie",
                      "en": "{where}: scrappy or held up, try again"},
    "inc_off": {"fr": "Sortie de piste, {d} x. Tu es à {t}",
                "en": "Off track, {d} x. You're at {t}"},
    "inc_spin": {"fr": "Perte de contrôle, {d} x. Tu es à {t}",
                 "en": "Loss of control, {d} x. You're at {t}"},
    "inc_wall": {"fr": "Contact avec un obstacle, {d} x. Tu es à {t}",
                 "en": "Wall contact, {d} x. You're at {t}"},
    "inc_car": {"fr": "Contact avec une voiture, {d} x. Tu es à {t}",
                "en": "Car contact, {d} x. You're at {t}"},
    "inc_other": {"fr": "Incident, {d} x. Tu es à {t}",
                  "en": "Incident, {d} x. You're at {t}"},
    "inc_total": {"fr": "Tu es à {t}",
                  "en": "You're at {t}"},
    "inc_none": {"fr": "Aucun incident, course propre",
                 "en": "No incidents, clean so far"},
    "inc_one_off": {"fr": "Dont une sortie de piste",
                    "en": "Including one off track"},
    "inc_offs": {"fr": "Dont {n} sorties de piste",
                 "en": "Including {n} off tracks"},
    "inc_near_limit": {"fr": "Attention, encore {n} x et c'est la disqualification",
                       "en": "Careful, {n} x left before disqualification"},
    "inc_near_penalty": {"fr": "Attention, encore {n} x et c'est une pénalité",
                         "en": "Careful, {n} x left before a penalty"},
    "sof": {"fr": "Force du peloton, {s}, avec {n} pilotes",
            "en": "Strength of field, {s}, with {n} drivers"},
    "sof_class": {"fr": "Force du peloton dans ta catégorie, {s}, avec {n} pilotes",
                  "en": "Strength of field in your class, {s}, with {n} drivers"},
    "sof_unknown": {"fr": "Je n'ai pas les iRating du peloton",
                    "en": "I don't have the field's iRatings"},
    "gap_leader": {"fr": "Personne devant, tu es en tête", "en": "Nobody ahead, you're leading"},
    "gap_last": {"fr": "Personne derrière", "en": "Nobody behind"},
    "gap_no_position": {"fr": "Pas encore de classement", "en": "No standings yet"},
    "pit_unavailable": {"fr": "Pas envoyé, iRacing n'est pas en session", "en": "Not sent, iRacing is not in session"},
}
CULTURES = {"fr": "fr-FR", "en": "en-US"}
URGENT = ("car_", "clear_", "three_wide_", "still_there", "connected")      # spotter : toujours prêt avant de partir
PRERENDER = {"fuel_laps": [{"n": n} for n in range(1, 41)]}   # nombres courants, rendus d'avance
STALE = 10.0     # s : un message de l'ingénieur plus vieux que ça n'est plus dit
RATE = 2         # vitesse de la voix SAPI (-10 à 10)

RENDER_PS1 = r"""
param([string]$jobs, [string]$culture, [int]$rate, [int]$volume)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq $culture } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }
$s.Rate = $rate
$s.Volume = $volume
foreach ($j in (Get-Content -Raw -Encoding UTF8 $jobs | ConvertFrom-Json)) { $s.SetOutputToWaveFile($j.path); $s.Speak($j.text) }
$s.SetOutputToNull()
"""
LIST_PS1 = ("Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer)"
            ".GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Culture.Name }")


def text(key, lang, **params):
    return PHRASES[key][lang].format(**params)


def prerender_phrases(lang):
    """Phrases rendues au démarrage : celles sans paramètre, plus les variantes de PRERENDER.
    Les autres (« {l} litres… ») sont rendues à la demande."""
    fixed = [text(k, lang) for k, v in PHRASES.items() if "{" not in v[lang]]
    return fixed + [text(k, lang, **p) for k, ps in PRERENDER.items() for p in ps]


def installed_cultures():
    out = subprocess.run(["powershell", "-NoProfile", "-Command", LIST_PS1], capture_output=True, text=True)
    return set(out.stdout.split())


class Voice:
    def __init__(self, lang="fr", mute=False, cache_dir=None, log=print, rate=RATE, volume=100, voice="tom", radio=False):
        self.log, self.mute = log, mute
        self.rate, self.volume, self.radio = rate, volume, radio
        self.cache = cache_dir or os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "IngenieurCourse", "voice")
        os.makedirs(self.cache, exist_ok=True)
        self.lang = lang
        self.engine, self.spare = "sapi", None     # spare : moteur d'avant une panne, pour ses phrases déjà prêtes
        self.pocket, self.lock, self.closed = None, threading.Lock(), False
        if not mute and lang == "fr" and pocket.ensure(voice, log):      # voix choisie dans les réglages
            self.pocket, self.engine = pocket.Engine(voice), f"pocket-{voice}"
        elif not mute:
            self.use_default()
        self.queue = queue.Queue()
        threading.Thread(target=self._worker, daemon=True).start()

    def use_default(self):
        """Piper (Tom) en français, sinon une voix de Windows."""
        if piper.ensure(self.lang, self.log):
            self.engine = "piper"
            return
        self.engine = "sapi"
        have = installed_cultures()
        if CULTURES[self.lang] not in have:
            fallback = next((l for l, c in CULTURES.items() if c in have), None)
            self.log(f"[voix] aucune voix {CULTURES[self.lang]} installée sur Windows"
                     + (f" : on parle en {fallback}" if fallback else ""))
            self.lang = fallback or self.lang

    def close(self):
        """Fin de l'application : plus rien n'est rendu."""
        self.closed = True
        if self.pocket:
            self.pocket.close()

    # --- rendu -----------------------------------------------------------------
    def path(self, phrase, engine=None):
        effect = "|radio" if self.radio else ""
        h = hashlib.sha1(f"{engine or self.engine}|{CULTURES[self.lang]}|{self.rate}|{self.volume}{effect}|{phrase}"
                         .encode()).hexdigest()[:16]
        return os.path.join(self.cache, h + ".wav")

    def ready(self, phrase):
        """Fichier déjà rendu (au besoin par le moteur d'avant une panne), ou None."""
        paths = [self.path(phrase, e) for e in (self.engine, self.spare) if e]
        return next((p for p in paths if os.path.exists(p)), None)

    def render(self, phrases):
        """Rend les phrases manquantes : d'abord dans un dossier à part, pour ne jamais jouer un fichier incomplet."""
        todo = [p for p in dict.fromkeys(phrases) if not os.path.exists(self.path(p))]
        if not todo or self.mute or self.closed:
            return
        engine = self.engine
        with tempfile.TemporaryDirectory(dir=self.cache) as tmp:
            jobs = [{"text": p, "path": os.path.join(tmp, f"{i}.wav")} for i, p in enumerate(todo)]
            try:
                self.synthesize(jobs)
            except pocket.ERRORS as e:
                if self.closed:
                    return
                self.fall_back(engine, e)
                engine = self.engine
                self.synthesize(jobs)
            for job in jobs:
                if os.path.exists(job["path"]):
                    self.finish(job["path"], self.path(job["text"], engine))

    def finish(self, src, dest):
        if self.radio:
            try:
                radio.apply(src, src + ".radio")
                src += ".radio"
            except ValueError:            # format inattendu : sans l'effet
                pass
        try:
            os.replace(src, dest)
        except PermissionError:           # rendu en même temps par un autre fil, et en train de jouer
            pass

    def fall_back(self, failed, error):
        """Pocket TTS en panne en pleine course : l'ingénieur continue avec la voix habituelle."""
        with self.lock:
            if self.engine != failed:     # l'autre fil s'en est déjà occupé
                return
            self.log(f"[voix] Pocket TTS ne répond plus ({error}) : on continue avec la voix habituelle")
            self.pocket.close()
            self.spare = failed
            self.use_default()

    def synthesize(self, jobs):
        if self.engine.startswith("pocket"):
            for j in jobs:
                with self.lock:
                    if self.engine.startswith("pocket"):
                        self.pocket.render(j["text"], j["path"], self.volume)
                        continue
                raise OSError("voix changée")
            return
        if self.engine == "piper":
            return piper.render(jobs, self.lang, self.rate, self.volume)
        with tempfile.TemporaryDirectory() as tmp:
            ps1, js = os.path.join(tmp, "render.ps1"), os.path.join(tmp, "jobs.json")
            with open(ps1, "w", encoding="utf-8-sig") as fh:
                fh.write(RENDER_PS1)
            with open(js, "w", encoding="utf-8") as fh:
                json.dump(jobs, fh, ensure_ascii=False)
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
                            "-jobs", js, "-culture", CULTURES[self.lang], "-rate", str(self.rate), "-volume", str(self.volume)],
                           capture_output=True, check=False)

    def prerender(self):
        phrases = prerender_phrases(self.lang)
        t0 = time.time()
        if self.engine.startswith("pocket"):      # une phrase à la fois : le spotter d'abord, le reste en roulant
            self.render([text(k, self.lang) for k in PHRASES if k.startswith(URGENT)])
            threading.Thread(target=self._prerender_rest, args=(phrases,), daemon=True).start()
            return time.time() - t0
        self.render(phrases)
        missing = [p for p in phrases if not os.path.exists(self.path(p))]
        if missing and not self.mute:
            self.log(f"[voix] {len(missing)} phrases non rendues (voix Windows indisponible?)")
        return time.time() - t0

    def _prerender_rest(self, phrases):
        for p in phrases:
            if not self.engine.startswith("pocket"):      # panne entre-temps : Piper rend tout d'un coup
                return self.render(phrases)
            self.render([p])
            time.sleep(0.05)              # laisse passer une phrase demandée entre-temps

    # --- parole ----------------------------------------------------------------
    def say_now(self, key, **params):
        """Spotter : coupe ce qui joue et parle tout de suite."""
        phrase = text(key, self.lang, **params)
        self.log(f"[spotter] {phrase}")
        path = None if self.mute else self.ready(phrase)
        if path:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)

    def say(self, key, **params):
        """Ingénieur : attend que le canal soit libre."""
        phrase = text(key, self.lang, **params)
        self.log(f"[ingénieur] {phrase}")
        if not self.mute:
            self.queue.put((time.time(), phrase))

    def _worker(self):
        while True:
            t, phrase = self.queue.get()
            self.render([phrase])
            path = self.ready(phrase)
            while path and time.time() - t < STALE:
                try:   # SND_NOSTOP : ne coupe pas le spotter; échoue si un son joue déjà → on réessaie
                    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NOSTOP)
                    break
                except RuntimeError:
                    time.sleep(0.2)
