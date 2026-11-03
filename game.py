"""Game screen (Crazy Pachinko, table 1208): zones + screenshots + backend.gameIssue."""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QCompleter, QVBoxLayout

import backend  # noqa: E402

import issue_types  # noqa: E402
import util  # noqa: E402
from util import ImagePicker, Page, SensorZones, bold, button, make_header, run_job  # noqa: E402

logger = logging.getLogger(__name__)

GAME_SIZE = (420, 600)
TABLE_ISSUE_TYPES = {
    "1200": issue_types.BACBO_ISSUE_TYPES,
    "1203": issue_types.BALL_GAME_ISSUE_TYPES,
    "1207": issue_types.BALL_GAME_ISSUE_TYPES,
    "1208": issue_types.GAME_ISSUE_TYPES,
    "1650": issue_types.BACBO_ISSUE_TYPES,
    "1655": issue_types.BACBO_ISSUE_TYPES,
}


class GamePage(Page):
    def __init__(self):
        super().__init__(GAME_SIZE)
        self._busy = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        lay.addWidget(make_header("Game", button("Back", self.go_back.emit, width=80)))
        lay.addSpacing(8)

        lay.addWidget(bold("Table"))
        self.table = QComboBox()
        self.table.setFixedWidth(280)
        self.table.setEditable(True)
        self.table.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.table.addItems(list(TABLE_ISSUE_TYPES))
        completer = QCompleter(list(TABLE_ISSUE_TYPES), self.table)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.table.setCompleter(completer)
        self.table.setCurrentText("1208")
        lay.addWidget(self.table, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(10)

        lay.addWidget(bold("Issue type"))
        self.issue = QComboBox()
        self.issue.setFixedWidth(280)
        self.issue.currentTextChanged.connect(lambda t: self.zones.set_issue(t))
        lay.addWidget(self.issue, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(10)

        self.zones = SensorZones()
        lay.addWidget(self.zones)
        lay.addSpacing(8)

        lay.addWidget(bold("Images"))
        self.images = ImagePicker(110, 90)
        lay.addWidget(self.images)
        lay.addSpacing(4)

        self.create_btn = button("Create Ticket", self.create_ticket, "big", 160, 36)
        lay.addWidget(self.create_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)
        self.table.currentIndexChanged.connect(lambda _i: self._on_table_changed())
        self._on_table_changed()

    def current_table(self) -> str | None:
        text = self.table.currentText().strip()
        return text if text in TABLE_ISSUE_TYPES else None

    def _on_table_changed(self) -> None:
        table = self.current_table()
        if table is None:
            return
        self.issue.blockSignals(True)
        try:
            self.issue.clear()
            self.issue.addItems(TABLE_ISSUE_TYPES[table])
        finally:
            self.issue.blockSignals(False)
        self.zones.reset()
        self.zones.set_issue(self.issue.currentText())

    def create_ticket(self) -> None:
        logger.info("Button pressed: Create Ticket (Game)")
        if self._busy:
            return
        table = self.current_table()
        if table is None:
            util.warning(self, "Ticket", "Select a valid table (1200, 1203, 1207, 1208, 1650 or 1655).")
            return
        issue_type = self.issue.currentText()
        description = issue_types.sensor_description(issue_type, self.zones.top(), self.zones.bottom())
        if description is None:
            logger.info("No sensor zones selected; creating ticket without a description")
            description = ""
        images = list(self.images.paths)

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
        if not util.valid_time_range(self, start_time, end_time):
            return
        logger.info("Game times from file names: start=%s end=%s", start_time, end_time)

        # Move the game-ID image (24 hex chars) to the front
        pattern = re.compile(r"^[0-9a-fA-F]{24}\.")
        for i, image in enumerate(images):
            if pattern.match(Path(image).name):
                images.insert(0, images.pop(i))
                break

        self._busy = True
        self.create_btn.setEnabled(False)
        util.show_creating_overlay()

        def work():
            try:
                import ImageRecognition  # noqa: E402  (parent repo; needs pytesseract)

                timestamp = ImageRecognition.run(images[0])
            except Exception:  # noqa: BLE001
                logger.exception("ImageRecognition failed; creating ticket without timestamp")
                timestamp = ""
            return backend.gameIssue(
                GAME_TABLE, start_time, end_time, Path(images[0]).stem,
                issue_types.GAME_ISSUE_IDS[issue_type], timestamp, images, description=description,
            )

        def finish(rc):
            try:
                if rc == 0:
                    self.issue.setCurrentIndex(0)
                    self.zones.reset()
                    self.images.clear()
                    util.play_sound()
                    util.show_tickets_created_popup()
                elif rc == -2:
                    util.play_nudge_sound()
                    util.show_jira_timeout_popup([GAME_TABLE], on_retry=lambda *_: self.create_ticket())
                else:
                    util.play_nudge_sound()
                    util.show_ticket_bad_request_popup([GAME_TABLE], on_retry=lambda *_: self.create_ticket())
            finally:
                util.hide_creating_overlay(force=True)
                self._busy = False
                self.create_btn.setEnabled(True)

        run_job(work, finish, lambda _e: finish(-1))
