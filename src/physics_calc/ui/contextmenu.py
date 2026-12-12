"""触摸屏上的「长按菜单」。

桌面靠鼠标右键，Android / iOS 上没有右键：Qt 偶尔会把长按合成为
ContextMenu 事件，但在 item view（表格、列表、树）里这条链路经常被
滚动、选中、QScroller 吃掉，表现就是「长按毫无反应」。

这里不再依赖平台，自己识别一次长按：按下后不动、超过 500ms 就调用
和右键完全相同的处理函数，坐标同样是 viewport 局部坐标，所以
``itemAt(position)`` 之类的代码一行都不用改。
"""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

#: 按住多久算长按（毫秒）
LONG_PRESS_MS = 500
#: 和系统 ContextMenu 事件的去重窗口（秒），避免同一个手势弹两次
DEDUPE_SECONDS = 0.7


def is_mobile_platform() -> bool:
    """是否是手机 / 平板；``PHYSICS_CALC_MOBILE=1`` 可在桌面上强制预览手机界面。"""
    if os.environ.get("PHYSICS_CALC_MOBILE"):
        return True
    name = QGuiApplication.platformName().lower()
    return name.startswith("android") or name.startswith("ios")


def is_touch_platform() -> bool:
    """是否处在触摸设备上；``PHYSICS_CALC_TOUCH=1`` 可在桌面上强制开启，方便调试。"""
    if os.environ.get("PHYSICS_CALC_TOUCH"):
        return True
    return is_mobile_platform()


class _LongPress(QObject):
    """装在 viewport 上的事件过滤器：识别「按住不动」。"""

    def __init__(self, parent: QWidget, handler, delay: int = LONG_PRESS_MS):
        super().__init__(parent)
        self._handler = handler
        self._origin = QPoint()
        self._armed = False
        self._last_menu = 0.0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay)
        self._timer.timeout.connect(self._fire)

    def note_context_menu(self) -> None:
        """系统自己发了右键事件，长按这边就别再补一次。"""
        self._last_menu = time.monotonic()
        self._disarm()

    def _disarm(self) -> None:
        self._armed = False
        self._timer.stop()

    def _fire(self) -> None:
        if not self._armed:
            return
        self._disarm()
        if time.monotonic() - self._last_menu < DEDUPE_SECONDS:
            return
        self._last_menu = time.monotonic()
        self._handler(self._origin)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self._origin = event.position().toPoint()
            self._armed = True
            self._timer.start()
        elif kind == QEvent.MouseMove and self._armed:
            # 手指一动就当成滚动，不再算长按
            moved = (event.position().toPoint() - self._origin).manhattanLength()
            if moved > QApplication.startDragDistance():
                self._disarm()
        elif kind in (QEvent.MouseButtonRelease, QEvent.Leave, QEvent.Wheel):
            self._disarm()
        return False


def enable_long_press(widget: QWidget, handler) -> None:
    """给已经挂了 ``CustomContextMenu`` 的控件补上长按。

    ``handler`` 收到的坐标是 viewport 局部坐标，和
    ``customContextMenuRequested`` 完全一致。
    """
    if not is_touch_platform():
        return
    target = widget.viewport() if hasattr(widget, "viewport") else widget
    watcher = _LongPress(widget, handler)
    # 系统真发了右键事件就记一笔，长按逻辑据此去重
    widget.customContextMenuRequested.connect(lambda _pos: watcher.note_context_menu())
    target.installEventFilter(watcher)
    widget.setAttribute(Qt.WA_AcceptTouchEvents, True)
