"""Offscreen-Tests und Vergleichsbilder mit synthetischen Konten und Mails."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import spamkiller_ansage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QRect, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMessageBox
except ModuleNotFoundError as e:
    if e.name != "PySide6":
        raise
    QApplication = None
else:
    import programm_hilfen as hilfen
    import spamkiller as sk
    import spamkiller_qt as qt
    from spamkiller_qt import (
        Auftraege, Controller, EinstellungenDialog, EintraegeDialog, Hauptfenster, KontoDialog,
        Postfach, ProtokollDialog, SpamlistenDialog,
    )

MAILS = [
    {"id": b"1", "absender": "Post <post@verein.example.invalid>", "betreff": "Einladung zur Sitzung",
     "datum": "14.12.2026 10:30"},
    {"id": b"2", "absender": "werbung@example.invalid", "betreff": "Sonderaktion",
     "datum": "14.12.2026 09:00"},
    {"id": b"3", "absender": "test@example.invalid", "betreff": "Ein bisher unbekannter Absender",
     "datum": "13.12.2026 18:15"},
]


class ImapErsatz:
    def __init__(self, mails):
        self.mails = mails

    def mails_laden(self):
        return list(self.mails)

    def loeschen(self, ids):
        return len(ids)


class HauptErsatz:
    def __init__(self):
        self.aktion = Mock()

    def _info_text(self):
        return "Letzte Prüfung: 14.12 10:30\nHeute gelöscht: 37\nInsgesamt gelöscht: 11104"


def postfach(auftraege, ansage):
    return Postfach(None, {
        0: ({"name": "Privat", "email": "privat@example.invalid", "farbe": "#54a0ff"}, ImapErsatz(MAILS)),
        1: ({"name": "Verein", "email": "verein@example.invalid", "farbe": "#00c896"}, ImapErsatz(MAILS[1:])),
    }, {"absender": [], "domains": [], "keywords": ["sonderaktion"]},
        {"eintraege": ["verein.example.invalid"]}, auftraege, ansage)


class TestAnsage(unittest.TestCase):
    def test_reihenfolge_ausnahme_rueckfall_und_deduplizierung(self):
        nvda = Mock(side_effect=[OSError("DLL fehlt"), True])
        sapi = Mock(return_value=True)
        ansage = spamkiller_ansage.Ansage([nvda, sapi])
        ansage.melden("Test\n  eins")
        ansage.melden("Test eins")
        ansage.melden("Test zwei")
        ansage.warteschlange.join()
        self.assertEqual([call.args for call in nvda.call_args_list], [("Test eins",), ("Test zwei",)])
        sapi.assert_called_once_with("Test eins")

    def test_linux_ohne_backend(self):
        with patch.object(spamkiller_ansage.platform, "system", return_value="Linux"), \
                patch.object(spamkiller_ansage.shutil, "which", return_value=None), \
                patch.object(spamkiller_ansage.subprocess, "run") as prozess:
            ansage = spamkiller_ansage.Ansage()
            ansage.melden("Test")
            ansage.warteschlange.join()
            prozess.assert_not_called()


def abwarten(bedingung, sekunden=3):
    ende = time.monotonic() + sekunden
    while not bedingung() and time.monotonic() < ende:
        QTest.qWait(10)
    if not bedingung():
        raise AssertionError("Qt-Ereignis ist ausgeblieben")


def zeigen(fenster):
    fenster.show()
    fenster.activateWindow()
    QApplication.processEvents()


@unittest.skipUnless(QApplication is not None, "PySide6 fehlt")
class TestQt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["spamkiller-test"])

    def setUp(self):
        self.auftraege = Auftraege()
        self.ansage = Mock()
        self.fenster = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for name in ("CONFIG_DATEI", "SCHLUESSEL_DATEI", "REGELN_DATEI", "WHITELIST_DATEI",
                     "LOG_DATEI", "ZAEHLER_DATEI", "SPERR_DATEI", "ZEIGE_DATEI"):
            p = patch.object(sk, name, str(self.tmp / name))
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.auftraege.warten()
        self.app.processEvents()
        for fenster in self.fenster:
            if isinstance(fenster, Postfach):
                fenster.modell.alle(False)
                fenster.laufend = None
            fenster.hide()
            fenster.deleteLater()
        QTest.qWait(5)

    def hauptfenster(self):
        controller = HauptErsatz()
        fenster = Hauptfenster(controller, self.ansage, QRect(0, 0, 1920, 1080))
        self.fenster.append(fenster)
        zeigen(fenster)
        return fenster, controller

    def postfach(self):
        fenster = postfach(self.auftraege, self.ansage)
        self.fenster.append(fenster)
        zeigen(fenster)
        abwarten(lambda: fenster.modell.rowCount() == 3)
        return fenster

    def pruefe_formular(self, dialog, folge, felder):
        dialog.show()
        self.app.processEvents()
        for widget in folge:
            self.assertTrue(widget.accessibleName())
            self.assertTrue(widget.accessibleDescription())
        for feld in felder:
            self.assertTrue(any(label.buddy() is feld for label in dialog.findChildren(QLabel)))
        folge[0].setFocus()
        for index, widget in enumerate(folge):
            self.assertIs(self.app.focusWidget(), widget)
            QTest.keyClick(widget, Qt.Key.Key_Tab)
            self.assertIs(self.app.focusWidget(), folge[(index + 1) % len(folge)])

    def test_einstellungen_felder_tabfolge_speichern_und_abbrechen(self):
        cfg = {"konten": [{"email": "test@example.invalid", "name": "Test"}], "intervall": 30}
        self.assertTrue(sk.config_speichern(cfg))
        datei = Path(sk.CONFIG_DATEI)
        vorher = datei.read_bytes()

        def oeffnen():
            dialog = EinstellungenDialog(None, cfg, self.auftraege, Mock(), self.ansage)
            self.fenster.append(dialog)
            zeigen(dialog)
            return dialog

        dialog = oeffnen()
        self.assertEqual(dialog.liste.count(), 1)
        self.assertEqual(dialog.intervall.value(), 30)
        self.pruefe_formular(
            dialog, [dialog.intervall, dialog.liste, dialog.hinzufuegen, dialog.aendern,
                     dialog.entfernen, dialog.tray, dialog.sichern, dialog.beenden, dialog.status],
            [dialog.intervall, dialog.liste])
        self.assertFalse(dialog.tray.isChecked())
        dialog.tray.setChecked(True)
        dialog.liste.setCurrentRow(0)
        with patch("spamkiller_qt.bestaetigen", return_value=True):
            dialog.entfernen.click()
        self.assertEqual(dialog.liste.count(), 0)
        dialog.intervall.setValue(45)
        QTest.keyClick(dialog.intervall, Qt.Key.Key_Escape)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(datei.read_bytes(), vorher)
        self.assertEqual(cfg["intervall"], 30)
        self.assertEqual(len(cfg["konten"]), 1)

        dialog = oeffnen()
        self.assertFalse(dialog.tray.isChecked())
        dialog.tray.setChecked(True)
        dialog.intervall.setValue(45)
        QTest.keyClick(dialog.intervall, Qt.Key.Key_Return)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(sk.config_laden()["intervall"], 45)
        self.assertTrue(sk.config_laden()["qt_tray"])
        self.ansage.assert_called_with("Einstellungen gespeichert.")

    def test_kontoeditor_felder_tabfolge_speichern_und_abbrechen(self):
        cfg = {"konten": [], "intervall": 30}
        self.assertTrue(sk.config_speichern(cfg))
        datei = Path(sk.CONFIG_DATEI)
        vorher = datei.read_bytes()
        einstellungen = EinstellungenDialog(None, cfg, self.auftraege, Mock(), self.ansage)
        self.fenster.append(einstellungen)
        zeigen(einstellungen)

        def anlegen(speichern):
            dialoge = []

            def eingeben(dialog):
                dialoge.append(dialog)
                self.assertEqual(dialog.port.text(), "993")
                self.assertTrue(dialog.auto.isChecked())
                self.assertFalse(dialog.server.isEnabled())
                self.assertTrue(dialog.aktiv.isChecked())
                self.assertEqual(dialog.passwort.echoMode(), QLineEdit.EchoMode.Password)
                dialog.auto.setChecked(False)
                self.pruefe_formular(
                    dialog, [dialog.name, dialog.email, dialog.passwort, dialog.auto,
                             dialog.server, dialog.port, dialog.farbknopf, dialog.aktiv,
                             dialog.testen, dialog.sichern, dialog.abbrechen, dialog.status],
                    [dialog.name, dialog.email, dialog.passwort, dialog.server, dialog.port,
                     dialog.farbknopf])
                dialog.auto.setChecked(True)
                dialog.email.setText("test@example.invalid")
                dialog.passwort.setText("synthetisches-test-passwort")
                taste = Qt.Key.Key_Return if speichern else Qt.Key.Key_Escape
                QTest.keyClick(dialog.passwort, taste)
                sichtbar = dialog.isVisible()
                if sichtbar:
                    dialog.reject()
                self.assertFalse(sichtbar)
                return dialog.result()

            def ausfuehren(dialog):
                zeigen(dialog)
                return eingeben(dialog)

            with patch.object(KontoDialog, "exec", ausfuehren):
                einstellungen.neues_konto()
            self.assertEqual(len(dialoge), 1)

        anlegen(False)
        self.assertEqual(datei.read_bytes(), vorher)
        self.assertEqual(cfg["konten"], [])
        anlegen(True)
        self.assertEqual(einstellungen.liste.count(), 1)
        konto = sk.config_laden()["konten"][0]
        self.assertEqual(konto["email"], "test@example.invalid")
        self.assertEqual(konto["server"], "imap.example.invalid")
        self.assertTrue(konto["passwort"] == "synthetisches-test-passwort")
        self.assertTrue(b"synthetisches-test-passwort" not in datei.read_bytes())
        self.ansage.assert_called_with("Konto gespeichert.")

    def test_kontoeditor_verbindungstest_ueber_ansage_und_status(self):
        dialog = KontoDialog(None, {"email": "test@example.invalid", "passwort": "synthetisch"},
                             0, Mock(), self.auftraege, self.ansage)
        self.fenster.append(dialog)
        zeigen(dialog)
        for erfolgreich in (True, False):
            with patch("spamkiller_qt.konto_verbindung_testen", return_value=erfolgreich):
                dialog.testen.click()
                abwarten(dialog.testen.isEnabled)
            erwartet = "Verbindung erfolgreich." if erfolgreich else "Verbindung fehlgeschlagen."
            self.assertTrue(dialog.status.text().startswith(erwartet))
            self.ansage.assert_called_with(dialog.status.text())
        self.assertFalse(Path(sk.CONFIG_DATEI).exists())

    def test_listendialoge_tastatur_und_speichern(self):
        for schluessel, daten, eingabe, pfad in (
                ("eintraege", {"eintraege": ["vorhanden.example"]}, " NEU.Example ", sk.WHITELIST_DATEI),
                ("keywords", {"keywords": ["sonderaktion winter"], "domains": [], "absender": []},
                 " EXKLUSIVER SONDERBONUS ", sk.REGELN_DATEI)):
            with self.subTest(liste=schluessel):
                dialog = EintraegeDialog(None, daten, schluessel, self.auftraege, self.ansage)
                self.fenster.append(dialog)
                with patch.object(sk, "_log_eintraege", []):
                    self.pruefe_formular(dialog, [dialog.eingabe, dialog.hinzufuegen, dialog.liste,
                                                 dialog.entfernen, dialog.schliessen, dialog.status],
                                         [dialog.eingabe, dialog.liste])
                    dialog.eingabe.setText(eingabe)
                    QTest.keyClick(dialog.eingabe, Qt.Key.Key_Return)
                    abwarten(lambda: "hinzugefügt" in dialog.status.text())
                    self.ansage.assert_called_with(dialog.status.text())
                    wert = eingabe.strip().lower()
                    self.assertIn(wert, json.loads(Path(pfad).read_text(encoding="utf-8"))[schluessel])
                    dialog.liste.setFocus()
                    dialog.liste.setCurrentRow(-1)
                    QTest.keyClick(dialog.liste, Qt.Key.Key_Home)
                    QTest.keyClick(dialog.liste, Qt.Key.Key_Down)
                    ausgewaehlt = dialog.liste.currentItem().text()
                    self.assertEqual(dialog.liste.currentRow(), 1)
                    self.ansage.assert_called_with(f"Ausgewählt: {ausgewaehlt}")
                    dialog.entfernen.setFocus()
                    QTest.keyClick(dialog.entfernen, Qt.Key.Key_Return)
                    abwarten(lambda: "entfernt" in dialog.status.text())
                    self.assertNotIn(ausgewaehlt,
                                     json.loads(Path(pfad).read_text(encoding="utf-8"))[schluessel])
                    if schluessel == "keywords":
                        dialog.eingabe.setText("a")
                        QTest.keyClick(dialog.eingabe, Qt.Key.Key_Return)
                        abwarten(lambda: "zu allgemein" in dialog.status.text())
                        self.assertEqual(dialog.eingabe.text(), "a")
                    QTest.keyClick(dialog.eingabe, Qt.Key.Key_Escape)
                    self.assertFalse(dialog.isVisible())

    def test_protokoll_bestaetigen_leeren_und_gesamtzaehler(self):
        zaehler = hilfen.Zaehler(sk.ZAEHLER_DATEI)
        zaehler.addieren(7)
        with patch.object(sk, "_zaehler", zaehler), patch.object(sk, "_log_eintraege", []):
            sk.log_schreiben("Synthetischer Eintrag <Test>", "blau")
            dialog = ProtokollDialog(None, Mock(), self.auftraege, self.ansage)
            self.fenster.append(dialog)
            self.pruefe_formular(dialog, [dialog.protokoll, dialog.jetzt, dialog.refresh, dialog.leeren,
                                         dialog.schliessen, dialog.zaehler, dialog.status],
                                 [dialog.protokoll, dialog.zaehler])
            self.assertIn("Synthetischer Eintrag <Test>", dialog.protokoll.toPlainText())
            self.assertIn("Gelöscht gesamt: 7", dialog.zaehler.text())
            with patch("spamkiller_qt.bestaetigen", side_effect=[False, True]) as frage:
                dialog.leeren.click()
                self.assertIn("Synthetischer Eintrag", Path(sk.LOG_DATEI).read_text(encoding="utf-8"))
                dialog.leeren.click()
                abwarten(lambda: dialog.status.text() == "Protokoll geleert.")
                self.assertEqual(frage.call_count, 2)
            self.assertEqual(Path(sk.LOG_DATEI).read_text(encoding="utf-8"), "")
            self.assertEqual(dialog.protokoll.toPlainText(), "Noch keine Einträge.")
            self.assertIn("Gelöscht gesamt: 7", dialog.zaehler.text())

    def test_download_fortschritt_fehler_und_erfolg_ohne_netz(self):
        regeln = {"domains": ["alt.example"], "keywords": [], "absender": []}
        dialog = SpamlistenDialog(None, regeln, self.auftraege, self.ansage)
        self.fenster.append(dialog)
        self.pruefe_formular(dialog, [dialog.start, dialog.schliessen, dialog.status], [])
        freigabe = threading.Event()

        def netz_ersatz(*_args, **_kwargs):
            if not freigabe.wait(3):
                raise TimeoutError("Testfreigabe fehlt")
            raise OSError("Download unterbrochen")

        with patch.object(sk, "_log_eintraege", []), patch.object(sk.urllib.request, "urlopen") as netz:
            netz.side_effect = netz_ersatz
            try:
                QTest.keyClick(dialog.start, Qt.Key.Key_Return)
                abwarten(lambda: dialog.status.text() == "Lade Liste…")
                self.assertFalse(dialog.start.isEnabled())
                self.assertTrue(dialog.schliessen.isEnabled())
            finally:
                freigabe.set()
            abwarten(lambda: not dialog.arbeitet)
            self.assertIn("Download unterbrochen", dialog.status.text())
            self.ansage.assert_called_with(dialog.status.text())
            self.assertFalse(Path(sk.REGELN_DATEI).exists())
            netz.side_effect = None
            netz.return_value.__enter__.return_value.read.return_value = b"# Kommentar\nNEU.EXAMPLE\nalt.example"
            dialog.start.click()
            abwarten(lambda: not dialog.arbeitet)
            self.assertEqual(dialog.status.text(), "✅ 2 Spam-Domains geladen!")
            self.assertEqual(json.loads(Path(sk.REGELN_DATEI).read_text(encoding="utf-8"))["domains"],
                             ["alt.example", "neu.example"])

    def test_kacheln_oeffnen_die_vier_dialoge(self):
        with patch.object(sk, "_zaehler", None), patch.object(sk, "_log_eintraege", []), \
                patch.object(sk, "CONFIG_WARNUNGEN", []):
            controller = Controller(Mock(), self.ansage)
            self.fenster.append(controller.haupt)
            controller.timer.stop()
            with patch.object(sk, "_zaehler", hilfen.Zaehler(sk.ZAEHLER_DATEI)):
                for name, klasse in (("whitelist", EintraegeDialog), ("keywords", EintraegeDialog),
                                     ("protokoll", ProtokollDialog), ("liste", SpamlistenDialog)):
                    controller.haupt.kacheln[name].click()
                    dialog = controller.dialoge[name]
                    self.assertIsInstance(dialog, klasse)
                    self.assertTrue(dialog.isVisible())
                    QTest.keyClick(dialog, Qt.Key.Key_Escape)
                    self.assertFalse(dialog.isVisible())

    def test_tab_kette_namen_und_ausloesen(self):
        fenster, controller = self.hauptfenster()
        namen = ["postfach", "protokoll", "whitelist", "keywords", "pruefen", "liste",
                 "einstellungen", "startstopp", "beenden"]
        kette = [*(fenster.kacheln[name] for name in namen), fenster.status, fenster.zustand, fenster.zahlen]
        self.assertIs(self.app.focusWidget(), kette[0])
        for knopf in kette[:9]:
            titel, untertitel = knopf.accessibleName().split("\n")
            self.assertTrue(titel and untertitel)
            self.assertEqual(knopf.accessibleDescription(), f"{titel}\n{untertitel}")
        for i, widget in enumerate(kette):
            self.assertIs(self.app.focusWidget(), widget)
            QTest.keyClick(widget, Qt.Key.Key_Tab)
            self.assertIs(self.app.focusWidget(), kette[(i + 1) % len(kette)])
        QTest.keyClick(kette[0], Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
        self.assertIs(self.app.focusWidget(), fenster.zahlen)
        kette[0].setFocus()
        for taste in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            QTest.keyClick(kette[0], taste)
        self.assertEqual([call.args for call in controller.aktion.call_args_list], [("postfach",)] * 3)
        QTest.keyClick(kette[0], Qt.Key.Key_Escape)
        controller.aktion.assert_called_with("beenden")

    @unittest.skipIf(sys.platform == "win32", "Linux-Integrationstest für den verdeckten Start")
    def test_hintergrund_und_zweiter_start(self):
        controller_bauen = Controller
        controller = None

        def bauen(sperre):
            nonlocal controller
            controller = controller_bauen(sperre, self.ansage)
            self.fenster.append(controller.haupt)
            return controller

        def pruefen():
            haupt = controller.haupt
            self.assertFalse(self.app.quitOnLastWindowClosed())
            self.assertFalse(haupt.isVisible())
            self.assertIsNone(controller.tray)
            self.assertTrue(controller.timer.isActive())
            controller.hinweis_timer.start(60_000)

            # Der zweite Prozess nutzt denselben temporären Sperrpfad.
            pfade = {name: getattr(sk, name) for name in (
                "SPERR_DATEI", "ZEIGE_DATEI", "CONFIG_DATEI", "SCHLUESSEL_DATEI",
                "REGELN_DATEI", "WHITELIST_DATEI", "LOG_DATEI", "ZAEHLER_DATEI")}
            code = ("import spamkiller as sk; import spamkiller_qt as qt; "
                    f"vars(sk).update({pfade!r}); qt.hilfen.zeige_anfordern = lambda _: False; "
                    "raise SystemExit(qt.starten(['--qt']))")
            pythonpfade = [str(Path(__file__).resolve().parent)]
            if os.environ.get("PYTHONPATH"):
                pythonpfade.append(os.environ["PYTHONPATH"])
            with subprocess.Popen([sys.executable, "-B", "-c", code], cwd=self.tmp,
                                  env=dict(os.environ, PYTHONPATH=os.pathsep.join(pythonpfade))) as kind:
                try:
                    abwarten(lambda: kind.poll() is not None)
                    self.assertEqual(kind.returncode, 0)
                    abwarten(haupt.isVisible)
                finally:
                    if kind.poll() is None:
                        kind.kill()
            self.assertFalse(Path(sk.ZEIGE_DATEI).exists())
            abwarten(lambda: self.app.focusWidget() is haupt.kacheln["postfach"])
            self.ansage.assert_called_with("Spamkiller geöffnet")

            with patch.object(QApplication, "quit") as quit_app:
                for verstecken in (haupt.close, haupt.kacheln["beenden"].click,
                                   lambda: QTest.keyClick(haupt.kacheln["postfach"], Qt.Key.Key_Escape)):
                    verstecken()
                    self.assertFalse(haupt.isVisible())
                    self.assertTrue(controller.timer.isActive())
                    self.assertFalse(controller.stop_ev.is_set())
                    controller.fenster_zeigen()
                    self.app.processEvents()
                for sichtbar in (False, True):
                    hilfen.zeige_anfordern(sk.ZEIGE_DATEI + ".umschalten")
                    controller.aktualisieren()
                    self.assertEqual(haupt.isVisible(), sichtbar)
                quit_app.assert_not_called()
            return 0

        with patch.object(qt, "Controller", side_effect=bauen), \
                patch.object(QApplication, "exec", staticmethod(pruefen)):
            self.assertEqual(qt.starten(["--qt", "--versteckt"]), 0)
        self.assertFalse(Path(sk.SPERR_DATEI).exists())
        self.assertTrue(controller.stop_ev.is_set())
        self.assertFalse(controller.timer.isActive())
        self.assertFalse(controller.hinweis_timer.isActive())

    def test_programm_ganz_beenden_nur_nach_bestaetigung(self):
        controller = Controller(Mock(), self.ansage)
        self.fenster.append(controller.haupt)

        def aufraeumen():
            # tearDown hat das Hauptfenster und seine Timer bereits gelöscht.
            verbindung = Mock()
            controller.imap_verbindungen["test"] = (None, verbindung)
            with patch.object(controller.auftraege, "warten", wraps=controller.auftraege.warten) as warten:
                controller.herunterfahren()
                controller.herunterfahren()
                warten.assert_called_once_with()
            verbindung.trennen.assert_called_once_with()

        self.addCleanup(aufraeumen)
        dialog = EinstellungenDialog(controller.haupt, controller.cfg, self.auftraege,
                                       controller._beenden_fragen, self.ansage)
        self.fenster.append(dialog)
        zeigen(controller.haupt)
        zeigen(dialog)
        self.assertEqual(dialog.beenden.accessibleName(), "Programm ganz beenden")
        beobachtet = []

        def antworten(ja):
            frage = self.app.activeModalWidget()
            if isinstance(frage, QMessageBox):
                fokus = frage.focusWidget()
                beobachtet.append((frage.accessibleName(), frage.defaultButton().accessibleName(),
                                   fokus.accessibleName() if fokus else None))
                if ja:
                    frage.button(QMessageBox.StandardButton.Yes).click()
                else:
                    QTest.keyClick(frage, Qt.Key.Key_Escape)

        with patch.object(QApplication, "quit") as quit_app, patch.object(hilfen, "im_dienst", return_value=False):
            for ja in (False, True):
                sicherung = QTimer(dialog)
                sicherung.setSingleShot(True)
                sicherung.timeout.connect(
                    lambda: self.app.activeModalWidget() and self.app.activeModalWidget().reject())
                sicherung.start(1000)
                QTimer.singleShot(0, lambda ja=ja: antworten(ja))
                dialog.beenden.click()
                sicherung.stop()
                self.assertEqual(quit_app.call_count, int(ja))
        self.assertEqual(beobachtet, [("Spam-Killer beenden?", "Nein", "Nein")] * 2)

    def test_hilfe_f1_und_zoom(self):
        fenster, _ = self.hauptfenster()
        with patch.object(fenster, "dialog") as hilfe:
            QTest.keyClick(fenster.kacheln["postfach"], Qt.Key.Key_F1)
            hilfe.assert_called_once()
            self.assertIn("Umschalt+Tab", hilfe.call_args.args[1])
        QTest.keyClick(fenster.kacheln["postfach"], Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(fenster.zoom, 1.1)
        QTest.keyClick(fenster.kacheln["postfach"], Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(fenster.zoom, 1.0)

    def test_status_bei_zoom_im_mindestfenster(self):
        fenster, _ = self.hauptfenster()
        fenster.resize(fenster.minimumSize())
        fenster.setze_zoom(1.4)
        self.app.processEvents()
        feld = fenster.zahlen
        cursor = feld.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.assertIn("Insgesamt gelöscht", cursor.block().text())
        self.assertEqual(feld.verticalScrollBar().value(), 0)
        self.assertTrue(feld.viewport().rect().contains(feld.cursorRect(cursor)))

    def test_kachelabstand_skaliert_mit_zoom(self):
        fenster, _ = self.hauptfenster()
        for zoom, abstand in ((1.0, 20), (1.4, 28)):
            with self.subTest(zoom=zoom):
                fenster.setze_zoom(zoom)
                self.app.processEvents()
                erste = fenster.kacheln["postfach"].geometry().adjusted(5, 5, -5, -5)
                rechts = fenster.kacheln["protokoll"].geometry().adjusted(5, 5, -5, -5)
                unten = fenster.kacheln["whitelist"].geometry().adjusted(5, 5, -5, -5)
                self.assertEqual(rechts.left() - erste.right() - 1, abstand)
                self.assertEqual(unten.top() - erste.bottom() - 1, abstand)

    def test_mailtext_navigation_und_markierung(self):
        fenster = self.postfach()
        tabelle = fenster.tabelle
        rolle = Qt.ItemDataRole.AccessibleTextRole
        self.assertIs(self.app.focusWidget(), tabelle)
        index = tabelle.currentIndex()
        self.assertEqual(index.row(), 0)
        text = index.data(rolle)
        for feld in (*[MAILS[0][key] for key in ("absender", "betreff", "datum")],
                     "Whitelist", "nicht markiert"):
            self.assertIn(feld, text)
        QTest.keyClick(tabelle, Qt.Key.Key_Space)
        self.assertTrue(index.data(rolle).endswith(". markiert."))
        QTest.keyClick(tabelle, Qt.Key.Key_Down)
        self.assertIn("Einstufung: Spam", tabelle.currentIndex().data(rolle))
        QTest.keyClick(tabelle, Qt.Key.Key_End)
        self.assertIn("Einstufung: unbekannt", tabelle.currentIndex().data(rolle))
        QTest.keyClick(tabelle, Qt.Key.Key_Up)
        self.assertEqual(tabelle.currentIndex().row(), 1)
        QTest.keyClick(tabelle, Qt.Key.Key_Home)
        self.assertEqual(tabelle.currentIndex().row(), 0)
        fenster.modell.laden(MAILS * 25)
        fenster.fokussieren()
        QTest.keyClick(tabelle, Qt.Key.Key_PageDown)
        self.assertGreater(tabelle.currentIndex().row(), 0)
        self.assertTrue(tabelle.viewport().rect().intersects(tabelle.visualRect(tabelle.currentIndex())))
        QTest.keyClick(tabelle, Qt.Key.Key_PageUp)
        self.assertEqual(tabelle.currentIndex().row(), 0)

    def test_kontowechsel_und_postfach_tab_kette(self):
        fenster = self.postfach()
        fenster.konto_buttons[0].setFocus()
        folge = ["Privat", "Verein", "ALLE AUSWAEHLEN", "E-Mails", "Alle markieren",
                 "Keine markieren", "Lernen & Löschen", "Nur löschen", "Auf Whitelist",
                 "Neu laden", "Schließen", "Meldungen"]
        for name in folge:
            self.assertEqual(self.app.focusWidget().accessibleName(), name)
            QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Tab)
        knopf = fenster.konto_buttons[1]
        knopf.setFocus()
        QTest.keyClick(knopf, Qt.Key.Key_Return)
        abwarten(lambda: fenster.modell.rowCount() == 2)
        self.assertIs(self.app.focusWidget(), fenster.tabelle)
        self.assertEqual(fenster.tabelle.currentIndex().row(), 0)
        self.assertEqual(fenster.modell.mails[0], MAILS[1])

    def test_esc_fragt_mit_nein_als_standard(self):
        fenster = self.postfach()
        QTest.keyClick(fenster.tabelle, Qt.Key.Key_Space)
        ergebnis = []

        def nein_pruefen():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, QMessageBox):
                ergebnis.append((dialog.defaultButton().text(), dialog.focusWidget().text()))
                QTest.keyClick(dialog, Qt.Key.Key_Escape)

        QTimer.singleShot(0, nein_pruefen)
        QTimer.singleShot(500, lambda: self.app.activeModalWidget() and self.app.activeModalWidget().reject())
        QTest.keyClick(fenster.tabelle, Qt.Key.Key_Escape)
        self.assertEqual(ergebnis, [("Nein", "Nein")])
        self.assertTrue(fenster.isVisible())
        self.assertEqual(fenster.modell.markiert, {0})
        fenster.modell.alle(False)
        QTest.keyClick(fenster.tabelle, Qt.Key.Key_Escape)
        self.fenster.remove(fenster)

    def test_verspaetetes_worker_ergebnis_verwerfen(self):
        fenster = self.postfach()
        freigabe = threading.Event()
        erster_kontoaufruf = threading.Event()

        def spaet():
            erster_kontoaufruf.set()
            freigabe.wait(3)
            return MAILS

        verbindung = fenster.verbindungen[0][1]
        with patch.object(verbindung, "mails_laden", side_effect=spaet):
            fenster.neu_laden()
            try:
                abwarten(erster_kontoaufruf.is_set)
                fenster.wechseln(1)
                abwarten(lambda: fenster.modell.rowCount() == 2)
                self.ansage.reset_mock()
            finally:
                freigabe.set()
            abwarten(lambda: not self.auftraege.threads)
        self.assertEqual(fenster.modell.mails, MAILS[1:])
        self.ansage.assert_not_called()

    def test_review_fehler_und_tatsaechliche_verschiebeanzahl(self):
        fenster = self.postfach()
        verbindung = fenster.verbindungen[0][1]
        with patch.object(verbindung, "mails_laden", side_effect=OSError("Beispiel-Ladefehler")):
            fenster.neu_laden()
            abwarten(lambda: fenster.laufend is None)
        self.assertIn("Beispiel-Ladefehler", fenster.status.text())
        self.ansage.assert_called_with("Fehler: Beispiel-Ladefehler")
        fenster.neu_laden()
        abwarten(lambda: fenster.modell.rowCount() == 3)
        for lernend, anzahl, ausschnitt in (
                (True, 1, "1 Mail(s)"), (True, 0, "keine Mails"),
                (True, OSError("Beispiel-Löschfehler"), "Verschieben in den Papierkorb fehlgeschlagen."),
                (False, OSError("Beispiel-Löschfehler"), "Fehler: Beispiel-Löschfehler")):
            with self.subTest(lernend=lernend, anzahl=anzahl):
                fenster.modell.alle(True)
                with patch.object(fenster, "dialog", return_value=True) as dialog, \
                        patch.object(verbindung, "loeschen") as loeschen:
                    if isinstance(anzahl, Exception):
                        loeschen.side_effect = anzahl
                    else:
                        loeschen.return_value = anzahl
                    fenster.loeschen(lernend)
                    abwarten(lambda: fenster.laufend is None)
                    self.assertTrue(dialog.call_args.kwargs["frage"])
                self.assertIn(ausschnitt, fenster.status.text())
                self.assertIn(ausschnitt, self.ansage.call_args.args[0])
                self.assertIs(self.app.focusWidget(), fenster.tabelle)

    def test_teilausfall_und_gesamtzaehler(self):
        ersatz_config = {"konten": []}
        with patch.object(sk, "config_laden", return_value=ersatz_config), \
                patch.object(sk, "regeln_laden", return_value={"keywords": []}), \
                patch.object(sk, "whitelist_laden", return_value={"eintraege": []}), \
                patch.object(sk, "_zaehler", None), patch.object(sk, "CONFIG_WARNUNGEN", []):
            controller = Controller(Mock(), self.ansage)
            self.fenster.append(controller.haupt)
            try:
                sk.zaehler_addieren(9)
                controller.stats["status"] = "Login-Teilfehler"
                controller.laeuft = True
                controller.aktualisieren()
                controller.aktualisieren()
                self.assertIn("Störung", controller.haupt.status.text())
                self.assertIn("Insgesamt gelöscht: 9", controller.haupt.zahlen.toPlainText())
                self.ansage.assert_called_once()
                self.assertEqual(hilfen.Zaehler(sk.ZAEHLER_DATEI).gesamt(), 9)
            finally:
                controller.herunterfahren()


def bilder(ordner):
    if QApplication is None:
        raise SystemExit("PySide6 wird zum Erzeugen der Vergleichsbilder benötigt.")
    app = QApplication.instance() or QApplication(["spamkiller-bilder"])
    ordner.mkdir(parents=True, exist_ok=True)
    auftraege = Auftraege()
    ansage = Mock()
    haupt = Hauptfenster(HauptErsatz(), ansage, QRect(0, 0, 1920, 1080))
    review = postfach(auftraege, ansage)
    for name, fenster in (("haupt", haupt), ("postfach", review)):
        zeigen(fenster)
        if fenster is review:
            abwarten(lambda: review.modell.rowCount() == 3)
            review.modell.setData(review.modell.index(1, 0), Qt.CheckState.Checked,
                                  Qt.ItemDataRole.CheckStateRole)
        normal = fenster.size()
        for suffix, groesse, zoom in (("normal", normal, 1.0), ("minimum", fenster.minimumSize(), 1.0),
                                       ("zoom14", normal, 1.4)):
            fenster.resize(groesse)
            fenster.setze_zoom(zoom)
            app.processEvents()
            datei = ordner / f"qt_{name}_{suffix}.png"
            if not fenster.grab().save(str(datei)):
                raise OSError(f"Bild konnte nicht gespeichert werden: {datei}")
        fenster.hide()
    auftraege.warten()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--bilder":
        bilder(Path(sys.argv[2]))
    else:
        unittest.main()
