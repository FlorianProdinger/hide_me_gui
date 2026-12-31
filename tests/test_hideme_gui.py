import io
import json
import socketserver
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from hideme_gui import publicip, servers, settings
from hideme_gui.api import Api, ApiError, Busy, ServiceUnavailable
from hideme_gui.controller import Controller, NeedLogin

HOST = "nl.hideservers.net"


class FakeService(socketserver.ThreadingUnixStreamServer):
    """Mimics the state changes of `hide.me service` 0.9.14."""

    daemon_threads = True

    def __init__(self, path):
        super().__init__(path, Handler)
        self.code = "clean"
        self.calls = []
        self.bodies = []
        self.connect_error = None
        self.busy = 0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, text, status=200):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        service = self.server
        service.calls.append(f"{self.command} {self.path}")
        if self.headers.get("Content-Length"):
            service.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if service.busy:
            service.busy -= 1
            return self._reply("Conflict", 409)
        if self.path == "/version":
            return self._reply("0.9.14")
        if self.path == "/connect":
            if service.connect_error:
                # Like the real service: a failed Init leaves "clean", a failed connect "routed".
                if "Access-Token" not in service.connect_error:
                    service.code = "routed"
                return self._reply(json.dumps({"error": {"message": service.connect_error}}))
            service.code = "connected"
        elif self.path == "/disconnect":
            service.code = "routed"
        elif self.path == "/destroy":
            service.code = "clean"
        elif self.path == "/requestToken":
            return self._reply('{"result": "dG9rZW4="}')
        return self._reply(json.dumps({"result": {"code": service.code}}))

    do_POST = do_DELETE = do_GET


class ServiceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = f"{directory.name}/sock"
        self.service = FakeService(path)
        threading.Thread(target=self.service.serve_forever, daemon=True).start()
        self.addCleanup(self.service.server_close)
        self.addCleanup(self.service.shutdown)
        self.api = Api(path, timeout=5)
        self.tokens = []
        self.controller = Controller(self.api, token_saver=self.tokens.append)

    def calls(self):
        return [call.split()[1] for call in self.service.calls]

    def test_connect(self):
        self.controller.connect(HOST, True)
        self.assertEqual(self.calls(), ["/state", "/configuration", "/connect"])
        self.assertEqual(
            self.service.bodies,
            [{"Rest": {"Host": HOST}, "WireGuard": {"LeakProtection": True}}],
        )

    def test_switch_keeps_the_kill_switch_up(self):
        self.service.code = "connected"
        self.controller.connect(HOST, True)
        self.assertEqual(self.calls(), ["/state", "/disconnect", "/configuration", "/connect"])
        self.assertEqual(self.service.bodies, [{"Rest": {"Host": HOST}}])

    def test_failed_first_connect_restores_internet(self):
        self.service.connect_error = "bad HTTP status 500"
        with self.assertRaisesRegex(ApiError, "500"):
            self.controller.connect(HOST, True)
        self.assertEqual(self.service.code, "clean")

    def test_failed_switch_stays_blocked(self):
        self.service.code = "connected"
        self.service.connect_error = "bad HTTP status 500"
        with self.assertRaises(ApiError):
            self.controller.connect(HOST, True)
        self.assertEqual(self.service.code, "routed")
        self.assertNotIn("/destroy", self.calls())

    def test_failed_switch_without_kill_switch_cleans_up(self):
        self.service.code = "connected"
        self.service.connect_error = "bad HTTP status 500"
        with self.assertRaises(ApiError):
            self.controller.connect(HOST, False)
        self.assertEqual(self.service.code, "clean")

    def test_missing_token_asks_for_login(self):
        self.service.connect_error = "no Access-Token"
        with self.assertRaises(NeedLogin):
            self.controller.connect(HOST, True)

    def test_rejected_token_asks_for_login(self):
        self.service.connect_error = "bad HTTP status 401"
        with self.assertRaisesRegex(NeedLogin, "rejected"):
            self.controller.connect(HOST, True)
        self.assertEqual(self.service.code, "clean")

    def test_late_reconnect_after_disconnect_is_cleaned_up(self):
        self.controller.disconnect()
        self.service.code = "routed"
        self.controller.state()
        self.assertEqual(self.service.code, "clean")

    def test_login_saves_token_and_never_configures_the_password(self):
        self.controller.login("user", "secret")
        self.assertEqual(self.tokens, ["dG9rZW4="])
        configured = [
            body for call, body in zip(self.calls()[1:], self.service.bodies) if call == "/configuration"
        ]
        self.assertEqual(configured, [{"Rest": {"AccessToken": ""}}])
        self.assertEqual(self.service.bodies[-1]["Password"], "secret")

    def test_busy_is_retried_by_actions_but_reported_to_polls(self):
        self.service.busy = 1
        with self.assertRaises(Busy):
            self.controller.state()
        self.service.busy = 1
        self.controller.disconnect()
        self.assertEqual(self.calls()[-2:], ["/destroy", "/destroy"])

    def test_version(self):
        self.assertEqual(self.api.version(), "0.9.14")

    def test_missing_service(self):
        with self.assertRaisesRegex(ServiceUnavailable, "not running"):
            Api("/nonexistent/sock").state()


class PublicIpTest(unittest.TestCase):
    def lookup(self, replies):
        def urlopen(url, timeout):
            reply = replies[url]
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(reply)

        with mock.patch("urllib.request.urlopen", urlopen):
            return publicip.lookup(attempts=2, delay=0)

    def test_ipv4_only(self):
        replies = {"https://api.ipify.org": b"203.0.113.5", "https://api6.ipify.org": OSError()}
        self.assertEqual(self.lookup(replies), [("IPv4", "203.0.113.5")])

    def test_captive_portal_page_is_not_shown(self):
        page = b"<html>Please log in</html>"
        replies = {"https://api.ipify.org": page, "https://api6.ipify.org": page}
        self.assertEqual(self.lookup(replies), [])


class FilesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def test_server_list(self):
        def entry(name, host, **extra):
            return {"displayName": name, "hostname": f"{host}-v4.hideservers.net", **extra}

        data = [entry("Netherlands", "nl"), entry("Australia", "au", children=[entry("Sydney", "sydney")])]
        path = self.directory / "servers.json"
        path.write_text(json.dumps(data))
        tree = servers.load_cached(path)
        self.assertEqual([server.name for server in tree], ["Australia", "Netherlands"])
        self.assertEqual(
            servers.names_by_host(tree)["sydney.hideservers.net"], "Australia – Sydney"
        )
        path.write_text('{"error": "nope"}')
        self.assertEqual(servers.load_cached(path), [])

    def test_broken_settings_fall_back_to_kill_switch_on(self):
        path = self.directory / "settings.json"
        path.write_text("[not json")
        self.assertTrue(settings.load(path)["kill_switch"])


if __name__ == "__main__":
    unittest.main()
