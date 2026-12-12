"""Android 打包入口。

pyside6-android-deploy 要求入口文件必须叫 ``main.py`` 并且位于项目目录根部；
构建时这个文件会被复制成 ``build_android/main.py``，``physics_calc`` 包就在旁边，
Android 上的应用根目录本身在 sys.path 上，所以直接 import 即可。

另外这里负责两件与桌面版不同的事：

1. 把用户数据目录固定到应用私有目录；
2. 装一个崩溃兜底：Python 层异常、以及 native 段的致命信号，都尽量留下线索。
   手机上没法像桌面那样看控制台，日志同时写进 stderr（进 logcat）和
   ``Android/data/<包名>/files/crash.log``（用文件管理器就能看到）。
"""

from __future__ import annotations

import os
import sys
import traceback


def _package_name() -> str | None:
    """从 p4a 注入的私有目录反推包名（``/data/user/0/<包名>/files``）。"""
    private = os.environ.get("ANDROID_PRIVATE") or ""
    parts = [p for p in private.split("/") if p]
    # .../<包名>/files
    if len(parts) >= 2 and parts[-1] == "files":
        return parts[-2]
    return None


def _log_targets() -> list[str]:
    """能写日志的位置，按“用户越容易看到”排序。"""
    targets: list[str] = []
    package = _package_name()
    if package:
        # 应用专属外部目录：不需要任何权限，文件管理器可直接访问
        targets.append(f"/storage/emulated/0/Android/data/{package}/files")
    private = os.environ.get("ANDROID_PRIVATE")
    if private:
        targets.append(private)
    return targets


def _write_crash_log(text: str) -> None:
    for directory in _log_targets():
        try:
            os.makedirs(directory, exist_ok=True)
            with open(os.path.join(directory, "crash.log"), "a", encoding="utf-8") as fp:
                fp.write(text)
                fp.write("\n")
            return
        except OSError:
            continue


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


def _install_fault_handlers() -> None:
    """让段错误、abort 这类 native 崩溃也能在日志里留下调用栈。"""
    try:
        import faulthandler

        faulthandler.enable()
    except Exception:  # pragma: no cover - 个别平台没有 faulthandler
        pass

    def _hook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        sys.stderr.write(text)
        sys.stderr.flush()
        _write_crash_log(f"===== {exc_type.__name__} =====\n{text}")

    sys.excepthook = _hook


def run() -> int:
    os.environ.setdefault("PHYSICS_CALC_MOBILE", "1")
    _prepare_data_dir()
    _install_fault_handlers()

    try:
        from physics_calc.app import main as app_main

        return app_main()
    except BaseException:
        text = traceback.format_exc()
        sys.stderr.write(text)
        sys.stderr.flush()
        _write_crash_log(f"===== 启动失败 =====\n{text}")
        raise


if __name__ == "__main__":
    raise SystemExit(run())
