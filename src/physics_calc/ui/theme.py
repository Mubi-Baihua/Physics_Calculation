"""桌面端扁平紧凑的主题，观感参考 F HamLog（D:/F-Dev/BIG/F_HamLog）。

底色 / 白输入框 / 1px 细边 / 6px 圆角，强调色统一用 HamLog 的 #2F6FED，
选中项和主按钮走同一个蓝；深浅两套只换颜色、不改尺寸和布局。
色值对齐 HamLog 的调色板：浅色 BG #F3F3F3、SURFACE #FFFFFF，
深色 BG #1E1E1E、SURFACE #2D2D2D，错误红浅色 #C0392B、深色 #FF8080。
文档里的 QSS 只是换色，控件行为仍与原来一致。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QMenuBar,
    QStyleFactory,
)

# -- 颜色令牌 ---------------------------------------------------------------
BG = "#F3F3F3"            # 画布底色（HamLog 浅色 Window）
SURFACE = "#FFFFFF"       # 输入框 / 表格的白底（HamLog Base）
HOVER = "#F0F0F0"
PRESSED = "#E7E7E7"
BORDER = "#C8C8C8"        # 常规细边
BORDER_SOFT = "#E3E3E3"   # 更淡的分隔线
BORDER_STRONG = "#A6A6A6"
TEXT = "#1A1A1A"
MUTED = "#555555"         # HamLog 的次要文字色（正文向底色混 35%）
ACCENT = "#2F6FED"        # HamLog 主色
ACCENT_HOVER = "#2A63D4"
ACCENT_PRESSED = "#2356BA"
ACCENT_SOFT = "#E6EEFD"   # 选中历史卡片的淡蓝底
SEL = ACCENT_SOFT         # 列表 / 表格选中行：淡蓝底深色字，不刺眼
SEL_TEXT = TEXT
LINK = "#0066CC"          # HamLog 浅色 Link 角色
ALT = "#F7F7F7"
WARN = "#C0392B"          # HamLog 浅色警告红
WARN_SOFT = "#FBEAE8"
OK = "#0F7B0F"

#: 圆角（输入框、按钮、卡片统一 6px，取自 HamLog 主按钮）
RADIUS_CARD = 6
RADIUS = 6

#: 下拉框箭头（浅色 / 深色各一张，SVG 路由 QSS image 引用）
_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_COMBO_ARROW_LIGHT = (_DATA_DIR / "combo_chevron_light.svg").as_posix()
_COMBO_ARROW_DARK = (_DATA_DIR / "combo_chevron_dark.svg").as_posix()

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
    "BG": "#1E1E1E",
    "SURFACE": "#2D2D2D",
    "ALT": "#262626",
    "TEXT": "#FFFFFF",
    "MUTED": "#B0B0B0",
    "ACCENT": ACCENT,
    "DISABLED": "#7F7F7F",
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
    selection-background-color: {SEL};
    selection-color: {SEL_TEXT};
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
QComboBox {{
    padding: 4px 30px 4px 9px;
    border-radius: {RADIUS}px;
    combobox-popup: 0;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 26px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow {{
    image: url("{_COMBO_ARROW_LIGHT}");
    width: 12px;
    height: 12px;
}}
QComboBox::down-arrow:disabled {{
    image: url("{_COMBO_ARROW_LIGHT}");
}}
QComboBox QLineEdit {{
    border: none;
    background: transparent;
    padding: 0;
    min-height: 0;
    selection-background-color: {SEL};
    selection-color: {SEL_TEXT};
}}
QComboBox QAbstractItemView {{
    background: {SURFACE};
    border: 1px solid {BORDER_SOFT};
    border-radius: {RADIUS}px;
    padding: 4px;
    outline: none;
    selection-background-color: {SEL};
    selection-color: {SEL_TEXT};
}}
QComboBox QAbstractItemView::item {{
    min-height: 24px;
    padding: 3px 8px;
    border-radius: 4px;
    color: {TEXT};
}}
QComboBox QAbstractItemView::item:hover {{
    background: {HOVER};
}}
QComboBox QAbstractItemView::item:selected {{
    background: {SEL};
    color: {SEL_TEXT};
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
    selection-color: {SEL_TEXT};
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
    color: {SEL_TEXT};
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
/* 菜单栏和下拉菜单不写 QSS：由代码切到系统原生 windows11 风格，
   和 F_HamLog 的圆角浅灰菜单、无框对勾保持一致（见 _NativeMenuFilter）。 */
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
    color: {LINK};
}}
QLabel#Link a {{
    color: {LINK};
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
# 只有颜色不同。用单遍正则替换：映射的「新值」和别的「旧值」撞色时不会被连锁换掉。
# 主色蓝在深浅两套里都保持 #2F6FED（和 HamLog 的主按钮一致）。
# #FFFFFF 单独处理：它既用作白底（深色改 #2D2D2D），也用作主按钮 / 选中项上的
# 白字，后者在深色主题下仍要保持白色。
_DARK_QSS_REPLACEMENTS = {
    "#F3F3F3": "#1E1E1E",   # BG
    "#F7F7F7": "#262626",   # ALT
    "#F0F0F0": "#333333",   # HOVER
    "#E7E7E7": "#3A3A3A",   # PRESSED
    "#C8C8C8": "#474747",   # BORDER
    "#E3E3E3": "#3A3A3A",   # BORDER_SOFT
    "#A6A6A6": "#5E5E5E",   # BORDER_STRONG
    "#1A1A1A": "#FFFFFF",   # TEXT
    "#555555": "#B0B0B0",   # MUTED
    "#0066CC": "#6AA6FF",   # LINK
    "#9A9A9A": "#7F7F7F",   # DISABLED
    "#8A8A8A": "#9A9A9A",   # HistoryEmpty
    "#E6EEFD": "#22355E",   # ACCENT_SOFT
    "#C0392B": "#FF8080",   # WARN
    "#FBEAE8": "#4A2222",   # WARN_SOFT
    "#0F7B0F": "#5FD35F",   # OK
    "#DADADA": "#333333",
    "#F2F2F2": "#2A2A2A",
    "#E9E9E9": "#2E2E2E",
    "#C9C9C9": "#4A4A4A",
    "#B0B0B0": "#5F5F5F",   # 滚动条滑块悬停
}

_DARK_QSS_PATTERN = re.compile(
    "|".join(re.escape(token) for token in _DARK_QSS_REPLACEMENTS)
)


def _build_dark_qss() -> str:
    qss = _DARK_QSS_PATTERN.sub(
        lambda match: _DARK_QSS_REPLACEMENTS[match.group(0)], QSS
    )
    qss = qss.replace("combo_chevron_light.svg", "combo_chevron_dark.svg")
    return qss.replace("background: #FFFFFF;", "background: #2D2D2D;")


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
    "TEXT": DARK_TOKENS["TEXT"],
    "MUTED": DARK_TOKENS["MUTED"],
    "ACCENT": DARK_TOKENS["ACCENT"],
    "ACCENT_SOFT": _DARK_QSS_REPLACEMENTS["#E6EEFD"],
    "WARN": _DARK_QSS_REPLACEMENTS["#C0392B"],
    "WARN_SOFT": _DARK_QSS_REPLACEMENTS["#FBEAE8"],
    "HOVER": _DARK_QSS_REPLACEMENTS["#F0F0F0"],
    "SURFACE": DARK_TOKENS["SURFACE"],
    "BORDER": _DARK_QSS_REPLACEMENTS["#C8C8C8"],
    "BORDER_SOFT": _DARK_QSS_REPLACEMENTS["#E3E3E3"],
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


# -- 菜单栏 / 下拉菜单：系统原生风格 -----------------------------------------
# F_HamLog 没有给菜单写样式，菜单（含右键菜单）直接用 Windows 11 原生观感：
# 浅灰圆角面板、带阴影、对勾没有方框、悬停是圆角浅灰条。本程序整体用
# Fusion 画控件，所以只为 QMenuBar / QMenu 单独套上 windows11 样式；
# 其它控件不受影响，深浅色仍由调色板控制。
def _round_menu_corners(widget) -> None:
    """让菜单弹窗在 Windows 11 下也有原生圆角和 DWM 阴影。

    应用整体是 Fusion 样式，只有菜单套了 windows11；Qt 只在应用级为该样式
    打开圆角，所以这里直接给弹出菜单的窗口设 ``DWMWA_WINDOW_CORNER_PREFERENCE``。
    其它系统或旧版 Windows 不支持时静默跳过。
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        preference = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(int(widget.winId())),
            33,  # DWMWA_WINDOW_CORNER_PREFERENCE
            ctypes.byref(preference),
            ctypes.sizeof(preference),
        )
    except Exception:  # noqa: BLE001  拿不到窗口句柄或系统不支持就保持方形
        pass


class _NativeMenuFilter(QObject):
    """菜单和菜单栏首次显示 / 抛光前切到原生样式。"""

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Polish, QEvent.Show) and isinstance(
            watched, (QMenu, QMenuBar)
        ):
            if not watched.property("nativeMenuStyle"):
                # 先打标记再换样式：setStyle 会再次触发 Polish，避免递归
                watched.setProperty("nativeMenuStyle", True)
                for name in ("windows11", "windowsvista"):
                    style = QStyleFactory.create(name)
                    if style is not None:
                        watched.setStyle(style)
                        # 样式对象挂在菜单下面，随菜单一起销毁，不在模块里留全局引用
                        style.setParent(watched)
                        break
            if event.type() == QEvent.Show and isinstance(watched, QMenu):
                _round_menu_corners(watched)
        return False


def style_native_progress(bar) -> None:
    """给单个 QProgressBar 套 Windows 11 原生样式（细线进度 + 右侧百分比文字）。

    应用整体是 Fusion，默认进度条又粗又带斜纹；模板的进度条是系统细线样式，
    所以只为进度条单独切到 windows11（回退 windowsvista），其余控件不受影响。
    """
    for name in ("windows11", "windowsvista"):
        style = QStyleFactory.create(name)
        if style is not None:
            bar.setStyle(style)
            # 样式对象挂在进度条下面，随控件一起销毁，避免悬空
            style.setParent(bar)
            bar.setProperty("nativeProgressStyle", True)
            return


def _install_menu_style(app: QApplication) -> None:
    if app.property("nativeMenuFilter"):
        return
    app.installEventFilter(_NativeMenuFilter(app))
    app.setProperty("nativeMenuFilter", True)


def apply_theme(app: QApplication, dark: bool) -> bool:
    """一次换掉调色板、样式表和自绘颜色；尺寸规则不变，只换颜色。"""
    global _CURRENT_COLORS
    _CURRENT_COLORS = _DARK_COLORS if dark else _CUSTOM_COLORS
    app.setPalette(palette(dark))
    app.setStyleSheet(stylesheet(dark))
    _install_menu_style(app)
    return dark
