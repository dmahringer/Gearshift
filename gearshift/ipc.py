"""Client side of the gearshiftd socket."""
from __future__ import annotations

import json
import socket
import threading

from .paths import SOCKET_PATH


class DaemonOffline(Exception):
    pass


class Client:
    def __init__(self, path: str = SOCKET_PATH):
        self.path = path
        self._sock = None
        self._file = None
        self._lock = threading.Lock()

    def _connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
        try:
            s.connect(self.path)
        except OSError as ex:
            raise DaemonOffline(str(ex)) from ex
        self._sock, self._file = s, s.makefile("rwb")

    def call(self, cmd: str, **args):
        with self._lock:
            for attempt in (0, 1):
                try:
                    if self._file is None:
                        self._connect()
                    self._file.write(json.dumps({"cmd": cmd, "args": args}).encode() + b"\n")
                    self._file.flush()
                    line = self._file.readline()
                    if not line:
                        raise OSError("closed")
                    resp = json.loads(line)
                    if isinstance(resp, dict) and "error" in resp and len(resp) == 1:
                        raise RuntimeError(resp["error"])
                    return resp
                except (OSError, ValueError) as ex:
                    self._file = self._sock = None
                    if attempt:
                        raise DaemonOffline(str(ex)) from ex
