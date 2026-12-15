"""Payouts + Divide Refunds screens (uses refunds.* and backend.sendPayouts from the parent repo)."""

from __future__ import annotations

import logging
import os
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QSizePolicy,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import backend  # noqa: E402
import extension_bridge  # noqa: E402
import refunds  # noqa: E402

import util  # noqa: E402
from util import (  # noqa: E402
    DropZone,
    Page,
    SegmentedButton,
    bold,
    button,
    label,
    make_header,
    run_job,
    run_on_ui,
)
import theme  # noqa: E402

logger = logging.getLogger(__name__)

PAYOUTS_SIZE = (420, 700)
DIVIDE_SIZE = (420, 440)

_FAIL_PAT_NETWORK = "Casinos update failed: check if PAT is expired or Jira has issues."
_FAIL_PAT_MISSING = "Casinos update failed: configure PAT first (PAT button), then retry."
_OPERATOR_URL = "https://wiki.evolution.com/spaces/SD/pages/71377332/Operator+requirements"


def _color_label(lb: QLabel, color: str) -> None:
    lb.setStyleSheet(f"color: {color};")


def _is_valid_timestamp(value: str) -> bool:
    try:
        datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S UTC")
        return True
    except ValueError:
        return False


class CasinoListDialog(QDialog):
    """Per-casino checkboxes: Transaction IDs (optional column) and Funds transfer."""

    def __init__(self, parent, casinos, tx_selected, ft_selected, show_tx=True, tx_enabled=True,
                 title="Casino lists", hint="", size=(560, 520)):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(*size)
        self.setModal(True)
        self._tx: dict[str, QCheckBox] = {}
        self._ft: dict[str, QCheckBox] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.addWidget(label(hint, "small", wrap=True))
        grid = QGridLayout()
        grid.setColumnStretch(0, 1)
        grid.addWidget(bold("Casino"), 0, 0)
        col = 1
        if show_tx:
            h = bold("Transaction IDs")
            if not tx_enabled:
                h.setStyleSheet("color: #8c8c8c;")
            grid.addWidget(h, 0, col, Qt.AlignmentFlag.AlignHCenter)
            col += 1
        grid.addWidget(bold("Funds transfer"), 0, col, Qt.AlignmentFlag.AlignHCenter)
        for row, c in enumerate(casinos, start=1):
            grid.addWidget(QLabel(c), row, 0)
            c_col = 1
            if show_tx:
                cb = QCheckBox()
                cb.setChecked(c in tx_selected)
                cb.setEnabled(tx_enabled)
                grid.addWidget(cb, row, c_col, Qt.AlignmentFlag.AlignHCenter)
                self._tx[c] = cb
                c_col += 1
            fb = QCheckBox()
            fb.setChecked(c in ft_selected)
            grid.addWidget(fb, row, c_col, Qt.AlignmentFlag.AlignHCenter)
            self._ft[c] = fb
        lay.addLayout(grid)
        lay.addStretch(1)
        outer.addWidget(scroll, 1)

        row = QHBoxLayout()
        row.addWidget(button("Save", self.accept, width=100))
        row.addWidget(button("Cancel", self.reject, width=100))
        row.addStretch(1)
        outer.addLayout(row)

    def tx_selected(self) -> set:
        return {c for c, cb in self._tx.items() if cb.isChecked()}

    def ft_selected(self) -> set:
        return {c for c, cb in self._ft.items() if cb.isChecked()}


class PayoutsPage(Page):
    open_divide = pyqtSignal()

    def __init__(self):
        super().__init__(PAYOUTS_SIZE)
        self._file = {"path": None, "excel_ok": False, "detected_multiple": None}
        self._create_busy = False
        self._last_job = None
        self._all_casinos: list[str] = []
        self._ft_selected: set = set()
        self._tx_selected: set = set()
        self._cas = {"busy": False, "ready": False, "started_at": None, "warned": False}
        self._cas_timer = QTimer(self)
        self._cas_timer.setInterval(1000)
        self._cas_timer.timeout.connect(self._tick_casinos)
        # Use-for-payout GAT scrape watch (bumped to cancel prior signal's poll).
        self._payout_gat_watch_gen = 0
        self._payout_gat_watch_gid = ""

        backend.set_payout_complete_callback(lambda res: run_on_ui(lambda: self._on_batch_complete(res)))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 10, 20, 10)

        self.divide_btn = button("Divide Refunds", self.open_divide.emit, width=120)
        self.divide_btn.setVisible(not backend.load_hide_divide_refunds())
        back_btn = button("Back", self.go_back.emit, width=80)
        outer.addWidget(make_header("Payouts", self.divide_btn, back_btn))

        # casinos progress (shown while updating)
        self.prog_wrap = QWidget()
        pw = QVBoxLayout(self.prog_wrap)
        pw.setContentsMargins(0, 4, 0, 4)
        pw.setSpacing(2)
        self.prog_label = label("Updating casinos (00:00)", "small")
        self.prog_bar = QProgressBar()
        self.prog_bar.setRange(0, 0)
        self.prog_bar.setTextVisible(False)
        self.prog_bar.setFixedWidth(170)
        self.prog_warn = label("", "warn", wrap=True)
        pw.addWidget(self.prog_label)
        pw.addWidget(self.prog_bar)
        pw.addWidget(self.prog_warn)
        self.prog_wrap.hide()
        outer.addWidget(self.prog_wrap)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(2)
        outer.addWidget(scroll, 1)

        # ---- casinos status (above detected mode) ----
        self.cas_status_frame = QWidget()
        sf = QVBoxLayout(self.cas_status_frame)
        sf.setContentsMargins(0, 4, 0, 6)
        self.cas_status = label("", wrap=True)
        self.cas_retry = button("Retry", lambda: self.start_casinos_refresh(force=True),
                                width=70, height=26)
        sf.addWidget(self.cas_status)
        sf.addWidget(self.cas_retry, 0, Qt.AlignmentFlag.AlignLeft)
        self.cas_status_frame.hide()
        lay.addWidget(self.cas_status_frame)

        self.detected_label = bold("Payout mode detected: —")
        lay.addWidget(self.detected_label)

        self.manual_check = QCheckBox("Manual")
        self.manual_check.toggled.connect(self._on_manual_change)
        lay.addWidget(self.manual_check)
        self.mode_seg = SegmentedButton(["Single game", "Multiple games"], "Single game")
        self.mode_seg.changed.connect(lambda _v: self._on_mode_change())
        self.mode_row = QWidget()
        mr = QHBoxLayout(self.mode_row)
        mr.setContentsMargins(0, 0, 0, 6)
        mr.addWidget(self.mode_seg)
        mr.addStretch(1)
        self.mode_row.hide()
        lay.addWidget(self.mode_row)

        # ---- file selection ----
        lay.addSpacing(5)
        lay.addWidget(bold("Select xlsx file:"))
        self.file_entry = QLineEdit()
        self.file_entry.setReadOnly(True)
        lay.addWidget(self.file_entry)
        self.drop = DropZone("Drop an Excel file here or click to browse", 55)
        self.drop.clicked.connect(self.browse)
        self.drop.files_dropped.connect(self._on_drop)
        lay.addSpacing(2)
        lay.addWidget(self.drop)
        row = QHBoxLayout()
        row.setContentsMargins(0, 4, 0, 0)
        row.addWidget(button("Browse", self.browse, "pill"))
        row.addWidget(button("Refresh", self.refresh, "pill"))
        row.addStretch(1)
        lay.addLayout(row)
        self.status_label = QLabel("Status: File not selected.")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)

        # ---- requirements ----
        lay.addWidget(label("Check operator requirements, as app doesn't do this by itself.", "small", wrap=True))
        lay.addWidget(button("Operator Requirements", lambda: webbrowser.open_new_tab(_OPERATOR_URL),
                             width=160, height=28), 0, Qt.AlignmentFlag.AlignLeft)
        self.single_note = label(
            "Note: the transaction IDs are not present in the file of single game cancelation "
            "(as of this update). Please add them manually.", "small", wrap=True)
        self.single_note.setStyleSheet(f"color: {theme.ERR_TEXT};")
        lay.addWidget(self.single_note)

        lay.addSpacing(6)
        lay.addWidget(bold("Number of selected casinos that require:"))
        self.req_summary = QLabel("• Transaction IDs: 0\n• Funds Transfer: 0")
        self.req_summary.setContentsMargins(10, 0, 0, 0)
        lay.addWidget(self.req_summary)
        self.edit_lists_btn = button("Edit list", self.open_edit_casinos_dialog, "pill", 120)
        self.edit_lists_btn.setEnabled(False)
        lay.addWidget(self.edit_lists_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(8)

        # ---- inputs ----
        lay.addWidget(bold("Table Number"))
        self.table_entry = QLineEdit()
        lay.addWidget(self.table_entry)

        self.game_id_label = bold("Game ID")
        self.game_id_entry = QLineEdit()
        lay.addWidget(self.game_id_label)
        lay.addWidget(self.game_id_entry)

        self.game_id2_label = bold("Last Game ID")
        self.game_id2_entry = QLineEdit()
        lay.addWidget(self.game_id2_label)
        lay.addWidget(self.game_id2_entry)

        self.ts_label = bold("Game time stamp")
        self.ts_entry = QLineEdit()
        lay.addWidget(self.ts_label)
        lay.addWidget(self.ts_entry)

        self.ts2_label = bold("Last Game Time Stamp")
        self.ts2_entry = QLineEdit()
        lay.addWidget(self.ts2_label)
        lay.addWidget(self.ts2_entry)

        lay.addWidget(bold("SSS Full Name"))
        self.name_entry = QLineEdit()
        lay.addWidget(self.name_entry)

        self.reason = QPlainTextEdit()
        self.reason.setFixedHeight(80)
        # Classic: same line as the label, icon flush right (above the text box edge).
        self.reason_header = QWidget()
        reason_head = QHBoxLayout(self.reason_header)
        reason_head.setContentsMargins(0, 0, 0, 0)
        reason_head.setSpacing(6)
        reason_head.addWidget(bold("Reason for refund:"), 0, Qt.AlignmentFlag.AlignVCenter)
        reason_head.addStretch(1)
        self.reason_history_btn = util.make_description_history_button(
            self.reason, section="payouts"
        )
        self.reason_history_btn.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        reason_head.addWidget(self.reason_history_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.reason_header)
        lay.addWidget(self.reason)

        lay.addWidget(bold("Related to"))
        rrow = QHBoxLayout()
        self.rb_jira = QRadioButton("Jira")
        self.rb_tts = QRadioButton("TTS")
        self.rb_jira.setChecked(True)
        rrow.addWidget(self.rb_jira)
        rrow.addSpacing(10)
        rrow.addWidget(self.rb_tts)
        rrow.addStretch(1)
        lay.addLayout(rrow)
        self.related_entry = QLineEdit()
        self.related_entry.setPlaceholderText("Ticket ID or reference")
        lay.addWidget(self.related_entry)
        lay.addSpacing(10)

        prefs = backend.load_payout_preferences()
        self.open_tabs_check = QCheckBox("Also open each new payout issue in a separate tab")
        self.open_tabs_check.setChecked(bool(prefs.get("open_individual_payout_tabs", False)))
        self.open_tabs_check.toggled.connect(
            lambda v: backend.save_open_individual_payout_tabs_preference(bool(v)))
        lay.addWidget(self.open_tabs_check)
        lay.addSpacing(10)

        self.continue_btn = button("Create Ticket(s)", self.continue_clicked, "pill", 160, 45)
        self.continue_btn.setEnabled(False)
        outer.addWidget(self.continue_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        for w in (self.table_entry, self.game_id_entry, self.game_id2_entry, self.ts_entry,
                  self.ts2_entry, self.name_entry, self.related_entry):
            w.textChanged.connect(lambda _t="": self.update_action_buttons())
        self.reason.textChanged.connect(self.update_action_buttons)
        self.rb_jira.toggled.connect(lambda _v: self.update_action_buttons())

        self.refresh_mode_fields()

    def set_divide_refunds_hidden(self, hidden: bool) -> None:
        self.divide_btn.setVisible(not hidden)

    # ---------------- lifecycle ---------------- #
    def on_show(self) -> None:
        super().on_show()
        self.start_casinos_refresh(force=False)

    # ---------------- casinos refresh ---------------- #
    def _tick_casinos(self) -> None:
        if not self._cas["busy"]:
            self._cas_timer.stop()
            return
        started = self._cas["started_at"]
        if started is None:
            return
        elapsed = int(max(0, time.monotonic() - started))
        mm, ss = divmod(elapsed, 60)
        self.prog_label.setText(f"Updating casinos ({mm:02d}:{ss:02d})")
        if elapsed >= 90 and not self._cas["warned"]:
            self._cas["warned"] = True
            self.prog_warn.setText(
                "Note: if casinos update takes more than 1min 30s, Jira might be experiencing issues.")

    def _set_cas_status(self, ok: bool, message: str, show_retry: bool = False) -> None:
        self.cas_status.setText(message)
        _color_label(self.cas_status, theme.OK_TEXT if ok else theme.ERR_TEXT)
        self.cas_status_frame.show()
        self.cas_retry.setVisible(show_retry)

    def _clear_cas_status(self) -> None:
        self.cas_status_frame.hide()

    def _finish_casinos(self, ok: bool, message: str = "", retry: bool = False) -> None:
        self._cas.update(busy=False, ready=ok, started_at=None)
        self._cas_timer.stop()
        self.prog_wrap.hide()
        if ok:
            self._set_cas_status(True, "Casinos updated successfully.")
        else:
            self._set_cas_status(False, message, show_retry=retry)
        self.update_action_buttons()

    def start_casinos_refresh(self, force: bool = False) -> None:
        if self._cas["busy"]:
            return
        if not force and not backend.casinos_refresh_due():
            logger.info("Casinos CSV still fresh — skipping download")
            self._cas.update(busy=False, ready=True, started_at=None, warned=False)
            self.prog_wrap.hide()
            self._set_cas_status(True, "Casinos up to date.")
            self.update_action_buttons()
            return

        pat = backend.getPAT()
        self._cas.update(busy=True, ready=False, started_at=time.monotonic(), warned=False)
        self._clear_cas_status()
        self.prog_label.setText("Updating casinos (00:00)")
        self.prog_warn.setText("")
        self.prog_wrap.show()
        self._cas_timer.start()
        self.update_action_buttons()

        if not pat:
            QTimer.singleShot(0, lambda: self._finish_casinos(False, _FAIL_PAT_MISSING, True))
            return

        import fetch  # noqa: E402

        def work():
            status = backend.verifyPatStatus(force=force)
            if status == "empty":
                return "empty"
            if status != "ok":
                return "net"
            try:
                return fetch.fetchCasinos(pat)
            except Exception as e:  # noqa: BLE001
                logger.exception("Payouts fetchCasinos failed: %s", e)
                return -1

        def done(rc):
            if rc == "empty":
                self._finish_casinos(False, _FAIL_PAT_MISSING, True)
            elif rc == "net":
                self._finish_casinos(False, _FAIL_PAT_NETWORK, True)
            elif rc == 0:
                self._finish_casinos(True)
            else:
                self._finish_casinos(False, _FAIL_PAT_NETWORK, True)

        run_job(work, done, lambda _e: self._finish_casinos(False, _FAIL_PAT_NETWORK, True))

    # ---------------- mode / file ---------------- #
    def require_transaction_ids(self) -> bool:
        if self.manual_check.isChecked():
            return self.mode_seg.value() == "Multiple games"
        detected = self._file.get("detected_multiple")
        if detected is not None:
            return bool(detected)
        return self.mode_seg.value() == "Multiple games"

    def update_detected_mode_label(self) -> None:
        detected = self._file.get("detected_multiple")
        if detected is None:
            self.detected_label.setText("Payout mode detected: —")
        else:
            self.detected_label.setText(
                f"Payout mode detected: {'Multiple games' if detected else 'Single game'}")

    def set_file_entry_text(self, filepath) -> None:
        self.file_entry.setText(filepath or "")

    def refresh_mode_fields(self) -> None:
        multiple = self.require_transaction_ids()
        self.game_id_label.setText("First Game ID" if multiple else "Game ID")
        self.ts_label.setText("First Game Time Stamp" if multiple else "Game time stamp")
        for w in (self.game_id2_label, self.game_id2_entry, self.ts2_label, self.ts2_entry):
            w.setVisible(multiple)
        self.single_note.setVisible(not multiple)

    def _on_mode_change(self) -> None:
        self.refresh_mode_fields()
        if self.manual_check.isChecked():
            self.recheck_excel_file()
        self.update_action_buttons()

    def _on_manual_change(self, checked: bool) -> None:
        if checked:
            detected = self._file.get("detected_multiple")
            if detected is not None:
                self.mode_seg.set_value("Multiple games" if detected else "Single game")
            self.mode_row.show()
        else:
            self.mode_row.hide()
        self.recheck_excel_file()

    def _reset_file_state(self, status: str, clear_path: bool = False) -> None:
        self._file["excel_ok"] = False
        self._file["detected_multiple"] = None
        if clear_path:
            self._file["path"] = None
            self.set_file_entry_text(None)
        self.set_casino_list([])
        self.update_detected_mode_label()
        self.refresh_mode_fields()
        self.status_label.setText(status)
        self.update_action_buttons()

    def recheck_excel_file(self) -> None:
        path = self._file["path"]
        if not path:
            self._reset_file_state("Status: No file selected.")
            return
        if not os.path.exists(path):
            logger.warning("Excel path no longer exists: %s", path)
            self._reset_file_state("Status: File no longer found on disk.", clear_path=True)
            return

        if not self.manual_check.isChecked():
            multiple, err = refunds.detect_payout_mode(path)
            if err:
                self._reset_file_state(f"Status: {err}")
                return
            self._file["detected_multiple"] = multiple
            self.update_detected_mode_label()
            desired = "Multiple games" if multiple else "Single game"
            if self.mode_seg.value() != desired:
                self.mode_seg.set_value(desired)
            self.refresh_mode_fields()
        else:
            if self._file.get("detected_multiple") is None:
                multiple, err = refunds.detect_payout_mode(path)
                if not err:
                    self._file["detected_multiple"] = multiple
            self.update_detected_mode_label()
            self.refresh_mode_fields()

        try:
            ok, err = refunds.isExcelValid(path, require_transaction_ids=self.require_transaction_ids())
        except Exception as e:  # noqa: BLE001
            logger.error("Excel validation failed for %s: %s", path, e)
            self._file["excel_ok"] = False
            self.status_label.setText("Status: Could not read file.")
            self.set_casino_list([])
            self.update_action_buttons()
            return
        if not ok:
            self._file["excel_ok"] = False
            self.status_label.setText(f"Status: {err or 'Invalid file; use Refresh.'}")
            self.set_casino_list([])
            self.update_action_buttons()
            return
        self._file["excel_ok"] = True
        try:
            casinos = refunds.scanCasinos(path, require_transaction_ids=self.require_transaction_ids())
            self.set_casino_list(casinos)
            mode = "Multiple games" if self.require_transaction_ids() else "Single game"
            self.status_label.setText(f"Status: File OK ({mode}).")
        except Exception as e:  # noqa: BLE001
            logger.error("Failed to scan casinos from %s: %s", path, e)
            self._file["excel_ok"] = False
            self.status_label.setText("Status: Failed to read casinos from file.")
            self.set_casino_list([])
        self.update_action_buttons()

    def select_file(self, filepath) -> None:
        if not filepath:
            return
        if not os.path.isfile(filepath) or Path(filepath).suffix.lower() not in (".xlsx", ".xls"):
            util.error(self, "Payouts", "Select a valid Excel file (.xlsx or .xls).")
            return
        logger.info("File selected for payouts: %s", filepath)
        self._file["path"] = filepath
        self.set_file_entry_text(filepath)
        self.recheck_excel_file()

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select xlsx file", "",
                                              "Excel files (*.xlsx *.xls);;All files (*.*)")
        self.select_file(path)

    def _on_drop(self, files) -> None:
        if len(files) != 1:
            util.error(self, "Payouts", "Drop one Excel file at a time.")
            return
        self.select_file(files[0])

    def refresh(self) -> None:
        logger.info("Refresh: re-checking Excel file")
        self.recheck_excel_file()

    # ---------------- casino lists ---------------- #
    def update_requirements_summary(self) -> None:
        self.req_summary.setText(
            f"• Transaction IDs: {len(self._tx_selected)}\n• Funds Transfer: {len(self._ft_selected)}")

    def set_casino_list(self, casinos) -> None:
        self._all_casinos[:] = list(casinos)
        self._ft_selected.clear()
        self._tx_selected.clear()
        if casinos:
            prefs = backend.load_payout_preferences()
            fk = {refunds.clean_casino_key(x) for x in prefs.get("funds_transfer_casinos", [])}
            tk = {refunds.clean_casino_key(x) for x in prefs.get("transaction_ids_casinos", [])}
            for c in casinos:
                k = refunds.clean_casino_key(c)
                if k in fk:
                    self._ft_selected.add(c)
                if k in tk:
                    self._tx_selected.add(c)
        self.update_requirements_summary()
        self.edit_lists_btn.setEnabled(bool(self._file.get("excel_ok")) and bool(self._all_casinos))

    def open_edit_casinos_dialog(self) -> None:
        if not self._all_casinos or not self._file.get("excel_ok"):
            return
        dlg = CasinoListDialog(
            self, self._all_casinos, self._tx_selected, self._ft_selected,
            show_tx=True, tx_enabled=self.require_transaction_ids(),
            hint="Per casino: enable Transaction ID(s) in the letter, and/or funds-transfer credit wording.",
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._ft_selected = dlg.ft_selected()
            if self.require_transaction_ids():
                self._tx_selected = dlg.tx_selected()
            backend.save_payout_preferences(sorted(self._ft_selected), sorted(self._tx_selected))
            self.update_requirements_summary()

    # ---------------- extension signal ---------------- #
    def _resolve_signal_game_start(self, signal: dict, game_id: str) -> str:
        """Prefer signal.gameStart, else inbox scrape lookup. Mutates signal when found."""
        raw = ""
        if signal.get("gameStart"):
            raw = extension_bridge.format_payout_timestamp(signal) or ""
        if raw and _is_valid_timestamp(raw):
            return raw
        gid = str(game_id or "").strip()
        if not gid:
            return ""
        try:
            looked = extension_bridge.lookup_game_start(gid)
        except Exception:  # noqa: BLE001
            logger.debug("lookup_game_start failed for payout apply", exc_info=True)
            looked = None
        if not looked:
            return ""
        formatted = extension_bridge.format_payout_timestamp({"gameStart": looked}) or looked
        if formatted and _is_valid_timestamp(formatted):
            signal["gameStart"] = looked
            return formatted
        return ""

    def _arm_payout_ts_watch(self, generation: int, game_id: str, tries: int = 0) -> None:
        """Poll game_starts.json after opening GAT until Start Time lands (or give up)."""
        if generation != self._payout_gat_watch_gen:
            return
        gid = str(game_id or "").strip()
        if not gid or gid.casefold() != str(self._payout_gat_watch_gid or "").casefold():
            return
        # User already typed something — stop watching.
        if _is_valid_timestamp(self.ts_entry.text()):
            return
        found = ""
        try:
            looked = extension_bridge.lookup_game_start(gid)
            if looked:
                found = extension_bridge.format_payout_timestamp({"gameStart": looked}) or looked
        except Exception:  # noqa: BLE001
            logger.debug("payout GAT watch lookup failed", exc_info=True)
        if found and _is_valid_timestamp(found):
            self.ts_entry.setText(found)
            self.ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
            short_id = f"{gid[:8]}…"
            self.status_label.setText(
                f"Status: Applied signal / {short_id} (game start {found})."
            )
            self.update_action_buttons()
            logger.info("Payout timestamp from GAT scrape: gameId=%s ts=%s", gid, found)
            return
        if tries >= 40:  # ~16s
            self.ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
            short_id = f"{gid[:8]}…"
            self.status_label.setText(
                f"Status: Applied signal / {short_id} "
                "(enter game timestamp from GAT/Excel)."
            )
            return
        QTimer.singleShot(
            400,
            lambda: self._arm_payout_ts_watch(generation, gid, tries + 1),
        )

    def apply_extension_signal(self, signal: dict) -> None:
        """Fill table + game ID from a TFA signal.

        Game timestamp: signal.gameStart, else scraped game_starts.json, else open GAT
        and keep watching so a later scrape fills the field (including a different
        signal after a previous Use for payout).
        """
        if not signal:
            return
        from signals import _signal_game_id

        table = (signal.get("number") or "").strip()
        game_id = _signal_game_id(signal)
        if table:
            self.table_entry.setText(table)
        if game_id:
            self.game_id_entry.setText(game_id)
        else:
            self.game_id_entry.clear()

        # Cancel any prior signal's watch — each apply is a fresh attempt.
        self._payout_gat_watch_gen += 1
        gen = self._payout_gat_watch_gen
        self._payout_gat_watch_gid = game_id

        game_start = self._resolve_signal_game_start(signal, game_id)
        if game_start and _is_valid_timestamp(game_start):
            self.ts_entry.setText(game_start)
            self.ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
            note = f"game start {game_start}"
        else:
            # Never leave the previous signal's timestamp on a new apply.
            self.ts_entry.clear()
            if game_id:
                self.ts_entry.setPlaceholderText("Waiting for GAT scrape…")
                note = "waiting for GAT scrape…"
            else:
                self.ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
                note = "enter game timestamp from GAT/Excel"
        short_id = f"{game_id[:8]}…" if game_id else "—"
        self.status_label.setText(
            f"Status: Applied signal #{table or '—'} / {short_id} ({note}).")
        self.update_action_buttons()

        sid = str(signal.get("id") or "")
        if (
            game_id
            and not sid.startswith("sos-")
            and not (game_start and _is_valid_timestamp(game_start))
        ):
            from signals import _open_gat
            _open_gat(game_id)
            self._arm_payout_ts_watch(gen, game_id)

    # ---------------- validation / buttons ---------------- #
    def fields_valid(self) -> bool:
        multiple = self.require_transaction_ids()
        if not self._cas.get("ready", False):
            return False
        if not self._file["path"] or not self._file.get("excel_ok"):
            return False
        if not self.table_entry.text().strip():
            return False
        if not _is_valid_timestamp(self.ts_entry.text()):
            return False
        if multiple and not _is_valid_timestamp(self.ts2_entry.text()):
            return False
        if not self.game_id_entry.text().strip():
            return False
        if multiple and not self.game_id2_entry.text().strip():
            return False
        if not self.name_entry.text().strip():
            return False
        if not self.reason.toPlainText().strip():
            return False
        if not self.related_entry.text().strip():
            return False
        return True

    def update_action_buttons(self) -> None:
        if self._create_busy:
            self.continue_btn.setEnabled(False)
        else:
            self.continue_btn.setEnabled(self.fields_valid())

    def clear_form_after_success(self) -> None:
        self._payout_gat_watch_gen += 1
        self._payout_gat_watch_gid = ""
        self._file.update(path=None, excel_ok=False, detected_multiple=None)
        self.set_file_entry_text(None)
        self.status_label.setText("Status: File not selected.")
        self.set_casino_list([])
        for w in (self.table_entry, self.ts_entry, self.ts2_entry, self.game_id_entry,
                  self.game_id2_entry, self.name_entry, self.related_entry):
            w.clear()
        self.reason.clear()
        self.rb_jira.setChecked(True)
        self.update_detected_mode_label()
        self.update_action_buttons()

    # ---------------- create / retry ---------------- #
    def retry_failed(self, casinos=None) -> None:
        logger.info("Retry pressed: Create Ticket(s) (casinos=%s)", casinos)
        job = self._last_job
        if not job or not job.get("folder_code"):
            logger.warning("retry_failed: no last job context")
            return
        failed = list(casinos) if casinos is not None else list(job.get("failed") or [])
        if not failed or self._create_busy:
            return
        self._create_busy = True
        self.update_action_buttons()
        self.status_label.setText(f"Status: Retrying {len(failed)} failed casino ticket(s)…")
        util.show_creating_overlay()
        util.play_sound()

        def work():
            backend.sendPayouts(
                job["folder_code"], job["table"], job["timeStamp"], job["gameID"],
                job["relatedTo"], job["link"],
                open_individual_payout_tabs=job.get("open_individual_payout_tabs", False),
                only_casinos=failed,
            )

        run_job(work, None, self._on_start_failed)

    def _on_start_failed(self, exc) -> None:
        logger.error("Failed to process payouts: %s", exc)
        util.hide_creating_overlay(force=True)
        self._create_busy = False
        self.status_label.setText(f"Status: Error - {exc}")
        self.update_action_buttons()

    def _on_batch_complete(self, result) -> None:
        self._create_busy = False
        self._last_job = dict(result) if result else None
        attempted = int((result or {}).get("attempted") or 0)
        created = int((result or {}).get("created") or 0)
        failed = list((result or {}).get("failed") or [])
        err = (result or {}).get("error")

        if err and not failed and created == 0:
            util.hide_creating_overlay(force=True)
            self.status_label.setText(f"Status: Error - {err}")
            self.update_action_buttons()
            return
        if failed:
            util.hide_creating_overlay(force=True)
            self.status_label.setText(f"Status: Created {created} of {attempted}; {len(failed)} failed.")
            self.update_action_buttons()
            util.show_payout_bad_request_popup(failed, on_retry=self.retry_failed,
                                               attempted=attempted, created=created)
            return
        if attempted > 0 and created == attempted:
            util.play_sound()
            reason_text = self.reason.toPlainText().strip()
            if reason_text:
                util.note_description_used(reason_text, section="payouts")
            self.clear_form_after_success()
            util.show_tickets_created_popup()
            logger.info("Payout flow completed successfully — created %s/%s", created, attempted)
            return
        util.hide_creating_overlay(force=True)
        self.status_label.setText(f"Status: Created {created} of {attempted}.")
        self.update_action_buttons()

    def continue_clicked(self) -> None:
        logger.info("Button pressed: Create Ticket(s)")
        if self._create_busy:
            self.status_label.setText("Status: Payout tickets are still being created…")
            return
        if not self.fields_valid():
            if not self._cas.get("ready", False):
                self.status_label.setText("Status: Casinos are still updating. Please wait.")
            logger.warning("continue called with invalid fields, aborting")
            return

        excel_path = self._file["path"]
        require_tx = self.require_transaction_ids()
        ok, err = refunds.isExcelValid(excel_path, require_transaction_ids=require_tx)
        if not ok:
            self._file["excel_ok"] = False
            self.status_label.setText(f"Status: {err or 'Invalid file; use Refresh.'}")
            self.update_action_buttons()
            return
        full_name = self.name_entry.text().strip()
        description = self.reason.toPlainText().strip()
        table_number = self.table_entry.text().strip()
        ts1 = self.ts_entry.text().strip()
        ts2 = self.ts2_entry.text().strip()
        id1 = self.game_id_entry.text().strip()
        id2 = self.game_id2_entry.text().strip()
        if require_tx:
            game_ts = f"{ts1}, {ts2}"
            game_id = f"{id1}, {id2}"
            description_for_letter = (
                f"{description}\n"
                f"\nThe affected games are from: {id1} / {ts1} until {id2} / {ts2}"
            )
        else:
            game_ts, game_id, description_for_letter = ts1, id1, description
        related_to = "jira" if self.rb_jira.isChecked() else "tts"
        link = self.related_entry.text().strip()
        logger.info("Payout continue - table: %s, gameID: %s, relatedTo: %s, agent: %s",
                    table_number, game_id, related_to, full_name)

        self._create_busy = True
        self.update_action_buttons()
        self.status_label.setText("Status: Creating payout ticket(s)…")
        util.show_creating_overlay()
        util.play_sound()

        open_tabs = self.open_tabs_check.isChecked()
        ft_selected = sorted(self._ft_selected)
        tx_selected = sorted(self._tx_selected)

        def work():
            code = refunds.generateDescriptions(
                excel_path, ft_selected, full_name, description_for_letter,
                require_transaction_ids=require_tx, transaction_ids_casinos=tx_selected,
            )
            backend.sendPayouts(code, table_number, game_ts, game_id, related_to, link,
                                open_individual_payout_tabs=open_tabs)

        run_job(work, None, self._on_start_failed)


# ====================================================================== #
#                            DIVIDE REFUNDS                              #
# ====================================================================== #
class DivideRefundsPage(Page):
    def __init__(self):
        super().__init__(DIVIDE_SIZE)
        self._file = {"path": None, "excel_ok": False, "multiple_games": None, "error": None}
        self._all_casinos: list[str] = []
        self._ft_selected: set = set()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 10, 20, 10)
        outer.addWidget(make_header("Divide Refunds", button("Back", self.go_back.emit, width=80)))

        body = QVBoxLayout()
        body.setSpacing(2)
        outer.addLayout(body, 1)
        body.addWidget(bold("Select xlsx file:"))
        self.file_entry = QLineEdit()
        self.file_entry.setReadOnly(True)
        body.addWidget(self.file_entry)
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        row.addWidget(button("Browse", self.browse, width=100))
        row.addStretch(1)
        body.addLayout(row)

        self.status_label = label("No file selected.", wrap=True)
        _color_label(self.status_label, theme.MUTED_TEXT)
        body.addSpacing(6)
        body.addWidget(self.status_label)
        self.mode_label = QLabel("Detected mode: —")
        body.addWidget(self.mode_label)
        body.addSpacing(8)

        body.addWidget(bold("Divide for how many people?"))
        self.people = QLineEdit("2")
        self.people.setFixedWidth(80)
        self.people.textChanged.connect(lambda _t: self.update_action_buttons())
        body.addWidget(self.people)
        body.addSpacing(10)

        body.addWidget(bold("Funds transfer casinos:"))
        self.ft_summary = QLabel("• Funds Transfer: 0")
        self.ft_summary.setContentsMargins(10, 0, 0, 0)
        body.addWidget(self.ft_summary)
        self.edit_ft_btn = button("Edit list", self.open_ft_edit_dialog, "pill", 120)
        self.edit_ft_btn.setEnabled(False)
        body.addWidget(self.edit_ft_btn, 0, Qt.AlignmentFlag.AlignLeft)
        body.addStretch(1)

        self.run_btn = button("Divide", self.run, height=36)
        self.run_btn.setEnabled(False)
        outer.addWidget(self.run_btn)

    def update_status(self) -> None:
        if not self._file.get("path"):
            self.status_label.setText("No file selected.")
            _color_label(self.status_label, theme.MUTED_TEXT)
            self.mode_label.setText("Detected mode: —")
        elif self._file.get("excel_ok"):
            mode = "Multiple games" if self._file.get("multiple_games") else "Single game"
            self.status_label.setText(f"Valid file ({len(self._all_casinos)} casino(s)).")
            _color_label(self.status_label, theme.OK_TEXT)
            self.mode_label.setText(f"Detected mode: {mode}")
        else:
            self.status_label.setText(self._file.get("error") or "Invalid file.")
            _color_label(self.status_label, theme.ERR_TEXT)
            self.mode_label.setText("Detected mode: —")

    def update_action_buttons(self) -> None:
        ok = bool(self._file.get("excel_ok")) and len(self._all_casinos) > 0
        self.edit_ft_btn.setEnabled(ok)
        self.run_btn.setEnabled(ok and self.people.text().strip().isdigit())

    def set_casino_list(self, casinos) -> None:
        self._all_casinos[:] = list(casinos)
        self._ft_selected.clear()
        if casinos:
            prefs = backend.load_payout_preferences()
            fk = {refunds.clean_casino_key(x) for x in prefs.get("funds_transfer_casinos", [])}
            for c in casinos:
                if refunds.clean_casino_key(c) in fk:
                    self._ft_selected.add(c)
        self.ft_summary.setText(f"• Funds Transfer: {len(self._ft_selected)}")
        self.update_action_buttons()

    def recheck_excel_file(self) -> None:
        path = self._file.get("path")
        if not path:
            self._file.update(excel_ok=False, multiple_games=None, error=None)
            self.set_casino_list([])
            self.update_status()
            return
        multiple, err = refunds.detect_payout_mode(path)
        if err:
            self._file.update(excel_ok=False, multiple_games=None, error=err)
            self.set_casino_list([])
        else:
            self._file.update(excel_ok=True, multiple_games=multiple, error=None)
            self.set_casino_list(refunds.scanCasinos(path, require_transaction_ids=multiple))
        self.update_status()
        self.update_action_buttons()

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select refunds xlsx", "",
                                              "Excel files (*.xlsx);;All files (*.*)")
        if not path:
            return
        self._file["path"] = path
        self.file_entry.setText(path)
        self.recheck_excel_file()

    def open_ft_edit_dialog(self) -> None:
        if not self._all_casinos or not self._file.get("excel_ok"):
            return
        dlg = CasinoListDialog(
            self, self._all_casinos, set(), self._ft_selected, show_tx=False,
            title="Funds transfer list",
            hint="Mark casinos that are funds transfer (split evenly with normal casinos).",
            size=(480, 480),
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._ft_selected = dlg.ft_selected()
            prefs = backend.load_payout_preferences()
            backend.save_payout_preferences(
                sorted(self._ft_selected), prefs.get("transaction_ids_casinos", []))
            self.ft_summary.setText(f"• Funds Transfer: {len(self._ft_selected)}")

    def run(self) -> None:
        path = self._file.get("path")
        if not path or not self._file.get("excel_ok"):
            util.error(self, "Divide Refunds", "Select a valid xlsx file first.")
            return
        raw = self.people.text().strip()
        if not raw.isdigit() or int(raw) < 1:
            util.error(self, "Divide Refunds", "Enter how many people to divide for (1 or more).")
            return
        try:
            result = refunds.divide_refunds(path, int(raw), sorted(self._ft_selected))
        except ValueError as e:
            util.error(self, "Divide Refunds", str(e))
            return
        except Exception as e:  # noqa: BLE001
            logger.exception("divide_refunds failed: %s", e)
            util.error(self, "Divide Refunds", f"Failed to divide: {e}")
            return

        mode = "Multiple games" if result["multiple_games"] else "Single game"
        lines = [
            f"Mode: {mode}",
            f"Normal casinos: {result['normal_total']}",
            f"Funds transfer casinos: {result['ft_total']}",
            f"Saved {len(result['paths'])} file(s) to:",
            result["output_dir"],
            "",
        ]
        for i, info in enumerate(result["counts_per_file"], start=1):
            lines.append(f"Part {i}: {info['total']} casino(s) ({info['normal']} normal, {info['ft']} FT)")
        util.info(self, "Divide Refunds", "\n".join(lines))
