"""以手机界面启动：``python run_mobile.py``

和 ``python run.py`` 的唯一区别是传入 ``--mobile``：
不创建可拖动的停靠面板，改成「四页标签区 / 计算结果 / 输入框」三段固定布局，
窗口按手机比例 411×914 打开。真机（Android/iOS）上会自动走同一套布局。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from physics_calc.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main([sys.executable, "--mobile", *sys.argv[1:]]))
