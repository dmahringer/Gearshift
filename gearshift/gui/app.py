"""gearshift - the GUI."""
from __future__ import annotations

import getpass
import os
import sys
import time

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from ..paths import BUNDLED, LOG_PATH, WINDOWS
from . import pictures
from .mixer import MixerPage
from .pages import DevicePage, HomePage, ProfilesPage, label
from .store import Store
from .theme import QSS
from .widgets import icon

ICON_FILE = os.path.join(os.path.dirname(__file__), "gearshift.svg")


def app_icon() -> QIcon:
    """The installed theme icon if there is one, else the copy shipped with the package,
    so the window and tray never end up without an icon (issue #2)."""
    return QIcon.fromTheme("gearshift", QIcon(ICON_FILE))


def instance_key() -> str:
    user = os.getuid() if hasattr(os, "getuid") else getpass.getuser()
    return f"gearshift-gui-{user}" + ("-demo" if "--demo" in sys.argv else "")


def autostart() -> QSettings:
    """The user's list of programs to start at sign-in; the installer writes the same entry."""
    return QSettings(r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run", QSettings.NativeFormat)


def set_autostart(on: bool) -> None:
    if on:
        autostart().setValue("Gearshift", f'"{sys.executable}" --hidden')
    else:
        autostart().remove("Gearshift")


def quit_running() -> None:
    """Close the running Gearshift and wait for it to hand the devices back, so the installer
    can replace or remove the files."""
    sock = QLocalSocket()
    sock.connectToServer(instance_key())
    if sock.waitForConnected(300):
        sock.write(b"quit\n"); sock.flush(); sock.waitForBytesWritten(300)
        sock.waitForDisconnected(10000)
    if WINDOWS:
        from ..ipc import windows_service_running
        end = time.monotonic() + 10
        while windows_service_running() and time.monotonic() < end:
            time.sleep(0.1)
        time.sleep(0.5)             # the processes themselves are gone a moment later


class MainWindow(QMainWindow):
    def __init__(self, client):
        super().__init__()
        self.setWindowTitle("Gearshift")
        self.resize(1280, 800)
        self.store = Store(client)
        self.tray = None
        self._quitting = False
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        v = QVBoxLayout(root); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)

        top = QWidget(); top.setObjectName("topbar"); top.setFixedHeight(64)
        t = QHBoxLayout(top); t.setContentsMargins(18, 0, 18, 0)
        logo = QPushButton(); logo.setObjectName("railbtn"); logo.setIcon(icon("logo", size=30))
        logo.setIconSize(QSize(30, 30)); logo.clicked.connect(self.go_home); logo.setToolTip("Home")
        brand = label("GEARSHIFT", "h2"); brand.setStyleSheet("color:#E8E9EB; letter-spacing:4px;")
        self.profile_btn = QPushButton(); self.profile_btn.setObjectName("profile")
        self.profile_btn.setIcon(icon("chevron")); self.profile_btn.setLayoutDirection(Qt.RightToLeft)
        self.profile_btn.clicked.connect(self.go_profiles)
        self.sub = label("", "muted"); self.sub.setAlignment(Qt.AlignCenter)
        mid = QWidget(); ml = QVBoxLayout(mid); ml.setContentsMargins(0, 6, 0, 6); ml.setSpacing(0)
        ml.addWidget(self.profile_btn, 0, Qt.AlignCenter); ml.addWidget(self.sub)
        gear = QPushButton(); gear.setObjectName("railbtn"); gear.setIcon(icon("gear")); gear.setIconSize(QSize(24, 24))
        menu = QMenu(self)
        a = QAction("Rescan devices", self); a.triggered.connect(lambda: self.store.call("rescan")); menu.addAction(a)
        a = QAction("Follow active app", self); a.triggered.connect(self.follow_active); menu.addAction(a)
        self.settings = QSettings("gearshift", "gearshift")
        self.tray_action = QAction("Keep running in the tray when closed", self, checkable=True)
        self.tray_action.setChecked(self.settings.value("close_to_tray", True, type=bool))
        self.tray_action.toggled.connect(lambda on: self.settings.setValue("close_to_tray", on))
        menu.addSeparator(); menu.addAction(self.tray_action)
        if WINDOWS and getattr(sys, "frozen", False):
            a = QAction("Start with Windows", self, checkable=True)
            a.setChecked(bool(autostart().value("Gearshift")))
            a.toggled.connect(set_autostart)
            menu.addAction(a)
        a = QAction("Show real device pictures (downloads them)", self, checkable=True)
        a.setChecked(pictures.library().enabled)
        a.toggled.connect(self.set_pictures)
        menu.addAction(a); self.pictures_action = a
        gear.clicked.connect(lambda: menu.exec(gear.mapToGlobal(gear.rect().bottomLeft())))
        self.mixer_btn = QPushButton("  MIXER"); self.mixer_btn.setObjectName("flat"); self.mixer_btn.setCheckable(True)
        self.mixer_btn.setIcon(icon("audio", size=22)); self.mixer_btn.setIconSize(QSize(22, 22))
        self.mixer_btn.setToolTip("Game, Chat, Media, Aux and Mic channels for any headset")
        self.mixer_btn.clicked.connect(self.go_mixer)
        t.addWidget(logo); t.addWidget(brand); t.addStretch(1); t.addWidget(mid); t.addStretch(1)
        t.addWidget(self.mixer_btn); t.addWidget(gear)
        v.addWidget(top)

        self.banner = QLabel(f"Can't reach the Gearshift service. If this doesn't go away, restart Gearshift. "
                             f"Log: {LOG_PATH}" if BUNDLED else
                             "Can't reach the Gearshift service. See why with:  systemctl --user status gearshiftd   "
                             "(start it with:  systemctl --user enable --now gearshiftd)")
        self.banner.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.banner.setObjectName("offline"); self.banner.setAlignment(Qt.AlignCenter); self.banner.hide()
        v.addWidget(self.banner)

        self.errbar = QLabel(); self.errbar.setWordWrap(True); self.errbar.hide()
        self.errbar.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.errbar.setStyleSheet("background:#3A2F14; color:#FFD58A; padding:8px;")
        v.addWidget(self.errbar)

        # updated on disk while open (the tray keeps the window alive for days): offer a restart
        self.updbar = QWidget(); self.updbar.setStyleSheet("background:#14324A;")
        ul = QHBoxLayout(self.updbar); ul.setContentsMargins(12, 6, 12, 6)
        ul.addWidget(QLabel("Gearshift was updated. Restart the window to use the new version."), 1)
        restart = QPushButton("RESTART"); restart.setObjectName("primary"); restart.clicked.connect(self.restart)
        ul.addWidget(restart)
        self.updbar.hide()
        v.addWidget(self.updbar)
        from ..updates import UpdateWatch
        self.updates = UpdateWatch()
        self._upd_timer = QTimer(self, interval=10000)
        self._upd_timer.timeout.connect(self._check_update)
        self._upd_timer.start()
        self.stack = QStackedWidget(); v.addWidget(self.stack, 1)
        self.home = HomePage(self.store); self.device = DevicePage(self.store); self.profiles = ProfilesPage(self.store)
        self.mixer = MixerPage(self.store)
        for w in (self.home, self.device, self.profiles, self.mixer):
            self.stack.addWidget(w)
        self.stack.currentChanged.connect(
            lambda _i: self.mixer_btn.setChecked(self.stack.currentWidget() is self.mixer))
        self.home.open_device.connect(self.open_device)
        self.device.back.connect(self.go_home)
        self.profiles.back.connect(self.back_from_profiles)
        self._return_to = self.home

        self.store.offline_changed.connect(self.banner.setVisible)
        self.store.status_changed.connect(self.update_header)
        self.store.config_changed.connect(self.update_header)
        self.store.start()
        self._setup_tray()
        self.update_header()

    # ------------------------------------------------------------------ tray (issue #1)
    def _setup_tray(self):
        self.tray_action.setVisible(QSystemTrayIcon.isSystemTrayAvailable())
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return                           # no tray host (e.g. no bar running): plain window
        self.tray = QSystemTrayIcon(app_icon(), self)
        m = QMenu(self)
        self.tray_toggle = m.addAction("Hide Gearshift", self.toggle_window)
        m.addSeparator()
        self.tray_profile = m.addAction(""); self.tray_profile.setEnabled(False)
        m.addSeparator()
        m.addAction("Quit Gearshift", self.quit)
        m.aboutToShow.connect(self._refresh_tray_menu)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(self._tray_clicked)
        self.tray.show()

    def _refresh_tray_menu(self):
        self.tray_toggle.setText("Hide Gearshift" if self.isVisible() and not self.isMinimized()
                                 else "Show Gearshift")

    def _tray_clicked(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.toggle_window()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
            self.hide()
        else:
            self.bring_up()

    def bring_up(self):
        if not self.isVisible() and self.updates.changed():
            # opened from the tray or the launcher after an update: start the new version
            # instead of showing the old window (the 10 s check may not have run yet)
            self.restart(hidden=False)
            return
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    def _check_update(self):
        if self.updates.check():
            self.updbar.show()
            self._upd_timer.stop()
            if self.tray and not self.isVisible():
                self.restart()           # nothing open to lose: just come back as the new version

    def restart(self, hidden: bool | None = None):
        from ..updates import restart_self
        self.store.discard_pending()
        self.store._flush()              # keep an edit made in the last moment
        if hidden is None:
            hidden = bool(self.tray) and not self.isVisible()
        if self.tray:
            self.tray.hide()
        if hidden:
            restart_self(["--hidden"] if "--hidden" not in sys.argv else [])
        else:
            restart_self(drop=["--hidden"])      # started hidden (autostart), but now the window is wanted

    def quit(self):
        self._quitting = True
        if self.tray:
            self.tray.hide()
        QApplication.quit()

    def keeps_running_in_tray(self) -> bool:
        return bool(self.tray and self.tray.isVisible() and self.tray_action.isChecked())

    def closeEvent(self, ev):
        if not self._quitting and self.keeps_running_in_tray():
            ev.ignore()
            self.hide()
            if not self.settings.value("tray_hint_shown", False, type=bool):
                self.settings.setValue("tray_hint_shown", True)
                self.tray.showMessage("Gearshift is still running",
                                      "Open it again or quit it from the tray icon.", app_icon(), 4000)
            return
        if self.tray:
            self.tray.hide()
        ev.accept()
        QApplication.quit()

    def update_header(self):
        st = self.store.status
        errs = st.get("errors") or []
        self.errbar.setVisible(bool(errs) and not self.store.offline)
        if errs:
            self.errbar.setText("The service hit a problem (it keeps running): " + errs[-1] +
                                f"\nFull log:  {LOG_PATH or 'journalctl --user -u gearshiftd -n 50'}")
        editing = self.store.profile
        active = st.get("profile")
        self.profile_btn.setText(f"{editing.upper()}  ")
        win = st.get("window", {}).get("class") or "desktop"
        if self.store.edit_profile and self.store.edit_profile != active:
            self.sub.setText(f"editing · active: {active}")
        elif st.get("locked"):
            self.sub.setText("persistent profile")
        else:
            self.sub.setText(f"active · {win}")
        if self.tray:
            text = f"Profile: {active or editing}"
            self.tray.setToolTip(f"Gearshift\n{text}" + ("" if not self.store.offline else "\nservice not running"))
            self.tray_profile.setText(text)
        if self.stack.currentWidget() is self.device and self.device.uid:
            if not self.store.device(self.device.uid):
                self.go_home()

    def follow_active(self):
        self.store.edit_profile = None
        self.store.commit()
        if self.stack.currentWidget() is self.device:
            self.device.open(self.device.uid)

    def open_device(self, uid):
        self.device.open(uid)
        self.stack.setCurrentWidget(self.device)

    PICTURES_WARNING = (
        "The device pictures are Logitech's copyrighted G HUB artwork. They are not part of "
        "Gearshift and Gearshift has no license to them.\n\n"
        "If you switch this on, the window downloads the picture of each connected model from "
        "assets.openlogi.org, an unofficial mirror run by a third party. That server sees your "
        "IP address and which models you have.\n\n"
        "Whether you may download and use these pictures is your own responsibility. "
        "Switch them on anyway?")

    def set_pictures(self, on: bool) -> None:
        """Real device pictures are off until the user agrees to the warning."""
        if on and QMessageBox.warning(
                self, "Download device pictures?", self.PICTURES_WARNING,
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            self.pictures_action.blockSignals(True)
            self.pictures_action.setChecked(False)
            self.pictures_action.blockSignals(False)
            return
        self.settings.setValue("device_pictures", on)
        pictures.library().set_enabled(on)

    def go_home(self):
        self.stack.setCurrentWidget(self.home)

    def go_mixer(self):
        if self.stack.currentWidget() is self.mixer:
            self.go_home()
        else:
            self.stack.setCurrentWidget(self.mixer)
        self.mixer_btn.setChecked(self.stack.currentWidget() is self.mixer)

    def go_profiles(self):
        self._return_to = self.stack.currentWidget()
        self.profiles.refresh()
        self.stack.setCurrentWidget(self.profiles)

    def back_from_profiles(self):
        self.stack.setCurrentWidget(self._return_to)
        if self._return_to is self.device:
            self.device.open(self.device.uid)
        self.update_header()


def main(*, client_factory=None, on_quit=None):
    import argparse
    ap = argparse.ArgumentParser(prog="gearshift")
    ap.add_argument("--demo", action="store_true", help="run against fake devices (no daemon needed)")
    ap.add_argument("--hidden", action="store_true", help="start in the tray (e.g. for autostart)")
    ap.add_argument("--quit", action="store_true", help="close the running Gearshift")
    args, rest = ap.parse_known_args()
    if args.quit:
        return quit_running()
    if WINDOWS:                              # a taskbar button of its own, with our icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("dmahringer.Gearshift")
    app = QApplication([sys.argv[0]] + rest)
    app.setApplicationName("Gearshift")
    app.setDesktopFileName("gearshift")
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)     # closing may only hide to the tray
    app.setStyleSheet(QSS)
    # one window per user: launching again brings the running one back (e.g. from the tray)
    probe = QLocalSocket()
    probe.connectToServer(instance_key())
    if probe.waitForConnected(300):
        probe.write(b"show\n"); probe.flush(); probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        return
    QLocalServer.removeServer(instance_key())          # left over from a crash
    server = QLocalServer()
    server.listen(instance_key())
    if args.demo:
        from .demo import DemoClient
        client = DemoClient()
    else:
        from ..ipc import Client
        client = (client_factory or Client)()
    w = MainWindow(client)
    if on_quit is not None:
        app.aboutToQuit.connect(lambda: on_quit(w.store))

    def on_second_launch():
        conn = server.nextPendingConnection()
        if conn:
            conn.disconnected.connect(conn.deleteLater)
            if conn.bytesAvailable() or conn.waitForReadyRead(300):
                if bytes(conn.readAll()).startswith(b"quit"):
                    w.quit()
                    return
            w.bring_up()
    server.newConnection.connect(on_second_launch)
    if not (args.hidden and w.tray):
        w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
