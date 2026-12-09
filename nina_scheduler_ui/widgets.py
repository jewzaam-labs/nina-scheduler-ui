"""Shared look and small helpers for the windows."""

import sys

GREEN, GREY = "#1a7f37", "#8a8a8a"
ODD_BG, EDITED_BG = "#f3f6fa", "#fff2b3"  # alternate row / row with unsaved changes
FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "Helvetica"
FONT_BOLD = (FONT_FAMILY, 9, "bold")
CHECKED, UNCHECKED = "☑", "☐"


def check_clicked(tv, ev):
    """The row whose first-column checkbox was clicked, else None."""
    if tv.identify_region(ev.x, ev.y) == "cell" and tv.identify_column(ev.x) == "#1":
        return tv.identify_row(ev.y) or None
    return None
