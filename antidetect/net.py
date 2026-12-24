"""Local server address helpers shared by run.py and desktop.py."""
from __future__ import annotations

import os
import socket


def choose_port(host: str, preferred: int) -> int:
    """Return the preferred port if free, otherwise an OS-assigned free one.

    A leftover instance holding the default port must never leave the window or tab
    connected to that stale server.
    """
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    for port in (preferred, 0):
        with socket.socket(family, socket.SOCK_STREAM) as s:
            if os.name == "posix":
                # Connections in TIME_WAIT from the previous run don't block uvicorn,
                # so they must not push a quick restart onto a random port either.
                # (On Windows this option would allow stealing a port in use.)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
            except OSError:
                if port == 0:
                    raise
                continue
            return s.getsockname()[1]
    raise AssertionError("unreachable")


def client_host(host: str) -> str:
    """The address to connect to for a server bound to `host` (wildcards aren't one)."""
    return {"": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)


def base_url(host: str, port: int) -> str:
    host = client_host(host)
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
