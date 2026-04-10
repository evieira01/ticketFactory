import customtkinter as ctk
from tkinter import Listbox, Scrollbar, filedialog
from datetime import datetime
import json
import os
import subprocess
import sys
import threading
import backend
import pyperclip
import refunds
import logging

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

# ------------------ MAIN WINDOW ------------------ #
root = ctk.CTk()
root.title("Ticket Factory")
root.geometry("400x560")
root.resizable(False, False)

#girrafe-nipples Added shared preferences and location-file constants for main-menu location status.
PAYOUTS_PREFS_PATH = r"C:\factory\preferences.txt"
FACTORY_DATA_DIR = r"C:\factory"

#girrafe-nipples Added early prefs reader so startup location code does not depend on later function order.
def _read_preferences_file(path: str):
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning("Could not load %s: %s", path, e)
        return {}

# ------------------ SCREENS ------------------ #
menu_frame = ctk.CTkFrame(root, fg_color="transparent")
downtime_frame = ctk.CTkFrame(root, fg_color="transparent")
payouts_frame = ctk.CTkFrame(root, fg_color="transparent")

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


def show_payout_jira_failed_popup(message: str):
    """When refund .txt files exist but sendPayouts did not queue any Jira creates (or aborted)."""
    logger.error("Payout Jira phase failed: %s", message)
    popup = ctk.CTkToplevel(root)
    popup.title("Payout — Jira not started")
    popup.geometry("440x200")
    popup.transient(root)
    frame = ctk.CTkFrame(
        popup,
        fg_color=("gray90", "gray20"),
        corner_radius=8,
        border_width=1,
        border_color=("gray70", "gray30"),
    )
    frame.pack(fill="both", expand=True, padx=10, pady=10)
    ctk.CTkLabel(
        frame,
        text="Letters were generated, but Jira payout tickets were not sent.",
        font=ctk.CTkFont(size=13, weight="bold"),
        wraplength=400,
        justify="center",
    ).pack(pady=(12, 6), padx=10)
    ctk.CTkLabel(
        frame,
        text=message,
        font=ctk.CTkFont(size=12),
        wraplength=400,
        justify="left",
    ).pack(pady=(0, 10), padx=12)
    ctk.CTkButton(frame, text="OK", width=100, command=popup.destroy).pack(pady=(0, 12))
    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")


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
    menu_frame.pack(expand=True, fill="both")
    root.geometry("400x560")
    update_pat_button()


def show_downtimes():
    menu_frame.pack_forget()
    payouts_frame.pack_forget()
    downtime_frame.pack(expand=True, fill="both")
    on_tab_change()


def show_payouts():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack(expand=True, fill="both")
    root.geometry("440x820")


back_button = ctk.CTkButton(top_frame, text="Back", width=80, command=show_menu)
back_button.pack(side="left", padx=(0, 10))

# ------------------ TABBED INTERFACE (DOWNTIMES SCREEN) ------------------ #
TAB_SIZES = {
    "Mute/Close": "400x560",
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

tab_mute_close = tabview.add("Mute/Close")
tab_downtime = tabview.add("Downtime")
tab_cleaning = tabview.add("Daily Cleaning")

tabview._segmented_button.configure(
    height=42,
    font=ctk.CTkFont(size=14, weight="bold"),
    border_width=4,
)

# ------------------ TAB 1: MUTE/CLOSE ------------------ #
main_frame = ctk.CTkFrame(tab_mute_close, fg_color="transparent")
main_frame.pack(expand=True, fill="both", padx=10, pady=10)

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
buttons_frame.pack(anchor="center", pady=(0, 10))


def _resolve_tables(tables):
    """Split a list of tables into (valid_tables, missing_tables)."""
    valid_tables = []
    missing_tables = []
    for t in tables:
        try:
            current_table, _ = backend.getTable(t)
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


ctk.CTkButton(buttons_frame, text="Mute", width=140, height=40, command=mute_tables).pack(side="left", padx=(0, 10))
ctk.CTkButton(buttons_frame, text="Close", width=140, height=40, command=close_tables).pack(side="left")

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
        current_table, _ = backend.getTable(table)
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

    if valid_tables:
        for table in valid_tables:
            backend.dt(table, start_time, end_time, "", 4)
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=True)
        else:
            show_tickets_created_popup()
    else:
        if missing_tables:
            show_tables_not_found_popup(missing_tables, had_success=False)


ctk.CTkButton(cleaning_frame, text="Create Daily Cleaning", width=200, height=45, font=ctk.CTkFont(size=15, weight="bold"), command=create_cleaning).pack(anchor="center")

# ------------------ MAIN MENU LAYOUT ------------------ #
menu_content = ctk.CTkFrame(menu_frame, fg_color="transparent")
menu_content.pack(expand=True, fill="both")

menu_title = ctk.CTkLabel(menu_content, text="Ticket Factory", font=ctk.CTkFont(size=22, weight="bold"))
menu_title.pack(pady=(36, 10))

pat_button = ctk.CTkButton(menu_content, text="PAT", width=88, command=open_pat_window)
pat_button.pack(pady=(0, 14))

menu_subtitle = ctk.CTkLabel(menu_content, text="Choose a module:", font=ctk.CTkFont(size=14))
menu_subtitle.pack(pady=(0, 10))

ctk.CTkButton(menu_content, text="Payouts", width=220, height=48, font=ctk.CTkFont(size=16, weight="bold"), command=show_payouts).pack(pady=10)
ctk.CTkButton(menu_content, text="Downtimes", width=220, height=48, font=ctk.CTkFont(size=16, weight="bold"), command=show_downtimes).pack(pady=10)

<<<<<<< HEAD
<<<<<<< HEAD
#girrafe-nipples Added location-picker data source placeholder and metadata helpers.
def fetch_available_locations_from_aql():
    """
    Placeholder: fetch location list from AQL (to be implemented).
    Expected return format: list[str], for example ['madrid', 'latvia'].
    """
    logger.info("Location fetch requested (AQL placeholder not implemented yet)")
    return []


#girrafe-nipples Added location persistence + last-updated text formatting logic.
def _get_selected_location_pref():
    return str(_read_preferences_file(PAYOUTS_PREFS_PATH).get("selected_location", "")).strip()


def _find_location_csv(location_name: str):
    if not os.path.isdir(FACTORY_DATA_DIR):
        return None
    normalized = (location_name or "").strip().lower()
    if not normalized:
        return None
    preferred = os.path.join(FACTORY_DATA_DIR, f"tabledata-{normalized}-date.csv")
    if os.path.isfile(preferred):
        return preferred
    fallback = os.path.join(FACTORY_DATA_DIR, f"tabledata-{normalized}.csv")
    if os.path.isfile(fallback):
        return fallback
    return None


def _format_last_updated_label(location_name: str):
    csv_path = _find_location_csv(location_name)
    if not csv_path:
        return "Last updated: Not found"
    try:
        modified = datetime.fromtimestamp(os.path.getmtime(csv_path)).strftime("%Y-%m-%d %H:%M")
    except OSError:
        modified = "Unknown"
    file_name = os.path.basename(csv_path)
    return f"Last updated: {modified} ({file_name})"


#girrafe-nipples Added main-menu location state refresh to keep labels in sync.
selected_location_name = _get_selected_location_pref()


def refresh_location_labels():
    shown = selected_location_name if selected_location_name else "Not set"
    menu_location_label.configure(text=f"Location selected: {shown}")
    menu_location_updated_label.configure(text=_format_last_updated_label(selected_location_name))


#girrafe-nipples Added change-location dialog with selectable list and save-to-preferences.
def open_change_location_window():
    options = fetch_available_locations_from_aql()
    if not options:
        # Fallback to local CSV discovery until AQL list is implemented.
        options = []
        if os.path.isdir(FACTORY_DATA_DIR):
            for fn in os.listdir(FACTORY_DATA_DIR):
                lo = fn.lower()
                if lo.startswith("tabledata-") and lo.endswith(".csv"):
                    core = fn[len("tabledata-"):-len(".csv")]
                    if core.endswith("-date"):
                        core = core[:-len("-date")]
                    core = core.strip()
                    if core:
                        options.append(core)
        options = sorted(set(options), key=lambda x: x.lower())

    if not options:
        show_tables_not_found_popup(["No locations available yet"], had_success=False)
        return

    popup = ctk.CTkToplevel(root)
    popup.title("Change location")
    popup.geometry("320x300")
    popup.transient(root)
    ctk.CTkLabel(popup, text="Select location", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(12, 8))

    listbox_frame = ctk.CTkFrame(popup, fg_color=("gray85", "gray25"))
    listbox_frame.pack(fill="both", expand=True, padx=12, pady=(0, 10))
    listbox = Listbox(
        listbox_frame,
        bg="#2b2b2b",
        fg="white",
        selectbackground="#1f6aa5",
        activestyle="none",
        borderwidth=0,
        highlightthickness=0,
    )
    listbox.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
    scroll = Scrollbar(listbox_frame, orient="vertical", command=listbox.yview)
    scroll.pack(side="right", fill="y", pady=8, padx=(0, 8))
    listbox.configure(yscrollcommand=scroll.set)

    selected_idx = 0
    for idx, loc in enumerate(options):
        listbox.insert("end", loc)
        if loc.lower() == selected_location_name.lower():
            selected_idx = idx
    listbox.selection_set(selected_idx)
    listbox.see(selected_idx)

    def save_location():
        global selected_location_name
        selected = listbox.curselection()
        if not selected:
            return
        selected_location_name = listbox.get(selected[0]).strip()
        save_payout_preferences_merged()
        refresh_location_labels()
        logger.info("Location selected: %s", selected_location_name)
        popup.destroy()

    ctk.CTkButton(popup, text="Save", width=100, command=save_location).pack(pady=(0, 12))


#girrafe-nipples Added update-location action placeholder; wired for upcoming AQL sync.
def update_selected_location():
    if not selected_location_name:
        show_tables_not_found_popup(["Set a location first"], had_success=False)
        return
    logger.info("Update location requested for '%s' (AQL update placeholder)", selected_location_name)
    refresh_location_labels()


menu_footer = ctk.CTkFrame(menu_frame, fg_color="transparent")
menu_footer.pack(side="bottom", fill="x", pady=(0, 14))
_footer_muted = ("gray45", "gray58")

#girrafe-nipples Added location status block right above made-by credits.
menu_location_block = ctk.CTkFrame(menu_footer, fg_color="transparent")
menu_location_block.pack(fill="x", padx=12, pady=(0, 10))
menu_location_label = ctk.CTkLabel(
    menu_location_block,
    text="Location selected: Not set",
    font=ctk.CTkFont(size=11),
    text_color=_footer_muted,
    justify="center",
)
menu_location_label.pack()
menu_location_updated_label = ctk.CTkLabel(
    menu_location_block,
    text="Last updated: Not found",
    font=ctk.CTkFont(size=11),
    text_color=_footer_muted,
    justify="center",
)
menu_location_updated_label.pack(pady=(2, 6))
menu_location_buttons = ctk.CTkFrame(menu_location_block, fg_color="transparent")
menu_location_buttons.pack()
ctk.CTkButton(menu_location_buttons, text="Change location", width=124, height=28, command=open_change_location_window).pack(side="left", padx=(0, 6))
ctk.CTkButton(menu_location_buttons, text="Update location", width=124, height=28, command=update_selected_location).pack(side="left", padx=(6, 0))

ctk.CTkLabel(
    menu_footer,
    text="Made by:\nEduardo Vieira (BoolachA)\nAlin Ciosici (OatCereals)",
    font=ctk.CTkFont(size=11),
    text_color=_footer_muted,
    justify="center",
).pack()

<<<<<<< HEAD
=======

>>>>>>> parent of 01b75a0 (first blood)
=======

>>>>>>> parent of 01b75a0 (first blood)
=======

>>>>>>> parent of 01b75a0 (first blood)
# ------------------ PAYOUTS SCREEN LAYOUT ------------------ #
payouts_selected_file = {"path": None}

# Casinos from the current xlsx (order preserved); flags merged with PAYOUTS_PREFS_PATH on load/save.
payouts_scanned_casinos = []
payouts_casino_flags = {}


def _read_payout_prefs_file():
    return _read_preferences_file(PAYOUTS_PREFS_PATH)


def load_payout_preferences_disk():
    """Load persisted casino flags from disk (entire history of edited casinos)."""
    return _read_payout_prefs_file().get("casino_flags", {}) or {}


payouts_open_each_jira_var = ctk.BooleanVar(
    value=bool(_read_payout_prefs_file().get("open_each_payout_issue_tab", False))
)


def _prefs_entry_for_casino(casino: str, disk: dict):
    """Match saved row by exact name or case-insensitive key."""
    if casino in disk:
        return disk[casino]
    lo = casino.lower()
    for k, v in disk.items():
        if k.lower() == lo:
            return v
    return None


def save_payout_preferences_merged():
    """Merge current scan into on-disk map and write preferences.txt."""
    data = _read_payout_prefs_file()
    disk = data.get("casino_flags", {}) or {}
    disk.update(payouts_casino_flags)
    data["casino_flags"] = disk
    data["open_each_payout_issue_tab"] = payouts_open_each_jira_var.get()
    #girrafe-nipples Keep selected location in the same preferences file for one source of truth.
    data["selected_location"] = selected_location_name
    try:
        os.makedirs(os.path.dirname(PAYOUTS_PREFS_PATH), exist_ok=True)
        with open(PAYOUTS_PREFS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info("Saved casino preferences to %s", PAYOUTS_PREFS_PATH)
    except Exception as e:
        logger.error("Could not save preferences to %s: %s", PAYOUTS_PREFS_PATH, e)

payouts_outer = ctk.CTkFrame(payouts_frame, fg_color="transparent")
payouts_outer.pack(expand=True, fill="both", padx=20, pady=10)

payouts_top = ctk.CTkFrame(payouts_outer, fg_color="transparent")
payouts_top.pack(fill="x", pady=(0, 8))

ctk.CTkLabel(payouts_top, text="Payouts", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left")
ctk.CTkButton(payouts_top, text="Back", width=80, command=show_menu).pack(side="right")

payouts_scroll = ctk.CTkScrollableFrame(payouts_outer, fg_color="transparent")
payouts_scroll.pack(expand=True, fill="both")

# ---------- Mode toggle (drives validation, casino scan, and refunds.generateDescriptions) ----------
ctk.CTkLabel(payouts_scroll, text="Payout mode", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_mode_var = ctk.StringVar(value="Single game")


def payouts_mode_key() -> str:
    """ refunds.py expects 'single' or 'multiple'. """
    return "multiple" if payouts_mode_var.get() == "Multiple games" else "single"


def payouts_update_meta_fields_visibility():
    """Show one game timestamp/ID for single mode; first/last game fields for multiple games."""
    if payouts_mode_key() == "multiple":
        payouts_single_game_frame.pack_forget()
        payouts_multiple_game_frame.pack(fill="x", pady=2)
    else:
        payouts_multiple_game_frame.pack_forget()
        payouts_single_game_frame.pack(fill="x", pady=2)


def payouts_on_mode_change(_value=None):
    # Re-validate and re-scan when the user switches layout expectations for the same file.
    payouts_update_meta_fields_visibility()
    path = payouts_selected_file.get("path")
    if path and os.path.exists(path):
        try:
            valid, detail = refunds.validate_excel_file(path, payouts_mode_key())
        except Exception as e:
            logger.error("Mode change validation failed for %s: %s", path, e)
            payouts_status_label.configure(text=f"Status: Could not validate file — {e}")
            payouts_populate_casinos([])
            payouts_update_continue_button()
            return
        if not valid:
            payouts_status_label.configure(
                text=f"Status: Invalid for this mode — {detail}"
            )
            payouts_populate_casinos([])
            payouts_update_continue_button()
            return
        try:
            casinos = refunds.scanCasinos(path, payouts_mode_key())
            payouts_populate_casinos(casinos)
            payouts_status_label.configure(text="Status: File selected (mode updated).")
        except Exception as e:
            logger.error("Mode change scan failed: %s", e)
            payouts_status_label.configure(text=f"Status: Could not read casinos — {e}")
            payouts_populate_casinos([])
    else:
        payouts_populate_casinos([])
    payouts_update_continue_button()


ctk.CTkSegmentedButton(
    payouts_scroll,
    values=["Single game", "Multiple games"],
    variable=payouts_mode_var,
    command=payouts_on_mode_change,
).pack(anchor="w", pady=(0, 6))

# ---------- File selection ----------
ctk.CTkLabel(payouts_scroll, text="Select xlsx file:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_file_entry = ctk.CTkEntry(payouts_scroll, state="disabled")
payouts_file_entry.pack(fill="x", pady=2)

payouts_browse_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_browse_row.pack(fill="x", pady=(2, 0))


def payouts_browse():
    filepath = filedialog.askopenfilename(
        title="Select xlsx file",
        filetypes=[("Excel files", "*.xlsx *.xls"), ("All files", "*.*")],
    )
    if not filepath:
        return

    logger.info("File selected for payouts: %s", filepath)

    # Single mode: "Per Game" sheet required. Multiple: first worksheet (EzBulk-style).
    try:
        valid, detail = refunds.validate_excel_file(filepath, payouts_mode_key())
    except Exception as e:
        logger.error("Failed to validate Excel file %s: %s", filepath, e)
        payouts_status_label.configure(text=f"Status: Could not validate — {e}")
        payouts_selected_file["path"] = None
        payouts_populate_casinos([])
        payouts_update_continue_button()
        return

    if not valid:
        logger.warning("Excel file failed validation: %s — %s", filepath, detail)
        payouts_status_label.configure(text=f"Status: Invalid — {detail}")
        payouts_selected_file["path"] = None
        payouts_populate_casinos([])
        payouts_update_continue_button()
        return

    payouts_selected_file["path"] = filepath
    payouts_file_entry.configure(state="normal")
    payouts_file_entry.delete(0, "end")
    payouts_file_entry.insert(0, filepath)
    payouts_file_entry.configure(state="disabled")
    payouts_status_label.configure(text="Status: File looks valid.")

    try:
        casinos = refunds.scanCasinos(filepath, payouts_mode_key())
        logger.debug("Scanned %d casino(s) from file", len(casinos))
        payouts_populate_casinos(casinos)
    except Exception as e:
        logger.error("Failed to scan casinos from %s: %s", filepath, e)
        payouts_status_label.configure(text=f"Status: Could not read casinos — {e}")
        payouts_populate_casinos([])

    payouts_update_continue_button()


def payouts_refresh():
    path = payouts_selected_file["path"]
    if not path:
        payouts_status_label.configure(text="Status: No file selected.")
        return
    if not os.path.exists(path):
        logger.warning("Refresh attempted but file no longer exists: %s", path)
        payouts_status_label.configure(text="Status: File no longer found on disk.")
        payouts_selected_file["path"] = None
        payouts_populate_casinos([])
        payouts_update_continue_button()
        return
    valid, detail = refunds.validate_excel_file(path, payouts_mode_key())
    if not valid:
        payouts_status_label.configure(text=f"Status: Invalid — {detail}")
        payouts_populate_casinos([])
        payouts_update_continue_button()
        return
    try:
        casinos = refunds.scanCasinos(path, payouts_mode_key())
        logger.info("Refreshed casinos from file - %d found", len(casinos))
        payouts_populate_casinos(casinos)
        payouts_status_label.configure(text="Status: File refreshed.")
    except Exception as e:
        logger.error("Failed to refresh casinos from %s: %s", path, e)
        payouts_status_label.configure(text=f"Status: Could not refresh — {e}")


ctk.CTkButton(payouts_browse_row, text="Browse", corner_radius=20, command=payouts_browse).pack(side="left", padx=(0, 8))
ctk.CTkButton(payouts_browse_row, text="Refresh", corner_radius=20, command=payouts_refresh).pack(side="left")

payouts_status_label = ctk.CTkLabel(
    payouts_scroll,
    text="Status: File not selected.",
    fg_color="transparent",
    wraplength=330,
    justify="left",
)
payouts_status_label.pack(anchor="w", pady=(2, 4))

# ---------- Casino options: summary counts + Edit list popup; flags persisted on disk ----------
payouts_casino_section = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_casino_section.pack(fill="x", pady=(6, 8))

payouts_casino_summary_label = ctk.CTkLabel(
    payouts_casino_section,
    text=(
        "Number of selected casinos that require:\n"
        "• Transaction IDs: 0\n"
        "• Funds Transfer: 0"
    ),
    font=ctk.CTkFont(weight="bold"),
    wraplength=330,
    justify="left",
    anchor="w",
)
payouts_casino_summary_label.pack(anchor="w")


def payouts_refresh_casino_summary():
    """Update counts from payouts_casino_flags (flags set per casino in the Edit list dialog)."""
    tx = sum(1 for f in payouts_casino_flags.values() if f.get("transaction_ids"))
    ft = sum(1 for f in payouts_casino_flags.values() if f.get("funds_transfer"))
    if payouts_mode_key() == "multiple":
        tx_line = f"• Transaction IDs: {tx}"
    else:
        tx_line = "• Transaction IDs: — (only used in Multiple games mode)"
    payouts_casino_summary_label.configure(
        text=(
            "Number of selected casinos that require:\n"
            f"{tx_line}\n"
            f"• Funds Transfer: {ft}"
        )
    )


def payouts_open_casino_edit_dialog():
    if not payouts_scanned_casinos:
        payouts_status_label.configure(
            text="Status: Select a valid xlsx file first, then use Edit list."
        )
        return
    win = ctk.CTkToplevel(root)
    win.title("Casino options")
    win.geometry("560x440")
    win.transient(root)
    bulk = payouts_mode_key() == "multiple"
    ctk.CTkLabel(
        win,
        text=(
            "Toggle per casino. Saved to "
            + PAYOUTS_PREFS_PATH
        ),
        wraplength=520,
        justify="left",
    ).pack(anchor="w", padx=12, pady=(10, 4))

    scroll = ctk.CTkScrollableFrame(win, width=520, height=300)
    scroll.pack(fill="both", expand=True, padx=10, pady=8)

    vars_tx = {}
    vars_ft = {}
    for casino in payouts_scanned_casinos:
        row = ctk.CTkFrame(scroll, fg_color="transparent")
        row.pack(fill="x", pady=2)
        ctk.CTkLabel(row, text=casino, width=200, anchor="w").pack(side="left", padx=(0, 8))
        fl = payouts_casino_flags.get(casino, {"transaction_ids": False, "funds_transfer": False})
        vars_tx[casino] = ctk.BooleanVar(value=bool(fl.get("transaction_ids")))
        vars_ft[casino] = ctk.BooleanVar(value=bool(fl.get("funds_transfer")))
        tx_cb = ctk.CTkCheckBox(row, text="Transaction IDs", variable=vars_tx[casino])
        tx_cb.pack(side="left", padx=6)
        if not bulk:
            tx_cb.configure(state="disabled")
        ctk.CTkCheckBox(row, text="Funds transfer", variable=vars_ft[casino]).pack(side="left", padx=6)

    def on_save():
        for c in payouts_scanned_casinos:
            payouts_casino_flags[c] = {
                "transaction_ids": vars_tx[c].get(),
                "funds_transfer": vars_ft[c].get(),
            }
        save_payout_preferences_merged()
        payouts_refresh_casino_summary()
        payouts_update_continue_button()
        win.destroy()

    btn_row = ctk.CTkFrame(win, fg_color="transparent")
    btn_row.pack(pady=10)
    ctk.CTkButton(btn_row, text="Save", width=120, command=on_save).pack(side="left", padx=6)
    ctk.CTkButton(btn_row, text="Cancel", width=120, command=win.destroy).pack(side="left", padx=6)


payouts_edit_list_btn = ctk.CTkButton(
    payouts_casino_section,
    text="Edit list",
    corner_radius=20,
    width=120,
    command=payouts_open_casino_edit_dialog,
)
payouts_edit_list_btn.pack(anchor="w", pady=(8, 0))


def payouts_populate_casinos(casinos):
    """Load casinos from the workbook and merge Transaction/FT flags from preferences on disk."""
    global payouts_scanned_casinos, payouts_casino_flags
    if not casinos:
        payouts_scanned_casinos = []
        payouts_casino_flags = {}
        payouts_refresh_casino_summary()
        return
    payouts_scanned_casinos = list(casinos)
    disk = load_payout_preferences_disk()
    payouts_casino_flags = {}
    for c in casinos:
        ent = _prefs_entry_for_casino(c, disk)
        if ent:
            payouts_casino_flags[c] = {
                "transaction_ids": bool(ent.get("transaction_ids", False)),
                "funds_transfer": bool(ent.get("funds_transfer", False)),
            }
        else:
            payouts_casino_flags[c] = {"transaction_ids": False, "funds_transfer": False}
    payouts_refresh_casino_summary()


def payouts_get_funds_transfer_casinos():
    selected = [name for name, f in payouts_casino_flags.items() if f.get("funds_transfer")]
    logger.debug("Funds transfer casinos: %s", selected)
    return selected


def payouts_get_transaction_id_casinos():
    if payouts_mode_key() != "multiple":
        return []
    selected = [name for name, f in payouts_casino_flags.items() if f.get("transaction_ids")]
    logger.debug("Transaction-ID casinos: %s", selected)
    return selected


# ---------- Input fields ----------
ctk.CTkLabel(payouts_scroll, text="Table", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_table_entry = ctk.CTkEntry(payouts_scroll)
payouts_table_entry.pack(fill="x", pady=2)

# Single game: one timestamp + game id. Multiple games: first/last range (drives Jira title + letter paragraph).
payouts_meta_frame = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_meta_frame.pack(fill="x", pady=(2, 0))

payouts_single_game_frame = ctk.CTkFrame(payouts_meta_frame, fg_color="transparent")
ctk.CTkLabel(payouts_single_game_frame, text="Game time stamp", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_game_timestamp_entry = ctk.CTkEntry(payouts_single_game_frame, placeholder_text="YYYY-MM-DD HH:MM:SS UTC")
payouts_game_timestamp_entry.pack(fill="x", pady=2)
ctk.CTkLabel(payouts_single_game_frame, text="Game ID", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_game_id_entry = ctk.CTkEntry(payouts_single_game_frame)
payouts_game_id_entry.pack(fill="x", pady=2)

payouts_multiple_game_frame = ctk.CTkFrame(payouts_meta_frame, fg_color="transparent")
ctk.CTkLabel(payouts_multiple_game_frame, text="First game time stamp", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_first_ts_entry = ctk.CTkEntry(payouts_multiple_game_frame, placeholder_text="YYYY-MM-DD HH:MM:SS UTC")
payouts_first_ts_entry.pack(fill="x", pady=2)
ctk.CTkLabel(payouts_multiple_game_frame, text="Last game time stamp", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_last_ts_entry = ctk.CTkEntry(payouts_multiple_game_frame, placeholder_text="YYYY-MM-DD HH:MM:SS UTC")
payouts_last_ts_entry.pack(fill="x", pady=2)
ctk.CTkLabel(payouts_multiple_game_frame, text="First game ID", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_first_gid_entry = ctk.CTkEntry(payouts_multiple_game_frame)
payouts_first_gid_entry.pack(fill="x", pady=2)
ctk.CTkLabel(payouts_multiple_game_frame, text="Last game ID", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
payouts_last_gid_entry = ctk.CTkEntry(payouts_multiple_game_frame)
payouts_last_gid_entry.pack(fill="x", pady=2)

ctk.CTkLabel(payouts_scroll, text="Name", font=ctk.CTkFont(weight="bold")).pack(anchor="w", pady=(5, 2))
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
payouts_related_entry = ctk.CTkEntry(
    payouts_scroll,
    placeholder_text="URL",
)
payouts_related_entry.pack(fill="x", pady=(0, 14))

payouts_browser_row = ctk.CTkFrame(payouts_scroll, fg_color="transparent")
payouts_browser_row.pack(fill="x", pady=(4, 10))
ctk.CTkCheckBox(
    payouts_browser_row,
    text="Open each new payout in a browser tab",
    variable=payouts_open_each_jira_var,
    command=save_payout_preferences_merged,
).pack(anchor="w")


# ---------- Logic ----------
def payouts_is_valid_timestamp(value):
    try:
        datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S UTC")
        return True
    except ValueError:
        return False


def payouts_fields_valid():
    if not payouts_selected_file["path"]:
        return False
    if not payouts_table_entry.get().strip():
        return False
    if not payouts_name_entry.get().strip():
        return False
    if not payouts_reason_textbox.get("1.0", "end").strip():
        return False
    if not payouts_related_entry.get().strip():
        return False
    if payouts_mode_key() == "multiple":
        if not payouts_first_ts_entry.get().strip():
            return False
        if not payouts_last_ts_entry.get().strip():
            return False
        if not payouts_first_gid_entry.get().strip():
            return False
        if not payouts_last_gid_entry.get().strip():
            return False
        if not payouts_is_valid_timestamp(payouts_first_ts_entry.get()):
            return False
        if not payouts_is_valid_timestamp(payouts_last_ts_entry.get()):
            return False
    else:
        if not payouts_is_valid_timestamp(payouts_game_timestamp_entry.get()):
            return False
        if not payouts_game_id_entry.get().strip():
            return False
    return True


def payouts_generate_only_fields_valid():
    """Only what refunds.generateDescriptions needs — no table / Jira / TTS fields."""
    if not payouts_selected_file["path"]:
        return False
    if not payouts_name_entry.get().strip():
        return False
    if not payouts_reason_textbox.get("1.0", "end").strip():
        return False
    return True


def payouts_reveal_output_folder(folder_name: str) -> None:
    """Open the refund run folder in the system file manager after generation."""
    path = refunds.refund_output_dir(folder_name)
    try:
        path = path.resolve()
    except OSError:
        pass
    if not path.is_dir():
        logger.warning("Refund output folder not found: %s", path)
        return
    p = str(path)
    try:
        if os.name == "nt":
            os.startfile(p)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p])
    except Exception as e:
        logger.warning("Could not open folder %s: %s", p, e)


def payouts_build_affected_games_paragraph():
    """
    Multiple games only: one line after the reason, before player credit/debit text.
    Returns None if mode is single or required fields are incomplete.
    """
    if payouts_mode_key() != "multiple":
        return None
    first_ts = payouts_first_ts_entry.get().strip()
    last_ts = payouts_last_ts_entry.get().strip()
    first_gid = payouts_first_gid_entry.get().strip()
    last_gid = payouts_last_gid_entry.get().strip()
    if not all([first_ts, last_ts, first_gid, last_gid]):
        return None
    return (
        f"The affected games are from: {first_gid} / {first_ts} until {last_gid} / {last_ts}"
    )


def payouts_run_generate_descriptions() -> str:
    """Shared: write .txt files under TICKET_FACTORY_REFUND_DIR/<date_time>/. Caller may call Jira."""
    return refunds.generateDescriptions(
        payouts_selected_file["path"],
        payouts_get_funds_transfer_casinos(),
        payouts_name_entry.get().strip(),
        payouts_reason_textbox.get("1.0", "end").strip(),
        payout_mode=payouts_mode_key(),
        transaction_ids_casinos=payouts_get_transaction_id_casinos(),
        paragraph_after_reason=payouts_build_affected_games_paragraph(),
    )


def payouts_update_continue_button():
    """Enable/disable Continue (full send) and Generate only (no Jira)."""
    if payouts_fields_valid():
        payouts_continue_btn.configure(state="normal")
    else:
        payouts_continue_btn.configure(state="disabled")
    if payouts_generate_only_fields_valid():
        payouts_generate_only_btn.configure(state="normal")
    else:
        payouts_generate_only_btn.configure(state="disabled")


def payouts_generate_files_only():
    if not payouts_generate_only_fields_valid():
        logger.warning("payouts_generate_files_only called with invalid fields, aborting")
        return
    try:
        code = payouts_run_generate_descriptions()
    except Exception as e:
        logger.error("Failed to generate refund files: %s", e)
        payouts_status_label.configure(text=f"Status: Error - {e}")
        return

    payouts_reveal_output_folder(code)
    play_sound()
    out = refunds.refund_output_dir(code)
    payouts_status_label.configure(
        text=f"Status: Refund .txt saved in {out} — Jira not called."
    )
    logger.info("Refund files generated in %s — sendPayouts skipped", out)


def payouts_continue():
    if not payouts_fields_valid():
        logger.warning("payouts_continue called with invalid fields, aborting")
        return

    tableNumber = payouts_table_entry.get().strip()
    relatedTo = payouts_related_var.get()
    link = payouts_related_entry.get().strip()
    fullName = payouts_name_entry.get().strip()

    if payouts_mode_key() == "multiple":
        first_ts = payouts_first_ts_entry.get().strip()
        last_ts = payouts_last_ts_entry.get().strip()
        first_gid = payouts_first_gid_entry.get().strip()
        last_gid = payouts_last_gid_entry.get().strip()
        gameTimeStamp = first_ts
        gameID = first_gid
        jira_title = f"Adjust the payout for game: {first_ts} - {last_ts}"
    else:
        gameTimeStamp = payouts_game_timestamp_entry.get().strip()
        gameID = payouts_game_id_entry.get().strip()
        jira_title = None

    logger.info(
        "Payout continue - table: %s, gameID: %s, relatedTo: %s, agent: %s, mode: %s",
        tableNumber,
        gameID,
        relatedTo,
        fullName,
        payouts_mode_key(),
    )

    # Generate letters, then open Jira payout threads (backend.sendPayouts).
    try:
        code = payouts_run_generate_descriptions()
        payouts_reveal_output_folder(code)
        payout_send_result = backend.sendPayouts(
            code,
            tableNumber,
            gameTimeStamp,
            gameID,
            relatedTo,
            link,
            title=jira_title,
            open_each_issue_tab=payouts_open_each_jira_var.get(),
        )
    except Exception as e:
        logger.error("Failed to process payouts: %s", e)
        payouts_status_label.configure(text=f"Status: Error - {e}")
        return

    if payout_send_result.get("error") or payout_send_result.get("threads_started", 0) < 1:
        msg = payout_send_result.get("error") or "No Jira payout threads were started."
        payouts_status_label.configure(text=f"Status: {msg}")
        show_payout_jira_failed_popup(msg)
        return

    logger.info(
        "Payout Jira: queued %s thread(s) (%s file(s) on disk)",
        payout_send_result.get("threads_started"),
        payout_send_result.get("files_seen"),
    )

    play_sound()

    # Clear all fields
    payouts_selected_file["path"] = None
    payouts_file_entry.configure(state="normal")
    payouts_file_entry.delete(0, "end")
    payouts_file_entry.configure(state="disabled")
    payouts_status_label.configure(text="Status: File not selected.")
    payouts_populate_casinos([])
    payouts_table_entry.delete(0, "end")
    payouts_game_timestamp_entry.delete(0, "end")
    payouts_game_id_entry.delete(0, "end")
    payouts_first_ts_entry.delete(0, "end")
    payouts_last_ts_entry.delete(0, "end")
    payouts_first_gid_entry.delete(0, "end")
    payouts_last_gid_entry.delete(0, "end")
    payouts_name_entry.delete(0, "end")
    payouts_reason_textbox.delete("1.0", "end")
    payouts_related_entry.delete(0, "end")
    payouts_related_var.set("jira")
    payouts_update_continue_button()
    logger.info("Payout flow completed successfully, fields cleared")


for widget in [
    payouts_table_entry,
    payouts_game_timestamp_entry,
    payouts_game_id_entry,
    payouts_first_ts_entry,
    payouts_last_ts_entry,
    payouts_first_gid_entry,
    payouts_last_gid_entry,
    payouts_name_entry,
    payouts_related_entry,
]:
    widget.bind("<KeyRelease>", lambda e: payouts_update_continue_button())

payouts_reason_textbox.bind("<KeyRelease>", lambda e: payouts_update_continue_button())
payouts_related_var.trace_add("write", lambda *a: payouts_update_continue_button())

# Two-step payout: local .txt only (no Jira) vs full flow with backend.sendPayouts.
payouts_actions_row = ctk.CTkFrame(payouts_outer, fg_color="transparent")
payouts_actions_row.pack(fill="x", pady=(8, 5))

payouts_generate_only_btn = ctk.CTkButton(
    payouts_actions_row,
    text="Generate files only",
    corner_radius=20,
    height=45,
    state="disabled",
    command=payouts_generate_files_only,
)
payouts_generate_only_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

payouts_continue_btn = ctk.CTkButton(
    payouts_actions_row,
    text="Continue",
    corner_radius=20,
    height=45,
    state="disabled",
    command=payouts_continue,
)
payouts_continue_btn.pack(side="left", fill="x", expand=True, padx=(6, 0))


# ------------------ INIT ------------------ #
logger.info("UI initialized")
update_pat_button()
tabview.set("Mute/Close")
payouts_update_meta_fields_visibility()
refresh_location_labels()

root.mainloop()