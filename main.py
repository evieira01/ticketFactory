import tkinter as tk
from datetime import datetime
import backend

# ------------------ MAIN WINDOW ------------------ #
root = tk.Tk()
root.title("Ticket Factory")
root.geometry("350x400")
root.resizable(False, False)

# ------------------ NAVBAR ------------------ #
navbar = tk.Frame(root, bg="#333")
navbar.pack(fill="x")

# Container that holds all screens
container = tk.Frame(root)
container.pack(expand=True, fill="both")

# Dictionary to store screens
screens = {}

def show_screen(name):
    screen = screens[name]
    screen.tkraise()

# ------------------ SCREEN 1 ------------------ #
screen1 = tk.Frame(container)
screens["main"] = screen1
screen1.grid(row=0, column=0, sticky="nsew")

# ---------- PAT BUTTON ---------- #
def open_pat_window():
    pat_window = tk.Toplevel(root)
    pat_window.title("PAT Settings")
    pat_window.geometry("300x150")
    tk.Label(pat_window, text="PAT Settings", font=("Arial", 12, "bold")).pack(pady=10)
    tk.Label(pat_window, text="Enter PAT:").pack()
    pat_entry = tk.Entry(pat_window, width=30, show="*")
    pat_entry.pack(pady=5)

    if backend.getPAT() != None:
        pat_entry.insert(0, backend.getPAT())

    def save_pat():
        new_pat = pat_entry.get().strip()
        backend.setPAT(new_pat)
        updateBtn()
        pat_window.destroy()

    tk.Button(pat_window, text="Save", command=save_pat).pack(pady=5)

top_frame = tk.Frame(screen1)
top_frame.pack(fill="x", pady=10)

pat_button = tk.Button(top_frame, text="PAT", width=10, command=open_pat_window)
pat_button.pack()

# -------- Tables Input -------- #
main_frame = tk.Frame(screen1)
main_frame.pack(expand=True, fill="both", padx=20, pady=10)

tk.Label(main_frame, text="Enter Table Number", font=("Arial", 11, "bold")).pack()
table_entry = tk.Entry(main_frame, width=15, justify="center")
table_entry.pack(pady=(5, 10))

tk.Label(main_frame, text="Selected Tables:", font=("Arial", 11, "bold")).pack(anchor="w")
selected_listbox = tk.Listbox(main_frame, height=5)
selected_listbox.pack(fill="x", pady=(0, 10))

def add_table(event=None):
    table_number = table_entry.get().strip()
    if table_number:
        selected_listbox.insert(tk.END, table_number)
        table_entry.delete(0, tk.END)

table_entry.bind("<Return>", add_table)

def remove_table(event):
    index = selected_listbox.curselection()
    if index:
        selected_listbox.delete(index[0])

selected_listbox.bind("<Double-Button-1>", remove_table)

tk.Label(main_frame, text="Muted/closed time (YYYY-MM-DD HH:MM)", font=("Arial", 11, "bold")).pack(pady=(10, 5))
datetime_entry = tk.Entry(main_frame, width=25, justify="center")
datetime_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
datetime_entry.pack(pady=(0, 20))

buttons_frame = tk.Frame(main_frame)
buttons_frame.pack()

def muteTables():
    tables = list(selected_listbox.get(0, tk.END))
    selected_listbox.delete(0, tk.END)
    backend.mute(tables, datetime_entry.get())

def closeTables():
    tables = list(selected_listbox.get(0, tk.END))
    selected_listbox.delete(0, tk.END)
    backend.close(tables, datetime_entry.get())

tk.Button(buttons_frame, text="Mute", width=12, command=muteTables).grid(row=0, column=0, padx=10)
tk.Button(buttons_frame, text="Close", width=12, command=closeTables).grid(row=0, column=1, padx=10)

def updateBtn():
    if backend.patDefined():
        pat_button.config(bg="green", fg="black")
    else:
        pat_button.config(bg="red", fg="black")

updateBtn()


# ------------------ SCREEN 2 ------------------ #
screen2 = tk.Frame(container)
screens["second"] = screen2
screen2.grid(row=0, column=0, sticky="nsew")

second_main = tk.Frame(screen2)
second_main.pack(expand=True, fill="both", padx=20, pady=20)

# -------- Table Number -------- #
tk.Label(second_main, text="Table Number", font=("Arial", 11, "bold")).pack()
table2_entry = tk.Entry(second_main, width=15, justify="center")
table2_entry.pack(pady=(5, 15))

# -------- Start Time -------- #
tk.Label(second_main, text="Start Time (YYYY-MM-DD HH:MM)", font=("Arial", 11, "bold")).pack()
start_time_entry = tk.Entry(second_main, width=25, justify="center")
start_time_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
start_time_entry.pack(pady=(5, 15))

# -------- End Time -------- #
tk.Label(second_main, text="End Time (YYYY-MM-DD HH:MM)", font=("Arial", 11, "bold")).pack()
end_time_entry = tk.Entry(second_main, width=25, justify="center")
end_time_entry.insert(0, datetime.now().strftime("%Y-%m-%d %H:%M"))
end_time_entry.pack(pady=(5, 15))

# -------- Game ID -------- #
tk.Label(second_main, text="Game ID", font=("Arial", 11, "bold")).pack()
gameid_entry = tk.Entry(second_main, width=20, justify="center")
gameid_entry.pack(pady=(5, 20))

# -------- Create Button -------- #
def create_downtime():
    table = table2_entry.get()
    start_time = start_time_entry.get()
    end_time = end_time_entry.get()
    game_id = gameid_entry.get()
    backend.sos(table, start_time, end_time, game_id)

tk.Button(second_main, text="Create SOS", width=15, command=create_downtime).pack()

# ------------------ NAVBAR BUTTONS ------------------ #
tk.Button(navbar, text="Mute/Close", bg="#555", fg="white",
          command=lambda: show_screen("main")).pack(side="left", padx=5, pady=5)

tk.Button(navbar, text="SOS", bg="#555", fg="white",
          command=lambda: show_screen("second")).pack(side="left", padx=5, pady=5)

# Show first screen by default
show_screen("main")

root.mainloop()