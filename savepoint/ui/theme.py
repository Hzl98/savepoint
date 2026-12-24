from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

BG = "#11141A"
PANEL = "#161A21"
CARD = "#1B2029"
CARD_HOVER = "#222834"
BORDER = "#262C37"
TEXT = "#E6E8EC"
MUTED = "#8A93A3"
ACCENT = "#5B8CFF"
ACCENT_HOVER = "#7AA2FF"
DANGER = "#FF5C7A"

CHEVRON = (Path(__file__).parent / "assets" / "chevron.svg").as_posix()

QSS = f"""
QWidget {{ color: {TEXT}; font-size: 13px; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{ background: {CARD}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 8px; }}

#Sidebar, #Details {{ background: {PANEL}; }}
#Sidebar {{ border-right: 1px solid {BORDER}; }}
#Details {{ border-left: 1px solid {BORDER}; }}
#AppName {{ font-size: 18px; font-weight: 700; }}
#Muted {{ color: {MUTED}; }}
#SectionTitle {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}
#GameTitle {{ font-size: 20px; font-weight: 700; }}
#DialogTitle {{ font-size: 17px; font-weight: 700; }}

QListView, QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget#History {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QListWidget#History::item {{ padding: 6px 6px; border-radius: 6px; }}
QListWidget#History::item:selected {{ background: rgba(91,140,255,0.22); color: {TEXT}; }}
QListWidget#Plain {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QListWidget#Plain::item {{ padding: 6px; border-radius: 6px; }}
QListWidget#Plain::item:selected {{ background: rgba(91,140,255,0.22); color: {TEXT}; }}

QLineEdit, QSpinBox, QComboBox {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 7px 10px; selection-background-color: {ACCENT};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit#Search {{ padding-left: 12px; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url({CHEVRON}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {BORDER}; selection-background-color: {ACCENT}; }}

QPushButton {{
    background: {CARD}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 8px 14px; font-weight: 600;
}}
QPushButton:hover {{ background: {CARD_HOVER}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: #5C6473; }}
QPushButton#Primary {{ background: {ACCENT}; border: none; color: white; }}
QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#Primary:disabled {{ background: #34405C; color: #9AA6C2; }}
QPushButton#Play {{ background: {ACCENT}; border: none; color: white; font-size: 15px; padding: 12px; }}
QPushButton#Play:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#Play:disabled {{ background: #34405C; color: #C9D3EA; }}
QPushButton#Ghost {{ background: transparent; border: none; color: {MUTED}; padding: 6px 8px; }}
QPushButton#Ghost:hover {{ color: {TEXT}; }}
QPushButton#Choice {{ text-align: left; padding: 14px 16px; font-weight: 500; }}
QPushButton#Choice:hover {{ border-color: {ACCENT}; }}

#Banner {{ background: rgba(91,140,255,0.14); border: 1px solid rgba(91,140,255,0.45); border-radius: 10px; }}
#InfoBox {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 10px; top: -1px; background: {PANEL}; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 16px; margin-right: 4px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}

QProgressBar {{ background: {CARD}; border: none; border-radius: 3px; height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

QStatusBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 0 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #384050; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollArea {{ background: transparent; border: none; }}
QCheckBox {{ spacing: 8px; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in [
        (QPalette.Window, BG), (QPalette.Base, CARD), (QPalette.AlternateBase, PANEL),
        (QPalette.Text, TEXT), (QPalette.WindowText, TEXT), (QPalette.Button, CARD),
        (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT),
        (QPalette.HighlightedText, "#FFFFFF"), (QPalette.PlaceholderText, MUTED),
        (QPalette.ToolTipBase, CARD), (QPalette.ToolTipText, TEXT),
    ]:
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    font = QFont("Segoe UI")
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(QSS)
