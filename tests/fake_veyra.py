"""A loopback HTTP server with the reply format of Veyra's docs/LOCAL_CAPTURE_CONTROL.md."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeVeyra:
    def __init__(self, data_dir, token="token-1"):
        self.data_dir = data_dir
        self.token = token
        self.gets = {"/control/state": {"recording": False}}
        self.posts = {}      # path -> (status, reply)
        self.queued = []     # (status, reply) sent before anything else, after the credential check
        self.requests = []   # (method, path, body) that passed the credential check
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _handle(self, method):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if fake.token is None:
                    return self._reply(404, {"ok": False, "error": "not found"})
                if self.headers.get("Authorization") != f"Bearer {fake.token}":
                    return self._reply(403, {"ok": False, "error": "control token required"})
                fake.requests.append((method, self.path, json.loads(raw) if raw else None))
                if fake.queued:
                    return self._reply(*fake.queued.pop(0))
                if method == "GET" and self.path in fake.gets:
                    reply = fake.gets[self.path]
                    return self._reply(200, {"ok": True, **(reply() if callable(reply) else reply)})
                if method == "POST" and self.path in fake.posts:
                    reply = fake.posts[self.path]
                    return self._reply(*(reply(json.loads(raw or b"{}")) if callable(reply) else reply))
                return self._reply(404, {"ok": False, "error": "not found"})

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.write_control_file()

    def write_control_file(self, **changes):
        content = {"endpoint": f"http://127.0.0.1:{self.server.server_port}/control/", "token": self.token,
                   "pid": 1, "started": "1", "version": 1, **changes}
        (self.data_dir / "control.json").write_text(json.dumps(content), encoding="utf-8")

    def restart(self, token):
        self.token = token
        self.write_control_file()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
