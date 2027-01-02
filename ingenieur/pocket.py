"""Voix françaises Pocket TTS (Kyutai), hors ligne : https://github.com/kyutai-labs/pocket-tts

Un programme autonome (pocket-tts.exe, sans Python ni carte graphique) tourne en local pendant la séance et rend
chaque phrase en WAV. Téléchargé au premier choix d'une de ces voix dans %LOCALAPPDATA%\\IngenieurCourse\\pocket
(~235 Mo), avec des versions fixes dont l'empreinte est vérifiée. Ensuite, aucun accès à Internet.
"""
import array
import atexit
import ctypes
import hashlib
import http.client
import io
import os
import socket
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import wave
import zipfile

from .spoken import french

VERSION = "4.0.1"
ENGINE_URL = f"https://github.com/kyutai-labs/pocket-tts/releases/download/v4.0.2/pocket-tts-{VERSION}-x86_64-pc-windows-msvc"
ENGINES = {   # processeur avec AVX2 ou non → (suffixe, empreinte)
    True: ("", "db301fa2fc146f9e7c05a2e14338ff7080cd0a6fd0611a7e80d3915f33726623"),
    False: ("-v2", "90d8edeeac6a8e9855045f43c10a9f46b980d687b8931c09062b287f2aeb97f7"),
}
MODEL_URL = "https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/{rev}/languages/french/{name}"
MODEL = ("model.safetensors", "1e08e6a23401048648a9fdcfde2f89348215c2a7",
         "56366cfed6c25bfcd3bf4c61e66e06efaf52e78a5d06e1dcade1c588495bc699")
TOKENIZER = ("tokenizer.json", "8843db76457a91db32077edf8dfcd1c0e3e755fd",
             "6211acffe9cb95172f71f0051f18e26ea305b2b32ea00b331ee976551c70887f")
VOICE_REV = "0fc18535ef60b43603130f82832a2b6dbbe6b04b"
VOICES = {    # Estelle : voix d'origine française; les autres ont été enregistrées en anglais
    "estelle": "d9efd55657f74ba9483caec23f9fd1d155e121b058feef86af3760d54ea8aa15",
    "javert": "de53da3263a749289bfed884faab4aba87541133828af506412f88becd3adbc1",
    "charles": "956942f32745023f512ca99a45514648c8bbf4a4edc5bb5fdcb7c1a5dd5fbf97",
    "alba": "4c80b1438668290542068bbc9515abd2c267f4cc86764c6633fcde395d1b2681",
}
CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pocket_fr.yaml")
THREADS = 2           # assez pour ~0,3 s par phrase, en laissant le processeur au simulateur
START_TIMEOUT = 30.0
TIMEOUT = 20.0        # s pour une phrase
SILENCE = 300         # niveau (sur 32767) sous lequel c'est du silence, retiré au début et à la fin
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # jamais par un proxy : c'est sur ce poste
ERRORS = (OSError, ValueError, http.client.HTTPException)


def base_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "IngenieurCourse", "pocket")


def avx2():
    """Le processeur a-t-il AVX2 (presque tous depuis 2013)? Sinon, il faut l'autre version du programme."""
    return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))


def exe():
    return os.path.join(base_dir(), f"pocket-tts-{VERSION}.exe")


def download(url, dest, sha256, log=lambda m: None):
    """Télécharge vers dest si l'empreinte est la bonne; rien n'est gardé sinon."""
    part, h, got, told = dest + ".part", hashlib.sha256(), 0, 0
    with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as fh:
        total = int(r.headers.get("Content-Length") or 0)
        while data := r.read(1 << 20):
            fh.write(data)
            h.update(data)
            got += len(data)
            if total > 50e6 and got * 4 // total > told:
                told = got * 4 // total
                log(f"[voix] téléchargement : {told * 25} %")
    if h.hexdigest() != sha256:
        os.remove(part)
        raise OSError(f"fichier inattendu : {url}")
    os.replace(part, dest)


def ensure(voice, log=print):
    """Télécharge ce qui manque pour cette voix. Vrai si elle est utilisable."""
    if voice not in VOICES:
        return False
    try:
        os.makedirs(base_dir(), exist_ok=True)
        files = [MODEL, TOKENIZER, (f"embeddings/{voice}.safetensors", VOICE_REV, VOICES[voice])]
        missing = [f for f in files if not os.path.exists(local(f[0]))]
        if missing or not os.path.exists(exe()):
            log("[voix] téléchargement de la voix (Pocket TTS)…" if os.path.exists(local(MODEL[0]))
                else "[voix] téléchargement de la voix (Pocket TTS, ~235 Mo la première fois)…")
        if not os.path.exists(exe()):
            suffix, sha = ENGINES[avx2()]
            archive = os.path.join(base_dir(), "moteur.zip")
            download(f"{ENGINE_URL}{suffix}.zip", archive, sha, log)
            with zipfile.ZipFile(archive) as z:
                data = z.read(next(n for n in z.namelist() if n.endswith("/pocket-tts.exe")))
            with open(exe() + ".part", "wb") as fh:
                fh.write(data)
            os.replace(exe() + ".part", exe())
            os.remove(archive)
        for name, rev, sha in missing:
            download(MODEL_URL.format(rev=rev, name=name), local(name), sha, log)
    except ERRORS as e:
        log(f"[voix] Pocket TTS indisponible : {e}")
        return False
    return True


def local(name):
    return os.path.join(base_dir(), os.path.basename(name))


def config():
    """Description du modèle, avec les chemins de ce poste."""
    def quoted(path):
        return "'" + path.replace("'", "''") + "'"
    with open(CONFIG, encoding="utf-8") as fh:
        text = fh.read()
    out = os.path.join(base_dir(), "fr.yaml")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text.replace("{model}", quoted(local(MODEL[0]))).replace("{tokenizer}", quoted(local(TOKENIZER[0]))))
    return out


def die_with_us(process):
    """Windows ferme le programme avec l'application, même si elle plante ou est remplacée (os._exit)."""
    class Limits(ctypes.Structure):       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sizes", ctypes.c_size_t * 2),
                    ("count", ctypes.c_uint32), ("affinity", ctypes.c_size_t), ("classes", ctypes.c_uint32 * 2),
                    ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    job, limits = k.CreateJobObjectW(None, None), Limits(flags=0x2000)        # KILL_ON_JOB_CLOSE
    if not (job and k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and k.AssignProcessToJobObject(job, int(process._handle))):
        raise OSError(f"Job Object : erreur {ctypes.get_last_error()}")
    return job                            # jamais fermé : c'est la fin de l'application qui le ferme


class Engine:
    """Le programme, lancé une fois (le modèle reste en mémoire)."""

    def __init__(self, voice):
        self.voice, self.process, self.port, self.closed = voice, None, None, False
        atexit.register(self.close)

    def start(self):
        self.kill()
        if self.closed:
            raise OSError("arrêt de l'application")
        with socket.socket() as s:        # un port libre
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        fast = ["--quantize"] if avx2() else []          # deux fois plus rapide, mais seulement avec AVX2
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        self.process = subprocess.Popen(
            [exe(), "serve", "--host", "127.0.0.1", "--port", str(self.port), "--config", config(),
             "--default-voice", local(f"{self.voice}.safetensors"), *fast],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
            env={**os.environ, "RAYON_NUM_THREADS": str(THREADS)})
        try:
            self.job = die_with_us(self.process)
            self.wait_ready()
        except BaseException:
            self.kill()
            raise

    def wait_ready(self):
        end = time.time() + START_TIMEOUT
        while time.time() < end:
            if self.process.poll() is not None:
                raise OSError(f"le programme s'est arrêté (code {self.process.returncode})")
            try:
                with LOCAL.open(f"http://127.0.0.1:{self.port}/health", timeout=1):
                    return
            except OSError:
                time.sleep(0.1)
        raise OSError("le programme ne répond pas")

    def render(self, text, path, volume=100):
        """Une phrase → fichier WAV. Relance le programme une fois s'il s'est arrêté ou répond mal."""
        if self.process is None or self.process.poll() is not None:
            self.start()
        try:
            data = self.ask(text)
        except ERRORS:
            self.start()
            data = self.ask(text)
        write_wav(data, path, volume)

    def ask(self, text):
        body = urllib.parse.urlencode({"text": french(text)}).encode()
        with LOCAL.open(f"http://127.0.0.1:{self.port}/tts", body, timeout=TIMEOUT) as r:
            return r.read()

    def kill(self):
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()

    def close(self):
        """Fin de l'application : le programme n'est plus relancé."""
        self.closed = True
        self.kill()


def write_wav(data, path, volume=100):
    """Refait l'en-tête (le programme l'envoie avant de connaître la durée) et retire les silences des bouts."""
    with wave.open(io.BytesIO(data)) as w:
        rate = w.getframerate()
    start = data.index(b"data") + 8
    samples = array.array("h", data[start:start + (len(data) - start) // 2 * 2])
    loud = [i for i in range(0, len(samples), 64) if abs(samples[i]) > SILENCE]
    if not loud:
        raise OSError("phrase vide")
    edge = rate // 50                     # 20 ms avant, 100 ms après
    samples = samples[max(0, loud[0] - edge):loud[-1] + edge * 5]
    if volume < 100:
        samples = array.array("h", (int(s * volume / 100) for s in samples))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
