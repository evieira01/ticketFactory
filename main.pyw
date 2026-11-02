try:
    import pyi_splash  # only exists inside the PyInstaller build
except ImportError:
    pyi_splash = None

import customtkinter as ctk
from tkinter import Listbox, Scrollbar, filedialog, messagebox
from tkinter import ttk
from datetime import datetime
import os
import sys
import threading
import queue
import time
import webbrowser
import logger
import pyperclip
import refunds
import logging
import backend
import descriptioncopy
import fetch
import kibana
import extension_bridge
import ImageRecognition
from pathlib import Path
import re

logger = logging.getLogger(__name__)
logger.debug("UI module loaded")


def play_sound(filename="Speech On.wav"):
    try:
        import winsound
        media_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Media")
        sound_path = os.path.join(media_dir, filename)
        winsound.PlaySound(sound_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception as e:
        logger.warning("Failed to play sound %s: %s", filename, e)


def play_nudge_sound():
    play_sound("Windows Message Nudge.wav")


# ------------------ APPEARANCE ------------------ #
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

def _myicon_paths():
    name = "myicon.ico"
    paths = []
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            paths.append(os.path.join(sys._MEIPASS, name))
        paths.append(os.path.join(os.path.dirname(sys.executable), name))
    else:
        paths.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), name))
    return paths


def _apply_window_icon(window):
    # PyInstaller --icon only sets the .exe file icon; titlebar needs iconbitmap (Windows).
    if sys.platform != "win32":
        return
    for path in _myicon_paths():
        if not os.path.isfile(path):
            continue
        try:
            window.iconbitmap(path)
            return
        except Exception as e:
            logger.warning("Could not set window icon from %s: %s", path, e)
    logger.debug("Window icon not found; tried: %s", _myicon_paths())


# ------------------ MAIN WINDOW ------------------ #
root = ctk.CTk()
root.title("Ticket Factory")
_apply_window_icon(root)
root.geometry("400x560")
root.resizable(False, False)
_MENU_HEIGHT = 560
_MENU_TABLES_FETCH_EXTRA_H = 90

# ------------------ SCREENS ------------------ #
menu_frame = ctk.CTkFrame(root, fg_color="transparent")
downtime_frame = ctk.CTkFrame(root, fg_color="transparent")
payouts_frame = ctk.CTkFrame(root, fg_color="transparent")
divide_refunds_frame = ctk.CTkFrame(root, fg_color="transparent")
kibana_frame = ctk.CTkFrame(root, fg_color="transparent")
description_copy_frame = ctk.CTkFrame(root, fg_color="transparent")
signals_frame = ctk.CTkFrame(root, fg_color="transparent")
game_frame = ctk.CTkFrame(root, fg_color="transparent")
signal_ticket_frame = ctk.CTkFrame(root, fg_color="transparent")

menu_frame.pack(expand=True, fill="both")

# ------------------ TOP BAR (Downtimes — Back only; PAT lives on main menu) ------------------ #
top_frame = ctk.CTkFrame(downtime_frame, fg_color="transparent")
top_frame.pack(fill="x", padx=20, pady=(15, 5))


def open_pat_window():
    logger.debug("Opening PAT settings window")
    pat_window = ctk.CTkToplevel(root)
    pat_window.title("PAT Settings")
    pat_window.geometry("320x180")
    pat_window.transient(root)

    ctk.CTkLabel(pat_window, text="PAT Settings", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(15, 10))
    ctk.CTkLabel(pat_window, text="Enter PAT:").pack()
    pat_entry = ctk.CTkEntry(pat_window, width=280, show="*")
    pat_entry.pack(pady=8, padx=20)

    if backend.getPAT() is not None:
        pat_entry.insert(0, backend.getPAT())

    def save_pat():
        new_pat = pat_entry.get().strip()
        backend.setPAT(new_pat)
        update_pat_button()
        logger.info("PAT saved from UI")
        pat_window.destroy()

    ctk.CTkButton(pat_window, text="Save", command=save_pat).pack(pady=10)


# Creating-tickets overlay (UI animation on main thread; ticket jobs stay on worker threads)
_creating_overlay = {
    "win": None,
    "label": None,
    "bar": None,
    "after_id": None,
    "dot": 0,
    "depth": 0,
}


def _creating_overlay_center(win):
    """Center the creating overlay on the main window (screen coords)."""
    try:
        if win is None or not win.winfo_exists():
            return
        win.update_idletasks()
        root.update_idletasks()
        ww = win.winfo_width()
        wh = win.winfo_height()
        if ww <= 1:
            ww = win.winfo_reqwidth() or 300
        if wh <= 1:
            wh = win.winfo_reqheight() or 110
        ww = max(ww, 280)
        wh = max(wh, 100)
        rw = max(root.winfo_width(), 1)
        rh = max(root.winfo_height(), 1)
        # rootx/rooty = screen position (winfo_x/y is wrong for CTk on Windows)
        x = root.winfo_rootx() + (rw - ww) // 2
        y = root.winfo_rooty() + (rh - wh) // 2
        win.geometry(f"{ww}x{wh}+{x}+{y}")
    except Exception:
        pass


def _creating_overlay_tick():
    """Animate dots on the label; progress bar runs indeterminate via CTk."""
    win = _creating_overlay.get("win")
    label = _creating_overlay.get("label")
    if not win or not label:
        _creating_overlay["after_id"] = None
        return
    try:
        if not win.winfo_exists():
            _creating_overlay["after_id"] = None
            return
    except Exception:
        _creating_overlay["after_id"] = None
        return
    _creating_overlay["dot"] = (_creating_overlay["dot"] + 1) % 4
    dots = "." * _creating_overlay["dot"]
    try:
        label.configure(text=f"Creating ticket(s){dots}")
    except Exception:
        pass
    _creating_overlay["after_id"] = root.after(400, _creating_overlay_tick)


def show_creating_tickets_overlay(message="Creating ticket(s)"):
    """
    Show a small animated overlay while a ticket job runs on a worker thread.
    Safe to nest (ref-counted); hide when the job finishes / success popup shows.
    """
    _creating_overlay["depth"] = int(_creating_overlay.get("depth") or 0) + 1
    if _creating_overlay.get("win") is not None:
        try:
            if _creating_overlay["win"].winfo_exists():
                return
        except Exception:
            pass

    win = ctk.CTkToplevel(root)
    win.title("")
    win.geometry("300x110")
    win.transient(root)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    frame = ctk.CTkFrame(
        win,
        fg_color=("gray90", "gray20"),
        corner_radius=8,
        border_width=1,
        border_color=("gray70", "gray30"),
    )
    frame.pack(fill="both", expand=True, padx=8, pady=8)
    label = ctk.CTkLabel(frame, text=f"{message}…", font=ctk.CTkFont(size=13))
    label.pack(pady=(14, 8), padx=16)
    bar = ctk.CTkProgressBar(frame, width=220, mode="indeterminate")
    bar.pack(pady=(0, 14))
    try:
        bar.start()
    except Exception:
        pass

    _creating_overlay["win"] = win
    _creating_overlay["label"] = label
    _creating_overlay["bar"] = bar
    _creating_overlay["dot"] = 0
    _creating_overlay_center(win)
    # Re-center after map — first layout often reports tiny/wrong size
    root.after(1, lambda w=win: _creating_overlay_center(w))
    root.after(50, lambda w=win: _creating_overlay_center(w))
    if _creating_overlay.get("after_id") is None:
        _creating_overlay["after_id"] = root.after(400, _creating_overlay_tick)


def hide_creating_tickets_overlay(force=False):
    """Hide the creating overlay. force=True closes even if nested."""
    if not force:
        depth = int(_creating_overlay.get("depth") or 0) - 1
        _creating_overlay["depth"] = max(0, depth)
        if _creating_overlay["depth"] > 0:
            return
    else:
        _creating_overlay["depth"] = 0

    aid = _creating_overlay.get("after_id")
    if aid is not None:
        try:
            root.after_cancel(aid)
        except Exception:
            pass
        _creating_overlay["after_id"] = None

    bar = _creating_overlay.get("bar")
    if bar is not None:
        try:
            bar.stop()
        except Exception:
            pass
    _creating_overlay["bar"] = None
    _creating_overlay["label"] = None

    win = _creating_overlay.get("win")
    _creating_overlay["win"] = None
    if win is not None:
        try:
            win.destroy()
        except Exception:
            pass


def show_tickets_created_popup():
    logger.debug("Showing tickets created popup")
    hide_creating_tickets_overlay(force=True)
    popup = ctk.CTkToplevel(root)
    popup.title("")
    popup.geometry("280x80")
    popup.transient(root)
    popup.overrideredirect(True)
    frame = ctk.CTkFrame(popup, fg_color=("gray90", "gray20"), corner_radius=8, border_width=1, border_color=("gray70", "gray30"))
    frame.pack(fill="both", expand=True, padx=8, pady=8)
    ctk.CTkLabel(frame, text="Tickets created successfully.", font=ctk.CTkFont(size=13)).pack(expand=True, pady=15, padx=20)
    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")
    popup.after(1000, popup.destroy)


def show_tables_not_found_popup(missing_tables, had_success):
    hide_creating_tickets_overlay(force=True)
    logger.warning("Tables not found: %s (had success: %s)", missing_tables, had_success)
    popup = ctk.CTkToplevel(root)
    popup.title("Tables not found")
    popup.geometry("340x180")
    popup.transient(root)

    frame = ctk.CTkFrame(
        popup,
        fg_color=("gray90", "gray20"),
        corner_radius=8,
        border_width=1,
        border_color=("gray70", "gray30"),
    )
    frame.pack(fill="both", expand=True, padx=10, pady=10)

    if len(missing_tables) == 1:
        main_text = f"Table {missing_tables[0]} not found."
    else:
        main_text = "Tables " + ", ".join(missing_tables) + " not found."

    ctk.CTkLabel(
        frame,
        text=main_text,
        font=ctk.CTkFont(size=13, weight="bold"),
        wraplength=300,
        justify="center",
    ).pack(pady=(10, 5), padx=10)

    detail_text = "Requests were sent for the other tables." if had_success else "No requests were sent."

    ctk.CTkLabel(
        frame,
        text=detail_text,
        font=ctk.CTkFont(size=12),
        wraplength=300,
        justify="center",
    ).pack(pady=(0, 10), padx=10)

    ctk.CTkButton(frame, text="OK", width=80, command=popup.destroy).pack(pady=(0, 10))

    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")


def show_jira_timeout_popup(tables, on_retry=None):
    hide_creating_tickets_overlay(force=True)
    tables = [str(t) for t in tables if t]
    if not tables:
        return
    logger.error("Jira ticket timeout for tables: %s", tables)
    popup = ctk.CTkToplevel(root)
    popup.title("Timeout")
    popup.geometry("400x220")
    popup.transient(root)
    popup.grab_set()

    frame = ctk.CTkFrame(
        popup,
        fg_color=("gray90", "gray20"),
        corner_radius=8,
        border_width=1,
        border_color=("gray70", "gray30"),
    )
    frame.pack(fill="both", expand=True, padx=10, pady=10)

    if len(tables) == 1:
        tables_text = f"table {tables[0]}"
    else:
        tables_text = "tables " + ", ".join(tables)

    ctk.CTkLabel(
        frame,
        text=f"⚠️ Tickets for {tables_text} were not created due to timeout. Is jira dead?",
        font=ctk.CTkFont(size=13, weight="bold"),
        wraplength=360,
        justify="center",
    ).pack(pady=(12, 16), padx=12)

    btns = ctk.CTkFrame(frame, fg_color="transparent")
    btns.pack(pady=(0, 10))

    def do_retry():
        popup.destroy()
        if on_retry is not None:
            on_retry(list(tables))

    if on_retry is not None:
        ctk.CTkButton(btns, text="Retry", width=90, command=do_retry).pack(side="left", padx=(0, 10))
    ctk.CTkButton(btns, text="Ok", width=90, command=popup.destroy).pack(side="left")

    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")


def show_ticket_bad_request_popup(tables, on_retry=None):
    """Popup for failed ticket creates (e.g. HTTP 400). Retry re-runs only failed tables."""
    hide_creating_tickets_overlay(force=True)
    tables = [str(t) for t in tables if t]
    if not tables:
        return
    logger.error("Jira ticket bad request for tables: %s", tables)
    popup = ctk.CTkToplevel(root)
    popup.title("Ticket not created")
    popup.geometry("420x220")
    popup.transient(root)
    popup.grab_set()

    frame = ctk.CTkFrame(
        popup,
        fg_color=("gray90", "gray20"),
        corner_radius=8,
        border_width=1,
        border_color=("gray70", "gray30"),
    )
    frame.pack(fill="both", expand=True, padx=10, pady=10)

    if len(tables) == 1:
        main_text = (
            f"Ticket was not created for table: {tables[0]} due to Bad Request. "
            "Check if Jira has issues."
        )
    else:
        main_text = (
            f"Tickets were not created for tables: {', '.join(tables)} due to Bad Request. "
            "Check if Jira has issues."
        )

    ctk.CTkLabel(
        frame,
        text=main_text,
        font=ctk.CTkFont(size=13, weight="bold"),
        wraplength=380,
        justify="center",
    ).pack(pady=(12, 16), padx=12)

    btns = ctk.CTkFrame(frame, fg_color="transparent")
    btns.pack(pady=(0, 10))

    def do_retry():
        popup.destroy()
        if on_retry is not None:
            on_retry(list(tables))

    ctk.CTkButton(btns, text="Retry", width=90, command=do_retry).pack(side="left", padx=(0, 10))
    ctk.CTkButton(btns, text="Ok", width=90, command=popup.destroy).pack(side="left")

    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")


def show_payout_bad_request_popup(casinos, on_retry=None, attempted=None, created=None):
    """Popup when payout creates fail (attempted vs created_keys mismatch). Retry = failed only."""
    hide_creating_tickets_overlay(force=True)
    casinos = [str(c) for c in casinos if c]
    if not casinos:
        return
    logger.error(
        "Payout tickets not created for casinos: %s (attempted=%s created=%s)",
        casinos,
        attempted,
        created,
    )
    popup = ctk.CTkToplevel(root)
    popup.title("Ticket not created")
    popup.geometry("440x240")
    popup.transient(root)
    popup.grab_set()

    frame = ctk.CTkFrame(
        popup,
        fg_color=("gray90", "gray20"),
        corner_radius=8,
        border_width=1,
        border_color=("gray70", "gray30"),
    )
    frame.pack(fill="both", expand=True, padx=10, pady=10)

    if len(casinos) == 1:
        main_text = (
            f"Ticket was not created for casino: {casinos[0]} due to Bad Request. "
            "Check if Jira has issues."
        )
    else:
        main_text = (
            f"Tickets were not created for casinos: {', '.join(casinos)} due to Bad Request. "
            "Check if Jira has issues."
        )
    if attempted is not None and created is not None:
        main_text += f"\n\nCreated {created} of {attempted}."

    ctk.CTkLabel(
        frame,
        text=main_text,
        font=ctk.CTkFont(size=13, weight="bold"),
        wraplength=400,
        justify="center",
    ).pack(pady=(12, 16), padx=12)

    btns = ctk.CTkFrame(frame, fg_color="transparent")
    btns.pack(pady=(0, 10))

    def do_retry():
        popup.destroy()
        if on_retry is not None:
            on_retry(list(casinos))

    ctk.CTkButton(btns, text="Retry", width=90, command=do_retry).pack(side="left", padx=(0, 10))
    ctk.CTkButton(btns, text="Ok", width=90, command=popup.destroy).pack(side="left")

    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")


def _on_ticket_timeouts(table_numbers):
    root.after(0, lambda t=list(table_numbers): show_jira_timeout_popup(t))


backend.set_ticket_timeout_callback(_on_ticket_timeouts)


def update_pat_button():
    """
    PAT colors: red = empty, green = Jira /myself returned 200, orange = stored but not verified.
    Network check runs in a thread so the UI stays responsive.
    """

    def apply_color(status: str):
        try:
            if not pat_button.winfo_exists():
                return
        except Exception:
            return
        if status == "empty":
            pat_button.configure(fg_color="#c0392b", hover_color="#a93226")
        elif status == "ok":
            pat_button.configure(fg_color="#2d7d2d", hover_color="#236b23")
        else:
            pat_button.configure(fg_color="#d35400", hover_color="#b84700")

    def work():
        try:
            status = backend.verifyPatStatus()
        except Exception:
            status = "invalid"
        root.after(0, lambda s=status: apply_color(s))

    threading.Thread(target=work, daemon=True).start()


def _hide_all_screens():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    signals_frame.pack_forget()
    game_frame.pack_forget()
    signal_ticket_frame.pack_forget()


def show_menu():
    _hide_all_screens()
    menu_frame.pack(expand=True, fill="both")
    root.geometry(f"400x{_MENU_HEIGHT}")
    menu_refresh_shift_label()
    update_pat_button()
    menu_refresh_signals_button()


def show_downtimes():
    _hide_all_screens()
    downtime_frame.pack(expand=True, fill="both")
    on_tab_change()


def show_payouts():
    _hide_all_screens()
    payouts_frame.pack(expand=True, fill="both")
    root.geometry("420x700")
    payouts_start_casinos_refresh()


def show_divide_refunds():
    _hide_all_screens()
    divide_refunds_frame.pack(expand=True, fill="both")
    root.geometry("420x440")


def show_kibana_filters():
    _hide_all_screens()
    kibana_frame.pack(expand=True, fill="both")
    kibana_ui.apply_geometry()


def show_description_copy():
    _hide_all_screens()
    description_copy_frame.pack(expand=True, fill="both")
    root.geometry("700x460")


def show_extension_missing_popup():
    messagebox.showwarning(
        "Signals",
        "Extension missing or not on. Please install/activate it in order to use this function.",
        parent=root,
    )


def on_signals_button():
    if not extension_bridge.extension_connected():
        logger.info("Signals pressed but TFA extension not connected")
        menu_refresh_signals_button()
        show_extension_missing_popup()
        return
    show_signals()


def show_signals():
    logger.info("Button pressed: Signals")
    if not extension_bridge.extension_connected():
        show_extension_missing_popup()
        return
    _hide_all_screens()
    signals_frame.pack(expand=True, fill="both")
    root.geometry("420x520")
    signals_refresh_list()
    # Quick inbox pull shortly after opening (don't wait for the normal 1.5s tick)
    root.after(500, lambda: _extension_poll_once(reschedule=False))


def show_game():
    logger.info("Button pressed: Game")
    _hide_all_screens()
    game_frame.pack(expand=True, fill="both")
    root.geometry("420x560")


def show_signal_ticket(sig=None):
    """Open ticket form for a signal (Ticket mode)."""
    logger.info(
        "Button pressed: Signal Ticket (id=%s)",
        (sig or {}).get("id") if isinstance(sig, dict) else None,
    )
    _hide_all_screens()
    signal_ticket_frame.pack(expand=True, fill="both")
    _signal_ticket_load(sig)
    _signal_ticket_apply_geometry()


back_button = ctk.CTkButton(top_frame, text="Back", width=80, command=show_menu)
back_button.pack(side="left", padx=(0, 10))

# ------------------ TABBED INTERFACE (DOWNTIMES SCREEN) ------------------ #

def _now_datetime_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _pack_datetime_entry_with_reset(
    parent,
    width=250,
    pady=(5, 15),
    anchor="center",
    now_fn=None,
    fill=False,
):
    """Date/time entry + blue refresh button that resets the field (same as open default)."""
    value_fn = now_fn or _now_datetime_str

    def _reset(entry=None):
        target = entry
        target.delete(0, "end")
        target.insert(0, value_fn())

    row = ctk.CTkFrame(parent, fg_color="transparent")
    if fill:
        row.pack(fill="x", pady=pady)
    else:
        row.pack(anchor=anchor, pady=pady)
    entry = ctk.CTkEntry(row, width=width)
    entry.insert(0, value_fn())
    if fill:
        entry.pack(side="left", fill="x", expand=True)
    else:
        entry.pack(side="left")
    btn = ctk.CTkButton(
        row,
        text="↻",
        width=32,
        height=28,
        fg_color="#1f6aa5",
        hover_color="#144870",
        font=ctk.CTkFont(size=16, weight="bold"),
        command=lambda e=entry: _reset(e),
    )
    btn.pack(side="left", padx=(6, 0))
    return entry


TAB_SIZES = {
    "Ongoing": "400x600",
    "Downtime": "400x600",
    "Daily Cleaning": "400x600",
}


def on_tab_change():
    selected_tab = tabview.get()
    if selected_tab == "Downtime" and dt_type_var.get() == "T3 request":
        root.geometry("400x700")
    else:
        geometry = TAB_SIZES.get(selected_tab, "400x560")
        root.geometry(geometry)


tabview = ctk.CTkTabview(
    downtime_frame,
    width=360,
    border_width=1,
    border_color=("gray70", "gray30"),
    command=on_tab_change,
)
tabview.pack(expand=True, fill="both", padx=20, pady=(5, 20))

tab_mute_close = tabview.add("Ongoing")
tab_downtime = tabview.add("Downtime")
tab_cleaning = tabview.add("Daily Cleaning")

tabview._segmented_button.configure(
    height=42,
    font=ctk.CTkFont(size=14, weight="bold"),
    border_width=4,
)

# ------------------ TAB 1: Ongoing ------------------ #
main_frame = ctk.CTkFrame(tab_mute_close, fg_color="transparent")
main_frame.pack(expand=True, fill="both", padx=10, pady=(10, 4))

ctk.CTkLabel(main_frame, text="Enter Table Number", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
table_entry = ctk.CTkEntry(main_frame, width=200, placeholder_text="")
table_entry.pack(pady=(5, 10), anchor="center")

ctk.CTkLabel(main_frame, text="Selected Tables:", font=ctk.CTkFont(weight="bold")).pack(anchor="center", pady=(10, 5))

selected_tables = []


def refresh_tables_display():
    tables_listbox.delete(0, "end")
    for t in selected_tables:
        tables_listbox.insert("end", t)


def remove_table(event=None):
    sel = tables_listbox.curselection()
    if sel:
        idx = sel[0]
        table_num = tables_listbox.get(idx)
        if table_num in selected_tables:
            selected_tables.remove(table_num)
            refresh_tables_display()


tables_frame = ctk.CTkFrame(main_frame, fg_color=("gray85", "gray25"), height=120, corner_radius=6)
tables_frame.pack(fill="x", pady=(0, 10))
tables_frame.pack_propagate(False)

tables_listbox = Listbox(tables_frame, height=3, font=("Segoe UI", 10), relief="flat", bg="#3d3d3d",
                        fg="white", selectbackground="#1f6aa5", selectforeground="white", activestyle="none",
                        highlightthickness=0)
tables_scrollbar = Scrollbar(tables_frame, orient="vertical", command=tables_listbox.yview,
                            bg="#2b2b2b", troughcolor="#1a1a1a", activebackground="#1f6aa5")
tables_listbox.configure(yscrollcommand=tables_scrollbar.set)
tables_listbox.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=2)
tables_scrollbar.pack(side="right", fill="y", padx=(0, 2), pady=2)
tables_listbox.bind("<Double-Button-1>", remove_table)


def add_table(event=None):
    table_number = table_entry.get().strip()
    if table_number:
        selected_tables.append(table_number)
        table_entry.delete(0, "end")
        refresh_tables_display()


table_entry.bind("<Return>", add_table)

ctk.CTkLabel(main_frame, text="Muted/closed time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center", pady=(15, 5))
datetime_entry = _pack_datetime_entry_with_reset(main_frame, width=250, pady=(0, 15))

buttons_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
buttons_frame.pack(anchor="center", pady=(0, 1))


def _resolve_tables(tables):
    """Split a list of tables into (valid_tables, missing_tables)."""
    valid_tables = []
    missing_tables = []
    for t in tables:
        try:
            current_table, _, __ = backend.getTable(t)
        except Exception as e:
            logger.error("Unexpected error calling getTable for %s: %s", t, e)  # FIX #3
            current_table = -1
        if current_table == -1:
            missing_tables.append(t)
        else:
            valid_tables.append(t)
    return valid_tables, missing_tables


def _remove_tables_from_selection(selection_list, tables, refresh_fn):
    remove_set = {str(t) for t in tables}
    kept = [t for t in selection_list if str(t) not in remove_set]
    if len(kept) != len(selection_list):
        selection_list[:] = kept
        refresh_fn()


_maintenance_job_busy = False
_maintenance_action_buttons = []  # list of (button, idle_text)


def _register_maintenance_button(button, idle_text):
    _maintenance_action_buttons.append((button, idle_text))


def _set_maintenance_buttons_busy(busy: bool):
    for button, idle_text in _maintenance_action_buttons:
        try:
            if not button.winfo_exists():
                continue
        except Exception:
            continue
        try:
            if busy:
                button.configure(state="disabled", text="Creating…")
            else:
                button.configure(state="normal", text=idle_text)
        except Exception:
            pass


def _try_begin_maintenance_job(action_name: str) -> bool:
    """Return True if a new maintenance job may start; False if one is already running."""
    global _maintenance_job_busy
    if _maintenance_job_busy:
        logger.warning("%s ignored — a maintenance ticket job is already in progress", action_name)
        return False
    _maintenance_job_busy = True
    _set_maintenance_buttons_busy(True)
    show_creating_tickets_overlay()
    return True


def _end_maintenance_job():
    global _maintenance_job_busy
    _maintenance_job_busy = False
    _set_maintenance_buttons_busy(False)
    hide_creating_tickets_overlay()


def _make_success_clearer(selection_list, refresh_fn):
    """Clear a table from the selected list as soon as its ticket create succeeds."""

    def on_table_done(table_num, rc):
        if rc != 0:
            return

        def clear():
            _remove_tables_from_selection(selection_list, [table_num], refresh_fn)

        root.after(0, clear)

    return on_table_done


def _finish_maintenance_batch(
    *,
    valid_tables,
    missing_tables,
    result,
    selection_list,
    refresh_fn,
    sticky_message_builder=None,
    on_retry=None,
):
    """Clear only successes; show bad-request Retry/Ok and/or timeout / success popups."""
    errors = list(result.get("errors") or [])
    timeouts = list(result.get("timeouts") or [])
    failed_set = set(errors) | set(timeouts)
    succeeded = [t for t in valid_tables if str(t) not in failed_set and t not in failed_set]

    # Successes may already have been cleared progressively; this is a safe final sync.
    _remove_tables_from_selection(selection_list, succeeded, refresh_fn)

    if sticky_message_builder and succeeded:
        message = sticky_message_builder(succeeded)
        logger.debug("Copied to clipboard: %s", message)
        pyperclip.copy(message)

    if missing_tables:
        show_tables_not_found_popup(missing_tables, had_success=bool(succeeded))

    if timeouts:
        play_nudge_sound()
        show_jira_timeout_popup(timeouts, on_retry=on_retry)

    if errors:
        if not timeouts:
            play_nudge_sound()
        show_ticket_bad_request_popup(errors, on_retry=on_retry)
    elif not timeouts and not missing_tables and succeeded:
        play_sound()
        show_tickets_created_popup()
    elif not timeouts and not missing_tables and not succeeded and not errors:
        # Nothing attempted (shouldn't happen often)
        pass
    elif missing_tables and not timeouts and not errors:
        # Partial / none found — already showed not-found popup
        play_nudge_sound()


def mute_tables(tables_override=None):
    if tables_override is None:
        logger.info("Button pressed: Mute")
    else:
        logger.info("Retry pressed: Mute (tables=%s)", tables_override)
    logger.info("Mute requested for tables: %s", tables_override or selected_tables)
    if not _try_begin_maintenance_job("Mute"):
        return
    tables = list(tables_override) if tables_override is not None else list(selected_tables)
    valid_tables, missing_tables = _resolve_tables(tables)

    if not valid_tables:
        _end_maintenance_job()
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)
        return

    datetime_value = datetime_entry.get()
    on_done = _make_success_clearer(selected_tables, refresh_tables_display)

    def work():
        try:
            result = backend.mute(valid_tables, datetime_value, on_table_done=on_done)
        except Exception:
            logger.exception("Mute job failed")
            root.after(0, _end_maintenance_job)
            return

        def finish():
            try:
                def sticky(succeeded):
                    message = (
                        "Hello @servicedesk, please add sticky note for following tables "
                        "operating with no audio:"
                    )
                    for x in succeeded:
                        message = message + " " + x + ","
                    return message[:-1] + ". Thank you!"

                _finish_maintenance_batch(
                    valid_tables=valid_tables,
                    missing_tables=missing_tables,
                    result=result,
                    selection_list=selected_tables,
                    refresh_fn=refresh_tables_display,
                    sticky_message_builder=sticky,
                    on_retry=mute_tables,
                )
            finally:
                _end_maintenance_job()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


def close_tables(tables_override=None):
    if tables_override is None:
        logger.info("Button pressed: Close")
    else:
        logger.info("Retry pressed: Close (tables=%s)", tables_override)
    logger.info("Close requested for tables: %s", tables_override or selected_tables)
    if not _try_begin_maintenance_job("Close"):
        return
    tables = list(tables_override) if tables_override is not None else list(selected_tables)
    valid_tables, missing_tables = _resolve_tables(tables)

    if not valid_tables:
        _end_maintenance_job()
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)
        return

    datetime_value = datetime_entry.get()
    on_done = _make_success_clearer(selected_tables, refresh_tables_display)

    def work():
        try:
            result = backend.close(valid_tables, datetime_value, on_table_done=on_done)
        except Exception:
            logger.exception("Close job failed")
            root.after(0, _end_maintenance_job)
            return

        def finish():
            try:
                _finish_maintenance_batch(
                    valid_tables=valid_tables,
                    missing_tables=missing_tables,
                    result=result,
                    selection_list=selected_tables,
                    refresh_fn=refresh_tables_display,
                    on_retry=close_tables,
                )
            finally:
                _end_maintenance_job()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


mute_btn = ctk.CTkButton(
    buttons_frame,
    text="Mute",
    width=140,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=mute_tables,
)
mute_btn.pack(side="left", padx=(0, 10))
_register_maintenance_button(mute_btn, "Mute")

close_btn = ctk.CTkButton(
    buttons_frame,
    text="Close",
    width=140,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=close_tables,
)
close_btn.pack(side="left")
_register_maintenance_button(close_btn, "Close")


def lr_auto_mode(tables_override=None):
    if tables_override is None:
        logger.info("Button pressed: LR-AutoMode")
    else:
        logger.info("Retry pressed: LR-AutoMode (tables=%s)", tables_override)
    logger.info("Auto requested for tables: %s", tables_override or selected_tables)
    if not _try_begin_maintenance_job("LR-AutoMode"):
        return
    tables = list(tables_override) if tables_override is not None else list(selected_tables)
    valid_tables, missing_tables = _resolve_tables(tables)

    if not valid_tables:
        _end_maintenance_job()
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)
        return

    datetime_value = datetime_entry.get()
    on_done = _make_success_clearer(selected_tables, refresh_tables_display)

    def work():
        try:
            result = backend.autoRoulette(valid_tables, datetime_value, on_table_done=on_done)
        except Exception:
            logger.exception("LR-AutoMode job failed")
            root.after(0, _end_maintenance_job)
            return

        def finish():
            try:
                def sticky(succeeded):
                    message = (
                        "Hello @servicedesk, please add sticky note for following LR tables "
                        "operating with no game host:"
                    )
                    for x in succeeded:
                        message = message + " " + x + ","
                    return message[:-1] + ". Thank you!"

                _finish_maintenance_batch(
                    valid_tables=valid_tables,
                    missing_tables=missing_tables,
                    result=result,
                    selection_list=selected_tables,
                    refresh_fn=refresh_tables_display,
                    sticky_message_builder=sticky,
                    on_retry=lr_auto_mode,
                )
            finally:
                _end_maintenance_job()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


lr_auto_btn = ctk.CTkButton(
    main_frame,
    text="LR-AutoMode",
    width=200,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=lr_auto_mode,
)
lr_auto_btn.pack(anchor="center", pady=(6, 4))
_register_maintenance_button(lr_auto_btn, "LR-AutoMode")

# ------------------ TAB 2: DOWNTIME ------------------ #
DT_TYPE_OPTIONS = [
    ("SOS", 0),
    ("T3 request", 1),
    ("Wheel re-level", 2),
    ("Layout Change", 3),
    ("Facility request", 4),
]

second_main = ctk.CTkFrame(tab_downtime, fg_color="transparent")
second_main.pack(expand=True, fill="both", padx=10, pady=10)

ctk.CTkLabel(second_main, text="Table Number", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
table2_entry = ctk.CTkEntry(second_main, width=200)
table2_entry.pack(pady=(5, 15), anchor="center")

ctk.CTkLabel(second_main, text="Start Time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
start_time_entry = _pack_datetime_entry_with_reset(second_main, width=250, pady=(5, 15))

ctk.CTkLabel(second_main, text="End Time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
end_time_entry = _pack_datetime_entry_with_reset(second_main, width=250, pady=(5, 15))

ctk.CTkLabel(second_main, text="Game ID (Optional)", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
gameid_entry = ctk.CTkEntry(second_main, width=200)
gameid_entry.pack(pady=(5, 15), anchor="center")

dt_type_label_widget = ctk.CTkLabel(second_main, text="DT Type", font=ctk.CTkFont(weight="bold"))
dt_type_label_widget.pack(anchor="center")
dt_type_var = ctk.StringVar(value=DT_TYPE_OPTIONS[0][0])
dt_type_dropdown = ctk.CTkOptionMenu(second_main, width=200, variable=dt_type_var, values=[opt[0] for opt in DT_TYPE_OPTIONS])
dt_type_dropdown.pack(pady=(5, 20), anchor="center")

# Description field (T3 request only)
dt_description_label = ctk.CTkLabel(second_main, text="Description", font=ctk.CTkFont(weight="bold"))
dt_description_entry = ctk.CTkTextbox(second_main, width=300, height=80)

def show_description_required_popup():
    popup = ctk.CTkToplevel(root)
    popup.title("")
    popup.geometry("280x80")
    popup.transient(root)
    popup.overrideredirect(True)
    frame = ctk.CTkFrame(popup, fg_color=("gray90", "gray20"), corner_radius=8, border_width=1, border_color=("gray70", "gray30"))
    frame.pack(fill="both", expand=True, padx=8, pady=8)
    ctk.CTkLabel(frame, text="Description is required for T3 requests.", font=ctk.CTkFont(size=13)).pack(expand=True, pady=15, padx=20)
    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")
    popup.after(2000, popup.destroy)

def on_dt_type_change(value):
    if value == "T3 request":
        dt_description_label.pack(anchor="center", pady=(0, 5), before=dt_type_label_widget)
        dt_description_entry.pack(anchor="center", pady=(0, 15), before=dt_type_label_widget)
        root.geometry("400x700")
    else:
        dt_description_label.pack_forget()
        dt_description_entry.pack_forget()
        root.geometry("400x600")

dt_type_dropdown.configure(command=on_dt_type_change)


def _valid_ticket_time_range(start_time, end_time):
    try:
        start = datetime.strptime(start_time.strip(), "%Y-%m-%d %H:%M")
        end = datetime.strptime(end_time.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        messagebox.showerror("Invalid time", "Enter start and end times as YYYY-MM-DD HH:MM.")
        return False
    if start > end:
        messagebox.showerror("Invalid time", "Start time cannot be later than end time.")
        return False
    return True


def create_downtime():
    logger.info("Button pressed: Create Downtime")
    table = table2_entry.get().strip()
    start_time = start_time_entry.get()
    end_time = end_time_entry.get()
    game_id = gameid_entry.get()
    dt_label = dt_type_var.get()
    logger.info("Downtime requested - table: %s, start: %s, end: %s, game_id: %s", table, start_time, end_time, game_id)

    if not table:
        logger.warning("Downtime submitted with no table number")
        return

    if not _valid_ticket_time_range(start_time, end_time):
        return

    if not _try_begin_maintenance_job("Downtime"):
        return

    if dt_label == "T3 request":
        description = dt_description_entry.get("1.0", "end").strip()
        if not description:
            _end_maintenance_job()
            show_description_required_popup()
            return
    else:
        description = ""

    try:
        current_table, _, __ = backend.getTable(table)
    except Exception as e:
        logger.error("Unexpected error calling getTable for %s: %s", table, e)
        current_table = -1

    if current_table == -1:
        _end_maintenance_job()
        show_tables_not_found_popup([table], had_success=False)
        return

    dt_type = next(v for label, v in DT_TYPE_OPTIONS if label == dt_label)

    def work():
        try:
            rc = backend.dt(table, start_time, end_time, game_id, dt_type, description)
        except Exception:
            logger.exception("Downtime job failed")
            root.after(0, _end_maintenance_job)
            return

        def finish():
            try:
                if rc == 0:
                    table2_entry.delete(0, "end")
                    gameid_entry.delete(0, "end")
                    dt_description_entry.delete("1.0", "end")
                    play_sound()
                    show_tickets_created_popup()
                elif rc == -2:
                    play_nudge_sound()
                    show_jira_timeout_popup([table], on_retry=lambda *_: create_downtime())
                else:
                    play_nudge_sound()
                    show_ticket_bad_request_popup([table], on_retry=lambda *_: create_downtime())
            finally:
                _end_maintenance_job()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


downtime_create_btn = ctk.CTkButton(
    second_main,
    text="Create Downtime",
    width=200,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=create_downtime,
)
downtime_create_btn.pack(anchor="center")
_register_maintenance_button(downtime_create_btn, "Create Downtime")

# ------------------ TAB 3: DAILY CLEANING ------------------ #
cleaning_frame = ctk.CTkFrame(tab_cleaning, fg_color="transparent")
cleaning_frame.pack(expand=True, fill="both", padx=10, pady=10)

ctk.CTkLabel(cleaning_frame, text="Enter Table Number", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
cleaning_table_entry = ctk.CTkEntry(cleaning_frame, width=200, placeholder_text="")
cleaning_table_entry.pack(pady=(5, 10), anchor="center")

ctk.CTkLabel(cleaning_frame, text="Selected Tables:", font=ctk.CTkFont(weight="bold")).pack(anchor="center", pady=(10, 5))

selected_tables_cleaning = []


def refresh_cleaning_tables_display():
    cleaning_tables_listbox.delete(0, "end")
    for t in selected_tables_cleaning:
        cleaning_tables_listbox.insert("end", t)


def remove_cleaning_table(event=None):
    sel = cleaning_tables_listbox.curselection()
    if sel:
        idx = sel[0]
        table_num = cleaning_tables_listbox.get(idx)
        if table_num in selected_tables_cleaning:
            selected_tables_cleaning.remove(table_num)
            logger.debug("Removed table from cleaning list: %s", table_num)
            refresh_cleaning_tables_display()


cleaning_tables_frame = ctk.CTkFrame(cleaning_frame, fg_color=("gray85", "gray25"), height=80, corner_radius=6)
cleaning_tables_frame.pack(fill="x", pady=(0, 10))
cleaning_tables_frame.pack_propagate(False)

cleaning_tables_listbox = Listbox(cleaning_tables_frame, height=3, font=("Segoe UI", 10), relief="flat", bg="#3d3d3d",
                                  fg="white", selectbackground="#1f6aa5", selectforeground="white", activestyle="none",
                                  highlightthickness=0)
cleaning_tables_scrollbar = Scrollbar(cleaning_tables_frame, orient="vertical", command=cleaning_tables_listbox.yview,
                                      bg="#2b2b2b", troughcolor="#1a1a1a", activebackground="#1f6aa5")
cleaning_tables_listbox.configure(yscrollcommand=cleaning_tables_scrollbar.set)
cleaning_tables_listbox.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=2)
cleaning_tables_scrollbar.pack(side="right", fill="y", padx=(0, 2), pady=2)
cleaning_tables_listbox.bind("<Double-Button-1>", remove_cleaning_table)


def add_cleaning_table(event=None):
    table_number = cleaning_table_entry.get().strip()
    if table_number:
        selected_tables_cleaning.append(table_number)
        logger.debug("Added table to cleaning list: %s", table_number)
        cleaning_table_entry.delete(0, "end")
        refresh_cleaning_tables_display()


cleaning_table_entry.bind("<Return>", add_cleaning_table)

ctk.CTkLabel(cleaning_frame, text="Start Time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center", pady=(15, 5))
cleaning_start_time_entry = _pack_datetime_entry_with_reset(
    cleaning_frame, width=250, pady=(0, 15)
)

ctk.CTkLabel(cleaning_frame, text="End Time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
cleaning_end_time_entry = _pack_datetime_entry_with_reset(
    cleaning_frame, width=250, pady=(5, 20)
)


def create_cleaning(tables_override=None):
    if tables_override is None:
        logger.info("Button pressed: Create Daily Cleaning")
    else:
        logger.info("Retry pressed: Create Daily Cleaning (tables=%s)", tables_override)
    logger.info("Cleaning requested for tables: %s", tables_override or selected_tables_cleaning)
    start_time = cleaning_start_time_entry.get()
    end_time = cleaning_end_time_entry.get()
    if not _valid_ticket_time_range(start_time, end_time):
        return
    if not _try_begin_maintenance_job("Cleaning"):
        return
    tables = list(tables_override) if tables_override is not None else list(selected_tables_cleaning)
    valid_tables, missing_tables = _resolve_tables(tables)

    if not valid_tables:
        _end_maintenance_job()
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)
        return

    on_done = _make_success_clearer(selected_tables_cleaning, refresh_cleaning_tables_display)

    def work():
        try:
            result = backend.cleaning(
                valid_tables, start_time, end_time, on_table_done=on_done
            )
        except Exception:
            logger.exception("Cleaning job failed")
            root.after(0, _end_maintenance_job)
            return

        def finish():
            try:
                _finish_maintenance_batch(
                    valid_tables=valid_tables,
                    missing_tables=missing_tables,
                    result=result,
                    selection_list=selected_tables_cleaning,
                    refresh_fn=refresh_cleaning_tables_display,
                    on_retry=create_cleaning,
                )
            finally:
                _end_maintenance_job()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


cleaning_create_btn = ctk.CTkButton(
    cleaning_frame,
    text="Create Daily Cleaning",
    width=200,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=create_cleaning,
)
cleaning_create_btn.pack(anchor="center")
_register_maintenance_button(cleaning_create_btn, "Create Daily Cleaning")

# ------------------ MAIN MENU LAYOUT ------------------ #
menu_footer = ctk.CTkFrame(menu_frame, fg_color="transparent")
_footer_muted = ("gray45", "gray58")
ctk.CTkLabel(
    menu_footer,
    text="Made by Eduardo Vieira & Alin Ciosici",
    font=ctk.CTkFont(size=11),
    text_color=_footer_muted,
    justify="center",
).pack()
ctk.CTkLabel(
    menu_footer,
    text="v1.4.0e",
    font=ctk.CTkFont(size=11),
    text_color=_footer_muted,
    justify="center",
).pack()

menu_location_bar = ctk.CTkFrame(menu_frame, fg_color="transparent")
# ~400px window minus horizontal padding → wrap so long location lists stay on screen
_MENU_LOCATIONS_WRAP = 350
menu_shift_row = ctk.CTkFrame(menu_location_bar, fg_color="transparent")
menu_shift_row.pack(anchor="w", padx=20, pady=(0, 4))
menu_shift_label = ctk.CTkLabel(
    menu_shift_row,
    text="Shift date: —",
    font=ctk.CTkFont(size=12),
    anchor="w",
)
menu_shift_label.pack(side="left")
_menu_shift_tz_updating = False


def menu_on_shift_tz_selected(choice):
    global _menu_shift_tz_updating
    if _menu_shift_tz_updating:
        return
    raw = (choice or "").strip()
    if raw.lower() in ("auto", "pc time") or not raw:
        backend.save_shift_timezone(None)
    elif not backend.save_shift_timezone(raw):
        messagebox.showerror("Timezone", "Pick a value like UTC, UTC+1, or UTC-5.")
        menu_refresh_shift_label()
        return
    menu_refresh_shift_label()


menu_shift_tz_combo = ctk.CTkComboBox(
    menu_shift_row,
    values=backend.shift_utc_offset_options(),
    width=78,
    height=24,
    font=ctk.CTkFont(size=12),
    dropdown_font=ctk.CTkFont(size=12),
    command=menu_on_shift_tz_selected,
)
menu_shift_tz_combo.pack(side="left", padx=(4, 0))
menu_locations_summary_label = ctk.CTkLabel(
    menu_location_bar,
    text="Location(s) selected: none",
    font=ctk.CTkFont(size=12),
    anchor="w",
    justify="left",
    wraplength=_MENU_LOCATIONS_WRAP,
)
menu_locations_summary_label.pack(anchor="w", padx=20, pady=(0, 4), fill="x")
menu_last_update_label = ctk.CTkLabel(
    menu_location_bar,
    text="Last table update: -",
    font=ctk.CTkFont(size=12),
    anchor="w",
)
menu_last_update_label.pack(anchor="w", padx=20, pady=(0, 8))

menu_location_buttons_row = ctk.CTkFrame(menu_location_bar, fg_color="transparent")
_MENU_BTN_ROW_PACK = {"anchor": "center", "pady": (0, 10)}
menu_location_buttons_row.pack(**_MENU_BTN_ROW_PACK)

menu_tables_progress_container = ctk.CTkFrame(menu_location_bar, fg_color="transparent")
menu_tables_fetch_label = ctk.CTkLabel(
    menu_tables_progress_container,
    text="Updating tables… (00:00)",
    font=ctk.CTkFont(size=11),
)
menu_tables_fetch_label.pack(anchor="w", padx=20, pady=(0, 4))
menu_tables_progress_bar = ctk.CTkProgressBar(
    menu_tables_progress_container,
    width=300,
    mode="indeterminate",
)
menu_tables_progress_bar.pack(padx=20, anchor="w")
menu_tables_warning_label = ctk.CTkLabel(
    menu_tables_progress_container,
    text="",
    font=ctk.CTkFont(size=11),
    text_color=("orange", "orange"),
    wraplength=350,
    justify="left",
    anchor="w",
)
menu_tables_warning_label.pack(anchor="w", padx=20, pady=(4, 0), fill="x")

# Latest fetch: display name -> BODATA object key (from fetch.fetchStudios)
menu_studios_fetched: dict = {}
menu_tables_fetch_ui = {
    "busy": False,
    "started_at": None,
    "timer_after_id": None,
    "warned": False,
    "activity_text": "Updating tables…",
    "warning_text": "Note: if tables update takes more than 1min 30s, Jira might be experiencing issues.",
}


def _menu_stop_fetch_timer():
    aid = menu_tables_fetch_ui.get("timer_after_id")
    if aid is not None:
        try:
            root.after_cancel(aid)
        except Exception:
            pass
    menu_tables_fetch_ui["timer_after_id"] = None


def _menu_tick_fetch_elapsed():
    if not menu_tables_fetch_ui["busy"]:
        menu_tables_fetch_ui["timer_after_id"] = None
        return
    started = menu_tables_fetch_ui.get("started_at")
    if started is None:
        menu_tables_fetch_ui["timer_after_id"] = root.after(1000, _menu_tick_fetch_elapsed)
        return
    elapsed_s = int(max(0, time.monotonic() - started))
    mm, ss = divmod(elapsed_s, 60)
    base = menu_tables_fetch_ui.get("activity_text", "Updating…")
    menu_tables_fetch_label.configure(text=f"{base} ({mm:02d}:{ss:02d})")
    if elapsed_s >= 90 and not menu_tables_fetch_ui.get("warned"):
        menu_tables_fetch_ui["warned"] = True
        menu_tables_warning_label.configure(text=menu_tables_fetch_ui.get("warning_text", ""))
    menu_tables_fetch_ui["timer_after_id"] = root.after(1000, _menu_tick_fetch_elapsed)


def menu_refresh_last_update_label():
    ts = fetch.format_tables_csv_mtime()
    if ts:
        menu_last_update_label.configure(text=f"Last update: {ts}")
    else:
        menu_last_update_label.configure(text="Last update: —")


def menu_tables_fetch_start_ui(activity_text="Updating tables…", warning_text=None):
    menu_tables_fetch_ui["busy"] = True
    menu_tables_fetch_ui["warned"] = False
    menu_tables_fetch_ui["started_at"] = time.monotonic()
    menu_tables_fetch_ui["activity_text"] = activity_text
    menu_tables_fetch_ui["warning_text"] = (
        warning_text
        if warning_text is not None
        else "Note: if tables update takes more than 1min 30s, Jira might be experiencing issues."
    )
    if menu_frame.winfo_ismapped():
        root.geometry(f"400x{_MENU_HEIGHT + _MENU_TABLES_FETCH_EXTRA_H}")
    menu_tables_progress_container.pack(fill="x", pady=(0, 4), after=menu_location_buttons_row)
    menu_tables_fetch_label.configure(text=f"{menu_tables_fetch_ui['activity_text']} (00:00)")
    menu_tables_warning_label.configure(text="")
    _menu_stop_fetch_timer()
    _menu_tick_fetch_elapsed()
    try:
        menu_tables_progress_bar.start()
    except Exception:
        pass
    try:
        menu_select_location_btn.configure(state="disabled")
        menu_update_location_btn.configure(state="disabled")
    except Exception:
        pass


def menu_tables_fetch_finish_ui(return_code: int, error_title="Tables", error_text=None):
    menu_tables_fetch_ui["busy"] = False
    menu_tables_fetch_ui["started_at"] = None
    _menu_stop_fetch_timer()
    try:
        menu_tables_progress_bar.stop()
    except Exception:
        pass
    menu_tables_progress_container.pack_forget()
    if menu_frame.winfo_ismapped():
        root.geometry(f"400x{_MENU_HEIGHT}")
    try:
        menu_select_location_btn.configure(state="normal")
        menu_update_location_btn.configure(state="normal")
    except Exception:
        pass
    menu_refresh_last_update_label()
    if return_code == -2:
        messagebox.showerror(
            error_title,
            "Updating table list was not possible. Please check if there are currently any issues with Jira.",
        )
    elif return_code == -1:
        msg = error_text or "Failed to download tables. Check if PAT is expired if Jira has issues. Close the tables.csv file if open"
        messagebox.showerror(error_title, msg)


def menu_run_fetch_tables_async():
    if menu_tables_fetch_ui["busy"]:
        return
    pat = backend.getPAT()
    if not pat:
        messagebox.showerror("PAT", "Configure PAT first (PAT button).")
        return
    locs = backend.load_studio_locations()
    if not locs:
        messagebox.showinfo("Tables", "Select at least one location first.")
        return
    keys = [x["bodata_key"] for x in locs if x.get("bodata_key")]
    if not keys:
        messagebox.showinfo("Tables", "No studio keys in saved preferences.")
        return

    menu_tables_fetch_start_ui()

    def work():
        try:
            rc = fetch.fetchTables(keys, pat)
        except Exception as e:
            logger.exception("fetchTables failed: %s", e)
            rc = -1
        root.after(0, lambda r=rc: menu_tables_fetch_finish_ui(r))

    threading.Thread(target=work, daemon=True).start()


def menu_update_locations_click():
    menu_run_fetch_tables_async()


def menu_refresh_shift_label():
    global _menu_shift_tz_updating
    try:
        backend.reset_local_timezone_cache()
        info = backend.get_shift_display()
        menu_shift_label.configure(
            text=f"Local Time: {info['date']} ({info['name']}) ·"
        )
        saved = backend.load_shift_timezone()
        combo_val = saved if saved else "PC time"
        if menu_shift_tz_combo.get() != combo_val:
            _menu_shift_tz_updating = True
            try:
                menu_shift_tz_combo.set(combo_val)
            finally:
                _menu_shift_tz_updating = False
        if info.get("using_utc_fallback"):
            menu_shift_label.configure(text_color=("orange", "orange"))
            menu_shift_tz_combo.configure(text_color=("orange", "orange"))
        else:
            menu_shift_label.configure(text_color=("gray10", "gray90"))
            menu_shift_tz_combo.configure(text_color=("gray10", "gray90"))
    except Exception:
        menu_shift_label.configure(text="Shift date: —")
        menu_shift_label.configure(text_color=("orange", "orange"))
        menu_shift_tz_combo.configure(text_color=("orange", "orange"))


def menu_refresh_shift_label_safe():
    """Refresh shift label on the UI thread (safe from worker threads)."""
    if threading.current_thread() is threading.main_thread():
        menu_refresh_shift_label()
    else:
        root.after(0, menu_refresh_shift_label)


backend.register_shift_ui_refresh(menu_refresh_shift_label_safe)


def menu_refresh_locations_summary():
    locs = backend.load_studio_locations()
    if not locs:
        menu_locations_summary_label.configure(text="Location(s) selected: none")
        return
    names = [x["name"] for x in locs]
    menu_locations_summary_label.configure(text="Location(s) selected: " + ", ".join(names))


def menu_show_studio_pick_dialog():
    if not menu_studios_fetched:
        return
    win = ctk.CTkToplevel(root)
    win.title("Select location")
    win.geometry("440x520")
    win.transient(root)
    win.grab_set()

    scroll = ctk.CTkScrollableFrame(win, height=400)
    scroll.pack(fill="both", expand=True, padx=12, pady=(12, 8))

    ctk.CTkLabel(
        scroll,
        text="Studios (select any that apply)",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="w", pady=(0, 8))

    saved_names = {x["name"] for x in backend.load_studio_locations()}
    name_vars: dict = {}
    for name in sorted(menu_studios_fetched.keys(), key=str.casefold):
        var = ctk.BooleanVar(value=name in saved_names)
        name_vars[name] = var
        ctk.CTkCheckBox(scroll, text=name, variable=var).pack(anchor="w", padx=(4, 0), pady=2)

    btns = ctk.CTkFrame(win, fg_color="transparent")
    btns.pack(fill="x", padx=12, pady=(0, 12))

    def confirm():
        picked = [
            {"name": n, "bodata_key": menu_studios_fetched[n]}
            for n in name_vars
            if name_vars[n].get()
        ]
        backend.save_studio_locations(picked)
        menu_refresh_locations_summary()
        menu_refresh_shift_label()
        win.destroy()
        if picked:
            menu_run_fetch_tables_async()

    ctk.CTkButton(btns, text="Cancel", width=100, command=win.destroy).pack(side="right", padx=(8, 0))
    ctk.CTkButton(btns, text="OK", width=100, command=confirm).pack(side="right")


def menu_on_studios_fetched(data):
    try:
        if menu_select_location_btn.winfo_exists():
            menu_select_location_btn.configure(text="Select location", state="normal")
    except Exception:
        return
    if data is None:
        messagebox.showerror("Locations", "Failed to fetch studios from Jira. Check if PAT is expired or Jira has issues.")
        return
    menu_studios_fetched.clear()
    for k, v in (data or {}).items():
        if k is not None and v is not None:
            ks, vs = str(k).strip(), str(v).strip()
            if ks and vs:
                menu_studios_fetched[ks] = vs
    if not menu_studios_fetched:
        messagebox.showinfo("Locations", "No studios were returned.")
        return
    menu_show_studio_pick_dialog()


def menu_select_location_click():
    try:
        if str(menu_select_location_btn.cget("state")) == "disabled":
            return
    except Exception:
        return
    if not backend.getPAT():
        messagebox.showerror("PAT", "Configure PAT first (PAT button).")
        return
    menu_select_location_btn.configure(text="Loading", state="disabled")

    def work():
        pat = backend.getPAT()
        data = fetch.fetchStudios(pat) if pat else None
        root.after(0, lambda d=data: menu_on_studios_fetched(d))

    threading.Thread(target=work, daemon=True).start()


menu_select_location_btn = ctk.CTkButton(
    menu_location_buttons_row,
    text="Select location",
    width=130,
    command=menu_select_location_click,
)
menu_select_location_btn.pack(side="left", padx=(0, 8))
menu_update_location_btn = ctk.CTkButton(
    menu_location_buttons_row,
    text="Update",
    width=100,
    command=menu_update_locations_click,
)
menu_update_location_btn.pack(side="left")

menu_refresh_locations_summary()
menu_refresh_shift_label()
menu_refresh_last_update_label()

# Bottom stack: credits at the very bottom, location bar above it, main content fills the rest.
menu_footer.pack(side="bottom", fill="x", pady=(0, 8))
menu_location_bar.pack(side="bottom", fill="x", pady=(0, 4))

menu_content = ctk.CTkFrame(menu_frame, fg_color="transparent")
menu_content.pack(expand=True, fill="both")

menu_title = ctk.CTkLabel(menu_content, text="Ticket Factory", font=ctk.CTkFont(size=22, weight="bold"))
menu_title.pack(pady=(36, 10))

pat_button = ctk.CTkButton(menu_content, text="PAT", width=88, command=open_pat_window)
pat_button.pack(pady=(0, 14))

_MENU_BTN = {"width": 180, "height": 36, "font": ctk.CTkFont(size=14, weight="bold")}

menu_subtitle = ctk.CTkLabel(menu_content, text="Choose a module:", font=ctk.CTkFont(size=14))
menu_subtitle.pack(pady=(0, 6))

ctk.CTkButton(menu_content, text="Payouts", command=show_payouts, **_MENU_BTN).pack(pady=6)
ctk.CTkButton(menu_content, text="Maintenance", command=show_downtimes, **_MENU_BTN).pack(pady=6)

menu_signals_row = ctk.CTkFrame(menu_content, fg_color="transparent")
menu_signals_row.pack(pady=6)
menu_signals_btn = ctk.CTkButton(
    menu_signals_row,
    text="Signals",
    command=on_signals_button,
    width=86,
    height=36,
    font=ctk.CTkFont(size=14, weight="bold"),
)
menu_signals_btn.pack(side="left", padx=(0, 8))
_menu_signals_btn_colors = {
    "fg_color": menu_signals_btn.cget("fg_color"),
    "hover_color": menu_signals_btn.cget("hover_color"),
    "text_color": menu_signals_btn.cget("text_color"),
}


def menu_refresh_signals_button():
    """Gray out Signals when TFA WebSocket is not connected; still clickable for the popup."""
    try:
        if not menu_signals_btn.winfo_exists():
            return
    except Exception:
        return
    if extension_bridge.extension_connected():
        menu_signals_btn.configure(**_menu_signals_btn_colors)
    else:
        menu_signals_btn.configure(
            fg_color=("gray70", "gray35"),
            hover_color=("gray60", "gray45"),
            text_color=("gray40", "gray60"),
        )


def _menu_signals_presence_tick():
    try:
        if menu_frame.winfo_ismapped():
            menu_refresh_signals_button()
    except Exception:
        pass
    root.after(2000, _menu_signals_presence_tick)


ctk.CTkButton(
    menu_signals_row,
    text="Game",
    command=show_game,
    width=86,
    height=36,
    font=ctk.CTkFont(size=14, weight="bold"),
).pack(side="left")

menu_tools_row = ctk.CTkFrame(menu_content, fg_color="transparent")
menu_tools_row.pack(pady=6)
_MENU_BTN_HALF = {"height": 36, "font": ctk.CTkFont(size=14, weight="bold")}
ctk.CTkButton(
    menu_tools_row,
    text="Kibana",
    command=show_kibana_filters,
    width=86,
    **_MENU_BTN_HALF,
).pack(side="left", padx=(0, 8))
ctk.CTkButton(
    menu_tools_row,
    text="Description copy",
    command=show_description_copy,
    width=170,
    **_MENU_BTN_HALF,
).pack(side="left")


# ------------------ DESCRIPTION COPY SCREEN LAYOUT ------------------ #
description_copy_outer = ctk.CTkFrame(description_copy_frame, fg_color="transparent")
description_copy_outer.pack(expand=True, fill="both", padx=12, pady=10)

description_copy_top = ctk.CTkFrame(description_copy_outer, fg_color="transparent")
description_copy_top.pack(fill="x", pady=(0, 8))

ctk.CTkLabel(
    description_copy_top,
    text="Description copy",
    font=ctk.CTkFont(size=20, weight="bold"),
).pack(side="left")
ctk.CTkButton(description_copy_top, text="Back", width=80, command=show_menu).pack(side="right")

description_copy_content = ctk.CTkFrame(description_copy_outer, fg_color="transparent")
description_copy_content.pack(expand=True, fill="both")
descriptioncopy.build_description_copy_ui(description_copy_content, root)


# ------------------ KIBANA FILTERS SCREEN LAYOUT ------------------ #
kibana_ui = kibana.build_kibana_ui(kibana_frame, root, on_back=show_menu)


# ------------------ GAME SCREEN ------------------ #
# Crazy Pachinko (and Game module)
GAME_ISSUE_TYPES = [
    "Sensor malfunction TOP",
    "Sensor malfunction BOTTOM",
    "Sensor malfunction BOTH",
    "Puck stuck",
    "Puck fell",
    "Puck not delivered to GH",
    "Elevator stopped working",
    "Puck landed at an angle",
]

# Backend issue IDs are independent of the order shown in the menu.
GAME_ISSUE_IDS = {
    "Sensor malfunction TOP": 0,
    "Sensor malfunction BOTTOM": 1,
    "Sensor malfunction BOTH": 7,
    "Puck stuck": 2,
    "Puck fell": 3,
    "Puck not delivered to GH": 4,
    "Elevator stopped working": 5,
    "Puck landed at an angle": 6,
}

# Bacbo / Bacbo Lightning (Game Type contains "bacbo")
BACBO_ISSUE_TYPES = [
    "Dice on edge",
    "Dice recognition",
    "Dice jumped out of shaker",
    "Shaker issue",
]

# Balloon Race / Mega Ball
BALL_GAME_ISSUE_TYPES = [
    "Ball fell back into the bulb",
    "Balls not floating",
    "Ball stuck in valve",
]

# Lightning Roulette — issue types not provided yet
STANDARD_ROULETTE_ISSUE_TYPES = [
    "Wheel does not respond",
    "Winning number not captured",
    "Wrong winning number captured",
]
ROULETTE_ISSUE_TYPES = [
    "Ball launch fail",
    "Sensor broken",
    "Winning number not captured",
    "Wrong winning number captured",
]

game_image_paths = []  # absolute paths from drag-drop / browse

game_outer = ctk.CTkFrame(game_frame, fg_color="transparent")
game_outer.pack(expand=True, fill="both", padx=16, pady=12)

game_top = ctk.CTkFrame(game_outer, fg_color="transparent")
game_top.pack(fill="x", pady=(0, 8))
ctk.CTkLabel(
    game_top,
    text="Game",
    font=ctk.CTkFont(size=20, weight="bold"),
).pack(side="left")
ctk.CTkButton(game_top, text="Back", width=80, command=show_menu).pack(side="right")

ctk.CTkLabel(game_outer, text="Issue type", font=ctk.CTkFont(weight="bold")).pack(
    anchor="w", pady=(0, 2)
)
game_issue_var = ctk.StringVar(value=GAME_ISSUE_TYPES[0])
game_issue_menu = ctk.CTkOptionMenu(
    game_outer,
    width=280,
    variable=game_issue_var,
    values=GAME_ISSUE_TYPES,
)
game_issue_menu.pack(anchor="w", pady=(0, 10))

def _sensor_zone_controls(parent, issue_var):
    frame = ctk.CTkFrame(parent, fg_color="transparent")
    top = ctk.IntVar(value=0)
    bottom = ctk.IntVar(value=0)
    rows = {}
    for label, variable in (("TOP", top), ("BOTTOM", bottom)):
        row = ctk.CTkFrame(frame, fg_color="transparent")
        ctk.CTkLabel(row, text="BOT" if label == "BOTTOM" else label, anchor="w").pack(anchor="w")
        choices = ctk.CTkFrame(row, fg_color="transparent")
        choices.pack(anchor="w")
        for number in range(1, 17):
            cell = ctk.CTkFrame(choices, width=20, fg_color="transparent")
            cell.grid(row=0, column=number - 1)
            ctk.CTkLabel(cell, text=str(number), width=16).pack(anchor="w")
            ctk.CTkRadioButton(cell, text="", variable=variable, value=number,
                               width=16, radiobutton_width=16, radiobutton_height=16).pack(anchor="w")
        rows[label] = row
    def refresh(*_):
        for row in rows.values():
            row.pack_forget()
        issue = issue_var.get()
        if issue in ("Sensor malfunction TOP", "Sensor malfunction BOTTOM", "Sensor malfunction BOTH"):
            frame.pack(anchor="w", before=images_label, pady=(0, 8))
            if issue != "Sensor malfunction BOTTOM":
                rows["TOP"].pack(anchor="w")
            rows["BOTTOM"].pack(anchor="w")
        else:
            frame.pack_forget()
    images_label = ctk.CTkLabel(parent, text="Images", font=ctk.CTkFont(weight="bold"))
    images_label.pack(anchor="w", pady=(0, 2))
    issue_var.trace_add("write", refresh)
    refresh()
    return top, bottom


def _sensor_description(issue, top, bottom):
    if issue not in ("Sensor malfunction TOP", "Sensor malfunction BOTTOM", "Sensor malfunction BOTH"):
        return ""
    if not bottom.get() or (issue != "Sensor malfunction BOTTOM" and not top.get()):
        messagebox.showerror("Ticket", "Select the required sensor zones.")
        return None
    if issue == "Sensor malfunction BOTTOM":
        return f"Land zone {bottom.get()} was not triggered and had to be entered manually."
    first = (f"Drop zone {top.get()} was not triggered." if issue == "Sensor malfunction TOP" else
             f"Drop zone {top.get()} and land zone {bottom.get()} were not triggered.")
    return f"{first}\n{top.get()}-{bottom.get()} were entered manually."

game_top_zone, game_bottom_zone = _sensor_zone_controls(game_outer, game_issue_var)


game_drop_zone = ctk.CTkFrame(
    game_outer,
    fg_color=("gray85", "gray25"),
    corner_radius=8,
    border_width=1,
    border_color=("gray65", "gray40"),
    height=110,
)
game_drop_zone.pack(fill="x", pady=(0, 6))
game_drop_zone.pack_propagate(False)

game_drop_hint = ctk.CTkLabel(
    game_drop_zone,
    text="Drop images here\nor click to browse",
    font=ctk.CTkFont(size=12),
    text_color=("gray40", "gray60"),
    justify="center",
)
game_drop_hint.pack(expand=True)

game_paths_box = ctk.CTkTextbox(game_outer, width=380, height=90, font=ctk.CTkFont(family="Consolas", size=11))
game_paths_box.pack(fill="x", pady=(0, 10))
game_paths_box.insert("1.0", "(no images)")
game_paths_box.configure(state="disabled")


def _game_refresh_paths_display():
    game_paths_box.configure(state="normal")
    game_paths_box.delete("1.0", "end")
    if not game_image_paths:
        game_paths_box.insert("1.0", "(no images)")
    else:
        game_paths_box.insert("1.0", "\n".join(game_image_paths))
    game_paths_box.configure(state="disabled")


def _game_add_image_paths(paths):
    """Accept multiple image paths; store absolute paths; print each."""
    added = 0
    for raw in paths or []:
        if isinstance(raw, (bytes, bytearray)):
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError:
                raw = raw.decode("mbcs", errors="replace")
        path = os.path.abspath(str(raw).strip().strip('"'))
        if not path or not os.path.isfile(path):
            continue
        ext = os.path.splitext(path)[1].lower()
        if ext not in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}:
            continue
        if path not in game_image_paths:
            game_image_paths.append(path)
            print(path)
            logger.info("Game image added: %s", path)
            added += 1
    if added:
        _game_refresh_paths_display()


def _game_browse_images(event=None):
    paths = filedialog.askopenfilenames(
        parent=root,
        title="Select images",
        filetypes=[
            ("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff"),
            ("All files", "*.*"),
        ],
    )
    if paths:
        _game_add_image_paths(paths)


def _game_on_drop(files):
    _game_add_image_paths(files)


game_drop_zone.bind("<Button-1>", _game_browse_images)
game_drop_hint.bind("<Button-1>", _game_browse_images)

try:
    import windnd

    windnd.hook_dropfiles(game_drop_zone, func=_game_on_drop)
    windnd.hook_dropfiles(game_paths_box, func=_game_on_drop)
except Exception:
    game_drop_hint.configure(text="Click to browse images\n(drag-drop needs: pip install windnd)")


TIME_IN_NAME_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})[ _](\d{2})-(\d{2})-(\d{2})(?:-(\d{1,3}))?"
)


def parse_time_from_filename(image_path):
    """Return a datetime parsed from the file name, or None if there's no timestamp in it."""
    m = TIME_IN_NAME_RE.search(Path(image_path).name)
    if not m:
        return None
    date, hh, mm, ss, ms = m.groups()
    try:
        dt = datetime.strptime(f"{date} {hh}:{mm}:{ss}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    # Keep the milliseconds so two screenshots in the same minute still sort correctly
    return dt.replace(microsecond=int((ms or "0").ljust(3, "0")) * 1000)


def game_create_ticket():
    logger.info("Button pressed: Create Ticket (Game)")
    issue_type = game_issue_var.get()
    description = _sensor_description(issue_type, game_top_zone, game_bottom_zone)
    if description is None:
        return
    images = list(game_image_paths)

    # --- Start/end time come from the two timestamped screenshots ---
    timed = []
    for image in images:
        t = parse_time_from_filename(image)
        if t:
            timed.append((t, image))

    if len(timed) != 2:
        logger.warning(
            "Expected 2 images with a timestamp in the name, found %d: %s",
            len(timed), [Path(i).name for i in images],
        )
        # TODO: show this to the user (messagebox / status label) instead of only logging
        return

    timed.sort()  # earliest first
    start_time = timed[0][0].strftime("%Y-%m-%d %H:%M")
    end_time = timed[1][0].strftime("%Y-%m-%d %H:%M")
    if not _valid_ticket_time_range(start_time, end_time):
        return
    logger.info("Game times from file names: start=%s end=%s", start_time, end_time)

    # --- Move the game-ID image (24 hex chars) to the front, as before ---
    pattern = re.compile(r"^[0-9a-fA-F]{24}\.")
    for i, image in enumerate(images):
        if pattern.match(Path(image).name):
            images.insert(0, images.pop(i))
            break

    backend.gameIssue(
        "1208",
        start_time,
        end_time,
        Path(images[0]).stem,
        GAME_ISSUE_IDS[issue_type],
        ImageRecognition.run(images[0]),
        images,
        description=description,
    )

    # Clear everything for the next ticket
    game_issue_var.set(GAME_ISSUE_TYPES[0])
    game_image_paths.clear()
    _game_refresh_paths_display()
    play_sound()


ctk.CTkButton(
    game_outer,
    text="Create Ticket",
    width=160,
    height=36,
    font=ctk.CTkFont(size=14, weight="bold"),
    command=game_create_ticket,
).pack(anchor="w", pady=(4, 0))


# ------------------ SIGNAL TICKET SCREEN (from Signals → Ticket mode) ------------------ #
_signals_prefs = backend.load_signals_preferences()
signals_mode_var = ctk.StringVar(value=_signals_prefs.get("signals_open_mode", "GAT"))
signal_ticket_downtime_var = ctk.BooleanVar(
    value=bool(_signals_prefs.get("signal_ticket_downtime", False))
)

_signal_ticket_ctx = {"signal": None}
signal_ticket_image_paths = []

signal_ticket_header = ctk.CTkFrame(signal_ticket_frame, fg_color="transparent")
signal_ticket_header.pack(fill="x", padx=16, pady=(12, 0))
ctk.CTkLabel(
    signal_ticket_header,
    text="Ticket",
    font=ctk.CTkFont(size=20, weight="bold"),
).pack(side="left")
ctk.CTkButton(
    signal_ticket_header,
    text="Back",
    width=80,
    command=show_signals,
).pack(side="right")

signal_ticket_outer = ctk.CTkScrollableFrame(
    signal_ticket_frame, fg_color="transparent"
)
signal_ticket_outer.pack(expand=True, fill="both", padx=16, pady=(8, 12))

signal_ticket_row1 = ctk.CTkFrame(signal_ticket_outer, fg_color="transparent")
signal_ticket_row1.pack(fill="x", pady=(0, 8))
signal_ticket_row1.grid_columnconfigure(0, weight=1)
signal_ticket_row1.grid_columnconfigure(1, weight=1)

ctk.CTkLabel(
    signal_ticket_row1, text="Table number", font=ctk.CTkFont(weight="bold")
).grid(row=0, column=0, sticky="w", padx=(0, 6))
ctk.CTkLabel(
    signal_ticket_row1, text="Game Type", font=ctk.CTkFont(weight="bold")
).grid(row=0, column=1, sticky="w", padx=(6, 0))

signal_ticket_table_entry = ctk.CTkEntry(signal_ticket_row1, width=160)
signal_ticket_table_entry.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(2, 0))
signal_ticket_table_entry.configure(state="disabled")

signal_ticket_game_type_entry = ctk.CTkEntry(signal_ticket_row1, width=160)
signal_ticket_game_type_entry.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))
signal_ticket_game_type_entry.configure(state="disabled")

ctk.CTkLabel(
    signal_ticket_outer, text="Table name", font=ctk.CTkFont(weight="bold")
).pack(anchor="w", pady=(0, 2))
signal_ticket_name_entry = ctk.CTkEntry(signal_ticket_outer, width=280)
signal_ticket_name_entry.pack(anchor="w", pady=(0, 10))
signal_ticket_name_entry.configure(state="disabled")


def _signal_ticket_set_readonly(entry, value):
    entry.configure(state="normal")
    entry.delete(0, "end")
    entry.insert(0, value if value is not None else "")
    entry.configure(state="disabled")


def _signal_ticket_readonly_get(entry):
    entry.configure(state="normal")
    value = entry.get().strip()
    entry.configure(state="disabled")
    return value


def _signal_ticket_apply_geometry():
    root.geometry("420x620")


def _signal_ticket_sync_downtime_visibility():
    if signal_ticket_downtime_var.get():
        signal_ticket_downtime_fields.pack(
            fill="x", pady=(0, 6), before=signal_ticket_lower
        )
    else:
        signal_ticket_downtime_fields.pack_forget()


def _signal_ticket_on_downtime_toggle():
    enabled = bool(signal_ticket_downtime_var.get())
    backend.save_signal_ticket_downtime_preference(enabled)
    _signal_ticket_sync_downtime_visibility()
    _signal_ticket_apply_geometry()


signal_ticket_downtime_cb = ctk.CTkCheckBox(
    signal_ticket_outer,
    text="Downtime",
    variable=signal_ticket_downtime_var,
    command=_signal_ticket_on_downtime_toggle,
)
signal_ticket_downtime_cb.pack(anchor="w", pady=(0, 6))

signal_ticket_downtime_fields = ctk.CTkFrame(signal_ticket_outer, fg_color="transparent")
ctk.CTkLabel(
    signal_ticket_downtime_fields,
    text="Start Time (YYYY-MM-DD HH:MM)",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w", pady=(0, 2))
signal_ticket_start_entry = _pack_datetime_entry_with_reset(
    signal_ticket_downtime_fields, width=280, pady=(0, 8), anchor="w"
)
ctk.CTkLabel(
    signal_ticket_downtime_fields,
    text="End Time (YYYY-MM-DD HH:MM)",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w", pady=(0, 2))
signal_ticket_end_entry = _pack_datetime_entry_with_reset(
    signal_ticket_downtime_fields, width=280, pady=(0, 8), anchor="w"
)

signal_ticket_lower = ctk.CTkFrame(signal_ticket_outer, fg_color="transparent")
signal_ticket_lower.pack(fill="x")

signal_roulette_variant = ctk.StringVar(value="Roulette")
signal_roulette_selector = ctk.CTkSegmentedButton(
    signal_ticket_lower, values=["Roulette", "Lightning Roulette"],
    variable=signal_roulette_variant,
)
signal_issue_label_widget = ctk.CTkLabel(
    signal_ticket_lower, text="Issue type", font=ctk.CTkFont(weight="bold")
)
signal_issue_label_widget.pack(anchor="w", pady=(0, 2))
signal_ticket_issue_var = ctk.StringVar(value=GAME_ISSUE_TYPES[0])
signal_ticket_issue_menu = ctk.CTkOptionMenu(
    signal_ticket_lower,
    width=280,
    variable=signal_ticket_issue_var,
    values=GAME_ISSUE_TYPES,
)
signal_ticket_issue_menu.pack(anchor="w", pady=(0, 10))

signal_top_zone, signal_bottom_zone = _sensor_zone_controls(signal_ticket_lower, signal_ticket_issue_var)
signal_ball_resolution_frame = ctk.CTkFrame(signal_ticket_lower, fg_color="transparent")
signal_ball_resolution = ctk.StringVar(value="Canceled")
ctk.CTkLabel(signal_ball_resolution_frame, text="Game resolution").pack(side="left", padx=(0, 8))
ctk.CTkOptionMenu(signal_ball_resolution_frame, variable=signal_ball_resolution,
                  values=["Canceled", "Resolved"], width=120).pack(side="left")
def _signal_ball_resolution_visibility(*_):
    if signal_ticket_issue_var.get() == "Ball fell back into the bulb":
        signal_ball_resolution_frame.pack(anchor="w", before=signal_ticket_drop_zone, pady=(0, 8))
    else:
        signal_ball_resolution_frame.pack_forget()

signal_undo_balls = ctk.BooleanVar(value=True)
signal_undo_checkbox = ctk.CTkCheckBox(signal_ticket_lower, text="Undo ball(s)", variable=signal_undo_balls)
def _signal_undo_visibility(*_):
    if signal_ticket_issue_var.get() == "Balls not floating":
        signal_undo_checkbox.pack(anchor="w", before=signal_ticket_drop_zone, pady=(0, 8))
    else:
        signal_undo_checkbox.pack_forget()

signal_shaker_frame = ctk.CTkFrame(signal_ticket_lower, fg_color="transparent")
signal_shaker_vars = [ctk.BooleanVar(value=False) for _ in range(4)]
ctk.CTkLabel(signal_shaker_frame, text="Shaker number").pack(anchor="w")
for number, variable in enumerate(signal_shaker_vars, 1):
    ctk.CTkCheckBox(signal_shaker_frame, text=str(number), variable=variable, width=55).pack(side="left", padx=(0, 5))
def _signal_shaker_visibility(*_):
    if signal_ticket_issue_var.get() == "Shaker issue":
        signal_shaker_frame.pack(anchor="w", before=signal_ticket_drop_zone, pady=(0, 8))
    else:
        signal_shaker_frame.pack_forget()

signal_ticket_drop_zone = ctk.CTkFrame(
    signal_ticket_lower,
    fg_color=("gray85", "gray25"),
    corner_radius=8,
    border_width=1,
    border_color=("gray65", "gray40"),
    height=110,
)
signal_ticket_drop_zone.pack(fill="x", pady=(0, 6))
signal_ticket_issue_var.trace_add("write", _signal_shaker_visibility)
signal_ticket_issue_var.trace_add("write", _signal_ball_resolution_visibility)
signal_ticket_issue_var.trace_add("write", _signal_undo_visibility)
signal_ticket_drop_zone.pack_propagate(False)

signal_ticket_drop_hint = ctk.CTkLabel(
    signal_ticket_drop_zone,
    text="Drop images here\nor click to browse",
    font=ctk.CTkFont(size=12),
    text_color=("gray40", "gray60"),
    justify="center",
)
signal_ticket_drop_hint.pack(expand=True)

signal_ticket_paths_box = ctk.CTkTextbox(
    signal_ticket_lower,
    width=380,
    height=80,
    font=ctk.CTkFont(family="Consolas", size=11),
)
signal_ticket_paths_box.pack(fill="x", pady=(0, 10))
signal_ticket_paths_box.insert("1.0", "(no images)")
signal_ticket_paths_box.configure(state="disabled")


def _signal_ticket_refresh_paths_display():
    signal_ticket_paths_box.configure(state="normal")
    signal_ticket_paths_box.delete("1.0", "end")
    if not signal_ticket_image_paths:
        signal_ticket_paths_box.insert("1.0", "(no images)")
    else:
        signal_ticket_paths_box.insert("1.0", "\n".join(signal_ticket_image_paths))
    signal_ticket_paths_box.configure(state="disabled")


def _signal_ticket_add_image_paths(paths):
    added = 0
    for raw in paths or []:
        if isinstance(raw, (bytes, bytearray)):
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError:
                raw = raw.decode("mbcs", errors="replace")
        path = os.path.abspath(str(raw).strip().strip('"'))
        if not path or not os.path.isfile(path):
            continue
        ext = os.path.splitext(path)[1].lower()
        if ext not in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}:
            continue
        if path not in signal_ticket_image_paths:
            signal_ticket_image_paths.append(path)
            logger.info("Signal ticket image added: %s", path)
            added += 1
    if added:
        _signal_ticket_refresh_paths_display()


def _signal_ticket_browse_images(event=None):
    paths = filedialog.askopenfilenames(
        parent=root,
        title="Select images",
        filetypes=[
            ("Images", "*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff"),
            ("All files", "*.*"),
        ],
    )
    if paths:
        _signal_ticket_add_image_paths(paths)


def _signal_ticket_on_drop(files):
    _signal_ticket_add_image_paths(files)


signal_ticket_drop_zone.bind("<Button-1>", _signal_ticket_browse_images)
signal_ticket_drop_hint.bind("<Button-1>", _signal_ticket_browse_images)

try:
    import windnd

    windnd.hook_dropfiles(signal_ticket_drop_zone, func=_signal_ticket_on_drop)
    windnd.hook_dropfiles(signal_ticket_paths_box, func=_signal_ticket_on_drop)
except Exception:
    signal_ticket_drop_hint.configure(
        text="Click to browse images\n(drag-drop needs: pip install windnd)"
    )


def _signal_ticket_issue_types_for_game(game_type: str):
    """Issue-type dropdown values for a tables.csv Game Type."""
    gt = (game_type or "").strip().casefold().replace(" ", "")
    if not gt or gt in ("—", "-", "(notintables.csv)", "(notableonsignal)"):
        return ["(unknown game type)"]
    if "bacbo" in gt:
        return list(BACBO_ISSUE_TYPES)
    if "balloonrace" in gt or "megaball" in gt:
        return list(BALL_GAME_ISSUE_TYPES)
    if "roulette" in gt:
        if signal_roulette_variant.get() == "Lightning Roulette":
            return list(ROULETTE_ISSUE_TYPES)
        return list(STANDARD_ROULETTE_ISSUE_TYPES)
    if "pachinko" in gt or "crazy" in gt:
        return list(GAME_ISSUE_TYPES)
    return [f"(no issue types for {game_type})"]


def _signal_ticket_is_pachinko_game(game_type: str) -> bool:
    gt = (game_type or "").strip().casefold().replace(" ", "")
    return "pachinko" in gt or "crazy" in gt


def _signal_ticket_apply_issue_types(game_type: str):
    values = _signal_ticket_issue_types_for_game(game_type)
    if not values:
        values = ["(no issue types)"]
    signal_ticket_issue_menu.configure(values=values)
    current = signal_ticket_issue_var.get()
    if current not in values:
        signal_ticket_issue_var.set(values[0])


def _signal_roulette_variant_changed(*_):
    _signal_ticket_apply_issue_types(_signal_ticket_readonly_get(signal_ticket_game_type_entry))


signal_roulette_variant.trace_add("write", _signal_roulette_variant_changed)


def _signal_ticket_load(sig):
    """Fill readonly table fields from signal + tables.csv; reset form extras."""
    _signal_ticket_ctx["signal"] = sig if isinstance(sig, dict) else None
    table_num = ""
    table_name = "—"
    game_type = "—"
    if isinstance(sig, dict):
        table_num = str(sig.get("number") or "").strip()
        if table_num:
            looked = backend.getTableName(table_num)
            if looked != -1 and looked:
                table_name = str(looked)
            else:
                table_name = "(not in tables.csv)"
            gt = backend.getTableGameType(table_num)
            if gt != -1 and gt:
                game_type = str(gt)
            elif table_name == "(not in tables.csv)":
                game_type = "(not in tables.csv)"
            else:
                game_type = "—"
        else:
            table_name = "(no table on signal)"
            game_type = "(no table on signal)"
    _signal_ticket_set_readonly(signal_ticket_table_entry, table_num or "—")
    _signal_ticket_set_readonly(signal_ticket_name_entry, table_name)
    _signal_ticket_set_readonly(signal_ticket_game_type_entry, game_type)
    if "roulette" in game_type.casefold():
        signal_roulette_selector.pack(anchor="w", before=signal_issue_label_widget, pady=(0, 8))
        signal_roulette_variant.set("Lightning Roulette" if "lightning" in game_type.casefold() else "Roulette")
    else:
        signal_roulette_selector.pack_forget()
    _signal_ticket_apply_issue_types(game_type)
    signal_ticket_image_paths.clear()
    _signal_ticket_refresh_paths_display()
    signal_ball_resolution.set("Canceled")
    signal_undo_balls.set(True)
    for var in signal_shaker_vars:
        var.set(False)
    signal_ticket_start_entry.delete(0, "end")
    signal_ticket_start_entry.insert(0, _now_datetime_str())
    signal_ticket_end_entry.delete(0, "end")
    signal_ticket_end_entry.insert(0, _now_datetime_str())
    prefs = backend.load_signals_preferences()
    signal_ticket_downtime_var.set(bool(prefs.get("signal_ticket_downtime", False)))
    _signal_ticket_sync_downtime_visibility()


_signal_ticket_create_busy = False


def signal_ticket_create():
    global _signal_ticket_create_busy
    logger.info("Button pressed: Create Ticket (Signal)")
    if _signal_ticket_create_busy:
        logger.warning("Signal ticket create ignored — already in progress")
        return

    sig = _signal_ticket_ctx.get("signal") or {}
    table = str(sig.get("number") or "").strip()
    game_id = str(sig.get("id") or "").strip()
    if not table or not game_id:
        logger.warning("Signal ticket create missing table or game id")
        messagebox.showerror("Ticket", "Signal is missing table number or game id.")
        return

    include_dt = bool(signal_ticket_downtime_var.get())
    if include_dt:
        start_time = signal_ticket_start_entry.get().strip()
        end_time = signal_ticket_end_entry.get().strip()
    else:
        # Same start/end → Jira "table not affected" path
        start_time = end_time = _now_datetime_str()

    if not _valid_ticket_time_range(start_time, end_time):
        return

    game_type = _signal_ticket_readonly_get(signal_ticket_game_type_entry)
    issue_label = signal_ticket_issue_var.get()
    issue_values = _signal_ticket_issue_types_for_game(game_type)
    if (
        not issue_label
        or issue_label not in issue_values
        or issue_label.startswith("(")
    ):
        messagebox.showerror(
            "Ticket",
            f"No valid issue type for game type “{game_type}”.",
        )
        return

    if _signal_ticket_is_pachinko_game(game_type):
        issue_type = GAME_ISSUE_IDS[issue_label]
    elif issue_label == "Dice on edge" and "bacbo" in game_type.casefold().replace(" ", ""):
        issue_type = "dice_on_edge"
    elif issue_label == "Shaker issue" and "bacbo" in game_type.casefold().replace(" ", ""):
        issue_type = "shaker_issue"
    elif issue_label == "Dice recognition" and "bacbo" in game_type.casefold().replace(" ", ""):
        issue_type = "dice_recognition"
    elif issue_label == "Dice jumped out of shaker" and "bacbo" in game_type.casefold().replace(" ", ""):
        issue_type = "dice_jumped"
    elif issue_label == "Ball fell back into the bulb" and any(name in game_type.casefold().replace(" ", "") for name in ("balloonrace", "megaball")):
        issue_type = "ball_fell_into_bulb"
    elif issue_label == "Balls not floating" and any(name in game_type.casefold().replace(" ", "") for name in ("balloonrace", "megaball")):
        issue_type = "balls_not_floating_undo" if signal_undo_balls.get() else "balls_not_floating"
    elif issue_label == "Ball stuck in valve" and any(name in game_type.casefold().replace(" ", "") for name in ("balloonrace", "megaball")):
        issue_type = "ball_stuck_valve"
    elif "roulette" in game_type.casefold() and issue_label in ("Ball launch fail", "Sensor broken"):
        issue_type = "roulette_launch" if issue_label == "Ball launch fail" else "roulette_sensor"
    elif "roulette" in game_type.casefold() and issue_label == "Wrong winning number captured":
        issue_type = "roulette_wrong_number"
    else:
        messagebox.showinfo("Ticket", f"Jira field mapping is not implemented yet for: {issue_label}")
        return

    shakers = [i for i, var in enumerate(signal_shaker_vars, 1) if var.get()]
    if issue_type == "shaker_issue" and not shakers:
        messagebox.showerror("Ticket", "Select at least one shaker number.")
        return
    description = _sensor_description(issue_label, signal_top_zone, signal_bottom_zone)
    if description is None:
        return
    if issue_type == "ball_fell_into_bulb" and signal_ball_resolution.get() == "Resolved":
        issue_type = "ball_fell_into_bulb_resolved"
        description = "Game resumed as the ball was still in the tube."

    timestamp = extension_bridge.format_payout_timestamp(sig) or str(sig.get("time") or "")
    images = list(signal_ticket_image_paths)
    gat_url = (
        f"https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/{game_id}"
    )

    logger.info(
        "Signal ticket create: table=%s game_type=%s game_id=%s issue=%s downtime=%s",
        table,
        game_type,
        game_id,
        issue_label,
        include_dt,
    )

    _signal_ticket_create_busy = True
    signal_ticket_create_btn.configure(state="disabled")
    show_creating_tickets_overlay()

    def work():
        try:
            rc = backend.gameIssue(
                table,
                start_time,
                end_time,
                game_id,
                issue_type,
                timestamp,
                images,
                description=description,
                shakers=shakers,
            )
        except Exception:
            logger.exception("Signal ticket create failed")
            rc = -1

        def finish():
            global _signal_ticket_create_busy
            try:
                if rc == 0:
                    # Ticket browse URL already opened by backend._safe_post_issue
                    webbrowser.open(gat_url)
                    play_sound()
                    show_tickets_created_popup()
                    signal_ticket_issue_var.set(
                        _signal_ticket_issue_types_for_game(game_type)[0]
                    )
                    signal_ticket_image_paths.clear()
                    _signal_ticket_refresh_paths_display()
                elif rc == -2:
                    hide_creating_tickets_overlay(force=True)
                    play_nudge_sound()
                    show_jira_timeout_popup(
                        [table], on_retry=lambda *_: signal_ticket_create()
                    )
                else:
                    hide_creating_tickets_overlay(force=True)
                    play_nudge_sound()
                    show_ticket_bad_request_popup(
                        [table], on_retry=lambda *_: signal_ticket_create()
                    )
            finally:
                hide_creating_tickets_overlay()
                _signal_ticket_create_busy = False
                signal_ticket_create_btn.configure(state="normal")

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


signal_ticket_create_btn = ctk.CTkButton(
    signal_ticket_lower,
    text="Create Ticket",
    width=160,
    height=36,
    font=ctk.CTkFont(size=14, weight="bold"),
    command=signal_ticket_create,
)
signal_ticket_create_btn.pack(anchor="w", pady=(4, 0))

_signal_ticket_sync_downtime_visibility()


# ------------------ SIGNALS SCREEN (extension inbox) ------------------ #
extension_signals = []  # full records incl. game id; list UI shows table/signal/time only
_extension_poll_after_id = None

signals_outer = ctk.CTkFrame(signals_frame, fg_color="transparent")
signals_outer.pack(expand=True, fill="both", padx=16, pady=12)

signals_top = ctk.CTkFrame(signals_outer, fg_color="transparent")
signals_top.pack(fill="x", pady=(0, 8))

_signals_bar_h = 32
ctk.CTkLabel(
    signals_top,
    text="Signals",
    font=ctk.CTkFont(size=20, weight="bold"),
    height=_signals_bar_h,
).pack(side="left", anchor="center")

signals_top_right = ctk.CTkFrame(signals_top, fg_color="transparent")
signals_top_right.pack(side="right", anchor="center")


def _signals_mode_changed(value=None):
    mode = (value or signals_mode_var.get() or "GAT").strip()
    if mode not in ("GAT", "Ticket"):
        mode = "GAT"
        signals_mode_var.set(mode)
    backend.save_signals_open_mode(mode)


signals_mode_toggle = ctk.CTkSegmentedButton(
    signals_top_right,
    values=["GAT", "Ticket"],
    variable=signals_mode_var,
    width=148,
    height=_signals_bar_h,
    command=_signals_mode_changed,
)
signals_mode_toggle.pack(side="left", padx=(0, 8), anchor="center")
ctk.CTkButton(
    signals_top_right,
    text="Back",
    width=80,
    height=_signals_bar_h,
    command=show_menu,
).pack(side="left", anchor="center")

# Pixel columns shared by header (outside box) and Treeview (inside)
_SIGNALS_W_TABLE = 70
_SIGNALS_W_SIGNAL = 220
_SIGNALS_W_TIME = 90


def _signals_row_text(signal):
    """Archive dialog still uses a monospace Listbox."""
    table = str(signal.get("number") or "—")[:6].ljust(6)
    name = str(signal.get("name") or "Unknown")[:28].ljust(28)
    stime = str(signal.get("time") or "—")
    return f"{table}  {name}  {stime}"


_signals_header = ctk.CTkFrame(signals_outer, fg_color="transparent", height=20)
_signals_header.pack(fill="x", padx=(4, 22), pady=(0, 2))
_signals_header.pack_propagate(False)
ctk.CTkLabel(
    _signals_header,
    text="Table",
    width=_SIGNALS_W_TABLE,
    height=20,
    font=ctk.CTkFont(size=11, weight="bold"),
    text_color=("gray35", "gray65"),
    fg_color="transparent",
    anchor="w",
).place(x=0, y=0)
ctk.CTkLabel(
    _signals_header,
    text="Signal",
    width=_SIGNALS_W_SIGNAL,
    height=20,
    font=ctk.CTkFont(size=11, weight="bold"),
    text_color=("gray35", "gray65"),
    fg_color="transparent",
    anchor="w",
).place(x=_SIGNALS_W_TABLE, y=0)
ctk.CTkLabel(
    _signals_header,
    text="Time",
    width=_SIGNALS_W_TIME,
    height=20,
    font=ctk.CTkFont(size=11, weight="bold"),
    text_color=("gray35", "gray65"),
    fg_color="transparent",
    anchor="w",
).place(x=_SIGNALS_W_TABLE + _SIGNALS_W_SIGNAL, y=0)

signals_list_frame = ctk.CTkFrame(
    signals_outer,
    fg_color=("gray85", "gray25"),
    corner_radius=6,
    height=280,
)
signals_list_frame.pack(fill="both", expand=True, pady=(0, 10))
signals_list_frame.pack_propagate(False)

_signals_style = ttk.Style()
try:
    _signals_style.theme_use("clam")
except Exception:
    pass
_signals_style.configure(
    "Signals.Treeview",
    background="#3d3d3d",
    foreground="white",
    fieldbackground="#3d3d3d",
    borderwidth=0,
    font=("Segoe UI", 10),
    rowheight=24,
)
_signals_style.map(
    "Signals.Treeview",
    background=[("selected", "#1f6aa5")],
    foreground=[("selected", "white")],
)
_signals_style.layout("Signals.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

signals_listbox = ttk.Treeview(
    signals_list_frame,
    columns=("table", "signal", "time"),
    show="",
    selectmode="browse",
    style="Signals.Treeview",
)
signals_listbox.tag_configure("date_header", background="#303030", foreground="#bdbdbd", font=("Segoe UI", 10, "bold"))
signals_listbox.column("table", width=_SIGNALS_W_TABLE, minwidth=50, stretch=False, anchor="w")
signals_listbox.column(
    "signal", width=_SIGNALS_W_SIGNAL, minwidth=80, stretch=False, anchor="w"
)
signals_listbox.column("time", width=_SIGNALS_W_TIME, minwidth=70, stretch=False, anchor="w")

signals_list_scroll = Scrollbar(
    signals_list_frame,
    orient="vertical",
    command=signals_listbox.yview,
    bg="#2b2b2b",
    troughcolor="#1a1a1a",
    activebackground="#1f6aa5",
)
signals_listbox.configure(yscrollcommand=signals_list_scroll.set)
signals_listbox.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=2)
signals_list_scroll.pack(side="right", fill="y", padx=(0, 2), pady=2)

signals_btns = ctk.CTkFrame(signals_outer, fg_color="transparent")
signals_btns.pack(fill="x")


def _signals_selected():
    sel = signals_listbox.selection()
    if not sel:
        return None
    sid = str(sel[0])
    for s in extension_signals:
        if str(s.get("id")) == sid:
            return s
    return None


def signals_refresh_list():
    extension_signals[:] = extension_bridge.sort_signals(extension_signals)
    try:
        extension_bridge.save_active_signals(extension_signals)
    except Exception:
        logger.exception("Failed to persist active signals")
    prev_id = getattr(signals_listbox, "_selected_id", None)

    for item in signals_listbox.get_children():
        signals_listbox.delete(item)
    select_sid = None
    previous_day = object()
    for signal in extension_signals:
        sid = str(signal.get("id") or "")
        if not sid:
            continue
        captured = extension_bridge.signal_capture_datetime(signal)
        day = captured.date() if captured else None
        if day != previous_day:
            heading = extension_bridge.format_signal_day_heading(day)
            signals_listbox.insert("", "end", values=("", heading, ""), tags=("date_header",))
            previous_day = day
        signals_listbox.insert(
            "",
            "end",
            iid=sid,
            values=(
                str(signal.get("number") or "—"),
                str(signal.get("name") or "Unknown"),
                str(signal.get("time") or "—"),
            ),
        )
        if prev_id and sid == str(prev_id):
            select_sid = sid
    if select_sid:
        signals_listbox.selection_set(select_sid)
        signals_listbox.see(select_sid)


def _signals_remember_selection(event=None):
    sig = _signals_selected()
    signals_listbox._selected_id = sig.get("id") if sig else None


signals_listbox.bind("<<TreeviewSelect>>", _signals_remember_selection)


def signals_clear_all():
    """Move every active signal into archive (kept 3 days) and sync extension popup."""
    global extension_signals
    if not extension_signals:
        return
    ids = []
    for sig in list(extension_signals):
        sid = str(sig.get("id") or "").strip()
        if not sid:
            continue
        extension_bridge.archive_signal(sig)
        extension_bridge.delete_signal_files(sid)
        ids.append(sid)
    # Persist TF→TFA clear immediately (before UI refresh) so it survives TF exit
    if ids:
        extension_bridge.queue_extension_removal(*ids)
    extension_signals = []
    signals_listbox._selected_id = None
    signals_refresh_list()
    logger.info("Cleared %s signal(s) into archive (TFA sync queued)", len(ids))


def signals_open_archive_dialog():
    """Browse archived signals by date/time — Revert or Delete."""
    entries = extension_bridge.list_archive()
    dialog = ctk.CTkToplevel(root)
    dialog.title("Archive")
    dialog.geometry("560x400")
    dialog.transient(root)
    dialog.grab_set()

    ctk.CTkLabel(
        dialog,
        text="Archived signals (newest first)",
        font=ctk.CTkFont(size=13, weight="bold"),
    ).pack(anchor="w", padx=14, pady=(14, 4))
    ctk.CTkLabel(
        dialog,
        text="Signals older than 3 days are deleted automatically when Ticket Factory starts.",
        font=ctk.CTkFont(size=11),
        text_color=("gray40", "gray60"),
        wraplength=520,
        justify="left",
    ).pack(anchor="w", padx=14, pady=(0, 8))

    list_wrap = ctk.CTkFrame(dialog, fg_color=("gray85", "gray25"), corner_radius=6)
    list_wrap.pack(fill="both", expand=True, padx=14, pady=(0, 10))

    archive_list = Listbox(
        list_wrap,
        font=("Consolas", 10),
        relief="flat",
        bg="#3d3d3d",
        fg="white",
        selectbackground="#1f6aa5",
        selectforeground="white",
        activestyle="none",
        highlightthickness=0,
    )
    archive_scroll = Scrollbar(list_wrap, orient="vertical", command=archive_list.yview)
    archive_list.configure(yscrollcommand=archive_scroll.set)
    archive_list.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=2)
    archive_scroll.pack(side="right", fill="y", padx=(0, 2), pady=2)

    # Parallel to listbox rows: entry dict or None for day-separator blanks
    archive_rows = []

    def refresh_archive_list():
        nonlocal entries, archive_rows
        entries = extension_bridge.list_archive()
        archive_list.delete(0, "end")
        archive_rows = []
        if not entries:
            archive_list.insert("end", "(empty)")
            return
        prev_day = None
        for entry in entries:
            archived = str(entry.get("archivedAt") or "")[:19].replace("T", " ")
            day = archived[:10] if len(archived) >= 10 else archived
            if prev_day is not None and day != prev_day:
                archive_list.insert("end", "")
                archive_rows.append(None)
            archive_list.insert(
                "end",
                f"{archived}  {_signals_row_text(entry)}",
            )
            archive_rows.append(entry)
            prev_day = day

    def _selected_archive_entry():
        sel = archive_list.curselection()
        if not sel or not archive_rows:
            return None
        idx = sel[0]
        if idx < 0 or idx >= len(archive_rows):
            return None
        return archive_rows[idx]

    def revert_selected():
        entry = _selected_archive_entry()
        if not entry:
            return
        sid = str(entry.get("id") or "")
        restored = extension_bridge.restore_from_archive(sid)
        if not restored:
            return
        global extension_signals
        extension_signals = [s for s in extension_signals if str(s.get("id")) != sid]
        extension_signals.append(restored)
        extension_signals[:] = extension_bridge.sort_signals(extension_signals)[:50]
        signals_listbox._selected_id = sid
        signals_refresh_list()
        refresh_archive_list()
        logger.info("Reverted signal from archive: id=%s", sid)

    def delete_selected():
        entry = _selected_archive_entry()
        if not entry:
            return
        sid = str(entry.get("id") or "")
        if not messagebox.askyesno(
            "Delete archived signal",
            "Permanently delete this archived signal? This cannot be undone.",
            parent=dialog,
        ):
            return
        if extension_bridge.delete_from_archive(sid):
            extension_bridge.queue_extension_removal(sid)
            refresh_archive_list()
            logger.info("Deleted archived signal: id=%s", sid)

    btn_row = ctk.CTkFrame(dialog, fg_color="transparent")
    btn_row.pack(fill="x", padx=14, pady=(0, 14))
    ctk.CTkButton(btn_row, text="Revert", width=100, command=revert_selected).pack(
        side="left", padx=(0, 8)
    )
    ctk.CTkButton(
        btn_row,
        text="Delete",
        width=100,
        fg_color="#8B3A3A",
        hover_color="#6E2E2E",
        command=delete_selected,
    ).pack(side="left", padx=(0, 8))
    ctk.CTkButton(btn_row, text="Close", width=80, command=dialog.destroy).pack(side="right")

    refresh_archive_list()


def signals_archive_one(sig):
    """Move one active signal to archive and sync TFA."""
    global extension_signals
    if not sig:
        return
    sid = str(sig.get("id") or "").strip()
    if not sid:
        return
    extension_bridge.archive_signal(sig)
    extension_bridge.delete_signal_files(sid)
    extension_bridge.queue_extension_removal(sid)
    extension_signals = [s for s in extension_signals if str(s.get("id")) != sid]
    if getattr(signals_listbox, "_selected_id", None) == sid:
        signals_listbox._selected_id = None
    signals_refresh_list()
    logger.info("Archived signal from Signals list: id=%s", sid)


def signals_on_double_click(event=None):
    sig = _signals_selected()
    if not sig or not sig.get("id"):
        logger.warning("Signals double-click: nothing selected")
        return
    mode = (signals_mode_var.get() or "GAT").strip()
    if mode == "Ticket":
        logger.info("Signals Ticket mode → Signal Ticket (id=%s)", sig.get("id"))
        show_signal_ticket(sig)
        return
    webbrowser.open(
        f"https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/{sig['id']}"
    )
    signals_archive_one(sig)


signals_listbox.bind("<Double-Button-1>", signals_on_double_click)

ctk.CTkButton(
    signals_btns,
    text="Clear",
    width=90,
    height=34,
    fg_color=("gray70", "gray35"),
    hover_color=("gray60", "gray45"),
    command=signals_clear_all,
).pack(side="left", padx=(0, 8))
ctk.CTkButton(
    signals_btns,
    text="Archive",
    width=90,
    height=34,
    command=signals_open_archive_dialog,
).pack(side="left", padx=(0, 8))


# ------------------ PAYOUTS SCREEN LAYOUT ------------------ #
payouts_selected_file = {
    "path": None,
    "excel_ok": False,
    "detected_multiple": None,
}
payouts_create_busy = False
payouts_last_job = None
payouts_all_casinos = []
payouts_ft_selected = set()
payouts_tx_selected = set()

payouts_outer = ctk.CTkFrame(payouts_frame, fg_color="transparent")
payouts_outer.pack(expand=True, fill="both", padx=20, pady=10)

payouts_top = ctk.CTkFrame(payouts_outer, fg_color="transparent")
payouts_top.pack(fill="x", pady=(0, 8))

ctk.CTkLabel(payouts_top, text="Payouts", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")

payouts_top_btns = ctk.CTkFrame(payouts_top, fg_color="transparent")
payouts_top_btns.pack(side="right")
ctk.CTkButton(payouts_top_btns, text="Back", width=80, command=show_menu).pack(side="right")
ctk.CTkButton(
    payouts_top_btns,
    text="Divide Refunds",
    width=120,
    command=show_divide_refunds,
).pack(side="right", padx=(0, 8))

# Below the title row while casinos update (packed with after=payouts_top — not before=scroll).
payouts_casinos_progress_wrap = ctk.CTkFrame(payouts_outer, fg_color="transparent")
payouts_casinos_progress_label = ctk.CTkLabel(
    payouts_casinos_progress_wrap,
    text="Updating casinos (00:00)",
    font=ctk.CTkFont(size=11),
)
payouts_casinos_progress_label.pack(anchor="w")
payouts_casinos_progress = ctk.CTkProgressBar(
    payouts_casinos_progress_wrap,
    mode="indeterminate",
    width=170,
)
payouts_casinos_progress.pack(anchor="w", pady=(2, 0))
payouts_casinos_progress_warning = ctk.CTkLabel(
    payouts_casinos_progress_wrap,
    text="",
    font=ctk.CTkFont(size=10),
    text_color=("orange", "orange"),
    wraplength=360,
    justify="left",
    anchor="w",
)
payouts_casinos_progress_warning.pack(anchor="w", pady=(2, 0), fill="x")
payouts_casinos_fetch_ui = {
    "busy": False,
    "ready": False,
    "started_at": None,
    "timer_after_id": None,
    "warned": False,
    "last_error": None,
}


def _payouts_stop_casinos_timer():
    aid = payouts_casinos_fetch_ui.get("timer_after_id")
    if aid is not None:
        try:
            root.after_cancel(aid)
        except Exception:
            pass
    payouts_casinos_fetch_ui["timer_after_id"] = None


def _payouts_tick_casinos_elapsed():
    if not payouts_casinos_fetch_ui.get("busy"):
        payouts_casinos_fetch_ui["timer_after_id"] = None
        return
    started = payouts_casinos_fetch_ui.get("started_at")
    if started is None:
        payouts_casinos_fetch_ui["timer_after_id"] = root.after(1000, _payouts_tick_casinos_elapsed)
        return
    elapsed_s = int(max(0, time.monotonic() - started))
    mm, ss = divmod(elapsed_s, 60)
    payouts_casinos_progress_label.configure(text=f"Updating casinos ({mm:02d}:{ss:02d})")
    if elapsed_s >= 90 and not payouts_casinos_fetch_ui.get("warned"):
        payouts_casinos_fetch_ui["warned"] = True
        payouts_casinos_progress_warning.configure(
            text="Note: if casinos update takes more than 1min 30s, Jira might be experiencing issues."
        )
    payouts_casinos_fetch_ui["timer_after_id"] = root.after(1000, _payouts_tick_casinos_elapsed)


_PAYOUTS_CASINOS_FAIL_PAT_NETWORK = (
    "Casinos update failed: check if PAT is expired or Jira has issues."
)
_PAYOUTS_CASINOS_FAIL_PAT_MISSING = (
    "Casinos update failed: configure PAT first (PAT button), then retry."
)


def payouts_set_casinos_status(ok: bool, message: str, show_retry: bool = False):
    color = ("#1e7a36", "#3dd068") if ok else ("#d7263d", "#ff6b6b")
    payouts_casinos_status_label.configure(text=message, text_color=color)
    payouts_casinos_status_frame.pack(fill="x", pady=(4, 6), before=payouts_detected_mode_label)
    if show_retry:
        payouts_casinos_retry_btn.pack(anchor="w", pady=(6, 0))
    else:
        payouts_casinos_retry_btn.pack_forget()


def payouts_clear_casinos_status():
    payouts_casinos_status_frame.pack_forget()
    payouts_casinos_retry_btn.pack_forget()


def payouts_start_casinos_refresh():
    if payouts_casinos_fetch_ui["busy"]:
        return
    pat = backend.getPAT()
    payouts_casinos_fetch_ui["busy"] = True
    payouts_casinos_fetch_ui["ready"] = False
    payouts_casinos_fetch_ui["started_at"] = time.monotonic()
    payouts_casinos_fetch_ui["warned"] = False
    payouts_casinos_fetch_ui["last_error"] = None
    payouts_clear_casinos_status()
    payouts_casinos_progress_wrap.pack(fill="x", pady=(0, 6), after=payouts_top)
    payouts_casinos_progress_label.configure(text="Updating casinos (00:00)")
    payouts_casinos_progress_warning.configure(text="")
    _payouts_stop_casinos_timer()
    _payouts_tick_casinos_elapsed()
    try:
        payouts_casinos_progress.start()
    except Exception:
        pass
    payouts_update_action_buttons()

    def finish_failed(message: str):
        payouts_casinos_fetch_ui["busy"] = False
        payouts_casinos_fetch_ui["ready"] = False
        payouts_casinos_fetch_ui["started_at"] = None
        payouts_casinos_fetch_ui["last_error"] = message
        _payouts_stop_casinos_timer()
        try:
            payouts_casinos_progress.stop()
        except Exception:
            pass
        payouts_casinos_progress_wrap.pack_forget()
        payouts_set_casinos_status(False, message, show_retry=True)
        payouts_update_action_buttons()

    if not pat:
        root.after(0, lambda: finish_failed(_PAYOUTS_CASINOS_FAIL_PAT_MISSING))
        return

    def work():
        # Same 403 often means bad/missing PAT or not on the work network.
        pat_status = backend.verifyPatStatus()
        if pat_status == "empty":
            root.after(0, lambda: finish_failed(_PAYOUTS_CASINOS_FAIL_PAT_MISSING))
            return
        if pat_status != "ok":
            root.after(0, lambda: finish_failed(_PAYOUTS_CASINOS_FAIL_PAT_NETWORK))
            return

        rc = 0
        try:
            rc = fetch.fetchCasinos(pat)
        except Exception as e:
            logger.exception("Payouts fetchCasinos failed: %s", e)
            rc = -1

        def finish():
            payouts_casinos_fetch_ui["busy"] = False
            payouts_casinos_fetch_ui["ready"] = rc == 0
            payouts_casinos_fetch_ui["started_at"] = None
            payouts_casinos_fetch_ui["last_error"] = None if rc == 0 else "fetch failed"
            _payouts_stop_casinos_timer()
            try:
                payouts_casinos_progress.stop()
            except Exception:
                pass
            payouts_casinos_progress_wrap.pack_forget()
            if rc == 0:
                payouts_set_casinos_status(
                    True,
                    "Casinos updated successfully.",
                    show_retry=False,
                )
            else:
                payouts_set_casinos_status(
                    False,
                    _PAYOUTS_CASINOS_FAIL_PAT_NETWORK,
                    show_retry=True,
                )
            payouts_update_action_buttons()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()

payouts_scroll = ctk.CTkScrollableFrame(payouts_outer, fg_color="transparent")
payouts_scroll.pack(expand=True, fill="both")

# ---------- Mode (auto-detect + optional manual override) ----------
payouts_detected_mode_label = ctk.CTkLabel(
    payouts_scroll,
    text="Payout mode detected: —",
    font=ctk.CTkFont(weight="bold"),
    anchor="w",
)
payouts_detected_mode_label.pack(anchor="w", pady=(5, 2))

payouts_casinos_status_frame = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_casinos_status_label = ctk.CTkLabel(
    payouts_casinos_status_frame,
    text="",
    font=ctk.CTkFont(size=12),
    wraplength=380,
    justify="left",
    anchor="w",
)
payouts_casinos_status_label.pack(anchor="w", fill="x")
payouts_casinos_retry_btn = ctk.CTkButton(
    payouts_casinos_status_frame,
    text="Retry",
    width=70,
    height=26,
    command=lambda: payouts_start_casinos_refresh(),
)

payouts_manual_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_manual_row.pack(fill="x", pady=(0, 4))
payouts_manual_var = ctk.BooleanVar(value=False)
payouts_manual_check = ctk.CTkCheckBox(
    payouts_manual_row,
    text="Manual",
    variable=payouts_manual_var,
)
payouts_manual_check.pack(side="left")


def open_payout_requirements():
    webbrowser.open_new_tab("https://wiki.evolution.com/spaces/SD/pages/71377332/Operator+requirements")


payouts_mode_var = ctk.StringVar(value="Single game")
payouts_toggle_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
# Packed only when Manual is enabled.
ctk.CTkSegmentedButton(
    payouts_toggle_row,
    values=["Single game", "Multiple games"],
    variable=payouts_mode_var,
).pack(side="left", anchor="w")

# ---------- File selection ----------
ctk.CTkLabel(payouts_scroll, text="Select xlsx file:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_file_entry = ctk.CTkEntry(payouts_scroll, state="disabled")
payouts_file_entry.pack(fill="x", pady=2)

payouts_drop_zone = ctk.CTkFrame(
    payouts_scroll, fg_color=("gray85", "gray25"), corner_radius=8,
    border_width=1, border_color=("gray65", "gray40"), height=55,
)
payouts_drop_zone.pack(fill="x", pady=(4, 2))
payouts_drop_zone.pack_propagate(False)
payouts_drop_hint = ctk.CTkLabel(payouts_drop_zone, text="Drop an Excel file here or click to browse")
payouts_drop_hint.pack(expand=True)

payouts_browse_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_browse_row.pack(fill="x", pady=(2, 0))


def payouts_require_transaction_ids():
    if payouts_manual_var.get():
        return payouts_mode_var.get() == "Multiple games"
    detected = payouts_selected_file.get("detected_multiple")
    if detected is not None:
        return bool(detected)
    return payouts_mode_var.get() == "Multiple games"


def payouts_update_detected_mode_label():
    detected = payouts_selected_file.get("detected_multiple")
    if detected is None:
        payouts_detected_mode_label.configure(text="Payout mode detected: —")
    else:
        mode = "Multiple games" if detected else "Single game"
        payouts_detected_mode_label.configure(text=f"Payout mode detected: {mode}")


def payouts_set_file_entry_text(filepath):
    payouts_file_entry.configure(state="normal")
    payouts_file_entry.delete(0, "end")
    if filepath:
        payouts_file_entry.insert(0, filepath)
    payouts_file_entry.configure(state="disabled")


def payouts_refresh_mode_fields():
    multiple = payouts_require_transaction_ids()
    if multiple:
        payouts_game_id_label.configure(text="First Game ID")
        payouts_game_timestamp_label.configure(text="First Game Time Stamp")
        # Order: First ID → Last ID → First timestamp → Last timestamp → name
        payouts_second_game_id_label.pack(
            anchor="w", pady=(5, 2), before=payouts_game_timestamp_label
        )
        payouts_second_game_id_entry.pack(
            fill="x", pady=2, before=payouts_game_timestamp_label
        )
        payouts_second_game_timestamp_label.pack(
            anchor="w", pady=(5, 2), before=payouts_name_label
        )
        payouts_second_game_timestamp_entry.pack(
            fill="x", pady=2, before=payouts_name_label
        )
        payouts_single_mode_note_label.pack_forget()
    else:
        payouts_game_id_label.configure(text="Game ID")
        payouts_game_timestamp_label.configure(text="Game time stamp")
        payouts_second_game_id_label.pack_forget()
        payouts_second_game_id_entry.pack_forget()
        payouts_second_game_timestamp_label.pack_forget()
        payouts_second_game_timestamp_entry.pack_forget()
        payouts_single_mode_note_label.pack(anchor="w", pady=(8, 0))


def payouts_recheck_excel_file():
    """Re-run validation and casino scan for the current path. Keeps path when invalid so Refresh can retry."""
    path = payouts_selected_file["path"]
    if not path:
        payouts_selected_file["excel_ok"] = False
        payouts_selected_file["detected_multiple"] = None
        payouts_update_detected_mode_label()
        payouts_refresh_mode_fields()
        payouts_status_label.configure(text="Status: No file selected.")
        payouts_update_action_buttons()
        return
    if not os.path.exists(path):
        logger.warning("Excel path no longer exists: %s", path)
        payouts_selected_file["path"] = None
        payouts_selected_file["excel_ok"] = False
        payouts_selected_file["detected_multiple"] = None
        payouts_set_file_entry_text(None)
        payouts_set_casino_list([])
        payouts_update_detected_mode_label()
        payouts_refresh_mode_fields()
        payouts_status_label.configure(text="Status: File no longer found on disk.")
        payouts_update_action_buttons()
        return

    if not payouts_manual_var.get():
        multiple, detect_err = refunds.detect_payout_mode(path)
        if detect_err:
            payouts_selected_file["excel_ok"] = False
            payouts_selected_file["detected_multiple"] = None
            payouts_update_detected_mode_label()
            payouts_refresh_mode_fields()
            payouts_status_label.configure(text=f"Status: {detect_err}")
            payouts_set_casino_list([])
            payouts_update_action_buttons()
            return
        payouts_selected_file["detected_multiple"] = multiple
        payouts_update_detected_mode_label()
        desired = "Multiple games" if multiple else "Single game"
        if payouts_mode_var.get() != desired:
            payouts_mode_var.set(desired)
        payouts_refresh_mode_fields()
    else:
        # Keep last auto detection visible even while overriding manually.
        if payouts_selected_file.get("detected_multiple") is None:
            multiple, detect_err = refunds.detect_payout_mode(path)
            if not detect_err:
                payouts_selected_file["detected_multiple"] = multiple
        payouts_update_detected_mode_label()
        payouts_refresh_mode_fields()

    try:
        ok, err = refunds.isExcelValid(path, require_transaction_ids=payouts_require_transaction_ids())
    except Exception as e:
        logger.error("Excel validation failed for %s: %s", path, e)
        payouts_selected_file["excel_ok"] = False
        payouts_status_label.configure(text="Status: Could not read file.")
        payouts_set_casino_list([])
        payouts_update_action_buttons()
        return
    if not ok:
        payouts_selected_file["excel_ok"] = False
        payouts_status_label.configure(text=f"Status: {err or 'Invalid file; use Refresh.'}")
        payouts_set_casino_list([])
        payouts_update_action_buttons()
        return
    payouts_selected_file["excel_ok"] = True
    try:
        casinos = refunds.scanCasinos(path, require_transaction_ids=payouts_require_transaction_ids())
        payouts_set_casino_list(casinos)
        mode = "Multiple games" if payouts_require_transaction_ids() else "Single game"
        payouts_status_label.configure(text=f"Status: File OK ({mode}).")
    except Exception as e:
        logger.error("Failed to scan casinos from %s: %s", path, e)
        payouts_selected_file["excel_ok"] = False
        payouts_status_label.configure(text="Status: Failed to read casinos from file.")
        payouts_set_casino_list([])
    payouts_update_action_buttons()


def payouts_select_file(filepath):
    if not filepath:
        return
    if not os.path.isfile(filepath) or Path(filepath).suffix.lower() not in (".xlsx", ".xls"):
        messagebox.showerror("Payouts", "Select a valid Excel file (.xlsx or .xls).")
        return
    logger.info("File selected for payouts: %s", filepath)
    payouts_selected_file["path"] = filepath
    payouts_set_file_entry_text(filepath)
    payouts_recheck_excel_file()


def payouts_browse(event=None):
    filepath = filedialog.askopenfilename(
        title="Select xlsx file",
        filetypes=[("Excel files", "*.xlsx *.xls"), ("All files", "*.*")],
    )
    payouts_select_file(filepath)


payouts_drop_queue = queue.SimpleQueue()


def payouts_on_drop(files):
    # Do not call Tk from the native Windows drop callback. Process it later
    # from the regular Tk event loop, after the native callback has returned.
    payouts_drop_queue.put(tuple(files))


def payouts_poll_drops():
    try:
        while True:
            files = payouts_drop_queue.get_nowait()
            if len(files) != 1:
                messagebox.showerror("Payouts", "Drop one Excel file at a time.")
                continue
            raw = files[0]
            if isinstance(raw, bytes):
                try:
                    raw = raw.decode("utf-8")
                except UnicodeDecodeError:
                    raw = raw.decode("mbcs", errors="replace")
            payouts_select_file(os.fsdecode(raw))
    except queue.Empty:
        pass
    finally:
        root.after(100, payouts_poll_drops)


payouts_drop_zone.bind("<Button-1>", payouts_browse)
payouts_drop_hint.bind("<Button-1>", payouts_browse)
try:
    import windnd
    windnd.hook_dropfiles(payouts_drop_zone, func=payouts_on_drop)
    root.after(100, payouts_poll_drops)
except Exception:
    payouts_drop_hint.configure(text="Click to browse Excel files")


def payouts_refresh():
    logger.info("Refresh: re-checking Excel file")
    payouts_recheck_excel_file()


ctk.CTkButton(payouts_browse_row, text="Browse", corner_radius=20, command=payouts_browse).pack(side="left", padx=(0, 8))
ctk.CTkButton(payouts_browse_row, text="Refresh", corner_radius=20, command=payouts_refresh).pack(side="left")

payouts_status_label = ctk.CTkLabel(payouts_scroll, text="Status: File not selected.", fg_color="transparent")
payouts_status_label.pack(anchor="w", pady=(2, 4))

payouts_requirements_section = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_requirements_section.pack(fill="x", pady=(2, 6))
ctk.CTkLabel(
    payouts_requirements_section,
    text="Check operator requirements, as app doesn't do this by itself.",
    font=ctk.CTkFont(size=12),
    wraplength=380,
    justify="left",
    anchor="w",
).pack(anchor="w", pady=(0, 4))
ctk.CTkButton(
    payouts_requirements_section,
    text="Operator Requirements",
    width=160,
    height=28,
    command=open_payout_requirements,
).pack(anchor="w")
payouts_single_mode_note_label = ctk.CTkLabel(
    payouts_requirements_section,
    text=(
        "Note: the transaction IDs are not present in the file of single game cancelation "
        "(as of this update). Please add them manually."
    ),
    font=ctk.CTkFont(size=12),
    text_color=("#d7263d", "#ff6b6b"),
    wraplength=380,
    justify="left",
    anchor="w",
)
# Default mode is Single game, so show the note immediately on first open.
payouts_single_mode_note_label.pack(anchor="w", pady=(8, 0))

payouts_cas_req_frame = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_cas_req_frame.pack(fill="x", pady=(6, 8))
ctk.CTkLabel(
    payouts_cas_req_frame,
    text="Number of selected casinos that require:",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w")
payouts_casino_req_summary = ctk.CTkLabel(
    payouts_cas_req_frame,
    text="• Transaction IDs: 0\n• Funds Transfer: 0",
    justify="left",
    anchor="w",
)
payouts_casino_req_summary.pack(anchor="w", padx=(10, 0))


def payouts_update_requirements_summary():
    payouts_casino_req_summary.configure(
        text=(
            f"• Transaction IDs: {len(payouts_tx_selected)}\n"
            f"• Funds Transfer: {len(payouts_ft_selected)}"
        )
    )


def payouts_update_edit_list_button_state():
    ok = bool(payouts_selected_file.get("excel_ok")) and len(payouts_all_casinos) > 0
    payouts_edit_lists_btn.configure(state="normal" if ok else "disabled")


def payouts_open_edit_casinos_dialog():
    if not payouts_all_casinos or not payouts_selected_file.get("excel_ok"):
        return
    tx_enabled = payouts_require_transaction_ids()
    win = ctk.CTkToplevel(root)
    win.title("Casino lists")
    win.geometry("560x520")
    win.transient(root)
    win.grab_set()

    scroll = ctk.CTkScrollableFrame(win, height=400)
    scroll.pack(fill="both", expand=True, padx=12, pady=(12, 8))

    ctk.CTkLabel(
        scroll,
        text="Per casino: enable Transaction ID(s) in the letter, and/or funds-transfer credit wording.",
        wraplength=520,
        justify="left",
        anchor="w",
        font=ctk.CTkFont(size=12),
    ).pack(anchor="w", pady=(0, 8))

    grid = ctk.CTkFrame(scroll, fg_color="transparent")
    grid.pack(fill="both", expand=True)
    grid.grid_columnconfigure(0, weight=1)

    ctk.CTkLabel(grid, text="Casino", font=ctk.CTkFont(weight="bold")).grid(
        row=0, column=0, sticky="w", padx=(4, 8), pady=(0, 6)
    )
    tx_header = ctk.CTkLabel(grid, text="Transaction IDs", font=ctk.CTkFont(weight="bold"))
    tx_header.grid(
        row=0, column=1, padx=8, pady=(0, 6)
    )
    if not tx_enabled:
        tx_header.configure(text_color=("gray55", "gray55"))
    ctk.CTkLabel(grid, text="Funds transfer", font=ctk.CTkFont(weight="bold")).grid(
        row=0, column=2, padx=8, pady=(0, 6)
    )

    ft_vars = {}
    tx_vars = {}
    for row_idx, c in enumerate(payouts_all_casinos, start=1):
        ctk.CTkLabel(grid, text=c, anchor="w").grid(
            row=row_idx, column=0, sticky="ew", padx=(4, 8), pady=2
        )
        tv = ctk.BooleanVar(value=c in payouts_tx_selected)
        fv = ctk.BooleanVar(value=c in payouts_ft_selected)
        tx_vars[c] = tv
        ft_vars[c] = fv
        tx_checkbox = ctk.CTkCheckBox(grid, text="", variable=tv, width=24)
        tx_checkbox.grid(
            row=row_idx, column=1, padx=8, pady=2
        )
        if not tx_enabled:
            tx_checkbox.configure(state="disabled")
        ctk.CTkCheckBox(grid, text="", variable=fv, width=24).grid(
            row=row_idx, column=2, padx=8, pady=2
        )

    btns = ctk.CTkFrame(win, fg_color="transparent")
    btns.pack(fill="x", padx=12, pady=(0, 12))

    def save_lists():
        payouts_ft_selected.clear()
        payouts_tx_selected.clear()
        for c, var in ft_vars.items():
            if var.get():
                payouts_ft_selected.add(c)
        for c, var in tx_vars.items():
            if var.get():
                payouts_tx_selected.add(c)
        backend.save_payout_preferences(
            sorted(payouts_ft_selected),
            sorted(payouts_tx_selected),
        )
        payouts_update_requirements_summary()
        win.destroy()

    ctk.CTkButton(btns, text="Save", width=100, command=save_lists).pack(side="left", padx=(0, 8))
    ctk.CTkButton(btns, text="Cancel", width=100, command=win.destroy).pack(side="left")


def payouts_set_casino_list(casinos):
    payouts_all_casinos.clear()
    payouts_all_casinos.extend(casinos)
    payouts_ft_selected.clear()
    payouts_tx_selected.clear()
    if casinos:
        prefs = backend.load_payout_preferences()
        fk = {refunds.clean_casino_key(x) for x in prefs.get("funds_transfer_casinos", [])}
        tk = {refunds.clean_casino_key(x) for x in prefs.get("transaction_ids_casinos", [])}
        for c in casinos:
            k = refunds.clean_casino_key(c)
            if k in fk:
                payouts_ft_selected.add(c)
            if k in tk:
                payouts_tx_selected.add(c)
    payouts_update_requirements_summary()
    payouts_update_edit_list_button_state()


payouts_edit_lists_btn = ctk.CTkButton(
    payouts_cas_req_frame,
    text="Edit list",
    corner_radius=20,
    width=120,
    state="disabled",
    command=payouts_open_edit_casinos_dialog,
)
payouts_edit_lists_btn.pack(anchor="w", pady=(8, 0))

def _extension_known_ids():
    return {str(s.get("id")) for s in extension_signals if s.get("id")}


def payouts_apply_extension_signal(signal):
    if not signal:
        return
    table = (signal.get("number") or "").strip()
    game_id = (signal.get("id") or "").strip()
    ts = extension_bridge.format_payout_timestamp(signal)
    if table:
        payouts_table_entry.delete(0, "end")
        payouts_table_entry.insert(0, table)
    if game_id:
        payouts_game_id_entry.delete(0, "end")
        payouts_game_id_entry.insert(0, game_id)
    if ts:
        payouts_game_timestamp_entry.delete(0, "end")
        payouts_game_timestamp_entry.insert(0, ts)
    short_id = f"{game_id[:8]}…" if game_id else "—"
    payouts_status_label.configure(
        text=f"Status: Applied extension signal #{table or '—'} / {short_id}"
    )
    payouts_update_action_buttons()
    logger.info(
        "Extension signal applied: table=%s id=%s time=%s",
        table,
        game_id,
        signal.get("time"),
    )


_extension_poll_busy = False


def _extension_poll_once(reschedule=True):
    """Poll inbox once. reschedule=True keeps the normal 1.5s loop going."""
    global _extension_poll_after_id, _extension_poll_busy, extension_signals

    def schedule_next():
        global _extension_poll_after_id
        _extension_poll_after_id = root.after(1500, _extension_poll_tick)

    if _extension_poll_busy:
        if reschedule:
            schedule_next()
        return
    _extension_poll_busy = True
    try:
        try:
            result = extension_bridge.poll_inbox(_extension_known_ids())
        except Exception:
            logger.exception("Extension inbox poll failed")
            result = {"added": [], "removed_ids": []}

        changed = False
        removed = set(result.get("removed_ids") or [])
        if removed:
            before = len(extension_signals)
            for s in list(extension_signals):
                if str(s.get("id")) in removed:
                    extension_bridge.archive_signal(s)
            extension_signals = [
                s for s in extension_signals if str(s.get("id")) not in removed
            ]
            extension_bridge.queue_extension_removal(*removed)
            changed = changed or len(extension_signals) != before
        for signal in result.get("added") or []:
            sid = str(signal.get("id") or "")
            if not sid:
                continue
            # Don't revive a signal we just tombstoned this tick
            if sid in removed:
                continue
            # Don't revive Clear/archive races (TFA re-POST after TF Clear)
            if extension_bridge.is_archived(sid):
                continue
            extension_signals = [
                s for s in extension_signals if str(s.get("id")) != sid
            ]
            extension_signals.append(signal)
            changed = True
        if changed:
            extension_signals[:] = extension_bridge.sort_signals(extension_signals)[:50]
            signals_refresh_list()
    finally:
        _extension_poll_busy = False
        if reschedule:
            schedule_next()


def _extension_poll_tick():
    """Poll inbox on the UI timer — no new thread every second."""
    _extension_poll_once(reschedule=True)


def start_extension_inbox_poller():
    global extension_signals
    extension_bridge.inbox_dir()
    try:
        purged = extension_bridge.purge_archive()
        if purged:
            logger.info("Startup archive purge removed %s old entr(y/ies)", purged)
    except Exception:
        logger.exception("Archive purge failed")
    try:
        restored = extension_bridge.load_active_signals()
        if restored:
            extension_signals[:] = restored
            logger.info("Restored %s active signal(s) from disk", len(restored))
    except Exception:
        logger.exception("Failed to restore active signals")
    try:
        extension_bridge.start_bridge_server()
    except OSError:
        logger.exception(
            "Extension bridge HTTP server failed to start — TFA cannot write inbox files"
        )
    signals_refresh_list()
    _extension_poll_tick()
    logger.info(
        "Extension inbox poller started (%s) bridge=%s archive=%s",
        extension_bridge.inbox_dir(),
        extension_bridge.bridge_url(),
        extension_bridge.archive_path(),
    )


# ---------- Input fields ----------
# Order: Table → Game ID(s) → Game time stamp(s) → name…
ctk.CTkLabel(payouts_scroll, text="Table Number", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_table_entry = ctk.CTkEntry(payouts_scroll)
payouts_table_entry.pack(fill="x", pady=2)

payouts_game_id_label = ctk.CTkLabel(
    payouts_scroll, text="Game ID", font=ctk.CTkFont(weight="bold")
)
payouts_game_id_label.pack(anchor="w", pady=(5, 2))
payouts_game_id_entry = ctk.CTkEntry(payouts_scroll)
payouts_game_id_entry.pack(fill="x", pady=2)

payouts_second_game_id_label = ctk.CTkLabel(
    payouts_scroll, text="Last Game ID", font=ctk.CTkFont(weight="bold")
)
payouts_second_game_id_entry = ctk.CTkEntry(payouts_scroll)

payouts_game_timestamp_label = ctk.CTkLabel(
    payouts_scroll, text="Game time stamp", font=ctk.CTkFont(weight="bold")
)
payouts_game_timestamp_label.pack(anchor="w", pady=(5, 2))
payouts_game_timestamp_entry = ctk.CTkEntry(payouts_scroll)
payouts_game_timestamp_entry.pack(fill="x", pady=2)

payouts_second_game_timestamp_label = ctk.CTkLabel(
    payouts_scroll, text="Last Game Time Stamp", font=ctk.CTkFont(weight="bold")
)
payouts_second_game_timestamp_entry = ctk.CTkEntry(payouts_scroll)

payouts_name_label = ctk.CTkLabel(
    payouts_scroll, text="SSS Full Name", font=ctk.CTkFont(weight="bold")
)
payouts_name_label.pack(anchor="w", pady=(5, 2))
payouts_name_entry = ctk.CTkEntry(payouts_scroll)
payouts_name_entry.pack(fill="x", pady=2)

ctk.CTkLabel(payouts_scroll, text="Reason for refund:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_reason_textbox = ctk.CTkTextbox(payouts_scroll, height=80)
payouts_reason_textbox.pack(fill="x", pady=2)

ctk.CTkLabel(payouts_scroll, text="Related to", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_related_var = ctk.StringVar(value="jira")
payouts_related_radio_frame = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_related_radio_frame.pack(anchor="w", pady=(0, 4))
ctk.CTkRadioButton(payouts_related_radio_frame, text="Jira", variable=payouts_related_var, value="jira").pack(side="left", padx=(0, 10))
ctk.CTkRadioButton(payouts_related_radio_frame, text="TTS", variable=payouts_related_var, value="tts").pack(side="left")
payouts_related_entry = ctk.CTkEntry(payouts_scroll, placeholder_text="Ticket ID or reference")
payouts_related_entry.pack(fill="x", pady=(0, 12))

_payout_ui_prefs = backend.load_payout_preferences()
payouts_open_individual_tabs_var = ctk.BooleanVar(
    value=_payout_ui_prefs.get("open_individual_payout_tabs", False),
)
ctk.CTkCheckBox(
    payouts_scroll,
    text="Also open each new payout issue in a separate tab",
    variable=payouts_open_individual_tabs_var,
).pack(anchor="w", pady=(10, 14))


def payouts_on_open_individual_tabs_changed(*_):
    backend.save_open_individual_payout_tabs_preference(payouts_open_individual_tabs_var.get())


payouts_open_individual_tabs_var.trace_add("write", payouts_on_open_individual_tabs_changed)


# ---------- Logic ----------
def payouts_is_valid_timestamp(value):
    try:
        datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S UTC")
        return True
    except ValueError:
        return False


def payouts_fields_valid():
    multiple = payouts_require_transaction_ids()
    if not payouts_casinos_fetch_ui.get("ready", False):
        return False
    if not payouts_selected_file["path"] or not payouts_selected_file.get("excel_ok"):
        return False
    if not payouts_table_entry.get().strip():
        return False
    if not payouts_is_valid_timestamp(payouts_game_timestamp_entry.get()):
        return False
    if multiple and not payouts_is_valid_timestamp(payouts_second_game_timestamp_entry.get()):
        return False
    if not payouts_game_id_entry.get().strip():
        return False
    if multiple and not payouts_second_game_id_entry.get().strip():
        return False
    if not payouts_name_entry.get().strip():
        return False
    if not payouts_reason_textbox.get("1.0", "end").strip():
        return False
    if not payouts_related_entry.get().strip():
        return False
    return True

def payouts_update_action_buttons():
    if payouts_create_busy:
        payouts_continue_btn.configure(state="disabled")
    else:
        payouts_continue_btn.configure(state="normal" if payouts_fields_valid() else "disabled")


def payouts_clear_form_after_success():
    payouts_selected_file["path"] = None
    payouts_selected_file["excel_ok"] = False
    payouts_selected_file["detected_multiple"] = None
    payouts_set_file_entry_text(None)
    payouts_status_label.configure(text="Status: File not selected.")
    payouts_set_casino_list([])
    payouts_table_entry.delete(0, "end")
    payouts_game_timestamp_entry.delete(0, "end")
    payouts_second_game_timestamp_entry.delete(0, "end")
    payouts_game_id_entry.delete(0, "end")
    payouts_second_game_id_entry.delete(0, "end")
    payouts_name_entry.delete(0, "end")
    payouts_reason_textbox.delete("1.0", "end")
    payouts_related_entry.delete(0, "end")
    payouts_related_var.set("jira")
    payouts_update_detected_mode_label()
    payouts_update_action_buttons()


def payouts_retry_failed(casinos=None):
    """Retry only failed casino payout creates from the last job folder."""
    logger.info("Retry pressed: Create Ticket(s) (casinos=%s)", casinos)
    global payouts_create_busy, payouts_last_job
    job = payouts_last_job
    if not job or not job.get("folder_code"):
        logger.warning("payouts_retry_failed: no last job context")
        return
    failed = list(casinos) if casinos is not None else list(job.get("failed") or [])
    if not failed:
        return
    if payouts_create_busy:
        return
    payouts_create_busy = True
    payouts_update_action_buttons()
    payouts_status_label.configure(
        text=f"Status: Retrying {len(failed)} failed casino ticket(s)…"
    )
    show_creating_tickets_overlay()
    play_sound()

    def work():
        try:
            backend.sendPayouts(
                job["folder_code"],
                job["table"],
                job["timeStamp"],
                job["gameID"],
                job["relatedTo"],
                job["link"],
                open_individual_payout_tabs=job.get("open_individual_payout_tabs", False),
                only_casinos=failed,
            )
        except Exception as e:
            logger.error("Payout retry failed to start: %s", e)

            def fail():
                global payouts_create_busy
                hide_creating_tickets_overlay(force=True)
                payouts_create_busy = False
                payouts_status_label.configure(text=f"Status: Error - {e}")
                payouts_update_action_buttons()

            root.after(0, fail)

    threading.Thread(target=work, daemon=True).start()


def _on_payout_batch_complete(result):
    def finish():
        global payouts_create_busy, payouts_last_job
        payouts_create_busy = False
        payouts_last_job = dict(result) if result else None
        attempted = int((result or {}).get("attempted") or 0)
        created = int((result or {}).get("created") or 0)
        failed = list((result or {}).get("failed") or [])
        err = (result or {}).get("error")

        if err and not failed and created == 0:
            hide_creating_tickets_overlay(force=True)
            payouts_status_label.configure(text=f"Status: Error - {err}")
            payouts_update_action_buttons()
            return

        if failed:
            hide_creating_tickets_overlay(force=True)
            payouts_status_label.configure(
                text=f"Status: Created {created} of {attempted}; {len(failed)} failed."
            )
            payouts_update_action_buttons()
            show_payout_bad_request_popup(
                failed,
                on_retry=payouts_retry_failed,
                attempted=attempted,
                created=created,
            )
            return

        if attempted > 0 and created == attempted:
            play_sound()
            payouts_clear_form_after_success()
            show_tickets_created_popup()
            logger.info(
                "Payout flow completed successfully — created %s/%s, fields cleared",
                created,
                attempted,
            )
            return

        hide_creating_tickets_overlay(force=True)
        payouts_status_label.configure(
            text=f"Status: Created {created} of {attempted}."
        )
        payouts_update_action_buttons()

    root.after(0, finish)


backend.set_payout_complete_callback(_on_payout_batch_complete)


def payouts_continue():
    logger.info("Button pressed: Create Ticket(s)")
    global payouts_create_busy
    if payouts_create_busy:
        logger.warning("Create Ticket(s) ignored — payout create already in progress")
        payouts_status_label.configure(text="Status: Payout tickets are still being created…")
        return
    if not payouts_fields_valid():
        if not payouts_casinos_fetch_ui.get("ready", False):
            payouts_status_label.configure(text="Status: Casinos are still updating. Please wait.")
        logger.warning("payouts_continue called with invalid fields, aborting")
        return

    excelFileLocation = payouts_selected_file["path"]
    ok, err = refunds.isExcelValid(
        excelFileLocation, require_transaction_ids=payouts_require_transaction_ids()
    )
    if not ok:
        logger.warning("Payout continue blocked: %s", err)
        payouts_selected_file["excel_ok"] = False
        payouts_status_label.configure(text=f"Status: {err or 'Invalid file; use Refresh.'}")
        payouts_update_action_buttons()
        return
    fullName = payouts_name_entry.get().strip()
    description = payouts_reason_textbox.get("1.0", "end").strip()
    tableNumber = payouts_table_entry.get().strip()
    first_game_timestamp = payouts_game_timestamp_entry.get().strip()
    second_game_timestamp = payouts_second_game_timestamp_entry.get().strip()
    first_game_id = payouts_game_id_entry.get().strip()
    second_game_id = payouts_second_game_id_entry.get().strip()
    if payouts_require_transaction_ids():
        gameTimeStamp = f"{first_game_timestamp}, {second_game_timestamp}"
        gameID = f"{first_game_id}, {second_game_id}"
        description_for_letter = (
            f"{description}\n"
            f"\nThe affected games are from: {first_game_id} / {first_game_timestamp} "
            f"until {second_game_id} / {second_game_timestamp}"
        )
    else:
        gameTimeStamp = first_game_timestamp
        gameID = first_game_id
        description_for_letter = description
    relatedTo = payouts_related_var.get()
    link = payouts_related_entry.get().strip()
    logger.info("Payout continue - table: %s, gameID: %s, relatedTo: %s, agent: %s", tableNumber, gameID, relatedTo, fullName)

    payouts_create_busy = True
    payouts_update_action_buttons()
    payouts_status_label.configure(text="Status: Creating payout ticket(s)…")
    show_creating_tickets_overlay()
    play_sound()

    open_tabs = payouts_open_individual_tabs_var.get()
    ft_selected = sorted(payouts_ft_selected)
    tx_selected = sorted(payouts_tx_selected)
    require_tx = payouts_require_transaction_ids()

    def work():
        global payouts_create_busy
        try:
            code = refunds.generateDescriptions(
                excelFileLocation,
                ft_selected,
                fullName,
                description_for_letter,
                require_transaction_ids=require_tx,
                transaction_ids_casinos=tx_selected,
            )
            backend.sendPayouts(
                code,
                tableNumber,
                gameTimeStamp,
                gameID,
                relatedTo,
                link,
                open_individual_payout_tabs=open_tabs,
            )
        except Exception as e:
            logger.error("Failed to process payouts: %s", e)

            def fail():
                global payouts_create_busy
                hide_creating_tickets_overlay(force=True)
                payouts_create_busy = False
                payouts_status_label.configure(text=f"Status: Error - {e}")
                payouts_update_action_buttons()

            root.after(0, fail)

    threading.Thread(target=work, daemon=True).start()


for widget in [
    payouts_table_entry,
    payouts_game_id_entry,
    payouts_second_game_id_entry,
    payouts_game_timestamp_entry,
    payouts_second_game_timestamp_entry,
    payouts_name_entry,
    payouts_related_entry,
]:
    widget.bind("<KeyRelease>", lambda e: payouts_update_action_buttons())

payouts_reason_textbox.bind("<KeyRelease>", lambda e: payouts_update_action_buttons())
payouts_related_var.trace_add("write", lambda *a: payouts_update_action_buttons())


payouts_buttons_row = ctk.CTkFrame(payouts_outer, fg_color="transparent")
payouts_continue_btn = ctk.CTkButton(
    payouts_buttons_row,
    text="Create Ticket(s)",
    corner_radius=20,
    width=160,
    height=45,
    state="disabled",
    command=payouts_continue,
)
payouts_continue_btn.pack(side="left")
payouts_buttons_row.pack(pady=(10, 5))


def payouts_on_payout_mode_change(*_):
    payouts_refresh_mode_fields()
    if payouts_manual_var.get():
        payouts_recheck_excel_file()
    payouts_update_action_buttons()


def payouts_on_manual_change(*_):
    if payouts_manual_var.get():
        detected = payouts_selected_file.get("detected_multiple")
        if detected is not None:
            desired = "Multiple games" if detected else "Single game"
            if payouts_mode_var.get() != desired:
                payouts_mode_var.set(desired)
        payouts_toggle_row.pack(fill="x", pady=(0, 6), after=payouts_manual_row)
    else:
        payouts_toggle_row.pack_forget()
    payouts_recheck_excel_file()


payouts_mode_var.trace_add("write", payouts_on_payout_mode_change)
payouts_manual_var.trace_add("write", payouts_on_manual_change)


# ------------------ DIVIDE REFUNDS SCREEN ------------------ #
divide_selected_file = {"path": None, "excel_ok": False, "multiple_games": None}
divide_all_casinos = []
divide_ft_selected = set()

divide_outer = ctk.CTkFrame(divide_refunds_frame, fg_color="transparent")
divide_outer.pack(expand=True, fill="both", padx=20, pady=10)

divide_top = ctk.CTkFrame(divide_outer, fg_color="transparent")
divide_top.pack(fill="x", pady=(0, 8))
ctk.CTkLabel(divide_top, text="Divide Refunds", font=ctk.CTkFont(size=20, weight="bold")).pack(
    side="left"
)
ctk.CTkButton(divide_top, text="Back", width=80, command=show_payouts).pack(side="right")

divide_run_btn = ctk.CTkButton(
    divide_outer,
    text="Divide",
    height=36,
    state="disabled",
    command=lambda: divide_run(),
)
divide_run_btn.pack(side="bottom", fill="x", pady=(8, 0))

divide_scroll = ctk.CTkFrame(divide_outer, fg_color="transparent")
divide_scroll.pack(fill="both", expand=True)

ctk.CTkLabel(divide_scroll, text="Select xlsx file:", font=ctk.CTkFont(weight="bold")).pack(
    anchor="w", pady=(5, 2)
)
divide_file_entry = ctk.CTkEntry(divide_scroll, state="disabled")
divide_file_entry.pack(fill="x", pady=2)

divide_browse_row = ctk.CTkFrame(divide_scroll, fg_color="transparent")
divide_browse_row.pack(fill="x", pady=(2, 0))


def divide_set_file_entry_text(filepath):
    divide_file_entry.configure(state="normal")
    divide_file_entry.delete(0, "end")
    if filepath:
        divide_file_entry.insert(0, filepath)
    divide_file_entry.configure(state="disabled")


def divide_update_status():
    path = divide_selected_file.get("path")
    if not path:
        divide_status_label.configure(text="No file selected.", text_color=("gray45", "gray60"))
        divide_mode_label.configure(text="Detected mode: —")
        return
    if divide_selected_file.get("excel_ok"):
        mode = (
            "Multiple games"
            if divide_selected_file.get("multiple_games")
            else "Single game"
        )
        divide_status_label.configure(
            text=f"Valid file ({len(divide_all_casinos)} casino(s)).",
            text_color=("#1e7a36", "#3dd068"),
        )
        divide_mode_label.configure(text=f"Detected mode: {mode}")
    else:
        divide_status_label.configure(
            text=divide_selected_file.get("error") or "Invalid file.",
            text_color=("#d7263d", "#ff6b6b"),
        )
        divide_mode_label.configure(text="Detected mode: —")


def divide_update_ft_summary():
    divide_ft_summary.configure(text=f"• Funds Transfer: {len(divide_ft_selected)}")


def divide_update_action_buttons():
    ok = bool(divide_selected_file.get("excel_ok")) and len(divide_all_casinos) > 0
    divide_edit_ft_btn.configure(state="normal" if ok else "disabled")
    can_run = ok and divide_people_entry.get().strip().isdigit()
    divide_run_btn.configure(state="normal" if can_run else "disabled")


def divide_set_casino_list(casinos):
    divide_all_casinos.clear()
    divide_all_casinos.extend(casinos)
    divide_ft_selected.clear()
    if casinos:
        prefs = backend.load_payout_preferences()
        fk = {refunds.clean_casino_key(x) for x in prefs.get("funds_transfer_casinos", [])}
        for c in casinos:
            if refunds.clean_casino_key(c) in fk:
                divide_ft_selected.add(c)
    divide_update_ft_summary()
    divide_update_action_buttons()


def divide_recheck_excel_file():
    path = divide_selected_file.get("path")
    if not path:
        divide_selected_file["excel_ok"] = False
        divide_selected_file["multiple_games"] = None
        divide_selected_file["error"] = None
        divide_set_casino_list([])
        divide_update_status()
        return
    multiple, err = refunds.detect_payout_mode(path)
    if err:
        divide_selected_file["excel_ok"] = False
        divide_selected_file["multiple_games"] = None
        divide_selected_file["error"] = err
        divide_set_casino_list([])
    else:
        divide_selected_file["excel_ok"] = True
        divide_selected_file["multiple_games"] = multiple
        divide_selected_file["error"] = None
        casinos = refunds.scanCasinos(path, require_transaction_ids=multiple)
        divide_set_casino_list(casinos)
    divide_update_status()
    divide_update_action_buttons()


def divide_browse():
    path = filedialog.askopenfilename(
        title="Select refunds xlsx",
        filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")],
    )
    if not path:
        return
    divide_selected_file["path"] = path
    divide_set_file_entry_text(path)
    divide_recheck_excel_file()


def divide_open_ft_edit_dialog():
    if not divide_all_casinos or not divide_selected_file.get("excel_ok"):
        return
    win = ctk.CTkToplevel(root)
    win.title("Funds transfer list")
    win.geometry("480x480")
    win.transient(root)
    win.grab_set()

    scroll = ctk.CTkScrollableFrame(win, height=360)
    scroll.pack(fill="both", expand=True, padx=12, pady=(12, 8))
    ctk.CTkLabel(
        scroll,
        text="Mark casinos that are funds transfer (split evenly with normal casinos).",
        wraplength=440,
        justify="left",
        anchor="w",
        font=ctk.CTkFont(size=12),
    ).pack(anchor="w", pady=(0, 8))

    grid = ctk.CTkFrame(scroll, fg_color="transparent")
    grid.pack(fill="both", expand=True)
    grid.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(grid, text="Casino", font=ctk.CTkFont(weight="bold")).grid(
        row=0, column=0, sticky="w", padx=(4, 8), pady=(0, 6)
    )
    ctk.CTkLabel(grid, text="Funds transfer", font=ctk.CTkFont(weight="bold")).grid(
        row=0, column=1, padx=8, pady=(0, 6)
    )

    ft_vars = {}
    for row_idx, c in enumerate(divide_all_casinos, start=1):
        ctk.CTkLabel(grid, text=c, anchor="w").grid(
            row=row_idx, column=0, sticky="ew", padx=(4, 8), pady=2
        )
        fv = ctk.BooleanVar(value=c in divide_ft_selected)
        ft_vars[c] = fv
        ctk.CTkCheckBox(grid, text="", variable=fv, width=24).grid(
            row=row_idx, column=1, padx=8, pady=2
        )

    btns = ctk.CTkFrame(win, fg_color="transparent")
    btns.pack(fill="x", padx=12, pady=(0, 12))

    def save_ft():
        divide_ft_selected.clear()
        for c, var in ft_vars.items():
            if var.get():
                divide_ft_selected.add(c)
        prefs = backend.load_payout_preferences()
        backend.save_payout_preferences(
            sorted(divide_ft_selected),
            prefs.get("transaction_ids_casinos", []),
        )
        divide_update_ft_summary()
        win.destroy()

    ctk.CTkButton(btns, text="Save", width=100, command=save_ft).pack(side="left", padx=(0, 8))
    ctk.CTkButton(btns, text="Cancel", width=100, command=win.destroy).pack(side="left")


def divide_run():
    path = divide_selected_file.get("path")
    if not path or not divide_selected_file.get("excel_ok"):
        messagebox.showerror("Divide Refunds", "Select a valid xlsx file first.")
        return
    raw = divide_people_entry.get().strip()
    if not raw.isdigit() or int(raw) < 1:
        messagebox.showerror("Divide Refunds", "Enter how many people to divide for (1 or more).")
        return
    try:
        result = refunds.divide_refunds(
            path,
            int(raw),
            sorted(divide_ft_selected),
        )
    except ValueError as e:
        messagebox.showerror("Divide Refunds", str(e))
        return
    except Exception as e:
        logger.exception("divide_refunds failed: %s", e)
        messagebox.showerror("Divide Refunds", f"Failed to divide: {e}")
        return

    mode = "Multiple games" if result["multiple_games"] else "Single game"
    lines = [
        f"Mode: {mode}",
        f"Normal casinos: {result['normal_total']}",
        f"Funds transfer casinos: {result['ft_total']}",
        f"Saved {len(result['paths'])} file(s) to:",
        result["output_dir"],
        "",
    ]
    for i, info in enumerate(result["counts_per_file"], start=1):
        lines.append(
            f"Part {i}: {info['total']} casino(s) "
            f"({info['normal']} normal, {info['ft']} FT)"
        )
    messagebox.showinfo("Divide Refunds", "\n".join(lines))


ctk.CTkButton(divide_browse_row, text="Browse", width=100, command=divide_browse).pack(
    side="left"
)

divide_status_label = ctk.CTkLabel(
    divide_scroll,
    text="No file selected.",
    font=ctk.CTkFont(size=12),
    text_color=("gray45", "gray60"),
    wraplength=360,
    justify="left",
    anchor="w",
)
divide_status_label.pack(anchor="w", pady=(8, 2), fill="x")

divide_mode_label = ctk.CTkLabel(
    divide_scroll,
    text="Detected mode: —",
    font=ctk.CTkFont(size=12),
    anchor="w",
)
divide_mode_label.pack(anchor="w", pady=(0, 8))

ctk.CTkLabel(
    divide_scroll,
    text="Divide for how many people?",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w", pady=(5, 2))
divide_people_entry = ctk.CTkEntry(divide_scroll, width=80)
divide_people_entry.pack(anchor="w", pady=2)
divide_people_entry.insert(0, "2")


def _divide_on_people_change(*_):
    divide_update_action_buttons()


divide_people_entry.bind("<KeyRelease>", _divide_on_people_change)

divide_ft_frame = ctk.CTkFrame(divide_scroll, fg_color="transparent")
divide_ft_frame.pack(fill="x", pady=(10, 8))
ctk.CTkLabel(
    divide_ft_frame,
    text="Funds transfer casinos:",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w")
divide_ft_summary = ctk.CTkLabel(
    divide_ft_frame,
    text="• Funds Transfer: 0",
    justify="left",
    anchor="w",
)
divide_ft_summary.pack(anchor="w", padx=(10, 0))
divide_edit_ft_btn = ctk.CTkButton(
    divide_ft_frame,
    text="Edit list",
    corner_radius=20,
    width=120,
    state="disabled",
    command=divide_open_ft_edit_dialog,
)
divide_edit_ft_btn.pack(anchor="w", pady=(8, 0))


# ------------------ INIT ------------------ #
logger.info("UI initialized")
update_pat_button()
menu_refresh_signals_button()
_menu_signals_presence_tick()
tabview.set("Ongoing")
start_extension_inbox_poller()

root.update()          # make sure the main window is drawn first
if pyi_splash:
    pyi_splash.close()
root.mainloop()