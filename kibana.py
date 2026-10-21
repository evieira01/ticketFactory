import logging
import webbrowser
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import customtkinter as ctk
from tkinter import messagebox

import backend

logger = logging.getLogger(__name__)

SIZE_OPEN_CLOSE = "400x720"
SIZE_CARD_SEARCH = "400x860"

_UTC_FMT = "%Y-%m-%d %H:%M:%S UTC"
_END_TIME_MUTED = ("gray50", "gray55")
_END_TIME_FG_MUTED = ("gray82", "gray28")

_DISCOVER_INDEX = "c138f4e0-4b35-11ef-aec4-ef2b88a0b702"
_DISCOVER_BASE = "https://kibana.evo-games.com/_dashboards/app/data-explorer/discover/"

_OPEN_CLOSE_EVENTS = (
    ("DEALER_KICKOUT_RECEIVED", "dealer was logged out", True),
    ("DEALER_INVALIDATED", "dealer was invalidated", False),
    ("DEALER_GAME_STARTED", "game started (automatically)", False),
    ("DEALER_LOADED", "dealer was loaded", True),
    ("DEALER_CHANGE_DEALER_MANUAL", "dealer logged in", False),
)

_CARD_BTN_OFF = ("gray75", "gray30")
_CARD_BTN_OFF_HOVER = ("gray65", "gray40")
_CARD_BTN_ON = ("#3B8ED0", "#1F6AA5")
_CARD_BTN_ON_HOVER = ("#36719F", "#144870")
_CARD_RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
_CARD_SUITS = [
    ("♠", "S", ("gray20", "gray90")),
    ("♥", "H", ("#c62828", "#ef5350")),
    ("♦", "D", ("#c62828", "#ef5350")),
    ("♣", "C", ("gray20", "gray90")),
]
_CARD_SUIT_TEXT_COLORS = {value: color for _, value, color in _CARD_SUITS}
_CARD_DECKS = [str(n) for n in range(1, 9)]

_BACCARAT_LETTER_TABLE = {
    "1": {"H": "A", "S": "B", "D": "C", "C": "D"},
    "2": {"H": "E", "S": "F", "D": "G", "C": "H"},
    "3": {"H": "J", "S": "K", "D": "M", "C": "N"},
    "4": {"H": "O", "S": "P", "D": "Q", "C": "R"},
    "5": {"H": "a", "S": "b", "D": "c", "C": "d"},
    "6": {"H": "e", "S": "f", "D": "g", "C": "h"},
    "7": {"H": "j", "S": "k", "D": "m", "C": "n"},
    "8": {"H": "o", "S": "p", "D": "q", "C": "r"},
}


def _utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime(_UTC_FMT)


def _ui_utc_to_iso(utc_str: str) -> str:
    dt = datetime.strptime(utc_str.strip(), _UTC_FMT)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _build_discover_url(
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
        f"metadata:(indexPattern:{_DISCOVER_INDEX},view:discover))"
    )
    kql_encoded = kql.replace(" ", "%20").replace('"', "%22")
    _q = f"(filters:!(),query:(language:kuery,query:'{kql_encoded}'))"
    return f"{_DISCOVER_BASE}#?_g={_g}&_a={_a}&_q={_q}"


def _build_open_close_kql(table_id: str, event_types: list[str]) -> str:
    if len(event_types) == 1:
        return f"table_id:{table_id} AND event_type: {event_types[0]}"
    joined = " OR ".join(f"event_type: {ev}" for ev in event_types)
    return f"table_id:{table_id} AND ({joined})"


def _blackjack_rank_code(rank: str) -> str:
    if rank == "A":
        return "1"
    if rank == "10":
        return "0"
    return rank


def _build_blackjack_card_code(rank: str, suit: str, deck: str) -> str:
    return f"{_blackjack_rank_code(rank)}{suit}{deck}"


def _build_baccarat_card_code(rank: str, suit: str, deck: str) -> str | None:
    if rank in ("J", "Q", "K"):
        return None
    letter = _BACCARAT_LETTER_TABLE.get(deck, {}).get(suit)
    if not letter:
        return None
    return f"{_blackjack_rank_code(rank)}{letter}"


def _is_baccarat_style(game_type: str) -> bool:
    """Baccarat and TC/DT share cardId-based search (vs Blackjack cardCode)."""
    return game_type in ("Baccarat", "TC/DT")


def _build_card_search_kql(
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


def _build_card_search_url(
    search_by: str,
    id_value: str,
    game_type: str,
    start_iso: str,
    end_is_now: bool,
    end_iso: str | None,
    card_code: str | None = None,
) -> str:
    kql = _build_card_search_kql(search_by, id_value, game_type, card_code)
    columns = (
        "event_type,attributes.cardId"
        if _is_baccarat_style(game_type)
        else "event_type,attributes.cardCode"
    )
    return _build_discover_url(
        start_iso,
        end_is_now,
        end_iso,
        kql,
        columns=columns,
    )


def build_kibana_ui(parent, root_window, on_back=None):
    """Build the Kibana Filters UI inside parent. Returns helper with apply_geometry()."""
    outer = ctk.CTkFrame(parent, fg_color="transparent")
    outer.pack(expand=True, fill="both", padx=20, pady=10)

    top = ctk.CTkFrame(outer, fg_color="transparent")
    top.pack(fill="x", pady=(0, 8))
    ctk.CTkLabel(top, text="Kibana Filters", font=ctk.CTkFont(size=20, weight="bold")).pack(
        side="left"
    )
    if on_back is not None:
        ctk.CTkButton(top, text="Back", width=80, command=on_back).pack(side="right")

    time_frame = ctk.CTkFrame(outer, fg_color="transparent")
    time_frame.pack(fill="x", pady=(0, 8))

    def _utc_start_default() -> str:
        return (datetime.now(timezone.utc) - timedelta(hours=1)).strftime(_UTC_FMT)

    def _make_refresh_btn(parent, command):
        return ctk.CTkButton(
            parent,
            text="↻",
            width=32,
            height=28,
            fg_color="#1f6aa5",
            hover_color="#144870",
            font=ctk.CTkFont(size=16, weight="bold"),
            command=command,
        )

    ctk.CTkLabel(
        time_frame,
        text="Start time (UTC)",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="w", pady=(0, 2))
    start_row = ctk.CTkFrame(time_frame, fg_color="transparent")
    start_row.pack(fill="x", pady=(0, 8))
    start_time_entry = ctk.CTkEntry(
        start_row,
        placeholder_text="YYYY-MM-DD HH:MM:SS UTC",
    )
    start_time_entry.pack(side="left", fill="x", expand=True)
    start_time_entry.insert(0, _utc_start_default())

    def _reset_start_time():
        start_time_entry.delete(0, "end")
        start_time_entry.insert(0, _utc_start_default())

    _make_refresh_btn(start_row, _reset_start_time).pack(side="left", padx=(6, 0))

    end_time_label = ctk.CTkLabel(
        time_frame,
        text="End time (UTC)",
        font=ctk.CTkFont(weight="bold"),
    )
    end_time_label.pack(anchor="w", pady=(0, 2))
    end_mode_row = ctk.CTkFrame(time_frame, fg_color="transparent")
    end_mode_row.pack(fill="x", pady=(0, 4))
    end_mode_var = ctk.StringVar(value="NOW")
    ctk.CTkSegmentedButton(
        end_mode_row,
        values=["NOW", "Custom"],
        variable=end_mode_var,
        width=160,
    ).pack(side="left")
    end_row = ctk.CTkFrame(time_frame, fg_color="transparent")
    end_row.pack(fill="x")
    end_time_entry = ctk.CTkEntry(
        end_row,
        placeholder_text="YYYY-MM-DD HH:MM:SS UTC",
    )
    end_time_entry.pack(side="left", fill="x", expand=True)

    def on_end_mode_change(*_):
        if end_mode_var.get() == "NOW":
            end_time_entry.configure(
                state="disabled",
                text_color=_END_TIME_MUTED,
                fg_color=_END_TIME_FG_MUTED,
            )
            end_time_entry.delete(0, "end")
            end_time_label.configure(text_color=_END_TIME_MUTED)
        else:
            end_time_entry.configure(
                state="normal",
                text_color=start_time_entry.cget("text_color"),
                fg_color=start_time_entry.cget("fg_color"),
            )
            end_time_label.configure(text_color=("gray10", "gray90"))
            if not end_time_entry.get().strip():
                end_time_entry.insert(0, _utc_now_str())

    def _reset_end_time():
        # Match open default: current UTC, and use Custom so the field is editable
        end_mode_var.set("Custom")
        end_time_entry.configure(state="normal")
        end_time_entry.delete(0, "end")
        end_time_entry.insert(0, _utc_now_str())

    _make_refresh_btn(end_row, _reset_end_time).pack(side="left", padx=(6, 0))

    def parse_time_range():
        try:
            start_iso = _ui_utc_to_iso(start_time_entry.get())
        except ValueError:
            return None, None, None, f"Invalid start time. Use: {_UTC_FMT}"

        end_is_now = end_mode_var.get() == "NOW"
        end_iso = None
        if not end_is_now:
            try:
                end_iso = _ui_utc_to_iso(end_time_entry.get())
            except ValueError:
                return None, None, None, f"Invalid end time. Use: {_UTC_FMT}"
        return start_iso, end_is_now, end_iso, None

    end_mode_var.trace_add("write", on_end_mode_change)
    on_end_mode_change()

    tabview_ref = {}

    def apply_geometry(tab_name=None):
        tv = tabview_ref.get("tv")
        name = tab_name if tab_name is not None else (tv.get() if tv is not None else "Open/Close")
        if name == "Card Search":
            root_window.geometry(SIZE_CARD_SEARCH)
        else:
            root_window.geometry(SIZE_OPEN_CLOSE)

    tabview = ctk.CTkTabview(
        outer,
        width=360,
        border_width=1,
        border_color=("gray70", "gray30"),
        command=apply_geometry,
    )
    tabview_ref["tv"] = tabview
    tabview.pack(expand=True, fill="both", pady=(5, 10))

    tab_open_close = tabview.add("Open/Close")
    tab_card_search = tabview.add("Card Search")
    tabview.set("Open/Close")

    tabview._segmented_button.configure(
        height=42,
        font=ctk.CTkFont(size=14, weight="bold"),
        border_width=4,
    )

    # ---- Open/Close tab ----
    open_close_frame = ctk.CTkFrame(tab_open_close, fg_color="transparent")
    open_close_frame.pack(expand=True, fill="both", padx=10, pady=10)

    ctk.CTkLabel(
        open_close_frame,
        text="Table number",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="center", pady=(10, 4))
    open_close_table_entry = ctk.CTkEntry(open_close_frame, width=200, placeholder_text="")
    open_close_table_entry.pack(pady=(0, 8), anchor="center")

    ctk.CTkLabel(
        open_close_frame,
        text="Event types",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="w", padx=8, pady=(4, 4))

    open_close_event_vars = []
    for event_name, _explanation, default_on in _OPEN_CLOSE_EVENTS:
        var = ctk.BooleanVar(value=default_on)
        open_close_event_vars.append((event_name, var))
        ctk.CTkCheckBox(
            open_close_frame,
            text=event_name,
            variable=var,
        ).pack(anchor="w", padx=12, pady=2)

    def open_close_search():
        table_num = open_close_table_entry.get().strip()
        if not table_num:
            messagebox.showerror("Kibana", "Enter a table number.")
            return

        event_types = [
            event_name for event_name, var in open_close_event_vars if var.get()
        ]
        if not event_types:
            messagebox.showerror("Kibana", "Select at least one event type.")
            return

        table_id = backend.getTableInsightId(table_num)
        if not table_id:
            messagebox.showerror(
                "Kibana",
                f"Table {table_num} not found in tables.csv, or it has no ID.\n"
                "Select locations and run Update on the main menu first.",
            )
            return

        start_iso, end_is_now, end_iso, time_err = parse_time_range()
        if time_err:
            messagebox.showerror("Kibana", time_err)
            return

        kql = _build_open_close_kql(table_id, event_types)
        url = _build_discover_url(start_iso, end_is_now, end_iso, kql)
        logger.info(
            "Opening Kibana Open/Close discover for table %s (id=%s) events=%s",
            table_num,
            table_id,
            ",".join(event_types),
        )
        webbrowser.open_new_tab(url)

    ctk.CTkButton(
        open_close_frame,
        text="Search",
        width=200,
        height=45,
        font=ctk.CTkFont(size=15, weight="bold"),
        command=open_close_search,
    ).pack(anchor="center", pady=(12, 8))

    ctk.CTkLabel(
        open_close_frame,
        text="\n".join(
            f"{event_name} - {explanation}"
            for event_name, explanation, _default_on in _OPEN_CLOSE_EVENTS
        ),
        font=ctk.CTkFont(size=11),
        text_color=("gray40", "gray60"),
        justify="left",
        anchor="w",
        wraplength=360,
    ).pack(anchor="w", padx=8, pady=(0, 4), fill="x")

    # ---- Card Search tab ----
    card_search_scroll = ctk.CTkScrollableFrame(tab_card_search, fg_color="transparent")
    card_search_scroll.pack(expand=True, fill="both", padx=6, pady=6)

    ctk.CTkLabel(
        card_search_scroll,
        text="Game type",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="center", pady=(4, 6))

    game_type_var = ctk.StringVar(value="Blackjack")
    ctk.CTkSegmentedButton(
        card_search_scroll,
        values=["Blackjack", "Baccarat", "TC/DT"],
        variable=game_type_var,
        width=320,
    ).pack(anchor="center", pady=(0, 8))

    card_mode_var = ctk.StringVar(value="All cards")
    ctk.CTkLabel(
        card_search_scroll,
        text="Cards",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="center", pady=(0, 6))
    ctk.CTkSegmentedButton(
        card_search_scroll,
        values=["All cards", "Custom"],
        variable=card_mode_var,
        width=280,
    ).pack(anchor="center", pady=(0, 8))

    baccarat_note_frame = ctk.CTkFrame(card_search_scroll, fg_color="transparent")
    ctk.CTkLabel(
        baccarat_note_frame,
        text=(
            "Currently you cannot search for a custom card in Baccarat/TC/DT, however "
            "the program will tell you what to look for."
        ),
        font=ctk.CTkFont(size=12),
        text_color=("#c0392b", "#e74c3c"),
        wraplength=280,
        justify="center",
        anchor="center",
    ).pack(fill="x", padx=2, pady=2)

    card_custom_frame = ctk.CTkFrame(card_search_scroll, fg_color="transparent")

    card_rank_var = ctk.StringVar(value="")
    card_suit_var = ctk.StringVar(value="")
    card_deck_var = ctk.StringVar(value="")
    card_toggle_buttons = {
        "rank": [],
        "suit": [],
        "deck": [],
    }

    def card_refresh_group(group: str):
        current = {
            "rank": card_rank_var,
            "suit": card_suit_var,
            "deck": card_deck_var,
        }[group].get()
        for btn, value in card_toggle_buttons[group]:
            if value == current:
                btn.configure(fg_color=_CARD_BTN_ON, hover_color=_CARD_BTN_ON_HOVER)
            else:
                btn.configure(fg_color=_CARD_BTN_OFF, hover_color=_CARD_BTN_OFF_HOVER)
            if group == "suit":
                btn.configure(
                    text_color=_CARD_SUIT_TEXT_COLORS.get(value, ("gray10", "gray90"))
                )

    def card_select(group: str, value: str):
        {"rank": card_rank_var, "suit": card_suit_var, "deck": card_deck_var}[group].set(
            value
        )
        card_refresh_group(group)

    def card_add_button_row(
        parent_frame,
        group: str,
        options: list,
        btn_width: int = 34,
        font_size: int = 13,
        centered: bool = False,
        text_color=None,
    ):
        row = ctk.CTkFrame(parent_frame, fg_color="transparent")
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
                font=ctk.CTkFont(
                    size=font_size, weight="bold" if group == "suit" else "normal"
                ),
                fg_color=_CARD_BTN_OFF,
                hover_color=_CARD_BTN_OFF_HOVER,
                text_color=opt_text_color,
                command=lambda g=group, v=value: card_select(g, v),
            )
            btn.pack(side="left", padx=2, pady=2)
            card_toggle_buttons[group].append((btn, value))

    ctk.CTkLabel(
        card_custom_frame,
        text="Rank",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="w", pady=(0, 2))
    card_toggle_buttons["rank"].clear()
    card_add_button_row(card_custom_frame, "rank", _CARD_RANKS[:7], btn_width=36)
    card_add_button_row(card_custom_frame, "rank", _CARD_RANKS[7:], btn_width=36)

    ctk.CTkLabel(
        card_custom_frame,
        text="Suit",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="center", pady=(6, 2))
    card_toggle_buttons["suit"].clear()
    card_add_button_row(
        card_custom_frame,
        "suit",
        _CARD_SUITS,
        btn_width=48,
        font_size=20,
        centered=True,
    )

    ctk.CTkLabel(
        card_custom_frame,
        text="Deck",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="w", pady=(6, 2))
    card_toggle_buttons["deck"].clear()
    card_add_button_row(card_custom_frame, "deck", _CARD_DECKS, btn_width=34)

    search_by_label = ctk.CTkLabel(
        card_search_scroll,
        text="Search by",
        font=ctk.CTkFont(weight="bold"),
    )
    search_by_label.pack(anchor="center", pady=(0, 6))
    search_by_var = ctk.StringVar(value="Table")
    ctk.CTkSegmentedButton(
        card_search_scroll,
        values=["Table", "Game ID"],
        variable=search_by_var,
        width=280,
    ).pack(anchor="center", pady=(0, 8))

    card_table_frame = ctk.CTkFrame(card_search_scroll, fg_color="transparent")
    ctk.CTkLabel(
        card_table_frame,
        text="Table number",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="center", pady=(0, 4))
    card_table_entry = ctk.CTkEntry(card_table_frame, width=200, placeholder_text="")
    card_table_entry.pack(anchor="center")

    card_game_id_frame = ctk.CTkFrame(card_search_scroll, fg_color="transparent")
    ctk.CTkLabel(
        card_game_id_frame,
        text="Game ID",
        font=ctk.CTkFont(weight="bold"),
    ).pack(anchor="center", pady=(0, 4))
    card_game_id_entry = ctk.CTkEntry(card_game_id_frame, width=200, placeholder_text="")
    card_game_id_entry.pack(anchor="center")

    def validate_custom_card_selection() -> tuple[str, str, str] | None:
        missing = []
        rank = card_rank_var.get().strip()
        suit = card_suit_var.get().strip()
        deck = card_deck_var.get().strip()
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
                messagebox.showerror(
                    "Kibana", f"Please select {' and '.join(missing)}."
                )
            return None
        return rank, suit, deck

    def card_search():
        game_type = game_type_var.get()
        card_code = None
        baccarat_custom_card_id = None
        if card_mode_var.get() == "Custom":
            selection = validate_custom_card_selection()
            if selection is None:
                return
            rank, suit, deck = selection
            if game_type == "Blackjack":
                card_code = _build_blackjack_card_code(rank, suit, deck)
            else:
                baccarat_custom_card_id = _build_baccarat_card_code(rank, suit, deck)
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

        search_by = search_by_var.get()
        if search_by == "Table":
            table_num = card_table_entry.get().strip()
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
            id_value = card_game_id_entry.get().strip()
            if not id_value:
                messagebox.showerror("Kibana", "Enter a game ID.")
                return

        start_iso, end_is_now, end_iso, time_err = parse_time_range()
        if time_err:
            messagebox.showerror("Kibana", time_err)
            return

        url = _build_card_search_url(
            search_by,
            id_value,
            game_type,
            start_iso,
            end_is_now,
            end_iso,
            card_code=card_code,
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
            messagebox.showinfo(
                "Kibana", f"Search for: attributes.cardId: {baccarat_custom_card_id}"
            )

    card_search_btn = ctk.CTkButton(
        card_search_scroll,
        text="Search",
        width=200,
        height=45,
        font=ctk.CTkFont(size=15, weight="bold"),
        command=card_search,
    )
    card_search_btn.pack(anchor="center", pady=(12, 8))

    def refresh_card_custom_ui(*_):
        if card_mode_var.get() == "Custom":
            card_custom_frame.pack(fill="x", pady=(0, 8), before=search_by_label)
            if _is_baccarat_style(game_type_var.get()):
                baccarat_note_frame.pack(
                    fill="x",
                    pady=(0, 8),
                    before=card_custom_frame,
                )
            else:
                baccarat_note_frame.pack_forget()
        else:
            card_custom_frame.pack_forget()
            baccarat_note_frame.pack_forget()
            card_rank_var.set("")
            card_suit_var.set("")
            card_deck_var.set("")
            for group in card_toggle_buttons:
                card_refresh_group(group)

    def on_card_search_by_change(*_):
        if search_by_var.get() == "Table":
            card_table_frame.pack(fill="x", pady=(0, 4), before=card_search_btn)
            card_game_id_frame.pack_forget()
        else:
            card_game_id_frame.pack(fill="x", pady=(0, 4), before=card_search_btn)
            card_table_frame.pack_forget()

    search_by_var.trace_add("write", on_card_search_by_change)
    card_mode_var.trace_add("write", refresh_card_custom_ui)
    game_type_var.trace_add("write", refresh_card_custom_ui)
    refresh_card_custom_ui()
    on_card_search_by_change()

    return SimpleNamespace(apply_geometry=apply_geometry, outer=outer)
