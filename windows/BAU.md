# Windows-Paket bauen

Auf einem Windows-Baurechner in einer frischen Python-Umgebung PyInstaller
(Version 6.9 oder neuer), PySide6, cryptography, certifi, Pillow, pystray und
pywin32 bereitstellen. Für den MSI-Bau WiX Toolset 4 bereitstellen. Aus diesem
Projekt mit einem frischen Ausgabeordner außerhalb der Arbeitskopie bauen.
Die Beispielbefehle gelten für PowerShell und Python für x64.

```powershell
$SpamkillerAusgabe = Join-Path $env:TEMP ('Spamkiller-Paket-' + [guid]::NewGuid())
python .\exe_bauen.py $SpamkillerAusgabe
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /target:winexe /platform:x64 "/out:$SpamkillerAusgabe\entfernen.exe" .\windows\entfernen.cs
powershell -ep bypass -File .\windows\test_entfernen.ps1 -Exe "$SpamkillerAusgabe\entfernen.exe" -Arbeit "$SpamkillerAusgabe\probe"
wix build -arch x64 -d "SpamkillerExe=$SpamkillerAusgabe\spamkiller.exe" -d "EntfernenExe=$SpamkillerAusgabe\entfernen.exe" -o "$SpamkillerAusgabe\Spamkiller.msi" .\windows\Spamkiller.wxs
```

Der MSI übernimmt genau die im Build-Befehl angegebene EXE. Sie enthält
die Programmmodule und Laufzeitabhängigkeiten. Die NVDA-Controller-DLL
ist im Bau ausgelassen. Eine eigene Sprachausgabe gibt es nicht; Meldungen gehen
nur an einen laufenden NVDA.

Die Installation erfolgt pro Benutzer unter `%LOCALAPPDATA%\Spamkiller`.
Die Installationsmaske bietet eine standardmäßig leere Autostart-Checkbox.
Die Qt-Einstellungen können die Verknüpfung im Autostart-Ordner jederzeit
anlegen oder entfernen. Nach einem Prozessfehler wartet der Wächter zehn
Sekunden und startet die Prüfung verdeckt neu, solange die Verknüpfung
besteht. Reguläres Beenden beendet auch den Wächter. Ein Prozesswächter
in derselben Benutzersitzung kommt ohne Aufgabenplanung und Administratorrechte aus.

Vor der Deinstallation das Programm über „Programm ganz beenden“ schließen.
Die Windows-Deinstallation entfernt die EXE, das Desktop-Symbol, die
Startmenü-Einträge und die Autostart-Verknüpfung, beendet den laufenden
Prozess und fragt „Auch Konten und alle Daten löschen?“ (Vorgabe Ja). Bei Ja
verschwindet `%APPDATA%\Spamkiller`. Beim Upgrade und bei stiller
Deinstallation (`/qn`) werden nie Daten gelöscht. Weg: Einstellungen, Apps,
Installierte Apps, Spamkiller, Deinstallieren.

Unter Windows ist Spamkiller mit NVDA getestet. Sichtbarer und verdeckter Start, Zweitstart, Autostart und Absturz-Neustart sind nicht einzeln belegt.
