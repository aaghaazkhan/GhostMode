import os
import re
import shutil
import time

from .base import Window, app_name, run_command


class X11Backend:
    def __init__(self):
        if (os.environ.get("XDG_SESSION_TYPE") == "wayland" or os.environ.get("WAYLAND_DISPLAY")
                or not os.environ.get("DISPLAY")):
            raise RuntimeError("Use an interactive Linux X11 session. Wayland is unsupported.")
        for command in ("wmctrl", "xprop"):
            if not shutil.which(command):
                raise RuntimeError(f"Install {command} to use the Linux X11 backend.")

    def list_windows(self) -> list[Window]:
        windows = []
        for line in run_command("wmctrl", "-lpx").splitlines():
            parts = line.split(maxsplit=5)
            if len(parts) == 6 and parts[2].isdigit():
                key, _, pid, window_class, _, title = parts
                name = window_class.rsplit(".", 1)[-1] if window_class != "N/A" else ""
                windows.append(Window(key, int(pid), title, app_name(name)))
        return windows

    def focus(self, window: Window) -> bool:
        if not any(w.key == window.key and w.pid == window.pid for w in self.list_windows()):
            return False
        run_command("wmctrl", "-ia", window.key)
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            output = run_command("xprop", "-root", "_NET_ACTIVE_WINDOW")
            match = re.search(r"0x[0-9a-fA-F]+", output)
            if match and int(match[0], 16) == int(window.key, 16):
                return True
            time.sleep(0.03)
        return False

    def show_desktop(self) -> bool:
        run_command("wmctrl", "-k", "on")
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            if run_command("xprop", "-root", "_NET_SHOWING_DESKTOP").strip().endswith("= 1"):
                return True
            time.sleep(0.03)
        return False
