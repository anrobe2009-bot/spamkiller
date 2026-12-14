"""Tests fuer passwort_krypto: ohne Netz, ohne echte Konten, nur erfundene Werte."""
import base64
import json
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import passwort_krypto as k

BEISPIEL_PW = "Beispiel-Passwort-123"
BEISPIEL_ADR = "test@example.invalid"


def rohlesen(pfad):
    with open(pfad, "rb") as f:
        return f.read()


def b64(s):
    return base64.b64encode(s.encode()).decode()


class Basis(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ordner = os.path.join(self._tmp.name, "daten")
        os.mkdir(self.ordner)
        self.cfg = os.path.join(self.ordner, "config.json")
        self.key = k.schluessel_pfad(self.ordner)

    def schreibe(self, d):
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump(d, f)

    def lies(self):
        with open(self.cfg, encoding="utf-8") as f:
            return json.load(f)

    def alt_config(self, extra_top=True):
        d = {"konten": [{"name": "A", "email": BEISPIEL_ADR, "passwort": b64(BEISPIEL_PW)},
                        {"name": "B", "email": BEISPIEL_ADR, "passwort": b64("zweites-Passwort")}],
             "intervall": 30}
        if extra_top:
            d["passwort"] = b64("drittes-Passwort")
        self.schreibe(d)


class TestKrypto(Basis):
    def test_rundlauf(self):
        s = k.schluessel_laden(self.key, erzeugen=True)
        c = k.verschluesseln(BEISPIEL_PW, s)
        self.assertTrue(c.startswith(k.PRAEFIX))
        self.assertNotIn(BEISPIEL_PW, c)
        self.assertEqual(k.entschluesseln(c, s), BEISPIEL_PW)

    def test_nonce_zufaellig(self):
        s = k.schluessel_laden(self.key, erzeugen=True)
        self.assertNotEqual(k.verschluesseln("x", s), k.verschluesseln("x", s))

    def test_umlaute(self):
        s = k.schluessel_laden(self.key, erzeugen=True)
        self.assertEqual(k.entschluesseln(k.verschluesseln("Ärger-ß-€", s), s), "Ärger-ß-€")

    def test_manipuliert_wird_abgelehnt(self):
        s = k.schluessel_laden(self.key, erzeugen=True)
        roh = bytearray(base64.b64decode(k.verschluesseln(BEISPIEL_PW, s)[len(k.PRAEFIX):]))
        roh[-1] ^= 1
        with self.assertRaises(k.EntschluesselungFehlgeschlagen):
            k.entschluesseln(k.PRAEFIX + base64.b64encode(bytes(roh)).decode(), s)

    def test_falscher_schluessel(self):
        s = k.schluessel_laden(self.key, erzeugen=True)
        c = k.verschluesseln(BEISPIEL_PW, s)
        with self.assertRaises(k.EntschluesselungFehlgeschlagen):
            k.entschluesseln(c, os.urandom(32))

    def test_schluessel_wird_nicht_ueberschrieben(self):
        a = k.schluessel_laden(self.key, erzeugen=True)
        b = k.schluessel_laden(self.key, erzeugen=True)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 32)
        with self.assertRaises(FileExistsError):
            k.schluessel_erzeugen(self.key)


class TestRechte(Basis):
    @unittest.skipIf(os.name == "nt", "POSIX-Rechte")
    def test_rechte(self):
        k.schluessel_laden(self.key, erzeugen=True)
        self.assertEqual(stat.S_IMODE(os.stat(self.key).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.ordner).st_mode), 0o700)
        self.alt_config()
        os.chmod(self.cfg, 0o644)
        k.config_datei_umstellen(self.cfg, self.key)
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg).st_mode), 0o600)


class TestUmstellung(Basis):
    def test_einmalige_umstellung(self):
        self.alt_config()
        self.assertFalse(os.path.exists(self.key))
        self.assertEqual(k.config_datei_umstellen(self.cfg, self.key), 3)
        d = self.lies()
        for e in k.eintraege(d):
            self.assertTrue(k.ist_verschluesselt(e["passwort"]))
        text = json.dumps(d)
        for alt in (BEISPIEL_PW, b64(BEISPIEL_PW), b64("drittes-Passwort")):
            self.assertNotIn(alt, text)
        self.assertEqual(d["konten"][0]["email"], BEISPIEL_ADR)
        # zweiter Lauf: nichts mehr zu tun, Datei bleibt gleich
        vorher = rohlesen(self.cfg)
        self.assertEqual(k.config_datei_umstellen(self.cfg, self.key), 0)
        self.assertEqual(rohlesen(self.cfg), vorher)

    def test_entschluesseln_nach_umstellung(self):
        self.alt_config()
        k.config_datei_umstellen(self.cfg, self.key)
        d = self.lies()
        self.assertEqual(k.config_entschluesseln(d, self.key), 0)
        self.assertEqual(d["konten"][0]["passwort"], BEISPIEL_PW)
        self.assertEqual(d["passwort"], "drittes-Passwort")

    def test_rueckpruefung_scheitert_config_unveraendert(self):
        self.alt_config()
        vorher = rohlesen(self.cfg)
        original = k.entschluesseln

        def kaputt(text, schluessel):
            return "falsch"
        k.entschluesseln = kaputt
        try:
            with self.assertRaises(k.UmstellungAbgebrochen):
                k.config_datei_umstellen(self.cfg, self.key)
        finally:
            k.entschluesseln = original
        self.assertEqual(rohlesen(self.cfg), vorher)
        self.assertEqual([f for f in os.listdir(self.ordner) if f.endswith(".tmp")], [])

    def test_schreibfehler_config_unveraendert(self):
        self.alt_config()
        vorher = rohlesen(self.cfg)
        original = k.schreiben_atomar

        def kaputt(pfad, daten):
            raise OSError("simuliert")
        k.schreiben_atomar = kaputt
        try:
            with self.assertRaises(k.UmstellungAbgebrochen):
                k.config_datei_umstellen(self.cfg, self.key)
        finally:
            k.schreiben_atomar = original
        self.assertEqual(rohlesen(self.cfg), vorher)

    def test_kaputte_json_bleibt_unberuehrt(self):
        with open(self.cfg, "w") as f:
            f.write("{kaputt")
        with self.assertRaises(k.UmstellungAbgebrochen):
            k.config_datei_umstellen(self.cfg, self.key)
        self.assertEqual(rohlesen(self.cfg), b"{kaputt")

    def test_neu_speichern_verschluesselt(self):
        cfg = {"konten": [{"name": "N", "email": BEISPIEL_ADR, "passwort": "neu-Passwort"}]}
        aus = k.config_verschluesseln(cfg, self.key)
        self.assertTrue(k.ist_verschluesselt(aus["konten"][0]["passwort"]))
        self.assertNotIn("neu-Passwort", json.dumps(aus))
        self.assertEqual(cfg["konten"][0]["passwort"], "neu-Passwort")


class TestSchluesselFehlt(Basis):
    def vorbereiten(self):
        self.alt_config(extra_top=False)
        k.config_datei_umstellen(self.cfg, self.key)
        os.remove(self.key)
        return self.lies()

    def test_fehlender_schluessel_wird_gemeldet(self):
        d = self.vorbereiten()
        self.assertEqual(k.config_entschluesseln(d, self.key), 2)
        for e in d["konten"]:
            self.assertEqual(e["passwort"], "")
            self.assertTrue(e["_pw_unlesbar"])
        self.assertFalse(os.path.exists(self.key))  # nicht stillschweigend neu erzeugt

    def test_schluessel_laden_ohne_erzeugen(self):
        with self.assertRaises(k.SchluesselFehlt):
            k.schluessel_laden(self.key)

    def test_unlesbare_bleiben_beim_speichern_erhalten(self):
        d = self.vorbereiten()
        roh0 = d["konten"][0]["passwort"]
        k.config_entschluesseln(d, self.key)
        aus = k.config_verschluesseln(d, self.key)
        self.assertEqual(aus["konten"][0]["passwort"], roh0)
        self.assertNotIn("_pw_roh", aus["konten"][0])
        self.assertFalse(os.path.exists(self.key))

    def test_neu_eingetragenes_passwort_ersetzt_unlesbares(self):
        d = self.vorbereiten()
        k.config_entschluesseln(d, self.key)
        d["konten"][0] = {"name": "A", "email": BEISPIEL_ADR, "passwort": "frisch-eingetragen"}
        aus = k.config_verschluesseln(d, self.key)
        s = k.schluessel_laden(self.key)
        self.assertEqual(k.entschluesseln(aus["konten"][0]["passwort"], s), "frisch-eingetragen")

    def test_falscher_schluessel_gilt_als_unlesbar(self):
        d = self.vorbereiten()
        k.schluessel_laden(self.key, erzeugen=True)  # anderer, neuer Schluessel
        self.assertEqual(k.config_entschluesseln(d, self.key), 2)

    def test_kaputte_schluesseldatei(self):
        with open(self.key, "w") as f:
            f.write("zu kurz")
        with self.assertRaises(k.SchluesselFehlt):
            k.schluessel_laden(self.key)


if __name__ == "__main__":
    unittest.main()
