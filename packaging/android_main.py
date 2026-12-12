"""Android 打包入口。

pyside6-android-deploy 要求入口文件必须叫 ``main.py`` 并且位于项目目录根部；
构建时这个文件会被复制成 ``build_android/main.py``，``physics_calc`` 包就在旁边，
Android 上的应用根目录本身在 sys.path 上，所以直接 import 即可。
"""

from __future__ import annotations

import os


def run() -> int:
    from physics_calc.app import main as app_main

    # 手机上数据目录必须是应用私有目录，storage 里会据此选择可写路径
    os.environ.setdefault("PHYSICS_CALC_MOBILE", "1")
    return app_main()


if __name__ == "__main__":
    raise SystemExit(run())
