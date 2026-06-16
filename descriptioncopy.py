import customtkinter as ctk
import pyperclip

CATEGORY1_MESSAGES = {
    "Extra Before Time 3+": "Extra dealt more than 3s before time. Card burned.",
    "Extra Before Time -3": "Extra dealt less than 3s before time. Card re-scanned.",
    "Extra Instead of Hidden": "Extra card dealt instead of scanning hidden card. Extra card used for the game.",
    "Extra Card Different Phase": "Extra card dealt in different phase of game. Card burned.",
    "Extra Previous seat": "Extra card dealt for previous seat. Card burned",
    "Scattered During Shoe Change": "Cards got scattered during shoe change. SSS checked the cards for face-ups.",
    "Game Before Time -3": "Game started less than 3s before time. Card re-scanned.",
    "Game Before Time 3+": "Game started more than 3s before time. Card burned.",
    "Less Boxes": "During initial cards, 1 seat got skipped. SSS replaced cards correctly.",
    "Attempt Hidden Before Time": "HC scanned before time, not exposed.",
    "Hidden Dealt Open": "HC was dealt open, game cancelled from DM",
    "GBT Roulette": "GP made a spin before time without informing MCR. Issue observed through receiving an automatic signal.",
    "Card on Floor": "Card fell during initial cards. Card burned and initial cards re-scanned.",
    "Card on Floor Baccarat": "Card fell during initial cards. SSS picked up card and placed it correctly and instructed to continue.",
    "Card on Floor While Cleaning Table": "Card fell while cleaning the table. SSS picked up the card and placed it in the holder.",
    "Extra Game After CC": "One extra round dealt after CC came out of the shoe.",
    "Dealers Hand Skipped": "During initial cards, dealers seat got skipped. SSS replaced cards correctly.",
    "WA for Cleaning Table": "WA for cleaning the table before receiving instructions.",
    "DM Inaccuracy": "GP did not start the shuffle while waiting for dealer change causing 8 minutes downtime. Issue found due to Game Stalled signal. ",
    "Game Accident Login": "GP forgot to log in and the previous dealer was kicked out from the system when they logged in on a different table. Cards rescanned and game resolved correctly.",
}

CATEGORY2_MESSAGES = {
    "Card Flipped Last Tower": "Card flipped during the last tower. 3rd tower re-shuffle followed.",
    "1 Tower": "Only 1 tower was shuffled. Issue found due to unshuffled shoe signal. Games affected from:",
    "2 Towers": "Only 2 towers were shuffled. Issue found due to bad shuffle signal. Games affected from:",
    "4 Towers": "4 towers were shuffled. Issue found due to bad shuffle signal. Games affected from:",
    "CC Limit": "CC was placed incorrectly exceeding limit. 252 Cards played.",
    "No Strips": "Strips were not performed in the 3rd tower. Full re-shuffle followed.",
    "Scattered During Shuffle": "Cards scattered during shuffle. Full re-shuffle followed.",
    "Scattered After Shuffle": "Cards scattered after the tower was dropped, a full re-shuffle followed.",
    "Incorrect CC position": "CC placed as blackjack on baccarat table",
    "Incorrect sequence": "Shuffle was done in incorrect sequence, full re-shuffle followed.",
}

_BTN_FG = "#2e2e2e"
_BTN_HOVER = "#04d9ff"
_BTN_COPIED_FG = "#2d7d2d"
_BTN_COPIED_HOVER = "#236b23"
_COPY_FLASH_MS = 500


def _flash_button_copied(button):
    root = button.winfo_toplevel()
    prev = getattr(button, "_copy_flash_after_id", None)
    if prev is not None:
        try:
            root.after_cancel(prev)
        except Exception:
            pass

    original_fg = button.cget("fg_color")
    original_hover = button.cget("hover_color")
    button.configure(fg_color=_BTN_COPIED_FG, hover_color=_BTN_COPIED_HOVER)

    def restore():
        button._copy_flash_after_id = None
        try:
            if button.winfo_exists():
                button.configure(fg_color=original_fg, hover_color=original_hover)
        except Exception:
            pass

    button._copy_flash_after_id = root.after(_COPY_FLASH_MS, restore)


def _copy_to_clipboard(message, button):
    pyperclip.copy(message)
    _flash_button_copied(button)


def _populate_message_buttons(parent, messages, columns=3):
    row, col = 0, 0
    for key, message in messages.items():
        button = ctk.CTkButton(
            parent,
            text=key,
            fg_color=_BTN_FG,
            hover_color=_BTN_HOVER,
            text_color="white",
            font=("Arial", 11, "bold"),
        )
        button.configure(command=lambda m=message, btn=button: _copy_to_clipboard(m, btn))
        button.grid(row=row, column=col, padx=5, pady=5, sticky="nsew")
        col += 1
        if col >= columns:
            col = 0
            row += 1
    for i in range(columns):
        parent.grid_columnconfigure(i, weight=1)


def _add_message_tab(tabview, name, messages, columns=3):
    tab = tabview.add(name)
    scroll = ctk.CTkScrollableFrame(tab, fg_color="transparent")
    scroll.pack(expand=True, fill="both")
    _populate_message_buttons(scroll, messages, columns=columns)


def build_description_copy_ui(parent, root_window=None):
    """Build the Description copy tabbed UI inside parent (for Ticket Factory or standalone)."""
    outer = ctk.CTkFrame(parent, fg_color="transparent")
    outer.pack(expand=True, fill="both")

    tabview = ctk.CTkTabview(outer)
    tabview.pack(expand=True, fill="both")

    _add_message_tab(tabview, "Incident", CATEGORY1_MESSAGES)
    _add_message_tab(tabview, "Shuffle issues", CATEGORY2_MESSAGES)

    return outer


def main():
    ctk.set_appearance_mode("dark")
    root = ctk.CTk()
    root.title("Description copy")
    root.geometry("700x500")
    root.resizable(True, True)

    title_bar = ctk.CTkFrame(root, fg_color="#333")
    title_bar.pack(fill="x")
    ctk.CTkLabel(
        title_bar,
        text="Description copy",
        text_color="white",
        font=("Arial", 14, "bold"),
    ).pack(expand=True, fill="x", pady=5)

    content = ctk.CTkFrame(root, fg_color="transparent")
    content.pack(expand=True, fill="both", padx=12, pady=8)
    build_description_copy_ui(content, root)
    root.mainloop()


if __name__ == "__main__":
    main()
