# Prueft entfernen.exe unter Windows nur an Wegwerfordnern, nie an echten Daten.
param([Parameter(Mandatory)][string]$Exe, [Parameter(Mandatory)][string]$Arbeit)
$ErrorActionPreference = 'Stop'
$alt = @{ APPDATA = $env:APPDATA; LOCALAPPDATA = $env:LOCALAPPDATA; TEMP = $env:TEMP; TMP = $env:TMP }
function Pruefe($name, [bool]$ok) { if ($ok) { "OK $name" } else { throw "FEHLER $name" } }
function Lauf([string[]]$a) { $p = Start-Process $Exe -ArgumentList $a -Wait -PassThru; if ($p.ExitCode -ne 0) { throw "Exit $($p.ExitCode): $a" } }
try {
    $env:APPDATA = "$Arbeit\roaming"; $env:LOCALAPPDATA = "$Arbeit\local"; $env:TEMP = "$Arbeit\temp"; $env:TMP = "$Arbeit\temp"
    $daten = "$env:APPDATA\Spamkiller"; $programm = "$env:LOCALAPPDATA\Spamkiller"
    $fremd = "$Arbeit\fremd"; $merker = "$env:TEMP\spamkiller_daten_loeschen.merker"
    New-Item -ItemType Directory -Force "$daten\unter", $programm, $fremd, $env:TEMP | Out-Null
    Set-Content "$daten\config.json" 'x'; Set-Content "$daten\unter\a.txt" 'x'; Set-Content "$fremd\bleibt.txt" 'x'
    (Get-Item "$daten\config.json").IsReadOnly = $true
    New-Item -ItemType Junction -Path "$daten\verweis" -Target $fremd | Out-Null

    Lauf 'loeschen', '/still'
    Pruefe 'ohne Zustimmung bleiben die Daten' (Test-Path "$daten\config.json")

    Copy-Item "$env:SystemRoot\System32\PING.EXE" "$programm\spamkiller.exe"
    $p = Start-Process "$programm\spamkiller.exe" -ArgumentList '-n', '60', '127.0.0.1' -WindowStyle Hidden -PassThru
    Start-Sleep 1
    Lauf 'stoppen', "`"$programm.`""
    Pruefe 'laufender Prozess beendet' $p.HasExited

    Set-Content $merker 'ja'
    Lauf 'loeschen', '/still'
    Pruefe 'Datenordner entfernt' (-not (Test-Path $daten))
    Pruefe 'Programmordner entfernt' (-not (Test-Path $programm))
    Pruefe 'Ziel eines Verweises bleibt' (Test-Path "$fremd\bleibt.txt")

    # Rueckfrage nur auslesen: kein Klick, kein Tastendruck.
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
    $d = Start-Process $Exe -ArgumentList 'frage', "`"$programm.`"" -PassThru
    try {
        $fenster = $null
        for ($i = 0; $i -lt 20 -and -not $fenster; $i++) {
            Start-Sleep -Milliseconds 500
            $bedingung = New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ProcessIdProperty, $d.Id)
            $fenster = [Windows.Automation.AutomationElement]::RootElement.FindFirst('Children', $bedingung)
        }
        Pruefe 'Rueckfrage erscheint' ($null -ne $fenster)
        "Titel: $($fenster.Current.Name)"
        $fenster.FindAll('Descendants', [Windows.Automation.Condition]::TrueCondition) | ForEach-Object {
            $c = $_.Current
            "Element: $($c.ControlType.ProgrammaticName) | $($c.Name) | Fokus=$($c.HasKeyboardFocus)"
        }
    } finally { Stop-Process -Id $d.Id -Force }
} finally {
    foreach ($k in $alt.Keys) { Set-Item "env:$k" $alt[$k] }
}
