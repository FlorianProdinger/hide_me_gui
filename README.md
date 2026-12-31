# hide.me GUI

A small GTK window and tray icon for the [hide.me VPN Linux client](https://github.com/eventure/hide.client.linux),
which only comes with a command line interface.

This is an unofficial project. It is not affiliated with or endorsed by hide.me.
You need your own hide.me account.

## Features

- Pick a country or city, with search
- Switch servers while connected
- Kill switch
- Shows your public IPv4 and IPv6 address. To do this the app asks [ipify.org](https://www.ipify.org)
  when the connection or network changes, so ipify sees that address.
- Tray icon to connect and disconnect
- Log in once; your password is not saved

Streaming-specific servers are not included.

## Requirements

- A Linux desktop with systemd and polkit, on x86_64 or arm64
- Tested on Nobara (KDE). Linux Mint is supported by the installer but has **not been tested**.

## Install

```sh
git clone <this repository>
cd <cloned folder>
sudo ./install.sh
```

The installer:

- installs missing dependencies with `dnf` or `apt`
- downloads hide.me client 0.9.14 from its GitHub releases, verifies the checksum and installs it
  to `/opt/hide.me` (an older client is kept as `hide.me.bak`; your token and config stay)
- creates the `hideme` group and adds your user to it
- installs and starts the `hideme-gui` system service

Then start **hide.me GUI** from the application menu, or run `hideme-gui`.
If it cannot reach the service, log out of your desktop and back in.

To update, pull the new version and run `sudo ./install.sh` again. This disconnects the VPN.

## Using it

- Select a server and press **Connect**, or double-click it.
- Closing the window keeps the app in the tray. Quitting the app does **not** disconnect the VPN.
- With the kill switch on, a dropped connection or a failed server switch blocks internet access.
  Press **Retry** or **Restore internet**.
- The kill switch setting can only be changed while disconnected.
  While it is on, devices on your local network (printers, NAS) may be unreachable.

## Your own status pictures

To show pictures in the window and tray, put two square PNG files in
`~/.local/share/hideme-gui/pictures/` and restart the app:

- `active.png`: the VPN is connected
- `inactive.png`: anything else

Without both files, the standard icons are used.
To use `active.png` as the application launcher icon too, run `sudo ./install.sh` again
after adding or changing it.

## Login and security

- You are asked for your password only when there is no valid token. The password is sent to
  hide.me through the local client and is not written to disk.
- The access token is stored in `/opt/hide.me/accessToken.txt`, readable by root only.
  Saving it asks for your administrator password.
- The service runs as root and accepts commands from members of the `hideme` group.
  **Treat membership like administrator rights** and only add users you trust with those.

## Troubleshooting

```sh
systemctl status hideme-gui
journalctl -u hideme-gui
```

- **Not in the KDE app menu after installing:** run `kbuildsycoca6` as your normal user, or log out and in.
- **No internet and the app does not help:** `sudo systemctl stop hideme-gui` disconnects and
  removes the kill switch. If the service crashed and internet is still blocked, reboot.
- **Do not run `hide.me@` command line connections at the same time.** They use the same
  network interface.

## Uninstall

```sh
sudo ./uninstall.sh
```

The hide.me client and your token stay in `/opt/hide.me`. Choose **Log out** first to delete the token.

## Development

```sh
python3 -m unittest discover -s tests -t .
```

The tests use a fake service and do not touch your network.

## License

MIT for this GUI. The hide.me client is not included in this repository and has its own license (GPL-2.0).
