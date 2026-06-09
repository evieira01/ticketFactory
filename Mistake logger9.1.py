import customtkinter as ctk
import pyperclip
import webbrowser

# Function to open a specific link
def open_specific_link(url):
    webbrowser.open_new_tab(url)

# Function to copy text to clipboard
def copy_to_clipboard(message):
    pyperclip.copy(message)
    show_temporary_message("Miauw", "Text copied to clipboard I guess")

# Function to show a temporary message
def show_temporary_message(title, message, duration=1000):
    popup = ctk.CTkToplevel()
    popup.title(title)
    popup.geometry("300x100")
    popup.configure(fg_color='#222')

    # Center the popup on the screen
    popup.update_idletasks()
    width = popup.winfo_width()
    height = popup.winfo_height()
    x = (popup.winfo_screenwidth() // 2) - (width // 2)
    y = (popup.winfo_screenheight() // 2) - (height // 2)
    popup.geometry(f"{width}x{height}+{x}+{y}")

    label = ctk.CTkLabel(popup, text=message, padx=20, pady=20, fg_color='#222', text_color='white', font=('Arial', 10))
    label.pack()

    popup.after(duration, popup.destroy)

# Function to open a series of links
def open_links():
    urls = [
        "https://livecasino.evolutiongaming.com/backoffice/login/#/react-index?route=workstations",
        "https://helpdesk.evolutiongaming.com/user/login",
        "https://livecasino-internal.evolutiongaming.com/core-backend/react/#personal-view?dashboardId=p66fxly5xjsaoppd",
        "https://okta.evolution.com/",
        "https://mad1-dashboard.evolution.com/",
        "https://wiki.evolution.com/display/SMGMT/SSS+Madrid+Daily+Checklist#f8c532dd-796e-48ee-afdd-4e49b51ca796-1756184836",
    ]
    for url in urls:
        webbrowser.open_new_tab(url)

# Create main window
ctk.set_appearance_mode("dark")
root = ctk.CTk()
root.title("😼Mistake Logger © by Dennis Munneke😼")
root.geometry("700x500")
root.resizable(True, True)

# Custom Title Bar
title_bar = ctk.CTkFrame(root, fg_color='#333')
title_bar.pack(fill='x')

title_label = ctk.CTkLabel(title_bar, text="😼😼Mistake Logger © by Dennis Munneke 😼😼", text_color='white', font=('Arial', 14, 'bold'))
title_label.pack(expand=True, fill='x', pady=5)

# Create a frame for the specific button
top_frame = ctk.CTkFrame(root, fg_color='#1e1e1e')
top_frame.pack(pady=10, fill='x')

# Add the specific button
startshift_button = ctk.CTkButton(top_frame, text="Start Shift Links", command=open_links, fg_color='#2e2e2e', text_color='white', font=('Arial', 11, 'bold'))
startshift_button.pack(pady=5)

# Create a notebook with the new style
notebook = ctk.CTkNotebook(root)
notebook.pack(padx=20, pady=5, expand=True, fill='both')

# Create frames for each category
category1_frame = ctk.CTkFrame(notebook, fg_color='#2e2e2e')
category2_frame = ctk.CTkFrame(notebook, fg_color='#2e2e2e')
category3_frame = ctk.CTkFrame(notebook, fg_color='#2e2e2e')
category4_frame = ctk.CTkFrame(notebook, fg_color='#2e2e2e')
category5_frame = ctk.CTkFrame(notebook, fg_color='#2e2e2e')

# Add your frames to the notebook as before
notebook.add(category1_frame, text='Incident')
notebook.add(category2_frame, text='Shuffle issues')
notebook.add(category3_frame, text='JIRA & CS messages')
notebook.add(category4_frame, text='Special Links')
notebook.add(category5_frame, text='Critical Incident')

# Example messages for each category
category1_messages = {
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

category2_messages = {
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

category3_messages = {
    "Ball Launch Fail": "First spin was not successful. Next attempt was valid.",
    "Top Sensor Pachinko": "Top sensor did not trigger resulting in game locked. SSS entered top and landing zone manually.",
    "1201 Automode": "Hello @servicedesk, could you please enable the sticky note 'Caros Jogadores, esta mesa está agora em Modo Automático, desejamos-vos muita diversão a jogar' on Roleta Relâmpago Ouro (1201) from now until further notice? Thank you!",
    "1204 Automode": "Hello @servicedesk, could you please enable the sticky note containing 'Beste Spelers, deze tafel is nu op Automatische Modus, wij wensen u alvast veel speelplezier.' on BetCity NL Lightning Roulette (1204) starting from now until further notice? Thank you!",
    "1205 Automode": "Hello @servicedesk, could you please enable the sticky note containing 'Beste Spelers, deze tafel is nu op Automatische Modus, wij wensen u alvast veel speelplezier.' on 711 Nederlandse Lightning Roulette (1205) starting from now until further notice? Thank you!",
    "1206 Automode": "Hello @servicedesk, could you please enable the sticky note 'Caros Jogadores, esta mesa está agora em Modo Automático, desejamos-vos muita diversão a jogar' on Roleta Relâmpago (1206) from now until further notice? Thank you!",
    "Unshuffled Refunds": "The cards were not shuffled properly prior to dealing, therefore this game cannot be considered valid. ",
    "Game Stalled JIRA": "GP exceeds shuffle time limit of 3 minutes. Issue found due to Game Stalled signal.",
    "CTT JIRA": "Please remind GP to not constantly speak between tables.",
    "Layout Change": "T3 Requested to stop table for Layout change",
    "Table Cleaning": "ES requested to stop table for cleaning.",
}

# Special links for category 4
special_links = {
    "When you're stressed": "https://youtu.be/ucLmtLELBP8?si=hQRn8yZxvZ2HkAZF&t=1027",
    "Table priority list": "https://wiki.evolution.com/display/SMGMT/SSS+Madrid+Daily+Checklist#f8c532dd-796e-48ee-afdd-4e49b51ca796-1756184882",
    "Refund Corrections": "https://wiki.evolution.com/pages/viewpage.action?pageId=91631535",
    "Physical Security": "https://wiki.evolution.com/pages/viewpage.action?pageId=2023760617",
    "When to inform RA": "https://wiki.evolution.com/pages/viewpage.action?pageId=85837365",
    "Table availability Rules": "https://wiki.evolution.com/display/SMGMT/TINC+-+Table+unavailability",
    # Add more links as needed
}

category5_messages = {
    "Number to call all tables: 12214": "12214",
    "SSSs use #t2e-servicesupport Slack channel for reporting \nall Studio Critical Incidents when Live tables are \naffected and tag Malta SSS to cover.\n "
    "Information in live-issues channel will be posted by T2\n"
    "If needed SSS can communicate with SD/\n text updates of the issue in thread in live-issues\n under initial message posted by T2 or notification from INC bot.": "",
}

# Function to handle button hover
def on_button_hover(event):
    event.widget.configure(fg_color='#04d9ff', text_color='white')

def on_button_leave(event):
    event.widget.configure(fg_color='#2e2e2e', text_color='white')

# Add buttons to the first category
columns = 3
row, col = 0, 0

for key, message in category1_messages.items():
    button = ctk.CTkButton(category1_frame, text=key, command=lambda m=message: copy_to_clipboard(m), fg_color='#2e2e2e', text_color='white', font=('Arial', 11, 'bold'))
    button.grid(row=row, column=col, padx=5, pady=5, sticky='nsew')
    button.bind("<Enter>", on_button_hover)
    button.bind("<Leave>", on_button_leave)
    col += 1
    if col >= columns:
        col = 0
        row += 1

# Add buttons to the second category
columns = 3
row, col = 0, 0

for key, message in category2_messages.items():
    button = ctk.CTkButton(category2_frame, text=key, command=lambda m=message: copy_to_clipboard(m), fg_color='#2e2e2e', text_color='white', font=('Arial', 11, 'bold'))
    button.grid(row=row, column=col, padx=5, pady=5, sticky='nsew')
    button.bind("<Enter>", on_button_hover)
    button.bind("<Leave>", on_button_leave)
    col += 1
    if col >= columns:
        col = 0
        row += 1

# Add buttons to the third category
columns = 3
row, col = 0, 0

for key, message in category3_messages.items():
    button = ctk.CTkButton(category3_frame, text=key, command=lambda m=message: copy_to_clipboard(m), fg_color='#2e2e2e', text_color='white', font=('Arial', 11, 'bold'))
    button.grid(row=row, column=col, padx=5, pady=5, sticky='nsew')
    button.bind("<Enter>", on_button_hover)
    button.bind("<Leave>", on_button_leave)
    col += 1
    if col >= columns:
        col = 0
        row += 1

columns = 3
row, col = 0, 0

# Add buttons for links in category 3
for label, url in special_links.items():
    button = ctk.CTkButton(category4_frame, text=label, command=lambda u=url: open_specific_link(u), fg_color='#2e2e2e', text_color='white', font=('Arial', 11, 'bold'))
    button.grid(row=row, column=col, padx=5, pady=5, sticky='nsew')
    button.bind("<Enter>", on_button_hover)
    button.bind("<Leave>", on_button_leave)
    col += 1
    if col >= columns:
        col = 0
        row += 1
columns = 3
row, col = 0, 0

for key, message in category5_messages.items():
    button = ctk.CTkButton(category5_frame, text=key, command=lambda m=message: copy_to_clipboard(m), fg_color='#2e2e2e', text_color='white', font=('Arial', 11, 'bold'))
    button.grid(row=row, column=col, padx=5, pady=5, sticky='nsew')
    button.bind("<Enter>", on_button_hover)
    button.bind("<Leave>", on_button_leave)
    col += 1
    if col >= columns:
        col = 0
        row += 1

columns = 2
row, col = 0, 0

# Make the grid cells expand with the window
for i in range(columns):
    category1_frame.grid_columnconfigure(i, weight=1)
    category2_frame.grid_columnconfigure(i, weight=1)
    category3_frame.grid_columnconfigure(i, weight=1)
    category4_frame.grid_columnconfigure(i, weight=1)
    category5_frame.grid_columnconfigure(i, weight=1)

# Start GUI
root.mainloop()
