"""测量停靠窗口的实际尺寸，用于校准 _apply_sizes。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("PHYSICS_CALC_NO_STATE", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from physics_calc.core.library import Library, load_library, set_library  # noqa: E402
from physics_calc.core.storage import read_bundled  # noqa: E402
from physics_calc.ui.main_window import MainWindow  # noqa: E402
from physics_calc.ui.theme import apply_theme  # noqa: E402


def build() -> QApplication:
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    apply_theme(app, False)
    try:
        library = load_library()
    except Exception:  # noqa: BLE001
        library = Library.from_dicts(
            read_bundled("units"), read_bundled("variables"), read_bundled("formulas")
        )
    set_library(library)
    return app


def main() -> int:
    app = build()
    win = MainWindow()
    win.resize(1280, 840)
    win.show()
    from PySide6.QtTest import QTest
    QTest.qWait(400)
    for _ in range(6):
        app.processEvents()

    for name in ("input", "results", "history", "formula", "unit", "assign"):
        dock = getattr(win, f"{name}_dock")
        print(f"{name:8s} {dock.width():4d} x {dock.height():4d}")
    print("window  ", win.width(), "x", win.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
