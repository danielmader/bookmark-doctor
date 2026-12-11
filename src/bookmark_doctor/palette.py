"""The colours of the user interface."""

# One colour per category, used for its symbol in the sidebar, the status column and the detail panel.
RED, ORANGE, YELLOW, GREEN = "#e5534b", "#f0883e", "#d4a72c", "#57ab5a"
CYAN, BLUE, MAGENTA, PURPLE, PINK, GREY = "#39c5cf", "#539bf5", "#c96198", "#986ee2", "#e275ad", "#768390"
COLORS = {
    "problems": RED, "pending": YELLOW, "all": BLUE,
    "dead": RED, "parked": RED, "soft404": ORANGE, "redirect": CYAN, "http_only": YELLOW, "error": ORANGE,
    "timeout": YELLOW, "blocked": MAGENTA, "local": BLUE, "skipped": GREY, "ok": GREEN, "unchecked": GREY,
    "ignored": GREY, "topic": ORANGE, "tracker": YELLOW, "untagged": PINK, "duplicate": PURPLE,
}
