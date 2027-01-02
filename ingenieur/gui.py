"""Fenêtre de réglages : python -m ingenieur.gui (ou parametres.bat)."""
import os
import threading
import tkinter as tk
from tkinter import ttk

from . import radar, settings
from .commands import cheat_sheet, label, phrases, understand

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BG, FG, MUTED, ACCENT = "#f6f6f4", "#1d1d1b", "#77776f", "#c8102e"
FONT = ("Segoe UI", 10)
VOICES = {"tom": "Tom (actuelle)", "estelle": "Estelle", "javert": "Javert", "charles": "Charles", "alba": "Alba"}
DEFAULT_MIC = "Micro par défaut de Windows"


class SettingsWindow:
    def __init__(self, root):
        self.root = root
        cfg = settings.load()
        root.title("Ingénieur de course — Réglages")
        root.configure(bg=BG, padx=28, pady=22)
        root.resizable(False, False)

        st = ttk.Style(root)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=FG, font=FONT)
        st.configure("Muted.TLabel", foreground=MUTED)
        st.configure("Title.TLabel", font=("Segoe UI Semibold", 15))
        st.configure("Section.TLabel", font=("Segoe UI Semibold", 10), foreground=MUTED)
        st.configure("TCheckbutton", background=BG)
        st.configure("TRadiobutton", background=BG)
        st.map("TCheckbutton", background=[("active", BG)])
        st.map("TRadiobutton", background=[("active", BG)])
        st.configure("Key.TButton", font=("Segoe UI Semibold", 12), width=4, padding=4)
        st.configure("Go.TButton", background=ACCENT, foreground="white", padding=(16, 6))
        st.map("Go.TButton", background=[("active", "#a00d25")])
        st.configure("TButton", padding=(12, 5))
        st.configure("Horizontal.TScale", background=BG)

        self.lang = tk.StringVar(value=cfg["lang"])
        self.ptt = tk.StringVar(value=cfg["ptt"])
        self.voice_commands = tk.BooleanVar(value=cfg["voice_commands"])
        self.mic = tk.StringVar(value=cfg["mic"] or DEFAULT_MIC)
        self.keep_missed = tk.BooleanVar(value=cfg["keep_missed"])
        self.mic_level = tk.IntVar()
        self.spotter = tk.BooleanVar(value=cfg["spotter"])
        self.fuel = tk.BooleanVar(value=cfg["fuel"])
        self.gaps = tk.BooleanVar(value=cfg["gaps"])
        self.strategy = tk.BooleanVar(value=cfg["strategy"])
        self.pace = tk.BooleanVar(value=cfg["pace"])
        self.coach = tk.BooleanVar(value=cfg["coach"])
        self.incidents = tk.BooleanVar(value=cfg["incidents"])
        self.sof = tk.BooleanVar(value=cfg["sof"])
        self.radar = tk.BooleanVar(value=cfg["radar"])
        self.radar_size = tk.IntVar(value=cfg["radar_size"])
        self.radar_xy = cfg["radar_x"], cfg["radar_y"]
        self.radar_window = None
        self.voice = tk.StringVar(value=VOICES[cfg["voice"]])
        self.radio = tk.BooleanVar(value=cfg["radio"])
        self.volume = tk.IntVar(value=cfg["volume"])
        self.rate = tk.IntVar(value=cfg["rate"])
        self.status = tk.StringVar()
        self.commands_window = None
        self.lang.trace_add("write", lambda *_: self.commands_window and self.show_commands())

        ttk.Label(root, text="Réglages", style="Title.TLabel").pack(anchor="w")
        columns = ttk.Frame(root)
        columns.pack(fill="both")
        f, right = ttk.Frame(columns), ttk.Frame(columns)      # voix et écoute à gauche, annonces et radar à droite
        f.pack(side="left", anchor="n", padx=(0, 40))
        right.pack(side="left", anchor="n")
        for column in (f, right):
            column.columnconfigure(1, weight=1)

        r = self.section(f, 0, "LANGUE")
        lang = ttk.Frame(f)
        lang.grid(row=r, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(lang, text="Français", value="fr", variable=self.lang).pack(side="left", padx=(0, 18))
        ttk.Radiobutton(lang, text="English", value="en", variable=self.lang).pack(side="left")

        r = self.section(f, r + 1, "PUSH-TO-TALK")
        ttk.Checkbutton(f, text="Commandes vocales", variable=self.voice_commands).grid(row=r, column=0, sticky="w")
        self.key_btn = ttk.Button(f, textvariable=self.ptt, style="Key.TButton", command=self.capture_key)
        self.key_btn.grid(row=r, column=2, sticky="e")
        self.key_hint = ttk.Label(f, text="Touche (cliquer pour changer)", style="Muted.TLabel")
        self.key_hint.grid(row=r, column=1, sticky="e", padx=8)

        ttk.Button(f, text="Voir toutes les commandes vocales", command=self.show_commands).grid(
            row=r + 1, column=0, columnspan=3, sticky="w", pady=(8, 0))

        r = self.section(f, r + 2, "MICRO")
        ttk.Combobox(f, textvariable=self.mic, values=[DEFAULT_MIC, *mic_names()], state="readonly", width=34).grid(
            row=r, column=0, columnspan=2, sticky="ew", padx=(0, 10))
        self.mic_btn = ttk.Button(f, text="Tester", command=self.test_mic)
        self.mic_btn.grid(row=r, column=2, sticky="e")
        ttk.Progressbar(f, variable=self.mic_level, maximum=100).grid(row=r + 1, column=0, columnspan=3, sticky="ew", pady=8)
        ttk.Checkbutton(f, text="Garder les phrases non comprises", variable=self.keep_missed).grid(
            row=r + 2, column=0, columnspan=2, sticky="w")
        ttk.Button(f, text="Dossier", command=self.open_missed).grid(row=r + 2, column=2, sticky="e")

        r = self.section(f, r + 3, "VOIX")
        ttk.Label(f, text="Voix française").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Combobox(f, textvariable=self.voice, values=list(VOICES.values()), state="readonly", width=16).grid(
            row=r, column=1, sticky="w", padx=10)
        ttk.Checkbutton(f, text="Effet radio", variable=self.radio).grid(row=r, column=2, sticky="e")
        r += 1
        r = self.slider(f, r, "Volume", self.volume, 0, 100)
        r = self.slider(f, r, "Vitesse (Tom)", self.rate, -10, 10)

        f = right
        r = self.section(f, 0, "ANNONCES")
        ttk.Checkbutton(f, text="Spotter (voitures à gauche et à droite)", variable=self.spotter).grid(
            row=r, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(f, text="Essence (tours restants)", variable=self.fuel).grid(
            row=r + 1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(f, text="Écarts (quand tu rattrapes ou te fais rattraper)", variable=self.gaps).grid(
            row=r + 2, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(f, text="Stratégie (tour d'arrêt, pluie, température)", variable=self.strategy).grid(
            row=r + 3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(f, text="Rythme (temps qui s'améliorent ou se dégradent)", variable=self.pace).grid(
            row=r + 4, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(f, text="Conseils de pilotage (où tu perds du temps)", variable=self.coach).grid(
            row=r + 5, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(f, text="Incidents (sorties de piste, total de x)", variable=self.incidents).grid(
            row=r + 6, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(f, text="Force du peloton (SOF) avant le départ", variable=self.sof).grid(
            row=r + 7, column=0, columnspan=3, sticky="w", pady=(4, 0))

        r = self.section(f, r + 8, "RADAR")
        ttk.Checkbutton(f, text="Afficher le radar (voitures proches)", variable=self.radar).grid(
            row=r, column=0, columnspan=2, sticky="w")
        self.radar_btn = ttk.Button(f, text="Placer", command=self.place_radar)
        self.radar_btn.grid(row=r, column=2, sticky="e")
        r = self.slider(f, r + 1, "Taille", self.radar_size, 160, 400)
        self.radar_size.trace_add("write", lambda *_: self.radar_window and self.preview_radar())

        bar = ttk.Frame(root)
        bar.pack(fill="x", pady=(22, 0))
        ttk.Button(bar, text="Tester la voix", command=self.test_voice).pack(side="left")
        ttk.Button(bar, text="Démarrer", style="Go.TButton", command=self.start).pack(side="right")
        ttk.Button(bar, text="Enregistrer", command=self.save).pack(side="right", padx=8)
        ttk.Label(root, textvariable=self.status, style="Muted.TLabel").pack(anchor="w", pady=(10, 0))

    def section(self, f, r, title):
        ttk.Label(f, text=title, style="Section.TLabel").grid(row=r, column=0, columnspan=3, sticky="w", pady=(16, 6))
        return r + 1

    def slider(self, f, r, label, var, lo, hi):
        ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3)
        ttk.Scale(f, from_=lo, to=hi, variable=var, length=220,
                  command=lambda v: var.set(round(float(v)))).grid(row=r, column=1, sticky="ew", padx=10)
        ttk.Label(f, textvariable=var, width=4, anchor="e").grid(row=r, column=2, sticky="e")
        return r + 1

    # --- actions ---------------------------------------------------------------
    def values(self):
        return {"lang": self.lang.get(), "ptt": self.ptt.get(), "voice_commands": self.voice_commands.get(),
                "mic": "" if self.mic.get() == DEFAULT_MIC else self.mic.get(), "keep_missed": self.keep_missed.get(),
                "spotter": self.spotter.get(), "fuel": self.fuel.get(), "gaps": self.gaps.get(),
                "strategy": self.strategy.get(), "pace": self.pace.get(),
                "coach": self.coach.get(), "incidents": self.incidents.get(),
                "sof": self.sof.get(),
                "radar": self.radar.get(), "radar_size": int(self.radar_size.get()),
                "radar_x": self.radar_xy[0], "radar_y": self.radar_xy[1],
                "voice": next(k for k, name in VOICES.items() if name == self.voice.get()), "radio": self.radio.get(),
                "volume": int(self.volume.get()), "rate": int(self.rate.get())}

    def place_radar(self):
        """Montre un aperçu à glisser à la souris; un deuxième clic sur le bouton garde la place."""
        if self.radar_window:
            self.close_radar()
            self.status.set("Place du radar choisie. Clique sur Enregistrer ou Démarrer pour la garder.")
        else:
            self.preview_radar()
            self.radar_btn.configure(text="Terminé")
            self.status.set("Glisse le radar où tu veux, puis clique sur Terminé.")

    def close_radar(self):
        self.radar_window.destroy()
        self.radar_window = None
        self.radar_btn.configure(text="Placer")

    def preview_radar(self):
        if self.radar_window:
            self.radar_window.destroy()
        size = int(self.radar_size.get())
        w = self.radar_window = tk.Toplevel(self.root)
        canvas = radar.dress(w, size, *self.radar_xy)
        canvas.configure(cursor="fleur")
        radar.draw(canvas, radar.SAMPLE, size)
        grab = {}

        def press(e):
            grab["at"] = e.x_root - w.winfo_x(), e.y_root - w.winfo_y()

        def move(e):
            if grab:
                self.radar_xy = e.x_root - grab["at"][0], e.y_root - grab["at"][1]
                w.geometry("+{}+{}".format(*self.radar_xy))
        canvas.bind("<Button-1>", press)
        canvas.bind("<B1-Motion>", move)

    def show_commands(self):
        """Tout ce qu'on peut dire, dans la langue choisie; suit le changement de langue."""
        if self.commands_window:
            self.close_commands()
        w = self.commands_window = tk.Toplevel(self.root, bg=BG)
        w.title("Ingénieur de course — Commandes vocales")
        w.geometry(f"760x{min(720, w.winfo_screenheight() - 120)}")
        w.minsize(560, 300)
        w.protocol("WM_DELETE_WINDOW", self.close_commands)
        w.bind("<Escape>", lambda e: self.close_commands())
        ttk.Label(w, text="Commandes vocales", style="Title.TLabel").pack(anchor="w", padx=24, pady=(18, 2))
        ttk.Label(w, text=f"Garde {self.ptt.get()} enfoncé, dis une des phrases, puis relâche.",
                  style="Muted.TLabel").pack(anchor="w", padx=24, pady=(0, 10))
        bar = ttk.Scrollbar(w)
        bar.pack(side="right", fill="y")
        t = tk.Text(w, bg=BG, fg=FG, font=FONT, relief="flat", highlightthickness=0, wrap="word", padx=24, pady=4,
                    cursor="arrow", tabs=(270,), yscrollcommand=bar.set)
        t.pack(side="left", fill="both", expand=True)
        bar.configure(command=t.yview)
        t.tag_configure("title", font=("Segoe UI Semibold", 10), foreground=MUTED, spacing1=16, spacing3=6)
        t.tag_configure("row", lmargin2=270, spacing1=3, spacing3=3)
        t.tag_configure("label", foreground=MUTED)
        for title, rows in cheat_sheet(self.lang.get()):
            t.insert("end", title + "\n", "title")
            for label, said in rows:
                t.insert("end", label + "\t", ("row", "label"), "  ·  ".join(said) + "\n", "row")
        t.configure(state="disabled")
        self.commands_text = t

    def close_commands(self):
        self.commands_window.destroy()
        self.commands_window = None

    def capture_key(self):
        self.key_hint.configure(text="Appuie sur une lettre ou un chiffre…")
        self.root.bind("<Key>", self.on_key)

    def on_key(self, event):
        ch = (event.char or "").upper()
        if len(ch) == 1 and ch.isalnum() and ch.isascii():
            self.ptt.set(ch)
            self.root.unbind("<Key>")
            self.key_hint.configure(text="Touche (cliquer pour changer)")
        elif event.keysym == "Escape":
            self.root.unbind("<Key>")
            self.key_hint.configure(text="Touche (cliquer pour changer)")

    def save(self):
        settings.save(self.values())
        self.status.set("Enregistré. Pris en compte au prochain démarrage.")

    def start(self):
        settings.save(self.values())
        os.startfile(os.path.join(HERE, "lancer.bat"))
        self.status.set("Ingénieur démarré dans sa propre fenêtre (il remplace celui qui tournait).")

    def open_missed(self):
        from .listen import missed_dir
        os.makedirs(missed_dir(), exist_ok=True)
        os.startfile(missed_dir())

    def test_mic(self):
        """Écoute quatre secondes : niveau en direct, puis ce qui est compris. Le fil d'écoute ne touche pas à tkinter."""
        v = self.values()
        state = {"level": 0, "status": "Préparation de l'écoute…", "done": False}
        self.mic_btn.state(["disabled"])

        def run():
            try:
                from .listen import try_mic
                peak, text = try_mic(v["lang"], v["mic"], phrases(v["lang"]), lambda n: state.update(level=n),
                                     lambda: state.update(status="Parle maintenant : dis une commande…"),
                                     log=lambda m: state.update(status=m))
                state["status"] = mic_verdict(peak, text, v["lang"])
            except ImportError:
                state["status"] = "Il manque vosk et sounddevice (pip install -r requirements.txt)."
            except Exception as e:      # micro occupé, refusé par Windows, modèle introuvable…
                state["status"] = f"Micro inutilisable : {e}"
            state["done"] = True

        def refresh():
            done = state["done"]
            self.mic_level.set(0 if done else min(100, state["level"] // 50))
            self.status.set(state["status"])
            if done:
                self.mic_btn.state(["!disabled"])
            else:
                self.root.after(50, refresh)
        threading.Thread(target=run, daemon=True).start()
        refresh()

    def test_voice(self):
        v = self.values()
        self.status.set("Préparation de la voix…")

        def run():
            from .voice import Voice
            voice = Voice(v["lang"], log=lambda m: self.root.after(0, self.status.set, m), rate=v["rate"],
                          volume=v["volume"], voice=v["voice"], radio=v["radio"])
            wanted = voice.engine
            said = [voice_text(voice.lang)]
            voice.render(said)
            voice.close()
            import winsound
            path = voice.ready(said[0])
            if path:
                winsound.PlaySound(path, winsound.SND_FILENAME)
            if path and voice.engine == wanted and (v["voice"] == "tom" or v["lang"] == "en" or wanted.startswith("pocket")):
                self.root.after(0, self.status.set, "")      # sinon, on laisse le message qui dit pourquoi
        threading.Thread(target=run, daemon=True).start()


def mic_names():
    """Micros branchés; vide si sounddevice n'est pas installé ou s'il n'y a aucun micro."""
    try:
        import sounddevice
        from .listen import microphones
        return list(microphones(sounddevice))
    except Exception:
        return []


def mic_verdict(peak, text, lang):
    from .listen import QUIET, WEAK
    if peak < QUIET:
        return "Aucun son : vérifie le micro choisi, et son accès dans la confidentialité de Windows."
    key, _ = understand(text, "", lang)
    weak = " Micro faible : monte son niveau dans Windows." if peak < WEAK else ""
    if key:
        return f"Compris : « {text} » ({label(key)}).{weak}"
    return f"Pas compris : « {text or '…'} ».{weak}"


def voice_text(lang):
    from .voice import text
    return text("radio_ok", lang)


def main():
    root = tk.Tk()
    SettingsWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
