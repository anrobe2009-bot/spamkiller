"""Passwort-Verschluesselung fuer Spamkiller: AES-256-GCM, Schluessel in schluessel.key.

Gespeichertes Format: "enc1:" + Base64(Nonce[12] + Chiffrat + Tag).
Alte Base64-Passwoerter werden einmalig umgestellt (config_datei_umstellen).
Es werden nie Passwoerter, Schluessel oder Adressen geloggt.
"""
import base64
import binascii
import json
import logging
import os
import tempfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger("spamkiller.krypto")

PRAEFIX = "enc1:"
SCHLUESSEL_NAME = "schluessel.key"
NONCE_LAENGE = 12
SCHLUESSEL_LAENGE = 32


class SchluesselFehlt(Exception):
    """Schluesseldatei fehlt oder ist unbrauchbar."""


class EntschluesselungFehlgeschlagen(Exception):
    """Chiffrat ist beschaedigt oder gehoert zu einem anderen Schluessel."""


class UmstellungAbgebrochen(Exception):
    """Umstellung nicht durchgefuehrt, config.json blieb unveraendert."""


def ist_verschluesselt(text):
    return isinstance(text, str) and text.startswith(PRAEFIX)


def schluessel_pfad(ordner):
    return os.path.join(ordner, SCHLUESSEL_NAME)


def _rechte_setzen(pfad, modus):
    try:
        os.chmod(pfad, modus)
    except OSError as e:
        logger.warning("Rechte setzen fehlgeschlagen (%s)", type(e).__name__)


def schluessel_erzeugen(pfad):
    """Legt eine neue Schluesseldatei an (Rechte 600, Ordner nach Moeglichkeit 700).
    Eine vorhandene Datei wird nie ueberschrieben."""
    ordner = os.path.dirname(os.path.abspath(pfad))
    os.makedirs(ordner, exist_ok=True)
    _rechte_setzen(ordner, 0o700)
    roh = AESGCM.generate_key(bit_length=256)
    fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(base64.b64encode(roh))
    _rechte_setzen(pfad, 0o600)
    logger.info("Neue Schluesseldatei angelegt")
    return roh


def schluessel_laden(pfad, erzeugen=False):
    """Liest den Schluessel. Fehlt die Datei: SchluesselFehlt, ausser erzeugen=True."""
    if not os.path.exists(pfad):
        if erzeugen:
            return schluessel_erzeugen(pfad)
        raise SchluesselFehlt("Schluesseldatei fehlt")
    try:
        with open(pfad, "rb") as f:
            roh = base64.b64decode(f.read().strip(), validate=True)
    except (OSError, binascii.Error) as e:
        logger.error("Schluesseldatei nicht lesbar (%s)", type(e).__name__)
        raise SchluesselFehlt("Schluesseldatei unbrauchbar") from None
    if len(roh) != SCHLUESSEL_LAENGE:
        logger.error("Schluesseldatei hat falsche Laenge")
        raise SchluesselFehlt("Schluesseldatei unbrauchbar")
    return roh


def verschluesseln(klartext, schluessel):
    nonce = os.urandom(NONCE_LAENGE)
    chiffrat = AESGCM(schluessel).encrypt(nonce, klartext.encode("utf-8"), None)
    return PRAEFIX + base64.b64encode(nonce + chiffrat).decode("ascii")


def entschluesseln(text, schluessel):
    if not ist_verschluesselt(text):
        raise EntschluesselungFehlgeschlagen("Kein verschluesselter Wert")
    try:
        roh = base64.b64decode(text[len(PRAEFIX):], validate=True)
        if len(roh) < NONCE_LAENGE + 16:
            raise ValueError("zu kurz")
        klar = AESGCM(schluessel).decrypt(roh[:NONCE_LAENGE], roh[NONCE_LAENGE:], None)
        return klar.decode("utf-8")
    except (InvalidTag, ValueError, binascii.Error):
        logger.error("Entschluesselung fehlgeschlagen")
        raise EntschluesselungFehlgeschlagen("Entschluesselung fehlgeschlagen") from None


def alt_base64_lesen(text):
    """Alte Form: Base64 des Klartexts. Ist es kein gueltiges Base64/UTF-8, gilt der Wert
    wie im alten Programm als Klartext."""
    try:
        return base64.b64decode(text.encode("ascii"), validate=True).decode("utf-8")
    except (ValueError, binascii.Error):
        return text


def eintraege(cfg):
    """Alle Dicts der Konfiguration, die ein Passwortfeld tragen."""
    liste = [k for k in cfg.get("konten", []) if isinstance(k, dict)]
    if "passwort" in cfg:
        liste.append(cfg)
    return liste


def schreiben_atomar(pfad, daten):
    ordner = os.path.dirname(os.path.abspath(pfad))
    fd, tmp = tempfile.mkstemp(dir=ordner, prefix=".cfg_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(daten)
        _rechte_setzen(tmp, 0o600)
        os.replace(tmp, pfad)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def config_datei_umstellen(config_pfad, key_pfad):
    """Stellt alte Base64-Passwoerter einmalig auf AES-256-GCM um.

    Rueckgabe: Anzahl umgestellter Passwoerter (0 = nichts zu tun).
    Vor dem Ueberschreiben wird jedes Passwort per Entschluesselung gegengeprueft;
    schlaegt etwas fehl, bleibt config.json unveraendert (UmstellungAbgebrochen)."""
    if not os.path.exists(config_pfad):
        return 0
    try:
        with open(config_pfad, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        logger.error("config.json nicht lesbar (%s)", type(e).__name__)
        raise UmstellungAbgebrochen("config.json nicht lesbar") from None

    alt = [e for e in eintraege(cfg)
           if isinstance(e.get("passwort"), str) and e["passwort"]
           and not ist_verschluesselt(e["passwort"])]
    if not alt:
        return 0

    try:
        schluessel = schluessel_laden(key_pfad, erzeugen=True)
        for e in alt:
            klar = alt_base64_lesen(e["passwort"])
            neu = verschluesseln(klar, schluessel)
            if entschluesseln(neu, schluessel) != klar:
                raise EntschluesselungFehlgeschlagen("Rueckpruefung")
            e["passwort"] = neu
        daten = json.dumps(cfg, ensure_ascii=False, indent=2)
        # Zweite Rueckpruefung am serialisierten Ergebnis
        for e in eintraege(json.loads(daten)):
            if e.get("passwort") and not ist_verschluesselt(e["passwort"]):
                raise EntschluesselungFehlgeschlagen("Rueckpruefung")
        schreiben_atomar(config_pfad, daten)
    except (SchluesselFehlt, EntschluesselungFehlgeschlagen, OSError) as e:
        logger.error("Umstellung abgebrochen (%s)", type(e).__name__)
        raise UmstellungAbgebrochen("Umstellung fehlgeschlagen, config.json unveraendert") from None
    logger.info("%d Passwoerter umgestellt", len(alt))
    return len(alt)


def config_entschluesseln(cfg, key_pfad):
    """Entschluesselt alle Passwoerter in cfg (im Speicher). Unlesbare werden leer
    gesetzt und mit _pw_unlesbar/_pw_roh markiert, damit sie beim Speichern erhalten
    bleiben. Noch alte Base64-Werte (Umstellung gescheitert) werden nur im Speicher gelesen. Rueckgabe: Anzahl unlesbarer Passwoerter."""
    unlesbar = 0
    schluessel = None
    schluessel_fehlt = False
    for e in eintraege(cfg):
        pw = e.get("passwort")
        if not isinstance(pw, str) or not pw:
            continue
        if not ist_verschluesselt(pw):
            # Umstellung nicht moeglich gewesen: alten Wert nur im Speicher lesen
            e["passwort"] = alt_base64_lesen(pw)
            continue
        if schluessel is None and not schluessel_fehlt:
            try:
                schluessel = schluessel_laden(key_pfad)
            except SchluesselFehlt:
                schluessel_fehlt = True
        try:
            if schluessel is None:
                raise EntschluesselungFehlgeschlagen("kein Schluessel")
            e["passwort"] = entschluesseln(pw, schluessel)
        except EntschluesselungFehlgeschlagen:
            e["passwort"] = ""
            e["_pw_unlesbar"] = True
            e["_pw_roh"] = pw
            unlesbar += 1
    return unlesbar


def config_verschluesseln(cfg, key_pfad):
    """Liefert eine Kopie von cfg mit verschluesselten Passwoertern, bereit zum Speichern.
    Unlesbare, nicht neu eingegebene Passwoerter werden unveraendert zurueckgeschrieben."""
    kopie = json.loads(json.dumps(cfg))
    schluessel = None
    for e in eintraege(kopie):
        roh = e.pop("_pw_roh", None)
        unlesbar = e.pop("_pw_unlesbar", False)
        pw = e.get("passwort", "")
        if not pw:
            e["passwort"] = roh if (unlesbar and roh) else ""
        elif not ist_verschluesselt(pw):
            if schluessel is None:
                schluessel = schluessel_laden(key_pfad, erzeugen=True)
            e["passwort"] = verschluesseln(pw, schluessel)
    return kopie
