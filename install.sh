#!/bin/sh
# Install hide.me GUI, its service and (if needed) the hide.me client.
set -eu

VERSION=0.9.14
SHA256_amd64=3e9d6842a95a2c91c6e91bdf86389cd74390dda491f206b5b07c402254a56d8f
SHA256_arm64=cddf5682621ec87c9bfc4591febfb27a6cccb1f846807640b2824543d0db539a

SOURCE=$(cd "$(dirname "$0")" && pwd)

if [ "$(id -u)" != 0 ]; then
    echo "Run this as root: sudo $0" >&2
    exit 1
fi

case "$(uname -m)" in
    x86_64) ARCH=amd64; SHA256=$SHA256_amd64 ;;
    aarch64) ARCH=arm64; SHA256=$SHA256_arm64 ;;
    *) echo "Unsupported architecture: $(uname -m)" >&2; exit 1 ;;
esac

# Dependencies
if ! python3 -c 'import gi
gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import Gtk, AyatanaAppIndicator3' >/dev/null 2>&1 || ! command -v pkexec >/dev/null; then
    echo "Installing dependencies"
    if command -v dnf >/dev/null; then
        dnf install -y python3-gobject gtk3 libayatana-appindicator-gtk3 polkit curl
    elif command -v apt-get >/dev/null; then
        apt-get install -y python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 pkexec curl
    else
        echo "Please install PyGObject, GTK 3, AyatanaAppIndicator3 and polkit." >&2
        exit 1
    fi
fi

# hide.me client
if grep -aq "HIDE.ME.LINUX.CLI-$VERSION" /opt/hide.me/hide.me 2>/dev/null; then
    echo "hide.me $VERSION is already installed"
else
    echo "Downloading hide.me $VERSION"
    TEMP=$(mktemp -d)
    trap 'rm -rf "$TEMP"' EXIT
    curl -fsSL -o "$TEMP/hide.me.tar.gz" \
        "https://github.com/eventure/hide.client.linux/releases/download/v$VERSION/hide.me-linux-$ARCH-$VERSION.tar.gz"
    echo "$SHA256  $TEMP/hide.me.tar.gz" | sha256sum -c - >/dev/null
    tar -xzf "$TEMP/hide.me.tar.gz" -C "$TEMP" --no-same-owner
    install -d /opt/hide.me
    if [ -f /opt/hide.me/hide.me ]; then
        cp -p /opt/hide.me/hide.me /opt/hide.me/hide.me.bak
        echo "Old client kept as /opt/hide.me/hide.me.bak"
    fi
    # Remove first: a running binary cannot be overwritten.
    rm -f /opt/hide.me/hide.me
    install -m 755 "$TEMP/hide.me" /opt/hide.me/hide.me
    install -m 644 "$TEMP/CA.pem" "$TEMP/hide.me@.service" /opt/hide.me/
    [ -f /opt/hide.me/config ] || : > /opt/hide.me/config
fi

# A CLI connection would fight over the same network interface.
if systemctl list-units --state=active --plain --no-legend 'hide.me@*' | grep -q .; then
    echo "Stopping the running hide.me@ connection"
    systemctl stop 'hide.me@*'
fi

# GUI
getent group hideme >/dev/null || groupadd --system hideme
USER_NAME=${SUDO_USER:-}
if [ -n "$USER_NAME" ] && [ "$USER_NAME" != root ]; then
    usermod -aG hideme "$USER_NAME"
    echo "Added $USER_NAME to the 'hideme' group"
else
    echo "Add your user with: usermod -aG hideme YOUR_USER"
fi

rm -rf /usr/local/share/hideme-gui
install -d /usr/local/share/hideme-gui/hideme_gui /usr/local/libexec/hideme-gui
install -m 644 "$SOURCE"/hideme_gui/*.py /usr/local/share/hideme-gui/hideme_gui/
install -m 755 "$SOURCE/helper/save-token" /usr/local/libexec/hideme-gui/save-token
install -D -m 755 "$SOURCE/data/hideme-gui" /usr/local/bin/hideme-gui
install -D -m 644 "$SOURCE/data/io.github.hideme_gui.desktop" \
    /usr/local/share/applications/io.github.hideme_gui.desktop

# Use the user's own picture, if there is one, as the application icon.
ICON=/usr/local/share/icons/hicolor/256x256/apps/io.github.hideme_gui.png
rm -f "$ICON"
if [ -n "$USER_NAME" ] && [ "$USER_NAME" != root ]; then
    PICTURE=$(getent passwd "$USER_NAME" | cut -d: -f6)/.local/share/hideme-gui/pictures/active.png
    SCALED=$(mktemp)
    # Read as the user, so that a symlink cannot expose root-only files.
    if runuser -u "$USER_NAME" -- python3 -c 'import sys, gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
image = GdkPixbuf.Pixbuf.new_from_file_at_size(sys.argv[1], 256, 256)
sys.stdout.buffer.write(image.save_to_bufferv("png", [], [])[1])' "$PICTURE" >"$SCALED" 2>/dev/null; then
        install -D -m 644 "$SCALED" "$ICON"
        sed -i 's/^Icon=.*/Icon=io.github.hideme_gui/' \
            /usr/local/share/applications/io.github.hideme_gui.desktop
    fi
    rm -f "$SCALED"
fi

install -m 644 "$SOURCE/data/hideme-gui.service" /etc/systemd/system/hideme-gui.service
systemctl daemon-reload
systemctl enable hideme-gui.service
systemctl restart hideme-gui.service

echo "Done. Start 'hide.me GUI' from the application menu, or run: hideme-gui"
