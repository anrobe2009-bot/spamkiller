# Spamkiller

## Was ist Spamkiller

Spamkiller prüft mehrere E-Mail-Postfächer per IMAP auf Spam. In der Oberfläche kannst du übersehene Nachrichten markieren und die Spamregeln bearbeiten.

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
