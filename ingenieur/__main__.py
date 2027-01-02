"""Ingénieur de course pour iRacing : spotter et ingénieur.

    python -m ingenieur                         # en direct, pendant une session iRacing
    python -m ingenieur --lang en               # en anglais
    python -m ingenieur --replay FICHIER.ibt    # rejoue une télémétrie enregistrée (--speed 10, --mute)
"""
import argparse
import re
import sys
import time

from . import coach, commands, drivers, gaps, incidents, pit, pitlane, radar, settings, single, sof
from .engineer import FuelEngineer
from .gaps import Gaps
from .irsdk import IbtFile, LiveSdk
from .spotter import Spotter
from .strategy import Strategy
from .voice import Voice


class Race:
    """Relie la télémétrie aux rôles (spotter, ingénieur) et à la voix."""

    def __init__(self, voice, spotter=True, fuel=True, gaps=True, strategy=True, pace=True, advice=True, incidents_on=True, sof_on=True):
        self.voice = voice
        self.spotter_on, self.fuel_on, self.gaps_on = spotter, fuel, gaps   # annonces automatiques (réglages)
        self.strategy_on, self.strategy = strategy, Strategy()
        self.pace_on, self.advice_on, self.coach = pace, advice, coach.Coach()
        self.coach.auto = advice
        self.incidents_on, self.incidents = incidents_on, incidents.Incidents()
        self.sof_on, self.sof = sof_on, sof.FieldStrength()
        self.radar, self.overlay = radar.Radar(), None   # overlay : fenêtre du radar (None : désactivé)
        self.gaps = Gaps()
        self.spotter = Spotter()
        self.fuel = FuelEngineer()
        self.clock = 0.0
        self.last = None            # dernière image (pour répondre aux commandes vocales)
        self.session = {}           # réservoir, gommes (YAML de session)
        self.listener = None        # push-to-talk (None : pas de commandes vocales)
        self.driver_book = {}       # « où est tremblay » → [CarIdx], pour les pilotes de la séance
        self.send = None            # commandes d'arrêt vers iRacing (None en reprise)

    def set_session(self, session):
        """Nouvelles infos de séance; si les pilotes ont changé, met à jour les phrases reconnues."""
        changed = session.get("cars") != self.session.get("cars")
        self.session = session
        if changed:
            self.update_phrases()

    def update_phrases(self):
        if self.listener:
            lang = self.listener.lang
            self.driver_book = drivers.phrasebook(self.session.get("cars", {}), lang, self.listener.knows)
            self.listener.set_phrases(commands.phrases(lang) + list(self.driver_book))

    def understand(self, text, lang, second=""):
        """(commande, nombre, pilotes visés ou None). second : avis du reconnaisseur limité aux commandes fixes."""
        found = drivers.find(re.sub(r"^(\[unk\] )+", "", text), self.driver_book)   # bruit avant la phrase
        if found:
            return None, None, found
        if found is None:
            key, value = commands.understand(text, second, lang)
        else:   # « position [unk] » : un pilote mal compris, surtout pas ma position
            key, value = commands.match(second, lang) if "[unk]" not in second else (None, None)
        return key, value, found if key is None else None

    def heard(self, text, lang, second=""):
        """Phrase reconnue au push-to-talk → réponse de l'ingénieur (ou réglage de l'arrêt au stand). False si pas compris."""
        key, value, found = self.understand(text, lang, second)
        self.reply(text, key, value, found)
        return key is not None or bool(found)

    def reply(self, text, key, value, found):
        self.voice.log(f"[toi] {text or '…'}")
        if found is not None:
            for reply, params in drivers.answer(found, self.last, self.session, self.voice.lang):
                self.voice.say(reply, **params)
            return
        if key is None:
            reply, params = "not_understood", {}
        elif key in ("gap_ahead", "gap_behind", "gaps", "driver_ahead", "driver_behind"):
            for reply, params in self.gaps.answer(key, self.last, self.session, self.voice.lang):
                self.voice.say(reply, **params)
            return
        elif key in commands.STRATEGY_COMMANDS:
            for reply, params in self.strategy.answer(key, value, self.last, self.session, self.fuel, self.voice.lang):
                self.voice.say(reply, **params)
            return
        elif key == "sof":
            reply, params = sof.field(self.session)[0]
        elif key == "incidents":
            for reply, params in self.incidents.answer(self.last, self.session, self.voice.lang):
                self.voice.say(reply, **params)
            return
        elif key in ("advice_on", "advice_off"):
            self.advice_on = self.coach.auto = key == "advice_on"
            if key == "advice_off":
                self.coach.follow = []
            try:
                settings.save({**settings.load(), "coach": self.advice_on})   # gardé pour la prochaine fois
            except OSError:
                pass
            reply, params = key, {}
        elif key in commands.COACH_COMMANDS:
            for reply, params in self.coach.answer(key, self.voice.lang, self.session):
                self.voice.say(reply, **params)
            return
        elif key in commands.PIT_COMMANDS:
            reply, params = pit.handle(key, value, self.last, self.fuel, self.session, self.voice.lang, self.send)
        else:
            reply, params = commands.answer(key, self.last, self.fuel, self.voice.lang, self.session)
        self.voice.say(reply, **params)

    def step(self, snap):
        self.last = snap
        self.clock = snap.get("SessionTime", 0.0)
        for key in self.spotter.update(snap.get("CarLeftRight"), self.clock, snap.get("IsOnTrack", False),
                                       snap.get("Speed", 0.0), snap.get("OnPitRoad", False)):
            if self.spotter_on:
                self.voice.say_now(key)
        if self.overlay:
            self.overlay.show(self.radar.update(snap, self.session))
        for key, params in self.sof.update(snap, self.session):
            if self.sof_on:
                self.voice.say(key, **params)
        for key, params in self.incidents.update(snap, self.session, self.voice.lang):
            if self.incidents_on:
                self.voice.say(key, **params)
        for key, params in self.fuel.update(snap):   # toujours calculé : les commandes vocales en ont besoin
            if self.fuel_on:
                self.voice.say(key, **params)
        for key, params in self.strategy.update(snap, self.session, self.fuel, self.voice.lang):
            if self.strategy_on:
                self.voice.say(key, **params)
        for key, params in self.coach.update(snap, self.session, self.voice.lang):
            # check_ : suite d'un conseil déjà donné, même demandé à la voix
            if key.startswith("check_") or (self.advice_on if key.startswith("coach_") else self.pace_on):
                self.voice.say(key, **params)
        for key, params in self.gaps.update(snap, self.session, self.voice.lang):
            if self.gaps_on:
                self.voice.say(key, **params)


def parse_session(info):
    return {**pit.parse_session(info), **gaps.parse_session(info), **pitlane.parse_session(info),
            **coach.parse_session(info), **incidents.parse_session(info),
            **sof.parse_session(info)}


def stamp(race):
    def log(msg):
        m, s = divmod(int(race.clock), 60)
        print(f"{m:3d}:{s:02d}  {msg}", flush=True)
    return log


def run_replay(path, race, speed):
    ibt = IbtFile(path)
    race.set_session(parse_session(ibt.session_info))
    tick = 1 / (ibt.layout.tick_rate or 60)
    print(f"Reprise : {path} ({len(ibt)} images, {len(ibt) * tick / 60:.0f} min)")
    for snap in ibt:
        race.step(snap)
        if speed:
            time.sleep(tick / speed)
    time.sleep(1)   # laisse finir la dernière phrase


def run_live(race):
    sdk, was, info_update = LiveSdk(), None, None
    race.send = pit.Broadcaster()
    print("En attente d'iRacing… (Ctrl+C pour quitter)")
    while True:
        snap = sdk.wait()
        on = sdk.connected()
        if on != was:
            if on or was is not None:   # pas de « déconnecté » au démarrage
                print("iRacing connecté." if on else "iRacing déconnecté, en attente…", flush=True)
            if on:
                race.voice.say("connected")
            else:
                race.last = None
            was = on
        if snap is not None:
            if sdk.layout.session_info_update != info_update:   # nouvelle session ou infos mises à jour
                info_update = sdk.layout.session_info_update
                race.set_session(parse_session(sdk.session_info()))
            race.step(snap)


def start_listener(race, a):
    """Push-to-talk : facultatif (vosk et sounddevice doivent être installés)."""
    try:
        from .listen import Listener
        race.listener = Listener(a.lang, commands.phrases(a.lang), lambda *texts: race.heard(texts[0], a.lang, *texts[1:]),
                                 key=a.ptt, log=race.voice.log, mic=a.mic, keep_missed=a.keep_missed)
        race.update_phrases()
        race.listener.start()
    except ImportError:
        print("Commandes vocales désactivées : installer vosk et sounddevice (pip install -r requirements.txt)")
    except Exception as e:   # micro absent, modèle introuvable…
        print(f"Commandes vocales désactivées : {e}")


def main(argv=None):
    cfg = settings.load()   # réglages de l'interface (parametres.bat); les options ci-dessous ont priorité
    p = argparse.ArgumentParser(prog="ingenieur", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lang", choices=("fr", "en"), default=cfg["lang"])
    p.add_argument("--replay", metavar="FICHIER.ibt")
    p.add_argument("--speed", type=float, default=1.0, help="vitesse de la reprise (0 = le plus vite possible)")
    p.add_argument("--mute", action="store_true", help="texte seulement, sans voix")
    p.add_argument("--ptt", default=cfg["ptt"], metavar="TOUCHE", help=f"touche du push-to-talk (réglée : {cfg['ptt']})")
    p.add_argument("--no-ptt", action="store_true", help="sans commandes vocales")
    a = p.parse_args(argv)
    a.mic, a.keep_missed = cfg["mic"], cfg["keep_missed"]
    if not a.replay:
        place = single.take_over()
        if place == "remplacé":
            print("L'ingénieur déjà ouvert a été remplacé.")
        elif place == "occupé":
            print("Un autre ingénieur tourne encore et ne répond pas : ferme sa fenêtre, puis relance.")
            return 1
    race = Race(None, spotter=cfg["spotter"], fuel=cfg["fuel"], gaps=cfg["gaps"], strategy=cfg["strategy"], pace=cfg["pace"],
                advice=cfg["coach"], incidents_on=cfg["incidents"], sof_on=cfg["sof"])
    voice = Voice(a.lang, mute=a.mute, log=stamp(race), rate=cfg["rate"], volume=cfg["volume"],
                  voice=cfg["voice"], radio=cfg["radio"])
    race.voice = voice
    if not a.mute:
        print(f"Préparation de la voix ({voice.lang})…", flush=True)
        voice.prerender()
    if cfg["voice_commands"] and not a.no_ptt:
        start_listener(race, a)
    if cfg["radar"] and not a.replay:   # les .ibt n'ont que notre voiture
        race.overlay = radar.Overlay(cfg["radar_size"], cfg["radar_x"], cfg["radar_y"], log=print)
        race.overlay.start()
    try:
        run_replay(a.replay, race, a.speed) if a.replay else run_live(race)
    except KeyboardInterrupt:
        pass
    finally:
        voice.close()
        if race.overlay:
            race.overlay.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
