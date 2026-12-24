"""Signals screen (extension inbox) + the signal ticket form (TicketDialog)."""

from __future__ import annotations

import logging
import os
import re
import sys
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import backend  # noqa: E402
import extension_bridge  # noqa: E402
import tts_dealers  # noqa: E402

import issue_types  # noqa: E402
import theme  # noqa: E402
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

SIGNALS_SIZE = (420, 520)
TICKET_SIZE = (420, 620)
ARCHIVE_SIZE = (540, 420)

W_TABLE, W_SIGNAL, W_TIME, W_ACTION = 70, 190, 80, 28
GAT_URL = "https://livecasino.evo-games.com/backoffice#/ext/bo-frontend/angular/#/gat/view/{id}"


def _open_gat(game_id: str) -> None:
    """Prefer opening GAT via TFA (same Chrome as the extension) so scrape works."""
    gid = str(game_id or "").strip()
    if not gid:
        return
    try:
        if extension_bridge.open_gat_in_extension(gid):
            return
        webbrowser.open(GAT_URL.format(id=gid))
    except Exception:  # noqa: BLE001
        logger.exception("Failed to open GAT for gameId=%s", gid)
_DAY_ROLE = Qt.ItemDataRole.UserRole + 1


def _signal_day(signal: dict):
    captured = extension_bridge.signal_capture_datetime(signal)
    return captured.date() if captured else None


def _signal_game_id(signal: dict) -> str:
    signal_id = str(signal.get("id") or "").strip()
    if signal_id.startswith(("sig-", "extra-", "sos-")):
        return str(signal.get("gameId") or "").strip()
    return str(signal.get("gameId") or signal_id).strip()


def _day_action_button(text: str, on_click) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("unarchiveAction" if text == "Unarchive" else "dayAction")
    btn.setFixedSize(86, 22)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(lambda _checked=False: on_click())
    return btn


def _day_header_widget(heading: str, action_text: str, on_click) -> QWidget:
    """Day label + Archive/Unarchive. Label width is fixed so action buttons line up."""
    wrap = QWidget()
    wrap.setAutoFillBackground(True)
    wrap.setObjectName("dayHeader")
    wrap.setStyleSheet("QWidget#dayHeader { background-color: #303030; }")
    lay = QHBoxLayout(wrap)
    lay.setContentsMargins(6, 0, 4, 0)
    lay.setSpacing(10)
    lb = QLabel(heading)
    f = QFont(lb.font())
    f.setBold(True)
    lb.setFont(f)
    lb.setStyleSheet("color: #bdbdbd; background: transparent;")
    # Wide enough for "YESTERDAY" / "Mon 12 Jan" so Unarchive/Archive share one column.
    lb.setFixedWidth(96)
    lay.addWidget(lb)
    lay.addWidget(_day_action_button(action_text, on_click))
    lay.addStretch(1)
    return wrap


def _row_action_button(text: str, on_click, *, danger: bool = False) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("deleteX" if danger else "rowAction")
    btn.setFixedSize(22, 22)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(lambda _checked=False: on_click())
    return btn


# ====================================================================== #
#                              SIGNALS LIST                              #
# ====================================================================== #
class SignalsPage(Page):
    open_ticket = pyqtSignal(object)
    apply_to_payout = pyqtSignal(object)  # selected signal → Payouts form (table + game id)

    def __init__(self):
        super().__init__(SIGNALS_SIZE)
        self.signals: list[dict] = []
        self._selected_id = None
        self._saved_scroll: int | None = None
        self._poll_busy = False
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self._poll_once)

        prefs = backend.load_signals_preferences()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)

        self.mode = SegmentedButton(
            ["TTS", "Jira", "GAT"],
            prefs.get("signals_open_mode", "Jira"),
            width=210,
            height=32,
        )
        self.mode.changed.connect(self._mode_changed)
        back = button("Back", self.go_back.emit, width=80, height=32)
        outer.addWidget(make_header("Signals", self.mode, back))

        hdr = QWidget()
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(6, 0, 0, 0)
        hl.setSpacing(0)
        for text, w in (("Table", W_TABLE), ("Signal", W_SIGNAL), ("Time", W_TIME)):
            lb = QLabel(text)
            lb.setFixedWidth(w)
            lb.setStyleSheet("font-weight: bold; font-size: 9pt; color: #a6a6a6;")
            hl.addWidget(lb)
        hl.addStretch(1)
        outer.addWidget(hdr)

        self.tree = QTreeWidget()
        self.tree.setObjectName("signals")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(4)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        for i, w in enumerate((W_TABLE, W_SIGNAL, W_TIME, W_ACTION)):
            self.tree.setColumnWidth(i, w)
        self.tree.header().setStretchLastSection(False)
        self.tree.itemSelectionChanged.connect(self._remember_selection)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        outer.addWidget(self.tree, 1)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(16)
        self.hide_duplicates = QCheckBox("Hide duplicates")
        self.hide_duplicates.setChecked(prefs.get("hide_duplicate_signals", False))
        self.hide_duplicates.setToolTip(
            "Hide later signals that share the same table, name, and time. Uncheck to show them again."
        )
        self.hide_duplicates.toggled.connect(self._hide_duplicates_changed)
        filter_row.addWidget(self.hide_duplicates, 0, Qt.AlignmentFlag.AlignLeft)
        self.hide_custom = QCheckBox("Hide custom list")
        self.hide_custom.setChecked(prefs.get("hide_custom_signals", False))
        self.hide_custom.toggled.connect(self._hide_custom_changed)
        filter_row.addWidget(self.hide_custom, 0, Qt.AlignmentFlag.AlignLeft)
        filter_row.addStretch(1)
        outer.addLayout(filter_row)

        row = QHBoxLayout()
        row.addWidget(button("Clear", self.clear_all, "secondary", 90, 34))
        row.addWidget(button("Archive", self.open_archive_dialog, None, 90, 34))
        row.addWidget(button("Use for payout", self._emit_apply_to_payout, "secondary", 120, 34))
        row.addStretch(1)
        outer.addLayout(row)

    # ---------------- lifecycle ---------------- #
    def remember_scroll(self) -> None:
        """Keep the signals list scroll so we can restore it after Jira / Back."""
        self._saved_scroll = self.tree.verticalScrollBar().value()

    def on_show(self) -> None:
        super().on_show()
        # Pick up Settings preference changes without restarting.
        prefs = backend.load_signals_preferences()
        mode = prefs.get("signals_open_mode", "Jira")
        if mode in backend.SIGNALS_OPEN_MODES and self.mode.value() != mode:
            self.mode.set_value(mode)
            combo = getattr(self, "mode_combo", None)
            if combo is not None:
                combo.blockSignals(True)
                combo.setCurrentText(mode)
                combo.blockSignals(False)
        saved = self._saved_scroll
        self._saved_scroll = None
        self.refresh_list(preserve_scroll=False)
        if saved is not None:
            self.tree.doItemsLayout()
            self.tree.verticalScrollBar().setValue(saved)
        QTimer.singleShot(500, lambda: self._poll_once(reschedule=False))

    def start_extension_inbox_poller(self) -> None:
        """Called once at startup: purge old archive, restore signals, start the bridge + poll timer."""
        extension_bridge.inbox_dir()
        try:
            purged = extension_bridge.purge_archive()
            if purged:
                logger.info("Startup archive purge removed %s old entr(y/ies)", purged)
        except Exception:  # noqa: BLE001
            logger.exception("Archive purge failed")
        try:
            purged_inbox = extension_bridge.purge_old_inbox_signals()
            if purged_inbox:
                logger.info(
                    "Startup inbox purge removed %s signal file(s) older than %s days",
                    purged_inbox,
                    extension_bridge.INBOX_SIGNAL_KEEP_DAYS,
                )
        except Exception:  # noqa: BLE001
            logger.exception("Inbox signal purge failed")
        try:
            restored = extension_bridge.load_active_signals()
            if restored:
                self.signals[:] = restored
                logger.info("Restored %s active signal(s) from disk", len(restored))
        except Exception:  # noqa: BLE001
            logger.exception("Failed to restore active signals")
        try:
            extension_bridge.start_bridge_server()
        except OSError:
            logger.exception("Extension bridge HTTP server failed to start — TFA cannot write inbox files")
        self.refresh_list()
        self._poll_timer.start()
        logger.info("Extension inbox poller started (%s) bridge=%s archive=%s",
                    extension_bridge.inbox_dir(), extension_bridge.bridge_url(),
                    extension_bridge.archive_path())

    # ---------------- polling ---------------- #
    def _known_ids(self) -> set:
        return {str(s.get("id")) for s in self.signals if s.get("id")}

    def _poll_once(self, reschedule: bool = True) -> None:
        if self._poll_busy:
            return
        self._poll_busy = True
        try:
            try:
                result = extension_bridge.poll_inbox(self._known_ids())
            except Exception:  # noqa: BLE001
                logger.exception("Extension inbox poll failed")
                result = {"added": [], "removed_ids": [], "expired_ids": []}
            changed = False
            expired = [str(sid) for sid in (result.get("expired_ids") or []) if str(sid).strip()]
            if expired:
                extension_bridge.queue_extension_removal(*expired)
            removed = set(result.get("removed_ids") or [])
            if removed:
                before = len(self.signals)
                for s in list(self.signals):
                    if str(s.get("id")) in removed:
                        extension_bridge.archive_signal(s)
                self.signals[:] = [s for s in self.signals if str(s.get("id")) not in removed]
                extension_bridge.queue_extension_removal(*removed)
                changed = changed or len(self.signals) != before
            for signal in result.get("added") or []:
                sid = str(signal.get("id") or "")
                if not sid or sid in removed:
                    continue
                if extension_bridge.is_archived(sid):  # don't revive Clear/archive races
                    continue
                previous = next((s for s in self.signals if str(s.get("id")) == sid), None)
                if previous and previous.get("gameId") and not signal.get("gameId"):
                    signal["gameId"] = previous["gameId"]
                if previous and previous.get("gameStart") and not signal.get("gameStart"):
                    signal["gameStart"] = previous["gameStart"]
                self.signals[:] = [s for s in self.signals if str(s.get("id")) != sid]
                self.signals.append(signal)
                changed = True
            # Apply GAT Start Time scraped by gameId (signal already had gameId).
            for signal in self.signals:
                gid = str(signal.get("gameId") or "").strip()
                if not gid or signal.get("gameStart"):
                    continue
                start = extension_bridge.lookup_game_start(gid)
                if start:
                    signal["gameStart"] = start
                    changed = True
            if changed:
                self.signals[:] = extension_bridge.sort_signals(self.signals)
                self.refresh_list()
        finally:
            self._poll_busy = False

    # ---------------- list ---------------- #
    def _mode_changed(self, value: str) -> None:
        mode = backend.normalize_signals_open_mode(value)
        if self.mode.value() != mode:
            self.mode.set_value(mode)
        backend.save_signals_open_mode(mode)

    def _hide_custom_changed(self, checked: bool) -> None:
        backend.save_hide_custom_signals_preference(checked)
        self.refresh_list(preserve_scroll=True)

    def _hide_duplicates_changed(self, checked: bool) -> None:
        backend.save_hide_duplicate_signals_preference(checked)
        self.refresh_list(preserve_scroll=True)

    @staticmethod
    def _signal_duplicate_key(signal: dict) -> str:
        table = str(signal.get("number") or "").strip()
        name = backend.normalize_signal_name(signal.get("name"))
        time_text = str(signal.get("time") or "").strip()
        return f"{table}|{name}|{time_text}"

    def _selected_signal(self):
        items = self.tree.selectedItems()
        if not items:
            return None
        sid = items[0].data(0, Qt.ItemDataRole.UserRole)
        for s in self.signals:
            if str(s.get("id")) == str(sid):
                return s
        return None

    def _remember_selection(self) -> None:
        sig = self._selected_signal()
        self._selected_id = sig.get("id") if sig else None

    def refresh_list(self, *, preserve_scroll: bool = False) -> None:
        scroll_value = self.tree.verticalScrollBar().value() if preserve_scroll else None
        self.signals[:] = extension_bridge.sort_signals(self.signals)
        try:
            extension_bridge.save_active_signals(self.signals)
        except Exception:  # noqa: BLE001
            logger.exception("Failed to persist active signals")
        prev_id = self._selected_id
        self.tree.blockSignals(True)
        self.tree.clear()
        select_item = None
        previous_day = object()
        hidden_names = set(backend.load_hidden_signal_names()) if self.hide_custom.isChecked() else set()
        hide_dupes = self.hide_duplicates.isChecked()
        seen_dupes: set[str] = set()
        for signal in self.signals:
            sid = str(signal.get("id") or "")
            if not sid:
                continue
            if backend.normalize_signal_name(signal.get("name")) in hidden_names:
                continue
            if hide_dupes:
                key = self._signal_duplicate_key(signal)
                if key in seen_dupes:
                    continue
                seen_dupes.add(key)
            day = _signal_day(signal)
            if day != previous_day:
                heading = extension_bridge.format_signal_day_heading(day)
                hdr = QTreeWidgetItem(["", "", "", ""])
                hdr.setFlags(Qt.ItemFlag.ItemIsEnabled)
                hdr.setData(0, _DAY_ROLE, day.isoformat() if day else "")
                for c in range(4):
                    hdr.setBackground(c, QBrush(QColor("#303030")))
                self.tree.addTopLevelItem(hdr)
                hdr.setFirstColumnSpanned(True)
                self.tree.setItemWidget(
                    hdr, 0,
                    _day_header_widget(
                        heading, "Archive",
                        lambda d=day, h=heading: self.archive_day(d, h),
                    ),
                )
                previous_day = day
            item = QTreeWidgetItem([
                str(signal.get("number") or "—"),
                str(signal.get("name") or "Unknown"),
                str(signal.get("time") or "—"),
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, sid)
            self.tree.addTopLevelItem(item)
            if sid.startswith("sos-"):
                for column in range(self.tree.columnCount()):
                    item.setBackground(column, QBrush(QColor("#9b3333")))
                    item.setForeground(column, QBrush(QColor("#ffffff")))
                remove = _row_action_button(
                    "×", lambda signal_id=sid: self.dismiss_sos(signal_id))
                remove.setObjectName("signalRemove")
                remove.setToolTip("Remove SOS from your list")
                remove.setAccessibleName("Remove SOS from your list")
                self.tree.setItemWidget(item, 3, remove)
            else:
                archive_btn = _row_action_button(
                    "×",
                    lambda signal_id=sid: self.archive_one_by_id(signal_id),
                )
                archive_btn.setObjectName("signalRemove")
                archive_btn.setToolTip("Archive signal")
                archive_btn.setAccessibleName("Archive signal")
                self.tree.setItemWidget(item, 3, archive_btn)
            if prev_id and sid == str(prev_id):
                select_item = item
        self.tree.blockSignals(False)
        if select_item is not None:
            self.tree.setCurrentItem(select_item)
            if not preserve_scroll:
                self.tree.scrollToItem(select_item)
        if scroll_value is not None:
            self.tree.doItemsLayout()
            self.tree.verticalScrollBar().setValue(scroll_value)

    # ---------------- actions ---------------- #
    def archive_day(self, day, heading: str | None = None) -> None:
        """Archive every active signal that belongs to the given calendar day."""
        matches = [s for s in self.signals if _signal_day(s) == day]
        if not matches:
            return
        label = heading or extension_bridge.format_signal_day_heading(day)
        if not util.confirm(
            self,
            "Archive day",
            f"Archive all {len(matches)} signal(s) from {label}?",
        ):
            return
        ids = []
        for sig in list(matches):
            sid = str(sig.get("id") or "").strip()
            if not sid:
                continue
            extension_bridge.archive_signal(sig)
            extension_bridge.delete_signal_files(sid)
            ids.append(sid)
        if ids:
            extension_bridge.queue_extension_removal(*ids)
        id_set = set(ids)
        self.signals[:] = [s for s in self.signals if str(s.get("id")) not in id_set]
        if self._selected_id in id_set:
            self._selected_id = None
        self.refresh_list()
        logger.info(
            "User archived day %s (%s signal(s)): %s",
            label,
            len(ids),
            ", ".join(
                f"#{(s.get('number') or '—')} {(s.get('name') or '?')} [{str(s.get('id') or '')[:12]}]"
                for s in matches if str(s.get("id") or "").strip()
            ),
        )

    def clear_all(self) -> None:
        """Move every active signal into the archive (kept 3 days) and sync the extension popup."""
        if not self.signals:
            return
        snapshot = list(self.signals)
        ids = []
        for sig in snapshot:
            sid = str(sig.get("id") or "").strip()
            if not sid:
                continue
            extension_bridge.archive_signal(sig)
            extension_bridge.delete_signal_files(sid)
            ids.append(sid)
        if ids:
            extension_bridge.queue_extension_removal(*ids)
        self.signals[:] = []
        self._selected_id = None
        self.refresh_list()
        logger.info(
            "User cleared %s signal(s) into archive: %s",
            len(ids),
            ", ".join(
                f"#{(s.get('number') or '—')} {(s.get('name') or '?')} [{str(s.get('id') or '')[:12]}]"
                for s in snapshot if str(s.get("id") or "").strip()
            ),
        )

    def dismiss_sos(self, signal_id: str) -> None:
        """Remove this SOS locally without putting it in the archive."""
        sig = next((s for s in self.signals if str(s.get("id")) == signal_id), None)
        try:
            extension_bridge.dismiss_sos(signal_id)
            extension_bridge.delete_signal_files(signal_id)
            extension_bridge.queue_extension_removal(signal_id)
        except (OSError, ValueError):
            logger.exception("Failed to remove SOS signal: %s", signal_id)
            util.error(self, "Signals", "Could not remove the SOS signal. Please try again.")
            return
        self.signals[:] = [s for s in self.signals if str(s.get("id")) != signal_id]
        if self._selected_id == signal_id:
            self._selected_id = None
        self.refresh_list(preserve_scroll=True)
        logger.info(
            "User deleted SOS signal (not archived): table=%s name=%s id=%s",
            (sig or {}).get("number"),
            (sig or {}).get("name"),
            signal_id,
        )

    def archive_one_by_id(self, signal_id: str) -> None:
        sid = str(signal_id or "").strip()
        if not sid:
            return
        sig = next((s for s in self.signals if str(s.get("id")) == sid), None)
        if sig:
            self.archive_one(sig, preserve_scroll=True)

    def archive_one(self, sig: dict, *, preserve_scroll: bool = False) -> None:
        """Archive this signal and any same table/name/time duplicates with it."""
        if not sig:
            return
        sid = str(sig.get("id") or "").strip()
        if not sid:
            return
        key = self._signal_duplicate_key(sig)
        group = [
            s for s in self.signals
            if str(s.get("id") or "").strip()
            and self._signal_duplicate_key(s) == key
        ]
        if not group:
            group = [sig]
        ids: list[str] = []
        for row in group:
            rid = str(row.get("id") or "").strip()
            if not rid or rid in ids:
                continue
            extension_bridge.archive_signal(row)
            extension_bridge.delete_signal_files(rid)
            ids.append(rid)
        if ids:
            extension_bridge.queue_extension_removal(*ids)
        id_set = set(ids)
        self.signals[:] = [s for s in self.signals if str(s.get("id")) not in id_set]
        if self._selected_id in id_set or str(self._selected_id or "") in id_set:
            self._selected_id = None
        self.refresh_list(preserve_scroll=preserve_scroll)
        logger.info(
            "User archived signal group (%s): table=%s name=%s time=%s ids=%s",
            len(ids),
            sig.get("number"),
            sig.get("name"),
            sig.get("time") or "",
            ", ".join(ids),
        )

    def _emit_apply_to_payout(self) -> None:
        sig = self._selected_signal()
        if not sig or not sig.get("id"):
            util.warning(self, "Payouts", "Select a signal first.")
            return
        self.apply_to_payout.emit(sig)

    def _on_double_click(self, item, _col=0) -> None:
        if item is None or not item.data(0, Qt.ItemDataRole.UserRole):
            return  # date header row
        sig = self._selected_signal()
        if not sig or not sig.get("id"):
            logger.warning("Signals double-click: nothing selected")
            return
        if str(sig.get("id") or "").startswith("sos-"):
            SosTicketDialog(sig, self).exec()
            return
        game_id = _signal_game_id(sig)
        mode = backend.normalize_signals_open_mode(self.mode.value())
        if mode in ("Jira", "TTS"):
            logger.info("Signals %s mode → Signal Ticket (id=%s gameId=%s)",
                        mode, sig.get("id"), game_id or "(missing)")
            self.open_ticket.emit(sig)
            if game_id:
                _open_gat(game_id)
            if mode == "TTS":
                extension_bridge.request_tts_gp_scrape(str(sig.get("id") or ""), game_id)
            return
        # GAT: open GAT, scrape, then archive
        if not game_id:
            util.warning(self, "Signal", "This signal has no game ID, so its GAT cannot be opened.")
            return
        _open_gat(game_id)
        # Give TFA a moment to scrape GAT game-start onto the signal before archive.
        sid = str(sig.get("id") or "")

        def _archive_when_ready(tries: int = 0) -> None:
            current = next((s for s in self.signals if str(s.get("id")) == sid), None)
            if current is None:
                return
            if current.get("gameStart") or tries >= 20:  # ~10s
                self.archive_one(current)
                return
            QTimer.singleShot(500, lambda: _archive_when_ready(tries + 1))

        _archive_when_ready()

    def open_archive_dialog(self) -> None:
        ArchiveDialog(self).exec()
        self.refresh_list()

    def revert(self, sid: str) -> bool:
        restored = extension_bridge.restore_from_archive(sid)
        if not restored:
            return False
        self.signals[:] = [s for s in self.signals if str(s.get("id")) != sid]
        self.signals.append(restored)
        self.signals[:] = extension_bridge.sort_signals(self.signals)
        self._selected_id = sid
        self.refresh_list()
        logger.info("Reverted signal from archive: id=%s", sid)
        return True


class SosTicketDialog(QDialog):
    """Create an SOS downtime ticket using the table and game from the signal."""

    def __init__(self, signal: dict, parent=None):
        super().__init__(parent)
        self.signal = dict(signal)
        self._busy = False
        self.setWindowTitle("SOS ticket")
        self.setMinimumWidth(340)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.addWidget(bold("SOS — Table " + str(self.signal.get("number") or "—")))
        lay.addWidget(bold("Start Time (YYYY-MM-DD HH:MM)"))
        self.start_edit = DateTimeEdit()
        lay.addWidget(self.start_edit)
        lay.addWidget(bold("End Time (YYYY-MM-DD HH:MM)"))
        self.end_edit = DateTimeEdit()
        lay.addWidget(self.end_edit)
        self.create_btn = button("Create Ticket", self.create_ticket, "big", 160, 36)
        lay.addWidget(self.create_btn, 0, Qt.AlignmentFlag.AlignHCenter)

    def create_ticket(self) -> None:
        if self._busy:
            return
        table = str(self.signal.get("number") or "").strip()
        game_id = str(self.signal.get("gameId") or "").strip()
        if not table or not game_id:
            util.error(self, "SOS", "The signal is missing its table number or game ID. A ticket cannot be created from it.")
            return
        start, end = self.start_edit.text().strip(), self.end_edit.text().strip()
        if not util.valid_time_range(self, start, end):
            return
        self._busy = True
        self.create_btn.setEnabled(False)
        util.show_creating_overlay()

        def work():
            return backend.dt(table, start, end, game_id, 0, "")

        def finish(rc):
            self._busy = False
            self.create_btn.setEnabled(True)
            if rc == 0:
                page = self.parent()
                if page is not None and hasattr(page, "archive_one"):
                    page.archive_one(self.signal)
                self.accept()
                util.play_sound()
                util.show_tickets_created_popup()
            elif rc == -2:
                util.hide_creating_overlay(force=True)
                util.play_nudge_sound()
                util.show_jira_timeout_popup([table], on_retry=lambda *_: self.create_ticket())
            else:
                util.hide_creating_overlay(force=True)
                util.play_nudge_sound()
                util.show_ticket_bad_request_popup([table], on_retry=lambda *_: self.create_ticket())

        def failed(exc):
            self._busy = False
            self.create_btn.setEnabled(True)
            util.hide_creating_overlay(force=True)
            util.error(self, "SOS ticket", str(exc))

        run_job(work, finish, failed)

    def reject(self) -> None:
        if not self._busy:
            super().reject()

    def closeEvent(self, event) -> None:
        if self._busy:
            event.ignore()
        else:
            super().closeEvent(event)


class ArchiveDialog(QDialog):
    """Browse archived signals — day unarchive, plus Revert/Delete modes for per-row actions."""

    def __init__(self, page: SignalsPage):
        super().__init__(page)
        self._page = page
        self._mode = None  # None | "revert" | "delete"
        self.setWindowTitle("Archive")
        self.setFixedSize(*ARCHIVE_SIZE)
        self.setModal(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.addWidget(label("Archived signals", "bold"))

        hdr = QWidget()
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(6, 0, 0, 0)
        hl.setSpacing(0)
        for text, w in (("Table", W_TABLE), ("Signal", W_SIGNAL), ("Time", W_TIME)):
            lb = QLabel(text)
            lb.setFixedWidth(w)
            lb.setStyleSheet("font-weight: bold; font-size: 9pt; color: #a6a6a6;")
            hl.addWidget(lb)
        hl.addStretch(1)
        lay.addWidget(hdr)

        self.tree = QTreeWidget()
        self.tree.setObjectName("archive")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(4)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        for i, w in enumerate((W_TABLE, W_SIGNAL, W_TIME, W_ACTION)):
            self.tree.setColumnWidth(i, w)
        self.tree.header().setStretchLastSection(False)
        lay.addWidget(self.tree, 1)

        row = QHBoxLayout()
        self.revert_btn = button("Revert", self._toggle_revert, "secondary", 100)
        self.delete_btn = button("Delete", self._toggle_delete, "secondary", 100)
        self.delete_all_btn = button("Delete all", self._delete_all, "danger", 110)
        row.addWidget(self.revert_btn)
        row.addWidget(self.delete_btn)
        row.addWidget(self.delete_all_btn)
        row.addStretch(1)
        row.addWidget(button("Close", self.accept, None, 80))
        lay.addLayout(row)
        self._refresh()

    def _set_mode(self, mode: str | None) -> None:
        self._mode = mode
        if mode == "revert":
            self.revert_btn.set_chrome(bg="#2d7d2d", hover="#236b23")
        else:
            self.revert_btn.set_chrome(bg=theme.GRAY_BTN, hover=theme.GRAY_BTN_HOVER)
        # Inactive Delete matches Revert (gray); active = danger so the mode is obvious.
        if mode == "delete":
            self.delete_btn.set_chrome(bg=theme.DANGER, hover=theme.DANGER_HOVER)
        else:
            self.delete_btn.set_chrome(bg=theme.GRAY_BTN, hover=theme.GRAY_BTN_HOVER)
        self._refresh()

    def _toggle_revert(self) -> None:
        self._set_mode(None if self._mode == "revert" else "revert")

    def _toggle_delete(self) -> None:
        self._set_mode(None if self._mode == "delete" else "delete")

    def _refresh(self) -> None:
        entries = extension_bridge.sort_signals(extension_bridge.list_archive())
        self.delete_all_btn.setEnabled(
            any(str(entry.get("id") or "").strip() for entry in entries)
        )
        self.tree.clear()
        if not entries:
            empty = QTreeWidgetItem(["", "(empty)", "", ""])
            empty.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(empty)
            return
        previous_day = object()
        for entry in entries:
            sid = str(entry.get("id") or "")
            if not sid:
                continue
            day = _signal_day(entry)
            if day != previous_day:
                heading = extension_bridge.format_signal_day_heading(day)
                hdr = QTreeWidgetItem(["", "", "", ""])
                hdr.setFlags(Qt.ItemFlag.ItemIsEnabled)
                for c in range(4):
                    hdr.setBackground(c, QBrush(QColor("#303030")))
                self.tree.addTopLevelItem(hdr)
                hdr.setFirstColumnSpanned(True)
                self.tree.setItemWidget(
                    hdr, 0,
                    _day_header_widget(
                        heading, "Unarchive",
                        lambda d=day, h=heading: self._unarchive_day(d, h),
                    ),
                )
                previous_day = day
            item = QTreeWidgetItem([
                str(entry.get("number") or "—"),
                str(entry.get("name") or "Unknown"),
                str(entry.get("time") or "—"),
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, sid)
            self.tree.addTopLevelItem(item)
            if self._mode == "revert":
                self.tree.setItemWidget(
                    item, 3,
                    _row_action_button("↩", lambda signal_id=sid: self._revert_one(signal_id)),
                )
            elif self._mode == "delete":
                btn = _row_action_button(
                    "×", lambda signal_id=sid: self._delete_one(signal_id), danger=True)
                btn.setToolTip("Delete permanently")
                self.tree.setItemWidget(item, 3, btn)

    def _unarchive_day(self, day, heading: str | None = None) -> None:
        matches = [e for e in extension_bridge.list_archive() if _signal_day(e) == day]
        if not matches:
            return
        label = heading or extension_bridge.format_signal_day_heading(day)
        if not util.confirm(
            self,
            "Unarchive day",
            f"Unarchive all {len(matches)} signal(s) from {label}?",
        ):
            return
        restored = 0
        for entry in matches:
            if self._page.revert(str(entry.get("id") or "")):
                restored += 1
        self._refresh()
        logger.info("Unarchived day %s (%s signal(s))", label, restored)

    def _revert_one(self, sid: str) -> None:
        if self._page.revert(sid):
            self._refresh()

    def _delete_one(self, sid: str) -> None:
        if not sid:
            return
        if not util.confirm(
            self,
            "Delete archived signal",
            "Permanently delete this archived signal? This cannot be undone.",
            danger=True,
        ):
            return
        entry = next((e for e in extension_bridge.list_archive() if str(e.get("id")) == sid), None)
        if extension_bridge.delete_from_archive(sid):
            extension_bridge.queue_extension_removal(sid)
            self._refresh()
            logger.info(
                "User permanently deleted archived signal: table=%s name=%s id=%s",
                (entry or {}).get("number"),
                (entry or {}).get("name"),
                sid,
            )

    def _delete_all(self) -> None:
        entries = extension_bridge.list_archive()
        count = sum(1 for entry in entries if str(entry.get("id") or "").strip())
        if count == 0:
            return
        noun = "signal" if count == 1 else "signals"
        if not util.confirm(
            self,
            "Delete all",
            f"Are you sure you want to permanently delete all {count} archived {noun}? "
            "This cannot be undone.",
            danger=True,
        ):
            return
        removed = extension_bridge.delete_all_from_archive()
        if removed:
            extension_bridge.queue_extension_removal(*removed)
        self._refresh()
        logger.info("User permanently deleted all archived signals (%s)", len(removed))


# ====================================================================== #
#                      SIGNAL TICKET FORM (Ticket mode)                  #
# ====================================================================== #
class TicketDialog(Page):
    """Ticket form for a signal. Shown as a page (same as the original app's screen)."""

    open_signals = pyqtSignal()
    ticket_created = pyqtSignal(object)  # archived by SignalsPage after a successful create

    def __init__(self):
        super().__init__(TICKET_SIZE)
        self._signal: dict | None = None
        self._busy = False

        prefs = backend.load_signals_preferences()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.addWidget(make_header("Ticket", button("Back", self.go_back.emit, width=80)))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 8, 8, 0)
        lay.setSpacing(2)
        outer.addWidget(scroll, 1)

        # ---- read-only info ----
        top = QHBoxLayout()
        col1, col2 = QVBoxLayout(), QVBoxLayout()
        col1.addWidget(bold("Table number"))
        col2.addWidget(bold("Game Type"))
        self.table_entry = self._ro_entry()
        self.game_type_entry = self._ro_entry()
        col1.addWidget(self.table_entry)
        col2.addWidget(self.game_type_entry)
        top.addLayout(col1)
        top.addSpacing(8)
        top.addLayout(col2)
        lay.addLayout(top)
        lay.addSpacing(8)
        lay.addWidget(bold("Table name"))
        self.name_entry = self._ro_entry()
        lay.addWidget(self.name_entry)
        lay.addSpacing(8)
        self.gp_block = QWidget()
        gp_lay = QVBoxLayout(self.gp_block)
        gp_lay.setContentsMargins(0, 0, 0, 0)
        gp_lay.setSpacing(2)
        gp_lay.addWidget(bold("Game Presenter"))
        self.gp_name_entry = self._ro_entry()
        self.gp_name_entry.setPlaceholderText("Waiting for Game Presenter…")
        gp_lay.addWidget(self.gp_name_entry)
        gp_lay.addSpacing(8)
        gp_lay.addWidget(bold("Game Presenter ID"))
        self.gp_id_entry = self._ro_entry()
        gp_lay.addWidget(self.gp_id_entry)
        lay.addWidget(self.gp_block)
        self.gp_block.hide()
        lay.addSpacing(8)
        lay.addWidget(bold("Game ID"))
        self.game_id_entry = QLineEdit()
        self.game_id_entry.setPlaceholderText("Enter game ID if missing from the signal")
        self.game_id_entry.textChanged.connect(self._sync_common_incident_game_id)
        lay.addWidget(self.game_id_entry)
        lay.addSpacing(8)
        lay.addWidget(bold("Game Timestamp"))
        ts_row = QHBoxLayout()
        ts_row.setSpacing(8)
        self.game_ts_entry = QLineEdit()
        self.game_ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
        ts_row.addWidget(self.game_ts_entry, 1)
        self.retry_gat_btn = button("Retry", self._retry_gat_capture, "secondary", 72)
        self.retry_gat_btn.setToolTip("Re-scrape Start Time and re-capture the GAT screenshot")
        ts_row.addWidget(self.retry_gat_btn)
        lay.addLayout(ts_row)
        lay.addSpacing(10)

        # ---- downtime ----
        self._game_ts_watch_gen = 0
        self._gat_crop_attached = ""
        self.downtime_cb = QCheckBox("Downtime from screenshots")
        self.downtime_cb.setChecked(bool(prefs.get("signal_downtime_from_screenshots", False)))
        self.downtime_cb.toggled.connect(self._on_downtime_toggle)
        lay.addWidget(self.downtime_cb)
        self.dt_fields = QWidget()
        dl = QVBoxLayout(self.dt_fields)
        dl.setContentsMargins(0, 4, 0, 6)
        dl.setSpacing(2)
        dl.addWidget(bold("Start Time (YYYY-MM-DD HH:MM)"))
        self.start_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:30")
        self.start_edit.setText("")
        dl.addWidget(self.start_edit)
        dl.addSpacing(6)
        dl.addWidget(bold("End Time (YYYY-MM-DD HH:MM)"))
        self.end_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:45")
        self.end_edit.setText("")
        dl.addWidget(self.end_edit)
        lay.addWidget(self.dt_fields)
        self.dt_fields.setEnabled(not self.downtime_cb.isChecked())

        # ---- issue type ----
        self.roulette_sel = SegmentedButton(["Roulette", "Lightning Roulette"], "Roulette")
        self.roulette_sel.changed.connect(lambda _v: self._apply_issue_types())
        self.roulette_sel.hide()
        lay.addWidget(self.roulette_sel, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(6)
        lay.addWidget(bold("Issue type"))
        self.issue_combo = util.NoScrollComboBox()
        self.issue_combo.setFixedWidth(280)
        self.issue_combo.addItems(issue_types.GAME_ISSUE_TYPES)
        self.issue_combo.currentTextChanged.connect(self._issue_changed)
        lay.addWidget(self.issue_combo, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(8)

        self.zones = SensorZones()
        lay.addWidget(self.zones)

        self.ball_frame = QWidget()
        bl = QHBoxLayout(self.ball_frame)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(QLabel("Game resolution"))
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
        sl.addWidget(QLabel("Shaker number"))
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

        lay.addSpacing(4)
        self._images_block = QWidget()
        images_lay = QVBoxLayout(self._images_block)
        images_lay.setContentsMargins(0, 0, 0, 0)
        images_lay.setSpacing(4)
        images_lay.addWidget(bold("Images"))
        self.images = ImagePicker(110, 80)
        images_lay.addWidget(self.images)
        lay.addWidget(self._images_block)
        lay.addSpacing(4)
        self.create_btn = button("Create Ticket", self.create_ticket, "big", 160, 36)
        lay.addWidget(self.create_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)

        self._issue_changed()

    # ---------------- helpers ---------------- #
    @staticmethod
    def _ro_entry() -> QLineEdit:
        e = QLineEdit()
        e.setReadOnly(True)
        return e

    def _game_type(self) -> str:
        return self.game_type_entry.text().strip()

    def _on_downtime_toggle(self, enabled: bool) -> None:
        backend.save_signal_downtime_from_screenshots_preference(enabled)
        self.dt_fields.setEnabled(not enabled)

    def _retry_gat_capture(self) -> None:
        """Re-open/focus GAT via TFA: scrape Start Time again and re-take the screenshot."""
        game_id = self.game_id_entry.text().strip() or _signal_game_id(self._signal or {})
        if not game_id:
            util.warning(self, "Retry", "Enter a game ID first.")
            return
        if not extension_bridge.extension_connected():
            util.warning(self, "Retry", "Ticket Factory Assist is not connected.")
            return
        # Drop the previous auto-attached crop so the new one can replace it.
        previous = extension_bridge.lookup_gat_crop(game_id)
        if previous is not None:
            prev = str(previous)
            self.images.paths[:] = [
                p for p in self.images.paths
                if os.path.abspath(p) != os.path.abspath(prev)
            ]
            self.images._refresh()
        self._gat_crop_attached = ""
        self.game_ts_entry.setText("")
        self.game_ts_entry.setPlaceholderText("Waiting for GAT scrape…")
        if not extension_bridge.retry_gat_scrape_and_capture(game_id):
            util.warning(self, "Retry", "Could not reach Ticket Factory Assist.")
            return
        self._game_ts_watch_gen += 1
        gen = self._game_ts_watch_gen
        self._arm_game_ts_watch(gen)
        self._arm_gat_crop_watch(gen)
        logger.info("Retry GAT scrape/screenshot requested for gameId=%s", game_id)

    def _sync_common_incident_game_id(self, *_args) -> None:
        gid = self.game_id_entry.text().strip() or _signal_game_id(self._signal or {})
        has = bool(gid)
        self.table_equipment.set_has_game_id(has)
        self.dealer_module.set_has_game_id(has)

    def _issue_changed(self, *_args) -> None:
        issue = self.issue_combo.currentText()
        gt = self._game_type()
        self.zones.set_history_game_type(gt)
        self.winning_number.set_history_game_type(gt)
        self.scalable_bj.set_history_game_type(gt)
        self.table_equipment.set_history_game_type(gt)
        self.dealer_module.set_history_game_type(gt)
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
        self._images_block.setVisible(not common)
        self._sync_common_incident_game_id()

    def _apply_issue_types(self) -> None:
        values = issue_types.choices(self._game_type(), self.roulette_sel.value()) or ["(no issue types)"]
        current = self.issue_combo.currentText()
        self.issue_combo.blockSignals(True)
        self.issue_combo.clear()
        self.issue_combo.addItems(values)
        self.issue_combo.setCurrentText(current if current in values else values[0])
        self.issue_combo.blockSignals(False)
        self._issue_changed(self.issue_combo.currentText())
        self._issue_changed()

    # ---------------- load ---------------- #
    def load(self, sig) -> None:
        """Fill the read-only fields from the signal + tables.csv and reset the form extras."""
        self._signal = sig if isinstance(sig, dict) else None
        table_num, table_name, game_type = "", "—", "—"
        if isinstance(sig, dict):
            table_num = str(sig.get("number") or "").strip()
            if table_num:
                if backend.load_table_fetch_mode() == "on_demand":
                    table_name = game_type = "Looking up table…"
                else:
                    looked = backend.getTableName(table_num)
                    table_name = str(looked) if (looked != -1 and looked) else "(not in tables.csv)"
                    gt = backend.getTableGameType(table_num)
                    if gt != -1 and gt:
                        game_type = str(gt)
                    elif table_name == "(not in tables.csv)":
                        game_type = "(not in tables.csv)"
            else:
                table_name = game_type = "(no table on signal)"
        self.table_entry.setText(table_num or "—")
        self.name_entry.setText(table_name)
        self.game_type_entry.setText(game_type)
        game_id = _signal_game_id(sig) if isinstance(sig, dict) else ""
        self._arm_tts_gp_fields(sig if isinstance(sig, dict) else None)
        self.game_id_entry.setText(game_id)
        self.game_id_entry.setReadOnly(bool(game_id))
        self.game_id_entry.setPlaceholderText(
            "" if game_id else "Enter game ID if missing from the signal"
        )
        game_ts = ""
        if isinstance(sig, dict):
            game_ts = extension_bridge.format_payout_timestamp(
                {"gameStart": sig.get("gameStart")}
            ) if sig.get("gameStart") else ""
        self.game_ts_entry.setText(game_ts)
        self.game_ts_entry.setPlaceholderText(
            "Waiting for GAT scrape…" if (game_id and not game_ts) else "YYYY-MM-DD HH:MM:SS UTC"
        )
        self._game_ts_watch_gen += 1
        self._gat_crop_attached = ""
        # Clear images before arming crop watch — otherwise an immediate attach
        # is wiped by clear() and the watch thinks it already succeeded.
        self.images.clear()
        if game_id and not game_ts:
            self._arm_game_ts_watch(self._game_ts_watch_gen)
        if game_id:
            self._arm_gat_crop_watch(self._game_ts_watch_gen)
        if "roulette" in game_type.casefold():
            self.roulette_sel.show()
            self.roulette_sel.set_value("Lightning Roulette" if "lightning" in game_type.casefold()
                                        else "Roulette")
        else:
            self.roulette_sel.hide()
        self._apply_issue_types()
        self.zones.reset()
        self.winning_number.reset()
        self.integrity_signal.reset()
        self.scalable_bj.reset()
        self.table_equipment.reset()
        self.dealer_module.reset()
        self._sync_common_incident_game_id()
        self.ball_resolution.setCurrentText("Canceled")
        self.undo_cb.setChecked(True)
        for cb in self.shaker_cbs:
            cb.setChecked(False)
        self.start_edit.setText("")
        self.end_edit.setText("")
        prefs = backend.load_signals_preferences()
        self.downtime_cb.blockSignals(True)
        self.downtime_cb.setChecked(bool(prefs.get("signal_downtime_from_screenshots", False)))
        self.downtime_cb.blockSignals(False)
        self.dt_fields.setEnabled(not self.downtime_cb.isChecked())
        self._lookup_generation = getattr(self, "_lookup_generation", 0) + 1
        generation = self._lookup_generation
        self.create_btn.setEnabled(not self._busy)
        if table_num and backend.load_table_fetch_mode() == "on_demand":
            self.create_btn.setEnabled(False)
            def complete(entry):
                if generation != self._lookup_generation:
                    return
                if not entry:
                    self.name_entry.setText("(table not found)")
                    self.game_type_entry.setText("—")
                    self._apply_issue_types()
                    return
                self.name_entry.setText(entry[2] or "—")
                self.game_type_entry.setText(entry[5] or "—")
                self._apply_issue_types()
                self.create_btn.setEnabled(not self._busy)
            def failed(exc):
                if generation != self._lookup_generation:
                    return
                self.name_entry.setText("(lookup failed)")
                self.game_type_entry.setText("—")
                self._apply_issue_types()
                util.error(self, "Table lookup", f"Could not look up table {table_num}: {exc}")
            run_job(lambda: backend._lookup_table(table_num), complete, failed)

    def _arm_tts_gp_fields(self, sig: dict | None) -> None:
        """TTS tickets show the scraped Game Presenter and the id from the GP list."""
        tts = backend.normalize_signals_open_mode(
            backend.load_signals_preferences().get("signals_open_mode", "Jira")
        ) == "TTS"
        self.gp_block.setVisible(tts)
        self.gp_name_entry.setText("")
        self.gp_id_entry.setText("")
        self._tts_gp_gen = getattr(self, "_tts_gp_gen", 0) + 1
        if not tts or not sig:
            return
        self.gp_name_entry.setPlaceholderText("Waiting for Game Presenter…")
        self.gp_id_entry.setPlaceholderText("")
        self._watch_tts_gp(self._tts_gp_gen, str(sig.get("id") or ""))

    def _watch_tts_gp(self, generation: int, signal_id: str, tries: int = 0) -> None:
        if generation != getattr(self, "_tts_gp_gen", 0) or not signal_id:
            return
        name = ""
        ids: list[str] = []
        list_ready = False
        try:
            name = tts_dealers.gp_name_for(signal_id)
            list_ready = tts_dealers.saved_today(extension_bridge.desktop_dir())
            if name and list_ready:
                ids = tts_dealers.ids_for_name(
                    name, extension_bridge.desktop_dir() / tts_dealers.XLSX_NAME
                )
        except Exception:  # noqa: BLE001
            logger.debug("TTS Game Presenter lookup failed", exc_info=True)
        if name:
            self.gp_name_entry.setText(name)
            self.gp_name_entry.setPlaceholderText("")
            if ids:
                self.gp_id_entry.setText(", ".join(ids))
                self.gp_id_entry.setPlaceholderText("")
                return
            if list_ready:
                self.gp_id_entry.setPlaceholderText("Name not in today's GP list")
                return
            self.gp_id_entry.setPlaceholderText("Waiting for today's GP list…")
            # The GP list retries every 10s until one successful fetch.
            QTimer.singleShot(400, lambda: self._watch_tts_gp(generation, signal_id, tries + 1))
            return
        if tries >= 50:  # ~20s, same window TFA keeps scraping
            if not self.gp_name_entry.text().strip():
                self.gp_name_entry.setPlaceholderText("Game Presenter not found")
            return
        QTimer.singleShot(400, lambda: self._watch_tts_gp(generation, signal_id, tries + 1))

    def _arm_game_ts_watch(self, generation: int, tries: int = 0) -> None:
        """Poll ~10s for GAT Start Time (by signal gameId), then allow manual entry."""
        if generation != self._game_ts_watch_gen:
            return
        if self.game_ts_entry.text().strip():
            return
        sid = str((self._signal or {}).get("id") or "")
        game_id = self.game_id_entry.text().strip()
        found = ""
        try:
            # Primary path: TFA POSTs /game-start keyed by the signal's gameId.
            if game_id:
                start = extension_bridge.lookup_game_start(game_id)
                if start:
                    found = start
            if not found:
                result = extension_bridge.poll_inbox({sid} if sid else set())
                for signal in result.get("added") or []:
                    if sid and str(signal.get("id") or "") != sid:
                        continue
                    sig_gid = str(signal.get("gameId") or "").strip()
                    if game_id and sig_gid and sig_gid.casefold() != game_id.casefold():
                        continue
                    ts = extension_bridge.format_payout_timestamp(signal) if signal.get("gameStart") else ""
                    if ts:
                        found = ts
                        break
            if not found and sid:
                for signal in extension_bridge.load_active_signals():
                    if str(signal.get("id") or "") != sid:
                        continue
                    ts = extension_bridge.format_payout_timestamp(signal) if signal.get("gameStart") else ""
                    if ts:
                        found = ts
                        break
                    sig_gid = str(signal.get("gameId") or game_id or "").strip()
                    if sig_gid:
                        start = extension_bridge.lookup_game_start(sig_gid)
                        if start:
                            found = start
                    break
        except Exception:  # noqa: BLE001
            logger.debug("Game timestamp watch poll failed", exc_info=True)
        if found:
            self.game_ts_entry.setText(found)
            self.game_ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
            if self._signal is not None:
                self._signal["gameStart"] = found
            return
        if tries >= 25:  # ~10s at 400ms (GAT page load + scrape)
            self.game_ts_entry.setPlaceholderText(
                "Enter game timestamp (YYYY-MM-DD HH:MM:SS UTC)"
            )
            return
        QTimer.singleShot(400, lambda: self._arm_game_ts_watch(generation, tries + 1))

    def _try_attach_gat_crop(self) -> bool:
        """Auto-attach the DOM-cropped GAT cards when TFA has posted them."""
        game_id = self.game_id_entry.text().strip()
        if not game_id:
            return False
        path = extension_bridge.lookup_gat_crop(game_id)
        if path is None:
            return False
        abs_path = os.path.abspath(str(path))
        already = any(os.path.abspath(p) == abs_path for p in self.images.paths)
        if already and self._gat_crop_attached.casefold() == game_id.casefold():
            return True
        if not already:
            self.images.add_paths([abs_path])
            prefs = backend.load_signals_preferences()
            if prefs.get("signal_gat_crop_save_desktop"):
                extension_bridge.copy_gat_crop_to_desktop(
                    game_id, self.game_ts_entry.text().strip()
                )
            logger.info("Auto-attached GAT crop for gameId=%s path=%s", game_id, abs_path)
        self._gat_crop_attached = game_id
        return True

    def _arm_gat_crop_watch(self, generation: int, tries: int = 0) -> None:
        """Poll ~15s for the GAT crop after the ticket page opens / retry."""
        if generation != self._game_ts_watch_gen:
            return
        if self._try_attach_gat_crop():
            return
        if tries >= 40:
            return
        QTimer.singleShot(400, lambda: self._arm_gat_crop_watch(generation, tries + 1))

    # ---------------- create ---------------- #
    def create_ticket(self) -> None:
        logger.info("Button pressed: Create Ticket (Signal)")
        if self._busy:
            logger.warning("Signal ticket create ignored — already in progress")
            return
        sig = self._signal or {}
        table = str(sig.get("number") or "").strip()
        if not table:
            util.error(self, "Ticket", "Signal is missing table number.")
            return

        game_type = self._game_type()
        issue_label = self.issue_combo.currentText()
        values = issue_types.choices(game_type, self.roulette_sel.value())
        if not issue_label or issue_label not in values or issue_label.startswith("("):
            util.error(self, "Ticket", f"No valid issue type for game type “{game_type}”.")
            return

        issue_type = issue_types.jira_issue_type(game_type, issue_label, undo_balls=self.undo_cb.isChecked())
        if issue_type is None:
            util.info(self, "Ticket", f"Jira field mapping is not implemented yet for: {issue_label}")
            return

        is_table_equipment = issue_type == "table_equipment_monitor_video"
        is_dealer_module = issue_type in (
            "dealer_module_browser_crash",
            "dealer_module_dm_closed",
        )
        is_common = is_table_equipment or is_dealer_module
        game_id = self.game_id_entry.text().strip() or _signal_game_id(sig)
        if not game_id and not is_common:
            util.error(self, "Ticket", "Enter a game ID.")
            self.game_id_entry.setFocus()
            return
        if game_id and self._signal is not None:
            self._signal["gameId"] = game_id

        table_equipment = None
        dealer_module = None
        if is_table_equipment:
            self._sync_common_incident_game_id()
            table_equipment = self.table_equipment.selection()
            if table_equipment is None:
                util.error(
                    self,
                    "Ticket",
                    "Tick at least one affected component and enter unavailability start/end.",
                )
                return
            images = list(self.table_equipment.images.paths)
            start_time = table_equipment["start"]
            end_time = table_equipment["end"]
        elif is_dealer_module:
            self._sync_common_incident_game_id()
            dealer_module = self.dealer_module.selection()
            if dealer_module is None:
                util.error(
                    self,
                    "Ticket",
                    "Tick Module and enter unavailability start/end.",
                )
                return
            images = list(self.dealer_module.images.paths)
            start_time = dealer_module["start"]
            end_time = dealer_module["end"]
        else:
            images = list(self.images.paths)
            if self.downtime_cb.isChecked():
                times = sorted(t for image in images if (t := util.parse_time_from_filename(image)))
                if len(times) < 2:
                    util.warning(self, "Ticket", "Add at least 2 images with a timestamp in the file name "
                                 "(e.g. 2026-01-31_12-30-45) for downtime.")
                    return
                start_time, end_time = (t.strftime("%Y-%m-%d %H:%M") for t in times[:2])
            else:
                start_time, end_time = self.start_edit.text().strip(), self.end_edit.text().strip()
                if not start_time and not end_time:
                    start_time = end_time = util.now()  # Jira "table not affected" path
        if not util.valid_time_range(self, start_time, end_time):
            return
        include_dt = start_time != end_time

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
        elif is_table_equipment:
            description = (table_equipment or {}).get("description") or self.table_equipment.optional_description()
            typed_description = description
        elif is_dealer_module:
            description = (dealer_module or {}).get("description") or self.dealer_module.optional_description()
            typed_description = description
        if issue_type == "ball_fell_into_bulb" and self.ball_resolution.currentText() == "Resolved":
            issue_type = "ball_fell_into_bulb_resolved"
            description = "Game resumed as the ball was still in the tube."
            typed_description = ""

        timestamp = self.game_ts_entry.text().strip()
        if not timestamp:
            timestamp = extension_bridge.format_payout_timestamp(sig) or ""
        if game_id:
            if not timestamp:
                util.error(self, "Ticket", "Enter the game timestamp from GAT (YYYY-MM-DD HH:MM:SS UTC).")
                self.game_ts_entry.setFocus()
                return
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", timestamp, re.I):
                util.error(self, "Ticket", "Game timestamp must look like YYYY-MM-DD HH:MM:SS UTC.")
                self.game_ts_entry.setFocus()
                return
            if self._signal is not None:
                self._signal["gameStart"] = timestamp
        else:
            timestamp = ""
        logger.info("Signal ticket create: table=%s game_type=%s game_id=%s issue=%s downtime=%s",
                    table, game_type, game_id or "(none)", issue_label, include_dt)

        self._busy = True
        self.create_btn.setEnabled(False)
        util.show_creating_overlay()

        def work():
            return backend.gameIssue(
                table, start_time, end_time, game_id, issue_type, timestamp,
                images, description=description, shakers=shakers,
                winning_number=winning_number, card_issue=card_issue,
                table_equipment=table_equipment,
                dealer_module=dealer_module,
                integrity_signal=integrity_signal,
            )

        def finish(rc):
            try:
                if rc == 0:
                    if typed_description:
                        util.note_description_used(
                            typed_description,
                            section="game",
                            game_type=game_type,
                        )
                    # GAT already opened on signal double-click — don't open again here.
                    util.play_sound()
                    util.show_tickets_created_popup()
                    self._apply_issue_types()
                    try:
                        extension_bridge.trash_ticket_screenshots(
                            game_id, images, game_start=timestamp or ""
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("trash_ticket_screenshots failed after signal ticket")
                    self.images.clear()
                    if isinstance(sig, dict) and sig.get("id"):
                        self.ticket_created.emit(dict(sig))
                elif rc == -2:
                    util.hide_creating_overlay(force=True)
                    util.play_nudge_sound()
                    util.show_jira_timeout_popup([table], on_retry=lambda *_: self.create_ticket())
                else:
                    util.hide_creating_overlay(force=True)
                    util.play_nudge_sound()
                    util.show_ticket_bad_request_popup([table], on_retry=lambda *_: self.create_ticket())
            finally:
                util.hide_creating_overlay()
                self._busy = False
                self.create_btn.setEnabled(True)

        def failed(_exc):
            finish(-1)

        run_job(work, finish, failed)
