"""Client for the REST API of `hide.me service` on a unix socket."""

import http.client
import json
import os
import socket

SOCKET_PATH = os.environ.get("HIDEME_GUI_SOCKET", "/run/hide.me/hide.me.sock")
# The request shapes below were written against this release of hide.me.
SUPPORTED_VERSION = "0.9.14"
# Longer than the service's own 90 s REST timeout.
TIMEOUT = 120


class ApiError(Exception):
    pass


class ServiceUnavailable(ApiError):
    pass


class Busy(ApiError):
    """The service is still working on another operation."""


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


class Api:
    def __init__(self, path=SOCKET_PATH, timeout=TIMEOUT):
        self.path = path
        self.timeout = timeout

    def _request(self, method, url, payload=None):
        connection = _UnixConnection(self.path, self.timeout)
        body = None if payload is None else json.dumps(payload)
        try:
            connection.request(method, url, body)
            response = connection.getresponse()
            data = response.read().decode("utf-8", "replace")
        except PermissionError:
            raise ServiceUnavailable(
                "No permission to use the hide.me service. Log out and back in "
                "so your membership of the 'hideme' group takes effect."
            ) from None
        except (FileNotFoundError, ConnectionRefusedError):
            raise ServiceUnavailable(
                "The hide.me service is not running. "
                "Start it with: sudo systemctl start hideme-gui"
            ) from None
        except TimeoutError:
            raise ApiError("The hide.me service did not answer in time.") from None
        except (OSError, http.client.HTTPException) as error:
            raise ServiceUnavailable(f"Cannot talk to the hide.me service: {error}") from None
        finally:
            connection.close()
        if response.status == 409:
            raise Busy("The hide.me service is busy.")
        return response.status, data

    def _call(self, method, url, payload=None):
        status, data = self._request(method, url, payload)
        try:
            reply = json.loads(data)
        except ValueError:
            raise ApiError(f"Unexpected answer from the service (HTTP {status}).") from None
        if reply.get("error"):
            raise ApiError(reply["error"].get("message") or reply["error"].get("code"))
        return reply.get("result")

    def version(self):
        return self._request("GET", "/version")[1].strip()

    def state(self):
        return self._call("GET", "/state")

    def configure(self, host=None, kill_switch=None, clear_token=False):
        # The service writes this body to the journal: never add secrets to it.
        rest = {}
        if host is not None:
            rest["Host"] = host
        if clear_token:
            rest["AccessToken"] = ""
        payload = {}
        if rest:
            payload["Rest"] = rest
        if kill_switch is not None:
            payload["WireGuard"] = {"LeakProtection": kill_switch}
        self._call("POST", "/configuration", payload)

    def connect(self):
        return self._call("GET", "/connect")

    def disconnect(self):
        """Drop the tunnel but keep the kill switch in place."""
        return self._call("GET", "/disconnect")

    def destroy(self):
        """Drop the tunnel and the kill switch."""
        return self._call("GET", "/destroy")

    def request_token(self, host, username, password):
        return self._call(
            "POST", "/requestToken", {"Host": host, "Username": username, "Password": password}
        )

    def delete_token(self):
        self._call("DELETE", "/token")
