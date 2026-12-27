"""桌面端化学方程式计算窗口：方程式配平 + 反应物/生成物质量计算。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import storage
from ..core.chemistry import (
    BalancedEquation,
    ChemistryError,
    MassCalculation,
    balance_equation,
    calculate_mass,
    formula_mass,
    format_exact,
    pretty_formula,
)
from .contextmenu import enable_long_press
from .mathrender import MathDelegate

#: 质量计算结果表的表头，与主界面结果表保持一致
RESULT_COLUMNS = ["量", "数值", "分数", "单位", "过程"]


def _mono_font(size: int = 11) -> QFont:
    font = QFont()
    font.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier New"])
    font.setPointSize(size)
    return font


def _set_message(label: QLabel, text: str, *, error: bool) -> None:
    label.setObjectName("Error" if error else "CopiedHint")
    label.setText(text)
    label.setVisible(bool(text))
    label.style().unpolish(label)
    label.style().polish(label)


class FormulaCombo(QComboBox):
    """可编辑的化学式下拉框：既能从已配平方程式的物质里选，也能手动输入。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(8)
        edit = self.lineEdit()
        if edit is not None:
            edit.setPlaceholderText("化学式")
            edit.setClearButtonEnabled(True)

    def text(self) -> str:
        return self.currentText().strip()

    def setText(self, text: str) -> None:
        self.setEditText(text)

    def set_species(self, species: list[str]) -> None:
        current = self.text()
        blocked = self.blockSignals(True)
        self.clear()
        self.addItems([pretty_formula(item) for item in species])
        self.setEditText(current)
        self.blockSignals(blocked)


class CompoundRow(QWidget):
    """质量计算里的一个化合物：上方实时显示相对分子质量，下面选化学式与填质量。"""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.mr_label = QLabel("")
        self.mr_label.hide()
        layout.addWidget(self.mr_label)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.formula_edit = FormulaCombo()
        self.formula_edit.currentTextChanged.connect(self._update_mr)
        self.formula_edit.currentTextChanged.connect(lambda _text: self.changed.emit())
        row.addWidget(self.formula_edit, 1)

        self.mass_edit = QLineEdit()
        self.mass_edit.setPlaceholderText("质量（如 36g）")
        self.mass_edit.setClearButtonEnabled(True)
        self.mass_edit.textEdited.connect(lambda _text: self.changed.emit())
        row.addWidget(self.mass_edit, 1)
        layout.addLayout(row)

    def formula(self) -> str:
        return self.formula_edit.text()

    def mass_text(self) -> str:
        return self.mass_edit.text().strip()

    def set_mass_text(self, text: str) -> None:
        self.mass_edit.setText(text)

    def mr_text(self) -> str:
        return self.mr_label.text() if self.mr_label.isVisible() else ""

    def set_species(self, species: list[str]) -> None:
        self.formula_edit.set_species(species)

    def _update_mr(self, _text: str = "") -> None:
        formula = self.formula()
        if not formula:
            self.mr_label.clear()
            self.mr_label.hide()
            return
        try:
            mass = formula_mass(formula)
        except (ChemistryError, storage.DataError):
            self.mr_label.clear()
            self.mr_label.hide()
            return
        self.mr_label.setText(f"相对分子质量：{format_exact(mass)}")
        self.mr_label.show()


class ChemistryPanel(QWidget):
    """化学方程式计算主体，桌面对话框与测试共用。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._balanced: BalancedEquation | None = None
        self._result: MassCalculation | None = None
        self._copy_hint = ""
        self._rows: list[CompoundRow] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)

        # -- 配平 ---------------------------------------------------------
        balance_title = QLabel("方程式配平")
        balance_title.setObjectName("Section")
        layout.addWidget(balance_title)

        balance_row = QHBoxLayout()
        balance_row.setSpacing(8)
        self.reactants_edit = QLineEdit()
        self.reactants_edit.setPlaceholderText("反应物，如 H2 + O2")
        self.reactants_edit.setClearButtonEnabled(True)
        self.reactants_edit.textEdited.connect(self._on_input_edited)
        balance_row.addWidget(self.reactants_edit, 1)
        self.arrow_label = QLabel("→")
        self.arrow_label.setAlignment(Qt.AlignCenter)
        self.arrow_label.setMinimumWidth(18)
        balance_row.addWidget(self.arrow_label)
        self.products_edit = QLineEdit()
        self.products_edit.setPlaceholderText("生成物，如 H2O")
        self.products_edit.setClearButtonEnabled(True)
        self.products_edit.textEdited.connect(self._on_input_edited)
        balance_row.addWidget(self.products_edit, 1)
        self.balance_button = QPushButton("配平")
        self.balance_button.setObjectName("Primary")
        self.balance_button.clicked.connect(self.balance)
        balance_row.addWidget(self.balance_button)
        layout.addLayout(balance_row)

        self.balance_message = QLabel("")
        self.balance_message.setWordWrap(True)
        self.balance_message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.balance_message.hide()
        layout.addWidget(self.balance_message)

        divider = QWidget()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background: palette(mid);")
        layout.addWidget(divider)

        # -- 质量计算 -----------------------------------------------------
        mass_title = QLabel("质量计算")
        mass_title.setObjectName("Section")
        layout.addWidget(mass_title)

        self.equation_label = QLabel("")
        self.equation_label.setWordWrap(True)
        self.equation_label.hide()
        layout.addWidget(self.equation_label)

        self.rows_host = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_host)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(10)
        layout.addWidget(self.rows_host)

        # 固定两行，无需手动添加
        self._add_row()
        self._add_row()

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.calculate_button = QPushButton("计算")
        self.calculate_button.setObjectName("Primary")
        self.calculate_button.clicked.connect(self.calculate)
        actions.addWidget(self.calculate_button)
        layout.addLayout(actions)

        # 计算结果表：上面是表头，下面一行是结果（小数、分数、单位、过程）
        self.result_tree = QTreeWidget()
        self.result_tree.setColumnCount(len(RESULT_COLUMNS))
        self.result_tree.setHeaderLabels(RESULT_COLUMNS)
        self.result_tree.setRootIsDecorated(False)
        self.result_tree.setAlternatingRowColors(True)
        self.result_tree.setUniformRowHeights(False)
        self.result_tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.result_tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.result_tree.setMinimumHeight(84)
        self.result_tree.setMaximumHeight(124)
        self.result_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.result_tree.customContextMenuRequested.connect(self._context_menu)
        enable_long_press(self.result_tree, self._context_menu)  # 手机上长按等效于右键
        header = self.result_tree.header()
        for index, width in enumerate((110, 92, 58, 38)):
            header.setSectionResizeMode(index, QHeaderView.ResizeMode.Interactive)
            self.result_tree.setColumnWidth(index, width)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._math = MathDelegate(self.result_tree)
        for column in (2, 4):
            self.result_tree.setItemDelegateForColumn(column, self._math)
        self.result_tree.hide()
        layout.addWidget(self.result_tree)

        self.mass_message = QLabel("")
        self.mass_message.setWordWrap(True)
        self.mass_message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.mass_message.hide()
        layout.addWidget(self.mass_message)

        layout.addStretch(1)

    # -- 化合物行 ---------------------------------------------------------
    def _add_row(self) -> CompoundRow:
        row = CompoundRow(self)
        row.changed.connect(self._clear_mass_message)
        self._rows.append(row)
        self.rows_layout.addWidget(row)
        return row

    def rows(self) -> list[CompoundRow]:
        return list(self._rows)

    def _clear_result(self) -> None:
        self._result = None
        self.result_tree.clear()
        self.result_tree.hide()

    def _clear_mass_message(self) -> None:
        _set_message(self.mass_message, "", error=False)
        self._clear_result()

    def _reset_equation(self) -> None:
        self._balanced = None
        self.arrow_label.setText("→")
        self.equation_label.clear()
        self.equation_label.hide()
        self._clear_result()
        for row in self._rows:
            row.set_species([])

    def _show_result(self, result: MassCalculation) -> None:
        """结果只放进结果表（表头 + 一行），不回填输入框。"""
        self._result = result
        self.result_tree.clear()
        item = QTreeWidgetItem(
            [
                f"m({pretty_formula(result.unknown_formula)})",
                result.decimal_text(),
                result.exact_fraction_text(),
                result.unit,
                result.expression_text(),
            ]
        )
        for column in (1, 2):
            item.setTextAlignment(column, Qt.AlignRight | Qt.AlignVCenter)
            item.setFont(column, _mono_font(11))
        font = item.font(0)
        font.setBold(True)
        item.setFont(0, font)
        item.setToolTip(4, result.steps_text())
        self.result_tree.addTopLevelItem(item)
        self.result_tree.show()

    def _on_input_edited(self, _text: str = "") -> None:
        self._reset_equation()
        _set_message(self.balance_message, "", error=False)

    # -- 复制与右键菜单 ---------------------------------------------------
    def _copy(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        shown = text if len(text) <= 20 else text[:20] + "…"
        self._copy_hint = f"已复制「{shown}」。"
        _set_message(self.mass_message, self._copy_hint, error=False)
        QTimer.singleShot(2400, self._clear_copy_hint)

    def _clear_copy_hint(self) -> None:
        if self._copy_hint and self.mass_message.text() == self._copy_hint:
            _set_message(self.mass_message, "", error=False)
        self._copy_hint = ""

    def _result_texts(self, result: MassCalculation) -> tuple[str, str, str]:
        """返回（数值、完整结果、计算过程），与手机端长按菜单一致。"""
        label = f"m({pretty_formula(result.unknown_formula)})"
        value = f"{result.decimal_text()} {result.unit}".strip()
        return value, f"{label}={value}", result.steps_text()

    def _context_menu(self, position) -> None:
        result = self._result
        if result is None or self.result_tree.itemAt(position) is None:
            return
        value, result_text, steps_text = self._result_texts(result)
        menu = QMenu(self)
        copy_value = menu.addAction("复制数值")
        copy_result = menu.addAction(f"复制「{result_text}」")
        copy_steps = menu.addAction("复制计算过程")
        chosen = menu.exec(self.result_tree.viewport().mapToGlobal(position))
        if chosen is copy_value:
            self._copy(value)
        elif chosen is copy_result:
            self._copy(result_text)
        elif chosen is copy_steps:
            self._copy(steps_text)

    # -- 操作 -------------------------------------------------------------
    def balance(self) -> None:
        try:
            equation = balance_equation(
                self.reactants_edit.text(), self.products_edit.text()
            )
        except (ChemistryError, storage.DataError) as exc:
            self._reset_equation()
            _set_message(self.balance_message, str(exc), error=True)
            return
        self._balanced = equation
        self.arrow_label.setText("=")
        self.equation_label.setText(equation.text())
        self.equation_label.show()
        species = equation.species()
        for row in self._rows:
            row.set_species(species)
        _set_message(self.balance_message, "", error=False)

    def calculate(self) -> None:
        first, second = self._rows[0], self._rows[1]
        try:
            result = calculate_mass(
                first.formula(),
                first.mass_text(),
                second.formula(),
                second.mass_text(),
                self._balanced,
            )
        except (ChemistryError, storage.DataError) as exc:
            self._clear_result()
            _set_message(self.mass_message, str(exc), error=True)
            return
        self._show_result(result)
        _set_message(self.mass_message, "", error=False)


class ChemistryDialog(QDialog):
    """「更多功能 → 化学方程式计算」打开的独立窗口。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("化学方程式计算")
        self.setModal(False)
        self.setSizeGripEnabled(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 10)
        layout.setSpacing(0)
        self.panel = ChemistryPanel(self)
        layout.addWidget(self.panel, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(16, 6, 16, 0)
        footer.addStretch(1)
        self.close_button = QPushButton("关闭")
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

        self.resize(600, 430)
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.setMaximumWidth(max(320, avail.width() - 20))
