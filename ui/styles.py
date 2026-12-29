"""Dark 'study room' theme and colour helpers for the MockMate UI.

The identity is a chalkboard-green dark palette with warm paper text and a
single amber accent (the interview 'recording light'). Georgia carries the
editorial voice for the brand, questions and scores; Segoe UI does the
functional work.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette

BACKGROUND = "#0F1411"
SURFACE = "#161D18"
SURFACE_ALT = "#1C2620"
BORDER = "#2A362E"
TEXT = "#ECE8DC"
MUTED = "#96A094"
ACCENT = "#E2B15E"
SUCCESS = "#7FC29B"
WARNING = "#D9A45B"
DANGER = "#D97A66"


def score_color(score: int) -> str:
    """Terracotta for weak answers, ochre for okay, greens for strong ones."""
    if score <= 4:
        return DANGER
    if score <= 6:
        return WARNING
    if score <= 8:
        return "#9DBE8E"
    return SUCCESS


def apply_palette(app) -> None:
    """Dark QPalette so native-drawn bits (arrows, popups) match the theme."""
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BACKGROUND))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor("#111814"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#141C16"))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(SURFACE_ALT))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#5A4A22"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(MUTED))
    app.setPalette(palette)
    font = QFont(app.font())
    font.setFamilies(["Segoe UI", "Helvetica Neue", "Arial", "sans-serif"])
    app.setFont(font)


DARK_QSS = """
QWidget {
    background-color: #0F1411;
    color: #ECE8DC;
    font-size: 14px;
}
QMainWindow, QDialog { background-color: #0F1411; }
QLabel { background: transparent; }
QFrame#Card {
    background-color: #161D18;
    border: 1px solid #2A362E;
    border-radius: 14px;
}
QFrame#QuestionPanel {
    background-color: #161D18;
    border: 1px solid #2A362E;
    border-left: 3px solid #E2B15E;
    border-radius: 10px;
}
QLabel#Title { font-family: Georgia; font-size: 34px; color: #ECE8DC; }
QLabel#SectionTitle { font-size: 15px; font-weight: 600; }
QLabel#Subtitle { color: #96A094; }
QLabel#Muted { color: #96A094; }
QLabel#FieldLabel { color: #96A094; font-size: 13px; font-weight: 600; }
QLabel#Counter { color: #96A094; font-size: 13px; }
QLabel#Question { font-family: Georgia; font-size: 23px; color: #ECE8DC; }
QLabel#ScoreNumber { font-family: Georgia; font-size: 56px; }
QLabel#BigScore { font-family: Georgia; font-size: 56px; }
QLabel#BusyDot { color: #E2B15E; font-size: 16px; }
QLabel#TopicPill {
    background-color: #1C2620;
    border: 1px solid #2A362E;
    border-radius: 9px;
    padding: 2px 10px;
    color: #ECE8DC;
}
QPushButton {
    background-color: #1C2620;
    border: 1px solid #2A362E;
    border-radius: 8px;
    padding: 8px 18px;
    color: #ECE8DC;
    font-weight: 600;
}
QPushButton:hover { background-color: #243029; border-color: #3A4A3F; }
QPushButton:pressed { background-color: #182019; }
QPushButton:focus { border-color: #E2B15E; outline: none; }
QPushButton:disabled { color: #5E6A60; background-color: #141A16; border-color: #202A23; }
QPushButton[class="primary"] {
    background-color: #E2B15E;
    color: #1A1408;
    border: 1px solid #E2B15E;
    font-weight: 700;
}
QPushButton[class="primary"]:hover { background-color: #F0C377; border-color: #F0C377; }
QPushButton[class="primary"]:pressed { background-color: #C99A4C; border-color: #C99A4C; }
QPushButton[class="primary"]:focus { border-color: #FBE3B4; }
QPushButton[class="primary"]:disabled { background-color: #3A3524; border-color: #3A3524; color: #7A7460; }
QPushButton[class="ghost"] {
    background: transparent;
    border: 1px solid transparent;
    color: #96A094;
    padding: 6px 10px;
}
QPushButton[class="ghost"]:hover { color: #ECE8DC; border-color: #2A362E; }
QPushButton[class="danger"] {
    background: transparent;
    color: #D97A66;
    border: 1px solid #4A2B24;
}
QPushButton[class="danger"]:hover { background-color: #2A1B17; border-color: #D97A66; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QTextBrowser {
    background-color: #111814;
    border: 1px solid #2A362E;
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 20px;
    selection-background-color: #5A4A22;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QTextEdit:hover { border-color: #3A4A3F; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QTextBrowser:focus { border-color: #E2B15E; }
QComboBox { padding-right: 30px; }
QComboBox::drop-down { border: none; width: 30px; }
QComboBox QLineEdit { border: none; background: transparent; padding: 0; margin: 0; min-height: 0; }
QComboBox QAbstractItemView {
    background-color: #161D18;
    border: 1px solid #2A362E;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: #243029;
}
QComboBox QAbstractItemView::item { min-height: 28px; padding: 2px 8px; border-radius: 4px; }
QTextEdit, QTextBrowser { padding: 12px; }
QSpinBox, QDoubleSpinBox { padding-right: 10px; }
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 0; }
QTableWidget {
    background-color: #111814;
    alternate-background-color: #141C16;
    gridline-color: #202A23;
    border: 1px solid #2A362E;
    border-radius: 8px;
    font-size: 13px;
}
QTableWidget::item { padding: 6px; }
QTableWidget::item:selected { background-color: #2A362E; color: #ECE8DC; }
QHeaderView::section {
    background-color: #161D18;
    color: #96A094;
    border: none;
    border-bottom: 1px solid #2A362E;
    padding: 7px;
    font-weight: 600;
    font-size: 12px;
}
QStatusBar {
    background-color: #0C110E;
    color: #96A094;
    border-top: 1px solid #202A23;
}
QStatusBar QLabel { color: #96A094; font-size: 12px; }
QToolButton {
    background: transparent;
    border: none;
    color: #E2B15E;
    font-weight: 600;
    padding: 4px 0;
}
QToolButton:hover { color: #F0C377; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: #0C110E; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #2A362E; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QSplitter::handle { background: #202A23; }
QToolTip {
    background-color: #161D18;
    color: #ECE8DC;
    border: 1px solid #2A362E;
    padding: 4px;
}
"""
