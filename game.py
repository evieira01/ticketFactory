"""Game screen (Crazy Pachinko, table 1208): zones + screenshots + backend.gameIssue."""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QCompleter, QFrame, QProgressBar, QScrollArea, QVBoxLayout, QWidget

import backend  # noqa: E402

import issue_types  # noqa: E402
import util  # noqa: E402
from util import DateTimeEdit, ImagePicker, Page, SensorZones, bold, button, label, make_header, run_job  # noqa: E402
from collections import deque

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
# Labels for description-history buckets (same families as Signals game types).
TABLE_HISTORY_GAME_TYPE = {
    "1200": "Bac Bo",
    "1203": "Balloon Race",
    "1207": "Mega Ball",
    "1208": "Crazy Pachinko",
    "1650": "Bac Bo",
    "1655": "Bac Bo",
}


class GamePage(Page):
    def __init__(self):
        super().__init__(GAME_SIZE)
        self._queue: deque[dict] = deque()
        self._running = False
        self._created: list[dict] = []
        self._failed: list[tuple[dict, int]] = []
        self._lookup_generation = 0
        self._lookup_pending = False
        self._resolved_blackjack_table = None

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

        lay.addWidget(bold("Images"))
        self.images = ImagePicker(110, 90)
        lay.addWidget(self.images)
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
        self.table.currentTextChanged.connect(self._on_table_changed)
        self.table.lineEdit().editingFinished.connect(self._lookup_entered_table)
        self._on_table_changed()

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
        text = self.table.currentText().strip()
        return text if text in TABLE_ISSUE_TYPES or text == self._resolved_blackjack_table else None

    def _history_game_type(self) -> str:
        table = self.table.currentText().strip()
        if table == self._resolved_blackjack_table:
            return "Blackjack"
        return TABLE_HISTORY_GAME_TYPE.get(table, "")

    def _on_table_changed(self, *_args) -> None:
        self._lookup_generation += 1
        self._lookup_pending = False
        self._resolved_blackjack_table = None
        self.create_btn.setEnabled(True)
        table = self.table.currentText().strip()
        self.issue.blockSignals(True)
        try:
            self.issue.clear()
            self.issue.addItems(TABLE_ISSUE_TYPES.get(table, []))
        finally:
            self.issue.blockSignals(False)
        self.blackjack_downtime.hide()
        self.start_edit.setText("")
        self.end_edit.setText("")
        self.zones.reset()
        self.zones.set_history_game_type(self._history_game_type())
        self.zones.set_issue(self.issue.currentText())

    def _lookup_entered_table(self) -> None:
        table = self.table.currentText().strip()
        if not table or table in TABLE_ISSUE_TYPES or table == self._resolved_blackjack_table or self._lookup_pending:
            return
        self._lookup_generation += 1
        generation = self._lookup_generation
        self._lookup_pending = True
        self.create_btn.setEnabled(False)
        self.issue.clear()
        self.issue.addItem("Looking up table…")

        def complete(entry):
            if generation != self._lookup_generation or self.table.currentText().strip() != table:
                return
            self._lookup_pending = False
            self.create_btn.setEnabled(True)
            self.issue.clear()
            if not entry or len(entry) < 6 or not issue_types.is_blackjack(entry[5]):
                self.issue.addItem("(Blackjack table not found)")
                return
            self._resolved_blackjack_table = table
            self.issue.addItems(issue_types.BLACKJACK_ISSUE_TYPES)
            self.blackjack_downtime.show()
            self.zones.set_history_game_type(self._history_game_type())
            self.zones.set_issue(self.issue.currentText())

        def failed(exc):
            if generation != self._lookup_generation:
                return
            self._lookup_pending = False
            self.create_btn.setEnabled(True)
            self.issue.clear()
            self.issue.addItem("(table lookup failed)")
            util.error(self, "Table lookup", f"Could not look up table {table}: {exc}")

        run_job(lambda: backend._lookup_table(table), complete, failed)

    def create_ticket(self) -> None:
        logger.info("Button pressed: Create Ticket (Game)")
        table = self.current_table()
        if table is None:
            util.warning(self, "Ticket", "Select a supported table or enter a Blackjack table number and wait for lookup.")
            return
        issue_type = self.issue.currentText()
        description = self.zones.description()
        if description is None:
            logger.info("No sensor zones selected; creating ticket without a description")
            description = ""
        if (
            backend.load_pachinko_description_mode() == "description"
            and description.strip()
        ):
            util.note_description_used(
                description, section="game", game_type=self._history_game_type()
            )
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
        if table == self._resolved_blackjack_table:
            manual_start = self.start_edit.text().strip()
            manual_end = self.end_edit.text().strip()
            if manual_start or manual_end:
                start_time, end_time = manual_start, manual_end
        if not util.valid_time_range(self, start_time, end_time):
            return
        logger.info("Game times from file names: start=%s end=%s", start_time, end_time)

        # Move the game-ID image (24 hex chars) to the front
        pattern = re.compile(r"^[0-9a-fA-F]{24}\.")
        for i, image in enumerate(images):
            if pattern.match(Path(image).name):
                images.insert(0, images.pop(i))
                break

        job = {
            "table": table,
            "issue_type": issue_type,
            "issue_id": (issue_types.jira_issue_type("blackjack", issue_type)
                         if table == self._resolved_blackjack_table else issue_types.GAME_ISSUE_IDS[issue_type]),
            "description": description,
            "start": start_time,
            "end": end_time,
            "images": images,
        }

        # Form is free for the next ticket right away
        self.issue.setCurrentIndex(0)
        self.zones.reset()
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
        images = job["images"]
        try:
            import ImageRecognition  # noqa: E402
            timestamp = ImageRecognition.run(images[0])
        except Exception:  # noqa: BLE001
            logger.exception("ImageRecognition failed; creating ticket without timestamp")
            timestamp = ""
        return backend.gameIssue(
            job["table"], job["start"], job["end"], Path(images[0]).stem,
            job["issue_id"], timestamp, images, description=job["description"],
        )

    def _on_done(self, job: dict, rc: int) -> None:
        self._running = False
        if rc == 0:
            self._created.append(job)
            util.play_sound()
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
