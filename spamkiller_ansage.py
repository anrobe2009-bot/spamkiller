"""Optionale Sprachausgabe für Statusmeldungen."""
import ctypes
import os
import platform
import shutil
import subprocess
from pathlib import Path
from queue import Queue
from threading import Thread


def _nvda(text):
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


def _sapi(text):
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        Dispatch("SAPI.SpVoice").Speak(text)
        return True
    finally:
        pythoncom.CoUninitialize()


def _espeak(text):
    programm = shutil.which("espeak-ng")
    if programm:
        subprocess.run([programm, "-v", "de", "--stdin"], input=text, text=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=30)
        return True
    return False


class Ansage:
    def __init__(self, backends=None):
        if backends is None:
            backends = {"Windows": (_nvda, _sapi), "Linux": (_espeak,)}.get(platform.system(), ())
        self.backends = tuple(backends)
        self.letzte = ""
        self.warteschlange = Queue()
        self.thread = None

    def melden(self, text):
        text = " ".join(text.split())
        if not text or text == self.letzte:
            return
        self.letzte = text
        if not self.backends:
            return
        if self.thread is None:
            self.thread = Thread(target=self._abarbeiten, daemon=True)
            self.thread.start()
        self.warteschlange.put(text)

    def _abarbeiten(self):
        while True:
            text = self.warteschlange.get()
            try:
                for sprechen in self.backends:
                    try:
                        if sprechen(text):
                            break
                    except Exception:
                        continue
            finally:
                self.warteschlange.task_done()


_ansage = Ansage()
melden = _ansage.melden
