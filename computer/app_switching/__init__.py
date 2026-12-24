import sys

from .base import WindowBackend


def get_backend() -> WindowBackend:
    if sys.platform == "win32":
        from .windows import WindowsBackend
        return WindowsBackend()
    if sys.platform == "darwin":
        from .macos import MacOSBackend
        return MacOSBackend()
    if sys.platform == "linux":
        from .linux_x11 import X11Backend
        return X11Backend()
    raise RuntimeError(f"No window backend for {sys.platform}.")
