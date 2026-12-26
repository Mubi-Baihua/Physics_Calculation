"""程序入口。"""

from __future__ import annotations

import os
import sys

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .core import storage, updater
from .core.library import (
    Library,
    LibraryError,
    ensure_circuit_formulas,
    load_library,
    set_library,
)
from .core.storage import read_bundled
from .ui.main_window import MainWindow
from .ui.theme import apply_theme, dark_from_scheme, system_dark
from .ui.update_ui import default_download_dir


def _load_data() -> tuple[Library | None, str | None]:
    """优先读取用户数据，出错时回退到内置默认数据。"""
    try:
        return load_library(), None
    except (LibraryError, storage.DataError) as exc:
        message = str(exc)
    try:
        library = Library.from_dicts(
            read_bundled("units"), read_bundled("variables"), read_bundled("formulas")
        )
    except (LibraryError, storage.DataError):
        return None, message
    return library, message


def main(argv: list[str] | None = None) -> int:
    """``--mobile`` 用手机布局启动，方便在桌面上预览 / 调试手机界面。"""
    args = list(sys.argv if argv is None else argv)
    mobile = "--mobile" in args
    if mobile:
        # LongPress 与手机布局都读这两个变量，桌面调试时一并打开
        os.environ["PHYSICS_CALC_MOBILE"] = "1"
        os.environ.setdefault("PHYSICS_CALC_TOUCH", "1")

    app = QApplication(args)
    app.setApplicationName("Physics Calculation")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Physics Calculation")
    dark = system_dark(app)
    app.setStyle("Fusion")

    # 每次启动先清掉下载目录里当前版本及更早版本的本程序安装包
    try:
        updater.cleanup_installers(default_download_dir(), __version__)
    except Exception:  # noqa: BLE001
        pass

    # 所有平台均跟随系统深浅色；环境变量可在任意平台强制指定，方便调试。
    apply_theme(app, dark)
    changed = getattr(app.styleHints(), "colorSchemeChanged", None)
    if changed is not None:
        changed.connect(lambda scheme: apply_theme(app, dark_from_scheme(scheme)))

    font = QFont()
    font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI", "Arial"])
    font.setPointSize(10)
    app.setFont(font)

    # 标题栏、任务栏、任务切换器都用同一套图标：优先 ico（含 16–256 各档，
    # 小尺寸不会糊），没有就退回 png。两张图都跟着 data 目录一起打包。
    for name in ("app.ico", "logo.png"):
        icon_file = storage.bundled_dir() / name
        if icon_file.exists():
            app.setWindowIcon(QIcon(str(icon_file)))
            break

    library, problem = _load_data()
    if library is None:
        QMessageBox.critical(
            None,
            "数据文件有误",
            f"{problem}\n\n数据目录：{storage.user_dir()}\n请修正或删除该目录下的 JSON 文件后重新启动。",
        )
        return 1
    set_library(library)
    # 启动时检查串并联电路的电压/电流公式，旧数据里缺少就自动补上
    added_formulas = ensure_circuit_formulas()
    if problem:
        QMessageBox.warning(
            None,
            "已使用内置数据",
            f"读取自定义数据失败，本次使用内置默认数据：\n\n{problem}\n\n"
            f"数据目录：{storage.user_dir()}",
        )

    window = MainWindow(mobile=True if mobile else None)
    window.show()
    if added_formulas:
        window.statusBar().showMessage(
            "已自动补充公式：" + "、".join(added_formulas), 10000
        )
    window.auto_check_updates()
    return app.exec()
