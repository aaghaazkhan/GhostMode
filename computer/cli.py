import argparse
from dataclasses import replace
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import sys

import qrcode

from .app_switching import get_backend
from .app_switching.base import window_labels
from .config import Settings
from .controller import Controller
from .listener import Listener
from .local_network import local_addresses
from .local_tls import prepare_tls
from .terminal_ui import GHOST, choose, safe_text


def pairing_qr(url: str) -> str:
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=4)
    code.add_data(url)
    matrix = code.get_matrix()
    if len(matrix) % 2:
        matrix.append([False] * len(matrix[0]))
    pixels = {(False, False): " ", (True, False): "▀", (False, True): "▄", (True, True): "█"}
    return "\n".join("".join(pixels[top, bottom] for top, bottom in zip(matrix[i], matrix[i + 1]))
                     for i in range(0, len(matrix), 2))


class Terminal:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.backend = get_backend()
        self.controller = Controller(self.backend, settings.cooldown)
        self.listener: Listener | None = None

    def run(self):
        welcome = ("Your phone detects movement by the door and brings your chosen app to the front.")
        try:
            if choose("GhostMode engaged", welcome, ["Set up GhostMode", "Quit"], art=GHOST, back=None) != 0:
                return
            self.attempt(self.setup)
            while True:
                if self.listener is None:
                    actions = [("Set up and connect phone", self.setup), ("Choose target window", self.pick_target),
                               ("Choose fallback", self.pick_fallback)]
                else:
                    paused = self.controller.snapshot()["mode"] == "paused"
                    actions = [("Resume triggers" if paused else "Pause triggers", self.toggle_pause),
                               ("Watch camera preview", self.watch_camera),
                               ("Edit detection box on computer", self.edit_camera),
                               ("Show phone pairing", self.pair_phone), ("Choose target window", self.pick_target),
                               ("Choose fallback", self.pick_fallback), ("Test window switch", self.test),
                               ("Stop and disconnect", self.stop)]
                selected = choose("Control panel", self.status, [label for label, _ in actions] + ["Quit"], back=None)
                if selected is None:
                    continue
                if selected == len(actions):
                    return
                self.attempt(actions[selected][1])
        except EOFError as exc:
            raise RuntimeError("The terminal disconnected. Start GhostMode in an open terminal.") from exc
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    @staticmethod
    def attempt(action):
        try:
            action()
        except (OSError, RuntimeError, ValueError) as exc:
            choose("Check setup", safe_text(str(exc)), ["Back to control panel"])

    def pick_window(self, fallback: bool) -> bool:
        title = "Choose the fallback" if fallback else "1 / 5   Choose what to show"
        detail = ("Desktop is the default when your target is unavailable." if fallback else
                  "Select the app window GhostMode should switch to.")
        while True:
            windows = sorted(self.backend.list_windows(), key=lambda entry: entry.label.casefold())
            labels = window_labels(windows)
            if fallback:
                labels.insert(0, "Desktop (default)")
            if not labels:
                detail = "Open the app you want to select, then refresh the list."
            current = self.controller.selected_window(fallback)
            initial = next((index + int(fallback) for index, window in enumerate(windows)
                            if current and (window.key, window.pid) == (current.key, current.pid)), 0)
            selected = choose(title, detail, labels + ["Refresh open windows", "Back"], initial=initial)
            if selected is None or selected == len(labels) + 1:
                return False
            if selected == len(labels):
                continue
            if fallback:
                self.controller.select_fallback(windows[selected - 1] if selected else None)
            else:
                self.controller.select_target(windows[selected])
            return True

    def pick_target(self) -> bool:
        return self.pick_window(fallback=False)

    def pick_fallback(self) -> bool:
        return self.pick_window(fallback=True)

    def setup(self):
        steps = (self.pick_target, self.pick_fallback, self.review_windows, self.setup_address,
                 self.pair_phone, self.phone_test, self.camera_setup)
        step = 0
        finished = False
        try:
            while 0 <= step < len(steps):
                if steps[step]():
                    step += 1
                elif step == 4 and not self.show_address_picker:
                    step = 2
                else:
                    step -= 1
            finished = step == len(steps)
            if finished:
                self.controller.set_mode("running")
        finally:
            if not finished:
                self.stop()

    def review_windows(self) -> bool:
        return choose("2 / 5   Review your windows", self.status,
                      ["Continue to phone setup", "Back"]) == 0

    def setup_address(self) -> bool:
        self.show_address_picker = False
        address = self.choose_address()
        if address is None:
            return False
        if self.listener is not None and self.listener.server.server_address[0] == address:
            return True
        self.stop()
        tls = prepare_tls(replace(self.settings, host=address))
        self.listener = Listener(tls.settings, self.controller)
        self.listener.start(mode="setup")
        return True

    def choose_address(self) -> str | None:
        if self.settings.host not in {"auto", "127.0.0.1"}:
            return self.settings.host
        while True:
            addresses = local_addresses()
            if len(addresses) == 1 and self.settings.host == "auto":
                return addresses[0][0]
            self.show_address_picker = True
            choices = [f"{name}  {address}" for address, name in addresses]
            detail = "Choose the network your phone is connected to. The first choice is usually correct."
            if not addresses:
                detail = "Connect the computer to your local network, then choose Scan again."
            if self.settings.host == "127.0.0.1":
                choices.append("Computer-only test  127.0.0.1")
            selected = choose("3 / 5   Local connection", detail, choices + ["Scan again", "Back"])
            if selected is None or selected == len(choices) + 1:
                return None
            if selected == len(choices):
                continue
            return addresses[selected][0] if selected < len(addresses) else "127.0.0.1"

    def pair_phone(self) -> bool:
        if self.listener is None:
            return False
        server = self.listener.server
        qr = pairing_qr(f"{server.url}{server.pairing_path}#{server.code}")

        def details():
            if self.controller.snapshot()["connected"]:
                return "Phone connected. Press Enter to continue."
            return "Scan this QR with your phone camera to pair automatically."

        while True:
            selected = choose("3 / 5   Pair your phone", details,
                              ["Continue", "Can't connect?", "Back"], qr=qr)
            if selected is None or selected == 2:
                return False
            if selected == 1:
                self.connection_help()
            elif self.controller.snapshot()["connected"]:
                return True
            else:
                choose("Waiting for phone", "Scan the QR and wait for 'Phone connected'.", ["Back to pairing"])

    def connection_help(self):
        details = ("Connect both devices to the same local network and scan the QR again.\n"
                   "On Windows, allow Python through the firewall on Private networks.\n"
                   "Allow local-network access if your phone prompts.\n"
                   "If this is the wrong network, go back and run setup again.")
        if self.listener and self.listener.server.server_address[0] == "127.0.0.1":
            details = "This listener is computer-only. Restart with a LAN address to pair a phone.\n\n" + details
        choose("Connection help", details, ["Back to pairing"])

    def phone_test(self) -> bool:
        def details():
            return ("Tap Test window switch on the phone. Automatic door triggers start after Finish setup.\n\n"
                    + safe_text(self.controller.snapshot()["last_result"]))

        while True:
            selected = choose("4 / 5   Test the window switch", details, ["Continue", "Show pairing", "Back"])
            if selected is None or selected == 2:
                return False
            if selected == 1:
                self.pair_phone()
            elif self.controller.snapshot()["phone_tests"]:
                return True
            else:
                choose("Waiting for a successful switch", "Tap Test window switch on the phone, then check the result here.",
                       ["Back to test"])

    def camera_setup(self) -> bool:
        def details():
            return ("Tap Start camera on the phone, allow access, and mount the phone.\n"
                    "Draw a box along the door's moving edge, then apply it.\n"
                    "Keep GhostMode open on the phone screen while detecting.\n\n" + self.status())

        while True:
            selected = choose("5 / 5   Aim the camera", details,
                              ["Open camera preview", "Finish setup", "Back"])
            if selected == 0:
                self.attempt(self.edit_camera)
            else:
                return selected == 1

    def edit_camera(self):
        self.open_camera(edit=True)

    def watch_camera(self):
        self.open_camera(edit=False)

    def open_camera(self, *, edit: bool):
        if self.listener:
            preview = self.listener.server.preview
            title = "Detection area" if edit else "Camera preview"
            choose(title, self.status, ["Close preview"],
                   on_open=lambda: preview.open(edit=edit))

    def test(self) -> bool:
        result = self.controller.trigger("terminal test")
        return choose("Window switch test", safe_text(result["details"]) + "\n\nReturn to this terminal to continue.",
                      ["Continue"]) == 0

    def stop(self):
        if self.listener is not None:
            self.listener.stop()
            self.listener = None

    def toggle_pause(self):
        mode = self.controller.snapshot()["mode"]
        self.controller.set_mode("running" if mode == "paused" else "paused")

    def status(self) -> str:
        status = self.controller.snapshot()
        phone = "connected" if status["connected"] else "offline"
        target = safe_text(status["target"] or "Choose a window")
        fallback = safe_text(status["fallback"])
        return (f"GhostMode {status['mode']}   Phone {phone}   Detection {status['detection']}\n"
                f"Target  {target}\nFallback  {fallback}\n{safe_text(status['last_result'])}")


def main() -> int:
    parser = argparse.ArgumentParser(description="GhostMode local phone-triggered window switcher")
    parser.add_argument("command", choices=["run"], nargs="?", default="run")
    parser.add_argument("--config", type=Path)
    try:
        installed_version = version("ghostmode")
    except PackageNotFoundError:
        installed_version = "development"
    parser.add_argument("--version", action="version", version=f"GhostMode {installed_version}")
    args = parser.parse_args()
    try:
        config_path = args.config or Path("ghostmode.ini")
        if args.config is None and not any(path.exists() for path in (config_path, Path("certs/managed-ca.pem"))):
            data_dir = (Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA") else
                        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")))
            config_path = data_dir / "GhostMode" / "ghostmode.ini"
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            print("Open GhostMode in an interactive terminal to use the keyboard setup guide.", file=sys.stderr)
            return 1
        settings = Settings.load(config_path)
        Terminal(settings).run()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"GhostMode: {safe_text(str(exc))}", file=sys.stderr)
        return 1
    return 0
