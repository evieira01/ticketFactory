import json
import os
from pathlib import Path
from tkinter import messagebox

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
    "Incorrect CC position": "CC placed as blackjack on baccarat table.",
    "Incorrect sequence": "Shuffle was done in incorrect sequence, full re-shuffle followed.",
    "Extra shuffle": "Cards exposed during the extra shuffle. A full re-shuffle followed",
}

_BTN_FG = "#2e2e2e"
_BTN_BORDER = "#555555"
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
            border_width=1, border_color=_BTN_BORDER,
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


_CUSTOM_LIMIT = 24


def _custom_path():
    return Path(os.environ.get("TICKET_FACTORY_DIR", str(Path.home() / "Documents" / "factory"))) / "custom_descriptions.json"


def _load_custom_messages():
    path = _custom_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Expected a list of custom descriptions")
        if any(not isinstance(item, dict) or not isinstance(item.get("name"), str)
               or not isinstance(item.get("description"), str) for item in data):
            raise ValueError("Invalid custom description")
        return data
    except (OSError, ValueError) as exc:
        messagebox.showerror("Custom descriptions", f"Could not load custom descriptions: {exc}")
        return None


def _save_custom_messages(messages):
    path = _custom_path()
    temp_path = path.with_suffix(".json.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path.write_text(json.dumps(messages, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp_path, path)
        return True
    except OSError as exc:
        messagebox.showerror("Custom descriptions", f"Could not save custom descriptions: {exc}")
        return False


def _build_custom_tab(parent, root):
    messages = _load_custom_messages()
    if messages is None:
        ctk.CTkLabel(parent, text="Custom descriptions could not be loaded.").pack(pady=12)
        return
    deleting = ctk.BooleanVar(value=False)
    controls = ctk.CTkFrame(parent, fg_color="transparent")
    controls.pack(side="bottom", fill="x", pady=(5, 0))
    delete_button = ctk.CTkButton(controls, text="🗑", width=38, command=lambda: toggle_delete(),
                                  fg_color=_BTN_FG, hover_color="#9b3333")
    delete_button.pack(side="right")
    grid = ctk.CTkFrame(parent, fg_color="transparent")
    grid.pack(fill="both", expand=True)
    for col in range(3):
        grid.grid_columnconfigure(col, weight=1, uniform="custom")

    def toggle_delete():
        if messages:
            deleting.set(not deleting.get())
            render()

    def remove(index):
        updated = messages[:index] + messages[index + 1:]
        if _save_custom_messages(updated):
            messages[:] = updated
            if not messages:
                deleting.set(False)
            render()

    def add_dialog():
        if len(messages) >= _CUSTOM_LIMIT:
            return
        dialog = ctk.CTkToplevel(root)
        dialog.title("Add custom description")
        dialog.geometry("420x300")
        dialog.transient(root)
        dialog.grab_set()
        ctk.CTkLabel(dialog, text="Name").pack(anchor="w", padx=15, pady=(12, 0))
        name_entry = ctk.CTkEntry(dialog)
        name_entry.pack(fill="x", padx=15)
        ctk.CTkLabel(dialog, text="Description").pack(anchor="w", padx=15, pady=(8, 0))
        description_entry = ctk.CTkTextbox(dialog, height=110)
        description_entry.pack(fill="both", expand=True, padx=15)

        def save():
            name = name_entry.get().strip()
            description = description_entry.get("1.0", "end").strip()
            if not name or not description:
                messagebox.showerror("Custom descriptions", "Enter a name and description.", parent=dialog)
                return
            if len(messages) >= _CUSTOM_LIMIT:
                messagebox.showerror("Custom descriptions", "You can add up to 24 custom descriptions.", parent=dialog)
                return
            updated = messages + [{"name": name, "description": description}]
            if _save_custom_messages(updated):
                messages[:] = updated
                dialog.destroy()
                render()

        ctk.CTkButton(dialog, text="Add", command=save).pack(pady=12)
        name_entry.focus_set()

    def render():
        for child in grid.winfo_children():
            child.destroy()
        delete_button.configure(fg_color="#9b3333" if deleting.get() else _BTN_FG)
        for index, item in enumerate(messages):
            cell = ctk.CTkFrame(grid, fg_color="transparent")
            cell.grid(row=index // 3, column=index % 3, sticky="ew", padx=5, pady=5)
            cell.grid_columnconfigure(0, weight=1)
            button = ctk.CTkButton(cell, text=item["name"], fg_color=_BTN_FG,
                                   border_width=1, border_color=_BTN_BORDER, hover_color=_BTN_HOVER, text_color="white", font=("Arial", 11, "bold"))
            button.configure(command=lambda m=item["description"], btn=button: _copy_to_clipboard(m, btn))
            button.grid(row=0, column=0, sticky="ew")
            if deleting.get():
                ctk.CTkButton(cell, text="×", width=28, fg_color="#9b3333", hover_color="#b74242",
                              command=lambda i=index: remove(i)).grid(row=0, column=1, padx=(3, 0))
        if len(messages) < _CUSTOM_LIMIT and not deleting.get():
            index = len(messages)
            ctk.CTkButton(grid, text="+", fg_color=_BTN_FG, border_width=1, border_color=_BTN_BORDER, hover_color=_BTN_HOVER,
                          command=add_dialog).grid(row=index // 3, column=index % 3, sticky="ew", padx=5, pady=5)

    render()


def build_description_copy_ui(parent, root_window=None):
    """Build the Description copy tabbed UI inside parent (for Ticket Factory or standalone)."""
    outer = ctk.CTkFrame(parent, fg_color="transparent")
    outer.pack(expand=True, fill="both")

    tabview = ctk.CTkTabview(outer)
    tabview.pack(expand=True, fill="both")

    _populate_message_buttons(tabview.add("Incident"), CATEGORY1_MESSAGES)
    _populate_message_buttons(tabview.add("Shuffle issues"), CATEGORY2_MESSAGES)
    _build_custom_tab(tabview.add("Custom"), root_window or parent.winfo_toplevel())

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
