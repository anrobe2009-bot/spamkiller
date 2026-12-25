"""Sucht in erlaubten Paketquellen nach möglichen persönlichen Daten."""
import re
from pathlib import Path

PAKETQUELLEN = (
    "exe_bauen.py", "spamkiller.py", "spamkiller_qt.py", "spamkiller_ansage.py", "hausmenue.py",
    "spamkiller_kern.py", "programm_hilfen.py", "windows/laufzeit.py",
    "passwort_krypto.py", "mail_anzeige.py",
    "windows/Spamkiller.wxs", "windows/entfernen.cs",
)

MUSTER = re.compile(
    r"(?i)(?:/home/[^/\s]+/|/mnt/[^/\s]+/|[a-z]:\\users\\"
    r"|[\w.%+-]+@[\w.-]+\.[a-z]{2,}|\b(?:imap|smtp|pop3)\.[\w.-]+\.[a-z]{2,}"
    r"|\b(?:passwort|password|token|secret|api_key)\s*[:=]\s*['\"][^'\"\s])"
)


def fundstellen(ordner, dateien=PAKETQUELLEN):
    for datei in dateien:
        for nr, zeile in enumerate((ordner / datei).read_text(encoding="utf-8").splitlines(), 1):
            if MUSTER.search(zeile):
                yield datei, nr


if __name__ == "__main__":
    for datei, nr in fundstellen(Path(__file__).resolve().parents[1]):
        print(f"{datei}:{nr}")
