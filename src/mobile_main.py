"""Flet 手机端入口（``flet build apk`` 打包时由 Flet 自动启动）。

桌面预览请运行仓库根目录的 ``run_mobile.py``；Android 安装包里由 Flet
（serious_python）直接执行本模块，所以这里在顶层调用 ``ft.run``。
"""

from __future__ import annotations

from physics_calc.mobile.app import main

main()
