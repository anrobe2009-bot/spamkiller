"""Archivieren, Anzeigen, Drucken und große Ankreuzfelder, nur mit nachgebautem IMAP."""
import os
import sys
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QAccessible, QColor
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

import mail_anzeige
import spamkiller as sk
import spamkiller_qt as qt


class Imap:
    """Kleiner IMAP-Server im Speicher; kennt nur, was hier gebraucht wird."""

    def __init__(self, koennen="MOVE UIDPLUS", ordner=(), fehler=(), literal=False):
        self.koennen = koennen
        self.ordner = list(ordner)
        self.fehler = set(fehler)
        self.inbox = {"11": set(), "12": set(), "13": {"\\Deleted"}}
        self.ziele = {}
        self.befehle = []
        self.uidvalidity = b"7"

    def noop(self):
        return "OK", []

    def select(self, _ordner, readonly=False):
        self.befehle.append(("SELECT", readonly))
        return "OK", [b"3"]

    def response(self, name):
        return name, [self.uidvalidity]

    def capability(self):
        return "OK", [f"IMAP4REV1 {self.koennen}".encode()]

    def list(self):
        return "OK", [b'(\\HasNoChildren) "." "INBOX"'] + [
            f'({flags}) "." "{name}"'.encode() for flags, name in self.ordner]

    def create(self, name):
        self.befehle.append(("CREATE", name))
        if "CREATE" in self.fehler:
            return "NO", []
        self.ordner.append(("", name.strip('"')))
        return "OK", []

    def subscribe(self, _name):
        return "OK", []

    def expunge(self):
        raise AssertionError("Pauschales EXPUNGE ist verboten")

    def uid(self, befehl, *args):
        self.befehle.append((befehl, *args))
        if befehl == "SEARCH" and args == ("ALL",):
            return "OK", [" ".join(sorted(self.inbox, key=int)).encode()]
        if befehl == "FETCH" and args[1] == "(BODY.PEEK[HEADER])":
            kopf = f"Subject: Mail {args[0]}\r\nFrom: a{args[0]}@example.invalid\r\n\r\n".encode()
            return "OK", [(b"1 (BODY[HEADER] {9}", kopf), b")"] if args[0] in self.inbox else [None]
        if befehl == "SEARCH":
            return "OK", [" ".join(u for u in args[1].split(",") if u in self.inbox).encode()]
        if befehl in self.fehler:
            return "NO", []
        if befehl == "FETCH":
            return "OK", [(b"1 (UID 11 BODY[] {9}", b"Subject: x\r\n\r\ny"), b")"]
        uids = [u for u in args[0].split(",") if u in self.inbox]
        if befehl in ("MOVE", "COPY"):
            self.ziele.setdefault(args[1].strip('"'), []).extend(uids)
        if befehl == "MOVE":
            for u in uids:
                del self.inbox[u]
        if befehl == "STORE":
            for u in uids:
                getattr(self.inbox[u], "add" if args[1].startswith("+") else "discard")("\\Deleted")
        if befehl == "EXPUNGE":
            for u in uids:
                if "\\Deleted" in self.inbox[u]:
                    del self.inbox[u]
        return "OK", []


def verbindung(imap):
    conn = sk.IMAPVerbindung("imap.example.invalid")
    conn._mail = imap
    return conn


class OhneDateien(unittest.TestCase):
    def setUp(self):
        for name in ("log_schreiben", "zaehler_addieren", "regeln_speichern"):
            patcher = patch.object(sk, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)


class TestArchivieren(OhneDateien):
    def test_move_in_ordner_mit_archive_attribut(self):
        imap = Imap(ordner=[("", "Archiv"), ("\\HasNoChildren \\Archive", "Ablage Alt")])
        self.assertEqual(verbindung(imap).archivieren(["11"], b"7"), (1, "Ablage Alt"))
        self.assertEqual(sorted(imap.inbox), ["12", "13"])
        self.assertIn(("MOVE", "11", '"Ablage Alt"'), imap.befehle)
        self.zaehler_addieren.assert_not_called()
        self.regeln_speichern.assert_not_called()

    def test_vorhandene_namen_und_anlegen(self):
        for name in ("Archive", "Archiv", "INBOX.Archiv"):
            imap = Imap(ordner=[("", name)])
            self.assertEqual(verbindung(imap).archivieren(["11"], b"7")[1], name)
            self.assertNotIn("CREATE", [b[0] for b in imap.befehle])
        imap = Imap()
        self.assertEqual(verbindung(imap).archivieren(["11"], b"7"), (1, "Archiv"))
        self.assertIn(("CREATE", '"Archiv"'), imap.befehle)

    def test_uidplus_entfernt_nur_die_gewaehlten(self):
        imap = Imap("UIDPLUS", [("", "Archiv")])
        self.assertEqual(verbindung(imap).archivieren(["11", "12"], b"7")[0], 2)
        self.assertEqual(list(imap.inbox), ["13"])
        self.assertIn(("EXPUNGE", "11,12"), imap.befehle)

    def test_jeder_fehler_laesst_die_mail_liegen(self):
        for koennen, fehler in (("MOVE", "MOVE"), ("UIDPLUS", "COPY"), ("UIDPLUS", "STORE"),
                                ("UIDPLUS", "EXPUNGE"), ("MOVE", "CREATE"), ("", "")):
            with self.subTest(koennen=koennen, fehler=fehler):
                imap = Imap(koennen, [] if fehler == "CREATE" else [("", "Archiv")], {fehler})
                with self.assertRaises(RuntimeError):
                    verbindung(imap).archivieren(["11"], b"7")
                self.assertIn("11", imap.inbox)
                self.assertNotIn("\\Deleted", imap.inbox["11"])

    def test_geaendertes_postfach_und_fehlende_uid(self):
        for uids, validity in ((["11"], b"6"), ([None], b"7"), (["99"], b"7")):
            imap = Imap(ordner=[("", "Archiv")])
            with self.assertRaises(RuntimeError):
                verbindung(imap).archivieren(uids, validity)
            self.assertEqual(len(imap.inbox), 3)
            self.assertNotIn("MOVE", [b[0] for b in imap.befehle])

    def test_lesen_ist_nur_lesend_mit_peek(self):
        imap = Imap()
        self.assertEqual(verbindung(imap).mail_lesen("11", b"7"), b"Subject: x\r\n\r\ny")
        self.assertEqual(imap.befehle, [("SELECT", True), ("FETCH", "11", "(BODY.PEEK[])")])

    def test_mails_laden_merkt_uid(self):
        mails = verbindung(Imap()).mails_laden()
        self.assertEqual([(m["uid"], m["uidvalidity"]) for m in mails],
                         [("11", b"7"), ("12", b"7"), ("13", b"7")])


class TestLoeschenPerUid(OhneDateien):
    """Folgenummern sind hier gar nicht nachgebaut: search/fetch/copy/store gibt es nicht."""

    def geladen(self, koennen):
        imap = Imap(koennen, [("\\Trash", "Papierkorb"), ("", "Archiv")])
        conn = verbindung(imap)
        mails = conn.mails_laden()
        # Die erste Mail verschwindet und eine neue kommt: aus Nummer 2 wird Nummer 1.
        del imap.inbox["11"]
        imap.inbox["14"] = set()
        return imap, conn, mails

    def test_verschobene_folgenummern_treffen_die_richtige_mail(self):
        for koennen in ("MOVE", "UIDPLUS"):
            with self.subTest(koennen=koennen):
                imap, conn, mails = self.geladen(koennen)
                self.assertEqual(conn.loeschen([mails[1]["uid"]], mails[1]["uidvalidity"]), 1)
                self.assertEqual(sorted(imap.inbox), ["13", "14"])
                self.assertEqual(imap.ziele, {"Papierkorb": ["12"]})
                imap, conn, mails = self.geladen(koennen)
                conn.archivieren([mails[1]["uid"]], mails[1]["uidvalidity"])
                self.assertEqual(imap.ziele, {"Archiv": ["12"]})

    def test_verschwundene_mail_trifft_keine_andere(self):
        imap, conn, mails = self.geladen("MOVE")
        self.assertEqual(conn.loeschen([mails[0]["uid"]], b"7"), 0)
        self.assertEqual(sorted(imap.inbox), ["12", "13", "14"])
        self.zaehler_addieren.assert_not_called()

    def test_uidvalidity_und_server_ohne_uid_befehle(self):
        for koennen, validity, neu in (("MOVE", b"7", b"8"), ("MOVE", None, b"7"), ("", b"7", b"7")):
            with self.subTest(koennen=koennen, validity=validity, neu=neu):
                imap, conn, _ = self.geladen(koennen)
                imap.uidvalidity = neu
                for aktion in (conn.loeschen, conn.archivieren, conn.mail_lesen):
                    if aktion == conn.mail_lesen and not koennen:
                        continue
                    with self.assertRaises(RuntimeError):
                        aktion("12" if aktion == conn.mail_lesen else ["12"], validity)
                self.assertEqual(sorted(imap.inbox), ["12", "13", "14"])
                self.assertEqual(imap.ziele, {})

    def test_automatische_pruefung_arbeitet_mit_uids(self):
        imap, conn, _ = self.geladen("MOVE")
        with patch.object(sk, "ist_whitelisted", return_value=False), \
                patch.object(sk, "ist_spam", side_effect=lambda betreff, *_: (betreff == "Mail 13", "Test")):
            self.assertEqual(conn.aufraeumen({}, {}), (1, 3))
        self.assertEqual(imap.ziele, {"Papierkorb": ["13"]})
        self.assertEqual(sorted(imap.inbox), ["12", "14"])


class TestMailText(unittest.TestCase):
    def test_html_wird_text_ohne_externe_inhalte(self):
        msg = EmailMessage()
        msg["From"], msg["Subject"], msg["Date"] = "Jörg <j@example.invalid>", "Grüße", "Tue, 01 Dec 2026 10:00:00 +0100"
        msg.set_content("<style>x{}</style><script>boese()</script><p>Hallo <a href='http://ex.invalid'>"
                        "hier</a></p><img src='http://ex.invalid/z.png' alt='Logo'>", subtype="html")
        msg.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="Rechnung.pdf")
        text = mail_anzeige.mail_als_text(msg.as_bytes())
        for stueck in ("Jörg", "Grüße", "Tue, 01 Dec 2026 10:00:00 +0100", "Hallo hier", "[Bild: Logo]", "Rechnung.pdf"):
            self.assertIn(stueck, text)
        for stueck in ("http://", "boese", "x{}", "<p>", "%PDF"):
            self.assertNotIn(stueck, text)

    def test_klartext_vor_html_und_angehaengte_mail_nur_genannt(self):
        msg = EmailMessage()
        msg.set_content("Der Klartext")
        msg.add_alternative("<p>Die HTML-Fassung</p>", subtype="html")
        innen = EmailMessage()
        innen.set_content("Geheimer Anhanginhalt")
        msg.add_attachment(innen)
        text = mail_anzeige.mail_als_text(msg.as_bytes())
        self.assertIn("Der Klartext", text)
        self.assertNotIn("HTML-Fassung", text)
        self.assertNotIn("Geheimer", text)
        self.assertIn("Anhänge (nicht geöffnet)", text)


MAILS = [{"id": str(i).encode(), "uid": str(10 + i), "uidvalidity": b"7",
          "absender": f"absender{i}@example.invalid", "betreff": f"Betreff Nummer {i}",
          "datum": "23.12.2026"} for i in (1, 2, 3)]


class Konto:
    def __init__(self):
        self.archivieren = Mock(return_value=(1, "Archiv"))
        self.mail_lesen = Mock(return_value=b"From: a@example.invalid\r\nSubject: s\r\n\r\nInhalt")
        self.loeschen = Mock()

    def mails_laden(self):
        return list(MAILS)


def abwarten(bedingung):
    for _ in range(300):
        if bedingung():
            return
        QTest.qWait(10)
    raise AssertionError("Qt-Ereignis ist ausgeblieben")


def postfach(auftraege, ansage, konto):
    fenster = qt.Postfach(None, {0: ({"name": "Test", "email": "t@example.invalid"}, konto)},
                          {"absender": [], "domains": [], "keywords": []}, {"eintraege": []},
                          auftraege, ansage)
    fenster.show()
    fenster.activateWindow()
    abwarten(lambda: fenster.modell.rowCount() == 3)
    return fenster


class TestOberflaeche(OhneDateien):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["test"])

    def setUp(self):
        super().setUp()
        self.auftraege, self.ansage, self.konto = qt.Auftraege(), Mock(), Konto()
        self.fenster = postfach(self.auftraege, self.ansage, self.konto)

    def tearDown(self):
        self.auftraege.warten()
        self.app.processEvents()
        self.fenster.modell.alle(False)
        self.fenster.laufend = None
        self.fenster.close()
        QTest.qWait(5)

    def haken(self, *zeilen):
        for zeile in zeilen:
            self.fenster.tabelle.setCurrentIndex(self.fenster.modell.index(zeile, 0))
            QTest.keyClick(self.fenster.tabelle, Qt.Key.Key_Space)

    def test_grosses_feld_klickbar_und_angesagt(self):
        tabelle, modell = self.fenster.tabelle, self.fenster.modell
        for zoom in (0.5, 1.0, 1.4):
            _, flaeche, kasten = qt.ankreuzfeld(QRect(0, 0, 700, max(64, round(70 * zoom))) , zoom)
            self.assertGreaterEqual(min(flaeche.width(), flaeche.height()), 56)
            self.assertGreaterEqual(kasten.width(), 36)
        feld = qt.ankreuzfeld(tabelle.visualRect(modell.index(0, 0)), tabelle.itemDelegate().zoom)[1]
        for punkt in (feld.topLeft() + QPoint(1, 1), feld.bottomRight() - QPoint(1, 1)):
            vorher = set(modell.markiert)
            QTest.mouseClick(tabelle.viewport(), Qt.MouseButton.LeftButton, pos=punkt)
            self.assertNotEqual(modell.markiert, vorher)
        self.haken(0)
        self.ansage.assert_called_with("Angehakt: absender1@example.invalid, Betreff Nummer 1")
        schnittstelle = QAccessible.queryAccessibleInterface(tabelle)
        zellen = [c for c in (schnittstelle.child(n) for n in range(schnittstelle.childCount()))
                  if c is not None and c.role() == QAccessible.Role.Cell]
        self.assertTrue(zellen[0].state().checkable)
        self.assertTrue(zellen[0].state().checked)
        self.assertFalse(zellen[1].state().checked)
        name = zellen[0].text(QAccessible.Text.Name)
        for stueck in ("absender1@", "Betreff Nummer 1", "angehakt"):
            self.assertIn(stueck, name)
        kasten = qt.ankreuzfeld(tabelle.visualRect(modell.index(0, 0)).adjusted(0, 2, 0, -2),
                                tabelle.itemDelegate().zoom)[2]
        bild = tabelle.viewport().grab().toImage()
        self.assertEqual(bild.pixelColor(kasten.x() + 6, kasten.y() + 6), QColor(sk.GOLD))
        for knopf in self.fenster.findChildren(QPushButton):
            self.assertGreaterEqual(knopf.height(), 56, knopf.accessibleName())

    def test_archivieren_ohne_lernen_und_ohne_rueckfrage(self):
        self.haken(1)
        with patch.object(self.fenster, "dialog") as frage, patch.object(qt, "lernen") as lernen:
            knopf = next(k for k in self.fenster.arbeitsknoepfe if k.accessibleName() == "Archivieren")
            QTest.keyClick(knopf, Qt.Key.Key_Return)
            abwarten(lambda: self.konto.archivieren.called and self.fenster.laufend is None)
            frage.assert_not_called()
            lernen.assert_not_called()
        self.konto.archivieren.assert_called_once_with(["12"], b"7")
        self.konto.loeschen.assert_not_called()
        erwartet = "1 Mail(s) in den Ordner „Archiv“ archiviert."
        self.assertEqual(self.fenster.status.text(), erwartet)
        self.ansage.assert_called_with(erwartet)

    def test_archivieren_fehler_wird_angesagt_und_haken_bleiben(self):
        self.konto.archivieren.side_effect = RuntimeError("Abgelehnt.")
        self.haken(0)
        self.fenster.archivieren()
        abwarten(lambda: self.fenster.laufend is None)
        self.ansage.assert_called_with("Archivieren fehlgeschlagen. Abgelehnt.")
        self.assertEqual(self.fenster.modell.markiert, {0})

    def test_anzeigen_nur_bei_genau_einer(self):
        for zeilen in ((), (0, 1)):
            self.fenster.modell.alle(False)
            self.haken(*zeilen)
            self.fenster.anzeigen()
            self.assertIn("genau bei einer", self.fenster.status.text())
        self.konto.mail_lesen.assert_not_called()

    def test_anzeigen_fenster_tastatur_und_escape(self):
        self.haken(2)
        beobachtet = []

        def ausfuehren(dialog):
            dialog.show()
            dialog.activateWindow()
            abwarten(lambda: self.app.focusWidget() is dialog.text)
            beobachtet.append(dialog.text.toPlainText())
            beobachtet.append(dialog.text.isReadOnly())
            for ziel in (dialog.drucken_knopf, dialog.schliessen, dialog.status, dialog.text):
                QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Tab)
                self.assertIs(self.app.focusWidget(), ziel)
            self.assertGreaterEqual(dialog.drucken_knopf.height(), 56)
            QTest.keyClick(dialog.text, Qt.Key.Key_Escape)
            beobachtet.append(dialog.isVisible())
            return 0

        with patch.object(qt.MailDialog, "exec", ausfuehren):
            self.fenster.anzeigen()
            abwarten(lambda: len(beobachtet) == 3)
        self.konto.mail_lesen.assert_called_once_with("13", b"7")
        self.assertIn("Inhalt", beobachtet[0])
        self.assertEqual(beobachtet[1:], [True, False])
        self.assertEqual(self.fenster.modell.markiert, {2})

    def test_drucken_in_pdf_und_abbrechen(self):
        dialog = qt.MailDialog(self.fenster, "Betreff: Druckprobe", self.ansage)
        with patch.object(qt.QPrintDialog, "exec", lambda _: 0):
            dialog.drucken()
        self.assertEqual(dialog.status.text(), "Drucken abgebrochen.")
        with tempfile.TemporaryDirectory() as ordner:
            datei = Path(ordner) / "probe.pdf"

            def zustimmen(auswahl):
                auswahl.printer().setOutputFormat(QPrinter.OutputFormat.PdfFormat)
                auswahl.printer().setOutputFileName(str(datei))
                return 1

            with patch.object(qt.QPrintDialog, "exec", zustimmen):
                dialog.drucken()
            self.assertGreater(datei.stat().st_size, 500)
        self.ansage.assert_called_with("Mail an den Drucker gesendet.")


def bild(ordner):
    app = QApplication.instance() or QApplication(["bild"])
    auftraege = qt.Auftraege()
    fenster = postfach(auftraege, Mock(), Konto())
    for zeile in (0, 2):
        fenster.tabelle.umschalten(fenster.modell.index(zeile, 0))
    fenster.tabelle.setCurrentIndex(fenster.modell.index(1, 0))
    ordner.mkdir(parents=True, exist_ok=True)
    for name, groesse in (("normal", (1100, 780)), ("minimum", (750, 650))):
        fenster.resize(*groesse)
        app.processEvents()
        fenster.grab().save(str(ordner / f"haken_{name}.png"))
    dialog = qt.MailDialog(fenster, mail_anzeige.mail_als_text(
        b"From: a@example.invalid\r\nSubject: Probe\r\n\r\nHallo,\r\ndies ist eine Probemail."), Mock())
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(ordner / "anzeige.png"))
    auftraege.warten()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--bilder":
        bild(Path(sys.argv[2]))
    else:
        unittest.main()
