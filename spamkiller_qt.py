"""Die Qt-Oberfläche für Spam-Killer."""
import logging
import os
import sys
import threading
import time
from functools import partial
from hashlib import sha256
from html import escape
from math import ceil

from PySide6.QtCore import (
    QAbstractNativeEventFilter, QAbstractTableModel, QEvent, QModelIndex, QObject, QPointF, QRect,
    QSize, Qt, QThread, QTimer, Signal, Slot,
)
from PySide6.QtGui import (
    QColor, QContextMenuEvent, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QPen, QPixmap,
    QShortcut, QTextDocument,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QPlainTextEdit, QSizePolicy, QSpinBox,
    QStyledItemDelegate, QSystemTrayIcon, QTableView, QTextEdit, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

import programm_hilfen as hilfen
import spamkiller as sk
import spamkiller_ansage
from hausmenue import Gruppe, HausDialog, HausKnopf, Schalter, Umbruchzeile
import spamkiller_kern as kern
from windows import laufzeit
from mail_anzeige import mail_als_text
from spamkiller_ansage import melden, ohne_symbole
from spamkiller_kern import (
    aktive_konten, einstellungen_speichern, konto_aus_feldern, konto_verbindung_testen, lernen,
    whitelist_erweitern,
)

K = Qt.Key
A = Qt.AlignmentFlag
ROLLE = Qt.ItemDataRole
FOKUS = "#ffffff"
# Duenner, durchscheinender Rahmen der Knoepfe und Kacheln, oben minimal heller.
RAHMEN = (255, 255, 255, 70)
RAHMEN_OBEN = (255, 255, 255, 110)
RAHMEN_CSS = "border:1px solid rgba{};border-top-color:rgba{};".format(RAHMEN, RAHMEN_OBEN)
EINTRAEGE = (
    ("postfach", "Durchgeschlüpfte Mails", "Übersehene Spam-Mails markieren, das Programm lernt daraus."),
    ("protokoll", "Protokoll", "Zeigt, was gelöscht wurde."),
    ("whitelist", "Whitelist", "Absender, die nie gelöscht werden."),
    ("keywords", "Keywords verwalten", "Wörter im Betreff, an denen Spam erkannt wird."),
    ("pruefen", "Jetzt prüfen", "Alle Postfächer sofort durchsehen."),
    ("liste", "Spam-Liste laden", "Bekannte Spam-Domains aus dem Internet dazuladen."),
    ("einstellungen", "Einstellungen", "E-Mail-Konten hinzufügen, ändern oder entfernen."),
    ("startstopp", "Starten", "Startet die automatische Prüfung."),
    ("beenden", "Beenden", "Fenster schließen, Prüfung läuft weiter."),
)


def schrift(groesse, fett=False, familie="Segoe UI", pixel=False):
    font = QFont(familie)
    if pixel:
        font.setPixelSize(max(1, round(groesse)))
    else:
        font.setPointSizeF(max(7, groesse))
    font.setBold(fett)
    return font


def fokusrahmen(painter, rect):
    painter.setPen(QPen(QColor(FOKUS), 3))
    painter.drawRect(rect.adjusted(1, 1, -2, -2))


def tabfolge(widgets):
    for vorher, nachher in zip(widgets, widgets[1:] + widgets[:1]):
        QWidget.setTabOrder(vorher, nachher)


def textmenue_tasten(feld, empfaenger=None):
    def oeffnen():
        ziel = feld.viewport() if isinstance(feld, (QPlainTextEdit, QTextEdit)) else feld
        position = ziel.rect().center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, position,
                                  ziel.mapToGlobal(position))
        QApplication.sendEvent(ziel, event)

    for taste in ("Shift+F10", "Menu"):
        shortcut = QShortcut(QKeySequence(taste), empfaenger or feld)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.setAutoRepeat(False)
        shortcut.activated.connect(oeffnen)


def dialog_ausfuehren(dialog):
    parent = dialog.parentWidget()
    fokus = parent.focusWidget() if parent is not None else None
    ergebnis = dialog.exec()
    if fokus is not None and isValid(fokus) and fokus.isVisible() and fokus.isEnabled():
        fokus.window().activateWindow()
        fokus.setFocus(Qt.FocusReason.OtherFocusReason)
    return ergebnis


def meldungsdialog(parent, titel, text, frage=False):
    box = QMessageBox(parent)
    box.setWindowTitle(titel)
    box.setAccessibleName(titel)
    box.setAccessibleDescription(text)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setIcon(QMessageBox.Icon.Question if frage else QMessageBox.Icon.Information)
    standard = QMessageBox.StandardButton
    box.setStandardButtons(standard.Yes | standard.No if frage else standard.Ok)
    for rolle, name, beschreibung in (
            (standard.Yes, "Ja", "Die Aktion bestätigen."),
            (standard.No, "Nein", "Die Aktion abbrechen."),
            (standard.Ok, "OK", "Die Meldung schließen.")):
        knopf = box.button(rolle)
        if knopf is not None:
            knopf.setText(name)
            knopf.setAccessibleName(name)
            knopf.setAccessibleDescription(beschreibung)
            knopf.setStyleSheet(f"QPushButton:focus {{ border: 2px solid {sk.BG3}; }}")
    sicher = box.button(standard.No if frage else standard.Ok)
    box.setDefaultButton(sicher)
    box.setEscapeButton(sicher)
    sicher.setFocus()
    ergebnis = dialog_ausfuehren(box)
    box.deleteLater()
    return ergebnis == standard.Yes


def fenster_sichtbar():
    """Ein versteckter Spamkiller meldet nichts an NVDA."""
    return any(isinstance(widget, (Fenster, QDialog)) and widget.isVisible() and not widget.isMinimized()
               for widget in QApplication.topLevelWidgets())


class Knopf(QPushButton):
    def __init__(self, text, aktion, name=None):
        super().__init__(text)
        self.setAutoDefault(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name or text)
        self.clicked.connect(aktion)

    def keyPressEvent(self, event):
        if event.key() in (K.Key_Return, K.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
        else:
            super().keyPressEvent(event)

    def farben(self, bg, fg="#000000", rand=None, dicke=2):
        # Ohne eigene Randfarbe; der Innenabstand haelt die bisherige Groesse.
        rahmen = f"border:{dicke}px solid {rand};" if rand else RAHMEN_CSS
        innen = 0 if rand else dicke - 1
        self.setStyleSheet(
            f"QPushButton {{background:{bg};color:{fg};padding:{4 + innen}px {8 + innen}px;"
            f"{rahmen}}}"
            f"QPushButton:focus {{border:3px solid {FOKUS};"
            f"padding:{max(0, 4 + dicke - 3)}px {8 + dicke - 3}px;}}"
        )


class Kachel(Knopf):
    def __init__(self, name, titel, untertitel, aktion):
        super().__init__("", aktion)
        self.setObjectName(name)
        self.symbol = sk.App.KACHEL_SYMBOLE[name]
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.titel_px = 16
        self.symbol_px = 60
        self.setze_text(titel, untertitel, sk.App.KACHEL_FARBEN[name])

    def setze_text(self, titel, untertitel, farbe):
        if (titel, untertitel, farbe) == getattr(self, "inhalt", None):
            return
        self.inhalt = titel, untertitel, farbe
        beschriftung = f"{titel}\n{untertitel}"
        self.setText(beschriftung)
        self.setAccessibleName(beschriftung)
        self.setAccessibleDescription(beschriftung)
        self.update()

    def textmasse(self, px, rect):
        titel, untertitel, _ = self.inhalt
        flags = (A.AlignLeft | A.AlignTop).value | Qt.TextFlag.TextWordWrap.value
        oben = round(rect.height() * 0.09)
        breite = max(1, min(round(rect.width() * 0.85), rect.width() - round(self.symbol_px * 1.3) - 30))
        textfeld = QRect(rect.x() + 20, rect.y() + oben, breite, 1000)
        titel_font = schrift(px, True, pixel=True)
        unter_font = schrift(max(8, int(px * 0.62)), pixel=True)
        titel_h = QFontMetrics(titel_font).boundingRect(textfeld, flags, titel).height()
        unter_h = QFontMetrics(unter_font).boundingRect(textfeld, flags, untertitel).height()
        return textfeld, titel_font, unter_font, titel_h, unter_h, flags

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        rect = self.rect().adjusted(5, 5, -5, -5)
        titel, untertitel, farbe = self.inhalt
        if self.underMouse() or self.isDown():
            farbe = sk._aufhellen(farbe, 0.18)
        p.fillRect(rect, QColor(farbe))
        p.setFont(schrift(self.symbol_px, familie="DejaVu Sans", pixel=True))
        p.setPen(QColor(sk._aufhellen(farbe, 0.28)))
        p.drawText(rect.adjusted(0, 0, -round(rect.width() * 0.03), 0),
                   A.AlignRight | A.AlignVCenter, self.symbol)
        feld, titel_font, unter_font, titel_h, _, flags = self.textmasse(self.titel_px, rect)
        p.setPen(QColor("#ffffff"))
        p.setFont(titel_font)
        p.drawText(feld, flags, titel)
        feld.translate(0, titel_h + 2)
        p.setFont(unter_font)
        p.drawText(feld, flags, untertitel)
        p.setPen(QColor(*RAHMEN))
        p.drawRect(rect.adjusted(0, 0, -1, -1))
        p.setPen(QColor(*RAHMEN_OBEN))
        p.drawLine(rect.topLeft(), rect.topRight())
        if self.hasFocus():
            fokusrahmen(p, self.rect())


class Fenster(QWidget):
    def __init__(self, ansage, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.ansage = ansage
        self.zoom = 1.0
        self.setStyleSheet(f"Fenster, Hauptfenster, Postfach {{background:{sk.BG};}}")
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(self.backgroundRole(), QColor(sk.BG))
        self.setPalette(palette)
        self.shortcuts = []
        for taste, aktion in (
            ("F1", self.hilfe), ("Ctrl++", partial(self.zoom_schritt, 1)),
            ("Ctrl+=", partial(self.zoom_schritt, 1)), ("Ctrl+-", partial(self.zoom_schritt, -1)),
            ("Ctrl+0", partial(self.zoom_schritt, 0)),
        ):
            shortcut = QShortcut(QKeySequence(taste), self)
            shortcut.activated.connect(aktion)
            self.shortcuts.append(shortcut)
        self.status = QLineEdit()
        self.status.setReadOnly(True)
        self.status.setAccessibleName("Meldungen")
        textmenue_tasten(self.status)
        self.status.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.meldung("", sprechen=False)

    def meldung(self, text, farbe=sk.GRAU, sprechen=True):
        text = ohne_symbole(text)
        self.status.setText(text.replace("\n", " "))
        self.status.setToolTip(text)
        self.status.setCursorPosition(0)
        self.status.setStyleSheet(
            f"QLineEdit {{background:{sk.BG}; color:{farbe}; border:3px solid {sk.BG};}}"
            f"QLineEdit:focus {{border-color:{FOKUS};}}"
        )
        if sprechen and text:
            self.ansage(text)

    def zoom_schritt(self, schritt):
        faktor = 1.0 if schritt == 0 else round(self.zoom + schritt * 0.1, 1)
        self.setze_zoom(max(0.7, min(1.4, faktor)))

    def setze_zoom(self, faktor):
        self.zoom = faktor
        self.anpassen()

    def dialog(self, titel, text, frage=False):
        return meldungsdialog(self, titel, text, frage)

    def hilfe(self):
        self.dialog("Tastaturhilfe", self.hilfetext)


class Hauptfenster(Fenster):
    mnemonik = dict(postfach="D", protokoll="P", whitelist="W", keywords="K", pruefen="J",
                    liste="L", einstellungen="E", startstopp="S", beenden="B")
    hilfetext = ("Tab und Umschalt+Tab wechseln den Fokus. Pfeiltasten wechseln die Kacheln. "
                 "Eingabe und Leertaste lösen Knöpfe aus. Strg+Plus und Strg+Minus ändern "
                 "die Schriftgröße, Strg+0 setzt sie zurück. F1 öffnet diese Hilfe.\n\n"
                 "Alt+D: Durchgeschlüpfte Mails, Alt+P: Protokoll, Alt+W: Whitelist, "
                 "Alt+K: Keywords, Alt+J: Jetzt prüfen, Alt+L: Spam-Liste laden, "
                 "Alt+E: Einstellungen, Alt+S: Starten oder Stoppen, "
                 "Alt+B oder Esc: Fenster ausblenden. "
                 "In den Einstellungen lässt sich das Programm ganz beenden. "
                 "Umschalt+F10 oder die Menütaste öffnet das Kontextmenü im Textfeld.")

    def __init__(self, controller, ansage=melden, bildschirm=None):
        super().__init__(ansage)
        self.controller = controller
        self.setWindowTitle("Spam-Killer")
        self.setAccessibleName("Spam-Killer")
        self.kopf = QWidget()
        kopf = QHBoxLayout(self.kopf)
        kopf.setContentsMargins(0, 0, 0, 0)
        kopf.setSpacing(8)
        self.zustand = self.kopffeld("Zustand", kopf, 2)
        self.zahlen = self.kopffeld("Zahlen", kopf, 3)
        self.hinweis = QLabel()
        self.hinweis.setWordWrap(True)
        self.hinweis.setStyleSheet(f"color:{sk.GOLD};padding:0 16px;")
        self.hinweis.hide()
        self.raster = QWidget()
        grid = QGridLayout(self.raster)
        grid.setContentsMargins(5, 5, 5, 0)
        grid.setSpacing(10)
        for zeile in range(5):
            grid.setRowStretch(zeile, 1)
        for spalte in range(2):
            grid.setColumnStretch(spalte, 1)
        self.kacheln = {}
        for i, (name, titel, untertitel) in enumerate(EINTRAEGE):
            kachel = Kachel(name, titel, untertitel, partial(controller.aktion, name))
            taste = self.mnemonik[name]
            shortcut = QShortcut(QKeySequence(f"Alt+{taste}"), self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(partial(self.kachel_ausloesen, kachel))
            self.shortcuts.append(shortcut)
            kachel.installEventFilter(self)
            self.kacheln[name] = kachel
            grid.addWidget(kachel, i // 2, i % 2, 1, 2 if name == "beenden" else 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 0)
        layout.setSpacing(8)
        layout.addWidget(self.kopf)
        layout.addWidget(self.hinweis)
        rasterbereich = QVBoxLayout()
        rasterbereich.setSpacing(0)
        rasterbereich.addWidget(self.raster, 1)
        rasterbereich.addWidget(self.status)
        layout.addLayout(rasterbereich, 1)
        tabfolge([self.zustand, self.zahlen, *self.kacheln.values(), self.status])
        bildschirm = bildschirm or self.screen().geometry()
        w, h = bildschirm.width(), bildschirm.height()
        self.setMinimumSize(int(w * 0.30), int(h * 0.50))
        self.setGeometry(bildschirm.x() + int(w * 0.20), bildschirm.y() + int(h * 0.03),
                         int(w * 0.55), int(h * 0.88))
        self.kacheln["postfach"].setFocus()
        esc = QShortcut(QKeySequence("Esc"), self)
        esc.activated.connect(partial(controller.aktion, "beenden"))
        self.shortcuts.append(esc)
        self.stand("gestoppt", "Gestoppt", controller._info_text(), False)

    @staticmethod
    def kachel_ausloesen(kachel):
        kachel.setFocus(Qt.FocusReason.ShortcutFocusReason)
        kachel.click()

    def kopffeld(self, name, layout, anteil):
        feld = QPlainTextEdit()
        feld.setReadOnly(True)
        feld.setAccessibleName(name)
        textmenue_tasten(feld)
        feld.setTabChangesFocus(True)
        feld.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        feld.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        feld.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        feld.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        seite = 8 if name == "Zustand" else 16
        feld.setViewportMargins(seite, 0, seite, 0)
        option = feld.document().defaultTextOption()
        option.setAlignment(A.AlignHCenter if name == "Zustand" else A.AlignLeft)
        feld.document().setDefaultTextOption(option)
        layout.addWidget(feld, anteil)
        return feld

    def stand(self, zustand, text, zahlen, laeuft):
        self.kopftext(self.zustand, text, sk.App.ZUSTAND_FARBEN[zustand], sk.App.TEXT_DUNKEL)
        zahlen = "\n".join(z for z in zahlen.split("\n") if not z.endswith(": 0"))
        self.kopftext(self.zahlen, zahlen, sk.BG2, sk.WEISS)
        self.kopf_anpassen(int(max(300, self.height()) * 0.22))
        if laeuft:
            self.kacheln["startstopp"].setze_text("Stoppen", "Hält die automatische Prüfung an.", sk.App.STOPP_FARBE)
        else:
            name, titel, untertitel = EINTRAEGE[7]
            self.kacheln[name].setze_text(titel, untertitel, sk.App.KACHEL_FARBEN[name])

    def kopftext(self, feld, text, bg, fg):
        if feld.toPlainText() != text:
            feld.setPlainText(text)
        if feld.property("grundfarbe") != bg:
            feld.setProperty("grundfarbe", bg)
            feld.setStyleSheet(
                f"QPlainTextEdit {{background:{bg}; color:{fg}; border:4px solid {sk.BG};}}"
                f"QPlainTextEdit:focus {{border-color:{FOKUS};}}"
            )
        if feld is self.zustand:
            self.zustandsbreite()

    def zustandsbreite(self):
        feld = self.zustand
        metriken = feld.fontMetrics()
        textbreite = max((metriken.horizontalAdvance(wort) for wort in feld.toPlainText().split()), default=0)
        # Rahmen, seitliche Viewport-Ränder und Dokumentrand berücksichtigen.
        feld.setMinimumWidth(textbreite + 8 + 16 + round(2 * feld.document().documentMargin()) + 2)

    def kopf_anpassen(self, mindesthoehe):
        self.layout().activate()
        self.kopf.layout().activate()
        hoehen = []
        for feld in (self.zustand, self.zahlen):
            dokument = feld.document()
            block = dokument.begin()
            texthoehe = 0.0
            while block.isValid():
                texthoehe += dokument.documentLayout().blockBoundingRect(block).height()
                block = block.next()
            # Der erste Block beginnt unterhalb des oberen Dokumentrands.
            hoehen.append(ceil(texthoehe + dokument.documentMargin()) + 8)
        kopf_h = max(mindesthoehe, *hoehen)
        self.kopf.setFixedHeight(kopf_h)
        for feld, hoehe, seite in zip((self.zustand, self.zahlen), hoehen, (8, 16)):
            feld.setViewportMargins(seite, (kopf_h - hoehe) // 2, seite, 0)
            feld.verticalScrollBar().setValue(0)
        return kopf_h

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.anpassen()

    def anpassen(self):
        w, h = max(300, self.width()), max(300, self.height())
        kopf_h = int(h * 0.22)
        kopf_px = max(14, min(kopf_h * 0.28, w * 0.05)) * self.zoom
        self.zustand.setFont(schrift(kopf_px * 1.25, True, pixel=True))
        self.zustandsbreite()
        self.zahlen.setFont(schrift(kopf_px * 0.62, pixel=True))
        self.hinweis.setFont(schrift(max(12, kopf_px * 0.5), pixel=True))
        self.status.setFont(schrift(10))
        kopf_h = self.kopf_anpassen(kopf_h)
        # Tk: je Kachelseite 5 px Rasterabstand und 5 px Fokusrahmen.
        self.raster.layout().setSpacing(round(20 * self.zoom) - 10)
        self.layout().activate()
        self.raster.layout().activate()
        kachel_h = max(40, (h - kopf_h - 70) / 5)
        raster_kachel_h = self.raster.height() / 5 - 10
        if raster_kachel_h > 50:
            kachel_h = min(kachel_h, raster_kachel_h)
        kachel_b = max(120, (w - 50) / 2)
        titel = int(max(12, min(kachel_h * 0.40, kachel_b * 0.09)) * self.zoom)
        symbol = int(max(24, min(kachel_h * 0.62, kachel_b * 0.22)))
        for kachel in self.kacheln.values():
            kachel.symbol_px = symbol
        while titel > 9:
            passt = True
            for kachel in self.kacheln.values():
                rect = kachel.rect().adjusted(5, 5, -5, -5)
                feld, _, _, titel_h, unter_h, _ = kachel.textmasse(titel, rect)
                if feld.y() - rect.y() + titel_h + unter_h + 2 > rect.height():
                    passt = False
                    break
            if passt:
                break
            titel = max(9, int(titel * 0.93))
        for kachel in self.kacheln.values():
            kachel.titel_px = titel
            kachel.update()

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.KeyPress and widget in self.kacheln.values():
            abstand = {K.Key_Up: -2, K.Key_Down: 2, K.Key_Left: -1, K.Key_Right: 1}.get(event.key())
            if abstand is not None:
                kacheln = list(self.kacheln.values())
                ziel = kacheln[max(0, min(len(kacheln) - 1, kacheln.index(widget) + abstand))]
                ziel.setFocus()
                return True
        return super().eventFilter(widget, event)

    @Slot(object, int, object, object)
    def hintergrund_ergebnis(self, art, nummer, daten, fehler):
        self.controller.hintergrund_ergebnis(art, nummer, daten, fehler)

    def closeEvent(self, event):
        event.ignore()
        self.controller.aktion("beenden")


class MailModell(QAbstractTableModel):
    def __init__(self, klassifizieren, parent=None):
        super().__init__(parent)
        self.klassifizieren = klassifizieren
        self.mails = []
        self.einstufungen = []
        self.markiert = set()

    def laden(self, mails):
        einstufungen = [self.klassifizieren(mail) for mail in mails]
        self.beginResetModel()
        self.mails = mails
        self.einstufungen = einstufungen
        self.markiert.clear()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.mails)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 1

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable

    def data(self, index, role=ROLLE.DisplayRole):
        if not index.isValid():
            return None
        zeile = index.row()
        if role == ROLLE.CheckStateRole:
            return Qt.CheckState.Checked if zeile in self.markiert else Qt.CheckState.Unchecked
        if role in (ROLLE.DisplayRole, ROLLE.AccessibleTextRole, ROLLE.AccessibleDescriptionRole):
            mail = self.mails[zeile]
            einstufung = self.einstufungen[zeile][0]
            # Ohne farbigen Streifen ist keine Einstufung zu sehen.
            einstufung = f"Einstufung: {einstufung}. " if einstufung in ("Whitelist", "Spam") else ""
            status = "angehakt" if zeile in self.markiert else "nicht angehakt"
            return ohne_symbole(f"Absender: {mail['absender']}. Betreff: {mail['betreff']}. "
                                f"Datum: {mail['datum']}. {einstufung}{status}.")

    def setData(self, index, value, role=ROLLE.EditRole):
        if not index.isValid() or role != ROLLE.CheckStateRole:
            return False
        ist_markiert = value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
        (self.markiert.add if ist_markiert else self.markiert.discard)(index.row())
        self.geaendert(index, index)
        return True

    def geaendert(self, anfang, ende):
        rollen = (ROLLE.CheckStateRole, ROLLE.DisplayRole,
                  ROLLE.AccessibleTextRole, ROLLE.AccessibleDescriptionRole)
        self.dataChanged.emit(anfang, ende, [rolle.value for rolle in rollen])

    def alle(self, an):
        self.markiert = set(range(self.rowCount())) if an else set()
        if self.mails:
            self.geaendert(self.index(0, 0), self.index(self.rowCount() - 1, 0))


ZIEL = 56


def ankreuzfeld(rect, zoom):
    """Liefert Breite des Farbstreifens, Klickfläche und Kästchen einer Mailzeile."""
    streifen = round(29 * zoom)
    groesse = max(36, round(40 * zoom))
    flaeche = QRect(rect.x() + streifen, rect.y(), max(ZIEL, groesse + 16), rect.height())
    kasten = QRect(flaeche.center().x() - groesse // 2, flaeche.center().y() - groesse // 2,
                   groesse, groesse)
    return streifen, flaeche, kasten


def kaestchen(painter, kasten, an):
    """Leer mit weißem Rand oder golden gefüllt mit dickem Haken."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    innen = kasten.adjusted(2, 2, -2, -2)
    painter.fillRect(innen, QColor(sk.GOLD if an else sk.BG))
    painter.setPen(QPen(QColor(sk.GOLD if an else "#ffffff"), 3))
    painter.drawRect(innen)
    if an:
        stift = QPen(QColor("#000000"), max(6, round(kasten.width() * 0.17)))
        stift.setCapStyle(Qt.PenCapStyle.RoundCap)
        stift.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(stift)
        painter.drawPolyline([
            QPointF(kasten.x() + kasten.width() * x, kasten.y() + kasten.height() * y)
            for x, y in ((0.2, 0.52), (0.42, 0.74), (0.8, 0.28))])
    painter.restore()


class MailDelegat(QStyledItemDelegate):
    def __init__(self, tabelle):
        super().__init__(tabelle)
        self.zoom = 1.0

    def paint(self, painter, option, index):
        modell = index.model()
        zeile = index.row()
        mail = modell.mails[zeile]
        einstufung = modell.einstufungen[zeile][0]
        streifen, kuerzel = {"Whitelist": (sk.BLAU, "WL"), "Spam": (sk.ORANGE, "SP")}.get(
            einstufung, ("#333355", ""))
        painter.save()
        painter.setClipRect(option.rect)
        rect = option.rect.adjusted(0, 2, 0, -2)
        painter.fillRect(rect, QColor("#1f1f3a" if zeile % 2 == 0 else "#1a1a3e"))
        painter.setFont(schrift(9 * self.zoom, True))
        breite, flaeche, box = ankreuzfeld(rect, self.zoom)
        marke = QRect(rect.x(), rect.y(), breite, rect.height())
        painter.fillRect(marke, QColor(streifen))
        painter.setPen(QColor("#000000"))
        painter.drawText(marke, A.AlignCenter, kuerzel)
        kaestchen(painter, box, zeile in modell.markiert)
        painter.setFont(schrift(9 * self.zoom))
        datum = mail["datum"]
        datum_b = painter.fontMetrics().horizontalAdvance(datum) + 10
        rechts = rect.adjusted(rect.width() - datum_b, 0, -10, 0)
        painter.setPen(QColor(sk.GRAU))
        painter.drawText(rechts, A.AlignRight | A.AlignVCenter, datum)
        links = flaeche.right() + 8
        text_b = max(0, rechts.left() - links - 8)
        absender_font = schrift(11 * self.zoom)
        betreff_font = schrift(10 * self.zoom)
        absender_h = QFontMetrics(absender_font).height()
        betreff_h = QFontMetrics(betreff_font).height()
        oben = rect.y() + (rect.height() - absender_h - betreff_h) // 2
        for text, font, farbe, hoehe in (
            (f"📧  {mail['absender'][:65]}", absender_font,
             sk.LIME if einstufung == "Whitelist" else sk.PINK, absender_h),
            (f"📝  {mail['betreff'][:85]}", betreff_font, sk.CYAN, betreff_h),
        ):
            painter.setFont(font)
            painter.setPen(QColor(farbe))
            text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, text_b)
            painter.drawText(QRect(links, oben, text_b, hoehe), A.AlignLeft | A.AlignVCenter, text)
            oben += hoehe
        tabelle = self.parent()
        if tabelle.hasFocus() and index == tabelle.currentIndex():
            fokusrahmen(painter, rect)
        painter.restore()

    def editorEvent(self, event, model, option, index):
        return False


class MailTabelle(QTableView):
    umgeschaltet = Signal(int)

    def __init__(self, modell):
        super().__init__()
        self.setModel(modell)
        self.setAccessibleName("E-Mails")
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setTabKeyNavigation(False)
        self.setShowGrid(False)
        self.horizontalHeader().hide()
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setStyleSheet(
            f"QTableView {{background:{sk.BG};border:0;}}"
        )
        self.setItemDelegate(MailDelegat(self))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.viewport().update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.hasFocus() and not self.currentIndex().isValid():
            painter = QPainter(self.viewport())
            fokusrahmen(painter, self.viewport().rect())
            painter.end()

    def umschalten(self, index):
        modell = self.model()
        erneuert = (Qt.CheckState.Unchecked if index.row() in modell.markiert else Qt.CheckState.Checked)
        if modell.setData(index, erneuert, ROLLE.CheckStateRole):
            self.umgeschaltet.emit(index.row())

    def keyPressEvent(self, event):
        taste = event.key()
        if taste == K.Key_Space:
            if not event.isAutoRepeat():
                self.umschalten(self.currentIndex())
            event.accept()
        elif taste in (K.Key_Home, K.Key_End) and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            modell = self.model()
            if modell.rowCount():
                zeile = 0 if taste == K.Key_Home else modell.rowCount() - 1
                self.setCurrentIndex(modell.index(zeile, 0))
            event.accept()
        else:
            super().keyPressEvent(event)
        if self.currentIndex().isValid():
            self.scrollTo(self.currentIndex())

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        position = event.position().toPoint()
        index = self.indexAt(position)
        if event.button() == Qt.MouseButton.LeftButton and index.isValid():
            flaeche = ankreuzfeld(self.visualRect(index), self.itemDelegate().zoom)[1]
            if flaeche.contains(position):
                self.umschalten(index)


class Auftrag(QThread):
    ergebnis = Signal(object, int, object, object)

    def __init__(self, konto, nummer, aufgabe):
        super().__init__()
        self.konto = konto
        self.nummer = nummer
        self.aufgabe = aufgabe

    def run(self):
        try:
            daten = self.aufgabe()
        except Exception as fehler:
            self.ergebnis.emit(self.konto, self.nummer, None, str(fehler))
        else:
            self.ergebnis.emit(self.konto, self.nummer, daten, None)


class Auftraege(QObject):
    def __init__(self):
        super().__init__()
        self.threads = set()

    def starten(self, konto, nummer, aufgabe, empfangen):
        thread = Auftrag(konto, nummer, aufgabe)
        self.threads.add(thread)
        thread.ergebnis.connect(empfangen, Qt.ConnectionType.QueuedConnection)
        # Die QObject-Instanz erst im GUI-Thread und nach Ende des Workers freigeben.
        thread.finished.connect(self.aufraeumen, Qt.ConnectionType.QueuedConnection)
        thread.start()

    @Slot()
    def aufraeumen(self):
        thread = self.sender()
        self.threads.discard(thread)
        thread.deleteLater()

    def warten(self):
        for thread in tuple(self.threads):
            thread.wait()


class Postfach(Fenster):
    hilfetext = ("Tab und Umschalt+Tab wechseln den Fokus. Eingabe und Leertaste lösen Knöpfe aus. "
                 "Pfeil hoch und runter wechseln die Mail. Leertaste schaltet ihre Markierung um. "
                 "Pos1 und Ende springen zur ersten und letzten Mail. Bild auf und ab blättert. "
                 "Anzeigen öffnet die eine angehakte Mail zum Lesen und Drucken, sie bleibt ungelesen. "
                 "Archivieren verschiebt die angehakten Mails in den Archivordner. "
                 "Esc schließt das Fenster, bei Markierungen mit Rückfrage. "
                 "Strg+Plus, Strg+Minus und Strg+0 ändern die Schriftgröße.")

    def __init__(self, parent, verbindungen, regeln, whitelist, auftraege, ansage=melden):
        super().__init__(ansage, parent)
        self.setWindowTitle("Postfach Übersicht")
        self.setAccessibleName("Postfach Übersicht")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        escape = QShortcut(QKeySequence("Esc"), self)
        escape.activated.connect(self.close)
        self.shortcuts.append(escape)
        self.verbindungen = dict(verbindungen)
        self.regeln = regeln
        self.whitelist = whitelist
        self.auftraege = auftraege
        self.konto = next(iter(self.verbindungen))
        self.nummer = 0
        self.laufend = None
        self.zeile = 0
        self.ladeergebnis_melden = True
        self.fonts = []
        self.kopfschriften = []
        self.konto_buttons = {}
        self.modell = MailModell(self.klassifizieren, self)
        self.tabelle = MailTabelle(self.modell)
        self.modell.dataChanged.connect(self.alle_aktualisieren)
        self.modell.modelReset.connect(self.alle_aktualisieren)
        self.tabelle.umgeschaltet.connect(self.umschaltung_melden)
        self.bauen()
        self.resize(1100, 780)
        self.setMinimumSize(750, 650)
        self.anpassen()
        self.laden()

    def klassifizieren(self, mail):
        wl = sk.ist_whitelisted(mail["absender"], self.whitelist)
        spam, _ = sk.ist_spam(mail["betreff"], mail["absender"], self.regeln)
        return ("Whitelist" if wl else "Spam" if spam else "unbekannt"), spam

    def label(self, text, farbe, groesse, fett=False):
        label = QLabel(text)
        label.setStyleSheet(f"color:{farbe};")
        label.setAccessibleName(ohne_symbole(text))
        self.fonts.append((label, groesse, fett))
        return label

    def knopf(self, text, aktion, bg, fg="#000000", fett=True, name=None):
        knopf = Knopf(text.replace("&", "&&"), aktion, name or text)
        knopf.farben(bg, fg)
        knopf.setMinimumHeight(ZIEL)
        self.fonts.append((knopf, 10, fett))
        return knopf

    def bauen(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 6)
        layout.setSpacing(6)
        titel = self.kopf_label("📋  Postfach Übersicht", sk.GOLD, 15, 24, True)
        layout.addWidget(titel, alignment=A.AlignHCenter)
        konten = QHBoxLayout()
        konten.setSpacing(6)
        for idx, (konto, _) in self.verbindungen.items():
            name = self.kontoname(konto)
            if len(self.verbindungen) == 1:
                konten.addWidget(self.label(f"📧  {name}", konto.get("farbe", sk.GOLD), 11, True))
            else:
                button = Knopf(f"  📧  {name.replace('&', '&&')}  ", partial(self.wechseln, idx), name)
                button.setCheckable(True)
                button.setMinimumHeight(ZIEL)
                self.konto_buttons[idx] = button
                konten.addWidget(button)
        konten.addStretch()
        layout.addLayout(konten)
        self.kontofarben()
        legende = QHBoxLayout()
        legende.addStretch()
        legende.setSpacing(16)
        for text, farbe in (("● Absender = Pink", sk.PINK), ("● Betreff = Hellblau", sk.CYAN),
                            ("● Whitelist-Streifen = Blau", sk.BLAU), ("● Spam-Streifen = Orange", sk.ORANGE)):
            legende.addWidget(self.kopf_label(text, farbe, 10, 14))
        legende.addStretch()
        layout.addLayout(legende)
        hinweis = self.label("Strg+Mausrad = Zoom  |  Goldenes Kästchen mit Haken = angehakt", sk.GRAU, 10)
        hinweis.setAccessibleName("Haken bedeutet angehakt")
        layout.addWidget(hinweis, alignment=A.AlignHCenter)
        self.alle = self.knopf("  ALLE AUSWAEHLEN", self.alle_umschalten, sk.BG, sk.GOLD,
                               name="ALLE AUSWAEHLEN")
        self.alle.setCheckable(True)
        self.alle.setIconSize(QSize(36, 36))
        layout.addWidget(self.alle, alignment=A.AlignLeft)
        layout.addWidget(self.tabelle, 1)
        markieren = [
            self.knopf("☑  Alle markieren", partial(self.markieren, True), sk.GOLD, fett=False,
                       name="Alle markieren"),
            self.knopf("☐  Keine markieren", partial(self.markieren, False), sk.BG3, sk.WEISS,
                       fett=False, name="Keine markieren"),
        ]
        markieren += [
            self.knopf("👁  Anzeigen", self.anzeigen, sk.CYAN, name="Anzeigen"),
            self.knopf("📦 Archivieren", self.archivieren, sk.LIME, name="Archivieren"),
            self.knopf("✅ Auf Whitelist", self.auf_whitelist, sk.BLAU, name="Auf Whitelist"),
        ]
        aktionen = [
            self.knopf("🧠 Lernen & Löschen", partial(self.loeschen, True), sk.GRUEN,
                       name="Lernen & Löschen"),
            self.knopf("🗑  Nur löschen", partial(self.loeschen, False), sk.ORANGE,
                       name="Nur löschen"),
            self.knopf("↺  Neu laden", self.neu_laden, sk.BG3, sk.WEISS, name="Neu laden"),
            self.knopf("✖  Schließen", self.close, sk.BG2, sk.WEISS, name="Schließen"),
        ]
        for knoepfe in (markieren, aktionen):
            zeile = QHBoxLayout()
            zeile.setSpacing(10)
            zeile.addStretch()
            for knopf in knoepfe:
                zeile.addWidget(knopf)
            zeile.addStretch()
            layout.addLayout(zeile)
        self.status.setAlignment(A.AlignHCenter)
        layout.addWidget(self.status)
        self.arbeitsknoepfe = [self.alle, *self.konto_buttons.values(), *markieren, *aktionen[:-1]]
        tabfolge([*self.konto_buttons.values(), self.alle, self.tabelle, *markieren,
                  *aktionen, self.status])
        self.tabelle.viewport().installEventFilter(self)

    def kopf_label(self, text, farbe, punkte, minimum_px, fett=False):
        label = QLabel(text)
        label.setStyleSheet(f"color:{farbe};")
        # Farbnamen der Legende sieht man, vorgelesen helfen sie nicht.
        label.setAccessibleName(ohne_symbole(text).split(" = ")[0])
        self.kopfschriften.append((label, punkte, minimum_px, fett))
        return label

    @staticmethod
    def kontoname(konto):
        return konto.get("name") or konto["email"]

    def kontofarben(self):
        for idx, knopf in self.konto_buttons.items():
            konto, _ = self.verbindungen[idx]
            aktiv = idx == self.konto
            farbe = konto.get("farbe", sk.BLAU)
            knopf.setChecked(aktiv)
            knopf.setFont(schrift(10 * self.schriftfaktor(), aktiv))
            knopf.farben(farbe if aktiv else "#2a2a3e",
                         "#000000" if aktiv and sk._hell(farbe) else "#ffffff",
                         sk.GOLD if aktiv else None, 3 if aktiv else 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.anpassen()

    def schriftfaktor(self):
        # Auch am Tk-Vergleichsmaß von 750 × 550 gelten die Basis-Schriftgrößen.
        return self.zoom * max(1.0, min(3.0, self.width() / 1100, self.height() / 780))

    def anpassen(self):
        faktor = self.schriftfaktor()
        for widget, groesse, fett in self.fonts:
            widget.setFont(schrift(groesse * faktor, fett))
        # Die Pixelgrößen stammen aus dem Tk-Vergleich bei 750 × 550.
        normalanteil = max(0.0, min(1.0, (self.width() - 750) / 350,
                                   (self.height() - 550) / 230))
        for label, punkte, minimum_px, fett in self.kopfschriften:
            normal_px = punkte * label.logicalDpiY() / 72
            px = minimum_px + (normal_px - minimum_px) * normalanteil
            label.setFont(schrift(px * faktor, fett, pixel=True))
        self.status.setFont(schrift(10 * faktor))
        self.kontofarben()
        self.tabelle.itemDelegate().zoom = faktor
        header = self.tabelle.verticalHeader()
        header.setMinimumSectionSize(1)
        header.setDefaultSectionSize(max(64, round(70 * faktor)))
        self.tabelle.viewport().update()

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.wheelEvent(event)
            return True
        return super().eventFilter(widget, event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.setze_zoom(max(0.5, min(4.0, self.zoom * (1.12 if event.angleDelta().y() > 0 else 0.89))))
            event.accept()
        else:
            super().wheelEvent(event)

    def closeEvent(self, event):
        if self.laufend in ("lernen", "loeschen", "archivieren"):
            self.meldung("Bitte warten, bis das Verschieben abgeschlossen ist.", sk.GOLD)
            event.ignore()
        elif self.modell.markiert and not self.dialog(
                "Markierungen verwerfen?", "Sollen die Markierungen verworfen werden?", frage=True):
            event.ignore()
        else:
            self.nummer += 1
            event.accept()

    def fokussieren(self):
        if self.modell.mails:
            index = self.modell.index(min(self.zeile, self.modell.rowCount() - 1), 0)
            self.tabelle.setCurrentIndex(index)
            self.tabelle.scrollTo(index)
        self.tabelle.setFocus(Qt.FocusReason.OtherFocusReason)

    def wechseln(self, idx):
        if idx != self.konto:
            self.konto = idx
            self.zeile = 0
            self.setWindowTitle(ohne_symbole(f"Postfach – {self.kontoname(self.verbindungen[idx][0])}"))
            self.laden()
        self.kontofarben()

    def neu_laden(self):
        self.zeile = max(0, self.tabelle.currentIndex().row())
        self.laden()

    def laden(self, ergebnis_behalten=False):
        self.modell.laden([])
        if not ergebnis_behalten:
            self.meldung("Lädt E-Mails…", sk.GOLD)
        self.fokussieren()
        self.ladeergebnis_melden = not ergebnis_behalten
        self.job("laden", self.verbindungen[self.konto][1].mails_laden)

    def job(self, art, arbeit):
        self.nummer += 1
        self.laufend = art
        self.auftraege.starten(self.konto, self.nummer, arbeit, self.empfangen)

    @Slot(object, int, object, object)
    def empfangen(self, konto, nummer, daten, fehler):
        if (konto, nummer) != (self.konto, self.nummer):
            return
        art, self.laufend = self.laufend, None
        if art == "laden":
            if fehler is not None:
                self.meldung(f"Fehler: {fehler}", sk.ROT)
                return
            tabelle_hatte_fokus = self.tabelle.hasFocus() or QApplication.focusWidget() is None
            self.modell.laden(daten)
            einordnungen = self.modell.einstufungen
            zahlen = ((len(daten), "E-Mails"),
                      (sum(e[0] == "Whitelist" for e in einordnungen), "Whitelist"),
                      (sum(e[1] for e in einordnungen), "Spam"))
            zusammenfassung = ", ".join(f"{n} {name}" for n, name in zahlen if n) or "Keine E-Mails"
            if self.ladeergebnis_melden:
                self.meldung(zusammenfassung)
            if tabelle_hatte_fokus:
                self.fokussieren()
            return
        for knopf in self.arbeitsknoepfe:
            knopf.setEnabled(True)
        if art == "anzeigen":
            if fehler is not None:
                self.meldung(f"Anzeigen fehlgeschlagen. {fehler}", sk.ROT)
                self.fokussieren()
            else:
                self.mail_zeigen(daten)
            return
        if art == "archivieren":
            if fehler is not None:
                self.meldung(f"Archivieren fehlgeschlagen. {fehler}", sk.ROT)
                self.fokussieren()
                return
            anzahl, ordner = daten
            text = (f"{anzahl} Mail(s) in den Ordner „{ordner}“ archiviert." if anzahl
                    else "Es wurden keine Mails archiviert.")
            if anzahl < self.angefordert:
                text += f" {self.angefordert - anzahl} Mail(s) wurden nicht verschoben."
            self.meldung(text)
            self.laden(ergebnis_behalten=True)
            return
        if fehler is not None:
            prefix = "Verschieben in den Papierkorb fehlgeschlagen." if art == "lernen" else "Fehler:"
            self.meldung(f"{prefix} {fehler}", sk.ROT)
            self.fokussieren()
            return
        if daten:
            text = f"✅ {daten} Mail(s) in den Papierkorb verschoben."
        else:
            text = "Es wurden keine Mails in den Papierkorb verschoben."
        self.meldung(text + self.lernmeldung, sk.GRAU if daten else sk.ROT)
        self.laden(ergebnis_behalten=True)

    def alle_aktualisieren(self, *_):
        alle = bool(self.modell.mails) and len(self.modell.markiert) == self.modell.rowCount()
        self.alle.setChecked(alle)
        symbol = QPixmap(36, 36)
        symbol.fill(QColor(sk.BG))
        painter = QPainter(symbol)
        kaestchen(painter, symbol.rect(), alle)
        painter.end()
        self.alle.setIcon(QIcon(symbol))

    def markieren(self, an):
        self.modell.alle(an)
        anzahl = len(self.modell.markiert)
        self.meldung(f"{anzahl} E-Mails markiert." if anzahl else "Keine E-Mails markiert.")
        self.zeile = max(0, self.tabelle.currentIndex().row())
        self.fokussieren()

    def alle_umschalten(self):
        self.markieren(self.alle.isChecked())
        self.alle_aktualisieren()

    def auswahl(self):
        self.zeile = max(0, self.tabelle.currentIndex().row())
        return [self.modell.mails[i] for i in sorted(self.modell.markiert)]

    def umschaltung_melden(self, zeile):
        mail = self.modell.mails[zeile]
        zustand = "Angehakt" if zeile in self.modell.markiert else "Nicht angehakt"
        self.meldung(f"{zustand}: {mail['absender']}, {mail['betreff']}")

    def beschaeftigen(self):
        for knopf in self.arbeitsknoepfe:
            knopf.setEnabled(False)
        self.fokussieren()

    def archivieren(self):
        auswahl = self.auswahl()
        if not auswahl:
            self.meldung("Bitte Haken bei den Mails setzen, die archiviert werden sollen.")
            self.fokussieren()
            return
        self.angefordert = len(auswahl)
        imap = self.verbindungen[self.konto][1]
        self.meldung(f"Archiviert {len(auswahl)} Mails…", sk.GOLD)
        self.beschaeftigen()
        self.job("archivieren", partial(imap.archivieren, [mail.get("uid") for mail in auswahl],
                                        auswahl[0].get("uidvalidity")))

    def anzeigen(self):
        auswahl = self.auswahl()
        if len(auswahl) != 1:
            self.meldung("Zum Anzeigen bitte genau bei einer Mail den Haken setzen.")
            self.fokussieren()
            return
        self.zeile = min(self.modell.markiert)
        imap = self.verbindungen[self.konto][1]
        uid, uidvalidity = auswahl[0].get("uid"), auswahl[0].get("uidvalidity")
        self.meldung("Lädt die Mail…", sk.GOLD)
        self.beschaeftigen()
        self.job("anzeigen", lambda: mail_als_text(imap.mail_lesen(uid, uidvalidity)))

    def mail_zeigen(self, text):
        self.meldung("Mail wird angezeigt.")
        dialog = MailDialog(self, text, self.ansage)
        dialog_ausfuehren(dialog)
        dialog.deleteLater()
        self.fokussieren()

    def auf_whitelist(self):
        auswahl = self.auswahl()
        if not auswahl:
            self.meldung("Haken bei den Mails setzen die auf die Whitelist sollen.")
            self.fokussieren()
            return
        try:
            neu = whitelist_erweitern(auswahl, self.whitelist, sk.whitelist_speichern, sk.log_schreiben)
        except Exception as fehler:
            self.meldung(f"Fehler: {fehler}", sk.ROT)
            self.fokussieren()
            return
        self.meldung(f"{neu} Absender hinzugefügt." if neu else "Keine neuen Absender.")
        self.laden(ergebnis_behalten=True)

    def loeschen(self, lernend):
        auswahl = self.auswahl()
        if not auswahl:
            self.meldung("Bitte Haken bei den Spam-Mails setzen." if lernend else
                         "Bitte Haken bei den Mails setzen.")
            self.fokussieren()
            return
        anzahl = len(auswahl)
        if lernend:
            titel = "Lernen & Löschen?"
            frage = (f"{anzahl} Mails in den Papierkorb und dauerhaft merken?\n\n"
                     "Absender UND Betreff-Keywords werden gelernt.")
        else:
            titel = "Nur löschen?"
            frage = f"{anzahl} Mails einmalig in den Papierkorb?"
        if not self.dialog(titel, frage, frage=True):
            self.fokussieren()
            return
        self.lernmeldung = ""
        if lernend:
            try:
                absender, keywords = lernen(auswahl, self.regeln, sk.betreff_keywords_extrahieren,
                                            sk.keyword_zulaessig, sk.regeln_speichern, sk.log_schreiben)
            except Exception as fehler:
                self.meldung(f"Fehler: {fehler}", sk.ROT)
                self.fokussieren()
                return
            self.lernmeldung = "".join(f"\n{n} {was}" for n, was in (
                (absender, "Absender blockiert"), (keywords, "Keywords gelernt")) if n)
        else:
            for mail in auswahl:
                sk.log_schreiben(f"🗑  Einmalig gelöscht: {mail['absender'][:50]}", "rot")
        imap = self.verbindungen[self.konto][1]
        ids = [mail.get("uid") for mail in auswahl]
        self.meldung(f"Löscht {anzahl} Mails…", sk.ROT if lernend else sk.ORANGE)
        self.beschaeftigen()
        self.job("lernen" if lernend else "loeschen", partial(imap.loeschen, ids, auswahl[0].get("uidvalidity")))


class MailDialog(QDialog):
    """Zeigt eine Mail als reinen Text zum Lesen und Drucken."""

    def __init__(self, parent, text, ansage=melden):
        super().__init__(parent)
        self.ansage = ansage
        self.zoom = 1.0
        self.setModal(True)
        self.setWindowTitle("Mail anzeigen")
        self.setAccessibleName("Mail anzeigen")
        self.setStyleSheet(f"MailDialog {{background:{sk.BG};}}")
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText(text)
        self.text.setTabChangesFocus(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByKeyboard
                                          | Qt.TextInteractionFlag.TextSelectableByMouse)
        self.text.setAccessibleName("Mailtext")
        self.text.setAccessibleDescription("Absender, Datum, Betreff und Text.")
        self.text.setStyleSheet(
            f"QPlainTextEdit {{background:{sk.BG2};color:{sk.WEISS};border:3px solid {sk.BG3};}}"
            f"QPlainTextEdit:focus {{border-color:{FOKUS};}}")
        textmenue_tasten(self.text)
        layout.addWidget(self.text, 1)
        self.status = QLineEdit()
        self.status.setReadOnly(True)
        self.status.setAccessibleName("Meldungen")
        self.status.setStyleSheet(
            f"QLineEdit {{background:{sk.BG};color:{sk.GRAU};border:3px solid {sk.BG};}}"
            f"QLineEdit:focus {{border-color:{FOKUS};}}")
        textmenue_tasten(self.status)
        layout.addWidget(self.status)
        zeile = QHBoxLayout()
        zeile.addStretch()
        self.drucken_knopf = Knopf("🖨  Drucken", self.drucken, "Drucken")
        self.drucken_knopf.farben(sk.GOLD)
        self.schliessen = Knopf("✖  Schließen", self.reject, "Schließen")
        self.schliessen.farben(sk.BG2, sk.WEISS)
        for knopf in (self.drucken_knopf, self.schliessen):
            knopf.setMinimumSize(3 * ZIEL, ZIEL)
            zeile.addWidget(knopf)
        zeile.addStretch()
        layout.addLayout(zeile)
        tabfolge([self.text, self.drucken_knopf, self.schliessen, self.status])
        for taste, aktion in (("Ctrl++", partial(self.zoom_schritt, 1)),
                              ("Ctrl+=", partial(self.zoom_schritt, 1)),
                              ("Ctrl+-", partial(self.zoom_schritt, -1)),
                              ("Ctrl+0", partial(self.zoom_schritt, 0)),
                              ("Ctrl+P", self.drucken)):
            shortcut = QShortcut(QKeySequence(taste), self)
            shortcut.activated.connect(aktion)
        self.zoom_schritt(0)
        platz = self.screen().availableGeometry()
        self.resize(min(1000, round(platz.width() * 0.9)), min(800, round(platz.height() * 0.9)))
        self.text.setFocus()

    def zoom_schritt(self, schritt):
        self.zoom = 1.0 if schritt == 0 else max(0.8, min(2.5, self.zoom + schritt * 0.1))
        self.text.setFont(schrift(15 * self.zoom))
        for widget in (self.status, self.drucken_knopf, self.schliessen):
            widget.setFont(schrift(12 * self.zoom, True))

    def meldung(self, text):
        text = ohne_symbole(text)
        self.status.setText(text)
        self.status.setCursorPosition(0)
        self.ansage(text)

    def drucken(self):
        try:
            drucker = QPrinter(QPrinter.PrinterMode.HighResolution)
            drucker.setDocName("E-Mail")
            auswahl = QPrintDialog(drucker, self)
            auswahl.setWindowTitle("Mail drucken")
            if not dialog_ausfuehren(auswahl):
                self.meldung("Drucken abgebrochen.")
                return
            dokument = QTextDocument()
            dokument.setDefaultFont(schrift(12))
            dokument.setPlainText(self.text.toPlainText())
            dokument.print_(drucker)
            if drucker.printerState() == QPrinter.PrinterState.Error:
                raise OSError("Der Drucker meldet einen Fehler.")
        except Exception as fehler:
            logging.exception("Drucken fehlgeschlagen")
            self.meldung(f"Drucken fehlgeschlagen: {fehler}")
        else:
            self.meldung("Mail an den Drucker gesendet.")


class FormularDialog(QDialog):
    def __init__(self, parent, titel, kopf, ansage):
        super().__init__(parent)
        self.ansage = ansage
        self.setWindowTitle(titel)
        self.setAccessibleName(titel)
        hilfe = QShortcut(QKeySequence("F1"), self)
        hilfe.setAutoRepeat(False)
        hilfe.activated.connect(self.hilfe)
        self.setFont(schrift(11))
        self.setStyleSheet(f"""
            QDialog {{ background: {sk.BG}; }}
            QLabel {{ color: {sk.WEISS}; }}
            QFrame#karte {{ background: {sk.BG2}; }}
            QLineEdit, QSpinBox, QListWidget {{
                color: {sk.WEISS}; background: {sk.BG3};
                border: 2px solid {sk.GRAU}; padding: 5px;
                selection-background-color: {sk.GOLD}; selection-color: black;
            }}
            QSpinBox {{ color: {sk.GOLD}; }}
            QListWidget {{ background: {sk.BG2}; border-color: {sk.GOLD}; }}
            QCheckBox {{ color: {sk.GRUEN}; border: 2px solid transparent; }}
            QLineEdit:focus, QSpinBox:focus, QListWidget:focus, QCheckBox:focus,
            QLabel#status:focus {{ border: 2px solid {FOKUS}; }}
            QLabel#status:!focus {{ border: 2px solid transparent; }}
            QLineEdit:disabled {{ color: {sk.GRAU}; }}
        """)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(24, 16, 24, 10)
        titel_label = QLabel(kopf)
        titel_label.setAccessibleName(ohne_symbole(kopf))
        titel_label.setFont(schrift(15, True))
        titel_label.setStyleSheet(f"color: {sk.GOLD};")
        self.layout.addWidget(titel_label, alignment=A.AlignHCenter)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.beschreiben(self.status, "Meldungen", "Ergebnis der letzten Aktion.")

    def hilfe(self):
        meldungsdialog(self, "Tastaturhilfe",
                       "Tab und Umschalt+Tab wechseln den Fokus. Eingabe und Leertaste lösen Knöpfe aus. "
                       "Mit den Pfeiltasten wählst du Listeneinträge. Alt plus unterstrichener Buchstabe "
                       "springt zum beschrifteten Feld. Umschalt+F10 oder die Menütaste öffnet "
                       "das Kontextmenü in Textfeldern. Esc schließt den Dialog.")

    @staticmethod
    def beschreiben(widget, name, beschreibung):
        widget.setAccessibleName(name)
        widget.setAccessibleDescription(beschreibung)
        return widget

    def label(self, text, feld, beschreibung):
        label = QLabel(text)
        label.setBuddy(feld)
        self.beschreiben(feld, text.rstrip(":").replace("&", ""), beschreibung)
        if isinstance(feld, (QLineEdit, QTextEdit)):
            textmenue_tasten(feld)
        return label

    def knopf(self, text, name, beschreibung, aktion, bg, fg="#000000"):
        knopf = Knopf(text, aktion, name)
        knopf.setFont(schrift(10, True))
        knopf.farben(bg, fg)
        return self.beschreiben(knopf, name, beschreibung)

    def meldung(self, text):
        text = ohne_symbole(text)
        self.status.setText(text)
        self.ansage(text)

    def fertig_bauen(self, widgets, standard):
        self.layout.addWidget(self.status)
        tabfolge([*widgets, self.status])
        standard.setDefault(True)
        widgets[0].setFocus()


class ArbeitsDialog(FormularDialog):
    def __init__(self, parent, titel, kopf, auftraege, ansage):
        super().__init__(parent, titel, kopf, ansage)
        self.auftraege = auftraege
        self.arbeitet = False
        self.arbeitsknoepfe = []
        self.zoom = 1.0
        for taste, schritt in (("Ctrl++", 0.1), ("Ctrl+=", 0.1), ("Ctrl+-", -0.1)):
            shortcut = QShortcut(QKeySequence(taste), self)
            shortcut.activated.connect(partial(self.zoom_schritt, schritt))

    def fertig_bauen(self, widgets, standard):
        super().fertig_bauen(widgets, standard)
        self.zoom_schriften = [(widget, widget.font()) for widget in self.findChildren(QWidget)
                               if isinstance(widget, (QLabel, QLineEdit, QListWidget, QTextEdit, Knopf))]
        self.installEventFilter(self)
        for widget, _font in self.zoom_schriften:
            if isinstance(widget, (QListWidget, QTextEdit)):
                widget.viewport().installEventFilter(self)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y():
                self.zoom_schritt(0.1 if event.angleDelta().y() > 0 else -0.1)
            return True
        return super().eventFilter(widget, event)

    def zoom_schritt(self, schritt):
        self.zoom = max(0.8, min(2.0, self.zoom + schritt))
        for widget, basis in self.zoom_schriften:
            font = QFont(basis)
            font.setPointSizeF(basis.pointSizeF() * self.zoom)
            widget.setFont(font)


    def arbeit_starten(self, aufgabe):
        self.arbeitet = True
        for knopf in self.arbeitsknoepfe:
            knopf.setEnabled(False)
        self.auftraege.starten(None, 0, aufgabe, self.empfangen)

    @Slot(object, int, object, object)
    def empfangen(self, _art, _nummer, daten, fehler):
        self.arbeitet = False
        for knopf in self.arbeitsknoepfe:
            knopf.setEnabled(True)
        if fehler is not None:
            self.meldung(f"Fehler: {fehler}")
        else:
            self.ergebnis(daten)

    def zeile(self, *widgets):
        zeile = QHBoxLayout()
        for widget in widgets:
            zeile.addWidget(widget)
        self.layout.addLayout(zeile)

    def schliessen_knopf(self):
        return self.knopf("✖  Schließen", "Schließen", "Schließt den Dialog.",
                          self.reject, sk.BG3, sk.WEISS)


class EintraegeDialog(ArbeitsDialog):
    def __init__(self, parent, daten, schluessel, auftraege, ansage=melden):
        keyword = schluessel == "keywords"
        titel = "Keywords – Spam-Wörter verwalten" if keyword else "Whitelist – immer durchlassen"
        kopf = "🔑  Spam-Keywords" if keyword else "✅  Whitelist"
        super().__init__(parent, titel, kopf, auftraege, ansage)
        self.daten = daten
        self.schluessel = schluessel
        self.speichern = sk.regeln_speichern if keyword else sk.whitelist_speichern
        farbe = sk.GOLD if keyword else sk.GRUEN
        if not keyword:
            self.layout.itemAt(0).widget().setStyleSheet(f"color: {farbe};")
        info = QLabel("Enthält ein Betreff eines dieser Wörter, wird die Mail gelöscht."
                      if keyword else "Diese Absender werden nie gelöscht.")
        info.setAlignment(A.AlignHCenter)
        info.setWordWrap(True)
        self.layout.addWidget(info)
        self.eingabe = QLineEdit()
        label = self.label("Neues &Keyword:" if keyword else "Neuer &Eintrag:", self.eingabe,
                           "Spam-Schlüsselwort oder kurze Wortgruppe." if keyword else
                           "Erlaubte E-Mail-Adresse oder Domain.")
        self.hinzufuegen = self.knopf("➕ Hinzufügen", "Hinzufügen", "Speichert den neuen Eintrag.",
                                     self.hinzufuegen_starten, farbe)
        self.zeile(label, self.eingabe, self.hinzufuegen)
        self.liste = QListWidget()
        self.liste.setStyleSheet(f"""
            QListWidget {{ color: {farbe}; border-color: {farbe};
                           selection-background-color: {farbe}; }}
            QListWidget:focus {{ border-color: {FOKUS}; }}
        """)
        self.layout.addWidget(self.label("&Aktuelle Keywords:" if keyword else "&Aktuelle Einträge:",
                                         self.liste, "Gespeicherte Einträge."))
        self.layout.addWidget(self.liste, 1)
        self.liste.currentTextChanged.connect(self.auswahl_melden)
        self.entfernen = self.knopf("🗑  Markierten entfernen", "Markierten entfernen",
                                   "Entfernt den ausgewählten Eintrag.",
                                   self.entfernen_starten, sk.ROT, sk.WEISS)
        self.schliessen = self.schliessen_knopf()
        self.zeile(self.entfernen, self.schliessen)
        self.arbeitsknoepfe = [self.hinzufuegen, self.entfernen]
        self.fertig_bauen([self.eingabe, self.hinzufuegen, self.liste, self.entfernen, self.schliessen],
                          self.hinzufuegen)
        self.resize(700, 640 if keyword else 620)
        self.setMinimumSize(550, 450)

    def showEvent(self, event):
        super().showEvent(event)
        self.liste_laden()

    def liste_laden(self):
        zeile = self.liste.currentRow()
        self.liste.blockSignals(True)
        self.liste.clear()
        self.liste.addItems(kern.eintraege(self.daten, self.schluessel))
        if zeile >= 0 and self.liste.count():
            self.liste.setCurrentRow(min(zeile, self.liste.count() - 1))
        self.liste.blockSignals(False)

    def auswahl_melden(self, text):
        if text:
            self.meldung(f"Ausgewählt: {text}")

    def hinzufuegen_starten(self):
        wert = self.eingabe.text()
        if not wert.strip():
            self.meldung("Bitte einen Eintrag eingeben.")
            return
        self.aendern(wert, False)

    def entfernen_starten(self):
        eintrag = self.liste.currentItem()
        if eintrag is None or not eintrag.isSelected():
            self.meldung("Bitte einen Eintrag auswählen.")
            return
        self.aendern(eintrag.text(), True)

    def aendern(self, wert, entfernen):
        if self.arbeitet:
            return
        self.hinzufuegen_laeuft = not entfernen
        self.eingabe.setReadOnly(True)
        self.meldung("Speichere Änderung…")
        self.arbeit_starten(partial(kern.eintrag_aendern, self.daten, self.schluessel, wert,
                                    entfernen, self.speichern, sk.log_schreiben, sk.keyword_zulaessig))

    @Slot(object, int, object, object)
    def empfangen(self, art, nummer, daten, fehler):
        self.eingabe.setReadOnly(False)
        super().empfangen(art, nummer, daten, fehler)

    def ergebnis(self, daten):
        if self.hinzufuegen_laeuft:
            self.eingabe.clear()
        self.liste_laden()
        self.meldung(daten)


class ProtokollDialog(ArbeitsDialog):
    FARBEN = dict(rot=sk.ROT, gruen=sk.GRUEN, gold=sk.GOLD, grau=sk.GRAU, weiss=sk.WEISS, blau=sk.BLAU)

    def __init__(self, parent, pruefen, auftraege, ansage=melden):
        super().__init__(parent, "Protokoll", "📄  Protokoll", auftraege, ansage)
        self.pruefen = pruefen
        legende = QLabel("   ".join(
            f'<span style="color:{self.FARBEN[farbe]}">● {text}</span>'
            for text, farbe in (("Gelöscht", "rot"), ("Whitelist", "blau"),
                                ("Sauber", "gruen"), ("System", "gold"))))
        legende.setAccessibleName("Legende: Gelöscht, Whitelist, Sauber, System")
        self.layout.addWidget(legende, alignment=A.AlignHCenter)
        self.protokoll = QTextEdit()
        self.protokoll.setReadOnly(True)
        self.protokoll.setTabChangesFocus(True)
        self.protokoll.setStyleSheet(f"""
            QTextEdit {{ color: {sk.WEISS}; background: #0d0d1a; padding: 8px;
                         border: 2px solid {sk.GRAU}; }}
            QTextEdit:focus {{ border-color: {FOKUS}; }}
        """)
        self.layout.addWidget(self.label("P&rotokolleinträge:", self.protokoll,
                                         "Zeit und Text der letzten Ereignisse."))
        self.layout.addWidget(self.protokoll, 1)
        self.jetzt = self.knopf("▶  Jetzt prüfen", "Jetzt prüfen", "Startet die manuelle Mailprüfung.",
                               self.jetzt_pruefen, sk.GRUEN)
        self.refresh = self.knopf("↺  Aktualisieren", "Aktualisieren", "Zeigt die neuesten Einträge und Zähler.",
                                 self.manuell_aktualisieren, sk.GOLD)
        self.leeren = self.knopf("🗑  Leeren", "Leeren", "Leert das Protokoll nach einer Rückfrage.",
                                self.leeren_starten, sk.ROT, sk.WEISS)
        self.schliessen = self.schliessen_knopf()
        self.zeile(self.jetzt, self.refresh, self.leeren, self.schliessen)
        self.zaehler = QLabel()
        self.zaehler.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.zaehler.setStyleSheet(f"""
            QLabel {{ background: {sk.BG3}; padding: 8px; border: 2px solid transparent; }}
            QLabel:focus {{ border-color: {FOKUS}; }}
        """)
        self.layout.addWidget(self.label("Zä&hler:", self.zaehler,
                                         "Zahlen der letzten Prüfung und Gesamtzahl gelöschter Mails."))
        self.layout.addWidget(self.zaehler)
        self.arbeitsknoepfe = [self.leeren]
        self.fertig_bauen([self.protokoll, self.jetzt, self.refresh, self.leeren,
                           self.schliessen, self.zaehler], self.refresh)
        self.letzte_eintraege = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.aktualisieren)
        self.resize(1000, 700)
        self.setMinimumSize(700, 500)

    def showEvent(self, event):
        super().showEvent(event)
        self.aktualisieren()
        self.timer.start(3000)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def aktualisieren(self):
        eintraege = tuple(sk._log_eintraege)
        if eintraege != self.letzte_eintraege:
            self.letzte_eintraege = eintraege
            zeilen = [f'<span style="color:{self.FARBEN.get(farbe, sk.WEISS)}">'
                      f'{escape(f"[{zeit}]  {ohne_symbole(text)}")}</span>' for zeit, text, farbe in eintraege]
            scroll = self.protokoll.verticalScrollBar()
            position = scroll.value()
            am_ende = position == scroll.maximum()
            self.protokoll.setHtml("<br>".join(zeilen) or "Noch keine Einträge.")
            scroll.setValue(scroll.maximum() if am_ende else position)
        stats = sk._statistik
        self.zaehler.setText("   ·   ".join(f"{name}: {zahl}" for name, zahl in (
            ("Gesamt", stats["letzter_scan_total"]),
            ("Gelöscht", stats["letzter_scan_spam"]),
            ("Whitelist", stats["letzter_scan_whitelist"]),
            ("Unbekannt", stats["letzter_scan_unbekannt"]),
            ("Gelöscht gesamt", sk._zaehler.gesamt()),
        ) if zahl) or "Noch nichts gezählt")

    def manuell_aktualisieren(self):
        self.aktualisieren()
        self.meldung(f"Protokoll aktualisiert. {self.zaehler.text()}")

    def jetzt_pruefen(self):
        self.pruefen()
        self.meldung("Manuelle Prüfung angestoßen.")

    def leeren_starten(self):
        frage = "Soll das Protokoll wirklich geleert werden?"
        self.meldung(frage)
        if bestaetigen(self, "Protokoll leeren?", frage):
            self.meldung("Leere Protokoll…")
            self.arbeit_starten(partial(kern.protokoll_leeren, sk.LOG_DATEI, sk._log_eintraege))
        else:
            self.meldung("Leeren abgebrochen.")

    def ergebnis(self, _daten):
        self.aktualisieren()
        self.meldung("Protokoll geleert.")


class SpamlistenDialog(ArbeitsDialog):
    fortschritt = Signal(str)

    def __init__(self, parent, regeln, auftraege, ansage=melden):
        super().__init__(parent, "Spam-Liste laden", "⬇  Spam-Liste laden", auftraege, ansage)
        self.regeln = regeln
        self.fortschritt.connect(self.fortschritt_empfangen, Qt.ConnectionType.QueuedConnection)
        info = QLabel("Lädt bekannte Spam-Domains und fügt sie dauerhaft zu deinen Regeln hinzu.")
        info.setAlignment(A.AlignHCenter)
        info.setWordWrap(True)
        self.layout.addWidget(info)
        self.start = self.knopf("⬇  Jetzt herunterladen", "Jetzt herunterladen",
                               "Lädt die Spam-Liste und speichert sie in den Regeln.",
                               self.herunterladen, sk.GRUEN)
        self.schliessen = self.schliessen_knopf()
        self.zeile(self.start, self.schliessen)
        self.arbeitsknoepfe = [self.start]
        self.fertig_bauen([self.start, self.schliessen], self.start)
        self.resize(520, 280)

    def herunterladen(self):
        if self.arbeitet:
            return
        self.meldung("Download gestartet.")
        self.arbeit_starten(partial(sk.spam_liste_laden, self.regeln, self.fortschritt.emit))

    @Slot(str)
    def fortschritt_empfangen(self, text):
        farbe = sk.ROT if text.startswith("Fehler:") else sk.GOLD
        self.status.setStyleSheet(f"color: {farbe};")
        self.meldung(text)

    def ergebnis(self, anzahl):
        if anzahl is not None:
            self.status.setStyleSheet(f"color: {sk.GRUEN};")
            self.meldung(f"{anzahl} Spam-Domains geladen!" if anzahl else "Keine neuen Spam-Domains.")


class KontoDialog(FormularDialog):
    def __init__(self, parent, konto, farbe_idx, speichern, auftraege, ansage=melden):
        super().__init__(parent, "Konto bearbeiten" if konto else "Neues Konto",
                         "✉  Konto einrichten", ansage)
        self.resize(580, 500)
        self.speichern = speichern
        self.auftraege = auftraege
        konto = konto or {}
        self.farbe = konto.get("farbe", sk.KONTO_FARBEN[farbe_idx])
        karte = QFrame()
        karte.setObjectName("karte")
        formular = QGridLayout(karte)
        formular.setContentsMargins(18, 14, 18, 14)
        formular.setColumnStretch(1, 1)
        self.layout.addWidget(karte)

        self.name = QLineEdit(konto.get("name", ""))
        self.email = QLineEdit(konto.get("email", ""))
        self.passwort = QLineEdit(konto.get("passwort") or "")
        self.passwort.setEchoMode(QLineEdit.EchoMode.Password)
        self.auto = self.beschreiben(QCheckBox("Auto-Erkennung"), "Auto-Erkennung",
                                    "IMAP-Server und Port aus der E-Mail-Adresse ermitteln.")
        self.server = QLineEdit(konto.get("server") or "")
        self.port = QLineEdit(str(konto.get("port", 993)))
        self.port.setMaximumWidth(110)
        self.farbknopf = self.knopf("", "Farbe", "Zur nächsten Kontofarbe wechseln.",
                                    self.farbe_wechseln, self.farbe)
        self.farbknopf.setFixedWidth(54)
        farbzeile = QHBoxLayout()
        farbzeile.addWidget(self.farbknopf)
        farbzeile.addWidget(QLabel("(klicken zum Wechseln)"))
        farbzeile.addStretch()
        serverzeile = QHBoxLayout()
        serverzeile.addWidget(self.auto)
        serverzeile.addWidget(self.server, 1)
        for zeile, (text, feld, beschreibung, zeilenlayout) in enumerate((
                ("&Name:", self.name, "Anzeigename des Kontos.", None),
                ("&E-Mail:", self.email, "E-Mail-Adresse für die Anmeldung.", None),
                ("&Passwort:", self.passwort, "Verdecktes Passwort für die Anmeldung.", None),
                ("IMAP-&Server:", self.server, "Servername bei manueller Eingabe.", serverzeile),
                ("P&ort:", self.port, "IMAP-Port. Standardwert 993.", None),
                ("&Farbe:", self.farbknopf, "Zur nächsten Kontofarbe wechseln.", farbzeile))):
            formular.addWidget(self.label(text, feld, beschreibung), zeile, 0)
            if zeilenlayout is None:
                formular.addWidget(feld, zeile, 1)
            else:
                formular.addLayout(zeilenlayout, zeile, 1)

        self.auto.toggled.connect(self.server.setDisabled)
        self.auto.toggled.connect(self.port.setDisabled)
        self.auto.setChecked(not konto.get("server"))
        self.aktiv = self.beschreiben(
            QCheckBox("Konto aktiv (wird automatisch überwacht)"), "Konto aktiv",
            "Dieses Konto bei der automatischen Prüfung berücksichtigen.")
        self.aktiv.setChecked(konto.get("aktiv", True))
        self.layout.addWidget(self.aktiv, alignment=A.AlignHCenter)

        self.testen = self.knopf("Verbindung testen", "Verbindung testen",
                                "IMAP-Anmeldung mit den eingegebenen Daten prüfen.",
                                self.verbindung_testen, sk.GOLD)
        self.sichern = self.knopf("💾  Speichern", "Speichern", "Änderungen am Konto speichern.",
                                  self.accept, sk.GRUEN)
        self.abbrechen = self.knopf("✖  Abbrechen", "Abbrechen",
                                    "Konto-Editor ohne Speichern schließen.",
                                    self.reject, sk.BG3, sk.WEISS)
        knoepfe = QHBoxLayout()
        knoepfe.addStretch()
        for knopf in (self.testen, self.sichern, self.abbrechen):
            knoepfe.addWidget(knopf)
        knoepfe.addStretch()
        self.layout.addLayout(knoepfe)
        self.fertig_bauen([self.name, self.email, self.passwort, self.auto, self.server,
                           self.port, self.farbknopf, self.aktiv, self.testen, self.sichern,
                           self.abbrechen], self.sichern)

    def farbe_wechseln(self):
        farben = sk.KONTO_FARBEN
        idx = farben.index(self.farbe) if self.farbe in farben else 0
        self.farbe = farben[(idx + 1) % len(farben)]
        self.farbknopf.farben(self.farbe)
        self.meldung(f"Kontofarbe {farben.index(self.farbe) + 1} von {len(farben)} ausgewählt.")

    def konto_lesen(self):
        try:
            return konto_aus_feldern(
                self.name.text(), self.email.text(), self.passwort.text(), self.auto.isChecked(),
                self.server.text(), self.port.text(), self.farbe, self.aktiv.isChecked(),
                sk.imap_server_erkennen)
        except ValueError as fehler:
            self.meldung(str(fehler))
            return None

    def accept(self):
        konto = self.konto_lesen()
        if konto is None:
            return
        if not self.speichern(konto):
            self.meldung("Konto konnte nicht gespeichert werden.")
            return
        self.meldung("Konto gespeichert.")
        super().accept()

    def verbindung_testen(self):
        konto = self.konto_lesen()
        if konto is None:
            return
        self.testen.setEnabled(False)
        self.meldung("Verbindung wird getestet.")
        self.auftraege.starten(None, 0, partial(konto_verbindung_testen, konto),
                               self.verbindung_ergebnis)

    @Slot(object, int, object, object)
    def verbindung_ergebnis(self, _konto, _nummer, erfolgreich, _fehler):
        if self.isVisible():
            self.testen.setEnabled(True)
            self.meldung("Verbindung erfolgreich." if erfolgreich else
                         "Verbindung fehlgeschlagen. Bitte Zugangsdaten und Server prüfen.")


class EinstellungenDialog(HausDialog):
    """Haus-Menü: Änderungen gelten sofort; Accepted heißt: etwas wurde geändert."""

    def __init__(self, parent, cfg, auftraege, beenden, ansage=melden):
        super().__init__(parent, "Spamkiller — Einstellungen")
        self.ansage = ansage
        self.cfg = cfg
        self.konten = list(cfg.get("konten", []))
        self.auftraege = auftraege
        self.geaendert = False
        hilfe = QShortcut(QKeySequence("F1"), self)
        hilfe.setAutoRepeat(False)
        hilfe.activated.connect(self.hilfe)

        pruefung = Gruppe("Automatische Prüfung")
        self.intervall = QSpinBox()
        self.intervall.setRange(1, 1440)
        self.intervall.setValue(cfg.get("intervall", 30))
        self.intervall.setKeyboardTracking(False)
        self.intervall.setAccessibleName("Prüf-Intervall in Minuten")
        self.intervall.setAccessibleDescription("Minuten zwischen zwei automatischen Prüfungen.")
        editor = self.intervall.lineEdit()
        editor.setAccessibleName(self.intervall.accessibleName())
        textmenue_tasten(editor, self.intervall)
        pruefung.zeile("Prüf-&Intervall in Minuten", self.intervall)
        self.intervall.valueChanged.connect(self.intervall_sichern)
        allgemein = [pruefung]
        self.autostart = None
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            start = Gruppe("Start")
            self.autostart = start.feld(Schalter(
                "Bei der Windows-Anmeldung starten",
                "Startet Spam-Killer bei der Windows-Anmeldung."))
            try:
                self.autostart.setChecked(laufzeit.autostart_aktiv())
            except Exception:
                logging.exception("Windows-Autostart nicht lesbar")
                self.autostart.setEnabled(False)
            self.autostart.toggled.connect(self.autostart_setzen)
            allgemein.append(start)

        konten = Gruppe("E-Mail-Konten", "Diese Postfächer werden auf Spam geprüft.")
        self.liste = QListWidget()
        self.liste.setAccessibleName("Konten")
        self.liste.setAccessibleDescription("Gespeicherte E-Mail-Konten. Eingabe bearbeitet.")
        self.liste.setWordWrap(True)
        konten.feld(self.liste)
        self.liste.itemDoubleClicked.connect(self.bearbeiten)
        for taste in ("Return", "Enter"):
            shortcut = QShortcut(QKeySequence(taste), self.liste)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(self.bearbeiten)
        self.hinzufuegen = HausKnopf("Konto hinzufügen", self.neues_konto,
                                     "Ein neues E-Mail-Konto einrichten.")
        self.aendern = HausKnopf("Bearbeiten", self.bearbeiten,
                                 "Das ausgewählte Konto bearbeiten.")
        self.entfernen = HausKnopf("Entfernen", self.konto_entfernen,
                                   "Das ausgewählte Konto nach Rückfrage entfernen.")
        konten.feld(Umbruchzeile([(self.hinzufuegen, 1), (self.aendern, 1),
                                  (self.entfernen, 1)], zeichen=50))

        daten = Gruppe("Datenordner", "Hier liegen Konten, Listen und Protokoll.")
        self.pfad = QLineEdit(str(sk.BASE_DIR))
        self.pfad.setReadOnly(True)
        self.pfad.setCursorPosition(0)
        self.pfad.setAccessibleName("Datenordner")
        self.pfad.setAccessibleDescription("Speicherort der Daten, nur zum Lesen.")
        textmenue_tasten(self.pfad)
        daten.feld(self.pfad)
        programm = Gruppe("Programm", "Beendet auch die Prüfung im Hintergrund.")
        self.beenden = programm.feld(HausKnopf("Programm ganz beenden", beenden,
                                               "Nach Rückfrage das Programm beenden."))

        self.liste_laden()
        self.aufbauen((("Allgemein", "allgemein", allgemein),
                       ("Konten", "konten", [konten]),
                       ("Erweitert", "erweitert", [daten, programm])))
        kuerzel = QShortcut(QKeySequence("Alt+K"), self)
        kuerzel.activated.connect(self.zu_den_konten)

    def zu_den_konten(self):
        self.reiter.setCurrentIndex(1)
        self.liste.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def hilfe(self):
        meldungsdialog(self, "Tastaturhilfe",
                       "Strg+Tab oder die Pfeiltasten auf den Reitern wechseln den Bereich. "
                       "Tab und Umschalt+Tab wechseln den Fokus. Eingabe und Leertaste lösen "
                       "Knöpfe aus, die Leertaste schaltet Schalter. In der Kontenliste "
                       "bearbeitet Eingabe das gewählte Konto. Esc schließt. "
                       "Änderungen gelten sofort.")

    def meldung(self, text):
        text = ohne_symbole(text)
        self.status.setText(text)
        self.ansage(text)

    def speichern(self, konten, intervall):
        if not einstellungen_speichern(self.cfg, konten, intervall, sk.config_speichern):
            self.meldung("Einstellungen konnten nicht gespeichert werden.")
            return False
        self.geaendert = True
        return True

    def intervall_sichern(self, wert):
        if wert != self.cfg.get("intervall", 30) and self.speichern(self.konten, wert):
            self.meldung("Einstellungen gespeichert.")

    def autostart_setzen(self, an):
        try:
            laufzeit.autostart_setzen(an)
        except Exception:
            logging.exception("Windows-Autostart konnte nicht geändert werden")
            self.autostart.blockSignals(True)
            self.autostart.setChecked(not an)
            self.autostart.blockSignals(False)
            self.meldung("Der Windows-Autostart konnte nicht geändert werden.")
            return
        self.meldung(f"Autostart: {'an' if an else 'aus'}.")

    def liste_laden(self, auswahl=-1):
        self.liste.clear()
        for konto in self.konten:
            pause = "" if konto.get("aktiv", True) else ", pausiert"
            eintrag = QListWidgetItem(
                farbpunkt(konto.get("farbe", sk.BLAU)),
                f"{konto.get('name', '')}  —  {konto['email']}  [{konto.get('server', '?')}]{pause}")
            eintrag.setData(ROLLE.AccessibleTextRole, ohne_symbole(
                f"{konto.get('name', '')}, {konto['email']}{pause}"))
            self.liste.addItem(eintrag)
        self.liste.setCurrentRow(auswahl)

    def neues_konto(self):
        self.editor(len(self.konten))

    def auswahl(self):
        idx = self.liste.currentRow()
        if idx < 0:
            self.meldung("Bitte ein Konto auswählen.")
        return idx

    def bearbeiten(self):
        idx = self.auswahl()
        if idx >= 0:
            self.editor(idx)

    def editor(self, idx):
        konto = self.konten[idx] if idx < len(self.konten) else None

        def speichern(neu):
            konten = list(self.konten)
            konten[idx:idx + 1] = [neu]
            if not self.speichern(konten, self.cfg.get("intervall", 30)):
                return False
            self.konten = konten
            self.liste_laden(idx)
            return True

        dialog = KontoDialog(self, konto, idx % len(sk.KONTO_FARBEN), speichern,
                             self.auftraege, self.ansage)
        if dialog_ausfuehren(dialog) == QDialog.DialogCode.Accepted:
            self.status.setText(dialog.status.text())
        dialog.deleteLater()

    def konto_entfernen(self):
        idx = self.auswahl()
        if idx < 0:
            return
        if not bestaetigen(self, "Entfernen?", f"Konto '{self.konten[idx]['email']}' entfernen?"):
            return
        konten = self.konten[:idx] + self.konten[idx + 1:]
        if self.speichern(konten, self.cfg.get("intervall", 30)):
            self.konten = konten
            self.liste_laden(min(idx, len(konten) - 1))
            self.meldung("Konto entfernt.")

    def done(self, _ergebnis):
        # Eine getippte, noch nicht bestätigte Zahl gilt ebenfalls.
        self.intervall.interpretText()
        super().done(QDialog.DialogCode.Accepted if self.geaendert
                     else QDialog.DialogCode.Rejected)


def farbpunkt(farbe):
    bild = QPixmap(32, 32)
    bild.fill(QColor(0, 0, 0, 0))
    with QPainter(bild) as zeiger:
        zeiger.setRenderHint(QPainter.RenderHint.Antialiasing)
        zeiger.setPen(QPen(QColor("#5b6580"), 2))
        zeiger.setBrush(QColor(farbe))
        zeiger.drawEllipse(3, 3, 26, 26)
    return QIcon(bild)


def bestaetigen(parent, titel, text):
    return meldungsdialog(parent, titel, text, frage=True)


def tray_symbol():
    """Grosses dunkles S auf goldener Scheibe, wie das A der Assistenz."""
    bild = QPixmap(256, 256)
    bild.fill(QColor(0, 0, 0, 0))
    with QPainter(bild) as zeiger:
        zeiger.setRenderHint(QPainter.RenderHint.Antialiasing)
        zeiger.setPen(Qt.PenStyle.NoPen)
        zeiger.setBrush(QColor(sk.SYMBOL_GOLD))
        zeiger.drawEllipse(4, 4, 248, 248)
        zeiger.setPen(QColor(sk.SYMBOL_DUNKEL))
        zeiger.setFont(schrift(210, True, pixel=True))
        zeiger.drawText(bild.rect(), A.AlignCenter, "S")
    return QIcon(bild)


class Controller(sk.App):
    """Verwendet dieselben Start-, Stopp-, Prüf- und Zählerabläufe wie Tk."""

    def __init__(self, sperre, ansage=melden):
        self.sperre = sperre
        self.cfg = sk.config_laden()
        self.regeln = sk.regeln_laden()
        entfernt = sk.regeln_bereinigen(self.regeln)
        if entfernt:
            sk.log_schreiben(f"🧹 Zu allgemeine Keywords entfernt: {', '.join(entfernt)}", "gold")
        self.whitelist = sk.whitelist_laden()
        sk._zaehler = hilfen.Zaehler(sk.ZAEHLER_DATEI, sk.LOG_DATEI)
        self.stop_ev = threading.Event()
        self._heruntergefahren = False
        self.laeuft = False
        self.imap_verbindungen = {}
        self.stats = {"status": "gestoppt", "letzter": "–", "geloescht": 0}
        self.pause = hilfen.Pause()
        self.auftraege = Auftraege()
        self.automatik_arbeitet = False
        self.postfach = None
        self.dialoge = {}
        # Die Einstellung des früheren eingebauten Vorlesers entfällt.
        if self.cfg.pop("vorlesen", None) is not None and not sk.config_speichern(self.cfg):
            logging.getLogger("spamkiller.qt").error("Alte Vorlese-Einstellung nicht entfernt")
        self.haupt = Hauptfenster(self, ansage)
        self.tray = None
        self.tray_aktualisieren()
        self.hinweis_timer = QTimer(self.haupt)
        self.hinweis_timer.setSingleShot(True)
        self.hinweis_timer.timeout.connect(self.haupt.hinweis.hide)
        self.timer = QTimer(self.haupt)
        self.timer.timeout.connect(self.aktualisieren)
        self.timer.start(500)
        self.letzte_stoerung = ""
        for warnung in sk.CONFIG_WARNUNGEN:
            sk.log_schreiben(f"⚠ {warnung}", "rot")
            self.haupt.meldung(warnung, sk.ROT)
        if self.cfg.get("konten"):
            QTimer.singleShot(1500, self.auto_start)

    def auto_start(self):
        if not self.stop_ev.is_set():
            self.starten_bei_bedarf()

    def starten_bei_bedarf(self):
        if not self.automatik_arbeitet and not self.laeuft and aktive_konten(self.cfg):
            self._starten()

    def aktion(self, name):
        if name == "postfach":
            self.postfach_oeffnen()
        elif name == "pruefen":
            self._einmal_pruefen()
        elif name == "startstopp":
            if self.automatik_arbeitet and (self.stop_ev.is_set() or not self.laeuft):
                self._hinweis_setzen("Bitte einen Moment warten, die Prüfung wird noch angehalten.")
                return
            self._start_stopp()
            if self.laeuft and self.stop_ev.is_set():
                self.haupt.meldung("Die automatische Prüfung wird angehalten.")
            elif self.laeuft:
                self.haupt.meldung("Die automatische Prüfung wird gestartet.")
        elif name == "einstellungen":
            self._einstellungen()
        elif name == "beenden":
            self.fenster_verstecken()
        elif name in ("whitelist", "keywords", "protokoll", "liste"):
            self.werkzeug_oeffnen(name)

    def fenster_zeigen(self):
        self.haupt.showNormal()
        ziel = QApplication.activeModalWidget() or self.haupt
        ziel.raise_()
        ziel.activateWindow()
        if ziel is self.haupt:
            self.haupt.kacheln["postfach"].setFocus()
        self.haupt.ansage("Spamkiller geöffnet")

    def fenster_verstecken(self):
        for fenster in reversed(self.haupt.findChildren(QWidget)):
            if fenster.isWindow() and fenster.isVisible():
                fenster.hide()
        self.haupt.hide()
        self._hinweis_setzen("Der Spam-Killer läuft im Hintergrund weiter.")

    def fenster_umschalten(self):
        if self.haupt.isVisible() and not self.haupt.isMinimized():
            self.fenster_verstecken()
        else:
            self.fenster_zeigen()

    def tray_aktualisieren(self):
        """Legt das Symbol an, sobald ein Infobereich da ist; es bleibt dauerhaft sichtbar."""
        if self.tray is not None or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(tray_symbol(), self.haupt)
        self.tray.setToolTip("Spamkiller")
        self.tray.activated.connect(self.tray_aktiviert)
        menue = QMenu(self.haupt)
        menue.setAccessibleName("Spamkiller")
        menue.addAction("Ö&ffnen", self.fenster_zeigen)
        menue.addAction("&Beenden", self._beenden_fragen)
        self.tray.setContextMenu(menue)
        self.tray.show()

    def tray_aktiviert(self, grund):
        if grund in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.fenster_zeigen()

    def werkzeug_oeffnen(self, name):
        if name not in self.dialoge:
            gemeinsam = (self.auftraege, self.haupt.ansage)
            if name == "whitelist":
                dialog = EintraegeDialog(self.haupt, self.whitelist, "eintraege", *gemeinsam)
            elif name == "keywords":
                dialog = EintraegeDialog(self.haupt, self.regeln, "keywords", *gemeinsam)
            elif name == "protokoll":
                dialog = ProtokollDialog(self.haupt, self._einmal_pruefen, *gemeinsam)
            else:
                dialog = SpamlistenDialog(self.haupt, self.regeln, *gemeinsam)
            dialog.finished.connect(partial(self.werkzeug_geschlossen, name))
            self.dialoge[name] = dialog
        dialog = self.dialoge[name]
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    def werkzeug_geschlossen(self, name, _ergebnis):
        if self.haupt.isVisible():
            self.haupt.activateWindow()
            self.haupt.kacheln[name].setFocus(Qt.FocusReason.OtherFocusReason)

    def _einstellungen(self):
        dialog = EinstellungenDialog(self.haupt, self.cfg, self.auftraege,
                                       self._beenden_fragen, self.haupt.ansage)
        if dialog_ausfuehren(dialog) == QDialog.DialogCode.Accepted:
            self.haupt.meldung(dialog.status.text(), sprechen=False)
            self.starten_bei_bedarf()
        dialog.deleteLater()

    def _beenden_fragen(self):
        if bestaetigen(QApplication.activeModalWidget() or self.haupt, "Spam-Killer beenden?",
                       "Soll der Spam-Killer beendet werden? Dann werden keine Mails mehr geprüft, "
                       "bis der Spam-Killer wieder gestartet wird."):
            if hilfen.im_dienst():
                hilfen.dienst_anhalten(warten=False)
            QApplication.quit()

    def _hinweis_setzen(self, text):
        self.hinweis_timer.stop()
        self.haupt.hinweis.setText(text)
        self.haupt.hinweis.setVisible(bool(text))
        if text:
            self.haupt.meldung(text, sk.GOLD)
            self.hinweis_timer.start(8000)

    def aktualisieren(self):
        self.sperre.herzschlag()
        # Beim Anmelden kann der Infobereich spaeter kommen als der Spam-Killer.
        self.tray_aktualisieren()
        if sk._ende_signal.is_set():
            QApplication.quit()
            return
        if hilfen.zeige_abholen(sk.ZEIGE_DATEI):
            self.fenster_zeigen()
        if hilfen.zeige_abholen(sk.ZEIGE_DATEI + ".umschalten"):
            self.fenster_umschalten()
        zustand, text = self._zustand()
        self.haupt.stand(zustand, text, self._info_text(),
                         self.laeuft and not self.stop_ev.is_set())
        stoerung = text if zustand == "stoerung" else ""
        if stoerung and stoerung != self.letzte_stoerung:
            self.haupt.meldung(stoerung, sk.ROT)
        self.letzte_stoerung = stoerung

    def _arbeit_starten(self, aufgabe, art):
        if art == "automatik":
            self.automatik_arbeitet = True
        self.auftraege.starten(art, 0, aufgabe, self.haupt.hintergrund_ergebnis)

    def hintergrund_ergebnis(self, art, nummer, daten, fehler):
        if art == "automatik":
            self.automatik_arbeitet = False
            if fehler is not None:
                self.laeuft = False
                self.stats["status"] = "gestoppt"
            elif self.stats["status"] == "gestoppt" and self.haupt.status.text():
                self.haupt.meldung("Auto-Filter gestoppt")
        if fehler is not None:
            self.haupt.meldung(f"Fehler: {fehler}", sk.ROT)

    def postfach_oeffnen(self):
        if self.postfach is not None:
            self.postfach.showNormal()
            self.postfach.raise_()
            self.postfach.activateWindow()
            return
        verbindungen = dict(self.imap_verbindungen)
        if not verbindungen:
            self.haupt.meldung(
                "Bitte erst im Hauptfenster „Starten“ wählen, damit die Konten verbunden werden.")
            return
        try:
            self.postfach = Postfach(self.haupt, verbindungen, self.regeln, self.whitelist,
                                     self.auftraege, self.haupt.ansage)
        except Exception as fehler:
            self.haupt.meldung(f"Postfach konnte nicht geöffnet werden: {fehler}", sk.ROT)
            return
        self.postfach.destroyed.connect(self.postfach_geschlossen)
        self.postfach.show()

    def postfach_geschlossen(self, *_):
        self.postfach = None
        if self.haupt.isVisible():
            self.haupt.activateWindow()
            self.haupt.kacheln["postfach"].setFocus()

    def herunterfahren(self):
        if self._heruntergefahren:
            return
        self._heruntergefahren = True
        self.stop_ev.set()
        for timer in (self.timer, self.hinweis_timer):
            if isValid(timer):
                timer.stop()
        if self.tray is not None and isValid(self.tray):
            self.tray.hide()
        self.auftraege.warten()
        for _, conn in list(self.imap_verbindungen.values()):
            conn.trennen()


def servername():
    pfad = os.path.normcase(os.path.realpath(sk.SPERR_DATEI))
    return "spamkiller-" + sha256(os.fsencode(pfad)).hexdigest()[:32]


def laufendes_fenster_zeigen(name, pid):
    socket = QLocalSocket()
    # Die Sperre kann schon geschrieben sein, während der Server noch startet.
    for versuch in range(3):
        socket.connectToServer(name)
        if socket.waitForConnected(100):
            if sys.platform == "win32" and pid:
                # Der Desktop-Start kann der laufenden Instanz den Vordergrund erlauben.
                import ctypes

                ctypes.windll.user32.AllowSetForegroundWindow(pid)
            if socket.write(b"zeigen\n") != 7:
                return False
            socket.flush()
            if socket.bytesToWrite():
                socket.waitForBytesWritten(100)
            gesendet = socket.bytesToWrite() == 0
            socket.disconnectFromServer()
            return gesendet
        socket.abort()
        if versuch < 2:
            time.sleep(0.05)
    return False


def zeigeserver_starten(name, zeigen):
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def annehmen():
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()

            def empfangen(socket=socket):
                if socket.canReadLine():
                    if bytes(socket.readLine(8)) == b"zeigen\n":
                        zeigen()
                    socket.disconnectFromServer()
                elif socket.bytesAvailable() >= 7:
                    socket.abort()

            socket.readyRead.connect(empfangen)
            socket.disconnected.connect(socket.deleteLater)
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda socket=socket: socket.abort())
            timer.start(1000)
            empfangen()

    server.newConnection.connect(annehmen)
    QLocalServer.removeServer(name)
    if not server.listen(name):
        logging.warning("Lokaler Spamkiller-Server nicht verfügbar. Das Desktop-Symbol nutzt die Signaldatei.")
    return server


class WindowsTastenkuerzel(QAbstractNativeEventFilter):
    KENNUNG = 1

    def __init__(self, app, umschalten):
        import ctypes
        from ctypes import wintypes

        super().__init__()
        self.app = app
        self.umschalten = umschalten
        self.msg = wintypes.MSG
        self.user32 = ctypes.WinDLL("user32")
        # MOD_ALT | MOD_CONTROL | MOD_NOREPEAT
        self.registriert = bool(self.user32.RegisterHotKey(None, self.KENNUNG, 0x4003, ord("S")))
        if self.registriert:
            app.installNativeEventFilter(self)

    def nativeEventFilter(self, ereignis, nachricht):
        if bytes(ereignis) in (b"windows_dispatcher_MSG", b"windows_generic_MSG"):
            msg = self.msg.from_address(int(nachricht))
            if msg.message == 0x0312 and msg.wParam == self.KENNUNG:  # WM_HOTKEY
                QTimer.singleShot(0, self.umschalten)
                return True, 0
        return False, 0

    def schliessen(self):
        if self.registriert:
            self.app.removeNativeEventFilter(self)
            self.user32.UnregisterHotKey(None, self.KENNUNG)


def starten(argv):
    """Startet Qt verdeckt mit derselben Einzelinstanzsperre wie Tk."""
    import signal

    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    # Unter diesem Namen meldet sich das Symbol im Infobereich.
    app.setApplicationName("Spamkiller")
    sperre = hilfen.Sperre(sk.SPERR_DATEI, haenger_nach=None)
    ok, pid = sperre.erwerben()
    name = servername()
    if not ok:
        if "--versteckt" in argv or laufendes_fenster_zeigen(name, pid):
            return 0
        return 0 if hilfen.zeige_anfordern(sk.ZEIGE_DATEI) else 1
    try:
        hilfen.zeige_abholen(sk.ZEIGE_DATEI)
        hilfen.zeige_abholen(sk.ZEIGE_DATEI + ".umschalten")
        server = zeigeserver_starten(name, lambda: controller.fenster_zeigen())
        vorher = signal.signal(signal.SIGTERM, sk._beenden_signal)
        try:
            if sys.platform == "win32":
                sk.windows_standarddateien()
            spamkiller_ansage._ansage.erlaubt = fenster_sichtbar
            controller = Controller(sperre)
            hotkey = None
            try:
                hinweis = ""
                if sys.platform == "win32":
                    try:
                        hotkey = WindowsTastenkuerzel(app, controller.fenster_umschalten)
                    except (OSError, AttributeError):
                        pass
                    if hotkey is None or not hotkey.registriert:
                        hinweis = "Windows konnte Strg+Alt+S nicht registrieren. Bitte das Desktop-Symbol verwenden."
                elif sys.platform.startswith("linux") and (
                        os.environ.get("XDG_SESSION_TYPE") == "wayland" or
                        os.environ.get("WAYLAND_DISPLAY") or not os.environ.get("DISPLAY")):
                    hinweis = ("Strg+Alt+S benötigt ein Tastenkürzel der Desktop-Umgebung. "
                               "Falls es nicht verfügbar ist, bitte das Desktop-Symbol verwenden.")
                if hinweis:
                    logging.warning(hinweis)
                    controller.haupt.meldung(hinweis, sk.GOLD, sprechen=False)
                if sys.platform == "win32" and "--versteckt" not in argv:
                    controller.fenster_zeigen()
                return app.exec()
            finally:
                try:
                    if hotkey is not None:
                        hotkey.schliessen()
                finally:
                    try:
                        controller.herunterfahren()
                    finally:
                        spamkiller_ansage._ansage.erlaubt = None
        finally:
            signal.signal(signal.SIGTERM, vorher)
            server.close()
    finally:
        sperre.freigeben()
