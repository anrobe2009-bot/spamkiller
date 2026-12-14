"""Hilfsprogramm fuer test_kacheln.py und die Bildschirmfotos des Hauptfensters.

Baut das Hauptfenster mit Attrappen (keine Konten, kein Netz, keine echten Dateien) und
gibt als JSON aus, was es bei verschiedenen Fenstergroessen zeigt. Mit --fotos ORDNER
werden dazu Bildschirmfotos gespeichert. Gedacht fuer: xvfb-run -a python3 kacheln_pruefen.py
Aufruf: kacheln_pruefen.py [--fotos ORDNER] BREITExHOEHE ...
"""
import json
import logging
import os
import sys
import tempfile
import time
import tkinter as tk

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
logging.basicConfig(filename=os.path.join(tempfile.gettempdir(), "kacheln_pruefen.log"))

import programm_hilfen as h
import spamkiller as sk


def ruhig(root, app, maximal=1.0):
    """Verarbeitet Ereignisse, bis die verzoegerte Anpassung der Schriften durch ist."""
    ende = time.monotonic() + maximal
    while time.monotonic() < ende:
        root.update_idletasks()
        root.update()
        if app._anpass_job is None:
            root.update()
            return


def messen(root, app, w, hoehe, foto=None):
    root.deiconify()
    root.geometry(f"{w}x{hoehe}+0+0")
    ruhig(root, app)
    ruhig(root, app, 0.3)
    raster = root.nametowidget("kacheln")
    unten = max(b.winfo_rooty() + b.winfo_height() for b in raster.winfo_children()) - root.winfo_rooty()
    scrollbars = []
    stapel = [root]
    while stapel:
        wd = stapel.pop()
        if isinstance(wd, tk.Scrollbar):
            scrollbars.append(str(wd))
        stapel.extend(wd.winfo_children())
    if foto:
        from PIL import ImageGrab
        ImageGrab.grab(bbox=(0, 0, w, hoehe)).save(foto)
    return {"groesse": f"{w}x{hoehe}", "kacheln_unten": unten, "fensterhoehe": root.winfo_height(),
            "scrollbars": scrollbars}


def main(argv):
    fotos = None
    if argv[:1] == ["--fotos"]:
        fotos, argv = argv[1], argv[2:]
    groessen = [tuple(map(int, g.split("x"))) for g in argv]

    with tempfile.TemporaryDirectory() as tmp:
        messen_mit_attrappen(groessen, fotos, tmp)


def messen_mit_attrappen(groessen, fotos, tmp):
    sk.ZAEHLER_DATEI = os.path.join(tmp, "z.json")
    sk.LOG_DATEI = os.path.join(tmp, "test.log")
    sk._zaehler = h.Zaehler(sk.ZAEHLER_DATEI, None)
    h._schreiben_atomar(sk.ZAEHLER_DATEI, json.dumps(
        {"gesamt": 11104, "tage": {sk._zaehler._tag(): 37}}))
    sk.config_laden = lambda: {"konten": [], "intervall": 30}
    sk.regeln_laden = lambda: {"absender": [], "domains": [], "keywords": []}
    sk.whitelist_laden = lambda: {"eintraege": []}
    sk.log_schreiben = lambda *a, **k: None
    sk.App._tray_starten = lambda self: None
    sk.App._einstellungen = lambda self: None
    sk.CONFIG_WARNUNGEN[:] = []

    gemerkt = {}
    original = sk.App._haupt_aktualisieren

    def merken(self):
        gemerkt.setdefault("app", self)
        return original(self)
    sk.App._haupt_aktualisieren = merken

    ergebnis = {}

    def mainloop(self, *a):
        app = gemerkt["app"]
        ruhig(self, app)
        # Kacheln in Tab-Reihenfolge (Lesereihenfolge) mit zugaenglichem Namen
        kacheln = []
        w = app.haupt_buttons[app._kachel_namen[0]][0]
        for _ in app._kachel_namen:
            kacheln.append({"name": str(w).split(".")[-1], "text": w.cget("text"),
                            "state": str(w.cget("state"))})
            w = w.tk_focusNext()
        ergebnis["kacheln"] = kacheln
        ergebnis["tab_naechste"] = str(w).split(".")[-1]
        ergebnis["zustand"] = app.zustand_var.get()
        ergebnis["info"] = app.info_var.get()
        ergebnis["zustand_farbe"] = app.lbl_zustand.cget("bg")
        ergebnis["messungen"] = [
            messen(self, app, bw, bh, os.path.join(fotos, f"hauptfenster_{bw}x{bh}.png") if fotos else None)
            for bw, bh in groessen]
        # Tastatur: Enter und Leertaste loesen die Kachel aus
        ausgeloest = []
        b = app.haupt_buttons["whitelist"][0]
        b.config(command=lambda: ausgeloest.append("klick"))
        b.focus_force()
        self.update()
        b.event_generate("<Return>")
        self.update()
        ergebnis["enter"] = len(ausgeloest)
        b.event_generate("<space>")
        ende = time.monotonic() + 0.4   # Tk loest die Leertaste erst nach 100 ms aus
        while time.monotonic() < ende:
            self.update()
        ergebnis["ausgeloest"] = ausgeloest
        # Pause und Stoerung werden farbig und mit Text gezeigt
        app.pause.starten()
        ergebnis["pause_text"] = app._zustand()
        app.pause.aufheben()
        app.stats["status"] = "Login-Fehler!"
        ergebnis["stoerung_text"] = app._zustand()
        ergebnis["farben"] = dict(app.ZUSTAND_FARBEN)
        print("ERGEBNIS=" + json.dumps(ergebnis, ensure_ascii=False))

    tk.Tk.mainloop = mainloop
    sk.App(versteckt=False)


if __name__ == "__main__":
    main(sys.argv[1:])
