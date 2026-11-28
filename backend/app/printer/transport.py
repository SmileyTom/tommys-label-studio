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
