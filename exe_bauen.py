"""Erzeugt die Windows-EXE für den Installer."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ausgabe", type=Path, help="Ausgabeordner für spamkiller.exe")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Die Windows-EXE muss unter Windows gebaut werden.")

    projekt = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="spamkiller-bau-") as arbeit:
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
             "--name", "spamkiller", "--distpath", str(args.ausgabe.resolve()),
             "--workpath", str(Path(arbeit) / "build"), "--specpath", arbeit,
             "--hidden-import", "PySide6.QtNetwork", "--hidden-import", "win32com.client",
             "--hidden-import", "pythoncom", "--hidden-import", "pystray._win32",
             "--exclude-module", "ctb_logger", "--collect-data", "certifi",
             *(teil for name, ziel in (("einstellungen.qss", "."), ("hausmenue_zusatz.qss", "."),
                                      ("bilder", "bilder"))
               for teil in ("--add-data", f"{projekt / name}:{ziel}")),
             str(projekt / "spamkiller.py")],
            cwd=arbeit, check=True,
        )


if __name__ == "__main__":
    main()
