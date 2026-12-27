"""Focused tests for mobile-facing UI helpers."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QPoint, QRect, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialogButtonBox,
    QDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyleOptionViewItem,
    QTableWidgetItem,
    QTreeWidgetItem,
    QWidget,
)
from physics_calc.core import storage  # noqa: E402
from physics_calc.core.command import parse_command, run_command  # noqa: E402
from physics_calc.core.library import get_library, set_library  # noqa: E402
from physics_calc.ui.main_window import MainWindow, normalize_variable_name  # noqa: E402
from physics_calc.ui import theme  # noqa: E402
from physics_calc.ui.panels import (  # noqa: E402
    HistoryEntry,
    HistoryPanel,
    InputPanel,
    ResultsPanel,
    SettingsPage,
)
from physics_calc.ui.theme import apply_theme, dark_from_scheme  # noqa: E402


class UiHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        apply_theme(cls.app, False)
        font = QFont()
        font.setFamilies(
            ["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI", "Arial"]
        )
        font.setPointSize(10)
        cls.app.setFont(font)

    def test_desktop_theme_follows_hamlog_style_tokens(self) -> None:
        """桌面端配色沿用 F HamLog：主色 #2F6FED、6px 圆角、深浅底色成对。"""
        self.assertEqual(theme.ACCENT, "#2F6FED")
        self.assertEqual(theme.ACCENT_HOVER, "#2A63D4")
        self.assertEqual(theme.ACCENT_PRESSED, "#2356BA")
        self.assertEqual(theme.RADIUS, 6)
        self.assertEqual(theme.RADIUS_CARD, 6)
        self.assertEqual(theme.BG, "#F3F3F3")
        self.assertEqual(theme.SURFACE, "#FFFFFF")
        self.assertEqual(theme.DARK_TOKENS["BG"], "#1E1E1E")
        self.assertEqual(theme.DARK_TOKENS["SURFACE"], "#2D2D2D")
        self.assertIn("background: #2D2D2D;", theme.DARK_QSS)
        self.assertIn("selection-color: #FFFFFF;", theme.DARK_QSS)

    def test_desktop_inserts_symbols_formulas_and_units_at_cursor(self) -> None:
        """电脑端快捷符号、公式和单位都像正常输入一样插在光标处，有选中文字则替换。"""
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(
                os.environ,
                {storage.ENV_OVERRIDE: directory, "PHYSICS_CALC_NO_STATE": "1"},
            ):
                window = MainWindow(mobile=True)
                try:
                    edit = window.input_panel.edit

                    # 快捷符号：在 1 和 2 之间点「+」
                    edit.setText("12")
                    edit.setCursorPosition(1)
                    plus = next(
                        button
                        for button in window.input_panel.keypad.findChildren(QPushButton)
                        if button.text() == "+"
                    )
                    plus.click()
                    self.assertEqual(edit.text(), "1+2")
                    self.assertEqual(edit.cursorPosition(), 2)

                    # 选中文字时替换，而不是把内容挤到一边
                    edit.setText("U=6V,R=4Ω")
                    edit.setSelection(2, 3)
                    window._insert_unit("9V")
                    self.assertEqual(edit.text(), "U=9VR=4Ω")
                    self.assertEqual(edit.cursorPosition(), 4)

                    # 单位紧接在光标处，例如 6 后面插 V 得到 6V
                    edit.setText("U=6,R=4Ω")
                    edit.setCursorPosition(3)
                    window._insert_unit("V")
                    self.assertEqual(edit.text(), "U=6V,R=4Ω")
                    self.assertEqual(edit.cursorPosition(), 4)

                    # 公式插在光标处，不改变光标后面的已有内容
                    formula = get_library().formulas[0]
                    equation = formula.equation.replace(" ", "")
                    edit.setText("A=1,B=2")
                    edit.setCursorPosition(3)
                    window._insert_formula(formula)
                    self.assertEqual(edit.text(), "A=1" + equation + ",B=2")
                    self.assertEqual(edit.cursorPosition(), 3 + len(equation))

                    # 只填求解目标同样插在光标处
                    target = formula.symbols[0] if formula.symbols else ""
                    edit.setText("A=1,B=2")
                    edit.setCursorPosition(3)
                    window._use_formula(formula)
                    self.assertEqual(edit.text(), "A=1=" + target + ",B=2")
                    self.assertEqual(edit.cursorPosition(), 4 + len(target))
                finally:
                    window.close()

    def test_chemistry_dialog_balances_and_calculates(self) -> None:
        """「更多功能 → 化学方程式计算」：配平由横线变等号、默认两行、下拉化学式与质量计算。"""
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(
                os.environ,
                {storage.ENV_OVERRIDE: directory, "PHYSICS_CALC_NO_STATE": "1"},
            ):
                from physics_calc.core import chemistry

                chemistry.reload_elements()
                window = MainWindow(mobile=False)
                try:
                    menus = [action.text() for action in window.menuBar().actions()]
                    self.assertIn("更多功能(&M)", menus)
                    self.assertLess(
                        menus.index("更多功能(&M)"), menus.index("设置(&S)")
                    )
                    window.show_chemistry()
                    dialog = window._chemistry_dialog
                    self.assertIsNotNone(dialog)
                    panel = dialog.panel

                    # 固定两行，无需点「添加」
                    self.assertEqual(len(panel.rows()), 2)
                    first, second = panel.rows()
                    self.assertEqual(panel.arrow_label.text(), "→")

                    panel.reactants_edit.setText("H2 + O2")
                    panel.products_edit.setText("H2O")
                    panel.balance()
                    self.assertEqual(panel.arrow_label.text(), "=")
                    self.assertEqual(panel.equation_label.text(), "2H₂ + O₂ = 2H₂O")
                    self.assertEqual(panel.balance_message.text(), "")

                    # 化学式下拉框列出方程式里的物质
                    items = [
                        first.formula_edit.itemText(i)
                        for i in range(first.formula_edit.count())
                    ]
                    self.assertEqual(items, ["H₂", "O₂", "H₂O"])
                    first.formula_edit.setCurrentText("H2")
                    second.formula_edit.setCurrentText("H2O")
                    self.assertEqual(first.mr_label.text(), "相对分子质量：2")
                    self.assertEqual(second.mr_label.text(), "相对分子质量：18")

                    first.mass_edit.setText("4g")
                    panel.calculate()

                    # 结果只进「表头 + 一行」的结果表，不回填空的输入框
                    self.assertEqual(second.mass_text(), "")
                    self.assertFalse(panel.mass_message.isVisible())
                    self.assertEqual(panel.result_tree.topLevelItemCount(), 1)
                    headers = [
                        panel.result_tree.headerItem().text(i)
                        for i in range(panel.result_tree.columnCount())
                    ]
                    self.assertEqual(headers, ["量", "数值", "分数", "单位", "过程"])
                    row = panel.result_tree.topLevelItem(0)
                    self.assertEqual(
                        [row.text(i) for i in range(5)],
                        [
                            "m(H₂O)",
                            "36",
                            "—",
                            "g",
                            "4 g × (2×18) ÷ (2×2)",
                        ],
                    )

                    # 留空的质量框换成填在第二个框里也成立：求 H2 的质量
                    second.mass_edit.setText("36g")
                    first.mass_edit.setText("")
                    panel.calculate()
                    self.assertEqual(first.mass_text(), "")
                    row = panel.result_tree.topLevelItem(0)
                    self.assertEqual(
                        [row.text(i) for i in range(4)], ["m(H₂)", "4", "—", "g"]
                    )

                    # 除不尽：数值列小数、分数列最简分数
                    second.formula_edit.setEditText("")
                    first.formula_edit.setEditText("")
                    panel.reactants_edit.setText("CH4 + O2")
                    panel.products_edit.setText("CO2 + H2O")
                    panel.balance()
                    first.formula_edit.setCurrentText("H2O")
                    second.formula_edit.setCurrentText("CH4")
                    first.mass_edit.setText("1g")
                    second.mass_edit.setText("")
                    panel.calculate()
                    self.assertEqual(second.mass_text(), "")
                    row = panel.result_tree.topLevelItem(0)
                    self.assertEqual(
                        [row.text(i) for i in range(4)],
                        ["m(CH₄)", "0.44444444", "4/9", "g"],
                    )
                    self.assertEqual(
                        row.text(4), "1 g × (1×16) ÷ (2×18)"
                    )
                    self.assertEqual(
                        row.toolTip(4), "m(CH₄) = 1 g × (1×16) ÷ (2×18) = 4/9 g"
                    )

                    # 修改输入后旧结果立即清掉
                    first.mass_edit.setText("2g")
                    first.mass_edit.textEdited.emit("2g")
                    self.assertEqual(panel.result_tree.topLevelItemCount(), 0)

                    # 未配平或未知化学式给出错误提示，不抛异常
                    panel.products_edit.setText("")
                    panel.balance()
                    self.assertEqual(panel.arrow_label.text(), "→")
                    self.assertIn("生成物不能为空", panel.balance_message.text())
                    dialog.close()
                finally:
                    window.close()

    def test_normalize_variable_name(self) -> None:
        self.assertEqual(normalize_variable_name(" X "), "x")

    def test_reject_invalid_variable_names(self) -> None:
        for value in ("", "ab", "1", "λ"):
            with self.subTest(value=value):
                self.assertIsNone(normalize_variable_name(value))

    def test_keyboard_overlap_is_limited_to_actual_intersection(self) -> None:
        window = QRect(0, 0, 400, 800)
        self.assertEqual(
            MainWindow._overlap_spacer(window, QRect(0, 800, 400, 300), 800), 0
        )
        self.assertEqual(
            MainWindow._overlap_spacer(window, QRect(0, 600, 400, 300), 800), 199
        )

    def test_mobile_keyboard_spacer_uses_window_coordinates_and_limits_estimate(self) -> None:
        window = QRect(0, 0, 400, 800)
        keyboard = QRect(0, 500, 400, 300)
        self.assertEqual(
            MainWindow._mobile_keyboard_spacer(window, keyboard, 800, 800, True),
            299,
        )
        self.assertEqual(
            MainWindow._mobile_keyboard_spacer(window, QRect(), 800, 800, True),
            304,
        )
        self.assertEqual(
            MainWindow._mobile_keyboard_spacer(window, keyboard, 600, 800, True), 0
        )
        self.assertEqual(
            MainWindow._mobile_keyboard_spacer(
                window, QRect(0, 800, 400, 300), 800, 800, True
            ),
            0,
        )

    def test_mobile_keyboard_spacer_background(self) -> None:
        window = MainWindow(mobile=True)
        try:
            spacer = window.keyboard_spacer
            self.assertTrue(spacer.testAttribute(Qt.WA_StyledBackground))

            def center_color() -> QColor:
                spacer.setFixedHeight(40)
                image = QImage(120, 40, QImage.Format_ARGB32)
                image.fill(Qt.transparent)
                spacer.render(image, QPoint(0, 0))
                return QColor(image.pixel(60, 20))

            try:
                apply_theme(self.app, True)
                dark = center_color()
                self.assertLess(dark.lightness(), 100, "深色模式占位条应为深色")
            finally:
                apply_theme(self.app, False)
            light = center_color()
            self.assertEqual(
                (light.red(), light.green(), light.blue()),
                (255, 255, 255),
                "浅色模式键盘占位条应为白色",
            )
        finally:
            window.close()

    def test_system_theme_scheme_and_override(self) -> None:
        with patch.dict(os.environ, {"PHYSICS_CALC_THEME": ""}):
            self.assertTrue(dark_from_scheme(Qt.ColorScheme.Dark))
            self.assertFalse(dark_from_scheme(Qt.ColorScheme.Light))
        with patch.dict(os.environ, {"PHYSICS_CALC_THEME": "light"}):
            self.assertFalse(dark_from_scheme(Qt.ColorScheme.Dark))
        with patch.dict(os.environ, {"PHYSICS_CALC_THEME": "dark"}):
            self.assertTrue(dark_from_scheme(Qt.ColorScheme.Light))

    def test_long_result_error_wraps_in_narrow_panel(self) -> None:
        panel = ResultsPanel()
        panel._show_placeholder(
            "表达式包含多个未知量：压强（p）、力（F）、受力面积（S）。"
            "请先为其赋值，或使用分号联立求解。",
            error=True,
        )

        self.assertTrue(panel.placeholder.wordWrap())
        self.assertGreater(
            panel.placeholder.heightForWidth(180),
            panel.placeholder.fontMetrics().height(),
        )

    def test_mobile_keypad_minimum_width_fits_phone(self) -> None:
        panel = InputPanel()
        panel.setMinimumSize(0, 0)
        panel.set_touch_mode(True)

        self.assertLess(panel.minimumSizeHint().width(), 411)

    def test_mobile_ambiguity_increases_input_minimum_height(self) -> None:
        panel = InputPanel()
        panel.set_touch_mode(True)
        before = panel.minimumSizeHint().height()
        panel.set_ambiguities(
            [
                SimpleNamespace(
                    value=20,
                    unit="N",
                    candidates=("F", "G"),
                    chosen="F",
                    index=0,
                )
            ]
        )

        self.assertGreater(panel.minimumSizeHint().height(), before)

    def test_mobile_layout_fits_with_error_and_ambiguity(self) -> None:
        window = MainWindow(mobile=True)
        window.setGeometry(0, 0, 411, 914)
        window.show()
        self.app.processEvents()

        for index in range(window.mobile_tabs.count()):
            window.mobile_tabs.setCurrentIndex(index)
            self.app.processEvents()
            area = window.mobile_tabs.widget(index)
            page = area.widget()
            self.assertLessEqual(
                page.width(),
                area.viewport().width(),
                window.mobile_tabs.tabText(index),
            )
            for child in page.findChildren(QWidget):
                if child.isVisible() and child.width():
                    position = child.mapTo(page, QPoint(0, 0))
                    self.assertLessEqual(
                        position.x() + child.width(),
                        page.width(),
                        f"{window.mobile_tabs.tabText(index)}: {child.objectName()}",
                    )

        window.mobile_tabs.setCurrentIndex(2)
        formula_tree = window.formula_panel.tree
        fraction_item = None
        for index in range(formula_tree.topLevelItemCount()):
            category = formula_tree.topLevelItem(index)
            for row in range(category.childCount()):
                item = category.child(row)
                formula = item.data(0, Qt.UserRole)
                if getattr(formula, "equation", "").replace(" ", "") == "p=F/S":
                    fraction_item = item
                    break
        self.assertIsNotNone(fraction_item, "p=F/S formula should be in the formula table")
        formula_tree.setCurrentItem(fraction_item)
        formula_tree.topLevelItem(0).addChild(
            QTreeWidgetItem(["x" * 100 + " / S", "超宽公式" * 20])
        )
        formula_tree.header().resizeSections(QHeaderView.ResizeToContents)
        self.app.processEvents()
        self.assertGreater(formula_tree.horizontalScrollBar().maximum(), 0)
        self.assertTrue(formula_tree.horizontalScrollBar().isVisible())
        self.assertLessEqual(
            formula_tree.width(),
            window.mobile_tabs.widget(2).viewport().width(),
        )
        self.assertLessEqual(
            window.mobile_tabs.widget(2).widget().width(),
            window.mobile_tabs.widget(2).viewport().width(),
        )

        window.mobile_tabs.setCurrentIndex(3)
        unit_table = window.unit_panel.table
        row = unit_table.rowCount()
        unit_table.insertRow(row)
        for column, text in enumerate(("unit" * 20, "1" * 40, "conversion " * 20)):
            unit_table.setItem(row, column, QTableWidgetItem(text))
        unit_table.horizontalHeader().resizeSections(QHeaderView.ResizeToContents)
        self.app.processEvents()
        self.assertGreater(unit_table.horizontalScrollBar().maximum(), 0)
        self.assertTrue(unit_table.horizontalScrollBar().isVisible())
        self.assertLessEqual(
            unit_table.width(),
            window.mobile_tabs.widget(3).viewport().width(),
        )
        self.assertLessEqual(
            window.mobile_tabs.widget(3).widget().width(),
            window.mobile_tabs.widget(3).viewport().width(),
        )

        window.submit("50%,20N", remember=False)
        self.app.processEvents()

        panel = window.input_panel
        self.assertTrue(panel.choice_host.isVisible())
        controls = panel.keypad.findChildren(type(panel.run_button), "Key")
        controls.extend([panel.run_button, panel.help_button, panel.settings_button])
        self.assertLessEqual(window.width(), 411)
        self.assertTrue(all(control.geometry().right() < panel.width() for control in controls))
        self.assertLess(
            panel.button_row.geometry().bottom(),
            panel.edit.geometry().top(),
        )

        window.results_panel._show_placeholder(
            "表达式包含多个未知量：压强（p）、力（F）、受力面积（S）。"
            "请先为其赋值，或使用分号联立求解。",
            error=True,
        )
        self.app.processEvents()
        self.assertLessEqual(window.width(), 411)
        self.assertLessEqual(
            window.results_panel.placeholder.geometry().right(),
            window.results_panel.width(),
        )

        window.show_settings()
        self.app.processEvents()
        settings_host = window.mobile_stack.widget(1)
        settings_area = settings_host.findChild(QScrollArea)
        settings_page = settings_area.widget()
        settings_title = next(
            label
            for label in settings_host.findChildren(QLabel)
            if label.text() == "设置"
        )
        title_center = settings_title.mapTo(
            settings_host, QPoint(settings_title.width() // 2, 0)
        ).x()
        self.assertLessEqual(abs(title_center - settings_host.width() // 2), 1)
        self.assertLessEqual(settings_page.width(), settings_area.viewport().width())
        for child in settings_page.findChildren(QWidget):
            if child.isVisible() and child.width():
                position = child.mapTo(settings_page, QPoint(0, 0))
                self.assertLessEqual(
                    position.x() + child.width(),
                    settings_page.width(),
                    f"设置页：{child.objectName()}",
                )

        window.json_editor_page.set_document("formulas.json", "{}")
        window.mobile_stack.setCurrentIndex(2)
        self.app.processEvents()
        self.assertLessEqual(
            window.json_editor_page.width(),
            window.width(),
        )
        title_center = window.json_editor_page.title.mapTo(
            window.json_editor_page,
            QPoint(window.json_editor_page.title.width() // 2, 0),
        ).x()
        self.assertLessEqual(
            abs(title_center - window.json_editor_page.width() // 2),
            1,
        )
        for child in window.json_editor_page.findChildren(QWidget):
            if child.isVisible() and child.width():
                position = child.mapTo(window.json_editor_page, QPoint(0, 0))
                self.assertLessEqual(
                    position.x() + child.width(),
                    window.json_editor_page.width(),
                    f"JSON 编辑器：{child.objectName()}",
                )
        window.close()

    def test_mobile_settings_edit_json_without_import_buttons(self) -> None:
        page = SettingsPage(show_open_dir=False, show_import=False, show_json_editor=True)
        buttons = {button.text(): button for button in page.findChildren(type(page.check_button))}
        self.assertIn("编辑 formulas.json", buttons)
        self.assertIn("编辑 units.json", buttons)
        self.assertIn("编辑 variables.json", buttons)
        self.assertFalse(any(text.startswith("导入 ") for text in buttons))

        requested: list[str] = []
        page.editRequested.connect(requested.append)
        buttons["编辑 formulas.json"].click()
        self.assertEqual(requested, ["formulas"])

    def test_settings_links_open_without_keyboard_focus_outline(self) -> None:
        page = SettingsPage(show_open_dir=False, show_import=False, show_json_editor=True)
        links = [
            label
            for label in page.findChildren(QLabel)
            if label.openExternalLinks()
        ]
        self.assertTrue(links)
        for link in links:
            self.assertEqual(link.textInteractionFlags(), Qt.LinksAccessibleByMouse)
            self.assertEqual(link.focusPolicy(), Qt.NoFocus)

    def test_mobile_json_editor_validates_and_saves_current_file(self) -> None:
        original_library = get_library()
        window = MainWindow(mobile=True)
        try:
            with tempfile.TemporaryDirectory() as directory:
                with patch.dict(os.environ, {storage.ENV_OVERRIDE: directory}):
                    storage.ensure_user_files()
                    formulas_path = Path(directory) / storage.FILES["formulas"]
                    formulas_path.write_text("{", encoding="utf-8")

                    window.edit_mobile_json("formulas")
                    self.assertEqual(window.mobile_stack.currentIndex(), 2)
                    self.assertEqual(window.json_editor_page.editor.toPlainText(), "{")
                    window.save_mobile_json("{")
                    self.assertEqual(formulas_path.read_text(encoding="utf-8"), "{")
                    self.assertEqual(window.json_editor_page.message.objectName(), "Error")

                    formulas = storage.read_bundled("formulas")
                    formulas["formulas"][0]["note"] = "应用内编辑保存"
                    window.save_mobile_json(json.dumps(formulas, ensure_ascii=False, indent=2))
                    self.assertEqual(
                        storage.read_user("formulas")["formulas"][0]["note"],
                        "应用内编辑保存",
                    )
                    self.assertIn("已保存", window.json_editor_page.message.text())
        finally:
            window.close()
            set_library(original_library)

    def test_right_click_assignment_disables_invalid_variable_names(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {storage.ENV_OVERRIDE: directory}):
                window = MainWindow(mobile=True)
                try:
                    window.submit("U=6V,R=4Ω", remember=False)

                    def enter_name() -> None:
                        dialog = QApplication.activeModalWidget()
                        self.assertIsInstance(dialog, QDialog)
                        line_edit = dialog.findChild(QLineEdit)
                        button_box = dialog.findChild(QDialogButtonBox)
                        ok_button = button_box.button(QDialogButtonBox.Ok)
                        line_edit.setText("xy")
                        self.assertFalse(ok_button.isEnabled())
                        line_edit.setText("X")
                        self.assertTrue(ok_button.isEnabled())
                        ok_button.click()

                    QTimer.singleShot(0, enter_name)
                    window.assign_current()
                    self.assertIn("x", window.assigned)
                    self.assertNotIn("xy", window.assigned)
                finally:
                    window.close()

    def test_variables_are_saved_and_restored(self) -> None:
        """字母变量和计算历史一样落盘到 assignments.json，重启后继续可用。"""
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {storage.ENV_OVERRIDE: directory}):
                window = MainWindow(mobile=True)
                try:
                    window.add_variable(" X ", "2", "A")
                    window.submit("y=1/2A", remember=False)
                    self.assertIn("x", window.assigned)
                    self.assertIn("y", window.assigned)
                    path = Path(directory) / storage.ASSIGNMENTS_FILE
                    self.assertTrue(path.exists(), "变量应写入用户目录")
                    saved = json.loads(path.read_text(encoding="utf-8"))
                    self.assertEqual([item["letter"] for item in saved], ["x", "y"])
                    self.assertEqual(
                        saved[0],
                        {"letter": "x", "value_si": "2", "unit": "A", "dimension": "current"},
                    )
                    self.assertEqual(saved[1]["value_si"], "1/2")
                finally:
                    window.close()

                restored = MainWindow(mobile=True)
                try:
                    self.assertEqual(set(restored.assigned), {"x", "y"})
                    self.assertEqual(restored.assigned["x"].value_si, Fraction(2))
                    self.assertEqual(restored.assigned["x"].unit, "A")
                    self.assertEqual(restored.assigned["y"].value_si, Fraction(1, 2))
                    restored.submit("x+y", remember=False)
                    self.assertEqual(restored.results_panel.tree.topLevelItemCount() > 0, True)

                    restored._remove_assignment("x")
                finally:
                    restored.close()

                after_remove = MainWindow(mobile=True)
                try:
                    self.assertEqual(set(after_remove.assigned), {"y"}, "删除 x 后重启只剩 y")
                    after_remove._clear_assignments()
                finally:
                    after_remove.close()
                reopened = MainWindow(mobile=True)
                try:
                    self.assertEqual(reopened.assigned, {}, "清空后重启不再出现旧变量")
                finally:
                    reopened.close()

    def test_history_is_saved_and_restored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {storage.ENV_OVERRIDE: directory}):
                panel = HistoryPanel()
                text = "U=6V,R=4Ω"
                outcome = run_command(parse_command(text))
                panel.add(text, outcome.summary(), outcome=outcome)
                history_file = Path(directory) / storage.HISTORY_FILE
                self.assertTrue(history_file.exists(), "历史应写入用户目录")

                restored = HistoryPanel()
                self.assertEqual([entry.text for entry in restored.entries], [text])
                self.assertEqual(restored.list.count(), 1)
                snapshot = restored.entries[0].outcome
                self.assertIsNotNone(snapshot, "结果快照也应一并恢复")
                self.assertEqual(
                    [row.decimal for row in snapshot.rows],
                    [row.decimal for row in outcome.rows],
                )
                self.assertEqual(restored.entries[0].summary, outcome.summary())

                restored.clear()
                reopened = HistoryPanel()
                self.assertEqual(reopened.entries, [], "清空后重启不应再出现旧历史")

    def test_history_card_follows_dark_theme(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {storage.ENV_OVERRIDE: directory}):
                panel = HistoryPanel()
                item = QListWidgetItem()
                item.setData(Qt.UserRole, HistoryEntry("123a", "未推出新的物理量", stamp="18:45"))
                panel.list.addItem(item)
                panel.list.setCurrentItem(item)
                delegate = panel.list.itemDelegate()

                def render() -> QImage:
                    image = QImage(200, 54, QImage.Format_ARGB32)
                    image.fill(Qt.transparent)
                    painter = QPainter(image)
                    option = QStyleOptionViewItem()
                    option.rect = QRect(0, 0, 200, 54)
                    option.state |= QStyle.State_Selected
                    delegate.paint(painter, option, panel.list.model().index(0, 0))
                    painter.end()
                    return image

                try:
                    apply_theme(self.app, True)
                    self.assertEqual(theme.color("ACCENT_SOFT"), "#22355E")
                    self.assertLess(
                        QColor(render().pixel(20, 20)).lightness(),
                        100,
                        "深色模式下选中的历史卡片应为深色",
                    )
                finally:
                    apply_theme(self.app, False)
                self.assertEqual(theme.color("ACCENT_SOFT"), "#E6EEFD")
                self.assertGreater(
                    QColor(render().pixel(20, 20)).lightness(),
                    200,
                    "切回浅色后卡片应恢复浅蓝",
                )


    def test_update_progress_row_matches_hamlog_template(self) -> None:
        """设置页下载进度条：原生细线样式，自带“下载更新 33%”文字与“取消下载”按钮。"""
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {storage.ENV_OVERRIDE: directory}):
                page = SettingsPage()
        bar = page.update_progress
        self.assertTrue(bar.isTextVisible())
        self.assertEqual(bar.format(), "下载更新 %p%")
        self.assertNotEqual(bar.style(), self.app.style(), "进度条单独套原生样式")
        self.assertTrue(bar.property("nativeProgressStyle"), "进度条单独套 Windows 原生样式")
        self.assertNotEqual(bar.style(), self.app.style(), "不沿用 Fusion 的粗进度条样式")
        self.assertEqual(page.cancel_update_button.text(), "取消下载")
        self.assertTrue(page.cancel_update_button.isHidden())

        page.set_update_progress(1, 3, active=True)
        self.assertFalse(page.progress_box.isHidden())
        self.assertEqual(bar.value(), 33)
        self.assertEqual(bar.format(), "下载更新 %p%")
        self.assertFalse(page.cancel_update_button.isHidden())

        clicked = []
        page.cancelUpdateRequested.connect(lambda: clicked.append(True))
        page.cancel_update_button.click()
        self.assertEqual(clicked, [True], "点击取消下载发出信号")

        page.set_update_progress(0, 0, active=True)
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 0), "探测下载源时显示忙碌态")
        self.assertEqual(bar.format(), "正在连接下载源…")

        page.set_update_progress(100, 100, active=False)
        self.assertTrue(page.progress_box.isHidden(), "下载结束后隐藏进度条")
        self.assertTrue(page.cancel_update_button.isHidden(), "下载结束后不再显示取消按钮")

        page.set_update_progress(0, 0, active=False)
        self.assertTrue(page.progress_box.isHidden())

        # 版本号单独一行，不与「自动更新 / 检查更新」挤在一起，长 Preview 版本号也能显示全
        self.assertTrue(page.version_label.wordWrap())
        layout = page.layout()
        self.assertTrue(
            any(layout.itemAt(i).widget() is page.version_label for i in range(layout.count())),
            "版本号应是独立一行",
        )
        for i in range(layout.count()):
            item = layout.itemAt(i)
            sub = item.layout()
            if sub is not None:
                widgets = [sub.itemAt(j).widget() for j in range(sub.count())]
                self.assertNotIn(page.version_label, widgets, "版本号不应再放进横向控件行")


    def test_update_reuses_existing_installer_in_download_dir(self) -> None:
        """下载目录已有同名且完整的安装包时，点「下载更新」不再重复下载，直接进入安装确认。"""
        from physics_calc.core.updater import ReleaseAsset, ReleaseInfo
        from physics_calc.ui import update_ui

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            asset = ReleaseAsset(
                "Physics Calculation 1.0.2651.9 setup.exe",
                "https://example.com/setup.exe",
                5,
            )
            update = ReleaseInfo("1.0.2651.9", "v1.0.2651.9", "", "", "", "", (asset,))
            existing = folder / asset.name
            existing.write_bytes(b"12345")

            manager = update_ui.UpdateManager()
            manager.current = update
            hints: list[str] = []
            prompts: list[tuple[str, bool]] = []
            manager.hintChanged.connect(hints.append)
            manager._prompt_install = lambda version, reused=False: prompts.append(
                (version, reused)
            )
            with patch.object(update_ui, "default_download_dir", return_value=folder), patch.object(
                update_ui.updater, "download_file", side_effect=AssertionError("不应再下载")
            ):
                manager.start_download()

            self.assertEqual(prompts, [("1.0.2651.9", True)], "直接进入安装确认")
            self.assertEqual(manager.downloaded, existing, "复用下载目录中的安装包")
            self.assertEqual((manager.done, manager.total), (5, 5))
            self.assertFalse(manager.busy, "没有发起下载")
            self.assertIn("已找到", manager.message)
            self.assertTrue(any("已找到" in text for text in hints))


if __name__ == "__main__":
    unittest.main()
