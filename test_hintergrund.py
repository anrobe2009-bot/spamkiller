"""Tests fuer den Hintergrundbetrieb: Tray-Menue, Pause, Verstecken, Sperre.
Ohne Oberflaeche, Netz und echte Konten; Zeit und Prozesse sind Attrappen."""
import os
import signal
import sys
import tempfile
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
import programm_hilfen as h


def lesen(name):
    with open(os.path.join(HIER, name), encoding="utf-8") as f:
        return f.read()


class TestQuelltext(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q = lesen("spamkiller.py")
        a = cls.q.index("    def _tray_aufbauen")
        cls.menue = cls.q[a:cls.q.index("    def _tray_status", a)]

    def test_menue_ohne_beenden(self):
        self.assertNotRegex(self.menue.lower(), "beenden\"")
        self.assertNotIn("_cb_beenden", self.q)

    def test_menue_eintraege(self):
        for t in ("Fenster öffnen", "Durchgeschlüpfte Mails prüfen"):
            self.assertIn(t, self.menue)
        self.assertIn("_tray_zaehler()", self.menue)
        self.assertIn("_pause_text()", self.menue)
        self.assertIn('Gelöschte Mails: ', self.q)
        self.assertIn('"Pause 1 Stunde"', self.q)

    def test_postfach_direkt(self):
        a = self.q.index("def _postfach_oeffnen")
        self.assertIn("self._postfach_fenster()", self.q[a:a + 400])

    def test_ganz_beenden_nur_in_einstellungen(self):
        a = self.q.index("class EinstellungenFenster")
        b = self.q.index("class KontoWahlFenster")
        self.assertIn("Programm ganz beenden", self.q[a:b])
        self.assertEqual(self.q.count("Programm ganz beenden"), 1)

    def test_beenden_fragt_zurueck(self):
        a = self.q.index("def _beenden_fragen")
        self.assertIn("askyesno", self.q[a:a + 400])

    def test_fenster_schliessen_versteckt_nur(self):
        a = self.q.index("def _fenster_verstecken")
        rumpf = self.q[a:self.q.index("\n    def ", a + 10)]
        self.assertIn("withdraw()", rumpf)
        self.assertNotIn("quit()", rumpf)
        self.assertNotIn("_beenden", rumpf)
        self.assertIn('protocol("WM_DELETE_WINDOW", self._fenster_verstecken)', self.q)

    def test_keine_inline_handler_oder_skripte(self):
        self.assertNotIn("<script", self.q)

    def test_tray_laeuft_im_eigenen_thread(self):
        # run_detached startet unter Linux keine Schleife, das Symbol erschiene nie.
        self.assertNotIn("run_detached()", self.q)
        self.assertIn("target=self.icon.run", self.q)

    def test_symbol_ist_s_wie_bei_assistenz(self):
        self.assertIn('"S"', self.q)
        self.assertIn("256", self.q)
        self.assertIn("#ffd166", self.q)


class TestSymbol(unittest.TestCase):
    def test_bild_hat_goldene_scheibe_und_dunkles_s(self):
        try:
            import spamkiller as sk
        except Exception:   # Tk ohne Anzeige: Modul nicht ladbar
            self.skipTest("Modul nicht ladbar")
        img = sk.icon_bild()
        self.assertEqual(img.size, (256, 256))
        self.assertEqual(img.getpixel((128, 20))[:3], (0xff, 0xd1, 0x66))
        dunkel = sum(1 for p in img.getdata() if p[:3] == (0x0a, 0x0f, 0x14) and p[3] > 0)
        self.assertGreater(dunkel, 2000)


class Uhr:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestPause(unittest.TestCase):
    def test_pause_laeuft_nach_einer_stunde_ab(self):
        u = Uhr()
        p = h.Pause(uhr=u)
        self.assertFalse(p.aktiv())
        p.starten()
        self.assertTrue(p.aktiv())
        self.assertEqual(p.rest_minuten(), 60)
        u.t += 3599
        self.assertTrue(p.aktiv())
        u.t += 2
        self.assertFalse(p.aktiv())
        self.assertEqual(p.rest_minuten(), 0)

    def test_pause_aufheben(self):
        u = Uhr()
        p = h.Pause(uhr=u)
        p.starten()
        p.aufheben()
        self.assertFalse(p.aktiv())


class TestSperre(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.pfad = os.path.join(self._t.name, "x.lock")

    def test_verwaiste_sperre_wird_ersetzt(self):
        with open(self.pfad, "w") as f:
            f.write("999999999")
        s = h.Sperre(self.pfad, namensteil="x")
        self.assertEqual(s.erwerben(), (True, 0))

    def test_lebende_frische_fassung_blockiert(self):
        with open(self.pfad, "w") as f:
            f.write(str(os.getpid()))
        u = Uhr()
        u.t = os.path.getmtime(self.pfad) + 10
        s = h.Sperre(self.pfad, pid=os.getpid() + 1, uhr=u, beenden=lambda p: self.fail("nicht beenden"))
        self.assertEqual(s.erwerben(), (False, os.getpid()))

    def test_haengende_fassung_wird_abgeloest(self):
        with open(self.pfad, "w") as f:
            f.write(str(os.getpid()))
        u = Uhr()
        u.t = os.path.getmtime(self.pfad) + h.HAENGER_NACH + 5
        beendet = []
        s = h.Sperre(self.pfad, pid=os.getpid() + 1, uhr=u, beenden=lambda p: beendet.append(p) or True)
        self.assertEqual(s.erwerben(), (True, 0))
        self.assertEqual(beendet, [os.getpid()])

    def test_haengende_fassung_nicht_beendbar_blockiert(self):
        with open(self.pfad, "w") as f:
            f.write(str(os.getpid()))
        u = Uhr()
        u.t = os.path.getmtime(self.pfad) + h.HAENGER_NACH + 5
        s = h.Sperre(self.pfad, pid=os.getpid() + 1, uhr=u, beenden=lambda p: False)
        self.assertFalse(s.erwerben()[0])

    def test_herzschlag_haelt_frisch(self):
        u = Uhr()
        s = h.Sperre(self.pfad, uhr=u)
        s.erwerben()
        os.utime(self.pfad, (1, 1))
        u.t += h.HERZSCHLAG_ALLE + 1
        self.assertTrue(s.herzschlag())
        self.assertGreater(os.path.getmtime(self.pfad), 1000)
        self.assertFalse(s.herzschlag())   # zu frueh fuer den naechsten

    @unittest.skipUnless(hasattr(signal, "SIGKILL"), "POSIX-Signale")
    def test_prozess_beenden_term_dann_kill(self):
        signale = []
        ok = h.prozess_beenden(4242, warten=0.5, schlafen=lambda t: None,
                               lebt=lambda p: False if len(signale) > 1 else True,
                               senden=lambda p, s: signale.append(s))
        self.assertTrue(ok)
        self.assertEqual(len(signale), 2)

    def test_zeigen_wartet_auf_dienst(self):
        with open(self.pfad, "w") as f:
            f.write(str(os.getpid()))
        sig = os.path.join(self._t.name, "z")
        self.assertTrue(h.zeigen_mit_warten(self.pfad, sig, namensteil=None, schlafen=lambda t: None))
        self.assertTrue(os.path.exists(sig))

    def test_zeigen_gibt_auf_ohne_dienst(self):
        sig = os.path.join(self._t.name, "z")
        self.assertFalse(h.zeigen_mit_warten(self.pfad, sig, maximal=2, schlafen=lambda t: None))


class TestDienstBeenden(unittest.TestCase):
    def test_nur_im_dienst(self):
        self.assertFalse(h.im_dienst({}))
        self.assertTrue(h.im_dienst({"INVOCATION_ID": "a", "SPAMKILLER_DIENST": "1"}))

    @unittest.skipUnless(sys.platform.startswith("linux"), "systemd unter Linux")
    def test_dienst_anhalten_ruft_systemctl_stop(self):
        aufrufe = []
        class R: returncode = 0
        h.dienst_anhalten(lambda cmd, **k: aufrufe.append(cmd) or R())
        self.assertEqual(aufrufe[0][:3], ["systemctl", "--user", "stop"])

    def test_argumente(self):
        self.assertTrue(h.argumente_lesen(["--zeigen"])["zeigen"])
        self.assertFalse(h.argumente_lesen([])["zeigen"])


if __name__ == "__main__":
    unittest.main()
