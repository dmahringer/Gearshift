import threading

import pytest

from gearshift.appwatch import AppWatcher


def test_macos_watcher_processes_foreground_changes(monkeypatch):
    appkit = pytest.importorskip("AppKit")
    from Foundation import NSTimer

    class App:
        def __init__(self, bundle_id, name):
            self.bundle_id, self.name = bundle_id, name

        def bundleIdentifier(self):
            return self.bundle_id

        def localizedName(self):
            return self.name

        def activationPolicy(self):
            return appkit.NSApplicationActivationPolicyRegular

    finder = App("com.apple.finder", "Finder")
    gearshift = App("io.github.dmahringer.gearshift", "Gearshift")
    active = finder

    class Workspace:
        @classmethod
        def sharedWorkspace(cls):
            return cls()

        def frontmostApplication(self):
            return active

        def runningApplications(self):
            return [finder, gearshift]

    def switch_app(_timer):
        nonlocal active
        active = gearshift

    def on_change(bundle_id, name):
        events.append((bundle_id, name))
        if bundle_id == gearshift.bundle_id:
            shutdown.set()

    monkeypatch.setattr(appkit, "NSWorkspace", Workspace)
    events = []
    shutdown = threading.Event()
    switch = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.01, False, switch_app)
    timeout = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(1, False, lambda _timer: shutdown.set())
    try:
        watcher = AppWatcher(on_change)
        watcher.run_macos(shutdown)
    finally:
        switch.invalidate()
        timeout.invalidate()

    assert events == [(finder.bundle_id, finder.name), (gearshift.bundle_id, gearshift.name)]
    assert {window["class"] for window in watcher.windows()} == {finder.bundle_id, gearshift.bundle_id}
