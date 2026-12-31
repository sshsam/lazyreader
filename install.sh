#!/bin/sh
# Adds Lazy Reader to the GNOME app grid for the current user. No root needed.
# Run "sh install.sh --remove" to uninstall.
set -eu
id=io.github.sshsam.LazyReader
old=io.github.lazyreader.LazyReader  # the name used before the first release
share="${XDG_DATA_HOME:-$HOME/.local/share}"
app="$share/lazyreader"
desktop="$share/applications/$id.desktop"
icon="$share/icons/hicolor/scalable/apps/$id.svg"
command="$HOME/.local/bin/lazyreader"
rm -f "$share/applications/$old.desktop" "$share/icons/hicolor/scalable/apps/$old.svg"

if [ "${1:-}" = "--remove" ]; then
    rm -f "$desktop" "$icon" "$command" \
        "$app/lazyreader.py" "$app/speech.py" "$app/documents.py"
    rm -rf "$app/__pycache__"
    rmdir "$app" 2>/dev/null || true
    echo "Lazy Reader removed."
    if [ -d "$app/piper" ]; then echo "Downloaded voices were kept in $app/piper"; fi
    exit 0
fi

cd "$(dirname "$0")"
mkdir -p "$app" "$(dirname "$desktop")" "$(dirname "$icon")" "$(dirname "$command")"
cp speech.py documents.py "$app/"
install -m 755 lazyreader.py "$app/lazyreader.py"
cp data/icon.svg "$icon"
ln -sf "$app/lazyreader.py" "$command"
cat > "$desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Lazy Reader
Comment=Read text and documents aloud, offline
Exec="$app/lazyreader.py" %f
Icon=$id
Terminal=false
StartupNotify=true
Categories=GTK;GNOME;Utility;Accessibility;
Keywords=speech;tts;voice;read;aloud;
MimeType=text/plain;text/markdown;text/html;application/pdf;application/epub+zip;application/vnd.openxmlformats-officedocument.wordprocessingml.document;
Actions=clipboard;

[Desktop Action clipboard]
Name=Read Clipboard
Exec="$app/lazyreader.py" --clipboard
EOF
update-desktop-database "$(dirname "$desktop")" 2>/dev/null || true
echo "Installed. Look for Lazy Reader in the app grid."
