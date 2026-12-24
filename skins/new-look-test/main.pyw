"""Tabbed Ticket Factory shell that LOOKS like the experimental PyQt port screenshots.

Look: Fusion dark, flat gray full-width buttons, dark inputs with an accent underline on
focus, a tab bar with underlined selected tab, and a status footer.
Behaviour: imports the live root modules (signals, payouts, ...) unchanged.

The live pages build their buttons with ``util.button`` / ``util.RoundedButton`` (custom
painted, blue CTk accent). Before any ``*Page`` module is imported we monkey-patch those
two names *inside this process only* so the pages get plain Fusion ``QPushButton``s.
Root theme.py / util.py / pages on disk are never modified.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import webbrowser
from pathlib import Path

# --------------------------------------------------------------------------- #
# 1. Make the repo root importable, then import util/theme (NOT the pages yet).
# --------------------------------------------------------------------------- #
# Frozen EXE: modules live in ``_MEIPASS``. Source: ``skins/new-look-test`` → repo root.
ROOT = (
    Path(sys._MEIPASS)
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")
    else Path(__file__).resolve().parents[2]
)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import Qt, QTimer, pyqtSignal  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QIcon, QKeySequence, QPalette, QShortcut  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import backend  # noqa: E402
import logger  # noqa: E402,F401  (configures logging like the main app)
import theme  # noqa: E402
import util  # noqa: E402

log = logging.getLogger(__name__)

WINDOW_TITLE = "Ticket Factory"
# Screenshot windows are ~640×530; keep resizable with a modest floor.
WINDOW_SIZE = (640, 540)
WINDOW_MIN = (520, 420)
_PAT_FOOTER = {
    "ok": "PAT: Valid",
    "empty": "PAT: Not set",
    "invalid": "PAT: Invalid / expired",
}

# --------------------------------------------------------------------------- #
# Skin colours (from the screenshots)
# --------------------------------------------------------------------------- #
SK_BG = "#2b2b2b"        # window / pages
SK_DARK = "#202020"      # tab bar, status bar (screenshot look — do not restyle)
SK_INPUT = "#353535"     # input fields / lists / drop zones (lighter than the page)
SK_BTN = "#3c3f41"       # Fusion-gray button
SK_BTN_HOVER = "#4b4e50"
SK_BTN_DOWN = "#2f3234"
SK_BTN_OFF = "#2f3132"
SK_BORDER = "#4a4d4f"
SK_LINE = "#3c3f41"
SK_UNDERLINE = "#5a5d5f"
SK_ACCENT = "#4a9eed"    # focus underline / selected tab underline
SK_TEXT = "#e6e6e6"
SK_MUTED = "#a0a0a0"
SK_DANGER = "#8a3a3a"
SK_DANGER_HOVER = "#a04747"

# Colours the live code passes to ``set_chrome`` that mean "plain button" for this skin.
_PLAIN_CHROME_BG = {theme.ACCENT.lower(), theme.GRAY_BTN.lower()}


# --------------------------------------------------------------------------- #
# 2. Fusion-style button replacements (installed BEFORE importing pages)
# --------------------------------------------------------------------------- #
class SkinButton(QPushButton):
    """Plain QPushButton (painted by Fusion + QSS). Accepts RoundedButton's ``set_chrome``."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("skinBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_chrome(self, *, radius=None, bg=None, hover=None, disabled_bg=None,
                   text=None, disabled_text=None) -> None:
        """Live code recolours buttons (green revert, red delete, PAT status...).

        Accent-blue / default gray => plain skin button; anything else => per-widget QSS.
        """
        if bg is None:
            return
        if str(bg).lower() in _PLAIN_CHROME_BG:
            self.setStyleSheet("")
            return
        hv = hover or bg
        fg = text or "#ffffff"
        self.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; color: {fg}; border: 1px solid {bg};"
            f" border-radius: 5px; }}"
            f"QPushButton:hover, QPushButton:pressed {{ background-color: {hv}; border: 1px solid {hv}; }}"
            f"QPushButton:disabled {{ background-color: {SK_BTN_OFF}; color: #777777;"
            f" border: 1px solid {SK_BTN_OFF}; }}"
        )


def skin_button(text: str, slot=None, name: str | None = None, width: int | None = None,
                height: int | None = None) -> QPushButton:
    """Drop-in for ``util.button``: flat gray Fusion button, full width unless width is given."""
    b = SkinButton(text)
    b.setProperty("role", "danger" if name == "danger" else (name or ""))
    h = 32 if height is None else max(26, min(int(height), 36))
    b.setMinimumHeight(h)
    b.setMaximumHeight(h)
    if width:
        b.setFixedWidth(int(width))
        b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    else:
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    if slot is not None:
        b.clicked.connect(lambda _checked=False: slot())
    return b


def install_skin_widgets() -> None:
    """Patch util so every page module imported afterwards builds Fusion buttons."""
    util.RoundedButton = SkinButton  # type: ignore[misc,assignment]
    util.button = skin_button  # type: ignore[assignment]


install_skin_widgets()

# --------------------------------------------------------------------------- #
# 3. Now import the live pages (they bind ``from util import button`` -> skin_button)
# --------------------------------------------------------------------------- #
import extension_bridge  # noqa: E402
from description_copy import DescriptionCopyPage  # noqa: E402
from game import GamePage  # noqa: E402
from kibana_view import KibanaPage  # noqa: E402
from maintenance import MaintenancePage  # noqa: E402
from payouts import DivideRefundsPage, PayoutsPage  # noqa: E402
from settings import HiddenSignalsDialog, LocationsPanel  # noqa: E402
import payouts as payouts_mod  # noqa: E402
from signals import SignalsPage, TicketDialog  # noqa: E402
from util import DropZone, run_job  # noqa: E402

_ARROW = theme._ASSETS.get("arrow", "none")

# --------------------------------------------------------------------------- #
# Skin stylesheet (appended after theme.APP_STYLESHEET so it wins ties)
# --------------------------------------------------------------------------- #
SKIN_STYLESHEET = f"""
QMainWindow, QDialog {{ background-color: {SK_BG}; }}
QWidget#page {{ background-color: {SK_BG}; }}
QWidget#tabPage {{ background-color: transparent; }}

/* ---------- tab bar: compact content-sized tabs (screenshots — not stretched) ---------- */
QTabWidget::pane {{
    border: none; border-top: 1px solid {SK_LINE}; background: {SK_BG}; top: -1px;
}}
QTabBar {{ background: {SK_DARK}; qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: {SK_DARK}; color: {SK_MUTED};
    padding: 4px 10px; margin: 0px; margin-right: 1px;
    min-width: 0px; min-height: 16px;
    font-size: 8.5pt;
    border: none; border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{
    background: {SK_BTN}; color: #ffffff; border-bottom: 2px solid #ffffff;
}}
QTabBar::tab:hover:!selected {{ background: #2a2a2a; color: {SK_TEXT}; }}
QScrollArea#tabScroll {{ background: transparent; border: none; }}
QScrollArea#tabScroll > QWidget > QWidget {{ background: {SK_BG}; }}

/* ---------- status footer ---------- */
QStatusBar {{
    background: {SK_DARK}; color: {SK_MUTED}; border-top: 1px solid {SK_LINE};
}}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {SK_MUTED}; }}

/* ---------- buttons: flat Fusion gray ---------- */
QPushButton#skinBtn, QPushButton#refresh, QPushButton#dayAction, QPushButton#rowAction {{
    background-color: {SK_BTN}; color: {SK_TEXT};
    border: 1px solid {SK_BORDER}; border-radius: 5px; font-weight: 400;
}}
QPushButton#skinBtn {{ padding: 0px 12px; font-size: 13px; }}
QPushButton#refresh {{ padding: 0px; font-size: 15px; font-weight: 700; }}
QPushButton#skinBtn:hover, QPushButton#refresh:hover,
QPushButton#dayAction:hover, QPushButton#rowAction:hover {{
    background-color: {SK_BTN_HOVER};
}}
QPushButton#skinBtn:pressed, QPushButton#refresh:pressed,
QPushButton#dayAction:pressed, QPushButton#rowAction:pressed {{
    background-color: {SK_BTN_DOWN};
}}
QPushButton#skinBtn:disabled, QPushButton#refresh:disabled {{
    background-color: {SK_BTN_OFF}; color: #777777; border: 1px solid {SK_BTN_OFF};
}}
QPushButton#skinBtn[role="danger"] {{
    background-color: {SK_DANGER}; border: 1px solid {SK_DANGER}; color: #ffffff;
}}
QPushButton#skinBtn[role="danger"]:hover {{
    background-color: {SK_DANGER_HOVER}; border: 1px solid {SK_DANGER_HOVER};
}}
QPushButton:focus {{ outline: none; }}

/* ---------- segmented controls (gray) ---------- */
QFrame#segmented, QFrame#tabSegmented {{
    background-color: {SK_INPUT}; border: 1px solid {SK_LINE}; border-radius: 5px;
}}
QPushButton#segBtn, QPushButton#segBtnLarge {{
    background-color: transparent; color: {SK_TEXT}; border: none; border-radius: 4px;
}}
QPushButton#segBtn:hover, QPushButton#segBtnLarge:hover {{ background-color: {SK_BTN}; }}
QPushButton#segBtn:checked, QPushButton#segBtnLarge:checked {{
    background-color: {SK_BTN_HOVER}; color: #ffffff;
}}

/* ---------- inputs: dark with accent underline on focus ---------- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox {{
    background-color: {SK_INPUT}; color: {SK_TEXT};
    border: 1px solid {SK_LINE}; border-bottom: 2px solid {SK_UNDERLINE};
    border-radius: 4px; padding: 4px 6px; selection-background-color: {SK_ACCENT};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus {{
    border: 1px solid {SK_LINE}; border-bottom: 2px solid {SK_ACCENT};
}}
QLineEdit:disabled, QLineEdit:read-only {{ color: {SK_MUTED}; background-color: #303030; }}
QComboBox {{
    background-color: {SK_INPUT}; color: {SK_TEXT};
    border: 1px solid {SK_LINE}; border-bottom: 2px solid {SK_UNDERLINE};
    border-radius: 4px; padding: 3px 10px; min-height: 24px;
}}
QComboBox:hover {{ background-color: {SK_INPUT}; border-bottom: 2px solid {SK_BTN_HOVER}; }}
QComboBox:focus, QComboBox:on {{
    background-color: {SK_INPUT}; border: 1px solid {SK_LINE}; border-bottom: 2px solid {SK_ACCENT};
}}
QComboBox::drop-down {{ border: none; width: 22px; background: transparent; }}
QComboBox::down-arrow {{ image: {_ARROW}; width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background-color: {SK_INPUT}; color: {SK_TEXT}; border: 1px solid {SK_LINE};
    selection-background-color: {SK_BTN_HOVER}; outline: none;
}}
QComboBox#entryCombo:focus, QComboBox#shiftCombo:focus {{ border: 1px solid {SK_ACCENT}; }}

/* ---------- lists / panes ---------- */
QListWidget, QTreeWidget#signals, QTreeWidget#archive {{
    background-color: {SK_INPUT}; alternate-background-color: {SK_INPUT};
    border: 1px solid {SK_LINE}; border-radius: 4px;
}}
QListWidget#tableList {{ background-color: transparent; border: none; }}
QFrame#listPane, QFrame#dropZone {{
    background-color: {SK_INPUT}; border: 1px solid {SK_LINE}; border-radius: 4px;
}}
QFrame#tabview, QFrame#tabviewFlat {{
    background-color: {SK_BG}; border: 1px solid {SK_LINE}; border-radius: 4px;
}}
QFrame#card, QFrame#popup {{
    background-color: {SK_BG}; border: 1px solid {SK_LINE}; border-radius: 4px;
}}
QScrollBar:vertical {{ background: {SK_BG}; }}
QScrollBar:horizontal {{ background: {SK_BG}; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {SK_BTN_HOVER}; }}
QMessageBox {{ background-color: {SK_BG}; }}
"""


def apply_skin_palette(app: QApplication) -> None:
    """Fusion dark palette matching the screenshots (also themes native dialogs)."""
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(SK_BG))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(SK_TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(SK_INPUT))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(SK_BG))
    pal.setColor(QPalette.ColorRole.Text, QColor(SK_TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(SK_BTN))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(SK_TEXT))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(SK_DARK))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(SK_TEXT))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(theme.ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8c8c8c"))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor("#7a7a7a"))
    app.setPalette(pal)


# --------------------------------------------------------------------------- #
# Page helpers
# --------------------------------------------------------------------------- #
_HIDDEN_NAV_TEXTS = {"back", "divide refunds"}


def _strip_chrome(page: QWidget) -> None:
    """Tabs replace Back / Divide navigation and the big per-page title bars."""
    for btn in page.findChildren(QPushButton):
        if (btn.text() or "").strip().lower() in _HIDDEN_NAV_TEXTS:
            btn.hide()
    for title in page.findChildren(QLabel, "pageTitle"):
        title.hide()
        host = title.parentWidget()
        if host is None or host is page:
            continue
        kids = host.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
        if all(k.isHidden() for k in kids):
            host.hide()


def _prepare(page: QWidget) -> QWidget:
    _strip_chrome(page)
    page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    try:  # stack shell sized the window from pages; this window stays resizable
        page.size_request.disconnect()
    except (TypeError, AttributeError):
        pass
    return page


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        child = item.layout()
        wid = item.widget()
        if child is not None:
            _clear_layout(child)
            child.deleteLater()
        elif wid is not None:
            wid.setParent(None)


def _restyle_maintenance(page: MaintenancePage) -> None:
    """Reshape Ongoing tab: Enter adds, double-click removes; time label|field on one row."""
    # SegmentedTabs has no setTabText — rename via internal labels + rebuild.
    renamed = False
    for i, text in enumerate(list(page.tabs._labels)):
        if text == "Daily Cleaning":
            page.tabs._labels[i] = "Daily cleaning"
            renamed = True
    if renamed:
        page.tabs._rebuild_seg()

    tables = page.ongoing_tables
    time_edit = page.ongoing_time
    mute_btn, close_btn, auto_btn = page.mute_btn, page.close_btn, page.auto_btn

    for lb in tables.findChildren(QLabel):
        t = (lb.text() or "").lower()
        if "enter" in t or "selected" in t or "table" in t:
            lb.hide()

    entry = tables.entry
    entry.setPlaceholderText("Table number(s)")
    entry.setMaximumWidth(16777215)
    entry.setMinimumWidth(120)
    entry.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    entry.setFixedHeight(28)
    # TableList already wires returnPressed → add_from_entry and
    # itemDoubleClicked → _remove_item; no Add / Remove buttons.

    list_pane = None
    for fr in tables.findChildren(QFrame):
        if fr.objectName() == "listPane":
            list_pane = fr
            # Drop the original fixed height so the pane can flex without crushing spacers.
            fr.setMinimumHeight(120)
            fr.setMaximumHeight(16777215)
            fr.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            break

    new_tab = QWidget()
    new_tab.setObjectName("tabPage")
    new_tab.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    lay = QVBoxLayout(new_tab)
    lay.setContentsMargins(16, 12, 16, 12)
    lay.setSpacing(0)

    lay.addWidget(entry)
    lay.addSpacing(8)
    lay.addWidget(list_pane if list_pane is not None else tables.list, 1)

    # Hard gap: a real widget (layout spacers can vanish when the list is Expanding).
    gap = QWidget()
    gap.setFixedHeight(10)
    gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    lay.addWidget(gap)

    # Original feel: label beside a compact time field (not stacked full-width).
    time_row = QHBoxLayout()
    time_row.setContentsMargins(0, 0, 0, 0)
    time_row.setSpacing(8)
    time_lb = QLabel("Time (UTC, YYYY-MM-DD HH:MM)")
    time_lb.setStyleSheet(f"color: {SK_TEXT};")
    time_edit.setFixedWidth(200)
    time_edit.setMinimumWidth(200)
    time_edit.setMaximumWidth(220)
    time_edit.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    time_row.addWidget(time_lb, 0, Qt.AlignmentFlag.AlignVCenter)
    time_row.addWidget(time_edit, 0, Qt.AlignmentFlag.AlignVCenter)
    time_row.addStretch(1)
    lay.addLayout(time_row)
    lay.addSpacing(8)

    actions = QHBoxLayout()
    actions.setSpacing(8)
    for btn in (mute_btn, close_btn, auto_btn):
        btn.setMaximumWidth(16777215)
        btn.setMinimumWidth(80)
        btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        btn.setFixedHeight(40)
        actions.addWidget(btn)
    lay.addLayout(actions)

    # The entry's returnPressed slot belongs to TableList. Keep that object
    # alive when the old tab is deleted; its visible children are already moved.
    tables.setParent(new_tab)
    tables.hide()

    # Replace stack page 0 (SegmentedTabs has no removeTab/insertTab)
    stack = page.tabs._stack
    old_tab = stack.widget(0)
    stack.insertWidget(0, new_tab)
    if old_tab is not None:
        stack.removeWidget(old_tab)
        old_tab.hide()
        old_tab.deleteLater()
    stack.setCurrentIndex(0)
    page.tabs.setCurrentIndex(0)


_UNBOUNDED = 16777215


def _park(layout) -> None:
    """Empty a layout WITHOUT deleting its widgets (they stay alive, hidden, as page children).

    Live pages keep attribute references to widgets (``page.drop`` ...); destroying them would
    break the page logic, so we hide the old chrome and reparent what we still want.
    """
    while layout.count():
        item = layout.takeAt(0)
        wid = item.widget()
        sub = item.layout()
        if wid is not None:
            wid.hide()
        elif sub is not None:
            _park(sub)


def _fill(btn: QPushButton, height: int = 34) -> QPushButton:
    """Make a (possibly fixed-width) skin button expand to the full row width."""
    btn.setMinimumWidth(0)
    btn.setMaximumWidth(_UNBOUNDED)
    btn.setMinimumHeight(height)
    btn.setMaximumHeight(height)
    btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return btn


def _muted(lb: QLabel, wrap: bool = False) -> QLabel:
    lb.setStyleSheet(f"color: {SK_MUTED}; font-weight: 400;")
    lb.setWordWrap(wrap)
    return lb


def _tab_root() -> tuple[QWidget, QVBoxLayout]:
    root = QWidget()
    root.setObjectName("tabPage")
    root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    lay = QVBoxLayout(root)
    lay.setContentsMargins(16, 12, 16, 12)
    lay.setSpacing(8)
    return root, lay


def _restyle_signals(page: SignalsPage, on_apply_payout=None) -> None:
    """Signals: compact Mode dropdown, tree, Clear / Archive / Use for payout."""
    outer = page.layout()
    _park(outer)
    outer.setContentsMargins(16, 12, 16, 8)
    outer.setSpacing(8)

    # Compact "Mode: [GAT▾]" — SegmentedButton stays hidden as source of truth.
    combo = QComboBox()
    combo.setObjectName("modeCombo")
    combo.addItems(["TTS", "Jira", "GAT"])
    combo.setCurrentText(page.mode.value() or "Jira")
    combo.setFixedHeight(28)
    combo.setFixedWidth(96)
    combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def _on_mode(index: int) -> None:
        value = combo.itemText(index)
        page.mode.set_value(value)
        page._mode_changed(value)

    combo.activated.connect(_on_mode)
    page.mode_combo = combo
    page.mode.hide()
    mode_row = QHBoxLayout()
    mode_row.setSpacing(8)
    mode_lb = QLabel("Mode:")
    mode_lb.setStyleSheet(f"color: {SK_TEXT};")
    mode_row.addWidget(mode_lb, 0, Qt.AlignmentFlag.AlignVCenter)
    mode_row.addWidget(combo, 0, Qt.AlignmentFlag.AlignVCenter)
    mode_row.addStretch(1)
    outer.addLayout(mode_row)

    page.tree.show()
    page.tree.header().setSectionResizeMode(1, page.tree.header().ResizeMode.Stretch)
    outer.addWidget(page.tree, 1)

    page.hide_custom.setText("Hide custom list")
    page.hide_custom.show()
    outer.addWidget(page.hide_custom, 0, Qt.AlignmentFlag.AlignLeft)
    # Double-click opens GAT/Ticket (mode); per-row × archives.
    row = QHBoxLayout()
    row.setSpacing(8)
    btn_h = 34
    row.addWidget(_fill(util.button("Clear all", page.clear_all, height=btn_h), btn_h), 1)
    row.addWidget(_fill(util.button("Archive", page.open_archive_dialog, height=btn_h), btn_h), 1)
    apply_btn = _fill(util.button("Use for payout", on_apply_payout, height=btn_h), btn_h)
    row.addWidget(apply_btn, 1)
    page.apply_to_payout_btn = apply_btn
    outer.addLayout(row)


def _restyle_kibana(page: KibanaPage) -> None:
    """Open/Close events: checkbox + EVENT_TYPE - gray explanation (no legend block)."""
    import kibana_view as kibana_mod

    # Hide the classic "name - expl" legend under Search.
    for lb in page.findChildren(QLabel):
        text = (lb.text() or "").replace("\n", " ")
        if text.count("DEALER_") >= 2 and "dealer was logged out" in text:
            lb.hide()

    # Rebuild each checkbox row as: [✓] EVENT_TYPE  - explanation
    for i, (name, cb) in enumerate(list(page.oc_events)):
        expl = kibana_mod._OPEN_CLOSE_EVENTS[i][1] if i < len(kibana_mod._OPEN_CLOSE_EVENTS) else ""
        parent = cb.parentWidget()
        parent_lay = parent.layout() if parent is not None else None
        if parent_lay is None:
            continue
        idx = parent_lay.indexOf(cb)
        parent_lay.removeWidget(cb)
        wrap = QWidget()
        wrap.setObjectName("tabPage")
        row = QHBoxLayout(wrap)
        row.setContentsMargins(4, 0, 0, 0)
        row.setSpacing(6)
        cb.setText(name)
        cb.setContentsMargins(0, 0, 0, 0)
        row.addWidget(cb, 0)
        if expl:
            expl_lb = QLabel(f"- {expl}")
            expl_lb.setStyleSheet(f"color: {SK_MUTED}; font-weight: 400;")
            row.addWidget(expl_lb, 0)
        row.addStretch(1)
        parent_lay.insertWidget(max(0, idx), wrap)


def _restyle_payouts(page: PayoutsPage) -> None:
    """Payouts matching screenshot sizes/alignment: slim controls, QForm label column."""
    BTN_H = 28
    FIELD_H = 26
    outer = page.layout()
    _park(outer)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    root, lay = _tab_root()
    lay.setContentsMargins(12, 8, 12, 8)
    lay.setSpacing(4)
    outer.addWidget(root, 1)

    page.cas_status_frame.layout().setContentsMargins(0, 0, 0, 0)
    lay.addWidget(page.cas_status_frame)
    lay.addWidget(page.prog_wrap)

    lay.addWidget(util.button("Update casinos", lambda: page.start_casinos_refresh(force=True),
                              height=BTN_H))

    page.drop.hint.setText("Drop an Excel file here or click to browse")
    page.drop.setFixedHeight(BTN_H + 4)
    lay.addWidget(page.drop)

    sl = page.status_label
    _orig_status = sl.setText

    def _set_status(text) -> None:
        t = re.sub(r"^\s*Status:\s*", "", str(text))
        if t.strip().lower() in ("file not selected.", "file not selected"):
            t = "No file selected."
        _orig_status(t)

    sl.setText = _set_status  # type: ignore[method-assign]
    _set_status(sl.text())
    sl.setWordWrap(True)
    lay.addWidget(sl)

    lay.addWidget(util.button("Refresh file", page.refresh, height=BTN_H))

    path_lb = _muted(QLabel("No file selected."), wrap=True)
    _orig_entry = page.file_entry.setText

    def _set_entry(text) -> None:
        _orig_entry(text)
        path_lb.setText(Path(str(text)).name if text else "No file selected.")
        path_lb.setToolTip(str(text or ""))

    page.file_entry.setText = _set_entry  # type: ignore[method-assign]
    _set_entry(page.file_entry.text())
    page.path_label = path_lb
    lay.addWidget(path_lb)

    # Manual left, combo fills the rest (same row height)
    page.manual_check.setText("Manual payout mode")
    combo = QComboBox()
    combo.setObjectName("modeCombo")
    combo.addItems(["Single game", "Multiple games"])
    combo.setCurrentText(page.mode_seg.value() or "Single game")
    combo.setFixedHeight(FIELD_H)
    combo.setEnabled(page.manual_check.isChecked())
    combo.activated.connect(lambda i: (page.mode_seg.set_value(combo.itemText(i)), page._on_mode_change()))
    page.manual_check.toggled.connect(combo.setEnabled)
    _orig_set_value = page.mode_seg.set_value

    def _set_mode_value(value: str) -> None:
        _orig_set_value(value)
        if combo.currentText() != value and combo.findText(value) >= 0:
            combo.setCurrentText(value)

    page.mode_seg.set_value = _set_mode_value  # type: ignore[method-assign]
    page.mode_combo = combo
    manual_row = QHBoxLayout()
    manual_row.setSpacing(12)
    manual_row.setContentsMargins(0, 2, 0, 2)
    manual_row.addWidget(page.manual_check, 0, Qt.AlignmentFlag.AlignVCenter)
    manual_row.addWidget(combo, 1)
    lay.addLayout(manual_row)

    lay.addWidget(page.detected_label)
    lay.addWidget(_muted(
        QLabel("Check operator requirements; the app does not do this automatically."),
        wrap=True))
    lay.addWidget(util.button("Operator requirements",
                              lambda: webbrowser.open_new_tab(payouts_mod._OPERATOR_URL), height=BTN_H))
    page.edit_lists_btn.setText("Edit casino requirements")
    lay.addWidget(_fill(page.edit_lists_btn, BTN_H))
    page.req_summary.setContentsMargins(0, 0, 0, 0)
    page.req_summary.hide()
    lay.addWidget(page.single_note)

    # Shared label column so every input starts on the same vertical line
    form = QFormLayout()
    form.setContentsMargins(0, 4, 0, 0)
    form.setHorizontalSpacing(12)
    form.setVerticalSpacing(6)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)

    def _lab(text: str) -> QLabel:
        return _muted(QLabel(text))

    def _line(entry, h: int = FIELD_H) -> None:
        entry.setFixedHeight(h)
        entry.setMinimumWidth(120)
        entry.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    _line(page.table_entry)
    _line(page.game_id_entry)
    _line(page.game_id2_entry)
    _line(page.ts_entry)
    _line(page.ts2_entry)
    _line(page.name_entry)
    page.reason.setFixedHeight(64)
    page.reason.setMinimumWidth(120)
    page.reason.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    _TS_PH = "YYYY-MM-DD HH:MM:SS UTC"
    page.ts_entry.setPlaceholderText(_TS_PH)
    page.ts2_entry.setPlaceholderText(_TS_PH)

    form.addRow(_lab("Table number"), page.table_entry)
    form.addRow(page.game_id_label, page.game_id_entry)
    form.addRow(page.game_id2_label, page.game_id2_entry)
    form.addRow(page.ts_label, page.ts_entry)
    form.addRow(page.ts2_label, page.ts2_entry)
    form.addRow(_lab("SSS full name"), page.name_entry)
    reason_lb = _lab("Reason for refund")
    reason_lb.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    reason_label_col = QWidget()
    reason_label_lay = QVBoxLayout(reason_label_col)
    reason_label_lay.setContentsMargins(0, 0, 0, 0)
    reason_label_lay.setSpacing(4)
    reason_label_lay.addWidget(reason_lb, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    if getattr(page, "reason_history_btn", None) is not None:
        page.reason_history_btn.setParent(reason_label_col)
        reason_label_lay.addWidget(
            page.reason_history_btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
        )
    reason_label_lay.addStretch(1)
    form.addRow(reason_label_col, page.reason)
    # Tall field: pin label to the top of the row
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    lay.addLayout(form)

    rel_lb = _muted(QLabel("Related to"))
    rel = QHBoxLayout()
    rel.setSpacing(10)
    rel.addWidget(rel_lb)
    rel.addWidget(page.rb_jira)
    rel.addWidget(page.rb_tts)
    rel.addStretch(1)
    lay.addLayout(rel)
    _line(page.related_entry)
    lay.addWidget(page.related_entry)
    lay.addWidget(page.open_tabs_check)

    page.continue_btn.show()
    lay.addWidget(_fill(page.continue_btn, 32))
    lay.addStretch(1)

    _orig_rmf = page.refresh_mode_fields

    def _rmf() -> None:
        _orig_rmf()
        multiple = page.mode_seg.value() == "Multiple games"
        for lb in (page.game_id_label, page.game_id2_label, page.ts_label, page.ts2_label):
            lb.setObjectName("")  # drop bold objectName so form labels match weight
            _muted(lb)
        page.game_id_label.setText("First game ID")
        page.ts_label.setText("First game timestamp" if multiple else "Game timestamp")
        page.game_id2_label.setText("Last game ID")
        page.ts2_label.setText("Last game timestamp")
        page.ts_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")
        page.ts2_entry.setPlaceholderText("YYYY-MM-DD HH:MM:SS UTC")

    page.refresh_mode_fields = _rmf  # type: ignore[method-assign]
    page.refresh_mode_fields()


def _restyle_divide(page: DivideRefundsPage) -> None:
    """Divide refunds: drop zone, status, refresh, edit FT casinos, people spinbox, Divide."""
    outer = page.layout()
    _park(outer)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    root, lay = _tab_root()
    outer.addWidget(root, 1)

    def _drop(files) -> None:
        if len(files) != 1:
            util.error(page, "Divide Refunds", "Drop one Excel file at a time.")
            return
        path = files[0]
        if Path(path).suffix.lower() not in (".xlsx", ".xls") or not Path(path).is_file():
            util.error(page, "Divide Refunds", "Select a valid Excel file (.xlsx or .xls).")
            return
        page._file["path"] = path
        page.file_entry.setText(path)
        page.recheck_excel_file()

    drop = DropZone("Drop an Excel file here or click to browse", 80)
    drop.clicked.connect(page.browse)
    drop.files_dropped.connect(_drop)
    page.drop = drop
    lay.addWidget(drop)

    page.status_label.show()
    lay.addWidget(page.status_label)  # colour/text driven by page.update_status()

    lay.addWidget(util.button("Refresh file.", page.recheck_excel_file, height=34))

    path_lb = _muted(QLabel("No file selected."), wrap=True)
    _orig_entry = page.file_entry.setText

    def _set_entry(text) -> None:
        _orig_entry(text)
        path_lb.setText(Path(str(text)).name if text else "No file selected.")
        path_lb.setToolTip(str(text or ""))

    page.file_entry.setText = _set_entry  # type: ignore[method-assign]
    _set_entry(page.file_entry.text())
    page.path_label = path_lb
    lay.addWidget(path_lb)

    page.edit_ft_btn.setText("Edit funds transfer casinos")
    page.edit_ft_btn.show()
    lay.addWidget(_fill(page.edit_ft_btn, 34))
    page.ft_summary.setContentsMargins(0, 0, 0, 0)
    page.ft_summary.show()
    lay.addWidget(_muted(page.ft_summary))
    page.mode_label.show()
    lay.addWidget(_muted(page.mode_label))

    people_row = QHBoxLayout()
    people_row.setSpacing(8)
    people_row.addWidget(QLabel("Number of people"))
    spin = QSpinBox()
    spin.setRange(1, 9999)
    spin.setMinimumHeight(28)
    try:
        spin.setValue(max(1, int(page.people.text() or "2")))
    except ValueError:
        spin.setValue(2)
    spin.valueChanged.connect(lambda v: page.people.setText(str(v)))  # page.run reads page.people
    page.people_spin = spin
    people_row.addWidget(spin, 1)
    lay.addLayout(people_row)

    page.run_btn.show()
    lay.addWidget(_fill(page.run_btn, 36))
    lay.addStretch(1)


def _scrolled(page: QWidget) -> QScrollArea:
    """Wrap a page so tall pages scroll instead of forcing a huge window."""
    area = QScrollArea()
    area.setObjectName("tabScroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    area.setWidget(page)
    return area


class SettingsLook(QWidget):
    """Compact Settings: PAT, timezone, locations, prefs, theme — no scrollbar needed."""

    hide_divide_refunds_changed = pyqtSignal(bool)

    def __init__(self, on_pat_status=None) -> None:
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._shift_updating = False
        self._on_pat_status = on_pat_status

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(5)

        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(4)
        form.setColumnStretch(1, 1)
        self.pat_entry = QLineEdit()
        self.pat_entry.setFixedHeight(26)
        self.pat_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.pat_entry.setPlaceholderText("Enter new personal access token")
        try:
            existing = backend.getPAT()
        except Exception:  # noqa: BLE001
            existing = None
        if existing:
            self.pat_entry.setText(existing)
        form.addWidget(QLabel("Jira PAT"), 0, 0)
        form.addWidget(self.pat_entry, 0, 1)

        self.tz_combo = QComboBox()
        self.tz_combo.setFixedHeight(26)
        self.tz_combo.setObjectName("shiftCombo")
        self.tz_combo.addItems(backend.shift_utc_offset_options())
        saved = backend.load_shift_timezone()
        self.tz_combo.setCurrentText(saved if saved else "PC time")
        self.tz_combo.activated.connect(lambda _i: self._on_tz())
        form.addWidget(QLabel("Shift timezone"), 1, 0)
        form.addWidget(self.tz_combo, 1, 1)
        lay.addLayout(form)

        pat_btns = QHBoxLayout()
        pat_btns.setSpacing(6)
        for text, slot, role in (("Save PAT", self._save_pat, None),
                                 ("Verify PAT", self._verify_pat, None),
                                 ("Remove PAT", self._remove_pat, "danger")):
            pat_btns.addWidget(_fill(util.button(text, slot, role, height=26), 26), 1)
        lay.addLayout(pat_btns)

        self.pat_status = QLabel("")
        self.pat_status.setWordWrap(True)
        self.pat_status.setStyleSheet(f"color: {SK_MUTED}; font-size: 8pt;")
        lay.addWidget(self.pat_status)

        self.shift_label = QLabel("Local Time: —")
        self.locations_label = QLabel("Locations: none")
        self.last_update_label = QLabel("Last table update: —")
        for lb in (self.shift_label, self.locations_label, self.last_update_label):
            lb.setStyleSheet(f"color: {SK_TEXT}; font-size: 9pt;")
            lay.addWidget(lb)

        # Keep LocationsPanel for fetch/select logic; two equal wide buttons in ONE row.
        self.locations = LocationsPanel(wrap=520, show_settings=False)
        self.locations.summary.hide()
        self.locations.last_update.hide()
        self.locations.select_btn.hide()
        self.locations.update_btn.hide()
        self.locations.locations_changed.connect(self._refresh_meta)
        loc_btns = QHBoxLayout()
        loc_btns.setSpacing(6)
        self._loc_select_btn = _fill(util.button("Select locations", self.locations.select_location,
                                                 height=26), 26)
        self._loc_update_btn = _fill(util.button("Update tables", self.locations.update_tables,
                                                 height=26), 26)
        loc_btns.addWidget(self._loc_select_btn, 1)
        loc_btns.addWidget(self._loc_update_btn, 1)
        lay.addLayout(loc_btns)
        # Idle: collapse the host. Busy: enough height for label + bar (+ warn).
        # A fixed 48px cap was crushing the indeterminate bar into split chunks.
        self.locations.setMaximumHeight(0)
        self.locations.bar.setMinimumWidth(0)
        self.locations.bar.setMaximumWidth(16777215)
        self.locations.bar.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.locations.busy_changed.connect(self._on_locations_busy)
        if self.locations.busy:
            self._on_locations_busy(True)
        lay.addWidget(self.locations)

        lay.addWidget(_muted(QLabel("Pachinko")))
        pach_row = QHBoxLayout()
        pach_row.setSpacing(12)
        self._pach_group = QButtonGroup(self)
        selected_pach = backend.load_pachinko_description_mode()
        for mode, title in (("zones", "Zones"), ("description", "Description"), ("none", "Do nothing")):
            opt = QRadioButton(title)
            opt.setChecked(mode == selected_pach)
            self._pach_group.addButton(opt)
            opt.toggled.connect(
                lambda checked, value=mode: backend.save_pachinko_description_mode(value) if checked else None)
            pach_row.addWidget(opt)
        pach_row.addStretch(1)
        lay.addLayout(pach_row)

        lay.addWidget(_muted(QLabel("Table fetch")))
        fetch_row = QHBoxLayout()
        fetch_row.setSpacing(12)
        self._fetch_group = QButtonGroup(self)
        for mode, title in (("download_all", "Download all"),
                            ("on_demand", "On Demand (slower)")):
            opt = QRadioButton(title)
            opt.setChecked(backend.load_table_fetch_mode() == mode)
            self._fetch_group.addButton(opt)
            opt.toggled.connect(
                lambda checked, value=mode: backend.save_table_fetch_mode(value) if checked else None)
            fetch_row.addWidget(opt)
        fetch_row.addStretch(1)
        lay.addLayout(fetch_row)
        lay.addWidget(util.button("Custom hidden signals list",
                                  lambda: HiddenSignalsDialog(self).exec(),
                                  height=26))

        self.hide_divide_refunds = QCheckBox("Hide Divide Refunds")
        self.hide_divide_refunds.setChecked(backend.load_hide_divide_refunds())
        self.hide_divide_refunds.toggled.connect(self._set_hide_divide_refunds)
        lay.addWidget(self.hide_divide_refunds)

        import tfa_install  # noqa: E402
        lay.addWidget(_muted(QLabel("Ticket Factory Assist")))
        self._tfa_status = QLabel(tfa_install.status_line())
        self._tfa_status.setWordWrap(True)
        self._tfa_status.setStyleSheet(f"color: {SK_MUTED}; font-size: 8pt;")
        lay.addWidget(self._tfa_status)
        lay.addWidget(util.button("Install / Update extension", self._install_tfa, height=26))

        from app_info import (
            CLASSIC_ACCENT_CHOICES,
            CLASSIC_ACCENT_LABELS,
            CREDITS,
            UI_SHELL_CLASSIC,
            UI_SHELL_LABELS,
            UI_SHELL_TABBED,
            VERSION,
        )
        lay.addWidget(_muted(QLabel("Style — takes effect after Ticket Factory restarts")))
        look_row = QHBoxLayout()
        look_row.setSpacing(12)
        self._look_group = QButtonGroup(self)
        # Show the shell that is actually running (not a stale preference).
        current_look = util.active_ui_shell()
        for value in (UI_SHELL_CLASSIC, UI_SHELL_TABBED):
            opt = QRadioButton(UI_SHELL_LABELS[value])
            opt.setChecked(current_look == value)
            self._look_group.addButton(opt)
            opt.toggled.connect(
                lambda checked, v=value: self._set_ui_shell(v) if checked else None)
            opt.toggled.connect(lambda _checked: self._sync_accent_row())
            look_row.addWidget(opt)
        look_row.addStretch(1)
        lay.addLayout(look_row)

        self._accent_host = QWidget()
        accent_row = QHBoxLayout(self._accent_host)
        accent_row.setContentsMargins(0, 0, 0, 0)
        accent_row.setSpacing(8)
        accent_row.addWidget(_muted(QLabel("Accents")))
        self._accent_combo = QComboBox()
        self._accent_combo.setObjectName("shiftCombo")
        self._accent_combo.setFixedHeight(26)
        self._accent_combo.setFixedWidth(110)
        for key in CLASSIC_ACCENT_CHOICES:
            self._accent_combo.addItem(CLASSIC_ACCENT_LABELS[key], key)
        current_accent = backend.load_classic_accent()
        idx = self._accent_combo.findData(current_accent)
        if idx >= 0:
            self._accent_combo.setCurrentIndex(idx)
        self._accent_combo.activated.connect(self._on_accent_chosen)
        accent_row.addWidget(self._accent_combo)
        accent_row.addStretch(1)
        lay.addWidget(self._accent_host)
        self._sync_accent_row()

        about = QLabel(f"{CREDITS}\n{VERSION}")
        about.setAlignment(Qt.AlignmentFlag.AlignCenter)
        about.setStyleSheet("color: #949494; font-size: 8pt;")
        lay.addWidget(about)
        lay.addStretch(1)

        backend.register_shift_ui_refresh(lambda: util.run_on_ui(self._refresh_meta))
        self._refresh_meta()

    def _set_hide_divide_refunds(self, enabled: bool) -> None:
        backend.save_hide_divide_refunds(enabled)
        self.hide_divide_refunds_changed.emit(enabled)

    def _install_tfa(self) -> None:
        import tfa_install  # noqa: E402
        tfa_install.run_install_flow(self)
        self._tfa_status.setText(tfa_install.status_line())

    def _classic_radio_checked(self) -> bool:
        from app_info import UI_SHELL_CLASSIC, UI_SHELL_LABELS
        want = UI_SHELL_LABELS[UI_SHELL_CLASSIC]
        return any(b.isChecked() and b.text() == want for b in self._look_group.buttons())

    def _sync_accent_row(self) -> None:
        from app_info import UI_SHELL_CLASSIC
        # Accents only apply to Classic — hide while Tabbed is the live theme.
        self._accent_host.setVisible(util.active_ui_shell() == UI_SHELL_CLASSIC)

    def _on_accent_chosen(self, _index: int) -> None:
        key = self._accent_combo.currentData()
        if key:
            self._set_classic_accent(str(key))

    def _set_classic_accent(self, accent: str) -> None:
        from app_info import CLASSIC_ACCENT_LABELS, UI_SHELL_CLASSIC
        previous = backend.load_classic_accent()
        if str(accent) == previous:
            return
        if util.active_ui_shell() != UI_SHELL_CLASSIC:
            backend.save_classic_accent(accent)
            return
        name = CLASSIC_ACCENT_LABELS.get(str(accent), str(accent))
        if not util.confirm(self, "Accents",
                            f"Switch Classic accent to {name} and restart Ticket Factory now?"):
            self._accent_combo.blockSignals(True)
            idx = self._accent_combo.findData(previous)
            if idx >= 0:
                self._accent_combo.setCurrentIndex(idx)
            self._accent_combo.blockSignals(False)
            return
        backend.save_classic_accent(accent)
        util.request_app_restart()

    def _set_ui_shell(self, shell: str) -> None:
        from app_info import UI_SHELL_LABELS
        previous = util.active_ui_shell()
        if shell == previous:
            backend.save_ui_shell(shell)
            return
        name = UI_SHELL_LABELS.get(shell, shell)
        if not util.confirm(self, "Style",
                            f"Switch to {name} and restart Ticket Factory now?"):
            for btn in self._look_group.buttons():
                want = UI_SHELL_LABELS.get(previous, previous)
                btn.blockSignals(True)
                btn.setChecked(btn.text() == want)
                btn.blockSignals(False)
            self._sync_accent_row()
            return
        backend.save_ui_shell(shell)
        util.request_app_restart()

    def _on_tz(self) -> None:
        if self._shift_updating:
            return
        raw = (self.tz_combo.currentText() or "").strip()
        if raw.lower() in ("auto", "pc time") or not raw:
            backend.save_shift_timezone(None)
        elif not backend.save_shift_timezone(raw):
            util.error(self, "Timezone", "Pick a value like UTC, UTC+1, or UTC-5.")
        self._refresh_meta()

    def _save_pat(self) -> None:
        new_pat = self.pat_entry.text().strip()
        try:
            backend.setPAT(new_pat)
        except Exception as e:  # noqa: BLE001
            log.warning("setPAT failed: %s", e)
        self.pat_status.setText("PAT saved." if new_pat else "PAT cleared.")
        self.pat_status.setStyleSheet(f"color: {theme.OK_TEXT};")
        self._verify_pat()

    def _remove_pat(self) -> None:
        self.pat_entry.clear()
        try:
            backend.setPAT("")
        except Exception as e:  # noqa: BLE001
            log.warning("clear PAT failed: %s", e)
        self.pat_status.setText("PAT cleared.")
        self.pat_status.setStyleSheet(f"color: {theme.OK_TEXT};")
        if self._on_pat_status is not None:
            self._on_pat_status("empty")

    def _verify_pat(self) -> None:
        self.pat_status.setText("Verifying…")
        self.pat_status.setStyleSheet(f"color: {SK_MUTED};")

        def done(status: str) -> None:
            texts = {
                "ok": ("PAT verified (Jira accepted it).", theme.OK_TEXT),
                "empty": ("No PAT stored.", theme.ERR_TEXT),
            }
            text, color = texts.get(
                status,
                ("PAT stored but not verified (invalid, expired, or Jira/network problem).",
                 "orange"),
            )
            self.pat_status.setText(text)
            self.pat_status.setStyleSheet(f"color: {color};")
            if self._on_pat_status is not None:
                self._on_pat_status(status)

        run_job(lambda: backend.verifyPatStatus(force=True), done, lambda _e: done("invalid"))

    def _on_locations_busy(self, busy: bool) -> None:
        # Room for "Updating tables…" + 8px bar + wrapped warn; collapse when idle.
        self.locations.setMaximumHeight(120 if busy else 0)
        self._loc_select_btn.setEnabled(not busy)
        self._loc_update_btn.setEnabled(not busy)
        if not busy:
            self._refresh_meta()

    def _refresh_meta(self) -> None:
        try:
            backend.reset_local_timezone_cache()
            info = backend.get_shift_display()
            self.shift_label.setText(f"Local Time: {info['date']} ({info['name']})")
            saved = backend.load_shift_timezone()
            want = saved if saved else "PC time"
            if self.tz_combo.currentText() != want:
                self._shift_updating = True
                try:
                    self.tz_combo.setCurrentText(want)
                finally:
                    self._shift_updating = False
        except Exception:  # noqa: BLE001
            self.shift_label.setText("Local Time: —")
        try:
            studios = getattr(self.locations, "_studios", {}) or {}
            if studios:
                names = ", ".join(sorted(studios.keys()))
                self.locations_label.setText(f"Locations: {names}")
            else:
                # LocationsPanel.summary text is the source of truth after refresh()
                raw = (self.locations.summary.text() or "").replace("Location(s) selected:", "Locations:")
                self.locations_label.setText(raw.strip() or "Locations: none")
            self.last_update_label.setText(self.locations.last_update.text() or "Last table update: —")
        except Exception:  # noqa: BLE001
            self.locations_label.setText("Locations: none")
            self.last_update_label.setText("Last table update: —")

    def on_show(self) -> None:
        self.locations.refresh()
        self._refresh_meta()


class SignalsPane(QWidget):
    """Signals list + ticket form; Use for payout sits with Clear all / Archive."""

    def __init__(self, on_apply_payout) -> None:
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.stack = QStackedWidget()
        self.signals = SignalsPage()
        self.ticket = TicketDialog()
        _prepare(self.signals)
        _restyle_signals(self.signals, on_apply_payout)
        self.apply_btn = getattr(self.signals, "apply_to_payout_btn", None)
        _prepare(self.ticket)
        self.stack.addWidget(self.signals)
        self.stack.addWidget(self.ticket)
        lay.addWidget(self.stack, 1)

        self.signals.open_ticket.connect(self._open_ticket)
        try:
            self.ticket.go_back.disconnect()
        except TypeError:
            pass
        self.ticket.go_back.connect(self._show_list)
        self.ticket.open_signals.connect(self._show_list)
        self.ticket.ticket_created.connect(self.signals.archive_one)

    def show_ticket_open(self) -> bool:
        return self.stack.currentWidget() is self.ticket

    def _open_ticket(self, sig) -> None:
        self.ticket.load(sig)
        self.stack.setCurrentWidget(self.ticket)
        if self.apply_btn is not None:
            self.apply_btn.hide()

    def show_list(self) -> None:
        self._show_list()

    def _show_list(self) -> None:
        self.stack.setCurrentWidget(self.signals)
        if self.apply_btn is not None:
            self.apply_btn.show()
        self.signals.on_show()

    def on_show(self) -> None:
        if self.show_ticket_open():
            self.ticket.on_show()
        else:
            self.signals.on_show()


class Window(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(*WINDOW_SIZE)
        self.setMinimumSize(*WINDOW_MIN)  # resizable; never setFixedSize from page size_request
        icon = ROOT / "myicon.ico"
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))

        util.set_main_window(self)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(False)
        # Screenshots: compact tabs sized to their text, empty space after the last tab.
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tabs.tabBar().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCentralWidget(self.tabs)

        self.maintenance = _prepare(MaintenancePage())
        _restyle_maintenance(self.maintenance)
        self.description = _prepare(DescriptionCopyPage())
        self.signals_pane = SignalsPane(self.apply_to_payout)
        self.game = _prepare(GamePage())
        self.payouts = _prepare(PayoutsPage())
        _restyle_payouts(self.payouts)
        self.divide = _prepare(DivideRefundsPage())
        _restyle_divide(self.divide)
        self.kibana = _prepare(KibanaPage())
        _restyle_kibana(self.kibana)
        self.settings = SettingsLook(on_pat_status=self._set_pat_footer)

        self._areas: dict[QWidget, QScrollArea] = {}
        for page, title in (
            (self.maintenance, "Maintenance"),
            (self.description, "Description Copy"),
            (self.signals_pane, "Signals"),
            (self.game, "Game"),
            (self.payouts, "Payouts"),
            (self.divide, "Divide refunds"),
            (self.kibana, "Kibana"),
            (self.settings, "Settings"),
        ):
            # Settings is laid out compact — skip scroll chrome so it doesn't look scrollable.
            if page is self.settings:
                self._areas[page] = page  # type: ignore[assignment]
                self.tabs.addTab(page, title)
            else:
                area = _scrolled(page)
                self._areas[page] = area
                self.tabs.addTab(area, title)

        self.settings.hide_divide_refunds_changed.connect(self._set_divide_refunds_hidden)
        self._set_divide_refunds_hidden(backend.load_hide_divide_refunds())
        self.payouts.open_divide.connect(lambda: self._goto(self.divide))
        try:
            self.divide.go_back.disconnect()
        except TypeError:
            pass
        self.divide.go_back.connect(lambda: self._goto(self.payouts))

        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.tabBarClicked.connect(self._on_tab_clicked)

        # Same hooks as root main.pyw
        backend.set_ticket_timeout_callback(
            lambda tables: util.run_on_ui(lambda t=list(tables): util.show_jira_timeout_popup(t)))
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self._goto(self.settings))

        self.statusBar().showMessage(_PAT_FOOTER["empty"])
        self._pat_timer = QTimer(self)
        # Match backend PAT status cache (20 minutes), not a 30s poll.
        self._pat_timer.setInterval(int(backend._STATUS_CACHE_TTL_S * 1000))
        self._pat_timer.timeout.connect(self.refresh_pat_footer)
        self._pat_timer.start()
        self.refresh_pat_footer()

        self.signals_pane.signals.start_extension_inbox_poller()
        self._on_tab_changed(self.tabs.currentIndex())

    # ------------------------------------------------------------------ #
    def _set_divide_refunds_hidden(self, hidden: bool) -> None:
        index = self.tabs.indexOf(self._areas[self.divide])
        if index < 0:
            return
        if hidden and self.tabs.currentIndex() == index:
            self.tabs.setCurrentWidget(self._areas[self.payouts])
        self.tabs.setTabVisible(index, not hidden)

    def _goto(self, page: QWidget) -> None:
        host = self._areas[page]
        if page is self.divide and not self.tabs.isTabVisible(self.tabs.indexOf(host)):
            return
        self.tabs.setCurrentWidget(host)

    def _page_at(self, index: int) -> QWidget | None:
        host = self.tabs.widget(index)
        return host.widget() if isinstance(host, QScrollArea) else host

    def _set_pat_footer(self, status: str) -> None:
        self.statusBar().showMessage(_PAT_FOOTER.get(status, _PAT_FOOTER["invalid"]))

    def refresh_pat_footer(self) -> None:
        def done(status: str) -> None:
            self._set_pat_footer(status)

        run_job(lambda: backend.verifyPatStatus(force=False), done,
                lambda _e: done("invalid"))

    def _on_tab_changed(self, index: int) -> None:
        page = self._page_at(index)
        if page is self.signals_pane and not extension_bridge.extension_connected():
            util.warning(
                self, "Signals",
                "Extension missing or not on. Please install/activate it in order to use this function.")
        if page is not None and hasattr(page, "on_show"):
            page.on_show()

    def _on_tab_clicked(self, index: int) -> None:
        """No Back button: clicking the Signals tab while a ticket is open returns to the list."""
        if self._page_at(index) is self.signals_pane and self.signals_pane.show_ticket_open():
            self.signals_pane.show_list()

    def apply_to_payout(self) -> None:
        sig = self.signals_pane.signals._selected_signal()
        if not sig:
            util.warning(self, "Payouts", "Select a signal first.")
            return
        self.payouts.apply_extension_signal(sig)
        self._goto(self.payouts)

    def closeEvent(self, event) -> None:  # noqa: N802
        extension_bridge.stop_bridge_server()
        super().closeEvent(event)


def main() -> int:
    from app_info import UI_SHELL_TABBED

    util.set_active_ui_shell(UI_SHELL_TABBED)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont(theme.FONT_FAMILY, 10))
    apply_skin_palette(app)
    app.setStyleSheet(theme.APP_STYLESHEET + SKIN_STYLESHEET)
    util.init_ui_bus()
    icon = ROOT / "myicon.ico"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    win = Window()
    win.show()
    win.raise_()
    win.activateWindow()
    # Match Classic's launcher/Explorer foreground handoff.
    try:
        import ctypes
        hwnd = ctypes.c_void_p(int(win.winId()))
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        ctypes.windll.user32.BringWindowToTop(hwnd)
    except Exception:  # noqa: BLE001
        pass
    log.info("Tabbed UI shell started")
    code = app.exec()
    if util.consume_restart_flag():
        util.perform_app_restart()
    return code


if __name__ == "__main__":
    # Always dispatch via root main.pyw so preferences.txt "ui_shell" is honored.
    # Launching this file directly used to force Tabbed even when prefs said Classic
    # (and left Settings radios out of sync with the running UI).
    root_main = ROOT / "main.pyw"
    if root_main.is_file():
        os.execv(sys.executable, [sys.executable, str(root_main)])
    sys.exit(main())
