"""Flet 手机端界面（深度适配 Android）。

只依赖 ``flet`` 与 ``physics_calc.core``，不引入 PySide6，
因此可以直接用 ``flet build apk`` 打进 Android 安装包。

注意：``controller`` 与 ``history`` 是纯 Python 模块，测试与业务复用
不需要安装 flet，所以这里延迟到调用 ``main()`` 时才导入 ``app``。
"""

from __future__ import annotations

__all__ = ["main"]


def main(*args, **kwargs):
    """启动 Flet 手机界面（延迟导入 ``physics_calc.mobile.app``）。"""
    from .app import main as _main

    return _main(*args, **kwargs)
