"""Télémétrie iRacing : mémoire partagée (en direct) ou fichier .ibt (reprise).

Les deux sources ont le même format (en-tête irsdk, description des variables, tampons de données).
Python standard seulement (mmap, struct, ctypes).
"""
import ctypes
import mmap
import struct
import time

MEMMAP_NAME = "Local\\IRSDKMemMapFileName"
DATA_EVENT = "Local\\IRSDKDataValidEvent"
MEMMAP_SIZE = 1164 * 1024
STATUS_CONNECTED = 1

HEADER = struct.Struct("<10i2i")          # ver, status, tickRate, sessionInfoUpdate, sessionInfoLen, sessionInfoOffset,
                                          # numVars, varHeaderOffset, numBuf, bufLen, pad[2]
VARBUF = struct.Struct("<2i2i")           # tickCount, bufOffset, pad[2]
VARBUF_OFFSET = HEADER.size               # 48 : 4 tampons de 16 octets
DISK_SUBHEADER = struct.Struct("<qddii")  # sessionStartDate, startTime, endTime, lapCount, recordCount
DISK_SUBHEADER_OFFSET = VARBUF_OFFSET + 4 * VARBUF.size   # 112
VARHEADER = struct.Struct("<3i?3x32s64s32s")              # type, offset, count, countAsTime, name, desc, unit (144 octets)
VAR_FORMATS = {0: "c", 1: "?", 2: "i", 3: "I", 4: "f", 5: "d"}   # char, bool, int, bitfield, float, double

# CarLeftRight (voitures à côté de la nôtre)
LR_OFF, LR_CLEAR, LR_LEFT, LR_RIGHT, LR_BOTH, LR_TWO_LEFT, LR_TWO_RIGHT = range(7)


class Layout:
    """Description des variables : nom → (format struct, décalage, nombre)."""

    def __init__(self, data):
        (self.ver, self.status, self.tick_rate, self.session_info_update, self.session_info_len,
         self.session_info_offset, num_vars, var_header_offset, self.num_buf, self.buf_len, _, _) = HEADER.unpack_from(data, 0)
        self.vars = {}
        for i in range(num_vars):
            typ, off, count, _, name, desc, unit = VARHEADER.unpack_from(data, var_header_offset + i * VARHEADER.size)
            name = name.split(b"\0", 1)[0].decode("latin-1")
            self.vars[name] = (VAR_FORMATS[typ], off, count, unit.split(b"\0", 1)[0].decode("latin-1"))

    def buffers(self, data):
        """[(tickCount, bufOffset)] des tampons de données."""
        return [VARBUF.unpack_from(data, VARBUF_OFFSET + i * VARBUF.size)[:2] for i in range(self.num_buf)]


class Snapshot:
    """Une image de la télémétrie. snap["Speed"] → valeur (ou liste pour les tableaux CarIdx…)."""

    def __init__(self, layout, buf):
        self.layout, self.buf = layout, buf

    def __contains__(self, name):
        return name in self.layout.vars

    def __getitem__(self, name):
        fmt, off, count, _ = self.layout.vars[name]
        if count == 1:
            return struct.unpack_from("<" + fmt, self.buf, off)[0]
        return list(struct.unpack_from(f"<{count}{fmt}", self.buf, off))

    def get(self, name, default=None):
        return self[name] if name in self.layout.vars else default


class IbtFile:
    """Fichier de télémétrie .ibt (Documents\\iRacing\\telemetry) : une image par échantillon (60 Hz)."""

    def __init__(self, path):
        with open(path, "rb") as fh:
            self.data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        self.layout = Layout(self.data)
        self.start_offset = self.layout.buffers(self.data)[0][1]
        self.records = DISK_SUBHEADER.unpack_from(self.data, DISK_SUBHEADER_OFFSET)[4]
        lo = self.layout
        self.session_info = bytes(self.data[lo.session_info_offset:lo.session_info_offset + lo.session_info_len]
                                  ).split(b"\0", 1)[0].decode("latin-1")

    def __len__(self):
        return self.records

    def __iter__(self):
        n = self.layout.buf_len
        for r in range(self.records):
            start = self.start_offset + r * n
            yield Snapshot(self.layout, self.data[start:start + n])

    def close(self):
        self.data.close()


class LiveSdk:
    """iRacing en direct. wait() attend la prochaine image (60 Hz); None si iRacing n'est pas en session."""

    def __init__(self):
        self.mem = None
        self.layout = None
        self.event = None
        self.last_tick = -1

    def _open(self):
        if self.mem is None:
            # crée la zone si iRacing ne tourne pas : elle reste à zéro (statut non connecté)
            self.mem = mmap.mmap(-1, MEMMAP_SIZE, tagname=MEMMAP_NAME, access=mmap.ACCESS_READ)
        if self.event is None:
            k32 = ctypes.windll.kernel32
            self.event = k32.OpenEventW(0x00100000, False, DATA_EVENT) or None   # SYNCHRONIZE

    def connected(self):
        self._open()
        status = HEADER.unpack_from(self.mem, 0)[1]
        return bool(status & STATUS_CONNECTED)

    def wait(self, timeout=0.2):
        self._open()
        if self.event:
            ctypes.windll.kernel32.WaitForSingleObject(self.event, int(timeout * 1000))
        else:   # iRacing pas encore lancé : on réessaiera d'ouvrir l'événement au prochain appel
            time.sleep(timeout)
        if not self.connected():
            self.layout, self.last_tick = None, -1
            return None
        update = HEADER.unpack_from(self.mem, 0)[3]
        if self.layout is None or update != self.layout.session_info_update:
            self.layout = Layout(self.mem)   # nouvelle session : les variables peuvent changer
        for _ in range(2):
            tick, off = max(self.layout.buffers(self.mem))
            buf = bytes(self.mem[off:off + self.layout.buf_len])
            if max(self.layout.buffers(self.mem))[0] == tick:   # tampon non réécrit pendant la copie
                break
        if tick == self.last_tick:
            return None
        self.last_tick = tick
        return Snapshot(self.layout, buf)

    def session_info(self):
        lo = self.layout
        if not lo:
            return ""
        return bytes(self.mem[lo.session_info_offset:lo.session_info_offset + lo.session_info_len]
                     ).split(b"\0", 1)[0].decode("latin-1")
