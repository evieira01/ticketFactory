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

from PyQt6.QtCore import QObject, QPointF, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import theme  # noqa: E402

logger = logging.getLogger(__name__)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff);;All files (*.*)"


# ------------------ recycle bin ------------------ #
def move_to_recycle_bin(path) -> bool:
    """Move a file to the Windows Recycle Bin (undoable). Returns True on success."""
    try:
        target = Path(path).resolve()
    except OSError:
        return False
    if not target.is_file():
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", wintypes.WORD),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", wintypes.LPVOID),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        FO_DELETE = 3
        FOF_SILENT = 0x0004
        FOF_NOCONFIRMATION = 0x0010
        FOF_ALLOWUNDO = 0x0040
        FOF_NOERRORUI = 0x0400
        # Double-null-terminated path list required by SHFileOperationW.
        path_text = str(target)
        from_buf = ctypes.create_unicode_buffer(len(path_text) + 2)
        from_buf.value = path_text
        op = SHFILEOPSTRUCTW()
        op.wFunc = FO_DELETE
        op.pFrom = ctypes.cast(from_buf, wintypes.LPCWSTR)
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
        result = int(ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)))
        if result != 0 or bool(op.fAnyOperationsAborted):
            logger.warning("Recycle Bin move failed (%s): %s", result, target)
            return False
        logger.info("Moved to Recycle Bin: %s", target)
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not move to Recycle Bin %s: %s", target, e)
        return False


def move_paths_to_recycle_bin(paths: Iterable) -> int:
    """Move unique existing files to the Recycle Bin. Returns how many succeeded."""
    seen: set[str] = set()
    moved = 0
    for raw in paths or []:
        try:
            abs_path = os.path.abspath(str(raw))
        except (TypeError, ValueError, OSError):
            continue
        if not abs_path or abs_path in seen:
            continue
        seen.add(abs_path)
        if move_to_recycle_bin(abs_path):
            moved += 1
    return moved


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


_RESTART_ENV = "TICKET_FACTORY_RESTART"
_ACTIVE_UI_SHELL: Optional[str] = None


def repo_root() -> Path:
    """Repository / app root (PyInstaller ``_MEIPASS`` when frozen)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def set_active_ui_shell(shell: str) -> None:
    """Record which UI shell is actually running this process (Classic / Tabbed)."""
    global _ACTIVE_UI_SHELL
    from app_info import UI_SHELL_ALIASES, UI_SHELL_CHOICES, UI_SHELL_CLASSIC

    value = UI_SHELL_ALIASES.get(str(shell or "").strip().lower(), str(shell or "").strip().lower())
    _ACTIVE_UI_SHELL = value if value in UI_SHELL_CHOICES else UI_SHELL_CLASSIC


def active_ui_shell() -> str:
    """Shell for this process; falls back to the saved preference if unset."""
    from app_info import UI_SHELL_CLASSIC
    import backend

    if _ACTIVE_UI_SHELL:
        return _ACTIVE_UI_SHELL
    try:
        return backend.load_ui_shell()
    except Exception:  # noqa: BLE001
        return UI_SHELL_CLASSIC


def request_app_restart() -> None:
    """Quit the Qt event loop; ``main()`` will re-exec after ``app.exec()`` returns."""
    os.environ[_RESTART_ENV] = "1"
    app = QApplication.instance()
    if app is not None:
        app.quit()
    else:
        perform_app_restart()


def consume_restart_flag() -> bool:
    return os.environ.pop(_RESTART_ENV, "") == "1"


def perform_app_restart() -> None:
    """Re-launch via root ``main.pyw`` (or the frozen EXE) so UI-shell dispatch runs again."""
    extension_bridge = sys.modules.get("extension_bridge")
    if extension_bridge is not None and hasattr(extension_bridge, "stop_bridge_server"):
        try:
            extension_bridge.stop_bridge_server()
        except Exception:  # noqa: BLE001
            pass
    if getattr(sys, "frozen", False):
        os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
    root = repo_root()
    script = root / "main.pyw"
    os.execv(sys.executable, [sys.executable, str(script)])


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
    ask(parent, title, text, [("OK", True, "secondary")])


def warning(parent, title: str, text: str) -> None:
    ask(parent, title, text, [("OK", True, "secondary")])


def error(parent, title: str, text: str) -> None:
    ask(parent, title, text, [("OK", True, "secondary")])


def _choice_width(caption: str) -> int:
    return max(90, min(200, 8 * len(caption) + 28))


def ask(parent, title: str, text: str, choices: list,
        *, detail: str = "", width: int = 400, default=None):
    """Modal choice dialog with app-styled buttons.

    ``choices`` entries are ``(caption, value)`` or ``(caption, value, role)``
    where ``role`` is a ``button()`` object name (``secondary``, ``danger``, …).
    Returns the clicked value, or ``default`` if the dialog is closed.
    """
    dlg = QDialog(parent or _main_window)
    dlg.setWindowTitle(title)
    dlg.setModal(True)
    dlg.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
    dlg.setMinimumWidth(width)
    outer = QVBoxLayout(dlg)
    outer.setContentsMargins(10, 10, 10, 10)
    frame = QFrame()
    frame.setObjectName("card")
    outer.addWidget(frame)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 16, 16, 14)
    lay.setSpacing(12)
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
    result = {"value": default}

    def pick(value):
        result["value"] = value
        dlg.accept()

    row = QHBoxLayout()
    row.setSpacing(10)
    row.addStretch(1)
    for choice in choices:
        if len(choice) == 3:
            caption, value, role = choice
        else:
            caption, value = choice
            role = None
        row.addWidget(button(caption, lambda v=value: pick(v), role, _choice_width(caption), 34))
    row.addStretch(1)
    lay.addLayout(row)
    center_on(dlg, parent or _main_window)
    dlg.exec()
    return result["value"]


def confirm(parent, title: str, text: str, *, danger: bool = False,
            yes: str = "Yes", no: str = "No") -> bool:
    """Yes/No confirm with styled buttons. ``danger=True`` paints Yes red."""
    yes_role = "danger" if danger else None
    return ask(
        parent, title, text,
        [(yes, True, yes_role), (no, False, "secondary")],
        default=False,
    ) is True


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


def note_description_used(
    text: str,
    section: str = "game",
    game_type: str | None = None,
) -> None:
    """Record a submitted description in that section's last-3 MRU list."""
    import backend

    backend.remember_recent_description(text, section=section, game_type=game_type)


def _description_history_icon(size: int = 16, color: Optional[str] = None) -> QIcon:
    """Paint a simple clock icon (works without special fonts)."""
    px = max(14, int(size))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    ink = QColor(color or theme.TEXT)
    pen = QPen(ink, max(1.4, px * 0.1))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    margin = px * 0.12
    face = QRectF(margin, margin, px - 2 * margin, px - 2 * margin)
    painter.drawEllipse(face)
    cx, cy = face.center().x(), face.center().y()
    # Hour hand (up-right) and minute hand (up)
    painter.drawLine(QPointF(cx, cy), QPointF(cx + px * 0.18, cy - px * 0.12))
    painter.drawLine(QPointF(cx, cy), QPointF(cx, cy - px * 0.28))
    painter.end()
    return QIcon(pm)


def make_description_history_button(
    editor: QPlainTextEdit,
    section: str = "game",
    game_type_getter: Optional[Callable[[], str]] = None,
    section_getter: Optional[Callable[[], str]] = None,
) -> QToolButton:
    """Dropdown of the last 3 descriptions for ``section``; click pastes into ``editor``."""
    btn = QToolButton()
    btn.setObjectName("descHistoryBtn")
    btn.setText("")
    btn.setIcon(_description_history_icon(16))
    btn.setIconSize(QSize(16, 16))
    btn.setToolTip("Recent descriptions")
    btn.setAutoRaise(True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    btn.setFixedSize(28, 24)
    menu = QMenu(btn)
    btn.setMenu(menu)
    history_section = section

    def rebuild() -> None:
        menu.clear()
        import backend

        active_section = history_section
        if section_getter is not None:
            try:
                active_section = section_getter() or history_section
            except Exception:  # noqa: BLE001
                active_section = history_section
        game_type = None
        if game_type_getter is not None:
            try:
                game_type = game_type_getter()
            except Exception:  # noqa: BLE001
                game_type = None
        items = backend.load_recent_descriptions(active_section, game_type=game_type)
        if not items:
            empty = menu.addAction("No recent descriptions")
            empty.setEnabled(False)
            return
        for text in items:
            preview = " ".join(str(text).split())
            if len(preview) > 72:
                preview = preview[:69] + "…"
            act = menu.addAction(preview)
            act.setToolTip(str(text))
            act.setData(str(text))

    def apply_action(action) -> None:
        text = action.data()
        if not text:
            return
        editor.setPlainText(str(text))
        editor.setFocus(Qt.FocusReason.OtherFocusReason)

    menu.aboutToShow.connect(rebuild)
    menu.triggered.connect(apply_action)
    return btn


def make_description_heading(
    title: str,
    editor: QPlainTextEdit,
    *,
    section: str = "game",
    game_type_getter: Optional[Callable[[], str]] = None,
    section_getter: Optional[Callable[[], str]] = None,
    use_bold: bool = True,
) -> tuple[QWidget, QToolButton]:
    """Label + recent-descriptions button on one row."""
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    lab = bold(title) if use_bold else label(title)
    lay.addWidget(lab, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addStretch(1)
    btn = make_description_history_button(
        editor, section=section, game_type_getter=game_type_getter, section_getter=section_getter
    )
    lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)
    return row, btn


class RoundedButton(QPushButton):
    """CTk-like button. Paint rounded rects ourselves — Fusion QSS border-radius is unreliable."""

    # Host surfaces we sit on — used to fill the square corners behind the round chrome.
    _HOST_COLORS = {
        "page": lambda: theme.BG,
        "tabview": lambda: theme.SURFACE,
        "tabviewFlat": lambda: theme.SURFACE,
        "card": lambda: theme.NESTED,
        "listPane": lambda: theme.CARD,
        "popup": lambda: theme.NESTED,
        "segmented": lambda: "#4a4a4a",
        "tabSegmented": lambda: "#4a4a4a",
        "dropZone": lambda: theme.CARD,
    }

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self._radius = 6
        self._bg = QColor(theme.ACCENT)
        self._hover = QColor(theme.ACCENT_HOVER)
        self._disabled_bg = QColor("#4a4a4a")
        self._text = QColor(theme.ACCENT_TEXT)
        self._disabled_text = QColor("#8c8c8c")
        self.setFlat(True)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        # Kill Fusion/QSS rectangular fill — otherwise square accent/black corners show
        # around the custom rounded paint.
        self.setStyleSheet(
            "QPushButton { background-color: transparent; border: none; padding: 0px; }"
            "QPushButton:hover, QPushButton:pressed, QPushButton:disabled {"
            " background-color: transparent; border: none; }"
        )

    def set_chrome(self, *, radius: Optional[int] = None, bg: Optional[str] = None,
                   hover: Optional[str] = None, disabled_bg: Optional[str] = None,
                   text: Optional[str] = None, disabled_text: Optional[str] = None) -> None:
        if radius is not None:
            self._radius = radius
        if bg is not None:
            self._bg = QColor(bg)
        if hover is not None:
            self._hover = QColor(hover)
        if disabled_bg is not None:
            self._disabled_bg = QColor(disabled_bg)
        if text is not None:
            self._text = QColor(text)
        if disabled_text is not None:
            self._disabled_text = QColor(disabled_text)
        self.update()

    def _backdrop(self) -> QColor:
        """Match the visible host surface so square corners blend (not black/accent)."""
        w = self.parentWidget()
        while w is not None:
            name = w.objectName() or ""
            if name in self._HOST_COLORS:
                return QColor(self._HOST_COLORS[name]())
            if name == "tabPage":
                w = w.parentWidget()
                continue
            if w.autoFillBackground():
                c = w.palette().color(QPalette.ColorRole.Window)
                if c.isValid() and c.alpha() > 0:
                    return c
            w = w.parentWidget()
        return QColor(theme.BG)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Fill the full widget rect with the host surface, then the rounded chrome.
        p.fillRect(self.rect(), self._backdrop())
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if not self.isEnabled():
            bg, tc = self._disabled_bg, self._disabled_text
        elif self.isDown() or self.underMouse():
            bg, tc = self._hover, self._text
        else:
            bg, tc = self._bg, self._text
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        rad = min(float(self._radius), rect.height() / 2.0, rect.width() / 2.0)
        p.drawRoundedRect(rect, rad, rad)
        p.setPen(tc)
        p.setFont(self.font())
        if self.objectName() in {"menuBtn", "offline"} and self.text():
            # Center the visible glyphs, accounting for font bearings and baseline.
            bounds = p.fontMetrics().tightBoundingRect(self.text())
            center = QRectF(self.rect()).center()
            p.drawText(QPointF(center.x() - bounds.center().x(),
                               center.y() - bounds.center().y()), self.text())
        else:
            p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self.text())

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.update()


def button(text: str, slot=None, name: Optional[str] = None, width: Optional[int] = None,
           height: Optional[int] = None) -> QPushButton:
    """CTkButton-like factory. CTk sizes are scaled via ``theme.u`` so Qt matches on-screen."""
    b = RoundedButton(text)
    if name:
        b.setObjectName(name)

    # CTk sizes / corner_radius / fonts per role (values are CTk px; scaled below)
    radius = 6
    font_px = 13
    font = QFont(theme.FONT_FAMILY)
    font.setWeight(QFont.Weight.Normal)
    bg, hover = theme.ACCENT, theme.ACCENT_HOVER
    text = theme.ACCENT_TEXT
    disabled_bg, disabled_text = "#4a4a4a", "#8c8c8c"

    if name == "pill":
        radius = 20  # Browse / Refresh / Edit list / Create Ticket(s)
        if width is None:
            width = 140
    elif name == "big":
        font_px = 14
        font.setWeight(QFont.Weight.DemiBold)
    elif name == "bigTall":
        font_px = 15
        font.setWeight(QFont.Weight.DemiBold)
    elif name == "menuBtn":
        font_px = 14
        font.setWeight(QFont.Weight.Bold)
    elif name == "menuAction":
        font_px = 13
        font.setWeight(QFont.Weight.Medium)
    elif name == "secondary":
        bg, hover = theme.GRAY_BTN, theme.GRAY_BTN_HOVER
        text = "#ffffff"
    elif name == "danger":
        bg, hover = theme.DANGER, theme.DANGER_HOVER
        text = "#ffffff"
    elif name == "offline":
        bg, hover = "#4d4d4d", "#5c5c5c"
        text = "#ffffff"
        disabled_text = "#9a9a9a"
        font_px = 14
        font.setWeight(QFont.Weight.DemiBold)

    font.setPixelSize(theme.u(font_px))
    b.setFont(font)
    if height is None:
        height = 28
    scaled_h = theme.u(height)
    # Keep CTk relative roundness: pills = half height; others = 6/28 of height (not theme.u(radius))
    if name == "pill":
        draw_radius = scaled_h // 2
    else:
        draw_radius = max(1, int(round(scaled_h * (radius / 28.0))))
    b.set_chrome(radius=draw_radius, bg=bg, hover=hover, text=text,
                 disabled_bg=disabled_bg, disabled_text=disabled_text)

    # Width stays at CTk px; height is scaled. Clear QSS size hints so Fixed height wins.
    if width:
        b.setFixedWidth(width)
    b.setMinimumHeight(0)
    b.setMaximumHeight(16777215)
    b.setFixedHeight(scaled_h)
    b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if slot is not None:
        b.clicked.connect(lambda _checked=False: slot())
    return b


class NoScrollComboBox(QComboBox):
    """Combo that ignores the mouse wheel unless its dropdown list is open.

    Stops page scrolling from accidentally changing the selected item when the
    cursor happens to pass over the combo.
    """

    def wheelEvent(self, event) -> None:  # noqa: N802
        if self.view() is not None and self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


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
        self.btn = RoundedButton("↻")
        self.btn.setObjectName("refresh")
        rh = theme.u(28)
        self.btn.set_chrome(radius=max(1, int(round(rh * (6 / 28.0)))),
                            bg=theme.ACCENT, hover=theme.ACCENT_HOVER, text=theme.ACCENT_TEXT)
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(theme.u(16))
        f.setWeight(QFont.Weight.Bold)
        self.btn.setFont(f)
        self.btn.setMinimumHeight(0)
        self.btn.setMaximumHeight(16777215)
        self.btn.setFixedSize(32, rh)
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
    """Drop zone + scrollable filename list with ✕ remove. Holds absolute paths in ``paths``."""

    paths_changed = pyqtSignal()

    def __init__(self, zone_height: int = 110, box_height: int = 90):
        super().__init__()
        self.paths: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.zone = DropZone("Drop images here\nor click to browse", zone_height)
        self.zone.clicked.connect(self.browse)
        self.zone.files_dropped.connect(self.add_paths)

        self.list_host = QScrollArea()
        self.list_host.setObjectName("imageList")
        self.list_host.setWidgetResizable(True)
        self.list_host.setFrameShape(QFrame.Shape.NoFrame)
        self.list_host.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_host.setFixedHeight(box_height)
        self.list_body = QWidget()
        self.list_body.setObjectName("imageListBody")
        self.list_lay = QVBoxLayout(self.list_body)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(2)
        self.list_host.setWidget(self.list_body)

        lay.addWidget(self.zone)
        lay.addWidget(self.list_host)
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
            self.paths_changed.emit()

    def clear(self) -> None:
        if not self.paths:
            self._refresh()
            return
        self.paths.clear()
        self._refresh()
        self.paths_changed.emit()

    def _remove(self, path: str) -> None:
        if path in self.paths:
            self.paths.remove(path)
            logger.info("Image removed: %s", path)
            self._refresh()
            self.paths_changed.emit()

    def _refresh(self) -> None:
        while self.list_lay.count():
            item = self.list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for path in self.paths:
            row = QWidget()
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 1, 0, 1)
            row_lay.setSpacing(6)
            name = QLabel(os.path.basename(path))
            name.setToolTip(path)
            name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            x = QPushButton("✕")
            x.setObjectName("imageRemove")
            x.setFixedSize(22, 22)
            x.setCursor(Qt.CursorShape.PointingHandCursor)
            x.setToolTip("Remove")
            x.clicked.connect(lambda _c=False, p=path: self._remove(p))
            row_lay.addWidget(name, 1)
            row_lay.addWidget(x, 0)
            self.list_lay.addWidget(row)
        self.list_lay.addStretch(1)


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
                num.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grid.addWidget(num, 1, n - 1, Qt.AlignmentFlag.AlignHCenter)
                rb = QRadioButton("")
                # The styled indicator is 12px plus two 2px borders.
                rb.setFixedWidth(16)
                group.addButton(rb, n)
                grid.addWidget(rb, 2, n - 1, Qt.AlignmentFlag.AlignHCenter)
            lay.addWidget(row)
            self._groups[key] = group
            self._rows[key] = row
        self._description = QPlainTextEdit()
        self._description.setPlaceholderText("Enter a description")
        self._description.setFixedHeight(75)
        self._history_game_type = ""
        self._description_header, self._description_history_btn = make_description_heading(
            "Description",
            self._description,
            section="game",
            game_type_getter=lambda: self._history_game_type,
            use_bold=False,
        )
        lay.addWidget(self._description_header)
        lay.addWidget(self._description)
        self._issue = ""
        self.set_issue("")

    def set_history_game_type(self, game_type: str) -> None:
        """Which Game/Signals history bucket the clock menu should use."""
        self._history_game_type = str(game_type or "")

    def description(self):
        import backend
        import issue_types
        if self._issue not in self.SENSOR_ISSUES:
            return ""
        mode = backend.load_pachinko_description_mode()
        if mode == "description":
            return self._description.toPlainText().strip()
        if mode == "none":
            return ""
        return issue_types.sensor_description(self._issue, self.top(), self.bottom())

    def top(self) -> int:
        return max(0, self._groups["TOP"].checkedId())

    def bottom(self) -> int:
        return max(0, self._groups["BOTTOM"].checkedId())

    def reset(self) -> None:
        self._description.clear()
        for g in self._groups.values():
            g.setExclusive(False)
            for b in g.buttons():
                b.setChecked(False)
            g.setExclusive(True)

    def set_issue(self, issue: str) -> None:
        import backend
        self._issue = issue
        sensor = issue in self.SENSOR_ISSUES
        mode = backend.load_pachinko_description_mode()
        self.setVisible(sensor and mode != "none")
        self._rows["TOP"].setVisible(sensor and mode == "zones" and issue != "Sensor malfunction BOTTOM")
        self._rows["BOTTOM"].setVisible(sensor and mode == "zones")
        show_desc = sensor and mode == "description"
        self._description_header.setVisible(show_desc)
        self._description.setVisible(show_desc)


class IntegritySignalFalse(QWidget):
    """Blackjack / Roulette — Integrity signal - False/ No issue found.

    Tick INTEGRITY and/or INTEGRITY 2. Action ticks (Game resumed / Game settled
    in BO) stay visible regardless of which signal(s) are selected.
    """

    ISSUE_LABEL = "Integrity signal - False/ No issue found"

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)

        lay.addWidget(QLabel("Signal affected component(s)"))
        self.integrity = QCheckBox("INTEGRITY signal")
        self.integrity.setChecked(True)
        self.integrity_2 = QCheckBox("INTEGRITY 2 signal")
        lay.addWidget(self.integrity)
        lay.addWidget(self.integrity_2)

        lay.addSpacing(4)
        lay.addWidget(QLabel("Actions taken"))
        self.game_resumed = QCheckBox("Game resumed")
        self.game_resumed.setChecked(True)
        self.game_settled_bo = QCheckBox("Game settled in BO")
        lay.addWidget(self.game_resumed)
        lay.addWidget(self.game_settled_bo)

        self.hide()

    def reset(self) -> None:
        self.integrity.setChecked(True)
        self.integrity_2.setChecked(False)
        self.game_resumed.setChecked(True)
        self.game_settled_bo.setChecked(False)

    def set_for_issue(self, issue: str) -> None:
        self.setVisible(issue == self.ISSUE_LABEL)

    def selection(self) -> Optional[dict]:
        """Return flags, or None if no signal / no action is ticked."""
        integrity = self.integrity.isChecked()
        integrity_2 = self.integrity_2.isChecked()
        resumed = self.game_resumed.isChecked()
        settled = self.game_settled_bo.isChecked()
        if not integrity and not integrity_2:
            return None
        if not resumed and not settled:
            return None
        return {
            "integrity": integrity,
            "integrity_2": integrity_2,
            "game_resumed": resumed,
            "game_settled_bo": settled,
        }


class WinningNumberComponents(QWidget):
    """Affected components for Roulette “Winning number not captured”.

    Auto Capture (optional nested actions) and Nano-Poler (re-plug implied).
    """

    ISSUE_LABEL = "Winning number not captured"

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(QLabel("Affected component(s)"))
        self.auto_capture = QCheckBox("Auto Capture")
        self.auto_capture.setChecked(True)
        self.auto_capture.toggled.connect(self._sync_actions)
        lay.addWidget(self.auto_capture)

        self._actions = QWidget()
        al = QVBoxLayout(self._actions)
        al.setContentsMargins(24, 0, 0, 0)
        al.setSpacing(2)
        self.game_recalculated = QCheckBox("game re-calculated")
        self.game_recalculated.setChecked(True)
        self.winning_number_entered = QCheckBox("winning number entered")
        self.winning_number_entered.setChecked(True)
        al.addWidget(self.game_recalculated)
        al.addWidget(self.winning_number_entered)
        lay.addWidget(self._actions)

        self.nano_poler = QCheckBox("Nano-Poler")
        self.nano_poler.setChecked(True)
        self.nano_poler.setToolTip("Ticks Nano-Poler and sets actions taken → re-plug")
        lay.addWidget(self.nano_poler)

        lay.addSpacing(4)
        self._history_game_type = ""
        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("Optional")
        self.description_edit.setFixedHeight(60)
        self._description_header, self._description_history_btn = make_description_heading(
            "Description (optional)",
            self.description_edit,
            section="game",
            game_type_getter=lambda: self._history_game_type,
            use_bold=False,
        )
        lay.addWidget(self._description_header)
        lay.addWidget(self.description_edit)

        self._sync_actions(self.auto_capture.isChecked())
        self.hide()

    def _sync_actions(self, checked: bool) -> None:
        self._actions.setVisible(bool(checked))

    def set_history_game_type(self, game_type: str) -> None:
        self._history_game_type = str(game_type or "")

    def reset(self) -> None:
        self.auto_capture.setChecked(True)
        self.game_recalculated.setChecked(True)
        self.winning_number_entered.setChecked(True)
        self.nano_poler.setChecked(True)
        self.description_edit.clear()
        self._sync_actions(True)

    def set_for_issue(self, issue: str) -> None:
        show = issue == self.ISSUE_LABEL
        self.setVisible(show)
        if show:
            self._sync_actions(self.auto_capture.isChecked())

    def optional_description(self) -> str:
        return self.description_edit.toPlainText().strip()

    def selection(self) -> Optional[dict]:
        """Return component flags, or None if the selection is incomplete."""
        auto = self.auto_capture.isChecked()
        nano = self.nano_poler.isChecked()
        if not auto and not nano:
            return None
        recalculated = self.game_recalculated.isChecked()
        entered = self.winning_number_entered.isChecked()
        if auto and not recalculated and not entered:
            return None
        return {
            "auto_capture": auto,
            "game_recalculated": bool(auto and recalculated),
            "winning_number_entered": bool(auto and entered),
            "nano_poler": nano,
        }


class TableEquipmentMonitor(QWidget):
    """Table Equipment — Monitor stopped receiving video signal (all game types).

    Components are tickable; actions (re-plug / hard re-boot) are implied in the
    Jira payload. No game ID ⇒ Game Resolution is forced to Not affected.
    """

    ISSUE_LABEL = "Monitor stopped receiving video signal"
    _RESOLUTION_IDS = {
        "Resolved": "91586",
        "Canceled": "91584",
        "Not affected": "91585",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._has_game_id = False
        self._history_game_type = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        res_row = QHBoxLayout()
        res_row.setContentsMargins(0, 0, 0, 0)
        res_row.addWidget(QLabel("Game resolution"))
        self.resolution = NoScrollComboBox()
        self.resolution.addItems(["Resolved", "Canceled"])
        self.resolution.setFixedWidth(120)
        res_row.addWidget(self.resolution)
        res_row.addStretch(1)
        lay.addLayout(res_row)
        self._resolution_hint = QLabel("No game ID → Not affected (no GAT required)")
        self._resolution_hint.setStyleSheet(f"color: {theme.MUTED_TEXT}; font-size: 8pt;")
        self._resolution_hint.hide()
        lay.addWidget(self._resolution_hint)

        lay.addWidget(QLabel("Affected component(s)"))
        self.dealer_pc = QCheckBox("Dealer PC")
        self.hdmi_receiver = QCheckBox("HDMI Ext. receiver")
        self.hdmi_transmitter = QCheckBox("HDMI Ext. transmitter")
        self.power_cable = QCheckBox("Power Cable")
        for cb in (self.dealer_pc, self.hdmi_receiver, self.hdmi_transmitter, self.power_cable):
            cb.setToolTip("Actions taken are set automatically when ticked")
            lay.addWidget(cb)

        lay.addWidget(QLabel("Unavailability start"))
        self.start_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:30")
        lay.addWidget(self.start_edit)
        lay.addWidget(QLabel("Unavailability end"))
        self.end_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:45")
        lay.addWidget(self.end_edit)

        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("Optional")
        self.description_edit.setFixedHeight(60)
        self._description_header, self._description_history_btn = make_description_heading(
            "Description (optional)",
            self.description_edit,
            section="game",
            game_type_getter=lambda: self._history_game_type,
            use_bold=False,
        )
        lay.addWidget(self._description_header)
        lay.addWidget(self.description_edit)

        lay.addWidget(QLabel("Images / files"))
        self.images = ImagePicker(90, 70)
        lay.addWidget(self.images)

        self.hide()

    def set_history_game_type(self, game_type: str) -> None:
        self._history_game_type = str(game_type or "")

    def set_has_game_id(self, has_game_id: bool) -> None:
        """When False, Jira Game Resolution is Not affected and GAT is not required."""
        self._has_game_id = bool(has_game_id)
        self.resolution.setEnabled(self._has_game_id)
        self._resolution_hint.setVisible(not self._has_game_id)

    def reset(self) -> None:
        self.resolution.setCurrentText("Resolved")
        for cb in (self.dealer_pc, self.hdmi_receiver, self.hdmi_transmitter, self.power_cable):
            cb.setChecked(False)
        self.start_edit.reset()
        self.end_edit.reset()
        self.description_edit.clear()
        self.images.clear()
        self.set_has_game_id(self._has_game_id)

    def set_for_issue(self, issue: str) -> None:
        self.setVisible(issue == self.ISSUE_LABEL)

    def optional_description(self) -> str:
        return self.description_edit.toPlainText().strip()

    def selection(self) -> Optional[dict]:
        """Return payload flags, or None if components / times incomplete."""
        comps = {
            "dealer_pc": self.dealer_pc.isChecked(),
            "hdmi_receiver": self.hdmi_receiver.isChecked(),
            "hdmi_transmitter": self.hdmi_transmitter.isChecked(),
            "power_cable": self.power_cable.isChecked(),
        }
        if not any(comps.values()):
            return None
        start = self.start_edit.text().strip()
        end = self.end_edit.text().strip()
        if not start or not end:
            return None
        if self._has_game_id:
            resolution = self.resolution.currentText().strip() or "Resolved"
            if resolution not in ("Resolved", "Canceled"):
                resolution = "Resolved"
        else:
            resolution = "Not affected"
        return {
            **comps,
            "resolution": resolution,
            "resolution_id": self._RESOLUTION_IDS[resolution],
            "start": start,
            "end": end,
            "description": self.optional_description(),
        }


class DealerModuleBrowserCrash(QWidget):
    """Dealer Module incidents shared by Browser Crash and DM Closed (all games).

    Module is tickable; re-open is implied. With a game ID, resolution may be
    Not affected; without a game ID only Resolved / Canceled.
    """

    ISSUE_LABEL = "Browser Crash"
    ISSUE_LABELS = ("Browser Crash", "DM Closed")
    _RESOLUTION_IDS = {
        "Resolved": "91586",
        "Canceled": "91584",
        "Not affected": "91585",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._has_game_id = False
        self._history_game_type = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        res_row = QHBoxLayout()
        res_row.setContentsMargins(0, 0, 0, 0)
        res_row.addWidget(QLabel("Game resolution"))
        self.resolution = NoScrollComboBox()
        self.resolution.addItems(["Resolved", "Canceled"])
        self.resolution.setFixedWidth(140)
        res_row.addWidget(self.resolution)
        res_row.addStretch(1)
        lay.addLayout(res_row)
        self._resolution_hint = QLabel("")
        self._resolution_hint.setStyleSheet(f"color: {theme.MUTED_TEXT}; font-size: 8pt;")
        self._resolution_hint.hide()
        lay.addWidget(self._resolution_hint)

        lay.addWidget(QLabel("Affected component(s)"))
        self.module = QCheckBox("Module")
        self.module.setChecked(True)
        self.module.setToolTip("Actions taken → re-open (set automatically)")
        lay.addWidget(self.module)

        lay.addWidget(QLabel("Unavailability start"))
        self.start_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:30")
        lay.addWidget(self.start_edit)
        lay.addWidget(QLabel("Unavailability end"))
        self.end_edit = DateTimeEdit(placeholder="e.g. 2026-01-31 12:45")
        lay.addWidget(self.end_edit)

        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("Optional")
        self.description_edit.setFixedHeight(60)
        self._description_header, self._description_history_btn = make_description_heading(
            "Description (optional)",
            self.description_edit,
            section="game",
            game_type_getter=lambda: self._history_game_type,
            use_bold=False,
        )
        lay.addWidget(self._description_header)
        lay.addWidget(self.description_edit)

        lay.addWidget(QLabel("Images / files"))
        self.images = ImagePicker(90, 70)
        lay.addWidget(self.images)

        self.hide()

    def set_history_game_type(self, game_type: str) -> None:
        self._history_game_type = str(game_type or "")

    def set_has_game_id(self, has_game_id: bool) -> None:
        self._has_game_id = bool(has_game_id)
        current = self.resolution.currentText().strip()
        self.resolution.blockSignals(True)
        self.resolution.clear()
        if self._has_game_id:
            self.resolution.addItems(["Resolved", "Canceled", "Not affected"])
            self._resolution_hint.setText("Game ID present — Not affected is allowed")
        else:
            self.resolution.addItems(["Resolved", "Canceled"])
            self._resolution_hint.setText("No game ID — Resolved or Canceled")
        if current in {self.resolution.itemText(i) for i in range(self.resolution.count())}:
            self.resolution.setCurrentText(current)
        else:
            self.resolution.setCurrentText("Resolved")
        self.resolution.blockSignals(False)
        self._resolution_hint.show()

    def reset(self) -> None:
        self.module.setChecked(True)
        self.start_edit.reset()
        self.end_edit.reset()
        self.description_edit.clear()
        self.images.clear()
        self.set_has_game_id(self._has_game_id)
        self.resolution.setCurrentText("Resolved")

    def set_for_issue(self, issue: str) -> None:
        self.setVisible(issue in self.ISSUE_LABELS)

    def optional_description(self) -> str:
        return self.description_edit.toPlainText().strip()

    def selection(self) -> Optional[dict]:
        if not self.module.isChecked():
            return None
        start = self.start_edit.text().strip()
        end = self.end_edit.text().strip()
        if not start or not end:
            return None
        allowed = ("Resolved", "Canceled", "Not affected") if self._has_game_id else ("Resolved", "Canceled")
        resolution = self.resolution.currentText().strip() or "Resolved"
        if resolution not in allowed:
            resolution = "Resolved"
        return {
            "module": True,
            "resolution": resolution,
            "resolution_id": self._RESOLUTION_IDS[resolution],
            "start": start,
            "end": end,
            "description": self.optional_description(),
        }


# Trap door subtype options (customfield_66640)
TRAP_DOOR_ISSUES = (
    ("95166", "Cards do not slide off the trapdoor"),
    ("95167", "Trapdoor with a card does not open"),
    ("95168", "Unknown issue"),
)

# Disposal box subtype options (customfield_66641)
DISPOSAL_BOX_ISSUES = (
    ("95169", "Cards stuck in the corner of a disposal box"),
    ("95170", "Incorrect card placement in a disposal box"),
    ("95171", "Card fell past disposal box"),
    ("95172", "Unknown issue"),
)


class CardsColorToggle(QFrame):
    """Blue / Red cards toggle — selected side uses that color (not the app accent)."""

    changed = pyqtSignal(str)

    def __init__(self, current: str = "Blue", parent=None):
        super().__init__(parent)
        self.setObjectName("cardsColorToggle")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        group = QButtonGroup(self)
        group.setExclusive(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self._buttons: dict[str, QPushButton] = {}
        for name, obj in (("Blue", "cardsBlue"), ("Red", "cardsRed")):
            b = QPushButton(name)
            b.setObjectName(obj)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            group.addButton(b)
            row.addWidget(b)
            self._buttons[name] = b
            b.clicked.connect(lambda _c=False, val=name: self.changed.emit(val))
        self.set_value(current if current in self._buttons else "Blue")

    def value(self) -> str:
        for v, b in self._buttons.items():
            if b.isChecked():
                return v
        return "Blue"

    def set_value(self, value: str) -> None:
        if value in self._buttons:
            self._buttons[value].setChecked(True)


class ScalableBlackjackExtras(QWidget):
    """Blue/Red toggle + trap-door / disposal options for Scalable Blackjack."""

    TRAP = "Trap door issue"
    DISPOSAL = "Disposal box issue"

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        lay.addWidget(QLabel("Cards"))
        self.color_sel = CardsColorToggle("Blue")
        lay.addWidget(self.color_sel, 0, Qt.AlignmentFlag.AlignLeft)

        self._trap_block = QWidget()
        tl = QVBoxLayout(self._trap_block)
        tl.setContentsMargins(0, 4, 0, 0)
        tl.setSpacing(2)
        tl.addWidget(QLabel("Trap door issue"))
        self.trap_issue = NoScrollComboBox()
        self.trap_issue.setFixedWidth(320)
        for _oid, label in TRAP_DOOR_ISSUES:
            self.trap_issue.addItem(label, _oid)
        tl.addWidget(self.trap_issue, 0, Qt.AlignmentFlag.AlignLeft)
        tl.addSpacing(4)
        tl.addWidget(QLabel("Affected component(s)"))
        self.trap_door_cb = QCheckBox("Trap door")
        self.trap_door_cb.setChecked(True)
        self.trap_button_cb = QCheckBox("Trap door Button")
        self.trap_button_cb.setChecked(True)
        self.trap_button_cb.setToolTip("Implies actions taken → Pressed to open Trap door")
        tl.addWidget(self.trap_door_cb)
        tl.addWidget(self.trap_button_cb)
        lay.addWidget(self._trap_block)

        self._disposal_block = QWidget()
        dl = QVBoxLayout(self._disposal_block)
        dl.setContentsMargins(0, 4, 0, 0)
        dl.setSpacing(2)
        dl.addWidget(QLabel("Disposal box issue"))
        self.disposal_issue = NoScrollComboBox()
        self.disposal_issue.setFixedWidth(320)
        for _oid, label in DISPOSAL_BOX_ISSUES:
            self.disposal_issue.addItem(label, _oid)
        dl.addWidget(self.disposal_issue, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self._disposal_block)

        lay.addSpacing(2)
        self._history_game_type = ""
        self.description_edit = QPlainTextEdit()
        self.description_edit.setPlaceholderText("Optional")
        self.description_edit.setFixedHeight(60)
        self._description_header, self._description_history_btn = make_description_heading(
            "Description (optional)",
            self.description_edit,
            section="game",
            game_type_getter=lambda: self._history_game_type,
            use_bold=False,
        )
        lay.addWidget(self._description_header)
        lay.addWidget(self.description_edit)
        self.hide()

    def set_history_game_type(self, game_type: str) -> None:
        self._history_game_type = str(game_type or "")

    def reset(self) -> None:
        self.color_sel.set_value("Blue")
        self.trap_issue.setCurrentIndex(0)
        self.trap_door_cb.setChecked(True)
        self.trap_button_cb.setChecked(True)
        self.disposal_issue.setCurrentIndex(0)
        self.description_edit.clear()

    def set_for_issue(self, issue: str) -> None:
        show = issue in (self.TRAP, self.DISPOSAL)
        self.setVisible(show)
        self._trap_block.setVisible(issue == self.TRAP)
        self._disposal_block.setVisible(issue == self.DISPOSAL)

    def optional_description(self) -> str:
        return self.description_edit.toPlainText().strip()

    def selection(self, issue: str) -> Optional[dict]:
        if issue not in (self.TRAP, self.DISPOSAL):
            return None
        color = "red" if self.color_sel.value() == "Red" else "blue"
        out = {"color": color}
        if issue == self.TRAP:
            oid = str(self.trap_issue.currentData() or "").strip()
            if not oid:
                return None
            out["trap_issue_id"] = oid
            out["trap_door"] = self.trap_door_cb.isChecked()
            out["trap_door_button"] = self.trap_button_cb.isChecked()
        else:
            oid = str(self.disposal_issue.currentData() or "").strip()
            if not oid:
                return None
            out["disposal_issue_id"] = oid
        return out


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
    row.setSpacing(10)
    row.addStretch(1)
    for caption, cb in buttons:
        role = "secondary" if (cb is None and caption.lower() in {"ok", "close", "no"}) else None

        def clicked(cb=cb):
            dlg.close()
            if cb is not None:
                cb()

        row.addWidget(button(caption, clicked, role, _choice_width(caption), 34))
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
