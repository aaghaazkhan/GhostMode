from collections import Counter
from dataclasses import dataclass
import subprocess
from typing import Protocol


@dataclass(frozen=True)
class Window:
    key: str
    pid: int
    title: str
    app: str = ""

    @property
    def label(self) -> str:
        if not self.app:
            return self.title
        title = self.title.strip()
        for separator in (" - ", " — ", " – "):
            content, found, suffix = title.rpartition(separator)
            if found and suffix.casefold() == self.app.casefold():
                title = content
                break
        return self.app if title.casefold() == self.app.casefold() or not title else f"{self.app} — {title}"


def app_name(identifier: str) -> str:
    names = {"chrome": "Google Chrome", "chromium": "Chromium", "msedge": "Microsoft Edge",
             "code": "Visual Studio Code", "devenv": "Visual Studio", "winword": "Microsoft Word",
             "excel": "Microsoft Excel", "powerpnt": "Microsoft PowerPoint", "explorer": "File Explorer",
             "windowsterminal": "Windows Terminal", "mspaint": "Paint", "calc": "Calculator"}
    return names.get(identifier.casefold(), identifier.replace("_", " ").title())


def window_labels(windows: list[Window]) -> list[str]:
    app_counts = Counter(window.app.casefold() for window in windows if window.app)
    labels = [window.app if app_counts[window.app.casefold()] == 1 else window.label for window in windows]
    label_counts = Counter(label.casefold() for label in labels)
    occurrences = Counter()
    for index, (window, label) in enumerate(zip(windows, labels)):
        name = label.casefold()
        if label_counts[name] > 1:
            occurrences[name] += 1
            if window.app and label.startswith(window.app):
                labels[index] = f"{window.app} ({occurrences[name]}){label[len(window.app):]}"
            else:
                labels[index] = f"({occurrences[name]}) {label}"
    return labels


class WindowBackend(Protocol):
    def list_windows(self) -> list[Window]: ...

    def focus(self, window: Window) -> bool:
        """Focus a selected window, or return False if it is gone or denied."""
        ...

    def show_desktop(self) -> bool: ...


def run_command(*args: str, timeout: float = 3) -> str:
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, errors="replace", check=True,
            timeout=timeout,
        )
    except subprocess.CalledProcessError as exc:
        details = exc.stderr.strip() or f"exit {exc.returncode}"
        raise RuntimeError(f"{args[0]}: {details}") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"{args[0]}: {exc}") from exc
    return result.stdout
