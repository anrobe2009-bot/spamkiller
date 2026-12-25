"""Haus-Menü: gemeinsames Einstellungsfenster aller Programme (Vorlage: CWB)."""
import logging
import re
from functools import partial
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QDialog, QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QStyle, QStyleOptionButton, QStylePainter, QTabWidget, QVBoxLayout, QWidget,
)

PROTOKOLL = logging.getLogger("hausmenue")
ORDNER = Path(__file__).resolve().parent
STIL_DATEIEN = (ORDNER / "einstellungen.qss", ORDNER / "hausmenue_zusatz.qss")
BILDER_ORDNER = ORDNER / "bilder"
BASIS_GROESSE = (820, 640)
SKALA_KLEIN, SKALA_GROSS = 0.85, 1.7
_MASS = re.compile(r"(\d+(?:\.\d+)?)(pt|px)")


def stil_skaliert(text, faktor):
    def ersetzen(treffer):
        wert = max(1.0, float(treffer.group(1)) * faktor)
        einheit = treffer.group(2)
        return f"{wert:.1f}{einheit}" if einheit == "pt" else f"{round(wert)}{einheit}"

    return _MASS.sub(ersetzen, text)


class HausKnopf(QPushButton):
    """Eingabe löst nur den fokussierten Knopf aus, nie einen Vorgabeknopf."""

    def __init__(self, text, aktion, beschreibung=""):
        super().__init__(text)
        self.setAutoDefault(False)
        self.setAccessibleName(text)
        self.setAccessibleDescription(beschreibung)
        self.clicked.connect(lambda _an=False: aktion())

    def keyPressEvent(self, ereignis):
        if ereignis.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not ereignis.isAutoRepeat():
                self.click()
            ereignis.accept()
        else:
            super().keyPressEvent(ereignis)


class Schalter(QCheckBox):
    """Schiebeschalter, dessen Beschriftung bei wenig Platz umbricht."""

    def __init__(self, text, beschreibung=""):
        super().__init__(text)
        self.setAccessibleName(text)
        self.setAccessibleDescription(beschreibung)
        self.setToolTip(beschreibung)
        self._textlabel = QLabel(text, self)
        self._textlabel.setObjectName("schaltertext")
        self._textlabel.setWordWrap(True)
        self._textlabel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        regel = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        regel.setHeightForWidth(True)
        self.setSizePolicy(regel)

    def _zusatz(self):
        masse = self._textlabel.fontMetrics()
        einzeln = super().sizeHint()
        return (max(0, einzeln.width() - masse.horizontalAdvance(self.text())),
                max(0, einzeln.height() - masse.height()))

    def minimumSizeHint(self):
        breite, hoehe = self._zusatz()
        masse = self._textlabel.fontMetrics()
        return QSize(breite + masse.averageCharWidth() * 6, hoehe + masse.height())

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, breite):
        zusatz_b, zusatz_h = self._zusatz()
        return zusatz_h + self._textlabel.heightForWidth(max(1, breite - zusatz_b))

    def resizeEvent(self, ereignis):
        super().resizeEvent(ereignis)
        zusatz_b, zusatz_h = self._zusatz()
        optionen = QStyleOptionButton()
        self.initStyleOption(optionen)
        links = self.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxContents, optionen, self).left()
        rechts = max(0, zusatz_b - links)
        self._textlabel.setGeometry(links, zusatz_h // 2, max(1, self.width() - links - rechts),
                                    max(1, self.height() - zusatz_h))

    def paintEvent(self, ereignis):
        maler = QStylePainter(self)
        optionen = QStyleOptionButton()
        self.initStyleOption(optionen)
        optionen.text = ""
        maler.drawControl(QStyle.ControlElement.CE_CheckBox, optionen)


class Umbruchzeile(QWidget):
    """Elemente nebeneinander; wird es gemessen an der Schrift eng, untereinander."""

    def __init__(self, elemente, zeichen=34):
        super().__init__()
        self.setObjectName("kartenzeile")
        self._zeichen = zeichen
        self._gewichte = tuple(gewicht for _widget, gewicht in elemente)
        self._aufbau = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._aufbau.setContentsMargins(0, 0, 0, 0)
        for widget, gewicht in elemente:
            self._aufbau.addWidget(widget, gewicht)
        self._nebeneinander = True

    def _soll_nebeneinander(self, breite):
        return breite >= self.fontMetrics().averageCharWidth() * self._zeichen

    def hasHeightForWidth(self):
        # Nur mit umbrechenden Texten: sonst meldet das Layout -1 und die Zeile verschwände.
        return self._aufbau.hasHeightForWidth()

    def heightForWidth(self, breite):
        neben = self._soll_nebeneinander(breite)
        if neben != self._nebeneinander:
            self._richtung(neben)
        return self._aufbau.heightForWidth(breite)

    def resizeEvent(self, ereignis):
        super().resizeEvent(ereignis)
        neben = self._soll_nebeneinander(self.width())
        if neben != self._nebeneinander:
            self._richtung(neben)

    def _richtung(self, neben):
        self._nebeneinander = neben
        self._aufbau.setDirection(QBoxLayout.Direction.LeftToRight if neben
                                  else QBoxLayout.Direction.TopToBottom)
        for stelle, gewicht in enumerate(self._gewichte):
            self._aufbau.setStretch(stelle, gewicht if neben else 0)
        self._aufbau.invalidate()
        self.updateGeometry()


class Gruppe(QFrame):
    """Eine Karte mit Überschrift."""

    def __init__(self, titel, hinweis=""):
        super().__init__()
        self.setObjectName("karte")
        self.setAccessibleName(titel)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.aufbau = QVBoxLayout(self)
        for text, name in ((titel, "kartentitel"), (hinweis, "kartenhinweis")):
            if text:
                label = QLabel(text)
                label.setObjectName(name)
                label.setWordWrap(True)
                self.aufbau.addWidget(label)

    def feld(self, widget):
        self.aufbau.addWidget(widget)
        return widget

    def zeile(self, beschriftung, widget):
        text = QLabel(beschriftung)
        text.setObjectName("feldname")
        text.setWordWrap(True)
        text.setBuddy(widget)
        if not widget.accessibleName():
            widget.setAccessibleName(beschriftung.replace("&", ""))
        self.aufbau.addWidget(Umbruchzeile([(text, 2), (widget, 3)]))
        return widget


class HausDialog(QDialog):
    """Titel, Reiter mit Karten, Meldungen und Knopfleiste; skaliert mit dem Fenster.

    Der Stil liegt auf der Fläche, nicht auf dem Dialog, damit er nicht in
    Unterdialoge weitervererbt wird.
    """

    def __init__(self, eltern, fenstertitel):
        super().__init__(eltern)
        self.setObjectName("einstellungsfenster")
        self.setWindowTitle(fenstertitel)
        self.setAccessibleName("Einstellungen")
        self.setAccessibleDescription(
            "Strg und Tab wechseln den Bereich, Tab geht durch die Einstellungen, "
            "Escape schließt. Änderungen gelten sofort.")
        rahmen = QVBoxLayout(self)
        rahmen.setContentsMargins(0, 0, 0, 0)
        inhalt = QWidget()
        inhalt.setObjectName("hausinhalt")
        self.aufbau = QVBoxLayout(inhalt)
        self.flaeche = QScrollArea()
        self.flaeche.setFrameShape(QFrame.Shape.NoFrame)
        self.flaeche.setWidgetResizable(True)
        self.flaeche.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.flaeche.setWidget(inhalt)
        rahmen.addWidget(self.flaeche)
        self.faktor = 0.0
        self._seitenaufbauten = []
        self._uhr = QTimer(self)
        self._uhr.setSingleShot(True)
        self._uhr.setInterval(60)
        self._uhr.timeout.connect(self.skalieren)

    def aufbauen(self, seiten):
        """seiten: (Titel, Symbolname, Karten) von links nach rechts."""
        self.titel = QLabel("Einstellungen")
        self.titel.setObjectName("fenstertitel")
        self.aufbau.addWidget(self.titel)
        self.reiter = QTabWidget()
        leiste = self.reiter.tabBar()
        leiste.setExpanding(False)
        leiste.setUsesScrollButtons(False)
        leiste.setElideMode(Qt.TextElideMode.ElideNone)
        leiste.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        leiste.setAccessibleName("Bereiche der Einstellungen")
        leiste.setAccessibleDescription("Pfeiltasten oder Strg und Tab wechseln den Bereich")
        for titel, symbol, karten in seiten:
            seite = QWidget()
            seite.setObjectName("seitenflaeche")
            seitenaufbau = QVBoxLayout(seite)
            for karte in karten:
                seitenaufbau.addWidget(karte)
            seitenaufbau.addStretch(1)
            self._seitenaufbauten.append(seitenaufbau)
            rollen = QScrollArea()
            rollen.setFrameShape(QFrame.Shape.NoFrame)
            rollen.setWidgetResizable(True)
            rollen.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            rollen.setWidget(seite)
            rollen.setAccessibleName(titel)
            stelle = self.reiter.addTab(
                rollen, QIcon(str(BILDER_ORDNER / f"reiter_{symbol}.svg")), titel)
            leiste.setAccessibleTabName(stelle, titel)
        self.aufbau.addWidget(self.reiter, 1)

        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.status.setAccessibleName("Meldungen")
        self.status.setAccessibleDescription("Ergebnis der letzten Aktion.")
        self.aufbau.addWidget(self.status)
        self.fusszeile = QLabel("Änderungen gelten sofort. Strg+Tab wechselt den Bereich.")
        self.fusszeile.setObjectName("fusshinweis")
        self.fusszeile.setWordWrap(True)
        self.schliessen = HausKnopf("Schließen", self.reject, "Schließt die Einstellungen.")
        self.schliessen.setObjectName("fertigknopf")
        self.aufbau.addWidget(Umbruchzeile([(self.fusszeile, 4), (self.schliessen, 1)], zeichen=44))

        for folge, schritt in (("Ctrl+Tab", 1), ("Ctrl+Shift+Tab", -1), ("Ctrl+Shift+Backtab", -1)):
            kuerzel = QShortcut(QKeySequence(folge), self)
            kuerzel.activated.connect(partial(self.bereich_weiter, schritt))
        self._tab_reihenfolge()
        self._groesse_setzen()
        self.skalieren()
        leiste.setFocus()

    def _groesse_setzen(self):
        flaeche = self.screen().availableGeometry()
        grenze = QSize(flaeche.width() * 85 // 100, flaeche.height() * 85 // 100)
        self.setMinimumSize(QSize(320, 240).boundedTo(grenze))
        self.resize(QSize(*BASIS_GROESSE).boundedTo(grenze))

    def _tab_reihenfolge(self):
        """Tab folgt der sichtbaren Anordnung, nicht der Reihenfolge des Anlegens."""
        def sammeln(ding):
            if isinstance(ding, QWidget):
                if ding.focusPolicy() & Qt.FocusPolicy.TabFocus:
                    yield ding
                    return
                ding = ding.layout()
            if ding is None:
                return
            for stelle in range(ding.count()):
                eintrag = ding.itemAt(stelle)
                unter = eintrag.widget() or eintrag.layout()
                if unter is not None:
                    yield from sammeln(unter)

        kette = [self.reiter.tabBar()]
        for stelle in range(self.reiter.count()):
            kette += sammeln(self.reiter.widget(stelle).widget())
        kette += [self.status, self.schliessen]
        for davor, danach in zip(kette, kette[1:]):
            QWidget.setTabOrder(davor, danach)

    def bereich_weiter(self, schritt):
        self.reiter.setCurrentIndex((self.reiter.currentIndex() + schritt) % self.reiter.count())
        self.reiter.tabBar().setFocus(Qt.FocusReason.ShortcutFocusReason)

    def resizeEvent(self, ereignis):
        super().resizeEvent(ereignis)
        self._uhr.start()

    def showEvent(self, ereignis):
        super().showEvent(ereignis)
        self.skalieren()

    def skalieren(self):
        """Schrift, Knöpfe, Schalter, Symbole und Abstände wachsen gemeinsam."""
        faktor = min(self.width() / BASIS_GROESSE[0], self.height() / BASIS_GROESSE[1])
        faktor = max(SKALA_KLEIN, min(SKALA_GROSS, faktor))
        if abs(faktor - self.faktor) < 0.03:
            return
        self.faktor = faktor
        try:
            roh = "\n".join(datei.read_text(encoding="utf-8") for datei in STIL_DATEIEN)
        except OSError as fehler:
            PROTOKOLL.error("Stildatei nicht lesbar: %s", fehler)
            return
        self.flaeche.setStyleSheet(stil_skaliert(
            roh.replace("@bilder@", BILDER_ORDNER.as_posix()), faktor))
        rand = round(10 * faktor)
        self.aufbau.setContentsMargins(rand, rand, rand, rand)
        self.aufbau.setSpacing(round(8 * faktor))
        for aufbau in self._seitenaufbauten:
            aufbau.setContentsMargins(0, round(4 * faktor), round(6 * faktor), round(4 * faktor))
            aufbau.setSpacing(round(10 * faktor))
        for karte in self.findChildren(Gruppe):
            karte.aufbau.setContentsMargins(*([round(12 * faktor)] * 4))
            karte.aufbau.setSpacing(round(5 * faktor))
