"""Look up the public IP addresses that websites see, using ipify.org."""

import ipaddress
import time
import urllib.request

# Each host name only has an address of its own family.
URLS = (("IPv4", "https://api.ipify.org"), ("IPv6", "https://api6.ipify.org"))


def _fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            # Rejects anything else, such as the login page of a public Wi-Fi.
            return str(ipaddress.ip_address(response.read(64).decode().strip()))
    except (OSError, ValueError):
        return None


def lookup(attempts=3, delay=2):
    """Return [(family, address)], empty if nothing could be reached. Blocks."""
    for attempt in range(attempts):
        if attempt:
            # The network may need a moment after connecting.
            time.sleep(delay)
        found = [(family, address) for family, url in URLS if (address := _fetch(url))]
        if found:
            return found
    return []
