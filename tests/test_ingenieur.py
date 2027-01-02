"""Tests : python -m unittest discover -s tests"""
import os
import struct
import tempfile
import unittest

from ingenieur import irsdk
from ingenieur.engineer import FuelEngineer
from ingenieur.irsdk import LR_BOTH, LR_CLEAR, LR_LEFT, LR_OFF, LR_RIGHT, LR_TWO_LEFT, LR_TWO_RIGHT, IbtFile
from ingenieur.spotter import STABLE, STILL_THERE, Spotter
from ingenieur.voice import PHRASES, PRERENDER, text


def drive(spotter, states, dt=0.02, **kw):
    """Fait rouler le spotter sur une suite d'états (chacun tenu `hold` secondes) → messages dits."""
    out, t = [], 0.0
    for state, hold in states:
        end = t + hold
        while t < end:
            out += spotter.update(state, t, **kw)
            t += dt
    return out


class SpotterTest(unittest.TestCase):
    def test_overtake_on_left(self):
        said = drive(Spotter(), [(LR_CLEAR, 1), (LR_LEFT, 2), (LR_CLEAR, 1)])
        self.assertEqual(said, ["car_left", "clear_left"])

    def test_three_wide_then_clear_one_side(self):
        said = drive(Spotter(), [(LR_CLEAR, 1), (LR_RIGHT, 1), (LR_BOTH, 1), (LR_LEFT, 1), (LR_CLEAR, 1)])
        self.assertEqual(said, ["car_right", "three_wide_middle", "clear_right", "clear_left"])

    def test_two_cars_same_side(self):
        said = drive(Spotter(), [(LR_CLEAR, 1), (LR_LEFT, 1), (LR_TWO_LEFT, 1), (LR_LEFT, 1), (LR_CLEAR, 1)])
        self.assertEqual(said, ["car_left", "three_wide_right", "clear_left"])   # 2 → 1 à gauche : silence
        said = drive(Spotter(), [(LR_CLEAR, 1), (LR_TWO_RIGHT, 1), (LR_CLEAR, 1)])
        self.assertEqual(said, ["three_wide_left", "clear_right"])

    def test_flicker_ignored(self):
        """Un état d'une seule image (plus court que STABLE) n'est pas annoncé."""
        said = drive(Spotter(), [(LR_CLEAR, 1), (LR_LEFT, STABLE / 2), (LR_CLEAR, 1)], dt=STABLE / 2)
        self.assertEqual(said, [])

    def test_still_there_reminder(self):
        said = drive(Spotter(), [(LR_CLEAR, 1), (LR_RIGHT, STILL_THERE * 2 + 0.5), (LR_CLEAR, 1)])
        self.assertEqual(said, ["car_right", "still_there", "still_there", "clear_right"])

    def test_silent_in_pits_slow_or_off(self):
        self.assertEqual(drive(Spotter(), [(LR_LEFT, 2)], on_pit_road=True), [])
        self.assertEqual(drive(Spotter(), [(LR_LEFT, 2)], speed=3.0), [])
        self.assertEqual(drive(Spotter(), [(LR_OFF, 1), (None, 1)]), [])

    def test_car_already_there_when_activated(self):
        """Sortie des puits avec une voiture à côté : on l'annonce."""
        self.assertEqual(drive(Spotter(), [(LR_LEFT, 1)]), ["car_left"])


def laps(fuels, pit_laps=(), start_lap=1):
    """Images simulées : une fin de tour par niveau d'essence donné."""
    out = []
    for i, f in enumerate(fuels):
        lap = start_lap + i
        out.append({"Lap": lap, "FuelLevel": f, "OnPitRoad": lap in pit_laps, "IsOnTrack": True})
        out.append({"Lap": lap, "FuelLevel": f - 0.01, "OnPitRoad": False, "IsOnTrack": True})
    return out


class FuelTest(unittest.TestCase):
    def run_all(self, frames):
        e, said = FuelEngineer(), []
        for fr in frames:
            said += e.update(fr)
        return e, said

    def test_laps_left_announced(self):
        e, said = self.run_all(laps([40.0, 37.0, 34.0, 31.0]))
        self.assertAlmostEqual(e.per_lap(), 3.0, places=1)
        self.assertEqual(said[0], ("fuel_laps", {"n": 12, "per_lap": 3.0}))   # 37 / 3 → 12 tours

    def test_every_lap_when_low(self):
        _, said = self.run_all(laps([15.0, 12.0, 9.0, 6.0, 3.0, 1.0]))
        self.assertEqual([s[0] for s in said], ["fuel_laps", "fuel_laps", "fuel_laps", "fuel_laps", "fuel_last_lap"])

    def test_pit_lap_and_refuel_not_counted(self):
        frames = laps([40.0, 37.0, 34.0], pit_laps={3}) + laps([60.0, 57.0], start_lap=4)
        e, _ = self.run_all(frames)
        self.assertEqual(list(e.usage), [3.0, 3.0])   # tours 1→2, 4→5 seulement (tour 3 au stand, ravitaillement)

    def test_parked_and_reset_laps_ignored(self):
        """Voiture arrêtée (0 L) ou reset (essence qui saute) : hors moyenne."""
        e, _ = self.run_all(laps([40.0, 37.0, 34.0, 34.0, 34.0, 34.0, 31.0, 30.9, 28.0]))
        self.assertEqual([round(u, 1) for u in e.usage], [3.0, 3.0, 2.9])   # 0 L (3 tours) et 0,1 L écartés
        self.assertEqual(int(e.laps_left(28.0)), 9)

    def test_grid_is_not_a_lap(self):
        """Vu à Zandvoort (2026-10-04) : tour 0 → 1 sur la grille (0,2 L), pris pour la moyenne de toute la course."""
        e, _ = self.run_all(laps([52.0, 51.8, 49.2, 46.6, 44.0], start_lap=0))
        self.assertEqual([round(u, 1) for u in e.usage], [2.6, 2.6, 2.6])

    def test_silent_after_the_finish(self):
        _, said = self.run_all([{**fr, "SessionState": 5} for fr in laps([9.0, 6.0, 3.0, 1.0])])
        self.assertEqual(said, [])

    def test_wrong_average_is_replaced(self):
        e, _ = self.run_all(laps([52.0, 51.0, 48.4, 45.8]))                  # un tour à 1 L, puis 2,6 L deux fois
        self.assertEqual([round(u, 1) for u in e.usage], [2.6, 2.6])

    def test_announce_every_five_laps_counts_all_laps(self):
        fuels = [100.0 - 2 * i for i in range(12)]
        _, said = self.run_all(laps(fuels))
        self.assertEqual(len(said), 3)   # tours 2, 7, 12 (marge > 5 tours)

    def test_off_track_resets(self):
        e = FuelEngineer()
        for fr in laps([40.0, 37.0]):
            e.update(fr)
        e.update({"Lap": 2, "FuelLevel": 37.0, "IsOnTrack": False})
        self.assertIsNone(e.lap)


def write_ibt(path, rows):
    """Petit .ibt synthétique : variables SessionTime (double), Lap (int), FuelLevel (float)."""
    vars_ = [("SessionTime", 5, 0), ("Lap", 2, 8), ("FuelLevel", 4, 12)]
    buf_len, var_off = 16, 144
    sess = b"WeekendInfo:\n TrackName: test\n\0"
    sess_off = var_off + len(vars_) * irsdk.VARHEADER.size
    data_off = sess_off + len(sess)
    out = bytearray(data_off + buf_len * len(rows))
    irsdk.HEADER.pack_into(out, 0, 2, 1, 60, 1, len(sess), sess_off, len(vars_), var_off, 1, buf_len, 0, 0)
    irsdk.VARBUF.pack_into(out, irsdk.VARBUF_OFFSET, 0, data_off, 0, 0)
    irsdk.DISK_SUBHEADER.pack_into(out, irsdk.DISK_SUBHEADER_OFFSET, 0, 0.0, 1.0, 1, len(rows))
    for i, (name, typ, off) in enumerate(vars_):
        irsdk.VARHEADER.pack_into(out, var_off + i * irsdk.VARHEADER.size, typ, off, 1, False, name.encode(), b"", b"")
    out[sess_off:sess_off + len(sess)] = sess
    for r, (t, lap, fuel) in enumerate(rows):
        struct.pack_into("<dif", out, data_off + r * buf_len, t, lap, fuel)
    with open(path, "wb") as fh:
        fh.write(out)


class IbtTest(unittest.TestCase):
    def test_read_synthetic_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.ibt")
            write_ibt(path, [(0.0, 1, 40.0), (1 / 60, 1, 39.5), (2 / 60, 2, 37.0)])
            ibt = IbtFile(path)
            snaps = list(ibt)
            self.assertEqual(len(snaps), 3)
            self.assertEqual(snaps[2]["Lap"], 2)
            self.assertAlmostEqual(snaps[1]["FuelLevel"], 39.5)
            self.assertIn("TrackName: test", ibt.session_info)
            self.assertIsNone(snaps[0].get("CarLeftRight"))
            ibt.close()


class SharedMemoryTest(unittest.TestCase):
    """La mémoire partagée d'iRacing est ouverte, jamais créée (sinon iRacing et SimHub perdent la télémétrie)."""

    def test_missing_mapping_is_not_created(self):
        name = "Local\\IngenieurCourseTest-absent"
        with self.assertRaises(FileNotFoundError):
            irsdk.SharedMemory(name)
        with self.assertRaises(FileNotFoundError):   # toujours absente après la tentative
            irsdk.SharedMemory(name)

    def test_live_sdk_without_iracing_creates_nothing(self):
        try:
            irsdk.SharedMemory().close()
            self.skipTest("le simulateur iRacing est lancé")
        except FileNotFoundError:
            pass
        sdk = irsdk.LiveSdk()
        self.assertFalse(sdk.connected())
        self.assertIsNone(sdk.wait(timeout=0.01))
        with self.assertRaises(FileNotFoundError):
            irsdk.SharedMemory().close()

    def test_reads_mapping_created_by_the_sim(self):
        import mmap as mm
        name = "Local\\IngenieurCourseTest-sim"
        sim = mm.mmap(-1, 64 * 1024, tagname=name)          # le « simulateur » crée la zone, en écriture
        irsdk.HEADER.pack_into(sim, 0, 2, 1, 60, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        mem = irsdk.SharedMemory(name)
        self.assertGreaterEqual(len(mem.view), 64 * 1024)
        self.assertEqual(irsdk.HEADER.unpack_from(mem.view, 0)[1], 1)
        irsdk.HEADER.pack_into(sim, 0, 2, 0, 60, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        self.assertEqual(irsdk.HEADER.unpack_from(mem.view, 0)[1], 0)   # on voit ses écritures en direct
        mem.close()
        sim.close()


class CommandsTest(unittest.TestCase):
    def test_match_both_languages(self):
        from ingenieur import commands
        self.assertEqual(commands.match("combien d'essence", "fr"), ("fuel", None))
        self.assertEqual(commands.match(" How Much Fuel ", "en"), ("fuel", None))
        self.assertEqual(commands.match("ouvre la fenêtre", "fr"), (None, None))
        self.assertEqual(commands.match("pression plus deux", "fr"), ("pressure_up", 2))
        self.assertEqual(commands.match("ajoute vingt-cinq litres", "fr"), ("fuel_add", 25))
        self.assertEqual(commands.match("add twenty five liters", "en"), ("fuel_add", 25))
        for lang in ("fr", "en"):
            phrases = commands.phrases(lang)
            self.assertEqual(len(phrases), len(set(phrases)), f"phrase en double ({lang})")

    def test_lap_time_spoken(self):
        from ingenieur.commands import lap_time
        self.assertEqual(lap_time(83.24, "fr"), "1 minute 23 virgule 2")
        self.assertEqual(lap_time(83.24, "en"), "1 23 point 2")
        self.assertEqual(lap_time(45.0, "fr"), "45 virgule 0")

    def test_answers(self):
        from ingenieur.commands import answer
        e = FuelEngineer()
        for fr in laps([40.0, 37.0]):
            e.update(fr)
        snap = {"FuelLevel": 37.04, "PlayerCarPosition": 4, "LapLastLapTime": 92.5, "LapBestLapTime": 0.0,
                "SessionLapsRemainEx": 32767, "SessionTimeRemain": 1250.0}
        self.assertEqual(answer("fuel", snap, e, "fr"), ("fuel_status", {"l": "37,0", "n": 12}))
        self.assertEqual(answer("fuel", snap, FuelEngineer(), "en"), ("fuel_liters", {"l": "37.0"}))
        self.assertEqual(answer("position", snap, e, "fr"), ("position_is", {"p": 4}))
        self.assertEqual(answer("last_lap", snap, e, "en"), ("last_lap", {"t": "1 32 point 5"}))
        self.assertEqual(answer("best_lap", snap, e, "fr"), ("no_lap_time", {}))
        self.assertEqual(answer("remaining", snap, e, "fr"), ("time_left", {"m": 20}))   # course au temps
        self.assertEqual(answer("remaining", dict(snap, SessionLapsRemainEx=8), e, "fr"), ("laps_left", {"n": 8}))
        self.assertEqual(answer("fuel", None, e, "fr"), ("no_data", {}))
        self.assertEqual(answer("radio", None, e, "fr"), ("radio_ok", {}))

    def test_every_answer_has_a_phrase(self):
        from ingenieur.commands import COMMANDS
        for key in ["radio_ok", "not_understood", "no_data", "fuel_status", "fuel_liters", "position_is",
                    "no_position", "last_lap", "best_lap", "no_lap_time", "laps_left", "time_left"]:
            self.assertIn(key, PHRASES)
        for c in COMMANDS.values():
            self.assertEqual(set(c), {"fr", "en"})


SESSION_YAML = """DriverInfo:
 DriverCarFuelMaxLtr: 90.000
 DriverCarMaxFuelPct: 1.000
 DriverTires:
 - TireIndex: 0
   TireCompoundType: "Hard"
 - TireIndex: 1
   TireCompoundType: "Wet"
"""


class PitTest(unittest.TestCase):
    def setUp(self):
        from ingenieur import pit
        self.pit = pit
        self.sent = []
        self.send = lambda mode, value=0: self.sent.append((mode, value))
        self.session = pit.parse_session(SESSION_YAML)
        self.snap = {"FuelLevel": 45.0, "PitSvLFP": 199.95, "PitSvRFP": 199.95, "PitSvLRP": 199.95, "PitSvRRP": 199.95,
                     "PitSvFlags": 0, "PitSvFuel": 0.0, "SessionLapsRemainEx": 32767, "SessionTimeRemain": 600.0,
                     "LapLastLapTime": 93.0}
        self.fuel = FuelEngineer()
        for fr in laps([60.0, 57.0, 54.0]):          # 3 L par tour
            self.fuel.update(fr)

    def do(self, key, value=None, lang="fr", snap=None):
        self.sent.clear()
        return self.pit.handle(key, value, snap or self.snap, self.fuel, self.session, lang, self.send)

    def test_session_parsed(self):
        self.assertEqual(self.session, {"tank": 90.0, "compounds": {0: "Hard", 1: "Wet"}})

    def test_tires(self):
        p = self.pit
        self.assertEqual(self.do("tires_all"), ("pit_tires_all", {}))
        self.assertEqual(self.sent, [(p.CLEAR_TIRES, 0), (p.LF, 0), (p.RF, 0), (p.LR, 0), (p.RR, 0)])
        self.do("tires_left")
        self.assertEqual(self.sent, [(p.CLEAR_TIRES, 0), (p.LF, 0), (p.LR, 0)])
        self.assertEqual(self.do("tires_none"), ("pit_tires_none", {}))
        self.assertEqual(self.sent, [(p.CLEAR_TIRES, 0)])

    def test_pressure(self):
        reply = self.do("pressure_up", 1)             # 29 psi → 30 psi
        self.assertEqual(reply, ("pit_pressure", {"psi": "30"}))
        self.assertEqual(self.sent, [(t, 207) for t in (self.pit.LF, self.pit.RF, self.pit.LR, self.pit.RR)])
        self.assertEqual(self.do("pressure_down", 2, lang="en"), ("pit_pressure", {"psi": "27"}))

    def test_fuel(self):
        p = self.pit
        self.assertEqual(self.do("fuel_fill"), ("pit_fuel_fill", {"l": 45}))
        self.assertEqual(self.sent, [(p.FUEL, 45)])
        self.assertEqual(self.do("fuel_add", 20), ("pit_fuel_add", {"l": 20}))
        self.assertEqual(self.do("fuel_add", 60), ("pit_fuel_add", {"l": 45}))   # pas plus que la place libre
        # 600 s / 93 s → 7 tours + 1 = 8, + 0,5 de marge → 25,5 L, il en reste 45 → assez
        self.assertEqual(self.do("fuel_finish"), ("pit_fuel_enough", {}))
        self.assertEqual(self.sent, [(p.CLEAR_FUEL, 0)])
        low = dict(self.snap, FuelLevel=10.0)
        self.assertEqual(self.do("fuel_finish", snap=low), ("pit_fuel_finish", {"l": 16}))   # 25,5 − 10 → 16
        self.assertEqual(self.do("fuel_fill", snap=dict(self.snap, FuelLevel=90.0)), ("pit_tank_full", {}))
        self.fuel = FuelEngineer()
        self.assertEqual(self.do("fuel_finish"), ("pit_no_avg", {}))

    def test_compound_and_others(self):
        p = self.pit
        self.assertEqual(self.do("wet_tires"), ("pit_compound", {"c": "pluie"}))
        self.assertEqual(self.sent, [(p.COMPOUND, 1)])
        self.assertEqual(self.do("dry_tires", lang="en"), ("pit_compound", {"c": "Hard"}))
        self.assertEqual(self.do("repair"), ("pit_repair", {}))
        self.assertEqual(self.do("windshield"), ("pit_windshield", {}))
        self.assertEqual(self.do("clear_stop"), ("pit_clear", {}))
        self.assertEqual(self.sent, [(p.CLEAR_ALL, 0)])

    def test_not_sent_without_iracing(self):
        self.assertEqual(self.pit.handle("tires_all", None, None, self.fuel, self.session, "fr", self.send),
                         ("pit_unavailable", {}))
        self.assertEqual(self.pit.handle("tires_all", None, self.snap, self.fuel, self.session, "fr", None),
                         ("pit_unavailable", {}))

    def test_status(self):
        p = self.pit
        self.assertEqual(self.do("pit_status"), ("pit_nothing", {}))
        planned = dict(self.snap, PitSvFlags=p.F_LF | p.F_RF | p.F_LR | p.F_RR | p.F_FUEL | p.F_FR, PitSvFuel=30.0)
        self.assertEqual(self.do("pit_status", snap=planned),
                         ("pit_summary", {"details": "quatre pneus à 29 psi, 30 litres, réparation rapide"}))
        front = dict(self.snap, PitSvFlags=p.F_LF | p.F_RF, PitSvLFP=210.0, PitSvRFP=210.0)
        self.assertEqual(self.do("pit_status", lang="en", snap=front)[1], {"details": "front tires at 30.5 psi"})

    def test_every_pit_reply_has_a_phrase(self):
        from ingenieur import commands
        replies = set()
        for key in commands.PIT_COMMANDS:
            for snap in (self.snap, dict(self.snap, FuelLevel=10.0), dict(self.snap, FuelLevel=90.0)):
                replies.add(self.do(key, 1 if "pressure" in key else 20, snap=snap)[0])
        for r in replies:
            self.assertIn(r, PHRASES, r)


class SettingsTest(unittest.TestCase):
    def test_roundtrip_and_defaults(self):
        from ingenieur import settings
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "sub", "settings.json")
            self.assertEqual(settings.load(f), settings.DEFAULTS)          # absent → défauts
            settings.save({**settings.DEFAULTS, "lang": "en", "ptt": "q", "volume": 70}, f)
            got = settings.load(f)
            self.assertEqual((got["lang"], got["ptt"], got["volume"]), ("en", "Q", 70))
            with open(f, "w") as fh:
                fh.write("pas du json")
            self.assertEqual(settings.load(f), settings.DEFAULTS)          # illisible → défauts

    def test_clean_rejects_bad_values(self):
        from ingenieur.settings import DEFAULTS, clean
        got = clean({"lang": "de", "ptt": "F1", "volume": 300, "rate": -50, "spotter": "non", "x": 1})
        self.assertEqual(got, {**DEFAULTS, "volume": 100, "rate": -10})


class PiperTest(unittest.TestCase):
    def test_length_scale(self):
        from ingenieur.piper import length_scale
        self.assertEqual(length_scale(0), 1.0)
        self.assertEqual(length_scale(2), 0.92)
        self.assertEqual(length_scale(10), 0.6)
        self.assertGreater(length_scale(-10), 1.0)

    def test_scale_volume(self):
        import array, wave
        from ingenieur.piper import scale_volume
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.wav")
            with wave.open(f, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
                w.writeframes(array.array("h", [1000, -2000, 30000]).tobytes())
            scale_volume(f, 50)
            with wave.open(f, "rb") as w:
                self.assertEqual(list(array.array("h", w.readframes(3))), [500, -1000, 15000])


class SpokenTest(unittest.TestCase):
    def test_numbers_in_words(self):
        from ingenieur.spoken import french
        for raw, said in {
            "Tu es P4": "Tu es pé quatre",
            "Devant, Roy à 2,4 secondes": "Devant, Roy à deux virgule quatre secondes",
            "1 minute 23 virgule 2": "une minute vingt-trois virgule deux",
            "21 minutes, 21 tours": "vingt-et-une minutes, vingt-et-un tours",
            "Sortie de piste, 2 x. Tu es à 14": "Sortie de piste, deux ixe. Tu es à quatorze",
            "Force du peloton, 2450, avec 80 pilotes": "Force du peloton, deux mille quatre cent cinquante, avec quatre-vingts pilotes",
            "numéro 07": "numéro zéro sept", "1000 et 300": "mille et trois cents", "80000": "quatre-vingt mille",
            "Voiture à gauche": "Voiture à gauche",
        }.items():
            self.assertEqual(french(raw), said)

    def test_no_digit_left_in_any_phrase(self):
        from ingenieur.spoken import french
        from ingenieur.voice import prerender_phrases
        self.assertFalse([p for p in prerender_phrases("fr") if any(c.isdigit() for c in french(p))])


def tone(path, rate=24000, seconds=0.5, freq=800, head=0, streaming=False):
    """WAV : silence (head échantillons), puis un son. streaming : en-tête envoyé avant de connaître la durée."""
    import array, math, struct, wave
    x = array.array("h", [0] * head + [int(12000 * math.sin(2 * math.pi * freq * i / rate)) for i in range(int(rate * seconds))])
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(x.tobytes())
    with open(path, "rb") as fh:
        data = fh.read()
    return data[:40] + struct.pack("<I", 2_000_000_000) + data[44:] if streaming else data


class PocketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def length(self, path):
        import wave
        with wave.open(path) as w:
            return w.getnframes()

    def test_header_silence_and_volume(self):
        import array, wave
        from ingenieur.pocket import write_wav
        src, out = os.path.join(self.dir, "a.wav"), os.path.join(self.dir, "b.wav")
        write_wav(tone(src, head=24000, streaming=True), out, 50)
        self.assertLess(abs(self.length(out) - 12000), 3000)            # la seconde de silence est partie
        with wave.open(out) as w:
            self.assertLess(max(array.array("h", w.readframes(w.getnframes()))), 6100)
        with self.assertRaises(OSError):
            write_wav(tone(src, head=5000, seconds=0), out)

    def test_download_checks_the_file(self):
        import hashlib, pathlib
        from ingenieur.pocket import download
        src, out = pathlib.Path(self.dir, "a"), os.path.join(self.dir, "b")
        src.write_bytes(b"modele")
        with self.assertRaises(OSError):
            download(src.as_uri(), out, "0" * 64)
        self.assertEqual(os.listdir(self.dir), ["a"])                   # rien ne reste d'un mauvais fichier
        download(src.as_uri(), out, hashlib.sha256(b"modele").hexdigest())
        self.assertTrue(os.path.exists(out))

    def test_radio_narrows_the_band(self):
        import array, wave
        from ingenieur import radio
        src, out, level = os.path.join(self.dir, "a.wav"), os.path.join(self.dir, "b.wav"), {}
        for freq in (60, 1000, 9000):
            x = [math_sin(freq, i) for i in range(12000)]
            for kind, f in (("high", radio.LOW), ("high", radio.LOW), ("low", radio.HIGH)):
                x = radio.run(x, radio.biquad(kind, f, 24000))
            level[freq] = max(map(abs, x[6000:]))
        self.assertGreater(level[1000], 0.8)
        self.assertLess(max(level[60], level[9000]), 0.15)
        tone(src)
        radio.apply(src, out)
        self.assertEqual(self.length(out), self.length(src))
        with wave.open(out) as w:
            self.assertLessEqual(max(map(abs, array.array("h", w.readframes(99999)))), 12000)

    def voice(self, **kw):
        """Voix Estelle, avec un faux moteur et un faux Piper."""
        from unittest import mock
        from ingenieur import pocket, voice
        engine = mock.Mock()
        engine.render.side_effect = lambda text, path, volume: tone(path)
        fake = lambda jobs, *a: [tone(j["path"]) for j in jobs]
        for p in (mock.patch.object(pocket, "ensure", lambda v, log: v != "tom"), mock.patch.object(pocket, "Engine", lambda v: engine),
                  mock.patch.object(voice.piper, "ensure", lambda *a: True), mock.patch.object(voice.piper, "render", fake)):
            p.start()
            self.addCleanup(p.stop)
        self.logs = []
        return voice.Voice("fr", cache_dir=self.dir, log=self.logs.append, **kw), engine

    def test_voice_choice_and_cache(self):
        v, engine = self.voice(voice="estelle")
        v.render(["Dégagé", "Dégagé"])
        v.render(["Dégagé"])
        self.assertEqual(engine.render.call_count, 1)
        self.assertTrue(v.ready("Dégagé"))
        tom, _ = self.voice(voice="tom")
        self.assertEqual(tom.engine, "piper")
        self.assertIsNone(tom.ready("Dégagé"))                          # chaque voix a ses fichiers
        v.radio = True
        self.assertIsNone(v.ready("Dégagé"))

    def test_breakdown_falls_back_without_losing_the_spotter(self):
        v, engine = self.voice(voice="estelle", radio=True)
        v.render(["Voiture à gauche"])
        ready = v.ready("Voiture à gauche")
        engine.render.side_effect = OSError("arrêté")
        v.render(["Encore 3 tours"])
        self.assertEqual(v.engine, "piper")
        self.assertTrue(v.ready("Encore 3 tours"))
        self.assertEqual(v.ready("Voiture à gauche"), ready)            # déjà prête avec l'autre voix
        self.assertTrue(engine.close.called)
        self.assertEqual(len([m for m in self.logs if "voix habituelle" in m]), 1)

    def test_closing_is_not_a_breakdown(self):
        v, engine = self.voice(voice="estelle")

        def killed(*a):
            v.close()
            raise OSError("fermé")
        engine.render.side_effect = killed
        v.render(["Dégagé"])
        v.render(["Dégagé à gauche"])
        self.assertEqual((v.engine, self.logs, engine.render.call_count), ("pocket-estelle", [], 1))

    def test_engine_restarts_once(self):
        from unittest import mock
        from ingenieur import pocket
        out = os.path.join(self.dir, "b.wav")
        e = pocket.Engine("estelle")
        e.start = mock.Mock(side_effect=lambda: setattr(e, "process", mock.Mock(poll=lambda: None)))
        e.ask = mock.Mock(side_effect=[OSError("coupé"), tone(out)])
        e.render("Dégagé", out)
        self.assertEqual(e.start.call_count, 2)
        e.ask = mock.Mock(side_effect=OSError("coupé"))
        with self.assertRaises(OSError):
            e.render("Dégagé", out)
        e.close()
        with self.assertRaises(OSError):
            pocket.Engine.start(e)                                      # fermé : jamais relancé

    def test_spotter_is_ready_before_the_start(self):
        from unittest import mock
        from ingenieur.voice import PHRASES, text
        v, _ = self.voice(voice="estelle")
        with mock.patch("ingenieur.voice.threading.Thread"):            # le reste est rendu plus tard
            v.prerender()
        for key in PHRASES:
            if key.startswith(("car_", "clear_", "three_wide", "still")):
                self.assertTrue(v.ready(text(key, "fr")), key)
        self.assertIsNone(v.ready("Pas encore de données"))

    def test_settings(self):
        from ingenieur.pocket import VOICES
        from ingenieur.settings import clean
        self.assertEqual([clean({"voice": v})["voice"] for v in ("estelle", "inconnue", 3)], ["estelle", "tom", "tom"])
        try:
            from ingenieur import gui
        except ImportError:
            self.skipTest("tkinter absent")
        self.assertEqual(set(gui.VOICES), {"tom", *VOICES})


def math_sin(freq, i, rate=24000):
    import math
    return math.sin(2 * math.pi * freq * i / rate)


YAML = """WeekendInfo:
 TrackName: test
SessionInfo:
 Sessions:
 - SessionNum: 0
   SessionLaps: unlimited
   SessionType: Practice
 - SessionNum: 1
   SessionLaps: 20
   SessionType: Race
DriverInfo:
 DriverCarEstLapTime: 91.5
 Drivers:
 - CarIdx: 0
   UserName: Alice Martin
   CarNumber: "12"
   IRating: 2345
   LicLevel: 14
   LicString: B 3.41
 - CarIdx: 1
   UserName: Moi Pilote
   IRating: 1800
   LicString: C 2.50
 - CarIdx: 2
   UserName: Bob Tremblay2
   IRating: 0
"""


def race_snap(lap, ahead_gap, behind_gap, session_num=1, pit=(False, False, False)):
    """Moi (1) 2e, Alice (0) devant, Bob (2) derrière. Écarts en s; je suis à 10 s de la ligne."""
    return {"PlayerCarIdx": 1, "SessionNum": session_num, "LapLastLapTime": 90.0,
            "CarIdxLap": [lap, lap, lap], "CarIdxEstTime": [10 + ahead_gap, 10.0, 10 - behind_gap],
            "CarIdxClassPosition": [1, 2, 3], "CarIdxClass": [5, 5, 5], "CarIdxOnPitRoad": list(pit),
            "CarIdxBestLapTime": [89.0, 89.6, 90.4]}


class GapsTest(unittest.TestCase):
    def setUp(self):
        from ingenieur import gaps
        self.gaps = gaps
        self.session = gaps.parse_session(YAML)

    def test_parse_session(self):
        self.assertEqual(self.session["drivers"], {0: "Alice Martin", 1: "Moi Pilote", 2: "Bob Tremblay2"})
        self.assertEqual(self.session["session_types"], {0: "Practice", 1: "Race"})
        self.assertEqual(self.session["est_lap"], 91.5)
        self.assertEqual(self.gaps.short_name("Bob Tremblay2"), "Tremblay")

    def test_relative_across_the_line(self):
        snap = race_snap(5, 0, 0)
        snap["CarIdxLap"], snap["CarIdxEstTime"] = [6, 5, 5], [1.0, 88.0, 80.0]   # Alice a passé la ligne, pas moi
        self.assertAlmostEqual(self.gaps.relative(snap, 0, 90.0), 3.0)
        self.assertAlmostEqual(self.gaps.relative(snap, 2, 90.0), -8.0)

    def test_behind_catching_up_is_announced(self):
        g, said = self.gaps.Gaps(), []
        for lap, behind in zip(range(1, 6), (2.4, 2.0, 1.6, 1.2, 0.8)):
            said += [(lap, k, p) for k, p in g.update(race_snap(lap, 5.0, behind), self.session, "fr")]
        self.assertEqual(said[0], (4, "gap_behind_closing", {"name": "Tremblay", "gap": "1,2", "d": 4}))
        self.assertEqual(len(said), 1)   # pas de nouvelle annonce au tour suivant (une aux 2 tours)

    def test_answers(self):
        g = self.gaps.Gaps()
        for lap, ahead in zip(range(1, 4), (2.0, 2.0, 2.0)):
            g.update(race_snap(lap, ahead, 4.0 + lap * 0.3), self.session, "en")
        got = g.answer("gaps", race_snap(3, 2.0, 4.9), self.session, "en")
        self.assertEqual(got, [("gap_ahead_stable", {"name": "Martin", "gap": "2"}),
                               ("gap_behind_opening", {"name": "Tremblay", "gap": "4.9", "d": 3})])

    def test_practice_uses_best_laps_and_edges(self):
        g = self.gaps.Gaps()
        snap = race_snap(3, 2.0, 4.0, session_num=0)
        self.assertEqual(g.answer("gap_ahead", snap, self.session, "fr"),
                         [("gap_best_ahead", {"name": "Martin", "gap": "0,6"})])
        self.assertEqual(g.update(snap, self.session), [])          # pas d'alertes hors course
        snap["CarIdxBestLapTime"] = [89.8, 89.6, 90.4]               # je suis en tête
        self.assertEqual(g.answer("gap_ahead", snap, self.session, "fr"), [("gap_leader", {})])
        snap["CarIdxBestLapTime"] = [89.8, -1.0, 90.4]               # pas encore de tour
        self.assertEqual(g.answer("gaps", snap, self.session, "fr"), [("gap_no_position", {})])
        self.assertEqual(g.answer("gaps", None, self.session, "fr"), [("no_data", {})])

    def ask(self, key, *cars, lang="fr", **kw):
        """Moi (1) au tour 5, à mi-tour, 90 s au tour. cars : (CarIdx, tours et fraction, position, catégorie)."""
        snap = {"PlayerCarIdx": 1, "SessionNum": 1, "LapLastLapTime": 91.5, "CarIdxLap": [-1] * 5, "CarIdxLapDistPct": [-1.0] * 5,
                "CarIdxEstTime": [0.0] * 5, "CarIdxClassPosition": [0] * 5, "CarIdxClass": [5] * 5,
                "CarIdxOnPitRoad": [False] * 5, "CarIdxBestLapTime": [90.0, 91.0, 92.0, 93.0, 94.0]}
        names = {0: "Al Martin", 1: "Moi", 2: "Bob Tremblay", 3: "Luc Roy", 4: "Zoe Proto"}
        session = {**self.session, "drivers": names, "cars": dict.fromkeys(names, {}), "class_est": {0: 91.5, 1: 91.5, 2: 91.5, 3: 91.5, 4: 80.0}}
        for i, where, pos, cls in ((1, 5.5, 3, 5), *cars):
            snap["CarIdxLap"][i], snap["CarIdxLapDistPct"][i] = int(where), where % 1
            snap["CarIdxEstTime"][i], snap["CarIdxClassPosition"][i] = where % 1 * session["class_est"][i], pos
            snap["CarIdxClass"][i] = cls
        snap.update(kw)
        return [text(k, lang, **p) for k, p in self.gaps.Gaps().answer(key, snap, session, lang)]

    def test_same_car_on_track_and_in_standings(self):
        self.assertEqual(self.ask("gap_ahead", (0, 5.52, 2, 5)), ["Devant, Martin à 1,8 secondes"])
        self.assertEqual(self.ask("gap_behind", (2, 5.48, 4, 5)), ["Derrière, Tremblay à 1,8 secondes"])

    def test_car_on_track_then_the_one_in_standings(self):
        lapped = (3, 4.51, 9, 5)
        self.assertEqual(self.ask("gap_ahead", (0, 5.7, 2, 5), lapped),
                         ["Sur la piste, devant, Roy à 0,9 secondes", "Au classement, devant, Martin à 18,3 secondes"])
        self.assertEqual(self.ask("gap_behind", (2, 5.3, 4, 5), (0, 6.49, 1, 5), lang="en"),
                         ["On track, behind, Martin, 0.9 seconds", "In the standings, behind, Tremblay, 18.3 seconds"])
        self.assertEqual(self.ask("gap_ahead", lapped, CarIdxClassPosition=[0, 1, 0, 9, 0]),
                         ["Sur la piste, devant, Roy à 0,9 secondes", "Au classement, tu es en tête"])

    def test_same_driver_but_a_lap_ahead(self):
        self.assertEqual(self.ask("gap_ahead", (0, 6.51, 2, 5)),
                         ["Sur la piste, devant, Martin à 0,9 secondes", "Au classement, devant, Martin à 92,4 secondes"])

    def test_other_class_on_track(self):
        self.assertEqual(self.ask("gap_ahead", (0, 5.6, 2, 5), (4, 6.52, 1, 7))[0], "Sur la piste, devant, Proto à 1,8 secondes")

    def test_track_order_across_the_line_and_pits(self):
        me = {"CarIdxLapDistPct": [0.01, 0.99, -1.0, -1.0, -1.0], "CarIdxEstTime": [0.9, 90.6, 0, 0, 0], "CarIdxLap": [6, 5, -1, -1, -1]}
        self.assertEqual(self.ask("gap_ahead", (0, 6.01, 2, 5), **me), ["Devant, Martin à 1,8 secondes"])
        self.assertEqual(self.ask("gap_ahead", (0, 5.6, 2, 5), (3, 4.51, 9, 5), CarIdxOnPitRoad=[False, False, False, True, False]),
                         ["Devant, Martin à 9,1 secondes"])

    def test_just_overtaken_car_is_behind(self):
        """iRacing ne refait le classement qu'à la ligne : Martin y est encore devant moi."""
        self.assertEqual(self.ask("gap_ahead", (0, 5.49, 2, 5), (2, 5.6, 1, 5)), ["Devant, Tremblay à 9,1 secondes"])
        self.assertEqual(self.ask("gap_behind", (0, 5.49, 2, 5), (2, 5.6, 1, 5)), ["Derrière, Martin à 0,9 secondes"])

    def test_practice_gives_track_then_best_lap(self):
        self.assertEqual(self.ask("gap_ahead", (0, 2.52, 2, 5), SessionNum=0),
                         ["Sur la piste, devant, Martin à 1,8 secondes",
                          "Au classement, devant, Martin, plus rapide de 1 secondes au meilleur tour"])
        self.assertEqual(self.ask("gap_ahead", (0, 2.52, 2, 5), SessionNum=0, CarIdxBestLapTime=[90.0, 0, 0, 0, 0]), ["Sur la piste, devant, Martin à 1,8 secondes"])

    RESULTS = """SessionInfo:
 Sessions:
 - SessionNum: 0
   SessionType: Practice
   ResultsPositions:
   - Position: 1
     ClassPosition: 0
     CarIdx: 3
     Lap: 9
     Time: 88.5000
     FastestLap: 9
     FastestTime: 88.5000
     LastTime: 90.1
   - Position: 2
     ClassPosition: 1
     CarIdx: 2
     Lap: -1
     FastestTime: -1.0000
   ResultsFastestLap:
   - CarIdx: 255
     FastestLap: 0
     FastestTime: -1.0000
 - SessionNum: 1
   SessionType: Race
   ResultsPositions:
DriverInfo:
 Drivers:
"""

    def test_practice_ranked_by_best_lap(self):
        from ingenieur import commands, drivers
        self.assertEqual(self.gaps.best_laps(self.RESULTS), {0: {3: 88.5}, 1: {}})
        cars = {i: {"name": n, "number": str(i)} for i, n in enumerate(("Al Martin", "Moi", "Bob Tremblay", "Luc Roy", "Zoe Proto"))}
        s = {"session_types": {0: "Practice", 1: "Race"}, "best_laps": self.gaps.best_laps(self.RESULTS), "cars": cars, "drivers": {i: c["name"] for i, c in cars.items()},
             "classes": {0: 5, 1: 5, 2: 5, 3: 5, 4: 7}}
        # iRacing dit autre chose (positions, catégorie à zéro) : seul le meilleur tour compte. Roy est parti, son temps reste
        snap = {"PlayerCarIdx": 1, "SessionNum": 0, "PlayerCarPosition": 1, "CarIdxClassPosition": [3, 1, 2, 0, 0],
                "CarIdxClass": [5, 5, 5, 0, 7], "CarIdxLap": [3] * 5, "CarIdxBestLapTime": [89.0, 90.0, 91.0, -1.0, 80.0]}
        self.assertEqual(self.gaps.positions(snap, s)[0], [2, 3, 4, 1, 1])
        self.assertEqual(commands.answer("position", snap, None, "fr", s), ("position_is", {"p": 3}))
        self.assertEqual(drivers.answer([3], snap, s)[0], ("driver_pos_class", {"name": "Roy", "num": "3", "p": 1}))
        self.assertEqual(self.gaps.Gaps().answer("driver_ahead", snap, s, "fr")[0][1]["name"], "Martin")
        self.assertEqual(self.gaps.Gaps().answer("gap_behind", snap, s, "fr"), [("gap_best_behind", {"name": "Tremblay", "gap": "1"})])
        snap["CarIdxBestLapTime"][1] = -1.0
        self.assertEqual(commands.answer("position", snap, None, "fr", s)[0], "no_position")
        snap["SessionNum"] = 1                                       # en course : le classement d'iRacing
        self.assertEqual(self.gaps.positions(snap, s)[0], [3, 1, 2, 0, 0])
        self.assertEqual(commands.answer("position", snap, None, "fr", s), ("position_is", {"p": 1}))

    def test_pit_stop_resets_trend(self):
        g = self.gaps.Gaps()
        g.update(race_snap(1, 2.0, 1.4), self.session)
        g.update(race_snap(2, 2.0, 1.2, pit=(False, False, True)), self.session)   # Bob aux stands
        self.assertIsNone(g.closing(2))
        g.update(race_snap(3, 2.0, 1.0, pit=(False, True, False)), self.session)   # moi aux stands
        self.assertEqual(g.hist, {})

    def test_driver_profile(self):
        self.assertEqual(self.session["profiles"][0], {"irating": 2345, "lic": "B", "sr": 3.41})
        g, snap = self.gaps.Gaps(), race_snap(3, 2.0, 4.0)
        self.assertEqual(g.answer("driver_ahead", snap, self.session, "fr"),
                         [("driver_ahead", {"name": "Martin", "ir": 2345, "lic": "B", "sr": "3,4"})])
        self.assertEqual(g.answer("driver_behind", snap, self.session, "fr"),
                         [("driver_behind_unknown", {"name": "Tremblay"})])

    def test_commands_match(self):
        from ingenieur.commands import match
        self.assertEqual(match("écart derrière", "fr"), ("gap_behind", None))
        self.assertEqual(match("gap ahead", "en"), ("gap_ahead", None))
        self.assertEqual(match("les écarts", "fr"), ("gaps", None))
        self.assertEqual(match("qui est devant", "fr"), ("driver_ahead", None))
        self.assertEqual(match("driver behind", "en"), ("driver_behind", None))


class FakeFuel:
    def __init__(self, avg=2.5):
        self.avg = avg

    def per_lap(self):
        return self.avg


class StrategyTest(unittest.TestCase):
    """Course de 40 min, tours de 100 s, 2,5 L au tour, réservoir de 50 L."""
    def setUp(self):
        from ingenieur.pitlane import PitLanes
        from ingenieur.strategy import Strategy
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s, self.fuel = Strategy(PitLanes(os.path.join(self.tmp.name, "pitlanes.json"))), FakeFuel()
        self.session = {"session_types": {0: "Race", 1: "Practice"}, "tank": 50.0, "est_lap": 100.0, "series": "596/0",
                        "compounds": {0: "Hard", 1: "Wet"}}

    def snap(self, lap=5, fuel=30.0, togo=20, **kw):
        return {"SessionNum": 0, "SessionTime": lap * 100.0, "Lap": lap, "LapDistPct": 0.0, "FuelLevel": fuel,
                "SessionLapsRemainEx": togo, "TrackTempCrew": 25.0, "AirTemp": 20.0, "TrackWetness": 1,
                "Precipitation": 0.0, "PlayerTireCompound": 0, **kw}

    def advice(self, **kw):
        return self.s.advice(self.snap(**kw), self.session, self.fuel)

    def ask(self, key, value=None, lang="fr", **kw):
        return self.s.answer(key, value, self.snap(**kw), self.session, self.fuel, lang)

    def test_fuel_window(self):
        # tours 5 à 24; 30 L = 12 tours, 11 avec la réserve → au plus tard le tour 15; plein = 19 tours → dès le tour 5
        p = self.s.plan(self.snap(), self.session, self.fuel)
        self.assertEqual((p["end"], p["first"], p["last"], p["stops"], p["target"]), (24, 5, 15, 1, 14))
        self.assertEqual(self.advice(fuel=60.0)[0], [("strat_no_stop", {})])
        self.assertEqual(self.advice(fuel=2.6)[0][0], ("strat_now", {}))
        self.assertEqual(self.s.plan(self.snap(togo=45), self.session, self.fuel)["stops"], 2)
        self.fuel.avg = None
        self.assertEqual(self.advice()[0], [("pit_no_avg", {})])

    def test_window_does_not_depend_on_place_on_track(self):
        for pct in (0.0, 0.3, 0.6, 0.9):
            p = self.s.plan(self.snap(fuel=30.0 - 2.5 * pct, LapDistPct=pct), self.session, self.fuel)
            self.assertEqual((p["last"], p["end"]), (15, 24), pct)

    def test_timed_race(self):
        """Zandvoort, 2026-10-04 : 87 s à la ligne au tour 25, arrivée au tour 26."""
        t = {"SessionLapsRemainEx": 32767}
        self.assertEqual(self.s.to_go({**t, "SessionTimeRemain": 87.0}, 94.0), 2)
        self.assertEqual(self.s.to_go({**t, "SessionTimeRemain": 1718.0}, 94.0), 20)       # tour 8 : 26 - 8 + 1 = 19, +1 de marge
        self.assertEqual(self.s.to_go({**t, "SessionTimeRemain": 40.0, "LapDistPct": 0.5}, 94.0), 2)
        self.assertEqual(self.s.to_go({**t, "SessionTimeRemain": 0.0, "SessionFlags": 2}, 94.0), 1)

    def test_rain_synchronised_with_the_stop(self):
        self.assertEqual(self.ask("rain_in", 15), [("rain_noted", {"m": 15}), ("strat_rain_sync", {"r": 14, "t": 15})])
        self.assertEqual(self.ask("rain_in", 5)[1], ("strat_rain_sync", {"r": 8, "t": 9}))
        self.assertEqual(self.ask("rain_in", 20)[1], ("strat_rain_late", {"r": 17, "b": 15}))
        self.assertEqual(self.ask("rain_in", 60)[1], ("strat_rain_after", {}))
        self.assertEqual(self.ask("rain_in", 10, fuel=60.0)[1], ("strat_rain_no_fuel", {"r": 11}))
        self.assertEqual(self.ask("rain_in", 2, togo=28)[1], ("strat_rain_early", {"r": 6}))
        self.assertEqual(self.ask("rain_cancel"), [("rain_cancelled", {})])
        self.assertEqual(self.ask("strategy")[0][0], "strat_stop")

    def test_wet_and_drying_track(self):
        self.assertEqual(self.advice(TrackWetness=5), ([("strat_wet_box", {})], 5))
        self.assertEqual(self.advice(TrackWetness=5, togo=2), ([("rain_stay_out", {})], None))
        self.assertEqual(self.advice(Precipitation=0.1)[0], [("strat_rain_hold", {"b": 15})])
        wets = {"PlayerTireCompound": 1}
        self.assertEqual(self.advice(TrackWetness=2, **wets)[0], [("strat_dry_box", {})])
        self.assertEqual(self.ask("tire_advice", TrackWetness=5, **wets), [("tires_stay_wet", {})])
        self.session["compounds"] = {0: "Hard"}                    # voiture sans pneus pluie
        self.assertEqual(self.advice(TrackWetness=5)[0][0][0], "strat_stop")

    def test_tires(self):
        kind = lambda **kw: self.ask("tire_advice", **kw)[0][0]
        self.assertEqual(kind(), "tires_unknown")
        self.assertEqual(kind(togo=13), "tires_short")
        self.s.degradation, self.s.tire_lap = 0.02, 0
        self.assertEqual(kind(), "tires_keep")
        self.assertEqual(kind(TrackTempCrew=10.0), "tires_cold")
        self.s.degradation = 0.2                                    # 0,2 s × 14 tours × 10 tours = 28 s > 20 s
        self.assertEqual(kind(), "tires_change")
        self.assertEqual(kind(TrackTempCrew=45.0), "tires_hot")
        self.assertEqual(self.s.plan(self.snap(), self.session, self.fuel)["target"], 12)    # relais égaux
        self.s.wear, self.s.wear_lap, self.s.wear_rate = 0.8, 4, 0.02
        self.assertEqual(kind(), "tires_worn")

    def run_race(self, laps, **changes):
        """Une image toutes les 2 s; changes(lap) → variables."""
        said, t = [], 0.0
        for lap in range(1, laps + 1):
            for k in range(50):
                kw = changes.get("at", lambda lap: {})(lap)
                fr = self.snap(lap, 50.0 - 2.5 * (lap - 1 + k / 50), 25 - lap, LapDistPct=k / 50, **kw)
                fr["SessionTime"] = t
                t += 2.0 * (1 + changes.get("deg", 0) * lap / 100)
                said += [(lap, *e) for e in self.s.update(fr, self.session, self.fuel)]
        return said

    def test_race_announcements(self):
        said = self.run_race(20)
        self.assertEqual([(l, k) for l, k, _ in said], [(16, "strat_soon"), (16, "strat_fuel"), (18, "strat_box"), (18, "strat_fuel"), (18, "tires_keep")])

    def test_degradation_measured(self):
        self.run_race(14, deg=0.15)              # +0,15 s au tour malgré une voiture plus légère de 0,07 s
        self.assertAlmostEqual(self.s.degradation, 0.22, places=2)

    def test_weather_announced_once(self):
        said = self.run_race(12, at=lambda lap: {"Precipitation": 0.2 if lap >= 6 else 0.0,
                                                 "TrackWetness": 5 if lap >= 9 else 1, "TrackTempCrew": 32 if lap < 4 else 24})
        self.assertEqual([(l, k) for l, k, _ in said], [(4, "track_colder"), (6, "strat_rain_hold"), (9, "strat_wet_box")])

    def test_silent_before_the_start_and_after_the_finish(self):
        for state in (3, 5, 6):
            self.assertEqual(self.run_race(20, at=lambda lap: {"SessionState": state, "TrackWetness": 5}), [])
        self.assertEqual(self.advice(fuel=2.6, SessionState=5)[0], [("strat_no_stop", {})])

    # --- essence à mettre, sortie des stands ---
    def test_liters_for_the_stop(self):
        # tour 5, arrêt à la fin du tour 14 : 30 - 10 × 2,5 = 5 L à bord; 10 tours et demi à faire = 26,25 L → 22 L
        self.assertEqual(self.ask("strategy")[-1], ("strat_fuel", {"l": 22}))
        details = lambda **kw: self.s.stop_details(self.snap(**kw), self.session, self.fuel, 14, "fr", check=True)[0]
        self.assertEqual(details(PitSvFlags=0x10, PitSvFuel=10.0), [("strat_fuel_short", {"l": 22})])
        self.assertEqual(details(PitSvFlags=0x0F, PitSvFuel=30.0), [("strat_fuel_short", {"l": 22})])    # pneus seulement
        self.assertEqual(details(PitSvFlags=0x10, PitSvFuel=22.0), [("strat_fuel", {"l": 22})])

    def test_service_time_matches_real_stops(self):
        """Ferrari 296 GT3 : essence puis pneus (télémétries réelles)."""
        service = lambda flags, liters: self.s.lanes.service({"PitSvFlags": flags, "PitSvFuel": liters}, self.session, 0, False, 99)
        self.assertAlmostEqual(service(0x3F, 43.0), 37.8, delta=1.5)      # Mugello
        self.assertAlmostEqual(service(0x3F, 7.9), 24.6, delta=1.5)       # Spielberg
        self.assertAlmostEqual(service(0x30, 20.0), 9.0, delta=1.5)       # Zandvoort
        self.assertAlmostEqual(service(0x0F, 0.0), 20.0, delta=1.5)       # Nürburgring

    def test_fuel_and_tires_together(self):
        """IMSA et DTM : ensemble; l'arrêt dure le plus long des deux, et les pneus peuvent être gratuits."""
        lanes, stop = self.s.lanes, {"PitSvFlags": 0x3F, "PitSvFuel": 40.0}
        self.assertEqual(lanes.service(stop, self.session, 0, False, 99), 17.25 + 20)
        self.assertEqual(self.ask("tire_advice"), [("tires_unknown", {})])
        self.assertEqual(self.ask("service_together"), [("service_together", {})])
        self.assertEqual(lanes.service(stop, self.session, 0, False, 99), 20)
        self.assertEqual(lanes.tire_cost(self.session, 10.0), 20 - 5.25)
        self.assertEqual(self.ask("tire_advice"), [("tires_unknown", {})])              # 22 L : pneus à 10 s, pas gratuits
        self.assertEqual(self.ask("tire_advice", togo=29), [("tires_free", {})])        # 45 L : pneus à 0,75 s
        other = {**self.session, "series": "444/0"}
        self.assertIsNone(lanes.together(other))                                         # retenu par série
        self.ask("service_split")
        self.assertIs(lanes.together(self.session), False)

    def test_own_stop_tells_how_the_series_works(self):
        def stop(seconds, liters, flags=0x3F, **kw):
            self.s.lanes.lanes.pop("séries", None)
            for t, active, fuel in ((0, False, 5), (1, True, 5), (1 + seconds, False, 5 + liters)):
                self.s.lanes.watch_stop({"SessionTime": t, "PitstopActive": active, "FuelLevel": fuel, "PitSvFlags": flags, **kw},
                                        self.session)
            return self.s.lanes.together(self.session)
        self.assertIs(stop(37.8, 43.0), False)          # Mugello, mesuré
        self.assertIs(stop(24.6, 7.9), None)            # trop peu d'essence pour trancher
        self.assertIs(stop(20.3, 40.0), True)
        self.assertIsNone(stop(17.3, 40.0, flags=0x10)) # essence seulement
        self.assertIsNone(stop(20.3, 40.0, PitRepairLeft=8.0))

    def test_total_loss_matches_zandvoort(self):
        from ingenieur.pitlane import fuel_time, parse_session
        s = parse_session("WeekendInfo:\n TrackName: \"zandvoort 2023 gp\"\n TrackLength: 4.2068 km\n TrackPitSpeedLimit: 60.00 kph\n")
        drive, known = self.s.lanes.drive_loss(s, 94.3)
        self.assertTrue(known)
        self.assertAlmostEqual(drive + fuel_time(20.0), 30.4, delta=2.5)
        self.assertEqual(self.s.lanes.drive_loss({"track": "inconnu"}, 94.3), (22.0, False))

    def test_pit_lane_learned_from_other_cars(self):
        from ingenieur.pitlane import PitLanes
        s = {"track": "neuf", "track_len": 5000.0, "pit_limit": 20.0}
        frames = [(0.989, False), (0.99, True), (0.03, True), (0.031, False), (0.5, False), (0.02, True)]   # puis remorquage
        for pct, road in frames:
            self.s.lanes.observe({"CarIdxOnPitRoad": [False, road], "CarIdxLapDistPct": [0.4, pct]}, s)
        again = PitLanes(self.s.lanes.file)                               # gardé pour la prochaine fois
        self.assertEqual(again.lanes["neuf"], {"entry": [0.99], "exit": [0.031]})
        drive, known = again.drive_loss(s, 100.0)
        self.assertTrue(known)
        self.assertAlmostEqual(drive, 0.041 * 5000 / 20 + 10.7 - 4.1, places=2)

    def field(self, *gaps, **kw):
        """Moi (0) à 50 s de la ligne; les autres à gaps secondes devant (+) ou derrière (-), sur le même tour."""
        n = len(gaps) + 1
        return self.snap(**{"PlayerCarIdx": 0, "CarIdxLap": [5] * n, "CarIdxEstTime": [50.0] + [50.0 + g for g in gaps],
                            "CarIdxClass": [1] * n, "CarIdxOnPitRoad": [False] * n, "LapLastLapTime": 100.0, **kw})

    def test_rejoin_position_and_traffic(self):
        r = lambda *gaps, loss=30.0, **kw: self.s.lanes.rejoin(self.field(*gaps, **kw), self.session, loss)
        self.assertEqual(r(5, -10, -28.5, -31.0, -45), (5 - 1, (3, 1.5), (4, 1.0)))   # 5, -10 et -28,5 passent devant
        self.assertEqual(r(-10, -45)[0], 2)
        # une voiture à un tour (80 s derrière) ne compte pas dans la position, mais elle est dans le trafic
        pos, ahead, behind = r(-10, 20, CarIdxLap=[5, 5, 4])
        self.assertEqual((pos, behind), (2, (2, 50.0)))
        self.assertEqual(r(-29, CarIdxOnPitRoad=[False, True]), (2, None, None))      # aux stands : pas en piste

    def test_pit_exit_command(self):
        self.session["drivers"] = {1: "Alice Martin", 2: "Bob Tremblay"}
        flags = {"PitSvFlags": 0x10, "PitSvFuel": 10.0}                 # 5,25 s de service + 22 s
        ask = lambda *gaps, **kw: self.s.answer("pit_exit", None, self.field(*gaps, **{**flags, **kw}), self.session, self.fuel, "fr")
        self.assertEqual(ask(-10, -45), [("exit_pos_rough", {"s": 27, "p": 2}), ("exit_clear", {}), ("service_unknown", {})])
        self.assertEqual(ask(-26, -45)[1:], [("gap_ahead", {"name": "Martin", "gap": "1,2"}), ("exit_clear_behind", {})])
        self.assertEqual(ask(-10, -28)[1:], [("exit_clear_ahead", {}), ("gap_behind", {"name": "Tremblay", "gap": "0,8"})])
        self.assertEqual(ask(-10, OnPitRoad=True), [("exit_in_pit", {})])
        self.assertEqual(self.s.answer("pit_exit", None, self.snap(), self.session, self.fuel, "fr"), [("no_data", {})])
        for lang in ("fr", "en"):
            for k in ("exit_pos", "exit_pos_rough"):
                text(k, lang, s=27, p=2)
            for k in ("strat_fuel", "strat_fuel_short"):
                text(k, lang, l=22)

    def test_new_session_forgets_everything(self):
        self.ask("rain_in", 20)
        self.s.update(self.snap(SessionNum=1), self.session, self.fuel)
        self.assertIsNone(self.s.rain_at)
        self.assertEqual(self.ask("strategy", SessionNum=1), [("strat_not_race", {})])

    def test_weather_answer_and_phrases(self):
        self.assertEqual(self.ask("weather"), [("weather_now", {"track": "sèche", "c": 25, "a": 20, "rain": "pas de pluie"})])
        self.assertEqual(self.s.answer("weather", None, None, self.session, self.fuel, "fr"), [("no_data", {})])
        for lang in ("fr", "en"):
            for wet in range(8):
                for m in (2, 5, 15, 20, 60):
                    for key, params in self.ask("rain_in", m, lang) + self.ask("weather", None, lang, TrackWetness=wet):
                        text(key, lang, **params)

    def test_commands_match(self):
        from ingenieur.commands import match
        self.assertEqual(match("pluie dans vingt minutes", "fr"), ("rain_in", 20))
        self.assertEqual(match("rain in five minutes", "en"), ("rain_in", 5))
        self.assertEqual(match("quand je m'arrête", "fr"), ("strategy", None))
        self.assertEqual(match("ajoute quatre vingt-cinq litres", "fr"), ("fuel_add", 85))


def drive_lap(lap, t0, brake=900.0, peak=0.7, slow=25.0, gas=1100.0, length=2000.0, **kw):
    """Un tour simulé (60 Hz) d'un circuit de 2 km à un virage (à 1000 m)."""
    x, t, v, out = 0.0, t0, 60.0, []
    while x < length:
        if brake <= x < 1000:
            target, b, g = slow, peak, 0.0
        elif 1000 <= x < gas:
            target, b, g = slow, 0.0, 0.0
        else:
            target, b, g = 60.0, 0.0, 1.0
        v += max(-60 * peak / 60, min(12 / 60, target - v))
        out.append({"SessionNum": 0, "SessionTime": t, "Lap": lap, "LapDistPct": x / length, "Speed": v, "Brake": b,
                    "Throttle": g, "IsOnTrack": True, "OnPitRoad": False, "PlayerCarMyIncidentCount": 0, **kw})
        x, t = x + v / 60, t + 1 / 60
    return out, t


class CoachTest(unittest.TestCase):
    session = {"car": "ferrari296gt3", "track": "essai", "track_len": 2000.0}

    def setUp(self):
        from ingenieur import coach
        self.m = coach
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.c = self.new()

    def new(self):
        return self.m.Coach(self.m.Records(self.tmp.name))

    def run_laps(self, *laps, coach=None):
        """laps : réglages de chaque tour. Le dernier est complété par la première image du suivant."""
        c, said, t = coach or self.c, [], 0.0
        end = {k: v for k, v in laps[-1].items() if k == "TrackWetness"}
        for n, kw in enumerate((*laps, end), 1):
            frames, t = drive_lap(n, t, **kw)
            for fr in frames[:1] if n > len(laps) else frames:
                said += [(n - 1, *e) for e in c.update(fr, self.session)]
        return said

    def test_parse_my_car(self):
        info = ("DriverInfo:\n DriverCarIdx: 1\n Drivers:\n - CarIdx: 0\n   CarPath: mx5\n"
                " - CarIdx: 1\n   CarPath: ferrari296gt3\n")
        self.assertEqual(self.m.parse_session(info), {"car": "ferrari296gt3", "num_turns": None})
        self.assertEqual(self.m.parse_session(" TrackNumTurns: 14\n" + YAML), {"car": None, "num_turns": 14})

    def test_one_corner_found_and_measured(self):
        self.run_laps({})
        lap = self.c.record
        self.assertEqual(len(self.m.corners(lap)), 1)
        got = self.m.measure(lap, self.m.corners(lap)[0])
        self.assertAlmostEqual(got["brake"], 900, delta=10)
        self.assertAlmostEqual(got["gas"], 1100, delta=10)
        self.assertAlmostEqual(got["speed"], 25.0, delta=0.5)

    def advice(self, **now):
        c = self.new()
        c.records.folder = os.path.join(self.tmp.name, str(len(os.listdir(self.tmp.name))))
        self.run_laps({}, *[now] * 3, coach=c)
        return c.answer("coach", "fr", self.session)

    def test_each_kind_of_advice(self):
        self.assertEqual(self.advice(), [("coach_good", {})])
        got = self.advice(gas=1115.0)
        self.assertEqual([k for k, _ in got], ["coach_tip"])
        self.assertRegex(text("coach_tip", "fr", **got[0][1]), r"^Freinage 1 : remets les gaz 15 mètres plus tôt\. .+ à gagner$")
        self.assertEqual(self.advice(brake=880.0)[0][1]["tip"], "freine 15 mètres plus tard")   # 20 m : par étapes de 15 au plus
        self.assertEqual(self.advice(slow=22.0)[0][1]["tip"], "garde 5 kilomètres à l'heure de plus au milieu")

    def test_brake_softer_but_longer(self):
        """Zandvoort, premier freinage : 92 % pendant 3,8 s au tour 3, 74 % pendant 4,2 s au meilleur tour."""
        best = {"brake": 200.0, "peak": 0.74, "speed": 24.2, "gas": 415.0, "coast": 0.1, "time": 9.0}
        now = {**best, "peak": 0.92, "speed": 23.0, "gas": 430.0, "time": 9.3}
        self.assertEqual(self.m.diagnose(now, best), ("coach_brake_softer", {}))
        late = {**best, "brake": 215.0, "gas": 430.0}
        self.assertEqual(self.m.diagnose(late, best), ("coach_brake_earlier", {"m": 15}))
        self.assertEqual(self.m.diagnose({**best, "coast": 0.6}, best), ("coach_no_coasting", {}))
        self.assertEqual(self.m.diagnose(best, best), ("coach_line", {}))

    def test_pace_getting_worse_then_better(self):
        said = self.run_laps(*[{}] * 4, *[{"gas": 1120.0}] * 4, *[{}] * 5)
        self.assertEqual([(n, k) for n, k, _ in said if k.startswith("pace")], [(6, "pace_worse"), (10, "pace_better")])
        self.assertEqual([k for n, k, _ in said if n == 6], ["pace_worse", "coach_tip", "check_no_tip"])

    def test_advice_switched_off_and_on_by_voice(self):
        from unittest import mock
        from ingenieur import settings
        from ingenieur.__main__ import Race

        class FakeVoice:
            lang, log = "fr", staticmethod(lambda msg: None)

            def __init__(self):
                self.said = []

            def say(self, key, **params):
                self.said.append(key)

        file = os.path.join(self.tmp.name, "settings.json")
        events = [("pace_worse", {"d": "3 dixièmes"}), ("coach_tip", {"where": "Virage 1", "tip": "x", "d": "3 dixièmes"})]
        with mock.patch.object(settings, "path", lambda: file):
            race = Race(FakeVoice())
            race.coach.update = lambda *a: events
            snap = {"Lap": 1, "FuelLevel": 10.0}
            race.step(snap)
            self.assertEqual(race.voice.said, ["pace_worse", "coach_tip"])
            race.heard("coupe les conseils", "fr")
            race.step(snap)
            self.assertEqual(race.voice.said[2:], ["advice_off", "pace_worse"])       # le rythme reste annoncé
            self.assertIs(settings.load()["coach"], False)
            race.heard("où je perds du temps", "fr")
            self.assertEqual(race.voice.said[-1], "coach_wait")                       # sur demande : toujours là
            race.heard("active les conseils", "fr")
            race.step(snap)
            self.assertEqual(race.voice.said[-3:], ["advice_on", "pace_worse", "coach_tip"])
            self.assertIs(settings.load()["coach"], True)

    def test_best_lap_announced(self):
        said = self.run_laps(*[{"gas": 1120.0}] * 4, {})
        self.assertEqual([(n, k) for n, k, _ in said], [(5, "pace_best")])

    def test_bad_laps_ignored(self):
        self.run_laps({}, {"OnPitRoad": True}, {"SessionState": 3}, {"slow": 8.0}, {})
        self.assertEqual([n for n, _ in self.c.times], [1, 5])
        frames, t = drive_lap(1, 0.0)
        c = self.new()
        frames[300]["PlayerCarMyIncidentCount"] = 1
        for fr in frames[300:]:
            fr["PlayerCarMyIncidentCount"] = 1
        for fr in frames + drive_lap(2, t, PlayerCarMyIncidentCount=1)[0][:1]:
            c.update(fr, self.session)
        self.assertEqual(c.times, [])

    def test_record_kept_between_sessions_dry_and_wet_apart(self):
        self.run_laps({})
        c = self.new()
        self.run_laps(*[{"gas": 1120.0}] * 3, coach=c)
        self.assertEqual(c.answer("coach", "fr", self.session)[0][1]["tip"], "remets les gaz 15 mètres plus tôt")     # contre mon record, pas contre moi
        wet = self.new()
        self.run_laps(*[{"gas": 1120.0, "TrackWetness": 6}] * 3, coach=wet)
        self.assertEqual(wet.answer("coach", "fr", self.session), [("coach_good", {})])
        mixed = self.new()
        self.run_laps({}, {"TrackWetness": 6}, coach=mixed)                                  # la pluie arrive : on repart à zéro
        self.assertEqual([n for n, _ in mixed.times], [2])
        self.assertEqual(self.new().answer("coach", "fr", self.session), [("coach_wait", {})])
        self.assertEqual(self.new().answer("pace", "fr", self.session), [("no_lap_time", {})])

    def test_spoken_in_both_languages(self):
        t = self.m.tenths
        self.assertEqual([t(x, "fr") for x in (0.1, 0.3, 1.1, 2.0)], ["1 dixième", "3 dixièmes", "1,1 seconde", "2 secondes"])
        self.assertEqual(t(1.1, "en"), "1.1 seconds")
        self.run_laps({}, *[{"gas": 1120.0}] * 6)
        for lang in ("fr", "en"):
            for key in ("pace", "coach"):
                for k, p in self.c.answer(key, lang, self.session):
                    text(k, lang, **p)
            for k in PHRASES:
                if k.startswith(("coach_", "check_", "place_")):
                    text(k, lang, n=1, d="x", m=10, k=5, where="Virage 1", tip="x")


    # --- numéro de virage, puis commentaire après le passage ---
    def test_turn_number_said_first(self):
        session = {**self.session, "track": "essai", "num_turns": 3}
        c = self.new()
        self.run_laps({}, *[{"gas": 1120.0}] * 3, coach=c)
        c.record["k"] = [0.01 if 60 <= i < 70 or 205 <= i < 215 or 300 <= i < 310 else 0.0 for i in range(400)]
        for lang, start in (("fr", "Virage 2 : "), ("en", "Turn 2: ")):
            (key, params), = c.answer("coach", lang, session)
            self.assertTrue(text(key, lang, **params).startswith(start))

    def follow(self, *after, asked=3):
        """3 tours qui remettent les gaz 20 m trop tard, conseil demandé, puis les tours after; ce qui est dit ensuite."""
        c, said, t = self.new(), [], 0.0
        c.records.folder = os.path.join(self.tmp.name, "f%d" % len(os.listdir(self.tmp.name)))
        for n, kw in enumerate(({}, *[{"gas": 1120.0}] * 3, *after, {}), 1):
            frames, t = drive_lap(n, t, **kw)
            for i, fr in enumerate(frames):
                got = c.update(fr, self.session)
                if n > 4:
                    said += [(n, k, p) for k, p in got if k.startswith("check_")]
                if n == 5 and i == 0:
                    self.assertEqual(c.answer("coach", "fr", self.session)[0][0], "coach_tip")
            if n == 4 + len(after):
                break
        return said

    def test_advice_followed(self):
        said = self.follow({}, {})
        self.assertEqual([(n, k) for n, k, _ in said], [(5, "check_good")])      # une fois réussi, on n'en parle plus
        self.assertEqual(said[0][2]["where"], "Freinage 1")

    def test_advice_not_followed_says_what_to_fix_three_times_at_most(self):
        said = self.follow(*[{"gas": 1120.0}] * 5)
        self.assertEqual([(n, k) for n, k, _ in said], [(5, "check_no_tip"), (6, "check_no_tip"), (7, "check_no_tip")])
        self.assertEqual(said[0][2]["tip"], "remets les gaz 15 mètres plus tôt")

    def test_advice_partly_followed(self):
        said = self.follow({"gas": 1111.0})
        self.assertEqual((said[0][1], said[0][2]["tip"]), ("check_partly_tip", "remets les gaz 10 mètres plus tôt"))

    def test_no_comment_in_the_pits_or_after_an_incident(self):
        self.assertEqual(self.follow({"OnPitRoad": True}), [])
        c, t = self.new(), 0.0
        for n in range(1, 6):
            frames, t = drive_lap(n, t, **({} if n == 1 else {"gas": 1120.0}))
            for i, fr in enumerate(frames):
                if n == 5 and fr["LapDistPct"] > 0.5:
                    fr["PlayerCarMyIncidentCount"] = 1
                for k, _ in c.update(fr, self.session):
                    if n == 5:
                        self.assertEqual(k, "check_spoiled")
                if n == 5 and i == 0:
                    c.answer("coach", "fr", self.session)
        self.assertEqual(c.follow[0]["tries"], 1)

    def test_too_late_to_hear_the_advice(self):
        c, t, said = self.new(), 0.0, []
        for n in range(1, 6):
            frames, t = drive_lap(n, t, **({} if n == 1 else {"gas": 1120.0}))
            asked = False
            for fr in frames:
                said += c.update(fr, self.session) if n == 5 else c.update(fr, self.session) and []
                if n == 5 and not asked and fr["LapDistPct"] > 0.36:      # deux secondes avant le virage
                    asked = c.answer("coach", "fr", self.session)
        self.assertEqual(said, [])

    def test_too_much_then_never_the_opposite(self):
        base = {"peak": 0.9, "speed": 25.0, "gas": 500.0, "coast": 0.0}
        before, best = {**base, "brake": 200.0, "time": 9.3}, {**base, "brake": 215.0, "time": 9.0}
        now = {**base, "brake": 230.0, "time": 9.4}
        self.assertEqual(self.m.judge("coach_brake_later", before, now, best), ("over", "coach_brake_earlier", {"m": 15}))
        again = self.m.judge("coach_brake_earlier", {**now, "time": 9.3}, now, best)
        self.assertEqual(again, ("no", "coach_brake_earlier", {"m": 15}))
        self.assertEqual(self.m.judge("coach_brake_later", before, {**now, "time": 8.9}, best)[0], "good")
        self.assertEqual(self.m.judge("coach_brake_later", before, {**now, "time": 11.0}, best)[0], "spoiled")


class CloseCommandsTest(unittest.TestCase):
    """Phrases presque exactes : acceptées pour une question, jamais pour un réglage."""

    def test_close_question_is_understood(self):
        from ingenieur.commands import understand
        self.assertEqual(understand("reste combien d'essence", "", "fr"), ("fuel", None))
        self.assertEqual(understand("combien de tours reste", "", "fr"), ("remaining", None))
        self.assertEqual(understand("how much fuel do i", "", "en"), ("fuel", None))

    def test_ambiguous_or_noise_is_refused(self):
        from ingenieur.commands import understand
        for said in ("", "[unk]", "écart", "tour", "qui est", "combien", "info", "est devant", "[unk] tour [unk]"):
            self.assertEqual(understand(said, "", "fr"), (None, None), said)

    def test_settings_need_the_exact_phrase(self):
        from ingenieur.commands import understand
        for said in ("change pneus", "change les quatre", "pression plus", "ajoute litres", "plein essence", "pas pneus",
                     "pluie dans minutes", "coupe conseils", "annule arrêt"):
            self.assertEqual(understand(said, "", "fr"), (None, None), said)
        self.assertEqual(understand("change les pneus", "", "fr"), ("tires_all", None))

    def test_a_missing_word_never_changes_a_setting(self):
        """Un mot perdu dans n'importe quelle phrase : jamais un réglage ni une autre question devinés."""
        from ingenieur.commands import STRICT, close, phrasebook
        for lang in ("fr", "en"):
            for phrase, hit in phrasebook(lang).items():
                words = phrase.split()
                for i in range(len(words)):
                    got = close(" ".join(words[:i] + words[i + 1:]), lang)
                    self.assertNotIn(got[0], STRICT, phrase)
                    if hit[0] not in STRICT:
                        self.assertIn(got, (hit, (None, None)), f"{phrase} sans {words[i]}")


class FakeRecognizer:
    """Chaque bloc est un mot."""

    def __init__(self, model, rate, words):
        self.words = []

    def AcceptWaveform(self, data):
        self.words.append(data.decode())

    def FinalResult(self):
        import json
        return json.dumps({"text": " ".join(self.words)})


class ListenTest(unittest.TestCase):
    def listener(self, held, before=(), during=(), after=(), understood=True, keep=False):
        """Un appui : blocs arrivés avant, pendant et après; held : durée de l'appui (s)."""
        import queue
        from types import SimpleNamespace
        from unittest import mock
        from ingenieur import listen
        ear = listen.Listener.__new__(listen.Listener)
        ear.vosk, ear.model, ear.vk = SimpleNamespace(KaldiRecognizer=FakeRecognizer), None, 69
        ear.grammars, ear.audio, ear.keep_missed, ear.log, said = ["a", "b"], queue.Queue(), keep, print, []
        ear.on_text = lambda *texts: said.append(texts) or understood
        for data in before:
            ear.audio.put(data)
        ear._trim()
        for data in during:
            ear.audio.put(data)
        clock = [0.0]

        def key_down(vk):
            clock[0] += 0.05
            return clock[0] < held
        with mock.patch.multiple(listen, key_down=key_down, winsound=mock.Mock(),
                                 time=mock.Mock(time=lambda: clock[0], sleep=lambda s: [ear.audio.put(d) for d in after])), \
                mock.patch.object(listen, "save_missed") as save:
            ear._utterance()
        return said, save

    def test_keeps_the_start_and_the_end(self):
        from ingenieur.listen import BEFORE
        old = [b"vieux"] * 5
        said, _ = self.listener(0.5, before=old + [b"x"] * (BEFORE - 1) + [b"combien"], during=[b"d'essence"], after=[b"fin"])
        self.assertEqual(said, [(" ".join(["x"] * (BEFORE - 1) + ["combien d'essence fin"]),) * 2])

    def test_brushed_key_is_ignored(self):
        self.assertEqual(self.listener(0.1, during=[b"essence"])[0], [])

    def test_missed_phrases_kept_only_if_asked(self):
        self.assertFalse(self.listener(0.5, during=[b"bla"], understood=False)[1].called)
        self.assertFalse(self.listener(0.5, during=[b"bla"], keep=True)[1].called)
        self.assertTrue(self.listener(0.5, during=[b"bla"], understood=False, keep=True)[1].called)

    def test_missed_file_and_limit(self):
        import wave
        from unittest import mock
        from ingenieur import listen
        with tempfile.TemporaryDirectory() as d, mock.patch.object(listen, "MAX_MISSED", 2):
            for i in range(4):
                path = listen.save_missed([b"\1\0" * 800, b"\2\0" * 800], [f"où est [unk] {i}"], d)
            self.assertEqual(len(os.listdir(d)), 2)
            self.assertTrue(path.endswith("où est xx 3.wav"))
            with wave.open(path) as w:
                self.assertEqual((w.getframerate(), w.getnframes()), (16000, 1600))

    def test_microphones_of_one_audio_system(self):
        from ingenieur.listen import microphones

        class Sd:
            devices = [{"name": "Casque", "max_input_channels": 1, "hostapi": 0},
                       {"name": "Haut-parleurs", "max_input_channels": 0, "hostapi": 0},
                       {"name": "Webcam", "max_input_channels": 2, "hostapi": 0},
                       {"name": "Casque", "max_input_channels": 1, "hostapi": 2}]

            def query_devices(self, kind=None):
                return self.devices[0] if kind else self.devices
        self.assertEqual(microphones(Sd()), {"Casque": 0, "Webcam": 2})

    def test_level(self):
        from ingenieur.listen import level
        self.assertEqual((level(b""), level(b"\0\0" * 10), level(b"\x64\0" * 10)), (0, 0, 100))


class CommandListTest(unittest.TestCase):
    def test_every_command_is_listed_once(self):
        from ingenieur.commands import COMMANDS, GROUPS, cheat_sheet
        listed = [k for _, keys in GROUPS for k in keys]
        self.assertEqual(sorted(listed), sorted(COMMANDS))
        for lang in ("fr", "en"):
            said = [p for _, rows in cheat_sheet(lang) for _, ps in rows for p in ps]
            self.assertFalse([p for p in said if "{" in p])
        self.assertIn("rain in [2 to 60] minutes", said)
        self.assertIn("where is [name]", said)


class FieldStrengthTest(unittest.TestCase):
    def setUp(self):
        from ingenieur import sof
        self.m = sof
        self.session = {"cars": {i: {} for i in range(4)}, "classes": {0: 1, 1: 1, 2: 2, 3: 2, 4: 9}, "me": 0,
                        "profiles": {0: {"irating": 1500}, 1: {"irating": 2500}, 2: {"irating": 5000}, 3: {"irating": 0}},
                        "session_types": {0: "Practice", 2: "Race"}}

    def test_formula(self):
        self.assertAlmostEqual(self.m.strength([2000] * 5), 2000)
        self.assertAlmostEqual(self.m.strength([1500, 2500]), 1946.6, delta=0.5)      # sous la moyenne de 2000

    def test_my_class_only(self):
        self.assertEqual(self.m.field(self.session), [("sof_class", {"s": 1946, "n": 2})])
        self.session["classes"] = {i: 1 for i in range(4)}
        self.assertEqual(self.m.field(self.session)[0][0], "sof")
        self.assertEqual(self.m.field(self.session)[0][1]["n"], 3)                    # sans iRating : pas compté
        self.assertEqual(self.m.field({}), [("sof_unknown", {})])

    def test_said_once_before_the_start(self):
        f = self.m.FieldStrength()
        seen = [bool(f.update({"SessionNum": n, "SessionState": s, "Lap": lap}, self.session))
                for n, s, lap in ((0, 4, 1), (2, 1, 0), (2, 2, 0), (2, 3, 0), (2, 3, 1), (2, 4, 1))]
        self.assertEqual(seen, [False, False, False, True, False, False])
        late = self.m.FieldStrength()                                                 # app lancée en pleine course
        self.assertEqual(late.update({"SessionNum": 2, "SessionState": 4, "Lap": 9}, self.session), [])

    def test_parse(self):
        info = "\nDriverInfo:\n DriverCarIdx: 1\n Drivers:\n - CarIdx: 0\n   CarClassID: 7\n - CarIdx: 1\n   CarClassID: 8\n"
        self.assertEqual(self.m.parse_session(info), {"classes": {0: 7, 1: 8}, "me": 1})


@unittest.skipUnless(os.name == "nt", "Windows seulement")
class SingleInstanceTest(unittest.TestCase):
    def test_new_one_replaces_the_old_one(self):
        import subprocess
        import sys
        name = f"Local\\IngenieurCourseTest{os.getpid()}"
        code = ("import sys, time; from ingenieur.single import take_over; sys.stdout.reconfigure(encoding='utf-8');"
                "print(take_over(sys.argv[1]), flush=True); time.sleep(20)")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        start = lambda: subprocess.Popen([sys.executable, "-c", code, name], cwd=root, stdout=subprocess.PIPE, encoding="utf-8")
        old = start()
        try:
            self.assertEqual(old.stdout.readline().strip(), "seul")
            new = start()
            try:
                self.assertEqual(new.stdout.readline().strip(), "remplacé")
                self.assertEqual(old.wait(5), 0)            # parti proprement
                self.assertIsNone(new.poll())               # le nouveau reste
            finally:
                new.kill()
                new.communicate()
        finally:
            old.kill()
            old.communicate()


class IncidentsTest(unittest.TestCase):
    def setUp(self):
        from ingenieur import incidents
        self.m, self.i, self.t = incidents, incidents.Incidents(), 0.0
        self.session = {"inc_limit": 17}
        self.go(0)

    def go(self, count, flag=0, seconds=3.0, **kw):
        """La cause pendant une image, puis le compte pendant seconds."""
        out = []
        for k in range(round(seconds * 10)):
            snap = {"SessionNum": 0, "SessionTime": self.t, "PlayerCarMyIncidentCount": count if k else self.i.count or 0,
                    "PlayerIncidents": 0 if k else flag, "PlayerTrackSurface": 3, **kw}
            out += self.i.update(snap, self.session)
            self.t += 0.1
        self.snap = snap
        return out

    def test_off_track_and_total(self):
        self.assertEqual(self.go(1, 0x2), [("inc_off", {"d": 1, "t": "1 x sur 17"})])
        self.assertEqual(self.go(2, 0x202), [("inc_off", {"d": 1, "t": "2 x sur 17"})])
        self.assertEqual(self.go(6, 0x408), [("inc_car", {"d": 4, "t": "6 x sur 17"})])
        self.assertEqual(self.go(8, 0x1)[0][0], "inc_spin")
        self.assertEqual(self.go(9, 0x5)[0][0], "inc_wall")
        self.assertEqual(self.i.answer(self.snap, self.session, "en"), [("inc_total", {"t": "9 x out of 17"}), ("inc_offs", {"n": 2})])

    def test_incident_growing_is_said_once(self):
        """Sortie de piste (1x) qui finit en contact (4x en tout)."""
        said = self.go(1, 0x2, seconds=0.8) + self.go(4, 0x8)
        self.assertEqual(said, [("inc_car", {"d": 4, "t": "4 x sur 17"})])

    def test_cause_missed(self):
        self.assertEqual(self.go(1, PlayerTrackSurface=0)[0][0], "inc_off")
        self.assertEqual(self.go(2)[0][0], "inc_other")
        self.assertEqual(self.go(2, 0x107), [])                  # contact sans point : rien

    def test_limits(self):
        self.assertEqual(self.go(13, 0x8)[1:], [("inc_near_limit", {"n": 4})])
        self.session = {"inc_limit": None, "inc_warn": 15, "inc_warn_next": 5}
        self.assertEqual(self.go(14, 0x2), [("inc_off", {"d": 1, "t": "14 x"}), ("inc_near_penalty", {"n": 1})])
        self.assertEqual(self.go(16, 0x1)[1:], [("inc_near_penalty", {"n": 4})])
        self.session = {"inc_limit": 25, "team": True}
        self.assertEqual(self.go(17, 0x2, PlayerCarTeamIncidentCount=20)[0][1]["t"], "20 x sur 25")

    def test_quiet_when_started_mid_race_or_new_session(self):
        self.assertEqual(self.go(0, SessionNum=1), [])
        self.assertEqual(self.i.answer(self.snap, self.session, "fr"), [("inc_none", {})])
        late = self.m.Incidents()
        self.assertEqual(late.update({"SessionTime": 5.0, "PlayerCarMyIncidentCount": 7}, self.session), [])
        self.assertEqual(late.answer(None, self.session, "fr"), [("no_data", {})])

    def test_parse_and_speak(self):
        info = "WeekendInfo:\n TeamRacing: 0\n WeekendOptions:\n  IncidentLimit: 17\n  IncidentWarningInitialLimit: unlimited\n"
        self.assertEqual(self.m.parse_session(info), {"inc_limit": 17, "inc_warn": None, "inc_warn_next": None, "team": False})
        self.assertIsNone(self.m.parse_session("\n  IncidentLimit: unlimited\n")["inc_limit"])
        for lang in ("fr", "en"):
            for k in PHRASES:
                if k.startswith("inc_"):
                    text(k, lang, d=1, t="1 x", n=2)


class DriversTest(unittest.TestCase):
    CARS = {0: {"name": "Alice Martin", "number": "12"}, 1: {"name": "Moi Pilote", "number": "7"},
            2: {"name": "Bob Tremblay2", "number": "07"}, 3: {"name": "Zoé Tremblay", "number": "123"}}

    def setUp(self):
        from ingenieur import drivers
        self.d = drivers
        self.session = {"cars": self.CARS}
        self.snap = {"CarIdxClassPosition": [1, 2, 3, 0], "CarIdxClass": [5, 5, 5, 5]}

    def test_parse_cars(self):
        from ingenieur.gaps import parse_session
        extra = (" - CarIdx: 3\n   UserName: Pace Car\n   CarNumber: \"0\"\n   CarIsPaceCar: 1\n"
                 " - CarIdx: 4\n   UserName: Un Spectateur\n   IsSpectator: 1\n")
        cars = parse_session(YAML + extra)["cars"]
        self.assertEqual(cars[0], {"name": "Alice Martin", "number": "12"})
        self.assertEqual(set(cars), {0, 1, 2})

    def test_spoken_numbers(self):
        n = self.d.spoken_numbers
        self.assertEqual(n("7", "fr"), ["sept"])
        self.assertEqual(n("007", "fr"), ["zéro zéro sept"])
        self.assertEqual(n("123", "fr"), ["cent vingt-trois", "un vingt-trois", "un deux trois"])
        self.assertEqual(n("123", "en"), ["one hundred twenty three", "one twenty three", "one two three"])
        self.assertEqual([n(x, "fr")[0] for x in ("21", "71", "80", "81", "91", "99", "200", "205")],
                         ["vingt-et-un", "soixante-et-onze", "quatre-vingts", "quatre-vingt-un", "quatre-vingt-onze",
                          "quatre-vingt-dix-neuf", "deux cents", "deux cent cinq"])
        self.assertNotIn("quatre vingt-trois", n("423", "fr"))      # s'entend comme 83

    def test_no_two_numbers_said_the_same(self):
        for lang in ("fr", "en"):
            seen = {}
            for x in [str(i) for i in range(1000)] + ["00", "01", "07", "007"]:
                for form in self.d.spoken_numbers(x, lang):
                    sound = form.replace("-", " ").replace("vingts", "vingt").replace("cents", "cent")
                    self.assertEqual(seen.setdefault(sound, x), x, sound)

    def test_names_limited_to_known_words(self):
        known = {"la", "casse", "zoé", "lévesque"}.__contains__
        self.assertEqual(self.d.spoken_names("Zoe Lacasse2", known), ["la casse", "zoé", "zoé la casse"])
        self.assertEqual(self.d.spoken_names("Xq Levesque", known), ["lévesque"])
        self.assertEqual(self.d.spoken_names("Xq Zzyzx", known), [])

    def test_phrasebook_and_answers(self):
        book = self.d.phrasebook(self.CARS, "fr")
        self.assertEqual(book["position de martin"], [0])
        self.assertEqual(book["où est le sept"], [1])
        self.assertEqual(book["où est le zéro sept"], [2])
        self.assertEqual(self.d.answer([0], self.snap, self.session),
                         [("driver_pos", {"name": "Martin", "num": "12", "p": 1})])
        self.assertEqual(self.d.answer(book["où est tremblay"], self.snap, self.session),      # homonymes
                         [("driver_pos", {"name": "Bob Tremblay", "num": "07", "p": 3}),
                          ("driver_pos_none", {"name": "Zoé Tremblay", "num": "123"})])
        self.assertEqual(self.d.answer([0, 1, 2, 3], self.snap, self.session), [("driver_many", {"n": 4})])
        self.assertEqual(self.d.answer([0], None, self.session), [("no_data", {})])
        self.snap["CarIdxClass"] = [5, 5, 6, 6]
        self.assertEqual(self.d.answer([2], self.snap, self.session)[0][0], "driver_pos_class")

    def test_gap_with_the_driver(self):
        from ingenieur.gaps import parse_session
        s = parse_session(YAML)
        self.assertEqual(self.d.answer([0], race_snap(5, 12.3, 4.0), s)[1], ("driver_gap_ahead", {"gap": "12,3"}))
        self.assertEqual(self.d.answer([2], race_snap(5, 12.3, 4.0), s, "en")[1], ("driver_gap_behind", {"gap": "4"}))
        self.assertEqual(len(self.d.answer([1], race_snap(5, 12.3, 4.0), s)), 1)               # moi-même
        self.assertEqual(len(self.d.answer([0], race_snap(5, 12.3, 4.0, session_num=0), s)), 1)   # essais
        lapped = race_snap(5, 12.3, 4.0)
        lapped["CarIdxLap"] = [6, 5, 2]
        self.assertEqual(self.d.answer([0], lapped, s)[1], ("driver_lap_ahead", {}))
        self.assertEqual(self.d.answer([2], lapped, s)[1], ("driver_laps_behind", {"n": 3}))

    def test_same_sound_is_understood(self):
        book = self.d.phrasebook({4: {"name": "X", "number": "588"}, 5: {"name": "Y", "number": "80"}}, "fr")
        self.assertEqual(self.d.find("où est le cinq cent quatre vingt-huit", book), [4])
        self.assertEqual(self.d.find("position du quatre vingt", book), [5])
        self.assertEqual(self.d.find("où est le [unk]", book), [])
        self.assertIsNone(self.d.find("position", book))

    def test_does_not_shadow_fixed_commands(self):
        from ingenieur import commands
        for lang in ("fr", "en"):
            self.assertFalse(set(self.d.phrasebook(self.CARS, lang)) & set(commands.phrases(lang)))

    def test_race_updates_phrases_and_replies(self):
        from ingenieur.__main__ import Race

        class FakeVoice:
            lang, said, log = "fr", [], staticmethod(lambda msg: None)

            def say(self, key, **params):
                self.said.append(text(key, "fr", **params))

        class FakeListener:
            lang, updates = "fr", []

            def knows(self, word):
                return True

            def set_phrases(self, phrases):
                self.updates.append(phrases)

        race = Race(FakeVoice())
        race.listener = FakeListener()
        race.set_session(self.session)
        race.set_session(dict(self.session))                         # mêmes pilotes : rien à refaire
        self.assertEqual(len(race.listener.updates), 1)
        self.assertIn("où est le douze", race.listener.updates[0])
        self.assertIn("position", race.listener.updates[0])
        race.last = self.snap
        race.heard("où est le douze", "fr")
        self.assertEqual(race.voice.said, ["Martin, numéro 12, est P1"])
        u = race.understand
        self.assertEqual(u("où est le douze", "fr"), (None, None, [0]))
        self.assertEqual(u("position [unk]", "fr", "position [unk]"), (None, None, []))   # jamais ma position
        self.assertEqual(u("position", "fr", "position"), ("position", None, None))
        self.assertEqual(u("[unk] essence", "fr"), ("fuel", None, None))
        self.assertEqual(u("pression moins cent", "fr", "pression moins un"), ("pressure_down", 1, None))
        self.assertEqual(u("bla", "fr", "[unk]"), (None, None, None))
        race.heard("où est [unk]", "fr")
        self.assertEqual(race.voice.said[-1], "Pas compris le pilote, donne-moi son numéro")


class RadarTest(unittest.TestCase):
    session = {"track_len": 5000.0, "cars": {0: {}, 1: {}, 2: {}, 3: {}}}

    def snap(self, *meters, side=LR_CLEAR, me=0.5, **kw):
        """Ma voiture (0) à me (fraction du tour), les autres à tant de mètres devant."""
        pct = [me] + [(me + m / 5000) % 1 for m in meters]
        return {"PlayerCarIdx": 0, "CarIdxLapDistPct": pct, "IsOnTrack": True, "OnPitRoad": False,
                "CarLeftRight": side, "CarIdxOnPitRoad": [False] * len(pct), **kw}

    def view(self, radar, snap):
        v = radar.update(snap, self.session)
        return v and (v["left"], v["right"], [(c, round(d, 1)) for c, d in v["cars"]])

    def test_distance_and_range(self):
        from ingenieur.radar import Radar
        self.assertEqual(self.view(Radar(), self.snap(12, -9, 60)), (False, False, [(0, 12.0), (0, -9.0)]))
        self.assertIsNone(self.view(Radar(), self.snap(60, -200)))                     # personne de proche : caché

    def test_across_the_line(self):
        from ingenieur.radar import Radar
        self.assertEqual(self.view(Radar(), self.snap(10, me=0.999))[2], [(0, 10.0)])
        self.assertEqual(self.view(Radar(), self.snap(-10, me=0.001))[2], [(0, -10.0)])

    def test_hidden(self):
        from ingenieur.radar import Radar
        self.assertIsNone(self.view(Radar(), self.snap(5, OnPitRoad=True)))
        self.assertIsNone(self.view(Radar(), self.snap(5, IsOnTrack=False)))
        self.assertIsNone(self.view(Radar(), self.snap(5, CarIdxOnPitRoad=[False, True])))   # elle est aux stands
        gone = self.snap(5)
        gone["CarIdxLapDistPct"][1] = -1.0
        self.assertIsNone(self.view(Radar(), gone))
        self.assertIsNone(Radar().update(self.snap(5), {}))                            # longueur du circuit inconnue
        self.assertIsNone(Radar().update({"IsOnTrack": True}, self.session))

    def test_nearest_car_goes_to_the_side(self):
        from ingenieur.radar import Radar
        self.assertEqual(self.view(Radar(), self.snap(7, -2, side=LR_LEFT)), (True, False, [(0, 7.0), (-1, -2.0)]))
        self.assertEqual(self.view(Radar(), self.snap(-2, 3, side=LR_TWO_RIGHT))[2], [(1, -2.0), (2, 3.0)])

    def test_cars_keep_their_side(self):
        from ingenieur.radar import Radar
        r = Radar()
        self.view(r, self.snap(12, -4, side=LR_RIGHT))
        self.assertEqual(self.view(r, self.snap(1, -2, side=LR_BOTH))[2], [(-1, 1.0), (1, -2.0)])
        self.assertEqual(self.view(r, self.snap(2, -3, side=LR_LEFT))[2], [(-1, 2.0), (0, -3.0)])
        self.assertEqual(self.view(r, self.snap(2, -3))[2], [(0, 2.0), (0, -3.0)])

    def test_side_without_known_car(self):
        """CarLeftRight fait foi : le côté s'allume même si aucune voiture n'est trouvée à cette distance."""
        from ingenieur.radar import Radar
        self.assertEqual(self.view(Radar(), self.snap(15, side=LR_LEFT)), (True, False, [(0, 15.0)]))

    def test_race_feeds_the_overlay_only_when_enabled(self):
        from unittest import mock
        from ingenieur.__main__ import Race
        race = Race(mock.Mock(lang="fr"))
        for role in ("sof", "incidents", "fuel", "strategy", "coach", "gaps"):          # pas l'objet du test
            setattr(race, role, mock.Mock(**{"update.return_value": []}))
        race.session = self.session
        race.step(self.snap(5))
        race.overlay = mock.Mock()
        race.step(self.snap(5))
        self.assertEqual(len(race.overlay.show.call_args[0][0]["cars"]), 1)

    def test_settings(self):
        from ingenieur.settings import DEFAULTS, clean
        self.assertIs(DEFAULTS["radar"], False)
        got = clean({"radar": True, "radar_size": 9999, "radar_x": -1500})             # écran de gauche : x négatif
        self.assertEqual((got["radar"], got["radar_size"], got["radar_x"]), (True, 400, -1500))


class PhrasesTest(unittest.TestCase):
    def test_every_phrase_in_both_languages(self):
        for key, langs in PHRASES.items():
            self.assertEqual(set(langs), {"fr", "en"}, key)
        self.assertEqual(text("fuel_laps", "fr", n=7), "Essence pour 7 tours")
        for key in PRERENDER:
            self.assertIn(key, PHRASES)

    def test_prerender_list_builds(self):
        """Toutes les phrases rendues au démarrage se forment (pas de paramètre manquant)."""
        from ingenieur.voice import prerender_phrases
        for lang in ("fr", "en"):
            ps = prerender_phrases(lang)
            self.assertIn(text("car_left", lang), ps)
            self.assertIn(text("fuel_laps", lang, n=12), ps)
            self.assertFalse(any("{" in p for p in ps))


if __name__ == "__main__":
    unittest.main()
