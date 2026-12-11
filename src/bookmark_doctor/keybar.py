"""The footer: every key it shows, on further lines when they do not fit on one."""

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Footer

from bookmark_doctor.palette import CYAN


class _KeyText(Widget):
    """Key and label pairs, packed into as many lines as the width needs; a pair is never split."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        super().__init__()
        self.pairs = pairs

    def lines(self, width: int) -> list[list[tuple[str, str]]]:
        lines: list[list[tuple[str, str]]] = [[]]
        used = 0
        for key, label in self.pairs:
            size = len(key) + 1 + len(label) + (2 if lines[-1] else 0)
            if lines[-1] and used + size > width:
                lines.append([])
                used, size = 0, size - 2
            lines[-1].append((key, label))
            used += size
        return lines

    def render(self) -> Text:
        text = Text()
        for n, line in enumerate(self.lines(self.size.width)):
            if n:
                text.append("\n")
            for i, (key, label) in enumerate(line):
                text.append("  " if i else "")
                text.append(key, style=f"bold {CYAN}")
                text.append(f" {label}")
        return text

    def get_content_height(self, container, viewport, width: int) -> int:
        return len(self.lines(width))


class KeyBar(Footer):
    """The footer, on further lines when its keys do not fit on one."""

    DEFAULT_CSS = """
    KeyBar { height: auto; layout: vertical; }
    KeyBar > _KeyText { width: 1fr; height: auto; padding: 0 1; }
    """

    def compose(self) -> ComposeResult:
        if not self._bindings_ready:
            return
        pairs: dict[str, tuple[str, str]] = {}
        for _, binding, enabled, _ in self.screen.active_bindings.values():
            if binding.show and enabled:
                pairs.setdefault(binding.action, (self.app.get_key_display(binding), binding.description))
        yield _KeyText(list(pairs.values()))

    def text(self) -> str:
        """What the bar shows, line by line."""
        keys = self.query_one(_KeyText)
        return "\n".join("  ".join(f"{k} {lbl}" for k, lbl in line) for line in keys.lines(keys.size.width))
