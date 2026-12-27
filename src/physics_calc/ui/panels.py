"""主窗口里的六个面板：输入、计算、历史记录、公式表、单位表、赋值。"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from PySide6.QtCore import QEvent, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QSizePolicy,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QPlainTextEdit,
    QProgressBar,
    QRadioButton,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import storage
from ..core.command import (
    Assignment,
    Command,
    Outcome,
    ResultRow,
    parse_command,
)
from ..core.library import Formula, from_si, get_library, to_si, var_name
from ..core.numbers import format_decimal, fraction_text, parse_number
from . import theme
from .contextmenu import enable_long_press
from .mathrender import MathDelegate


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
#: 输入框下方的快捷键：键盘上不好找的符号，点一下插到光标处
QUICK_KEYS = ("+", "−", "×", "÷", "=", "(", ")", "√")


def mono_font(size: int = 11, bold: bool = False) -> QFont:
    font = QFont()
    font.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"])
    font.setPointSize(size)
    font.setBold(bold)
    return font


def _show_hint(label: QLabel, text: str) -> None:
    """提示文字只显示一行摘要，完整内容放 tooltip，避免长公式把窄屏撑宽。"""
    shown = text if len(text) <= 30 else text[:30] + "…"
    label.setToolTip(text)
    label.setText(shown)


def copy_hint(text: str) -> str:
    """复制成功提示：PC 与手机端使用同一格式。"""
    text = (text or "").strip()
    shown = text if len(text) <= 20 else text[:20] + "…"
    return f"已复制「{shown}」。"


def _polish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def fit_dialog(dialog: QDialog, preferred_width: int = 460) -> None:
    """把对话框压进屏幕可用区域，宽屏上仍是原来的样子。

    手机上「新增公式」「新增单位」这类表单原来写死 420/360 的最小宽度，
    比 360~411dp 的屏幕还宽，弹出来左右两边直接被切掉、按钮点不到。
    这里同时按屏幕和父窗口（桌面上预览手机界面时父窗口很窄）收窄，
    表单行挤不下会自动变成「标签在上、输入框在下」。
    """
    screen = dialog.screen() or QGuiApplication.primaryScreen()
    limit = preferred_width
    if screen is not None:
        limit = min(limit, screen.availableGeometry().width() - 32)
    parent = dialog.parentWidget()
    if parent is not None and parent.isVisible():
        limit = min(limit, parent.width() - 20)
    limit = max(260, limit)
    dialog.setMinimumWidth(min(dialog.minimumWidth(), limit))
    dialog.setMaximumWidth(limit)
    dialog.resize(limit, max(140, dialog.sizeHint().height()))


def _right(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    entry = QFont(mono_font(11))
    item.setFont(entry)
    return item


# ---------------------------------------------------------------------------
# 输入
# ---------------------------------------------------------------------------
class InputPanel(QWidget):
    submitted = Signal(str)
    helpRequested = Signal()
    settingsRequested = Signal()
    choiceChanged = Signal(int, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._history: list[str] = []
        self._cursor = 0
        self._draft = ""
        #: 由主窗口提供已赋值的字母，供预览时解析 x+b 这类写法
        self.env_source = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.edit = QLineEdit()
        self.edit.setObjectName("CommandEdit")
        self.edit.setFont(mono_font(12))
        self.edit.setClearButtonEnabled(True)
        self.edit.returnPressed.connect(self.submit)
        self.edit.textChanged.connect(lambda _text: self._timer.start())
        self.edit.installEventFilter(self)
        layout.addWidget(self.edit)

        self.preview = QLabel()
        self.preview.setObjectName("Preview")
        self.preview.setWordWrap(True)
        self.preview.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)

        self.choice_host = QWidget()
        self.choice_layout = QVBoxLayout(self.choice_host)
        self.choice_layout.setContentsMargins(0, 0, 0, 0)
        self.choice_layout.setSpacing(4)
        self.choice_host.hide()

        # 选项紧贴在已知量右侧，空间不足时整行换到下一行，不压缩文字
        layout.addWidget(self.preview)
        choice_row = QHBoxLayout()
        choice_row.setContentsMargins(0, 0, 0, 0)
        choice_row.addStretch(1)
        choice_row.addWidget(self.choice_host, 0)
        layout.addLayout(choice_row)
        self.choice_row = choice_row

        # 手机键盘上的符号不好找，在输入框下面给一排快捷键
        self.keypad = QWidget()
        keypad_row = QHBoxLayout(self.keypad)
        keypad_row.setContentsMargins(0, 0, 0, 0)
        keypad_row.setSpacing(4)
        for key in QUICK_KEYS:
            button = QPushButton(key)
            button.setObjectName("Key")
            button.setMinimumHeight(40)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            # 不抢输入框的焦点，否则手机上键盘会收回去
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda _checked=False, text=key: self.insert_text(text))
            keypad_row.addWidget(button)
        self.keypad.hide()
        layout.addWidget(self.keypad)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.run_button = QPushButton("计算")
        self.run_button.setObjectName("Primary")
        self.run_button.clicked.connect(self.submit)
        row.addWidget(self.run_button)
        self.help_button = QPushButton("语法")
        # 与「计算」用同一套内边距，两个按钮的字号、高度一致
        self.help_button.setObjectName("Secondary")
        self.help_button.clicked.connect(self.helpRequested)
        row.addWidget(self.help_button)
        self.settings_button = QPushButton("设置")
        self.settings_button.setObjectName("Secondary")
        self.settings_button.clicked.connect(self.settingsRequested)
        row.addWidget(self.settings_button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        self.button_row = row

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.refresh_preview)
        self.refresh_preview()

    # -- 对外 -------------------------------------------------------------
    def submit(self) -> None:
        text = self.edit.text().strip()
        if text:
            self.submitted.emit(text)

    def set_text(self, text: str, *, focus: bool = True) -> None:
        self.edit.setText(text)
        if focus:
            self.edit.setFocus()
        self.edit.setCursorPosition(len(text))

    def insert_text(self, text: str) -> None:
        """像正常输入一样，在光标处插入文字（有选中内容则替换），并定位到插入内容之后。"""
        edit = self.edit
        edit.insert(text)
        edit.setFocus()

    def set_keypad_visible(self, enabled: bool = True) -> None:
        """只控制快捷符号排的显隐，不改按钮尺寸。"""
        self.keypad.setVisible(bool(enabled))

    def set_desktop_mode(self) -> None:
        """桌面端：符号排紧跟「语法」按钮，小方块；不显示「设置」（菜单里有）。"""
        self.settings_button.hide()
        # 把符号排并入按钮所在的那一行，位于语法之后
        self.layout().removeWidget(self.keypad)
        self.button_row.insertWidget(2, self.keypad)
        self.keypad.setVisible(True)
        for button in self.keypad.findChildren(type(self.run_button)):
            if button.objectName() == "Key":
                button.setProperty("compact", "true")
                button.setMinimumHeight(28)
                button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                button.style().unpolish(button)
                button.style().polish(button)

    def set_mobile_order(self) -> None:
        """手机端把输入区重排成：预览 → 符号行 → 按钮行 → 输入框（贴底）。

        这样软键盘弹出时，输入框紧贴键盘上沿，两行按钮在输入框**上方**，
        不会被键盘盖住，也不会互相遮挡。桌面端顺序不变。
        """
        layout = self.layout()
        # 先把所有项摘出来（takeAt 只移除布局项，不销毁 widget/layout）
        # 需要保留的引用：preview / choice_row / keypad / button_row / edit
        while layout.count():
            layout.takeAt(layout.count() - 1)
        # 按新顺序放回；末尾不再加弹簧，输入区高度由内容决定
        layout.addWidget(self.preview)
        layout.addLayout(self.choice_row)
        layout.addWidget(self.keypad)
        layout.addLayout(self.button_row)
        layout.addWidget(self.edit)

    def set_touch_mode(self, enabled: bool = True) -> None:
        """手机上把「计算」「语法」做成同样大小，并且够手指点。"""
        self.set_keypad_visible(enabled)
        if enabled:
            self.set_mobile_order()
            self.keypad.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            for button in self.keypad.findChildren(QPushButton, "Key"):
                button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        for button in (self.run_button, self.help_button, self.settings_button):
            # 动态属性交给 QSS 的 [touch="true"] 规则保证最小高度；polish 一次让
            # 样式立即生效，否则应用全局样式表时会把显式 minimumHeight 覆盖掉
            button.setProperty("touch", "true" if enabled else "false")
            button.setMinimumHeight(44 if enabled else 22)
            button.setSizePolicy(
                QSizePolicy.Expanding if enabled else QSizePolicy.Minimum,
                QSizePolicy.Fixed,
            )
            button.style().unpolish(button)
            button.style().polish(button)
        if enabled:
            # 三个按钮等分整行，尾部那根弹簧不再占位
            for index in range(3):
                self.button_row.setStretch(index, 1)
            self.button_row.setStretch(3, 0)

    def set_ambiguities(self, items) -> None:
        """只有数值和单位时，让用户确认它属于哪个物理量。"""
        while self.choice_layout.count():
            item = self.choice_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        if not items:
            self.choice_host.hide()
            return
        for ambiguity in items:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            if len(items) > 1:
                token = f"{format_decimal(ambiguity.value)} {ambiguity.unit}".strip()
                row.addWidget(QLabel(f"{token} 属于"))
            group = QButtonGroup(line)
            for symbol in ambiguity.candidates:
                name = var_name(symbol)
                text = f"{symbol} {name}" if name and name != symbol else symbol
                button = QRadioButton(text)
                button.setToolTip(f"{name}（{symbol}）" if name else symbol)
                button.setChecked(symbol == ambiguity.chosen)
                button.setMinimumWidth(button.sizeHint().width())
                button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                button.toggled.connect(
                    lambda checked, index=ambiguity.index, key=symbol: checked
                    and self.choiceChanged.emit(index, key)
                )
                group.addButton(button)
                row.addWidget(button)
            row.addStretch(1)
            self.choice_layout.addWidget(line)
        self.choice_host.show()

    def set_history(self, items: list[str]) -> None:
        self._history = list(items)
        self._cursor = 0

    # -- 预览 -------------------------------------------------------------
    def refresh_preview(self) -> None:
        text = self.edit.text().strip()
        if not text:
            self._set_preview("", error=False)
            return
        values, units = self.env_source() if self.env_source else ({}, {})
        try:
            command = parse_command(text, values, None, units)
        except Exception:  # noqa: BLE001  输入过程中不打扰，回车时再报错
            self._set_preview("", error=False)
            return
        if command.error:
            self._set_preview("", error=False)
            return
        if command.equations:
            if len(command.equations) > 1 or command.system:
                names = "；".join(command.equations)
                self._set_preview(f"联立求解（{len(command.equations)} 个方程）：{names}", error=False)
            else:
                self._set_preview(f"方程求解：{text}", error=False)
            return
        if command.conversion is not None:
            value, unit, targets = command.conversion
            self._set_preview(
                f"单位换算：{format_decimal(value)} {unit} 换算为 {'、'.join(targets)}", error=False
            )
            return
        parts: list[str] = []
        if command.known:
            parts.append("已知量：" + "、".join(command.labels))
        if command.variables:
            parts.append("变量：" + "、".join(item.letter for item in command.variables.values()))
        if command.sums:
            parts.append("算式：" + "、".join(item[0] for item in command.sums))
        if command.targets:
            parts.append("求解目标：" + "、".join(command.targets))
        if not parts:
            self._set_preview("", error=False)
            return
        self._set_preview("　　".join(parts), error=False)

    def _set_preview(self, text: str, *, error: bool) -> None:
        self.preview.setObjectName("PreviewError" if error else "Preview")
        self.preview.setText(text)
        _polish(self.preview)

    # -- 历史导航 ---------------------------------------------------------
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.edit and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Up:
                self._navigate(1)
                return True
            if event.key() == Qt.Key_Down:
                self._navigate(-1)
                return True
        return super().eventFilter(obj, event)

    def _navigate(self, step: int) -> None:
        if not self._history:
            return
        if self._cursor == 0:
            self._draft = self.edit.text()
        target = max(0, min(len(self._history), self._cursor + step))
        if target == self._cursor:
            return
        self._cursor = target
        text = self._draft if target == 0 else self._history[target - 1]
        self.edit.setText(text)
        self.edit.setCursorPosition(len(text))


# ---------------------------------------------------------------------------
# 计算
# ---------------------------------------------------------------------------
COLUMNS = ["量", "数值", "分数", "单位", "依据"]


def result_text(row: ResultRow, *, spaced: bool = False) -> str:
    """把一行结果写成可复制的文本。

    纯数值算式（``1+1``、``√2``）没有物理量符号，不能留下孤零零的 ``= 4``；
    没有单位时也不该多出一个空格。
    """
    unit = f" {row.unit}" if row.unit else ""
    value = f"{row.decimal}{unit}"
    if not row.symbol:
        return value
    return f"{row.symbol} = {value}" if spaced else f"{row.symbol}={value}"


class ResultsPanel(QWidget):
    choiceRequested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.rows: list[ResultRow] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(False)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tree.setMinimumHeight(90)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        enable_long_press(self.tree, self._context_menu)  # 手机上长按等效于右键
        # 单击只选中，不复制；复制走右键菜单里的显式复制项
        self.tree.itemSelectionChanged.connect(self._update_hint)

        header = self.tree.header()
        for index, width in enumerate((150, 96, 64, 44)):
            header.setSectionResizeMode(index, QHeaderView.Interactive)
            self.tree.setColumnWidth(index, width)
        # 「依据」占满剩余宽度，算式（含分数线）才不会被挤没
        header.setSectionResizeMode(4, QHeaderView.Stretch)

        self._math = MathDelegate(self.tree)
        for column in (2, 4):
            self.tree.setItemDelegateForColumn(column, self._math)

        self.placeholder = QLabel("暂无结果")
        self.placeholder.setObjectName("Placeholder")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)

        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.notes.setMaximumHeight(64)

        self.warnings = QLabel()
        self.warnings.setObjectName("Error")
        # 颜色交给 QLabel#Error 的 QSS，深色模式会自动换成亮红；这里只加粗
        self.warnings.setStyleSheet("font-weight: 700;")
        self.warnings.setWordWrap(True)
        self.warnings.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.warnings.setMaximumHeight(66)

        layout.addWidget(self.placeholder, 1)
        layout.addWidget(self.tree, 1)

        # 状态行与历史记录的列表同底色，与上方的表格连成一块
        self.notebar = QWidget()
        self.notebar.setObjectName("NoteBar")
        notebar_layout = QVBoxLayout(self.notebar)
        notebar_layout.setContentsMargins(8, 4, 8, 4)
        notebar_layout.setSpacing(2)
        notebar_layout.addWidget(self.notes)
        self.hint = QLabel("")
        self.hint.setObjectName("CopiedHint")
        self.hint.setWordWrap(True)
        self.hint.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        notebar_layout.addWidget(self.hint)

        notebar_layout.addWidget(self.warnings)
        layout.addWidget(self.notebar)
        self.tree.hide()

        # 同一物理量有多条算式时，选项放在结果表「上方」：
        # 先决定用哪条算式，再看算出来的表，视线不用往下跑
        self.choice_host = QWidget(self)
        self.choice_host.setObjectName("ChoiceBar")
        self.choice_layout = QVBoxLayout(self.choice_host)
        self.choice_layout.setContentsMargins(10, 7, 10, 7)
        self.choice_layout.setSpacing(3)
        self.choice_host.hide()
        layout.insertWidget(0, self.choice_host)

    # -- 显示 -------------------------------------------------------------
    def show_outcome(self, outcome: Outcome, *, origin: str = "") -> None:
        self.rows = list(outcome.rows)
        self.tree.clear()
        if outcome.error:
            self._show_placeholder(outcome.error, error=True)
            self.notes.setText(origin)
            self.warnings.setText("")
            self.warnings.setVisible(False)
            self.set_formula_choices({})
            return
        if not self.rows:
            self._show_placeholder("暂无结果", error=False)
        else:
            self.placeholder.hide()
            self.tree.show()
            self._fill_tree()
        self.notes.setToolTip("\n".join(outcome.notes))
        warnings = "\n".join(outcome.warnings)
        self.warnings.setText(warnings)
        self.warnings.setToolTip(warnings)
        self.warnings.setVisible(bool(warnings))
        # 一切正常就只显示「正常」，详细推导放在提示里；从历史里翻出来的写明来源
        self.notes.setText(
            origin or ("" if warnings else ("正常" if self.rows else ""))
        )
        self.set_formula_choices(outcome.choices, outcome.picks)

    def set_formula_choices(
        self,
        choices: dict[str, list[tuple[str, str, Fraction]]],
        picks: dict[str, str] | None = None,
    ) -> None:
        """为「一个量、多条算式」的情形给出单选按钮。

        ``choices`` 的顺序由公式库决定，固定不变；``picks`` 只用来勾选当前采用的那条，
        这样点了哪个选项，选项也不会在列表里换位置。
        """
        picks = picks or {}
        while self.choice_layout.count():
            item = self.choice_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        if not choices:
            self.choice_host.hide()
            return
        for symbol, options in choices.items():
            block = QWidget()
            column = QVBoxLayout(block)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(QLabel(f"{symbol} 使用"))
            group = QButtonGroup(block)
            picked = picks.get(symbol)
            # 勾当前采用的那条；找不到就退回第一条。setChecked 必须在连信号之前，
            # 否则重建界面时会误发一次 choiceRequested，触发多余的重算
            checked_index = 0
            for index, (equation, _pretty, _value) in enumerate(options):
                if picked and equation == picked:
                    checked_index = index
                    break
            for index, (equation, pretty, _value) in enumerate(options):
                button = QRadioButton(pretty)
                button.setChecked(index == checked_index)
                button.setMinimumWidth(button.sizeHint().width())
                button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                button.toggled.connect(
                    lambda checked, key=symbol, eq=equation: checked
                    and self.choiceRequested.emit(key, eq)
                )
                group.addButton(button)
                column.addWidget(button)
            self.choice_layout.addWidget(block)
        self.choice_host.show()

    def clear(self) -> None:
        self.rows = []
        self.tree.clear()
        self.notes.setText("")
        self.warnings.setText("")
        self.warnings.setVisible(False)
        self.set_formula_choices({})
        self._show_placeholder("暂无结果", error=False)

    def _show_placeholder(self, text: str, *, error: bool) -> None:
        self.placeholder.setObjectName("Error" if error else "Placeholder")
        self.placeholder.setText(text)
        self.placeholder.show()
        self.tree.hide()
        _polish(self.placeholder)

    def _fill_tree(self) -> None:
        for row in self.rows:
            label = row.name if (not row.symbol or row.name == row.symbol) else f"{row.name}（{row.symbol}）"
            item = QTreeWidgetItem(
                [
                    label,
                    row.decimal,
                    row.fraction or "—",
                    row.unit,
                    row.source,
                ]
            )
            item.setData(0, Qt.UserRole, row)
            item.setToolTip(4, row.detail or row.source)
            item.setToolTip(1, result_text(row, spaced=True))
            for column in (1, 2):
                item.setTextAlignment(column, Qt.AlignRight | Qt.AlignVCenter)
                item.setFont(column, mono_font(11))
            if row.is_target:
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
            self.tree.addTopLevelItem(item)

    def current_row(self) -> ResultRow | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        row = item.data(0, Qt.UserRole)
        return row if isinstance(row, ResultRow) else None

    def select_first_derived(self) -> None:
        for index, row in enumerate(self.rows):
            if not row.is_known:
                self.tree.setCurrentItem(self.tree.topLevelItem(index))
                return
        if self.rows:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def _update_hint(self) -> None:
        row = self.current_row()
        if row is None:
            return
        unit = f" {row.unit}" if row.unit else ""
        text = result_text(row, spaced=True)
        window = self.window()
        if hasattr(window, "statusBar"):
            window.statusBar().showMessage(text, 6000)

    def _flash(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        _show_hint(self.hint, copy_hint(text))
        QTimer.singleShot(2400, self.hint.clear)

    # -- 右键菜单 ---------------------------------------------------------
    def _context_menu(self, position) -> None:
        item = self.tree.itemAt(position)
        if item is None:
            return
        self.tree.setCurrentItem(item)
        row = item.data(0, Qt.UserRole)
        if not isinstance(row, ResultRow):
            return

        menu = QMenu(self)
        copy_value = menu.addAction("复制数值")
        copy_form = menu.addAction(f"复制「{result_text(row)}」")
        unit_menu = menu.addMenu("显示单位")
        unit_actions: dict[object, str] = {}
        units = get_library().units_of(row.dimension) if row.dimension else []
        for unit in units:
            action = unit_menu.addAction(unit)
            action.setCheckable(True)
            action.setChecked(unit == row.unit)
            unit_actions[action] = unit
        unit_menu.setEnabled(bool(units))
        menu.addSeparator()
        assign = menu.addAction("赋给字母…")
        copy_all = menu.addAction("复制全部结果")

        chosen = menu.exec(self.tree.viewport().mapToGlobal(position))
        if chosen is None:
            return
        if chosen is copy_value:
            value_text = f"{row.decimal} {row.unit}".strip()
            QGuiApplication.clipboard().setText(value_text)
            _show_hint(self.hint, copy_hint(value_text))
            QTimer.singleShot(2400, self.hint.clear)
        elif chosen is copy_form:
            self._flash(result_text(row))
        elif chosen is assign:
            self._ask_assign()
        elif chosen is copy_all:
            lines = [result_text(r, spaced=True) for r in self.rows]
            QGuiApplication.clipboard().setText("\n".join(lines))
            _show_hint(self.hint, f"已复制 {len(lines)} 行结果。")
            QTimer.singleShot(2400, self.hint.clear)
        elif chosen in unit_actions:
            self.change_unit(item, row, unit_actions[chosen])

    def change_unit(self, item: QTreeWidgetItem, row: ResultRow, unit: str) -> None:
        if row.value_si is None or unit == row.unit:
            return
        row.unit = unit
        row.value = from_si(row.value_si, unit)
        item.setText(1, row.decimal)
        item.setText(2, row.fraction or "—")
        item.setText(3, unit)
        item.setToolTip(1, f"{row.symbol} = {row.decimal} {row.unit}".strip())

    def _ask_assign(self) -> None:
        row = self.current_row()
        if row is None:
            return
        window = self.window()
        if hasattr(window, "assign_current"):
            window.assign_current()


# ---------------------------------------------------------------------------
# 历史记录
# ---------------------------------------------------------------------------
def _fraction_to_json(value: Fraction | None):
    return None if value is None else str(value)


def _fraction_from_json(value) -> Fraction | None:
    if value is None:
        return None
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        return None


def _row_to_json(row: ResultRow) -> dict:
    return {
        "symbol": row.symbol,
        "name": row.name,
        "value": str(row.value),
        "unit": row.unit,
        "dimension": row.dimension,
        "source": row.source,
        "detail": row.detail,
        "exact": row.exact,
        "is_known": row.is_known,
        "is_target": row.is_target,
        "value_si": _fraction_to_json(row.value_si),
        "text": row.text,
        "exact_text": row.exact_text,
    }


def _row_from_json(data: dict) -> ResultRow | None:
    if not isinstance(data, dict):
        return None
    value = _fraction_from_json(data.get("value"))
    if value is None:
        return None

    def text(key: str) -> str:
        item = data.get(key)
        return str(item) if item is not None else ""

    return ResultRow(
        symbol=text("symbol"),
        name=text("name"),
        value=value,
        unit=text("unit"),
        dimension=text("dimension"),
        source=text("source"),
        detail=text("detail"),
        exact=bool(data.get("exact", True)),
        is_known=bool(data.get("is_known", False)),
        is_target=bool(data.get("is_target", False)),
        value_si=_fraction_from_json(data.get("value_si")),
        text=text("text"),
        exact_text=text("exact_text"),
    )


def _outcome_to_json(outcome: Outcome | None):
    if outcome is None:
        return None
    return {
        "kind": outcome.kind,
        "rows": [_row_to_json(row) for row in outcome.rows],
        "notes": list(outcome.notes),
        "warnings": list(outcome.warnings),
        "error": outcome.error,
        "env": {key: str(value) for key, value in outcome.env.items()},
        "choices": {
            key: [[equation, pretty, str(value)] for equation, pretty, value in options]
            for key, options in outcome.choices.items()
        },
        "picks": dict(outcome.picks),
    }


def _outcome_from_json(data, text: str) -> Outcome | None:
    if not isinstance(data, dict):
        return None
    rows = []
    for item in data.get("rows") or []:
        row = _row_from_json(item)
        if row is not None:
            rows.append(row)
    env: dict[str, Fraction] = {}
    for key, raw in (data.get("env") or {}).items():
        value = _fraction_from_json(raw)
        if value is not None:
            env[str(key)] = value
    choices: dict[str, list[tuple[str, str, Fraction]]] = {}
    for key, options in (data.get("choices") or {}).items():
        parsed: list[tuple[str, str, Fraction]] = []
        for item in options or []:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            value = _fraction_from_json(item[2])
            if value is not None:
                parsed.append((str(item[0]), str(item[1]), value))
        if parsed:
            choices[str(key)] = parsed
    error = data.get("error")
    return Outcome(
        kind=str(data.get("kind") or "calc"),
        command=Command(raw=text),
        rows=rows,
        notes=[str(item) for item in (data.get("notes") or [])],
        warnings=[str(item) for item in (data.get("warnings") or [])],
        error=str(error) if error else None,
        env=env,
        choices=choices,
        picks={str(key): str(value) for key, value in (data.get("picks") or {}).items()},
    )


@dataclass
class HistoryEntry:
    """一条历史：原始输入、结果摘要、时间，以及当时算出来的结果快照。

    快照留着点击时「同步显示」用：不用重算，看到的就是当初那一次的结果，
    即使用户后来改过常量或变量也不会对不上。快照同时写入本地 history.json，
    下次启动时原样恢复。
    """

    text: str
    summary: str
    ok: bool = True
    stamp: str = ""
    outcome: Outcome | None = None

    def to_json(self) -> dict:
        return {
            "text": self.text,
            "summary": self.summary,
            "ok": self.ok,
            "stamp": self.stamp,
            "outcome": _outcome_to_json(self.outcome),
        }

    @classmethod
    def from_json(cls, data: dict) -> "HistoryEntry | None":
        if not isinstance(data, dict):
            return None
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            return None
        return cls(
            text=text,
            summary=str(data.get("summary") or ""),
            ok=bool(data.get("ok", True)),
            stamp=str(data.get("stamp") or ""),
            outcome=_outcome_from_json(data.get("outcome"), text),
        )


class HistoryDelegate(QStyledItemDelegate):
    """把每条历史画成一张卡片：上行算式、下行结果、右上角时间。

    用自绘而不是 setItemWidget，是为了 200 条历史也只要一次绘制，
    手机上滚动时不会一卡一卡的。
    """

    ROW_HEIGHT = 54

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text_font = mono_font(10)
        self.summary_font = QFont()
        self.summary_font.setPointSize(9)
        self.time_font = QFont()
        self.time_font.setPointSize(8)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(0, self.ROW_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802
        entry = index.data(Qt.UserRole)
        if not isinstance(entry, HistoryEntry):
            super().paint(painter, option, index)
            return

        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        rect = QRectF(option.rect.adjusted(3, 2, -3, -3))

        # 用当前主题的颜色，别用写死的浅色常量，否则深色模式下卡片还是白底
        if selected:
            fill, border = QColor(theme.color("ACCENT_SOFT")), QColor(theme.color("ACCENT"))
        elif not entry.ok:
            fill, border = QColor(theme.color("WARN_SOFT")), QColor(theme.color("WARN"))
        elif hovered:
            fill, border = QColor(theme.color("HOVER")), QColor(theme.color("BORDER"))
        else:
            fill, border = QColor(theme.color("SURFACE")), QColor(theme.color("BORDER_SOFT"))

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(border, 1))
        painter.setBrush(fill)
        radius = theme.RADIUS_CARD
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        left = rect.left() + 12
        right = rect.right() - 10
        top = rect.top() + 7

        stamp_width = 0.0
        if entry.stamp:
            stamp_metrics = QFontMetricsF(self.time_font)
            stamp_width = stamp_metrics.horizontalAdvance(entry.stamp)
            painter.setFont(self.time_font)
            painter.setPen(QColor(theme.color("MUTED")))
            painter.drawText(
                QRectF(right - stamp_width - 2, top, stamp_width + 2, stamp_metrics.height()),
                Qt.AlignRight | Qt.AlignVCenter,
                entry.stamp,
            )

        # 上行：算式
        text_metrics = QFontMetricsF(self.text_font)
        width = max(24.0, right - left - (stamp_width + 10 if stamp_width else 0.0))
        painter.setFont(self.text_font)
        painter.setPen(QColor(theme.color("TEXT")))
        painter.drawText(
            QRectF(left, top, width, text_metrics.height()),
            Qt.AlignLeft | Qt.AlignVCenter,
            text_metrics.elidedText(entry.text, Qt.ElideRight, width),
        )

        # 下行：结果摘要
        summary_metrics = QFontMetricsF(self.summary_font)
        width = max(24.0, right - left)
        painter.setFont(self.summary_font)
        painter.setPen(QColor(theme.color("WARN" if not entry.ok else "MUTED")))
        painter.drawText(
            QRectF(
                left,
                top + text_metrics.height() + 2,
                width,
                summary_metrics.height(),
            ),
            Qt.AlignLeft | Qt.AlignVCenter,
            summary_metrics.elidedText(entry.summary, Qt.ElideRight, width),
        )
        painter.restore()


class HistoryPanel(QWidget):
    """历史记录。

    单击只把这条的结果显示到「计算」面板（不重算、不改输入框内容以外的东西），
    双击才是「填入输入框并重新计算」。
    """

    replay = Signal(str)
    previewRequested = Signal(object)  # HistoryEntry
    copied = Signal(str)

    LIMIT = 200

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.items: list[str] = []
        self.entries: list[HistoryEntry] = []
        self._last_activate = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.list = QListWidget()
        self.list.setObjectName("HistoryList")
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.setMouseTracking(True)
        self.list.viewport().setAttribute(Qt.WA_Hover, True)
        self.list.setItemDelegate(HistoryDelegate(self.list))
        self.list.itemClicked.connect(self._on_clicked)
        self.list.itemDoubleClicked.connect(self._on_activated)
        self.list.itemActivated.connect(self._on_activated)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        enable_long_press(self.list, self._context_menu)  # 手机上长按等效于右键

        self.empty = QLabel("暂无记录")
        self.empty.setObjectName("HistoryEmpty")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.list)
        self.stack.addWidget(self.empty)
        layout.addWidget(self.stack, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.hint = QLabel("")
        self.hint.setObjectName("Section")
        row.addWidget(self.hint)
        row.addStretch(1)
        self.clear_button = QPushButton("清空")
        self.clear_button.setObjectName("Ghost")
        self.clear_button.clicked.connect(self.clear)
        row.addWidget(self.clear_button)
        layout.addLayout(row)

        self._load()
        self._refresh_state()

    # -- 数据 -------------------------------------------------------------
    @staticmethod
    def _make_item(entry: HistoryEntry) -> QListWidgetItem:
        item = QListWidgetItem()
        item.setData(Qt.UserRole, entry)
        item.setToolTip(f"{entry.text}\n{entry.summary}".strip())
        return item

    def _load(self) -> None:
        """从用户目录恢复上次的历史；坏数据逐条跳过，不影响其余记录。"""
        for data in storage.load_history():
            entry = HistoryEntry.from_json(data)
            if entry is None:
                continue
            self.items.append(entry.text)
            self.entries.append(entry)
            self.list.addItem(self._make_item(entry))
        while len(self.entries) > self.LIMIT:
            self.items.pop()
            self.entries.pop()
            self.list.takeItem(self.list.count() - 1)

    def _save(self) -> None:
        storage.save_history([entry.to_json() for entry in self.entries])

    def add(
        self,
        text: str,
        summary: str,
        *,
        ok: bool = True,
        outcome: Outcome | None = None,
    ) -> None:
        text = text.strip()
        if not text:
            return
        # 重复的算式挪到最前面，不重复占位
        if text in self.items:
            index = self.items.index(text)
            self.items.pop(index)
            self.entries.pop(index)
            self.list.takeItem(index)

        entry = HistoryEntry(
            text=text,
            summary=summary,
            ok=ok,
            stamp=datetime.now().strftime("%H:%M"),
            outcome=copy.deepcopy(outcome) if outcome is not None else None,
        )
        self.items.insert(0, text)
        self.entries.insert(0, entry)
        item = self._make_item(entry)
        self.list.insertItem(0, item)

        while self.list.count() > self.LIMIT:
            self.list.takeItem(self.list.count() - 1)
            self.items.pop()
            self.entries.pop()
        # 新记录对应「计算」面板里刚显示的结果，选中它，高亮不会停在相邻的旧卡片上
        self.list.setCurrentItem(item)
        self._save()
        self._refresh_state()

    def clear(self) -> None:
        self.items.clear()
        self.entries.clear()
        self.list.clear()
        self._save()
        self._refresh_state()

    def _refresh_state(self) -> None:
        count = len(self.entries)
        self.stack.setCurrentWidget(self.list if count else self.empty)
        self.hint.setText(f"共 {count} 条 · 单击查看" if count else "")
        self.clear_button.setEnabled(bool(count))

    def _remove(self, item: QListWidgetItem) -> None:
        index = self.list.row(item)
        if index < 0:
            return
        self.list.takeItem(index)
        self.items.pop(index)
        self.entries.pop(index)
        self._save()
        self._refresh_state()

    # -- 交互 -------------------------------------------------------------
    def _on_clicked(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.UserRole)
        if isinstance(entry, HistoryEntry):
            self.previewRequested.emit(copy.deepcopy(entry))

    def _on_activated(self, item: QListWidgetItem) -> None:
        # 双击在部分平台上会同时触发 doubleClicked 与 activated，这里去一次重
        now = time.monotonic()
        if now - self._last_activate < 0.4:
            return
        self._last_activate = now
        self._replay(item)

    def _replay(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.UserRole)
        text = entry.text if isinstance(entry, HistoryEntry) else ""
        if text:
            self.replay.emit(str(text))

    def _context_menu(self, position) -> None:
        item = self.list.itemAt(position)
        entry = item.data(Qt.UserRole) if item is not None else None
        menu = QMenu(self)
        show = menu.addAction("显示结果")
        fill = menu.addAction("填入输入框并重算")
        menu.addSeparator()
        copy_text = menu.addAction("复制算式")
        copy_result = menu.addAction("复制结果")
        menu.addSeparator()
        remove = menu.addAction("删除")
        clear = menu.addAction("清空历史")
        for action in (show, fill, copy_text, copy_result, remove):
            action.setEnabled(isinstance(entry, HistoryEntry))
        chosen = menu.exec(self.list.viewport().mapToGlobal(position))
        if chosen is None or not isinstance(entry, HistoryEntry):
            if chosen is clear:
                self.clear()
            return
        if chosen is show:
            self.previewRequested.emit(copy.deepcopy(entry))
        elif chosen is fill:
            self._replay(item)
        elif chosen is copy_text:
            self.copied.emit(entry.text)
        elif chosen is copy_result:
            self.copied.emit(entry.summary)
        elif chosen is remove:
            self._remove(item)
        elif chosen is clear:
            self.clear()


# ---------------------------------------------------------------------------
# 公式表
# ---------------------------------------------------------------------------
class FormulaPanel(QWidget):
    formulaPicked = Signal(object)
    insertRequested = Signal(object)
    addRequested = Signal()
    deleteRequested = Signal(object)
    #: 单击公式就把等式复制到剪贴板（不用先点「插入」再自己复制）
    copied = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索公式、符号或分类")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["公式", "名称"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(False)
        self._math = MathDelegate(self.tree)
        self.tree.setItemDelegateForColumn(0, self._math)
        self.tree.setMinimumHeight(110)
        self.tree.setColumnWidth(0, 240)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Interactive)
        # 单击只选中，复制必须显式点「复制」按钮（或右键菜单）
        self.tree.currentItemChanged.connect(lambda *_args: None)
        self.tree.setMinimumHeight(90)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        enable_long_press(self.tree, self._context_menu)  # 手机上长按等效于右键
        layout.addWidget(self.tree, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        insert_button = QPushButton("插入")
        insert_button.setObjectName("Small")
        insert_button.setToolTip("把选中的公式填进输入框")
        insert_button.clicked.connect(self._insert_current)
        row.addWidget(insert_button)
        copy_button = QPushButton("复制")
        copy_button.setObjectName("Small")
        copy_button.setToolTip("复制选中的公式等式")
        copy_button.clicked.connect(self._copy_current)
        row.addWidget(copy_button)
        add_button = QPushButton("新增")
        add_button.setObjectName("Small")
        add_button.clicked.connect(self.addRequested)
        row.addWidget(add_button)
        delete_button = QPushButton("删除")
        delete_button.setObjectName("Small")
        delete_button.clicked.connect(self._delete_current)
        row.addWidget(delete_button)
        row.addStretch(1)
        self.hint = QLabel("")
        self.hint.setObjectName("CopiedHint")
        self.hint.setWordWrap(True)
        self.hint.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        row.addWidget(self.hint)
        layout.addLayout(row)

    def reload(self) -> None:
        self.tree.clear()
        for category, formulas in get_library().formulas_by_category():
            top = QTreeWidgetItem([category, ""])
            top.setFirstColumnSpanned(True)
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            for formula in formulas:
                child = QTreeWidgetItem([formula.pretty, formula.name])
                child.setData(0, Qt.UserRole, formula)
                child.setToolTip(0, formula.describe_symbols())
                top.addChild(child)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self._filter(self.search.text())

    def _filter(self, text: str) -> None:
        keyword = text.strip().lower()
        for index in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(index)
            row = self.tree.topLevelItem(index)
            visible = False
            for child_index in range(top.childCount()):
                child = top.child(child_index)
                formula = child.data(0, Qt.UserRole)
                haystack = f"{child.text(0)} {child.text(1)} {top.text(0)}".lower()
                if isinstance(formula, Formula):
                    haystack += " " + formula.symbols.__str__().lower()
                show = not keyword or keyword in haystack
                child.setHidden(not show)
                visible = visible or show
            row.setHidden(bool(keyword) and not visible)

    def _copy_item(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        """复制一条公式；只在点「复制」按钮或右键菜单时调用。"""
        formula = item.data(0, Qt.UserRole)
        if isinstance(formula, Formula):
            self.copied.emit(formula.equation)
            self._flash(formula.equation)

    def _copy_current(self) -> None:
        """「复制」按钮：复制当前选中的那条公式。"""
        item = self.tree.currentItem()
        if item is not None:
            self._copy_item(item)

    def _flash(self, text: str) -> None:
        """在按钮行右侧闪一下复制结果，手机上没有状态栏也看得见。"""
        _show_hint(self.hint, copy_hint(text))
        QTimer.singleShot(2400, self.hint.clear)

    def _insert_current(self) -> None:
        item = self.tree.currentItem()
        formula = item.data(0, Qt.UserRole) if item is not None else None
        if isinstance(formula, Formula):
            self.insertRequested.emit(formula)

    def _show_detail(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        return

    def _delete_current(self) -> None:
        item = self.tree.currentItem()
        formula = item.data(0, Qt.UserRole) if item is not None else None
        if isinstance(formula, Formula):
            self.deleteRequested.emit(formula)

    def _context_menu(self, position) -> None:
        item = self.tree.itemAt(position)
        formula = item.data(0, Qt.UserRole) if item is not None else None
        menu = QMenu(self)
        insert = menu.addAction("插入公式")
        use = menu.addAction("只填求解目标")
        copy = menu.addAction("复制等式")
        menu.addSeparator()
        add = menu.addAction("新增公式…")
        remove = menu.addAction("删除")
        insert.setEnabled(isinstance(formula, Formula))
        use.setEnabled(isinstance(formula, Formula))
        copy.setEnabled(isinstance(formula, Formula))
        remove.setEnabled(isinstance(formula, Formula))
        chosen = menu.exec(self.tree.viewport().mapToGlobal(position))
        if chosen is None:
            return
        if chosen is insert and isinstance(formula, Formula):
            self.insertRequested.emit(formula)
        elif chosen is use and isinstance(formula, Formula):
            self.formulaPicked.emit(formula)
        elif chosen is copy and isinstance(formula, Formula):
            self._copy_item(item)
        elif chosen is add:
            self.addRequested.emit()
        elif chosen is remove and isinstance(formula, Formula):
            self.deleteRequested.emit(formula)


# ---------------------------------------------------------------------------
# 单位表
# ---------------------------------------------------------------------------
class UnitPanel(QWidget):
    addRequested = Signal()
    deleteRequested = Signal(str)
    insertRequested = Signal(str)
    #: 单击表格里的某一格就复制这一格的内容（单位符号、数值、换算关系都行）
    copied = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.dimension = QComboBox()
        self.dimension.setMinimumWidth(110)
        self.dimension.currentIndexChanged.connect(self._on_dimension)
        top.addWidget(self.dimension)
        self.value = QLineEdit("1")
        self.value.setFixedWidth(80)
        self.value.setFont(mono_font(11))
        self.value.textChanged.connect(self._refresh)
        top.addWidget(self.value)
        self.unit = QComboBox()
        self.unit.setMinimumWidth(90)
        self.unit.currentTextChanged.connect(lambda _text: self._refresh())
        top.addWidget(self.unit)
        top.addStretch(1)
        layout.addLayout(top)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["单位", "该数值", "换算关系"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.table.setColumnWidth(0, 90)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        self.table.setColumnWidth(1, 110)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setMinimumHeight(110)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        enable_long_press(self.table, self._context_menu)  # 手机上长按等效于右键
        # 单击只选中，复制必须显式点「复制」按钮（或右键菜单）
        layout.addWidget(self.table, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        insert_button = QPushButton("插入")
        insert_button.setObjectName("Small")
        insert_button.setToolTip("把选中的单位接到输入框光标处")
        insert_button.clicked.connect(self._insert_current)
        row.addWidget(insert_button)
        copy_button = QPushButton("复制")
        copy_button.setObjectName("Small")
        copy_button.setToolTip("复制选中那一格的内容")
        copy_button.clicked.connect(self._copy_current)
        row.addWidget(copy_button)
        add_button = QPushButton("新增")
        add_button.setObjectName("Small")
        add_button.clicked.connect(self.addRequested)
        row.addWidget(add_button)
        delete_button = QPushButton("删除")
        delete_button.setObjectName("Small")
        delete_button.clicked.connect(self._delete_current)
        row.addWidget(delete_button)
        row.addStretch(1)
        self.hint = QLabel("")
        self.hint.setObjectName("CopiedHint")
        self.hint.setWordWrap(True)
        self.hint.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        row.addWidget(self.hint)
        layout.addLayout(row)

    def reload(self) -> None:
        library = get_library()
        current = self.dimension.currentData()
        self.dimension.blockSignals(True)
        self.dimension.clear()
        for dimension in library.dimension_items():
            self.dimension.addItem(dimension.name, dimension.key)
        index = self.dimension.findData(current)
        self.dimension.setCurrentIndex(max(0, index))
        self.dimension.blockSignals(False)
        self._on_dimension()

    def _on_dimension(self) -> None:
        key = self.dimension.currentData()
        if not key:
            return
        library = get_library()
        units = library.units_of(key)
        current = self.unit.currentText()
        self.unit.blockSignals(True)
        self.unit.clear()
        self.unit.addItems(units)
        index = self.unit.findText(current)
        if index < 0:
            index = self.unit.findText(library.default_unit(key))
        self.unit.setCurrentIndex(max(0, index))
        self.unit.blockSignals(False)
        self._refresh()

    def _refresh(self) -> None:
        key = self.dimension.currentData()
        unit = self.unit.currentText()
        if not key or not unit:
            return
        library = get_library()
        try:
            value = parse_number(self.value.text() or "1")
        except ValueError:
            value = Fraction(1)
        base_unit = library.default_unit(key) or unit
        base = to_si(value, unit)
        units = library.units_of(key)
        self.table.setRowCount(len(units))
        base_offset = library.units[base_unit].offset if base_unit in library.units else Fraction(0)
        for row, item_unit in enumerate(units):
            converted = from_si(base, item_unit)
            item_offset = library.units[item_unit].offset if item_unit in library.units else Fraction(0)
            if item_unit == base_unit:
                relation = "基准单位"
            elif item_offset or base_offset:
                # 有绝对零点的量纲（如温度）用 0 点表述更直观
                relation = (
                    f"0 {base_unit} = "
                    f"{format_decimal(from_si(to_si(Fraction(0), base_unit), item_unit))} {item_unit}"
                )
            else:
                relation = (
                    f"1 {item_unit} = "
                    f"{format_decimal(to_si(Fraction(1), item_unit) / to_si(Fraction(1), base_unit))} {base_unit}"
                )
            name_item = QTableWidgetItem(item_unit)
            if item_unit == unit:
                font = name_item.font()
                font.setBold(True)
                name_item.setFont(font)
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, _right(format_decimal(converted)))
            self.table.setItem(row, 2, QTableWidgetItem(relation))

    def _insert_current(self) -> None:
        """把当前选中的单位（或上方下拉框里的单位）插入输入框。"""
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        symbol = item.text() if item is not None else self.unit.currentText()
        if symbol:
            self.insertRequested.emit(symbol)

    def _copy_cell(self, row: int, column: int) -> None:
        """复制一格的内容；只在点「复制」按钮或右键菜单时调用。"""
        item = self.table.item(row, column)
        if item is not None and item.text().strip():
            self.copied.emit(item.text())
            self._flash(item.text())

    def _copy_current(self) -> None:
        """「复制」按钮：复制当前选中那一格（没选就复制左上角第一格）。"""
        row = max(0, self.table.currentRow())
        column = max(0, self.table.currentColumn())
        if self.table.item(row, column) is not None:
            self._copy_cell(row, column)

    def _flash(self, text: str) -> None:
        """在按钮行右侧闪一下复制结果，手机上没有状态栏也看得见。"""
        _show_hint(self.hint, copy_hint(text))
        QTimer.singleShot(2400, self.hint.clear)

    def _delete_current(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 0)
        if item is not None:
            self.deleteRequested.emit(item.text())

    def _context_menu(self, position) -> None:
        row = self.table.rowAt(position.y())
        menu = QMenu(self)
        insert = menu.addAction("插入单位")
        copy = menu.addAction("复制单位符号")
        copy_value = menu.addAction("复制该行数值")
        add = menu.addAction("新增单位…")
        remove = menu.addAction("删除")
        insert.setEnabled(row >= 0)
        copy.setEnabled(row >= 0)
        copy_value.setEnabled(row >= 0)
        remove.setEnabled(row >= 0)
        chosen = menu.exec(self.table.viewport().mapToGlobal(position))
        if chosen is None:
            return
        if chosen is insert and row >= 0:
            item = self.table.item(row, 0)
            if item is not None:
                self.insertRequested.emit(item.text())
        elif chosen is copy and row >= 0:
            self._copy_cell(row, 0)
        elif chosen is copy_value and row >= 0:
            self._copy_cell(row, 1)
        elif chosen is add:
            self.addRequested.emit()
        elif chosen is remove:
            self._delete_current()


# ---------------------------------------------------------------------------
# 常量与变量
# ---------------------------------------------------------------------------
class AssignPanel(QWidget):
    """常量（如重力系数 g）与自定义字母变量（如 x = 1 A）。"""

    constantChanged = Signal(str, str)     # 常量符号, 新的数值文本
    variableAdded = Signal(str, str, str)  # 字母, 数值, 单位
    removeRequested = Signal(str)
    clearRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._filling = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        header = QLabel("常量")
        header.setObjectName("Section")
        layout.addWidget(header)

        self.const_table = QTableWidget(0, 4)
        self.const_table.setHorizontalHeaderLabels(["常量", "名称", "数值", "单位"])
        self.const_table.verticalHeader().setVisible(False)
        self.const_table.setAlternatingRowColors(True)
        self.const_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.const_table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
        )
        const_header = self.const_table.horizontalHeader()
        for column, width in ((0, 40), (1, 84), (2, 70)):
            const_header.setSectionResizeMode(column, QHeaderView.Interactive)
            self.const_table.setColumnWidth(column, width)
        const_header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.const_table.itemChanged.connect(self._on_constant_edited)
        layout.addWidget(self.const_table)

        header = QLabel("变量")
        header.setObjectName("Section")
        layout.addWidget(header)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["字母", "数值", "分数", "单位"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header_view = self.table.horizontalHeader()
        for column, width in ((0, 34), (1, 62), (2, 48)):
            header_view.setSectionResizeMode(column, QHeaderView.Interactive)
            self.table.setColumnWidth(column, width)
        header_view.setSectionResizeMode(3, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

        entry = QHBoxLayout()
        entry.setSpacing(4)
        entry.addWidget(QLabel("字母"))
        self.letter_edit = QLineEdit()
        self.letter_edit.setFixedWidth(38)
        self.letter_edit.setFont(mono_font(11))
        self.letter_edit.returnPressed.connect(self._add)
        # 字母变量只允许小写：打了大写就地转成小写
        self.letter_edit.textEdited.connect(self._lowercase_letter)
        entry.addWidget(self.letter_edit)
        entry.addWidget(QLabel("数值"))
        self.value_edit = QLineEdit()
        self.value_edit.setMinimumWidth(60)
        self.value_edit.setFont(mono_font(11))
        self.value_edit.returnPressed.connect(self._add)
        entry.addWidget(self.value_edit, 1)
        entry.addWidget(QLabel("单位"))
        self.unit_edit = QLineEdit()
        self.unit_edit.setFixedWidth(52)
        self.unit_edit.returnPressed.connect(self._add)
        entry.addWidget(self.unit_edit)
        layout.addLayout(entry)

        row = QHBoxLayout()
        row.setSpacing(6)
        add_button = QPushButton("添加")
        add_button.setObjectName("Small")
        add_button.clicked.connect(self._add)
        row.addWidget(add_button)
        remove_button = QPushButton("删除")
        remove_button.setObjectName("Small")
        remove_button.clicked.connect(self._remove_current)
        row.addWidget(remove_button)
        clear_button = QPushButton("清空")
        clear_button.setObjectName("Small")
        clear_button.clicked.connect(self.clearRequested)
        row.addWidget(clear_button)
        row.addStretch(1)
        layout.addLayout(row)

    # -- 显示 -------------------------------------------------------------
    def set_constants(self, items: list[tuple[str, str, Fraction, str]]) -> None:
        self._filling = True
        self.const_table.setRowCount(len(items))
        for row, (symbol, name, value, unit) in enumerate(items):
            letter = QTableWidgetItem(symbol)
            letter.setFont(mono_font(11, bold=True))
            letter.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.const_table.setItem(row, 0, letter)
            name_item = QTableWidgetItem(name)
            name_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.const_table.setItem(row, 1, name_item)
            value_item = _right(format_decimal(value))
            value_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
            self.const_table.setItem(row, 2, value_item)
            unit_item = QTableWidgetItem(unit)
            unit_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.const_table.setItem(row, 3, unit_item)
        row_height = self.const_table.verticalHeader().defaultSectionSize()
        header_height = max(24, self.const_table.horizontalHeader().sizeHint().height())
        self.const_table.setFixedHeight(
            header_height + row_height * max(1, len(items)) + 4
        )
        self._filling = False

    def set_assignments(self, items: list[Assignment]) -> None:
        self.table.setRowCount(len(items))
        for row, assignment in enumerate(items):
            unit = assignment.unit
            value = assignment.display_value()
            letter = QTableWidgetItem(assignment.letter)
            letter.setFont(mono_font(11, bold=True))
            self.table.setItem(row, 0, letter)
            self.table.setItem(row, 1, _right(format_decimal(value)))
            self.table.setItem(row, 2, _right(fraction_text(value) or "—"))
            self.table.setItem(row, 3, QTableWidgetItem(unit))

    # -- 交互 -------------------------------------------------------------
    def _on_constant_edited(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != 2:
            return
        symbol_item = self.const_table.item(item.row(), 0)
        if symbol_item is not None:
            self.constantChanged.emit(symbol_item.text(), item.text())

    def _add(self) -> None:
        letter = self.letter_edit.text().strip()
        value = self.value_edit.text().strip()
        unit = self.unit_edit.text().strip()
        if not value:
            return
        self.variableAdded.emit(letter, value, unit)

    def clear_editors(self) -> None:
        self.letter_edit.clear()
        self.value_edit.clear()
        self.unit_edit.clear()

    def _lowercase_letter(self, text: str) -> None:
        low = text.lower()
        if low != text:
            self.letter_edit.setText(low)
            self.letter_edit.setCursorPosition(len(low))

    def _remove_current(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 0)
        if item is not None:
            self.removeRequested.emit(item.text())


# ---------------------------------------------------------------------------
# 新增公式 / 新增单位
# ---------------------------------------------------------------------------
class FormulaDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("新增公式")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        form = QFormLayout()
        form.setSpacing(8)
        # 窄屏（手机）上标签和输入框挤不进一行时自动换行，不会被横向切掉
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.name = QLineEdit()
        self.name.setPlaceholderText("例如：机械能")
        form.addRow("名称", self.name)

        self.category = QComboBox()
        self.category.setEditable(True)
        self.category.addItems(get_library().categories)
        form.addRow("分类", self.category)

        self.equation = QLineEdit()
        self.equation.setFont(mono_font(11))
        self.equation.setPlaceholderText("例如：E = m * v^2 / 2")
        form.addRow("等式", self.equation)

        self.note = QLineEdit()
        self.note.setPlaceholderText("可选")
        form.addRow("备注", self.note)
        for field in (self.name, self.equation, self.note, self.category):
            # 允许压缩到很窄，否则表单的最小宽度会把对话框顶出屏幕
            field.setMinimumWidth(80)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        fit_dialog(self, 440)

    def data(self) -> dict:
        return {
            "name": self.name.text().strip(),
            "category": self.category.currentText().strip() or "自定义",
            "equation": self.equation.text().strip(),
            "note": self.note.text().strip(),
        }


class UnitDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("新增单位")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        form = QFormLayout()
        form.setSpacing(8)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.symbol = QLineEdit()
        self.symbol.setPlaceholderText("例如：mm/s")
        form.addRow("单位", self.symbol)

        self.dimension = QComboBox()
        for dimension in get_library().dimension_items():
            self.dimension.addItem(dimension.name, dimension.key)
        form.addRow("量纲", self.dimension)

        self.factor = QLineEdit("1")
        self.factor.setFont(mono_font(11))
        form.addRow("换算系数", self.factor)
        for field in (self.symbol, self.factor, self.dimension):
            field.setMinimumWidth(80)
        layout.addLayout(form)

        self.tip = QLabel("")
        self.tip.setWordWrap(True)
        layout.addWidget(self.tip)
        self.factor.textChanged.connect(self._update_tip)
        self.dimension.currentIndexChanged.connect(self._update_tip)
        self._update_tip()

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        fit_dialog(self, 380)

    def _update_tip(self) -> None:
        key = self.dimension.currentData()
        base = get_library().default_unit(key) if key else ""
        text = self.factor.text().strip() or "1"
        self.tip.setText(
            f"1 {self.symbol.text().strip() or '新单位'} = {text} {base}　"
            f"（基准单位由量纲决定）"
        )

    def data(self) -> dict:
        return {
            "symbol": self.symbol.text().strip(),
            "dimension": self.dimension.currentData() or "",
            "factor": self.factor.text().strip() or "1",
        }


class SettingsPage(QWidget):
    """设置页：联系与链接、版本与更新、数据目录、署名。

    版式参照 HamLog 的设置区——上部若干信息行，一条分隔线，中间是版本行（右侧放
    「自动更新」与「检查更新」），下面接数据目录，最底部是署名。
    联系邮箱、项目链接与署名都由 :mod:`physics_calc` 里的常量控制，留空就整行不显示。
    """

    openDirRequested = Signal()
    reloadRequested = Signal()
    resetRequested = Signal()
    #: 桌面端外部 JSON 导入（参数是 JSON 的 key）
    importRequested = Signal(str)
    editRequested = Signal(str)
    #: 点击了「检查更新」
    checkUpdateRequested = Signal()
    #: 点击了下载进度条右侧的「取消下载」
    cancelUpdateRequested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        show_open_dir: bool = True,
        show_import: bool = True,
        show_json_editor: bool = False,
    ) -> None:
        super().__init__(parent)
        from .. import CREDITS, FEEDBACK_EMAIL, GITHUB_URL, PROJECT_URL, __version__

        self.setObjectName("SettingsPage")
        self._version = __version__
        self._show_open_dir = show_open_dir

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)

        for name, value in (
            ("问题反馈到", FEEDBACK_EMAIL),
            ("项目网址", PROJECT_URL),
            ("Github 项目", GITHUB_URL),
        ):
            row = self._info_row(name, value)
            if row is not None:
                layout.addWidget(row)

        # 顶部一条细线：即使链接暂时为空，版式也和设置页保持一致
        layout.addWidget(self._divider())

        # -- 版本与更新 ---------------------------------------------------
        # 版本号单独占一行（Preview 版本号较长，和其它控件挤一行会被截断），
        # 自动更新开关与检查更新按钮放在下一行右侧。
        self.version_label = QLabel(f"Physics Calculation 版本：{__version__}")
        self.version_label.setWordWrap(True)
        self.version_label.setMinimumWidth(0)
        self.version_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        layout.addWidget(self.version_label)

        update_row = QHBoxLayout()
        update_row.setSpacing(10)
        update_row.addStretch(1)
        self.auto_update = QCheckBox("自动更新")
        self.auto_update.setChecked(self._stored_auto_update())
        self.auto_update.toggled.connect(self._remember_auto_update)
        update_row.addWidget(self.auto_update)

        self.check_button = QPushButton("检查更新")
        self.check_button.clicked.connect(self._check_update)
        update_row.addWidget(self.check_button)
        layout.addLayout(update_row)

        self.update_hint = QLabel("")
        self.update_hint.setObjectName("Section")
        self.update_hint.setWordWrap(True)
        self.update_hint.hide()
        layout.addWidget(self.update_hint)

        # 下载进度只在设置页显示，下载期间主界面照常可用。
        # 版式同 F_HamLog 模板：细线系统进度条（自带「下载更新 33%」文字）+ 取消下载按钮。
        self.progress_box = QWidget()
        progress_layout = QHBoxLayout(self.progress_box)
        progress_layout.setContentsMargins(0, 0, 0, 0)
        progress_layout.setSpacing(8)
        self.update_progress = QProgressBar()
        self.update_progress.setRange(0, 100)
        self.update_progress.setValue(0)
        self.update_progress.setTextVisible(True)
        self.update_progress.setFormat("下载更新 %p%")
        theme.style_native_progress(self.update_progress)
        progress_layout.addWidget(self.update_progress, 1)
        self.cancel_update_button = QPushButton("取消下载")
        self.cancel_update_button.clicked.connect(self.cancelUpdateRequested.emit)
        self.cancel_update_button.hide()
        progress_layout.addWidget(self.cancel_update_button)
        self.progress_box.hide()
        layout.addWidget(self.progress_box)
        layout.addWidget(self._divider())

        # -- 数据目录 -----------------------------------------------------
        storage_title = QLabel("数据目录")
        storage_title.setObjectName("Section")
        layout.addWidget(storage_title)

        path = QLabel(str(storage.user_dir()))
        path.setObjectName("MonoPath")
        path.setWordWrap(True)
        path.setText(path.text().replace("\\", "\\\u200b").replace("/", "/\u200b"))
        layout.addWidget(path)

        buttons_row = QHBoxLayout()
        buttons_row.setSpacing(6)
        for text, signal in (
            ("打开目录", self.openDirRequested),
            ("重新加载", self.reloadRequested),
            ("恢复默认数据", self.resetRequested),
        ):
            # 手机上进不了系统文件管理器，「打开目录」没有意义
            if text == "打开目录" and not show_open_dir:
                continue
            button = QPushButton(text)
            button.setObjectName("Small")
            button.clicked.connect(signal)
            buttons_row.addWidget(button)
        buttons_row.addStretch(1)
        layout.addLayout(buttons_row)

        # -- 文件 ---------------------------------------------------------
        if show_import:
            layout.addWidget(self._divider())
            file_title = QLabel("文件")
            file_title.setObjectName("Section")
            layout.addWidget(file_title)
            for key in ("formulas", "units", "variables", "elements"):
                filename = storage.FILES[key]
                button = QPushButton(f"导入 {filename}…")
                button.setObjectName("Small")
                button.setToolTip(f"从外部 JSON 文件导入并覆盖当前 {filename}")
                button.clicked.connect(
                    lambda _checked=False, name=key: self.importRequested.emit(name)
                )
                layout.addWidget(button)
        elif show_json_editor:
            layout.addWidget(self._divider())
            file_title = QLabel("编辑数据")
            file_title.setObjectName("Section")
            layout.addWidget(file_title)
            for key in ("formulas", "units", "variables", "elements"):
                filename = storage.FILES[key]
                button = QPushButton(f"编辑 {filename}")
                button.setObjectName("Small")
                button.clicked.connect(
                    lambda _checked=False, name=key: self.editRequested.emit(name)
                )
                layout.addWidget(button)

        if CREDITS:
            layout.addWidget(self._divider())
            credit = QLabel(f"Code by {CREDITS}")
            credit.setObjectName("Section")
            layout.addWidget(credit)

        layout.addStretch(1)

    def resizeEvent(self, event) -> None:  # noqa: N802
        """窄屏上把版本文字缩短，避免「版本：1.0.0」被挤成两行。"""
        super().resizeEvent(event)
        threshold = 460 if not self._show_open_dir else 400
        self.version_label.setText(
            f"Physics Calculation 版本：{self._version}"
            if self.width() >= threshold
            else f"版本：{self._version}"
        )

    # -- 小工具 -----------------------------------------------------------
    @staticmethod
    def _divider() -> QFrame:
        line = QFrame()
        line.setObjectName("Divider")
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Plain)
        return line

    @staticmethod
    def _info_row(name: str, value: str) -> QWidget | None:
        """一行「名称：值」；值为空就整行不要，将来填上常量即出现。"""
        if not value:
            return None
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        key = QLabel(f"{name}：")
        key.setObjectName("SettingsKey")
        line.addWidget(key)
        if value.startswith(("http://", "https://")):
            # 链接用富文本，点了直接交给系统浏览器
            link = QLabel(f'<a href="{value}">{value}</a>')
            link.setOpenExternalLinks(True)
            link.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
            link.setFocusPolicy(Qt.NoFocus)
        else:
            # 非网址（邮箱等）只是展示，不允许拖选
            link = QLabel(value)
        link.setObjectName("Link")
        link.setWordWrap(True)
        link.setMinimumWidth(0)
        link.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line.addWidget(link, 1)
        return row

    def _settings(self) -> QSettings:
        return QSettings("PhysicsCalc", "PhysicsCalc")

    def _stored_auto_update(self) -> bool:
        return bool(self._settings().value("settings/auto_update", True, type=bool))

    def _remember_auto_update(self, checked: bool) -> None:
        self._settings().setValue("settings/auto_update", bool(checked))

    def show_update_hint(self, text: str) -> None:
        """显示更新状态提示；空字符串隐藏。"""
        self.update_hint.setText(text)
        self.update_hint.setVisible(bool(text))

    def set_update_progress(self, done: int, total: int, *, active: bool) -> None:
        """设置页里的下载进度条：只在下载进行中显示，空闲/完成/取消后整行隐藏。"""
        if not active:
            self.progress_box.hide()
            self.cancel_update_button.hide()
            return
        self.progress_box.show()
        self.cancel_update_button.show()
        if total > 0:
            percent = max(0, min(100, int(done * 100 / total)))
            self.update_progress.setRange(0, 100)
            self.update_progress.setValue(percent)
            self.update_progress.setFormat("下载更新 %p%")
        else:
            # 还在探测下载源 / 未知总大小：忙碌态
            self.update_progress.setRange(0, 0)
            self.update_progress.setFormat("正在连接下载源…")

    def _check_update(self) -> None:
        self.checkUpdateRequested.emit()


class JsonEditorPage(QWidget):
    backRequested = Signal()
    saveRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MobileJsonEditor")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self.back_button = QPushButton("‹ 返回")
        self.back_button.setObjectName("Small")
        self.back_button.clicked.connect(self.backRequested)
        header.addWidget(self.back_button)
        self.title = QLabel("编辑 JSON")
        self.title.setObjectName("SectionTitle")
        self.title.setAlignment(Qt.AlignCenter)
        header.addWidget(self.title, 1)
        right_pad = QWidget()
        right_pad.setFixedWidth(self.back_button.sizeHint().width())
        header.addWidget(right_pad)
        layout.addLayout(header)

        self.editor = QPlainTextEdit()
        self.editor.setFont(mono_font(10))
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.editor.setTabChangesFocus(False)
        layout.addWidget(self.editor, 1)

        footer = QHBoxLayout()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        footer.addWidget(self.message, 1)
        self.save_button = QPushButton("保存")
        self.save_button.setObjectName("Primary")
        self.save_button.setMinimumHeight(44)
        self.save_button.clicked.connect(
            lambda: self.saveRequested.emit(self.editor.toPlainText())
        )
        footer.addWidget(self.save_button)
        layout.addLayout(footer)

    def set_document(self, filename: str, content: str) -> None:
        self.title.setText(f"编辑 {filename}")
        self.editor.setPlainText(content)
        self.set_message("")

    def set_message(self, text: str, *, error: bool = False) -> None:
        self.message.setObjectName("Error" if error else "CopiedHint")
        self.message.setText(text)
        self.message.setVisible(bool(text))
        _polish(self.message)


class SettingsDialog(QDialog):
    """桌面端的设置窗口：内容就是 :class:`SettingsPage`，外加一个「关闭」。"""

    openDirRequested = Signal()
    reloadRequested = Signal()
    resetRequested = Signal()
    #: 与设置页一致：三份 JSON 的导入都在这里发出，电脑端由主窗口接住
    importRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self.setWindowTitle("设置")
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 10)
        layout.setSpacing(0)

        self.page = SettingsPage(self)
        self.page.openDirRequested.connect(self.openDirRequested)
        self.page.reloadRequested.connect(self.reloadRequested)
        self.page.resetRequested.connect(self.resetRequested)
        self.page.importRequested.connect(self.importRequested)
        layout.addWidget(self.page, 1)

        row = QHBoxLayout()
        row.setContentsMargins(16, 0, 16, 0)
        row.addStretch(1)
        close_button = QPushButton("关闭")
        close_button.setDefault(True)
        close_button.clicked.connect(self.accept)
        row.addWidget(close_button)
        layout.addLayout(row)

        fit_dialog(self, 460)


class HelpDialog(QDialog):
    """语法说明：正文可滚动，关闭按钮固定在底部。

    原来用 QMessageBox 展示这么长的富文本，弹窗会被撑到超出屏幕，确定按钮跑到屏幕外，
    手机上点也点不到。这里改成「滚动区 + 独立按钮行」，正文自己滚，按钮永远在底下。
    """

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("语法说明")
        self.setModal(True)
        self.setSizeGripEnabled(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(10)

        self.view = QTextBrowser()
        self.view.setObjectName("HelpView")
        self.view.setOpenExternalLinks(True)
        # 帮助正文不许拖选；只保留链接可点（用户要的网址等例外）
        self.view.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        self.view.setHtml(text)
        layout.addWidget(self.view, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        self.close_button = QPushButton("知道了")
        self.close_button.setObjectName("Primary")
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        row.addWidget(self.close_button)
        layout.addLayout(row)

        self.resize(self._preferred_size())

    def _preferred_size(self) -> QSize:
        """取屏幕可用区域的绝大部分，但给四周留一点边，按钮不会被切掉。"""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return QSize(560, 620)
        avail = screen.availableGeometry()
        width = max(300, min(600, avail.width() - 36))
        height = max(320, min(720, avail.height() - 90))
        # 窗口本身比屏幕小时（桌面上预览手机界面），跟着父窗口收窄
        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            width = max(280, min(width, parent.width() - 20))
            height = max(300, min(height, parent.height() - 40))
        return QSize(width, height)
