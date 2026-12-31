#!/bin/sh
# Remove hide.me GUI. The hide.me client in /opt/hide.me stays installed.
set -eu

if [ "$(id -u)" != 0 ]; then
    echo "Run this as root: sudo $0" >&2
    exit 1
fi

# Stopping the service also disconnects and removes the kill switch.
systemctl disable --now hideme-gui.service 2>/dev/null || true
rm -f /etc/systemd/system/hideme-gui.service
systemctl daemon-reload
rm -rf /usr/local/share/hideme-gui /usr/local/libexec/hideme-gui
rm -f /usr/local/bin/hideme-gui /usr/local/share/applications/io.github.hideme_gui.desktop \
    /usr/local/share/icons/hicolor/256x256/apps/io.github.hideme_gui.png
if getent group hideme >/dev/null; then
    groupdel hideme
fi

echo "hide.me GUI removed. Per-user settings remain in ~/.config/hideme-gui and ~/.cache/hideme-gui."
