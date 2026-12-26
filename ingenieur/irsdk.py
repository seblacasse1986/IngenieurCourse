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


class _MemInfo(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p), ("AllocationProtect", ctypes.c_uint32),
                ("PartitionId", ctypes.c_uint16), ("RegionSize", ctypes.c_size_t), ("State", ctypes.c_uint32),
                ("Protect", ctypes.c_uint32), ("Type", ctypes.c_uint32)]


def region_size(addr):
    """Taille de la vue mappée (VirtualQuery) : on ne lit jamais au-delà."""
    info = _MemInfo()
    vq = ctypes.windll.kernel32.VirtualQuery
    vq.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MemInfo), ctypes.c_size_t]
    vq.restype = ctypes.c_size_t
    if not vq(addr, ctypes.byref(info), ctypes.sizeof(info)):
        raise OSError("VirtualQuery")
    return info.RegionSize


class SharedMemory:
    """Vue en lecture seule sur la mémoire partagée d'iRacing, ouverte SEULEMENT si iRacing l'a créée.

    Ne jamais la créer nous-mêmes (mmap.mmap(-1, …, tagname=…) le fait) : si on la crée avant iRacing,
    elle est en lecture seule, iRacing ne peut plus y écrire, et la télémétrie est perdue pour tous
    (SimHub, etc.). Python standard : ctypes (OpenFileMappingW, MapViewOfFile).
    """
    FILE_MAP_READ = 0x0004

    def __init__(self, name=MEMMAP_NAME):
        k32 = ctypes.windll.kernel32
        k32.OpenFileMappingW.restype = ctypes.c_void_p
        k32.MapViewOfFile.restype = ctypes.c_void_p
        k32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self.k32 = k32
        self.handle = k32.OpenFileMappingW(self.FILE_MAP_READ, False, name)
        if not self.handle:
            raise FileNotFoundError(name)          # iRacing (le simulateur) n'est pas lancé
        self.addr = k32.MapViewOfFile(self.handle, self.FILE_MAP_READ, 0, 0, 0)
        if not self.addr:
            k32.CloseHandle(self.handle)
            raise OSError("MapViewOfFile")
        self.view = memoryview((ctypes.c_char * region_size(self.addr)).from_address(self.addr)).cast("B")

    def __getitem__(self, key):
        return self.view[key]

    def close(self):
        self.view.release()
        self.k32.UnmapViewOfFile(self.addr)
        self.k32.CloseHandle(self.handle)


class LiveSdk:
    """iRacing en direct. wait() attend la prochaine image (60 Hz); None si iRacing n'est pas en session."""

    def __init__(self):
        self.mem = None
        self.layout = None
        self.event = None
        self.last_tick = -1

    def _open(self):
        if self.mem is None:
            try:
                self.mem = SharedMemory()
            except OSError:      # simulateur pas lancé : on réessaiera
                return False
        if self.event is None:
            self.event = ctypes.windll.kernel32.OpenEventW(0x00100000, False, DATA_EVENT) or None   # SYNCHRONIZE
        return True

    def _close(self):
        """iRacing fermé : on lâche la mémoire pour ne pas la garder en vie jusqu'au prochain lancement."""
        if self.mem is not None:
            self.mem.close()
        if self.event:
            ctypes.windll.kernel32.CloseHandle(self.event)
        self.mem = self.event = self.layout = None

    def connected(self):
        if not self._open():
            return False
        status = HEADER.unpack_from(self.mem.view, 0)[1]
        if not status & STATUS_CONNECTED:
            self._close()
            return False
        return True

    def wait(self, timeout=0.2):
        self._open()
        if self.event:
            ctypes.windll.kernel32.WaitForSingleObject(self.event, int(timeout * 1000))
        else:   # iRacing pas encore lancé : on réessaiera d'ouvrir l'événement au prochain appel
            time.sleep(timeout)
        if not self.connected():
            self.layout, self.last_tick = None, -1
            return None
        mem = self.mem.view
        update = HEADER.unpack_from(mem, 0)[3]
        if self.layout is None or update != self.layout.session_info_update:
            self.layout = Layout(mem)   # nouvelle session : les variables peuvent changer
        for _ in range(2):
            tick, off = max(self.layout.buffers(mem))
            buf = bytes(mem[off:off + self.layout.buf_len])
            if max(self.layout.buffers(mem))[0] == tick:   # tampon non réécrit pendant la copie
                break
        if tick == self.last_tick:
            return None
        self.last_tick = tick
        return Snapshot(self.layout, buf)

    def session_info(self):
        lo = self.layout
        if not lo or self.mem is None:
            return ""
        return bytes(self.mem.view[lo.session_info_offset:lo.session_info_offset + lo.session_info_len]
                     ).split(b"\0", 1)[0].decode("latin-1")
