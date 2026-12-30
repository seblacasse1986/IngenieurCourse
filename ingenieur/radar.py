"""Radar : petite fenêtre transparente par-dessus le jeu, avec les voitures proches.

iRacing ne donne pas la place des autres voitures en largeur. On connaît :
- leur distance devant ou derrière (CarIdxLapDistPct × longueur du circuit);
- le côté occupé quand une voiture est à notre hauteur (CarLeftRight, comme le spotter).
Une voiture devant ou derrière est donc dessinée au centre, et passe à gauche ou à droite une fois à côté.

Radar (logique pure) dit quoi dessiner, draw() dessine, Overlay tient la fenêtre dans son propre fil.
"""
import gc
import threading
import time

from .spotter import SIDES

RANGE = 20.0          # m : portée devant et derrière
ASIDE = 8.0           # m : au-delà, une voiture ne peut pas être celle que CarLeftRight signale
KEEP = 3.0            # m : avantage à la voiture déjà placée d'un côté (évite les échanges d'une image à l'autre)
NEAR = 10.0           # m : voiture en orange
CAR_LEN, CAR_WID, LANE = 4.6, 2.2, 3.4   # m : taille dessinée, écart entre deux colonnes
STALE = 0.5           # s sans télémétrie : on efface

AUTO = -32000         # position pas encore choisie : en bas, au centre de l'écran principal
KEY = "#010203"       # couleur rendue transparente par Windows
DISC, GRID, ME, FAR, ORANGE, RED, DARK_RED = "#15171a", "#3a3f45", "#ffffff", "#aeb6bf", "#ff9d1c", "#ff2d2d", "#7a1620"

SAMPLE = {"left": True, "right": False, "cars": [(-1, -1.5), (0, 12.0), (0, -9.0)]}   # aperçu des réglages


class Radar:
    def __init__(self):
        self.placed = {}      # CarIdx → colonne (-1, -2 à gauche; 1, 2 à droite)

    def update(self, snap, session):
        """{"left", "right" : côté occupé, "cars" : [(colonne, mètres devant)]}; None : rien à montrer."""
        near = self.near(snap, session)
        if near is None:
            self.placed = {}
            return None
        left, right = SIDES.get(snap.get("CarLeftRight"), (0, 0))
        self.place(near, left, right)
        if not near and not left and not right:
            return None
        return {"left": left > 0, "right": right > 0, "cars": [(self.placed.get(i, 0), d) for i, d in near.items()]}

    def near(self, snap, session):
        """{CarIdx: mètres devant moi} à portée; None si je ne roule pas en piste ou s'il manque une donnée."""
        me, pct, length = snap.get("PlayerCarIdx"), snap.get("CarIdxLapDistPct"), session.get("track_len")
        if me is None or not pct or not length or not snap.get("IsOnTrack", False) or snap.get("OnPitRoad", False) or pct[me] < 0:
            return None
        road = snap.get("CarIdxOnPitRoad") or [False] * len(pct)
        out = {}
        for i in session.get("cars") or range(len(pct)):
            if i == me or i >= len(pct) or pct[i] < 0 or road[i]:
                continue
            d = ((pct[i] - pct[me] + 0.5) % 1 - 0.5) * length     # juste aussi de part et d'autre de la ligne
            if abs(d) <= RANGE:
                out[i] = d
        return out

    def place(self, near, left, right):
        """Choisit quelles voitures sont celles que CarLeftRight signale : les plus proches de ma hauteur."""
        free = [-1, -2][:left] + [1, 2][:right]
        beside = sorted((i for i, d in near.items() if abs(d) <= ASIDE),
                        key=lambda i: abs(near[i]) - (KEEP if i in self.placed else 0))[:len(free)]
        placed = {}
        for i in beside:                          # celles déjà placées gardent leur colonne
            if self.placed.get(i) in free:
                placed[i] = self.placed[i]
                free.remove(placed[i])
        for i in beside:
            if i not in placed:                   # de préférence du côté où elle était
                old = self.placed.get(i, 0)
                placed[i] = next((c for c in free if c * old > 0), free[0])
                free.remove(placed[i])
        self.placed = placed


def draw(canvas, view, size):
    """Dessine view (voir Radar.update) sur un canevas de size × size pixels; None efface tout."""
    canvas.delete("all")
    if view is None:
        return
    c, r = size / 2, size / 2 - 2
    scale = r / (RANGE + CAR_LEN / 2)
    box = (c - r, c - r, c + r, c + r)
    canvas.create_oval(*box, fill=DISC, outline=GRID, width=2)
    if view["left"]:
        canvas.create_arc(*box, start=135, extent=90, fill=DARK_RED, outline="")
    if view["right"]:
        canvas.create_arc(*box, start=-45, extent=90, fill=DARK_RED, outline="")
    ring = NEAR * scale
    canvas.create_oval(c - ring, c - ring, c + ring, c + ring, outline=GRID)

    def car(column, ahead, color):
        x, y = c + column * LANE * scale, c - ahead * scale
        w, h = CAR_WID * scale / 2, CAR_LEN * scale / 2
        canvas.create_rectangle(x - w, y - h, x + w, y + h, fill=color, outline=DISC)

    for column, ahead in sorted(view["cars"], key=lambda v: -abs(v[1])):      # la plus proche par-dessus
        car(column, ahead, RED if column else ORANGE if abs(ahead) <= NEAR else FAR)
    car(0, 0, ME)


def corner(root, x, y, size):
    """Coin de la fenêtre : la place choisie, ramenée sur les écrans branchés."""
    if AUTO in (x, y):
        return (root.winfo_screenwidth() - size) // 2, root.winfo_screenheight() - size - 120
    x0, y0 = root.winfo_vrootx(), root.winfo_vrooty()
    return (max(x0, min(x, x0 + root.winfo_vrootwidth() - size)),
            max(y0, min(y, y0 + root.winfo_vrootheight() - size)))


def dress(window, size, x, y):
    """Fenêtre sans bordure, toujours visible, fond transparent. Renvoie son canevas."""
    import tkinter as tk
    window.overrideredirect(True)
    window.geometry("{0}x{0}+{1}+{2}".format(size, *corner(window, x, y, size)))
    window.configure(bg=KEY)
    window.attributes("-topmost", True)
    try:
        window.attributes("-transparentcolor", KEY, "-alpha", 0.85)
    except tk.TclError:       # hors Windows
        pass
    canvas = tk.Canvas(window, width=size, height=size, bg=KEY, highlightthickness=0)
    canvas.pack()
    return canvas


def click_through(window):
    """Les clics vont au jeu, et la fenêtre ne prend jamais le focus."""
    import ctypes
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
    window.update_idletasks()
    hwnd, exstyle = int(window.wm_frame(), 16), -20
    # LAYERED | TRANSPARENT | TOOLWINDOW (pas dans Alt-Tab) | NOACTIVATE
    user32.SetWindowLongW(hwnd, exstyle, user32.GetWindowLongW(hwnd, exstyle) | 0x80000 | 0x20 | 0x80 | 0x08000000)


class Overlay:
    """Fenêtre du radar. show() vient du fil de la télémétrie; tkinter reste entièrement dans le sien."""

    def __init__(self, size=240, x=AUTO, y=AUTO, log=print):
        self.size, self.x, self.y, self.log = size, x, y, log
        self.view, self.shown_at = None, 0.0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def show(self, view):
        self.view, self.shown_at = view, time.monotonic()

    def close(self):
        self.stop.set()
        self.thread.join(2)

    def run(self):
        try:
            self.window()
        except Exception as e:      # un radar en panne ne doit pas arrêter l'ingénieur
            self.log(f"Radar désactivé : {e}")
        gc.collect()                # tkinter doit être détruit dans le fil qui l'a créé

    def window(self):
        import tkinter as tk
        root = tk.Tk()
        canvas = dress(root, self.size, self.x, self.y)
        click_through(root)
        drawn = None

        def refresh():
            nonlocal drawn
            if self.stop.is_set():
                root.destroy()
                return
            view = self.view if time.monotonic() - self.shown_at < STALE else None
            if view != drawn:
                draw(canvas, view, self.size)
                drawn = view
            root.after(33, refresh)
        refresh()
        root.mainloop()
