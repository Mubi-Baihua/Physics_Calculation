"""Focused tests for mobile-facing UI helpers."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from physics_calc.ui.main_window import MainWindow, normalize_variable_name  # noqa: E402
from physics_calc.ui.panels import InputPanel, ResultsPanel  # noqa: E402


class UiHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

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


if __name__ == "__main__":
    unittest.main()
