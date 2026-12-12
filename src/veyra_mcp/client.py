"""HTTP client for Veyra's local control API (docs/LOCAL_CAPTURE_CONTROL.md in Veyra)."""
import json
import time
from pathlib import Path

import httpx

# Veyra allows a read every 250 ms and a write every 300 ms.
READ_GAP = 0.27
WRITE_GAP = 0.32
RATE_LIMIT_TRIES = 4


class VeyraError(Exception):
    """Veyra answered with an error."""

    def __init__(self, status, error, message=""):
        self.status = status
        self.error = error
        super().__init__(message or error)


class ControlOff(Exception):
    """Veyra is not running, or local control is turned off."""


class UnsupportedVeyra(Exception):
    """This Veyra does not have the route."""


class VeyraClient:
    def __init__(self, data_dir):
        self._file = Path(data_dir) / "control.json"
        self._http = httpx.Client(timeout=10, trust_env=False)
        self._connection = None
        self._last = {"GET": float("-inf"), "POST": float("-inf")}

    def get(self, route):
        return self._call("GET", route)

    def post(self, route, body=None):
        return self._call("POST", route, body or {})

    def _read_connection(self):
        try:
            content = json.loads(self._file.read_text(encoding="utf-8"))
            endpoint, token = httpx.URL(content["endpoint"]), content["token"]
        except (OSError, ValueError, KeyError, TypeError, httpx.InvalidURL):
            raise ControlOff("Veyra's control.json was not found or is not readable. Start Veyra and turn on "
                             "'Allow local tools to control Veyra' in its settings.") from None
        if endpoint.scheme != "http" or endpoint.host != "127.0.0.1" or endpoint.userinfo:
            raise ControlOff("control.json does not point to http://127.0.0.1, so it was not used.")
        return endpoint, token

    def _send(self, method, route, body):
        """One exchange. None if this connection is dead: Veyra is gone or the token is revoked."""
        endpoint, token = self._connection
        gap = READ_GAP if method == "GET" else WRITE_GAP
        for attempt in range(RATE_LIMIT_TRIES):
            time.sleep(max(0.0, self._last[method] + gap - time.monotonic()))
            try:
                reply = self._http.request(method, endpoint.join(route), json=body,
                                           headers={"Authorization": f"Bearer {token}"})
            except httpx.ConnectError:
                return None
            except httpx.HTTPError as error:
                # The request may have been carried out, so it is not sent again.
                raise VeyraError(0, "no_reply", f"Veyra did not answer {route}: {type(error).__name__}") from None
            finally:
                self._last[method] = time.monotonic()
            if reply.status_code != 429:
                break
        return None if reply.status_code == 403 else reply

    def _exchange(self, method, route, body):
        if self._connection is None:
            self._connection = self._read_connection()
        reply = self._send(method, route, body)
        if reply is None:
            # Veyra was restarted or control was switched off and on: there may be a new token.
            previous, self._connection = self._connection, None
            fresh = self._read_connection()
            if fresh != previous:
                self._connection = fresh
                reply = self._send(method, route, body)
        if reply is None:
            self._connection = None
            raise ControlOff("Veyra is not running, or its local control is off.")
        return reply

    def _call(self, method, route, body=None):
        reply = self._exchange(method, route, body)
        if reply.status_code == 404:
            # Veyra answers 404 both when control is off and for a route it does not have.
            if route != "state" and self._exchange("GET", "state", None).status_code == 200:
                raise UnsupportedVeyra(f"This Veyra has no control route '{route}'. A newer build is needed.")
            self._connection = None
            raise ControlOff("Local control is turned off in Veyra.")
        try:
            content = reply.json()
        except ValueError:
            raise VeyraError(reply.status_code, "bad_reply", "Veyra sent a reply that is not JSON.") from None
        if reply.status_code >= 400:
            raise VeyraError(reply.status_code, content.get("error", "unknown"), content.get("message", ""))
        return content
