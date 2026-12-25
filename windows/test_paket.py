import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call
from xml.etree import ElementTree

from windows import laufzeit, paket_pruefen


class TestWindowsPaket(unittest.TestCase):
    def test_pfadwahl(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            appdata = root / "Benutzerdaten"
            programm = root / "Programm"
            self.assertEqual(laufzeit.datenordner(programm, "linux", {}), programm)
            self.assertEqual(laufzeit.datenordner(programm, "win32", {"APPDATA": str(appdata)}),
                             appdata / "Spamkiller")
            with self.assertRaises(ValueError):
                laufzeit.datenordner(programm, "win32", {"APPDATA": "."})

    def test_erststart_und_wiederholung(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schluessel_erzeugen = Mock()
            laufzeit.standarddateien_anlegen(root, schluessel_erzeugen)
            self.assertEqual(json.loads((root / "config.json").read_text())["konten"], [])
            self.assertEqual(json.loads((root / "whitelist.json").read_text()), {"eintraege": []})
            self.assertEqual(json.loads((root / "spam_regeln.json").read_text()),
                             {"absender": [], "domains": [], "keywords": []})
            protokoll = root / "protokoll.txt"
            self.assertEqual(protokoll.stat().st_size, 0)
            protokoll.write_text("Test")
            laufzeit.standarddateien_anlegen(root, schluessel_erzeugen)
            self.assertEqual(protokoll.read_text(), "Test")
            schluessel_erzeugen.assert_called_once()

    def test_autostart_parameter_und_neustart(self):
        wxs = Path(__file__).with_name("Spamkiller.wxs")
        ns = {"w": "http://wixtoolset.org/schemas/v4/wxs"}
        self.assertIsNotNone(ElementTree.parse(wxs).find(".//w:MajorUpgrade", ns))
        shortcuts = ElementTree.parse(wxs).findall(".//w:Shortcut", ns)
        self.assertEqual({s.get("Id"): s.get("Arguments") for s in shortcuts},
                         {"DesktopLink": "--qt", "AutostartLink": laufzeit.AUTOSTART_ARGUMENTE,
                          "StartmenueLink": "--qt", "DeinstallierenLink": "start [ProductCode]"})
        starten = Mock(side_effect=[SimpleNamespace(returncode=1), SimpleNamespace(returncode=0)])
        warten = Mock()
        self.assertEqual(laufzeit.waechter(["--qt"], Mock(return_value=True), starten, warten), 0)
        self.assertEqual(starten.call_args_list, [
            call([laufzeit.sys.executable, "--qt", laufzeit.KIND_ARGUMENT]),
            call([laufzeit.sys.executable, "--qt", "--versteckt", laufzeit.KIND_ARGUMENT]),
        ])
        warten.assert_called_once_with(10)

    def test_deinstallation_nie_beim_upgrade(self):
        baum = ElementTree.parse(Path(__file__).with_name("Spamkiller.wxs"))
        ns = {"w": "http://wixtoolset.org/schemas/v4/wxs"}
        schritte = {s.get("Action"): s.get("Condition")
                    for s in baum.findall(".//w:InstallExecuteSequence/w:Custom", ns)}
        self.assertEqual(set(schritte), {"Fragen", "Stoppen", "Loeschen"})
        for bedingung in schritte.values():
            self.assertIn('REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE', bedingung)
        for name in ("Fragen", "Loeschen"):
            self.assertTrue(schritte[name].endswith("UILevel > 2"))
        quelle = Path(__file__).with_name("entfernen.cs").read_text(encoding="utf-8")
        self.assertIn("Auch Konten und alle Daten löschen?", quelle)
        self.assertNotIn("MB_DEFBUTTON", quelle)

    def test_fundstellen_ohne_werte(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            datei = root / "probe.txt"
            datei.write_text("neutral\nkonto: test@example.invalid\n", encoding="utf-8")
            self.assertEqual(list(paket_pruefen.fundstellen(root, [datei.name])), [(datei.name, 2)])
