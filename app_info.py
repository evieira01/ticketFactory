"""Shared app identity (version / credits) — keep Settings and the menu in sync."""

VERSION = "v1.4.0e"
CREDITS = "Made by Eduardo Vieira & Alin Ciosici"

# UI shell preference values stored in preferences.txt → "ui_shell"
UI_SHELL_CLASSIC = "classic"
UI_SHELL_TABBED = "tabbed"
# Older builds wrote "fusion"; treat it as Tabbed.
UI_SHELL_ALIASES = {"fusion": UI_SHELL_TABBED, "default": UI_SHELL_CLASSIC}
UI_SHELL_CHOICES = (UI_SHELL_CLASSIC, UI_SHELL_TABBED)
UI_SHELL_LABELS = {
    UI_SHELL_CLASSIC: "Classic",
    UI_SHELL_TABBED: "Tabbed",
}

# Classic accent preference → preferences.txt "classic_accent"
CLASSIC_ACCENT_BLUE = "blue"
CLASSIC_ACCENT_YELLOW = "yellow"
CLASSIC_ACCENT_GREEN = "green"
CLASSIC_ACCENT_PINK = "pink"
CLASSIC_ACCENT_RED = "red"
CLASSIC_ACCENT_CHOICES = (
    CLASSIC_ACCENT_BLUE,
    CLASSIC_ACCENT_YELLOW,
    CLASSIC_ACCENT_GREEN,
    CLASSIC_ACCENT_PINK,
    CLASSIC_ACCENT_RED,
)
CLASSIC_ACCENT_LABELS = {
    CLASSIC_ACCENT_BLUE: "Blue",
    CLASSIC_ACCENT_YELLOW: "Yellow",
    CLASSIC_ACCENT_GREEN: "Green",
    CLASSIC_ACCENT_PINK: "Pink",
    CLASSIC_ACCENT_RED: "Red",
}
CLASSIC_ACCENT_DEFAULT = CLASSIC_ACCENT_BLUE
