"""Maintenance screen: Ongoing (mute/close/LR-AutoMode), Downtime, Daily Cleaning."""

from __future__ import annotations

import logging
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import backend  # noqa: E402  (parent repo)

import util  # noqa: E402
from util import (  # noqa: E402
    DateTimeEdit,
    Page,
    SegmentedTabs,
    bold,
    button,
    make_header,
    run_job,
    run_on_ui,
)

logger = logging.getLogger(__name__)

SIZE_DEFAULT = (400, 600)
SIZE_T3 = (400, 700)

DT_TYPE_OPTIONS = [
    ("SOS", 0),
    ("T3 request", 1),
    ("Wheel re-level", 2),
    ("Layout Change", 3),
    ("Facility request", 4),
    ("Promo DT", 6),
]


class TableList(QWidget):
    """'Enter Table Number' entry + 'Selected Tables' list (Enter adds, double-click removes)."""

    def __init__(self, list_height: int = 120):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(bold("Enter Table Number"), 0, Qt.AlignmentFlag.AlignHCenter)
        self.entry = QLineEdit()
        self.entry.setFixedWidth(200)
        self.entry.returnPressed.connect(self.add_from_entry)
        lay.addSpacing(5)
        lay.addWidget(self.entry, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(10)
        lay.addWidget(bold("Selected Tables:"), 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(5)
        # CTk: CTkFrame(fg_color=gray25, height=..., corner_radius=6) around the listbox
        list_frame = QFrame()
        list_frame.setObjectName("listPane")
        list_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        list_frame.setFixedHeight(list_height)
        lf = QVBoxLayout(list_frame)
        lf.setContentsMargins(6, 4, 6, 4)
        self.list = QListWidget()
        self.list.setObjectName("tableList")
        self.list.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.list.itemDoubleClicked.connect(self._remove_item)
        lf.addWidget(self.list)
        lay.addWidget(list_frame)

    def add_from_entry(self) -> None:
        number = self.entry.text().strip()
        if number:
            self.list.addItem(number)
            self.entry.clear()

    def _remove_item(self, item) -> None:
        self.list.takeItem(self.list.row(item))

    def tables(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def remove_one(self, table) -> None:
        for index in range(self.list.count()):
            if self.list.item(index).text() == str(table):
                self.list.takeItem(index)
                return

    def remove_duplicates(self) -> None:
        seen = set()
        index = 0
        while index < self.list.count():
            value = self.list.item(index).text()
            if value in seen:
                self.list.takeItem(index)
            else:
                seen.add(value)
                index += 1

    def remove(self, tables) -> None:
        drop = {str(t) for t in tables}
        for i in range(self.list.count() - 1, -1, -1):
            if self.list.item(i).text() in drop:
                self.list.takeItem(i)


def _resolve_tables(tables):
    """Split a list of tables into (valid_tables, missing_tables). Runs on a worker thread."""
    valid, missing = [], []
    if backend.load_table_fetch_mode() == "on_demand":
        # Resolve the entire list in one query (or bounded chunks), retaining duplicate entries.
        numbers = [str(t).strip() for t in tables if len(str(t).strip()) >= 2]
        found = backend._lookup_tables(numbers) if numbers else {}
        for table in tables:
            (valid if found.get(str(table).strip()) else missing).append(table)
        return valid, missing
    for t in tables:
        try:
            current_table, _, __ = backend.getTable(t)
        except Exception as e:  # noqa: BLE001
            logger.error("Unexpected error calling getTable for %s: %s", t, e)
            if backend.load_table_fetch_mode() == "on_demand":
                raise
            current_table = -1
        (missing if current_table == -1 else valid).append(t)
    return valid, missing


def _ask_duplicate_tables(parent, tables):
    counts = Counter(tables)
    duplicates = list(dict.fromkeys(table for table in tables if counts[table] > 1))
    if not duplicates:
        return "yes"
    return util.ask(
        parent,
        "Duplicate tables",
        "These tables appear more than once:\n" + ", ".join(duplicates) + "\n\nProceed anyway?",
        [
            ("Yes", "yes"),
            ("Remove duplicates", "remove", "secondary"),
            ("No", "no", "secondary"),
        ],
        width=420,
        default="no",
    )


class MaintenancePage(Page):
    def __init__(self):
        super().__init__(SIZE_DEFAULT)
        self._busy = False
        self._action_buttons: list[tuple[QPushButton, str]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 15, 20, 20)
        back = button("Back", self.go_back.emit, width=80)
        root.addWidget(make_header("Maintenance", back))
        # main.pyw: tabview._segmented_button.configure(height=42, font size 14)
        self.tabs = SegmentedTabs(tab_height=42)
        root.addWidget(self.tabs, 1)

        self._build_ongoing()
        self._build_downtime()
        self._build_cleaning()
        self.tabs.currentChanged.connect(lambda _i: self._request_size())

    # ---------------- sizing ---------------- #
    def _request_size(self) -> None:
        name = self.tabs.tabText(self.tabs.currentIndex())
        dt_label = self.dt_type.currentText()
        if name == "Downtime" and (
            dt_label in ("T3 request", "Promo DT") or self.dt_multi_cb.isChecked()
        ):
            self.size_request.emit(*SIZE_T3)
        else:
            self.size_request.emit(*SIZE_DEFAULT)

    def on_show(self) -> None:
        self._request_size()

    # ---------------- busy handling ---------------- #
    def _register(self, btn: QPushButton, idle: str) -> None:
        self._action_buttons.append((btn, idle))

    def _set_busy_buttons(self, busy: bool) -> None:
        for btn, idle in self._action_buttons:
            btn.setEnabled(not busy)
            btn.setText("Creating…" if busy else idle)

    def _begin(self, action: str) -> bool:
        if self._busy:
            logger.warning("%s ignored — a maintenance ticket job is already in progress", action)
            return False
        self._busy = True
        self._set_busy_buttons(True)
        util.show_creating_overlay()
        return True

    def _end(self) -> None:
        self._busy = False
        self._set_busy_buttons(False)
        util.hide_creating_overlay()

    # ---------------- batch jobs (mute / close / auto / cleaning) ---------------- #
    def _run_batch(self, name, backend_fn, table_list: TableList, tables_override, args,
                   sticky=None, retry=None, on_batch_success=None) -> None:
        if tables_override is None:
            logger.info("Button pressed: %s", name)
        else:
            logger.info("Retry pressed: %s (tables=%s)", name, tables_override)
        if self._busy:
            return
        tables = list(tables_override) if tables_override is not None else table_list.tables()
        choice = _ask_duplicate_tables(self, tables)
        if choice == "no":
            return
        if choice == "remove":
            tables = list(dict.fromkeys(tables))
            table_list.remove_duplicates()
        if not self._begin(name):
            return

        def on_table_done(table_num, rc):
            if rc == 0:
                run_on_ui(lambda t=table_num: table_list.remove_one(t))

        def work():
            valid, missing = _resolve_tables(tables)
            result = None
            if valid:
                result = backend_fn(valid, *args, on_table_done=on_table_done)
            return valid, missing, result

        def done(payload):
            valid, missing, result = payload
            try:
                if not valid:
                    if missing:
                        util.show_tables_not_found_popup(missing, had_success=False)
                    return
                self._finish_batch(
                    valid, missing, result or {}, table_list, sticky, retry,
                    on_batch_success=on_batch_success,
                )
            finally:
                self._end()

        def failed(exc):
            logger.error("%s job failed: %s", name, exc)
            self._end()
            util.error(self, "Table lookup", str(exc))

        run_job(work, done, failed)

    def _finish_batch(self, valid, missing, result, table_list, sticky, retry,
                      on_batch_success=None) -> None:
        errors = list(result.get("errors") or [])
        timeouts = list(result.get("timeouts") or [])
        failed_counts = Counter(str(t) for t in errors + timeouts)
        succeeded = []
        for table in valid:
            key = str(table)
            if failed_counts[key]:
                failed_counts[key] -= 1
            else:
                succeeded.append(table)

        if sticky and succeeded:
            message = sticky(succeeded)
            logger.debug("Copied to clipboard: %s", message)
            util.copy_to_clipboard(message)

        if missing:
            util.show_tables_not_found_popup(missing, had_success=bool(succeeded))
        if timeouts:
            util.play_nudge_sound()
            util.show_jira_timeout_popup(timeouts, on_retry=retry)
        if errors:
            if not timeouts:
                util.play_nudge_sound()
            util.show_ticket_bad_request_popup(errors, on_retry=retry)
        elif not timeouts and not missing and succeeded:
            util.play_sound()
            util.show_tickets_created_popup()
        elif missing and not timeouts and not errors:
            util.play_nudge_sound()
        if succeeded and on_batch_success:
            on_batch_success(succeeded)

    @staticmethod
    def _sticky_builder(prefix: str):
        def build(succeeded):
            message = prefix
            for x in succeeded:
                message = message + " " + x + ","
            return message[:-1] + ". Thank you!"

        return build

    # ---------------- tab 1: Ongoing ---------------- #
    def _build_ongoing(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(20, 14, 20, 8)
        lay.setSpacing(0)
        self.ongoing_tables = TableList(120)
        lay.addWidget(self.ongoing_tables)
        lay.addSpacing(15)
        lay.addWidget(bold("Muted/closed time (YYYY-MM-DD HH:MM)"), 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(5)
        self.ongoing_time = DateTimeEdit()
        self.ongoing_time.setFixedWidth(290)
        lay.addWidget(self.ongoing_time, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(15)

        row = QHBoxLayout()
        row.addStretch(1)
        self.mute_btn = button("Mute", lambda: self.mute_tables(), "bigTall", 140, 45)
        self.close_btn = button("Close", lambda: self.close_tables(), "bigTall", 140, 45)
        row.addWidget(self.mute_btn)
        row.addSpacing(10)
        row.addWidget(self.close_btn)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(6)
        self.auto_btn = button("LR-AutoMode", lambda: self.lr_auto_mode(), "bigTall", 200, 45)
        lay.addWidget(self.auto_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        self._register(self.mute_btn, "Mute")
        self._register(self.close_btn, "Close")
        self._register(self.auto_btn, "LR-AutoMode")
        self.tabs.addTab(tab, "Ongoing")

    def mute_tables(self, tables_override=None) -> None:
        self._run_batch(
            "Mute", backend.mute, self.ongoing_tables, tables_override, (self.ongoing_time.text(),),
            sticky=self._sticky_builder(
                "Hello @customersupport, please add sticky note for following tables operating with no audio:"),
            retry=self.mute_tables,
        )

    def close_tables(self, tables_override=None) -> None:
        self._run_batch(
            "Close", backend.close, self.ongoing_tables, tables_override, (self.ongoing_time.text(),),
            retry=self.close_tables,
        )

    def lr_auto_mode(self, tables_override=None) -> None:
        self._run_batch(
            "LR-AutoMode", backend.autoRoulette, self.ongoing_tables, tables_override,
            (self.ongoing_time.text(),),
            sticky=self._sticky_builder(
                "Hello @customersupport, please add sticky note for following LR tables "
                "operating with no game host:"),
            retry=self.lr_auto_mode,
        )

    # ---------------- tab 2: Downtime ---------------- #
    def _build_downtime(self) -> None:
        tab = QWidget()
        tab_lay = QVBoxLayout(tab)
        tab_lay.setContentsMargins(0, 0, 0, 0)
        tab_lay.setSpacing(0)

        # Scroll when T3 adds the description field (avoids DT Type overlapping it).
        self.dt_scroll = QScrollArea()
        self.dt_scroll.setWidgetResizable(True)
        self.dt_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.dt_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.dt_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.dt_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(20, 12, 20, 8)
        lay.setSpacing(0)
        center = Qt.AlignmentFlag.AlignHCenter

        self.dt_multi_cb = QCheckBox("Multiple tables")
        self.dt_multi_cb.setChecked(False)
        self.dt_multi_cb.toggled.connect(self._on_dt_multi_toggle)
        lay.addWidget(self.dt_multi_cb, 0, center)
        lay.addSpacing(8)

        self.dt_single_wrap = QWidget()
        single_lay = QVBoxLayout(self.dt_single_wrap)
        single_lay.setContentsMargins(0, 0, 0, 0)
        single_lay.setSpacing(0)
        single_lay.addWidget(bold("Table Number"), 0, center)
        single_lay.addSpacing(5)
        self.dt_table = QLineEdit()
        self.dt_table.setFixedWidth(200)
        single_lay.addWidget(self.dt_table, 0, center)
        lay.addWidget(self.dt_single_wrap, 0, center)

        self.dt_tables = TableList(120)
        self.dt_tables.hide()
        lay.addWidget(self.dt_tables)
        lay.addSpacing(12)

        lay.addWidget(bold("Start Time (YYYY-MM-DD HH:MM)"), 0, center)
        lay.addSpacing(5)
        self.dt_start = DateTimeEdit()
        self.dt_start.setFixedWidth(290)
        lay.addWidget(self.dt_start, 0, center)
        lay.addSpacing(12)

        lay.addWidget(bold("End Time (YYYY-MM-DD HH:MM)"), 0, center)
        lay.addSpacing(5)
        self.dt_end = DateTimeEdit()
        self.dt_end.setFixedWidth(290)
        lay.addWidget(self.dt_end, 0, center)
        lay.addSpacing(12)

        lay.addWidget(bold("Game ID (Optional)"), 0, center)
        lay.addSpacing(5)
        self.dt_game_id = QLineEdit()
        self.dt_game_id.setFixedWidth(200)
        lay.addWidget(self.dt_game_id, 0, center)
        lay.addSpacing(12)

        # DT Type first so Description can appear below it without overlapping.
        lay.addWidget(bold("DT Type"), 0, center)
        lay.addSpacing(5)
        self.dt_type = util.NoScrollComboBox()
        self.dt_type.addItems([o[0] for o in DT_TYPE_OPTIONS])
        self.dt_type.setFixedWidth(200)
        self.dt_type.currentTextChanged.connect(self._on_dt_type_change)
        lay.addWidget(self.dt_type, 0, center)
        lay.addSpacing(12)

        self.dt_desc = QPlainTextEdit()
        self.dt_desc.setFixedSize(300, 80)
        self.dt_desc.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.dt_desc_header, self.dt_desc_history_btn = util.make_description_heading(
            "Description", self.dt_desc, section="t3", section_getter=self._description_section
        )
        self.dt_desc_header.setFixedWidth(300)
        self.dt_desc_label = self.dt_desc_header  # keep old name for visibility toggles
        lay.addWidget(self.dt_desc_header, 0, center)
        lay.addSpacing(5)
        lay.addWidget(self.dt_desc, 0, center)
        lay.addSpacing(12)
        self.dt_desc_header.hide()
        self.dt_desc.hide()

        self.dt_btn = button("Create Downtime", self.create_downtime, "bigTall", 200, 45)
        lay.addWidget(self.dt_btn, 0, center)
        lay.addStretch(1)

        self.dt_scroll.setWidget(body)
        tab_lay.addWidget(self.dt_scroll, 1)
        self._register(self.dt_btn, "Create Downtime")
        self.tabs.addTab(tab, "Downtime")

    def _description_section(self) -> str:
        return "promo" if self.dt_type.currentText() == "Promo DT" else "t3"

    def _on_dt_type_change(self, value: str) -> None:
        # T3: description required. Promo DT: same box, optional.
        show_desc = value in ("T3 request", "Promo DT")
        self.dt_desc_label.setVisible(show_desc)
        self.dt_desc.setVisible(show_desc)
        # Force scrollbar when description / multi-table adds height.
        if hasattr(self, "dt_scroll"):
            need_scroll = show_desc or self.dt_multi_cb.isChecked()
            policy = (
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
                if need_scroll
                else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            self.dt_scroll.setVerticalScrollBarPolicy(policy)
        self._request_size()

    def _on_dt_multi_toggle(self, enabled: bool) -> None:
        self.dt_single_wrap.setVisible(not enabled)
        self.dt_tables.setVisible(enabled)
        if enabled:
            text = self.dt_table.text().strip()
            if text and text not in self.dt_tables.tables():
                self.dt_tables.list.addItem(text)
                self.dt_table.clear()
        self._on_dt_type_change(self.dt_type.currentText())

    def create_downtime(self, tables_override=None) -> None:
        multi = self.dt_multi_cb.isChecked()
        if tables_override is None:
            logger.info("Button pressed: Create Downtime%s", " (multiple)" if multi else "")
        else:
            logger.info("Retry pressed: Create Downtime (tables=%s)", tables_override)

        start_time = self.dt_start.text()
        end_time = self.dt_end.text()
        game_id = self.dt_game_id.text()
        dt_label = self.dt_type.currentText()
        if not util.valid_time_range(self, start_time, end_time):
            return
        description = ""
        if dt_label in ("T3 request", "Promo DT"):
            description = self.dt_desc.toPlainText().strip()
            if dt_label == "T3 request" and not description:
                util.show_description_required_popup()
                return
        dt_type = next(v for label, v in DT_TYPE_OPTIONS if label == dt_label)

        if multi or tables_override is not None:
            if tables_override is None and not self.dt_tables.tables():
                logger.warning("Downtime submitted with no selected tables")
                return

            history_section = self._description_section()

            def on_success(_succeeded):
                if description.strip():
                    util.note_description_used(description, section=history_section)
                self.dt_game_id.clear()
                self.dt_desc.clear()

            self._run_batch(
                "Create Downtime",
                backend.dts,
                self.dt_tables,
                tables_override,
                (start_time, end_time, game_id, dt_type, description),
                retry=self.create_downtime,
                on_batch_success=on_success,
            )
            return

        table = self.dt_table.text().strip()
        logger.info("Downtime requested - table: %s, start: %s, end: %s, game_id: %s",
                    table, start_time, end_time, game_id)
        if not table:
            logger.warning("Downtime submitted with no table number")
            return
        if not self._begin("Downtime"):
            return
        history_section = self._description_section()

        def work():
            try:
                current_table, _, __ = backend.getTable(table)
            except Exception as e:  # noqa: BLE001
                logger.error("Unexpected error calling getTable for %s: %s", table, e)
                if backend.load_table_fetch_mode() == "on_demand":
                    raise
                current_table = -1
            if current_table == -1:
                return "missing"
            return backend.dt(table, start_time, end_time, game_id, dt_type, description)

        def done(rc):
            try:
                if rc == "missing":
                    util.show_tables_not_found_popup([table], had_success=False)
                elif rc == 0:
                    if description.strip():
                        util.note_description_used(description, section=history_section)
                    self.dt_table.clear()
                    self.dt_game_id.clear()
                    self.dt_desc.clear()
                    util.play_sound()
                    util.show_tickets_created_popup()
                elif rc == -2:
                    util.play_nudge_sound()
                    util.show_jira_timeout_popup([table], on_retry=lambda *_: self.create_downtime())
                else:
                    util.play_nudge_sound()
                    util.show_ticket_bad_request_popup([table], on_retry=lambda *_: self.create_downtime())
            finally:
                self._end()

        def failed(exc):
            self._end()
            util.error(self, "Table lookup", str(exc))
        run_job(work, done, failed)

    # ---------------- tab 3: Daily Cleaning ---------------- #
    def _build_cleaning(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(20, 14, 20, 8)
        lay.setSpacing(0)
        center = Qt.AlignmentFlag.AlignHCenter
        self.cleaning_tables = TableList(120)
        lay.addWidget(self.cleaning_tables)
        lay.addSpacing(15)
        lay.addWidget(bold("Start Time (YYYY-MM-DD HH:MM)"), 0, center)
        lay.addSpacing(5)
        self.cl_start = DateTimeEdit()
        self.cl_start.setFixedWidth(290)
        lay.addWidget(self.cl_start, 0, center)
        lay.addSpacing(15)
        lay.addWidget(bold("End Time (YYYY-MM-DD HH:MM)"), 0, center)
        lay.addSpacing(5)
        self.cl_end = DateTimeEdit()
        self.cl_end.setFixedWidth(290)
        lay.addWidget(self.cl_end, 0, center)
        lay.addSpacing(20)
        self.cl_btn = button("Create Daily Cleaning", lambda: self.create_cleaning(), "bigTall", 200, 45)
        lay.addWidget(self.cl_btn, 0, center)
        lay.addStretch(1)
        self._register(self.cl_btn, "Create Daily Cleaning")
        self.tabs.addTab(tab, "Daily Cleaning")

    def create_cleaning(self, tables_override=None) -> None:
        start_time = self.cl_start.text()
        end_time = self.cl_end.text()
        if not util.valid_time_range(self, start_time, end_time):
            return
        self._run_batch(
            "Create Daily Cleaning", backend.cleaning, self.cleaning_tables, tables_override,
            (start_time, end_time), retry=self.create_cleaning,
        )
