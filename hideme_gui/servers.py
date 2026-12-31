"""hide.me server list, cached so the GUI also works while traffic is blocked."""

import json
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

URL = "https://api.hide.me/v1/network/paid/en"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hideme-gui/servers.json"


@dataclass
class Server:
    name: str
    host: str
    children: list = field(default_factory=list)


def parse(data):
    """Turn the API answer into a tree of servers, sorted by name."""
    servers = [
        Server(
            entry["displayName"],
            entry["hostname"].replace("-v4.hideservers.net", ".hideservers.net"),
            parse(entry.get("children") or []),
        )
        for entry in data
    ]
    return sorted(servers, key=lambda server: server.name.casefold())


def load_cached(path=CACHE):
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return []


def fetch(path=CACHE, url=URL):
    request = urllib.request.Request(url, headers={"User-Agent": "hideme-gui"})
    with urllib.request.urlopen(request, timeout=15) as response:
        text = response.read().decode("utf-8")
    servers = parse(json.loads(text))
    if not servers:
        raise ValueError("empty server list")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return servers


def names_by_host(servers, country=""):
    """Map each hostname to a readable name such as 'Australia – Sydney'."""
    names = {}
    for server in servers:
        label = f"{country} – {server.name}" if country else server.name
        names[server.host] = label
        names.update(names_by_host(server.children, server.name))
    return names
