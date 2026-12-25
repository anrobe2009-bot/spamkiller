#!/bin/sh
set -eu

projekt=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
version=$(cat "$projekt/VERSION")
if ! printf '%s\n' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    echo "VERSION muss aus drei numerischen Teilen bestehen." >&2
    exit 1
fi

name="spamkiller-$version-linux"
arbeit=$(mktemp -d)
trap 'find "$arbeit" -depth -delete' EXIT
trap 'exit 1' HUP INT TERM
paket="$arbeit/$name"
mkdir -p "$paket/linux" "$paket/windows" "$paket/bilder"
cp -- "$projekt"/bilder/*.svg "$paket/bilder/"

for datei in spamkiller.py spamkiller_qt.py spamkiller_ansage.py spamkiller_kern.py \
    programm_hilfen.py passwort_krypto.py mail_anzeige.py hausmenue.py einstellungen.qss hausmenue_zusatz.qss README.md BARRIEREFREIHEIT.md LICENSE NOTICE DRITTLIZENZEN.md VERSION \
    linux/INSTALL.md windows/BAU.md windows/__init__.py windows/laufzeit.py; do
    cp -- "$projekt/$datei" "$paket/$datei"
done
cp -- "$projekt/linux/spamkiller.desktop" "$projekt/linux/spamkiller.svg" "$paket/"
install -m 755 "$projekt/linux/spamkiller" "$paket/spamkiller"

tar --owner=0 --group=0 --numeric-owner -czf "$arbeit/$name.tar.gz" -C "$arbeit" "$name"
cp -- "$arbeit/$name.tar.gz" "./$name.tar.gz"
printf '%s\n' "$name.tar.gz"
