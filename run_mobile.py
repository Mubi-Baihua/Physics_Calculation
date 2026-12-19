"""以手机界面启动（Flet）：``python run_mobile.py``

手机端界面由 Flet（Flutter / Material 3）实现，与桌面端 PySide6 界面分开：
计算核心、公式/单位/变量数据和历史记录（``history.json``）两边共用。
本脚本在电脑上以手机窗口预览同一套界面；Android 安装包内由
``src/mobile_main.py`` 作为入口运行同一份 ``physics_calc.mobile.app``。

依赖：``pip install -e ".[mobile]"``（首次运行会自动下载 flet-desktop 客户端）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def main() -> None:
    import flet as ft

    from physics_calc.mobile.app import main as mobile_main

    # mobile_main(page) 既可作为 ft.run 的目标，也可直接传 page 调用。
    ft.run(mobile_main)


if __name__ == "__main__":
    main()
