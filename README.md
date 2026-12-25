# Spamkiller

## Was ist Spamkiller

Spamkiller prüft mehrere E-Mail-Postfächer per IMAP auf Spam. In der Oberfläche kannst du übersehene Nachrichten markieren und die Spamregeln bearbeiten.

## Neu in 0.2.2

- Verschieben, Archivieren und Löschen arbeiten mit den festen IMAP-Kennungen (UIDs), nicht mehr mit laufenden Mail-Nummern.
- Eine Mail lässt sich als reiner Text lesen und drucken; sie bleibt dabei ungelesen.
- Angehakte Mails lassen sich archivieren.
- Die eigene Sprachausgabe ist entfallen, das Vorlesen übernimmt dein Screenreader.
- Windows: Einträge im Startmenü, darunter „Spamkiller deinstallieren“ mit der Frage, ob auch Konten und Daten gelöscht werden sollen.
- Nur im Linux-Paket und im Quelltext, noch nicht in der Windows-MSI: neu gestaltetes Einstellungsfenster mit den Reitern Allgemein, Konten und Erweitert.

Unter Windows mit NVDA getestet.

## Barrierefreiheit

Wir halten uns an die Vorgaben der DIN EN 301 549, soweit es uns möglich ist. Nicht geprüft und nicht zertifiziert. Einzelheiten stehen in [BARRIEREFREIHEIT.md](BARRIEREFREIHEIT.md).

## Installation Linux

Entpacke das Linux-Archiv, installiere die Abhängigkeiten und öffne `./spamkiller`. Die Schritte stehen in der [Linux-Installationsanleitung](linux/INSTALL.md).

Aus dem Quellordner kannst du die Qt-Oberfläche mit `python3 spamkiller.py --qt` öffnen.

## Installation Windows

Starte das MSI und folge dem Installationsdialog. Öffne Spamkiller anschließend über das Desktop-Symbol oder das Startmenü. Hinweise zum Bau stehen in der [Windows-Bauanleitung](windows/BAU.md).

## Bedienung per Tastatur

Mit Tab und Umschalt+Tab wechselst du den Fokus. Mit Eingabe oder Leertaste öffnest du die fokussierte Kachel. F1 öffnet die Hilfe. Mit Strg+Plus und Strg+Minus änderst du die Schriftgröße.

Für NVDA und reine Tastaturbedienung gebaut, unter Windows mit NVDA getestet. Rückmeldungen willkommen.

## Datenschutz: alle Daten bleiben lokal

Kontoeinstellungen, lokal verschlüsselte Passwörter, Spamregeln und Protokolle speichert Spamkiller auf deinem Rechner. Für die E-Mail-Prüfung verbindet sich Spamkiller mit dem IMAP-Server, den du in den Kontoeinstellungen einträgst. Über „Spam-Liste laden“ kannst du zusätzlich eine öffentliche Liste abrufen.

## Lizenz

Spamkiller steht unter der GNU General Public License, Version 3. Siehe [LICENSE](LICENSE) und [Drittlizenzen](DRITTLIZENZEN.md).
