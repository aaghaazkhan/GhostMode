import ctypes
from ctypes import wintypes as wt
from pathlib import Path
import time

import psutil

from .base import Window, app_name, run_command

DWMWA_CLOAKED = 14
SW_RESTORE = 9
VK_ALT = 0x12
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 2
ULONG_PTR = wt.WPARAM


class MouseInput(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KeyboardInput(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HardwareInput(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class InputValue(ctypes.Union):
    _fields_ = [("mouse", MouseInput), ("keyboard", KeyboardInput), ("hardware", HardwareInput)]


class Input(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("value", InputValue)]


class WindowsBackend:
    def __init__(self):
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        self.enum_callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        signatures = {
            "EnumWindows": (wt.BOOL, self.enum_callback, wt.LPARAM),
            "IsWindowVisible": (wt.BOOL, wt.HWND),
            "GetWindowTextLengthW": (ctypes.c_int, wt.HWND),
            "GetWindowTextW": (ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int),
            "GetWindowThreadProcessId": (wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD)),
            "IsIconic": (wt.BOOL, wt.HWND),
            "ShowWindowAsync": (wt.BOOL, wt.HWND, ctypes.c_int),
            "SetForegroundWindow": (wt.BOOL, wt.HWND),
            "GetForegroundWindow": (wt.HWND,),
            "GetShellWindow": (wt.HWND,),
            "GetAsyncKeyState": (ctypes.c_short, ctypes.c_int),
            "SendInput": (wt.UINT, wt.UINT, ctypes.POINTER(Input), ctypes.c_int),
        }
        for name, (restype, *argtypes) in signatures.items():
            function = getattr(self.user, name)
            function.restype = restype
            function.argtypes = argtypes
        self.dwm.DwmGetWindowAttribute.argtypes = [
            wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD,
        ]
        self.dwm.DwmGetWindowAttribute.restype = ctypes.c_long

    def _retry_foreground(self, hwnd: int):
        # Windows permits a new foreground request after an Alt press. Retry
        # only when the first request was denied and no modifier is held.
        modifiers_and_mouse = (0x10, 0x11, VK_ALT, 0x5B, 0x5C, 0x01, 0x02, 0x04)
        if not self.user.GetForegroundWindow() or any(
            self.user.GetAsyncKeyState(key) & 0x8000 for key in modifiers_and_mouse
        ):
            return
        down = Input(INPUT_KEYBOARD, InputValue(keyboard=KeyboardInput(wVk=VK_ALT)))
        up = Input(INPUT_KEYBOARD, InputValue(keyboard=KeyboardInput(wVk=VK_ALT, dwFlags=KEYEVENTF_KEYUP)))
        events = (Input * 2)(down, up)
        sent = self.user.SendInput(len(events), events, ctypes.sizeof(Input))
        if sent == 1:
            self.user.SendInput(1, ctypes.byref(up), ctypes.sizeof(Input))
        if sent:
            self.user.SetForegroundWindow(hwnd)

    def _pid(self, hwnd: int) -> int:
        pid = wt.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _visible(self, hwnd: int) -> bool:
        if not self.user.IsWindowVisible(hwnd):
            return False
        cloaked = wt.DWORD()
        self.dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return not cloaked.value

    def list_windows(self) -> list[Window]:
        windows = []
        apps = {}

        @self.enum_callback
        def collect(hwnd, _):
            if not self._visible(hwnd) or hwnd == shell:
                return True
            length = self.user.GetWindowTextLengthW(hwnd)
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                self.user.GetWindowTextW(hwnd, buffer, len(buffer))
                pid = self._pid(hwnd)
                if buffer.value.strip() and pid:
                    if pid not in apps:
                        try:
                            name = Path(psutil.Process(pid).name()).stem
                            apps[pid] = "" if name == "ApplicationFrameHost" else app_name(name)
                        except psutil.Error:
                            apps[pid] = ""
                    windows.append(Window(str(hwnd), pid, buffer.value, apps[pid]))
            return True

        shell = self.user.GetShellWindow()
        if not self.user.EnumWindows(collect, 0):
            raise RuntimeError("Windows could not enumerate this desktop session. Run from a signed-in desktop.")
        return windows

    def focus(self, window: Window) -> bool:
        hwnd = int(window.key)
        if self._pid(hwnd) != window.pid:
            self.focus_outcome = "stale-handle"
            return False
        if not self._visible(hwnd):
            self.focus_outcome = "hidden"
            return False
        minimized = self.user.IsIconic(hwnd)
        if not minimized and self.user.GetForegroundWindow() == hwnd:
            self.focus_outcome = "already-foreground"
            return True
        if minimized:
            self.user.ShowWindowAsync(hwnd, SW_RESTORE)
        if self.user.GetForegroundWindow() != hwnd and not self.user.SetForegroundWindow(hwnd):
            self._retry_foreground(hwnd)
        deadline = time.monotonic() + 0.25
        while time.monotonic() < deadline:
            if self.user.GetForegroundWindow() == hwnd and not self.user.IsIconic(hwnd):
                self.focus_outcome = "restored" if minimized else "activated"
                return True
            time.sleep(0.025)
        self.focus_outcome = "restore-timeout" if self.user.IsIconic(hwnd) else "foreground-timeout"
        return False

    def show_desktop(self) -> bool:
        if not self.user.GetShellWindow():
            return False
        run_command(
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference='Stop'; (New-Object -ComObject Shell.Application).MinimizeAll()",
        )
        return True
