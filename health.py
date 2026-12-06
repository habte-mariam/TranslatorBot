import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from config import PORT

logger = logging.getLogger("LanguageAssistant.Health")

SERVICE_NAME = "AI Language Assistant"
SERVICE_VERSION = "2.1"
HEALTH_PATHS = ("/", "/health")


class HealthHandler(BaseHTTPRequestHandler):
    server_version = "LanguageAssistantHealth"

    def _is_health_path(self) -> bool:
        return self.path.split("?", 1)[0] in HEALTH_PATHS

    def _send_health(self, include_body: bool) -> None:
        if not self._is_health_path():
            self.send_error(404)
            return

        body = json.dumps({
            "status": "ok",
            "service": SERVICE_NAME,
            "version": SERVICE_VERSION,
            "timestamp": int(time.time()),
        }).encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if include_body:
            self.wfile.write(body)

    def do_GET(self) -> None:
        self._send_health(include_body=True)

    def do_HEAD(self) -> None:
        self._send_health(include_body=False)

    def log_message(self, format: str, *args: object) -> None:
        return


def start_health_server(host: str = "0.0.0.0", port: int = PORT) -> ThreadingHTTPServer | None:
    """Start the health endpoint in a background thread.

    Returns the server so the caller can stop it with shutdown() and server_close().
    Returns None if the port cannot be bound, so a busy port does not stop the bot.
    """
    try:
        server = ThreadingHTTPServer((host, port), HealthHandler)
    except OSError as error:
        logger.error("Health server could not bind to %s:%s: %s", host, port, error)
        return None

    thread = threading.Thread(target=server.serve_forever, name="health-server", daemon=True)
    thread.start()
    logger.info("Health server running on %s:%s", host, port)
    return server