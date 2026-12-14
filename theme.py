"""Dark "CustomTkinter-like" theme for the PyQt6 port of Ticket Factory."""

from __future__ import annotations

# ------------------ palette (match CTk dark-blue theme) ------------------ #
# CTk: window gray14, frame gray17, nested/top frame gray20, lists gray25, border gray30
BG = "#242424"          # gray14
SURFACE = "#2b2b2b"     # gray17 — CTkFrame / CTkTabview body
NESTED = "#333333"      # gray20 — nested panes / tabview when parent is a frame
CARD = "#404040"        # gray25 — Selected Tables / list frames
PANE_BORDER = "#4c4c4c"  # gray30
# accent / accent_hover / soft hover / text-on-accent (yellow uses black text)
CLASSIC_ACCENT_PRESETS = {
    "blue": ("#2f7eb8", "#246492", "#1b4d70", "#ffffff"),
    "yellow": ("#e0b800", "#c29e00", "#9a7e00", "#111111"),
    "green": ("#3a9e55", "#2e7e44", "#235f34", "#ffffff"),
    "pink": ("#d45a9a", "#b0487e", "#883760", "#ffffff"),
    "red": ("#d44545", "#b03838", "#8a2b2b", "#ffffff"),
}
ACCENT = CLASSIC_ACCENT_PRESETS["blue"][0]
ACCENT_HOVER = CLASSIC_ACCENT_PRESETS["blue"][1]
ACCENT_SOFT = CLASSIC_ACCENT_PRESETS["blue"][2]
ACCENT_TEXT = CLASSIC_ACCENT_PRESETS["blue"][3]
ENTRY_BG = "#343638"
ENTRY_BORDER = "#565b5e"
TEXT = "#dce4ee"        # CTk default text_color (not pure white)
GRAY_BTN = "#595959"
GRAY_BTN_HOVER = "#6b6b6b"
MUTED_TEXT = "#9a9a9a"
DANGER = "#9b3333"
DANGER_HOVER = "#b74242"

PAT_EMPTY = "#c0392b"
PAT_EMPTY_HOVER = "#a93226"
PAT_OK = "#2d7d2d"
PAT_OK_HOVER = "#236b23"
PAT_WARN = "#d35400"
PAT_WARN_HOVER = "#b84700"

OK_TEXT = "#3dd068"
ERR_TEXT = "#ff6b6b"
WARN_TEXT = "orange"

FONT_FAMILY = "Segoe UI"

# Height/font scale only (width stays CTk px). 1.0 = exact CTk px now that QSS no longer clamps height.
UI_SCALE = 1.0


def u(px: int) -> int:
    """Scale a CTk pixel size to the matching Qt size."""
    return max(1, int(round(px * UI_SCALE)))

def _make_assets(glyph_color: str = "#ffffff") -> dict:
    """Draw the combo-box arrow and checkbox tick into temp PNGs (QSS needs image files)."""
    import tempfile
    from pathlib import Path

    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

    out: dict = {"arrow": "none", "check": "none"}
    try:
        folder = Path(tempfile.gettempdir()) / "ticketfactory_pyqt6"
        folder.mkdir(parents=True, exist_ok=True)
        # Separate files per glyph color so yellow (black) and others (white) don't clash.
        tag = "blk" if str(glyph_color).lower() in {"#111111", "#000000", "black"} else "wht"

        img = QImage(12, 12, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(glyph_color))
        p.drawPolygon(QPolygonF([QPointF(2, 4), QPointF(10, 4), QPointF(6, 9)]))
        p.end()
        arrow = folder / f"arrow_down_{tag}.png"
        img.save(str(arrow))

        img = QImage(12, 12, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(glyph_color))
        pen.setWidthF(1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline(QPolygonF([QPointF(2.5, 6.5), QPointF(5, 9), QPointF(9.5, 3)]))
        p.end()
        check = folder / f"check_{tag}.png"
        img.save(str(check))

        out["arrow"] = f'url("{arrow.as_posix()}")'
        out["check"] = f'url("{check.as_posix()}")'
    except Exception:  # noqa: BLE001
        pass
    return out


_ASSETS = _make_assets()


def _build_app_stylesheet() -> str:
    return f"""
* {{
    font-family: "{FONT_FAMILY}";
    font-size: 10pt;
    color: {TEXT};
}}
QMainWindow, QDialog {{ background-color: {BG}; }}
QWidget#page {{ background-color: {BG}; }}
QToolTip {{
    background-color: {SURFACE}; color: {TEXT}; border: 1px solid {ENTRY_BORDER};
}}

/* ---------- labels (CTkFont size=N ≈ N px, not pt) ---------- */
QLabel {{ background: transparent; color: {TEXT}; }}
QLabel#appTitle {{ font-size: 22px; font-weight: bold; }}
QLabel#pageTitle {{ font-size: 20px; font-weight: 600; }}
QLabel#bold {{ font-weight: 600; }}
QLabel#muted {{ color: {MUTED_TEXT}; font-size: 12px; }}
QLabel#small {{ font-size: 12px; }}
QLabel#warn {{ color: {WARN_TEXT}; font-size: 12px; }}
QLabel#ok {{ color: {OK_TEXT}; }}
QLabel#err {{ color: {ERR_TEXT}; }}

/* ---------- buttons ----------
   Height is set in code (RoundedButton + theme.u). Do NOT put height/min-height/max-height
   here — QSS height clamps win over setFixedHeight and only roundness appeared to change. */
QPushButton {{
    background-color: {ACCENT}; color: {ACCENT_TEXT}; border: none; border-radius: 0px;
    padding: 0px; font-size: 13px; font-weight: 400;
}}
QPushButton:hover {{ background-color: {ACCENT_HOVER}; }}
QPushButton:pressed {{ background-color: {ACCENT_HOVER}; }}
QPushButton:disabled {{ background-color: #4a4a4a; color: #8c8c8c; }}
QPushButton#big, QPushButton#bigTall, QPushButton#menuBtn, QPushButton#pill,
QPushButton#secondary, QPushButton#offline, QPushButton#menuAction, QPushButton#danger,
QPushButton#refresh {{
    background-color: transparent; border: none; padding: 0px;
}}
QPushButton#menuBtn, QPushButton#offline {{ font-weight: 700; }}
QPushButton#deleteX {{
    background-color: {DANGER}; color: #ffffff; border: none; border-radius: 3px;
    font-family: Arial; font-size: 11pt; font-weight: bold; padding: 0px;
    min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px;
}}
QPushButton#deleteX:hover {{ background-color: {DANGER_HOVER}; color: #ffffff; }}
QPushButton#refresh {{
    min-width: 32px; max-width: 32px;
}}
/* CTk: font=("Arial", 11, "bold") — CTk sizes are pixels, not points */
QPushButton#descBtn {{
    background-color: #2e2e2e; border: 1px solid #555555; border-radius: 6px; color: #ffffff;
    font-family: Arial; font-size: 11px; font-weight: 600;
    padding: 0px 8px; min-height: 26px; max-height: 26px; height: 26px;
}}
QPushButton#descBtn:hover {{ background-color: #04d9ff; color: #111111; }}
QPushButton#cardBtn {{
    background-color: #4d4d4d; border: none; border-radius: 8px;
    padding: 0px; font-weight: bold;
}}
QPushButton#cardBtn:hover {{ background-color: #666666; }}
QPushButton#cardBtn[on="true"] {{ background-color: {ACCENT}; color: {ACCENT_TEXT}; }}
QPushButton#cardBtn[on="true"]:hover {{ background-color: {ACCENT_HOVER}; color: {ACCENT_TEXT}; }}

/* ---------- segmented button (CTk gray29 track) ---------- */
QFrame#segmented, QFrame#tabSegmented {{
    background-color: #4a4a4a; border: none; border-radius: 6px;
}}
QPushButton#segBtn, QPushButton#segBtnLarge {{
    background-color: transparent; border: none; border-radius: 5px;
    padding: 2px 4px; font-size: 13px; font-weight: 600; color: {TEXT};
}}
QPushButton#segBtnLarge {{ font-size: 14px; font-weight: 600; }}
QPushButton#segBtn:hover, QPushButton#segBtnLarge:hover {{ background-color: {ACCENT_SOFT}; }}
QPushButton#segBtn:checked, QPushButton#segBtnLarge:checked {{
    background-color: {ACCENT}; color: {ACCENT_TEXT};
}}

/* Scalable BJ Cards Blue / Red — color matches the side, not the app accent */
QFrame#cardsColorToggle {{
    background-color: #4a4a4a; border: none; border-radius: 6px;
}}
QPushButton#cardsBlue, QPushButton#cardsRed {{
    background-color: transparent; border: none; border-radius: 5px;
    padding: 4px 14px; font-size: 13px; font-weight: 600; color: {TEXT};
}}
QPushButton#cardsBlue:hover {{ background-color: rgba(47, 111, 237, 0.25); }}
QPushButton#cardsRed:hover {{ background-color: rgba(198, 40, 40, 0.25); }}
QPushButton#cardsBlue:checked {{ background-color: #2f6fed; color: #ffffff; }}
QPushButton#cardsRed:checked {{ background-color: #c62828; color: #ffffff; }}

/* ---------- inputs ---------- */
QLineEdit, QPlainTextEdit, QTextEdit {{
    background-color: {ENTRY_BG}; border: 2px solid {ENTRY_BORDER}; border-radius: 6px;
    padding: 4px 6px; color: {TEXT}; selection-background-color: {ACCENT};
}}
QLineEdit:disabled, QLineEdit:read-only {{ color: #9a9a9a; background-color: #2f3133; }}
/* Image file list — no framed box, just a scroll area on the page bg */
QScrollArea#imageList {{
    background: transparent; border: none;
}}
QScrollArea#imageList > QWidget > QWidget {{ background: transparent; }}
QWidget#imageListBody {{ background: transparent; }}
QPushButton#imageRemove {{
    background-color: {DANGER}; color: #ffffff; border: none; border-radius: 4px;
    padding: 0px; font-size: 11px; font-weight: 700;
}}
QPushButton#imageRemove:hover {{ background-color: {DANGER_HOVER}; }}
QComboBox {{
    background-color: {ACCENT}; border: none; border-radius: 6px; padding: 5px 10px;
    color: {ACCENT_TEXT}; min-height: 28px;
}}
QComboBox:hover {{ background-color: {ACCENT_HOVER}; }}
QComboBox::drop-down {{ border: none; width: 22px; background: transparent; }}
QComboBox::down-arrow {{ image: {_ASSETS["arrow"]}; width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background-color: {NESTED}; color: {TEXT}; border: 1px solid {ENTRY_BORDER};
    selection-background-color: {ACCENT}; selection-color: {ACCENT_TEXT}; outline: none;
}}
QComboBox#entryCombo {{
    background-color: {ENTRY_BG}; border: 1px solid {ENTRY_BORDER}; padding: 1px 4px;
    color: {TEXT}; min-height: 0px; border-radius: 4px;
}}
QComboBox#entryCombo:hover {{ background-color: {ENTRY_BG}; border: 1px solid {ACCENT}; }}
/* Main-menu UTC picker — CTkComboBox width=78 height=24 */
QComboBox#shiftCombo {{
    background-color: {ENTRY_BG}; border: 1px solid {ENTRY_BORDER}; border-radius: 4px;
    padding: 0px 4px; color: {TEXT}; font-size: 12px; min-height: 0px; max-height: 24px;
}}
QComboBox#shiftCombo[warn="true"] {{ color: orange; }}
QComboBox#shiftCombo:hover {{ border: 1px solid {ACCENT}; }}
QComboBox#shiftCombo::drop-down {{ border: none; width: 16px; }}
QComboBox#shiftCombo::down-arrow {{ width: 10px; height: 10px; }}

QListWidget {{
    background-color: {CARD}; border: none; border-radius: 6px; outline: none; padding: 2px;
    color: {TEXT};
}}
QListWidget#tableList {{
    background-color: transparent; border: none; border-radius: 0; outline: none;
}}
QListWidget::item {{ padding: 2px 4px; }}
QListWidget::item:selected {{ background-color: {ACCENT}; color: {ACCENT_TEXT}; }}
QTreeWidget#signals, QTreeWidget#archive {{
    background-color: {CARD}; border: none; border-radius: 6px; outline: none; padding: 2px;
    alternate-background-color: {CARD}; color: {TEXT};
}}
QTreeWidget#signals::item, QTreeWidget#archive::item {{ height: 26px; }}
QTreeWidget#signals::item:selected, QTreeWidget#archive::item:selected {{
    background-color: {ACCENT}; color: {ACCENT_TEXT};
}}
QPushButton#dayAction {{
    background-color: {GRAY_BTN}; color: {TEXT}; border: none; border-radius: 4px;
    font-size: 11px; font-weight: 600; padding: 0px 6px;
}}
QPushButton#dayAction:hover {{ background-color: {GRAY_BTN_HOVER}; }}
QPushButton#unarchiveAction {{
    background-color: {ACCENT}; color: {ACCENT_TEXT}; border: none; border-radius: 4px;
    font-size: 11px; font-weight: 600; padding: 0px 6px;
}}
QPushButton#unarchiveAction:hover {{ background-color: {ACCENT_HOVER}; }}
QPushButton#signalRemove {{
    background-color: transparent; color: #cccccc; border: none; padding: 0px;
    font-size: 14px; font-weight: 700;
}}
QPushButton#signalRemove:hover {{ background-color: transparent; color: #ffffff; }}
QPushButton#rowAction {{
    background-color: {GRAY_BTN}; color: {TEXT}; border: none; border-radius: 3px;
    font-size: 12px; font-weight: 700; padding: 0px;
    min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
}}
QPushButton#rowAction:hover {{ background-color: {GRAY_BTN_HOVER}; }}

/* ---------- check / radio ---------- */
QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{
    width: 14px; height: 14px; border-radius: 5px; border: 2px solid #949a9f; background: transparent;
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT}; border: 2px solid {ACCENT}; image: {_ASSETS["check"]};
}}
QCheckBox::indicator:disabled {{ border: 2px solid #5a5a5a; }}
QRadioButton::indicator {{
    width: 12px; height: 12px; border-radius: 8px; border: 2px solid #949a9f; background: transparent;
}}
QRadioButton::indicator:checked {{
    width: 6px; height: 6px; border: 5px solid {ACCENT}; background-color: {BG}; border-radius: 8px;
}}

/* ---------- frames / cards ---------- */
QFrame#card {{ background-color: {NESTED}; border-radius: 6px; border: 1px solid {PANE_BORDER}; }}
QFrame#popup {{ background-color: {NESTED}; border-radius: 8px; border: 1px solid {PANE_BORDER}; }}
/* CTk gray25 list host (Selected Tables) — lighter than the tabview pane */
QFrame#listPane {{
    background-color: {CARD}; border: none; border-radius: 6px;
}}
/* CTkTabview: gray17 body + gray30 1px border, corner_radius 6 */
QFrame#tabview {{
    background-color: {SURFACE};
    border: 1px solid {PANE_BORDER};
    border-radius: 6px;
}}
/* Description copy: CTkTabview default border_width=0 but body is still gray17 */
QFrame#tabviewFlat {{
    background-color: {SURFACE};
    border: none;
    border-radius: 6px;
}}
QFrame#dropZone {{
    background-color: {CARD}; border: 1px solid #666666; border-radius: 8px;
}}
QFrame#dropZone:hover {{ border: 1px solid {ACCENT}; }}
QFrame#dropZone QLabel {{ color: {MUTED_TEXT}; font-size: 9pt; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* ---------- tab pages (SegmentedTabs host stays transparent; pane is #tabview) ---------- */
QWidget#tabPage {{ background-color: transparent; }}

/* ---------- progress ---------- */
QProgressBar {{
    background-color: #4a4a4a; border: none; border-radius: 4px; max-height: 8px; min-height: 8px;
}}
QProgressBar::chunk {{ background-color: {ACCENT}; border-radius: 4px; }}

/* ---------- scrollbars ---------- */
QScrollBar:vertical {{ background: {BG}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #555555; border-radius: 5px; min-height: 24px; margin: 1px; }}
QScrollBar::handle:vertical:hover {{ background: {ACCENT}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: {BG}; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #555555; border-radius: 5px; min-width: 24px; margin: 1px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

QMessageBox {{ background-color: {SURFACE}; }}
QMenu {{ background-color: {SURFACE}; border: 1px solid {ENTRY_BORDER}; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background-color: {ACCENT}; color: {ACCENT_TEXT}; }}
"""


APP_STYLESHEET = _build_app_stylesheet()


def apply_classic_accent(name: str) -> str:
    """Set Classic accent colors and rebuild ``APP_STYLESHEET``. Returns the key used."""
    global ACCENT, ACCENT_HOVER, ACCENT_SOFT, ACCENT_TEXT, APP_STYLESHEET, _ASSETS

    key = str(name or "").strip().lower()
    if key not in CLASSIC_ACCENT_PRESETS:
        key = "blue"
    ACCENT, ACCENT_HOVER, ACCENT_SOFT, ACCENT_TEXT = CLASSIC_ACCENT_PRESETS[key]
    _ASSETS = _make_assets(ACCENT_TEXT)
    APP_STYLESHEET = _build_app_stylesheet()
    return key


def set_pat_button_status(button, status: str) -> None:
    """Color the PAT button: empty = red, ok = green, anything else = orange."""
    if status == "empty":
        bg, hover = PAT_EMPTY, PAT_EMPTY_HOVER
    elif status == "ok":
        bg, hover = PAT_OK, PAT_OK_HOVER
    else:
        bg, hover = PAT_WARN, PAT_WARN_HOVER
    if hasattr(button, "set_chrome"):
        button.set_chrome(radius=6, bg=bg, hover=hover)
    else:
        button.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; color: #ffffff; border: none;"
            f" border-radius: 6px; padding: 6px 14px; }}"
            f"QPushButton:hover {{ background-color: {hover}; }}"
        )
    button.setProperty("patStatus", status)


def apply_dark_palette(app) -> None:
    """Fusion + dark palette so native popups (QMessageBox, QFileDialog) match."""
    from PyQt6.QtGui import QColor, QPalette

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(ENTRY_BG))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(NESTED))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(ACCENT_TEXT))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(ACCENT_TEXT))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8c8c8c"))
    app.setPalette(pal)
