import json
from pathlib import Path

from .base import Window, run_command


class MacOSBackend:
    def _run(self, action: str, *args: str) -> str:
        script = Path(__file__).with_suffix(".js")
        return run_command("/usr/bin/osascript", "-l", "JavaScript", str(script), action, *args).strip()

    def list_windows(self) -> list[Window]:
        windows = json.loads(self._run("list"))
        return [Window(title, pid, title, app) for pid, title, app in windows]

    def focus(self, window: Window) -> bool:
        return self._run("focus", str(window.pid), window.key) == "true"

    def show_desktop(self) -> bool:
        return self._run("desktop") == "true"
