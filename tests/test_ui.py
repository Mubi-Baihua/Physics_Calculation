"""Focused tests for mobile-facing UI helpers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QRect  # noqa: E402
from physics_calc.ui.main_window import MainWindow, normalize_variable_name  # noqa: E402


class UiHelperTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
