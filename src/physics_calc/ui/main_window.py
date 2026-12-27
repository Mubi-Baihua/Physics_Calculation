"""主窗口：六个面板各自可拖动、浮动、叠成标签页，布局会记住。"""

from __future__ import annotations

import json
import os

from fractions import Fraction

from PySide6.QtCore import (
    QEvent,
    QRegularExpression,
    QRect,
    QSettings,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QGuiApplication,
    QKeySequence,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import storage
from ..core.assignments import load_assignments, save_assignments
from ..core.chemistry import (
    ChemistryError,
    parse_elements,
    reload_elements,
    set_elements,
)
from ..core.command import Assignment, ResultRow, parse_command, run_command
from ..core.numbers import format_decimal, parse_number
from ..core.library import (
    Formula,
    Library,
    LibraryError,
    from_si,
    get_library,
    reload_library,
    resolve_unit,
    save_library,
    set_library,
    to_si,
)
from .chemistry_ui import ChemistryDialog
from .contextmenu import is_mobile_platform
from .panels import (
    AssignPanel,
    FormulaDialog,
    FormulaPanel,
    HelpDialog,
    HistoryPanel,
    InputPanel,
    JsonEditorPage,
    ResultsPanel,
    SettingsDialog,
    SettingsPage,
    UnitDialog,
    UnitPanel,
    copy_hint,
    fit_dialog,
)
from .update_ui import UpdateManager

LAYOUT_VERSION = 5


def normalize_variable_name(value: str) -> str | None:
    """Return a normalized one-letter ASCII variable name, if valid."""
    letter = (value or "").strip().lower()
    if len(letter) == 1 and letter.isascii() and letter.isalpha():
        return letter
    return None

#: 桌面上预览手机界面时的窗口尺寸，接近主流手机的逻辑分辨率
MOBILE_PREVIEW = (411, 914)

HELP_TEXT = """<b>输入规则</b>
<ul>
<li><b>逗号</b>：分隔多个已知量，例如 <code>U=6V,R=4Ω</code>。空格仅用于视觉分隔，不影响解析。</li>
<li><b>分号</b>：联立求解，例如 <code>x+y=3;x-y=1</code>、<code>U=6V;I=U/R</code>。</li>
<li><b>等号</b>：赋值或方程，例如 <code>m=2kg</code>、<code>2x+3=7</code>、<code>1/R=1/4+1/6</code>。</li>
<li><b>不等式</b>：运算符与 Python 一致，例如 <code>2x+3&gt;7</code>、<code>x^2-5x+6&lt;=0</code>，程序给出解集。</li>
<li><b>等号后只写符号</b>：指定求解目标，例如 <code>U=6V,R=4Ω,=I</code>。</li>
<li><b>大于号</b>：右侧为单位时进行单位换算，例如 <code>6V &gt; mV</code>；右侧留空则列出该量纲的全部单位。</li>
<li>单位可省略，此时采用默认单位；大小写不敏感，<code>ma</code> 与 <code>MA</code> 均识别为 mA。</li>
<li>全角与半角不做区分，<code>Ｕ＝６Ｖ，Ｒ＝４Ω</code> 与半角写法等价。</li>
<li>上标可写作 <code>x^2</code> 或 <code>x²</code>；乘法用 <code>*</code>，除法用 <code>/</code>。</li>
<li><b>平方根</b>：<code>√8</code>、<code>√(3+4)</code>、<code>sqrt(8)</code> 都可以。</li>
<li><b>立方根 / n 次根</b>：<b>根号后紧跟的数字是根指数</b>，例如 <code>9√3</code> 是 9 的立方根（³√9）、<code>8√3</code> = 2、<code>16√4</code> 是 16 的四次方根；<b>根号前用括号隔开表示倍数</b>，例如 <code>3(√9)</code> 是 3 倍根号 9，等于 9。</li>
<li><b>三角函数</b>：<code>sin30</code>、<code>sin(30°)</code>、<code>cos60</code>、<code>tan45</code>，默认按「度」算；要按弧度写 <code>sin(0.5rad)</code>。空格、全角都会被忽略。</li>
<li><b>精确形式统一写在「分数」列</b>：<code>√8</code> 显示 <code>2√2</code>、<code>sin45</code> 显示 <code>√2/2</code>、<code>9√3</code> 显示 <code>³√9</code>，也就是化简前/计算前的根式写法；数值列仍给小数。</li>
<li><b>字母变量</b>：变量名限一个英文字母；<code>x=1A,b=2A</code> 定义变量后，<code>x+b</code> 直接得 <code>3A</code>；也可在「常量与变量」面板里填写，不合规时可改名或取消。变量会自动保存，下次打开仍然有效。</li>
<li><b>常量</b>：重力系数 g 默认 <code>10N/kg</code>，在「常量与变量」面板中双击数值即可修改，输入里写 <code>g=9.8N/kg</code> 可临时覆盖。</li>
<li>只写数值和单位时（例如 <code>2m</code>），程序按同一行其它已知量判断它属于哪个物理量；仍有多种可能时，在输入框下方列出相关的选项。</li>
<li>同一物理量有多条公式时（例如串联与并联），结果表上方会给出单选按钮，选择后重新计算。</li>
</ul>
<b>计算</b>：按回车键。<b>Ctrl+Shift+字母</b>（也认 Ctrl+Alt+字母）可将选中的结果赋给一个字母——字母变量一律小写，按下的快捷键是大写也会自动转成小写；该字母在输入中被引用时参与计算。
<br><b>快捷符号</b>：<code>+ − × ÷ = ( ) √</code> 点一下插到光标处（电脑端在按钮行，「语法」右边；手机端在输入框下面），不用在键盘里翻符号。
<br><b>公式表 / 单位表</b>：单击只选中，<b>点「复制」按钮才复制</b>到剪贴板（右键/长按菜单里也有复制项）；单击、双击都不会改动输入框，需要填进输入框请点「插入」，插入的公式和单位同样位于光标处。
"""


class MainWindow(QMainWindow):
    def __init__(self, *, mobile: bool | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Physics Calculation")
        self.setDockNestingEnabled(True)
        self.setDockOptions(
            QMainWindow.AnimatedDocks
            | QMainWindow.AllowNestedDocks
            | QMainWindow.AllowTabbedDocks
            | QMainWindow.GroupedDragging
        )

        # 字母变量和计算历史一样从用户目录恢复，重启后仍可直接引用
        self.assigned: dict[str, Assignment] = load_assignments()
        self.choices: dict[int, str] = {}
        #: 用户为某个量选定的算式：symbol -> equation
        self.preferred: dict[str, str] = {}
        self._last_text = ""
        self._settings_dialog: QDialog | None = None
        self._chemistry_dialog: QDialog | None = None
        self._active_import_dialog: QFileDialog | None = None
        self._editing_json_name: str | None = None
        self._state_restored = False
        self._mobile_full_window_height = 0
        # 截图 / 测试时可以关掉「记住布局」
        self.remember_layout = os.environ.get("PHYSICS_CALC_NO_STATE") != "1"
        # 手机上不用可拖动的面板：固定成「标签区 / 计算 / 输入」三段
        self.mobile = is_mobile_platform() if mobile is None else mobile

        self._create_panels()
        # 在线更新：下载在后台线程进行，进度只显示在设置页
        self._update_manager = UpdateManager(self)
        self._bind_update_page(self.settings_page)
        self._update_manager.hintChanged.connect(self._on_update_hint)
        self._update_manager.progressChanged.connect(self._on_update_progress)
        self._update_manager.busyChanged.connect(self._on_update_busy)
        # 历史面板已从本地恢复，方向键翻看旧输入也要立即可用
        self.input_panel.set_history(self.history_panel.items)
        if not self.mobile:
            self._create_docks()
        self._create_menus()
        self._create_shortcuts()
        self._connect()
        self._install_back_handler()

        if storage.SYNCED:
            self.statusBar().showMessage(
                "内置数据已更新并自动同步：" + "、".join(storage.SYNCED), 12000
            )
        else:
            self.statusBar().showMessage("就绪。输入已知量后按回车键。", 6000)

        if self.mobile:
            self._build_mobile_layout()
        else:
            self._build_layout()
        self._restore_geometry()

    def _bind_update_page(self, page: SettingsPage) -> None:
        page.checkUpdateRequested.connect(lambda: self._update_manager.check(manual=True))
        page.cancelUpdateRequested.connect(self._update_manager.cancel)
        # 新打开的设置页先同步当前下载状态；没有下载时不显示进度条
        page.show_update_hint(self._update_manager.message)
        if self._update_manager.busy:
            page.set_update_progress(
                self._update_manager.done,
                self._update_manager.total,
                active=True,
            )

    def _on_update_hint(self, text: str) -> None:
        pages = [self.settings_page]
        if self._settings_dialog is not None:
            pages.append(self._settings_dialog.page)
        for page in pages:
            page.show_update_hint(text)

    def _on_update_progress(self, done: object, total: object) -> None:
        pages = [self.settings_page]
        if self._settings_dialog is not None:
            pages.append(self._settings_dialog.page)
        active = self._update_manager.busy
        for page in pages:
            page.set_update_progress(int(done or 0), int(total or 0), active=active)

    def _on_update_busy(self, busy: bool) -> None:
        pages = [self.settings_page]
        if self._settings_dialog is not None:
            pages.append(self._settings_dialog.page)
        for page in pages:
            if busy:
                page.set_update_progress(0, 0, active=True)
            else:
                page.set_update_progress(0, 0, active=False)

    def auto_check_updates(self) -> None:
        """启动后按「自动更新」开关静默检查一次。"""
        if UpdateManager.auto_update_enabled():
            QTimer.singleShot(1200, lambda: self._update_manager.check(manual=False))

    # -- 构建 -------------------------------------------------------------
    def _create_panels(self) -> None:
        self.input_panel = InputPanel()
        self.results_panel = ResultsPanel()
        self.history_panel = HistoryPanel()
        self.formula_panel = FormulaPanel()
        self.unit_panel = UnitPanel()
        self.assign_panel = AssignPanel()
        # 手机端设置页提供应用内 JSON 编辑；桌面端设置窗口保留外部 JSON 导入。
        self.settings_page = SettingsPage(
            show_open_dir=not self.mobile,
            show_import=not self.mobile,
            show_json_editor=self.mobile,
        )

        if self.mobile:
            # 手机上每块面板都要能挤进窄屏，最小尺寸交给外层布局决定
            for panel in (
                self.input_panel,
                self.results_panel,
                self.history_panel,
                self.formula_panel,
                self.unit_panel,
                self.assign_panel,
                self.settings_page,
            ):
                panel.setMinimumSize(0, 0)
            self._fit_mobile_results_table()
            # 「计算」和「语法」在手机上做成同样大小，手指好点
            self.input_panel.set_touch_mode(True)
        else:
            # 电脑端把快捷符号（+ − × ÷ = ( ) √）排在「语法」右边，紧凑小方块
            self.input_panel.set_desktop_mode()
            # 符号排并入按钮行后，输入条仍只占底部一条；但不能把高度锁死，
            # 因为出现「W 功 / Q 热量」选择条时面板会长高，锁死就会互相遮挡。
            self.input_panel.setMinimumSize(320, 110)
            self.results_panel.setMinimumSize(340, 160)
            self.history_panel.setMinimumSize(200, 110)
            self.formula_panel.setMinimumSize(250, 160)
            self.unit_panel.setMinimumSize(250, 160)
            self.assign_panel.setMinimumSize(220, 110)

        self.formula_panel.reload()
        self.unit_panel.reload()
        if self.mobile:
            # reload() 会重设表头列宽，自适应要在它之后做
            self._fit_mobile_tables()
        self._refresh_assignments()

    def _fit_mobile_results_table(self) -> None:
        """结果列按内容取宽；窄屏时通过表格底部的横向滚动条查看。"""
        header = self.results_panel.tree.header()
        header.setMinimumSectionSize(28)
        self._enable_mobile_table_scroll(self.results_panel.tree)
        for column in range(self.results_panel.tree.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)

    @staticmethod
    def _enable_mobile_table_scroll(table: QAbstractItemView) -> None:
        table.setMinimumWidth(0)
        scroll_bar = table.horizontalScrollBar()
        scroll_bar.setFixedHeight(16)
        policy = (
            Qt.ScrollBarAlwaysOn
            if scroll_bar.maximum() > scroll_bar.minimum()
            else Qt.ScrollBarAsNeeded
        )
        table.setHorizontalScrollBarPolicy(policy)
        if not table.property("mobileScrollBarConnected"):
            scroll_bar.rangeChanged.connect(
                lambda minimum, maximum, view=table: view.setHorizontalScrollBarPolicy(
                    Qt.ScrollBarAlwaysOn if maximum > minimum else Qt.ScrollBarAsNeeded
                )
            )
            table.setProperty("mobileScrollBarConnected", True)

    def _fit_mobile_tables(self) -> None:
        """超宽列在表格内部横向滚动，表格和页面本身仍限于屏幕宽度。"""
        tables = (
            (self.formula_panel.tree, self.formula_panel.tree.header()),
            (self.unit_panel.table, self.unit_panel.table.horizontalHeader()),
            (self.assign_panel.const_table, self.assign_panel.const_table.horizontalHeader()),
            (self.assign_panel.table, self.assign_panel.table.horizontalHeader()),
        )
        for table, header in tables:
            self._enable_mobile_table_scroll(table)
            header.setMinimumSectionSize(32)
            for column in range(table.columnCount()):
                header.setSectionResizeMode(column, QHeaderView.ResizeToContents)

    def _dock(self, panel: QWidget, title: str, name: str) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(panel)
        dock.setAllowedAreas(Qt.AllDockWidgetAreas)
        dock.setFeatures(
            QDockWidget.DockWidgetMovable
            | QDockWidget.DockWidgetFloatable
            | QDockWidget.DockWidgetClosable
        )
        return dock

    def _create_docks(self) -> None:
        self.input_dock = self._dock(self.input_panel, "输入", "dockInput")
        self.results_dock = self._dock(self.results_panel, "计算", "dockResults")
        self.history_dock = self._dock(self.history_panel, "历史记录", "dockHistory")
        self.formula_dock = self._dock(self.formula_panel, "公式表", "dockFormula")
        self.unit_dock = self._dock(self.unit_panel, "单位表", "dockUnit")
        self.assign_dock = self._dock(self.assign_panel, "常量与变量", "dockAssign")

    def _build_layout(self) -> None:
        for dock in (
            self.input_dock,
            self.results_dock,
            self.history_dock,
            self.formula_dock,
            self.unit_dock,
            self.assign_dock,
        ):
            dock.setFloating(False)
            dock.show()

        # 上方从左到右：历史 / 计算 / 常量与变量 / 公式·单位；输入横跨整个底部
        self.addDockWidget(Qt.TopDockWidgetArea, self.history_dock)
        self.addDockWidget(Qt.TopDockWidgetArea, self.results_dock)
        self.addDockWidget(Qt.TopDockWidgetArea, self.assign_dock)
        self.addDockWidget(Qt.TopDockWidgetArea, self.formula_dock)
        self.addDockWidget(Qt.TopDockWidgetArea, self.unit_dock)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.input_dock)

        self.splitDockWidget(self.history_dock, self.results_dock, Qt.Horizontal)
        self.splitDockWidget(self.results_dock, self.assign_dock, Qt.Horizontal)
        self.splitDockWidget(self.assign_dock, self.formula_dock, Qt.Horizontal)
        # 先拆栏再合并标签，否则拆分动作会把单位表又拉回独立一栏
        self.tabifyDockWidget(self.formula_dock, self.unit_dock)
        self.formula_dock.raise_()

        self._apply_sizes()
        QTimer.singleShot(0, self._apply_sizes)

    # -- 手机布局 ---------------------------------------------------------
    @staticmethod
    def _scroll(page: QWidget) -> QScrollArea:
        """窄屏下让每个标签页能竖向滚动，控件不被压扁。"""
        area = QScrollArea()
        area.setWidget(page)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.viewport().setAutoFillBackground(False)
        # 页面自身不能有最小宽度，否则长公式会把整个标签页向右撑出屏幕
        area.setMinimumWidth(0)
        page.setMinimumWidth(0)
        return area

    def _build_mobile_layout(self) -> None:
        """手机：主界面三段式，设置与 JSON 编辑各占一个整屏页面。

        独立页面放在 QStackedWidget 里：设置和编辑器都不是标签页或对话框。
        """
        # 手机上没地方放菜单栏和状态栏，语法说明走输入框旁的按钮
        self.menuBar().hide()
        self.statusBar().hide()

        self.mobile_stack = QStackedWidget()
        # 软键盘交给系统 adjustResize 压缩窗口；只有在「键盘直接盖住窗口」的机型上
        # 才补一条占位。占位长度按键盘与窗口的**实际重叠**算，避免与 adjustResize
        # 重复补偿，把输入框顶到屏幕顶部、中间留出一大块空白。
        keyboard_host = QWidget()
        host_layout = QVBoxLayout(keyboard_host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.setSpacing(0)
        host_layout.addWidget(self.mobile_stack, 1)
        self.keyboard_spacer = QWidget()
        self.keyboard_spacer.setObjectName("KeyboardSpacer")
        # 纯 QWidget 默认不画样式表背景，开启后 KeyboardSpacer 的白底才会显示
        self.keyboard_spacer.setAttribute(Qt.WA_StyledBackground, True)
        self.keyboard_spacer.setFixedHeight(0)
        host_layout.addWidget(self.keyboard_spacer, 0)
        self.setCentralWidget(keyboard_host)

        main_page = QWidget()
        root = QVBoxLayout(main_page)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        self.mobile_tabs = QTabWidget()
        self.mobile_tabs.setObjectName("MobileTabs")
        # 标签栏放在这组页面的下方，手指够得着
        self.mobile_tabs.setTabPosition(QTabWidget.South)
        self.mobile_tabs.setDocumentMode(True)
        self.mobile_tabs.setUsesScrollButtons(True)
        # 键盘弹出会压缩整窗，给标签区留个下限，别被挤成一条
        self.mobile_tabs.setMinimumHeight(150)
        for panel, title in (
            (self.history_panel, "历史"),
            (self.assign_panel, "常量变量"),
            (self.formula_panel, "公式"),
            (self.unit_panel, "单位"),
        ):
            self.mobile_tabs.addTab(self._scroll(panel), title)

        root.addWidget(self.mobile_tabs, 3)
        root.addWidget(self.results_panel, 2)
        root.addWidget(self.input_panel, 0)
        # 键盘弹出时输入框这一块（含快捷键那排）不能被压掉
        self.input_panel.setMinimumHeight(self.input_panel.minimumSizeHint().height())
        self.mobile_stack.addWidget(main_page)

        # -- 独立设置页 ---------------------------------------------------
        settings_host = QWidget()
        settings_host.setObjectName("MobileSettings")
        page_layout = QVBoxLayout(settings_host)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        bar = QHBoxLayout()
        bar.setContentsMargins(8, 6, 8, 6)
        back_button = QPushButton("‹ 返回")
        back_button.setObjectName("Small")
        back_button.clicked.connect(self.show_main_page)
        bar.addWidget(back_button)
        bar.addStretch(1)
        title = QLabel("设置")
        title.setObjectName("SectionTitle")
        title.setAlignment(Qt.AlignCenter)
        bar.addWidget(title)
        bar.addStretch(1)
        # 右侧补一个与「返回」等宽的占位，标题才真正落在整条栏的正中
        right_pad = QWidget()
        right_pad.setFixedWidth(back_button.sizeHint().width())
        bar.addWidget(right_pad)
        page_layout.addLayout(bar)
        page_layout.addWidget(self._scroll(self.settings_page), 1)
        self.mobile_stack.addWidget(settings_host)

        self.json_editor_page = JsonEditorPage()
        self.json_editor_page.backRequested.connect(self.show_settings_page)
        self.json_editor_page.saveRequested.connect(self.save_mobile_json)
        self.mobile_stack.addWidget(self.json_editor_page)

        # 输入框贴着屏幕底部，键盘弹出时正好在键盘上方
        self.input_panel.edit.setFocus()
        self._install_keyboard_guard()
        QTimer.singleShot(0, self._fix_mobile_input_height)
        QTimer.singleShot(0, self._warm_up_mobile_pages)

    def _fix_mobile_input_height(self) -> None:
        """polish 之后按真实内容高度设置输入区下限，键盘弹出也不会被压扁。

        QSS 会重算 minimumSizeHint，构造时设的最小高度可能偏小；这里在界面
        显示后再量一次，确保输入框、快捷键排和三个按钮完整可见。高度不能锁死，
        因为识别到歧义量时还会动态显示单选项。
        """
        hint = self.input_panel.minimumSizeHint().height()
        self.input_panel.setMinimumHeight(hint)

    def show_main_page(self) -> None:
        """从设置页回到主界面。"""
        if self.mobile and hasattr(self, "mobile_stack"):
            self.mobile_stack.setCurrentIndex(0)
            self._schedule_mobile_keyboard_refresh()

    def show_settings_page(self) -> None:
        """从 JSON 编辑器返回设置页。"""
        if self.mobile and hasattr(self, "mobile_stack"):
            self.json_editor_page.editor.clearFocus()
            self.mobile_stack.setCurrentIndex(1)
            self._schedule_mobile_keyboard_refresh()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.mobile:
            self._apply_mobile_compact()
            if hasattr(self, "keyboard_spacer"):
                QTimer.singleShot(0, self._on_keyboard_rect)

    def _install_keyboard_guard(self) -> None:
        """订阅软键盘矩形变化，键盘一弹出就把界面顶到键盘上沿。

        只靠 Java 层的 ``SOFT_INPUT_ADJUST_RESIZE`` 不够：部分安卓版本会直接把
        输入法盖在 Qt 的渲染面上，窗口高度根本不变，resizeEvent 也不触发。
        Qt 的输入法会给出键盘矩形（或至少报告「可见」），这里用它驱动占位条。
        """
        im = QGuiApplication.inputMethod()
        if im is not None:
            for name in ("keyboardRectangleChanged", "visibleChanged"):
                signal = getattr(im, name, None)
                if signal is not None:
                    signal.connect(self._on_keyboard_rect)
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            self._mobile_full_window_height = screen.geometry().height()
            screen.availableGeometryChanged.connect(self._on_keyboard_rect)
        app = QGuiApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._on_application_state_changed)
        QTimer.singleShot(0, self._on_keyboard_rect)

    def _on_application_state_changed(self, state: Qt.ApplicationState) -> None:
        if not self.mobile or state != Qt.ApplicationActive:
            return
        # Android restores the Activity, window size, and IME on separate callbacks.
        self._schedule_mobile_keyboard_refresh()

    def _schedule_mobile_keyboard_refresh(self) -> None:
        if not self.mobile:
            return
        # Android may restore the window size and keyboard rectangle after activation.
        for delay in (0, 120, 320, 600, 900):
            QTimer.singleShot(delay, self._refresh_mobile_keyboard_layout)

    def _refresh_mobile_keyboard_layout(self) -> None:
        app = QGuiApplication.instance()
        if app is None or app.applicationState() != Qt.ApplicationActive:
            return
        self._fix_mobile_input_height()
        self._on_keyboard_rect()

    @staticmethod
    def _overlap_spacer(window: QRect, keyboard: QRect, window_height: int) -> int:
        """键盘盖住窗口多少，就补多少占位；系统已 resize 时返回 0。

        纯函数，便于直接验证各种坐标组合。封顶在窗口高度的一半，坐标基准异常
        时也绝不把整页挤成 0。
        """
        if keyboard.isEmpty() or window.isEmpty():
            return 0
        top = max(window.top(), keyboard.top())
        bottom = min(window.bottom(), keyboard.bottom())
        if bottom <= top:
            return 0
        return min(bottom - top, max(0, window_height // 2))

    @classmethod
    def _mobile_keyboard_spacer(
        cls,
        window: QRect,
        keyboard: QRect,
        window_height: int,
        full_window_height: int,
        keyboard_visible: bool,
    ) -> int:
        if full_window_height > 0 and window_height < full_window_height * 0.9:
            return 0
        spacer = cls._overlap_spacer(window, keyboard, window_height)
        if spacer == 0 and keyboard_visible and keyboard.isEmpty():
            height = round(full_window_height * 0.38)
            limit = min(round(full_window_height * 0.45), window_height // 2)
            spacer = min(height, max(0, limit))
        return spacer

    def _on_keyboard_rect(self) -> None:
        """只在键盘真正盖住窗口时补占位，且只补被盖住的那一段。

        以前用「键盘高度 −（屏幕高 − 窗口高）」估算，真机上两个高度的单位/基准
        可能不一致：系统已经把窗口压到键盘上方了，却仍算出一大截占位，把输入区
        顶到屏幕顶端、中间留出一大块空白。现在直接用窗口坐标计算键盘与窗口的交集，
        重叠多少补多少；系统已 resize 时交集为 0，就一点都不补。
        """
        if not hasattr(self, "keyboard_spacer"):
            return
        im = QGuiApplication.inputMethod()
        rect = im.keyboardRectangle() if im is not None else None
        screen = self.screen() or QGuiApplication.primaryScreen()
        screen_h = screen.geometry().height() if screen is not None else self.height()

        keyboard = QRect()
        keyboard_visible = im is not None and im.isVisible()
        if keyboard_visible and rect is not None and not rect.isEmpty():
            keyboard = rect
        elif self.height() > 0 and (
            self._mobile_full_window_height == 0
            or self.height() >= self._mobile_full_window_height * 0.9
        ):
            self._mobile_full_window_height = self.height()

        full_height = self._mobile_full_window_height or screen_h
        spacer = self._mobile_keyboard_spacer(
            QRect(0, 0, self.width(), self.height()),
            keyboard,
            self.height(),
            full_height,
            keyboard_visible,
        )
        if spacer != self.keyboard_spacer.height():
            self.keyboard_spacer.setFixedHeight(spacer)
        self._apply_mobile_compact()

    def _apply_mobile_compact(self) -> None:
        """软键盘弹出后可用高度骤减：先让标签区让位，保证输入区整块可见。

        快捷键 ``+ − × ÷ = ( ) √`` 和三个按钮都在输入区里，只要输入区不被压缩，
        它们就不会「什么都不见」。
        """
        if not hasattr(self, "mobile_tabs"):
            return
        # 用窗口高度扣掉占位，比读 mobile_stack.height() 更及时：resizeEvent 里
        # 布局还没重算，直接读子控件会拿到旧值。
        height = self.height() - self.keyboard_spacer.height()
        screen = self.screen() or QGuiApplication.primaryScreen()
        full = self._mobile_full_window_height or (
            screen.geometry().height() if screen is not None else max(900, height)
        )
        compact = height < full * 0.72
        if compact == getattr(self, "_mobile_compact", None):
            return
        self._mobile_compact = compact
        self.mobile_tabs.setVisible(not compact)
        self.mobile_tabs.setMinimumHeight(0 if compact else 150)

    def _warm_up_mobile_pages(self) -> None:
        """空闲时把每一页先显示一次，避免第一次切过去才排版、才读数据。

        顺带解决窄屏的横向溢出：Qt 的 QTabWidget 会给「没显示过的页」默认 640px
        宽，切过去之前一直是这个宽度，长内容就往右跑出屏幕。先过一遍让每页
        都按真实视口宽度布局好，再切回首页。
        """
        current = self.mobile_tabs.currentIndex()
        for index in range(self.mobile_tabs.count()):
            self.mobile_tabs.setCurrentIndex(index)
            QApplication.processEvents()
            area = self.mobile_tabs.widget(index)
            page = area.widget() if isinstance(area, QScrollArea) else area
            if page is None:
                continue
            page.ensurePolished()
            if page.layout() is not None:
                page.layout().activate()
            if page in (self.formula_panel, self.unit_panel):
                # 离屏画一次：MathDelegate 的分数排版、表格行高都在这里算完
                page.grab()
        self.mobile_tabs.setCurrentIndex(current)
        QApplication.processEvents()

        self.mobile_stack.setCurrentIndex(1)
        QApplication.processEvents()
        self.settings_page.ensurePolished()
        if self.settings_page.layout() is not None:
            self.settings_page.layout().activate()
        self.mobile_stack.setCurrentIndex(0)
        QApplication.processEvents()

    def _apply_sizes(self) -> None:
        # 四栏横向分配，输入条只占底部一条
        self.resizeDocks(
            [self.history_dock, self.results_dock, self.assign_dock, self.formula_dock],
            [250, 470, 265, 265],
            Qt.Horizontal,
        )
        # 符号排已并入按钮行，输入条只是一行；168 里含标题栏 27px，
        # 净高约 141px，足够容纳输入框、预览、选项条和按钮而不互相压住。
        # resizeDocks 在「记住布局」的窗口上有时不会把底部收回来，所以这里
        # 直接固定高度，保证默认布局不会变成一大条。
        self.input_dock.setFixedHeight(168)

    def _create_menus(self) -> None:
        bar = self.menuBar()

        # 没有「文件」菜单：三份 JSON 的导入在设置里（和手机端同一份内容），
        # 打开目录 / 重新加载 / 恢复内置数据也都在设置里，另有 F5 重载。
        view_menu = bar.addMenu("视图(&V)")
        self.dock_actions: list[QAction] = []
        if not self.mobile:
            for dock in (
                self.input_dock,
                self.results_dock,
                self.history_dock,
                self.formula_dock,
                self.unit_dock,
                self.assign_dock,
            ):
                action = dock.toggleViewAction()
                action.setText(dock.windowTitle())
                # 显式接一次：PySide 下 toggleViewAction 自带的连接不可靠，
                # 菜单勾掉后停靠面板不会真的隐藏
                action.toggled.connect(dock.setVisible)
                view_menu.addAction(action)
                self.dock_actions.append(action)
            view_menu.addSeparator()
            reset_layout = QAction("重置布局", self)
            reset_layout.triggered.connect(self._build_layout)
            view_menu.addAction(reset_layout)

        help_menu = bar.addMenu("帮助(&H)")
        help_action = QAction("语法说明", self)
        help_action.setShortcut(QKeySequence("F1"))
        help_action.triggered.connect(self.show_help)
        help_menu.addAction(help_action)

        # 顶栏「更多功能」：点开是一组扩展功能，目前只有化学方程式计算
        more_menu = bar.addMenu("更多功能(&M)")
        chemistry_action = QAction("化学方程式计算", self)
        chemistry_action.triggered.connect(self.show_chemistry)
        more_menu.addAction(chemistry_action)

        # 「关于」改成「设置」，并且独立成一级菜单：帮助里只剩语法
        settings_menu = bar.addMenu("设置(&S)")
        settings_action = QAction("设置…", self)
        settings_action.triggered.connect(self.show_settings)
        settings_menu.addAction(settings_action)

    def show_chemistry(self) -> None:
        """打开化学方程式计算窗口（独立窗口，可与主窗口同时操作）。"""
        if self._chemistry_dialog is None:
            self._chemistry_dialog = ChemistryDialog(self)
        self._chemistry_dialog.show()
        self._chemistry_dialog.raise_()
        self._chemistry_dialog.activateWindow()

    def _create_shortcuts(self) -> None:
        # 电脑上用 Ctrl+Shift+字母 赋值；字母变量一律小写，快捷键按下的
        # 是大写字母，这里统一转成小写再交给 assign_current
        for code in range(ord("A"), ord("Z") + 1):
            letter = chr(code)
            for sequence in (f"Ctrl+Shift+{letter}", f"Ctrl+Alt+{letter}"):
                shortcut = QAction(self)
                shortcut.setShortcut(QKeySequence(sequence))
                shortcut.setShortcutContext(Qt.WindowShortcut)
                shortcut.triggered.connect(
                    lambda _checked=False, key=letter: self.assign_current(key.lower())
                )
                self.addAction(shortcut)

        # 这两项从「文件」菜单里移走了，但快捷键保留在窗口级：
        # F5 仍能重新加载数据，Ctrl+Q 仍能退出。
        reload_action = QAction(self)
        reload_action.setShortcut(QKeySequence("F5"))
        reload_action.setShortcutContext(Qt.WindowShortcut)
        reload_action.triggered.connect(self.reload_data)
        self.addAction(reload_action)
        quit_action = QAction(self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.setShortcutContext(Qt.WindowShortcut)
        quit_action.triggered.connect(self.close)
        self.addAction(quit_action)

    def _connect(self) -> None:
        self.input_panel.env_source = lambda: (
            self._assigned_values(),
            self._assigned_units(),
        )
        self.input_panel.submitted.connect(self.submit)
        self.input_panel.choiceChanged.connect(self._on_choice_changed)
        self.input_panel.edit.textEdited.connect(lambda _text: self.choices.clear())
        self.input_panel.helpRequested.connect(self.show_help)
        self.input_panel.settingsRequested.connect(self.show_settings)
        self.settings_page.editRequested.connect(self.edit_mobile_json)
        self.history_panel.replay.connect(self._replay)
        self.history_panel.previewRequested.connect(self.show_history_entry)
        self.history_panel.copied.connect(self.copy_to_clipboard)
        self.formula_panel.insertRequested.connect(self._insert_formula)
        self.formula_panel.formulaPicked.connect(self._use_formula)
        self.formula_panel.copied.connect(self.copy_to_clipboard)
        self.formula_panel.addRequested.connect(self.add_formula)
        self.formula_panel.deleteRequested.connect(self.delete_formula)
        self.unit_panel.addRequested.connect(self.add_unit)
        self.unit_panel.deleteRequested.connect(self.delete_unit)
        self.unit_panel.insertRequested.connect(self._insert_unit)
        self.unit_panel.copied.connect(self.copy_to_clipboard)
        self.results_panel.choiceRequested.connect(self._on_formula_choice)
        self.assign_panel.constantChanged.connect(self.edit_constant)
        self.assign_panel.variableAdded.connect(self.add_variable)
        self.assign_panel.removeRequested.connect(self._remove_assignment)
        self.assign_panel.clearRequested.connect(self._clear_assignments)
        self.settings_page.openDirRequested.connect(self.open_data_dir)
        self.settings_page.reloadRequested.connect(self.reload_data)
        self.settings_page.resetRequested.connect(self.reset_data)
        self.settings_page.importRequested.connect(self.import_data)

    # -- 返回键 -----------------------------------------------------------
    def _install_back_handler(self) -> None:
        """接管安卓的返回键。

        p4a 的启动类在返回键上写了「Click again to close the app」双击退出逻辑，
        只要应用没把按键消费掉，第一次按就弹提示。这里统一在应用层处理掉：
        先关弹窗 → 收键盘 → 退回第一个标签页，最后交给系统切后台，提示自然不再出现。
        """
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        kind = event.type()
        if self.mobile and obj is self.input_panel.edit and kind == QEvent.FocusIn:
            self._schedule_mobile_keyboard_refresh()
        if kind in (QEvent.KeyPress, QEvent.KeyRelease) and event.key() == Qt.Key_Back:
            # 按下时处理，抬起直接吞掉，避免一次手势走两遍
            if kind == QEvent.KeyPress:
                self._handle_back()
            return True
        return super().eventFilter(obj, event)

    def _handle_back(self) -> None:
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()
            return
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            dialog.reject()
            return
        if QGuiApplication.inputMethod().isVisible():
            QGuiApplication.inputMethod().hide()
            focused = QApplication.focusWidget()
            if focused is not None:
                focused.clearFocus()
            return
        if self.mobile and self.mobile_stack.currentIndex() != 0:
            if self.mobile_stack.currentIndex() == 2:
                self.show_settings_page()
                return
            self.show_main_page()
            return
        if self.mobile and self.mobile_tabs.currentIndex() != 0:
            self.mobile_tabs.setCurrentIndex(0)
            return
        # 已经在首页：不退出应用，按安卓常规只把窗口切到后台
        self._send_to_background()

    @staticmethod
    def _send_to_background() -> None:
        if not QGuiApplication.platformName().lower().startswith("android"):
            return
        try:
            from PySide6.QtCore import QJniObject
        except ImportError:  # 桌面版 Qt 没有这个类
            return
        try:
            activity = QJniObject.getStaticObjectField(
                "org/kivy/android/PythonActivity",
                "mActivity",
                "Lorg/kivy/android/PythonActivity;",
            )
            if activity.isValid():
                activity.callMethod("moveTaskToBack", "(Z)Z", True)
        except Exception:  # noqa: BLE001 - 拿不到 Activity 就什么都不做
            pass

    # -- 计算 -------------------------------------------------------------
    def _assigned_values(self) -> dict[str, Fraction]:
        return {letter: item.value_si for letter, item in self.assigned.items()}

    def _assigned_units(self) -> dict[str, str]:
        return {letter: item.unit for letter, item in self.assigned.items() if item.unit}

    def submit(self, text: str, *, remember: bool = True) -> None:
        try:
            command = parse_command(
                text, self._assigned_values(), self.choices, self._assigned_units()
            )
        except Exception as exc:  # noqa: BLE001
            self.statusBar().showMessage(f"解析失败：{exc}", 8000)
            return
        self._last_text = text
        self.input_panel.set_ambiguities(command.ambiguities)
        if self.mobile:
            QTimer.singleShot(0, self._fix_mobile_input_height)
        outcome = run_command(command, self._assigned_values(), self.preferred)
        self.results_panel.show_outcome(outcome)
        self.input_panel.refresh_preview()
        # 输入里新定义的字母变量（x=1A）落到「变量」面板，后续可直接引用
        if command.variables and not outcome.error:
            self.assigned.update(command.variables)
            save_assignments(self.assigned)
            self._refresh_assignments()
        if outcome.error:
            self.statusBar().showMessage(outcome.error, 10000)
            return
        if remember:
            self.history_panel.add(text, outcome.summary(), outcome=outcome)
            self.input_panel.set_history(self.history_panel.items)
        self.statusBar().showMessage(outcome.summary(), 10000)
        self.results_panel.select_first_derived()

    def _on_choice_changed(self, index: int, symbol: str) -> None:
        if not symbol:
            return
        self.choices[index] = symbol
        text = self.input_panel.edit.text().strip()
        if text:
            self.submit(text, remember=False)

    def _on_formula_choice(self, symbol: str, equation: str) -> None:
        """为该量选定一条算式，并按新选择重算当前输入。"""
        self.preferred[symbol] = equation
        if self._last_text:
            self.submit(self._last_text, remember=False)

    def show_history_entry(self, entry) -> None:
        """点一下历史：把这条当年算出来的结果原样显示到「计算」面板。

        用快照而不是重算，看到的数字和当初一致；输入框也同步成这条算式，
        想继续算的话直接回车即可。
        """
        text = getattr(entry, "text", "")
        outcome = getattr(entry, "outcome", None)
        if not text:
            return
        self.input_panel.set_text(text, focus=False)
        self._last_text = text
        stamp = getattr(entry, "stamp", "")
        origin = f"历史记录 · {stamp}" if stamp else "历史记录"
        if outcome is not None:
            self.results_panel.show_outcome(outcome, origin=origin)
            self.results_panel.select_first_derived()
        self.statusBar().showMessage("已显示历史结果；按回车键可重新计算。", 8000)

    def _replay(self, text: str) -> None:
        self.input_panel.set_text(text)
        self.submit(text)

    # -- 赋值 -------------------------------------------------------------
    def assign_current(self, letter: str | None = None) -> None:
        row: ResultRow | None = self.results_panel.current_row()
        if row is None:
            self.statusBar().showMessage("请先在「计算」面板中选择一行结果，再按 Ctrl+Shift+字母。", 6000)
            return
        if letter is None:
            default = row.symbol.lower() if len(row.symbol) == 1 and row.symbol.isascii() else ""
            letter = self._request_variable_name(
                default,
                f"把「{row.symbol} = {row.decimal} {row.unit}」赋给哪个字母？",
            )
            if letter is None:
                return
        # 字母变量一律小写：Ctrl+Shift+A 这样的组合键给过来的也是大写字母
        letter = (letter or "").strip().lower()
        if len(letter) != 1 or not letter.isascii() or not letter.isalpha():
            self.statusBar().showMessage("名称只能是一个英文字母（统一用小写）。", 5000)
            return
        if row.value_si is None:
            return
        self.assigned[letter] = Assignment(
            letter, row.value_si, unit=row.unit, dimension=row.dimension
        )
        save_assignments(self.assigned)
        self._refresh_assignments()
        unit = f" {row.unit}" if row.unit else ""
        self.statusBar().showMessage(
            f"已将 {letter} 设为 {row.decimal}{unit}；在输入中引用该字母时生效。", 6000
        )

    def _request_variable_name(self, candidate: str, prompt: str) -> str | None:
        dialog = QDialog(self)
        dialog.setWindowTitle("变量名")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"{prompt}\n变量名只能是一个英文字母。"))
        line_edit = QLineEdit(candidate)
        line_edit.setValidator(
            QRegularExpressionValidator(QRegularExpression("[A-Za-z]"), line_edit)
        )
        layout.addWidget(line_edit)
        button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dialog
        )
        ok_button = button_box.button(QDialogButtonBox.Ok)
        ok_button.setEnabled(line_edit.hasAcceptableInput())
        line_edit.textChanged.connect(
            lambda _text: ok_button.setEnabled(line_edit.hasAcceptableInput())
        )
        button_box.accepted.connect(dialog.accept)
        button_box.rejected.connect(dialog.reject)
        layout.addWidget(button_box)
        fit_dialog(dialog, 420)
        if dialog.exec() != QDialog.Accepted:
            return None
        return normalize_variable_name(line_edit.text())

    def add_variable(self, letter: str, value_text: str, unit_text: str) -> None:
        """在「变量」面板里添加或改写一个字母变量（一律小写）。"""
        normalized = normalize_variable_name(letter)
        if normalized is None:
            candidate = (letter or "").strip()
            shown = candidate or "（空）"
            normalized = self._request_variable_name(
                candidate,
                f"「{shown}」不是合规变量名。请改为一个英文字母，或取消添加。",
            )
            if normalized is None:
                return
        letter = normalized
        if letter in get_library().constants():
            self.statusBar().showMessage(
                f"{letter} 是常量，请直接修改常量表中的数值。", 5000
            )
            return
        try:
            value = parse_number(value_text.strip())
        except ValueError:
            self.statusBar().showMessage(f"「{value_text.strip()}」不是有效数值。", 5000)
            return
        unit = unit_text.strip()
        if unit:
            matched = resolve_unit(unit, list(get_library().units))
            if not matched:
                self.statusBar().showMessage(f"单位「{unit}」不存在。", 5000)
                return
            unit = matched[0]
        dimension = get_library().units[unit].dimension if unit else ""
        self.assigned[letter] = Assignment(
            letter,
            to_si(value, unit) if unit else value,
            unit=unit,
            dimension=dimension,
        )
        save_assignments(self.assigned)
        self.assign_panel.clear_editors()
        self._refresh_assignments()
        suffix = f" {unit}" if unit else ""
        self.statusBar().showMessage(
            f"已设 {letter} = {format_decimal(value)}{suffix}。", 6000
        )

    def _refresh_assignments(self) -> None:
        library = get_library()
        constants = [
            (
                item.symbol,
                item.name,
                from_si(item.value, library.default_unit(item.dimension)),
                library.default_unit(item.dimension),
            )
            for item in library.constant_items()
            if item.value is not None
        ]
        self.assign_panel.set_constants(constants)
        items = [self.assigned[key] for key in sorted(self.assigned)]
        self.assign_panel.set_assignments(items)

    def edit_constant(self, symbol: str, text: str) -> None:
        """修改常量（如重力系数 g）的值，写回用户数据后立即生效。"""
        variable = get_library().variables.get(symbol)
        if variable is None:
            return
        try:
            value = parse_number(text.strip())
        except ValueError:
            self._refresh_assignments()
            self.statusBar().showMessage(f"「{text.strip()}」不是有效数值。", 5000)
            return
        if value <= 0:
            self._refresh_assignments()
            self.statusBar().showMessage("常量的数值必须大于 0。", 5000)
            return

        def mutate(_units, variables, _formulas):
            for item in variables.get("variables", []):
                if item.get("symbol") == symbol:
                    item["value"] = format_decimal(value)

        if self._apply_change(mutate):
            unit = get_library().default_unit(variable.dimension)
            self.statusBar().showMessage(
                f"常量已设为 {symbol} = {format_decimal(value)} {unit}。", 6000
            )
        else:
            self._refresh_assignments()

    def _remove_assignment(self, letter: str) -> None:
        if self.assigned.pop(letter, None) is not None:
            save_assignments(self.assigned)
            self._refresh_assignments()
            self.statusBar().showMessage(f"已删除赋值 {letter}。", 4000)

    def _clear_assignments(self) -> None:
        if not self.assigned:
            return
        self.assigned.clear()
        save_assignments(self.assigned)
        self._refresh_assignments()
        self.statusBar().showMessage("已清空全部赋值。", 4000)

    # -- 公式 / 单位 ------------------------------------------------------
    # 公式、单位与快捷符号都和正常输入法一样插在光标处：有选中文字就替换，
    # 插入后光标停在插入内容之后。
    def _insert_formula(self, formula: Formula) -> None:
        equation = formula.equation.replace(" ", "")
        self.input_panel.insert_text(equation)
        self.statusBar().showMessage(
            f"已插入 {formula.pretty}，请补充已知量后按回车键。", 8000
        )

    def _use_formula(self, formula: Formula) -> None:
        target = formula.symbols[0] if formula.symbols else ""
        self.input_panel.insert_text(f"={target}")
        self.statusBar().showMessage(
            f"已填入求解目标 {target}（{formula.pretty}），请补充已知量后按回车键。", 8000
        )

    def _insert_unit(self, symbol: str) -> None:
        """把单位紧接在光标处，例如先写 6 再插入 V 得到 6V。"""
        self.input_panel.insert_text(symbol)
        self.statusBar().showMessage(f"已插入单位 {symbol}。", 4000)

    def copy_to_clipboard(self, text: str) -> None:
        """公式表、单位表点「复制」按钮时写剪贴板。"""
        text = (text or "").strip()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        self.statusBar().showMessage(copy_hint(text), 4000)

    def _apply_change(self, mutate) -> bool:
        units_data, variables_data, formulas_data = get_library().to_dicts()
        mutate(units_data, variables_data, formulas_data)
        try:
            library = Library.from_dicts(units_data, variables_data, formulas_data)
        except LibraryError as exc:
            QMessageBox.warning(self, "数据有误", "\n".join(exc.errors[:8]))
            return False
        save_library(library)
        self.formula_panel.reload()
        self.unit_panel.reload()
        if self.mobile:
            # reload() 会重设表头列宽，自适应要在它之后做
            self._fit_mobile_tables()
        self._refresh_assignments()
        return True

    def add_formula(self) -> None:
        dialog = FormulaDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        data = dialog.data()
        if not data["name"] or not data["equation"]:
            QMessageBox.information(self, "信息不完整", "请填写名称与等式。")
            return

        def mutate(_units, _variables, formulas):
            formulas.setdefault("formulas", []).append(data)
            categories = formulas.setdefault("categories", [])
            if data["category"] not in categories:
                categories.append(data["category"])

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已保存公式「{data['name']}」。", 6000)

    def delete_formula(self, formula: Formula) -> None:
        answer = QMessageBox.question(self, "删除公式", f"确认删除公式「{formula.name}」？")
        if answer != QMessageBox.Yes:
            return

        def mutate(_units, _variables, formulas):
            formulas["formulas"] = [
                item for item in formulas.get("formulas", []) if item.get("name") != formula.name
            ]

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已删除公式「{formula.name}」。", 6000)

    def add_unit(self) -> None:
        dialog = UnitDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        data = dialog.data()
        if not data["symbol"]:
            QMessageBox.information(self, "信息不完整", "请填写单位符号。")
            return

        def mutate(units, _variables, _formulas):
            units.setdefault("units", []).append(data)
            for dimension in units.get("dimensions", []):
                if dimension.get("key") == data["dimension"]:
                    dimension.setdefault("units", []).append(data["symbol"])

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已保存单位「{data['symbol']}」。", 6000)

    def delete_unit(self, symbol: str) -> None:
        library = get_library()
        in_use = [v.symbol for v in library.variables.values() if v.dimension == library.units[symbol].dimension]
        units = library.units_of(library.units[symbol].dimension)
        if len(units) <= 1:
            QMessageBox.information(self, "无法删除", "该量纲至少需要保留一个单位。")
            return
        answer = QMessageBox.question(
            self,
            "删除单位",
            f"删除单位「{symbol}」？使用该量纲的物理量（{('、'.join(in_use)) or '无'}）将改用默认单位。",
        )
        if answer != QMessageBox.Yes:
            return

        def mutate(units, _variables, _formulas):
            units["units"] = [
                item for item in units.get("units", []) if item.get("symbol") != symbol
            ]
            for dimension in units.get("dimensions", []):
                if isinstance(dimension.get("units"), list):
                    dimension["units"] = [u for u in dimension["units"] if u != symbol]

        if self._apply_change(mutate):
            self.statusBar().showMessage(f"已删除单位「{symbol}」。", 6000)

    # -- 数据维护 ---------------------------------------------------------
    def open_data_dir(self) -> None:
        path = storage.ensure_user_files()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def reload_data(self) -> None:
        try:
            reload_library()
            reload_elements()
        except (LibraryError, ChemistryError, storage.DataError) as exc:
            QMessageBox.warning(self, "数据有误", str(exc))
            return
        self.formula_panel.reload()
        self.unit_panel.reload()
        if self.mobile:
            self._fit_mobile_tables()
        self._refresh_assignments()
        self.statusBar().showMessage("已重新加载数据。", 5000)

    def import_data(self, name: str, *, parent: QWidget | None = None) -> None:
        """选择外部 JSON 导入（桌面端设置窗口使用）。"""
        filename = storage.FILES[name]
        start = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        if not start:
            start = str(storage.user_dir())
        # 桌面端入口在设置窗口里，用设置窗口作父级，文件对话框才不会被它盖住
        owner = parent if parent is not None else self

        if is_mobile_platform():
            if self._active_import_dialog is not None:
                self._active_import_dialog.raise_()
                return
            dialog = QFileDialog(
                owner, f"导入 {filename}", start, "JSON 文件 (*.json);;所有文件 (*)"
            )
            dialog.setFileMode(QFileDialog.ExistingFile)
            dialog.setAcceptMode(QFileDialog.AcceptOpen)
            dialog.setWindowModality(Qt.WindowModal)
            self._active_import_dialog = dialog
            dialog.finished.connect(
                lambda result, active=dialog, key=name, dialog_owner=owner:
                    self._finish_import_dialog(key, active, result, dialog_owner)
            )
            dialog.open()
            return

        path, _ = QFileDialog.getOpenFileName(
            owner, f"导入 {filename}", start, "JSON 文件 (*.json);;所有文件 (*)"
        )
        if path:
            self._import_file(name, path, parent=owner)

    def _finish_import_dialog(
        self, name: str, dialog: QFileDialog, result: int, owner: QWidget
    ) -> None:
        """Release the asynchronous native picker on accept and cancel alike."""
        if self._active_import_dialog is dialog:
            self._active_import_dialog = None
        selected = dialog.selectedFiles() if result == QDialog.Accepted else []
        dialog.deleteLater()
        if selected and selected[0]:
            path = selected[0]
            QTimer.singleShot(
                0, lambda: self._import_file(name, path, parent=owner)
            )

    def _import_file(self, name: str, path: str, *, parent: QWidget | None = None) -> None:
        """读文件、校验、确认、写盘、重载。选文件路径后统一走这里。"""
        filename = storage.FILES[name]
        owner = parent if parent is not None else self
        try:
            data = storage.read_external(path)
            # 结构校验：顶层对象之外的错误（缺字段、公式语法错等）在这里一次拦下
            payloads = {key: storage.read_user(key) for key in storage.FILES}
            payloads[name] = data
            Library.from_dicts(payloads["units"], payloads["variables"], payloads["formulas"])
            parse_elements(payloads["elements"])
        except (LibraryError, ChemistryError, storage.DataError) as exc:
            QMessageBox.warning(owner, f"导入 {filename} 失败", f"文件未导入：\n{exc}")
            return

        answer = QMessageBox.question(
            owner,
            f"导入 {filename}",
            f"将用所选文件覆盖当前 {filename}，界面中对这份数据的修改会丢失。是否继续？",
        )
        if answer != QMessageBox.Yes:
            return

        try:
            storage.write_imported(name, data)
        except storage.DataError as exc:
            QMessageBox.warning(owner, f"导入 {filename} 失败", str(exc))
            return
        self.reload_data()
        self.statusBar().showMessage(f"已导入 {filename}。", 6000)

    def reset_data(self) -> None:
        answer = QMessageBox.question(
            self, "恢复默认数据", "恢复默认数据？界面修改将丢失。"
        )
        if answer != QMessageBox.Yes:
            return
        try:
            storage.reset_to_defaults()
            reload_library()
            reload_elements()
        except (LibraryError, ChemistryError, storage.DataError) as exc:
            QMessageBox.warning(self, "恢复失败", str(exc))
            return
        self.formula_panel.reload()
        self.unit_panel.reload()
        if self.mobile:
            self._fit_mobile_tables()
        self._refresh_assignments()
        self.statusBar().showMessage("已恢复默认数据。", 5000)

    def edit_mobile_json(self, name: str) -> None:
        if name not in storage.FILES:
            raise ValueError(f"不支持编辑的数据文件：{name}")
        try:
            content = storage.read_user_text(name)
        except storage.DataError as exc:
            QMessageBox.warning(self, "无法打开 JSON", str(exc))
            return
        self._editing_json_name = name
        self.json_editor_page.set_document(storage.FILES[name], content)
        self.mobile_stack.setCurrentIndex(2)
        self.json_editor_page.editor.setFocus()

    def save_mobile_json(self, content: str) -> None:
        name = self._editing_json_name
        if name not in storage.FILES:
            raise RuntimeError("当前没有打开的 JSON 文件")
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            self.json_editor_page.set_message(
                f"JSON 格式错误（第 {exc.lineno} 行）：{exc.msg}", error=True
            )
            return
        if not isinstance(data, dict):
            self.json_editor_page.set_message("JSON 顶层必须是对象。", error=True)
            return

        try:
            payloads = {
                key: storage.read_user(key) for key in storage.FILES if key != name
            }
            payloads[name] = data
            library = Library.from_dicts(
                payloads["units"], payloads["variables"], payloads["formulas"]
            )
            elements = parse_elements(payloads["elements"])
        except (LibraryError, ChemistryError, storage.DataError) as exc:
            self.json_editor_page.set_message(str(exc), error=True)
            return

        try:
            storage.write_user(name, data)
        except storage.DataError as exc:
            self.json_editor_page.set_message(str(exc), error=True)
            return

        set_library(library)
        set_elements(elements)
        self.formula_panel.reload()
        self.unit_panel.reload()
        self._fit_mobile_tables()
        self._refresh_assignments()
        self.json_editor_page.set_message(f"{storage.FILES[name]} 已保存。")

    # -- 帮助 -------------------------------------------------------------
    def show_help(self) -> None:
        # QMessageBox 装不下这么长的富文本：手机上会被撑到超出屏幕、按钮跑到屏幕外，
        # 手指点不到就关不掉。改成「可滚动正文 + 底部固定按钮」的对话框。
        dialog = HelpDialog(HELP_TEXT, self)
        dialog.exec()

    def show_settings(self) -> None:
        """设置：桌面是一个独立窗口，手机是铺满整屏的独立一页。"""
        if self.mobile:
            self.mobile_stack.setCurrentIndex(1)
            self.input_panel.edit.clearFocus()
            return
        if self._settings_dialog is None:
            dialog = SettingsDialog(self)
            dialog.setModal(False)  # 独立窗口，可以和主窗口同时操作
            dialog.openDirRequested.connect(self.open_data_dir)
            dialog.reloadRequested.connect(self.reload_data)
            dialog.resetRequested.connect(self.reset_data)
            dialog.importRequested.connect(
                lambda name, dlg=dialog: self.import_data(name, parent=dlg)
            )
            self._bind_update_page(dialog.page)
            self._settings_dialog = dialog
        self._settings_dialog.show()
        self._settings_dialog.raise_()
        self._settings_dialog.activateWindow()

    # -- 窗口状态 ---------------------------------------------------------
    def _settings(self) -> QSettings:
        return QSettings("PhysicsCalc", "PhysicsCalc")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._state_restored:
            self._state_restored = True
            if self.remember_layout and not self.mobile:
                QTimer.singleShot(0, self._restore_state)

    def _restore_geometry(self) -> None:
        if self.mobile:
            self._fit_to_screen()
            return
        if not self.remember_layout:
            self.resize(1280, 840)
            return
        geometry = self._settings().value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1280, 840)

    def _fit_to_screen(self) -> None:
        """按当前屏幕决定窗口大小，不用写死的尺寸。

        真机上直接铺满整屏；桌面上跑手机界面预览时，按屏幕高度算一个手机比例的小窗。
        """
        screen = self.screen() or QGuiApplication.primaryScreen()
        if QGuiApplication.platformName().lower().startswith(("android", "ios")):
            # 交给系统按「可用区域」最大化。之前用 screen.geometry()（含状态栏）
            # 再 setGeometry，会让窗口顶到状态栏后面，留一条黑色空带
            self.showMaximized()
            return

        self.setWindowTitle("Physics Calculation — 手机界面预览")
        if screen is None:
            self.resize(*MOBILE_PREVIEW)
            return
        avail = screen.availableGeometry()
        # 竖向撑满可用高度，宽度按 9:19.5 的手机比例推出来；屏幕太矮时按宽度回推
        height = avail.height() - 40
        width = round(height * 9 / 19.5)
        if width > avail.width() - 60:
            width = avail.width() - 60
            height = round(width * 19.5 / 9)
        self.resize(max(320, width), max(520, height))
        self.move(avail.center() - self.rect().center())

    def _restore_state(self) -> None:
        settings = self._settings()
        # 面板结构变化后，旧布局不再适用
        if int(settings.value("layoutVersion", 0) or 0) != LAYOUT_VERSION:
            settings.remove("state")
            settings.setValue("layoutVersion", LAYOUT_VERSION)
            return
        state = settings.value("state")
        if state is not None:
            self.restoreState(state)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.remember_layout and not self.mobile:
            settings = self._settings()
            settings.setValue("geometry", self.saveGeometry())
            settings.setValue("state", self.saveState())
        super().closeEvent(event)
