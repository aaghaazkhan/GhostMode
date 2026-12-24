from threading import Lock
import time
from typing import Callable

from .app_switching.base import Window, WindowBackend

PHONE_STATES = frozenset({"idle", "starting", "watching", "camera-error"})
PHONE_TIMEOUT = 10.0


class Controller:
    def __init__(self, backend: WindowBackend, cooldown: float, clock: Callable[[], float] = time.monotonic):
        self.backend = backend
        self.cooldown = cooldown
        self.clock = clock
        self._lock = Lock()
        self._mode = "stopped"
        self._session: object | None = None
        self._target: Window | None = None
        self._fallback: Window | None = None
        self._last_trigger = float("-inf")
        self._last_phone_test = float("-inf")
        self._last_seen = float("-inf")
        self._phone_state = "idle"
        self._phone_tests = 0
        self._last_result = "No trigger yet."

    def select_target(self, window: Window):
        with self._lock:
            self._target = window

    def select_fallback(self, window: Window | None):
        with self._lock:
            self._fallback = window

    def selected_window(self, fallback: bool) -> Window | None:
        with self._lock:
            return self._fallback if fallback else self._target

    def set_mode(self, mode: str, session: object | None = None):
        with self._lock:
            if mode == "stopped":
                self._session = None
                self._last_seen = float("-inf")
                self._last_trigger = float("-inf")
                self._last_phone_test = float("-inf")
                self._phone_tests = 0
            elif session is not None:
                self._session = session
            if self._mode == "setup" and mode == "running":
                self._last_result = "Ready for motion or a test trigger."
            self._mode = mode

    def snapshot(self) -> dict:
        with self._lock:
            connected = self.clock() - self._last_seen < PHONE_TIMEOUT
            return {
                "mode": self._mode,
                "target": self._target.label if self._target else None,
                "fallback": self._fallback.label if self._fallback else "Desktop",
                "connected": connected,
                "detection": self._phone_state if connected else "offline",
                "last_result": self._last_result,
                "phone_tests": self._phone_tests,
            }

    def heartbeat(self, state: str, session: object) -> dict:
        with self._lock:
            if session is not self._session:
                return {"mode": "stopped"}
            self._last_seen = self.clock()
            self._phone_state = state
            return {"mode": self._mode}

    def trigger(self, source: str, *, session: object | None = None) -> dict:
        with self._lock:
            now = self.clock()
            if session is not None:
                if session is not self._session:
                    return {"result": "stopped"}
                if source == "phone connection":
                    self._last_result = "Phone connection test received."
                    return {"result": "received"}
                manual_test = source == "phone test"
                if self._mode != "running" and not (self._mode == "setup" and manual_test):
                    return {"result": self._mode}
                last_event = self._last_phone_test if manual_test else self._last_trigger
                if now - last_event < self.cooldown:
                    return {"result": "cooldown"}
                if manual_test:
                    self._last_phone_test = now
                if self._mode == "running":
                    self._last_trigger = now
            elif self._mode == "setup":
                return {"result": "setup", "details": "Finish setup to enable window switching."}
            result, details = self._switch_window()
            if session is not None and source == "phone test" and result in {"target", "fallback", "desktop"}:
                self._phone_tests += 1
            self._last_result = f"{source}: {details}"
            return {"result": result, "details": details}

    def _switch_window(self) -> tuple[str, str]:
        if self._target is None:
            return "no-target", "Choose a target window first."

        failures = []
        for window, role in ((self._target, "target"), (self._fallback, "fallback")):
            if window is None or (role == "fallback" and window == self._target):
                continue
            try:
                focused = self.backend.focus(window)
                if focused:
                    message = f"Focused {role} {window.label}."
                    return role, " ".join([*failures, message])
                failures.append(f"{role.capitalize()} unavailable or focus refused.")
            except RuntimeError as exc:
                failures.append(f"{role.capitalize()}: {exc}")

        try:
            requested = self.backend.show_desktop()
            if requested:
                return "desktop", " ".join([*failures, "Requested Show Desktop."])
        except RuntimeError as exc:
            failures.append(str(exc))
        return "failed", " ".join([*failures, "Could not show Desktop."])
