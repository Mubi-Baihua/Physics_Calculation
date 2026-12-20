"""桌面端在线更新流程（PySide6）。

* 启动时（勾选「自动更新」）或点「检查更新」时在后台线程请求 GitHub Release；
* 发现新版本 → 弹窗询问是否下载 → 确认后先在下载目录里找同名且完整的安装包，
  找到就直接进入安装确认、不再下载；否则在后台下载，进度只显示在设置页，
  下载期间界面照常可用；
* 下载完成 → 弹窗询问是否现在安装 → 确认后启动安装程序并退出当前程序。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QSettings, QStandardPaths, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core import updater
from ..core.updater import ReleaseInfo, UpdateError


class UpdateNotesDialog(QDialog):
    """发现新版本弹窗：把 Release 的 Markdown 发布说明解析后展示。"""

    def __init__(
        self, update: ReleaseInfo, current: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("发现新版本")
        self.setModal(True)
        self.resize(480, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        header = QLabel(
            f"发现新版本 <b>{update.version}</b>（当前版本 {current}）<br>是否现在下载更新？"
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        notes = update.notes.strip()
        if not notes:
            notes = "点击「下载更新」后会在后台下载，可在设置页查看进度，下载期间可以继续使用。"
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setMarkdown(notes)
        browser.setMinimumHeight(160)
        layout.addWidget(browser, 1)

        buttons = QDialogButtonBox()
        later = buttons.addButton("稍后", QDialogButtonBox.RejectRole)
        download = buttons.addButton("下载更新", QDialogButtonBox.AcceptRole)
        download.setDefault(True)
        later.clicked.connect(self.reject)
        download.clicked.connect(self.accept)
        layout.addWidget(buttons)


def default_download_dir() -> Path:
    location = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
    if location:
        return Path(location)
    return Path.home() / "Downloads"


def launch_installer(path: Path) -> str | None:
    """启动下载好的安装包；成功返回 None，失败返回错误说明。"""
    target = str(path)
    try:
        if sys.platform.startswith("win"):
            os.startfile(target)  # type: ignore[attr-defined]
            return None
        if sys.platform == "darwin":
            ok, _pid = QProcess.startDetached("open", [target])
        else:
            ok, _pid = QProcess.startDetached("xdg-open", [target])
        if not ok:
            return "无法启动安装程序"
        return None
    except OSError as exc:
        return str(exc)


class UpdateManager(QObject):
    """管理检查更新与后台下载；进度/提示通过信号发给设置页。"""

    #: (done_bytes, total_bytes)
    progressChanged = Signal(object, object)
    #: 状态提示文字（设置页版本行下方显示）
    hintChanged = Signal(str)
    #: 下载状态：True 表示下载中（设置页显示进度条）
    busyChanged = Signal(bool)

    _checkDone = Signal(bool, object, object)  # manual, ReleaseInfo|None, error|None
    _progress = Signal(object, object)
    _downloadDone = Signal(object, object)  # path|None, error|None

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._checking = False
        self._downloading = False
        self._cancel = threading.Event()
        self._job_id = 0
        self.current: ReleaseInfo | None = None
        self.downloaded: Path | None = None
        self.done = 0
        self.total = 0
        self.message = ""
        self._last_emit = 0.0
        self._last_percent = -1

        self._checkDone.connect(self._on_check_done)
        self._progress.connect(self._on_progress)
        self._downloadDone.connect(self._on_download_done)

    # -- 配置 -------------------------------------------------------------
    @staticmethod
    def auto_update_enabled() -> bool:
        return bool(QSettings("PhysicsCalc", "PhysicsCalc").value("settings/auto_update", True, type=bool))

    @property
    def busy(self) -> bool:
        return self._checking or self._downloading

    # -- 检查更新 ---------------------------------------------------------
    def check(self, *, manual: bool = False) -> None:
        if self.busy:
            if manual and self._downloading and self.current is not None:
                self.hintChanged.emit(f"正在下载新版本 {self.current.version}…")
            return
        self._checking = True
        self._job_id += 1
        job = self._job_id
        if manual:
            self.hintChanged.emit("正在检查更新…")

        def work() -> None:
            try:
                update, _latest = updater.check_latest_release(__version__)
                self._checkDone.emit(manual, update, None)
            except UpdateError as exc:
                self._checkDone.emit(manual, None, str(exc))
            except Exception as exc:  # noqa: BLE001
                self._checkDone.emit(manual, None, f"检查更新失败：{exc}")

        threading.Thread(target=work, name="update-check", daemon=True).start()

    def cancel(self) -> None:
        """请求取消当前下载：后台线程检测到后停止并把临时文件清掉。"""
        if not self._downloading:
            return
        self._cancel.set()
        self.hintChanged.emit("正在取消下载…")

    def _on_check_done(self, manual: bool, update: object, error: object) -> None:
        self._checking = False
        if error:
            if manual:
                self.hintChanged.emit(str(error))
            return
        if not isinstance(update, ReleaseInfo):
            if manual:
                self.hintChanged.emit(f"当前版本 {__version__} 已是最新版本。")
            return
        self.current = update
        self.done = 0
        self.total = 0
        parent = self.parent() if isinstance(self.parent(), QWidget) else None
        dialog = UpdateNotesDialog(update, __version__, parent)
        if dialog.exec() == QDialog.Accepted:
            self.start_download()
        else:
            self.hintChanged.emit(f"发现新版本 {update.version}，已暂缓下载。")

    # -- 下载 -------------------------------------------------------------
    def start_download(self) -> None:
        update = self.current
        if update is None or self._downloading:
            return
        asset = update.asset_for()
        if asset is None:
            self.hintChanged.emit("当前平台没有可用的安装包。")
            return
        download_dir = default_download_dir()
        dest = download_dir / asset.name
        existing = updater.find_existing_installer(
            download_dir, asset.name, int(asset.size or 0)
        )
        if existing is not None:
            # 下载目录里已有同名且完整的安装包：不再重复下载，直接进入安装确认
            self.downloaded = existing
            self.done = self.total = int(asset.size or 0)
            if not self.total:
                try:
                    self.total = self.done = existing.stat().st_size
                except OSError:
                    pass
            self.message = f"已找到已下载的新版本 {update.version}，直接安装。"
            self.hintChanged.emit(self.message)
            self.progressChanged.emit(self.done, self.total)
            self._prompt_install(update.version, reused=True)
            return
        self._downloading = True
        self._cancel.clear()
        self.done = 0
        self.total = asset.size or 0
        self.downloaded = None
        self.message = f"正在下载新版本 {update.version}…"
        self.busyChanged.emit(True)
        self.hintChanged.emit(self.message)
        self.progressChanged.emit(self.done, self.total)
        self._job_id += 1
        job = self._job_id

        def on_progress(done: int, total: int) -> None:
            if job != self._job_id:
                return
            now = time.monotonic()
            percent = int(done * 100 / total) if total else 0
            if now - self._last_emit < 0.12 and percent == self._last_percent and done != total:
                return
            self._last_emit = now
            self._last_percent = percent
            self._progress.emit(done, total)

        def work() -> None:
            try:
                path = updater.download_file(
                    asset.url,
                    dest,
                    progress=on_progress,
                    threads=16,
                    cancel=self._cancel,
                )
                self._downloadDone.emit(path, None)
            except UpdateError as exc:
                self._downloadDone.emit(None, str(exc))
            except Exception as exc:  # noqa: BLE001
                self._downloadDone.emit(None, f"下载失败：{exc}")

        threading.Thread(target=work, name="update-download", daemon=True).start()

    def _on_progress(self, done: object, total: object) -> None:
        self.done = int(done or 0)
        self.total = int(total or 0)
        if self._cancel.is_set():
            # 用户已在取消：不再用新的下载进度覆盖「正在取消下载…」
            return
        if self.total:
            # 顶部只写「正在下载新版本 X…」，百分比与 MB 数由设置页下方那行显示
            self.message = (
                f"正在下载新版本 {self.current.version if self.current else ''}…"
            )
        self.progressChanged.emit(self.done, self.total)
        if self.total:
            self.hintChanged.emit(self.message)

    def _on_download_done(self, path: object, error: object) -> None:
        self._downloading = False
        self.busyChanged.emit(False)
        if self._cancel.is_set() or str(error or "") == "已取消下载":
            # 用户主动取消不算失败：不弹错误框，收起进度并保留当前版本
            self._cancel.clear()
            self.downloaded = None
            self.done = 0
            self.total = 0
            self.message = "已取消下载更新。"
            self.hintChanged.emit(self.message)
            return
        if error or not path:
            self.message = str(error or "下载失败")
            self.hintChanged.emit(self.message)
            QMessageBox.warning(
                self.parent() if isinstance(self.parent(), QWidget) else None,
                "下载失败",
                str(error or "下载失败"),
            )
            return
        self.downloaded = Path(str(path))
        self.done = self.total or self.done
        version = self.current.version if self.current else ""
        self.message = f"新版本 {version} 已下载完成。"
        self.hintChanged.emit(self.message)
        self.progressChanged.emit(self.done, self.total)
        self._prompt_install(version)

    def _prompt_install(self, version: str, *, reused: bool = False) -> None:
        """询问是否立即安装：``reused`` 表示复用下载目录里已有的安装包、没有重新下载。"""
        box = QMessageBox(self.parent() if isinstance(self.parent(), QWidget) else None)
        box.setIcon(QMessageBox.Question)
        if reused:
            box.setWindowTitle("安装包已存在")
            box.setText(
                f"新版本 {version} 的安装包已在下载目录中：\n{self.downloaded}\n\n"
                "是否现在安装？安装程序会自动启动，当前程序随后退出。"
            )
        else:
            box.setWindowTitle("下载完成")
            box.setText(
                f"新版本 {version} 已下载完成：\n{self.downloaded}\n\n是否现在安装？"
                "安装程序会自动启动，当前程序随后退出。"
            )
        install_btn = box.addButton("立即安装", QMessageBox.AcceptRole)
        box.addButton("稍后", QMessageBox.RejectRole)
        box.setDefaultButton(install_btn)
        box.exec()
        if box.clickedButton() is install_btn:
            problem = launch_installer(self.downloaded)
            if problem:
                QMessageBox.warning(
                    self.parent() if isinstance(self.parent(), QWidget) else None,
                    "无法启动安装程序",
                    f"{problem}\n\n安装包位置：{self.downloaded}",
                )
                return
            app = QApplication.instance()
            if app is not None:
                app.quit()
