"""Colour tokens + application-wide Qt stylesheet (dark theme)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

TOKENS = {
    "bg": "#121418",
    "surface": "#1a1d23",
    "surface_alt": "#22262e",
    "border": "#2d323c",
    "text": "#e7e9ee",
    "muted": "#8f98a8",
    "accent": "#6cbf84",       # primary actions, "good"
    "accent_hover": "#7dcc94",
    "accent_text": "#0d1a12",
    "warn": "#e3b553",
    "danger": "#e46f6f",
    "info": "#6fa8e4",
}

QSS = """
QWidget {{ background: {bg}; color: {text}; font-size: 10pt; }}
QMainWindow, QStatusBar {{ background: {bg}; }}
QStatusBar {{ color: {muted}; border-top: 1px solid {border}; }}
QMenuBar {{ background: {bg}; border-bottom: 1px solid {border}; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {surface_alt}; }}
QMenu {{ background: {surface}; border: 1px solid {border}; }}
QToolTip {{ background: {surface_alt}; color: {text}; border: 1px solid {border}; padding: 4px; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: {bg}; border: none; }}

QFrame#card {{
    background: {surface}; border: 1px solid {border}; border-radius: 10px;
}}
QFrame#card QWidget {{ background: transparent; }}
QLabel#cardTitle {{ font-size: 11pt; font-weight: 600; }}
QLabel#cardSubtitle, QLabel#fieldCaption, QLabel#hint {{ color: {muted}; }}
QLabel#fieldTitle {{ font-weight: 600; }}
QLabel#pageTitle {{ font-size: 20pt; font-weight: 700; }}
QLabel#pageSubtitle {{ color: {muted}; font-size: 10.5pt; }}
QLabel#statusOk {{ color: {accent}; }}
QLabel#statusWarn {{ color: {warn}; }}
QLabel#statusError {{ color: {danger}; }}

QPushButton {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 6px;
    padding: 6px 14px;
}}
QPushButton:hover {{ border-color: {muted}; }}
QPushButton:disabled {{ color: {muted}; }}
QPushButton#primary {{
    background: {accent}; color: {accent_text}; border: none; font-weight: 700;
    padding: 9px 26px; font-size: 11pt;
}}
QPushButton#primary:hover {{ background: {accent_hover}; }}
QPushButton#segment {{ border-radius: 0; padding: 7px 18px; }}
QPushButton#segment:checked {{ background: {accent}; color: {accent_text}; border-color: {accent}; font-weight: 600; }}

QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 6px; padding: 4px 6px;
    selection-background-color: {accent}; selection-color: {accent_text};
}}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {accent};
}}
QComboBox QAbstractItemView {{ background: {surface}; border: 1px solid {border}; }}

QSlider::groove:horizontal {{ height: 6px; background: {surface_alt}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {accent}; border-radius: 3px; }}
QSlider::handle:horizontal {{
    background: {text}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
}}

QLabel#statusTitle {{ font-size: 13pt; font-weight: 600; }}
QLabel#playerName {{ font-size: 11pt; font-weight: 600; }}
QLabel#material {{ color: {muted}; font-weight: 600; }}
QPushButton#compact {{ padding: 5px 4px; }}
QLabel#clock, QLabel#clockRunning, QLabel#clockLow {{
    font-family: "Consolas", monospace; font-size: 13pt; font-weight: 700;
    padding: 1px 8px; border-radius: 5px; background: {surface_alt}; color: {muted};
}}
QLabel#clockRunning {{ background: {text}; color: {bg}; }}
QLabel#clockLow {{ background: {danger}; color: #ffffff; }}
QProgressBar#thinkBar {{ background: {surface_alt}; border: none; border-radius: 3px; }}
QFrame#candidateRow, QFrame#candidateTarget {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 7px;
}}
QFrame#candidateTarget {{ border: 1px solid {accent}; }}
QFrame#candidateRow:hover, QFrame#candidateTarget:hover {{ border-color: {text}; }}
QLabel#candidateSan {{ font-weight: 700; font-size: 10.5pt; }}
QLabel#candidateEval {{ color: {muted}; font-family: "Consolas", monospace; }}
QLabel#targetChip {{ color: {accent}; font-weight: 600; font-size: 8.5pt; }}
QPushButton#nav {{ padding: 2px 0 5px 0; font-size: 16pt; font-weight: 600; }}

QFrame#card QTableWidget {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 6px;
}}
QTableWidget::item {{ padding: 3px 6px; }}
QTableWidget::item:selected {{ background: {accent}; color: {accent_text}; }}
QHeaderView::section {{
    background: {surface}; color: {muted}; border: none;
    border-bottom: 1px solid {border}; padding: 4px 6px;
}}

QFrame#statTile {{
    background: {surface_alt}; border: 1px solid {border}; border-radius: 7px;
}}
QFrame#statTile QLabel {{ background: transparent; }}
QLabel#statCaption {{ color: {muted}; font-size: 8.5pt; }}
QLabel#statValue {{ font-size: 13pt; font-weight: 700; }}
QLabel#statBig {{ font-size: 16pt; font-weight: 700; }}
QLabel#statNote {{ color: {muted}; font-size: 8pt; }}
QDialog {{ background: {bg}; }}
QDialog QTableWidget {{ background: {surface_alt}; border: 1px solid {border}; border-radius: 6px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    background: transparent; color: {muted}; padding: 5px 14px; border: none;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {text}; border-bottom: 2px solid {accent}; font-weight: 600; }}
QTabBar::tab:hover {{ color: {text}; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 18px; height: 18px; border-radius: 4px; border: 1px solid {border}; background: {surface_alt};
}}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 10)
    app.setFont(font)

    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(TOKENS["bg"]))
    pal.setColor(QPalette.WindowText, QColor(TOKENS["text"]))
    pal.setColor(QPalette.Base, QColor(TOKENS["surface_alt"]))
    pal.setColor(QPalette.Text, QColor(TOKENS["text"]))
    pal.setColor(QPalette.Button, QColor(TOKENS["surface_alt"]))
    pal.setColor(QPalette.ButtonText, QColor(TOKENS["text"]))
    pal.setColor(QPalette.Highlight, QColor(TOKENS["accent"]))
    pal.setColor(QPalette.HighlightedText, QColor(TOKENS["accent_text"]))
    app.setPalette(pal)

    app.setStyleSheet(QSS.format(**TOKENS))
