"""Description copy screen: Incident / Shuffle issues / Custom (click a button = copy text)."""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import util  # noqa: E402
from util import Page, SegmentedTabs, bold, button, label, make_header  # noqa: E402

logger = logging.getLogger(__name__)

DESCRIPTION_SIZE = (700, 460)
COPY_FLASH_MS = 500
_COPIED_QSS = (
    "QPushButton#descBtn { background-color: #2d7d2d; }"
    "QPushButton#descBtn:hover { background-color: #236b23; }"
)


CATEGORY1_MESSAGES = {
    "Extra Before Time 3+": "Extra dealt more than 3s before time. Card burned.",
    "Extra Before Time -3": "Extra dealt less than 3s before time. Card re-scanned.",
    "Extra Instead of Hidden": "Extra card dealt instead of scanning hidden card. Extra card used for the game.",
    "Extra Card Different Phase": "Extra card dealt in different phase of game. Card burned.",
    "Extra Previous seat": "Extra card dealt for previous seat. Card burned",
    "Scattered During Shoe Change": "Cards got scattered during shoe change. SSS checked the cards for face-ups.",
    "Game Before Time -3": "Game started less than 3s before time. Card re-scanned.",
    "Game Before Time 3+": "Game started more than 3s before time. Card burned.",
    "Less Boxes": "During initial cards, 1 seat got skipped. SSS replaced cards correctly.",
    "Attempt Hidden Before Time": "HC scanned before time, not exposed.",
    "Hidden Dealt Open": "HC was dealt open, game cancelled from DM",
    "GBT Roulette": "GP made a spin before time without informing MCR. Issue observed through receiving an automatic signal.",
    "Card on Floor": "Card fell during initial cards. Card burned and initial cards re-scanned.",
    "Card on Floor Baccarat": "Card fell during initial cards. SSS picked up card and placed it correctly and instructed to continue.",
    "Card on Floor While Cleaning Table": "Card fell while cleaning the table. SSS picked up the card and placed it in the holder.",
    "Extra Game After CC": "One extra round dealt after CC came out of the shoe.",
    "Dealers Hand Skipped": "During initial cards, dealers seat got skipped. SSS replaced cards correctly.",
    "WA for Cleaning Table": "WA for cleaning the table before receiving instructions.",
    "DM Inaccuracy": "GP did not start the shuffle while waiting for dealer change causing 8 minutes downtime. Issue found due to Game Stalled signal. ",
    "Game Accident Login": "GP forgot to log in and the previous dealer was kicked out from the system when they logged in on a different table. Cards rescanned and game resolved correctly.",
}

CATEGORY2_MESSAGES = {
    "Card Flipped Last Tower": "Card flipped during the last tower. 3rd tower re-shuffle followed.",
    "1 Tower": "Only 1 tower was shuffled. Issue found due to unshuffled shoe signal. Games affected from:",
    "2 Towers": "Only 2 towers were shuffled. Issue found due to bad shuffle signal. Games affected from:",
    "4 Towers": "4 towers were shuffled. Issue found due to bad shuffle signal. Games affected from:",
    "CC Limit": "CC was placed incorrectly exceeding limit. 252 Cards played.",
    "No Strips": "Strips were not performed in the 3rd tower. Full re-shuffle followed.",
    "Scattered During Shuffle": "Cards scattered during shuffle. Full re-shuffle followed.",
    "Scattered After Shuffle": "Cards scattered after the tower was dropped, a full re-shuffle followed.",
    "Incorrect CC position": "CC placed as blackjack on baccarat table.",
    "Incorrect sequence": "Shuffle was done in incorrect sequence, full re-shuffle followed.",
    "Extra shuffle": "Cards exposed during the extra shuffle. A full re-shuffle followed",
}

CUSTOM_LIMIT = 24


def _custom_path() -> Path:
    base = os.environ.get("TICKET_FACTORY_DIR", str(Path.home() / "Documents" / "factory"))
    return Path(base) / "custom_descriptions.json"


def load_custom_messages(parent=None):
    """Return list of {"name","description"}; None when the file is broken (error shown)."""
    path = _custom_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Expected a list of custom descriptions")
        if any(not isinstance(i, dict) or not isinstance(i.get("name"), str)
               or not isinstance(i.get("description"), str) for i in data):
            raise ValueError("Invalid custom description")
        return data
    except (OSError, ValueError) as exc:
        util.error(parent, "Custom descriptions", f"Could not load custom descriptions: {exc}")
        return None


def save_custom_messages(messages, parent=None) -> bool:
    path = _custom_path()
    tmp = path.with_suffix(".json.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(messages, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError as exc:
        util.error(parent, "Custom descriptions", f"Could not save custom descriptions: {exc}")
        return False


def _desc_font() -> QFont:
    # CTk: font=("Arial", 11, "bold") — size is pixels. Qt Bold≈CTk at 11px; 11pt was far too heavy.
    f = QFont("Arial")
    f.setPixelSize(11)
    f.setWeight(QFont.Weight.DemiBold)
    return f


def _copy_button(text: str, message: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("descBtn")
    btn.setFont(_desc_font())
    # CTkButton default height=28; QSS height 26 + 1px border×2 ≈ 28. Don't let the grid stretch them.
    btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setToolTip(message)
    btn.clicked.connect(lambda _c=False, m=message, b=btn: _copy(m, b))
    return btn


def _copy(message: str, btn: QPushButton) -> None:
    util.copy_to_clipboard(message)
    btn.setStyleSheet(_COPIED_QSS)

    def restore():
        try:
            btn.setStyleSheet("")
        except RuntimeError:  # button already deleted (custom tab re-render)
            pass

    QTimer.singleShot(COPY_FLASH_MS, restore)


class _ChoiceCell(QWidget):
    """Choice button; in garbage mode a little red × sits on the top-right corner."""

    def __init__(self, name: str, description: str, on_delete=None):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._btn = _copy_button(name, description)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._btn)
        self._x = None
        if on_delete is not None:
            self._x = QPushButton("×", self)
            self._x.setObjectName("deleteX")
            self._x.setFixedSize(18, 18)
            self._x.setCursor(Qt.CursorShape.PointingHandCursor)
            self._x.setToolTip("Delete")
            self._x.clicked.connect(lambda _c=False: on_delete())
            self._place_x()

    def _place_x(self) -> None:
        if self._x is None:
            return
        # Overlap the top-right corner of the choice (not a separate side column)
        self._x.move(max(0, self.width() - self._x.width() + 3), -3)
        self._x.raise_()
        self._x.show()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._place_x()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._place_x()


def _messages_grid(messages: dict, columns: int = 3) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
    body = QWidget()
    body.setStyleSheet("background: transparent;")
    grid = QGridLayout(body)
    # CTk: padx=5, pady=5 → 10px gap between neighbouring buttons
    grid.setContentsMargins(5, 5, 5, 5)
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(10)
    for i in range(columns):
        grid.setColumnStretch(i, 1)
    row = col = 0
    for key, message in messages.items():
        grid.addWidget(_copy_button(key, message), row, col)
        col += 1
        if col >= columns:
            col, row = 0, row + 1
    grid.setRowStretch(row + 1, 1)
    scroll.setWidget(body)
    return scroll


class AddCustomDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Add custom description")
        self.resize(420, 300)
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(15, 12, 15, 12)
        lay.addWidget(label("Name"))
        self.name = QLineEdit()
        lay.addWidget(self.name)
        lay.addSpacing(8)
        lay.addWidget(label("Description"))
        self.desc = QPlainTextEdit()
        lay.addWidget(self.desc, 1)
        lay.addSpacing(8)
        lay.addWidget(button("Add", self._accept, width=100), 0, Qt.AlignmentFlag.AlignHCenter)
        self.name.setFocus()

    def _accept(self) -> None:
        if not self.name.text().strip() or not self.desc.toPlainText().strip():
            util.error(self, "Custom descriptions", "Enter a name and description.")
            return
        self.accept()

    def values(self) -> tuple[str, str]:
        return self.name.text().strip(), self.desc.toPlainText().strip()


class CustomTab(QWidget):
    def __init__(self):
        super().__init__()
        self._deleting = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.messages = load_custom_messages(self)
        if self.messages is None:
            lay.addWidget(label("Custom descriptions could not be loaded."), 0, Qt.AlignmentFlag.AlignCenter)
            return
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(5, 5, 5, 5)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(10)
        for c in range(3):
            self.grid.setColumnStretch(c, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.grid_host)
        lay.addWidget(scroll, 1)

        controls = QHBoxLayout()
        controls.addStretch(1)
        self.delete_btn = QPushButton("🗑")
        self.delete_btn.setFixedWidth(38)
        self.delete_btn.setObjectName("descBtn")
        self.delete_btn.setFont(_desc_font())
        self.delete_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.delete_btn.clicked.connect(self._toggle_delete)
        controls.addWidget(self.delete_btn)
        lay.addLayout(controls)
        self.render()

    def _toggle_delete(self) -> None:
        if self.messages:
            self._deleting = not self._deleting
            self.render()

    def _remove(self, index: int) -> None:
        updated = self.messages[:index] + self.messages[index + 1:]
        if save_custom_messages(updated, self):
            self.messages[:] = updated
            if not self.messages:
                self._deleting = False
            self.render()

    def _add(self) -> None:
        if len(self.messages) >= CUSTOM_LIMIT:
            return
        dlg = AddCustomDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name, desc = dlg.values()
        if len(self.messages) >= CUSTOM_LIMIT:
            util.error(self, "Custom descriptions", f"You can add up to {CUSTOM_LIMIT} custom descriptions.")
            return
        updated = self.messages + [{"name": name, "description": desc}]
        if save_custom_messages(updated, self):
            self.messages[:] = updated
            self.render()

    def render(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        # Drop stretch left over from earlier layouts — otherwise gaps grow as you add.
        for r in range(max(self.grid.rowCount(), 8)):
            self.grid.setRowStretch(r, 0)
        for c in range(3):
            self.grid.setColumnStretch(c, 1)
        self.delete_btn.setStyleSheet(
            "QPushButton#descBtn { background-color: #9b3333; }" if self._deleting else "")
        for index, item in enumerate(self.messages):
            on_del = (lambda i=index: self._remove(i)) if self._deleting else None
            self.grid.addWidget(
                _ChoiceCell(item["name"], item["description"], on_del),
                index // 3, index % 3,
            )
        show_plus = len(self.messages) < CUSTOM_LIMIT and not self._deleting
        if show_plus:
            index = len(self.messages)
            plus = QPushButton("+")
            plus.setObjectName("descBtn")
            plus.setFont(_desc_font())
            plus.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            plus.setCursor(Qt.CursorShape.PointingHandCursor)
            plus.clicked.connect(self._add)
            self.grid.addWidget(plus, index // 3, index % 3)
        cells = len(self.messages) + (1 if show_plus else 0)
        last_row = (cells - 1) // 3 if cells else 0
        self.grid.setRowStretch(last_row + 1, 1)


class DescriptionCopyPage(Page):
    def __init__(self):
        super().__init__(DESCRIPTION_SIZE)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.addWidget(make_header("Description copy", button("Back", self.go_back.emit, width=80)))
        # CTk description tabview has no border_width (unlike Maintenance)
        self.tabs = SegmentedTabs(bordered=False)
        self.tabs.addTab(_messages_grid(CATEGORY1_MESSAGES), "Incident")
        self.tabs.addTab(_messages_grid(CATEGORY2_MESSAGES), "Shuffle issues")
        self.custom_tab = CustomTab()
        self.tabs.addTab(self.custom_tab, "Custom")
        outer.addWidget(self.tabs, 1)
