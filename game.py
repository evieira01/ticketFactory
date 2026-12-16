"""Game screen: look up a table's game type, then create a game-issue ticket."""

from __future__ import annotations

import logging
import os
import re
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import backend  # noqa: E402
import extension_bridge  # noqa: E402
import issue_types  # noqa: E402
import util  # noqa: E402
from util import (  # noqa: E402
    DateTimeEdit,
    ImagePicker,
    Page,
    ScalableBlackjackExtras,
    SegmentedButton,
    SensorZones,
    DealerModuleBrowserCrash,
    IntegritySignalFalse,
    TableEquipmentMonitor,
    WinningNumberComponents,
    bold,
    button,
    label,
    make_header,
    run_job,
)

logger = logging.getLogger(__name__)

GAME_SIZE = (420, 720)
# Same convention as the existing Game flow: 24-hex filename = game id image.
_GAME_ID_FILE_RE = re.compile(r"^([0-9a-fA-F]{24})\.")


def _game_id_from_images(paths) -> str:
    for raw in paths or []:
        name = Path(str(raw)).name
        match = _GAME_ID_FILE_RE.match(name)
        if match:
            return match.group(1)
    return ""


class GamePage(Page):
    def __init__(self):
        super().__init__(GAME_SIZE)
        self._queue: deque[dict] = deque()
        self._running = False
        self._created: list[dict] = []
        self._failed: list[tuple[dict, int]] = []
        self._lookup_generation = 0
        self._lookup_pending = False
        self._pending_table = ""
        self._resolved_table = None
        self._game_type = ""
        self._game_ts_watch_gen = 0
        self._gat_crop_attached = ""
        self._gat_opened_for = ""
        self._tfa_offline_warned = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.addWidget(make_header("Game", button("Back", self.go_back.emit, width=80)))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addSpacing(8)

        lay.addWidget(bold("Table"))
        self.table = QLineEdit()
        self.table.setFixedWidth(200)
        self.table.setPlaceholderText("Table number")
        lay.addWidget(self.table, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(8)
        lay.addWidget(bold("Game type"))
        self.game_type_entry = QLineEdit()
        self.game_type_entry.setReadOnly(True)
        self.game_type_entry.setPlaceholderText("Looked up from the table")
        lay.addWidget(self.game_type_entry)
        lay.addSpacing(8)

        self.roulette_sel = SegmentedButton(["Roulette", "Lightning Roulette"], "Roulette")
        self.roulette_sel.changed.connect(lambda _v: self._apply_issue_types())
        self.roulette_sel.hide()
        lay.addWidget(self.roulette_sel, 0, Qt.AlignmentFlag.AlignLeft)

        lay.addWidget(bold("Issue type"))
        self.issue = util.NoScrollComboBox()
        self.issue.setFixedWidth(280)
        self.issue.currentTextChanged.connect(self._issue_changed)
        lay.addWidget(self.issue, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(10)

        self.zones = SensorZones()
        lay.addWidget(self.zones)
        lay.addSpacing(8)

        self.blackjack_downtime = QWidget()
        dt_layout = QVBoxLayout(self.blackjack_downtime)
        dt_layout.setContentsMargins(0, 0, 0, 0)
        dt_layout.addWidget(label("Leave blank to use screenshot times.", "small"))
        dt_layout.addWidget(bold("Start Time (optional)"))
        self.start_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:30")
        self.start_edit.setText("")
        dt_layout.addWidget(self.start_edit)
        dt_layout.addWidget(bold("End Time (optional)"))
        self.end_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:45")
        self.end_edit.setText("")
        dt_layout.addWidget(self.end_edit)
        lay.addWidget(self.blackjack_downtime)
        self.blackjack_downtime.hide()

        self.ball_frame = QWidget()
        bl = QHBoxLayout(self.ball_frame)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(label("Game resolution"))
        self.ball_resolution = util.NoScrollComboBox()
        self.ball_resolution.addItems(["Canceled", "Resolved"])
        self.ball_resolution.setFixedWidth(120)
        bl.addWidget(self.ball_resolution)
        bl.addStretch(1)
        lay.addWidget(self.ball_frame)

        self.undo_cb = QCheckBox("Undo ball(s)")
        self.undo_cb.setChecked(True)
        lay.addWidget(self.undo_cb)

        self.shaker_frame = QWidget()
        sl = QVBoxLayout(self.shaker_frame)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(label("Shaker number"))
        srow = QHBoxLayout()
        self.shaker_cbs = [QCheckBox(str(n)) for n in range(1, 5)]
        for cb in self.shaker_cbs:
            srow.addWidget(cb)
        srow.addStretch(1)
        sl.addLayout(srow)
        lay.addWidget(self.shaker_frame)

        self.winning_number = WinningNumberComponents()
        lay.addWidget(self.winning_number)
        self.integrity_signal = IntegritySignalFalse()
        lay.addWidget(self.integrity_signal)
        self.scalable_bj = ScalableBlackjackExtras()
        lay.addWidget(self.scalable_bj)
        self.table_equipment = TableEquipmentMonitor()
        lay.addWidget(self.table_equipment)
        self.dealer_module = DealerModuleBrowserCrash()
        lay.addWidget(self.dealer_module)
        lay.addSpacing(8)

        self._game_id_header = bold("Game ID")
        lay.addWidget(self._game_id_header)
        self.game_id_entry = QLineEdit()
        self.game_id_entry.setPlaceholderText("From image name (24 hex) or enter manually")
        self.game_id_entry.editingFinished.connect(self._on_game_id_edited)
        self.game_id_entry.textChanged.connect(self._sync_common_incident_game_id)
        lay.addWidget(self.game_id_entry)
        lay.addSpacing(8)
        self._game_ts_header = bold("Game Timestamp")
        lay.addWidget(self._game_ts_header)
        ts_row = QHBoxLayout()
        ts_row.setSpacing(8)
        self.game_ts_entry = QLineEdit()
        self.game_ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
        ts_row.addWidget(self.game_ts_entry, 1)
        self.retry_gat_btn = button("Retry", self._retry_gat_capture, "secondary", 72)
        self.retry_gat_btn.setToolTip("Re-scrape Start Time and re-capture the GAT screenshot")
        ts_row.addWidget(self.retry_gat_btn)
        self._game_ts_row = QWidget()
        self._game_ts_row.setLayout(ts_row)
        lay.addWidget(self._game_ts_row)
        lay.addSpacing(8)

        self._images_block = QWidget()
        images_lay = QVBoxLayout(self._images_block)
        images_lay.setContentsMargins(0, 0, 0, 0)
        images_lay.setSpacing(4)
        images_lay.addWidget(bold("Images"))
        self.images = ImagePicker(110, 90)
        self.images.paths_changed.connect(self._on_images_changed)
        images_lay.addWidget(self.images)
        lay.addWidget(self._images_block)
        lay.addSpacing(4)

        self.status = label("", "small")
        self.status.hide()
        lay.addWidget(self.status)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)       # indeterminate: bounces back and forth
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.hide()
        lay.addWidget(self.progress)
        lay.addSpacing(4)

        self.create_btn = button("Create Ticket", self.create_ticket, "big", 160, 36)
        lay.addWidget(self.create_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)
        self.table.textChanged.connect(self._on_table_text_changed)
        self.table.editingFinished.connect(self._lookup_entered_table)
        self.table.returnPressed.connect(self._lookup_entered_table)
        self._apply_issue_types()

    def on_show(self) -> None:
        super().on_show()
        self.zones.set_issue(self.issue.currentText())

    def _update_status(self) -> None:
        done = len(self._created) + len(self._failed)
        total = done + len(self._queue) + (1 if self._running else 0)
        if total == 0:
            self.status.hide()
            self.progress.hide()
            return
        self.status.setText(f"Creating tickets: {done}/{total} done")
        self.status.show()
        self.progress.show()

    def current_table(self) -> str | None:
        text = self.table.text().strip()
        return text if text and text == self._resolved_table else None

    def _common_incident_form(self):
        if self.table_equipment.isVisible():
            return self.table_equipment
        if self.dealer_module.isVisible():
            return self.dealer_module
        return None

    def _sync_common_incident_game_id(self, *_args) -> None:
        form = self._common_incident_form()
        paths = form.images.paths if form is not None else self.images.paths
        gid = self.game_id_entry.text().strip() or _game_id_from_images(paths)
        has = bool(gid)
        self.table_equipment.set_has_game_id(has)
        self.dealer_module.set_has_game_id(has)

    def _issue_changed(self, *_args) -> None:
        issue = self.issue.currentText()
        self.zones.set_history_game_type(self._game_type)
        self.winning_number.set_history_game_type(self._game_type)
        self.scalable_bj.set_history_game_type(self._game_type)
        self.table_equipment.set_history_game_type(self._game_type)
        self.dealer_module.set_history_game_type(self._game_type)
        self.zones.set_issue(issue)
        self.ball_frame.setVisible(issue == "Ball fell back into the bulb")
        self.undo_cb.setVisible(issue == "Balls not floating")
        self.shaker_frame.setVisible(issue == "Shaker issue")
        self.winning_number.set_for_issue(issue)
        self.integrity_signal.set_for_issue(issue)
        self.scalable_bj.set_for_issue(issue)
        self.table_equipment.set_for_issue(issue)
        self.dealer_module.set_for_issue(issue)
        common = issue in (
            (TableEquipmentMonitor.ISSUE_LABEL,)
            + DealerModuleBrowserCrash.ISSUE_LABELS
        )
        # Common forms have their own drop zone + unavailability; Game ID stays optional.
        self._images_block.setVisible(not common)
        self._sync_common_incident_game_id()

    def _apply_issue_types(self) -> None:
        if not self._game_type:
            values = ["Enter a table number"]
        else:
            values = issue_types.choices(self._game_type, self.roulette_sel.value()) or ["(no issue types)"]
        current = self.issue.currentText()
        self.issue.blockSignals(True)
        self.issue.clear()
        self.issue.addItems(values)
        self.issue.setCurrentText(current if current in values else values[0])
        self.issue.blockSignals(False)
        roulette = bool(self._game_type) and issue_types.is_roulette(self._game_type)
        self.roulette_sel.setVisible(roulette)
        blackjack = bool(self._game_type) and issue_types.is_blackjack(self._game_type)
        self.blackjack_downtime.setVisible(blackjack)
        if not blackjack:
            self.start_edit.setText("")
            self.end_edit.setText("")
        self._issue_changed()

    def _on_table_text_changed(self, text: str) -> None:
        table = text.strip()
        if self._lookup_pending and table == self._pending_table:
            return
        if table == self._resolved_table:
            return
        self._lookup_generation += 1
        self._lookup_pending = False
        self._pending_table = ""
        self._resolved_table = None
        self._game_type = ""
        self.game_type_entry.clear()
        self._apply_issue_types()

    def _lookup_entered_table(self) -> None:
        table = self.table.text().strip()
        if not table or table == self._resolved_table or (self._lookup_pending and table == self._pending_table):
            return
        self._lookup_generation += 1
        generation = self._lookup_generation
        self._lookup_pending = True
        self._pending_table = table
        self.create_btn.setEnabled(False)
        self.game_type_entry.setText("Looking up table…")
        self.issue.blockSignals(True)
        self.issue.clear()
        self.issue.addItem("Looking up table…")
        self.issue.blockSignals(False)

        def complete(entry):
            if generation != self._lookup_generation or self.table.text().strip() != table:
                return
            self._lookup_pending = False
            self.create_btn.setEnabled(True)
            game_type = ""
            if entry and len(entry) >= 6:
                game_type = str(entry[5] or "").strip()
            if not game_type:
                self._resolved_table = None
                self._game_type = ""
                self.game_type_entry.setText("(not in tables.csv)")
                self._apply_issue_types()
                return
            self._resolved_table = table
            self._game_type = game_type
            self.game_type_entry.setText(game_type)
            if issue_types.is_roulette(game_type):
                variant = "Lightning Roulette" if issue_types.is_lightning_roulette(game_type) else "Roulette"
                self.roulette_sel.set_value(variant)
            self.undo_cb.setChecked(True)
            for cb in self.shaker_cbs:
                cb.setChecked(False)
            self.winning_number.reset()
            self.integrity_signal.reset()
            self.scalable_bj.reset()
            self.table_equipment.reset()
            self.dealer_module.reset()
            self.ball_resolution.setCurrentText("Canceled")
            self._apply_issue_types()

        def failed(exc):
            if generation != self._lookup_generation:
                return
            self._lookup_pending = False
            self.create_btn.setEnabled(True)
            self._resolved_table = None
            self._game_type = ""
            self.game_type_entry.setText("(lookup failed)")
            self._apply_issue_types()
            util.error(self, "Table lookup", f"Could not look up table {table}: {exc}")

        run_job(lambda: backend._lookup_table(table), complete, failed)

    # ---------------- GAT scrape / crop ---------------- #
    def _on_images_changed(self) -> None:
        if not self.images.paths:
            return
        try:
            detected = _game_id_from_images(self.images.paths)
            if detected:
                current = self.game_id_entry.text().strip()
                if current.casefold() != detected.casefold():
                    self.game_id_entry.setText(detected)
                # Avoid restarting watches when auto-attach adds the GAT crop itself.
                if self._gat_opened_for.casefold() == detected.casefold():
                    self._try_fill_game_ts()
                    self._try_attach_gat_crop()
                    return
                self._start_gat_for_game_id(detected)
                return
            self._try_attach_gat_crop()
        except Exception:  # noqa: BLE001
            logger.exception("Game image change / GAT hook failed")

    def _on_game_id_edited(self) -> None:
        game_id = self.game_id_entry.text().strip()
        if game_id:
            self._start_gat_for_game_id(game_id)

    def _start_gat_for_game_id(self, game_id: str) -> None:
        """Open GAT / arm watches. Soft-fails if TFA is missing or misbehaving."""
        gid = str(game_id or "").strip()
        if not gid:
            return
        try:
            same = self._gat_opened_for.casefold() == gid.casefold()
            connected = False
            try:
                connected = bool(extension_bridge.extension_connected())
            except Exception:  # noqa: BLE001
                logger.debug("extension_connected() failed", exc_info=True)
                connected = False
            if not same:
                self._gat_opened_for = gid
                self._gat_crop_attached = ""
                if not self.game_ts_entry.text().strip():
                    if connected:
                        self.game_ts_entry.setPlaceholderText("Waiting for GAT scrape…")
                    else:
                        self.game_ts_entry.setPlaceholderText(
                            "TFA not connected — enter timestamp manually"
                        )
                if connected:
                    from signals import _open_gat
                    _open_gat(gid)
                elif not getattr(self, "_tfa_offline_warned", False):
                    self._tfa_offline_warned = True
                    logger.info(
                        "Game GAT skipped — Ticket Factory Assist not connected (gameId=%s)",
                        gid,
                    )
                    util.warning(
                        self,
                        "Ticket Factory Assist",
                        "Ticket Factory Assist is not connected.\n\n"
                        "You can still create the ticket — enter the Game Timestamp "
                        "manually (and add screenshots). Install/update TFA in Settings "
                        "when you want auto scrape.",
                    )
            self._game_ts_watch_gen += 1
            gen = self._game_ts_watch_gen
            # Without TFA, polling is pointless noise — one try only for leftover files.
            if not self.game_ts_entry.text().strip():
                self._arm_game_ts_watch(gen, max_tries=40 if connected else 1)
            self._arm_gat_crop_watch(gen, max_tries=40 if connected else 1)
        except Exception:  # noqa: BLE001
            logger.exception("Game GAT start failed for gameId=%s", gid)
            if not self.game_ts_entry.text().strip():
                self.game_ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")

    def _retry_gat_capture(self) -> None:
        game_id = self.game_id_entry.text().strip() or _game_id_from_images(self.images.paths)
        if not game_id:
            util.warning(self, "Retry", "Add a game-ID image or enter a game ID first.")
            return
        try:
            if not extension_bridge.extension_connected():
                util.warning(
                    self,
                    "Retry",
                    "Ticket Factory Assist is not connected.\n"
                    "Install/update it in Settings, or enter the timestamp manually.",
                )
                return
            previous = extension_bridge.lookup_gat_crop(game_id)
            if previous is not None:
                prev = os.path.abspath(str(previous))
                self.images.paths[:] = [
                    p for p in self.images.paths if os.path.abspath(p) != prev
                ]
                self.images._refresh()
            self._gat_crop_attached = ""
            self._gat_opened_for = ""
            self.game_id_entry.setText(game_id)
            self.game_ts_entry.setText("")
            self.game_ts_entry.setPlaceholderText("Waiting for GAT scrape…")
            if not extension_bridge.retry_gat_scrape_and_capture(game_id):
                util.warning(self, "Retry", "Could not reach Ticket Factory Assist.")
                return
            self._gat_opened_for = game_id
            self._game_ts_watch_gen += 1
            gen = self._game_ts_watch_gen
            self._arm_game_ts_watch(gen)
            self._arm_gat_crop_watch(gen)
            logger.info("Game Retry GAT scrape/screenshot for gameId=%s", game_id)
        except Exception:  # noqa: BLE001
            logger.exception("Game Retry GAT failed for gameId=%s", game_id)
            util.warning(self, "Retry", "GAT retry failed. Enter the timestamp manually.")

    def _try_fill_game_ts(self) -> bool:
        game_id = self.game_id_entry.text().strip()
        if not game_id or self.game_ts_entry.text().strip():
            return bool(self.game_ts_entry.text().strip())
        try:
            start = extension_bridge.lookup_game_start(game_id)
        except Exception:  # noqa: BLE001
            logger.debug("lookup_game_start raised", exc_info=True)
            return False
        if not start:
            return False
        formatted = extension_bridge.format_payout_timestamp({"gameStart": start}) or start
        self.game_ts_entry.setText(formatted)
        self.game_ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
        logger.info("Game timestamp from GAT scrape: gameId=%s ts=%s", game_id, formatted)
        return True

    def _arm_game_ts_watch(self, generation: int, tries: int = 0, max_tries: int = 40) -> None:
        if generation != self._game_ts_watch_gen:
            return
        try:
            if self._try_fill_game_ts():
                return
        except Exception:  # noqa: BLE001
            logger.debug("Game timestamp watch tick failed", exc_info=True)
            return
        if tries >= max_tries:
            if not self.game_ts_entry.text().strip():
                self.game_ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
            return
        QTimer.singleShot(
            400,
            lambda: self._arm_game_ts_watch(generation, tries + 1, max_tries),
        )

    def _try_attach_gat_crop(self) -> bool:
        game_id = self.game_id_entry.text().strip()
        if not game_id:
            return False
        try:
            path = extension_bridge.lookup_gat_crop(game_id)
        except Exception:  # noqa: BLE001
            logger.debug("lookup_gat_crop raised", exc_info=True)
            return False
        if path is None:
            return False
        abs_path = os.path.abspath(str(path))
        already = any(os.path.abspath(p) == abs_path for p in self.images.paths)
        if already and self._gat_crop_attached.casefold() == game_id.casefold():
            return True
        if not already:
            try:
                self.images.add_paths([abs_path])
                prefs = backend.load_signals_preferences()
                if prefs.get("signal_gat_crop_save_desktop"):
                    extension_bridge.copy_gat_crop_to_desktop(
                        game_id, self.game_ts_entry.text().strip()
                    )
                logger.info(
                    "Game auto-attached GAT crop for gameId=%s path=%s", game_id, abs_path
                )
            except Exception:  # noqa: BLE001
                logger.exception("Game GAT crop attach failed for gameId=%s", game_id)
                return False
        self._gat_crop_attached = game_id
        return True

    def _arm_gat_crop_watch(self, generation: int, tries: int = 0, max_tries: int = 40) -> None:
        if generation != self._game_ts_watch_gen:
            return
        try:
            if self._try_attach_gat_crop():
                return
        except Exception:  # noqa: BLE001
            logger.debug("Game crop watch tick failed", exc_info=True)
            return
        if tries >= max_tries:
            return
        QTimer.singleShot(
            400,
            lambda: self._arm_gat_crop_watch(generation, tries + 1, max_tries),
        )

    def create_ticket(self) -> None:
        logger.info("Button pressed: Create Ticket (Game)")
        table = self.current_table()
        if table is None:
            util.warning(self, "Ticket", "Enter a table number and wait for the game type lookup.")
            return
        game_type = self._game_type
        issue_label = self.issue.currentText()
        values = issue_types.choices(game_type, self.roulette_sel.value())
        if not issue_label or issue_label not in values or issue_label.startswith("("):
            util.error(self, "Ticket", f"No valid issue type for game type “{game_type}”.")
            return
        issue_type = issue_types.jira_issue_type(
            game_type, issue_label, undo_balls=self.undo_cb.isChecked(),
        )
        if issue_type is None:
            util.info(self, "Ticket", f"Jira field mapping is not implemented yet for: {issue_label}")
            return
        shakers = [i for i, cb in enumerate(self.shaker_cbs, 1) if cb.isChecked()]
        if issue_type == "shaker_issue" and not shakers:
            util.error(self, "Ticket", "Select at least one shaker number.")
            return
        winning_number = None
        if issue_type == "roulette_winning_not_captured":
            winning_number = self.winning_number.selection()
            if winning_number is None:
                util.error(
                    self,
                    "Ticket",
                    "Select Auto Capture and/or Nano-Poler. "
                    "If Auto Capture is on, tick at least one action.",
                )
                return
        integrity_signal = None
        if issue_type == "integrity_signal_false":
            integrity_signal = self.integrity_signal.selection()
            if integrity_signal is None:
                util.error(
                    self,
                    "Ticket",
                    "Tick at least one INTEGRITY signal and at least one action taken.",
                )
                return
        card_issue = None
        if issue_type in ("sbj_trap_door", "sbj_disposal_box"):
            card_issue = self.scalable_bj.selection(issue_label)
            if card_issue is None:
                util.error(self, "Ticket", "Select Cards Blue or Red and complete the trap door options.")
                return
        table_equipment = None
        dealer_module = None
        common_sel = None
        if issue_type == "table_equipment_monitor_video":
            self._sync_common_incident_game_id()
            table_equipment = self.table_equipment.selection()
            common_sel = table_equipment
            if table_equipment is None:
                util.error(
                    self,
                    "Ticket",
                    "Tick at least one affected component and enter unavailability start/end.",
                )
                return
        elif issue_type in ("dealer_module_browser_crash", "dealer_module_dm_closed"):
            self._sync_common_incident_game_id()
            dealer_module = self.dealer_module.selection()
            common_sel = dealer_module
            if dealer_module is None:
                util.error(
                    self,
                    "Ticket",
                    "Tick Module and enter unavailability start/end.",
                )
                return
        description = self.zones.description()
        if description is None:
            util.error(self, "Ticket", "Select the required sensor zones.")
            return
        typed_description = (
            description
            if backend.load_pachinko_description_mode() == "description" and description.strip()
            else ""
        )
        if issue_type == "roulette_winning_not_captured":
            description = self.winning_number.optional_description()
            typed_description = description
        elif issue_type in ("sbj_trap_door", "sbj_disposal_box"):
            description = self.scalable_bj.optional_description()
            typed_description = description
        elif issue_type == "table_equipment_monitor_video":
            description = (table_equipment or {}).get("description") or self.table_equipment.optional_description()
            typed_description = description
        elif issue_type in ("dealer_module_browser_crash", "dealer_module_dm_closed"):
            description = (dealer_module or {}).get("description") or self.dealer_module.optional_description()
            typed_description = description
        if issue_type == "ball_fell_into_bulb" and self.ball_resolution.currentText() == "Resolved":
            issue_type = "ball_fell_into_bulb_resolved"
            description = "Game resumed as the ball was still in the tube."
            typed_description = ""
        if typed_description:
            util.note_description_used(typed_description, section="game", game_type=game_type)

        if common_sel is not None:
            form = self._common_incident_form()
            images = list(form.images.paths) if form is not None else []
            game_id = self.game_id_entry.text().strip() or _game_id_from_images(images)
            game_ts = self.game_ts_entry.text().strip()
            if game_id and game_ts and not re.fullmatch(
                r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", game_ts, re.I
            ):
                util.error(self, "Ticket", "Game timestamp must look like YYYY-MM-DD HH:MM:SS UTC.")
                self.game_ts_entry.setFocus()
                return
            if not game_id:
                game_ts = ""
            start_time = common_sel["start"]
            end_time = common_sel["end"]
            if not util.valid_time_range(self, start_time, end_time):
                return
            logger.info(
                "Common incident times: start=%s end=%s game_id=%s issue=%s",
                start_time, end_time, game_id or "(none)", issue_label,
            )
        else:
            images = list(self.images.paths)
            game_id = self.game_id_entry.text().strip() or _game_id_from_images(images)
            if not game_id:
                util.error(self, "Ticket", "Add a game-ID image (24-hex filename) or enter a Game ID.")
                self.game_id_entry.setFocus()
                return
            game_ts = self.game_ts_entry.text().strip()
            if game_ts and not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", game_ts, re.I):
                util.error(self, "Ticket", "Game timestamp must look like YYYY-MM-DD HH:MM:SS UTC.")
                self.game_ts_entry.setFocus()
                return

            # Start/end time come from the two timestamped screenshots
            timed = []
            for image in images:
                t = util.parse_time_from_filename(image)
                if t:
                    timed.append((t, image))
            timed.sort()
            if len(timed) < 2:
                logger.warning("Need at least 2 images with a timestamp in the name, found %d: %s",
                               len(timed), [Path(i).name for i in images])
                util.warning(self, "Ticket",
                             "Add at least 2 images with a timestamp in the file name "
                             "(e.g. 2026-01-31_12-30-45).")
                return
            if len(timed) > 2:
                logger.info("%d timestamped images found; using the 2 earliest for downtime, "
                            "the rest are only uploaded: %s",
                            len(timed), [Path(img).name for _, img in timed[2:]])
            start_time = timed[0][0].strftime("%Y-%m-%d %H:%M")
            end_time = timed[1][0].strftime("%Y-%m-%d %H:%M")
            if issue_types.is_blackjack(game_type):
                manual_start = self.start_edit.text().strip()
                manual_end = self.end_edit.text().strip()
                if manual_start or manual_end:
                    start_time, end_time = manual_start, manual_end
            if not util.valid_time_range(self, start_time, end_time):
                return
            logger.info("Game times from file names: start=%s end=%s", start_time, end_time)

            # Move the game-ID image (24 hex chars) to the front when present.
            for i, image in enumerate(images):
                if _GAME_ID_FILE_RE.match(Path(image).name):
                    images.insert(0, images.pop(i))
                    break

        job = {
            "table": table,
            "issue_type": issue_label,
            "issue_id": issue_type,
            "description": description,
            "shakers": shakers,
            "winning_number": winning_number,
            "integrity_signal": integrity_signal,
            "card_issue": card_issue,
            "table_equipment": table_equipment,
            "dealer_module": dealer_module,
            "start": start_time,
            "end": end_time,
            "images": images,
            "game_id": game_id,
            "game_ts": game_ts,
        }

        # Form is free for the next ticket right away.
        # Clear game id before images — otherwise images.clear() re-attaches GAT_{id}.
        self._game_ts_watch_gen += 1
        self._gat_crop_attached = ""
        self._gat_opened_for = ""
        self._tfa_offline_warned = False
        self.game_id_entry.setText("")
        self.game_ts_entry.setText("")
        self.game_ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
        self.issue.setCurrentIndex(0)
        self.zones.reset()
        self.winning_number.reset()
        self.integrity_signal.reset()
        self.scalable_bj.reset()
        self.table_equipment.reset()
        self.dealer_module.reset()
        self.images.clear()
        self.start_edit.setText("")
        self.end_edit.setText("")

        self._enqueue(job)

    # ---------------- queue ---------------- #
    def _enqueue(self, job: dict) -> None:
        self._queue.append(job)
        logger.info("Queued ticket for table %s (%d waiting)", job["table"], len(self._queue))
        self._update_status()
        self._pump()

    def _pump(self) -> None:
        if self._running or not self._queue:
            return
        job = self._queue.popleft()
        self._running = True
        self._update_status()
        run_job(
            lambda: self._execute(job),
            lambda rc, j=job: self._on_done(j, rc),
            lambda _e, j=job: self._on_done(j, -1),
        )

    @staticmethod
    def _execute(job: dict) -> int:
        """Runs in the worker thread. Uses only the job snapshot, never widgets."""
        images = list(job["images"] or [])
        game_id = str(job.get("game_id") or "").strip()
        if not game_id and images:
            game_id = Path(images[0]).stem
        timestamp = str(job.get("game_ts") or "").strip()
        if not timestamp and game_id and images:
            try:
                import ImageRecognition  # noqa: E402
                timestamp = ImageRecognition.run(images[0]) or ""
            except Exception:  # noqa: BLE001
                logger.exception("ImageRecognition failed; creating ticket without timestamp")
                timestamp = ""
        return backend.gameIssue(
            job["table"], job["start"], job["end"], game_id,
            job["issue_id"], timestamp, images, description=job["description"],
            shakers=job.get("shakers"),
            winning_number=job.get("winning_number"),
            card_issue=job.get("card_issue"),
            table_equipment=job.get("table_equipment"),
            dealer_module=job.get("dealer_module"),
            integrity_signal=job.get("integrity_signal"),
        )

    def _on_done(self, job: dict, rc: int) -> None:
        self._running = False
        if rc == 0:
            self._created.append(job)
            util.play_sound()
            try:
                extension_bridge.trash_ticket_screenshots(
                    str(job.get("game_id") or ""),
                    job.get("images") or [],
                    game_start=str(job.get("game_ts") or ""),
                )
            except Exception:  # noqa: BLE001
                logger.exception("trash_ticket_screenshots failed after Game create")
        else:
            self._failed.append((job, rc))
        if self._queue:
            self._update_status()
            self._pump()
        else:
            self._finish_batch()

    # ---------------- summary ---------------- #
    def _finish_batch(self) -> None:
        created, failed = self._created, self._failed
        self._created, self._failed = [], []
        self.status.hide()
        self.progress.hide()
        logger.info("Batch finished: %d created, %d failed", len(created), len(failed))

        if not failed:
            util.show_tickets_created_popup()
            return

        util.play_nudge_sound()
        tables = sorted({j["table"] for j, _ in failed})
        failed_jobs = [j for j, _ in failed]
        retry = lambda *_: [self._enqueue(j) for j in failed_jobs]
        if all(rc == -2 for _, rc in failed):
            util.show_jira_timeout_popup(tables, on_retry=retry)
        else:
            util.show_ticket_bad_request_popup(tables, on_retry=retry)
