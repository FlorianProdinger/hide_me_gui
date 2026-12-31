"""User preferences. Never put credentials in here."""

import json
import os
from pathlib import Path

PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hideme-gui/settings.json"
DEFAULTS = {"kill_switch": True, "last_server": None}


def load(path=PATH):
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        return {key: stored.get(key, default) for key, default in DEFAULTS.items()}
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)


def save(settings, path=PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
