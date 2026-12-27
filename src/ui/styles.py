"""Dark RGB-controller theme (QSS)."""

from __future__ import annotations

BG = "#0F1117"
CARD = "#161922"
CARD_HOVER = "#1D2130"
BORDER = "#262B38"
TEXT = "#E6E9F2"
MUTED = "#8A93A6"
ACCENT = "#17E0C4"
ACCENT_2 = "#8A5CF6"
DANGER = "#FF5C7A"
OK = "#3AD29F"
WARN = "#FFB454"

STYLESHEET = f"""
* {{
    font-family: 'Segoe UI', 'Inter', sans-serif;
    font-size: 12px;
    color: {TEXT};
}}
QWidget#Root {{ background: {BG}; }}
QMainWindow, QDialog {{ background: {BG}; }}

QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Title {{ font-size: 14px; font-weight: 600; }}
QLabel#Section {{ font-size: 12px; font-weight: 600; color: {MUTED}; }}

QFrame#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QFrame#Header {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}

QPushButton {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px 12px;
    color: {TEXT};
}}
QPushButton:hover {{ background: {CARD_HOVER}; border-color: {ACCENT_2}; }}
QPushButton:pressed {{ background: #10131c; }}
QPushButton:checked {{ background: {ACCENT_2}; border-color: {ACCENT_2}; color: white; }}
QPushButton#Accent {{ background: {ACCENT}; border-color: {ACCENT}; color: #05211d; font-weight: 600; }}
QPushButton#Accent:hover {{ background: #23f2d4; }}
QPushButton#PowerOn {{ background: {OK}; border-color: {OK}; color: #04251b; font-weight: 700; }}
QPushButton#PowerOff {{ background: {DANGER}; border-color: {DANGER}; color: #2a0710; font-weight: 700; }}
QPushButton#Icon {{ padding: 4px 8px; font-size: 14px; }}
QPushButton#Ghost {{ background: transparent; border-color: {BORDER}; }}
QPushButton#Ghost:hover {{ background: {CARD_HOVER}; }}

QLineEdit, QComboBox, QSpinBox {{
    background: #10131c;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 5px 8px;
    selection-background-color: {ACCENT_2};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{
    background: {CARD};
    border: 1px solid {BORDER};
    selection-background-color: {ACCENT_2};
    outline: none;
}}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 10px; background: {CARD}; top: -1px; }}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 7px 12px;
    margin-right: 2px;
    border: 1px solid transparent;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}}
QTabBar::tab:selected {{ color: {TEXT}; background: {CARD}; border: 1px solid {BORDER}; border-bottom-color: {CARD}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QSlider::groove:horizontal {{
    height: 5px;
    background: {BORDER};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{
    width: 14px; height: 14px; margin: -6px 0;
    border-radius: 7px;
    background: {TEXT};
    border: 2px solid {ACCENT};
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT}; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {ACCENT_2}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid {BORDER}; background: #10131c;
}}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QMenu {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT_2}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
"""
