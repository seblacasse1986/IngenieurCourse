"""Voix française hors ligne : Piper (https://github.com/rhasspy/piper), téléchargé au premier lancement
dans %LOCALAPPDATA%\\IngenieurCourse\\piper (moteur ~22 Mo + voix ~63 Mo)."""
import array
import io
import json
import os
import subprocess
import tempfile
import urllib.request
import wave
import zipfile

ENGINE_URL = "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip"
VOICES = {"fr": "fr_FR-tom-medium"}   # siwis : incompatible avec ce piper.exe (« not a single codepoint »)
VOICE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/tom/medium/{name}.{ext}"


def base_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "IngenieurCourse", "piper")


def exe():
    return os.path.join(base_dir(), "piper", "piper.exe")


def model(lang):
    return os.path.join(base_dir(), VOICES[lang] + ".onnx")


def available(lang):
    return lang in VOICES and os.path.exists(exe()) and os.path.exists(model(lang))


def ensure(lang, log=print):
    """Télécharge le moteur et la voix s'ils manquent. Vrai si Piper est utilisable."""
    if lang not in VOICES:
        return False
    if available(lang):
        return True
    try:
        os.makedirs(base_dir(), exist_ok=True)
        if not os.path.exists(exe()):
            log("[voix] téléchargement de la voix française (Piper, ~85 Mo, une seule fois)…")
            with urllib.request.urlopen(ENGINE_URL, timeout=300) as r:
                zipfile.ZipFile(io.BytesIO(r.read())).extractall(base_dir())
        for ext in ("onnx.json", "onnx"):   # .onnx en dernier : sa présence veut dire « complet »
            dest = model(lang)[:-5] + "." + ext
            if not os.path.exists(dest):
                with urllib.request.urlopen(VOICE_URL.format(name=VOICES[lang], ext=ext), timeout=300) as r:
                    data = r.read()
                with open(dest + ".part", "wb") as fh:
                    fh.write(data)
                os.replace(dest + ".part", dest)
    except OSError as e:
        log(f"[voix] Piper indisponible : {e}")
        return False
    return available(lang)


def length_scale(rate):
    """Vitesse SAPI (-10 à 10) → length_scale de Piper (plus petit = plus rapide)."""
    return round(max(0.5, 1.0 - 0.04 * rate), 2)


def scale_volume(path, volume):
    """Piper n'a pas de volume : on l'applique au WAV (16 bits)."""
    if volume >= 100:
        return
    with wave.open(path, "rb") as w:
        params, frames = w.getparams(), w.readframes(w.getnframes())
    samples = array.array("h", frames)
    k = volume / 100
    samples = array.array("h", (int(s * k) for s in samples))
    with wave.open(path, "wb") as w:
        w.setparams(params)
        w.writeframes(samples.tobytes())


def render(jobs, lang, rate=0, volume=100):
    """jobs : [{"text", "path"}]. Un seul processus pour tout le lot (le modèle se charge une fois)."""
    lines = "".join(json.dumps({"text": j["text"], "output_file": j["path"]}, ensure_ascii=False) + "\n" for j in jobs)
    subprocess.run([exe(), "--model", model(lang), "--json-input", "--length_scale", str(length_scale(rate)), "-q"],
                   input=lines.encode("utf-8"), capture_output=True, check=False,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for j in jobs:
        if os.path.exists(j["path"]):
            scale_volume(j["path"], volume)
