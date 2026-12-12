"""Android 打包入口。

pyside6-android-deploy 要求入口文件必须叫 ``main.py`` 并且位于项目目录根部；
构建时这个文件会被复制成 ``build_android/main.py``，``physics_calc`` 包就在旁边，
Android 上的应用根目录本身在 sys.path 上，所以直接 import 即可。
"""

from __future__ import annotations

import os


def _prepare_data_dir() -> None:
    """把用户数据目录固定到应用私有目录。

    storage.user_dir() 在没有 APPDATA / XDG_CONFIG_HOME 时退回 ``~/.config``，
    而 Android 上 HOME 指向哪里并不确定，可能不可写。python-for-android 会提供
    ANDROID_PRIVATE（应用私有目录），直接用它最稳；用户自己指定过
    PHYSICS_CALC_DATA 时不覆盖。
    """
    if os.environ.get("PHYSICS_CALC_DATA"):
        return
    private = os.environ.get("ANDROID_PRIVATE") or os.environ.get("HOME")
    if private:
        os.environ["PHYSICS_CALC_DATA"] = os.path.join(private, "data")


def run() -> int:
    os.environ.setdefault("PHYSICS_CALC_MOBILE", "1")
    _prepare_data_dir()

    from physics_calc.app import main as app_main

    return app_main()


if __name__ == "__main__":
    raise SystemExit(run())
