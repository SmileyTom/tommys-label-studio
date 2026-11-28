"""TCP RAW (port 9100) transport."""
from __future__ import annotations

import socket
import sys

IP_BOUND_IF = 25  # macOS only: bind socket to an interface


class TransportError(Exception):
    pass


def _socket(bind_interface: str | None) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if bind_interface:
        if sys.platform == "darwin":
            s.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, socket.if_nametoindex(bind_interface))
        elif hasattr(socket, "SO_BINDTODEVICE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, bind_interface.encode())
    return s


def check_port(host: str, port: int = 9100, timeout: float = 2.0, bind_interface: str | None = None) -> bool:
    s = _socket(bind_interface)
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


class Connection:
    """A RAW print connection that stays open until the job has been printed.

    Closing right after `sendall` truncates jobs larger than the printer's receive buffer when the
    connection is proxied (Docker Desktop): the printer only accepts more data while it prints, and a
    closed client socket makes the proxy drop what is still buffered -> "communication error".
    Anything the printer sends back meanwhile is drained.
    """

    def __init__(self, host: str, port: int = 9100, timeout: float = 120.0, bind_interface: str | None = None):
        self.host, self.port, self.timeout, self.bind_interface = host, port, timeout, bind_interface
        self.received = bytearray()
        self._s: socket.socket | None = None

    def __enter__(self) -> "Connection":
        s = _socket(self.bind_interface)
        s.settimeout(10.0)
        try:
            s.connect((self.host, self.port))
        except socket.timeout:
            s.close()
            raise TransportError(f"Zeitüberschreitung beim Verbinden mit {self.host}:{self.port} – ist der Drucker eingeschaltet?")
        except OSError as e:
            s.close()
            raise TransportError(f"Verbindung zu {self.host}:{self.port} fehlgeschlagen: {e.strerror or e}")
        self._s = s
        return self

    def send(self, data: bytes) -> None:
        assert self._s
        self._s.settimeout(self.timeout)       # the printer may accept data only while it prints
        try:
            self._s.sendall(data)
        except socket.timeout:
            raise TransportError("Drucker nimmt keine Daten mehr an (Zeitüberschreitung)")
        except OSError as e:
            raise TransportError(f"Übertragung abgebrochen: {e.strerror or e}")

    def drain(self) -> None:
        """Read whatever the printer sent, without blocking."""
        if not self._s:
            return
        self._s.settimeout(0.0)
        try:
            while True:
                chunk = self._s.recv(4096)
                if not chunk:
                    break
                self.received += chunk
        except (BlockingIOError, socket.timeout, InterruptedError):
            pass
        except OSError:
            pass

    def __exit__(self, *exc) -> None:
        if self._s:
            self.drain()
            try:
                self._s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._s.close()
            self._s = None


def send(host: str, data: bytes, port: int = 9100, timeout: float = 10.0,
         bind_interface: str | None = None) -> None:
    s = _socket(bind_interface)
    s.settimeout(timeout)
    try:
        try:
            s.connect((host, port))
        except socket.timeout:
            raise TransportError(f"Zeitüberschreitung beim Verbinden mit {host}:{port} – ist der Drucker eingeschaltet?")
        except OSError as e:
            raise TransportError(f"Verbindung zu {host}:{port} fehlgeschlagen: {e.strerror or e}")
        try:
            s.sendall(data)
            s.shutdown(socket.SHUT_WR)
        except OSError as e:
            raise TransportError(f"Übertragung abgebrochen: {e.strerror or e}")
    finally:
        s.close()
