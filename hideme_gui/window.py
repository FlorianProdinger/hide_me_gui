"""Main window and application logic."""

import os
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from . import APP_ID, APP_NAME, publicip, servers, settings  # noqa: E402
from .api import SUPPORTED_VERSION, Api, ApiError, Busy  # noqa: E402
from .controller import Controller, NeedLogin  # noqa: E402
from .login import ask_credentials  # noqa: E402
from .tray import AppIndicator, Tray  # noqa: E402

POLL_SECONDS = 2
PICTURE_SIZE = 140


def load_pictures():
    """Return {vpn_active: (path, pixbuf)} for the user's own pictures, if both exist."""
    folder = os.path.join(GLib.get_user_data_dir(), "hideme-gui", "pictures")
    pictures = {}
    try:
        for active, name in ((True, "active.png"), (False, "inactive.png")):
            path = os.path.join(folder, name)
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(path, PICTURE_SIZE, PICTURE_SIZE)
            pictures[active] = path, pixbuf
    except GLib.Error:
        return {}
    return pictures


def format_bytes(count):
    for unit in ("B", "KiB", "MiB"):
        if count < 1024:
            return f"{count:.0f} {unit}"
        count /= 1024
    return f"{count:.1f} GiB"


def in_background(work, done):
    """Run work() in a thread, then done(result, error) in the GTK thread."""

    def run():
        try:
            result, error = work(), None
        except Exception as exception:  # shown to the user by done()
            result, error = None, exception
        GLib.idle_add(lambda: done(result, error) and False)

    threading.Thread(target=run, daemon=True).start()


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app, api, controller):
        super().__init__(application=app, title=APP_NAME)
        self.api = api
        self.controller = controller
        self.settings = settings.load()
        self.servers = []
        self.names = {}
        self.state = None
        self.busy = None
        self.unavailable = None
        self.version = None
        self.polling = False
        self.tray = None
        self.ip_key = None
        self.ip_request = None
        self.pictures = load_pictures()

        # Wider with a picture, so that an IPv6 address fits next to it.
        self.set_default_size(480 if self.pictures else 380, 600 if self.pictures else 560)
        if self.pictures:
            self.set_icon(self.pictures[True][1])
        else:
            self.set_icon_name("network-vpn")
        self._build()
        self.connect("delete-event", self._on_close)

        if AppIndicator:
            icons = {active: path for active, (path, _pixbuf) in self.pictures.items()}
            self.tray = Tray(self.present, self._on_tray_toggle, app.quit, icons)

        self._set_servers(servers.load_cached())
        self._refresh_servers()
        self._poll()
        GLib.timeout_add_seconds(POLL_SECONDS, self._poll)
        self.network = Gio.NetworkMonitor.get_default()
        self.network.connect("network-changed", self._on_network_changed)

    # Layout

    def _build(self):
        header = Gtk.HeaderBar(title=APP_NAME, show_close_button=True)
        menu = Gio.Menu()
        menu.append("Log in…", "win.login")
        menu.append("Log out", "win.logout")
        menu.append("Refresh server list", "win.refresh")
        menu.append("Quit", "app.quit")
        button = Gtk.MenuButton(menu_model=menu, use_popover=True)
        button.add(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        header.pack_end(button)
        self.set_titlebar(header)

        self.actions = {}
        for name, callback in (
            ("login", self._login),
            ("logout", self._logout),
            ("refresh", self._refresh_servers),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda *_args, callback=callback: callback())
            self.add_action(action)
            self.actions[name] = action

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        self.add(box)

        header_row = Gtk.Box(spacing=12)
        box.pack_start(header_row, False, False, 0)
        self.picture = Gtk.Image(no_show_all=not self.pictures, valign=Gtk.Align.CENTER)
        header_row.pack_start(self.picture, False, False, 0)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        header_row.pack_start(info, True, True, 0)

        self.title_label = Gtk.Label(xalign=0, wrap=True)
        self.detail_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=40)
        self.error_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, selectable=True)
        self.error_label.get_style_context().add_class("error")
        self.ip_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, selectable=True)
        # Selectable labels would otherwise grab the focus and select their text.
        self.ip_label.set_can_focus(False)
        for label in (self.title_label, self.detail_label, self.ip_label, self.error_label):
            label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
            info.pack_start(label, False, False, 0)
        self.ip_label.set_no_show_all(True)
        self.error_label.set_no_show_all(True)

        buttons = Gtk.Box(spacing=8, homogeneous=True)
        self.retry_button = Gtk.Button(label="Retry", no_show_all=True)
        self.retry_button.connect("clicked", lambda _b: self._connect(self.settings["last_server"]))
        self.disconnect_button = Gtk.Button(label="Disconnect")
        self.disconnect_button.connect("clicked", lambda _b: self._disconnect())
        buttons.pack_start(self.retry_button, True, True, 0)
        buttons.pack_start(self.disconnect_button, True, True, 0)
        box.pack_start(buttons, False, False, 0)

        self.search = Gtk.SearchEntry(placeholder_text="Search country or city")
        self.search.connect("search-changed", self._on_search)
        self.search.connect("activate", lambda _e: self._connect(self._selected_host()))
        box.pack_start(self.search, False, False, 0)

        self.store = Gtk.TreeStore(str, str)
        self.filter = self.store.filter_new()
        self.filter.set_visible_func(self._row_visible)
        self.tree = Gtk.TreeView(model=self.filter, headers_visible=False, enable_search=False)
        self.tree.append_column(Gtk.TreeViewColumn("Server", Gtk.CellRendererText(), text=0))
        self.tree.connect("row-activated", lambda *_a: self._connect(self._selected_host()))
        self.tree.get_selection().connect("changed", lambda _s: self._render())
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        scroll.add(self.tree)
        box.pack_start(scroll, True, True, 0)

        self.connect_button = Gtk.Button(label="Connect")
        self.connect_button.get_style_context().add_class("suggested-action")
        self.connect_button.connect("clicked", lambda _b: self._connect(self._selected_host()))
        box.pack_start(self.connect_button, False, False, 0)

        row = Gtk.Box(spacing=8)
        row.pack_start(Gtk.Label(label="Kill switch (block traffic if the VPN drops)", xalign=0), True, True, 0)
        self.kill_switch = Gtk.Switch(active=self.settings["kill_switch"], valign=Gtk.Align.CENTER)
        self.kill_switch.connect("notify::active", self._on_kill_switch)
        row.pack_start(self.kill_switch, False, False, 0)
        box.pack_start(row, False, False, 0)

    # Server list

    def _set_servers(self, tree):
        self.servers = tree
        self.names = servers.names_by_host(tree)
        self.store.clear()
        for country in tree:
            parent = self.store.append(None, [country.name, country.host])
            for city in country.children:
                self.store.append(parent, [city.name, city.host])
        self._on_search(self.search)
        if tree:
            # GTK can keep an old scroll offset across a repopulation.
            GLib.idle_add(lambda: self.tree.scroll_to_cell(Gtk.TreePath.new_first()) and False)

    def _refresh_servers(self):
        def done(tree, error):
            if tree:
                self._set_servers(tree)
            elif not self.servers:
                self._show_error(f"Could not load the server list: {error}")

        in_background(servers.fetch, done)

    def _row_visible(self, model, row, _data):
        query = self.search.get_text().strip().casefold()
        if not query:
            return True

        def matches(item):
            return query in (model[item][0] or "").casefold()

        if matches(row):
            return True
        parent = model.iter_parent(row)
        if parent and matches(parent):
            return True
        child = model.iter_children(row)
        while child:
            if matches(child):
                return True
            child = model.iter_next(child)
        return False

    def _on_search(self, entry):
        self.filter.refilter()
        query = entry.get_text().strip().casefold()
        if not query:
            self.tree.collapse_all()
            return
        self.tree.expand_all()
        # Select the first match so that Enter connects to it.
        first = None
        for row in self.filter:
            for candidate in (row, *row.iterchildren()):
                if query in candidate[0].casefold():
                    first = candidate
                    break
            if first:
                self.tree.get_selection().select_iter(first.iter)
                break

    def _selected_host(self):
        model, row = self.tree.get_selection().get_selected()
        return model[row][1] if row else None

    # State

    def _usable(self):
        return (
            self.state is not None
            and not self.busy
            and not self.unavailable
            and self.version == SUPPORTED_VERSION
        )

    def _poll(self):
        if not self.polling and not self.busy:
            self.polling = True

            def work():
                version = self.version
                if version != SUPPORTED_VERSION:
                    version = self.api.version()
                return version, self.controller.state()

            in_background(work, self._on_poll)
        return True

    def _on_poll(self, result, error):
        self.polling = False
        if isinstance(error, Busy):
            return
        if error:
            self.unavailable = str(error)
            self.version = None
        else:
            self.unavailable = None
            self.version, self.state = result
        self._render()

    def _describe(self):
        """Return (headline, detail) for the current situation."""
        if self.unavailable:
            return "Service unavailable", self.unavailable
        if self.version and self.version != SUPPORTED_VERSION:
            return (
                "Unsupported hide.me version",
                f"Found {self.version[:20]}, this GUI needs {SUPPORTED_VERSION}. Run install.sh again.",
            )
        if self.busy:
            return self.busy, ""
        if self.state is None:
            return "Waiting for the hide.me service…", ""

        code = self.state["code"]
        host = self.state.get("host", "")
        name = self.names.get(host, host)
        if code == "connected":
            traffic = (
                f"↓ {format_bytes(self.state.get('rx', 0))}   "
                f"↑ {format_bytes(self.state.get('tx', 0))}"
            )
            return f"Connected: {name}", traffic
        if code == "clean":
            return "Disconnected", "Your traffic is not going through the VPN."
        if code == "routed":
            if self.settings["kill_switch"]:
                return (
                    "Not connected, internet blocked",
                    "The kill switch is active. Retry, or restore normal internet.",
                )
            return "Not connected", "Your traffic is not going through the VPN."
        if code == "dpd timeout":
            return "Connection lost", "Reconnecting…"
        if code == "disconnecting":
            return "Disconnecting…", ""
        return "Connecting…", name

    def _render(self):
        title, detail = self._describe()
        self.title_label.set_markup(f"<span size='x-large' weight='bold'>{GLib.markup_escape_text(title)}</span>")
        self.detail_label.set_text(detail)
        self._update_ip()

        usable = self._usable()
        code = self.state["code"] if self.state else "clean"
        last = self.settings["last_server"]
        selected = self._selected_host()
        active = code == "connected" and not self.busy and not self.unavailable

        if self.pictures:
            self.picture.set_from_pixbuf(self.pictures[active][1])

        self.connect_button.set_label("Switch" if code != "clean" else "Connect")
        self.connect_button.set_sensitive(usable and selected is not None)
        self.retry_button.set_visible(usable and code == "routed" and last is not None)
        self.disconnect_button.set_label("Restore internet" if code == "routed" else "Disconnect")
        self.disconnect_button.set_sensitive(usable and code != "clean")
        self.kill_switch.set_sensitive(usable and code == "clean")
        for name in ("login", "logout"):
            self.actions[name].set_enabled(usable)

        if self.tray:
            if code != "clean":
                label, enabled = "Disconnect", usable
            elif last:
                label, enabled = f"Connect to {self.names.get(last, last)}", usable
            else:
                label, enabled = "Connect", False
            self.tray.update(active, label, enabled, title)

    # Public IP

    def _ip_situation(self):
        """What the public IP depends on, or None while there is none to show."""
        if self.busy or self.unavailable or self.state is None:
            return None
        code = self.state["code"]
        if code in ("clean", "connected") or (code == "routed" and not self.settings["kill_switch"]):
            return code, self.state.get("host")
        return None

    def _update_ip(self):
        key = self._ip_situation()
        if key == self.ip_key:
            return
        self.ip_key = key
        self.ip_request = None
        self.ip_label.set_visible(key is not None)
        if key is None:
            return
        request = self.ip_request = object()
        self.ip_label.set_text("IP: looking up…")

        def done(addresses, _error):
            # The connection may have changed while looking up.
            if request is self.ip_request:
                lines = [f"{family}: {address}" for family, address in addresses or []]
                self.ip_label.set_text("\n".join(lines) or "IP: unknown")

        in_background(publicip.lookup, done)

    def _on_network_changed(self, *_args):
        self.ip_key = None
        self._update_ip()

    def _show_error(self, message):
        self.error_label.set_text(message)
        self.error_label.set_visible(bool(message))

    # Actions

    def _run(self, busy_text, work, then=None, ask_login=True):
        """Run a service operation; `then` continues after it succeeded."""
        self.busy = busy_text
        self._show_error("")
        self._render()

        def done(_result, error):
            self.busy = None
            # Ask only once, in case a fresh login is rejected as well.
            if isinstance(error, NeedLogin) and ask_login:
                self.present()
                self._login(
                    then=lambda: self._run(busy_text, work, then, ask_login=False),
                    reason=str(error),
                )
                return
            if not error and then:
                then()
                return
            if error:
                message = str(error)
                if not isinstance(error, (ApiError, OSError)):
                    message = f"Unexpected error: {message}"
                self.present()
                self._show_error(message)
            # The last known state is stale now.
            self.state = None
            self._render()
            self._poll()

        in_background(work, done)

    def _connect(self, host):
        if not host or not self._usable():
            return
        self.settings["last_server"] = host
        settings.save(self.settings)
        kill_switch = self.settings["kill_switch"]
        self._run(
            f"Connecting to {self.names.get(host, host)}…",
            lambda: self.controller.connect(host, kill_switch),
        )

    def _disconnect(self):
        if self._usable():
            self._run("Disconnecting…", self.controller.disconnect)

    def _login(self, then=None, reason=None):
        # Busy while the dialog is open, so that the tray cannot start anything.
        self.busy = "Logging in…"
        self._render()
        credentials = ask_credentials(self, reason)
        if credentials:
            self._run("Logging in…", lambda: self.controller.login(*credentials), then)
        else:
            self.busy = None
            self._render()

    def _logout(self):
        if self._usable():
            self._run("Logging out…", self.controller.logout)

    def _on_kill_switch(self, switch, _param):
        self.settings["kill_switch"] = switch.get_active()
        settings.save(self.settings)

    def _on_tray_toggle(self):
        if self.state and self.state["code"] != "clean":
            self._disconnect()
        else:
            self._connect(self.settings["last_server"])

    def _on_close(self, *_args):
        if self.tray:
            self.hide()
            return True
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.window = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_args: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Primary>q"])

    def do_activate(self):
        if not self.window:
            api = Api()
            self.window = MainWindow(self, api, Controller(api))
            self.window.show_all()
        self.window.present()
