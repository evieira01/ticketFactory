"""Alternative tabbed appearance for the PyQt Ticket Factory port."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PORT = ROOT / 'pyqt 6'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PORT))

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox, QPushButton, QTabWidget
from description_copy import DescriptionCopy
from maintenance import Maintenance
from signals import Signals
from game import Game
from kibana_view import Kibana
from settings import Settings
from payouts import Payouts, DivideRefunds
import extension_bridge


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Ticket Factory — New Look Test')
        self.resize(750, 600)
        icon = ROOT / 'myicon.ico'
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.signals = Signals()
        self.payouts = Payouts()
        self.tabs.addTab(Maintenance(), 'Maintenance')
        self.tabs.addTab(DescriptionCopy(), 'Description Copy')
        self.tabs.addTab(self.signals, 'Signals')
        self.tabs.addTab(Game(), 'Game')
        self.tabs.addTab(self.payouts, 'Payouts')
        self.tabs.addTab(DivideRefunds(), 'Divide refunds')
        self.tabs.addTab(Kibana(), 'Kibana')
        self.tabs.addTab(Settings(), 'Settings')
        apply_signal = QPushButton('Use selected signal for payout')
        self.signals.layout().addWidget(apply_signal)
        apply_signal.clicked.connect(self.apply_to_payout)
        self.statusBar().showMessage('Test version: verify workflows before live use.')

    def apply_to_payout(self):
        signal = self.signals.selected()
        if not signal:
            QMessageBox.information(self, 'Payouts', 'Select a signal first.')
            return
        self.payouts.apply_signal(signal)
        self.tabs.setCurrentWidget(self.payouts)

    def closeEvent(self, event):
        extension_bridge.stop_bridge_server()
        super().closeEvent(event)


def main():
    from theme import APP_STYLESHEET
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(APP_STYLESHEET)
    window = Window()
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
