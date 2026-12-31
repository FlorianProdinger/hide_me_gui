"""Tray icon through AyatanaAppIndicator (Plasma and Cinnamon)."""

import gi
from gi.repository import Gtk

from . import APP_ID, APP_NAME

try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator
except (ValueError, ImportError):
    AppIndicator = None

ICON_ON = "network-vpn"
ICON_OFF = "network-offline"


class Tray:
    def __init__(self, on_show, on_toggle, on_quit):
        self.indicator = AppIndicator.Indicator.new(
            APP_ID, ICON_OFF, AppIndicator.IndicatorCategory.APPLICATION_STATUS
        )
        self.indicator.set_title(APP_NAME)
        menu = Gtk.Menu()
        self.toggle = Gtk.MenuItem(label="Connect")
        for item, callback in (
            (Gtk.MenuItem(label="Show window"), on_show),
            (self.toggle, on_toggle),
            (Gtk.MenuItem(label="Quit"), on_quit),
        ):
            item.connect("activate", lambda _item, callback=callback: callback())
            menu.append(item)
        menu.show_all()
        self.indicator.set_menu(menu)
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

    def update(self, connected, label, enabled, status):
        self.indicator.set_icon_full(ICON_ON if connected else ICON_OFF, status)
        self.toggle.set_label(label)
        self.toggle.set_sensitive(enabled)
