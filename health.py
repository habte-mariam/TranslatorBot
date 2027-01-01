import json
import logging
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from config import PORT

logger = logging.getLogger("LanguageAssistant.Health")

SERVICE_NAME = "AI Language Assistant"
SERVICE_VERSION = "2.1"
HEALTH_PATHS = ("/", "/health")

DEFAULT_KEEP_ALIVE_INTERVAL = 600
MIN_KEEP_ALIVE_INTERVAL = 60
KEEP_ALIVE_STARTUP_DELAY = 30
KEEP_ALIVE_TIMEOUT = 10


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


class _HealthServer(ThreadingHTTPServer):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._stop_event = threading.Event()

    def shutdown(self) -> None:
        self._stop_event.set()
        super().shutdown()

    def server_close(self) -> None:
        self._stop_event.set()
        super().server_close()


def _get_keep_alive_url() -> str | None:
    raw_url = (os.getenv("KEEP_ALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip()
    if not raw_url:
        return None
    ping_url = raw_url.rstrip("/")
    if not ping_url.endswith("/health"):
        ping_url = f"{ping_url}/health"
    return ping_url


def _get_keep_alive_interval() -> int:
    raw_interval = os.getenv("KEEP_ALIVE_INTERVAL", "").strip()
    if not raw_interval:
        return DEFAULT_KEEP_ALIVE_INTERVAL
    try:
        interval = int(raw_interval)
    except ValueError:
        logger.warning(
            "Invalid KEEP_ALIVE_INTERVAL=%r; defaulting to %ss",
            raw_interval,
            DEFAULT_KEEP_ALIVE_INTERVAL,
        )
        return DEFAULT_KEEP_ALIVE_INTERVAL
    return max(MIN_KEEP_ALIVE_INTERVAL, interval)


def _keep_alive_loop(url: str, interval: int, stop_event: threading.Event) -> None:
    if stop_event.wait(KEEP_ALIVE_STARTUP_DELAY):
        return

    while not stop_event.is_set():
        try:
            request = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(request, timeout=KEEP_ALIVE_TIMEOUT) as response:
                status = getattr(response, "status", None) or response.getcode()
                logger.debug("Keep-alive ping succeeded: %s -> HTTP %s", url, status)
        except Exception as error:
            logger.warning("Keep-alive ping failed for %s: %s", url, error)

        if stop_event.wait(interval):
            return


def start_health_server(host: str = "0.0.0.0", port: int = PORT) -> ThreadingHTTPServer | None:
    """Start the health endpoint in a background thread.

    Returns the server so the caller can stop it with shutdown() and server_close().
    Returns None if the port cannot be bound, so a busy port does not stop the bot.
    """
    try:
        server = _HealthServer((host, port), HealthHandler)
    except OSError as error:
        logger.error("Health server could not bind to %s:%s: %s", host, port, error)
        return None

    thread = threading.Thread(target=server.serve_forever, name="health-server", daemon=True)
    thread.start()
    logger.info("Health server running on %s:%s", host, port)

    keep_alive_url = _get_keep_alive_url()
    if keep_alive_url:
        interval = _get_keep_alive_interval()
        keep_alive_thread = threading.Thread(
            target=_keep_alive_loop,
            args=(keep_alive_url, interval, server._stop_event),
            name="health-keep-alive",
            daemon=True,
        )
        keep_alive_thread.start()
        logger.info("Keep-alive self-ping enabled for %s every %ss", keep_alive_url, interval)

    return server
