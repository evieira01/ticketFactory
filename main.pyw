import customtkinter as ctk
from tkinter import Listbox, Scrollbar, filedialog, messagebox
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
import os
import sys
import threading
import time
import webbrowser
import logger
import pyperclip
import refunds
import logging
import backend
import descriptioncopy
import fetch

logger = logging.getLogger(__name__)
logger.debug("UI module loaded")


def play_sound():
    try:
        import winsound
        media_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Media")
        sound_path = os.path.join(media_dir, "Speech On.wav")
        winsound.PlaySound(sound_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception as e:
        logger.warning("Failed to play sound: %s", e)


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
cc_limits_frame = ctk.CTkFrame(root, fg_color="transparent")
tickets_menu_frame = ctk.CTkFrame(root, fg_color="transparent")
tickets_experimental_frame = ctk.CTkFrame(root, fg_color="transparent")
kibana_frame = ctk.CTkFrame(root, fg_color="transparent")
description_copy_frame = ctk.CTkFrame(root, fg_color="transparent")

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
        logger.info("PAT saved from UI.")
        pat_window.destroy()

    ctk.CTkButton(pat_window, text="Save", command=save_pat).pack(pady=10)


def show_tickets_created_popup():
    logger.debug("Showing tickets created popup")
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


def show_jira_timeout_popup(tables):
    tables = [str(t) for t in tables if t]
    if not tables:
        return
    logger.error("Jira ticket timeout for tables: %s", tables)
    popup = ctk.CTkToplevel(root)
    popup.title("Timeout")
    popup.geometry("380x200")
    popup.transient(root)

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
        wraplength=340,
        justify="center",
    ).pack(pady=(10, 15), padx=10)

    ctk.CTkButton(frame, text="OK", width=80, command=popup.destroy).pack(pady=(0, 10))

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


def show_menu():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    cc_limits_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    menu_frame.pack(expand=True, fill="both")
    root.geometry(f"400x{_MENU_HEIGHT}")
    menu_refresh_shift_label()
    update_pat_button()


def show_downtimes():
    menu_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    cc_limits_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    downtime_frame.pack(expand=True, fill="both")
    on_tab_change()


def show_payouts():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    cc_limits_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    payouts_frame.pack(expand=True, fill="both")
    root.geometry("420x700")
    payouts_start_casinos_refresh()


def show_divide_refunds():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    cc_limits_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    divide_refunds_frame.pack(expand=True, fill="both")
    root.geometry("420x440")


def show_tickets_menu():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    cc_limits_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    tickets_menu_frame.pack(expand=True, fill="both")
    root.geometry("400x360")
    tickets_refresh_experimental_visibility()


def show_tickets_experimental():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    cc_limits_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    tickets_experimental_frame.pack(expand=True, fill="both")
    root.geometry("400x380")
    tickets_refresh_gps_status()


def show_cc_limits():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack_forget()
    cc_limits_frame.pack(expand=True, fill="both")
    root.geometry("400x480")
    cc_limits_time_entry.delete(0, "end")
    cc_limits_time_entry.insert(0, datetime.now(timezone.utc).strftime(_CC_UTC_FMT))


def show_kibana_filters():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    cc_limits_frame.pack_forget()
    description_copy_frame.pack_forget()
    kibana_frame.pack(expand=True, fill="both")
    root.geometry("400x720")


def show_description_copy():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    divide_refunds_frame.pack_forget()
    tickets_menu_frame.pack_forget()
    tickets_experimental_frame.pack_forget()
    cc_limits_frame.pack_forget()
    kibana_frame.pack_forget()
    description_copy_frame.pack(expand=True, fill="both")
    root.geometry("700x460")


back_button = ctk.CTkButton(top_frame, text="Back", width=80, command=show_menu)
back_button.pack(side="left", padx=(0, 10))

# ------------------ TABBED INTERFACE (DOWNTIMES SCREEN) ------------------ #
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
datetime_entry = ctk.CTkEntry(main_frame, width=250)
datetime_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
datetime_entry.pack(pady=(0, 15), anchor="center")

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


def mute_tables():
    logger.info("Mute requested for tables: %s", selected_tables)
    play_sound()
    tables = list(selected_tables)
    valid_tables, missing_tables = _resolve_tables(tables)

    if valid_tables:
        for t in valid_tables:
            if t in selected_tables:
                selected_tables.remove(t)
        refresh_tables_display()

        message = "Hello @servicedesk, please add sticky note for following tables operating with no audio:"
        for x in valid_tables:
            message = message + " " + x + ","
        message = message[:-1] + ". Thank you!"
        logger.debug("Copied to clipboard: %s", message)
        pyperclip.copy(message)
        backend.mute(valid_tables, datetime_entry.get())

        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=True)
        else:
            show_tickets_created_popup()
    else:
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)


def close_tables():
    logger.info("Close requested for tables: %s", selected_tables)
    play_sound()
    tables = list(selected_tables)
    valid_tables, missing_tables = _resolve_tables(tables)

    for t in valid_tables:
        if t in selected_tables:
            selected_tables.remove(t)
    refresh_tables_display()

    if valid_tables:
        backend.close(valid_tables, datetime_entry.get())
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=True)
        else:
            show_tickets_created_popup()
    else:
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)


ctk.CTkButton(
    buttons_frame,
    text="Mute",
    width=140,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=mute_tables,
).pack(side="left", padx=(0, 10))
ctk.CTkButton(
    buttons_frame,
    text="Close",
    width=140,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=close_tables,
).pack(side="left")


def lr_auto_mode():
    logger.info("Auto requested for tables: %s", selected_tables)
    play_sound()
    tables = list(selected_tables)
    valid_tables, missing_tables = _resolve_tables(tables)

    if valid_tables:
        for t in valid_tables:
            if t in selected_tables:
                selected_tables.remove(t)
        refresh_tables_display()

        message = "Hello @servicedesk, please add sticky note for following LR tables operating with no game host:"
        for x in valid_tables:
            message = message + " " + x + ","
        message = message[:-1] + ". Thank you!"
        logger.debug("Copied to clipboard: %s", message)
        pyperclip.copy(message)
        backend.autoRoulette(valid_tables, datetime_entry.get())

        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=True)
        else:
            show_tickets_created_popup()
    else:
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)


ctk.CTkButton(
    main_frame,
    text="LR-AutoMode",
    width=200,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=lr_auto_mode,
).pack(anchor="center", pady=(6, 4))

# ------------------ TAB 2: DOWNTIME ------------------ #
DT_TYPE_OPTIONS = [
    ("SOS", 0),
    ("T3 request", 1),
    ("Wheel re-level", 2),
    ("Layout Change", 3),
]

second_main = ctk.CTkFrame(tab_downtime, fg_color="transparent")
second_main.pack(expand=True, fill="both", padx=10, pady=10)

ctk.CTkLabel(second_main, text="Table Number", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
table2_entry = ctk.CTkEntry(second_main, width=200)
table2_entry.pack(pady=(5, 15), anchor="center")

ctk.CTkLabel(second_main, text="Start Time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
start_time_entry = ctk.CTkEntry(second_main, width=250)
start_time_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
start_time_entry.pack(pady=(5, 15), anchor="center")

ctk.CTkLabel(second_main, text="End Time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
end_time_entry = ctk.CTkEntry(second_main, width=250)
end_time_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
end_time_entry.pack(pady=(5, 15), anchor="center")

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


def create_downtime():
    table = table2_entry.get().strip()
    start_time = start_time_entry.get()
    end_time = end_time_entry.get()
    game_id = gameid_entry.get()
    dt_label = dt_type_var.get()
    logger.info("Downtime requested - table: %s, start: %s, end: %s, game_id: %s", table, start_time, end_time, game_id)

    if not table:
        logger.warning("Downtime submitted with no table number")
        return

    if dt_label == "T3 request":
        description = dt_description_entry.get("1.0", "end").strip()
        if not description:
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
        show_tables_not_found_popup([table], had_success=False)
        return

    play_sound()
    dt_type = next(v for label, v in DT_TYPE_OPTIONS if label == dt_label)
    backend.dt(table, start_time, end_time, game_id, dt_type, description)
    table2_entry.delete(0, "end")
    gameid_entry.delete(0, "end")
    dt_description_entry.delete("1.0", "end")
    show_tickets_created_popup()


ctk.CTkButton(second_main, text="Create Downtime", width=200, height=45, font=ctk.CTkFont(size=15, weight="bold"), command=create_downtime).pack(anchor="center")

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
cleaning_start_time_entry = ctk.CTkEntry(cleaning_frame, width=250)
cleaning_start_time_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
cleaning_start_time_entry.pack(pady=(0, 15), anchor="center")

ctk.CTkLabel(cleaning_frame, text="End Time (YYYY-MM-DD HH:MM)", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
cleaning_end_time_entry = ctk.CTkEntry(cleaning_frame, width=250)
cleaning_end_time_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
cleaning_end_time_entry.pack(pady=(5, 20), anchor="center")


def create_cleaning():
    logger.info("Cleaning requested for tables: %s", selected_tables_cleaning)
    play_sound()
    tables = list(selected_tables_cleaning)
    start_time = cleaning_start_time_entry.get()
    end_time = cleaning_end_time_entry.get()
    valid_tables, missing_tables = _resolve_tables(tables)

    for t in valid_tables:
        if t in selected_tables_cleaning:
            selected_tables_cleaning.remove(t)
    refresh_cleaning_tables_display()

    if not valid_tables:
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)
        return

    def work():
        failed = backend.cleaning(valid_tables, start_time, end_time)

        def finish():
            if failed:
                if missing_tables:
                    show_tables_not_found_popup(
                        missing_tables,
                        had_success=len(failed) < len(valid_tables),
                    )
            elif missing_tables:
                show_tables_not_found_popup(missing_tables, had_success=True)
            else:
                show_tickets_created_popup()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


ctk.CTkButton(cleaning_frame, text="Create Daily Cleaning", width=200, height=45, font=ctk.CTkFont(size=15, weight="bold"), command=create_cleaning).pack(anchor="center")

# ------------------ MAIN MENU LAYOUT ------------------ #
menu_footer = ctk.CTkFrame(menu_frame, fg_color="transparent")
_footer_muted = ("gray45", "gray58")
ctk.CTkLabel(
    menu_footer,
    text="Made by Eduardo Vieira & Alin Ciosici\nv1.3.2",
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
        msg = error_text or "Failed to download tables. Check PAT, network, and studio keys. Close the tables.csv file if open"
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
            text=f"Shift date: {info['date']} ({info['name']}) ·"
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
        messagebox.showerror("Locations", "Failed to fetch studios from Jira Insight. Check PAT and network.")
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
_MENU_BTN_HALF = {"width": 86, "height": 36, "font": ctk.CTkFont(size=13, weight="bold")}

menu_subtitle = ctk.CTkLabel(menu_content, text="Choose a module:", font=ctk.CTkFont(size=14))
menu_subtitle.pack(pady=(0, 6))

menu_payouts_maint_row = ctk.CTkFrame(menu_content, fg_color="transparent")
menu_payouts_maint_row.pack(pady=6)
ctk.CTkButton(
    menu_payouts_maint_row, text="Payouts", command=show_payouts, **_MENU_BTN_HALF
).pack(side="left", padx=(0, 4))
ctk.CTkButton(
    menu_payouts_maint_row, text="Maintenance", command=show_downtimes, **_MENU_BTN_HALF
).pack(side="left", padx=(4, 0))
ctk.CTkButton(menu_content, text="Tickets", command=show_tickets_menu, **_MENU_BTN).pack(pady=6)
ctk.CTkButton(menu_content, text="Kibana", command=show_kibana_filters, **_MENU_BTN).pack(pady=6)
ctk.CTkButton(menu_content, text="Description copy", command=show_description_copy, **_MENU_BTN).pack(pady=6)


# ------------------ TICKETS MENU ------------------ #
tickets_menu_outer = ctk.CTkFrame(tickets_menu_frame, fg_color="transparent")
tickets_menu_outer.pack(expand=True, fill="both", padx=20, pady=10)

tickets_menu_top = ctk.CTkFrame(tickets_menu_outer, fg_color="transparent")
tickets_menu_top.pack(fill="x", pady=(0, 16))
ctk.CTkLabel(tickets_menu_top, text="Tickets", font=ctk.CTkFont(size=20, weight="bold")).pack(
    side="left"
)
ctk.CTkButton(tickets_menu_top, text="Back", width=80, command=show_menu).pack(side="right")

ctk.CTkLabel(
    tickets_menu_outer,
    text="Choose a ticket type:",
    font=ctk.CTkFont(size=14),
).pack(pady=(20, 8))

_tickets_prefs = backend.load_payout_preferences()
tickets_experimental_var = ctk.BooleanVar(
    value=_tickets_prefs.get("tickets_experimental", False)
)
tickets_experimental_check = ctk.CTkCheckBox(
    tickets_menu_outer,
    text="Experimental",
    variable=tickets_experimental_var,
)
tickets_experimental_check.pack(anchor="w", pady=(24, 8))

tickets_experimental_btn = ctk.CTkButton(
    tickets_menu_outer,
    text="Experimental",
    command=lambda: show_tickets_experimental(),
    **_MENU_BTN,
)


def tickets_refresh_experimental_visibility(*_):
    if tickets_experimental_var.get():
        tickets_experimental_btn.pack(pady=6)
    else:
        tickets_experimental_btn.pack_forget()


def tickets_on_experimental_changed(*_):
    backend.save_tickets_experimental_preference(tickets_experimental_var.get())
    tickets_refresh_experimental_visibility()


tickets_experimental_var.trace_add("write", tickets_on_experimental_changed)
tickets_refresh_experimental_visibility()


# ------------------ TICKETS EXPERIMENTAL MENU ------------------ #
tickets_exp_outer = ctk.CTkFrame(tickets_experimental_frame, fg_color="transparent")
tickets_exp_outer.pack(expand=True, fill="both", padx=20, pady=10)

tickets_exp_top = ctk.CTkFrame(tickets_exp_outer, fg_color="transparent")
tickets_exp_top.pack(fill="x", pady=(0, 16))
ctk.CTkLabel(
    tickets_exp_top,
    text="Experimental",
    font=ctk.CTkFont(size=20, weight="bold"),
).pack(side="left")
ctk.CTkButton(tickets_exp_top, text="Back", width=80, command=show_tickets_menu).pack(
    side="right"
)

ctk.CTkButton(
    tickets_exp_outer,
    text="CC Limits",
    command=show_cc_limits,
    **_MENU_BTN,
).pack(pady=(20, 6))

tickets_gps_status = ctk.CTkLabel(
    tickets_exp_outer,
    text="GPs: —",
    font=ctk.CTkFont(size=12),
    text_color=("gray45", "gray60"),
    anchor="w",
)
tickets_gps_status.pack(anchor="w", pady=(18, 4), fill="x")
tickets_gps_fetch_ui = {"busy": False}


def tickets_refresh_gps_status():
    count = fetch.count_gps_csv()
    mtime = fetch.format_gps_csv_mtime()
    if count > 0 and mtime:
        tickets_gps_status.configure(text=f"GPs: {count} · last update {mtime}")
    elif count > 0:
        tickets_gps_status.configure(text=f"GPs: {count}")
    else:
        tickets_gps_status.configure(text="GPs: none fetched yet")


def tickets_fetch_gps_click():
    if tickets_gps_fetch_ui["busy"]:
        return
    tickets_gps_fetch_ui["busy"] = True
    tickets_fetch_gps_btn.configure(state="disabled", text="Waiting for login…")
    tickets_gps_status.configure(
        text="GPs: browser opened — log into helpdesk, then wait…"
    )

    def work():
        count, err, xlsx_path = -1, "Unknown error", ""
        try:
            count, err, xlsx_path = fetch.fetchHelpdeskGPs()
        except Exception as e:
            logger.exception("Fetch GPs failed: %s", e)
            count, err, xlsx_path = -1, str(e), ""

        def finish():
            tickets_gps_fetch_ui["busy"] = False
            tickets_fetch_gps_btn.configure(state="normal", text="Fetch GPs")
            if count < 0:
                tickets_refresh_gps_status()
                messagebox.showerror("Fetch GPs", err or "Failed to fetch GPs.")
            else:
                tickets_refresh_gps_status()
                messagebox.showinfo(
                    "Fetch GPs",
                    f"Saved {count} GP(s) to:\n{xlsx_path}",
                )

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()


tickets_fetch_gps_btn = ctk.CTkButton(
    tickets_exp_outer,
    text="Fetch GPs",
    command=tickets_fetch_gps_click,
    **_MENU_BTN,
)
tickets_fetch_gps_btn.pack(pady=6)
tickets_refresh_gps_status()


# ------------------ CC LIMITS SCREEN ------------------ #
_CC_HELPDESK_BASE = "https://helpdesk.evolution.com/ticket/add"
_CC_COLOR_OFF = ("gray75", "gray30")
_CC_COLOR_OFF_HOVER = ("gray65", "gray40")
_CC_BLUE_ON = ("#1F6AA5", "#1F6AA5")
_CC_BLUE_ON_HOVER = ("#144870", "#144870")
_CC_RED_ON = ("#c62828", "#c62828")
_CC_RED_ON_HOVER = ("#8e1b1b", "#8e1b1b")

cc_limits_outer = ctk.CTkFrame(cc_limits_frame, fg_color="transparent")
cc_limits_outer.pack(expand=True, fill="both", padx=20, pady=10)

cc_limits_top = ctk.CTkFrame(cc_limits_outer, fg_color="transparent")
cc_limits_top.pack(fill="x", pady=(0, 12))
ctk.CTkLabel(cc_limits_top, text="CC Limits", font=ctk.CTkFont(size=20, weight="bold")).pack(
    side="left"
)
ctk.CTkButton(cc_limits_top, text="Back", width=80, command=show_tickets_experimental).pack(side="right")

ctk.CTkLabel(cc_limits_outer, text="Shuffle by", font=ctk.CTkFont(weight="bold")).pack(
    anchor="w", pady=(4, 2)
)
cc_limits_shuffle_var = ctk.StringVar(value="GP")
ctk.CTkSegmentedButton(
    cc_limits_outer,
    values=["GP", "Shuffler"],
    variable=cc_limits_shuffle_var,
    width=220,
).pack(anchor="w", pady=(0, 10))

_CC_UTC_FMT = "%Y-%m-%d %H:%M:%S UTC"

ctk.CTkLabel(cc_limits_outer, text="Date / time (UTC)", font=ctk.CTkFont(weight="bold")).pack(
    anchor="w", pady=(4, 2)
)
cc_limits_time_entry = ctk.CTkEntry(
    cc_limits_outer,
    placeholder_text="YYYY-MM-DD HH:MM:SS UTC",
)
cc_limits_time_entry.pack(fill="x", pady=(0, 10))
cc_limits_time_entry.insert(0, datetime.now(timezone.utc).strftime(_CC_UTC_FMT))

ctk.CTkLabel(cc_limits_outer, text="Table number", font=ctk.CTkFont(weight="bold")).pack(
    anchor="w", pady=(4, 2)
)
cc_limits_table_entry = ctk.CTkEntry(cc_limits_outer, placeholder_text="e.g. 1201")
cc_limits_table_entry.pack(fill="x", pady=(0, 10))

ctk.CTkLabel(cc_limits_outer, text="Cards played", font=ctk.CTkFont(weight="bold")).pack(
    anchor="w", pady=(4, 2)
)
cc_limits_amount_entry = ctk.CTkEntry(cc_limits_outer, placeholder_text="e.g. 252")
cc_limits_amount_entry.pack(fill="x", pady=(0, 10))

ctk.CTkLabel(cc_limits_outer, text="Card color", font=ctk.CTkFont(weight="bold")).pack(
    anchor="w", pady=(4, 2)
)
cc_limits_color_var = ctk.StringVar(value="BLUE")
cc_limits_color_row = ctk.CTkFrame(cc_limits_outer, fg_color="transparent")
cc_limits_color_row.pack(fill="x", pady=(0, 14))


def _cc_limits_refresh_color_buttons():
    selected = cc_limits_color_var.get()
    if selected == "BLUE":
        cc_limits_blue_btn.configure(fg_color=_CC_BLUE_ON, hover_color=_CC_BLUE_ON_HOVER, text_color="white")
        cc_limits_red_btn.configure(fg_color=_CC_COLOR_OFF, hover_color=_CC_COLOR_OFF_HOVER, text_color=("gray10", "gray90"))
    else:
        cc_limits_red_btn.configure(fg_color=_CC_RED_ON, hover_color=_CC_RED_ON_HOVER, text_color="white")
        cc_limits_blue_btn.configure(fg_color=_CC_COLOR_OFF, hover_color=_CC_COLOR_OFF_HOVER, text_color=("gray10", "gray90"))


def _cc_limits_set_color(color: str):
    cc_limits_color_var.set(color)
    _cc_limits_refresh_color_buttons()


cc_limits_blue_btn = ctk.CTkButton(
    cc_limits_color_row,
    text="Blue",
    width=100,
    height=34,
    command=lambda: _cc_limits_set_color("BLUE"),
)
cc_limits_blue_btn.pack(side="left", padx=(0, 8))
cc_limits_red_btn = ctk.CTkButton(
    cc_limits_color_row,
    text="Red",
    width=100,
    height=34,
    command=lambda: _cc_limits_set_color("RED"),
)
cc_limits_red_btn.pack(side="left")
_cc_limits_refresh_color_buttons()


def _cc_limits_shuffle_type() -> str:
    return "SHUFFLE_BY_GP" if cc_limits_shuffle_var.get() == "GP" else "SHUFFLE_BY_SH"


def _cc_limits_issue_for_shuffle(shuffle_type: str) -> str:
    return "314" if shuffle_type == "SHUFFLE_BY_GP" else "282"


def _cc_limits_parse_utc(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    for fmt in (_CC_UTC_FMT, "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            dt = datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def _cc_limits_iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _cc_limits_build_url(
    table_core_id: str,
    amount: int,
    card_color: str,
    shuffle_type: str,
    game_time: datetime,
) -> str:
    settled = game_time + timedelta(seconds=18)
    description = f"CC was placed incorrectly exceeding limit. Cards played {amount}."
    # Keep type first to match helpdesk link order.
    params = [
        ("type", shuffle_type),
        ("gameTime", _cc_limits_iso_z(game_time)),
        ("isAggregatedView", "false"),
        ("settledAfter", _cc_limits_iso_z(settled)),
        ("tableCoreId", table_core_id),
        ("gamesAffected", "false"),
        ("pbResolution", "NOT_AFFECTED"),
        ("issue", _cc_limits_issue_for_shuffle(shuffle_type)),
        ("cardColor", card_color),
    ]
    if shuffle_type == "SHUFFLE_BY_SH":
        params.append(("reportedBy", "OTHER"))
    params.append(("description", description))
    return f"{_CC_HELPDESK_BASE}?{urlencode(params)}"


def cc_limits_open_ticket():
    table_num = cc_limits_table_entry.get().strip()
    if not table_num:
        messagebox.showerror("CC Limits", "Enter a table number.")
        return
    game_time = _cc_limits_parse_utc(cc_limits_time_entry.get())
    if game_time is None:
        messagebox.showerror(
            "CC Limits",
            "Enter date/time as YYYY-MM-DD HH:MM:SS UTC.",
        )
        return
    amount_raw = cc_limits_amount_entry.get().strip()
    if not amount_raw.isdigit() or int(amount_raw) < 1:
        messagebox.showerror("CC Limits", "Enter cards played as a positive whole number.")
        return
    table_core_id = backend.getTableInsightId(table_num)
    if not table_core_id:
        messagebox.showerror(
            "CC Limits",
            f"Table {table_num} not found in tables.csv, or it has no ID.\n"
            "Select locations and run Update on the main menu first.",
        )
        return
    color = cc_limits_color_var.get()
    shuffle_type = _cc_limits_shuffle_type()
    url = _cc_limits_build_url(
        table_core_id, int(amount_raw), color, shuffle_type, game_time
    )
    logger.info(
        "Opening CC Limits helpdesk ticket table=%s coreId=%s type=%s color=%s amount=%s time=%s",
        table_num,
        table_core_id,
        shuffle_type,
        color,
        amount_raw,
        _cc_limits_iso_z(game_time),
    )
    webbrowser.open_new_tab(url)


ctk.CTkButton(
    cc_limits_outer,
    text="Open Helpdesk Ticket",
    height=36,
    command=cc_limits_open_ticket,
).pack(fill="x", pady=(8, 0))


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
kibana_outer = ctk.CTkFrame(kibana_frame, fg_color="transparent")
kibana_outer.pack(expand=True, fill="both", padx=20, pady=10)

kibana_top = ctk.CTkFrame(kibana_outer, fg_color="transparent")
kibana_top.pack(fill="x", pady=(0, 8))

ctk.CTkLabel(kibana_top, text="Kibana Filters", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
ctk.CTkButton(kibana_top, text="Back", width=80, command=show_menu).pack(side="right")

_KIBANA_UTC_FMT = "%Y-%m-%d %H:%M:%S UTC"


def _kibana_utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime(_KIBANA_UTC_FMT)


kibana_time_frame = ctk.CTkFrame(kibana_outer, fg_color="transparent")
kibana_time_frame.pack(fill="x", pady=(0, 8))

ctk.CTkLabel(
    kibana_time_frame,
    text="Start time (UTC)",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w", pady=(0, 2))
kibana_start_time_entry = ctk.CTkEntry(
    kibana_time_frame,
    placeholder_text="YYYY-MM-DD HH:MM:SS UTC",
)
kibana_start_time_entry.pack(fill="x", pady=(0, 8))
kibana_start_time_entry.insert(
    0,
    (datetime.now(timezone.utc) - timedelta(hours=1)).strftime(_KIBANA_UTC_FMT),
)

kibana_end_time_label = ctk.CTkLabel(
    kibana_time_frame,
    text="End time (UTC)",
    font=ctk.CTkFont(weight="bold"),
)
kibana_end_time_label.pack(anchor="w", pady=(0, 2))
kibana_end_mode_row = ctk.CTkFrame(kibana_time_frame, fg_color="transparent")
kibana_end_mode_row.pack(fill="x", pady=(0, 4))
kibana_end_mode_var = ctk.StringVar(value="NOW")
ctk.CTkSegmentedButton(
    kibana_end_mode_row,
    values=["NOW", "Custom"],
    variable=kibana_end_mode_var,
    width=160,
).pack(side="left")
kibana_end_time_entry = ctk.CTkEntry(
    kibana_time_frame,
    placeholder_text="YYYY-MM-DD HH:MM:SS UTC",
)
kibana_end_time_entry.pack(fill="x")


_KIBANA_END_TIME_MUTED = ("gray50", "gray55")
_KIBANA_END_TIME_FG_MUTED = ("gray82", "gray28")


def _kibana_on_end_mode_change(*_):
    if kibana_end_mode_var.get() == "NOW":
        kibana_end_time_entry.configure(
            state="disabled",
            text_color=_KIBANA_END_TIME_MUTED,
            fg_color=_KIBANA_END_TIME_FG_MUTED,
        )
        kibana_end_time_entry.delete(0, "end")
        kibana_end_time_label.configure(text_color=_KIBANA_END_TIME_MUTED)
    else:
        kibana_end_time_entry.configure(
            state="normal",
            text_color=kibana_start_time_entry.cget("text_color"),
            fg_color=kibana_start_time_entry.cget("fg_color"),
        )
        kibana_end_time_label.configure(text_color=("gray10", "gray90"))
        if not kibana_end_time_entry.get().strip():
            kibana_end_time_entry.insert(0, _kibana_utc_now_str())


def kibana_get_end_time_utc() -> str:
    if kibana_end_mode_var.get() == "NOW":
        return ""
    return kibana_end_time_entry.get().strip()


def _kibana_ui_utc_to_iso(utc_str: str) -> str:
    dt = datetime.strptime(utc_str.strip(), _KIBANA_UTC_FMT)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


_KIBANA_DISCOVER_INDEX = "c138f4e0-4b35-11ef-aec4-ef2b88a0b702"
_KIBANA_DISCOVER_BASE = "https://kibana.evo-games.com/_dashboards/app/data-explorer/discover/"


def _kibana_build_discover_url(
    start_iso: str,
    end_is_now: bool,
    end_iso: str | None,
    kql: str,
    *,
    columns: str = "_source",
) -> str:
    from_part = f"'{start_iso}'"
    to_part = "now" if end_is_now else f"'{end_iso}'"
    _g = f"(filters:!(),refreshInterval:(pause:!t,value:0),time:(from:{from_part},to:{to_part}))"
    _a = (
        f"(discover:(columns:!({columns}),interval:auto,sort:!()),"
        f"metadata:(indexPattern:{_KIBANA_DISCOVER_INDEX},view:discover))"
    )
    kql_encoded = kql.replace(" ", "%20").replace('"', "%22")
    _q = f"(filters:!(),query:(language:kuery,query:'{kql_encoded}'))"
    return f"{_KIBANA_DISCOVER_BASE}#?_g={_g}&_a={_a}&_q={_q}"


def _kibana_parse_time_range():
    try:
        start_iso = _kibana_ui_utc_to_iso(kibana_start_time_entry.get())
    except ValueError:
        return None, None, None, f"Invalid start time. Use: {_KIBANA_UTC_FMT}"

    end_is_now = kibana_end_mode_var.get() == "NOW"
    end_iso = None
    if not end_is_now:
        try:
            end_iso = _kibana_ui_utc_to_iso(kibana_end_time_entry.get())
        except ValueError:
            return None, None, None, f"Invalid end time. Use: {_KIBANA_UTC_FMT}"
    return start_iso, end_is_now, end_iso, None


def _kibana_build_open_close_url(table_id: str, start_iso: str, end_is_now: bool, end_iso: str | None) -> str:
    kql = f"table_id:{table_id} AND event_type: DEALER_INVALIDATED"
    return _kibana_build_discover_url(start_iso, end_is_now, end_iso, kql)


def _kibana_blackjack_rank_code(rank: str) -> str:
    if rank == "A":
        return "1"
    if rank == "10":
        return "0"
    return rank


def _kibana_build_blackjack_card_code(rank: str, suit: str, deck: str) -> str:
    return f"{_kibana_blackjack_rank_code(rank)}{suit}{deck}"


_KIBANA_BACCARAT_LETTER_TABLE = {
    "1": {"H": "A", "S": "B", "D": "C", "C": "D"},
    "2": {"H": "E", "S": "F", "D": "G", "C": "H"},
    "3": {"H": "J", "S": "K", "D": "M", "C": "N"},
    "4": {"H": "O", "S": "P", "D": "Q", "C": "R"},
    "5": {"H": "a", "S": "b", "D": "c", "C": "d"},
    "6": {"H": "e", "S": "f", "D": "g", "C": "h"},
    "7": {"H": "j", "S": "k", "D": "m", "C": "n"},
    "8": {"H": "o", "S": "p", "D": "q", "C": "r"},
}


def _kibana_build_baccarat_card_code(rank: str, suit: str, deck: str) -> str | None:
    if rank in ("J", "Q", "K"):
        return None
    letter = _KIBANA_BACCARAT_LETTER_TABLE.get(deck, {}).get(suit)
    if not letter:
        return None
    return f"{_kibana_blackjack_rank_code(rank)}{letter}"


def _kibana_is_baccarat_style(game_type: str) -> bool:
    """Baccarat and TC/DT share cardId-based search (vs Blackjack cardCode)."""
    return game_type in ("Baccarat", "TC/DT")


def _kibana_build_card_search_kql(
    search_by: str,
    id_value: str,
    game_type: str,
    card_code: str | None = None,
) -> str:
    field = "table_id" if search_by == "Table" else "game_id"
    kql = f'{field}: "{id_value}"'
    if game_type == "Baccarat":
        kql += (
            " AND event_type:(DEALER_BACCARAT_INITIAL_CARD_SCANNED"
            " OR DEALER_BACCARAT_ADDITIONAL_CARD_SCANNED)"
        )
    elif game_type == "TC/DT":
        kql += (
            " AND event_type:(DEALER_TC_CARD_SCANNED"
            " OR DEALER_DT_CARD_SCANNED)"
        )
    else:
        kql += " AND event_type: DEALER_BJ_CARD_SCANNED"
    if card_code:
        kql += f' AND attributes.cardCode: "{card_code}"'
    return kql


def _kibana_validate_custom_card_selection() -> tuple[str, str, str] | None:
    missing = []
    rank = kibana_card_rank_var.get().strip()
    suit = kibana_card_suit_var.get().strip()
    deck = kibana_card_deck_var.get().strip()
    if not rank:
        missing.append("rank")
    if not suit:
        missing.append("suit")
    if not deck:
        missing.append("deck number")
    if missing:
        if len(missing) == 1:
            messagebox.showerror("Kibana", f"Please select {missing[0]}.")
        else:
            messagebox.showerror("Kibana", f"Please select {' and '.join(missing)}.")
        return None
    return rank, suit, deck


def _kibana_build_card_search_url(
    search_by: str,
    id_value: str,
    game_type: str,
    start_iso: str,
    end_is_now: bool,
    end_iso: str | None,
    card_code: str | None = None,
) -> str:
    kql = _kibana_build_card_search_kql(search_by, id_value, game_type, card_code)
    columns = (
        "event_type,attributes.cardId"
        if _kibana_is_baccarat_style(game_type)
        else "event_type,attributes.cardCode"
    )
    return _kibana_build_discover_url(
        start_iso,
        end_is_now,
        end_iso,
        kql,
        columns=columns,
    )


def kibana_open_close_search():
    table_num = kibana_open_close_table_entry.get().strip()
    if not table_num:
        messagebox.showerror("Kibana", "Enter a table number.")
        return

    table_id = backend.getTableInsightId(table_num)
    if not table_id:
        messagebox.showerror(
            "Kibana",
            f"Table {table_num} not found in tables.csv, or it has no ID.\n"
            "Select locations and run Update on the main menu first.",
        )
        return

    start_iso, end_is_now, end_iso, time_err = _kibana_parse_time_range()
    if time_err:
        messagebox.showerror("Kibana", time_err)
        return

    url = _kibana_build_open_close_url(table_id, start_iso, end_is_now, end_iso)
    logger.info("Opening Kibana Open/Close discover for table %s (id=%s)", table_num, table_id)
    webbrowser.open_new_tab(url)


def kibana_card_search():
    game_type = kibana_game_type_var.get()
    card_code = None
    baccarat_custom_card_id = None
    if kibana_card_mode_var.get() == "Custom":
        selection = _kibana_validate_custom_card_selection()
        if selection is None:
            return
        rank, suit, deck = selection
        if game_type == "Blackjack":
            card_code = _kibana_build_blackjack_card_code(rank, suit, deck)
        else:
            baccarat_custom_card_id = _kibana_build_baccarat_card_code(rank, suit, deck)
            if baccarat_custom_card_id is None:
                if rank in ("J", "Q", "K"):
                    messagebox.showerror(
                        "Kibana",
                        "Please select a valid Baccarat/TC/DT rank (A, 2–10).",
                    )
                else:
                    messagebox.showerror(
                        "Kibana",
                        "Could not build Baccarat/TC/DT card ID from selection.",
                    )
                return

    search_by = kibana_card_search_by_var.get()
    if search_by == "Table":
        table_num = kibana_card_table_entry.get().strip()
        if not table_num:
            messagebox.showerror("Kibana", "Enter a table number.")
            return
        id_value = backend.getTableInsightId(table_num)
        if not id_value:
            messagebox.showerror(
                "Kibana",
                f"Table {table_num} not found in tables.csv, or it has no ID.\n"
                "Select locations and run Update on the main menu first.",
            )
            return
    else:
        id_value = kibana_card_game_id_entry.get().strip()
        if not id_value:
            messagebox.showerror("Kibana", "Enter a game ID.")
            return

    start_iso, end_is_now, end_iso, time_err = _kibana_parse_time_range()
    if time_err:
        messagebox.showerror("Kibana", time_err)
        return

    url = _kibana_build_card_search_url(
        search_by, id_value, game_type, start_iso, end_is_now, end_iso, card_code=card_code
    )
    logger.info(
        "Opening Kibana Card Search (%s) id=%s game=%s card=%s",
        search_by,
        id_value,
        game_type,
        card_code or baccarat_custom_card_id or "all",
    )
    webbrowser.open_new_tab(url)
    if baccarat_custom_card_id is not None:
        messagebox.showinfo("Kibana", f"Search for: attributes.cardId: {baccarat_custom_card_id}")


kibana_end_mode_var.trace_add("write", _kibana_on_end_mode_change)
_kibana_on_end_mode_change()

kibana_tabview = ctk.CTkTabview(
    kibana_outer,
    width=360,
    border_width=1,
    border_color=("gray70", "gray30"),
)
kibana_tabview.pack(expand=True, fill="both", pady=(5, 10))

tab_kibana_open_close = kibana_tabview.add("Open/Close")
tab_kibana_card_search = kibana_tabview.add("Card Search")
kibana_tabview.set("Open/Close")

kibana_tabview._segmented_button.configure(
    height=42,
    font=ctk.CTkFont(size=14, weight="bold"),
    border_width=4,
)

kibana_card_search_scroll = ctk.CTkScrollableFrame(tab_kibana_card_search, fg_color="transparent")
kibana_card_search_scroll.pack(expand=True, fill="both", padx=6, pady=6)

kibana_card_game_type_label = ctk.CTkLabel(
    kibana_card_search_scroll,
    text="Game type",
    font=ctk.CTkFont(weight="bold"),
)
kibana_card_game_type_label.pack(anchor="center", pady=(4, 6))

kibana_game_type_var = ctk.StringVar(value="Blackjack")
ctk.CTkSegmentedButton(
    kibana_card_search_scroll,
    values=["Blackjack", "Baccarat", "TC/DT"],
    variable=kibana_game_type_var,
    width=320,
).pack(anchor="center", pady=(0, 8))

kibana_card_mode_var = ctk.StringVar(value="All cards")
ctk.CTkLabel(
    kibana_card_search_scroll,
    text="Cards",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="center", pady=(0, 6))
ctk.CTkSegmentedButton(
    kibana_card_search_scroll,
    values=["All cards", "Custom"],
    variable=kibana_card_mode_var,
    width=280,
).pack(anchor="center", pady=(0, 8))

kibana_card_baccarat_note_frame = ctk.CTkFrame(kibana_card_search_scroll, fg_color="transparent")
kibana_card_baccarat_custom_note = ctk.CTkLabel(
    kibana_card_baccarat_note_frame,
    text=(
        "Currently you cannot search for a custom card in Baccarat/TC/DT, however "
        "the program will tell you what to look for."
    ),
    font=ctk.CTkFont(size=12),
    text_color=("#c0392b", "#e74c3c"),
    wraplength=280,
    justify="center",
    anchor="center",
)
kibana_card_baccarat_custom_note.pack(fill="x", padx=2, pady=2)

kibana_card_custom_frame = ctk.CTkFrame(kibana_card_search_scroll, fg_color="transparent")

_KIBANA_CARD_BTN_OFF = ("gray75", "gray30")
_KIBANA_CARD_BTN_OFF_HOVER = ("gray65", "gray40")
_KIBANA_CARD_BTN_ON = ("#3B8ED0", "#1F6AA5")
_KIBANA_CARD_BTN_ON_HOVER = ("#36719F", "#144870")
_KIBANA_CARD_RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
_KIBANA_CARD_SUITS = [
    ("♠", "S", ("gray20", "gray90")),
    ("♥", "H", ("#c62828", "#ef5350")),
    ("♦", "D", ("#c62828", "#ef5350")),
    ("♣", "C", ("gray20", "gray90")),
]
_KIBANA_CARD_SUIT_TEXT_COLORS = {value: color for _, value, color in _KIBANA_CARD_SUITS}
_KIBANA_CARD_DECKS = [str(n) for n in range(1, 9)]

kibana_card_rank_var = ctk.StringVar(value="")
kibana_card_suit_var = ctk.StringVar(value="")
kibana_card_deck_var = ctk.StringVar(value="")
_kibana_card_toggle_buttons: dict[str, list[tuple[ctk.CTkButton, str]]] = {
    "rank": [],
    "suit": [],
    "deck": [],
}


def _kibana_card_refresh_group(group: str):
    current = {"rank": kibana_card_rank_var, "suit": kibana_card_suit_var, "deck": kibana_card_deck_var}[group].get()
    for btn, value in _kibana_card_toggle_buttons[group]:
        if value == current:
            btn.configure(fg_color=_KIBANA_CARD_BTN_ON, hover_color=_KIBANA_CARD_BTN_ON_HOVER)
        else:
            btn.configure(fg_color=_KIBANA_CARD_BTN_OFF, hover_color=_KIBANA_CARD_BTN_OFF_HOVER)
        if group == "suit":
            btn.configure(text_color=_KIBANA_CARD_SUIT_TEXT_COLORS.get(value, ("gray10", "gray90")))


def _kibana_card_select(group: str, value: str):
    {"rank": kibana_card_rank_var, "suit": kibana_card_suit_var, "deck": kibana_card_deck_var}[group].set(value)
    _kibana_card_refresh_group(group)


def _kibana_card_add_button_row(
    parent,
    group: str,
    options: list,
    btn_width: int = 34,
    font_size: int = 13,
    centered: bool = False,
    text_color=None,
):
    row = ctk.CTkFrame(parent, fg_color="transparent")
    row.pack(fill="x", pady=(0, 4))
    holder = ctk.CTkFrame(row, fg_color="transparent")
    holder.pack(anchor="center" if centered else "w")
    for opt in options:
        if isinstance(opt, tuple) and len(opt) == 3:
            label, value, opt_text_color = opt
        elif isinstance(opt, tuple):
            label, value = opt
            opt_text_color = text_color
        else:
            label = value = opt
            opt_text_color = text_color
        btn = ctk.CTkButton(
            holder,
            text=label,
            width=btn_width,
            height=32,
            font=ctk.CTkFont(size=font_size, weight="bold" if group == "suit" else "normal"),
            fg_color=_KIBANA_CARD_BTN_OFF,
            hover_color=_KIBANA_CARD_BTN_OFF_HOVER,
            text_color=opt_text_color,
            command=lambda g=group, v=value: _kibana_card_select(g, v),
        )
        btn.pack(side="left", padx=2, pady=2)
        _kibana_card_toggle_buttons[group].append((btn, value))


ctk.CTkLabel(
    kibana_card_custom_frame,
    text="Rank",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w", pady=(0, 2))
_kibana_card_toggle_buttons["rank"].clear()
_kibana_card_add_button_row(kibana_card_custom_frame, "rank", _KIBANA_CARD_RANKS[:7], btn_width=36)
_kibana_card_add_button_row(kibana_card_custom_frame, "rank", _KIBANA_CARD_RANKS[7:], btn_width=36)

ctk.CTkLabel(
    kibana_card_custom_frame,
    text="Suit",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="center", pady=(6, 2))
_kibana_card_toggle_buttons["suit"].clear()
_kibana_card_add_button_row(
    kibana_card_custom_frame,
    "suit",
    _KIBANA_CARD_SUITS,
    btn_width=48,
    font_size=20,
    centered=True,
)

ctk.CTkLabel(
    kibana_card_custom_frame,
    text="Deck",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="w", pady=(6, 2))
_kibana_card_toggle_buttons["deck"].clear()
_kibana_card_add_button_row(kibana_card_custom_frame, "deck", _KIBANA_CARD_DECKS, btn_width=34)


def _kibana_refresh_card_custom_ui(*_):
    if kibana_card_mode_var.get() == "Custom":
        kibana_card_custom_frame.pack(fill="x", pady=(0, 8), before=kibana_card_search_by_label)
        if _kibana_is_baccarat_style(kibana_game_type_var.get()):
            kibana_card_baccarat_note_frame.pack(
                fill="x",
                pady=(0, 8),
                before=kibana_card_custom_frame,
            )
        else:
            kibana_card_baccarat_note_frame.pack_forget()
    else:
        kibana_card_custom_frame.pack_forget()
        kibana_card_baccarat_note_frame.pack_forget()
        kibana_card_rank_var.set("")
        kibana_card_suit_var.set("")
        kibana_card_deck_var.set("")
        for group in _kibana_card_toggle_buttons:
            _kibana_card_refresh_group(group)


kibana_card_search_by_label = ctk.CTkLabel(
    kibana_card_search_scroll,
    text="Search by",
    font=ctk.CTkFont(weight="bold"),
)
kibana_card_search_by_label.pack(anchor="center", pady=(0, 6))
kibana_card_search_by_var = ctk.StringVar(value="Table")
ctk.CTkSegmentedButton(
    kibana_card_search_scroll,
    values=["Table", "Game ID"],
    variable=kibana_card_search_by_var,
    width=280,
).pack(anchor="center", pady=(0, 8))

kibana_card_table_frame = ctk.CTkFrame(kibana_card_search_scroll, fg_color="transparent")
ctk.CTkLabel(
    kibana_card_table_frame,
    text="Table number",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="center", pady=(0, 4))
kibana_card_table_entry = ctk.CTkEntry(kibana_card_table_frame, width=200, placeholder_text="")
kibana_card_table_entry.pack(anchor="center")

kibana_card_game_id_frame = ctk.CTkFrame(kibana_card_search_scroll, fg_color="transparent")
ctk.CTkLabel(
    kibana_card_game_id_frame,
    text="Game ID",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="center", pady=(0, 4))
kibana_card_game_id_entry = ctk.CTkEntry(kibana_card_game_id_frame, width=200, placeholder_text="")
kibana_card_game_id_entry.pack(anchor="center")

kibana_card_search_btn = ctk.CTkButton(
    kibana_card_search_scroll,
    text="Search",
    width=200,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=kibana_card_search,
)
kibana_card_search_btn.pack(anchor="center", pady=(12, 8))


def _kibana_on_card_search_by_change(*_):
    if kibana_card_search_by_var.get() == "Table":
        kibana_card_table_frame.pack(fill="x", pady=(0, 4), before=kibana_card_search_btn)
        kibana_card_game_id_frame.pack_forget()
    else:
        kibana_card_game_id_frame.pack(fill="x", pady=(0, 4), before=kibana_card_search_btn)
        kibana_card_table_frame.pack_forget()


kibana_card_search_by_var.trace_add("write", _kibana_on_card_search_by_change)

kibana_card_mode_var.trace_add("write", _kibana_refresh_card_custom_ui)
kibana_game_type_var.trace_add("write", _kibana_refresh_card_custom_ui)
_kibana_refresh_card_custom_ui()
_kibana_on_card_search_by_change()

kibana_open_close_frame = ctk.CTkFrame(tab_kibana_open_close, fg_color="transparent")
kibana_open_close_frame.pack(expand=True, fill="both", padx=10, pady=10)

ctk.CTkLabel(
    kibana_open_close_frame,
    text="Table number",
    font=ctk.CTkFont(weight="bold"),
).pack(anchor="center", pady=(10, 4))
kibana_open_close_table_entry = ctk.CTkEntry(kibana_open_close_frame, width=200, placeholder_text="")
kibana_open_close_table_entry.pack(pady=(0, 12), anchor="center")

ctk.CTkButton(
    kibana_open_close_frame,
    text="Search",
    width=200,
    height=45,
    font=ctk.CTkFont(size=15, weight="bold"),
    command=kibana_open_close_search,
).pack(anchor="center")


# ------------------ PAYOUTS SCREEN LAYOUT ------------------ #
payouts_selected_file = {"path": None, "excel_ok": False}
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


def payouts_start_casinos_refresh():
    if payouts_casinos_fetch_ui["busy"]:
        return
    pat = backend.getPAT()
    payouts_casinos_fetch_ui["busy"] = True
    payouts_casinos_fetch_ui["ready"] = False
    payouts_casinos_fetch_ui["started_at"] = time.monotonic()
    payouts_casinos_fetch_ui["warned"] = False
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

    if not pat:
        def no_pat_finish():
            payouts_casinos_fetch_ui["busy"] = False
            payouts_casinos_fetch_ui["ready"] = False
            payouts_casinos_fetch_ui["started_at"] = None
            _payouts_stop_casinos_timer()
            try:
                payouts_casinos_progress.stop()
            except Exception:
                pass
            payouts_casinos_progress_label.configure(text="Updating casinos (PAT missing)")
            payouts_update_action_buttons()
        root.after(0, no_pat_finish)
        return

    def work():
        rc = 0
        try:
            fetch.fetchCasinos(pat)
        except Exception as e:
            logger.exception("Payouts fetchCasinos failed: %s", e)
            rc = -1

        def finish():
            payouts_casinos_fetch_ui["busy"] = False
            payouts_casinos_fetch_ui["ready"] = rc == 0
            payouts_casinos_fetch_ui["started_at"] = None
            _payouts_stop_casinos_timer()
            try:
                payouts_casinos_progress.stop()
            except Exception:
                pass
            if rc == 0:
                payouts_casinos_progress_wrap.pack_forget()
            else:
                payouts_casinos_progress_label.configure(text="Updating casinos (failed)")
            payouts_update_action_buttons()

        root.after(0, finish)

    threading.Thread(target=work, daemon=True).start()

payouts_scroll = ctk.CTkScrollableFrame(payouts_outer, fg_color="transparent")
payouts_scroll.pack(expand=True, fill="both")

# ---------- Mode toggle (UI only) ----------
payouts_mode_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_mode_row.pack(fill="x", pady=(5, 2))
ctk.CTkLabel(payouts_mode_row, text="Payout mode", font=ctk.CTkFont(weight="bold")).pack(side="left")


def open_payout_requirements():
    webbrowser.open_new_tab("https://wiki.evolution.com/spaces/SD/pages/71377332/Operator+requirements")


payouts_mode_var = ctk.StringVar(value="Single game")
payouts_toggle_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_toggle_row.pack(fill="x", pady=(0, 6))

ctk.CTkSegmentedButton(
    payouts_toggle_row,
    values=["Single game", "Multiple games"],
    variable=payouts_mode_var,
).pack(side="left", anchor="w")

# ---------- File selection ----------
ctk.CTkLabel(payouts_scroll, text="Select xlsx file:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_file_entry = ctk.CTkEntry(payouts_scroll, state="disabled")
payouts_file_entry.pack(fill="x", pady=2)

payouts_browse_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_browse_row.pack(fill="x", pady=(2, 0))


def payouts_require_transaction_ids():
    return payouts_mode_var.get() == "Multiple games"


def payouts_set_file_entry_text(filepath):
    payouts_file_entry.configure(state="normal")
    payouts_file_entry.delete(0, "end")
    if filepath:
        payouts_file_entry.insert(0, filepath)
    payouts_file_entry.configure(state="disabled")


def payouts_recheck_excel_file():
    """Re-run validation and casino scan for the current path. Keeps path when invalid so Refresh can retry."""
    path = payouts_selected_file["path"]
    if not path:
        payouts_selected_file["excel_ok"] = False
        payouts_status_label.configure(text="Status: No file selected.")
        payouts_update_action_buttons()
        return
    if not os.path.exists(path):
        logger.warning("Excel path no longer exists: %s", path)
        payouts_selected_file["path"] = None
        payouts_selected_file["excel_ok"] = False
        payouts_set_file_entry_text(None)
        payouts_set_casino_list([])
        payouts_status_label.configure(text="Status: File no longer found on disk.")
        payouts_update_action_buttons()
        return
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
        payouts_status_label.configure(text="Status: File OK for current payout mode.")
    except Exception as e:
        logger.error("Failed to scan casinos from %s: %s", path, e)
        payouts_selected_file["excel_ok"] = False
        payouts_status_label.configure(text="Status: Failed to read casinos from file.")
        payouts_set_casino_list([])
    payouts_update_action_buttons()


def payouts_browse():
    filepath = filedialog.askopenfilename(
        title="Select xlsx file",
        filetypes=[("Excel files", "*.xlsx *.xls"), ("All files", "*.*")],
    )
    if not filepath:
        return

    logger.info("File selected for payouts: %s", filepath)

    payouts_selected_file["path"] = filepath
    payouts_set_file_entry_text(filepath)
    payouts_recheck_excel_file()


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

# ---------- Input fields ----------
ctk.CTkLabel(payouts_scroll, text="Table Number", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_table_entry = ctk.CTkEntry(payouts_scroll)
payouts_table_entry.pack(fill="x", pady=2)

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
    payouts_continue_btn.configure(state="normal" if payouts_fields_valid() else "disabled")


def payouts_continue():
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

    # FIX #1: wrap the two core calls so any exception surfaces to the user instead of crashing silently
    try:
        code = refunds.generateDescriptions(
            excelFileLocation,
            sorted(payouts_ft_selected),
            fullName,
            description_for_letter,
            require_transaction_ids=payouts_require_transaction_ids(),
            transaction_ids_casinos=sorted(payouts_tx_selected),
        )
        backend.sendPayouts(
            code,
            tableNumber,
            gameTimeStamp,
            gameID,
            relatedTo,
            link,
            open_individual_payout_tabs=payouts_open_individual_tabs_var.get(),
        )
    except Exception as e:
        logger.error("Failed to process payouts: %s", e)
        payouts_status_label.configure(text=f"Status: Error - {e}")
        return

    play_sound()

    # Clear all fields
    payouts_selected_file["path"] = None
    payouts_selected_file["excel_ok"] = False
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
    payouts_update_action_buttons()
    logger.info("Payout flow completed successfully, fields cleared")


for widget in [
    payouts_table_entry,
    payouts_game_timestamp_entry,
    payouts_second_game_timestamp_entry,
    payouts_game_id_entry,
    payouts_second_game_id_entry,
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
    multiple = payouts_require_transaction_ids()
    if multiple:
        payouts_game_timestamp_label.configure(text="First Game Time Stamp")
        payouts_game_id_label.configure(text="First Game ID")
        payouts_second_game_timestamp_label.pack(anchor="w", pady=(5, 2), before=payouts_game_id_label)
        payouts_second_game_timestamp_entry.pack(fill="x", pady=2, before=payouts_game_id_label)
        payouts_second_game_id_label.pack(anchor="w", pady=(5, 2), before=payouts_name_label)
        payouts_second_game_id_entry.pack(fill="x", pady=2, before=payouts_name_label)
        payouts_single_mode_note_label.pack_forget()
    else:
        payouts_game_timestamp_label.configure(text="Game time stamp")
        payouts_game_id_label.configure(text="Game ID")
        payouts_second_game_timestamp_label.pack_forget()
        payouts_second_game_timestamp_entry.pack_forget()
        payouts_second_game_id_label.pack_forget()
        payouts_second_game_id_entry.pack_forget()
        payouts_single_mode_note_label.pack(anchor="w", pady=(8, 0))
    payouts_recheck_excel_file()
    payouts_update_action_buttons()


payouts_mode_var.trace_add("write", payouts_on_payout_mode_change)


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
tabview.set("Ongoing")

root.mainloop()