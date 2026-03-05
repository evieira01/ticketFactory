import customtkinter as ctk
from tkinter import Listbox, Scrollbar
from datetime import datetime
import os
import backend
import pyperclip


def play_sound():
    # SOUND HERE
    try:
        import winsound
        media_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Media")
        sound_path = os.path.join(media_dir, "Speech On.wav")
        winsound.PlaySound(sound_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception:
        pass
    # SOUND HERE


# ------------------ APPEARANCE ------------------ #
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# ------------------ MAIN WINDOW ------------------ #
root = ctk.CTk()
root.title("Ticket Factory")
root.geometry("400x560")
root.resizable(False, False)

# ------------------ SCREENS ------------------ #
# Only one of these frames is visible at a time.
menu_frame = ctk.CTkFrame(root, fg_color="transparent")
downtime_frame = ctk.CTkFrame(root, fg_color="transparent")
payouts_frame = ctk.CTkFrame(root, fg_color="transparent")

# Start on main menu
menu_frame.pack(expand=True, fill="both")

# ------------------ TOP BAR (PAT) ------------------ #
top_frame = ctk.CTkFrame(downtime_frame, fg_color="transparent")
top_frame.pack(fill="x", padx=20, pady=(15, 5))


def open_pat_window():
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
        pat_window.destroy()

    ctk.CTkButton(pat_window, text="Save", command=save_pat).pack(pady=10)


def show_tickets_created_popup():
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

    if had_success:
        detail_text = "Requests were sent for the other tables."
    else:
        detail_text = "No requests were sent."

    ctk.CTkLabel(
        frame,
        text=detail_text,
        font=ctk.CTkFont(size=12),
        wraplength=300,
        justify="center",
    ).pack(pady=(0, 10), padx=10)

    ctk.CTkButton(
        frame,
        text="OK",
        width=80,
        command=popup.destroy,
    ).pack(pady=(0, 10))

    popup.update_idletasks()
    x = root.winfo_x() + (root.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root.winfo_y() + (root.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")


def update_pat_button():
    if backend.patDefined():
        pat_button.configure(fg_color="#2d7d2d", hover_color="#236b23")
    else:
        pat_button.configure(fg_color="#c0392b", hover_color="#a93226")


def show_menu():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack_forget()
    menu_frame.pack(expand=True, fill="both")
    # Keep a comfortable default size when on the main menu
    root.geometry("400x560")


def show_downtimes():
    menu_frame.pack_forget()
    payouts_frame.pack_forget()
    downtime_frame.pack(expand=True, fill="both")
    # Ensure window size matches the currently selected downtime tab
    on_tab_change()


def show_payouts():
    menu_frame.pack_forget()
    downtime_frame.pack_forget()
    payouts_frame.pack(expand=True, fill="both")
    root.geometry("650x700")


back_button = ctk.CTkButton(top_frame, text="Back", width=80, command=show_menu)
back_button.pack(side="left", padx=(0, 10))

pat_button = ctk.CTkButton(top_frame, text="PAT", width=80, command=open_pat_window)
pat_button.pack(side="left")

# ------------------ TABBED INTERFACE (DOWNTIMES SCREEN) ------------------ #
# Window size per tab (width x height). Change these to fit each tab's content.
TAB_SIZES = {
    "Mute/Close": "400x560",
    "Downtime": "400x600",
    "Daily Cleaning": "400x600",
}


def on_tab_change():
    selected_tab = tabview.get()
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

# Bigger tab buttons with visible separators between tabs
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


def mute_tables():
    play_sound()
    tables = list(selected_tables)
    valid_tables = []
    missing_tables = []

    for t in tables:
        try:
            current_table, _ = backend.getTable(t)
        except Exception:
            current_table = -1
        if current_table == -1:
            missing_tables.append(t)
        else:
            valid_tables.append(t)

    if valid_tables:
        # Remove only the valid tables from the list
        for t in valid_tables:
            if t in selected_tables:
                selected_tables.remove(t)
        refresh_tables_display()

        message = "Hello @servicedesk, please add sticky note for following tables operating with no audio:"
        for x in valid_tables:
            message = message + " " + x + ","
        message = message[:-1] + ". Thank you!"
        print("Copied to clipboard: " + message)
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
    play_sound()
    tables = list(selected_tables)
    valid_tables = []
    missing_tables = []

    for t in tables:
        try:
            current_table, _ = backend.getTable(t)
        except Exception:
            current_table = -1
        if current_table == -1:
            missing_tables.append(t)
        else:
            valid_tables.append(t)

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
# DT Type: SOS=0, T3 request=1, Wheel re-level=2, Layout Change=3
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

ctk.CTkLabel(second_main, text="DT Type", font=ctk.CTkFont(weight="bold")).pack(anchor="center")
dt_type_var = ctk.StringVar(value=DT_TYPE_OPTIONS[0][0])
dt_type_dropdown = ctk.CTkOptionMenu(second_main, width=200, variable=dt_type_var, values=[opt[0] for opt in DT_TYPE_OPTIONS])
dt_type_dropdown.pack(pady=(5, 20), anchor="center")


def create_downtime():
    play_sound()
    table = table2_entry.get().strip()
    start_time = start_time_entry.get()
    end_time = end_time_entry.get()
    game_id = gameid_entry.get()
    if not table:
        return

    try:
        current_table, _ = backend.getTable(table)
    except Exception:
        current_table = -1

    if current_table == -1:
        show_tables_not_found_popup([table], had_success=False)
        return

    dt_type = next(v for label, v in DT_TYPE_OPTIONS if label == dt_type_var.get())
    backend.dt(table, start_time, end_time, game_id, dt_type)
    table2_entry.delete(0, "end")
    gameid_entry.delete(0, "end")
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
    play_sound()
    tables = list(selected_tables_cleaning)
    start_time = cleaning_start_time_entry.get()
    end_time = cleaning_end_time_entry.get()
    valid_tables = []
    missing_tables = []

    for t in tables:
        try:
            current_table, _ = backend.getTable(t)
        except Exception:
            current_table = -1
        if current_table == -1:
            missing_tables.append(t)
        else:
            valid_tables.append(t)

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
menu_title = ctk.CTkLabel(
    menu_frame,
    text="Ticket Factory",
    font=ctk.CTkFont(size=22, weight="bold"),
)
menu_title.pack(pady=(40, 20))

menu_subtitle = ctk.CTkLabel(
    menu_frame,
    text="Choose a module:",
    font=ctk.CTkFont(size=14),
)
menu_subtitle.pack(pady=(0, 10))

ctk.CTkButton(
    menu_frame,
    text="Payouts",
    width=220,
    height=48,
    font=ctk.CTkFont(size=16, weight="bold"),
    command=show_payouts,
).pack(pady=10)

ctk.CTkButton(
    menu_frame,
    text="Downtimes",
    width=220,
    height=48,
    font=ctk.CTkFont(size=16, weight="bold"),
    command=show_downtimes,
).pack(pady=10)


# ------------------ PAYOUTS SCREEN LAYOUT (layout only, no logic) ------------------ #
payouts_inner = ctk.CTkFrame(payouts_frame, fg_color="transparent")
payouts_inner.pack(expand=True, fill="both", padx=10, pady=10)

payouts_top = ctk.CTkFrame(payouts_inner, fg_color="transparent")
payouts_top.pack(fill="x", pady=(0, 10))

ctk.CTkLabel(
    payouts_top,
    text="Payouts",
    font=ctk.CTkFont(size=20, weight="bold"),
).pack(side="left")

ctk.CTkButton(
    payouts_top,
    text="Back",
    width=80,
    command=show_menu,
).pack(side="right")

# Left side: file selection, buttons, status, then "Before you start..." box, then Game type under that box
payouts_file_frame = ctk.CTkFrame(payouts_inner, width=350, fg_color="transparent")
payouts_file_frame.place(x=20, y=50)

ctk.CTkLabel(payouts_file_frame, text="Select xlsx file:").pack(anchor="w", padx=10, pady=2)
payouts_file_entry = ctk.CTkEntry(payouts_file_frame, width=40, state="disabled")
payouts_file_entry.pack(padx=10, pady=2, fill="x")

payouts_button_frame = ctk.CTkFrame(payouts_file_frame, fg_color="transparent")
payouts_button_frame.pack(fill="x", padx=10, pady=5)

ctk.CTkButton(
    payouts_button_frame,
    text="Browse",
    state="disabled",
    corner_radius=20,
).pack(side="left", padx=5)

ctk.CTkButton(
    payouts_button_frame,
    text="Refresh",
    state="disabled",
    corner_radius=20,
).pack(side="left", padx=5)

ctk.CTkLabel(
    payouts_inner,
    text="Status: File not selected.",
    fg_color="transparent",
).place(x=20, y=155)

# "Before you start, rename the columns..." box
payouts_instruction_frame = ctk.CTkFrame(
    payouts_inner, width=350, height=250, fg_color="#333333"
)
payouts_instruction_frame.place(x=20, y=180)

payouts_instruction_text = (
    "The columns should be detected automatically.\n"
    "If the columns are not detected automatically, \nyou can rename the columns as follows:\n\n"
    "Casino Name → casino_name\n"
    "External Player ID → extplayerid\n"
    "Screen name → screen_name\n"
    "Player Currency → currency\n"
    "Transaction IDs → transactions\n"
    "Player Stake → stake\n"
    "Player Refund → total_refund\n\n"
    "Optional:\n"
    "Player Game ID → player_game_id"
)
ctk.CTkLabel(
    payouts_instruction_frame,
    text=payouts_instruction_text,
    justify="left",
).pack(padx=10, pady=(10, 20), fill="both", expand=True)

# Game type UNDER the "Before you start..." box
payouts_format_var = ctk.StringVar(value="OLD")
payouts_game_type_frame = ctk.CTkFrame(payouts_inner, fg_color="transparent")
payouts_game_type_frame.place(x=20, y=435)
ctk.CTkLabel(payouts_game_type_frame, text="Game type").pack(anchor="w")
payouts_format_radios = ctk.CTkFrame(payouts_game_type_frame, fg_color="transparent")
payouts_format_radios.pack(anchor="w", pady=(2, 0))
ctk.CTkRadioButton(
    payouts_format_radios,
    text="Multiple games (OLD)",
    variable=payouts_format_var,
    value="OLD",
).pack(side="left", padx=(0, 10))
ctk.CTkRadioButton(
    payouts_format_radios,
    text="Single game (NEW)",
    variable=payouts_format_var,
    value="NEW",
).pack(side="left")

# Right panel: order = Table, Game time stamp, Name, Reason, Position, Related to
payouts_input_frame = ctk.CTkFrame(payouts_inner, width=250, height=400)
payouts_input_frame.grid_propagate(False)
payouts_input_frame.place(x=400, y=50)

ctk.CTkLabel(payouts_input_frame, text="Table").pack(anchor="w", padx=10, pady=2)
payouts_table_entry = ctk.CTkEntry(payouts_input_frame)
payouts_table_entry.pack(fill="x", padx=10, pady=2)

ctk.CTkLabel(payouts_input_frame, text="Game time stamp").pack(anchor="w", padx=10, pady=(5, 2))
payouts_game_timestamp_entry = ctk.CTkEntry(payouts_input_frame)
payouts_game_timestamp_entry.pack(fill="x", padx=10, pady=2)

ctk.CTkLabel(payouts_input_frame, text="Enter name:").pack(anchor="w", padx=10, pady=(5, 2))
ctk.CTkEntry(payouts_input_frame).pack(fill="x", padx=10, pady=2)

ctk.CTkLabel(payouts_input_frame, text="Reason for refund:").pack(anchor="w", padx=10, pady=(5, 2))
ctk.CTkTextbox(payouts_input_frame, height=80).pack(fill="both", padx=10, pady=5, expand=True)

ctk.CTkLabel(payouts_input_frame, text="Position").pack(anchor="w", padx=10, pady=(5, 2))
payouts_position_var = ctk.StringVar(value="Service Support Specialist")
ctk.CTkComboBox(
    payouts_input_frame,
    values=["Service Support Specialist", "Service Support Team Lead", "Custom"],
    variable=payouts_position_var,
).pack(fill="x", padx=10, pady=2)

ctk.CTkLabel(payouts_input_frame, text="Related to").pack(anchor="w", padx=10, pady=(5, 2))
payouts_related_var = ctk.StringVar(value="jira")
payouts_related_frame = ctk.CTkFrame(payouts_input_frame, fg_color="transparent")
payouts_related_frame.pack(anchor="w", padx=10, pady=(0, 2))
ctk.CTkRadioButton(
    payouts_related_frame,
    text="Jira",
    variable=payouts_related_var,
    value="jira",
).pack(side="left", padx=(0, 10))
ctk.CTkRadioButton(
    payouts_related_frame,
    text="TTS",
    variable=payouts_related_var,
    value="tts",
).pack(side="left")
payouts_related_entry = ctk.CTkEntry(payouts_input_frame, placeholder_text="Ticket ID or reference")
payouts_related_entry.pack(fill="x", padx=10, pady=(0, 5))


def payouts_continue():
    related = payouts_related_var.get()
    text = payouts_related_entry.get().strip()
    if related == "jira":
        print("ticket related to jira:", text)
    else:
        print("ticket related to TTS:", text)


# Continue button: under Game type, centered in left column (left column x=20, width=350 → center at 20 + (350-120)/2 = 135)
ctk.CTkButton(
    payouts_inner,
    text="Continue",
    corner_radius=20,
    width=120,
    height=50,
    command=payouts_continue,
).place(x=450, y=550)


# ------------------ INIT ------------------ #
update_pat_button()
tabview.set("Mute/Close")

root.mainloop()
