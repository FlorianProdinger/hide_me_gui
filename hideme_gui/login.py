"""Login dialog. The password is only passed on, never stored."""

from gi.repository import Gtk


def ask_credentials(parent, reason=None):
    """Return (username, password), or None if the user cancels."""
    dialog = Gtk.Dialog(title="Log in to hide.me", transient_for=parent, modal=True)
    dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Log in", Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)

    grid = Gtk.Grid(row_spacing=8, column_spacing=8, margin=12)
    username = Gtk.Entry(activates_default=True, max_length=64, hexpand=True)
    password = Gtk.Entry(
        activates_default=True,
        max_length=64,
        visibility=False,
        input_purpose=Gtk.InputPurpose.PASSWORD,
    )
    for row, (text, entry) in enumerate((("Username", username), ("Password", password))):
        grid.attach(Gtk.Label(label=text, xalign=0), 0, row, 1, 1)
        grid.attach(entry, 1, row, 1, 1)
    note = Gtk.Label(
        label="Your password is not saved. Only an access token is stored,\n"
        "and you will be asked for your administrator password to save it.",
        xalign=0,
    )
    grid.attach(note, 0, 2, 2, 1)
    if reason:
        grid.attach(Gtk.Label(label=reason, xalign=0), 0, 3, 2, 1)
    dialog.get_content_area().add(grid)
    dialog.show_all()

    result = None
    while dialog.run() == Gtk.ResponseType.OK:
        if username.get_text().strip() and password.get_text():
            result = (username.get_text().strip(), password.get_text())
            break
    dialog.destroy()
    return result
