from collections.abc import Awaitable, Callable, Sequence
import sys

from prompt_toolkit.application import Application, get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.filters import Condition
from prompt_toolkit.layout import ConditionalContainer, FormattedTextControl, HSplit, Layout, VSplit, Window
from prompt_toolkit.styles import Style


GHOST = """         ████████████
     ████░░░░░░░░░░░░████
   ██░░░░░░░░░░░░░░░░░░░░██
 ██░░░░░░░░░░░░░░░░░░░░░░░░██
██░░░░░░░░░░░░░░░░░░░░░░░░░░░░██
██░░░░░░████░░░░░░░░░░████░░░░░██
██░░░░░░████░░░░░░░░░░████░░░░░██
██░░░░▒▒░░░░░░░░░░░░░░░░▒▒░░░░██
██░░░░░░░░░░░░████░░░░░░░░░░░░██
██░░░░░░░░░░░░████░░░░░░░░░░░░██
██░░░░░░░░░░░░░░░░░░░░░░░░░░░░██
██░░░░░░░░░░░░░░░░░░░░░░░░░░░░██
██░░░░░░░░░░░░░░░░░░░░░░░░░░░░██
██░░░░░░░░░░░░░░░░░░░░░░░░░░░░██
██░░░░░░░██░░░░░░░░░██░░░░░░░░██
██░░░░██  ██░░░░██  ██░░░░██
 ████      ████      ████"""

WORDMARK = """██████╗██╗ ██╗ █████╗██████╗██████╗███╗  ███╗ █████╗█████╗ ██████╗
██╔════╝██║ ██║██╔═██╗██╔═══╝╚═██╔═╝████╗████║██╔═██╗██╔═██╗██╔═══╝
██║ ███╗██████║██║ ██║██████╗  ██║  ██╔███╔██║██║ ██║██║ ██║█████╗
██║  ██║██╔═██║██║ ██║╚═══██║  ██║  ██║╚█╔╝██║██║ ██║██║ ██║██╔══╝
╚██████║██║ ██║╚█████║██████║  ██║  ██║ ╚╝ ██║╚█████║█████╔╝██████╗
 ╚═════╝╚═╝ ╚═╝ ╚════╝╚═════╝  ╚═╝  ╚═╝    ╚═╝ ╚════╝╚════╝ ╚═════╝"""

STYLE = Style.from_dict({
    "brand": "bold #90dfc2", "heading": "bold #ffffff", "detail": "#bdc9d5",
    "pointer": "bold fg:#10211a bg:#90dfc2", "option": "#edf4f2",
    "quiet": "#94a8b3", "ghost": "#a8dfd3", "qr": "fg:#101820 bg:#d5dee3",
})


def safe_text(value: str) -> str:
    return "".join(character if character.isprintable() else " " for character in value)


def choose(title: str, details: str | Callable[[], str], options: Sequence[str], *,
           art: str = GHOST, qr: str = "", back: str | None = "Back", initial: int = 0,
           on_open: Callable[[], Awaitable[None]] | None = None) -> int | None:
    selected = initial
    keys = KeyBindings()
    art_lines = art.splitlines()
    art_width = max(map(len, art_lines), default=0)
    qr_lines = qr.splitlines()
    qr_width = max(map(len, qr_lines), default=0)
    try:
        art.encode(sys.stdout.encoding or "utf-8")
        can_draw_art = bool(art)
    except UnicodeEncodeError:
        can_draw_art = False

    def side_art() -> bool:
        size = get_app().output.get_size()
        return (can_draw_art and size.columns >= art_width + max(36, qr_width + 3)
                and size.rows >= len(art_lines) + brand_height() + 1)

    def brand_height() -> int:
        size = get_app().output.get_size()
        min_rows = len(qr_lines) + 15 if qr else 24
        return 6 if can_draw_art and size.columns >= 75 and size.rows >= min_rows else 1

    def brand():
        if brand_height() == 6:
            return [("class:brand", WORDMARK)]
        return [("class:brand", " (o-o)  GHOSTMODE")]

    def move(offset):
        nonlocal selected
        selected = max(0, min(len(options) - 1, selected + offset))

    @keys.add("up")
    def up(event):
        move(-1)

    @keys.add("down")
    def down(event):
        move(1)

    @keys.add("pageup")
    def page_up(event):
        move(-8)

    @keys.add("pagedown")
    def page_down(event):
        move(8)

    @keys.add("enter")
    def select(event):
        event.app.exit(result=selected)

    @keys.add("escape", eager=True)
    def cancel(event):
        if back is not None:
            event.app.exit(result=None)

    @keys.add("c-c")
    def quit_app(event):
        event.app.exit(exception=KeyboardInterrupt())

    @keys.add("c-d")
    def ignore_end_of_input_key(event):
        pass

    @keys.add("c-l")
    def redraw(event):
        event.app.renderer.clear()

    def render():
        height, width = get_app().output.get_size()
        side = side_art()
        if side:
            width -= art_width + 2
        detail = details() if callable(details) else details
        available = height - brand_height() - 6 - (detail.count("\n") + 1 if detail else 0)
        qr_spacing = 2
        compact_qr = bool(qr) and available < len(qr_lines) + len(options) + qr_spacing
        if compact_qr:
            available += 3
        show_qr = qr and qr_width <= width and available >= len(qr_lines) + len(options) + qr_spacing
        if show_qr:
            available -= len(qr_lines) + qr_spacing
        visible = max(2, min(available - 2, 12))
        first = max(0, min(selected - visible // 2, len(options) - visible))
        separator = "\n" if compact_qr else "\n\n"
        fragments = [("class:heading", f" {title}{separator}")]
        if detail:
            fragments.append(("class:detail", detail + separator))
        if show_qr:
            for line in qr_lines:
                fragments.extend([("class:qr", line), ("", "\n")])
            fragments.append(("", "\n" * qr_spacing))
        elif qr:
            fragments.append(("class:quiet", "Enlarge the terminal to show the pairing QR.\n\n"))
        for index in range(first, min(len(options), first + visible)):
            label = safe_text(options[index])
            if len(label) > width - 5:
                label = label[:max(1, width - 8)] + "..."
            fragments.append(("class:pointer" if index == selected else "class:option",
                              (" > " if index == selected else "   ") + label))
            fragments.append(("", "\n"))
        page = f"  {selected + 1}/{len(options)}" if len(options) > visible else ""
        shortcut = f"   Esc {back}" if back else ""
        footer_gap = "" if compact_qr else "\n"
        fragments.append(("class:quiet", f"{footer_gap} Up/Down Move   Enter Select{shortcut}{page}\n"))
        if art and not side and not qr:
            room = height - brand_height() - 6 - min(len(options), visible) - (detail.count("\n") + 1 if detail else 0)
            if can_draw_art and room >= len(art_lines):
                fragments.append(("class:ghost", art))
            else:
                fragments.append(("class:ghost", "   .----.\n  / o  o \\\n |   o    |\n  '~'~~'~'\n"))
        return fragments

    control = FormattedTextControl(render, focusable=True, show_cursor=False)
    text = Window(control, wrap_lines=True)
    illustration = Window(FormattedTextControl([("class:ghost", art)]),
                          width=art_width, height=len(art_lines), dont_extend_height=True)
    side = ConditionalContainer(VSplit([Window(width=2), illustration]), filter=Condition(side_art))
    header = Window(FormattedTextControl(brand), height=brand_height)
    application = Application(layout=Layout(HSplit([header, VSplit([text, side])]), focused_element=text), key_bindings=keys,
                              full_screen=True, style=STYLE, refresh_interval=0.25 if callable(details) else None)
    async def open_window():
        try:
            await on_open()
        except (OSError, RuntimeError, ValueError) as exc:
            application.exit(exception=exc)
        else:
            application.exit()

    def start_window():
        if on_open is not None:
            application.create_background_task(open_window())

    return application.run(pre_run=start_window)
