"""Fenêtre de réglages : python -m ingenieur.gui (ou parametres.bat)."""
import os
import threading
import tkinter as tk
from tkinter import ttk

from . import settings

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BG, FG, MUTED, ACCENT = "#f6f6f4", "#1d1d1b", "#77776f", "#c8102e"
FONT = ("Segoe UI", 10)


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
        self.spotter = tk.BooleanVar(value=cfg["spotter"])
        self.fuel = tk.BooleanVar(value=cfg["fuel"])
        self.gaps = tk.BooleanVar(value=cfg["gaps"])
        self.strategy = tk.BooleanVar(value=cfg["strategy"])
        self.pace = tk.BooleanVar(value=cfg["pace"])
        self.coach = tk.BooleanVar(value=cfg["coach"])
        self.incidents = tk.BooleanVar(value=cfg["incidents"])
        self.sof = tk.BooleanVar(value=cfg["sof"])
        self.volume = tk.IntVar(value=cfg["volume"])
        self.rate = tk.IntVar(value=cfg["rate"])
        self.status = tk.StringVar()

        f = ttk.Frame(root)
        f.pack(fill="both")
        f.columnconfigure(1, weight=1)
        r = 0
        ttk.Label(f, text="Réglages", style="Title.TLabel").grid(row=r, column=0, columnspan=3, sticky="w", pady=(0, 14))

        r = self.section(f, r + 1, "LANGUE")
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

        r = self.section(f, r + 1, "ANNONCES")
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

        r = self.section(f, r + 8, "VOIX")
        r = self.slider(f, r, "Volume", self.volume, 0, 100)
        r = self.slider(f, r, "Vitesse", self.rate, -10, 10)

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
                "spotter": self.spotter.get(), "fuel": self.fuel.get(), "gaps": self.gaps.get(),
                "strategy": self.strategy.get(), "pace": self.pace.get(),
                "coach": self.coach.get(), "incidents": self.incidents.get(),
                "sof": self.sof.get(),
                "volume": int(self.volume.get()), "rate": int(self.rate.get())}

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

    def test_voice(self):
        v = self.values()
        self.status.set("Préparation de la voix…")

        def run():
            from .voice import Voice
            voice = Voice(v["lang"], log=lambda m: None, rate=v["rate"], volume=v["volume"])
            voice.render([voice_text(voice.lang)])
            import winsound
            winsound.PlaySound(voice.path(voice_text(voice.lang)), winsound.SND_FILENAME)
            self.root.after(0, lambda: self.status.set(""))
        threading.Thread(target=run, daemon=True).start()


def voice_text(lang):
    from .voice import text
    return text("radio_ok", lang)


def main():
    root = tk.Tk()
    SettingsWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
