"""Push-to-talk et reconnaissance vocale hors ligne (Vosk).

On tient la touche (E par défaut) : le micro écoute; on la relâche : la phrase reconnue est comparée
à la liste de commandes (commands.py). La reconnaissance est limitée à ces phrases : plus fiable.
Un court instant d'avant l'appui est gardé (on parle souvent en appuyant), et un peu après le relâchement.
Dépendances : vosk, sounddevice (pip). Sans elles, l'application tourne sans commandes vocales.
"""
import array
import ctypes
import io
import json
import os
import queue
import re
import tempfile
import threading
import time
import urllib.request
import wave
import winsound
import zipfile

MODELS = {   # petits modèles Vosk (~40 Mo), téléchargés au premier lancement
    "fr": "https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip",
    "en": "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
}
RATE = 16000
POLL = 0.02          # s : lecture de la touche
MIN_HOLD = 0.25      # s : un appui plus court est ignoré (touche effleurée)
BLOCK = 800          # échantillons par bloc (50 ms)
BEFORE = 8           # blocs gardés d'avant l'appui (0,4 s)
AFTER = 0.3          # s : on écoute encore après le relâchement (fin de la dernière syllabe)
MAX_MISSED = 200     # phrases non comprises gardées (les plus vieilles sont effacées)
QUIET, WEAK = 150, 600   # niveau du micro (RMS du bloc le plus fort) : rien, trop faible


def models_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "IngenieurCourse", "models")


def missed_dir():
    return os.path.join(os.path.dirname(models_dir()), "incompris")


def level(data):
    """Niveau sonore (RMS) d'un bloc 16 bits."""
    a = array.array("h", data)
    return int((sum(v * v for v in a) / len(a)) ** 0.5) if a else 0


def microphones(sd):
    """{nom: numéro} des micros. Windows liste chaque micro une fois par système audio : on ne garde que
    celui du micro par défaut, qui convertit lui-même vers 16 kHz."""
    devices, default = sd.query_devices(), sd.query_devices(kind="input")
    out = {}
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0 and d["hostapi"] == default["hostapi"]:
            out.setdefault(d["name"], i)
    return out


def open_mic(mic, audio, log=print):
    """Flux du micro choisi (celui de Windows si vide ou débranché) : les blocs arrivent dans la file audio."""
    import sounddevice as sd
    device = microphones(sd).get(mic) if mic else None
    if mic and device is None:
        log(f"[écoute] micro « {mic} » introuvable : celui de Windows est utilisé")
    return sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16", channels=1, device=device,
                             callback=lambda data, *_: audio.put(bytes(data)))


def save_missed(chunks, texts, folder=None):
    """Garde une phrase non comprise (WAV, et le texte reconnu dans le nom) pour améliorer la reconnaissance."""
    folder = folder or missed_dir()
    os.makedirs(folder, exist_ok=True)
    old = sorted(f for f in os.listdir(folder) if f.endswith(".wav"))
    for f in old[:max(0, len(old) - MAX_MISSED + 1)]:
        os.remove(os.path.join(folder, f))
    said = re.sub(r"[^\w' -]", "", texts[0].replace("[unk]", "xx"))[:80].strip() or "rien"
    ms = int(time.time() * 1000) % 1000
    path = os.path.join(folder, f"{time.strftime('%Y-%m-%d %H-%M-%S')}-{ms:03d} {said}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(chunks))
    return path


def try_mic(lang, mic, phrases, on_level, on_ready=lambda: None, seconds=4.0, log=print):
    """Écoute quelques secondes, pour la fenêtre de réglages : (niveau le plus fort, texte reconnu)."""
    import vosk
    vosk.SetLogLevel(-1)
    rec = vosk.KaldiRecognizer(vosk.Model(ensure_model(lang, log)), RATE, grammar(phrases))
    audio, peak = queue.Queue(), 0
    with open_mic(mic, audio, log):
        on_ready()
        end = time.time() + seconds
        while time.time() < end:
            try:
                data = audio.get(timeout=0.2)
            except queue.Empty:
                continue
            now = level(data)
            peak = max(peak, now)
            on_level(now)
            rec.AcceptWaveform(data)
    return peak, full_text(rec)


def grammar(phrases):
    return json.dumps(sorted(set(phrases)) + ["[unk]"], ensure_ascii=False)


def full_text(rec):
    return json.loads(rec.FinalResult()).get("text", "")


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
    """Surveille la touche; à chaque phrase dite, appelle on_text(texte reconnu[, deuxième avis]),
    qui renvoie False si rien n'est compris (la phrase est alors gardée si keep_missed)."""

    def __init__(self, lang, phrases, on_text, key="E", log=print, mic="", keep_missed=False):
        import sounddevice   # noqa: F401  (vérifie la dépendance tout de suite)
        import vosk
        vosk.SetLogLevel(-1)
        self.vosk, self.log, self.on_text, self.lang = vosk, log, on_text, lang
        self.model = vosk.Model(ensure_model(lang, log))
        self.mic, self.keep_missed = mic, keep_missed
        self.fixed = grammar(phrases)
        self.grammars = [self.fixed]
        self.vk, self.key = key_code(key), key.upper()
        self.audio = queue.Queue()

    def set_phrases(self, phrases):
        """Phrases reconnues à partir du prochain appui (elles changent avec les pilotes de la séance).
        Les noms brouillent un peu les commandes fixes : celles-ci sont aussi écoutées seules, en deuxième avis."""
        self.grammars = [grammar(phrases), self.fixed]

    def knows(self, word):
        """Ce mot est-il dans le vocabulaire du modèle?"""
        return self.model.vosk_model_find_word(word) >= 0

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        self.log(f"[écoute] push-to-talk : tiens la touche {self.key} pour parler")

    def _run(self):
        try:
            with open_mic(self.mic, self.audio, self.log):
                while True:
                    while not key_down(self.vk):
                        self._trim()
                        time.sleep(POLL)
                    self._utterance()
        except Exception as e:      # micro occupé ou débranché : le reste de l'application continue
            self.log(f"[écoute] commandes vocales arrêtées : {e}")

    def _trim(self):
        """Touche relâchée : on ne garde que l'instant d'avant l'appui, le reste est jeté."""
        while self.audio.qsize() > BEFORE:
            self.audio.get_nowait()

    def _utterance(self):
        """Touche enfoncée : on passe le son au reconnaisseur jusqu'au relâchement."""
        t0 = time.time()
        winsound.Beep(1200, 40)                # bip court : on écoute
        recs = [self.vosk.KaldiRecognizer(self.model, RATE, g) for g in self.grammars]
        chunks = []

        def feed(data):
            chunks.append(data)
            for rec in recs:
                rec.AcceptWaveform(data)

        held = None
        while True:
            if not key_down(self.vk):
                held = time.time() - t0
                break
            try:
                feed(self.audio.get(timeout=0.1))
            except queue.Empty:
                pass
        if held < MIN_HOLD:
            return
        time.sleep(AFTER)
        while not self.audio.empty():
            feed(self.audio.get_nowait())
        texts = [full_text(rec) for rec in recs]
        if self.on_text(*texts) is False and self.keep_missed:
            try:
                save_missed(chunks, texts)
            except OSError as e:
                self.log(f"[écoute] phrase non gardée : {e}")
