"""Push-to-talk et reconnaissance vocale hors ligne (Vosk).

On tient la touche (E par défaut) : le micro écoute; on la relâche : la phrase reconnue est comparée
à la liste de commandes (commands.py). La reconnaissance est limitée à ces phrases : plus fiable.
Dépendances : vosk, sounddevice (pip). Sans elles, l'application tourne sans commandes vocales.
"""
import ctypes
import io
import json
import os
import queue
import tempfile
import threading
import time
import urllib.request
import winsound
import zipfile

MODELS = {   # petits modèles Vosk (~40 Mo), téléchargés au premier lancement
    "fr": "https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip",
    "en": "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
}
RATE = 16000
POLL = 0.02          # s : lecture de la touche
MIN_HOLD = 0.25      # s : un appui plus court est ignoré (touche effleurée)


def models_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "IngenieurCourse", "models")


def ensure_model(lang, log=print):
    """Chemin du modèle Vosk de la langue; le télécharge s'il manque."""
    url = MODELS[lang]
    name = url.rsplit("/", 1)[1][:-4]
    path = os.path.join(models_dir(), name)
    if not os.path.isdir(path):
        os.makedirs(models_dir(), exist_ok=True)
        log(f"[écoute] téléchargement du modèle de reconnaissance {lang} (~40 Mo)…")
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
        zipfile.ZipFile(io.BytesIO(data)).extractall(models_dir())
    return path


def key_code(key):
    """'E' → code de touche virtuelle Windows."""
    key = key.upper()
    if len(key) == 1 and key.isalnum():
        return ord(key)
    raise ValueError(f"Touche non prise en charge : {key} (une lettre ou un chiffre)")


def key_down(vk):
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)


class Listener:
    """Surveille la touche; à chaque phrase dite, appelle on_text(texte reconnu[, deuxième avis])."""

    def __init__(self, lang, phrases, on_text, key="E", log=print):
        import sounddevice   # noqa: F401  (vérifie la dépendance tout de suite)
        import vosk
        vosk.SetLogLevel(-1)
        self.vosk, self.log, self.on_text, self.lang = vosk, log, on_text, lang
        self.model = vosk.Model(ensure_model(lang, log))
        self.fixed = self._grammar(phrases)
        self.grammars = [self.fixed]
        self.vk, self.key = key_code(key), key.upper()
        self.audio = queue.Queue()

    @staticmethod
    def _grammar(phrases):
        return json.dumps(sorted(set(phrases)) + ["[unk]"], ensure_ascii=False)

    def set_phrases(self, phrases):
        """Phrases reconnues à partir du prochain appui (elles changent avec les pilotes de la séance).
        Les noms brouillent un peu les commandes fixes : celles-ci sont aussi écoutées seules, en deuxième avis."""
        self.grammars = [self._grammar(phrases), self.fixed]

    def knows(self, word):
        """Ce mot est-il dans le vocabulaire du modèle?"""
        return self.model.vosk_model_find_word(word) >= 0

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        self.log(f"[écoute] push-to-talk : tiens la touche {self.key} pour parler")

    def _run(self):
        import sounddevice as sd
        with sd.RawInputStream(samplerate=RATE, blocksize=1600, dtype="int16", channels=1,
                               callback=lambda data, *_: self.audio.put(bytes(data))):
            while True:
                while not key_down(self.vk):
                    time.sleep(POLL)
                self._utterance()

    def _utterance(self):
        """Touche enfoncée : on passe le son au reconnaisseur jusqu'au relâchement."""
        while not self.audio.empty():          # jette le son d'avant l'appui
            self.audio.get_nowait()
        recs = [self.vosk.KaldiRecognizer(self.model, RATE, g) for g in self.grammars]
        t0 = time.time()
        winsound.Beep(1200, 40)                # bip court : on écoute
        while key_down(self.vk):
            try:
                data = self.audio.get(timeout=0.1)
                for rec in recs:
                    rec.AcceptWaveform(data)
            except queue.Empty:
                pass
        time.sleep(0.15)                       # fin de la dernière syllabe
        while not self.audio.empty():
            data = self.audio.get_nowait()
            for rec in recs:
                rec.AcceptWaveform(data)
        if time.time() - t0 < MIN_HOLD:
            return
        self.on_text(*(json.loads(rec.FinalResult()).get("text", "") for rec in recs))
