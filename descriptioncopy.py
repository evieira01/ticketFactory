import customtkinter as ctk
import pyperclip
import webbrowser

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

CATEGORY3_MESSAGES = {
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

SPECIAL_LINKS = {
    "When you're stressed": "https://youtu.be/ucLmtLELBP8?si=hQRn8yZxvZ2HkAZF&t=1027",
    "Table priority list": "https://wiki.evolution.com/display/SMGMT/SSS+Madrid+Daily+Checklist#f8c532dd-796e-48ee-afdd-4e49b51ca796-1756184882",
    "Refund Corrections": "https://wiki.evolution.com/pages/viewpage.action?pageId=91631535",
    "Physical Security": "https://wiki.evolution.com/pages/viewpage.action?pageId=2023760617",
    "When to inform RA": "https://wiki.evolution.com/pages/viewpage.action?pageId=85837365",
    "Table availability Rules": "https://wiki.evolution.com/display/SMGMT/TINC+-+Table+unavailability",
}

CATEGORY5_MESSAGES = {
    "Number to call all tables: 12214": "12214",
    "SSSs use #t2e-servicesupport Slack channel for reporting \nall Studio Critical Incidents when Live tables are \naffected and tag Malta SSS to cover.\n "
    "Information in live-issues channel will be posted by T2\n"
    "If needed SSS can communicate with SD/\n text updates of the issue in thread in live-issues\n under initial message posted by T2 or notification from INC bot.": "",
}

_BTN_FG = "#2e2e2e"
_BTN_HOVER = "#04d9ff"
_START_SHIFT_URLS = [
    "https://livecasino.evolutiongaming.com/backoffice/login/#/react-index?route=workstations",
    "https://helpdesk.evolutiongaming.com/user/login",
    "https://livecasino-internal.evolutiongaming.com/core-backend/react/#personal-view?dashboardId=p66fxly5xjsaoppd",
    "https://okta.evolution.com/",
    "https://mad1-dashboard.evolution.com/",
    "https://wiki.evolution.com/display/SMGMT/SSS+Madrid+Daily+Checklist#f8c532dd-796e-48ee-afdd-4e49b51ca796-1756184836",
]


def _show_temporary_message(root_window, title, message, duration=1000):
    popup = ctk.CTkToplevel(root_window)
    popup.title(title)
    popup.geometry("300x100")
    popup.configure(fg_color="#222")
    popup.transient(root_window)

    label = ctk.CTkLabel(
        popup,
        text=message,
        padx=20,
        pady=20,
        fg_color="#222",
        text_color="white",
        font=("Arial", 10),
    )
    label.pack()

    popup.update_idletasks()
    x = root_window.winfo_x() + (root_window.winfo_width() - popup.winfo_reqwidth()) // 2
    y = root_window.winfo_y() + (root_window.winfo_height() - popup.winfo_reqheight()) // 2
    popup.geometry(f"+{x}+{y}")
    popup.after(duration, popup.destroy)


def _copy_to_clipboard(root_window, message):
    pyperclip.copy(message)
    _show_temporary_message(root_window, "Miauw", "Text copied to clipboard I guess")


def _open_links():
    for url in _START_SHIFT_URLS:
        webbrowser.open_new_tab(url)


def _populate_message_buttons(parent, root_window, messages, columns=3):
    row, col = 0, 0
    for key, message in messages.items():
        button = ctk.CTkButton(
            parent,
            text=key,
            command=lambda m=message, r=root_window: _copy_to_clipboard(r, m),
            fg_color=_BTN_FG,
            hover_color=_BTN_HOVER,
            text_color="white",
            font=("Arial", 11, "bold"),
        )
        button.grid(row=row, column=col, padx=5, pady=5, sticky="nsew")
        col += 1
        if col >= columns:
            col = 0
            row += 1
    for i in range(columns):
        parent.grid_columnconfigure(i, weight=1)


def _populate_link_buttons(parent, links, columns=3):
    row, col = 0, 0
    for label, url in links.items():
        button = ctk.CTkButton(
            parent,
            text=label,
            command=lambda u=url: webbrowser.open_new_tab(u),
            fg_color=_BTN_FG,
            hover_color=_BTN_HOVER,
            text_color="white",
            font=("Arial", 11, "bold"),
        )
        button.grid(row=row, column=col, padx=5, pady=5, sticky="nsew")
        col += 1
        if col >= columns:
            col = 0
            row += 1
    for i in range(columns):
        parent.grid_columnconfigure(i, weight=1)


def build_description_copy_ui(parent, root_window=None):
    """Build the Description copy tabbed UI inside parent (for Ticket Factory or standalone)."""
    if root_window is None:
        root_window = parent.winfo_toplevel()

    outer = ctk.CTkFrame(parent, fg_color="transparent")
    outer.pack(expand=True, fill="both")

    top_frame = ctk.CTkFrame(outer, fg_color="transparent")
    top_frame.pack(fill="x", pady=(0, 8))
    ctk.CTkButton(
        top_frame,
        text="Start Shift Links",
        command=_open_links,
        fg_color=_BTN_FG,
        hover_color=_BTN_HOVER,
        text_color="white",
        font=("Arial", 11, "bold"),
    ).pack(anchor="center")

    tabview = ctk.CTkTabview(outer)
    tabview.pack(expand=True, fill="both")

    _populate_message_buttons(tabview.add("Incident"), root_window, CATEGORY1_MESSAGES)
    _populate_message_buttons(tabview.add("Shuffle issues"), root_window, CATEGORY2_MESSAGES)
    _populate_message_buttons(tabview.add("JIRA & CS messages"), root_window, CATEGORY3_MESSAGES)
    _populate_link_buttons(tabview.add("Special Links"), SPECIAL_LINKS)
    _populate_message_buttons(tabview.add("Critical Incident"), root_window, CATEGORY5_MESSAGES, columns=2)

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
