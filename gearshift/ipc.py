"""Client side of the gearshiftd socket."""
from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import threading

from .paths import SOCKET_PATH, WINDOWS


class DaemonOffline(Exception):
    pass


# ---------------------------------------------------------------------- Windows
# Python has no unix sockets there, so the service listens on a port of this computer only.
# Any program could connect to that, and assignments can run commands: so the service writes
# a random token next to the port into the user's own folder, and hangs up on whoever doesn't
# send it first.
def windows_listen(path: str):
    """Returns (listening socket, token, lock file). One service per user."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lock = _lock(path)
    if lock is None:
        raise RuntimeError("The Gearshift service is already running")
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    token = secrets.token_hex(32)
    tmp = path + ".new"
    with open(tmp, "w", encoding="ascii") as f:
        json.dump({"port": srv.getsockname()[1], "token": token}, f)
    os.replace(tmp, path)
    return srv, token, lock


def windows_unlisten(path: str, lock) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
    lock.close()


def windows_connect(path: str) -> socket.socket:
    with open(path, encoding="ascii") as f:
        info = json.load(f)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.settimeout(0.5)          # a dead port takes Windows two seconds to give up on
        s.connect(("127.0.0.1", int(info["port"])))
        s.settimeout(5)
        s.sendall(info["token"].encode("ascii") + b"\n")
    except BaseException:
        s.close()
        raise
    return s


def token_ok(conn: socket.socket, f, token: str) -> bool:
    try:
        conn.settimeout(5)
        ok = hmac.compare_digest(f.readline(200).strip(), token.encode("ascii"))
        conn.settimeout(None)
        return ok
    except OSError:
        return False


def _lock(path: str):
    """The service's lock file, or None while another process holds it."""
    import msvcrt
    f = open(path + ".lock", "a")
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        return None
    return f


def windows_service_running(path: str = SOCKET_PATH) -> bool:
    if not os.path.isdir(os.path.dirname(path)):
        return False
    f = _lock(path)
    if f is None:
        return True
    f.close()
    return False


class Client:
    def __init__(self, path: str = SOCKET_PATH):
        self.path = path
        self._sock = None
        self._file = None
        self._lock = threading.Lock()

    def _connect(self):
        try:
            if WINDOWS:
                s = windows_connect(self.path)
            else:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(5)
                s.connect(self.path)
        except (OSError, ValueError, KeyError) as ex:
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
