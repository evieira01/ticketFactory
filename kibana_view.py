"""Kibana filters screen (Open/Close + Card Search)."""

from __future__ import annotations

import logging
import sys
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import backend  # noqa: E402

import theme  # noqa: E402
import util  # noqa: E402
from util import DateTimeEdit, Page, SegmentedButton, SegmentedTabs, bold, button, label, make_header  # noqa: E402

logger = logging.getLogger(__name__)

SIZE_OPEN_CLOSE = (440, 620)
SIZE_CARD_SEARCH = (440, 760)

_UTC_FMT = "%Y-%m-%d %H:%M:%S UTC"
_DISCOVER_INDEX = "c138f4e0-4b35-11ef-aec4-ef2b88a0b702"
_DISCOVER_BASE = "https://kibana.evo-games.com/_dashboards/app/data-explorer/discover/"

_OPEN_CLOSE_EVENTS = (
    ("DEALER_KICKOUT_RECEIVED", "dealer was logged out", True),
    ("DEALER_INVALIDATED", "dealer was invalidated", False),
    ("DEALER_GAME_STARTED", "game started (automatically)", False),
    ("DEALER_LOADED", "dealer was loaded", True),
    ("DEALER_CHANGE_DEALER_MANUAL", "dealer logged in", False),
)

_CARD_RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
_RED = "#ef5350"
_LIGHT = "#e6e6e6"
_CARD_SUITS = [("♠", "S", _LIGHT), ("♥", "H", _RED), ("♦", "D", _RED), ("♣", "C", _LIGHT)]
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


# ---------------- URL building ---------------- #
def _utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime(_UTC_FMT)


def _utc_start_default() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=1)).strftime(_UTC_FMT)


def _ui_utc_to_iso(utc_str: str) -> str:
    dt = datetime.strptime(utc_str.strip(), _UTC_FMT)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _build_discover_url(start_iso, end_is_now, end_iso, kql, *, columns="_source") -> str:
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
    return {"A": "1", "10": "0"}.get(rank, rank)


def _build_blackjack_card_code(rank: str, suit: str, deck: str) -> str:
    return f"{_blackjack_rank_code(rank)}{suit}{deck}"


def _build_baccarat_card_code(rank: str, suit: str, deck: str):
    if rank in ("J", "Q", "K"):
        return None
    letter = _BACCARAT_LETTER_TABLE.get(deck, {}).get(suit)
    return f"{_blackjack_rank_code(rank)}{letter}" if letter else None


def _is_baccarat_style(game_type: str) -> bool:
    return game_type in ("Baccarat", "TC/DT")


def _build_card_search_kql(search_by, id_value, game_type, card_code=None, *, bonus=False) -> str:
    field = "table_id" if search_by == "Table" else "game_id"
    kql = f'{field}: "{id_value}"'
    if bonus:
        kql += " AND event_type: DEALER_BONUS_SCANNED"
    elif game_type == "Baccarat":
        kql += " AND event_type:(DEALER_BACCARAT_INITIAL_CARD_SCANNED OR DEALER_BACCARAT_ADDITIONAL_CARD_SCANNED)"
    elif game_type == "TC/DT":
        kql += " AND event_type:(DEALER_TC_CARD_SCANNED OR DEALER_DT_CARD_SCANNED)"
    else:
        kql += " AND event_type: DEALER_BJ_CARD_SCANNED"
    if card_code and not bonus:
        kql += f' AND attributes.cardCode: "{card_code}"'
    return kql


def _build_card_search_url(search_by, id_value, game_type, start_iso, end_is_now, end_iso,
                           card_code=None, *, bonus=False) -> str:
    kql = _build_card_search_kql(search_by, id_value, game_type, card_code, bonus=bonus)
    columns = ("event_type,attributes.cardId" if _is_baccarat_style(game_type)
               else "event_type,attributes.cardCode")
    return _build_discover_url(start_iso, end_is_now, end_iso, kql, columns=columns)


# ---------------- widgets ---------------- #
class _ToggleGroup:
    """A row of single-select toggle buttons (rank / suit / deck)."""

    def __init__(self):
        self.value = ""
        self.buttons: list[tuple[QPushButton, str]] = []

    def add_row(self, options, btn_size=36, font_pt=12) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(4)
        lay.addStretch(1)
        for opt in options:
            if isinstance(opt, tuple):
                text, value, color = opt
            else:
                text = value = opt
                color = None
            b = QPushButton(text)
            b.setObjectName("cardBtn")
            b.setProperty("on", False)
            b.setFixedSize(btn_size, btn_size)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            font = b.font()
            font.setPointSize(font_pt)
            b.setFont(font)
            if color:
                b.setStyleSheet(f"color: {color};")
            b.clicked.connect(lambda _c=False, v=value: self.select(v))
            lay.addWidget(b)
            self.buttons.append((b, value))
        lay.addStretch(1)
        return row

    def select(self, value: str) -> None:
        self.value = value
        self.refresh()

    def refresh(self) -> None:
        for b, v in self.buttons:
            b.setProperty("on", v == self.value)
            b.style().unpolish(b)
            b.style().polish(b)


class KibanaPage(Page):
    def __init__(self):
        super().__init__(SIZE_OPEN_CLOSE)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 10, 20, 10)
        outer.addWidget(make_header("Kibana Filters", button("Back", self.go_back.emit, width=80)))

        # ---- time range ----
        tf = QVBoxLayout()
        tf.setSpacing(2)
        tf.addWidget(bold("Start time (UTC)"))
        self.start_edit = DateTimeEdit(_utc_start_default, "YYYY-MM-DD HH:MM:SS UTC")
        tf.addWidget(self.start_edit)
        tf.addSpacing(6)
        self.end_label = bold("End time (UTC)")
        tf.addWidget(self.end_label)
        self.end_mode = SegmentedButton(["NOW", "Custom"], "NOW", width=160)
        self.end_mode.changed.connect(lambda _v: self._on_end_mode())
        tf.addWidget(self.end_mode, 0, Qt.AlignmentFlag.AlignLeft)
        self.end_edit = DateTimeEdit(_utc_now_str, "YYYY-MM-DD HH:MM:SS UTC")
        self.end_edit.btn.clicked.connect(self._after_end_reset)
        tf.addWidget(self.end_edit)
        outer.addLayout(tf)
        self._on_end_mode()

        # ---- tabs ----
        self.tabs = SegmentedTabs()
        outer.addWidget(self.tabs, 1)
        self._build_open_close()
        self._build_card_search()
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _card_search_size(self) -> tuple[int, int]:
        w, h = SIZE_CARD_SEARCH
        if self.card_mode.value() == "Custom":
            h += 50
        return w, h

    def _on_tab_changed(self, index: int) -> None:
        if index == 1:
            w, h = self._card_search_size()
        else:
            w, h = SIZE_OPEN_CLOSE
        self.size_request.emit(w, h)

    def on_show(self) -> None:
        self._on_tab_changed(self.tabs.currentIndex())

    # ---------------- time handling ---------------- #
    def _on_end_mode(self) -> None:
        now_mode = self.end_mode.value() == "NOW"
        self.end_edit.edit.setEnabled(not now_mode)
        self.end_label.setStyleSheet("color: #8c8c8c;" if now_mode else "")
        if now_mode:
            self.end_edit.edit.clear()
        elif not self.end_edit.text().strip():
            self.end_edit.setText(_utc_now_str())

    def _after_end_reset(self) -> None:
        self.end_mode.set_value("Custom")
        self.end_edit.edit.setEnabled(True)
        self.end_label.setStyleSheet("")

    def _parse_time_range(self):
        try:
            start_iso = _ui_utc_to_iso(self.start_edit.text())
        except ValueError:
            return None, None, None, f"Invalid start time. Use: {_UTC_FMT}"
        end_is_now = self.end_mode.value() == "NOW"
        end_iso = None
        if not end_is_now:
            try:
                end_iso = _ui_utc_to_iso(self.end_edit.text())
            except ValueError:
                return None, None, None, f"Invalid end time. Use: {_UTC_FMT}"
        return start_iso, end_is_now, end_iso, None

    # ---------------- Open/Close ---------------- #
    def _build_open_close(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(20, 14, 20, 10)
        lay.setSpacing(0)
        center = Qt.AlignmentFlag.AlignHCenter
        lay.addWidget(bold("Table number"), 0, center)
        lay.addSpacing(4)
        self.oc_table = QLineEdit()
        self.oc_table.setFixedWidth(200)
        lay.addWidget(self.oc_table, 0, center)
        lay.addSpacing(10)
        lay.addWidget(bold("Event types"))
        lay.addSpacing(4)
        self.oc_events: list[tuple[str, QCheckBox]] = []
        for name, _expl, default_on in _OPEN_CLOSE_EVENTS:
            cb = QCheckBox(name)
            cb.setChecked(default_on)
            cb.setContentsMargins(12, 2, 0, 2)
            lay.addWidget(cb)
            lay.addSpacing(2)
            self.oc_events.append((name, cb))
        lay.addSpacing(12)
        lay.addWidget(button("Search", self.open_close_search, "bigTall", 200, 45), 0, center)
        lay.addSpacing(8)
        lay.addWidget(label("\n".join(f"{n} - {e}" for n, e, _ in _OPEN_CLOSE_EVENTS), "muted", wrap=True))
        lay.addStretch(1)
        self.tabs.addTab(tab, "Open/Close")

    def open_close_search(self) -> None:
        table_num = self.oc_table.text().strip()
        if not table_num:
            util.error(self, "Kibana", "Enter a table number.")
            return
        events = [n for n, cb in self.oc_events if cb.isChecked()]
        if not events:
            util.error(self, "Kibana", "Select at least one event type.")
            return
        start_iso, end_is_now, end_iso, err = self._parse_time_range()
        if err:
            util.error(self, "Kibana", err)
            return
        def open_result(table_id):
            if not table_id:
                util.error(self, "Kibana", f"Table {table_num} was not found or has no ID.")
                return
            url = _build_discover_url(start_iso, end_is_now, end_iso, _build_open_close_kql(table_id, events))
            webbrowser.open_new_tab(url)
        util.run_job(lambda: backend.getTableInsightId(table_num), open_result,
                     lambda exc: util.error(self, "Table lookup", str(exc)))

    # ---------------- Card Search ---------------- #
    def _build_card_search(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(20, 10, 20, 10)
        lay.setSpacing(6)
        center = Qt.AlignmentFlag.AlignHCenter

        lay.addWidget(bold("Game type"), 0, center)
        self.game_type = SegmentedButton(["Blackjack", "Baccarat", "TC/DT"], "Blackjack", width=320)
        self.game_type.changed.connect(lambda _v: self._refresh_custom_ui())
        lay.addWidget(self.game_type, 0, center)

        lay.addWidget(bold("Cards"), 0, center)
        self.card_mode = SegmentedButton(
            ["All cards", "Custom", "Bonus Cards"], "All cards", width=340,
        )
        self.card_mode.changed.connect(lambda _v: self._refresh_custom_ui())
        lay.addWidget(self.card_mode, 0, center)

        self.bacc_note = label(
            "Currently you cannot search for a custom card in Baccarat/TC/DT, however "
            "the program will tell you what to look for.", wrap=True,
            align=Qt.AlignmentFlag.AlignCenter)
        self.bacc_note.setStyleSheet("color: #e74c3c; font-size: 9pt;")
        lay.addWidget(self.bacc_note)

        self.custom_frame = QWidget()
        cl = QVBoxLayout(self.custom_frame)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(2)
        self.rank_grp, self.suit_grp, self.deck_grp = _ToggleGroup(), _ToggleGroup(), _ToggleGroup()
        cl.addWidget(bold("Rank"), 0, center)
        cl.addWidget(self.rank_grp.add_row(_CARD_RANKS[:7]))
        cl.addWidget(self.rank_grp.add_row(_CARD_RANKS[7:]))
        cl.addWidget(bold("Suit"), 0, center)
        cl.addWidget(self.suit_grp.add_row(_CARD_SUITS))
        cl.addWidget(bold("Deck"), 0, center)
        cl.addWidget(self.deck_grp.add_row(_CARD_DECKS))
        lay.addWidget(self.custom_frame)

        lay.addWidget(bold("Search by"), 0, center)
        self.search_by = SegmentedButton(["Table", "Game ID"], "Table", width=280)
        self.search_by.changed.connect(lambda _v: self._on_search_by())
        lay.addWidget(self.search_by, 0, center)

        self.table_frame = QWidget()
        tl = QVBoxLayout(self.table_frame)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(bold("Table number"), 0, center)
        self.card_table = QLineEdit()
        self.card_table.setFixedWidth(200)
        tl.addWidget(self.card_table, 0, center)
        lay.addWidget(self.table_frame)

        self.gid_frame = QWidget()
        gl = QVBoxLayout(self.gid_frame)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.addWidget(bold("Game ID"), 0, center)
        self.card_gid = QLineEdit()
        self.card_gid.setFixedWidth(200)
        gl.addWidget(self.card_gid, 0, center)
        lay.addWidget(self.gid_frame)

        lay.addSpacing(6)
        lay.addWidget(button("Search", self.card_search, "bigTall", 200, 45), 0, center)
        lay.addStretch(1)
        self.tabs.addTab(scroll, "Card Search")
        self._refresh_custom_ui()
        self._on_search_by()

    def _refresh_custom_ui(self) -> None:
        blackjack = self.game_type.value() == "Blackjack"
        bonus_btn = self.card_mode._buttons.get("Bonus Cards")
        if bonus_btn is not None:
            bonus_btn.setVisible(blackjack)
        if not blackjack and self.card_mode.value() == "Bonus Cards":
            self.card_mode.set_value("All cards")
        custom = self.card_mode.value() == "Custom"
        self.custom_frame.setVisible(custom)
        self.bacc_note.setVisible(custom and _is_baccarat_style(self.game_type.value()))
        if not custom:
            for g in (self.rank_grp, self.suit_grp, self.deck_grp):
                g.select("")
        if self.tabs.currentIndex() == 1:
            self.size_request.emit(*self._card_search_size())

    def _on_search_by(self) -> None:
        by_table = self.search_by.value() == "Table"
        self.table_frame.setVisible(by_table)
        self.gid_frame.setVisible(not by_table)

    def _validate_custom_card(self):
        missing = []
        if not self.rank_grp.value:
            missing.append("rank")
        if not self.suit_grp.value:
            missing.append("suit")
        if not self.deck_grp.value:
            missing.append("deck number")
        if missing:
            util.error(self, "Kibana", f"Please select {' and '.join(missing)}.")
            return None
        return self.rank_grp.value, self.suit_grp.value, self.deck_grp.value

    def card_search(self) -> None:
        game_type = self.game_type.value()
        bonus = game_type == "Blackjack" and self.card_mode.value() == "Bonus Cards"
        card_code = None
        bacc_card_id = None
        if self.card_mode.value() == "Custom":
            sel = self._validate_custom_card()
            if sel is None:
                return
            rank, suit, deck = sel
            if game_type == "Blackjack":
                card_code = _build_blackjack_card_code(rank, suit, deck)
            else:
                bacc_card_id = _build_baccarat_card_code(rank, suit, deck)
                if bacc_card_id is None:
                    if rank in ("J", "Q", "K"):
                        util.error(self, "Kibana", "Please select a valid Baccarat/TC/DT rank (A, 2–10).")
                    else:
                        util.error(self, "Kibana", "Could not build Baccarat/TC/DT card ID from selection.")
                    return

        search_by = self.search_by.value()
        if search_by == "Table":
            table_num = self.card_table.text().strip()
            if not table_num:
                util.error(self, "Kibana", "Enter a table number.")
                return
            id_value = table_num
        else:
            id_value = self.card_gid.text().strip()
            if not id_value:
                util.error(self, "Kibana", "Enter a game ID.")
                return

        start_iso, end_is_now, end_iso, err = self._parse_time_range()
        if err:
            util.error(self, "Kibana", err)
            return
        def open_result(resolved_id):
            if not resolved_id:
                util.error(self, "Kibana", f"Table {id_value} was not found or has no ID.")
                return
            url = _build_card_search_url(
                search_by, resolved_id, game_type, start_iso, end_is_now, end_iso,
                card_code=card_code, bonus=bonus,
            )
            logger.info(
                "Opening Kibana Card Search (%s) id=%s game=%s bonus=%s",
                search_by, resolved_id, game_type, bonus,
            )
            webbrowser.open_new_tab(url)
            if bacc_card_id is not None:
                util.info(self, "Kibana", f"Search for: attributes.cardId: {bacc_card_id}")
        if search_by == "Table":
            util.run_job(lambda: backend.getTableInsightId(id_value), open_result,
                         lambda exc: util.error(self, "Table lookup", str(exc)))
        else:
            open_result(id_value)
