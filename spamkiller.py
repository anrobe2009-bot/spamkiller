"""
E-Mail Aufräumer – Multi-Account
- Mehrere E-Mail-Konten gleichzeitig überwachen
- EINMAL einloggen, Verbindung offen halten
- Whitelist, Protokoll, Review
- BARRIEREFREI: Große Schrift, hoher Kontrast, weiße Checkboxen
"""

import imaplib
import email as email_lib
import time
import threading
import json
import os
import sys
import urllib.request
from datetime import datetime
import re as _re
_qt_start = __name__ == "__main__" and "--qt" in sys.argv[1:] and "--zeigen" not in sys.argv[1:]
if not _qt_start:
    import tkinter as tk
    from tkinter import scrolledtext, messagebox
    import tkinter.font as tkfont
_Toplevel = object if _qt_start else tk.Toplevel
import logging
import passwort_krypto as krypto
import programm_hilfen as hilfen
import spamkiller_kern as kern
from windows import laufzeit
from spamkiller_kern import (
    aktive_konten, einstellungen_speichern, konto_aus_feldern, lernen, whitelist_erweitern,
)
import atexit


def _logging_starten():
    if sys.platform != "win32":
        try:
            from ctb_logger import setup_log, install_global_handler
            setup_log("spamkiller")
            install_global_handler()
        except ImportError:
            pass
    logging.basicConfig(filename=os.path.join(BASE_DIR, "fehler.log"), level=logging.ERROR, format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    sys.excepthook = lambda t,v,tb: logging.error("CRASH", exc_info=(t,v,tb))


# ============================================================
# SSL-FIX
# ============================================================
if getattr(sys, 'frozen', False):
    _bundle_dir = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
    _cert_file = os.path.join(_bundle_dir, "certifi", "cacert.pem")
    if os.path.exists(_cert_file):
        os.environ["SSL_CERT_FILE"] = _cert_file
        os.environ["REQUESTS_CA_BUNDLE"] = _cert_file
    else:
        try:
            import certifi
            os.environ["SSL_CERT_FILE"] = certifi.where()
        except ImportError:
            pass

# ============================================================
# RESPONSIVES SKALIERUNGSSYSTEM
# ============================================================
def _fonts_registrieren(widget):
    """Erfasst die Basis-Fonts aller Kinder rekursiv als Widget-Attribut."""
    for child in widget.winfo_children():
        if not hasattr(child, '_sk_basis_font'):
            try:
                f = child.cget("font")
                if f and isinstance(f, tuple) and len(f) >= 2:
                    child._sk_basis_font = f
            except Exception:
                pass
        _fonts_registrieren(child)

def _skalierung_anwenden(widget, faktor):
    """Skaliert alle Widgets im Fenster relativ zur Basis."""
    for child in widget.winfo_children():
        # Neue Widgets on-the-fly registrieren
        if not hasattr(child, '_sk_basis_font'):
            try:
                f = child.cget("font")
                if f and isinstance(f, tuple) and len(f) >= 2:
                    child._sk_basis_font = f
            except Exception:
                pass
        basis = getattr(child, '_sk_basis_font', None)
        if basis:
            neue_groesse = max(7, int(round(basis[1] * faktor)))
            try:
                child.config(font=(basis[0], neue_groesse) + basis[2:])
            except Exception:
                pass
        _skalierung_anwenden(child, faktor)

def _button_tastatur(btn):
    """Eingabetaste loest die Schaltflaeche aus, Fokusrahmen ist deutlich sichtbar."""
    if getattr(btn, "_tastatur_ok", False):
        return
    btn._tastatur_ok = True
    try:
        dicke = int(btn.cget("highlightthickness"))
        if dicke < 2:
            btn.config(highlightthickness=3, highlightbackground=btn.cget("bg"),
                       highlightcolor=WEISS)
        elif dicke < 3:
            btn.config(highlightthickness=3)
    except Exception as e:
        logging.error("Fokusrahmen: %s", type(e).__name__)
    btn.bind("<Return>", lambda e, b=btn: (b.invoke(), "break")[1])

def _tastatur_hilfen(widget):
    for child in widget.winfo_children():
        if isinstance(child, tk.Button):
            _button_tastatur(child)
        _tastatur_hilfen(child)

def zoom_aktivieren(fenster):
    """Ctrl+Mausrad Zoom + automatische Skalierung bei Fenster-Resize."""
    fenster._sk_basis_w = None
    fenster._sk_basis_h = None
    fenster._sk_faktor  = 1.0

    def _registrieren(e=None):
        if fenster._sk_basis_w is None:
            fenster._sk_basis_w = fenster.winfo_width()
            fenster._sk_basis_h = fenster.winfo_height()
            _fonts_registrieren(fenster)

    def _on_resize(event):
        if event.widget != fenster:
            return
        if fenster._sk_basis_w is None:
            _registrieren()
            return
        bw = fenster._sk_basis_w
        bh = fenster._sk_basis_h
        if bw < 10 or bh < 10:
            return
        fw = event.width / bw
        fh = event.height / bh
        faktor = min(fw, fh)
        faktor = max(0.6, min(faktor, 3.0))
        if abs(faktor - fenster._sk_faktor) < 0.03:
            return
        fenster._sk_faktor = faktor
        _skalierung_anwenden(fenster, faktor)

    def _zoom(event):
        _registrieren()
        step = 1.12 if event.delta > 0 else 0.89
        fenster._sk_faktor = max(0.5, min(fenster._sk_faktor * step, 4.0))
        _skalierung_anwenden(fenster, fenster._sk_faktor)

    fenster.after(200, _registrieren)
    fenster.after(300, lambda: _tastatur_hilfen(fenster))
    if isinstance(fenster, tk.Toplevel):
        fenster.bind("<Escape>", lambda e: fenster.destroy())
    fenster.bind("<Configure>", _on_resize)
    fenster.bind("<Control-MouseWheel>", _zoom)

# ============================================================
# PFADE
# ============================================================
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

BASE_DIR = str(laufzeit.datenordner(BASE_DIR, sys.platform, os.environ))

CONFIG_DATEI    = os.path.join(BASE_DIR, "config.json")
REGELN_DATEI    = os.path.join(BASE_DIR, "spam_regeln.json")
WHITELIST_DATEI = os.path.join(BASE_DIR, "whitelist.json")
LOG_DATEI       = os.path.join(BASE_DIR, "protokoll.txt")
ZAEHLER_DATEI   = os.path.join(BASE_DIR, "zaehler.json")
SPERR_DATEI     = os.path.join(BASE_DIR, "spamkiller.lock")
ZEIGE_DATEI     = os.path.join(BASE_DIR, "spamkiller.zeigen")

# ============================================================
# IMAP-SERVER AUTO-ERKENNUNG
# ============================================================
IMAP_SERVER_MAP = {
    "netcologne.de":  ("imap.netcologne.de",          993),
    "gmail.com":      ("imap.gmail.com",               993),
    "googlemail.com": ("imap.gmail.com",               993),
    "gmx.de":         ("imap.gmx.net",                 993),
    "gmx.net":        ("imap.gmx.net",                 993),
    "gmx.at":         ("imap.gmx.net",                 993),
    "gmx.ch":         ("imap.gmx.net",                 993),
    "web.de":         ("imap.web.de",                  993),
    "yahoo.de":       ("imap.mail.yahoo.com",          993),
    "yahoo.com":      ("imap.mail.yahoo.com",          993),
    "outlook.com":    ("outlook.office365.com",        993),
    "hotmail.de":     ("outlook.office365.com",        993),
    "hotmail.com":    ("outlook.office365.com",        993),
    "live.de":        ("outlook.office365.com",        993),
    "t-online.de":    ("secureimap.t-online.de",       993),
    "freenet.de":     ("mx.freenet.de",                993),
    "1und1.de":       ("imap.1und1.de",                993),
    "ionos.de":       ("imap.ionos.de",                993),
    "posteo.de":      ("posteo.de",                    993),
    "mailbox.org":    ("imap.mailbox.org",             993),
    "icloud.com":     ("imap.mail.me.com",             993),
    "me.com":         ("imap.mail.me.com",             993),
}

KONTO_FARBEN = [
    "#d4af37",  # Gold
    "#54a0ff",  # Blau
    "#00c896",  # Grün
    "#ff9f43",  # Orange
    "#ff79c6",  # Pink
    "#a29bfe",  # Lila
    "#fd79a8",  # Rosa
    "#00cec9",  # Türkis
]

def imap_server_erkennen(email_adr):
    domain = email_adr.strip().lower().split("@")[-1] if "@" in email_adr else ""
    if domain in IMAP_SERVER_MAP:
        return IMAP_SERVER_MAP[domain]
    return (f"imap.{domain}", 993)

# ============================================================
# FARBEN & FONTS
# ============================================================
BG     = "#1a1a2e"
BG2    = "#16213e"
BG3    = "#0f3460"
GOLD   = "#d4af37"
GRUEN  = "#00c896"
ROT    = "#ff4757"
ORANGE = "#ff9f43"
BLAU   = "#54a0ff"
WEISS  = "#f0f0f0"
GRAU   = "#8892a4"
PINK   = "#ff79c6"
CYAN   = "#8be9fd"
LIME   = "#50fa7b"

FG     = ("Segoe UI", 11)
FM     = ("Segoe UI", 10)
FB     = ("Segoe UI", 11, "bold")
FT     = ("Segoe UI", 15, "bold")
FL     = ("Consolas", 10)
F_BTN  = ("Segoe UI", 10, "bold")

SPAM_KEYWORDS = [
    "newsletter", "angebot", "rabatt", "gewinn", "gewonnen",
    "lotto", "casino", "werbung", "sonderaktion", "nur heute",
    "gratis", "kostenlos", "jetzt kaufen", "black friday",
    "sale", "unsubscribe", "abmelden",
    "nur für sie", "versandinfo",
    "tracking", "ihr paket", "mahnung"
]
SPAM_DOMAINS = [
    "newsletter.", "noreply.", "no-reply.", "mailer.",
    "marketing@", "info@newsletter"
]

_STOPPWOERTER = {
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einer",
    "eines", "einem", "einen", "und", "oder", "aber", "doch", "wenn",
    "weil", "dass", "als", "wie", "für", "von", "zu", "mit", "auf",
    "an", "in", "aus", "bei", "nach", "vor", "über", "unter", "durch",
    "um", "bis", "seit", "ohne", "gegen", "nicht", "kein", "keine",
    "keiner", "ich", "du", "er", "sie", "es", "wir", "ihr",
    "mein", "dein", "sein", "ihr", "unser", "euer", "sich", "man",
    "hier", "da", "dort", "so", "auch", "nur", "noch", "schon",
    "sehr", "mehr", "viel", "ganz", "gar", "jetzt", "nun", "dann",
    "denn", "mal", "ja", "nein", "was", "wer", "wo", "wann", "warum",
    "hat", "ist", "sind", "war", "wird", "werden", "haben", "kann",
    "muss", "soll", "will", "darf", "gibt", "neue", "neues",
    "neuen", "neuer", "alle", "alles", "allen", "aller",
    "ihren", "ihrem", "ihrer", "ihres", "vom", "zum", "zur",
    "dieses", "diesem", "diesen", "dieser", "welche", "welcher",
    "welches", "welchem", "welchen", "bitte", "danke", "liebe",
    "lieber", "lieben", "heute", "morgen", "gestern",
    "the", "and", "for", "you", "your", "our", "this", "that", "with",
    "from", "are", "was", "has", "have", "not", "but", "all", "can",
    "will", "just", "new", "now", "get", "out", "off", "how", "its",
    "re", "fw", "fwd", "aw",
}

# Einzelwoerter, die nie als Spam-Keyword gelten duerfen
_ZU_ALLGEMEIN = {
    "mail", "email", "e-mail", "termin", "termine",
    "anfrage", "bestaetigen", "bestätigen", "bestätigung", "adresse",
    "konto", "rechnung", "bestellung", "zahlung", "passwort", "info",
    "uns", "ihre", "ihr", "sie", "wir", "arzt", "praxis", "dr",
    "stornierung", "absage", "erinnerung", "nachricht", "antwort",
}

def keyword_zulaessig(kw):
    """Prueft, ob ein Keyword spezifisch genug ist."""
    k = kw.strip().lower()
    if not k:
        return False
    if " " in k:
        return len(k) >= 7
    if k in SPAM_KEYWORDS:
        return True
    if k in _STOPPWOERTER or k in _ZU_ALLGEMEIN:
        return False
    return len(k) >= 5

def keyword_trifft(kw, text):
    """Trifft nur ganze Woerter, nicht Wortteile."""
    try:
        return _re.search(r"(?<![\wäöüß])" + _re.escape(kw.lower()) + r"(?![\wäöüß])", text) is not None
    except Exception as e:
        logging.error("keyword_trifft: %s", e)
        return False

def betreff_keywords_extrahieren(betreff):
    bereinigt = _re.sub(r'[^a-zA-ZäöüÄÖÜß0-9\s]', ' ', betreff.lower())
    woerter = bereinigt.split()
    relevante = [
        w for w in woerter
        if len(w) >= 3 and w not in _STOPPWOERTER and not w.isdigit()
    ]
    phrasen = []
    for i in range(len(relevante) - 1):
        phrasen.append(f"{relevante[i]} {relevante[i+1]}")
    return relevante, phrasen

# ============================================================
# CONFIG – MULTI-ACCOUNT
# ============================================================
SCHLUESSEL_DATEI = krypto.schluessel_pfad(os.path.dirname(CONFIG_DATEI))
CONFIG_WARNUNGEN = []   # Meldungen aus config_laden, werden beim Start angezeigt

def windows_standarddateien():
    laufzeit.standarddateien_anlegen(
        BASE_DIR, lambda: krypto.schluessel_erzeugen(SCHLUESSEL_DATEI))


def config_laden():
    if not os.path.exists(CONFIG_DATEI):
        return {"konten": [], "intervall": 30}
    try:
        n = krypto.config_datei_umstellen(CONFIG_DATEI, SCHLUESSEL_DATEI)
        if n:
            log_schreiben(f"🔐 {n} Passwort/Passwörter auf AES-256 umgestellt", "gruen")
    except krypto.UmstellungAbgebrochen:
        CONFIG_WARNUNGEN.append(
            "Die Passwörter konnten nicht verschlüsselt werden. "
            "config.json wurde nicht verändert. Details in fehler.log.")
        logging.error("Passwort-Umstellung abgebrochen")
    with open(CONFIG_DATEI, "r", encoding="utf-8") as f:
        d = json.load(f)
    unlesbar = krypto.config_entschluesseln(d, SCHLUESSEL_DATEI)
    if unlesbar:
        CONFIG_WARNUNGEN.append(
            f"{unlesbar} Passwort/Passwörter können nicht gelesen werden, "
            "weil die Schlüsseldatei schluessel.key fehlt oder nicht passt. "
            "Bitte die Passwörter der betroffenen Konten neu eintragen. "
            "Bis dahin werden diese Konten nicht angemeldet.")
        logging.error("%d Passwörter nicht entschlüsselbar", unlesbar)
    # Migration: altes Format (email/passwort) → neues Format (konten)
    if "email" in d and "konten" not in d:
        email = d.get("email", "")
        pw    = d.get("passwort", "")
        srv, prt = imap_server_erkennen(email)
        d = {
            "konten": [{
                "name":    email.split("@")[0] if "@" in email else "Konto 1",
                "email":   email,
                "passwort": pw,
                "server":  srv,
                "port":    prt,
                "farbe":   KONTO_FARBEN[0],
                "aktiv":   True,
            }],
            "intervall": d.get("intervall", 30),
        }
        config_speichern(d)
    return d

def config_speichern(cfg):
    try:
        d = krypto.config_verschluesseln(cfg, SCHLUESSEL_DATEI)
        krypto.schreiben_atomar(CONFIG_DATEI,
                                 json.dumps(d, ensure_ascii=False, indent=2))
        return True
    except Exception as e:
        logging.error("config_speichern: %s", type(e).__name__)
        log_schreiben(f"❌ Konfiguration konnte nicht gespeichert werden ({type(e).__name__})", "rot")
        return False

def regeln_laden():
    if os.path.exists(REGELN_DATEI):
        with open(REGELN_DATEI, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"absender": [], "domains": list(SPAM_DOMAINS),
            "keywords": list(SPAM_KEYWORDS)}

def regeln_bereinigen(r):
    """Entfernt zu allgemeine Keywords. Gibt die entfernten zurueck."""
    alt = r.get("keywords", [])
    neu = [k for k in alt if keyword_zulaessig(k)]
    weg = [k for k in alt if not keyword_zulaessig(k)]
    if weg:
        r["keywords"] = neu
        try:
            regeln_speichern(r)
        except Exception as e:
            logging.error("regeln_bereinigen: %s", e)
    return weg

def regeln_speichern(r):
    with open(REGELN_DATEI, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)

def whitelist_laden():
    if os.path.exists(WHITELIST_DATEI):
        with open(WHITELIST_DATEI, "r", encoding="utf-8") as f:
            w = json.load(f)
        w.setdefault("eintraege", [])
        return w
    return {"eintraege": []}

def whitelist_speichern(w):
    with open(WHITELIST_DATEI, "w", encoding="utf-8") as f:
        json.dump(w, f, ensure_ascii=False, indent=2)

# ============================================================
# LOGGING
# ============================================================
_log_eintraege = []
_statistik = {
    "letzter_scan_total": 0,
    "letzter_scan_spam": 0,
    "letzter_scan_unbekannt": 0,
    "letzter_scan_whitelist": 0,
}

_zaehler = None   # hilfen.Zaehler, wird beim Start der App angelegt

def zaehler_addieren(n):
    if _zaehler is not None:
        try: _zaehler.addieren(n)
        except Exception as e: logging.error("zaehler_addieren: %s", type(e).__name__)

def log_schreiben(text, farbe="weiss"):
    with kern.protokoll_sperre:
        zeit = datetime.now().strftime("%d.%m %H:%M:%S")
        _log_eintraege.append((zeit, text, farbe))
        if len(_log_eintraege) > 500:
            _log_eintraege.pop(0)
        try:
            with open(LOG_DATEI, "a", encoding="utf-8") as f:
                f.write(f"[{zeit}] {text}\n")
        except Exception:
            pass

# ============================================================
# SPAM & WHITELIST
# ============================================================
def decode_wert(wert):
    if not wert: return ""
    try:
        teile = email_lib.header.decode_header(wert)
    except Exception:
        return str(wert)
    out = ""
    for teil, enc in teile:
        if isinstance(teil, bytes):
            try:
                out += teil.decode(enc or "utf-8", errors="ignore")
            except (LookupError, UnicodeDecodeError):
                out += teil.decode("utf-8", errors="ignore")
        else:
            out += str(teil)
    return out

def ist_whitelisted(absender, whitelist):
    a = absender.lower()
    for e in whitelist.get("eintraege", []):
        if e.lower() in a: return True
    return False

def ist_spam(betreff, absender, regeln):
    b = betreff.lower(); a = absender.lower()
    for ab in regeln.get("absender", []):
        if ab.lower() in a: return True, "Gelernter Absender"
    for d in regeln.get("domains", []):
        if d.lower() in a: return True, "Spam-Domain"
    for kw in regeln.get("keywords", []):
        if not keyword_zulaessig(kw): continue
        if keyword_trifft(kw, b): return True, f"Keyword: '{kw}'"
    return False, ""

# ============================================================
# PERSISTENTE IMAP-VERBINDUNG (pro Konto)
# ============================================================
class IMAPVerbindung:
    def __init__(self, server, port=993):
        self._server = server
        self._port   = port
        self._mail   = None
        self._lock   = threading.Lock()
        self._adr    = ""
        self._pw     = ""
        self._papierkorb = None

    def verbinden(self, adr, pw):
        with self._lock:
            self._adr = adr
            self._pw  = pw
            self._einloggen()

    def _einloggen(self):
        try:
            if self._mail:
                try: self._mail.logout()
                except Exception: pass
            self._mail = imaplib.IMAP4_SSL(self._server, self._port)
            self._mail.login(self._adr, self._pw)
            log_schreiben(f"🔌 {self._adr} eingeloggt", "gruen")
        except Exception as e:
            self._mail = None
            log_schreiben(f"❌ {self._adr} Login-Fehler: {e}", "rot")
            raise

    def _ordner_lesen(self):
        """Liefert (Attribute, Name, Trennzeichen) aller Ordner oder None bei Fehler."""
        try:
            _, zeilen = self._mail.list()
        except Exception as e:
            logging.error("LIST fehlgeschlagen: %s", e)
            return None
        ordner = []
        for z in zeilen or []:
            if not z:
                continue
            literal = None
            if isinstance(z, tuple):
                z, literal = z[0], z[1].decode("utf-8", errors="ignore")
            t = z.decode("utf-8", errors="ignore")
            m = _re.match(r'\((?P<flags>[^)]*)\)\s+(?P<trenner>"[^"]*"|NIL)\s+(?P<name>.+)$', t)
            if not m:
                continue
            name = literal if literal is not None else m.group("name").strip()
            if literal is None and name.startswith('"') and name.endswith('"'):
                name = name[1:-1]
            trenner = m.group("trenner").strip('"')
            ordner.append((m.group("flags").lower(), name, "" if trenner == "NIL" else trenner))
        return ordner

    def _papierkorb_finden(self):
        """Sucht den Papierkorb-Ordner des Servers."""
        if self._papierkorb:
            return self._papierkorb
        liste = self._ordner_lesen()
        if liste is None:
            return None
        ordner = [(flags, name) for flags, name, _ in liste]
        for flags, name in ordner:
            if "\\trash" in flags:
                self._papierkorb = name
                return name
        kandidaten = ["papierkorb", "trash", "deleted items", "deleted messages",
                      "gel&apy-schte elemente", "inbox.trash", "inbox.papierkorb",
                      "[gmail]/papierkorb", "[gmail]/trash"]
        for k in kandidaten:
            for _, name in ordner:
                if name.lower() == k:
                    self._papierkorb = name
                    return name
        return None

    def _in_papierkorb(self, uids):
        """Verschiebt Mails per UID in den Papierkorb. Nie endgueltig loeschen.

        Der Posteingang muss bereits gewaehlt und die UIDVALIDITY geprueft sein."""
        if not uids:
            return 0
        koennen = self._verschiebbar(uids)
        vorher = self._vorhandene(uids)
        if not vorher:
            return 0
        ziel = self._papierkorb_finden()
        if not ziel:
            log_schreiben(f"⚠ {self._adr}: Kein Papierkorb gefunden – nichts gelöscht", "gold")
            logging.error("Kein Papierkorb fuer %s", self._adr)
            return 0
        anzahl = self._verschieben(vorher, ziel, koennen)
        zaehler_addieren(anzahl)
        return anzahl

    def _verschiebbar(self, uids):
        """Prueft die UIDs und ob der Server einzelne Mails sicher verschieben kann."""
        if not all(u and u.isdigit() for u in uids):
            raise RuntimeError("Die Mails sind nicht eindeutig erkennbar. Bitte neu laden.")
        typ, daten = self._mail.capability()
        koennen = daten[-1].decode("ascii", errors="ignore").upper().split() if typ == "OK" else []
        if "MOVE" not in koennen and "UIDPLUS" not in koennen:
            raise RuntimeError("Der Server kann einzelne Mails nicht sicher verschieben. "
                               "Alle Mails bleiben im Posteingang.")
        return koennen

    def _verschieben(self, uids, ordner, koennen):
        """Liefert, wie viele Mails den Posteingang wirklich verlassen haben."""
        menge = ",".join(uids)
        if "MOVE" in koennen:
            typ, _ = self._mail.uid("MOVE", menge, self._zitiert(ordner))
            if typ != "OK":
                raise RuntimeError(f"Der Server hat das Verschieben nach „{ordner}“ abgelehnt.")
        else:
            self._kopieren_und_entfernen(menge, ordner)
        return len(uids) - len(self._vorhandene(uids))

    def _sicher(self):
        if not self._mail:
            self._einloggen(); return
        try:
            self._mail.noop()
        except Exception:
            log_schreiben(f"🔄 {self._adr} – Verbindung wird wiederhergestellt…", "gold")
            self._einloggen()

    def aufraeumen(self, regeln, whitelist):
        with self._lock:
            self._sicher()
            self._inbox_waehlen()
            if self._uidvalidity_gewaehlt is None:
                raise RuntimeError("Der Server nennt keine UIDVALIDITY. Nichts gelöscht.")
            ids = self._alle_uids()
            log_schreiben(f"📬 {self._adr}: {len(ids)} E-Mails", "grau")
            geloescht = wl_count = unbekannt = 0
            spam_ids = []
            for uid in ids:
                kopf = self._kopf_laden(uid)
                if kopf is None:
                    continue
                msg  = email_lib.message_from_bytes(kopf)
                subj = decode_wert(msg.get("Subject", ""))
                frm  = decode_wert(msg.get("From", ""))
                if ist_whitelisted(frm, whitelist):
                    wl_count += 1; continue
                spam, grund = ist_spam(subj, frm, regeln)
                if spam:
                    spam_ids.append(uid)
                    log_schreiben(f"🗑  {frm[:40]} | {subj[:35]} [{grund}]", "rot")
                else:
                    unbekannt += 1
            geloescht = self._in_papierkorb(spam_ids)
            _statistik["letzter_scan_total"]     = len(ids)
            _statistik["letzter_scan_spam"]      = geloescht
            _statistik["letzter_scan_whitelist"] = wl_count
            _statistik["letzter_scan_unbekannt"] = unbekannt
            if geloescht == 0:
                log_schreiben(f"✅ {self._adr}: Postfach sauber", "gruen")
            else:
                log_schreiben(f"✅ {self._adr}: {geloescht} Mails in den Papierkorb", "gruen")
            return geloescht, len(ids)

    @staticmethod
    def _zitiert(name):
        return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _inbox_waehlen(self, uidvalidity=None, nur_lesen=False):
        typ, _ = self._mail.select("INBOX", readonly=nur_lesen)
        if typ != "OK":
            raise RuntimeError("Der Posteingang konnte nicht geöffnet werden.")
        self._uidvalidity_gewaehlt = self._uidvalidity()
        if uidvalidity is not None and self._uidvalidity_gewaehlt != uidvalidity:
            raise RuntimeError("Das Postfach hat sich geändert. Bitte neu laden.")

    def _uidvalidity(self):
        _, werte = self._mail.response("UIDVALIDITY")
        return werte[-1] if werte and werte[-1] else None

    @staticmethod
    def _uidvalidity_verlangen(uidvalidity):
        if uidvalidity is None:
            raise RuntimeError("Die Mails sind nicht eindeutig erkennbar. Bitte neu laden.")

    def _alle_uids(self):
        typ, daten = self._mail.uid("SEARCH", "ALL")
        if typ != "OK":
            raise RuntimeError("Die Mails im Posteingang konnten nicht gelesen werden.")
        return [u.decode() for u in (daten[0] or b"").split()]

    def _kopf_laden(self, uid):
        """Kopfzeilen einer Mail; None, wenn sie inzwischen verschwunden ist."""
        typ, daten = self._mail.uid("FETCH", uid, "(BODY.PEEK[HEADER])")
        if typ != "OK":
            raise RuntimeError("Die Mails im Posteingang konnten nicht gelesen werden.")
        return next((t[1] for t in daten or [] if isinstance(t, tuple)), None)

    def _vorhandene(self, uids):
        typ, daten = self._mail.uid("SEARCH", "UID", ",".join(uids))
        if typ != "OK":
            raise RuntimeError("Die Mails konnten im Posteingang nicht geprüft werden.")
        gefunden = {u.decode() for u in (daten[0] or b"").split()}
        return [u for u in uids if u in gefunden]

    def _archiv_finden(self):
        """Ordner mit \\Archive, sonst Archive/Archiv, sonst wird Archiv angelegt."""
        ordner = self._ordner_lesen()
        if ordner is None:
            raise RuntimeError("Die Ordnerliste konnte nicht gelesen werden.")
        brauchbar = [(flags.split(), name) for flags, name, _ in ordner
                     if name.lower() != "inbox" and "\\noselect" not in flags.split()]
        for flags, name in brauchbar:
            if "\\archive" in flags:
                return name
        for gesucht in ("archive", "archiv", "inbox.archive", "inbox.archiv",
                        "inbox/archive", "inbox/archiv"):
            for _, name in brauchbar:
                if name.lower() == gesucht:
                    return name
        trenner = next((t for _, name, t in ordner if name.lower() == "inbox" and t), ".")
        # Manche Server erlauben neue Ordner nur unterhalb des Posteingangs.
        for name in ("Archiv", f"INBOX{trenner}Archiv"):
            typ, _ = self._mail.create(self._zitiert(name))
            if typ == "OK":
                try:
                    self._mail.subscribe(self._zitiert(name))
                except Exception as e:
                    logging.warning("Archivordner nicht abonniert (%s)", type(e).__name__)
                return name
        raise RuntimeError("Es gibt keinen Archivordner, und er konnte nicht angelegt werden.")

    def archivieren(self, uids, uidvalidity=None):
        """Verschiebt Mails ins Archiv und liefert (Anzahl, Ordner). Loescht nie endgueltig."""
        if not uids:
            return 0, ""
        self._uidvalidity_verlangen(uidvalidity)
        with self._lock:
            self._sicher()
            self._inbox_waehlen(uidvalidity)
            koennen = self._verschiebbar(uids)
            vorher = self._vorhandene(uids)
            if not vorher:
                raise RuntimeError("Die Mails sind nicht mehr im Posteingang. Bitte neu laden.")
            ordner = self._archiv_finden()
            anzahl = self._verschieben(vorher, ordner, koennen)
            if not anzahl:
                raise RuntimeError("Es wurde keine Mail verschoben.")
            log_schreiben(f"📦 {self._adr}: {anzahl} Mails archiviert", "blau")
            return anzahl, ordner

    def _kopieren_und_entfernen(self, menge, ordner):
        typ, _ = self._mail.uid("COPY", menge, self._zitiert(ordner))
        if typ != "OK":
            raise RuntimeError(f"Das Kopieren nach „{ordner}“ ist fehlgeschlagen.")
        entfernt = False
        try:
            typ, _ = self._mail.uid("STORE", menge, "+FLAGS.SILENT", "(\\Deleted)")
            if typ == "OK":
                # UID EXPUNGE trifft nur diese Mails.
                typ, _ = self._mail.uid("EXPUNGE", menge)
                entfernt = typ == "OK"
        finally:
            if not entfernt:
                try:
                    self._mail.uid("STORE", menge, "-FLAGS.SILENT", "(\\Deleted)")
                except Exception as e:
                    logging.error("Loeschmarke nicht zurueckgenommen (%s)", type(e).__name__)
        if not entfernt:
            raise RuntimeError("Die Mails wurden kopiert, bleiben aber auch im Posteingang.")

    def mail_lesen(self, uid, uidvalidity=None):
        """Laedt eine Mail nur lesend; sie bleibt ungelesen."""
        if not uid or not uid.isdigit():
            raise RuntimeError("Die Mail ist nicht eindeutig erkennbar. Bitte neu laden.")
        self._uidvalidity_verlangen(uidvalidity)
        with self._lock:
            self._sicher()
            self._inbox_waehlen(uidvalidity, nur_lesen=True)
            typ, daten = self._mail.uid("FETCH", uid, "(BODY.PEEK[])")
            if typ == "OK":
                for teil in daten or []:
                    if isinstance(teil, tuple):
                        return teil[1]
            raise RuntimeError("Die Mail konnte nicht geladen werden. Bitte neu laden.")

    def mails_laden(self):
        with self._lock:
            self._sicher()
            self._inbox_waehlen()
            uidvalidity = self._uidvalidity_gewaehlt
            mails = []
            for uid in self._alle_uids():
                kopf = self._kopf_laden(uid)
                if kopf is None:
                    continue
                msg = email_lib.message_from_bytes(kopf)
                mails.append({
                    "uid":      uid,
                    "uidvalidity": uidvalidity,
                    "betreff":  decode_wert(msg.get("Subject", "")) or "(kein Betreff)",
                    "absender": decode_wert(msg.get("From", ""))    or "(unbekannt)",
                    "datum":    decode_wert(msg.get("Date", ""))[:16],
                })
            return mails

    def loeschen(self, uids, uidvalidity):
        if not uids:
            return 0
        self._uidvalidity_verlangen(uidvalidity)
        with self._lock:
            self._sicher()
            self._inbox_waehlen(uidvalidity)
            return self._in_papierkorb(uids)

    def trennen(self):
        with self._lock:
            if self._mail:
                try: self._mail.logout()
                except Exception: pass
                self._mail = None
                log_schreiben(f"🔌 {self._adr} getrennt", "grau")

# ============================================================
# SPAM-LISTE DOWNLOAD
# ============================================================
def spam_liste_laden(regeln, status_fn=None):
    return kern.spam_liste_laden(regeln, regeln_speichern, log_schreiben, status_fn)


# ============================================================
# TRAY ICON
# ============================================================
SYMBOL_GOLD = "#ffd166"
SYMBOL_DUNKEL = "#0a0f14"
SYMBOL_SCHRIFTEN = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
)

def icon_bild():
    """Grosses dunkles S auf goldener Scheibe, wie das A der Assistenz (256 Punkt)."""
    from PIL import Image, ImageDraw, ImageFont
    g = 256
    img = Image.new("RGBA", (g, g), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([4, 4, g - 4, g - 4], fill=SYMBOL_GOLD)
    font = None
    for pfad in SYMBOL_SCHRIFTEN:
        try:
            font = ImageFont.truetype(pfad, int(g * 0.74))
            break
        except OSError:
            continue
    if font is None:
        logging.error("Symbol: keine Schrift gefunden, Standardschrift")
        font = ImageFont.load_default()
    d.text((g / 2, g / 2), "S", font=font, fill=SYMBOL_DUNKEL, anchor="mm")
    return img

# ============================================================
# HILFSFUNKTIONEN
# ============================================================
def hg_button(parent, text, bg_farbe, fg_farbe="#000", command=None, font=None):
    btn = tk.Button(parent, text=text, font=font or F_BTN,
                     bg=bg_farbe, fg=fg_farbe,
                     activebackground=bg_farbe, activeforeground=fg_farbe,
                     relief="flat", padx=8, pady=4, cursor="hand2",
                     borderwidth=0, highlightthickness=2,
                     highlightbackground=GOLD, highlightcolor=WEISS,
                     command=command)
    _button_tastatur(btn)
    return btn

# ============================================================
# PROTOKOLL-FENSTER
# ============================================================
class ProtokolFenster(_Toplevel):
    def __init__(self, parent, pruef_callback):
        super().__init__(parent)
        self.title("Protokoll")
        self.geometry("1000x700")
        self.minsize(700, 500)
        self.configure(bg=BG)
        self.lift(); self.focus_force()
        self.pruef_callback = pruef_callback
        self._build(); self._aktualisieren(); self._refresh()
        zoom_aktivieren(self)

    def _build(self):
        tk.Label(self, text="📄  Protokoll",
                 font=FT, bg=BG, fg=GOLD).pack(pady=(18, 4))
        tk.Label(self, text="Strg+Mausrad = Zoom",
                 font=FM, bg=BG, fg=GRAU).pack()
        leg = tk.Frame(self, bg=BG)
        leg.pack(pady=(4, 8))
        for txt, farbe in [("● Gelöscht", ROT), ("● Whitelist", BLAU),
                           ("● Sauber", GRUEN), ("● System", GOLD)]:
            tk.Label(leg, text=txt, font=FM, bg=BG, fg=farbe).pack(side="left", padx=10)
        stats_frame = tk.Frame(self, bg=BG2, pady=12)
        stats_frame.pack(side="bottom", fill="x")
        def stat_box(parent, label, farbe):
            f = tk.Frame(parent, bg=BG3, padx=10, pady=6)
            f.pack(side="left", expand=True, fill="x", padx=6)
            tk.Label(f, text=label, font=FM, bg=BG3, fg=WEISS).pack()
            lbl = tk.Label(f, text="–", font=("Segoe UI", 16, "bold"), bg=BG3, fg=farbe)
            lbl.pack(); return lbl
        inner = tk.Frame(stats_frame, bg=BG2)
        inner.pack(padx=12)
        self.lbl_gesamt    = stat_box(inner, "Gesamt", WEISS)
        self.lbl_geloescht = stat_box(inner, "Gelöscht", ROT)
        self.lbl_whitelist = stat_box(inner, "Whitelist", GRUEN)
        self.lbl_unbekannt = stat_box(inner, "Unbekannt", ORANGE)
        self.lbl_total_del = stat_box(inner, "Gelöscht gesamt", GOLD)
        bf = tk.Frame(self, bg=BG)
        bf.pack(side="bottom", pady=10)
        hg_button(bf, "▶  Jetzt prüfen", GRUEN,
                  command=self._jetzt_pruefen).pack(side="left", padx=6)
        hg_button(bf, "↺  Aktualisieren", GOLD,
                  command=self._aktualisieren).pack(side="left", padx=6)
        hg_button(bf, "🗑  Leeren", ROT, fg_farbe=WEISS,
                  command=self._leeren).pack(side="left", padx=6)
        hg_button(bf, "✖  Schließen", BG3, fg_farbe=WEISS,
                  command=self.destroy).pack(side="left", padx=6)
        self.log_box = scrolledtext.ScrolledText(
            self, font=FL, bg="#0d0d1a", fg=WEISS,
            insertbackground=GOLD, relief="flat",
            state="disabled", wrap="word", padx=12, pady=8)
        self.log_box.pack(fill="both", expand=True, padx=18, pady=(8, 0))
        for tag, farbe in [("rot", ROT), ("gruen", GRUEN), ("gold", GOLD),
                           ("grau", GRAU), ("weiss", WEISS), ("blau", BLAU)]:
            self.log_box.tag_config(tag, foreground=farbe, font=FL)

    def _stats_aktualisieren(self):
        self.lbl_gesamt.config(   text=str(_statistik["letzter_scan_total"]))
        self.lbl_geloescht.config(text=str(_statistik["letzter_scan_spam"]))
        self.lbl_whitelist.config(text=str(_statistik["letzter_scan_whitelist"]))
        self.lbl_unbekannt.config(text=str(_statistik["letzter_scan_unbekannt"]))
        self.lbl_total_del.config(text=str(_zaehler.gesamt()))

    def _jetzt_pruefen(self):
        self.pruef_callback()
        log_schreiben("▶ Manuelle Prüfung angestoßen…", "gold")
        self._aktualisieren()

    def _aktualisieren(self):
        self.log_box.config(state="normal")
        self.log_box.delete("1.0", "end")
        if not _log_eintraege:
            self.log_box.insert("end", "Noch keine Einträge.\n", "grau")
        for zeit, text, farbe in _log_eintraege:
            self.log_box.insert("end", f"[{zeit}]  {text}\n", farbe)
        self.log_box.see("end")
        self.log_box.config(state="disabled")
        self._stats_aktualisieren()

    def _leeren(self):
        try:
            kern.protokoll_leeren(LOG_DATEI, _log_eintraege)
        except OSError:
            pass
        self._aktualisieren()

    def _refresh(self):
        if self.winfo_exists():
            self._aktualisieren()
            self.after(3000, self._refresh)

# ============================================================
# WHITELIST-FENSTER
# ============================================================
class WhitelistFenster(_Toplevel):
    def __init__(self, parent, whitelist):
        super().__init__(parent)
        self.title("Whitelist – immer durchlassen")
        self.geometry("700x620")
        self.minsize(550, 450)
        self.configure(bg=BG)
        self.lift(); self.focus_force()
        self.whitelist = whitelist
        self._build()
        zoom_aktivieren(self)

    def _build(self):
        tk.Label(self, text="✅  Whitelist", font=FT, bg=BG, fg=GRUEN).pack(pady=(20, 4))
        tk.Label(self, text="Diese Absender werden NIE gelöscht.\nStrg+Mausrad = Zoom",
                 font=FM, bg=BG, fg=GRAU, justify="center").pack(pady=(0, 12))
        ef = tk.Frame(self, bg=BG)
        ef.pack(fill="x", padx=24, pady=(0, 8))
        tk.Label(ef, text="Neuer Eintrag:", font=FM, bg=BG, fg=WEISS).pack(side="left", padx=(0, 8))
        self.eingabe = tk.Entry(ef, font=FG, bg=BG3, fg=WEISS,
                                insertbackground=GOLD, relief="flat",
                                highlightthickness=2, highlightbackground=GRAU,
                                highlightcolor=GRUEN)
        self.eingabe.pack(side="left", fill="x", expand=True, ipady=5)
        hg_button(ef, "➕ Hinzufügen", GRUEN, command=self._hinzufuegen).pack(side="left", padx=(10, 0))
        self.eingabe.bind("<Return>", lambda e: self._hinzufuegen())
        bf = tk.Frame(self, bg=BG)
        bf.pack(side="bottom", pady=10)
        hg_button(bf, "🗑  Markierten entfernen", ROT, fg_farbe=WEISS,
                  command=self._entfernen).pack(side="left", padx=6)
        hg_button(bf, "✖  Schließen", BG3, fg_farbe=WEISS,
                  command=self.destroy).pack(side="left", padx=6)
        tk.Label(self, text="Aktuelle Einträge:", font=FM, bg=BG, fg=GRAU).pack(anchor="w", padx=24, pady=(6, 4))
        lf = tk.Frame(self, bg=BG2, highlightthickness=2, highlightbackground=GRUEN)
        lf.pack(fill="both", expand=True, padx=24)
        self.listbox = tk.Listbox(lf, font=FG, bg=BG2, fg=GRUEN,
                                  selectbackground=GRUEN, selectforeground="#000",
                                  relief="flat", activestyle="none", highlightthickness=0)
        sb = tk.Scrollbar(lf, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.listbox.pack(fill="both", expand=True, padx=4, pady=4)
        self._liste_laden()

    def _liste_laden(self):
        self.listbox.delete(0, "end")
        self.angezeigt = kern.eintraege(self.whitelist, "eintraege")
        for e in self.angezeigt:
            self.listbox.insert("end", f"  ✅  {e}")

    def _hinzufuegen(self):
        kern.eintrag_aendern(self.whitelist, "eintraege", self.eingabe.get(), False,
                             whitelist_speichern, log_schreiben, keyword_zulaessig)
        self.eingabe.delete(0, "end")
        self._liste_laden()

    def _entfernen(self):
        sel = self.listbox.curselection()
        if sel:
            kern.eintrag_aendern(self.whitelist, "eintraege", self.angezeigt[sel[0]], True,
                                 whitelist_speichern, log_schreiben, keyword_zulaessig)
            self._liste_laden()

# ============================================================
# KEYWORD-FENSTER
# ============================================================
class KeywordFenster(_Toplevel):
    def __init__(self, parent, regeln):
        super().__init__(parent)
        self.title("Keywords – Spam-Wörter verwalten")
        self.geometry("700x640")
        self.minsize(550, 450)
        self.configure(bg=BG)
        self.lift(); self.focus_force()
        self.regeln = regeln
        self._build()
        zoom_aktivieren(self)

    def _build(self):
        tk.Label(self, text="🔑  Spam-Keywords", font=FT, bg=BG, fg=GOLD).pack(pady=(20, 4))
        tk.Label(self, text="Enthält ein Betreff eines dieser Wörter → sofort gelöscht.\nStrg+Mausrad = Zoom",
                 font=FM, bg=BG, fg=GRAU, justify="center").pack(pady=(0, 12))
        ef = tk.Frame(self, bg=BG)
        ef.pack(fill="x", padx=24, pady=(0, 8))
        tk.Label(ef, text="Neues Keyword:", font=FM, bg=BG, fg=WEISS).pack(side="left", padx=(0, 8))
        self.eingabe = tk.Entry(ef, font=FG, bg=BG3, fg=WEISS,
                                insertbackground=GOLD, relief="flat",
                                highlightthickness=2, highlightbackground=GRAU,
                                highlightcolor=GOLD)
        self.eingabe.pack(side="left", fill="x", expand=True, ipady=5)
        hg_button(ef, "➕ Hinzufügen", GOLD, command=self._hinzufuegen).pack(side="left", padx=(10, 0))
        self.eingabe.bind("<Return>", lambda e: self._hinzufuegen())
        bf = tk.Frame(self, bg=BG)
        bf.pack(side="bottom", pady=10)
        hg_button(bf, "🗑  Markiertes entfernen", ROT, fg_farbe=WEISS,
                  command=self._entfernen).pack(side="left", padx=6)
        hg_button(bf, "✖  Schließen", BG3, fg_farbe=WEISS,
                  command=self.destroy).pack(side="left", padx=6)
        tk.Label(self, text="Aktuelle Keywords:", font=FM, bg=BG, fg=GRAU).pack(anchor="w", padx=24, pady=(6, 4))
        lf = tk.Frame(self, bg=BG2, highlightthickness=2, highlightbackground=GOLD)
        lf.pack(fill="both", expand=True, padx=24)
        self.listbox = tk.Listbox(lf, font=FG, bg=BG2, fg=GOLD,
                                  selectbackground=GOLD, selectforeground="#000",
                                  relief="flat", activestyle="none", highlightthickness=0)
        sb = tk.Scrollbar(lf, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.listbox.pack(fill="both", expand=True, padx=4, pady=4)
        self._liste_laden()

    def _liste_laden(self):
        self.listbox.delete(0, "end")
        self.angezeigt = kern.eintraege(self.regeln, "keywords")
        for kw in self.angezeigt:
            self.listbox.insert("end", f"  🔑  {kw}")

    def _hinzufuegen(self):
        try:
            kern.eintrag_aendern(self.regeln, "keywords", self.eingabe.get(), False,
                                 regeln_speichern, log_schreiben, keyword_zulaessig)
        except ValueError as fehler:
            messagebox.showwarning("Zu allgemein", str(fehler))
            return
        self.eingabe.delete(0, "end")
        self._liste_laden()

    def _entfernen(self):
        sel = self.listbox.curselection()
        if sel:
            kern.eintrag_aendern(self.regeln, "keywords", self.angezeigt[sel[0]], True,
                                 regeln_speichern, log_schreiben, keyword_zulaessig)
            self._liste_laden()

# ============================================================
# KONTO-FENSTER (Hinzufügen / Bearbeiten)
# ============================================================
class KontoFenster(_Toplevel):
    def __init__(self, parent, konto=None, on_save=None, farbe_idx=0):
        super().__init__(parent)
        self.title("Konto bearbeiten" if konto else "Neues Konto")
        self.geometry("580x500")
        self.configure(bg=BG)
        self.lift(); self.focus_force()
        self.on_save  = on_save
        self._konto   = konto or {}
        self._farbe_idx = farbe_idx
        self._build()
        zoom_aktivieren(self)

    def _build(self):
        tk.Label(self, text="✉  Konto einrichten",
                 font=FT, bg=BG, fg=GOLD).pack(pady=(20, 6))

        card = tk.Frame(self, bg=BG2, padx=18, pady=14)
        card.pack(fill="x", padx=18, pady=8)
        card.columnconfigure(1, weight=1)

        def lbl(t, r):
            tk.Label(card, text=t, font=FG, bg=BG2, fg=WEISS, anchor="w"
                     ).grid(row=r, column=0, sticky="w", pady=5)
        def ent(r, show=None):
            e = tk.Entry(card, font=FG, bg=BG3, fg=WEISS,
                         insertbackground=GOLD, relief="flat", show=show,
                         highlightthickness=2, highlightbackground=GRAU,
                         highlightcolor=GOLD)
            e.grid(row=r, column=1, sticky="ew", padx=(10,0), pady=5, ipady=5)
            return e

        lbl("Name:", 0);      self.e_name   = ent(0)
        self.e_name.insert(0, self._konto.get("name", ""))
        lbl("E-Mail:", 1);    self.e_email  = ent(1)
        self.e_email.insert(0, self._konto.get("email", ""))
        lbl("Passwort:", 2)
        pw_frame = tk.Frame(card, bg=BG3)
        pw_frame.grid(row=2, column=1, sticky="ew", padx=(14,0), pady=8)
        self.e_pw = tk.Entry(pw_frame, font=FG, bg=BG3, fg=WEISS,
                             insertbackground=GOLD, relief="flat", show="●",
                             highlightthickness=2, highlightbackground=GRAU,
                             highlightcolor=GOLD)
        self.e_pw.pack(side="left", fill="x", expand=True, ipady=5)
        self._pw_sichtbar = False
        def _toggle_pw():
            self._pw_sichtbar = not self._pw_sichtbar
            self.e_pw.config(show="" if self._pw_sichtbar else "●")
            btn_pw.config(text="🙈" if self._pw_sichtbar else "👁")
        btn_pw = tk.Button(pw_frame, text="👁", font=("Segoe UI", 10),
                           bg=BG3, fg=GOLD, relief="flat", cursor="hand2",
                           activebackground=BG3, activeforeground=WEISS,
                           borderwidth=0, command=_toggle_pw, padx=6, pady=4)
        btn_pw.pack(side="right")
        self.e_pw.insert(0, self._konto.get("passwort", ""))

        # Server (Auto oder manuell)
        lbl("IMAP-Server:", 3)
        srv_frame = tk.Frame(card, bg=BG2)
        srv_frame.grid(row=3, column=1, sticky="ew", padx=(14,0), pady=8)
        self.auto_var = tk.BooleanVar(value=not self._konto.get("server",""))
        tk.Checkbutton(srv_frame, text="Auto-Erkennung",
                       variable=self.auto_var, bg=BG2, fg=GRUEN,
                       selectcolor=BG3, activebackground=BG2,
                       font=FM, command=self._auto_toggle).pack(side="left")
        self.e_srv = tk.Entry(srv_frame, font=FM, bg=BG3, fg=WEISS,
                              insertbackground=GOLD, relief="flat",
                              highlightthickness=2, highlightbackground=GRAU,
                              width=22)
        self.e_srv.pack(side="left", padx=(10,0), ipady=6)
        self.e_srv.insert(0, self._konto.get("server", ""))

        lbl("Port:", 4)
        self.e_port = tk.Entry(card, font=FG, bg=BG3, fg=WEISS,
                               insertbackground=GOLD, relief="flat",
                               highlightthickness=2, highlightbackground=GRAU,
                               width=8)
        self.e_port.grid(row=4, column=1, sticky="w", padx=(10,0), pady=5, ipady=5)
        self.e_port.insert(0, str(self._konto.get("port", 993)))

        # Farbe
        lbl("Farbe:", 5)
        cf = tk.Frame(card, bg=BG2)
        cf.grid(row=5, column=1, sticky="w", padx=(14,0), pady=8)
        self._farbe = tk.StringVar(value=self._konto.get("farbe", KONTO_FARBEN[self._farbe_idx]))
        self._farbe_btn = tk.Button(cf, bg=self._farbe.get(), width=4, relief="flat",
                                    cursor="hand2", command=self._farbe_wechseln)
        self._farbe_btn.pack(side="left")
        tk.Label(cf, text="  (klicken zum Wechseln)", font=FM, bg=BG2, fg=GRAU).pack(side="left")

        self._aktiv = tk.BooleanVar(value=self._konto.get("aktiv", True))
        tk.Checkbutton(self, text="Konto aktiv (wird automatisch überwacht)",
                       variable=self._aktiv, bg=BG, fg=GRUEN,
                       selectcolor=BG3, activebackground=BG, font=FM).pack(pady=6)

        bf = tk.Frame(self, bg=BG)
        bf.pack(pady=16)
        hg_button(bf, "💾  Speichern", GRUEN, command=self._speichern).pack(side="left", padx=8)
        hg_button(bf, "✖  Abbrechen", BG3, fg_farbe=WEISS, command=self.destroy).pack(side="left", padx=8)

        self._auto_toggle()

    def _auto_toggle(self):
        if self.auto_var.get():
            self.e_srv.config(state="disabled")
        else:
            self.e_srv.config(state="normal")

    def _farbe_wechseln(self):
        cur = self._farbe.get()
        idx = KONTO_FARBEN.index(cur) if cur in KONTO_FARBEN else 0
        nxt = KONTO_FARBEN[(idx+1) % len(KONTO_FARBEN)]
        self._farbe.set(nxt)
        self._farbe_btn.config(bg=nxt)

    def _speichern(self):
        try:
            konto = konto_aus_feldern(
                self.e_name.get(), self.e_email.get(), self.e_pw.get(), self.auto_var.get(),
                self.e_srv.get(), self.e_port.get(), self._farbe.get(), self._aktiv.get(),
                imap_server_erkennen)
        except ValueError as fehler:
            messagebox.showerror("Fehler", str(fehler), parent=self)
            return
        if self.on_save and self.on_save(konto) is False:
            messagebox.showerror("Fehler", "Konto konnte nicht gespeichert werden.", parent=self)
            return
        self.destroy()

# ============================================================
# EINSTELLUNGEN-FENSTER
# ============================================================
class EinstellungenFenster(_Toplevel):
    def __init__(self, parent, cfg, on_save, beenden_fragen=None):
        super().__init__(parent)
        self.title("Einstellungen – Konten verwalten")
        self.geometry("800x620")
        self.minsize(650, 500)
        self.configure(bg=BG)
        self.lift(); self.focus_force()
        self.cfg     = cfg
        self.on_save = on_save
        self.beenden_fragen = beenden_fragen or (lambda: None)
        self._build()
        self._liste_laden()
        zoom_aktivieren(self)

    def _build(self):
        tk.Label(self, text="⚙  E-Mail Konten",
                 font=FT, bg=BG, fg=GOLD).pack(pady=(20, 4))
        tk.Label(self, text=f"📁 {BASE_DIR}", font=FM, bg=BG, fg=GRAU).pack()

        # Intervall
        ivf = tk.Frame(self, bg=BG2, padx=20, pady=12)
        ivf.pack(fill="x", padx=24, pady=(10, 4))
        tk.Label(ivf, text="Auto-Prüf-Intervall:", font=FG, bg=BG2, fg=WEISS).pack(side="left")
        self.iv = tk.IntVar(value=self.cfg.get("intervall", 30))
        tk.Spinbox(ivf, from_=1, to=1440, textvariable=self.iv,
                   font=FG, bg=BG3, fg=GOLD, buttonbackground=BG3,
                   relief="flat", width=5, justify="center").pack(side="left", padx=10)
        tk.Label(ivf, text="Minuten", font=FG, bg=BG2, fg=WEISS).pack(side="left")

        # Konto-Liste
        tk.Label(self, text="Konten:", font=FB, bg=BG, fg=WEISS).pack(anchor="w", padx=24, pady=(8,2))

        lf = tk.Frame(self, bg=BG2, highlightthickness=2, highlightbackground=GOLD)
        lf.pack(fill="both", expand=True, padx=24)
        self.listbox = tk.Listbox(lf, font=FG, bg=BG2, fg=WEISS,
                                  selectbackground=GOLD, selectforeground="#000",
                                  relief="flat", activestyle="none",
                                  highlightthickness=0)
        sb = tk.Scrollbar(lf, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.listbox.pack(fill="both", expand=True, padx=4, pady=4)

        # Buttons
        bf = tk.Frame(self, bg=BG)
        bf.pack(fill="x", padx=24, pady=10)
        hg_button(bf, "➕ Konto hinzufügen", GRUEN,
                  command=self._hinzufuegen).pack(side="left", padx=(0,8))
        hg_button(bf, "✏  Bearbeiten", GOLD,
                  command=self._bearbeiten).pack(side="left", padx=(0,8))
        hg_button(bf, "🗑  Entfernen", ROT, fg_farbe=WEISS,
                  command=self._entfernen).pack(side="left", padx=(0,8))
        hg_button(bf, "💾  Speichern & Starten", GRUEN,
                  command=self._speichern).pack(side="right")
        # Ganz beenden gibt es nur hier, mit Rueckfrage (der Dienst startet sonst von selbst neu).
        bf2 = tk.Frame(self, bg=BG)
        bf2.pack(fill="x", padx=24, pady=(0, 10))
        self.btn_ganz_beenden = hg_button(bf2, "⏻  Programm ganz beenden", ROT, fg_farbe=WEISS,
                                          command=self.beenden_fragen)
        self.btn_ganz_beenden.pack(side="left")

    def _liste_laden(self):
        self.listbox.delete(0, "end")
        for k in self.cfg.get("konten", []):
            status = "✅" if k.get("aktiv", True) else "⏸"
            srv = k.get("server", "?")
            self.listbox.insert("end", f"  {status}  {k.get('name','')}  —  {k['email']}  [{srv}]")
            # Farbe des Eintrags
            idx = self.listbox.size() - 1
            self.listbox.itemconfig(idx, fg=k.get("farbe", WEISS))

    def _hinzufuegen(self):
        idx = len(self.cfg.get("konten", []))
        def on_save(konto):
            return self._konten_speichern([*self.cfg.get("konten", []), konto])
        KontoFenster(self, on_save=on_save, farbe_idx=idx % len(KONTO_FARBEN))

    def _bearbeiten(self):
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showinfo("Kein Konto", "Bitte ein Konto auswählen."); return
        idx = sel[0]
        konto = self.cfg["konten"][idx]
        def on_save(neues_konto):
            konten = list(self.cfg.get("konten", []))
            konten[idx] = neues_konto
            return self._konten_speichern(konten)
        KontoFenster(self, konto=konto, on_save=on_save)

    def _entfernen(self):
        sel = self.listbox.curselection()
        if not sel: return
        idx = sel[0]
        k   = self.cfg["konten"][idx]
        if messagebox.askyesno("Entfernen?", f"Konto '{k['email']}' entfernen?"):
            self.cfg["konten"].pop(idx)
            self._liste_laden()

    def _konten_speichern(self, konten):
        if not einstellungen_speichern(self.cfg, konten, self.cfg.get("intervall", 30),
                                        config_speichern):
            return False
        self._liste_laden()
        return True

    def _speichern(self):
        if not einstellungen_speichern(self.cfg, self.cfg.get("konten", []), self.iv.get(),
                                        config_speichern):
            messagebox.showerror("Fehler", "Einstellungen konnten nicht gespeichert werden.",
                                 parent=self)
            return
        self.on_save()
        self.destroy()

# ============================================================
# KONTO-WAHL (für Postfach wenn mehrere Konten)
# ============================================================
class KontoWahlFenster(_Toplevel):
    def __init__(self, parent, konten_verbindungen, regeln, whitelist):
        super().__init__(parent)
        self.title("Konto auswählen")
        self.geometry("480x400")
        self.configure(bg=BG)
        self.lift(); self.focus_force()
        self.konten_verbindungen = konten_verbindungen
        self.regeln    = regeln
        self.whitelist = whitelist
        self._build()

    def _build(self):
        tk.Label(self, text="📬  Postfach anzeigen",
                 font=FT, bg=BG, fg=GOLD).pack(pady=(24, 6))
        tk.Label(self, text="Welches Konto soll angezeigt werden?",
                 font=FM, bg=BG, fg=GRAU).pack(pady=(0, 16))
        for i, (konto, conn) in self.konten_verbindungen.items():
            farbe = konto.get("farbe", BLAU)
            def open_review(c=conn, k=konto):
                ReviewFenster(self, c, self.regeln, self.whitelist, k.get("name", k["email"]))
                self.destroy()
            hg_button(self, f"  📧  {konto.get('name','')}  —  {konto['email']}  ",
                      farbe, fg_farbe="#000" if _hell(farbe) else WEISS,
                      command=open_review).pack(fill="x", padx=32, pady=6)
        hg_button(self, "✖  Abbrechen", BG3, fg_farbe=WEISS,
                  command=self.destroy).pack(pady=16)

def _hell(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2],16), int(h[2:4],16), int(h[4:6],16)
    return (0.299*r + 0.587*g + 0.114*b) / 255 > 0.55

def _aufhellen(hex_color, anteil):
    """Mischt die Farbe zum Weissen hin (anteil 0..1)."""
    h = hex_color.lstrip("#")
    kan = [int(h[k:k+2], 16) for k in (0, 2, 4)]
    return "#" + "".join(f"{int(c + (255 - c) * anteil):02x}" for c in kan)

# ============================================================
# HAUPT-APP
# ============================================================
class App:
    def __init__(self, versteckt=False):
        self.cfg              = config_laden()
        self.regeln           = regeln_laden()
        _entfernt = regeln_bereinigen(self.regeln)
        if _entfernt:
            log_schreiben(f"🧹 Zu allgemeine Keywords entfernt: {', '.join(_entfernt)}", "gold")
        self.whitelist        = whitelist_laden()
        self.stop_ev          = threading.Event()
        self.laeuft           = False
        self.imap_verbindungen = {}   # idx -> (konto_dict, IMAPVerbindung)
        self.stats = {"status": "gestoppt", "letzter": "–", "geloescht": 0}

        global _zaehler
        _zaehler = hilfen.Zaehler(ZAEHLER_DATEI, LOG_DATEI)
        self._beende_frage = False
        self.pause = hilfen.Pause()
        self._ende_angefordert = False
        self._hinweis = ""
        self.icon = None

        self.root = tk.Tk()
        self.root.title("Spam-Killer")
        self._hauptfenster_bauen()
        if versteckt:
            self.root.withdraw()
        self._zeige_pruefen()
        for w in CONFIG_WARNUNGEN:
            log_schreiben(f"⚠ {w}", "rot")
            messagebox.showwarning("Passwörter", w)
        self._tray_starten()

        log_schreiben("E-Mail Aufräumer (Multi-Account) gestartet", "gold")
        log_schreiben(f"📁 {BASE_DIR}", "grau")

        konten = self.cfg.get("konten", [])
        if konten:
            self.root.after(1500, self._starten)
        else:
            self.root.after(500, self._einstellungen)

        self.root.mainloop()
        for _, conn in list(self.imap_verbindungen.values()):
            conn.trennen()
        if self.icon is not None:
            try: self.icon.stop()
            except Exception as e: logging.error("Tray stoppen: %s", type(e).__name__)

    # ---------------- Hauptfenster ----------------
    # Farben der Kacheln (je Kachel eine eigene, ruhige Farbe) und ihre Symbole
    KACHEL_FARBEN = {
        "postfach": "#a0501a", "protokoll": "#1f5f99", "whitelist": "#2a7a5a",
        "keywords": "#6a3d9a", "pruefen": "#00797c", "liste": "#8a3b5c",
        "einstellungen": "#4a5d78", "startstopp": "#2e7d32", "beenden": "#3a3f52",
    }
    KACHEL_SYMBOLE = {
        "postfach": "✉", "protokoll": "☰", "whitelist": "✔", "keywords": "⌕",
        "pruefen": "⟳", "liste": "⇩", "einstellungen": "⚙", "startstopp": "⏻",
        "beenden": "✕",
    }
    STOPP_FARBE = "#9b2c2c"
    ZUSTAND_FARBEN = {"aktiv": GRUEN, "pause": "#ffd166", "stoerung": ROT, "gestoppt": ROT}
    TEXT_DUNKEL = "#0a0f14"

    def _hauptfenster_bauen(self):
        r = self.root
        r.configure(bg=BG)
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        r.geometry(f"{int(sw*0.55)}x{int(sh*0.88)}+{int(sw*0.2)}+{int(sh*0.03)}")
        r.minsize(int(sw*0.3), int(sh*0.5))
        self.zoom = 1.0
        # Schriften werden in _anpassen aus der Fenstergroesse berechnet (negative Groesse = Pixel).
        mk = lambda fett=False: tkfont.Font(root=r, family="Segoe UI", size=-16,
                                            weight="bold" if fett else "normal")
        self.f_zustand, self.f_info, self.f_info_fett = mk(True), mk(), mk(True)
        self.f_titel, self.f_unter, self.f_hinweis = mk(True), mk(), mk()
        self.f_symbol = tkfont.Font(root=r, family="DejaVu Sans", size=-60)
        r.columnconfigure(0, weight=1)
        r.rowconfigure(2, weight=1)

        # Statusblock: links die Zustandsfarbe mit Text, rechts die Zahlen
        kopf = tk.Frame(r, bg=BG, name="status")
        kopf.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        kopf.columnconfigure(0, weight=2, uniform="kopf")
        kopf.columnconfigure(1, weight=3, uniform="kopf")
        self.zustand_var = tk.StringVar(value="")
        self.lbl_zustand = tk.Label(
            kopf, textvariable=self.zustand_var, font=self.f_zustand, bg=GRUEN,
            fg=self.TEXT_DUNKEL, anchor="center", justify="center", padx=12, pady=12,
            takefocus=True, highlightthickness=4, highlightbackground=BG,
            highlightcolor="#ffffff", name="zustand")
        self.lbl_zustand.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.info_var = tk.StringVar(value="")
        self.lbl_info = tk.Label(
            kopf, textvariable=self.info_var, font=self.f_info, bg=BG2, fg=WEISS,
            anchor="w", justify="left", padx=20, pady=12, takefocus=True,
            highlightthickness=4, highlightbackground=BG2, highlightcolor="#ffffff",
            name="zahlen")
        self.lbl_info.grid(row=0, column=1, sticky="nsew")
        self.kopf = kopf

        # Hinweiszeile (nur sichtbar, wenn es etwas zu melden gibt)
        self.hinweis_var = tk.StringVar(value="")
        self.lbl_hinweis = tk.Label(
            r, textvariable=self.hinweis_var, font=self.f_hinweis, bg=BG, fg=GOLD,
            justify="left", anchor="w", padx=16, name="hinweis")
        self.lbl_hinweis.grid(row=1, column=0, sticky="ew", padx=16)
        self.lbl_hinweis.grid_remove()

        eintraege = [
            ("postfach",   "Durchgeschlüpfte Mails", "Übersehene Spam-Mails markieren, das Programm lernt daraus.", self._postfach_fenster),
            ("protokoll",  "Protokoll",          "Zeigt, was gelöscht wurde.",                          self._protokoll_fenster),
            ("whitelist",  "Whitelist",          "Absender, die nie gelöscht werden.",                   self._whitelist_fenster),
            ("keywords",   "Keywords verwalten", "Wörter im Betreff, an denen Spam erkannt wird.",       self._keywords_fenster),
            ("pruefen",    "Jetzt prüfen",       "Alle Postfächer sofort durchsehen.",                   self._einmal_pruefen),
            ("liste",      "Spam-Liste laden",   "Bekannte Spam-Domains aus dem Internet dazuladen.",    self._liste_fenster),
            ("einstellungen", "Einstellungen",   "E-Mail-Konten hinzufügen, ändern oder entfernen.",     self._einstellungen),
            ("startstopp", "Starten",            "Startet die automatische Prüfung.",                    self._start_stopp),
            ("beenden",    "Beenden",            "Fenster schließen, Prüfung läuft weiter.",             self._fenster_verstecken),
        ]
        raster = tk.Frame(r, bg=BG, name="kacheln")
        raster.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))
        spalten, zeilen = 2, (len(eintraege) + 1) // 2
        for c in range(spalten):
            raster.columnconfigure(c, weight=1, uniform="spalte")
        for z in range(zeilen):
            raster.rowconfigure(z, weight=1, uniform="zeile")
        self.raster = raster
        self.haupt_buttons = {}
        self._kachel_farbe = {}
        self.f_klein = tkfont.Font(root=r, family="Segoe UI", size=-8)
        self._kachel_teile = {}
        for i, (name, titel, text, cmd) in enumerate(eintraege):
            farbe = self.KACHEL_FARBEN[name]
            # Die Kachel ist ein echter Knopf; sein Text "Titel + Untertitel" ist der zugaengliche
            # Name. Sichtbar gezeichnet wird sie von der Deckflaeche darueber (Titel gross,
            # Untertitel kleiner, Symbol als Wasserzeichen).
            b = tk.Button(
                raster, text=f"{titel}\n{text}", font=self.f_klein, justify="left",
                anchor="w", bg=farbe, fg="#ffffff", activebackground=_aufhellen(farbe, 0.18),
                activeforeground=_aufhellen(farbe, 0.18), disabledforeground=farbe,
                relief="flat", padx=0, pady=0,
                highlightthickness=5, highlightbackground=BG, highlightcolor="#ffffff",
                takefocus=True, name=name, command=cmd, cursor="hand2")
            b.config(fg=farbe)   # der Knopftext bleibt unter der Deckflaeche unsichtbar, er ist nur der Name
            letzte_allein = (i == len(eintraege) - 1 and len(eintraege) % 2 == 1)
            b.grid(row=i // spalten, column=i % spalten, sticky="nsew", padx=5, pady=5,
                   columnspan=spalten if letzte_allein else 1)
            deck = tk.Frame(b, bg=farbe, cursor="hand2")
            deck.place(x=0, y=0, relwidth=1, relheight=1)
            sym = tk.Label(deck, text=self.KACHEL_SYMBOLE[name], font=self.f_symbol,
                           bg=farbe, fg=_aufhellen(farbe, 0.28), cursor="hand2")
            sym.place(relx=0.97, rely=0.5, anchor="e")
            lt = tk.Label(deck, text=titel, font=self.f_titel, bg=farbe, fg="#ffffff",
                          anchor="w", justify="left", cursor="hand2")
            lu = tk.Label(deck, text=text, font=self.f_unter, bg=farbe, fg="#ffffff",
                          anchor="w", justify="left", cursor="hand2")
            lt.pack(side="top", anchor="w", padx=20, pady=(14, 0))
            lu.pack(side="top", anchor="w", padx=20, pady=(2, 0))
            self._kachel_farbe[name] = farbe
            self._kachel_teile[name] = (deck, sym, lt, lu)
            for teil in (deck, sym, lt, lu):
                teil.bind("<Button-1>", lambda e, w=b: (w.focus_set(), w.invoke()))
                teil.bind("<Enter>", lambda e, n=name: self._kachel_faerben(n, True))
                teil.bind("<Leave>", lambda e, n=name: self._kachel_faerben(n, self.root.focus_get() is self.haupt_buttons[n][0]))
            b.bind("<Return>", lambda e, w=b: (w.invoke(), "break")[1])
            b.bind("<FocusIn>",  lambda e, n=name: self._kachel_faerben(n, True))
            b.bind("<FocusOut>", lambda e, n=name: self._kachel_faerben(n, False))
            b.bind("<Right>", lambda e, w=b: (w.tk_focusNext().focus_set(), "break")[1])
            b.bind("<Left>",  lambda e, w=b: (w.tk_focusPrev().focus_set(), "break")[1])
            b.bind("<Down>",  lambda e, k=i: (self._kachel_fokus(k + 2), "break")[1])
            b.bind("<Up>",    lambda e, k=i: (self._kachel_fokus(k - 2), "break")[1])
            self.haupt_buttons[name] = (b, titel, text)
        self._kachel_namen = [e[0] for e in eintraege]

        self._anpass_job = None
        r.bind("<Configure>", self._anpassen_spaeter)
        for taste in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            r.bind(taste, lambda e: self._schrift_aendern(+2))
        for taste in ("<Control-minus>", "<Control-KP_Subtract>"):
            r.bind(taste, lambda e: self._schrift_aendern(-2))
        r.bind("<Control-0>", lambda e: self._schrift_aendern(0))
        r.protocol("WM_DELETE_WINDOW", self._fenster_verstecken)

        self._haupt_aktualisieren()
        self._anpassen()
        r.after(300, lambda: self.haupt_buttons["postfach"][0].focus_set())

    def _kachel_faerben(self, name, hell):
        """Kachel beim Fokus oder Darueberfahren heller, sonst in ihrer Grundfarbe."""
        farbe = self._kachel_farbe[name]
        grund = _aufhellen(farbe, 0.18) if hell else farbe
        self.haupt_buttons[name][0].config(bg=grund, fg=grund, activebackground=grund, activeforeground=grund)
        deck, sym, lt, lu = self._kachel_teile[name]
        for w in (deck, lt, lu):
            w.config(bg=grund)
        sym.config(bg=grund, fg=_aufhellen(grund, 0.28))

    def _kachel_schriften(self, titel, kachel_h, kachel_b):
        """Setzt Titel-, Untertitel- und Symbolschrift und verkleinert sie, bis in jede Kachel
        der ganze Text passt (nichts wird abgeschnitten)."""
        r = self.root
        echt = self.raster.winfo_height() / ((len(self._kachel_namen) + 1) // 2) - 10
        if echt > 50:
            kachel_h = min(kachel_h, echt)
        for _ in range(16):
            self.f_titel.config(size=-max(9, titel))
            self.f_unter.config(size=-max(8, int(titel * 0.62)))
            self.f_symbol.config(size=-int(max(24, min(kachel_h * 0.62, kachel_b * 0.22))))
            for name, (deck, sym, lt, lu) in self._kachel_teile.items():
                breit = 2 if (name == self._kachel_namen[-1] and len(self._kachel_namen) % 2) else 1
                sym_px = abs(int(self.f_symbol.cget("size")))
                frei = max(0.5, min(0.85, 1 - (sym_px * 1.3 + 50) / (kachel_b * breit)))
                lu.config(wraplength=int(kachel_b * breit * frei))
                lt.config(wraplength=int(kachel_b * breit * frei))
            r.update_idletasks()
            oben = int(kachel_h * 0.09)
            for (_, _, lt, lu) in self._kachel_teile.values():
                lt.pack_configure(pady=(oben, 0))
            zu_hoch = any(lt.winfo_reqheight() + lu.winfo_reqheight() + oben + int(kachel_h * 0.10) > kachel_h
                          for (_, _, lt, lu) in self._kachel_teile.values())
            if not zu_hoch or titel <= 9:
                break
            titel = int(titel * 0.93)

    def _kachel_fokus(self, k):
        namen = self._kachel_namen
        k = max(0, min(len(namen) - 1, k))
        self.haupt_buttons[namen[k]][0].focus_set()

    def _anpassen_spaeter(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        if self._anpass_job is None:
            self._anpass_job = self.root.after(40, self._anpassen)

    def _anpassen(self):
        """Schriften und Textumbruch aus der Fenstergroesse berechnen: alles waechst und
        schrumpft mit dem Fenster, es gibt keine Bildlaufleiste."""
        self._anpass_job = None
        try:
            r = self.root
            r.update_idletasks()
            w, h = max(300, r.winfo_width()), max(300, r.winfo_height())
            spalten, zeilen = 2, (len(self._kachel_namen) + 1) // 2
            kopf_h = h * 0.22
            kachel_h = max(40, (h - kopf_h - 70) / zeilen)
            kachel_b = max(120, (w - 50) / spalten)
            z = self.zoom
            titel = max(12, min(kachel_h * 0.40, kachel_b * 0.09)) * self.zoom
            self._kachel_schriften(int(titel), kachel_h, kachel_b)
            kopf_px = max(14, min(kopf_h * 0.28, w * 0.05)) * z
            self.f_zustand.config(size=-int(kopf_px * 1.25))
            self.f_info.config(size=-int(kopf_px * 0.62))
            self.f_info_fett.config(size=-int(kopf_px * 0.62))
            self.f_hinweis.config(size=-int(max(12, kopf_px * 0.5)))
            self.lbl_zustand.config(wraplength=int((w - 60) * 0.36))
            self.lbl_info.config(wraplength=int((w - 60) * 0.58))
            self.lbl_hinweis.config(wraplength=w - 60)
            self.kopf.rowconfigure(0, minsize=int(kopf_h))
        except tk.TclError:
            pass

    def _schrift_aendern(self, schritt):
        """Strg+Plus/Minus/0: Schrift insgesamt etwas groesser oder kleiner."""
        self.zoom = 1.0 if schritt == 0 else max(0.7, min(1.4, self.zoom + schritt * 0.05))
        self._anpassen()

    def _zustand(self):
        """('aktiv'|'pause'|'stoerung'|'gestoppt', Text) fuer die farbige Zustandsflaeche."""
        if self.stats["status"].startswith("Login-Fehler"):
            return "stoerung", "Störung:\nAnmeldung fehlgeschlagen"
        if self.pause.aktiv():
            return "pause", f"Pause\nbis {self.pause.ende_uhrzeit()}"
        if self.laeuft and not self.stop_ev.is_set():
            if self.stats["status"] == "Login-Teilfehler":
                return "stoerung", "Störung:\nAnmeldung bei mindestens einem Konto fehlgeschlagen"
            return "aktiv", "Aktiv"
        return "gestoppt", "Gestoppt"

    def _info_text(self):
        """Drei Zeilen; die Zahlen kommen aus dem dauerhaften Zaehler (zaehler.json)."""
        letzte = self.stats["letzter"] if self.stats["letzter"] != "–" else "noch keine"
        return "\n".join([
            f"Letzte Prüfung: {letzte}",
            f"Heute gelöscht: {_zaehler.heute()}",
            f"Insgesamt gelöscht: {_zaehler.gesamt()}",
        ])

    def _status_text(self):
        """Der ganze Statusblock als Text (Zustand und drei Zeilen), z. B. für Screenreader."""
        return self._zustand()[1].replace("\n", " ") + "\n" + self._info_text()

    def _haupt_aktualisieren(self):
        """Wird jede Sekunde aufgerufen; aendert Widgets nur bei neuem Inhalt."""
        try:
            zustand, ztext = self._zustand()
            if ztext != self.zustand_var.get():
                self.zustand_var.set(ztext)
            farbe = self.ZUSTAND_FARBEN[zustand]
            if self.lbl_zustand.cget("bg") != farbe:
                self.lbl_zustand.config(bg=farbe)
            info = self._info_text()
            if info != self.info_var.get():
                self.info_var.set(info)
            if self._hinweis != self.hinweis_var.get():
                self.hinweis_var.set(self._hinweis)
                if self._hinweis:
                    self.lbl_hinweis.grid()
                else:
                    self.lbl_hinweis.grid_remove()
            laeuft = self.laeuft and not self.stop_ev.is_set()
            if laeuft:
                titel, text, farbe = "Stoppen", "Hält die automatische Prüfung an.", self.STOPP_FARBE
            else:
                titel, text, farbe = "Starten", "Startet die automatische Prüfung.", self.KACHEL_FARBEN["startstopp"]
            btn = self.haupt_buttons["startstopp"][0]
            if btn.cget("text") != f"{titel}\n{text}":
                btn.config(text=f"{titel}\n{text}")
                self.haupt_buttons["startstopp"] = (btn, titel, text)
                deck, sym, lt, lu = self._kachel_teile["startstopp"]
                lt.config(text=titel)
                lu.config(text=text)
                self._kachel_farbe["startstopp"] = farbe
                self._kachel_faerben("startstopp", self.root.focus_get() is btn)
                btn.config(activebackground=_aufhellen(farbe, 0.18))
        except Exception as e:
            logging.error("_haupt_aktualisieren: %s", type(e).__name__)
        self._tray_auffrischen()
        self.root.after(1000, self._haupt_aktualisieren)

    def _hinweis_setzen(self, text):
        self._hinweis = text
        if text:
            self.root.after(8000, lambda: setattr(self, "_hinweis", "")
                            if self._hinweis == text else None)

    def _nach_vorne(self):
        """Fenster sichtbar machen, in den Vordergrund holen, Fokus auf die erste Schaltflaeche."""
        r = self.root
        r.deiconify()
        r.lift()
        try:
            r.attributes("-topmost", True)
            r.after(300, lambda: r.attributes("-topmost", False))
        except tk.TclError:
            pass
        r.focus_force()
        self.haupt_buttons["postfach"][0].focus_set()

    def _zeige_pruefen(self):
        """Prueft regelmaessig die Signaldatei einer zweiten Fassung (auch bei verstecktem Fenster)."""
        try:
            if _sperre is not None:
                _sperre.herzschlag()
            if _ende_signal.is_set() and not self._ende_angefordert:
                self._ende_angefordert = True
                self.stop_ev.set()
                self.root.quit()
                return
            zeigen = hilfen.zeige_abholen(ZEIGE_DATEI)
            tastatur = hilfen.zeige_abholen(ZEIGE_DATEI + ".umschalten")
            if zeigen or tastatur:
                self._nach_vorne()
        except Exception as e:
            logging.error("_zeige_pruefen: %s", type(e).__name__)
        self.root.after(500, self._zeige_pruefen)

    def _fenster_verstecken(self):
        """Fenster schliessen (X) und Schaltflaeche Beenden: nur verstecken, die Pruefung laeuft weiter."""
        self.root.withdraw()
        self._hinweis_setzen("Der Spam-Killer läuft im Hintergrund weiter.")
        log_schreiben("🙈 Fenster versteckt – der Spam-Killer läuft im Hintergrund weiter", "grau")

    def _start_stopp(self):
        """Eine Schaltflaeche fuer die beiden frueheren Menuepunkte Starten und Stoppen."""
        if self.laeuft and not self.stop_ev.is_set():
            self._hinweis_setzen("")
            self._stoppen()
        elif self.laeuft:
            self._hinweis_setzen("Bitte einen Moment warten, die Prüfung wird noch angehalten.")
        else:
            self._hinweis_setzen("")
            self._starten()

    def _beenden_fragen(self):
        if self._beende_frage:
            return
        self._beende_frage = True
        try:
            if messagebox.askyesno("Spam-Killer beenden?",
                                   "Soll der Spam-Killer beendet werden? "
                                   "Dann werden keine Mails mehr geprüft, bis der Spam-Killer "
                                   "wieder gestartet wird.",
                                   parent=self.root):
                self._beenden()
        finally:
            self._beende_frage = False

    def _tray_starten(self):
        """Tray-Symbol als Zusatz; schlaegt es fehl, nur still ins Log."""
        try:
            self._tray_aufbauen()
            # run_detached startet unter Linux (Gtk) keine Schleife; darum eigener Thread mit run().
            threading.Thread(target=self.icon.run, name="tray", daemon=True).start()
        except Exception as e:
            self.icon = None
            logging.error("Tray-Symbol nicht verfuegbar: %s", type(e).__name__)

    def _tray_aufbauen(self):
        """Menue des S-Symbols: bewusst ohne Beenden (der Spam-Killer soll immer an sein)."""
        try:
            import pystray
            from PIL import Image
        except ImportError:
            import subprocess
            subprocess.check_call([sys.executable, "-m", "pip",
                                   "install", "pystray", "pillow", "-q"])
            import pystray
        menu = pystray.Menu(
            pystray.MenuItem(lambda t: self._tray_status(), None, enabled=False),
            pystray.MenuItem(lambda t: self._tray_zaehler(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Fenster öffnen", self._cb_fenster, default=True),
            pystray.MenuItem("Durchgeschlüpfte Mails prüfen", self._cb_postfach),
            pystray.MenuItem(lambda t: self._pause_text(), self._cb_pause),
        )
        self.icon = pystray.Icon("spamkiller", icon_bild(), "Spam-Killer", menu)

    def _tray_status(self):
        if self.pause.aktiv():
            return f"Spam-Killer: pausiert bis {self.pause.ende_uhrzeit()}"
        aktiv = self.laeuft and not self.stop_ev.is_set()
        return "Spam-Killer: aktiv" if aktiv else "Spam-Killer: gestoppt"

    def _tray_zaehler(self):
        return f"Gelöschte Mails: {_zaehler.gesamt()} (heute {_zaehler.heute()})"

    def _pause_text(self):
        if self.pause.aktiv():
            return f"Pause beenden (noch {self.pause.rest_minuten()} Min.)"
        return "Pause 1 Stunde"

    def _pause_umschalten(self):
        if self.pause.aktiv():
            self.pause.aufheben()
            log_schreiben("▶ Pause beendet", "gruen")
        else:
            self.pause.starten()
            log_schreiben("⏸ Pause für eine Stunde, danach läuft der Spam-Killer von selbst weiter", "gold")
        self._tray_auffrischen()

    def _tray_auffrischen(self):
        """Menue und Tooltip neu aufbauen, wenn sich der angezeigte Text geaendert hat."""
        if self.icon is None:
            return
        try:
            stand = (self._tray_status(), self._tray_zaehler(), self._pause_text())
            if stand != getattr(self, "_tray_stand", None):
                self._tray_stand = stand
                self.icon.title = f"{stand[0]}. {stand[1]}"
                self.icon.update_menu()
        except Exception as e:
            logging.error("Tray auffrischen: %s", type(e).__name__)

    def _cb_fenster(self, *_):       self.root.after(0, self._nach_vorne)
    def _cb_postfach(self, *_):      self.root.after(0, self._postfach_oeffnen)
    def _cb_pause(self, *_):         self.root.after(0, self._pause_umschalten)

    def _postfach_oeffnen(self):
        """Fenster nach vorn und direkt die Seite zum Nachtragen uebersehener Spam-Mails."""
        self._nach_vorne()
        self._postfach_fenster()

    def _arbeit_starten(self, aufgabe, art):
        threading.Thread(target=aufgabe, daemon=True).start()

    def _starten(self):
        konten = aktive_konten(self.cfg)
        if not konten:
            self._einstellungen(); return

        self.stop_ev.clear()
        self.laeuft = True
        mn = self.cfg.get("intervall", 30)
        self.stats["status"] = "Verbinde…"

        def loop():
            # Alle aktiven Konten verbinden
            self.imap_verbindungen.clear()
            for i, konto in enumerate(konten):
                try:
                    srv = konto.get("server") or imap_server_erkennen(konto["email"])[0]
                    prt = konto.get("port", 993)
                    conn = IMAPVerbindung(srv, prt)
                    conn.verbinden(konto["email"], konto["passwort"])
                    self.imap_verbindungen[i] = (konto, conn)
                except Exception as e:
                    log_schreiben(f"❌ {konto['email']}: {e}", "rot")

            if not self.imap_verbindungen:
                self.laeuft = False
                self.stats["status"] = "Login-Fehler!"
                return

            n_konten = len(self.imap_verbindungen)
            login_teilfehler = n_konten < len(konten)
            if login_teilfehler:
                self.stats["status"] = "Login-Teilfehler"
            else:
                self.stats["status"] = f"Aktiv – {n_konten} Konto{'en' if n_konten>1 else ''} – alle {mn} Min."
            log_schreiben(f"Auto-Filter läuft – {n_konten} Konto(en), alle {mn} Minuten", "gruen")

            while not self.stop_ev.is_set():
                if self.pause.aktiv():
                    time.sleep(1)
                    continue
                log_schreiben("━━━ Prüfung startet ━━━", "gold")
                gesamt_gel = 0
                for i, (konto, conn) in self.imap_verbindungen.items():
                    try:
                        gel, total = conn.aufraeumen(self.regeln, self.whitelist)
                        gesamt_gel += gel
                    except Exception as e:
                        log_schreiben(f"❌ {konto['email']}: {e}", "rot")
                self.stats["geloescht"] += gesamt_gel
                self.stats["letzter"]    = datetime.now().strftime("%d.%m %H:%M")
                if not login_teilfehler:
                    self.stats["status"] = f"Aktiv ✓ – {gesamt_gel} gelöscht"
                war_pause = False
                for _ in range(mn * 60):
                    if self.stop_ev.is_set(): break
                    if self.pause.aktiv():
                        war_pause = True
                    elif war_pause:
                        break   # Pause vorbei: sofort wieder pruefen
                    time.sleep(1)

            self.laeuft = False
            self.stats["status"] = "gestoppt"
            for _, conn in list(self.imap_verbindungen.values()):
                conn.trennen()
            self.imap_verbindungen.clear()
            log_schreiben("Auto-Filter gestoppt", "grau")

        self._arbeit_starten(loop, "automatik")

    def _stoppen(self):
        self.stop_ev.set()

    def _einmal_pruefen(self):
        self._hinweis_setzen("Nicht verbunden. Bitte zuerst Starten wählen."
                             if not self.imap_verbindungen else "Prüfung gestartet.")
        def do():
            if not self.imap_verbindungen:
                log_schreiben("⚠ Keine Verbindungen aktiv – bitte starten", "gold"); return
            log_schreiben("━━━ Manuelle Prüfung ━━━", "gold")
            for i, (konto, conn) in self.imap_verbindungen.items():
                try:
                    gel, total = conn.aufraeumen(self.regeln, self.whitelist)
                    self.stats["geloescht"] += gel
                    self.stats["letzter"] = datetime.now().strftime("%d.%m %H:%M")
                except Exception as e:
                    log_schreiben(f"❌ {konto['email']}: {e}", "rot")
        self._arbeit_starten(do, "pruefen")

    def _beenden(self):
        """Ganz beenden. Als Dienst zuerst den Dienst anhalten, sonst startet er von selbst neu."""
        self.stop_ev.set()
        if hilfen.im_dienst() and hilfen.dienst_anhalten():
            return   # systemd schickt gleich das Beenden-Signal
        self.root.quit()

    def _protokoll_fenster(self): ProtokolFenster(self.root, self._einmal_pruefen)
    def _whitelist_fenster(self): WhitelistFenster(self.root, self.whitelist)
    def _keywords_fenster(self):  KeywordFenster(self.root, self.regeln)

    def _einstellungen(self):
        def on_save():
            if self.laeuft: self._stoppen()
            self.root.after(800, self._starten)
        EinstellungenFenster(self.root, self.cfg, on_save, self._beenden_fragen)

    def _liste_fenster(self):
        win = tk.Toplevel(self.root)
        win.title("Spam-Liste laden")
        win.geometry("520x280")
        win.configure(bg=BG)
        win.lift(); win.focus_force()
        zoom_aktivieren(win)
        tk.Label(win, text="⬇  Spam-Liste laden", font=FT, bg=BG, fg=GOLD).pack(pady=(24, 10))
        tk.Label(win, text="Lädt tausende bekannte Spam-Domains\nund fügt sie dauerhaft zu deinen Regeln hinzu.",
                 font=FM, bg=BG, fg=GRAU, justify="center").pack()
        status = tk.Label(win, text="", font=FM, bg=BG, fg=GRUEN)
        status.pack(pady=10)
        def do():
            n = spam_liste_laden(self.regeln, lambda t: status.config(
                text=t, fg=ROT if t.startswith("Fehler:") else GOLD))
            if n is not None:
                status.config(text=f"✅ {n} Spam-Domains geladen!", fg=GRUEN)
        hg_button(win, "⬇  Jetzt herunterladen", GRUEN,
                  command=lambda: threading.Thread(target=do, daemon=True).start()).pack(pady=6)

    def _postfach_fenster(self):
        if not self.imap_verbindungen:
            messagebox.showinfo("Nicht verbunden",
                "Bitte erst im Hauptfenster „Starten“ wählen, damit die Konten verbunden werden."); return
        try:
            ReviewFenster(self.root, self.imap_verbindungen, self.regeln, self.whitelist)
        except Exception as e:
            log_schreiben(f"❌ Postfach-Fehler: {e}", "rot")
            messagebox.showerror("Fehler", f"Postfach konnte nicht geöffnet werden:\n\n{e}")

# ============================================================
# REVIEW-FENSTER
# ============================================================
class ReviewFenster(_Toplevel):
    def __init__(self, parent, alle_verbindungen, regeln, whitelist):
        super().__init__(parent)
        self.title("📋 Postfach Übersicht")
        self.geometry("1100x780")
        self.minsize(750, 550)
        self.configure(bg=BG)
        self.lift(); self.focus_force()
        self.alle_verbindungen = alle_verbindungen  # {idx: (konto, conn)}
        self.regeln    = regeln
        self.whitelist = whitelist
        self.mails = []; self.checks = []
        # Erstes Konto auswaehlen
        first_key = list(alle_verbindungen.keys())[0]
        self._aktives_konto = first_key
        konto, conn = alle_verbindungen[first_key]
        self.imap = conn
        try:
            self._build()
            self._laden()
        except Exception as e:
            log_schreiben(f"❌ ReviewFenster Build-Fehler: {e}", "rot")
            tk.Label(self, text=f"Fehler: {e}", font=FB, bg=BG, fg=ROT).pack(pady=40)
        zoom_aktivieren(self)

    def _build(self):
        tk.Label(self, text="📋  Postfach Übersicht",
                 font=FT, bg=BG, fg=GOLD).pack(pady=(16, 2))

        # === Konto-Buttons (Multi-Account Umschaltung) ===
        self._konto_frame = tk.Frame(self, bg=BG)
        self._konto_frame.pack(fill="x", padx=18, pady=(4, 6))
        self._konto_buttons = {}
        self._build_konto_buttons()
        leg = tk.Frame(self, bg=BG)
        leg.pack(pady=(2, 6))
        for txt, farbe in [("● Absender = Pink", PINK),
                           ("● Betreff = Hellblau", CYAN),
                           ("● Whitelist-Streifen = Blau", BLAU),
                           ("● Spam-Streifen = Orange", ORANGE)]:
            tk.Label(leg, text=txt, font=FM, bg=BG, fg=farbe).pack(side="left", padx=8)
        tk.Label(self, text="Strg+Mausrad = Zoom  |  Weiße Checkbox = markieren",
                 font=FM, bg=BG, fg=GRAU).pack()
        self.info = tk.Label(self, text="Lädt…", font=FM, bg=BG, fg=GRAU)
        self.info.pack(side="bottom", pady=(0, 6))
        bf = tk.Frame(self, bg=BG)
        bf.pack(side="bottom", pady=10)
        hg_button(bf, "🧠 Lernen & Löschen", GRUEN,
                  command=self._lernen_und_loeschen).pack(side="left", padx=5)
        hg_button(bf, "🗑  Nur löschen", ORANGE,
                  command=self._nur_loeschen).pack(side="left", padx=5)
        hg_button(bf, "✅ Auf Whitelist", BLAU,
                  command=self._auf_whitelist).pack(side="left", padx=5)
        hg_button(bf, "↺  Neu laden", BG3, fg_farbe=WEISS,
                  command=self._laden).pack(side="left", padx=5)
        hg_button(bf, "✖  Schließen", BG2, fg_farbe=WEISS,
                  command=self.destroy).pack(side="left", padx=5)
        sel_frame = tk.Frame(self, bg=BG)
        sel_frame.pack(side="bottom", pady=(4, 0))
        hg_button(sel_frame, "☑  Alle markieren", GOLD,
                  command=self._alle_markieren, font=FM).pack(side="left", padx=5)
        hg_button(sel_frame, "☐  Keine markieren", BG3, fg_farbe=WEISS,
                  command=self._keine_markieren, font=FM).pack(side="left", padx=5)

        # Alle-auswaehlen Checkbox oben ueber der Liste
        sel_top = tk.Frame(self, bg=BG)
        sel_top.pack(fill="x", padx=18, pady=(4, 0))
        self._alle_var = tk.BooleanVar(value=False)
        tk.Checkbutton(sel_top, text="  ALLE AUSWAEHLEN", variable=self._alle_var,
                       font=("Segoe UI", 10, "bold"), bg=BG, fg=GOLD,
                       selectcolor="#ffffff", activebackground=BG,
                       indicatoron=True, relief="solid", borderwidth=2,
                       padx=6, pady=4,
                       highlightthickness=2, highlightbackground=GOLD,
                       command=self._toggle_alle).pack(side="left")

        con = tk.Frame(self, bg=BG)
        con.pack(fill="both", expand=True, padx=18, pady=8)
        self.canvas = tk.Canvas(con, bg=BG, highlightthickness=0)
        sb = tk.Scrollbar(con, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.liste = tk.Frame(self.canvas, bg=BG)
        cw = self.canvas.create_window((0,0), window=self.liste, anchor="nw")
        self.liste.bind("<Configure>", lambda e:
            self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e:
            self.canvas.itemconfig(cw, width=e.width))
        # Mausrad-Scroll ueberall im Fenster
        self.bind_all("<MouseWheel>", lambda e:
            self.canvas.yview_scroll(int(-1*(e.delta/120)), "units"))

    def _build_konto_buttons(self):
        """Erstellt farbige Buttons fuer jedes Konto."""
        for w in self._konto_frame.winfo_children():
            w.destroy()
        self._konto_buttons = {}

        if len(self.alle_verbindungen) <= 1:
            # Nur ein Konto -> kein Umschalter noetig, nur Name anzeigen
            konto, _ = list(self.alle_verbindungen.values())[0]
            tk.Label(self._konto_frame,
                     text=f"📧  {konto.get('name', konto['email'])}",
                     font=FB, bg=BG, fg=konto.get("farbe", GOLD)).pack(side="left")
            return

        for idx, (konto, conn) in self.alle_verbindungen.items():
            farbe = konto.get("farbe", BLAU)
            name = konto.get("name", konto["email"])
            ist_aktiv = (idx == self._aktives_konto)

            btn = tk.Button(
                self._konto_frame,
                text=f"  📧  {name}  ",
                font=("Segoe UI", 10, "bold") if ist_aktiv else ("Segoe UI", 10),
                bg=farbe if ist_aktiv else "#2a2a3e",
                fg="#000000" if (ist_aktiv and _hell(farbe)) else "#ffffff",
                activebackground=farbe,
                relief="flat",
                borderwidth=0,
                highlightthickness=3 if ist_aktiv else 1,
                highlightbackground=GOLD if ist_aktiv else "#333355",
                highlightcolor=GOLD,
                padx=8, pady=4,
                cursor="hand2",
                command=lambda i=idx: self._switch_konto(i),
            )
            btn.pack(side="left", padx=(0, 6))
            self._konto_buttons[idx] = btn
        # Neue Buttons an aktuelle Skalierung anpassen
        faktor = getattr(self, '_sk_faktor', 1.0)
        if faktor != 1.0:
            _skalierung_anwenden(self._konto_frame, faktor)

    def _switch_konto(self, idx):
        """Wechselt zum ausgewaehlten Konto und laedt Mails neu."""
        if idx == self._aktives_konto:
            return
        self._aktives_konto = idx
        konto, conn = self.alle_verbindungen[idx]
        self.imap = conn
        self.title(f"📋 Postfach – {konto.get('name', konto['email'])}")
        self._build_konto_buttons()
        self._laden()

    def _laden(self):
        for w in self.liste.winfo_children(): w.destroy()
        self.checks = []
        self.info.config(text="Lädt E-Mails…", fg=GOLD)
        def do():
            try:
                self.mails = self.imap.mails_laden()
                self.after(0, self._aufbauen)
            except Exception as e:
                self.after(0, lambda fehler=str(e): self.info.config(text=f"Fehler: {fehler}", fg=ROT))
        threading.Thread(target=do, daemon=True).start()

    def _aufbauen(self):
        for w in self.liste.winfo_children(): w.destroy()
        self.checks = []
        MAIL_FONT    = ("Segoe UI", 11)
        BETREFF_FONT = ("Segoe UI", 10)
        DATUM_FONT   = ("Segoe UI", 9)
        CB_FONT      = ("Segoe UI", 13)
        for i, m in enumerate(self.mails):
            wl      = ist_whitelisted(m["absender"], self.whitelist)
            spam, _ = ist_spam(m["betreff"], m["absender"], self.regeln)
            zbg = "#1f1f3a" if i % 2 == 0 else "#1a1a3e"
            if wl:
                streifen_farbe, streifen_text = BLAU, "WL"
            elif spam:
                streifen_farbe, streifen_text = ORANGE, "SP"
            else:
                streifen_farbe, streifen_text = "#333355", "  "
            z = tk.Frame(self.liste, bg=zbg)
            z.pack(fill="x", pady=2)
            tk.Label(z, text=streifen_text, font=("Segoe UI", 9, "bold"),
                     bg=streifen_farbe, fg="#000", width=3, pady=3).pack(side="left", fill="y")
            var = tk.BooleanVar(value=False)
            self.checks.append((var, m))
            tk.Checkbutton(z, variable=var, bg=zbg, activebackground=zbg,
                           selectcolor="#ffffff", fg="#000000", indicatoron=True,
                           relief="solid", borderwidth=2, font=CB_FONT,
                           padx=4, pady=4, highlightthickness=2,
                           highlightbackground="#ffffff",
                           highlightcolor=GOLD).pack(side="left", padx=(6,6))
            info_frame = tk.Frame(z, bg=zbg)
            info_frame.pack(side="left", fill="x", expand=True, padx=(4,8), pady=5)
            fg_abs = LIME if wl else PINK
            tk.Label(info_frame, text=f"📧  {m['absender'][:65]}",
                     font=MAIL_FONT, bg=zbg, fg=fg_abs, anchor="w").pack(fill="x", anchor="w")
            tk.Label(info_frame, text=f"📝  {m['betreff'][:85]}",
                     font=BETREFF_FONT, bg=zbg, fg=CYAN, anchor="w").pack(fill="x", anchor="w")
            tk.Label(z, text=m["datum"], font=DATUM_FONT,
                     bg=zbg, fg=GRAU, anchor="e", padx=10).pack(side="right")
        wl_n = sum(1 for m in self.mails if ist_whitelisted(m["absender"], self.whitelist))
        sp_n = sum(1 for m in self.mails if ist_spam(m["betreff"], m["absender"], self.regeln)[0])
        self.info.config(
            text=f"{len(self.mails)} E-Mails  |  🔵 {wl_n} Whitelist  |  🟠 {sp_n} Spam  |  Strg+Mausrad = Zoom",
            fg=GRAU)
        # Neue Widgets an aktuelle Skalierung anpassen
        faktor = getattr(self, '_sk_faktor', 1.0)
        if faktor != 1.0:
            _skalierung_anwenden(self.liste, faktor)

    def _alle_markieren(self):
        for var, _ in self.checks: var.set(True)
        self._alle_var.set(True)
    def _keine_markieren(self):
        for var, _ in self.checks: var.set(False)
        self._alle_var.set(False)
    def _toggle_alle(self):
        val = self._alle_var.get()
        for var, _ in self.checks: var.set(val)
    def _markierte(self):
        return [(v, m) for v, m in self.checks if v.get()]

    def _auf_whitelist(self):
        sel = self._markierte()
        if not sel:
            messagebox.showinfo("Nichts markiert",
                "Haken bei den Mails setzen die auf die Whitelist sollen."); return
        neu = whitelist_erweitern([m for _, m in sel], self.whitelist, whitelist_speichern, log_schreiben)
        messagebox.showinfo("Whitelist", f"✅ {neu} Absender hinzugefügt.")
        self._laden()

    def _lernen_und_loeschen(self):
        sel = self._markierte()
        if not sel:
            messagebox.showinfo("Nichts markiert", "Bitte Haken bei den Spam-Mails setzen."); return
        if not messagebox.askyesno("Lernen & Löschen?",
                f"{len(sel)} Mails in den Papierkorb und dauerhaft merken?\n\n"
                f"Absender UND Betreff-Keywords werden gelernt."): return
        mails = [m for _, m in sel]
        neu_abs, neu_kw = lernen(mails, self.regeln, betreff_keywords_extrahieren,
                                 keyword_zulaessig, regeln_speichern, log_schreiben)
        ids = [m["uid"] for m in mails]
        uidvalidity = mails[0]["uidvalidity"]
        self.info.config(text=f"Löscht {len(ids)} Mails…", fg=ROT)
        def do():
            try:
                verschoben = self.imap.loeschen(ids, uidvalidity)
                self.after(0, self._laden)
                gelernt = f"\n🧠 {neu_abs} Absender blockiert\n🔑 {neu_kw} Keywords gelernt"
                if verschoben:
                    self.after(0, lambda: messagebox.showinfo("Fertig",
                        f"✅ {verschoben} Mail(s) in den Papierkorb verschoben.{gelernt}"))
                else:
                    self.after(0, lambda: messagebox.showwarning("Lernen & Löschen",
                        f"Es wurden keine Mails in den Papierkorb verschoben.{gelernt}"))
            except Exception as e:
                self.after(0, lambda fehler=str(e): self.info.config(
                    text=f"Verschieben in den Papierkorb fehlgeschlagen. {fehler}", fg=ROT))
        threading.Thread(target=do, daemon=True).start()

    def _nur_loeschen(self):
        sel = self._markierte()
        if not sel:
            messagebox.showinfo("Nichts markiert", "Bitte Haken bei den Mails setzen."); return
        if not messagebox.askyesno("Nur löschen?", f"{len(sel)} Mails einmalig in den Papierkorb?"): return
        ids = [m["uid"] for _, m in sel]
        uidvalidity = sel[0][1]["uidvalidity"]
        for _, m in sel:
            log_schreiben(f"🗑  Einmalig gelöscht: {m['absender'][:50]}", "rot")
        self.info.config(text=f"Löscht {len(ids)} Mails…", fg=ORANGE)
        def do():
            try:
                self.imap.loeschen(ids, uidvalidity)
                self.after(0, self._laden)
            except Exception as e:
                self.after(0, lambda fehler=str(e): self.info.config(text=f"Fehler: {fehler}", fg=ROT))
        threading.Thread(target=do, daemon=True).start()

# ============================================================
_sperre = None
_ende_signal = threading.Event()


def _beenden_signal(signum, frame):
    """SIGTERM (systemctl stop/restart): sauber beenden; die Hauptschleife prueft das Zeichen."""
    _ende_signal.set()


def _laeuft_schon(pid):
    """Eine Fassung laeuft schon: ihr Fenster ueber die Signaldatei hervorholen."""
    if hilfen.zeige_anfordern(ZEIGE_DATEI):
        return
    wurzel = tk.Tk()
    wurzel.withdraw()
    messagebox.showerror("Spam-Killer läuft schon",
                         "Der Spam-Killer läuft bereits, aber sein Fenster konnte nicht "
                         "hervorgeholt werden. Dieses zweite Programm wird beendet.",
                         parent=wurzel)
    wurzel.destroy()

if __name__ == "__main__":
    import signal
    if sys.platform == "win32":
        os.makedirs(BASE_DIR, exist_ok=True)
    if _qt_start:
        if sys.platform == "win32":
            _logging_starten()
            if getattr(sys, "frozen", False) and laufzeit.KIND_ARGUMENT not in sys.argv:
                try:
                    _autostart = laufzeit.autostart_aktiv()
                except Exception:
                    logging.exception("Windows-Autostart konnte nicht geprüft werden")
                    _autostart = False
                if _autostart:
                    sys.exit(laufzeit.waechter(sys.argv[1:]))
        sys.modules["spamkiller"] = sys.modules[__name__]
        try:
            from spamkiller_qt import starten
        except ModuleNotFoundError as e:
            if e.name != "PySide6":
                raise
            sys.exit("Für --qt wird PySide6 benötigt.")
        try:
            sys.exit(starten(sys.argv[1:]))
        except Exception:
            if sys.platform != "win32":
                raise
            logging.exception("Qt-Start fehlgeschlagen")
            sys.exit(1)
    _logging_starten()
    _args = hilfen.argumente_lesen(sys.argv[1:])
    if _args["zeigen"]:
        # Nur das Fenster der laufenden Fassung hervorholen (Tastenkuerzel Strg+Alt+S).
        if hilfen.zeigen_mit_warten(SPERR_DATEI, ZEIGE_DATEI + ".umschalten"):
            sys.exit(0)
        sys.exit("Strg+Alt+S konnte den laufenden Spamkiller nicht erreichen. Bitte das Desktop-Symbol verwenden.")
    _sperre = hilfen.Sperre(SPERR_DATEI, namensteil="spamkiller")
    _ok, _pid = _sperre.erwerben()
    if not _ok:
        if not _args["versteckt"]:
            _laeuft_schon(_pid)
        sys.exit(0)
    hilfen.zeige_abholen(ZEIGE_DATEI)   # veraltete Anforderungen eines frueheren Laufs verwerfen
    hilfen.zeige_abholen(ZEIGE_DATEI + ".umschalten")
    atexit.register(_sperre.freigeben)
    if sys.platform == "win32":
        windows_standarddateien()
    try:
        signal.signal(signal.SIGTERM, _beenden_signal)
    except (ValueError, OSError, AttributeError) as e:
        logging.error("SIGTERM-Behandlung nicht moeglich: %s", type(e).__name__)
    App(versteckt=_args["versteckt"])
