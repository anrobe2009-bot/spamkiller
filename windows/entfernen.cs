// Aufrufe aus der MSI, nur bei echter Deinstallation, nie beim Upgrade.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;

internal static class Entfernen
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(IntPtr fenster, string text, string titel, uint art);

    private const uint JaNein = 0x4, Frage = 0x20, Warnung = 0x30, Hinweis = 0x40;
    private const uint Vorn = 0x10000 | 0x40000;
    private const int Ja = 6;
    private const string Titel = "Spamkiller deinstallieren";

    private static string Merker
    {
        get { return Path.Combine(Path.GetTempPath(), "spamkiller_daten_loeschen.merker"); }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            if (args.Length > 1 && args[0] == "frage") { Fragen(args[1]); }
            else if (args.Length > 1 && args[0] == "stoppen") { Stoppen(args[1]); }
            else if (args.Length > 0 && args[0] == "loeschen") { Loeschen(Array.IndexOf(args, "/still") >= 0); }
            else if (args.Length > 1 && args[0] == "start") { Starten(args[1]); }
            else { return 2; }
            return 0;
        }
        catch (Exception fehler)
        {
            Protokoll("Fehler: " + fehler);
            return 1;
        }
    }

    // Ziel der Startmenü-Verknüpfung: Direktverweise auf msiexec blendet das Startmenü aus.
    private static void Starten(string produkt)
    {
        string code = new Guid(produkt).ToString("B").ToUpperInvariant();
        string msiexec = Path.Combine(Environment.SystemDirectory, "msiexec.exe");
        Process.Start(msiexec, "/x " + code);
    }

    private static void Fragen(string programmordner)
    {
        File.Delete(Merker);
        // Die erste Schaltfläche (Ja) ist die Vorgabe.
        int antwort = MessageBoxW(IntPtr.Zero,
            "Auch Konten und alle Daten löschen?\n\n" +
            "Gelöscht werden Konten, gespeicherte Zugangsdaten, Lernliste, Whitelist und Protokolle.\n" +
            "Die E-Mails in Ihren Postfächern bleiben unberührt.",
            Titel, JaNein | Frage | Vorn);
        if (antwort == Ja) { File.WriteAllText(Merker, "ja"); }
        Stoppen(programmordner);
    }

    // Beendet jeden Prozess aus dem Programmordner und räumt dessen Entpackordner weg.
    private static void Stoppen(string programmordner)
    {
        string wurzel = Normal(programmordner) + Path.DirectorySeparatorChar;
        string temp = Normal(Path.GetTempPath()) + Path.DirectorySeparatorChar + "_MEI";
        var entpackt = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        for (int durchgang = 0; durchgang < 3; durchgang++)
        {
            foreach (Process prozess in Process.GetProcesses())
            {
                try
                {
                    if (!prozess.MainModule.FileName.StartsWith(wurzel, StringComparison.OrdinalIgnoreCase)) { continue; }
                    foreach (ProcessModule modul in prozess.Modules)
                    {
                        string datei = Path.GetFullPath(modul.FileName);
                        if (!datei.StartsWith(temp, StringComparison.OrdinalIgnoreCase)) { continue; }
                        int ende = datei.IndexOf(Path.DirectorySeparatorChar, temp.Length);
                        if (ende > 0) { entpackt.Add(datei.Substring(0, ende)); }
                    }
                    prozess.Kill();
                    prozess.WaitForExit(5000);
                }
                catch (Exception) { }  // fremde oder schon beendete Prozesse
                finally { prozess.Dispose(); }
            }
        }
        var rest = new List<string>();
        foreach (string ordner in entpackt) { OrdnerEntfernen(ordner, rest); }
    }

    private static void Loeschen(bool still)
    {
        bool alles = File.Exists(Merker);
        var rest = new List<string>();
        if (alles)
        {
            File.Delete(Merker);
            foreach (string variable in new[] { "APPDATA", "LOCALAPPDATA" })
            {
                string basis = Environment.GetEnvironmentVariable(variable);
                if (String.IsNullOrEmpty(basis) || !Path.IsPathRooted(basis))
                {
                    rest.Add(variable + " fehlt");
                    continue;
                }
                OrdnerEntfernen(Path.Combine(Normal(basis), "Spamkiller"), rest);
            }
        }
        Protokoll((alles ? "Daten geloescht" : "Daten behalten") + ", Rest: " + String.Join("; ", rest.ToArray()));
        if (still) { return; }
        string text = !alles ? "Spamkiller wurde deinstalliert. Konten und Daten wurden behalten."
            : rest.Count == 0 ? "Spamkiller wurde mit allen Konten und Daten entfernt."
            : "Spamkiller wurde deinstalliert, aber dies konnte nicht gelöscht werden:\n\n" + String.Join("\n", rest.ToArray());
        MessageBoxW(IntPtr.Zero, text, Titel, (rest.Count == 0 ? Hinweis : Warnung) | Vorn);
    }

    // Verweisen (Junction, Symlink) wird nie gefolgt, nur der Verweis selbst verschwindet.
    private static void OrdnerEntfernen(string pfad, List<string> rest)
    {
        try
        {
            if (!Directory.Exists(pfad) && !File.Exists(pfad)) { return; }
            FileAttributes art = File.GetAttributes(pfad);
            if ((art & FileAttributes.Directory) == 0)
            {
                File.SetAttributes(pfad, FileAttributes.Normal);
                File.Delete(pfad);
                return;
            }
            if ((art & FileAttributes.ReparsePoint) == 0)
            {
                foreach (string unter in Directory.GetFileSystemEntries(pfad)) { OrdnerEntfernen(unter, rest); }
            }
            Directory.Delete(pfad);
        }
        catch (Exception fehler)
        {
            rest.Add(pfad);
            Protokoll("Nicht geloescht: " + pfad + " (" + fehler.Message + ")");
        }
    }

    private static string Normal(string pfad)
    {
        return Path.GetFullPath(pfad).TrimEnd('\\', '/');
    }

    private static void Protokoll(string zeile)
    {
        try
        {
            File.AppendAllText(Path.Combine(Path.GetTempPath(), "spamkiller_entfernen.log"),
                               DateTime.Now.ToString("s") + " " + zeile + "\r\n");
        }
        catch (IOException) { }
    }
}
