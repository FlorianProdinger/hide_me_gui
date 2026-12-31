"""Order of service calls for connecting, switching and disconnecting.

All methods block, so call them from a worker thread.
"""

import subprocess
import time

from .api import ApiError, Busy

TOKEN_HOST = "free.hideservers.net"
SAVE_TOKEN = "/usr/local/libexec/hideme-gui/save-token"


class NeedLogin(ApiError):
    pass


def save_token(token):
    """Hand the token to the root helper, which stores it for the service."""
    result = subprocess.run(
        ["pkexec", SAVE_TOKEN], input=token, text=True, capture_output=True, check=False
    )
    if result.returncode != 0:
        raise ApiError(result.stderr.strip() or "Saving the login token was cancelled.")


class Controller:
    def __init__(self, api, token_saver=save_token):
        self.api = api
        self._save_token = token_saver
        self._expect_clean = False

    def _retry_busy(self, call, attempts=5):
        for _ in range(attempts - 1):
            try:
                return call()
            except Busy:
                time.sleep(0.5)
        return call()

    def state(self):
        state = self.api.state()
        # A reconnect that was pending when the user disconnected can leave
        # the service "routed" again, so clean up once more.
        if self._expect_clean and state["code"] == "routed":
            state = self.api.destroy()
        return state

    def connect(self, host, kill_switch):
        self._expect_clean = False
        code = self._retry_busy(self.api.state)["code"]
        switching = code != "clean"
        if code not in ("clean", "routed"):
            self._retry_busy(self.api.disconnect)
        # The kill switch can only be changed while nothing is set up.
        self._retry_busy(
            lambda: self.api.configure(host=host, kill_switch=None if switching else kill_switch)
        )
        try:
            return self._retry_busy(self.api.connect)
        except ApiError as error:
            # A failed switch stays blocked so that nothing leaks.
            if not (switching and kill_switch):
                self.disconnect()
            if "no Access-Token" in str(error):
                raise NeedLogin("Please log in first.") from None
            if "HTTP status 401" in str(error):
                raise NeedLogin("The saved login was rejected. Please log in again.") from None
            raise

    def disconnect(self):
        """Disconnect and restore normal internet access."""
        state = self._retry_busy(self.api.destroy)
        self._expect_clean = True
        return state

    def _forget_cached_token(self):
        self.disconnect()
        self._retry_busy(lambda: self.api.configure(clear_token=True))

    def login(self, username, password):
        self._forget_cached_token()
        try:
            token = self._retry_busy(lambda: self.api.request_token(TOKEN_HOST, username, password))
        except ApiError as error:
            if "HTTP status 401" in str(error):
                raise ApiError("Wrong username or password.") from None
            raise
        self._save_token(token)

    def logout(self):
        self._forget_cached_token()
        self._retry_busy(self.api.delete_token)
