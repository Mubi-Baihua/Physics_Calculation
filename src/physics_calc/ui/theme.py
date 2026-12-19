"""扁平紧凑的主题：灰底、白输入框、1px 细边、3px 圆角。

风格和 HamLog 的设置页保持一致：不自绘阴影、不做大圆角，
只把 Fusion 的凹陷边框换成细线，强调色统一用一个蓝。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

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

#: QPalette 用的同一套颜色令牌：浅色 / 深色各一份。
LIGHT_TOKENS = {
    "BG": BG,
    "SURFACE": SURFACE,
    "ALT": ALT,
    "TEXT": TEXT,
    "MUTED": MUTED,
    "ACCENT": ACCENT,
    "DISABLED": "#9A9A9A",
    "TOOLTIP_BG": "#2B2B2B",
    "TOOLTIP_TEXT": "#FFFFFF",
}

DARK_TOKENS = {
    "BG": "#1B1B1B",
    "SURFACE": "#242424",
    "ALT": "#202020",
    "TEXT": "#F3F3F3",
    "MUTED": "#A8A8A8",
    "ACCENT": "#4DA3FF",
    "DISABLED": "#7A7A7A",
    "TOOLTIP_BG": "#2B2B2B",
    "TOOLTIP_TEXT": "#FFFFFF",
}


def palette(dark: bool = False) -> QPalette:
    """调色板与 QSS 对齐，让原生控件、对话框也用同一套颜色。"""
    c = DARK_TOKENS if dark else LIGHT_TOKENS
    result = QPalette()
    result.setColor(QPalette.Window, QColor(c["BG"]))
    result.setColor(QPalette.WindowText, QColor(c["TEXT"]))
    result.setColor(QPalette.Base, QColor(c["SURFACE"]))
    result.setColor(QPalette.AlternateBase, QColor(c["ALT"]))
    result.setColor(QPalette.Text, QColor(c["TEXT"]))
    result.setColor(QPalette.Button, QColor(c["SURFACE"]))
    result.setColor(QPalette.ButtonText, QColor(c["TEXT"]))
    result.setColor(QPalette.ToolTipBase, QColor(c["TOOLTIP_BG"]))
    result.setColor(QPalette.ToolTipText, QColor(c["TOOLTIP_TEXT"]))
    result.setColor(QPalette.PlaceholderText, QColor(c["MUTED"]))
    result.setColor(QPalette.Highlight, QColor(c["ACCENT"]))
    result.setColor(QPalette.HighlightedText, QColor(c["TOOLTIP_TEXT"]))
    result.setColor(QPalette.Link, QColor(c["ACCENT"]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        result.setColor(QPalette.Disabled, role, QColor(c["DISABLED"]))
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
QLabel#SectionTitle {{
    font-size: 11pt;
    font-weight: 600;
}}
QLabel#MonoPath {{
    color: {MUTED};
    font-family: "Cascadia Mono", Consolas, monospace;
    font-size: 9pt;
    padding: 4px 6px;
    background: {SURFACE};
    border: 1px solid {BORDER_SOFT};
    border-radius: {RADIUS}px;
}}
QFrame#Divider {{
    background: {BORDER_SOFT};
    border: none;
    max-height: 1px;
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
QPushButton#Ghost:disabled {{
    /* id 选择器压过 QPushButton:disabled，这里单独补一条，免得灰掉还带蓝 */
    color: #9A9A9A;
    background: transparent;
}}
QPushButton#Secondary {{
    /* 和 Primary 同一套尺寸，只是描边样式——两个按钮看起来一样大 */
    padding: 5px 20px;
    font-weight: 600;
}}
QPushButton#Secondary:hover {{
    background: {HOVER};
    border-color: {BORDER_STRONG};
}}
QPushButton#Small {{
    padding: 3px 10px;
    min-height: 16px;
}}
QPushButton#Small:hover {{
    background: {HOVER};
}}

/* 手机输入框下面那排快捷符号 */
QPushButton#Key {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS}px;
    padding: 0;
    min-width: 26px;
    min-height: 38px;
    font-size: 12pt;
    font-weight: 600;
}}
/* 样式表会重算 minimumSizeHint，单靠 setMinimumHeight() 会被它压回 20px；
   手机上的大按钮必须由 QSS 自己保证高度，否则键盘一弹就被挤没。 */
QPushButton#Primary[touch="true"], QPushButton#Secondary[touch="true"] {{
    min-height: 32px;
}}
/* 桌面端：符号排挤在语法按钮右边，固定小方块，不占满整行 */
QPushButton#Key[compact="true"] {{
    min-width: 30px;
    max-width: 30px;
    min-height: 28px;
    max-height: 28px;
    font-size: 10pt;
}}
QPushButton#Key:hover {{
    background: {ACCENT_SOFT};
    border-color: {ACCENT};
    color: {ACCENT};
}}
QPushButton#Key:pressed {{
    background: {PRESSED};
}}

QTextBrowser#HelpView {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: {RADIUS}px;
    padding: 8px 10px;
}}

/* -- 历史记录：灰底上浮着白色卡片 ------------------------------------- */
QListWidget#HistoryList {{
    background: transparent;
    border: none;
    padding: 0;
}}
QListWidget#HistoryList::item {{
    padding: 0;
    border: none;
    background: transparent;
}}
QLabel#HistoryEmpty {{
    color: #8A8A8A;
    font-size: 9pt;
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

/* 手机键盘弹起时顶上来的占位条：用页面白底，别露出窗口灰底 */
QWidget#KeyboardSpacer {{
    background: {SURFACE};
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
/* 「这个量用哪条算式」的选择条：淡底 + 细边，压在结果表上方 */
QWidget#ChoiceBar {{
    background: {ALT};
    border: 1px solid {BORDER_SOFT};
    border-radius: {RADIUS}px;
}}
QWidget#ChoiceBar QLabel {{
    color: {MUTED};
    font-size: 9pt;
}}
QWidget#ChoiceBar QRadioButton {{
    color: {TEXT};
    font-size: 10pt;
    spacing: 6px;
}}

/* -- 设置页 ----------------------------------------------------------- */
QWidget#SettingsPage {{
    background: {SURFACE};
}}
QLabel#SettingsKey {{
    color: {TEXT};
}}
QLabel#Link {{
    color: {ACCENT};
}}
QLabel#Link a {{
    color: {ACCENT};
    text-decoration: none;
}}
QLabel#CopiedHint {{
    color: {OK};
    font-size: 9pt;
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

# -- 深色主题 ---------------------------------------------------------------
# 直接从浅色 QSS 做语义替换，保证两套样式的控件尺寸、边距、交互状态完全一致，
# 只有颜色不同。#FFFFFF 单独处理：它既用作白底，也用作主按钮上的白字，
# 后者在深色主题下仍要保持白色。
_DARK_QSS_REPLACEMENTS = {
    "#F3F3F3": "#1B1B1B", "#FAFAFA": "#202020",
    "#F7F7F7": "#2A2A2A", "#EFEFEF": "#333333",
    "#C6C6C6": "#3C3C3C", "#DCDCDC": "#333333", "#A9A9A9": "#5A5A5A",
    "#1A1A1A": "#F3F3F3", "#6A6A6A": "#A8A8A8", "#9A9A9A": "#7A7A7A",
    "#8A8A8A": "#9A9A9A",
    "#0067C0": "#4DA3FF", "#0078D4": "#6CB6FF", "#005A9E": "#3D8CE0",
    "#E5F0FA": "#1E3A52", "#CCE4F7": "#264D73",
    "#C42B1C": "#FF6B5B", "#FDE7E9": "#4A1F1F", "#0F7B0F": "#5FD35F",
    "#E5E5E5": "#2E2E2E", "#DBDBDB": "#3A3A3A", "#DADADA": "#333333",
    "#F2F2F2": "#2A2A2A", "#E9E9E9": "#2E2E2E",
    "#C9C9C9": "#4A4A4A", "#B0B0B0": "#5F5F5F",
}


def _build_dark_qss() -> str:
    qss = QSS
    for old, new in _DARK_QSS_REPLACEMENTS.items():
        qss = qss.replace(old, new)
    return qss.replace("background: #FFFFFF;", "background: #242424;")


DARK_QSS = _build_dark_qss()

# -- 自绘控件用的当前颜色 ---------------------------------------------------
# 上面的深色版只替换 QSS 字符串；历史卡片这类自绘代码读的是 Python 常量，
# 不跟着换主题。把用到的令牌单独列一份，由 apply_theme 一并切换。
_CUSTOM_COLORS = {
    key: globals()[key]
    for key in (
        "TEXT", "MUTED", "ACCENT", "ACCENT_SOFT", "WARN", "WARN_SOFT",
        "HOVER", "SURFACE", "BORDER", "BORDER_SOFT",
    )
}
_DARK_COLORS = {
    key: "#242424" if value == "#FFFFFF" else _DARK_QSS_REPLACEMENTS.get(value, value)
    for key, value in _CUSTOM_COLORS.items()
}
_CURRENT_COLORS = _CUSTOM_COLORS


def color(name: str) -> str:
    """当前主题下的自绘颜色令牌；名字写错时退回浅色常量。"""
    return _CURRENT_COLORS.get(name, globals().get(name, ""))


def stylesheet(dark: bool = False) -> str:
    """按深浅色返回整套样式表。"""
    return DARK_QSS if dark else QSS


def system_dark(app: QApplication | None = None) -> bool:
    """系统当前是否偏好深色。

    Qt 6.12 的 ``QStyleHints.colorScheme`` 在 Android 上直接读系统 UiMode，
    并会在系统切换时发信号；个别平台报 Unknown 时退回看调色板亮度。
    调试时可用 ``PHYSICS_CALC_THEME=dark/light`` 强制指定。
    """
    override = os.environ.get("PHYSICS_CALC_THEME", "").strip().lower()
    if override in ("dark", "1", "true", "yes"):
        return True
    if override in ("light", "0", "false", "no"):
        return False
    app = app or QApplication.instance()
    if app is None:
        return False
    hints = app.styleHints()
    scheme = hints.colorScheme() if hasattr(hints, "colorScheme") else Qt.ColorScheme.Unknown
    if scheme == Qt.ColorScheme.Dark:
        return True
    if scheme == Qt.ColorScheme.Light:
        return False
    return app.palette().color(QPalette.Window).lightness() < 128


def dark_from_scheme(scheme) -> bool:
    """把 ``colorSchemeChanged`` 的信号值换成是否该用深色样式。"""
    if os.environ.get("PHYSICS_CALC_THEME", "").strip().lower():
        return system_dark()  # 调试用的强制指定优先级高于系统信号
    if scheme == Qt.ColorScheme.Dark:
        return True
    if scheme == Qt.ColorScheme.Light:
        return False
    return system_dark()


def apply_theme(app: QApplication, dark: bool) -> bool:
    """一次换掉调色板、样式表和自绘颜色；尺寸规则不变，只换颜色。"""
    global _CURRENT_COLORS
    _CURRENT_COLORS = _DARK_COLORS if dark else _CUSTOM_COLORS
    app.setPalette(palette(dark))
    app.setStyleSheet(stylesheet(dark))
    return dark
