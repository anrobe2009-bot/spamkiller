"""Meldungen an einen laufenden NVDA; eine eigene Sprachausgabe gibt es nicht."""
import ctypes
import logging
import os
import platform
import unicodedata
from pathlib import Path

log = logging.getLogger("spamkiller.ansage")


def _nvda(text):
    if platform.system() != "Windows":
        return False
    architektur = platform.machine().lower()
    architektur = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64",
                   "i386": "x86", "i686": "x86"}.get(architektur, architektur)
    if ctypes.sizeof(ctypes.c_void_p) == 4:
        architektur = "x86"
    ordner = Path(os.path.abspath(__file__)).parent
    datei = "nvdaControllerClient.dll"
    namen = [str(ordner / architektur / datei), str(ordner / datei)]
    alt = {"x64": "nvdaControllerClient64.dll", "x86": "nvdaControllerClient32.dll"}.get(architektur)
    if alt:
        namen.append(str(ordner / alt))
    for pfad in namen:
        try:
            sprechen = ctypes.WinDLL(pfad).nvdaController_speakText
            sprechen.argtypes = [ctypes.c_wchar_p]
            sprechen.restype = ctypes.c_int
            if sprechen(text) == 0:
                return True
        except (OSError, AttributeError):
            continue
    return False


def ohne_symbole(text):
    """Entfernt Emojis und Zeichensymbole, die eine Stimme sonst beim Namen nennt."""
    text = "".join(z for z in text if z in "°©®" or not (
        unicodedata.category(z) == "So" or z in "️‍⃣" or "\U0001f3fb" <= z <= "\U0001f3ff"))
    text = text.replace("  |  ", ", ").replace("   ·   ", ", ")
    return "\n".join(" ".join(zeile.split()) for zeile in text.split("\n")).strip()


class Ansage:
    def __init__(self, senden=_nvda):
        self.senden = senden
        self.letzte = ""
        # Die Oberfläche legt fest, wann überhaupt gemeldet werden darf.
        self.erlaubt = None

    def melden(self, text):
        text = " ".join(ohne_symbole(text).split())
        if self.erlaubt is not None and not self.erlaubt():
            return
        if not text or text == self.letzte:
            return
        self.letzte = text
        try:
            self.senden(text)
        except Exception:
            log.exception("Meldung an NVDA fehlgeschlagen")


_ansage = Ansage()
melden = _ansage.melden
