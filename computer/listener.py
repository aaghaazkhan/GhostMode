from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
import ssl
import sys
from threading import BoundedSemaphore, Lock, Thread

from .camera_preview import CameraPreview
from .config import Settings
from .controller import Controller, PHONE_STATES

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/pixel-ghost-16x.png": ("pixel-ghost-16x.png", "image/png"),
    "/phone.mjs": ("phone.mjs", "text/javascript; charset=utf-8"),
    "/camera.mjs": ("camera.mjs", "text/javascript; charset=utf-8"),
    "/triggers.mjs": ("triggers.mjs", "text/javascript; charset=utf-8"),
    "/detector.mjs": ("detector.mjs", "text/javascript; charset=utf-8"),
}


class PhoneServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"
    request_queue_size = 16

    def __init__(self, settings: Settings, controller: Controller):
        self.controller = controller
        self.preview = CameraPreview()
        self.session = object()
        self.code = secrets.token_urlsafe(16)
        self.pairing_path = f"/{secrets.token_hex(2)}"
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_cert_chain(settings.certificate, settings.private_key)
        self._slots = BoundedSemaphore(16)
        self._connection_lock = Lock()
        self._connections: set[ssl.SSLSocket] = set()
        self._closing = False
        phone_dir = Path(__file__).resolve().parents[1] / "phone"
        self.assets = {url: ((phone_dir / name).read_bytes(), mime)
                       for url, (name, mime) in ASSETS.items()}
        super().__init__((settings.host, settings.port), PhoneHandler)
        self.host = f"{settings.hostname or settings.host}:{self.server_port}"
        self.url = f"https://{self.host}"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            with request:
                request.settimeout(6)
                with self.context.wrap_socket(request, server_side=True,
                                              do_handshake_on_connect=False) as secured:
                    with self._connection_lock:
                        if self._closing:
                            return
                        self._connections.add(secured)
                    try:
                        secured.do_handshake()
                        self.finish_request(secured, client_address)
                    finally:
                        with self._connection_lock:
                            self._connections.discard(secured)
        except OSError:
            # Disconnects, invalid handshakes and idle connections are routine.
            pass
        finally:
            self._slots.release()

    def server_close(self):
        with self._connection_lock:
            self._closing = True
            for connection in self._connections:
                try:
                    connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        super().server_close()


class PhoneHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: PhoneServer

    def log_message(self, format, *args):
        pass

    def _send(self, status: int, body: bytes, mime: str):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(self), microphone=()")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self'; img-src 'self'; connect-src 'self'; media-src 'self' blob:; "
                         "frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict):
        self._send(status, json.dumps(payload).encode(), "application/json")

    def _reject(self, status: int, error: str):
        # Close whenever a request might have an unread body.
        self.close_connection = True
        self._json(status, {"error": error})

    def handle_expect_100(self):
        self._reject(417, "expectation-failed")
        return False

    def _valid_origin(self) -> bool:
        origins = self.headers.get_all("Origin", [])
        return (self.headers.get_all("Host") == [self.server.host]
                and origins in ([], [self.server.url]))

    def do_GET(self):
        if not self._valid_origin():
            self._reject(403, "wrong-origin")
        elif "Content-Length" in self.headers or "Transfer-Encoding" in self.headers:
            self._reject(400, "unexpected-body")
        elif self.path in self.server.assets or self.path == self.server.pairing_path:
            data, mime = self.server.assets["/" if self.path == self.server.pairing_path else self.path]
            self._send(200, data, mime)
        else:
            self._reject(404, "not-found")

    def do_POST(self):
        lengths = self.headers.get_all("Content-Length", [])
        is_preview = self.path == "/api/preview"
        limit = 600_000 if is_preview else 128
        if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                or len(lengths[0]) > 6 or int(lengths[0]) > limit
                or "Transfer-Encoding" in self.headers):
            return self._reject(400, "invalid-body")
        # Consume a bounded body before replying so an early rejection is not
        # lost when the OS closes a socket with unread bytes.
        raw_body = self.rfile.read(int(lengths[0]))
        if not self._valid_origin():
            return self._reject(403, "wrong-origin")
        if self.path not in {"/api/heartbeat", "/api/trigger", "/api/preview"}:
            return self._reject(404, "not-found")
        auth = self.headers.get("Authorization", "").encode("latin-1")
        if not secrets.compare_digest(auth, f"Bearer {self.server.code}".encode()):
            return self._reject(401, "pairing-required")
        if is_preview:
            if (self.headers.get_content_type() != "image/png" or len(raw_body) < 33
                    or raw_body[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
                    or not all(1 <= int.from_bytes(raw_body[i:i+4], "big") <= 360 for i in (16, 20))):
                return self._reject(400, "invalid-preview")
            self.server.preview.accept(raw_body)
            return self._json(200, {})
        if self.headers.get_content_type() != "application/json":
            return self._reject(400, "invalid-body")
        try:
            body = json.loads(raw_body.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            return self._reject(400, "invalid-json")

        if not isinstance(body, dict) or len(body) != 1:
            return self._reject(400, "invalid-message")
        session = self.server.session
        controller = self.server.controller
        if self.path == "/api/heartbeat":
            state = body.get("state")
            if not isinstance(state, str) or state not in PHONE_STATES:
                return self._reject(400, "invalid-phone-state")
            response = controller.heartbeat(state, session)
            response.update(self.server.preview.settings())
        else:
            kind = body.get("kind")
            if kind not in ("test", "motion", "connection"):
                return self._reject(400, "invalid-trigger")
            if kind == "motion" and self.server.preview.settings()["editing_region"]:
                return self._json(200, {"result": "paused"})
            response = controller.trigger(f"phone {kind}", session=session)
            # Keep window titles and desktop error messages on the computer.
            response = {"result": response["result"]}
        self._json(200, response)


class Listener:
    def __init__(self, settings: Settings, controller: Controller):
        self.server = PhoneServer(settings, controller)
        self._thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._started = False

    def start(self, *, mode: str = "running"):
        self.server.controller.set_mode(mode, self.server.session)
        self._thread.start()
        self._started = True

    def stop(self):
        if not self._started:
            return
        self.server.controller.set_mode("stopped")
        self.server.shutdown()
        self.server.server_close()
        self._thread.join()
        self._started = False
