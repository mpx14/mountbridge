"""Which desktop are we on? Used to leave jobs to the desktop that already does them."""
import os


def is_kde() -> bool:
    """KDE Plasma. XDG_CURRENT_DESKTOP is a colon-separated list."""
    return "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")
