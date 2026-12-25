"""Wandelt eine rohe E-Mail in reinen Text um. Lädt nichts nach und öffnet nichts."""
import email
import logging
import re
from email.header import decode_header, make_header
from html.parser import HTMLParser

_BLOCK = {"address", "article", "blockquote", "br", "caption", "div", "dl", "dt", "dd", "footer",
          "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "ol", "p", "pre", "section",
          "table", "tr", "ul"}
_UNSICHTBAR = {"script", "style", "title", "template", "noscript"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.teile = []
        self.verborgen = 0
        self.vorformatiert = 0

    def handle_starttag(self, tag, attrs):
        if tag in _UNSICHTBAR:
            self.verborgen += 1
        elif tag == "pre":
            self.vorformatiert += 1
        if tag in _BLOCK:
            self.teile.append("\n")
        elif tag in ("td", "th"):
            self.teile.append(" ")
        elif tag == "img" and not self.verborgen:
            alt = (dict(attrs).get("alt") or "").strip()
            if alt:
                self.teile.append(f" [Bild: {alt}] ")

    def handle_endtag(self, tag):
        if tag in _UNSICHTBAR:
            self.verborgen = max(0, self.verborgen - 1)
        elif tag == "pre":
            self.vorformatiert = max(0, self.vorformatiert - 1)
        if tag in _BLOCK and tag != "br":
            self.teile.append("\n")

    def handle_data(self, data):
        if not self.verborgen:
            self.teile.append(data if self.vorformatiert else re.sub(r"\s+", " ", data))


def _aufraeumen(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁦-⁩﻿]", "", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_zu_text(html):
    parser = _Text()
    try:
        parser.feed(html)
        parser.close()
    except Exception as fehler:
        logging.warning("HTML nicht vollständig lesbar (%s)", type(fehler).__name__)
    return _aufraeumen("\n".join(zeile.strip() for zeile in "".join(parser.teile).split("\n")))


def _kopf(wert):
    if not wert:
        return ""
    try:
        text = str(make_header(decode_header(wert)))
    except (LookupError, UnicodeError, ValueError, email.errors.HeaderParseError):
        text = str(wert)
    return " ".join(_aufraeumen(text).split())


def _inhalt(teil):
    daten = teil.get_payload(decode=True) or b""
    try:
        return daten.decode(teil.get_content_charset() or "utf-8", errors="replace")
    except LookupError:
        return daten.decode("utf-8", errors="replace")


def _teile(teil, anhaenge, tiefe=0):
    """Liefert (Klartext, aus_html) eines Mailteils und sammelt Anhangnamen."""
    typ = teil.get_content_type()
    name = teil.get_filename()
    if name or teil.get_content_disposition() == "attachment" or teil.get_content_maintype() == "message":
        anhaenge.append(_kopf(name) or f"ohne Namen ({typ})")
        return "", False
    if teil.is_multipart():
        if tiefe > 30:
            return "", False
        ergebnisse = [_teile(kind, anhaenge, tiefe + 1) for kind in teil.get_payload()]
        ergebnisse = [e for e in ergebnisse if e[0]]
        if typ == "multipart/alternative" and ergebnisse:
            return next((e for e in ergebnisse if not e[1]), ergebnisse[0])
        return "\n\n".join(e[0] for e in ergebnisse), any(e[1] for e in ergebnisse)
    if typ == "text/html":
        return html_zu_text(_inhalt(teil)), True
    if teil.get_content_maintype() == "text":
        return _aufraeumen(_inhalt(teil)), False
    anhaenge.append(f"ohne Namen ({typ})")
    return "", False


def mail_als_text(roh):
    msg = email.message_from_bytes(roh)
    anhaenge = []
    text, _ = _teile(msg, anhaenge)
    zeilen = [f"Absender: {_kopf(msg.get('From')) or '(unbekannt)'}",
              f"Datum: {_kopf(msg.get('Date')) or '(unbekannt)'}",
              f"Betreff: {_kopf(msg.get('Subject')) or '(kein Betreff)'}"]
    if anhaenge:
        zeilen.append(f"Anhänge (nicht geöffnet): {', '.join(anhaenge)}")
    return "\n".join(zeilen) + "\n\n" + (text or "(Kein lesbarer Text in dieser Mail.)")
