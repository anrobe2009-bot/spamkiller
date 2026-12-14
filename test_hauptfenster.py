"""Tests fuer programm_hilfen (Zaehler, Sperrdatei): ohne Oberflaeche, Netz und echte Konten."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import programm_hilfen as h

PROTOKOLL = (
    "[20.06 10:54:46] E-Mail Aufräumer gestartet\n"
    "[20.06 10:54:46] 🗑  Beispiel <a@example.invalid> | Betreff eins [Keyword]\n"
    "[20.06 10:54:47] 🗑  Beispiel <b@example.invalid> | Betreff zwei [Domain]\n"
    "[16.10 14:44:36] ━━━ Prüfung startet ━━━\n"
    "[16.10 14:44:37] 🗑  Beispiel <c@example.invalid> | Betreff drei [Absender]\n"
    "[16.10 14:44:38] ✅ Postfach sauber\n"
    "kaputte Zeile ohne Zeitstempel 🗑\n"
)


class Basis(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ordner = self._tmp.name
        self.zpfad = os.path.join(self.ordner, "zaehler.json")
        self.ppfad = os.path.join(self.ordner, "protokoll.txt")
        self.jetzt = datetime(2026, 10, 16, 15, 0, 0)

    def uhr(self):
        return self.jetzt

    def protokoll(self, text=PROTOKOLL):
        with open(self.ppfad, "w", encoding="utf-8") as f:
            f.write(text)


class TestZaehler(Basis):
    def test_startwert_aus_protokoll(self):
        self.protokoll()
        z = h.Zaehler(self.zpfad, self.ppfad, jetzt=self.uhr)
        self.assertEqual(z.gesamt(), 3)
        self.assertEqual(z.heute(), 1)   # nur die Zeile vom 16.10.
        self.assertTrue(os.path.exists(self.zpfad))

    def test_ohne_protokoll_null(self):
        z = h.Zaehler(self.zpfad, self.ppfad, jetzt=self.uhr)
        self.assertEqual((z.gesamt(), z.heute()), (0, 0))

    def test_addieren_und_dauerhaft(self):
        z = h.Zaehler(self.zpfad, jetzt=self.uhr)
        z.addieren(4)
        z.addieren(0)
        z.addieren(-2)
        z.addieren(1)
        z2 = h.Zaehler(self.zpfad, jetzt=self.uhr)
        self.assertEqual((z2.gesamt(), z2.heute()), (5, 5))

    def test_protokoll_leeren_aendert_zaehler_nicht(self):
        self.protokoll()
        h.Zaehler(self.zpfad, self.ppfad, jetzt=self.uhr)
        self.protokoll("")
        z = h.Zaehler(self.zpfad, self.ppfad, jetzt=self.uhr)
        self.assertEqual(z.gesamt(), 3)

    def test_neuer_tag_beginnt_bei_null(self):
        z = h.Zaehler(self.zpfad, jetzt=self.uhr)
        z.addieren(7)
        self.jetzt = datetime(2026, 10, 17, 8, 0, 0)
        self.assertEqual((z.heute(), z.gesamt()), (0, 7))
        z.addieren(2)
        self.assertEqual((z.heute(), z.gesamt()), (2, 9))

    def test_alte_tage_werden_gekuerzt(self):
        z = h.Zaehler(self.zpfad, jetzt=self.uhr)
        z._daten["tage"] = {f"2020-01-{i:02d}": 1 for i in range(1, 29)}
        z._daten["tage"].update({f"2020-02-{i:02d}": 1 for i in range(1, 29)})
        z._daten["tage"].update({f"2020-03-{i:02d}": 1 for i in range(1, 29)})
        z.addieren(1)
        self.assertLessEqual(len(z._daten["tage"]), h.TAGE_BEHALTEN)
        self.assertEqual(z.heute(), 1)

    def test_kaputte_datei_faellt_auf_protokoll_zurueck(self):
        self.protokoll()
        with open(self.zpfad, "w") as f:
            f.write("{kaputt")
        z = h.Zaehler(self.zpfad, self.ppfad, jetzt=self.uhr)
        self.assertEqual(z.gesamt(), 3)
        with open(self.zpfad, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["gesamt"], 3)


class TestSperre(Basis):
    def setUp(self):
        super().setUp()
        self.pfad = os.path.join(self.ordner, "spamkiller.lock")

    def toter_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid

    def test_erwerben_und_freigeben(self):
        s = h.Sperre(self.pfad)
        self.assertEqual(s.erwerben(), (True, 0))
        with open(self.pfad) as f:
            self.assertEqual(int(f.read()), os.getpid())
        s.freigeben()
        self.assertFalse(os.path.exists(self.pfad))

    def test_zweite_fassung_wird_abgewiesen(self):
        erste = h.Sperre(self.pfad, pid=os.getpid())
        self.assertTrue(erste.erwerben()[0])
        zweite = h.Sperre(self.pfad, pid=os.getpid() + 100000)
        ok, pid = zweite.erwerben()
        self.assertFalse(ok)
        self.assertEqual(pid, os.getpid())
        zweite.freigeben()   # darf fremde Sperre nicht loeschen
        self.assertTrue(os.path.exists(self.pfad))
        erste.freigeben()

    def test_verwaiste_sperre_wird_ersetzt(self):
        with open(self.pfad, "w") as f:
            f.write(str(self.toter_pid()))
        s = h.Sperre(self.pfad)
        self.assertEqual(s.erwerben(), (True, 0))
        with open(self.pfad) as f:
            self.assertEqual(int(f.read()), os.getpid())
        s.freigeben()

    def test_muell_in_sperrdatei_wird_ersetzt(self):
        with open(self.pfad, "w") as f:
            f.write("kein-pid")
        self.assertTrue(h.Sperre(self.pfad).erwerben()[0])

    @unittest.skipUnless(os.path.isdir("/proc/self"), "nur Linux")
    def test_wiederverwendete_nummer_anderer_programme_blockiert_nicht(self):
        with open(self.pfad, "w") as f:
            f.write(str(os.getpid()))   # lebt, heisst aber nicht "spamkiller"
        s = h.Sperre(self.pfad, namensteil="gibt-es-nicht-xyz", pid=os.getpid() + 100000)
        self.assertTrue(s.erwerben()[0])

    def test_prozess_lebt(self):
        self.assertTrue(h.prozess_lebt(os.getpid()))
        self.assertFalse(h.prozess_lebt(self.toter_pid()))
        self.assertFalse(h.prozess_lebt(0))



class TestAufrufUndSignal(Basis):
    def test_versteckt_erkannt(self):
        self.assertTrue(h.argumente_lesen(["--versteckt"])["versteckt"])
        self.assertTrue(h.argumente_lesen(["x", "--versteckt"])["versteckt"])

    def test_ohne_zusatz_sichtbar(self):
        self.assertFalse(h.argumente_lesen([])["versteckt"])
        self.assertFalse(h.argumente_lesen(["--unbekannt"])["versteckt"])

    def test_signaldatei_weg(self):
        pfad = os.path.join(self.ordner, "spamkiller.zeigen")
        self.assertFalse(h.zeige_abholen(pfad))        # nichts angefordert
        self.assertTrue(h.zeige_anfordern(pfad))
        self.assertTrue(h.zeige_abholen(pfad))         # genau einmal
        self.assertFalse(h.zeige_abholen(pfad))
        self.assertFalse(os.path.exists(pfad))

    def test_mehrfache_anforderung_zaehlt_einmal(self):
        pfad = os.path.join(self.ordner, "spamkiller.zeigen")
        h.zeige_anfordern(pfad)
        h.zeige_anfordern(pfad)
        self.assertTrue(h.zeige_abholen(pfad))
        self.assertFalse(h.zeige_abholen(pfad))

    def test_anforderung_ohne_ordner_meldet_false(self):
        self.assertFalse(h.zeige_anfordern(os.path.join(self.ordner, "gibt-es-nicht", "x")))


class TestVerstecken(unittest.TestCase):
    """Der Quelltext von spamkiller.py muss Schliessen/Beenden auf Verstecken legen."""

    @classmethod
    def setUpClass(cls):
        pfad = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spamkiller.py")
        with open(pfad, encoding="utf-8") as f:
            cls.quelle = f.read()

    def test_fenster_x_versteckt(self):
        self.assertIn('r.protocol("WM_DELETE_WINDOW", self._fenster_verstecken)', self.quelle)

    def test_beenden_versteckt_ganz_beenden_fragt(self):
        self.assertRegex(self.quelle, r'"beenden",\s+"Beenden",\s+"Fenster schließen, Prüfung läuft weiter\.",\s+self\._fenster_verstecken')
        # Ganz beenden gibt es nicht mehr im Hauptfenster, nur in den Einstellungen.
        self.assertNotIn('"ganz_beenden"', self.quelle)
        self.assertIn("Programm ganz beenden", self.quelle)

    def test_verstecken_ruft_kein_beenden(self):
        start = self.quelle.index("def _fenster_verstecken")
        ende = self.quelle.index("\n    def ", start + 10)
        rumpf = self.quelle[start:ende]
        self.assertIn("withdraw()", rumpf)
        self.assertNotIn("_beenden", rumpf)
        self.assertNotIn("quit()", rumpf)

    def test_versteckt_startet_ohne_fenster(self):
        self.assertIn("if versteckt:\n            self.root.withdraw()", self.quelle)
        self.assertIn('App(versteckt=_args["versteckt"])', self.quelle)


class TestFehlerkorrekturen(Basis):
    def setUp(self):
        super().setUp()
        with patch.dict(sys.modules, {"pystray": Mock()}):
            import spamkiller as sk
        self.sk = sk
        for name in ("log_schreiben", "regeln_speichern"):
            p = patch.object(sk, name)
            p.start()
            self.addCleanup(p.stop)

    def review(self):
        mail = {"id": b"1", "absender": "test@example.invalid", "betreff": "Test"}
        callbacks = []
        fenster = SimpleNamespace(
            liste=Mock(winfo_children=lambda: []), info=Mock(), imap=Mock(),
            regeln={"absender": [mail["absender"]], "keywords": []},
            _markierte=lambda: [(0, mail)], _laden=Mock(), _aufbauen=Mock(),
            after=lambda zeit, callback: callbacks.append(callback),
        )
        return fenster, callbacks

    def test_review_fehlercallbacks_nach_except(self):
        sk = self.sk
        with patch.object(sk.threading, "Thread", side_effect=lambda target, daemon:
                          SimpleNamespace(start=target)), patch.object(sk.messagebox, "askyesno", return_value=True):
            for name in ("_laden", "_lernen_und_loeschen", "_nur_loeschen"):
                with self.subTest(name=name):
                    fenster, callbacks = self.review()
                    fenster.imap.mails_laden.side_effect = OSError("Testfehler")
                    fenster.imap.loeschen.side_effect = OSError("Testfehler")
                    getattr(sk.ReviewFenster, name)(fenster)
                    self.assertEqual(len(callbacks), 1)
                    callbacks[0]()
                    self.assertIn("Testfehler", fenster.info.config.call_args.kwargs["text"])
                    self.assertEqual(fenster.info.config.call_args.kwargs["fg"], sk.ROT)

    def test_spamliste_downloadfehler_und_erfolg(self):
        sk = self.sk
        with patch.object(sk.tk, "Toplevel"), patch.object(sk.tk, "Label") as label, \
                patch.object(sk, "zoom_aktivieren"), patch.object(sk, "hg_button") as button, \
                patch.object(sk.threading, "Thread", side_effect=lambda target, daemon:
                             SimpleNamespace(start=target)), \
                patch.object(sk.urllib.request, "urlopen") as urlopen:
            app = SimpleNamespace(root=Mock(), regeln={"domains": []})
            sk.App._liste_fenster(app)
            herunterladen = button.call_args.kwargs["command"]
            status = label.return_value.config
            urlopen.side_effect = OSError("Download unterbrochen")
            herunterladen()
            self.assertIn("Download unterbrochen", status.call_args.kwargs["text"])
            self.assertEqual(status.call_args.kwargs["fg"], sk.ROT)
            sk.regeln_speichern.assert_not_called()
            urlopen.side_effect = None
            urlopen.return_value.__enter__.return_value.read.return_value = b"spam.example"
            sk.regeln_speichern.side_effect = OSError("Speichern fehlgeschlagen")
            herunterladen()
            self.assertIn("Speichern fehlgeschlagen", status.call_args.kwargs["text"])
            self.assertEqual(app.regeln["domains"], [])
            sk.regeln_speichern.side_effect = None
            herunterladen()
            self.assertIn("1 Spam-Domains geladen", status.call_args.kwargs["text"])
            self.assertEqual(app.regeln["domains"], ["spam.example"])

    def test_lernen_meldet_tatsaechlich_verschobene_mails(self):
        sk = self.sk
        with patch.object(sk.threading, "Thread", side_effect=lambda target, daemon:
                          SimpleNamespace(start=target)), patch.object(sk, "messagebox") as meldung:
            for anzahl, dialog, text in ((0, "showwarning", "keine Mails"), (1, "showinfo", "1 Mail")):
                with self.subTest(anzahl=anzahl):
                    meldung.reset_mock()
                    fenster, callbacks = self.review()
                    markierte = fenster._markierte()
                    markierte.append((1, {**markierte[0][1], "id": b"2"}))
                    fenster._markierte = lambda: markierte
                    fenster.imap.loeschen.return_value = anzahl
                    sk.ReviewFenster._lernen_und_loeschen(fenster)
                    for callback in callbacks:
                        callback()
                    self.assertIn(text, getattr(meldung, dialog).call_args.args[1])
                    self.assertEqual(meldung.showinfo.call_count, int(anzahl > 0))

        with patch.object(sk, "zaehler_addieren") as addieren:
            for befehl in ("store", "expunge"):
                with self.subTest(befehl=befehl):
                    conn = sk.IMAPVerbindung("test", 993)
                    conn._papierkorb = "Papierkorb"
                    conn._mail = Mock(copy=Mock(return_value=("OK", [])),
                                      store=Mock(return_value=("OK", [])),
                                      expunge=Mock(return_value=("OK", [])))
                    getattr(conn._mail, befehl).return_value = ("NO", [])
                    with self.assertRaises(RuntimeError):
                        conn._in_papierkorb([b"1"])
                    addieren.assert_not_called()

    def test_gesamtzaehler_in_protokoll_und_hauptfenster(self):
        sk = self.sk
        pfad = os.path.join(self._tmp.name, "zaehler.json")
        h.Zaehler(pfad).addieren(7)
        fenster = SimpleNamespace(**{name: Mock() for name in (
            "lbl_gesamt", "lbl_geloescht", "lbl_whitelist", "lbl_unbekannt", "lbl_total_del")},
            stats={"letzter": "–"})
        with patch.object(sk, "_zaehler", h.Zaehler(pfad)):
            sk.zaehler_addieren(2)
            sk.ProtokolFenster._stats_aktualisieren(fenster)
            fenster.lbl_total_del.config.assert_called_once_with(text="9")
            self.assertIn("Insgesamt gelöscht: 9", sk.App._info_text(fenster))

    def test_login_teilausfall_bleibt_nach_pruefung_sichtbar(self):
        sk = self.sk
        app = sk.App.__new__(sk.App)
        app.cfg = {"konten": [
            {"email": "eins@example.invalid", "passwort": "test", "server": "test"},
            {"email": "zwei@example.invalid", "passwort": "test", "server": "test"},
        ]}
        app.stop_ev = sk.threading.Event()
        app.imap_verbindungen = {}
        app.stats = {"geloescht": 0}
        app.pause = h.Pause()
        app.regeln = app.whitelist = {}
        gut = Mock(aufraeumen=Mock(return_value=(0, 0)))
        schlecht = Mock(verbinden=Mock(side_effect=OSError("Anmeldung abgelehnt")))
        zustaende = []

        def nach_pruefung(sekunden):
            zustaende.append(app._zustand())
            app.stop_ev.set()

        with patch.object(sk.threading, "Thread", side_effect=lambda target, daemon:
                          SimpleNamespace(start=target)), \
                patch.object(sk, "IMAPVerbindung", side_effect=[gut, schlecht]), \
                patch.object(sk.time, "sleep", side_effect=nach_pruefung):
            app._starten()
        self.assertEqual(zustaende, [
            ("stoerung", "Störung:\nAnmeldung bei mindestens einem Konto fehlgeschlagen")])
        self.assertEqual(app._zustand(), ("gestoppt", "Gestoppt"))


if __name__ == "__main__":
    unittest.main()
