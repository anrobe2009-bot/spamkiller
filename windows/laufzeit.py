"""Windows-Datenpfade, Autostart-Verknüpfung und Prozesswächter."""
import os
from pathlib import Path
import subprocess
import sys
import time

from programm_hilfen import _schreiben_atomar

AUTOSTART_ARGUMENTE = "--qt --versteckt"
KIND_ARGUMENT = "--spamkiller-waechter-kind"
LINK_NAME = "Spamkiller.lnk"


def datenordner(programmordner, plattform, umgebung):
    if plattform != "win32":
        return Path(programmordner)
    appdata = Path(umgebung["APPDATA"])
    if not appdata.is_absolute():
        raise ValueError("APPDATA muss ein absoluter Pfad sein.")
    return appdata / "Spamkiller"


def standarddateien_anlegen(ordner, schluessel_erzeugen):
    """Ergänzt fehlende Dateien unter der bereits gehaltenen Instanzsperre."""
    ordner = Path(ordner)
    config = ordner / "config.json"
    if not config.exists() and not (ordner / "schluessel.key").exists():
        schluessel_erzeugen()
    vorgaben = {
        "spam_regeln.json": '{"absender": [], "domains": [], "keywords": []}\n',
        "whitelist.json": '{"eintraege": []}\n',
        "protokoll.txt": "",
        "config.json": '{"konten": [], "intervall": 30}\n',
    }
    for name, inhalt in vorgaben.items():
        pfad = ordner / name
        if not pfad.exists():
            _schreiben_atomar(pfad, inhalt)
    # Den Zähler initialisiert die vorhandene Zählerlogik (bei Bedarf aus alten Logs).


def _shell():
    from win32com.client import Dispatch

    return Dispatch("WScript.Shell")


def _link(shell):
    return Path(shell.SpecialFolders("Startup")) / LINK_NAME


def autostart_aktiv():
    return _link(_shell()).is_file()


def autostart_setzen(aktiv):
    shell = _shell()
    pfad = _link(shell)
    if not aktiv:
        pfad.unlink(missing_ok=True)
        return
    verknuepfung = shell.CreateShortcut(str(pfad))
    verknuepfung.TargetPath = sys.executable
    verknuepfung.Arguments = AUTOSTART_ARGUMENTE
    verknuepfung.WorkingDirectory = str(Path(sys.executable).parent)
    verknuepfung.Description = "Spamkiller bei der Windows-Anmeldung starten"
    verknuepfung.Save()


def waechter(argv, aktiv=autostart_aktiv, ausfuehren=subprocess.run, warten=time.sleep):
    """Startet bei einem Fehler erneut, solange die Verknüpfung aktiv ist."""
    argumente = list(argv)
    while True:
        status = ausfuehren([sys.executable, *argumente, KIND_ARGUMENT]).returncode
        if status == 0 or not aktiv():
            return status
        warten(10)
        if not aktiv():
            return status
        argumente = AUTOSTART_ARGUMENTE.split()
