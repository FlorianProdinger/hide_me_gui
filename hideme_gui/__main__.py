import sys

from gi.repository import GLib

from . import APP_ID
from .window import App

# Lets the desktop match the window with the .desktop file (icon, grouping).
GLib.set_prgname(APP_ID)
sys.exit(App().run(sys.argv))
