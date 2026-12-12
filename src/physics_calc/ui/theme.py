"""扁平紧凑的主题：灰底、白输入框、1px 细边、3px 圆角。

风格和 HamLog 的设置页保持一致：不自绘阴影、不做大圆角，
只把 Fusion 的凹陷边框换成细线，强调色统一用一个蓝。
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

# -- 颜色令牌 ---------------------------------------------------------------
BG = "#F3F3F3"            # 画布底色
SURFACE = "#FFFFFF"       # 输入框 / 表格的白底
HOVER = "#F7F7F7"
PRESSED = "#EFEFEF"
BORDER = "#C6C6C6"        # 常规细边
BORDER_SOFT = "#DCDCDC"   # 更淡的分隔线
BORDER_STRONG = "#A9A9A9"
TEXT = "#1A1A1A"
MUTED = "#6A6A6A"
ACCENT = "#0067C0"        # WinUI 蓝
ACCENT_HOVER = "#0078D4"
ACCENT_PRESSED = "#005A9E"
ACCENT_SOFT = "#E5F0FA"
SEL = "#CCE4F7"           # 选中行的浅蓝
ALT = "#FAFAFA"
WARN = "#C42B1C"
WARN_SOFT = "#FDE7E9"
OK = "#0F7B0F"

#: 圆角（只有输入框、按钮、卡片面用得到）
RADIUS_CARD = 4
RADIUS = 3


def palette() -> QPalette:
    """调色板与 QSS 对齐，让原生控件、对话框也用同一套颜色。"""
    result = QPalette()
    result.setColor(QPalette.Window, QColor(BG))
    result.setColor(QPalette.WindowText, QColor(TEXT))
    result.setColor(QPalette.Base, QColor(SURFACE))
    result.setColor(QPalette.AlternateBase, QColor(ALT))
    result.setColor(QPalette.Text, QColor(TEXT))
    result.setColor(QPalette.Button, QColor(SURFACE))
    result.setColor(QPalette.ButtonText, QColor(TEXT))
    result.setColor(QPalette.ToolTipBase, QColor("#2B2B2B"))
    result.setColor(QPalette.ToolTipText, QColor("#FFFFFF"))
    result.setColor(QPalette.PlaceholderText, QColor(MUTED))
    result.setColor(QPalette.Highlight, QColor(ACCENT))
    result.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    result.setColor(QPalette.Link, QColor(ACCENT))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        result.setColor(QPalette.Disabled, role, QColor("#9A9A9A"))
    return result


QSS = f"""
/* -- 基础 ------------------------------------------------------------- */
QMainWindow, QDialog {{
    background: {BG};
}}
QWidget {{
    color: {TEXT};
}}
QLabel {{
    background: transparent;
}}
QLabel:disabled {{
    color: #9A9A9A;
}}

/* -- 分区标题 --------------------------------------------------------- */
QLabel#Preview {{
    color: {MUTED};
    font-size: 9pt;
}}
QLabel#PreviewError {{
    color: {WARN};
    font-size: 9pt;
}}
QLabel#Section {{
    color: {MUTED};
    font-size: 9pt;
    padding-top: 2px;
}}
QLabel#Placeholder {{
    color: {MUTED};
    font-size: 9pt;
}}
QLabel#Error {{
    color: {WARN};
}}

/* -- 输入 ------------------------------------------------------------- */
QLineEdit, QComboBox {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS}px;
    padding: 4px 7px;
    min-height: 18px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
}}
QLineEdit:hover, QComboBox:hover {{
    border-color: {BORDER_STRONG};
}}
QLineEdit:focus, QComboBox:focus, QComboBox:on {{
    border-color: {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled {{
    background: {BG};
    color: #9A9A9A;
}}
QLineEdit#CommandEdit {{
    font-size: 11pt;
    padding: 6px 9px;
    min-height: 22px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    padding: 2px;
    outline: none;
    selection-background-color: {SEL};
    selection-color: {TEXT};
}}

/* -- 按钮 ------------------------------------------------------------- */
QPushButton {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS}px;
    padding: 4px 12px;
    min-height: 18px;
    color: {TEXT};
}}
QPushButton:hover {{
    background: {HOVER};
    border-color: {BORDER_STRONG};
}}
QPushButton:pressed {{
    background: {PRESSED};
}}
QPushButton:disabled {{
    color: #9A9A9A;
    background: {BG};
    border-color: {BORDER_SOFT};
}}
QPushButton#Primary {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
    color: #FFFFFF;
    font-weight: 600;
    padding: 5px 20px;
}}
QPushButton#Primary:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton#Primary:pressed {{
    background: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
QPushButton#Ghost {{
    background: transparent;
    border: none;
    color: {ACCENT};
    padding: 3px 6px;
    min-height: 16px;
}}
QPushButton#Ghost:hover {{
    background: {ACCENT_SOFT};
    color: {ACCENT};
}}
QPushButton#Small {{
    padding: 3px 10px;
    min-height: 16px;
}}
QPushButton#Small:hover {{
    background: {HOVER};
}}

/* -- 表格 / 列表 ------------------------------------------------------- */
QTreeWidget, QTreeView, QTableWidget, QListWidget {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS}px;
    outline: none;
    alternate-background-color: {ALT};
    selection-background-color: {SEL};
    selection-color: {TEXT};
}}
QTreeWidget::item, QTableWidget::item, QListWidget::item {{
    padding: 2px 4px;
    border: none;
}}
QTreeWidget::item:hover, QTableWidget::item:hover, QListWidget::item:hover {{
    background: #F2F2F2;
}}
QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {{
    background: {SEL};
    color: {TEXT};
}}
QHeaderView {{
    background: transparent;
}}
QHeaderView::section {{
    background: transparent;
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER_SOFT};
    padding: 4px;
    font-size: 9pt;
}}
QTableCornerButton::section {{
    background: transparent;
    border: none;
}}

/* -- 标签页：只有一条下划线 ------------------------------------------- */
QTabWidget::pane {{
    border: none;
    background: transparent;
}}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 5px 11px;
    margin-right: 2px;
    border: none;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover:!selected {{
    color: {TEXT};
    background: #E9E9E9;
}}
QTabBar::tab:selected {{
    color: {TEXT};
    font-weight: 600;
    border-bottom: 2px solid {ACCENT};
}}

/* 手机上的四页标签栏在页面下方，选中线要画在上边缘，并且自成一条 */
QTabWidget#MobileTabs QTabBar {{
    background: {SURFACE};
}}
QTabWidget#MobileTabs QTabBar::tab {{
    padding: 9px 10px;
    border-bottom: none;
    border-top: 2px solid transparent;
}}
QTabWidget#MobileTabs QTabBar::tab:selected {{
    border-bottom: none;
    border-top: 2px solid {ACCENT};
}}

/* -- 菜单 / 状态栏 ----------------------------------------------------- */
QMenuBar {{
    background: transparent;
    color: {TEXT};
    padding: 1px 4px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 3px 9px;
    border-radius: {RADIUS}px;
}}
QMenuBar::item:selected {{
    background: #E5E5E5;
}}
QMenuBar::item:pressed {{
    background: #DBDBDB;
}}
QMenu {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    padding: 3px;
}}
QMenu::item {{
    padding: 4px 26px 4px 10px;
    color: {TEXT};
}}
QMenu::item:selected {{
    background: {SEL};
    color: {TEXT};
}}
QMenu::item:disabled {{
    color: #9A9A9A;
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER_SOFT};
    margin: 4px 6px;
}}
QStatusBar {{
    background: transparent;
    color: {MUTED};
    border-top: 1px solid {BORDER_SOFT};
}}
QStatusBar::item {{
    border: none;
}}

/* -- 停靠面板 --------------------------------------------------------- */
QDockWidget {{
    color: {TEXT};
}}
QDockWidget::title {{
    background: {BG};
    padding: 6px 8px 2px 8px;
    text-align: left;
    font-weight: 600;
    border: none;
}}
QDockWidget::close-button, QDockWidget::float-button {{
    background: transparent;
    border: none;
    padding: 0;
    icon-size: 12px;
}}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {{
    background: #DADADA;
    border-radius: 2px;
}}
QMainWindow::separator {{
    background: transparent;
    width: 5px;
    height: 5px;
}}
QMainWindow::separator:hover {{
    background: {BORDER_SOFT};
}}
QWidget#NoteBar {{
    background: transparent;
}}

/* -- 滚动条 ----------------------------------------------------------- */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 1px;
}}
QScrollBar::handle:vertical {{
    background: #C9C9C9;
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #B0B0B0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 1px;
}}
QScrollBar::handle:horizontal {{
    background: #C9C9C9;
    border-radius: 4px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: #B0B0B0;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
    background: transparent;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

/* -- 分隔条 ----------------------------------------------------------- */
QSplitter::handle {{
    background: transparent;
}}
QSplitter::handle:horizontal {{
    width: 8px;
}}
QSplitter::handle:vertical {{
    height: 8px;
}}
QSplitter::handle:hover {{
    background: {BORDER_SOFT};
}}

/* -- 提示 ------------------------------------------------------------- */
QToolTip {{
    background: #2B2B2B;
    color: #FFFFFF;
    border: none;
    padding: 4px 7px;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QAbstractScrollArea::corner {{
    background: transparent;
    border: none;
    width: 0;
    height: 0;
}}
"""
