from __future__ import annotations

import sys
from pathlib import Path

try:
    import pyi_splash
except ImportError:
    pyi_splash = None


def splash_text(msg: str) -> None:
    if pyi_splash:
        try:
            pyi_splash.update_text(msg)
        except Exception:  # noqa: BLE001  (splash may already be closed)
            pass


sys.path.insert(0, str(Path(__file__).resolve().parent))

splash_text("Starting logger...")
import logger  # noqa: E402,F401
import logging  # noqa: E402

splash_text("Loading Qt...")
from PyQt6.QtCore import Qt, QTimer  # noqa: E402
from PyQt6.QtGui import QAction, QFont, QIcon, QKeySequence, QShortcut  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

splash_text("Loading backend...")
import backend  # noqa: E402

splash_text("Connecting extension bridge...")
import extension_bridge  # noqa: E402

splash_text("Loading interface modules...")
import theme  # noqa: E402
import util  # noqa: E402
from util import Page, button, label  # noqa: E402

log = logging.getLogger(__name__)

from app_info import CREDITS, VERSION  # noqa: E402

# Filled by ``_import_classic_pages`` before the Classic shell builds its window.
# Must NOT import these at module load — Tabbed patches ``util.button`` first.
DescriptionCopyPage = None  # type: ignore[misc,assignment]
DivideRefundsPage = None  # type: ignore[misc,assignment]
GamePage = None  # type: ignore[misc,assignment]
KibanaPage = None  # type: ignore[misc,assignment]
LocationsPanel = None  # type: ignore[misc,assignment]
MaintenancePage = None  # type: ignore[misc,assignment]
PatDialog = None  # type: ignore[misc,assignment]
PayoutsPage = None  # type: ignore[misc,assignment]
SettingsPage = None  # type: ignore[misc,assignment]
SignalsPage = None  # type: ignore[misc,assignment]
TicketDialog = None  # type: ignore[misc,assignment]

_PAGE_MODULES = (
    "description_copy",
    "game",
    "kibana_view",
    "maintenance",
    "payouts",
    "settings",
    "signals",
    "fusion_shell",
)


def _import_classic_pages() -> None:
    """Import live pages with the Classic ``util.button`` binding."""
    global DescriptionCopyPage, DivideRefundsPage, GamePage, KibanaPage
    global LocationsPanel, MaintenancePage, PatDialog, PayoutsPage
    global SettingsPage, SignalsPage, TicketDialog

    from description_copy import DescriptionCopyPage as _DescriptionCopyPage
    from game import GamePage as _GamePage
    from kibana_view import KibanaPage as _KibanaPage
    from maintenance import MaintenancePage as _MaintenancePage
    from payouts import DivideRefundsPage as _DivideRefundsPage, PayoutsPage as _PayoutsPage
    from settings import LocationsPanel as _LocationsPanel, PatDialog as _PatDialog, SettingsPage as _SettingsPage
    from signals import SignalsPage as _SignalsPage, TicketDialog as _TicketDialog

    DescriptionCopyPage = _DescriptionCopyPage
    GamePage = _GamePage
    KibanaPage = _KibanaPage
    MaintenancePage = _MaintenancePage
    DivideRefundsPage = _DivideRefundsPage
    PayoutsPage = _PayoutsPage
    LocationsPanel = _LocationsPanel
    PatDialog = _PatDialog
    SettingsPage = _SettingsPage
    SignalsPage = _SignalsPage
    TicketDialog = _TicketDialog


def _drop_page_modules() -> None:
    """Forget page modules so Tabbed can re-import them after patching ``util.button``."""
    for name in _PAGE_MODULES:
        sys.modules.pop(name, None)

MENU_SIZE = (400, 550)
MENU_FETCH_EXTRA_H = 90


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


# ====================================================================== #
#                                  MENU                                  #
# ====================================================================== #
class MenuPage(Page):
    """Main menu (matches the CTk layout: title, PAT, modules, shift row, locations, credits)."""

    def __init__(self):
        super().__init__(MENU_SIZE)
        self.open_pat = lambda: None
        self.open_settings = lambda: None
        self._shift_updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- content ----
        content = QVBoxLayout()
        content.setSpacing(0)
        # CTk: menu_title.pack(pady=(36, 10))
        content.addSpacing(36)
        title = label("Ticket Factory", "appTitle", align=Qt.AlignmentFlag.AlignCenter)
        content.addWidget(title)
        content.addSpacing(10)

        self.pat_btn = button("PAT", lambda: self.open_pat(), width=88, height=28)
        self.pat_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.pat_btn.customContextMenuRequested.connect(self._pat_menu)
        content.addWidget(self.pat_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        content.addSpacing(14)

        content.addWidget(label("Choose a module:", align=Qt.AlignmentFlag.AlignCenter))
        content.addSpacing(6)

        # CTk _MENU_BTN: 180×36, font 14 bold; pack pady=6 → ~12px between buttons
        self.payouts_btn = button("Payouts", None, "menuBtn", 180, 36)
        self.maint_btn = button("Maintenance", None, "menuBtn", 180, 36)
        content.addWidget(self.payouts_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        content.addSpacing(12)
        content.addWidget(self.maint_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        content.addSpacing(12)

        row1 = QHBoxLayout()
        row1.setSpacing(0)
        row1.addStretch(1)
        self.signals_btn = button("Signals", None, "menuBtn", 86, 36)
        self.game_btn = button("Game", None, "menuBtn", 86, 36)
        row1.addWidget(self.signals_btn)
        row1.addSpacing(8)
        row1.addWidget(self.game_btn)
        row1.addStretch(1)
        content.addLayout(row1)
        content.addSpacing(12)

        self.desc_btn = button("Description copy", None, "menuBtn", 180, 36)
        content.addWidget(self.desc_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        content.addSpacing(12)
        self.kibana_btn = button("Kibana", None, "menuBtn", 180, 36)
        content.addWidget(self.kibana_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        content.addSpacing(50)
        root.addLayout(content, 0)

        # ---- location bar (CTk: padx=20, compact shift combo 78×24) ----
        bar = QVBoxLayout()
        bar.setContentsMargins(20, 0, 20, 0)
        bar.setSpacing(2)
        shift_row = QHBoxLayout()
        shift_row.setSpacing(4)
        self.shift_label = label("Shift date: —", "small")
        self.shift_combo = QComboBox()
        self.shift_combo.setObjectName("shiftCombo")
        self.shift_combo.setEditable(False)
        self.shift_combo.addItems(backend.shift_utc_offset_options())
        self.shift_combo.setFixedSize(78, 24)
        self.shift_combo.activated.connect(
            lambda _i: self._on_shift_tz_selected(self.shift_combo.currentText()))
        shift_row.addWidget(self.shift_label)
        shift_row.addWidget(self.shift_combo)
        shift_row.addStretch(1)
        bar.addLayout(shift_row)

        self.locations = LocationsPanel(wrap=350, show_settings=True)
        self.locations.settings_requested.connect(lambda: self.open_settings())
        bar.addWidget(self.locations)
        root.addLayout(bar)

        # ---- footer ----
        footer = QVBoxLayout()
        footer.setContentsMargins(0, 4, 0, 4)
        footer.setSpacing(0)
        for text in (CREDITS, VERSION):
            lb = label(text, align=Qt.AlignmentFlag.AlignCenter)
            lb.setStyleSheet("color: #949494; font-size: 8pt;")
            footer.addWidget(lb)
        root.addLayout(footer)

        backend.register_shift_ui_refresh(lambda: util.run_on_ui(self.refresh_shift_label))
        self.refresh_shift_label()
        self.refresh_signals_button()

    # ---------------- PAT ---------------- #
    def _pat_menu(self, pos) -> None:
        menu = QMenu(self)
        act = QAction("Settings…", self)
        act.triggered.connect(lambda: self.open_settings())
        menu.addAction(act)
        menu.exec(self.pat_btn.mapToGlobal(pos))

    def update_pat_button(self) -> None:
        """Red = empty, green = Jira /myself 200, orange = stored but not verified."""
        util.run_job(
            backend.verifyPatStatus,
            lambda s: theme.set_pat_button_status(self.pat_btn, s),
            lambda _e: theme.set_pat_button_status(self.pat_btn, "invalid"),
        )

    # ---------------- shift ---------------- #
    def _on_shift_tz_selected(self, choice: str) -> None:
        if self._shift_updating:
            return
        raw = (choice or "").strip()
        if raw.lower() in ("auto", "pc time") or not raw:
            backend.save_shift_timezone(None)
        elif not backend.save_shift_timezone(raw):
            util.error(self, "Timezone", "Pick a value like UTC, UTC+1, or UTC-5.")
            self.refresh_shift_label()
            return
        self.refresh_shift_label()

    def refresh_shift_label(self) -> None:
        orange = "color: orange; font-size: 12px;"
        normal = "font-size: 12px;"
        try:
            backend.reset_local_timezone_cache()
            info = backend.get_shift_display()
            self.shift_label.setText(f"Local Time: {info['date']} ({info['name']}) ·")
            saved = backend.load_shift_timezone()
            combo_val = saved if saved else "PC time"
            if self.shift_combo.currentText() != combo_val:
                self._shift_updating = True
                try:
                    self.shift_combo.setCurrentText(combo_val)
                finally:
                    self._shift_updating = False
            style = orange if info.get("using_utc_fallback") else normal
            self.shift_label.setStyleSheet(style)
            self.shift_combo.setProperty("warn", bool(info.get("using_utc_fallback")))
            _repolish(self.shift_combo)
        except Exception:  # noqa: BLE001
            self.shift_label.setText("Shift date: —")
            self.shift_label.setStyleSheet(orange)
            self.shift_combo.setProperty("warn", True)
            _repolish(self.shift_combo)

    # ---------------- signals button ---------------- #
    def refresh_signals_button(self) -> None:
        """Gray out Signals when the TFA extension is not connected (still clickable → popup)."""
        connected = extension_bridge.extension_connected()
        name = "menuBtn" if connected else "offline"
        if self.signals_btn.objectName() != name:
            self.signals_btn.setObjectName(name)
            if hasattr(self.signals_btn, "set_chrome"):
                if connected:
                    self.signals_btn.set_chrome(bg=theme.ACCENT, hover=theme.ACCENT_HOVER,
                                                text=theme.ACCENT_TEXT)
                else:
                    self.signals_btn.set_chrome(bg="#4d4d4d", hover="#5c5c5c",
                                                text="#9a9a9a", disabled_text="#9a9a9a")
            _repolish(self.signals_btn)

    # ---------------- lifecycle ---------------- #
    def on_show(self) -> None:
        self.size_request.emit(*self._size_now())
        self.refresh_shift_label()
        self.update_pat_button()
        self.refresh_signals_button()
        self.locations.refresh()

    def _size_now(self) -> tuple[int, int]:
        w, h = MENU_SIZE
        return (w, h + MENU_FETCH_EXTRA_H) if self.locations.busy else (w, h)


# ====================================================================== #
#                              MAIN WINDOW                               #
# ====================================================================== #
class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Ticket Factory")
        icon_path = Path(__file__).resolve().parent / "myicon.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        util.set_main_window(self)

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        splash_text("Building pages...")
        self.menu = MenuPage()
        self.menu.locations.busy_changed.connect(self._on_menu_fetch_busy)
        self.maintenance = MaintenancePage()
        self.payouts = PayoutsPage()
        self.divide = DivideRefundsPage()
        self.signals = SignalsPage()
        self.game = GamePage()
        self.kibana = KibanaPage()
        self.description = DescriptionCopyPage()
        self.settings = SettingsPage()
        self.ticket = TicketDialog()
        self.pages: list[Page] = [
            self.menu, self.maintenance, self.payouts, self.divide, self.signals,
            self.game, self.kibana, self.description, self.settings, self.ticket,
        ]
        for p in self.pages:
            self.stack.addWidget(p)
            p.size_request.connect(lambda w, h, page=p: self._on_size_request(page, w, h))
            if p is not self.menu:
                p.go_back.connect(self.show_menu)

        # ---- navigation ----
        m = self.menu
        m.payouts_btn.clicked.connect(lambda: self.show_page(self.payouts))
        m.maint_btn.clicked.connect(lambda: self.show_page(self.maintenance))
        m.signals_btn.clicked.connect(self.on_signals_button)
        m.game_btn.clicked.connect(lambda: self._log_show("Game", self.game))
        m.kibana_btn.clicked.connect(lambda: self.show_page(self.kibana))
        m.desc_btn.clicked.connect(lambda: self.show_page(self.description))
        m.open_pat = self.open_pat_dialog
        m.open_settings = lambda: self.show_page(self.settings)
        self.settings.table_fetch_mode_changed.connect(m.locations.refresh)
        self.settings.hide_divide_refunds_changed.connect(self.payouts.set_divide_refunds_hidden)

        self.payouts.open_divide.connect(lambda: self.show_page(self.divide))
        self.divide.go_back.disconnect()
        self.divide.go_back.connect(lambda: self.show_page(self.payouts))
        self.signals.open_ticket.connect(self.show_signal_ticket)
        self.signals.apply_to_payout.connect(self.apply_signal_to_payout)
        self.ticket.ticket_created.connect(self.signals.archive_one)
        self.ticket.go_back.disconnect()
        self.ticket.go_back.connect(self.show_signals)

        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.show_page(self.settings))

        # backend → UI hooks
        backend.set_ticket_timeout_callback(
            lambda tables: util.run_on_ui(lambda t=list(tables): util.show_jira_timeout_popup(t)))

        # periodic "Signals available?" refresh while the menu is visible
        self._presence = QTimer(self)
        self._presence.setInterval(2000)
        self._presence.timeout.connect(self._presence_tick)
        self._presence.start()

        splash_text("Starting extension listener...")
        self.signals.start_extension_inbox_poller()
        self.show_menu()

    # ---------------- sizing / navigation ---------------- #
    def _on_size_request(self, page: Page, w: int, h: int) -> None:
        if self.stack.currentWidget() is page:
            self.setFixedSize(w, h)

    def show_page(self, page: Page) -> None:
        self.stack.setCurrentWidget(page)
        page.on_show()

    def show_menu(self) -> None:
        self.show_page(self.menu)

    def _log_show(self, name: str, page: Page) -> None:
        log.info("Button pressed: %s", name)
        self.show_page(page)

    def _on_menu_fetch_busy(self, busy: bool) -> None:
        if self.stack.currentWidget() is self.menu:
            w, h = MENU_SIZE
            self.setFixedSize(w, h + (MENU_FETCH_EXTRA_H if busy else 0))

    def open_pat_dialog(self) -> None:
        log.debug("Opening PAT settings window")
        PatDialog(self).exec()
        self.menu.update_pat_button()

    def on_signals_button(self) -> None:
        if not extension_bridge.extension_connected():
            log.info("Signals pressed but TFA extension not connected")
            self.menu.refresh_signals_button()
            util.warning(self, "Signals",
                         "Extension missing or not on. Please install/activate it in order to use this function.")
            return
        log.info("Button pressed: Signals")
        self.show_page(self.signals)

    def show_signals(self) -> None:
        if not extension_bridge.extension_connected():
            util.warning(self, "Signals",
                         "Extension missing or not on. Please install/activate it in order to use this function.")
            return
        self.show_page(self.signals)

    def show_signal_ticket(self, sig) -> None:
        log.info("Button pressed: Signal Ticket (id=%s)", (sig or {}).get("id") if isinstance(sig, dict) else None)
        self.ticket.load(sig)
        self.show_page(self.ticket)

    def apply_signal_to_payout(self, sig) -> None:
        """Copy table + game ID from a signal into Payouts (timestamp left blank)."""
        log.info("Button pressed: Use for payout (id=%s)", (sig or {}).get("id") if isinstance(sig, dict) else None)
        self.payouts.apply_extension_signal(sig)
        self.show_page(self.payouts)

    def _presence_tick(self) -> None:
        if self.stack.currentWidget() is self.menu:
            self.menu.refresh_signals_button()


def _run_tabbed_shell() -> int:
    """Load the Tabbed shell; fall back to Classic if the skin is missing."""
    import importlib.util
    from app_info import UI_SHELL_CLASSIC, UI_SHELL_TABBED

    path = util.repo_root() / "skins" / "new-look-test" / "main.pyw"
    if not path.is_file():
        log.warning("Tabbed shell not found at %s — using Classic", path)
        backend.save_ui_shell(UI_SHELL_CLASSIC)
        return _run_classic_shell()
    # Ensure page modules are not already bound to Classic ``button``.
    _drop_page_modules()
    log.info("Starting Tabbed UI shell (%s)", path)
    splash_text("Starting Tabbed UI shell...")
    if pyi_splash:
        try:
            pyi_splash.close()
        except Exception:  # noqa: BLE001
            pass
    spec = importlib.util.spec_from_file_location("fusion_shell", path)
    if spec is None or spec.loader is None:
        log.warning("Could not load Tabbed shell — using Classic")
        backend.save_ui_shell(UI_SHELL_CLASSIC)
        return _run_classic_shell()
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fusion_shell"] = mod
    try:
        util.set_active_ui_shell(UI_SHELL_TABBED)
        spec.loader.exec_module(mod)
        code = int(mod.main())
    except Exception:  # noqa: BLE001
        log.exception("Tabbed shell failed — falling back to Classic")
        backend.save_ui_shell(UI_SHELL_CLASSIC)
        _drop_page_modules()
        return _run_classic_shell()
    if util.consume_restart_flag():
        util.perform_app_restart()
    return code


def _run_classic_shell() -> int:
    from app_info import UI_SHELL_CLASSIC

    util.set_active_ui_shell(UI_SHELL_CLASSIC)

    splash_text("Loading Classic pages...")
    _import_classic_pages()

    splash_text("Applying theme...")
    theme.apply_classic_accent(backend.load_classic_accent())
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont(theme.FONT_FAMILY, 10))
    theme.apply_dark_palette(app)
    app.setStyleSheet(theme.APP_STYLESHEET)
    util.init_ui_bus()

    icon_path = util.repo_root() / "myicon.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    splash_text("Starting Ticket Factory...")
    win = Window()
    if pyi_splash:
        try:
            pyi_splash.close()
        except Exception:  # noqa: BLE001
            pass
    win.show()
    win.raise_()
    win.activateWindow()
    # After launcher/Explorer handoff, don't open behind the folder window.
    try:
        import ctypes
        hwnd = int(win.winId())
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        ctypes.windll.user32.BringWindowToTop(hwnd)
    except Exception:  # noqa: BLE001
        pass
    log.info("UI initialized (PyQt6, Classic shell)")

    code = app.exec()
    if util.consume_restart_flag():
        util.perform_app_restart()
    return code


def main() -> int:
    from app_info import UI_SHELL_TABBED

    preferred = backend.load_ui_shell()
    log.info("UI shell preference: %s", preferred)
    if preferred == UI_SHELL_TABBED:
        return _run_tabbed_shell()
    return _run_classic_shell()


if __name__ == "__main__":
    sys.exit(main())
