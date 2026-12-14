"""Hilfen fuer das Hauptfenster von Spamkiller, ohne Oberflaeche und damit testbar:
Zaehler fuer geloeschte Mails (zaehler.json) und Sperrdatei gegen Mehrfachstart.
Es werden keine Passwoerter oder Adressen geloggt.
"""
import json
import logging
import os
import re
import signal
import tempfile
import threading
import time
from datetime import datetime

logger = logging.getLogger("spamkiller.hilfen")

TAGE_BEHALTEN = 60
_LOESCH_ZEILE = re.compile(r"^\[(\d{2})\.(\d{2}) [\d:]{8}\] 🗑")


def _schreiben_atomar(pfad, text):
    ordner = os.path.dirname(os.path.abspath(pfad))
    fd, tmp = tempfile.mkstemp(dir=ordner, prefix=".tmp_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, pfad)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Zaehler:
    """Dauerhafter Zaehler geloeschter Mails: gesamt und pro Tag.

    Existiert die Datei noch nicht, wird der Startwert einmalig aus den
    Loeschzeilen (🗑) einer vorhandenen protokoll.txt ermittelt. Danach zaehlt
    die Datei selbst, unabhaengig davon, ob das Protokoll geleert wird."""

    def __init__(self, pfad, protokoll_pfad=None, jetzt=datetime.now):
        self.pfad = pfad
        self._jetzt = jetzt
        self._lock = threading.Lock()
        self._daten = self._laden()
        if self._daten is None:
            self._daten = self._aus_protokoll(protokoll_pfad)
            self._speichern()

    def _tag(self):
        return self._jetzt().strftime("%Y-%m-%d")

    def _laden(self):
        try:
            with open(self.pfad, "r", encoding="utf-8") as f:
                d = json.load(f)
            return {"gesamt": int(d["gesamt"]),
                    "tage": {str(k): int(v) for k, v in d.get("tage", {}).items()}}
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            logger.error("zaehler.json nicht lesbar (%s)", type(e).__name__)
            return None

    def _aus_protokoll(self, protokoll_pfad):
        gesamt = heute = 0
        if protokoll_pfad and os.path.exists(protokoll_pfad):
            jetzt = self._jetzt()
            tm = (f"{jetzt.day:02d}", f"{jetzt.month:02d}")
            try:
                with open(protokoll_pfad, "r", encoding="utf-8", errors="ignore") as f:
                    for zeile in f:
                        m = _LOESCH_ZEILE.match(zeile)
                        if m:
                            gesamt += 1
                            if m.groups() == tm:
                                heute += 1
            except OSError as e:
                logger.error("Protokoll nicht lesbar (%s)", type(e).__name__)
        return {"gesamt": gesamt, "tage": {self._tag(): heute} if heute else {}}

    def _speichern(self):
        try:
            _schreiben_atomar(self.pfad, json.dumps(self._daten, indent=1))
        except OSError as e:
            logger.error("zaehler.json nicht schreibbar (%s)", type(e).__name__)

    def addieren(self, n):
        if n <= 0:
            return
        with self._lock:
            self._daten["gesamt"] += n
            tag = self._tag()
            tage = self._daten["tage"]
            tage[tag] = tage.get(tag, 0) + n
            for alt in sorted(tage)[:-TAGE_BEHALTEN]:
                del tage[alt]
            self._speichern()

    def heute(self):
        with self._lock:
            return self._daten["tage"].get(self._tag(), 0)

    def gesamt(self):
        with self._lock:
            return self._daten["gesamt"]


def prozess_lebt(pid, namensteil=None):
    """True, wenn der Prozess existiert (und, falls moeglich, den Namensteil in der
    Kommandozeile traegt, damit eine wiederverwendete Nummer nicht blockiert)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            k32.WaitForSingleObject.restype = wintypes.DWORD
            k32.CloseHandle.argtypes = (wintypes.HANDLE,)
            h = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
            if not h:
                return ctypes.get_last_error() == 5  # Zugriff verweigert
            try:
                return k32.WaitForSingleObject(h, 0) != 0  # WAIT_OBJECT_0: beendet
            finally:
                k32.CloseHandle(h)
        except Exception as e:
            logger.error("Prozesspruefung: %s", type(e).__name__)
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except OSError:
        return False
    if namensteil:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return namensteil.encode() in f.read()
        except OSError:
            return True
    return True


HAENGER_NACH = 180      # Sekunden ohne Herzschlag: die Fassung gilt als haengend
HERZSCHLAG_ALLE = 30    # so oft beruehrt die laufende Fassung ihre Sperrdatei


def prozess_beenden(pid, warten=5.0, schlafen=time.sleep, lebt=prozess_lebt, senden=os.kill):
    """Beendet einen haengenden Prozess: erst sanft (TERM), nach der Wartezeit hart (KILL)."""
    try:
        senden(pid, signal.SIGTERM)
        schritte = int(warten / 0.25)
        for _ in range(schritte):
            if not lebt(pid):
                return True
            schlafen(0.25)
        senden(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        schlafen(0.25)
    except ProcessLookupError:
        return True
    except OSError as e:
        logger.error("Prozess nicht beendbar (%s)", type(e).__name__)
        return False
    return not lebt(pid)


class Sperre:
    """Sperrdatei mit Prozessnummer: verhindert, dass zwei Fassungen gleichzeitig laufen.

    Die laufende Fassung beruehrt die Datei regelmaessig (herzschlag). Eine Fassung, die zwar
    noch als Prozess existiert, aber laenger als haenger_nach Sekunden keinen Herzschlag
    gegeben hat, gilt als haengend und wird abgeloest, damit ein Neustart nie an einer
    festgefahrenen alten Fassung scheitert."""

    def __init__(self, pfad, namensteil=None, pid=None, haenger_nach=HAENGER_NACH,
                 uhr=time.time, beenden=prozess_beenden):
        self.pfad = pfad
        self.namensteil = namensteil
        self.pid = pid if pid is not None else os.getpid()
        self.gehalten = False
        self.haenger_nach = haenger_nach
        self._uhr = uhr
        self._beenden = beenden
        self._letzter_schlag = 0.0

    def _fremde_pid(self):
        try:
            with open(self.pfad, "r", encoding="ascii") as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return 0

    def _haengt(self):
        try:
            alter = self._uhr() - os.path.getmtime(self.pfad)
        except OSError:
            return False
        return self.haenger_nach is not None and alter > self.haenger_nach

    def herzschlag(self):
        """Beruehrt die Sperrdatei (hoechstens alle HERZSCHLAG_ALLE Sekunden)."""
        if not self.gehalten:
            return False
        jetzt = self._uhr()
        if jetzt - self._letzter_schlag < HERZSCHLAG_ALLE:
            return False
        self._letzter_schlag = jetzt
        try:
            os.utime(self.pfad, None)
            return True
        except OSError as e:
            logger.error("Herzschlag nicht schreibbar (%s)", type(e).__name__)
            return False

    def erwerben(self):
        """Gibt (True, 0) zurueck, wenn die Sperre erworben wurde, sonst (False, pid)
        der laufenden Fassung. Verwaiste und haengende Fassungen werden abgeloest."""
        for _ in range(3):
            try:
                fd = os.open(self.pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                try:
                    stand = os.stat(self.pfad)
                except FileNotFoundError:
                    continue
                if stand.st_size == 0 and time.time() - stand.st_mtime < 2:
                    # Ein gleichzeitiger Start kann die Datei gerade erst angelegt haben.
                    return False, 0
                fremd = self._fremde_pid()
                if fremd == self.pid:
                    return False, fremd
                if fremd and prozess_lebt(fremd, self.namensteil):
                    if not self._haengt():
                        return False, fremd
                    logger.error("Alte Fassung haengt, wird abgeloest")
                    if not self._beenden(fremd):
                        return False, fremd
                try:
                    os.unlink(self.pfad)
                except FileNotFoundError:
                    pass
                continue
            with os.fdopen(fd, "w", encoding="ascii") as f:
                f.write(str(self.pid))
            self.gehalten = True
            self._letzter_schlag = self._uhr()
            return True, 0
        return False, self._fremde_pid()

    def freigeben(self):
        if self.gehalten and self._fremde_pid() == self.pid:
            try:
                os.unlink(self.pfad)
            except OSError as e:
                logger.error("Sperrdatei nicht entfernbar (%s)", type(e).__name__)
        self.gehalten = False


class Pause:
    """Pause fuer die automatische Pruefung: laeuft nach der Dauer von selbst ab."""

    def __init__(self, uhr=time.time, dauer=3600):
        self._uhr = uhr
        self.dauer = dauer
        self._ende = 0.0
        self._lock = threading.Lock()

    def starten(self):
        with self._lock:
            self._ende = self._uhr() + self.dauer

    def aufheben(self):
        with self._lock:
            self._ende = 0.0

    def aktiv(self):
        with self._lock:
            return self._uhr() < self._ende

    def rest_minuten(self):
        with self._lock:
            rest = self._ende - self._uhr()
        return max(0, int((rest + 59) // 60))

    def ende_uhrzeit(self):
        with self._lock:
            return datetime.fromtimestamp(self._ende).strftime("%H:%M")


def im_dienst(umgebung=os.environ):
    """True, wenn das Programm vom systemd-Benutzerdienst gestartet wurde."""
    return bool(umgebung.get("INVOCATION_ID")) and bool(umgebung.get("SPAMKILLER_DIENST"))


def dienst_anhalten(ausfuehren=None, warten=True):
    """Haelt den Dienst an (damit er nicht von selbst neu startet). True bei Erfolg."""
    import subprocess
    ausfuehren = ausfuehren or subprocess.run
    try:
        befehl = ["systemctl", "--user", "stop", "spamkiller.service"]
        if not warten:
            befehl.append("--no-block")
        r = ausfuehren(befehl,
                       timeout=20, capture_output=True)
        return r.returncode == 0
    except Exception as e:
        logger.error("Dienst nicht anhaltbar (%s)", type(e).__name__)
        return False


def argumente_lesen(argv):
    """Wertet die Aufrufzusaetze aus. --versteckt startet ohne sichtbares Fenster, --zeigen holt nur das
    Fenster der laufenden Fassung hervor und beendet sich sofort. Unbekannte Zusaetze werden ignoriert."""
    return {"versteckt": "--versteckt" in argv, "zeigen": "--zeigen" in argv}


def zeige_anfordern(pfad):
    """Bittet die laufende Fassung ueber eine Signaldatei im Programmordner, ihr Fenster zu
    zeigen. Funktioniert unter Linux und Windows. False, wenn die Datei nicht geschrieben
    werden konnte."""
    try:
        with open(pfad, "w", encoding="ascii") as f:
            f.write(str(os.getpid()))
        return True
    except OSError as e:
        logger.error("Signaldatei nicht schreibbar (%s)", type(e).__name__)
        return False


def zeige_abholen(pfad):
    """Prueft die Signaldatei und entfernt sie. True, wenn das Fenster gezeigt werden soll."""
    try:
        os.unlink(pfad)
        return True
    except FileNotFoundError:
        return False
    except OSError as e:
        logger.error("Signaldatei nicht entfernbar (%s)", type(e).__name__)
        return False


def zeigen_mit_warten(sperr_pfad, zeige_pfad, namensteil="spamkiller", maximal=30.0,
                      schlafen=time.sleep, lebt=prozess_lebt):
    """Fuer --zeigen: wartet, bis die Dienst-Fassung laeuft (Sperrdatei mit lebendem Prozess),
    und bittet sie dann ueber die Signaldatei um ihr Fenster. True bei Erfolg."""
    schritte = int(maximal / 0.5)
    for _ in range(schritte + 1):
        try:
            with open(sperr_pfad, "r", encoding="ascii") as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            pid = 0
        if pid and lebt(pid, namensteil):
            return zeige_anfordern(zeige_pfad)
        schlafen(0.5)
    return False
