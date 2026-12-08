"""Interfaz web de Jarvis.

Sirve ``index.html`` desde un servidor HTTP local y mantiene sincronizado el
estado del asistente (inactivo / escuchando / hablando) mediante Server-Sent
Events. La ventana se abre con Edge en modo aplicación, sin barra de
direcciones, para que se comporte como una interfaz nativa.

No usa dependencias externas: solo la biblioteca estándar.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

STATE_IDLE = 0
STATE_LISTENING = 1
STATE_SPEAKING = 2

_DEFAULT_EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

logger = logging.getLogger(__name__)


class _StateHub:
    """Distribuye el estado actual a todos los clientes SSE conectados."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: set[queue.Queue[str]] = set()
        self._latest: Dict[str, Any] = {
            "state": STATE_IDLE,
            "level": 0.0,
            "text": "",
        }

    def subscribe(self) -> queue.Queue[str]:
        client: queue.Queue[str] = queue.Queue(maxsize=120)
        with self._lock:
            self._subscribers.add(client)
        client.put_nowait(json.dumps(self._latest, separators=(",", ":")))
        return client

    def unsubscribe(self, client: queue.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard(client)

    def publish(self, **changes: Any) -> None:
        with self._lock:
            self._latest.update(changes)
            payload = json.dumps(self._latest, separators=(",", ":"))
            dead = []
            for client in self._subscribers:
                try:
                    client.put_nowait(payload)
                except queue.Full:
                    dead.append(client)
            for client in dead:
                self._subscribers.discard(client)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._latest)


class _JarvisHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, hub: _StateHub, html_path: Path) -> None:
        super().__init__(address, handler)
        self.hub = hub
        self.html_path = html_path
        self.stopping = threading.Event()

    def handle_error(self, request, client_address) -> None:
        """Silenciar desconexiones normales del navegador."""
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, OSError)):
            return
        super().handle_error(request, client_address)


class _JarvisHandler(BaseHTTPRequestHandler):
    server_version = "JarvisUI/1.0"
    protocol_version = "HTTP/1.1"

    # Silenciar el log de peticiones en consola.
    def log_message(self, *args) -> None:  # noqa: D401 - firma de la stdlib
        pass

    def do_GET(self) -> None:  # noqa: N802 - firma de la stdlib
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._serve_html()
        elif path == "/events":
            self._serve_events()
        elif path == "/state":
            self._serve_state()
        elif path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_error(404, "Not found")

    def _serve_html(self) -> None:
        server: _JarvisHTTPServer = self.server  # type: ignore[assignment]
        try:
            body = server.html_path.read_bytes()
        except OSError as exc:
            logger.error("No se pudo leer %s: %s", server.html_path, exc)
            self.send_error(500, "No se pudo cargar la interfaz")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.end_headers()
        self.wfile.write(body)

    def _serve_state(self) -> None:
        server: _JarvisHTTPServer = self.server  # type: ignore[assignment]
        body = json.dumps(server.hub.snapshot(), separators=(",", ":")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_events(self) -> None:
        server: _JarvisHTTPServer = self.server  # type: ignore[assignment]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        client = server.hub.subscribe()
        try:
            while not server.stopping.is_set():
                try:
                    payload = client.get(timeout=1.0)
                except queue.Empty:
                    # Comentario de keep-alive para mantener viva la conexión.
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            server.hub.unsubscribe(client)


class WebInterface:
    """Ventana web de Jarvis servida en localhost y controlada por SSE."""

    def __init__(self, config: Optional[Dict[str, Any]] = None, project_dir: Optional[Path] = None) -> None:
        self.config = config or {}
        ui_cfg = self.config.get("ui", {}) or {}
        self.width = int(ui_cfg.get("width", 1100))
        self.height = int(ui_cfg.get("height", 760))

        self.project_dir = Path(project_dir) if project_dir else Path(__file__).resolve().parent.parent
        self.html_path = self.project_dir / "graphics" / "index.html"
        self.logger = logging.getLogger(__name__)

        edge_cfg = str((self.config.get("apps", {}) or {}).get("edge", "") or "")
        self.edge_path = Path(os.path.expandvars(edge_cfg)) if edge_cfg else Path(_DEFAULT_EDGE)

        self.hub = _StateHub()
        self._server: Optional[_JarvisHTTPServer] = None
        self._server_thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._profile_dir: Optional[str] = None
        self._stopping = threading.Event()
        self._started_at = 0.0
        self._last_level = -1.0
        self._last_level_at = 0.0
        self.url = ""

    # ------------------------------------------------------------------
    # Disponibilidad
    # ------------------------------------------------------------------
    @classmethod
    def is_available(cls, config: Optional[Dict[str, Any]] = None) -> bool:
        config = config or {}
        edge_cfg = str((config.get("apps", {}) or {}).get("edge", "") or "")
        edge_path = Path(os.path.expandvars(edge_cfg)) if edge_cfg else Path(_DEFAULT_EDGE)
        return edge_path.is_file()

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    def start(self) -> None:
        self.logger.info("Iniciando WebInterface...")
        self.logger.info("html_path: %s (existe: %s)", self.html_path, self.html_path.is_file())
        self.logger.info("edge_path: %s (existe: %s)", self.edge_path, self.edge_path.is_file())
        
        if not self.html_path.is_file():
            raise FileNotFoundError(f"No existe la interfaz: {self.html_path}")
        if not self.edge_path.is_file():
            raise FileNotFoundError(f"No se encontró Edge: {self.edge_path}")

        self._server = _JarvisHTTPServer(("127.0.0.1", 0), _JarvisHandler, self.hub, self.html_path)
        port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{port}/"
        self._server_thread = threading.Thread(
            target=self._server.serve_forever,
            name="jarvis-web-ui",
            daemon=True,
        )
        self._server_thread.start()

        self._profile_dir = tempfile.mkdtemp(prefix="jarvis-edge-profile-")
        self._started_at = time.time()
        try:
            self._launch_browser()
        except Exception:
            self.close()
            raise
        self.logger.info("Interfaz web disponible en %s", self.url)

    def _launch_browser(self) -> None:
        args = [
            str(self.edge_path),
            f"--app={self.url}",
            f"--user-data-dir={self._profile_dir}",
            f"--window-size={self.width},{self.height}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-features=Translate,msEdgeSidebarV2",
        ]
        self._proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )

    def wait(self) -> None:
        """Bloquea hasta que el usuario cierre la ventana de la interfaz."""
        if self._proc is None:
            return
        try:
            self._proc.wait()
        except Exception:
            pass

        # Si Edge delegó la ventana en otra instancia y el proceso terminó de
        # inmediato, mantenemos Jarvis vivo hasta que se solicite el cierre.
        # Aumentamos el tiempo a 10 segundos para dar tiempo a que Edge arranque
        if not self._stopping.is_set() and (time.time() - self._started_at) < 10.0:
            logger.warning("Edge terminó de inmediato; la ventana puede seguir abierta")
            while not self._stopping.wait(0.5):
                pass

    def close(self) -> None:
        if self._stopping.is_set():
            return
        self._stopping.set()

        if self._server is not None:
            self._server.stopping.set()

        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass

        if self._server is not None:
            try:
                self._server.shutdown()
            except Exception:
                pass
            try:
                self._server.server_close()
            except Exception:
                pass

        if self._server_thread is not None:
            self._server_thread.join(timeout=2.0)
            self._server_thread = None

        if self._profile_dir:
            shutil.rmtree(self._profile_dir, ignore_errors=True)
            self._profile_dir = None

        logger.info("Interfaz web cerrada")

    # ------------------------------------------------------------------
    # Estado
    # ------------------------------------------------------------------
    def set_state(self, state: int, text: str = "") -> None:
        try:
            self.hub.publish(state=int(state), text=text)
        except Exception:
            pass

    def set_level(self, level: float) -> None:
        """Publica el nivel de audio (0..1) con límite de ~20 Hz."""
        try:
            value = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            return
        now = time.time()
        if now - self._last_level_at < 0.05:
            return
        if abs(value - self._last_level) < 0.01:
            return
        self._last_level = value
        self._last_level_at = now
        try:
            self.hub.publish(level=value)
        except Exception:
            pass
