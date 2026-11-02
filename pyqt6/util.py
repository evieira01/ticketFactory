"""Shared helpers for the PyQt6 port: sounds, background jobs, overlay, popups, small widgets."""

from __future__ import annotations

import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger(__name__)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff);;All files (*.*)"


# ------------------ sounds ------------------ #
def play_sound(filename: str = "Speech On.wav") -> None:
    try:
        import winsound

        media_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Media")
        sound_path = os.path.join(media_dir, filename)
        winsound.PlaySound(sound_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception as e:  # noqa: BLE001
        logger.warning("Failed to play sound %s: %s", filename, e)


def play_nudge_sound() -> None:
    play_sound("Windows Message Nudge.wav")


# ------------------ time ------------------ #
DATETIME_FMT = "%Y-%m-%d %H:%M"


def now_datetime() -> datetime:
    return datetime.now()


def now() -> str:
    """Current local time as 'YYYY-MM-DD HH:MM' (the default for every time field)."""
    return datetime.now().strftime(DATETIME_FMT)


def valid_time_range(parent, start_time: str, end_time: str) -> bool:
    """Same validation as the original app; shows an error box on failure."""
    try:
        start = datetime.strptime(start_time.strip(), DATETIME_FMT)
        end = datetime.strptime(end_time.strip(), DATETIME_FMT)
    except ValueError:
        error(parent, "Invalid time", "Enter start and end times as YYYY-MM-DD HH:MM.")
        return False
    if start > end:
        error(parent, "Invalid time", "Start time cannot be later than end time.")
        return False
    return True


# ------------------ UI-thread bus + background jobs ------------------ #
class _UiBus(QObject):
    call = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def _run(self, fn):
        try:
            fn()
        except Exception:  # noqa: BLE001
            logger.exception("UI callback failed")


_bus: Optional[_UiBus] = None


def init_ui_bus() -> None:
    """Create the bus on the GUI thread (call once after QApplication exists)."""
    global _bus
    if _bus is None:
        _bus = _UiBus()


def run_on_ui(fn: Callable[[], None]) -> None:
    """Run ``fn`` on the GUI thread (safe to call from worker threads)."""
    if _bus is None:
        init_ui_bus()
    _bus.call.emit(fn)


class Job(QRunnable):
    """Run ``fn`` on the global thread pool; deliver result/exception on the GUI thread."""

    def __init__(self, fn: Callable[[], object], on_done=None, on_error=None):
        super().__init__()
        self.fn = fn
        self.on_done = on_done
        self.on_error = on_error
        self.setAutoDelete(True)

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001
            logger.exception("Background job failed")
            if self.on_error:
                run_on_ui(lambda e=exc: self.on_error(e))
            return
        if self.on_done:
            run_on_ui(lambda r=result: self.on_done(r))


_jobs_keepalive: set = set()


def run_job(fn, on_done=None, on_error=None) -> Job:
    job = Job(fn, on_done, on_error)
    QThreadPool.globalInstance().start(job)
    return job


# ------------------ main window reference ------------------ #
_main_window: Optional[QWidget] = None


def set_main_window(win: QWidget) -> None:
    global _main_window
    _main_window = win


def main_window() -> Optional[QWidget]:
    return _main_window


def center_on(widget: QWidget, parent: Optional[QWidget] = None) -> None:
    parent = parent or _main_window
    widget.adjustSize()
    if parent is None:
        return
    geo = parent.frameGeometry()
    x = geo.x() + (geo.width() - widget.width()) // 2
    y = geo.y() + (geo.height() - widget.height()) // 2
    widget.move(max(0, x), max(0, y))


# ------------------ message boxes ------------------ #
def info(parent, title: str, text: str) -> None:
    QMessageBox.information(parent or _main_window, title, text)


def warning(parent, title: str, text: str) -> None:
    QMessageBox.warning(parent or _main_window, title, text)


def error(parent, title: str, text: str) -> None:
    QMessageBox.critical(parent or _main_window, title, text)


def confirm(parent, title: str, text: str) -> bool:
    r = QMessageBox.question(parent or _main_window, title, text)
    return r == QMessageBox.StandardButton.Yes


# ------------------ small widget factories ------------------ #
def label(text: str = "", name: Optional[str] = None, wrap: bool = False,
          align: Optional[Qt.AlignmentFlag] = None) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    if wrap:
        lb.setWordWrap(True)
    if align is not None:
        lb.setAlignment(align)
    return lb


def bold(text: str, align: Optional[Qt.AlignmentFlag] = None) -> QLabel:
    return label(text, "bold", align=align)


def button(text: str, slot=None, name: Optional[str] = None, width: Optional[int] = None,
           height: Optional[int] = None) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if width:
        b.setFixedWidth(width)
    if height:
        b.setFixedHeight(height)
    # Prevent layouts from stretching menu buttons into long flat bars
    b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if slot is not None:
        b.clicked.connect(lambda _checked=False: slot())
    return b


class Page(QWidget):
    """Base for every screen. Emits ``go_back`` / ``size_request(w, h)``."""

    go_back = pyqtSignal()
    size_request = pyqtSignal(int, int)

    def __init__(self, size: tuple[int, int]):
        super().__init__()
        self.setObjectName("page")
        self.page_size = size

    def on_show(self) -> None:  # called by the main window when this page is displayed
        self.size_request.emit(*self.page_size)


def make_header(title: str, *right_widgets: QWidget) -> QWidget:
    """Title on the left, buttons on the right (CTk 'top bar')."""
    w = QWidget()
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(label(title, "pageTitle"))
    row.addStretch(1)
    for i, rw in enumerate(right_widgets):
        row.addWidget(rw)
        if i < len(right_widgets) - 1:
            row.addSpacing(8)
    return w


class SegmentedButton(QFrame):
    """CTkSegmentedButton replacement."""

    changed = pyqtSignal(str)

    def __init__(self, values: Iterable[str], current: Optional[str] = None, width: Optional[int] = None,
                 height: Optional[int] = None, large: bool = False, equal: bool = True):
        super().__init__()
        self.setObjectName("segmented")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        btn_name = "segBtnLarge" if large else "segBtn"
        for v in values:
            b = QPushButton(v)
            b.setObjectName(btn_name)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            group.addButton(b)
            # equal=True: stretch share (Kibana etc). equal=False: size to label (tab titles).
            row.addWidget(b, 1 if equal else 0)
            self._buttons[v] = b
            b.clicked.connect(lambda _c=False, val=v: self.changed.emit(val))
        vals = list(self._buttons)
        if vals:
            self._buttons[current if current in self._buttons else vals[0]].setChecked(True)
        if width:
            self.setFixedWidth(width)
        if height:
            self.setFixedHeight(height)

    def value(self) -> str:
        for v, b in self._buttons.items():
            if b.isChecked():
                return v
        return ""

    def set_value(self, value: str) -> None:
        if value in self._buttons:
            self._buttons[value].setChecked(True)


class SegmentedTabs(QWidget):
    """CTkTabview: bordered pane + segmented control straddling the top border.

    CTk defaults: button_height=26, outer_button_overhang=8.
    Maintenance (main.pyw) bumps height to 42 / font 14 — pass tab_height=42 there.
    """

    currentChanged = pyqtSignal(int)

    # CTk packs the segmented control with corner_radius inset and sticky='ns' (centered).
    _SIDE = 6
    _OUTER_SPACING = 4
    _OVERHANG = 8  # CTkTabview._outer_button_overhang

    def __init__(self, tab_height: int = 26, bordered: bool = True):
        super().__init__()
        # Host must stay transparent so window BG shows above/beside the overhang
        self.setAutoFillBackground(False)
        self._TAB_H = tab_height

        self._labels: list[str] = []
        self._seg: Optional[SegmentedButton] = None

        self._pane = QFrame(self)
        # Maintenance uses bordered CTkTabview; Description copy uses default (no border)
        self._pane.setObjectName("tabview" if bordered else "tabviewFlat")
        self._pane.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        pane_lay = QVBoxLayout(self._pane)
        # Clear the portion of the segmented control that sits on the pane
        top_pad = self._TAB_H - self._OVERHANG + 4
        # Bordered (Maintenance): inset like CTk; flat (Description): still gray17 body, less inset
        side = 10 if bordered else 6
        pane_lay.setContentsMargins(side, top_pad, side, side if bordered else 6)
        pane_lay.setSpacing(0)
        self._stack = QStackedWidget()
        pane_lay.addWidget(self._stack)

    def addTab(self, widget, label: str) -> int:  # noqa: N802
        # Transparent page via objectName only — never setStyleSheet on the page
        # (that makes child QPushButton/QComboBox lose their fills).
        widget.setObjectName("tabPage")
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._stack.addWidget(widget)
        self._labels.append(label)
        self._rebuild_seg()
        self._layout_children()
        return len(self._labels) - 1

    def _rebuild_seg(self) -> None:
        current = self.tabText(self.currentIndex()) if self._seg else None
        if self._seg is not None:
            self._seg.hide()
            self._seg.setParent(None)
            self._seg.deleteLater()
            self._seg = None
        if not self._labels:
            return
        cur = current if current in self._labels else self._labels[0]
        # CTk default font ~10pt; maintenance configure(size=14) → segBtnLarge 12pt.
        # equal=False so "Daily Cleaning" isn't clipped by equal stretch.
        self._seg = SegmentedButton(
            self._labels, cur, height=self._TAB_H, large=self._TAB_H >= 36, equal=False)
        self._seg.setParent(self)
        self._seg.setObjectName("tabSegmented")
        self._seg.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # CTk: default border_width=2; maintenance configures border_width=4
        pad = 4 if self._TAB_H >= 36 else 2
        self._seg.layout().setContentsMargins(pad, pad, pad, pad)
        # Lock each segment to its label width so "Daily Cleaning" can't be squeezed
        for b in self._seg._buttons.values():
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 16)
            b.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        self._seg.changed.connect(self._on_seg_changed)
        self._seg.show()
        self._seg.raise_()

    def _on_seg_changed(self, label: str) -> None:
        if label in self._labels:
            idx = self._labels.index(label)
            self._stack.setCurrentIndex(idx)
            self.currentChanged.emit(idx)

    def count(self) -> int:
        return len(self._labels)

    def currentIndex(self) -> int:  # noqa: N802
        return self._stack.currentIndex()

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        if 0 <= index < len(self._labels):
            self._stack.setCurrentIndex(index)
            if self._seg is not None:
                self._seg.set_value(self._labels[index])
            self.currentChanged.emit(index)

    def tabText(self, index: int) -> str:  # noqa: N802
        return self._labels[index] if 0 <= index < len(self._labels) else ""

    def widget(self, index: int):
        return self._stack.widget(index)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._layout_children()

    def _seg_width_for(self, pane_w: int) -> int:
        """Wide enough for every label (esp. Daily Cleaning); centered with small side margin."""
        if self._seg is None:
            return 0
        m = self._seg.layout().contentsMargins()
        need = m.left() + m.right()
        need += max(0, len(self._seg._buttons) - 1) * self._seg.layout().spacing()
        for b in self._seg._buttons.values():
            need += max(b.minimumWidth(), b.fontMetrics().horizontalAdvance(b.text()) + 16)
        # Prefer fitting every label; only shrink below that if the pane is truly too narrow
        return max(need, 120)

    def _layout_children(self) -> None:
        """Pane fills below the overhang; segmented control straddles the top border."""
        w, h = self.width(), self.height()
        top = self._OUTER_SPACING
        pane_y = top + self._OVERHANG
        self._pane.setGeometry(0, pane_y, w, max(0, h - pane_y))
        if self._seg is not None:
            # CTk: sticky ns + anchor center — sized to labels, not equal-squeezed
            seg_w = self._seg_width_for(w)
            seg_x = max(self._SIDE, (w - seg_w) // 2)
            self._seg.setFixedWidth(seg_w)
            self._seg.setGeometry(seg_x, top, seg_w, self._TAB_H)
            self._seg.raise_()


class DateTimeEdit(QWidget):
    """Entry + blue ↻ button that resets the field to 'now'."""

    def __init__(self, now_fn: Optional[Callable[[], str]] = None, placeholder: str = ""):
        super().__init__()
        self._now_fn = now_fn or now
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.edit = QLineEdit(self._now_fn())
        if placeholder:
            self.edit.setPlaceholderText(placeholder)
        self.btn = QPushButton("↻")
        self.btn.setObjectName("refresh")
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.clicked.connect(lambda _c=False: self.reset())
        row.addWidget(self.edit, 1)
        row.addWidget(self.btn)

    def text(self) -> str:
        return self.edit.text()

    def setText(self, value: str) -> None:
        self.edit.setText(value)

    def reset(self) -> None:
        self.edit.setText(self._now_fn())


class DropZone(QFrame):
    """Gray dashed-looking drop target. Click = browse, drop = filesDropped."""

    clicked = pyqtSignal()
    files_dropped = pyqtSignal(list)

    def __init__(self, text: str, height: int = 110):
        super().__init__()
        self.setObjectName("dropZone")
        self.setFixedHeight(height)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        self.hint = QLabel(text)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(self.hint)

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if files:
            self.files_dropped.emit(files)
            event.acceptProposedAction()


class ImagePicker(QWidget):
    """Drop zone + read-only path list. Holds absolute image paths in ``paths``."""

    def __init__(self, zone_height: int = 110, box_height: int = 90):
        super().__init__()
        self.paths: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.zone = DropZone("Drop images here\nor click to browse", zone_height)
        self.zone.clicked.connect(self.browse)
        self.zone.files_dropped.connect(self.add_paths)
        self.box = QPlainTextEdit()
        self.box.setObjectName("paths")
        self.box.setReadOnly(True)
        self.box.setFixedHeight(box_height)
        lay.addWidget(self.zone)
        lay.addWidget(self.box)
        self._refresh()

    def browse(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select images", "", IMAGE_FILTER)
        if files:
            self.add_paths(files)

    def add_paths(self, paths) -> None:
        added = 0
        for raw in paths or []:
            if isinstance(raw, (bytes, bytearray)):
                try:
                    raw = raw.decode("utf-8")
                except UnicodeDecodeError:
                    raw = raw.decode("mbcs", errors="replace")
            path = os.path.abspath(str(raw).strip().strip('"'))
            if not path or not os.path.isfile(path):
                continue
            if os.path.splitext(path)[1].lower() not in IMAGE_EXTS:
                continue
            if path not in self.paths:
                self.paths.append(path)
                logger.info("Image added: %s", path)
                added += 1
        if added:
            self._refresh()

    def clear(self) -> None:
        self.paths.clear()
        self._refresh()

    def _refresh(self) -> None:
        self.box.setPlainText("\n".join(self.paths) if self.paths else "(no images)")


class SensorZones(QWidget):
    """TOP / BOT radio rows (1..16) for 'Sensor malfunction' issue types."""

    SENSOR_ISSUES = ("Sensor malfunction TOP", "Sensor malfunction BOTTOM", "Sensor malfunction BOTH")

    def __init__(self):
        super().__init__()
        self._groups: dict[str, QButtonGroup] = {}
        self._rows: dict[str, QWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        for key, title in (("TOP", "TOP"), ("BOTTOM", "BOT")):
            row = QWidget()
            grid = QGridLayout(row)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(0)
            grid.setVerticalSpacing(0)
            grid.addWidget(QLabel(title), 0, 0, 1, 16)
            group = QButtonGroup(row)
            group.setExclusive(True)
            for n in range(1, 17):
                num = QLabel(str(n))
                num.setObjectName("small")
                num.setFixedWidth(21)
                grid.addWidget(num, 1, n - 1)
                rb = QRadioButton("")
                rb.setFixedWidth(21)
                group.addButton(rb, n)
                grid.addWidget(rb, 2, n - 1)
            lay.addWidget(row)
            self._groups[key] = group
            self._rows[key] = row
        self.set_issue("")

    def top(self) -> int:
        return max(0, self._groups["TOP"].checkedId())

    def bottom(self) -> int:
        return max(0, self._groups["BOTTOM"].checkedId())

    def reset(self) -> None:
        for g in self._groups.values():
            g.setExclusive(False)
            for b in g.buttons():
                b.setChecked(False)
            g.setExclusive(True)

    def set_issue(self, issue: str) -> None:
        sensor = issue in self.SENSOR_ISSUES
        self.setVisible(sensor)
        self._rows["TOP"].setVisible(sensor and issue != "Sensor malfunction BOTTOM")
        self._rows["BOTTOM"].setVisible(sensor)


# ------------------ creating overlay (ref-counted) ------------------ #
class CreatingOverlay(QDialog):
    """Borderless 'Creating ticket(s)…' overlay centered on the main window."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setModal(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._depth = 0
        self._dots = 0
        self._message = "Creating ticket(s)"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        frame = QFrame()
        frame.setObjectName("popup")
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        self.label = QLabel(f"{self._message}…")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)  # indeterminate
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(220)
        lay.addWidget(self.label, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.bar, 0, Qt.AlignmentFlag.AlignHCenter)
        self.setMinimumWidth(300)
        self._timer = QTimer(self)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._tick)

    def _tick(self) -> None:
        self._dots = (self._dots + 1) % 4
        self.label.setText(f"{self._message}{'.' * self._dots}")

    def show_ref(self, message: str = "Creating ticket(s)") -> None:
        self._depth += 1
        if self.isVisible():
            return
        self._message = message
        self._dots = 0
        self.label.setText(f"{message}…")
        center_on(self, self.parentWidget())
        self.show()
        center_on(self, self.parentWidget())
        self._timer.start()

    def hide_ref(self, force: bool = False) -> None:
        if force:
            self._depth = 0
        else:
            self._depth = max(0, self._depth - 1)
            if self._depth > 0:
                return
        self._timer.stop()
        self.hide()

    @property
    def depth(self) -> int:
        return self._depth


_overlay: Optional[CreatingOverlay] = None


def _get_overlay() -> CreatingOverlay:
    global _overlay
    if _overlay is None:
        _overlay = CreatingOverlay(_main_window)
    return _overlay


def show_creating_overlay(message: str = "Creating ticket(s)") -> None:
    _get_overlay().show_ref(message)


def hide_creating_overlay(force: bool = False) -> None:
    if _overlay is not None:
        _overlay.hide_ref(force)


# ------------------ popups / toasts ------------------ #
_open_popups: set = set()


def _track(dlg: QDialog) -> None:
    _open_popups.add(dlg)
    dlg.finished.connect(lambda _r=0, d=dlg: _open_popups.discard(d))
    dlg.destroyed.connect(lambda _o=None, d=dlg: _open_popups.discard(d))


def show_toast(text: str, ms: int = 1000, parent: Optional[QWidget] = None) -> QDialog:
    """Small borderless popup that closes itself."""
    dlg = QDialog(parent or _main_window, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                  | Qt.WindowType.WindowStaysOnTopHint)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    outer = QVBoxLayout(dlg)
    outer.setContentsMargins(8, 8, 8, 8)
    frame = QFrame()
    frame.setObjectName("popup")
    outer.addWidget(frame)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(20, 15, 20, 15)
    lb = QLabel(text)
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(lb)
    _track(dlg)
    center_on(dlg, parent or _main_window)
    dlg.show()
    center_on(dlg, parent or _main_window)
    QTimer.singleShot(ms, dlg.close)
    return dlg


def show_tickets_created_popup() -> None:
    logger.debug("Showing tickets created popup")
    hide_creating_overlay(force=True)
    show_toast("Tickets created successfully.", 1000)


def show_description_required_popup() -> None:
    show_toast("Description is required for T3 requests.", 2000)


def _message_popup(title: str, text: str, buttons: list[tuple[str, Optional[Callable[[], None]]]],
                   width: int = 400, detail: str = "", modal: bool = True) -> QDialog:
    hide_creating_overlay(force=True)
    dlg = QDialog(_main_window)
    dlg.setWindowTitle(title)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dlg.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
    dlg.setMinimumWidth(width)
    outer = QVBoxLayout(dlg)
    outer.setContentsMargins(10, 10, 10, 10)
    frame = QFrame()
    frame.setObjectName("card")
    outer.addWidget(frame)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(14, 14, 14, 14)
    lay.setSpacing(10)
    lb = QLabel(text)
    lb.setObjectName("bold")
    lb.setWordWrap(True)
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(lb)
    if detail:
        d = QLabel(detail)
        d.setWordWrap(True)
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(d)
    row = QHBoxLayout()
    row.addStretch(1)
    for caption, cb in buttons:
        b = QPushButton(caption)
        b.setFixedWidth(90)
        b.setCursor(Qt.CursorShape.PointingHandCursor)

        def clicked(_c=False, cb=cb):
            dlg.close()
            if cb is not None:
                cb()

        b.clicked.connect(clicked)
        row.addWidget(b)
        row.addSpacing(8)
    row.addStretch(1)
    lay.addLayout(row)
    if modal:
        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
    _track(dlg)
    center_on(dlg, _main_window)
    dlg.show()
    center_on(dlg, _main_window)
    return dlg


def show_tables_not_found_popup(missing_tables, had_success: bool) -> None:
    logger.warning("Tables not found: %s (had success: %s)", missing_tables, had_success)
    missing = [str(t) for t in missing_tables]
    if len(missing) == 1:
        main_text = f"Table {missing[0]} not found."
    else:
        main_text = "Tables " + ", ".join(missing) + " not found."
    detail = "Requests were sent for the other tables." if had_success else "No requests were sent."
    _message_popup("Tables not found", main_text, [("OK", None)], 340, detail=detail, modal=False)


def _retry_buttons(items: list, on_retry) -> list:
    buttons = []
    if on_retry is not None:
        buttons.append(("Retry", lambda: on_retry(list(items))))
    buttons.append(("Ok", None))
    return buttons


def show_jira_timeout_popup(tables, on_retry=None) -> None:
    tables = [str(t) for t in tables if t]
    if not tables:
        return
    logger.error("Jira ticket timeout for tables: %s", tables)
    tables_text = f"table {tables[0]}" if len(tables) == 1 else "tables " + ", ".join(tables)
    _message_popup(
        "Timeout",
        f"⚠️ Tickets for {tables_text} were not created due to timeout. Is jira dead?",
        _retry_buttons(tables, on_retry),
        400,
    )


def show_ticket_bad_request_popup(tables, on_retry=None) -> None:
    tables = [str(t) for t in tables if t]
    if not tables:
        return
    logger.error("Jira ticket bad request for tables: %s", tables)
    if len(tables) == 1:
        text = (f"Ticket was not created for table: {tables[0]} due to Bad Request. "
                "Check if Jira has issues.")
    else:
        text = (f"Tickets were not created for tables: {', '.join(tables)} due to Bad Request. "
                "Check if Jira has issues.")
    _message_popup("Ticket not created", text, _retry_buttons(tables, on_retry), 420)


def show_payout_bad_request_popup(casinos, on_retry=None, attempted=None, created=None) -> None:
    casinos = [str(c) for c in casinos if c]
    if not casinos:
        return
    logger.error("Payout tickets not created for casinos: %s (attempted=%s created=%s)",
                 casinos, attempted, created)
    if len(casinos) == 1:
        text = (f"Ticket was not created for casino: {casinos[0]} due to Bad Request. "
                "Check if Jira has issues.")
    else:
        text = (f"Tickets were not created for casinos: {', '.join(casinos)} due to Bad Request. "
                "Check if Jira has issues.")
    if attempted is not None and created is not None:
        text += f"\n\nCreated {created} of {attempted}."
    _message_popup("Ticket not created", text, _retry_buttons(casinos, on_retry), 440)


# ------------------ clipboard + filenames ------------------ #
def copy_to_clipboard(text: str) -> None:
    QApplication.clipboard().setText(text)


TIME_IN_NAME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})[ _](\d{2})-(\d{2})-(\d{2})(?:-(\d{1,3}))?")


def parse_time_from_filename(image_path: str) -> Optional[datetime]:
    """Return a datetime parsed from the file name, or None if there is no timestamp in it."""
    m = TIME_IN_NAME_RE.search(Path(image_path).name)
    if not m:
        return None
    date, hh, mm, ss, ms = m.groups()
    try:
        dt = datetime.strptime(f"{date} {hh}:{mm}:{ss}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return dt.replace(microsecond=int((ms or "0").ljust(3, "0")) * 1000)
