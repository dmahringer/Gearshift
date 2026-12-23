"""Which app is in front on Windows. Apps go by their .exe name, e.g. cs2.exe."""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes as w

ENUMPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(w.BOOL, w.HWND, w.LPARAM)
STORE_APP_HOST = "applicationframehost.exe"      # owns the windows of Microsoft Store apps
_libs = None


def _api():
    global _libs
    if _libs is None:
        u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        for lib, name, res, args in (
                (u, "GetForegroundWindow", w.HWND, []),
                (u, "GetWindowThreadProcessId", w.DWORD, [w.HWND, ctypes.POINTER(w.DWORD)]),
                (u, "GetWindowTextW", ctypes.c_int, [w.HWND, w.LPWSTR, ctypes.c_int]),
                (u, "IsWindowVisible", w.BOOL, [w.HWND]),
                (u, "EnumWindows", w.BOOL, [ENUMPROC, w.LPARAM]),
                (u, "EnumChildWindows", w.BOOL, [w.HWND, ENUMPROC, w.LPARAM]),
                (k, "OpenProcess", w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
                (k, "QueryFullProcessImageNameW", w.BOOL, [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]),
                (k, "CloseHandle", w.BOOL, [w.HANDLE])):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = res, args
        _libs = u, k
    return _libs


def _pid(hwnd) -> int:
    pid = w.DWORD()
    _api()[0].GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def exe_name(pid: int) -> str:
    k = _api()[1]
    h = k.OpenProcess(0x1000, False, pid)        # QUERY_LIMITED_INFORMATION: elevated ones too
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        ok = k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value.replace("\\", "/")).lower() if ok else ""
    finally:
        k.CloseHandle(h)


def describe(hwnd) -> dict:
    u = _api()[0]
    pid = _pid(hwnd)
    exe = exe_name(pid)
    if exe == STORE_APP_HOST:                    # the app itself is a child window
        found = []

        def child(c, _):
            if _pid(c) != pid:
                found.append(_pid(c))
            return not found
        u.EnumChildWindows(hwnd, ENUMPROC(child), 0)
        if found:
            exe = exe_name(found[0])
    title = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(hwnd, title, 512)
    return {"class": exe, "title": title.value}


class WindowsBackend:
    name = "windows"

    @staticmethod
    def available() -> bool:
        return True

    def windows(self) -> list[dict]:
        u, found = _api()[0], []

        def each(hwnd, _):
            if u.IsWindowVisible(hwnd):
                info = describe(hwnd)
                if info["class"] and info["title"]:
                    found.append(info)
            return True
        u.EnumWindows(ENUMPROC(each), 0)
        return found

    def run(self, emit) -> None:
        while True:
            hwnd = _api()[0].GetForegroundWindow()
            if hwnd:                             # none for a moment while the focus moves
                info = describe(hwnd)
                emit(info["class"], info["title"])
            time.sleep(0.25)
