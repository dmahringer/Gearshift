"""Entrypoint for the macOS and Windows apps, which contain both window and service."""
import logging
import os
import subprocess
import sys

from gearshift.paths import BUNDLED


def _start_service():
    from gearshift.paths import LOG_PATH

    args = ["--service"] if getattr(sys, "frozen", False) else ["-m", "gearshift.daemon"]
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        full = os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 1 << 20
        with open(LOG_PATH, "wb" if full else "ab") as log:       # nothing else rotates it
            return subprocess.Popen([sys.executable, *args, "--managed"], stdin=subprocess.PIPE,
                                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        logging.getLogger(__name__).exception("Could not start the Gearshift service")
        return None


def main():
    if sys.argv[1:2] == ["--service"]:
        from gearshift.daemon import main as daemon_main
        del sys.argv[1]
        return daemon_main()

    from gearshift.gui.app import main as gui_main

    if not BUNDLED:
        return gui_main()

    from gearshift.ipc import Client

    service = None

    def connect():
        nonlocal service
        service = _start_service()
        return Client()

    def save_pending(store):
        if service is not None and store._save.isActive():
            store.discard_pending()
            store._flush()

    try:
        return gui_main(client_factory=connect, on_quit=save_pending)
    finally:
        if service is not None:
            service.stdin.close()


if __name__ == "__main__":
    main()
