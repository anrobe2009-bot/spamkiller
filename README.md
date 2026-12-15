# Spamkiller

## Was ist Spamkiller

Spamkiller prüft mehrere E-Mail-Postfächer per IMAP auf Spam. In der Oberfläche kannst du übersehene Nachrichten markieren und die Spamregeln bearbeiten.

## Neu in 0.1.1

Wir haben die Tastaturbedienung der Qt-Fassung nach DIN EN 301 549 und WCAG 2.2 (Stufe AA) überarbeitet. Alt-Kürzel führen zu Kacheln und Formularfeldern. F1 öffnet die Hilfe. Umschalt+F10 oder die Menütaste öffnet das Kontextmenü in Textfeldern.

Nach dem Schließen eines Dialogs kehrt der Fokus zum auslösenden Element zurück. Auch eine leere Mailtabelle zeigt einen Fokusrahmen. Das Tray-Menü wurde überarbeitet. Enter öffnet den Kontoeditor nur, wenn die Kontenliste den Fokus hat.

Wir haben die Änderungen selbst mit KI-Unterstützung und automatisierten Tests geprüft. Tests mit NVDA oder Orca stehen noch aus. Rückmeldungen sind willkommen! Einzelheiten stehen im [Prüfbericht zur Tastaturbedienung](BARRIEREFREIHEIT.md).

## Installation Linux

Entpacke das Linux-Archiv, installiere die Abhängigkeiten und öffne `./spamkiller`. Die Schritte stehen in der [Linux-Installationsanleitung](linux/INSTALL.md).

Aus dem Quellordner kannst du die Qt-Oberfläche mit `python3 spamkiller.py --qt` öffnen.

## Installation Windows

Windows-Fassung ungetestet

Starte das MSI und folge dem Installationsdialog. Öffne Spamkiller anschließend über das Desktop-Symbol. Die ZIP-Datei enthält die EXE für den direkten Start mit `spamkiller.exe --qt`. Hinweise zum Bau stehen in der [Windows-Bauanleitung](windows/BAU.md).

## Bedienung per Tastatur

Mit Tab und Umschalt+Tab wechselst du den Fokus. Mit Eingabe oder Leertaste öffnest du die fokussierte Kachel. F1 öffnet die Hilfe. Mit Strg+Plus und Strg+Minus änderst du die Schriftgröße.

Für NVDA und reine Tastaturbedienung gebaut, Test mit NVDA steht noch aus, Rückmeldungen willkommen.

## Datenschutz: alle Daten bleiben lokal

Kontoeinstellungen, lokal verschlüsselte Passwörter, Spamregeln und Protokolle speichert Spamkiller auf deinem Rechner. Für die E-Mail-Prüfung verbindet sich Spamkiller mit dem IMAP-Server, den du in den Kontoeinstellungen einträgst. Über „Spam-Liste laden“ kannst du zusätzlich eine öffentliche Liste abrufen.

## Lizenz

Spamkiller steht unter der GNU General Public License, Version 3. Siehe [LICENSE](LICENSE) und [Drittlizenzen](DRITTLIZENZEN.md).
