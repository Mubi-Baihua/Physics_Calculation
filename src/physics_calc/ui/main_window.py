"""主窗口：六个面板各自可拖动、浮动、叠成标签页，布局会记住。"""

from __future__ import annotations

import os

from fractions import Fraction

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDockWidget,
    QFrame,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import storage
from ..core.command import Assignment, ResultRow, parse_command, run_command
from ..core.numbers import format_decimal, parse_number
from ..core.library import (
    Formula,
    Library,
    LibraryError,
    from_si,
    get_library,
    reload_library,
    resolve_unit,
    save_library,
    to_si,
)
from .contextmenu import is_mobile_platform
from .panels import (
    AssignPanel,
    FormulaDialog,
    FormulaPanel,
    HistoryPanel,
    InputPanel,
    ResultsPanel,
    UnitDialog,
    UnitPanel,
)

LAYOUT_VERSION = 3

#: 桌面上预览手机界面时的窗口尺寸，接近主流手机的逻辑分辨率
MOBILE_PREVIEW = (411, 914)

HELP_TEXT = """<b>输入规则</b>
<ul>
<li><b>逗号</b>：分隔多个已知量，例如 <code>U=6V,R=4Ω</code>。空格仅用于视觉分隔，不影响解析。</li>
<li><b>分号</b>：联立求解，例如 <code>x+y=3;x-y=1</code>、<code>U=6V;I=U/R</code>。</li>
<li><b>等号</b>：赋值或方程，例如 <code>m=2kg</code>、<code>2x+3=7</code>、<code>1/R=1/4+1/6</code>。</li>
<li><b>不等式</b>：运算符与 Python 一致，例如 <code>2x+3&gt;7</code>、<code>x^2-5x+6&lt;=0</code>，程序给出解集。</li>
<li><b>等号后只写符号</b>：指定求解目标，例如 <code>U=6V,R=4Ω,=I</code>。</li>
<li><b>大于号</b>：右侧为单位时进行单位换算，例如 <code>6V &gt; mV</code>；右侧留空则列出该量纲的全部单位。</li>
<li>单位可省略，此时采用默认单位；大小写不敏感，<code>ma</code> 与 <code>MA</code> 均识别为 mA。</li>
<li>全角与半角不做区分，<code>Ｕ＝６Ｖ，Ｒ＝４Ω</code> 与半角写法等价。</li>
<li>上标可写作 <code>x^2</code> 或 <code>x²</code>；乘法用 <code>*</code>，除法用 <code>/</code>。</li>
<li><b>字母变量</b>：<code>x=1A,b=2A</code> 定义变量后，<code>x+b</code> 直接得 <code>3A</code>；也可在「常量与变量」面板里填写。</li>
<li><b>常量</b>：重力系数 g 默认 <code>10N/kg</code>，在「常量与变量」面板中双击数值即可修改，输入里写 <code>g=9.8N/kg</code> 可临时覆盖。</li>
<li>只写数值和单位时（例如 <code>2m</code>），程序按同一行其它已知量判断它属于哪个物理量；仍有多种可能时，在输入框下方列出相关的选项。</li>
<li>同一物理量有多条公式时（例如串联与并联），计算面板下方会给出单选按钮，选择后重新计算。</li>
</ul>
<b>计算</b>：按回车键。<b>Ctrl+Alt+字母</b> 可将选中的结果赋给一个字母，该字母在输入中被引用时参与计算。
<br><b>公式表</b>：双击公式或点击「插入」，可将整条公式填入输入框；右键可仅填入求解目标。
"""


class MainWindow(QMainWindow):
    def __init__(self, *, mobile: bool | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Physics Calculator")
        self.setDockNestingEnabled(True)
        self.setDockOptions(
            QMainWindow.AnimatedDocks
            | QMainWindow.AllowNestedDocks
            | QMainWindow.AllowTabbedDocks
            | QMainWindow.GroupedDragging
        )

        self.assigned: dict[str, Assignment] = {}
        self.choices: dict[int, str] = {}
        #: 用户为某个量选定的算式：symbol -> equation
        self.preferred: dict[str, str] = {}
        self._last_text = ""
        self._state_restored = False
        # 截图 / 测试时可以关掉「记住布局」
        self.remember_layout = os.environ.get("PHYSICS_CALC_NO_STATE") != "1"
        # 手机上不用可拖动的面板：固定成「标签区 / 计算 / 输入」三段
        self.mobile = is_mobile_platform() if mobile is None else mobile

        self._create_panels()
        if not self.mobile:
            self._create_docks()
        self._create_menus()
        self._create_shortcuts()
        self._connect()

        if storage.SYNCED:
            self.statusBar().showMessage(
                "内置数据已更新并自动同步：" + "、".join(storage.SYNCED), 12000
            )
        else:
            self.statusBar().showMessage("就绪。输入已知量后按回车键。", 6000)

        if self.mobile:
            self._build_mobile_layout()
        else:
            self._build_layout()
        self._restore_geometry()

    # -- 构建 -------------------------------------------------------------
    def _create_panels(self) -> None:
        self.input_panel = InputPanel()
        self.results_panel = ResultsPanel()
        self.history_panel = HistoryPanel()
        self.formula_panel = FormulaPanel()
        self.unit_panel = UnitPanel()
        self.assign_panel = AssignPanel()

        if self.mobile:
            # 手机上每块面板都要能挤进窄屏，最小尺寸交给外层布局决定
            for panel in (
                self.input_panel,
                self.results_panel,
                self.history_panel,
                self.formula_panel,
                self.unit_panel,
                self.assign_panel,
            ):
                panel.setMinimumSize(0, 0)
            self._narrow_result_columns()
        else:
            self.input_panel.setMinimumSize(300, 120)
            self.results_panel.setMinimumSize(360, 180)
            self.history_panel.setMinimumSize(220, 120)
            self.formula_panel.setMinimumSize(280, 180)
            self.unit_panel.setMinimumSize(280, 180)
            self.assign_panel.setMinimumSize(240, 120)

        self.formula_panel.reload()
        self.unit_panel.reload()
        self._refresh_assignments()

    def _narrow_result_columns(self) -> None:
        """手机屏只有四百多 dp，「依据」之外的四列压窄，给算式留出空间。"""
        header = self.results_panel.tree.header()
        for column, width in ((0, 92), (1, 74), (2, 56), (3, 42)):
            self.results_panel.tree.setColumnWidth(column, width)

    def _dock(self, panel: QWidget, title: str, name: str) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(panel)
        dock.setAllowedAreas(Qt.AllDockWidgetAreas)
        dock.setFeatures(
            QDockWidget.DockWidgetMovable
            | QDockWidget.DockWidgetFloatable
            | QDockWidget.DockWidgetClosable
        )
        return dock

    def _create_docks(self) -> None:
        self.input_dock = self._dock(self.input_panel, "输入", "dockInput")
        self.results_dock = self._dock(self.results_panel, "计算", "dockResults")
        self.history_dock = self._dock(self.history_panel, "历史记录", "dockHistory")
        self.formula_dock = self._dock(self.formula_panel, "公式表", "dockFormula")
        self.unit_dock = self._dock(self.unit_panel, "单位表", "dockUnit")
        self.assign_dock = self._dock(self.assign_panel, "常量与变量", "dockAssign")

    def _build_layout(self) -> None:
        for dock in (
            self.input_dock,
            self.results_dock,
            self.history_dock,
            self.formula_dock,
            self.unit_dock,
            self.assign_dock,
        ):
            dock.setFloating(False)
            dock.show()

        self.addDockWidget(Qt.LeftDockWidgetArea, self.input_dock)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.history_dock)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.formula_dock)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.unit_dock)
        self.tabifyDockWidget(self.formula_dock, self.unit_dock)
        self.formula_dock.raise_()
        # 计算放在右侧区域再横向拆出赋值面板，两者都与窗口同高
        self.addDockWidget(Qt.RightDockWidgetArea, self.results_dock)
        self.splitDockWidget(self.results_dock, self.assign_dock, Qt.Horizontal)

        self._apply_sizes()
        QTimer.singleShot(0, self._apply_sizes)

    # -- 手机布局 ---------------------------------------------------------
    @staticmethod
    def _scroll(page: QWidget) -> QScrollArea:
        """窄屏下让每个标签页能竖向滚动，控件不被压扁。"""
        area = QScrollArea()
        area.setWidget(page)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.viewport().setAutoFillBackground(False)
        return area

    def _build_mobile_layout(self) -> None:
        """手机：上面一个四页标签区，中间计算结果，底部输入框。

        没有任何可拖动的停靠面板——手指在窄屏上拖停靠条只会误操作。
        """
        # 手机上没地方放菜单栏和状态栏，语法说明走输入框旁的按钮
        self.menuBar().hide()
        self.statusBar().hide()

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        self.mobile_tabs = QTabWidget()
        self.mobile_tabs.setObjectName("MobileTabs")
        # 标签栏放在这组页面的下方，手指够得着
        self.mobile_tabs.setTabPosition(QTabWidget.South)
        self.mobile_tabs.setDocumentMode(True)
        self.mobile_tabs.setUsesScrollButtons(True)
        # 键盘弹出会压缩整窗，给标签区留个下限，别被挤成一条
        self.mobile_tabs.setMinimumHeight(150)
        for panel, title in (
            (self.assign_panel, "常量变量"),
            (self.formula_panel, "公式"),
            (self.unit_panel, "单位"),
            (self.history_panel, "历史"),
        ):
            self.mobile_tabs.addTab(self._scroll(panel), title)

        root.addWidget(self.mobile_tabs, 3)
        root.addWidget(self.results_panel, 2)
        root.addWidget(self.input_panel, 0)

        # 输入框贴着屏幕底部，键盘弹出时正好在键盘上方
        self.input_panel.edit.setFocus()

    def _apply_sizes(self) -> None:
        self.resizeDocks(
            [self.input_dock, self.results_dock, self.assign_dock],
            [360, 630, 290],
            Qt.Horizontal,
        )
        self.resizeDocks([self.input_dock, self.history_dock], [190, 300], Qt.Vertical)
        # 公式表与单位表在同一区域叠成标签页，只需给出该区域的总高度
        self.resizeDocks([self.formula_dock, self.unit_dock], [265, 0], Qt.Vertical)

    def _create_menus(self) -> None:
        bar = self.menuBar()

        file_menu = bar.addMenu("文件(&F)")
        open_dir = QAction("打开数据目录", self)
        open_dir.triggered.connect(self.open_data_dir)
        file_menu.addAction(open_dir)
        reload_action = QAction("重新加载数据 (F5)", self)
        reload_action.setShortcut(QKeySequence("F5"))
        reload_action.triggered.connect(self.reload_data)
        file_menu.addAction(reload_action)
        reset_action = QAction("用内置数据覆盖…", self)
        reset_action.triggered.connect(self.reset_data)
        file_menu.addAction(reset_action)
        file_menu.addSeparator()
        quit_action = QAction("退出", self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        view_menu = bar.addMenu("视图(&V)")
        self.dock_actions: list[QAction] = []
        if not self.mobile:
            for dock in (
                self.input_dock,
                self.results_dock,
                self.history_dock,
                self.formula_dock,
                self.unit_dock,
                self.assign_dock,
            ):
                action = dock.toggleViewAction()
                action.setText(dock.windowTitle())
                view_menu.addAction(action)
                self.dock_actions.append(action)
            view_menu.addSeparator()
            reset_layout = QAction("重置布局", self)
            reset_layout.triggered.connect(self._build_layout)
            view_menu.addAction(reset_layout)

        help_menu = bar.addMenu("帮助(&H)")
        help_action = QAction("语法说明", self)
        help_action.setShortcut(QKeySequence("F1"))
        help_action.triggered.connect(self.show_help)
        help_menu.addAction(help_action)
        about_action = QAction("关于", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    def _create_shortcuts(self) -> None:
        for code in range(ord("A"), ord("Z") + 1):
            letter = chr(code)
            shortcut = QAction(self)
            shortcut.setShortcut(QKeySequence(f"Ctrl+Alt+{letter}"))
            shortcut.setShortcutContext(Qt.WindowShortcut)
            shortcut.triggered.connect(
                lambda _checked=False, key=letter: self.assign_current(key)
            )
            self.addAction(shortcut)

    def _connect(self) -> None:
        self.input_panel.env_source = lambda: (
            self._assigned_values(),
            self._assigned_units(),
        )
        self.input_panel.submitted.connect(self.submit)
        self.input_panel.choiceChanged.connect(self._on_choice_changed)
        self.input_panel.edit.textEdited.connect(lambda _text: self.choices.clear())
        self.input_panel.helpRequested.connect(self.show_help)
        self.history_panel.replay.connect(self._replay)
        self.formula_panel.insertRequested.connect(self._insert_formula)
        self.formula_panel.formulaPicked.connect(self._use_formula)
        self.formula_panel.addRequested.connect(self.add_formula)
        self.formula_panel.deleteRequested.connect(self.delete_formula)
        self.unit_panel.addRequested.connect(self.add_unit)
        self.unit_panel.deleteRequested.connect(self.delete_unit)
        self.unit_panel.insertRequested.connect(self._insert_unit)
        self.results_panel.choiceRequested.connect(self._on_formula_choice)
        self.assign_panel.constantChanged.connect(self.edit_constant)
        self.assign_panel.variableAdded.connect(self.add_variable)
        self.assign_panel.removeRequested.connect(self._remove_assignment)
        self.assign_panel.clearRequested.connect(self._clear_assignments)

    # -- 计算 -------------------------------------------------------------
    def _assigned_values(self) -> dict[str, Fraction]:
        return {letter: item.value_si for letter, item in self.assigned.items()}

    def _assigned_units(self) -> dict[str, str]:
        return {letter: item.unit for letter, item in self.assigned.items() if item.unit}

    def submit(self, text: str, *, remember: bool = True) -> None:
        try:
            command = parse_command(
                text, self._assigned_values(), self.choices, self._assigned_units()
            )
        except Exception as exc:  # noqa: BLE001
            self.statusBar().showMessage(f"解析失败：{exc}", 8000)
            return
        self._last_text = text
        self.input_panel.set_ambiguities(command.ambiguities)
        outcome = run_command(command, self._assigned_values(), self.preferred)
        self.results_panel.show_outcome(outcome)
        self.input_panel.refresh_preview()
        # 输入里新定义的字母变量（x=1A）落到「变量」面板，后续可直接引用
        if command.variables and not outcome.error:
            self.assigned.update(command.variables)
            self._refresh_assignments()
        if outcome.error:
            self.statusBar().showMessage(outcome.error, 10000)
            return
        if remember:
            self.history_panel.add(text, outcome.summary())
            self.input_panel.set_history(self.history_panel.items)
        self.statusBar().showMessage(outcome.summary(), 10000)
        self.results_panel.select_first_derived()

    def _on_choice_changed(self, index: int, symbol: str) -> None:
        if not symbol:
            return
        self.choices[index] = symbol
        text = self.input_panel.edit.text().strip()
        if text:
            self.submit(text, remember=False)

    def _on_formula_choice(self, symbol: str, equation: str) -> None:
        """为该量选定一条算式，并按新选择重算当前输入。"""
        self.preferred[symbol] = equation
        if self._last_text:
            self.submit(self._last_text, remember=False)

    def _replay(self, text: str) -> None:
        self.input_panel.set_text(text)
        self.submit(text)

    # -- 赋值 -------------------------------------------------------------
    def assign_current(self, letter: str | None = None) -> None:
        row: ResultRow | None = self.results_panel.current_row()
        if row is None:
            self.statusBar().showMessage("请先在「计算」面板中选择一行结果，再按 Ctrl+Alt+字母。", 6000)
            return
        if letter is None:
            default = row.symbol if len(row.symbol) == 1 and row.symbol.isascii() else ""
            letter, ok = QInputDialog.getText(
                self, "赋给字母", f"把「{row.symbol} = {row.decimal} {row.unit}」赋给哪个字母？", text=default
            )
            if not ok:
                return
        letter = letter.strip()
        if len(letter) != 1 or not letter.isalpha():
            self.statusBar().showMessage("名称只能是一个字母。", 5000)
            return
        if row.value_si is None:
            return
        self.assigned[letter] = Assignment(
            letter, row.value_si, unit=row.unit, dimension=row.dimension
        )
        self._refresh_assignments()
        unit = f" {row.unit}" if row.unit else ""
        self.statusBar().showMessage(
            f"已将 {letter} 设为 {row.decimal}{unit}；在输入中引用该字母时生效。", 6000
        )

    def add_variable(self, letter: str, value_text: str, unit_text: str) -> None:
        """在「变量」面板里添加或改写一个字母变量。"""
        if len(letter) != 1 or not letter.isascii() or not letter.isalpha():
            self.statusBar().showMessage("变量名只能是一个英文字母。", 5000)
            return
        if letter in get_library().constants():
            self.statusBar().showMessage(
                f"{letter} 是常量，请直接修改常量表中的数值。", 5000
            )
            return
        try:
            value = parse_number(value_text.strip())
        except ValueError:
            self.statusBar().showMessage(f"「{value_text.strip()}」不是有效数值。", 5000)
            return
        unit = unit_text.strip()
        if unit:
            matched = resolve_unit(unit, list(get_library().units))
            if not matched:
                self.statusBar().showMessage(f"单位「{unit}」不存在。", 5000)
                return
            unit = matched[0]
        dimension = get_library().units[unit].dimension if unit else ""
        self.assigned[letter] = Assignment(
            letter,
            to_si(value, unit) if unit else value,
            unit=unit,
            dimension=dimension,
        )
        self.assign_panel.clear_editors()
        self._refresh_assignments()
        suffix = f" {unit}" if unit else ""
        self.statusBar().showMessage(
            f"已设 {letter} = {format_decimal(value)}{suffix}。", 6000
        )

    def _refresh_assignments(self) -> None:
        library = get_library()
        constants = [
            (
                item.symbol,
                item.name,
                from_si(item.value, library.default_unit(item.dimension)),
                library.default_unit(item.dimension),
            )
            for item in library.constant_items()
            if item.value is not None
        ]
        self.assign_panel.set_constants(constants)
        items = [self.assigned[key] for key in sorted(self.assigned)]
        self.assign_panel.set_assignments(items)

    def edit_constant(self, symbol: str, text: str) -> None:
        """修改常量（如重力系数 g）的值，写回用户数据后立即生效。"""
        variable = get_library().variables.get(symbol)
        if variable is None:
            return
        try:
            value = parse_number(text.strip())
        except ValueError:
            self._refresh_assignments()
            self.statusBar().showMessage(f"「{text.strip()}」不是有效数值。", 5000)
            return
        if value <= 0:
            self._refresh_assignments()
            self.statusBar().showMessage("常量的数值必须大于 0。", 5000)
            return

        def mutate(_units, variables, _formulas):
            for item in variables.get("variables", []):
                if item.get("symbol") == symbol:
                    item["value"] = format_decimal(value)

        if self._apply_change(mutate):
            unit = get_library().default_unit(variable.dimension)
            self.statusBar().showMessage(
                f"常量已设为 {symbol} = {format_decimal(value)} {unit}。", 6000
            )
        else:
            self._refresh_assignments()

    def _remove_assignment(self, letter: str) -> None:
        if self.assigned.pop(letter, None) is not None:
            self._refresh_assignments()
            self.statusBar().showMessage(f"已删除赋值 {letter}。", 4000)

    def _clear_assignments(self) -> None:
        if not self.assigned:
            return
        self.assigned.clear()
        self._refresh_assignments()
        self.statusBar().showMessage("已清空全部赋值。", 4000)

    # -- 公式 / 单位 ------------------------------------------------------
    def _join_input(self, addition: str) -> str:
        """把新内容接在输入框已有内容之后，只保留必要的分隔逗号。"""
        base = self.input_panel.edit.text().strip().rstrip(",，").strip()
        return f"{base},{addition}" if base else addition

    def _insert_formula(self, formula: Formula) -> None:
        equation = formula.equation.replace(" ", "")
        self.input_panel.set_text(self._join_input(equation))
        self.statusBar().showMessage(
            f"已插入 {formula.pretty}，请补充已知量后按回车键。", 8000
        )

    def _use_formula(self, formula: Formula) -> None:
        target = formula.symbols[0] if formula.symbols else ""
        self.input_panel.set_text(self._join_input(f"={target}"))
        self.statusBar().showMessage(
            f"已填入求解目标 {target}（{formula.pretty}），请补充已知量后按回车键。", 8000
        )

    def _insert_unit(self, symbol: str) -> None:
        """把单位紧接在光标处，例如先写 6 再插入 V 得到 6V。"""
        edit = self.input_panel.edit
        text = edit.text()
        position = edit.cursorPosition()
        edit.setText(text[:position] + symbol + text[position:])
        edit.setCursorPosition(position + len(symbol))
        edit.setFocus()
        self.statusBar().showMessage(f"已插入单位 {symbol}。", 4000)

    def _apply_change(self, mutate) -> bool:
        units_data, variables_data, formulas_data = get_library().to_dicts()
        mutate(units_data, variables_data, formulas_data)
        try:
            library = Library.from_dicts(units_data, variables_data, formulas_data)
        except LibraryError as exc:
            QMessageBox.warning(self, "数据有误", "\n".join(exc.errors[:8]))
            return False
        save_library(library)
        self.formula_panel.reload()
        self.unit_panel.reload()
        self._refresh_assignments()
        return True

    def add_formula(self) -> None:
        dialog = FormulaDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        data = dialog.data()
        if not data["name"] or not data["equation"]:
            QMessageBox.information(self, "信息不完整", "请填写名称与等式。")
            return

        def mutate(_units, _variables, formulas):
            formulas.setdefault("formulas", []).append(data)
            categories = formulas.setdefault("categories", [])
            if data["category"] not in categories:
                categories.append(data["category"])

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已保存公式「{data['name']}」。", 6000)

    def delete_formula(self, formula: Formula) -> None:
        answer = QMessageBox.question(self, "删除公式", f"确认删除公式「{formula.name}」？")
        if answer != QMessageBox.Yes:
            return

        def mutate(_units, _variables, formulas):
            formulas["formulas"] = [
                item for item in formulas.get("formulas", []) if item.get("name") != formula.name
            ]

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已删除公式「{formula.name}」。", 6000)

    def add_unit(self) -> None:
        dialog = UnitDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        data = dialog.data()
        if not data["symbol"]:
            QMessageBox.information(self, "信息不完整", "请填写单位符号。")
            return

        def mutate(units, _variables, _formulas):
            units.setdefault("units", []).append(data)
            for dimension in units.get("dimensions", []):
                if dimension.get("key") == data["dimension"]:
                    dimension.setdefault("units", []).append(data["symbol"])

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已保存单位「{data['symbol']}」。", 6000)

    def delete_unit(self, symbol: str) -> None:
        library = get_library()
        in_use = [v.symbol for v in library.variables.values() if v.dimension == library.units[symbol].dimension]
        units = library.units_of(library.units[symbol].dimension)
        if len(units) <= 1:
            QMessageBox.information(self, "无法删除", "该量纲至少需要保留一个单位。")
            return
        answer = QMessageBox.question(
            self,
            "删除单位",
            f"删除单位「{symbol}」？使用该量纲的物理量（{('、'.join(in_use)) or '无'}）会改用默认单位。",
        )
        if answer != QMessageBox.Yes:
            return

        def mutate(units, _variables, _formulas):
            units["units"] = [
                item for item in units.get("units", []) if item.get("symbol") != symbol
            ]
            for dimension in units.get("dimensions", []):
                if isinstance(dimension.get("units"), list):
                    dimension["units"] = [u for u in dimension["units"] if u != symbol]

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已删除单位「{symbol}」。", 6000)

    # -- 数据维护 ---------------------------------------------------------
    def open_data_dir(self) -> None:
        path = storage.ensure_user_files()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def reload_data(self) -> None:
        try:
            reload_library()
        except (LibraryError, storage.DataError) as exc:
            QMessageBox.warning(self, "数据有误", str(exc))
            return
        self.formula_panel.reload()
        self.unit_panel.reload()
        self.statusBar().showMessage("已重新加载数据。", 5000)

    def reset_data(self) -> None:
        answer = QMessageBox.question(
            self, "使用内置数据覆盖", "将用内置数据覆盖用户数据目录中的 JSON 文件，界面中的修改将会丢失。是否继续？"
        )
        if answer != QMessageBox.Yes:
            return
        try:
            storage.reset_to_defaults()
            reload_library()
        except (LibraryError, storage.DataError) as exc:
            QMessageBox.warning(self, "恢复失败", str(exc))
            return
        self.formula_panel.reload()
        self.unit_panel.reload()
        self.statusBar().showMessage("已使用内置数据覆盖。", 5000)

    # -- 帮助 -------------------------------------------------------------
    def show_help(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("语法说明")
        box.setTextFormat(Qt.RichText)
        box.setText(HELP_TEXT)
        box.setStandardButtons(QMessageBox.Ok)
        box.exec()

    def show_about(self) -> None:
        from .. import __version__

        QMessageBox.about(
            self,
            "关于",
            f"Physics Calculator {__version__}\n\n"
            "初中物理公式自动匹配、方程与方程组求解、单位换算、分数/小数结果。\n"
            f"数据目录：{storage.user_dir()}",
        )

    # -- 窗口状态 ---------------------------------------------------------
    def _settings(self) -> QSettings:
        return QSettings("PhysicsCalc", "PhysicsCalc")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._state_restored:
            self._state_restored = True
            if self.remember_layout and not self.mobile:
                QTimer.singleShot(0, self._restore_state)

    def _restore_geometry(self) -> None:
        if self.mobile:
            # 真机上交给系统全屏；桌面上按手机比例开一个小窗，用来预览
            if QGuiApplication.platformName().lower().startswith(("android", "ios")):
                self.showMaximized()
                return
            self.setWindowTitle("Physics Calculator — 手机界面预览")
            self.resize(MOBILE_PREVIEW[0], MOBILE_PREVIEW[1])
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is not None:
                self.move(screen.availableGeometry().center() - self.rect().center())
            return
        if not self.remember_layout:
            self.resize(1280, 840)
            return
        geometry = self._settings().value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1280, 840)

    def _restore_state(self) -> None:
        settings = self._settings()
        # 面板结构变化后，旧布局不再适用
        if int(settings.value("layoutVersion", 0) or 0) != LAYOUT_VERSION:
            settings.remove("state")
            settings.setValue("layoutVersion", LAYOUT_VERSION)
            return
        state = settings.value("state")
        if state is not None:
            self.restoreState(state)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.remember_layout and not self.mobile:
            settings = self._settings()
            settings.setValue("geometry", self.saveGeometry())
            settings.setValue("state", self.saveState())
        super().closeEvent(event)
