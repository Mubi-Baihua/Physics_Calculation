"""主窗口里的六个面板：输入、计算、历史记录、公式表、单位表、赋值。"""

from __future__ import annotations

from fractions import Fraction

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QSizePolicy,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.command import (
    Assignment,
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
def mono_font(size: int = 11, bold: bool = False) -> QFont:
    font = QFont()
    font.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"])
    font.setPointSize(size)
    font.setBold(bold)
    return font


def _polish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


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
        self.preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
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

        row = QHBoxLayout()
        row.setSpacing(6)
        self.run_button = QPushButton("计算")
        self.run_button.setObjectName("Primary")
        self.run_button.clicked.connect(self.submit)
        row.addWidget(self.run_button)
        self.help_button = QPushButton("语法")
        self.help_button.setObjectName("Small")
        self.help_button.clicked.connect(self.helpRequested)
        row.addWidget(self.help_button)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)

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

        self.placeholder = QLabel("")
        self.placeholder.setObjectName("Placeholder")
        self.placeholder.setAlignment(Qt.AlignCenter)

        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.notes.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.notes.setMaximumHeight(64)

        self.warnings = QLabel()
        self.warnings.setObjectName("Error")
        self.warnings.setStyleSheet(f"color: {theme.WARN}; font-weight: 700;")
        self.warnings.setWordWrap(True)
        self.warnings.setTextInteractionFlags(Qt.TextSelectableByMouse)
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

        # 同一物理量有多条算式时，在这里选用哪一条
        self.choice_host = QWidget()
        self.choice_layout = QVBoxLayout(self.choice_host)
        self.choice_layout.setContentsMargins(0, 0, 0, 0)
        self.choice_layout.setSpacing(2)
        self.choice_host.hide()
        notebar_layout.addWidget(self.choice_host)

        notebar_layout.addWidget(self.warnings)
        layout.addWidget(self.notebar)
        self.tree.hide()

    # -- 显示 -------------------------------------------------------------
    def show_outcome(self, outcome: Outcome) -> None:
        self.rows = list(outcome.rows)
        self.tree.clear()
        if outcome.error:
            self._show_placeholder(outcome.error, error=True)
            self.notes.setText("")
            self.warnings.setText("")
            self.warnings.setVisible(False)
            self.set_formula_choices({})
            return
        if not self.rows:
            self._show_placeholder("", error=False)
        else:
            self.placeholder.hide()
            self.tree.show()
            self._fill_tree()
        self.notes.setToolTip("\n".join(outcome.notes))
        warnings = "\n".join(outcome.warnings)
        self.warnings.setText(warnings)
        self.warnings.setToolTip(warnings)
        self.warnings.setVisible(bool(warnings))
        # 一切正常就只显示「正常」，详细推导放在提示里
        self.notes.setText("" if warnings else ("正常" if self.rows else ""))
        self.set_formula_choices(outcome.choices)

    def set_formula_choices(self, choices: dict[str, list[tuple[str, str, Fraction]]]) -> None:
        """为「一个量、多条算式」的情形给出单选按钮。"""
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
            for index, (equation, pretty, _value) in enumerate(options):
                button = QRadioButton(pretty)
                button.setChecked(index == 0)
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
        self._show_placeholder("", error=False)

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
            item.setToolTip(1, f"{row.symbol} = {row.decimal} {row.unit}".strip())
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
        text = f"{row.symbol} = {row.decimal}{unit}"
        window = self.window()
        if hasattr(window, "statusBar"):
            window.statusBar().showMessage(text, 6000)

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
        copy_line = menu.addAction(f"复制「{row.symbol} = {row.decimal} {row.unit}」".replace("  ", " "))
        copy_form = menu.addAction(f"复制「{row.symbol}={row.decimal}{row.unit}」")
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
            QGuiApplication.clipboard().setText(f"{row.decimal} {row.unit}".strip())
        elif chosen is copy_line:
            QGuiApplication.clipboard().setText(f"{row.symbol} = {row.decimal} {row.unit}".strip())
        elif chosen is copy_form:
            QGuiApplication.clipboard().setText(f"{row.symbol}={row.decimal}{row.unit}")
        elif chosen is assign:
            self._ask_assign()
        elif chosen is copy_all:
            lines = [
                f"{r.symbol} = {r.decimal} {r.unit}".strip() for r in self.rows
            ]
            QGuiApplication.clipboard().setText("\n".join(lines))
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
class HistoryPanel(QWidget):
    replay = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.items: list[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setAlternatingRowColors(True)
        self.list.itemDoubleClicked.connect(self._replay)
        self.list.itemActivated.connect(self._replay)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        enable_long_press(self.list, self._context_menu)  # 手机上长按等效于右键
        layout.addWidget(self.list, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        clear_button = QPushButton("清空")
        clear_button.setObjectName("Small")
        clear_button.clicked.connect(self.clear)
        row.addWidget(clear_button)
        row.addStretch(1)
        layout.addLayout(row)

    def add(self, text: str, summary: str, *, ok: bool = True) -> None:
        if not ok:
            return
        if text in self.items:
            index = self.items.index(text)
            self.items.pop(index)
            self.list.takeItem(index)
        self.items.insert(0, text)
        label = text if not summary else f"{text}    {summary}"
        item = QListWidgetItem(label)
        item.setData(Qt.UserRole, text)
        item.setToolTip(summary)
        if not ok:
            item.setForeground(Qt.gray)
        self.list.insertItem(0, item)
        while self.list.count() > 200:
            self.list.takeItem(self.list.count() - 1)
        self.items = self.items[:200]

    def clear(self) -> None:
        self.items.clear()
        self.list.clear()

    def _replay(self, item: QListWidgetItem) -> None:
        text = item.data(Qt.UserRole)
        if text:
            self.replay.emit(str(text))

    def _context_menu(self, position) -> None:
        item = self.list.itemAt(position)
        menu = QMenu(self)
        fill = menu.addAction("填入输入框")
        copy = menu.addAction("复制")
        menu.addSeparator()
        clear = menu.addAction("清空历史")
        chosen = menu.exec(self.list.viewport().mapToGlobal(position))
        if chosen is None:
            return
        if chosen is fill and item is not None:
            self._replay(item)
        elif chosen is copy and item is not None:
            QGuiApplication.clipboard().setText(str(item.data(Qt.UserRole) or item.text()))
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
        self.tree.itemDoubleClicked.connect(self._insert)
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
        insert_button.clicked.connect(self._insert_current)
        row.addWidget(insert_button)
        add_button = QPushButton("新增")
        add_button.setObjectName("Small")
        add_button.clicked.connect(self.addRequested)
        row.addWidget(add_button)
        delete_button = QPushButton("删除")
        delete_button.setObjectName("Small")
        delete_button.clicked.connect(self._delete_current)
        row.addWidget(delete_button)
        row.addStretch(1)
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

    def _insert(self, item: QTreeWidgetItem, _column: int) -> None:
        formula = item.data(0, Qt.UserRole)
        if isinstance(formula, Formula):
            self.insertRequested.emit(formula)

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
        copy = menu.addAction("复制公式")
        menu.addSeparator()
        add = menu.addAction("新增公式…")
        remove = menu.addAction("删除这条公式")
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
            QGuiApplication.clipboard().setText(f"{formula.name}　{formula.equation}")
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
        self.table.doubleClicked.connect(self._insert_row)
        layout.addWidget(self.table, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        insert_button = QPushButton("插入单位")
        insert_button.setObjectName("Small")
        insert_button.clicked.connect(self._insert_current)
        row.addWidget(insert_button)
        add_button = QPushButton("新增单位")
        add_button.setObjectName("Small")
        add_button.clicked.connect(self.addRequested)
        row.addWidget(add_button)
        delete_button = QPushButton("删除单位")
        delete_button.setObjectName("Small")
        delete_button.clicked.connect(self._delete_current)
        row.addWidget(delete_button)
        row.addStretch(1)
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

    def _insert_row(self, index) -> None:
        item = self.table.item(index.row(), 0)
        if item is not None:
            self.insertRequested.emit(item.text())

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
        copy = menu.addAction("复制数值")
        add = menu.addAction("新增单位…")
        remove = menu.addAction("删除该单位")
        insert.setEnabled(row >= 0)
        copy.setEnabled(row >= 0)
        remove.setEnabled(row >= 0)
        chosen = menu.exec(self.table.viewport().mapToGlobal(position))
        if chosen is None:
            return
        if chosen is insert and row >= 0:
            item = self.table.item(row, 0)
            if item is not None:
                self.insertRequested.emit(item.text())
        elif chosen is copy and row >= 0:
            item = self.table.item(row, 1)
            if item is not None:
                QGuiApplication.clipboard().setText(item.text())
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
        if not letter or not value:
            return
        self.variableAdded.emit(letter, value, unit)

    def clear_editors(self) -> None:
        self.letter_edit.clear()
        self.value_edit.clear()
        self.unit_edit.clear()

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
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        form = QFormLayout()
        form.setSpacing(8)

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
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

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
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        form = QFormLayout()
        form.setSpacing(8)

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
