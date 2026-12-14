# Windows-Paket bauen

Auf einem Windows-Baurechner in einer frischen Python-Umgebung PyInstaller
(Version 6.9 oder neuer), PySide6, cryptography, certifi, Pillow, pystray und
pywin32 bereitstellen. Für den MSI-Bau WiX Toolset 4 bereitstellen. Aus diesem
Projekt mit einem frischen Ausgabeordner außerhalb der Arbeitskopie bauen.
Die Beispielbefehle gelten für PowerShell und Python für x64.

```powershell
$Version = (Get-Content -Raw -LiteralPath VERSION).Trim()
$SpamkillerAusgabe = Join-Path $env:TEMP ('Spamkiller-Paket-' + [guid]::NewGuid())
python .\exe_bauen.py $SpamkillerAusgabe
wix build -arch x64 -d "SpamkillerExe=$SpamkillerAusgabe\spamkiller.exe" -d "SpamkillerVersion=$Version" -o "$SpamkillerAusgabe\Spamkiller-Windows-$Version.msi" .\windows\Spamkiller.wxs
```

Der manuell gestartete GitHub-Workflow bündelt die EXE mit README, Lizenz,
Copyright-Hinweis und Drittlizenzen in `Spamkiller-Windows-<Version>.zip`.
MSI und ZIP werden gemeinsam als Workflow-Artefakt abgelegt.

Der MSI übernimmt genau die im Build-Befehl angegebene EXE. Sie enthält
die Programmmodule und Laufzeitabhängigkeiten. Die NVDA-Controller-DLL
ist im Bau ausgelassen. Die Sprachausgabe kann auf Windows SAPI nutzen.

Die Installation erfolgt pro Benutzer unter `%LOCALAPPDATA%\Spamkiller`.
Die Installationsmaske bietet eine standardmäßig leere Autostart-Checkbox.
Die Qt-Einstellungen können die Verknüpfung im Autostart-Ordner jederzeit
anlegen oder entfernen. Nach einem Prozessfehler wartet der Wächter zehn
Sekunden und startet die Prüfung verdeckt neu, solange die Verknüpfung
besteht. Reguläres Beenden beendet auch den Wächter. Ein Prozesswächter
in derselben Benutzersitzung kommt ohne Aufgabenplanung und Administratorrechte aus.

Vor der Deinstallation das Programm über „Programm ganz beenden“ schließen.
Die Windows-Deinstallation entfernt die EXE, das Desktop-Symbol und die
Autostart-Verknüpfung. Die Benutzerdaten unter `%APPDATA%\Spamkiller` bleiben
erhalten.

Für den Windows-Abnahmelauf sind EXE- und MSI-Bau, Installation als
Standardbenutzer, Textdialoge mit NVDA und Tastatur, sichtbarer und verdeckter
Start, Vordergrundwechsel bei Zweitstart, SAPI, Autostart und Absturz-Neustart
sowie die Deinstallation mit und ohne Autostart ungetestet.
