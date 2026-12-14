# Installation unter Linux

Du benötigst Python 3, PySide6 und cryptography. Installiere PySide6 und
cryptography über deine Distribution (`python3-pyside6`, sofern verfügbar,
und `python3-cryptography`) oder mit `python3 -m pip install PySide6 cryptography`
in einer virtuellen Python-Umgebung. Aktiviere die virtuelle Umgebung vor dem
Start im Terminal. Für den Menüstart müssen die Abhängigkeiten über `python3`
in der Desktop-Sitzung erreichbar sein.

## Start aus dem entpackten Archiv

Entpacke das Archiv in einen beschreibbaren Ordner. Öffne diesen Ordner im
Terminal und starte `./spamkiller`. Die persönlichen Daten werden in diesem
Ordner abgelegt. Trage unter „Einstellungen“ dein Konto und den IMAP-Server ein.

## Start aus dem Anwendungsmenü

Führe diese Befehle im entpackten Paketordner aus. Lass den Paketordner am
gewählten Ort und stelle sicher, dass `$HOME/.local/bin` im Suchpfad deiner
Desktop-Sitzung steht.

```sh
daten=${XDG_DATA_HOME:-"$HOME/.local/share"}
mkdir -p "$HOME/.local/bin" "$daten/applications" "$daten/icons/hicolor/scalable/apps"
ln -s "$PWD/spamkiller" "$HOME/.local/bin/spamkiller"
install -m 644 spamkiller.desktop "$daten/applications/"
install -m 644 spamkiller.svg "$daten/icons/hicolor/scalable/apps/"
```

## Paket aus dem Quellcode bauen

Führe im Quellordner `./linux/paket_bauen.sh` aus. Das Archiv
`spamkiller-<Version>-linux.tar.gz` entsteht im aktuellen Ordner.
