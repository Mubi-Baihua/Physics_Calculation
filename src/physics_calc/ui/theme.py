"""界面配色与样式表：偏桌面软件，扁平、紧凑，不用卡片和阴影。"""

from __future__ import annotations

BG = "#eef0f3"
SURFACE = "#ffffff"
SURFACE_ALT = "#f6f7f9"
BORDER = "#d3d7dd"
BORDER_SOFT = "#e6e9ee"
TEXT = "#1f2328"
MUTED = "#6b7280"
HEADER_TEXT = "#4b5563"
ACCENT = "#2f6fdd"
ACCENT_HOVER = "#3d7ce6"
ACCENT_SOFT = "#e6eefc"
OK = "#1a7f4b"
WARN = "#c0392b"

QSS = f"""
QWidget {{
    color: {TEXT};
    font-size: 12px;
}}
QMainWindow, QDialog {{
    background: {BG};
}}
QMainWindow::separator {{
    background: {BG};
    width: 5px;
    height: 5px;
}}
QMainWindow::separator:hover {{
    background: #c5cedd;
}}

QDockWidget {{
    color: {HEADER_TEXT};
    font-weight: 600;
}}
QDockWidget::title {{
    background: {SURFACE_ALT};
    border-bottom: 1px solid {BORDER};
    padding: 4px 8px;
    text-align: left;
}}
QDockWidget::close-button, QDockWidget::float-button {{
    background: transparent;
    border: none;
    padding: 0px;
}}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {{
    background: #dfe4ec;
}}

QLineEdit, QSpinBox {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 2px;
    padding: 3px 6px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
}}
QLineEdit:focus, QSpinBox:focus {{
    border-color: {ACCENT};
}}
QLineEdit#CommandEdit {{
    font-size: 15px;
    padding: 6px 8px;
}}
QLineEdit#CommandEdit:focus {{
    border-color: {ACCENT};
}}

QPushButton {{
    background: {SURFACE_ALT};
    border: 1px solid {BORDER};
    border-radius: 2px;
    padding: 4px 12px;
    min-height: 18px;
}}
QPushButton:hover {{
    background: #eaeef4;
}}
QPushButton:pressed {{
    background: #dfe4ec;
}}
QPushButton:disabled {{
    color: #a2a8b2;
}}
QPushButton#Primary {{
    background: {ACCENT};
    border-color: #275fbd;
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#Primary:hover {{
    background: {ACCENT_HOVER};
}}
QPushButton#Small {{
    padding: 2px 8px;
    min-height: 16px;
}}
QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 2px;
    padding: 2px 6px;
}}
QToolButton:hover {{
    background: #e7ebf1;
}}

QComboBox {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 2px;
    padding: 2px 6px;
    min-height: 18px;
}}
QComboBox:focus {{
    border-color: {ACCENT};
}}
QComboBox QAbstractItemView {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
    outline: none;
}}

QTreeWidget, QTableWidget, QListWidget {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    alternate-background-color: #fafbfc;
    outline: none;
}}
QTreeWidget::item, QTableWidget::item, QListWidget::item {{
    padding: 2px 4px;
    border: none;
}}
QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {{
    background: {ACCENT_SOFT};
    color: {TEXT};
}}
QHeaderView::section {{
    background: {SURFACE_ALT};
    border: none;
    border-right: 1px solid {BORDER_SOFT};
    border-bottom: 1px solid {BORDER};
    padding: 4px 6px;
    color: {HEADER_TEXT};
    font-weight: 600;
}}
QTableCornerButton::section {{
    background: {SURFACE_ALT};
    border: none;
}}

QMenuBar {{
    background: {SURFACE_ALT};
    border-bottom: 1px solid {BORDER};
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
}}
QMenuBar::item:selected {{
    background: #e2e7ee;
}}
QMenu {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    padding: 3px;
}}
QMenu::item {{
    padding: 4px 24px 4px 18px;
}}
QMenu::item:selected {{
    background: {ACCENT_SOFT};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER_SOFT};
    margin: 3px 6px;
}}

QStatusBar {{
    background: {SURFACE_ALT};
    border-top: 1px solid {BORDER};
}}
QStatusBar::item {{
    border: none;
}}

QWidget#NoteBar {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-top: none;
}}

QLabel#Muted {{
    color: {MUTED};
}}
QLabel#Preview {{
    color: {TEXT};
}}
QLabel#PreviewError {{
    color: {WARN};
}}
QLabel#Placeholder {{
    color: {MUTED};
}}
QLabel#Section {{
    color: {HEADER_TEXT};
    font-weight: 600;
}}
QLabel#Error {{
    color: {WARN};
    font-weight: 700;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background: #c6cbd4;
    border-radius: 5px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #aab1bc;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0px;
}}
QScrollBar::handle:horizontal {{
    background: #c6cbd4;
    border-radius: 5px;
    min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QToolTip {{
    background: #2b3038;
    color: #f3f5f8;
    border: none;
    padding: 4px 6px;
}}
"""
