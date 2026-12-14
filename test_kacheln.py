"""Tests fuer das Kachel-Hauptfenster. Das Fenster wird in einem eigenen Prozess unter Xvfb
gebaut (kacheln_pruefen.py), damit auf dem echten Bildschirm nichts aufblitzt."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HIER = os.path.dirname(os.path.abspath(__file__))
GROESSEN = ["1000x1000", "1920x1080"]
REIHENFOLGE = ["postfach", "protokoll", "whitelist", "keywords", "pruefen", "liste",
               "einstellungen", "startstopp", "beenden"]
TITEL = ["Durchgeschlüpfte Mails", "Protokoll", "Whitelist", "Keywords verwalten",
         "Jetzt prüfen", "Spam-Liste laden", "Einstellungen", "Starten", "Beenden"]


def lauf():
    if not shutil.which("xvfb-run"):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        p = subprocess.run(
            ["xvfb-run", "-a", "-e", "/dev/stderr", "-s", "-screen 0 1920x1200x24", sys.executable,
             os.path.join(HIER, "kacheln_pruefen.py")] + GROESSEN,
            cwd=tmp, env=dict(os.environ, TMPDIR=tmp),
            capture_output=True, text=True, encoding="utf-8", timeout=180)
    if "Xvfb failed to start" in p.stderr or "Cannot establish any listening sockets" in p.stderr:
        raise unittest.SkipTest("Xvfb konnte im Testsystem nicht starten")
    for zeile in p.stdout.splitlines():
        if zeile.startswith("ERGEBNIS="):
            return json.loads(zeile[len("ERGEBNIS="):])
    raise AssertionError("keine Ausgabe vom Pruefprogramm: " + p.stderr[-600:])


class TestKacheln(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.erg = lauf()

    def setUp(self):
        if self.erg is None:
            self.skipTest("xvfb-run fehlt")

    def test_alle_eintraege_in_fester_reihenfolge(self):
        self.assertEqual([k["name"] for k in self.erg["kacheln"]], REIHENFOLGE)
        self.assertEqual([k["text"].split("\n")[0] for k in self.erg["kacheln"]], TITEL)

    def test_tab_reihenfolge_ist_lesereihenfolge(self):
        # Tab springt von Kachel zu Kachel in Listenreihenfolge, danach wieder zum Statusblock
        self.assertEqual(self.erg["tab_naechste"], "zustand")

    def test_zugaengliche_namen_titel_plus_untertitel(self):
        for k in self.erg["kacheln"]:
            titel, _, untertitel = k["text"].partition("\n")
            self.assertTrue(titel and untertitel, k)
            self.assertEqual(k["state"], "normal")
        erste = self.erg["kacheln"][0]["text"]
        self.assertIn("Übersehene Spam-Mails markieren, das Programm lernt daraus.", erste)

    def test_schreibweisen(self):
        alle = " ".join(k["text"] for k in self.erg["kacheln"])
        self.assertNotIn("pruefen", alle)
        self.assertNotIn("Postfach anzeigen", alle)

    def test_keine_bildlaufleiste_und_alles_sichtbar(self):
        for m in self.erg["messungen"]:
            self.assertEqual(m["scrollbars"], [], m)
            self.assertLessEqual(m["kacheln_unten"], m["fensterhoehe"], m)

    def test_enter_und_leertaste_loesen_aus(self):
        self.assertEqual(self.erg["enter"], 1)
        self.assertEqual(len(self.erg["ausgeloest"]), 2)

    def test_statusblock_farbe_und_text(self):
        self.assertEqual(self.erg["zustand"], "Gestoppt")
        self.assertIn("Heute gelöscht: ", self.erg["info"])
        self.assertIn("Insgesamt gelöscht: ", self.erg["info"])
        self.assertIn("Letzte Prüfung: ", self.erg["info"])
        f = self.erg["farben"]
        self.assertEqual(f["aktiv"], "#00c896")      # grün
        self.assertEqual(f["pause"], "#ffd166")      # gelb
        self.assertEqual(f["stoerung"], "#ff4757")   # rot
        self.assertEqual(self.erg["pause_text"][0], "pause")
        self.assertIn("Pause", self.erg["pause_text"][1])
        self.assertEqual(self.erg["stoerung_text"][0], "stoerung")
        self.assertIn("Störung", self.erg["stoerung_text"][1])


class TestQuelltext(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(HIER, "spamkiller.py"), encoding="utf-8") as f:
            cls.q = f.read()

    def test_keine_feste_pixelgroesse_fuer_kacheln(self):
        a = self.q.index("    def _hauptfenster_bauen")
        b = self.q.index("    def _kachel_faerben")
        self.assertNotRegex(self.q[a:b], r"\.config\([^)]*(width|height)=\d")

    def test_jede_kachel_hat_eigene_farbe(self):
        a = self.q.index("KACHEL_FARBEN = {")
        farben = self.q[a:self.q.index("}", a)]
        import re
        werte = re.findall(r'"#[0-9a-f]{6}"', farben)
        self.assertEqual(len(werte), 9)
        self.assertEqual(len(set(werte)), 9)


if __name__ == "__main__":
    unittest.main()
