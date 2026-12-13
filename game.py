"""Game screen: look up a table's game type, then create a game-issue ticket."""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt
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

import issue_types  # noqa: E402
import util  # noqa: E402
from util import (  # noqa: E402
    DateTimeEdit,
    ImagePicker,
    Page,
    SegmentedButton,
    SensorZones,
    bold,
    button,
    label,
    make_header,
    run_job,
)
from collections import deque

logger = logging.getLogger(__name__)

GAME_SIZE = (420, 640)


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
        lay.addSpacing(4)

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

    def _issue_changed(self, *_args) -> None:
        issue = self.issue.currentText()
        self.zones.set_history_game_type(self._game_type)
        self.zones.set_issue(issue)
        self.ball_frame.setVisible(issue == "Ball fell back into the bulb")
        self.undo_cb.setVisible(issue == "Balls not floating")
        self.shaker_frame.setVisible(issue == "Shaker issue")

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
        description = self.zones.description()
        if description is None:
            util.error(self, "Ticket", "Select the required sensor zones.")
            return
        typed_description = (
            description
            if backend.load_pachinko_description_mode() == "description" and description.strip()
            else ""
        )
        if issue_type == "ball_fell_into_bulb" and self.ball_resolution.currentText() == "Resolved":
            issue_type = "ball_fell_into_bulb_resolved"
            description = "Game resumed as the ball was still in the tube."
            typed_description = ""
        if typed_description:
            util.note_description_used(typed_description, section="game", game_type=game_type)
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
        if issue_types.is_blackjack(game_type):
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
            "issue_type": issue_label,
            "issue_id": issue_type,
            "description": description,
            "shakers": shakers,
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
            shakers=job.get("shakers"),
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
