"""Gemeinsame Fachabläufe für Mail-Nachbearbeitung und Dialoge."""
import logging
import ssl
import urllib.request
from functools import wraps
from threading import RLock


listen_sperre = RLock()
protokoll_sperre = RLock()


def listen_aenderung(funktion):
    @wraps(funktion)
    def ausfuehren(*args, **kwargs):
        with listen_sperre:
            return funktion(*args, **kwargs)
    return ausfuehren


@listen_aenderung


def whitelist_erweitern(mails, whitelist, whitelist_speichern, log_schreiben):
    neu = 0
    for m in mails:
        frm = m["absender"]
        domain = frm.split("@")[-1].strip().strip(">").lower() if "@" in frm else frm.lower()
        if domain not in whitelist["eintraege"]:
            whitelist["eintraege"].append(domain)
            neu += 1
            log_schreiben(f"✅ Whitelist: '{domain}' hinzugefügt", "blau")
    if neu > 0:
        whitelist_speichern(whitelist)
    return neu


@listen_aenderung
def lernen(mails, regeln, betreff_keywords_extrahieren, keyword_zulaessig,
           regeln_speichern, log_schreiben):
    neu_abs = neu_kw = 0
    kws = regeln.setdefault("keywords", [])
    kw_set = set(k.lower() for k in kws)
    for m in mails:
        if m["absender"] not in regeln["absender"]:
            regeln["absender"].append(m["absender"])
            neu_abs += 1
        einzeln, phrasen = betreff_keywords_extrahieren(m["betreff"])
        for wort in einzeln:
            if not keyword_zulaessig(wort):
                continue
            if wort not in kw_set:
                kws.append(wort)
                kw_set.add(wort)
                neu_kw += 1
                log_schreiben(f"🔑 Keyword gelernt: '{wort}'", "gold")
        for phrase in phrasen:
            if not keyword_zulaessig(phrase):
                continue
            if phrase not in kw_set:
                kws.append(phrase)
                kw_set.add(phrase)
                neu_kw += 1
    if neu_abs > 0 or neu_kw > 0:
        regeln_speichern(regeln)
    for m in mails:
        log_schreiben(f"🧠 Gelernt: {m['absender'][:50]}", "gruen")
    return neu_abs, neu_kw


def konto_aus_feldern(name, email, passwort, auto, server, port, farbe, aktiv,
                      server_erkennen):
    email = email.strip()
    if "@" not in email:
        raise ValueError("Bitte gültige E-Mail eingeben.")
    passwort = passwort.strip()
    if not passwort:
        raise ValueError("Bitte Passwort eingeben.")
    if auto:
        server, port = server_erkennen(email)
    else:
        server = server.strip() or server_erkennen(email)[0]
        try:
            port = int(port)
        except ValueError:
            port = 993
    return dict(name=name.strip() or email.split("@")[0], email=email,
                passwort=passwort, server=server, port=port, farbe=farbe, aktiv=aktiv)


def einstellungen_speichern(cfg, konten, intervall, speichern):
    neu = dict(cfg, konten=konten, intervall=intervall)
    if not speichern(neu):
        return False
    cfg.update(neu)
    return True


def konto_verbindung_testen(konto):
    import imaplib
    import ssl

    try:
        with imaplib.IMAP4_SSL(konto["server"], konto["port"],
                              ssl_context=ssl.create_default_context(), timeout=10) as imap:
            imap.login(konto["email"], konto["passwort"])
    except Exception:
        return False
    return True


def aktive_konten(cfg):
    return [konto for konto in cfg.get("konten", [])
            if konto.get("aktiv", True) and konto.get("email") and konto.get("passwort")]


def eintraege(daten, schluessel):
    werte = list(daten.get(schluessel, ()))
    return sorted(werte) if schluessel == "keywords" else werte


@listen_aenderung
def eintrag_aendern(daten, schluessel, wert, entfernen, speichern, protokollieren,
                    keyword_zulaessig):
    keyword = schluessel == "keywords"
    name = "Keyword" if keyword else "Whitelist"
    if not entfernen:
        wert = wert.strip().lower()
        if not wert:
            return "Bitte einen Eintrag eingeben."
        if keyword and not keyword_zulaessig(wert):
            raise ValueError(f"'{wert}' ist zu allgemein und würde echte Mails treffen. "
                             "Bitte ein genaueres Wort oder zwei Wörter eingeben.")
    neu = list(daten.get(schluessel, ()))
    if entfernen:
        if wert not in neu:
            return f"'{wert}' ist bereits entfernt."
        neu.remove(wert)
    else:
        if wert in neu:
            return f"'{wert}' ist bereits vorhanden."
        neu.append(wert)
    speichern({**daten, schluessel: neu})
    daten[schluessel] = neu
    aktion = "entfernt" if entfernen else "hinzugefügt"
    meldung = f"{name}: '{wert}' {aktion}"
    symbol = ("🗑" if keyword else "❌") if entfernen else ("🔑" if keyword else "✅")
    farbe = "grau" if entfernen else ("gold" if keyword else "blau")
    protokollieren(f"{symbol} {meldung}", farbe)
    return meldung


def protokoll_leeren(pfad, eintraege):
    with protokoll_sperre:
        with open(pfad, "w", encoding="utf-8"):
            pass
        eintraege.clear()


def spam_liste_laden(regeln, speichern, protokollieren, status_fn=None):
    url = ("https://raw.githubusercontent.com/disposable-email-domains/"
           "disposable-email-domains/master/disposable_email_blocklist.conf")
    try:
        if status_fn:
            status_fn("Lade Liste…")
        with urllib.request.urlopen(url, timeout=15, context=ssl.create_default_context()) as req:
            inhalt = req.read()
        if status_fn:
            status_fn("Verarbeite Liste…")
        zeilen = (zeile.strip().lower() for zeile in inhalt.decode("utf-8", errors="ignore").splitlines())
        neue = {zeile for zeile in zeilen if not zeile.startswith("#") and "." in zeile}
        with listen_sperre:
            domains = sorted(neue.union(regeln.get("domains", ())))
            speichern({**regeln, "domains": domains})
            regeln["domains"] = domains
    except Exception as e:
        logging.error("spam_liste_laden: %s", type(e).__name__)
        if status_fn:
            status_fn(f"Fehler: {e}")
        return None
    n = len(domains)
    protokollieren(f"⬇ Spam-Liste: {n} Domains geladen", "gruen")
    return n
