# Tastaturbedienung in Spam-Killer

Wir halten uns an die Vorgaben der DIN EN 301 549, soweit es uns möglich ist. Nicht geprüft und nicht zertifiziert.

Stand 25. Dezember 2026. Unter Windows mit NVDA getestet. Orca ist ungetestet. Die Kriterien WCAG 2.1.1 (Tastatur), 2.1.2 (keine Tastaturfalle), 2.4.3 (Fokusreihenfolge) und 2.4.7 (sichtbarer Fokus) dienen als Orientierung für die Desktop-Oberfläche.

## Qt

| Prüffeld | Umsetzung und Offscreen-Prüfung |
|---|---|
| Tastatur und Fokusreihenfolge | Tab und Umschalt+Tab führen durch Kacheln, Formulare, Listen, Mailtabelle und Statusfelder. Pfeiltasten bewegen den Fokus im Kachelraster und die Auswahl in Listen. Die Kontoliste öffnet den Editor mit Enter. Der Autostart-Schalter gehört im Windows-Paket zur Tab-Reihenfolge. |
| Aktionen und Verlassen | Enter und Leertaste aktivieren Schaltflächen. Leertaste markiert Mails. Esc schließt App-Dialoge oder bricht die Rückfrage ab. Während eines Verschiebevorgangs meldet das Postfach, dass es erst nach Abschluss geschlossen werden kann. Formular- und Meldungsdialoge setzen den Fokus auf das auslösende Element zurück. Beim Schließen von Werkzeugdialogen und Postfach erhält die zugehörige Hauptkachel den Fokus. |
| Sichtbarer Fokus | Kacheln, Formularfelder, Schaltflächen und Statusfelder haben Fokusrahmen. Die Mailtabelle zeigt auch ohne aktuelle Zeile einen Rahmen. Für die leere Tabelle vergleicht ein Regressionstest die Darstellung mit und ohne Fokus. |
| Namen und Hilfe | Bedien- und fokussierbare Statuselemente erhalten explizite Qt-Namen. Mailzeilen liefern ihren Namen und Zustand über das Tabellenmodell. Die F1-Hilfe erklärt die Kürzel. Alt+Buchstabe bedient die Hauptkacheln und die beschrifteten Formularfelder. |
| Kontextmenüs | Umschalt+F10 und die Menütaste öffnen die Qt-Textmenüs. Esc schließt diese Menüs. Die Kürzel verwenden weder Einfügen noch Num-Block oder Feststelltaste. |
| Fenster und Tray | Alt+S startet oder stoppt die automatische Prüfung. Alt+B und Esc blenden das Hauptfenster aus. Über die Einstellungen lässt sich das Programm nach einer Rückfrage ganz beenden. Das optionale Tray-Menü bietet Fenster öffnen, Stoppen und Programm ganz beenden. Der Aufruf des Tray-Menüs erfolgt über die Tastaturnavigation der jeweiligen Desktop-Umgebung. |

Die automatisierten Qt-Tests verwenden `unittest` und `QTest` mit synthetischen Konten, Mails und temporären Dateien. Auf einem System mit PySide6 lässt sich die Qt-Suite mit `QT_QPA_PLATFORM=offscreen python3 -m unittest test_spamkiller_qt` ausführen. Für lokale Einzelinstanz-Tests müssen lokale Sockets verfügbar sein.

## Tk-Quellcodeprüfung

- Das Hauptfenster hat eine Tab-Reihenfolge und Fokusrahmen für die Kacheln. Enter und Pfeiltasten sind dort eingerichtet. Einheitliche Alt-Kürzel und F1-Hilfe fehlen.
- Die Postfachzeilen haben unbeschriftete Checkboxen und keine Pfeilnavigation zwischen Mails. Der Canvas hat keine Bindung, die beim Tabben eine außerhalb des sichtbaren Bereichs liegende Zeile einblendet.
- Für Dialoge fehlt eine allgemeine Rückgabe des Fokus an die auslösende Schaltfläche. Beim Wechsel des Postfachkontos werden die Kontoschaltflächen neu erzeugt, ohne den Fokus auf ihre Nachfolger zu setzen.
- Das Tray-Menü bietet eine Pause. Dauerhaftes Stoppen erfolgt im Hauptfenster und vollständiges Beenden über die Einstellungen. Eine Tastaturprüfung des nativen Tray-Menüs steht aus.
