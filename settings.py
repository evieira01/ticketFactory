"""Settings: PAT save/verify, studio location select, table update.

``PatSection`` / ``LocationsPanel`` are reusable widgets: the main menu embeds the location panel
and opens ``PatDialog``; ``SettingsPage`` combines both on one screen.
"""

from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QLabel,
    QRadioButton,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import backend  # noqa: E402
import fetch  # noqa: E402
import extension_bridge  # noqa: E402

import theme  # noqa: E402
import util  # noqa: E402
from util import Page, bold, button, label, make_header, run_job  # noqa: E402

logger = logging.getLogger(__name__)

SETTINGS_SIZE = (440, 380)
_FETCH_WARNING = "Note: if tables update takes more than 1min 30s, Jira might be experiencing issues."


# ====================================================================== #
#                                  PAT                                   #
# ====================================================================== #
class PatSection(QWidget):
    """PAT entry with Save and Verify. Emits ``status_changed('empty'|'ok'|'invalid')``."""

    status_changed = pyqtSignal(str)

    def __init__(self, compact: bool = False):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(bold("PAT Settings"), 0, Qt.AlignmentFlag.AlignHCenter if compact else Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(label("Enter PAT:"))
        self.entry = QLineEdit()
        self.entry.setEchoMode(QLineEdit.EchoMode.Password)
        existing = None
        try:
            existing = backend.getPAT()
        except Exception:  # noqa: BLE001
            logger.exception("Could not read PAT from keyring")
        if existing:
            self.entry.setText(existing)
        lay.addWidget(self.entry)
        row = QHBoxLayout()
        row.addWidget(button("Save", self.save, width=90))
        row.addWidget(button("Verify", self.verify, "secondary", 90))
        row.addStretch(1)
        lay.addLayout(row)
        self.status = label("", wrap=True)
        lay.addWidget(self.status)

    def reload(self) -> None:
        try:
            existing = backend.getPAT()
        except Exception:  # noqa: BLE001
            existing = None
        self.entry.setText(existing or "")

    def save(self) -> None:
        new_pat = self.entry.text().strip()
        try:
            backend.setPAT(new_pat)
        except Exception as e:  # noqa: BLE001
            logger.warning("setPAT failed/ignored: %s", e)
        logger.info("PAT saved from UI")
        self.status.setText("PAT saved." if new_pat else "PAT cleared.")
        self.status.setStyleSheet(f"color: {theme.OK_TEXT};")
        self.status_changed.emit("empty" if not new_pat else "unknown")
        self.verify()

    def verify(self) -> None:
        self.status.setText("Verifying…")
        self.status.setStyleSheet(f"color: {theme.MUTED_TEXT};")

        def done(status):
            texts = {
                "ok": ("PAT verified (Jira accepted it).", theme.OK_TEXT),
                "empty": ("No PAT stored.", theme.ERR_TEXT),
            }
            text, color = texts.get(status, ("PAT stored but not verified (invalid, expired, or Jira/network "
                                             "problem).", "orange"))
            self.status.setText(text)
            self.status.setStyleSheet(f"color: {color};")
            self.status_changed.emit(status)

        run_job(backend.verifyPatStatus, done, lambda _e: done("invalid"))


class PatDialog(QDialog):
    """Small 'PAT Settings' window opened from the PAT button on the main menu."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PAT Settings")
        self.setFixedSize(320, 210)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 14)
        self.section = PatSection(compact=True)
        lay.addWidget(self.section)
        lay.addStretch(1)
        lay.addWidget(button("Close", self.accept, width=80), 0, Qt.AlignmentFlag.AlignHCenter)


# ====================================================================== #
#                          Locations / tables                            #
# ====================================================================== #
class StudioPickDialog(QDialog):
    def __init__(self, parent, studios: dict):
        super().__init__(parent)
        self.setWindowTitle("Select location")
        self.resize(440, 520)
        self.setModal(True)
        saved = {x["name"] for x in backend.load_studio_locations()}
        self._studios = studios
        self._boxes: dict[str, QCheckBox] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.addWidget(bold("Studios (select any that apply)"))
        for name in sorted(studios, key=str.casefold):
            cb = QCheckBox(name)
            cb.setChecked(name in saved)
            lay.addWidget(cb)
            self._boxes[name] = cb
        lay.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("OK", self.accept, width=100))
        row.addWidget(button("Cancel", self.reject, width=100))
        outer.addLayout(row)

    def picked(self) -> list[dict]:
        return [{"name": n, "bodata_key": self._studios[n]} for n, cb in self._boxes.items() if cb.isChecked()]


class LocationsPanel(QWidget):
    """Locations summary, 'Last update', Select location / Update buttons and the progress bar."""

    busy_changed = pyqtSignal(bool)
    locations_changed = pyqtSignal()
    settings_requested = pyqtSignal()

    def __init__(self, wrap: int = 350, show_settings: bool = False):
        super().__init__()
        self._busy = False
        self._started_at = None
        self._warned = False
        self._studios: dict = {}
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.summary = label("Location(s) selected: none", "small", wrap=True)
        self.summary.setMaximumWidth(wrap)
        self.last_update = label("Last table update: -", "small")
        lay.addWidget(self.summary)
        lay.addWidget(self.last_update)
        lay.addSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(0)
        row.addStretch(1)
        # CTk defaults: Select location width=130, Update width=100, height=28
        self.select_btn = button("Select location", self.select_location, "menuAction", 130, 28)
        self.update_btn = button("Update", self.update_tables, "menuAction", 100, 28)
        row.addWidget(self.select_btn)
        row.addSpacing(8)
        row.addWidget(self.update_btn)
        if show_settings:
            row.addSpacing(8)
            self.settings_btn = button("⚙", self.settings_requested.emit, "menuAction", 32, 28)
            self.settings_btn.setToolTip("Settings")
            self.settings_btn.setAccessibleName("Settings")
            row.addWidget(self.settings_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.progress = QWidget()
        pl = QVBoxLayout(self.progress)
        pl.setContentsMargins(0, 6, 0, 0)
        pl.setSpacing(4)
        self.progress_label = label("Updating tables… (00:00)", "small")
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(300)
        self.warn = label("", "warn", wrap=True)
        pl.addWidget(self.progress_label)
        pl.addWidget(self.bar)
        pl.addWidget(self.warn)
        self.progress.hide()
        lay.addWidget(self.progress)

        self.refresh()

    # ---------------- display ---------------- #
    def refresh(self) -> None:
        locs = backend.load_studio_locations()
        if locs:
            self.summary.setText("Location(s) selected: " + ", ".join(x["name"] for x in locs))
        else:
            self.summary.setText("Location(s) selected: none")
        if backend.load_table_fetch_mode() == "on_demand":
            self.last_update.setText("Tables: On Demand (experimental)")
            self.last_update.setStyleSheet("")
        else:
            ts = fetch.format_tables_csv_mtime()
            try:
                updated_at = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S") if ts else None
            except (TypeError, ValueError):
                updated_at = None
            is_old = bool(updated_at and datetime.now() - updated_at > timedelta(weeks=2))
            suffix = " (older than 2 weeks)" if is_old else ""
            self.last_update.setText(f"Last update: {ts}{suffix}" if ts else "Last update: —")
            self.last_update.setStyleSheet(f"color: {theme.WARN_TEXT};" if is_old else "")

    @property
    def busy(self) -> bool:
        return self._busy

    # ---------------- table update ---------------- #
    def _tick(self) -> None:
        if not self._busy or self._started_at is None:
            return
        elapsed = int(max(0, time.monotonic() - self._started_at))
        mm, ss = divmod(elapsed, 60)
        self.progress_label.setText(f"Updating tables… ({mm:02d}:{ss:02d})")
        if elapsed >= 90 and not self._warned:
            self._warned = True
            self.warn.setText(_FETCH_WARNING)

    def _start_ui(self, *, started_at: float | None = None) -> None:
        self._busy = True
        self._warned = False
        self._started_at = started_at if started_at is not None else time.monotonic()
        self.progress_label.setText("Updating tables… (00:00)")
        self.warn.setText("")
        self.progress.show()
        self._timer.start()
        self.select_btn.setEnabled(False)
        self.update_btn.setEnabled(False)
        self.busy_changed.emit(True)

    def adopt_startup_update(self, update) -> None:
        """Attach the splash-started download and keep progress visible into the main UI."""
        if update is None or self._busy:
            return
        self._startup_update = update
        self._start_ui(started_at=update.started_at)
        self._tick()
        self._startup_poll = QTimer(self)
        self._startup_poll.setInterval(100)
        self._startup_poll.timeout.connect(self._check_startup_update)
        self._startup_poll.start()
        # Finish immediately if the splash-phase download already completed.
        self._check_startup_update()

    def _check_startup_update(self) -> None:
        update = self._startup_update
        if update is None or not update.done.is_set():
            return
        poll = getattr(self, "_startup_poll", None)
        if poll is not None:
            poll.stop()
        self._startup_update = None
        self._finish_ui(update.result)

    def _finish_ui(self, rc: int) -> None:
        self._busy = False
        self._started_at = None
        self._timer.stop()
        self.progress.hide()
        self.select_btn.setEnabled(True)
        self.update_btn.setEnabled(True)
        self.refresh()
        self.busy_changed.emit(False)
        if rc == -2:
            util.error(self, "Tables", "Updating table list was not possible. "
                                       "Please check if there are currently any issues with Jira.")
        elif rc == -1:
            util.error(self, "Tables", "Failed to download tables. Check if PAT is expired if Jira has issues. "
                                       "Close the tables.csv file if open")

    def update_tables(self, *, automatic: bool = False) -> bool:
        if backend.load_table_fetch_mode() == "on_demand":
            if not automatic:
                util.info(self, "Tables", "On Demand looks up tables as needed; no table download is required.")
            return False
        if self._busy:
            return False
        pat = backend.getPAT()
        if not pat:
            if not automatic:
                util.error(self, "PAT", "Configure PAT first (PAT button).")
            return False
        locs = backend.load_studio_locations()
        if not locs:
            if not automatic:
                util.info(self, "Tables", "Select at least one location first.")
            return False
        keys = [x["bodata_key"] for x in locs if x.get("bodata_key")]
        if not keys:
            if not automatic:
                util.info(self, "Tables", "No studio keys in saved preferences.")
            return False
        self._start_ui()

        def work():
            try:
                return fetch.fetchTables(keys, pat)
            except Exception as e:  # noqa: BLE001
                logger.exception("fetchTables failed: %s", e)
                return -1

        run_job(work, self._finish_ui, lambda _e: self._finish_ui(-1))
        return True

    # ---------------- location pick ---------------- #
    def select_location(self) -> None:
        if not self.select_btn.isEnabled():
            return
        pat = backend.getPAT()
        if not pat:
            util.error(self, "PAT", "Configure PAT first (PAT button).")
            return
        self.select_btn.setText("Loading")
        self.select_btn.setEnabled(False)

        run_job(lambda: fetch.fetchStudios(pat), self._on_studios, lambda _e: self._on_studios(None))

    def _on_studios(self, data) -> None:
        self.select_btn.setText("Select location")
        self.select_btn.setEnabled(not self._busy)
        if data is None:
            util.error(self, "Locations",
                       "Failed to fetch studios from Jira. Check if PAT is expired or Jira has issues.")
            return
        self._studios.clear()
        for k, v in (data or {}).items():
            if k is not None and v is not None:
                ks, vs = str(k).strip(), str(v).strip()
                if ks and vs:
                    self._studios[ks] = vs
        if not self._studios:
            util.info(self, "Locations", "No studios were returned.")
            return
        dlg = StudioPickDialog(self, self._studios)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            picked = dlg.picked()
            backend.save_studio_locations(picked)
            self.refresh()
            self.locations_changed.emit()
            try:
                backend.reset_local_timezone_cache()
            except Exception:  # noqa: BLE001
                pass
            if picked and backend.load_table_fetch_mode() == "download_all":
                self.update_tables()


class HiddenSignalsDialog(QDialog):
    """Choose signal names to hide when the Signals filter is enabled."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom hidden signals list")
        self.resize(400, 400)
        self._boxes: dict[str, QCheckBox] = {}
        selected = set(backend.load_hidden_signal_names())
        names = {*backend.DEFAULT_HIDDEN_SIGNAL_NAMES, *selected}
        try:
            names.update(s.get("name", "") for s in extension_bridge.load_active_signals())
            names.update(s.get("name", "") for s in extension_bridge._read_archive_entries())
        except Exception:  # noqa: BLE001
            logger.exception("Could not load signal names for hidden signals settings")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.addWidget(label("Select the signals to hide:"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self._list = QVBoxLayout(body)
        self._list.setContentsMargins(4, 4, 4, 4)
        self._list.addStretch(1)
        for name in sorted((str(name or "") for name in names), key=str.casefold):
            normalized = backend.normalize_signal_name(name)
            self._add_name(name, checked=normalized in selected)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(button("Save", self._save, width=90))
        actions.addWidget(button("Cancel", self.reject, width=90))
        outer.addLayout(actions)

    def _add_name(self, name: str, *, checked: bool = False) -> None:
        name = backend.normalize_signal_name(name)
        if not name or name == "UNKNOWN":
            return
        if name in self._boxes:
            if checked:
                self._boxes[name].setChecked(True)
            return
        box = QCheckBox(name)
        box.setChecked(checked)
        self._boxes[name] = box
        self._list.insertWidget(max(0, self._list.count() - 1), box)

    def _save(self) -> None:
        backend.save_hidden_signal_names([name for name, box in self._boxes.items() if box.isChecked()])
        self.accept()


class SettingsPage(Page):
    """Application settings available from the main menu."""

    table_fetch_mode_changed = pyqtSignal()

    def __init__(self):
        super().__init__(SETTINGS_SIZE)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 10, 20, 10)
        lay.addWidget(make_header("Settings", button("Back", self.go_back.emit, width=80)))
        lay.addSpacing(10)

        lay.addWidget(bold("Pachinko"))
        lay.addWidget(label("Sensor malfunction description:"))
        self.pachinko_modes = QButtonGroup(self)
        choices = (("zones", "Zones"), ("description", "Description"), ("none", ""))
        selected = backend.load_pachinko_description_mode()
        row = QHBoxLayout()
        row.setSpacing(24)
        for mode, title in choices:
            choice = QRadioButton(title)
            choice.setStyleSheet("QRadioButton { spacing: 3px; }")
            choice.setProperty("pachinko_mode", mode)
            choice.setChecked(mode == selected)
            self.pachinko_modes.addButton(choice)
            choice.toggled.connect(lambda checked, value=mode: backend.save_pachinko_description_mode(value) if checked else None)
            if mode == "none":
                choice.setToolTip("Do nothing")
                choice.setAccessibleName("Do nothing")
                choice.setFixedWidth(16)
                picture_option = QWidget()
                picture_row = QHBoxLayout(picture_option)
                picture_row.setContentsMargins(0, 0, 0, 0)
                picture_row.setSpacing(4)
                picture_row.addWidget(choice)
                picture = QLabel()
                picture.setToolTip("Do nothing")
                root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
                image = QPixmap(str(root / "assets" / "pachinko-do-nothing.jpg"))
                if not image.isNull():
                    picture.setPixmap(image.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                picture_row.addWidget(picture)
                row.addWidget(picture_option)
            else:
                row.addWidget(choice)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(20)
        lay.addWidget(bold("Table Fetch Mode"))
        self.table_fetch_modes = QButtonGroup(self)
        fetch_row = QHBoxLayout()
        for mode, title in (("download_all", "Download all"), ("on_demand", "On Demand (experimental)")):
            option = QRadioButton(title)
            option.setStyleSheet("QRadioButton { spacing: 3px; }")
            option.setProperty("table_fetch_mode", mode)
            option.setChecked(backend.load_table_fetch_mode() == mode)
            self.table_fetch_modes.addButton(option)
            option.toggled.connect(lambda checked, value=mode: self._set_table_fetch_mode(value) if checked else None)
            fetch_row.addWidget(option)
        fetch_row.addStretch(1)
        lay.addLayout(fetch_row)
        lay.addSpacing(16)
        lay.addWidget(button("Custom hidden signals list", self._open_hidden_signals, width=220),
                      0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)

    def _open_hidden_signals(self) -> None:
        HiddenSignalsDialog(self).exec()

    def _set_table_fetch_mode(self, mode: str) -> None:
        backend.save_table_fetch_mode(mode)
        self.table_fetch_mode_changed.emit()
