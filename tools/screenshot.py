"""开发辅助：渲染主窗口截图（不弹窗，直接存 PNG）。

用法：python tools/screenshot.py [输出目录]
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("PHYSICS_CALC_DATA", str(ROOT / "shots" / "_data"))
os.environ.setdefault("QT_QPA_PLATFORM", "windows")
os.environ["PHYSICS_CALC_NO_STATE"] = "1"

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from physics_calc.core.library import get_library, load_library, set_library  # noqa: E402
from physics_calc.ui.main_window import MainWindow  # noqa: E402
from physics_calc.ui.theme import apply_theme  # noqa: E402

DEMOS = [
    ("U=6V,R=4Ω", "main_electric"),
    ("x=1A,b=2A,x+b", "main_variables"),
    ("R1=10Ω,R2=20Ω", "main_parallel"),
    ("x+y=3;x-y=1", "main_system"),
    ("6V > mV", "main_convert"),
]


def main() -> int:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "shots"
    output.mkdir(parents=True, exist_ok=True)

    app = QApplication([])
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"])
    font.setPointSize(9)
    app.setFont(font)
    apply_theme(app, False)
    set_library(load_library())

    window = MainWindow()
    window.resize(1280, 840)
    window.show()
    QTest.qWait(400)

    for text, name in DEMOS:
        window.input_panel.set_text(text, focus=False)
        window.submit(text)
        QTest.qWait(300)
        path = output / f"{name}.png"
        window.grab().save(str(path))
        print(path.name)

    # 赋值面板演示
    window.submit("U=6V,R=4Ω")
    window.results_panel.tree.setCurrentItem(window.results_panel.tree.topLevelItem(0))
    window.assign_current("a")
    window.results_panel.tree.setCurrentItem(window.results_panel.tree.topLevelItem(2))
    window.assign_current("I")
    QTest.qWait(200)
    window.grab().save(str(output / "main_assign.png"))
    print("main_assign.png")

    # 单位表
    window.unit_dock.raise_()
    window.unit_panel.dimension.setCurrentIndex(0)
    window.unit_panel.value.setText("2.5")
    QTest.qWait(300)
    window.grab().save(str(output / "main_units.png"))
    print("main_units.png")

    print("formulas:", len(get_library().formulas))
    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
