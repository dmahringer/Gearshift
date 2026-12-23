import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture(autouse=True)
def linux_input(request, monkeypatch):
    """Most tests describe devices behind evdev. Let them do so on Windows too, where they
    still check the device code; tests/test_windows.py covers the Windows side."""
    if sys.platform != "win32" or request.module.__name__.endswith("test_windows"):
        return
    from gearshift import daemon
    from gearshift.hidpp import manager
    monkeypatch.setattr(daemon, "WINDOWS", False)
    monkeypatch.setattr(manager, "WINDOWS", False)
    if "PySide6" in sys.modules:
        from gearshift.gui import widgets
        monkeypatch.setattr(widgets, "WINDOWS", False)
