"""Un seul ingénieur à la fois : en lancer un nouveau ferme celui qui tourne déjà.

Python standard (ctypes) : un mutex nommé dit qui est en place, un événement nommé demande à l'ancien de
partir. Windows libère le mutex même si l'ancien plante.
"""
import ctypes
import os
import threading

NAME = "Local\\IngenieurCourse"
OBTAINED = (0, 0x80)          # WAIT_OBJECT_0, WAIT_ABANDONED (l'ancien s'est arrêté sans le rendre)
FOREVER = 0xFFFFFFFF


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = k.CreateEventW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.SetEvent.argtypes = k.ResetEvent.argtypes = [ctypes.c_void_p]
    return k


def take_over(name=NAME, timeout=5.0, leave=lambda: os._exit(0)):
    """Prend la place. Renvoie « seul », « remplacé » (un autre tournait) ou « occupé » (il n'est pas parti)."""
    k = _kernel32()
    mutex = k.CreateMutexW(None, False, name)
    stop = k.CreateEventW(None, False, False, name + "Stop")
    result = "seul"
    if k.WaitForSingleObject(mutex, 0) not in OBTAINED:
        k.SetEvent(stop)
        if k.WaitForSingleObject(mutex, int(timeout * 1000)) not in OBTAINED:
            k.ResetEvent(stop)
            return "occupé"
        result = "remplacé"
    k.ResetEvent(stop)

    def watch():
        if k.WaitForSingleObject(stop, FOREVER) == 0:
            leave()
    threading.Thread(target=watch, daemon=True).start()
    return result
