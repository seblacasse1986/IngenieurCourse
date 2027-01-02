"""Effet radio sur un WAV : bande étroite, légère saturation, souffle et déclic au début et à la fin."""
import array
import math
import random
import wave

LOW, HIGH = 380.0, 3200.0     # Hz : ce que laisse passer une radio de bord
DRIVE = 2.2                   # saturation
NOISE = 0.006                 # souffle, part du plein volume
CLICK = 0.035                 # s de souffle plus fort à chaque bout


def biquad(kind, freq, rate):
    """Filtre du deuxième ordre (Butterworth) : coefficients b0, b1, b2, a1, a2."""
    w = 2 * math.pi * freq / rate
    cos, alpha = math.cos(w), math.sin(w) / math.sqrt(2)
    a0, k = 1 + alpha, (1 - cos) / 2 if kind == "low" else (1 + cos) / 2
    return k / a0, (2 * k if kind == "low" else -2 * k) / a0, k / a0, -2 * cos / a0, (1 - alpha) / a0


def run(x, coefs):
    b0, b1, b2, a1, a2 = coefs
    x1 = x2 = y1 = y2 = 0.0
    out = []
    for v in x:
        y = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, v, y1, y
        out.append(y)
    return out


def apply(src, dest):
    with wave.open(src, "rb") as w:
        params, x = w.getparams(), array.array("h", w.readframes(w.getnframes()))
    peak = max(map(abs, x), default=0)
    if params.nchannels != 1 or params.sampwidth != 2 or not peak:
        raise ValueError("WAV 16 bits mono attendu")
    rate, y = params.framerate, [v / peak for v in x]
    for kind, freq in (("high", LOW), ("high", LOW), ("low", HIGH)):
        y = run(y, biquad(kind, freq, rate))
    top = max(map(abs, y)) or 1.0
    rnd, click, n = random.Random(0), int(CLICK * rate), len(y)
    tanh, noise = math.tanh, rnd.random
    full = tanh(DRIVE)
    out = array.array("h", bytes(2 * n))
    for i, v in enumerate(y):
        hiss = NOISE * (5 if i < click or i >= n - click else 1)
        out[i] = int(peak * 0.94 * (tanh(DRIVE * v / top) / full * 0.95 + hiss * (2 * noise() - 1)))
    with wave.open(dest, "wb") as w:
        w.setparams(params)
        w.writeframes(out.tobytes())
