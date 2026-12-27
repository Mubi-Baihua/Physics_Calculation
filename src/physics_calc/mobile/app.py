"""Flet 手机界面：Material 3、跟随系统深浅色、真全屏（去黑边）与软键盘自适应。

界面结构沿用原来手机端的三段式：

    ┌──────────────────────────┐
    │ 四页标签区（历史/常量变量/公式/单位）│  ← 软键盘弹出时自动让位
    ├──────────────────────────┤
    │ 计算结果 + 多算式/歧义选项          │
    ├──────────────────────────┤
    │ 符号快捷键 · 计算/语法/更多功能/设置 · 输入框 │
    └──────────────────────────┘

设置、JSON 编辑与语法说明都是独立的整屏 ``ft.View``：
安卓返回键逐级返回（编辑页 → 设置 → 主界面 → 切到后台），不会直接退出应用。
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import threading
from pathlib import Path

import flet as ft

from .. import CREDITS, FEEDBACK_EMAIL, GITHUB_URL, PROJECT_URL, __version__
from ..core import storage, updater
from ..core.chemistry import (
    BalancedEquation,
    ChemistryError,
    balance_equation,
    calculate_mass,
    formula_mass,
    format_exact,
    pretty_formula,
)
from ..core.command import Outcome, ResultRow
from ..core.library import Formula, get_library
from ..core.numbers import format_decimal
from ..core.updater import ReleaseInfo, UpdateError
from .controller import MobileController, SubmitResult, result_text
from .history import HistoryEntry

SEED_COLOR = "#0067C0"
MONO = "monospace"
QUICK_KEYS = ("+", "−", "×", "÷", "=", "(", ")", "√")
COLUMNS = ("量", "数值", "分数", "单位", "依据")

#: 标签页顺序：名称 → (标题, 图标)
TABS = (
    ("history", "历史", ft.Icons.HISTORY),
    ("assign", "常量变量", ft.Icons.TUNE),
    ("formula", "公式", ft.Icons.FUNCTIONS),
    ("unit", "单位", ft.Icons.STRAIGHTEN),
)
QUICK_KEYS_HELP = "".join(QUICK_KEYS)


# ---------------------------------------------------------------------------
# 数据目录：Android 上选一个确定可写的应用私有目录
# ---------------------------------------------------------------------------
def configure_data_dir() -> Path:
    """确定用户数据目录并写入 PHYSICS_CALC_DATA。

    Flet 在 Android 上通过 ``FLET_APP_STORAGE_DATA`` 提供应用专属可写目录；
    桌面预览则沿用原来的 ``%APPDATA%\\PhysicsCalculation`` / ``~/.config``。
    逐个探测可写性，保证在真机上不会因为 HOME 不可写而启动失败。
    """
    if os.environ.get(storage.ENV_OVERRIDE):
        return storage.user_dir()
    candidates: list[Path] = []
    flet_data = os.environ.get("FLET_APP_STORAGE_DATA")
    if flet_data:
        candidates.append(Path(flet_data) / storage.APP_DIR_NAME)
    android_private = os.environ.get("ANDROID_PRIVATE")
    if android_private:
        candidates.append(Path(android_private) / "data")
    if os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME"):
        candidates.append(storage.user_dir())
    candidates.append(Path.home() / ".config" / storage.APP_DIR_NAME)
    candidates.append(Path(tempfile.gettempdir()) / storage.APP_DIR_NAME)
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError:
            continue
        os.environ[storage.ENV_OVERRIDE] = str(candidate)
        return candidate
    return storage.user_dir()


# ---------------------------------------------------------------------------
# 主题：Material 3 种子色，浅色/深色各一份，状态栏图标自动反色
# ---------------------------------------------------------------------------
def _overlay(dark: bool) -> ft.SystemOverlayStyle:
    # Android 读 *_icon_brightness（深色底配浅色图标，反之深色图标）；
    # iOS 读 status_bar_brightness，语义相反（表示状态栏底色明暗）。
    icon = ft.Brightness.LIGHT if dark else ft.Brightness.DARK
    return ft.SystemOverlayStyle(
        status_bar_color=ft.Colors.TRANSPARENT,
        system_navigation_bar_color=ft.Colors.TRANSPARENT,
        system_navigation_bar_divider_color=ft.Colors.TRANSPARENT,
        status_bar_brightness=ft.Brightness.DARK if dark else ft.Brightness.LIGHT,
        status_bar_icon_brightness=icon,
        system_navigation_bar_icon_brightness=icon,
    )


def _text_theme(font_family: str | None = None) -> ft.TextTheme:
    """所有文本角色统一为常规字重，避免中文在回退字体上时而变粗。

    必须显式指定 ON_SURFACE：Flet 对主题里未着色的 TextStyle 会回退成白色，
    在浅色背景（例如弹窗标题与正文）下会与背景同色而看不见。
    同时把桌面字体写进每个角色，避免按钮/标签回退到默认字体而出现异体字形。
    """
    def style() -> ft.TextStyle:
        return ft.TextStyle(
            weight=ft.FontWeight.NORMAL,
            color=ft.Colors.ON_SURFACE,
            font_family=font_family,
        )

    return ft.TextTheme(
        display_large=style(),
        display_medium=style(),
        display_small=style(),
        headline_large=style(),
        headline_medium=style(),
        headline_small=style(),
        title_large=style(),
        title_medium=style(),
        title_small=style(),
        body_large=style(),
        body_medium=style(),
        body_small=style(),
        label_large=style(),
        label_medium=style(),
        label_small=style(),
    )


def build_theme(dark: bool, font_family: str | None = None) -> ft.Theme:
    return ft.Theme(
        color_scheme_seed=SEED_COLOR,
        font_family=font_family,
        text_theme=_text_theme(font_family),
        system_overlay_style=_overlay(dark),
    )


HELP_MARKDOWN = f"""# 语法说明

**输入规则**

- **逗号**：分隔多个已知量，例如 `U=6V,R=4Ω`。空格只用于视觉分隔，不影响解析。
- **分号**：联立求解，例如 `x+y=3;x-y=1`、`U=6V;I=U/R`。
- **等号**：赋值或方程，例如 `m=2kg`、`2x+3=7`、`1/R=1/4+1/6`。
- **不等式**：运算符与 Python 一致，例如 `2x+3>7`、`x^2-5x+6<=0`，程序给出解集。
- **等号后只写符号**：指定求解目标，例如 `U=6V,R=4Ω,=I`。
- **大于号**：右侧为单位时做单位换算，例如 `6V > mV`；右侧留空则列出该量纲的全部单位。
- **单位**：可以省略，此时采用默认单位；大小写不敏感，`ma` 与 `MA` 都识别为 mA。
- **全角半角**不做区分，`Ｕ＝６Ｖ，Ｒ＝４Ω` 与半角写法等价。
- 上标可写 `x^2` 或 `x²`；乘法用 `*`，除法用 `/`。
- **平方根**：`√8`、`√(3+4)`、`sqrt(8)` 都可以。
- **立方根 / n 次根**：**根号后紧跟的数字是根指数**，例如 `9√3` 是 9 的立方根（³√9）、`8√3` = 2、`16√4` 是 16 的四次方根；**根号前用括号隔开表示倍数**，例如 `3(√9)` 是 3 倍根号 9，等于 9。
- **三角函数**：`sin30`、`sin(30°)`、`cos60`、`tan45` 默认按「度」算；要按弧度写 `sin(0.5rad)`。
- **精确形式**统一显示在「分数」列：`√8` → `2√2`、`sin45` → `√2/2`、`9√3` → `³√9`，数值列仍给小数。
- **字母变量**：变量名限一个英文字母；`x=1A,b=2A` 定义后 `x+b` 直接得 `3A`；也可在「常量变量」页填写。变量会自动保存，重启后仍然保留。
- **常量**：重力系数 g 默认 `10N/kg`，点一下常量即可修改数值；输入里写 `g=9.8N/kg` 只对这一次生效。
- 只写数值和单位时（例如 `2m`），程序按同一行其它已知量判断它属于哪个物理量；仍有多种可能时，在输入框上方列出选项。
- 同一物理量有多条公式时（例如串联与并联），结果表上方会列出可选算式，选择后重新计算。

**计算**

- 按键盘上的回车或点「计算」按钮。
- 输入框下方有 `{QUICK_KEYS_HELP}` 一排快捷键，像正常输入一样点一下插到光标处（有选中文字则替换），不用在键盘里翻符号。

**公式 / 单位**

- 单击只选中；点「复制」按钮才复制到剪贴板，点「插入」才会写进输入框，公式和单位同样插在输入框光标处。
- 长按可以打开更多操作（新增、删除、只填求解目标等）。

**历史记录**

- 单击卡片：在结果区显示当时的结果，不重算。
- 长按卡片：显示结果、填入重算、复制、删除或清空历史。
"""


# ---------------------------------------------------------------------------
# 应用主体
# ---------------------------------------------------------------------------
class MobileApp:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.controller = MobileController()
        self._clipboard = ft.Clipboard()
        self._launcher = ft.UrlLauncher()
        self._snackbar: ft.SnackBar | None = None

        # 当前结果区状态
        self._outcome: Outcome | None = None
        self._rows: list[ResultRow] = []

        # 标签页状态
        self._tab_index = 0
        self._tab_dirty: set[int] = set(range(len(TABS)))
        self._selected_history: HistoryEntry | None = None

        # 公式页
        self._formula_selected: Formula | None = None

        # 单位页
        dims = self.controller.dimension_items()
        self._unit_dim = dims[0][0] if dims else ""
        self._unit_name = self.controller.default_unit(self._unit_dim)
        self._unit_sel: tuple[int, int] | None = None
        self._unit_rows: list[tuple[str, str, str]] = []

        # 编辑页（每次进入重建）
        self._editor_name: str | None = None
        self._editor_field: ft.TextField | None = None
        self._editor_message: ft.Text | None = None

        # 设置页
        self._update_hint: ft.Text | None = None
        self._update_progress_bar: ft.ProgressBar | None = None
        self._update_progress_text: ft.Text | None = None
        self._update_cancel_button: ft.TextButton | None = None
        self._update_cancel_text: ft.Text | None = None
        self._update_progress_box: ft.Control | None = None
        self._update_cancel: threading.Event | None = None
        self._update_cancelling = False
        self._update_busy = False
        self._pending_update: ReleaseInfo | None = None
        self._downloaded_update: str | None = None
        self._update_message = ""
        self._dl_done = 0
        self._dl_total = 0
        self._dl_version = ""
        self._share: ft.Share | None = None

        # 化学方程式计算（跨路由重建保留输入与结果）
        self._chem_reactants = ""
        self._chem_products = ""
        self._chem_balanced: BalancedEquation | None = None
        self._chem_balance_msg = ""
        self._chem_balance_error = False
        self._chem_compounds: list[dict[str, str]] = [
            {"formula": "", "mass": ""},
            {"formula": "", "mass": ""},
        ]
        self._chem_mass_msg = ""
        self._chem_mass_error = False
        self._chem_result: dict[str, str] | None = None

        self._compact = False

        # 输入框最近一次的光标/选区（已归一化为 start <= end）；None 表示还没拿到光标，
        # 此时快捷符号、公式、单位一律插到末尾。光标同步状态见下。
        self._input_selection: tuple[int, int] | None = None
        self._selection_generation = 0
        self._pending_cursor: int | None = None
        self._pending_text: str | None = None

        self._build_controls()

    # ==================================================================
    # 启动
    # ==================================================================
    def start(self) -> None:
        page = self.page
        page.title = "Physics Calculation"
        page.theme_mode = ft.ThemeMode.SYSTEM
        # 强制简体中文区域设置：CJK 回退字体按 locale 选择字形，
        # 未指定时 Android 等平台常落到日文变体字形（如「直」「骨」「复」）。
        zh_cn = ft.Locale(language_code="zh", script_code="Hans", country_code="CN")
        page.locale_configuration = ft.LocaleConfiguration(
            supported_locales=[
                ft.Locale(language_code="zh"),
                ft.Locale(language_code="zh", script_code="Hans"),
                zh_cn,
            ],
            current_locale=zh_cn,
        )
        # Windows 桌面预览固定用微软雅黑 UI，避免中英文混排时字符回退到不同字体而粗细不一；
        # Android 交给系统默认字体（Noto Sans CJK），无需也无法指定桌面字体。
        platform = getattr(page, "platform", None)
        desktop_font = "Microsoft YaHei UI" if platform == ft.PagePlatform.WINDOWS else None
        page.theme = build_theme(dark=False, font_family=desktop_font)
        page.dark_theme = build_theme(dark=True, font_family=desktop_font)
        page.bgcolor = ft.Colors.SURFACE
        page.padding = 0
        page.spacing = 0
        # 桌面预览（run_mobile.py）按手机竖屏比例开窗；真机上窗口尺寸由系统决定
        if platform not in (
            ft.PagePlatform.ANDROID,
            ft.PagePlatform.IOS,
        ):
            try:
                page.window.width = 411
                page.window.height = 914
            except Exception:  # noqa: BLE001
                pass
        page.services.append(self._clipboard)
        page.services.append(self._launcher)
        page.on_route_change = self._on_route_change
        page.on_view_pop = self._on_view_pop
        page.on_media_change = self._on_media_change
        self._on_route_change(None)
        # 每次启动先清掉更新缓存目录里当前版本及更早版本的安装包
        try:
            updater.cleanup_installers(self._update_dest_dir(), __version__)
        except Exception:  # noqa: BLE001
            pass
        if bool(self.controller.setting("auto_update", True)):
            page.run_task(self._auto_check_update_task)

    # ==================================================================
    # 通用小工具
    # ==================================================================
    def _snack(self, message: str) -> None:
        if not message:
            return
        try:
            if self._snackbar is not None and self._snackbar.open:
                self.page.pop_dialog()
        except Exception:  # noqa: BLE001
            pass
        bar = ft.SnackBar(
            content=ft.Text(message, size=13),
            duration=ft.Duration(milliseconds=1200),
        )
        self._snackbar = bar
        self.page.show_dialog(bar)

    def _copy(self, text: str, *, message: str | None = None) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.page.run_task(self._copy_task, text, message)

    async def _copy_task(self, text: str, message: str | None = None) -> None:
        try:
            await self._clipboard.set(text)
        except Exception:  # noqa: BLE001
            pass
        shown = text if len(text) <= 20 else text[:20] + "…"
        self._snack(message or f"已复制「{shown}」。")

    def _open_url(self, url: str) -> None:
        self.page.run_task(self._open_url_task, url)

    async def _open_url_task(self, url: str) -> None:
        try:
            await self._launcher.launch_url(url)
        except Exception:  # noqa: BLE001
            pass

    def _navigate(self, route: str) -> None:
        self.page.navigate(route)

    def _go_back(self, _event=None) -> None:
        self.page.run_task(self._go_back_task)

    async def _go_back_task(self) -> None:
        if len(self.page.views) > 1:
            self.page.views.pop()
            self.page.update()
            await self.page.push_route(self.page.views[-1].route)

    def _confirm(self, title: str, message: str, on_yes, yes_label: str = "确定") -> None:
        def yes(_event) -> None:
            self.page.pop_dialog()
            on_yes()

        def no(_event) -> None:
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(title, size=17),
            content=ft.Text(message, size=14),
            actions=[
                ft.TextButton(content="取消", on_click=no),
                ft.FilledButton(content=yes_label, on_click=yes),
            ],
        )
        self.page.show_dialog(dialog)

    def _show_sheet(self, title: str, items: list[tuple[str, object, object]]) -> None:
        """底部操作面板：items = [(文案, 图标, 回调)]。"""
        tiles: list[ft.Control] = [
            ft.Container(
                padding=ft.Padding.only(left=16, right=16, top=6, bottom=2),
                content=ft.Text(
                    title, size=13, color=ft.Colors.ON_SURFACE_VARIANT
                ),
            )
        ]
        for label, icon, callback in items:
            def make(_event, cb=callback) -> None:
                self.page.pop_dialog()
                cb()

            tiles.append(
                ft.ListTile(
                    leading=ft.Icon(icon, size=20) if icon is not None else None,
                    title=ft.Text(label, size=14),
                    dense=True,
                    on_click=make,
                )
            )
        sheet = ft.BottomSheet(
            show_drag_handle=True,
            scrollable=True,
            content=ft.Container(
                padding=ft.Padding.only(bottom=10),
                content=ft.Column(tight=True, spacing=0, controls=tiles),
            ),
        )
        self.page.show_dialog(sheet)

    def _radio_mark(self, selected: bool, size: int = 20) -> ft.Icon:
        return ft.Icon(
            ft.Icons.RADIO_BUTTON_CHECKED if selected else ft.Icons.RADIO_BUTTON_UNCHECKED,
            size=size,
            color=ft.Colors.PRIMARY if selected else ft.Colors.ON_SURFACE_VARIANT,
        )

    def _action_button(self, label: str, on_click, *, primary: bool = False) -> ft.Control:
        cls = ft.FilledButton if primary else ft.FilledTonalButton
        return cls(
            content=ft.Text(label, size=13),
            height=40,
            expand=True,
            on_click=on_click,
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=ft.Padding.symmetric(horizontal=6, vertical=0),
            ),
        )

    def _divider(self) -> ft.Control:
        return ft.Divider(height=1, thickness=1, color=ft.Colors.OUTLINE_VARIANT)

    # ==================================================================
    # 路由与视图栈
    # ==================================================================
    def _on_route_change(self, event) -> None:
        route = (event.route if event is not None and getattr(event, "route", None) else None) or self.page.route or "/"
        route = route.split("?")[0] or "/"
        views = [self._build_main_view()]
        if route == "/settings":
            views.append(self._build_settings_view())
        elif route.startswith("/edit/"):
            name = route.split("/", 2)[-1]
            views.append(self._build_settings_view())
            views.append(self._build_editor_view(name))
        elif route == "/help":
            views.append(self._build_help_view())
        elif route == "/more":
            views.append(self._build_more_view())
        elif route == "/chemistry":
            views.append(self._build_more_view())
            views.append(self._build_chemistry_view())
        self.page.views = views
        self.page.update()

    async def _on_view_pop(self, event) -> None:
        if len(self.page.views) > 1:
            view = getattr(event, "view", None)
            index = next(
                (i for i, item in enumerate(self.page.views) if item is view), None
            )
            if index is not None:
                del self.page.views[index]
            else:
                self.page.views.pop()
            self.page.update()
            await self.page.push_route(self.page.views[-1].route)

    def _on_media_change(self, event) -> None:
        """软键盘弹出（view_insets 底部变高）或横屏变矮时，隐藏标签区保住输入区。"""
        insets_bottom = 0
        try:
            insets = getattr(event, "view_insets", None)
            insets_bottom = getattr(insets, "bottom", 0) or 0
        except Exception:  # noqa: BLE001
            insets_bottom = 0
        height = self.page.height or 0
        compact = insets_bottom > 100 or (0 < height < 480)
        if compact != self._compact:
            self._compact = compact
            self._tabs_block.visible = not compact
            self.page.update()

    # ==================================================================
    # 主界面骨架
    # ==================================================================
    def _build_controls(self) -> None:
        self._build_input_block()
        self._build_results_block()
        self._build_history_page()
        self._build_assign_page()
        self._build_formula_page()
        self._build_unit_page()

        self._tab_bar = ft.Container(
            bgcolor=ft.Colors.SURFACE_CONTAINER,
            content=ft.Row(spacing=0, controls=self._build_tab_buttons()),
        )
        self._tab_body = ft.Container(content=self._tab_pages()[self._tab_index], expand=True)
        self._tabs_block = ft.Column(
            expand=3,
            spacing=0,
            controls=[self._tab_body, self._tab_bar],
        )
        self._main_root = ft.Column(
            expand=True,
            spacing=0,
            controls=[
                self._tabs_block,
                self._divider(),
                self._results_block,
                self._divider(),
                self._input_block,
            ],
        )
        self._build_main_tab_content()
        self._show_placeholder("暂无结果", error=False)

    def _tab_pages(self) -> list[ft.Control]:
        return [self._history_page, self._assign_page, self._formula_page, self._unit_page]

    def _build_tab_buttons(self) -> list[ft.Control]:
        buttons: list[ft.Control] = []
        for index, (_name, label, icon) in enumerate(TABS):
            selected = index == self._tab_index
            color = ft.Colors.ON_SECONDARY_CONTAINER if selected else ft.Colors.ON_SURFACE_VARIANT
            buttons.append(
                ft.Container(
                    expand=True,
                    height=56,
                    alignment=ft.Alignment.CENTER,
                    ink=True,
                    on_click=lambda _event, i=index: self._select_tab(i),
                    content=ft.Column(
                        spacing=2,
                        tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=16, vertical=2),
                                border_radius=12,
                                bgcolor=ft.Colors.SECONDARY_CONTAINER if selected else ft.Colors.TRANSPARENT,
                                content=ft.Icon(icon, size=20, color=color),
                            ),
                            ft.Text(
                                label,
                                size=12,
                                color=color,
                            ),
                        ],
                    ),
                )
            )
        return buttons

    def _select_tab(self, index: int) -> None:
        if index == self._tab_index:
            return
        self._tab_index = index
        self._tab_body.content = self._tab_pages()[index]
        self._tab_bar.content = ft.Row(spacing=0, controls=self._build_tab_buttons())
        self._refresh_current_tab()
        self.page.update()

    def _refresh_current_tab(self) -> None:
        if self._tab_index in self._tab_dirty:
            renderers = {
                0: self._render_history,
                1: self._render_assign,
                2: self._render_formulas,
                3: self._render_units,
            }
            renderers[self._tab_index]()
            self._tab_dirty.discard(self._tab_index)

    def _invalidate(self, *names: str) -> None:
        """标记标签页数据已过期；当前正在看的标签页立即重绘，其余留到切过去时再画。"""
        index_of = {name: index for index, (name, _label, _icon) in enumerate(TABS)}
        for name in names:
            index = index_of.get(name)
            if index is not None:
                self._tab_dirty.add(index)
        if self._tab_index in self._tab_dirty:
            self._refresh_current_tab()

    def _build_main_tab_content(self) -> None:
        self._tab_body.content = self._tab_pages()[self._tab_index]
        self._refresh_current_tab()

    def _build_main_view(self) -> ft.View:
        self._refresh_current_tab()
        return ft.View(
            route="/",
            padding=0,
            spacing=0,
            bgcolor=ft.Colors.SURFACE,
            controls=[
                ft.SafeArea(
                    expand=True,
                    avoid_intrusions_top=True,
                    avoid_intrusions_bottom=True,
                    avoid_intrusions_left=False,
                    avoid_intrusions_right=False,
                    content=self._main_root,
                )
            ],
        )

    # ==================================================================
    # 输入区
    # ==================================================================
    def _build_input_block(self) -> None:
        self._choice_host = ft.Column(spacing=4, tight=True, visible=False)

        keypad = ft.Row(
            spacing=4,
            controls=[
                ft.Container(
                    expand=True,
                    height=40,
                    alignment=ft.Alignment.CENTER,
                    bgcolor=ft.Colors.SURFACE_CONTAINER_HIGH,
                    border_radius=8,
                    ink=True,
                    on_click=lambda _event, key=key: self._insert_text(key),
                    content=ft.Text(key, size=16, font_family=MONO, color=ft.Colors.ON_SURFACE),
                )
                for key in QUICK_KEYS
            ],
        )
        buttons = ft.Row(
            spacing=8,
            controls=[
                self._action_button("计算", self._on_submit_click, primary=True),
                self._action_button("语法", lambda _event: self._navigate("/help")),
                self._action_button("更多功能", lambda _event: self._navigate("/more")),
                self._action_button("设置", lambda _event: self._navigate("/settings")),
            ],
        )
        self._input = ft.TextField(
            value="",
            hint_text="请输入算式",
            hint_style=ft.TextStyle(size=14, color=ft.Colors.ON_SURFACE_VARIANT),
            expand=True,
            text_style=ft.TextStyle(font_family=MONO, size=15, color=ft.Colors.ON_SURFACE),
            text_align=ft.TextAlign.LEFT,
            text_vertical_align=ft.VerticalAlignment.CENTER,
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            border_radius=10,
            content_padding=ft.Padding.symmetric(horizontal=12, vertical=12),
            # 数字键盘优先：进入算式输入时直接弹数字键盘，与变量页「数值」框一致。
            # 不关闭 autocorrect / enable_suggestions：Flutter 会把两者都关闭的
            # 普通文本框降级成 visiblePassword，小米等系统据此强制调起安全键盘。
            keyboard_type=ft.KeyboardType.NUMBER,
            capitalization=ft.TextCapitalization.NONE,
            on_change=self._on_input_change,
            on_selection_change=self._on_input_selection_change,
            on_submit=self._on_submit_click,
            on_focus=self._on_input_focus,
        )
        self._clear_button = ft.IconButton(
            icon=ft.Icons.CLOSE,
            icon_size=20,
            tooltip="清空",
            width=44,
            height=44,
            padding=0,
            on_click=self._clear_input,
        )
        input_row = ft.Row(
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[self._input, self._clear_button],
        )
        self._input_block = ft.Container(
            padding=ft.Padding.only(left=8, right=8, top=6, bottom=8),
            content=ft.Column(
                spacing=6,
                tight=True,
                controls=[self._choice_host, keypad, buttons, input_row],
            ),
        )

    def _reset_input_choices(self) -> None:
        self.controller.choices.clear()
        self.controller.ambiguities = []
        self._choice_host.controls = []
        self._choice_host.visible = False
        self._sync_results_space()

    def _on_input_focus(self, _event) -> None:
        # 聚焦输入框时顺手滚到底部，避免高亮被键盘挡住（媒体变化事件会处理紧凑布局）
        pass

    def _on_input_change(self, _event) -> None:
        # 输入过程中不解析、不计算：只按需收起旧的歧义选项，
        # 输入框本身不回写，中文输入法提交单位时光标不会跳走。
        if self._pending_cursor is not None and (self._input.value or "") != self._pending_text:
            # 用户在待同步光标的间隙里手动改了文本，放弃旧的同步位置
            self._cancel_pending_cursor()
        if self._choice_host.controls or self._choice_host.visible:
            self._reset_input_choices()
            self.page.update(self._choice_host)

    def _on_input_selection_change(self, event) -> None:
        """记录输入框真实的光标/选区；拿不到选区时记为 None（下次插入落到末尾）。"""
        if self._pending_cursor is not None:
            # 程序写 value、重新聚焦期间，Flutter 会回发末尾光标或全选事件，
            # 都不是用户操作；等 _sync_input_cursor 把光标放回插入位置后再接收。
            return
        selection = getattr(event, "selection", None)
        if selection is None:
            self._input_selection = None
            return
        # 只按非负/升序整理，不按 self._input.value 截断：输入时选区事件可能
        # 早于新的 value 到达，此时旧文本比光标短一位，截断会让后续插入偏到前面。
        self._input_selection = MobileController.parse_selection(
            getattr(selection, "base_offset", None),
            getattr(selection, "extent_offset", None),
        )

    def _cancel_pending_cursor(self) -> None:
        self._selection_generation += 1
        self._pending_cursor = None
        self._pending_text = None

    def _set_input_value_at(self, text: str, cursor: int) -> None:
        """写入新文本，并把光标放到 cursor（像输入法一样停在插入内容之后）。

        Flet 在同一帧里同时下发 value 和 selection 时，value 会覆盖 selection，
        光标被重置到末尾；所以先更新 value，等客户端应用后再单独写 selection。
        """
        self._selection_generation += 1
        generation = self._selection_generation
        self._pending_cursor = cursor
        self._pending_text = text
        self._input_selection = (cursor, cursor)
        self._input.value = text
        self.page.run_task(self._sync_input_cursor, generation, text, cursor)

    async def _sync_input_cursor(self, generation: int, text: str, cursor: int) -> None:
        await asyncio.sleep(0.04)
        if generation != self._selection_generation:
            return
        if (self._input.value or "") != text:
            self._pending_cursor = None
            self._pending_text = None
            return
        # 点快捷符号按钮会让输入框失焦，而 Flet 只有在输入框聚焦时才应用 selection；
        # 否则光标停在原位（下一次插入落在旧光标处），所以先重新聚焦再放光标。
        try:
            attached = self._input.page is not None
        except RuntimeError:
            attached = False  # 测试里未挂到页面的控件没有可聚焦的客户端
        if attached:
            try:
                await self._input.focus()
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(0.03)
            if generation != self._selection_generation:
                return
            if (self._input.value or "") != text:
                self._pending_cursor = None
                self._pending_text = None
                return
        self._input.selection = ft.TextSelection(base_offset=cursor, extent_offset=cursor)
        self._pending_cursor = None
        self._pending_text = None
        self.page.update(self._input)

    def _insert_at_cursor(self, token: str) -> None:
        """在最近一次光标/选区处插入 token：有选中文字则替换，光标停在 token 之后；
        还没拿到光标（或选区丢失）时直接插到末尾。"""
        text = self._input.value or ""
        new_text, cursor = MobileController.insert_text_at(text, token, self._input_selection)
        self._set_input_value_at(new_text, cursor)

    def _clear_input(self, _event=None) -> None:
        self._cancel_pending_cursor()
        self._input_selection = None
        self._input.value = ""
        self._input.selection = ft.TextSelection(base_offset=0, extent_offset=0)
        self._reset_input_choices()
        # 清空输入框时一并清空结果区，避免残留上一次的计算结果
        self._rows = []
        self._outcome = None
        self._selected_history = None
        self._render_formula_choices({}, {})
        self._notes_text.value = ""
        self._warnings_text.value = ""
        self._warnings_text.visible = False
        self._show_placeholder("暂无结果", error=False)
        self.page.update()

    def _set_input_text(self, text: str, *, cursor_at_end: bool = True) -> None:
        self._cancel_pending_cursor()
        self._input.value = text
        if cursor_at_end:
            self._input_selection = (len(text), len(text))
            self._input.selection = ft.TextSelection(
                base_offset=len(text), extent_offset=len(text)
            )
        else:
            self._input_selection = None

    def _insert_text(self, token: str) -> None:
        # 快捷符号按当前光标/选区插入：有选中内容就替换，光标停在符号之后
        self._insert_at_cursor(token)
        self._reset_input_choices()
        self.page.update()

    def _on_submit_click(self, _event=None) -> None:
        text = (self._input.value or "").strip()
        if not text:
            return
        self._apply_submit(self.controller.submit(text))

    def _render_ambiguities(self, ambiguities) -> None:
        controls: list[ft.Control] = []
        for ambiguity in ambiguities:
            token = f"{format_decimal(ambiguity.value)} {ambiguity.unit}".strip()
            options: list[ft.Control] = []
            for symbol in ambiguity.candidates:
                name = self.controller.symbol_name(symbol)
                label = f"{symbol} {name}" if name and name != symbol else symbol
                selected = symbol == ambiguity.chosen
                options.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                        border_radius=8,
                        bgcolor=ft.Colors.SECONDARY_CONTAINER
                        if selected
                        else ft.Colors.SURFACE_CONTAINER_HIGH,
                        ink=True,
                        on_click=lambda _event, index=ambiguity.index, key=symbol: self._on_ambiguity_change(
                            index, key
                        ),
                        content=ft.Row(
                            spacing=4,
                            tight=True,
                            controls=[
                                self._radio_mark(selected, 18),
                                ft.Text(label, size=13),
                            ],
                        ),
                    )
                )
            controls.append(
                ft.Column(
                    spacing=4,
                    tight=True,
                    controls=[
                        ft.Text(
                            f"{token} 属于哪个物理量？",
                            size=13,
                            color=ft.Colors.ON_SURFACE,
                        ),
                        ft.Row(spacing=6, run_spacing=4, wrap=True, controls=options),
                    ],
                )
            )
        self._choice_host.controls = controls
        self._choice_host.visible = bool(controls)
        self._sync_results_space()

    def _on_ambiguity_change(self, index: int, symbol: str) -> None:
        result = self.controller.choose_ambiguity(index, symbol, self._input.value or "")
        if result is not None:
            self._apply_submit(result)

    # ==================================================================
    # 结果区
    # ==================================================================
    def _sync_results_space(self) -> None:
        """内容放不下时临时把结果区往上面放大；内容变少后自动恢复默认比例。"""
        if self._compact:
            return
        height = float(self.page.height or 0)
        if height <= 0:
            return
        # 输入区：快捷键盘 40 + 操作按钮 40 + 输入框 48 + 间距/内边距约 32
        input_height = 160.0
        if self._choice_host.visible:
            input_height += len(self._choice_host.controls) * 60.0

        free = height - 56.0 - input_height  # 56 = 底部标签栏
        if free <= 0:
            return

        needed = 8.0  # 结果区上下内边距
        choice_count = (
            len(self._formula_choice_host.controls)
            if self._formula_choice_host.visible
            else 0
        )
        if choice_count:
            needed += choice_count * 27.0 + (choice_count - 1) * 2.0 + 4.0
        if self._rows:
            needed += 30.0 + len(self._rows) * 34.0 + 4.0
        else:
            needed += 44.0
        if self._notes_text.value:
            needed += 20.0
        if self._warnings_text.visible and self._warnings_text.value:
            # 12 号字每行约 28 个汉字
            lines = sum(
                max(1, (len(line) + 27) // 28)
                for line in self._warnings_text.value.splitlines()
            )
            needed += lines * 18.0 + 4.0

        normal = free * 2.0 / 5.0
        tabs_expand, results_expand = (2, 3) if needed > normal else (3, 2)
        if self._tabs_block.expand != tabs_expand:
            self._tabs_block.expand = tabs_expand
            self._results_block.expand = results_expand

    def _build_results_block(self) -> None:
        self._formula_choice_host = ft.Column(spacing=2, tight=True, visible=False)
        self._results_view = ft.Column(
            expand=True,
            scroll=ft.ScrollMode.AUTO,
            spacing=4,
            alignment=ft.MainAxisAlignment.CENTER,
        )
        self._notes_text = ft.Text(
            "",
            size=12,
            color=ft.Colors.ON_SURFACE_VARIANT,
            max_lines=2,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        self._warnings_text = ft.Text(
            "",
            size=12,
            color=ft.Colors.ERROR,
            visible=False,
        )
        self._results_block = ft.Container(
            expand=2,
            padding=ft.Padding.symmetric(horizontal=8, vertical=4),
            content=ft.Column(
                expand=True,
                spacing=4,
                controls=[
                    self._formula_choice_host,
                    self._results_view,
                    self._notes_text,
                    self._warnings_text,
                ],
            ),
        )

    def _show_placeholder(self, text: str, *, error: bool) -> None:
        self._results_view.alignment = ft.MainAxisAlignment.CENTER
        self._results_view.controls = [
            ft.Container(
                padding=ft.Padding.symmetric(horizontal=8, vertical=12),
                alignment=ft.Alignment.CENTER,
                content=ft.Text(
                    text,
                    size=13,
                    color=ft.Colors.ERROR if error else ft.Colors.ON_SURFACE_VARIANT,
                    text_align=ft.TextAlign.CENTER,
                ),
            )
        ]
        self._sync_results_space()

    def _render_results_table(self) -> None:
        rows = self._rows
        if not rows:
            self._show_placeholder("暂无结果", error=False)
            return

        def cell(
            text: str,
            *,
            flex: int,
            align=ft.TextAlign.LEFT,
            color=None,
            mono: bool = False,
            size: int = 13,
            vertical: int = 7,
        ) -> ft.Control:
            return ft.Container(
                expand=flex,
                padding=ft.Padding.symmetric(horizontal=4, vertical=vertical),
                alignment=ft.Alignment.CENTER_RIGHT
                if align == ft.TextAlign.RIGHT
                else ft.Alignment.CENTER_LEFT,
                content=ft.Text(
                    text,
                    size=size,
                    color=color,
                    font_family=MONO if mono else None,
                    text_align=align,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            )

        def header(text: str, flex: int, align=ft.TextAlign.LEFT) -> ft.Control:
            return ft.Container(
                expand=flex,
                padding=ft.Padding.symmetric(horizontal=4, vertical=5),
                alignment=ft.Alignment.CENTER_RIGHT
                if align == ft.TextAlign.RIGHT
                else ft.Alignment.CENTER_LEFT,
                content=ft.Text(
                    text,
                    size=12,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                    text_align=align,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            )

        # 用可伸缩的列布局代替 DataTable：DataTable 宽度按内容收缩，会挤在左边。
        controls: list[ft.Control] = [
            ft.Row(
                spacing=0,
                controls=[
                    header("量", 5),
                    header("数值", 3, ft.TextAlign.RIGHT),
                    header("分数", 3, ft.TextAlign.RIGHT),
                    header("单位", 2),
                    header("依据", 4),
                ],
            ),
            self._divider(),
        ]
        for row in rows:
            label = (
                row.name
                if (not row.symbol or row.name == row.symbol)
                else f"{row.name}（{row.symbol}）"
            )
            controls.append(
                ft.Container(
                    border_radius=6,
                    ink=True,
                    on_long_press=lambda _event, r=row: self._open_row_menu(r),
                    content=ft.Row(
                        spacing=0,
                        controls=[
                            cell(
                                label,
                                flex=5,
                                color=ft.Colors.PRIMARY if row.is_target else None,
                            ),
                            cell(row.decimal, flex=3, align=ft.TextAlign.RIGHT, mono=True),
                            cell(row.fraction or "—", flex=3, align=ft.TextAlign.RIGHT, mono=True),
                            cell(row.unit, flex=2),
                            cell(row.source, flex=4, size=12),
                        ],
                    ),
                )
            )
            controls.append(self._divider())
        self._results_view.alignment = ft.MainAxisAlignment.START
        self._results_view.controls = controls
        self._sync_results_space()

    def _render_formula_choices(self, choices: dict, picks: dict) -> None:
        controls: list[ft.Control] = []
        for symbol, options in choices.items():
            picked = picks.get(symbol)
            selected = options[0][0]
            for equation, _pretty, _value in options:
                if picked and equation == picked:
                    selected = equation
                    break
            for equation, pretty, _value in options:
                is_selected = equation == selected
                controls.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=4, vertical=3),
                        border_radius=8,
                        ink=True,
                        on_click=lambda _event, sym=symbol, eq=equation: self._on_result_choice(
                            sym, eq
                        ),
                        content=ft.Row(
                            spacing=8,
                            controls=[
                                self._radio_mark(is_selected),
                                ft.Text(pretty, size=13, font_family=MONO, expand=True),
                            ],
                        ),
                    )
                )
        self._formula_choice_host.controls = controls
        self._formula_choice_host.visible = bool(controls)
        self._sync_results_space()

    def _show_outcome(self, outcome: Outcome, *, origin: str = "") -> None:
        self._outcome = outcome
        self._rows = list(outcome.rows)
        self._render_formula_choices({}, {})
        if outcome.error:
            self._show_placeholder(outcome.error, error=True)
            self._notes_text.value = origin
            self._warnings_text.value = ""
            self._warnings_text.visible = False
            self._sync_results_space()
            return
        self._render_results_table()
        warnings = "\n".join(outcome.warnings)
        self._warnings_text.value = warnings
        self._warnings_text.visible = bool(warnings)
        self._notes_text.value = origin
        self._render_formula_choices(outcome.choices, outcome.picks)
        self._sync_results_space()

    def _on_result_choice(self, symbol: str, equation: str) -> None:
        result = self.controller.choose_formula(symbol, equation)
        if result is not None:
            self._apply_submit(result)

    def _apply_submit(self, result: SubmitResult) -> None:
        if result.outcome is None:
            self._snack(result.status)
            self.page.update()
            return
        self._show_outcome(result.outcome)
        self._render_ambiguities(result.ambiguities)
        if result.assignments_changed:
            self._invalidate("assign")
        if result.history_changed:
            self._selected_history = None
            self._invalidate("history")
        self.page.update()

    def _open_row_menu(self, row: ResultRow) -> None:
        items: list[tuple[str, object, object]] = [
            (
                "复制数值",
                ft.Icons.CONTENT_COPY,
                lambda: self._copy(f"{row.decimal} {row.unit}".strip()),
            ),
            (
                f"复制「{result_text(row)}」",
                ft.Icons.CONTENT_COPY,
                lambda: self._copy(result_text(row)),
            ),
            (
                "复制全部结果",
                ft.Icons.COPY_ALL,
                self._copy_all_rows,
            ),
        ]
        if row.dimension:
            for unit in self.controller.units_for(row.dimension):
                mark = "✓ " if unit == row.unit else "　"
                items.append(
                    (
                        f"{mark}显示单位：{unit}",
                        None,
                        lambda u=unit: self._change_row_unit(row, u),
                    )
                )
        items.append(("赋给字母…", ft.Icons.ABC, lambda: self._open_assign_dialog(row)))
        self._show_sheet(result_text(row, spaced=True), items)

    def _copy_all_rows(self) -> None:
        if not self._rows:
            return
        text = "\n".join(result_text(item, spaced=True) for item in self._rows)
        self._copy(text, message=f"已复制 {len(self._rows)} 行结果。")

    def _change_row_unit(self, row: ResultRow, unit: str) -> None:
        if self.controller.edit_row_unit(row, unit):
            self._render_results_table()
            self.page.update()

    def _open_assign_dialog(self, row: ResultRow) -> None:
        default = (
            row.symbol.lower()
            if len(row.symbol) == 1 and row.symbol.isascii() and row.symbol.isalpha()
            else ""
        )
        letter_field = ft.TextField(
            value=default,
            label="字母",
            max_length=1,
            counter="",
            text_style=ft.TextStyle(font_family=MONO, size=15),
            border_radius=10,
            keyboard_type=ft.KeyboardType.EMAIL,
            capitalization=ft.TextCapitalization.NONE,
            autofocus=True,
        )
        error_text = ft.Text("", size=12, color=ft.Colors.ERROR, visible=False)

        def save(_event) -> None:
            ok, message = self.controller.assign_letter(row, letter_field.value or "")
            if not ok:
                error_text.value = message
                error_text.visible = True
                self.page.update()
                return
            self.page.pop_dialog()
            self._invalidate("assign")
            self._snack(message)
            self.page.update()

        def cancel(_event) -> None:
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            scrollable=True,
            title=ft.Text(
                f"把「{result_text(row)}」赋给哪个字母？",
                size=16,
            ),
            content=ft.Column(
                tight=True,
                spacing=8,
                controls=[letter_field, error_text],
            ),
            actions=[
                ft.TextButton(content="取消", on_click=cancel),
                ft.FilledButton(content="确定", on_click=save),
            ],
        )
        self.page.show_dialog(dialog)

    # ==================================================================
    # 历史页
    # ==================================================================
    def _build_history_page(self) -> None:
        self._history_list = ft.ListView(expand=True, spacing=6, padding=ft.Padding.all(8))
        self._history_hint = ft.Text("", size=12, color=ft.Colors.ON_SURFACE_VARIANT, expand=True)
        self._history_clear = ft.TextButton(content="清空", on_click=self._confirm_clear_history)
        self._history_empty = ft.Container(
            expand=True,
            alignment=ft.Alignment.CENTER,
            padding=ft.Padding.all(16),
            content=ft.Column(
                tight=True,
                spacing=8,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.HISTORY, size=36, color=ft.Colors.ON_SURFACE_VARIANT),
                    ft.Text("暂无记录", size=13, color=ft.Colors.ON_SURFACE_VARIANT),
                ],
            ),
        )
        self._history_footer = ft.Container(
            padding=ft.Padding.only(left=12, right=8, top=2, bottom=2),
            content=ft.Row(
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[self._history_hint, self._history_clear],
            ),
        )
        self._history_body = ft.Container(expand=True)
        self._history_page = ft.Column(
            expand=True,
            spacing=0,
            controls=[self._history_body, self._history_footer],
        )

    def _render_history(self) -> None:
        entries = self.controller.history.entries
        count = len(entries)
        if not entries:
            self._history_body.content = self._history_empty
            self._history_footer.visible = False
            return
        self._history_footer.visible = True
        self._history_hint.value = f"共 {count} 条"
        self._history_clear.disabled = False
        cards: list[ft.Control] = []
        for entry in entries:
            selected = entry is self._selected_history
            if selected:
                bgcolor = ft.Colors.SECONDARY_CONTAINER
                border_color = ft.Colors.PRIMARY
            elif not entry.ok:
                bgcolor = ft.Colors.ERROR_CONTAINER
                border_color = ft.Colors.ERROR
            else:
                bgcolor = ft.Colors.SURFACE_CONTAINER_LOW
                border_color = ft.Colors.OUTLINE_VARIANT
            summary_color = (
                ft.Colors.ON_ERROR_CONTAINER if not entry.ok else ft.Colors.ON_SURFACE
            )
            cards.append(
                ft.Container(
                    bgcolor=bgcolor,
                    border=ft.Border.all(1, border_color),
                    border_radius=12,
                    padding=ft.Padding.only(left=12, right=12, top=6, bottom=6),
                    ink=True,
                    on_click=lambda _event, item=entry: self._preview_history(item),
                    on_long_press=lambda _event, item=entry: self._history_menu(item),
                    content=ft.Row(
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                expand=True,
                                spacing=2,
                                tight=True,
                                controls=[
                                    ft.Row(
                                        spacing=6,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        controls=[
                                            ft.Text(
                                                entry.text,
                                                size=14,
                                                font_family=MONO,
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                                expand=True,
                                            ),
                                            ft.Text(
                                                entry.stamp,
                                                size=11,
                                                color=ft.Colors.ON_SURFACE_VARIANT,
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        entry.summary,
                                        size=13,
                                        color=summary_color,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )
        self._history_list.controls = cards
        self._history_body.content = self._history_list

    def _preview_history(self, entry: HistoryEntry) -> None:
        outcome = self.controller.show_history_entry(entry)
        self._selected_history = entry
        self._set_input_text(entry.text)
        self._render_ambiguities([])
        if outcome is not None:
            stamp = entry.stamp
            origin = f"历史记录 · {stamp}" if stamp else "历史记录"
            self._show_outcome(outcome, origin=origin)
            self._snack("已显示历史结果；按回车键可重新计算。")
        self._tab_dirty.add(0)
        self._refresh_current_tab()
        self.page.update()

    def _replay_history(self, entry: HistoryEntry) -> None:
        self._selected_history = entry
        self._set_input_text(entry.text)
        self._reset_input_choices()
        self._apply_submit(self.controller.submit(entry.text))

    def _history_menu(self, entry: HistoryEntry) -> None:
        self._show_sheet(
            entry.text,
            [
                ("显示结果", ft.Icons.VISIBILITY, lambda: self._preview_history(entry)),
                ("填入输入框并重算", ft.Icons.REFRESH, lambda: self._replay_history(entry)),
                ("复制算式", ft.Icons.CONTENT_COPY, lambda: self._copy(entry.text)),
                ("复制结果", ft.Icons.CONTENT_COPY, lambda: self._copy(entry.summary)),
                ("删除", ft.Icons.DELETE_OUTLINE, lambda: self._remove_history(entry)),
                ("清空历史", ft.Icons.DELETE_SWEEP, self._confirm_clear_history),
            ],
        )

    def _remove_history(self, entry: HistoryEntry) -> None:
        if self.controller.history.remove(entry):
            if self._selected_history is entry:
                self._selected_history = None
            self._invalidate("history")
            self.page.update()

    def _confirm_clear_history(self, _event=None) -> None:
        if not self.controller.history.entries:
            return

        def do_clear() -> None:
            self.controller.history.clear()
            self._selected_history = None
            self._invalidate("history")
            self._snack("已清空历史记录。")
            self.page.update()

        self._confirm("清空历史", "删除全部历史记录？此操作不可恢复。", do_clear, "清空")

    # ==================================================================
    # 常量变量页
    # ==================================================================
    def _build_assign_page(self) -> None:
        self._const_rows = ft.Column(spacing=0, tight=True)
        self._var_rows = ft.Column(spacing=0, tight=True)
        self._var_letter = ft.TextField(
            hint_text="字母",
            width=58,
            dense=True,
            text_size=14,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            border_radius=8,
            max_length=1,
            counter="",
            keyboard_type=ft.KeyboardType.EMAIL,
            capitalization=ft.TextCapitalization.NONE,
            on_change=self._on_letter_change,
        )
        self._var_value = ft.TextField(
            hint_text="数值",
            expand=True,
            dense=True,
            text_size=14,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            border_radius=8,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_submit=self._on_add_variable,
        )
        self._var_unit = ft.TextField(
            hint_text="单位",
            width=62,
            dense=True,
            text_size=14,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            border_radius=8,
            keyboard_type=ft.KeyboardType.URL,
            on_submit=self._on_add_variable,
        )
        add_button = ft.FilledTonalButton(
            content=ft.Text("添加", size=13),
            height=42,
            on_click=self._on_add_variable,
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=8),
                padding=ft.Padding.symmetric(horizontal=10, vertical=0),
            ),
        )
        self._assign_page = ft.Column(
            expand=True,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Container(
                    padding=ft.Padding.only(left=12, right=12, top=8, bottom=12),
                    content=ft.Column(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Text(
                                "常量",
                                size=13,
                                color=ft.Colors.PRIMARY,
                            ),
                            self._const_rows,
                            ft.Container(height=6),
                            ft.Row(
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        "变量",
                                        size=13,
                                        color=ft.Colors.PRIMARY,
                                        expand=True,
                                    ),
                                    ft.TextButton(
                                        content="清空",
                                        on_click=self._confirm_clear_assignments,
                                    ),
                                ],
                            ),
                            self._var_header(),
                            self._var_rows,
                            ft.Container(height=4),
                            ft.Row(
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    self._var_letter,
                                    self._var_value,
                                    self._var_unit,
                                    add_button,
                                ],
                            ),
                        ],
                    ),
                )
            ],
        )

    @staticmethod
    def _var_header() -> ft.Control:
        def cell(text: str, *, width=None, expand=None) -> ft.Control:
            return ft.Text(
                text,
                size=12,
                color=ft.Colors.ON_SURFACE_VARIANT,
                width=width,
                expand=expand,
                text_align=ft.TextAlign.RIGHT if expand else None,
            )

        return ft.Row(
            spacing=4,
            controls=[
                cell("字母", width=30),
                cell("数值", expand=3),
                cell("分数", expand=2),
                cell("单位", width=48),
                ft.Container(width=36),
            ],
        )

    def _render_assign(self) -> None:
        const_controls: list[ft.Control] = []
        for symbol, name, value_text, unit in self.controller.constants():
            const_controls.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=4, vertical=2),
                    border_radius=8,
                    ink=True,
                    on_click=lambda _event, sym=symbol, val=value_text: self._open_constant_dialog(
                        sym, val
                    ),
                    content=ft.Row(
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                symbol,
                                size=14,
                                font_family=MONO,
                                width=32,
                            ),
                            ft.Text(
                                name,
                                size=14,
                                expand=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(value_text, size=14, font_family=MONO),
                            ft.Text(
                                unit,
                                size=13,
                                width=46,
                            ),
                            ft.Icon(ft.Icons.EDIT, size=16, color=ft.Colors.ON_SURFACE_VARIANT),
                        ],
                    ),
                )
            )
        self._const_rows.controls = const_controls

        variables = self.controller.variables()
        if not variables:
            self._var_rows.controls = [
                ft.Container(
                    padding=ft.Padding.symmetric(vertical=8, horizontal=4),
                    content=ft.Text(
                        "暂无变量",
                        size=13,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                )
            ]
        else:
            rows: list[ft.Control] = []
            for item in variables:
                value = item.display_value()
                rows.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=4, vertical=2),
                        content=ft.Row(
                            spacing=4,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(
                                    item.letter,
                                    size=14,
                                    font_family=MONO,
                                    width=30,
                                ),
                                ft.Text(
                                    format_decimal(value),
                                    size=14,
                                    font_family=MONO,
                                    expand=3,
                                    text_align=ft.TextAlign.RIGHT,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    self.controller.fraction_of(value),
                                    size=13,
                                    font_family=MONO,
                                    expand=2,
                                    text_align=ft.TextAlign.RIGHT,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(item.unit, size=13, width=48),
                                ft.IconButton(
                                    icon=ft.Icons.CLOSE,
                                    icon_size=16,
                                    tooltip="删除",
                                    padding=4,
                                    on_click=lambda _event, letter=item.letter: self._remove_variable(
                                        letter
                                    ),
                                ),
                            ],
                        ),
                    )
                )
            self._var_rows.controls = rows

    def _on_letter_change(self, _event) -> None:
        raw = self._var_letter.value or ""
        lowered = raw.lower()
        if lowered != raw:
            self._var_letter.value = lowered
            self._var_letter.update()

    def _on_add_variable(self, _event=None) -> None:
        ok, message = self.controller.add_variable(
            self._var_letter.value or "",
            self._var_value.value or "",
            self._var_unit.value or "",
        )
        if not ok:
            self._snack(message)
            self.page.update()
            return
        self._var_letter.value = ""
        self._var_value.value = ""
        self._var_unit.value = ""
        self._invalidate("assign")
        self._snack(message)
        self.page.update()

    def _remove_variable(self, letter: str) -> None:
        message = self.controller.remove_assignment(letter)
        if message:
            self._invalidate("assign")
            self._snack(message)
            self.page.update()

    def _confirm_clear_assignments(self, _event=None) -> None:
        if not self.controller.assigned:
            return

        def do_clear() -> None:
            message = self.controller.clear_assignments()
            self._invalidate("assign")
            if message:
                self._snack(message)
            self.page.update()

        self._confirm("清空变量", "删除全部已设字母变量？此操作不可恢复。", do_clear, "清空")

    def _open_constant_dialog(self, symbol: str, value_text: str) -> None:
        library = get_library()
        variable = library.variables.get(symbol)
        if variable is None:
            return
        unit = library.default_unit(variable.dimension)
        value_field = ft.TextField(
            value=value_text,
            label=f"数值（{unit}）",
            text_style=ft.TextStyle(font_family=MONO, size=15),
            border_radius=10,
            autofocus=True,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        error_text = ft.Text("", size=12, color=ft.Colors.ERROR, visible=False)

        def save(_event) -> None:
            ok, message = self.controller.edit_constant(symbol, value_field.value or "")
            if not ok:
                error_text.value = message
                error_text.visible = True
                self.page.update()
                return
            self.page.pop_dialog()
            self._invalidate("assign")
            self._snack(message)
            self.page.update()

        def cancel(_event) -> None:
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            scrollable=True,
            title=ft.Text(f"修改常量 {symbol}", size=17),
            content=ft.Column(
                tight=True,
                spacing=8,
                controls=[
                    ft.Text(
                        f"{variable.name}（{unit}），数值须大于 0",
                        size=13,
                    ),
                    value_field,
                    error_text,
                ],
            ),
            actions=[
                ft.TextButton(content="取消", on_click=cancel),
                ft.FilledButton(content="保存", on_click=save),
            ],
        )
        self.page.show_dialog(dialog)

    # ==================================================================
    # 公式页
    # ==================================================================
    def _build_formula_page(self) -> None:
        self._formula_search = ft.TextField(
            hint_text="搜索公式、符号或分类",
            prefix_icon=ft.Icons.SEARCH,
            dense=True,
            text_size=14,
            text_vertical_align=ft.VerticalAlignment.CENTER,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=12),
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            border_radius=10,
            on_change=self._on_formula_search,
        )
        self._formula_list = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=2, tight=False)
        actions = ft.Row(
            spacing=6,
            controls=[
                self._action_button("插入", lambda _event: self._insert_formula(self._formula_selected)),
                self._action_button("复制", lambda _event: self._copy_formula(self._formula_selected)),
                self._action_button("新增", self._open_add_formula_dialog),
                self._action_button("删除", lambda _event: self._delete_formula(self._formula_selected)),
            ],
        )
        self._formula_page = ft.Column(
            expand=True,
            spacing=6,
            controls=[
                ft.Container(padding=ft.Padding.only(left=8, right=8, top=8), content=self._formula_search),
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=8),
                    expand=True,
                    content=self._formula_list,
                ),
                ft.Container(
                    padding=ft.Padding.only(left=8, right=8, top=2, bottom=8),
                    content=actions,
                ),
            ],
        )

    def _on_formula_search(self, _event) -> None:
        self._render_formulas()
        # 只刷新列表，避免把输入框值回写导致光标跳到开头
        self.page.update(self._formula_list)

    def _render_formulas(self) -> None:
        keyword = (self._formula_search.value or "").strip()
        groups = self.controller.formula_groups(keyword)
        selected = self._formula_selected
        if selected is not None and not any(
            any(formula is selected for formula in formulas) for _category, formulas in groups
        ):
            self._formula_selected = None
            selected = None
        controls: list[ft.Control] = []
        if not groups:
            controls.append(
                ft.Container(
                    padding=ft.Padding.symmetric(vertical=24),
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(
                        f"没有匹配「{keyword}」的公式" if keyword else "暂无公式",
                        size=13,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                )
            )
        for category, formulas in groups:
            controls.append(
                ft.Container(
                    padding=ft.Padding.only(left=6, top=8, bottom=2),
                    content=ft.Text(
                        category,
                        size=12,
                        color=ft.Colors.PRIMARY,
                    ),
                )
            )
            for formula in formulas:
                is_selected = formula is selected
                controls.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=8, vertical=7),
                        border_radius=8,
                        bgcolor=ft.Colors.SECONDARY_CONTAINER if is_selected else ft.Colors.TRANSPARENT,
                        ink=True,
                        on_click=lambda _event, item=formula: self._select_formula(item),
                        on_long_press=lambda _event, item=formula: self._formula_menu(item),
                        content=ft.Row(
                            spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(
                                    formula.pretty,
                                    size=14,
                                    font_family=MONO,
                                    expand=True,
                                ),
                                ft.Text(
                                    formula.name,
                                    size=12,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    )
                )
        self._formula_list.controls = controls

    def _select_formula(self, formula: Formula) -> None:
        self._formula_selected = formula
        self._tab_dirty.add(2)
        self._render_formulas()
        self.page.update()

    def _formula_menu(self, formula: Formula) -> None:
        self._formula_selected = formula
        self._render_formulas()
        self._show_sheet(
            formula.pretty,
            [
                ("插入公式", ft.Icons.INPUT, lambda: self._insert_formula(formula)),
                ("只填求解目标", ft.Icons.FLAG, lambda: self._use_formula(formula)),
                ("复制等式", ft.Icons.CONTENT_COPY, lambda: self._copy_formula(formula)),
                ("新增公式…", ft.Icons.ADD, self._open_add_formula_dialog),
                ("删除", ft.Icons.DELETE_OUTLINE, lambda: self._delete_formula(formula)),
            ],
        )

    def _insert_formula(self, formula: Formula | None) -> None:
        if formula is None:
            self._snack("请先选择公式。")
            self.page.update()
            return
        self._insert_at_cursor(formula.equation.replace(" ", ""))
        self._reset_input_choices()
        self._snack(f"已插入 {formula.pretty}，请补充已知量后按回车键。")
        self.page.update()

    def _use_formula(self, formula: Formula | None) -> None:
        if formula is None:
            self._snack("请先选择公式。")
            self.page.update()
            return
        target = formula.symbols[0] if formula.symbols else ""
        self._insert_at_cursor(f"={target}")
        self._reset_input_choices()
        self._snack(f"已填入求解目标 {target}（{formula.pretty}），请补充已知量后按回车键。")
        self.page.update()

    def _copy_formula(self, formula: Formula | None) -> None:
        if formula is None:
            self._snack("请先选择公式。")
            self.page.update()
            return
        self._copy(formula.equation)

    def _open_add_formula_dialog(self, _event=None) -> None:
        library = get_library()
        categories = list(library.categories) or ["自定义"]
        name_field = ft.TextField(
            label="名称",
            hint_text="例如：机械能",
            border_radius=10,
            dense=True,
            text_size=14,
        )
        category_value = {"text": categories[0]}

        def on_category_select(event) -> None:
            picked = (event.control.value or event.control.text or "").strip()
            if picked:
                category_value["text"] = picked

        def on_category_text(event) -> None:
            category_value["text"] = (event.control.text or "").strip()

        category_field = ft.Dropdown(
            label="分类",
            value=categories[0],
            text=categories[0],
            options=[ft.DropdownOption(key=item, text=item) for item in categories],
            editable=True,
            enable_filter=True,
            enable_search=True,
            dense=True,
            text_size=14,
            border_radius=10,
            expand=True,
            on_select=on_category_select,
            on_text_change=on_category_text,
        )
        equation_field = ft.TextField(
            label="等式",
            hint_text="例如：E = m * v^2 / 2",
            border_radius=10,
            dense=True,
            text_size=14,
            text_style=ft.TextStyle(font_family=MONO, size=14),
            keyboard_type=ft.KeyboardType.URL,
            capitalization=ft.TextCapitalization.NONE,
        )
        note_field = ft.TextField(
            label="备注",
            hint_text="可选",
            border_radius=10,
            dense=True,
            text_size=14,
        )
        error_text = ft.Text("", size=12, color=ft.Colors.ERROR, visible=False)

        def save(_event) -> None:
            ok, message = self.controller.add_formula(
                {
                    "name": name_field.value or "",
                    "category": (
                        category_value["text"] or category_field.text or ""
                    ),
                    "equation": equation_field.value or "",
                    "note": note_field.value or "",
                }
            )
            if not ok:
                error_text.value = message
                error_text.visible = True
                self.page.update()
                return
            self.page.pop_dialog()
            self._reload_unit_dimensions()
            self._invalidate("formula", "unit")
            self._snack(message)
            self.page.update()

        def cancel(_event) -> None:
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            scrollable=True,
            title=ft.Text("新增公式", size=17),
            content=ft.Column(
                tight=True,
                spacing=8,
                controls=[
                    name_field,
                    ft.Row(controls=[category_field]),
                    equation_field,
                    note_field,
                    error_text,
                ],
            ),
            actions=[
                ft.TextButton(content="取消", on_click=cancel),
                ft.FilledButton(content="保存", on_click=save),
            ],
        )
        self.page.show_dialog(dialog)

    def _delete_formula(self, formula: Formula | None) -> None:
        if formula is None:
            self._snack("请先选择公式。")
            self.page.update()
            return

        def do_delete() -> None:
            ok, message = self.controller.delete_formula(formula)
            if not ok:
                self._snack(message)
                self.page.update()
                return
            if self._formula_selected is formula:
                self._formula_selected = None
            self._reload_unit_dimensions()
            self._invalidate("formula", "unit")
            self._snack(message)
            self.page.update()

        self._confirm("删除公式", f"确认删除公式「{formula.name}」？", do_delete, "删除")

    # ==================================================================
    # 单位页
    # ==================================================================
    def _build_unit_page(self) -> None:
        self._dim_dropdown = ft.Dropdown(
            dense=True,
            height=44,
            text_size=14,
            text_style=ft.TextStyle(size=14, weight=ft.FontWeight.NORMAL),
            border_radius=10,
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            expand=3,
            options=[],
            on_select=self._on_dimension_change,
        )
        self._unit_value_field = ft.TextField(
            value="1",
            width=78,
            height=44,
            dense=True,
            text_size=14,
            text_style=ft.TextStyle(font_family=MONO, size=14),
            text_align=ft.TextAlign.RIGHT,
            text_vertical_align=ft.VerticalAlignment.CENTER,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            border_radius=10,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=self._on_unit_value_change,
        )
        self._unit_dropdown = ft.Dropdown(
            dense=True,
            height=44,
            text_size=14,
            text_style=ft.TextStyle(size=14, weight=ft.FontWeight.NORMAL),
            border_radius=10,
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border=ft.InputBorder.NONE,
            content_padding=ft.Padding.symmetric(horizontal=10, vertical=10),
            expand=2,
            options=[],
            on_select=self._on_unit_change,
        )
        self._unit_list = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=0, tight=False)
        actions = ft.Row(
            spacing=6,
            controls=[
                self._action_button("插入", self._insert_selected_unit),
                self._action_button("复制", self._copy_selected_unit),
                self._action_button("新增", self._open_add_unit_dialog),
                self._action_button("删除", self._delete_selected_unit),
            ],
        )
        self._unit_page = ft.Column(
            expand=True,
            spacing=6,
            controls=[
                ft.Container(
                    padding=ft.Padding.only(left=8, right=8, top=8),
                    content=ft.Row(
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[self._dim_dropdown, self._unit_value_field, self._unit_dropdown],
                    ),
                ),
                ft.Container(padding=ft.Padding.symmetric(horizontal=8), expand=True, content=self._unit_list),
                ft.Container(
                    padding=ft.Padding.only(left=8, right=8, top=2, bottom=8),
                    content=actions,
                ),
            ],
        )
        self._reload_unit_dimensions(render=False)

    def _reload_unit_dimensions(self, *, render: bool = True) -> None:
        dims = self.controller.dimension_items()
        names = [name for _key, name in dims]
        keys = [key for key, _name in dims]
        if self._unit_dim not in keys:
            self._unit_dim = keys[0] if keys else ""
            self._unit_name = self.controller.default_unit(self._unit_dim)
            self._unit_sel = None
        self._dim_dropdown.options = [ft.DropdownOption(text=name) for name in names]
        self._dim_dropdown.value = self.controller.dimension_name(self._unit_dim)
        units = self.controller.units_for(self._unit_dim)
        if self._unit_name not in units:
            self._unit_name = self.controller.default_unit(self._unit_dim) or (units[0] if units else "")
            self._unit_sel = None
        self._unit_dropdown.options = [ft.DropdownOption(text=unit) for unit in units]
        self._unit_dropdown.value = self._unit_name
        if render:
            self._render_units()

    def _on_dimension_change(self, event) -> None:
        name = event.control.value
        self._unit_dim = self.controller.dimension_key(name)
        self._unit_name = self.controller.default_unit(self._unit_dim)
        self._unit_sel = None
        self._reload_unit_dimensions(render=False)
        self._render_units()
        self.page.update()

    def _on_unit_change(self, event) -> None:
        self._unit_name = event.control.value
        self._render_units()
        self.page.update()

    def _on_unit_value_change(self, _event) -> None:
        self._render_units()
        self.page.update(self._unit_list)

    def _render_units(self) -> None:
        rows = self.controller.unit_rows(
            self._unit_dim, self._unit_value_field.value or "1", self._unit_name
        )
        self._unit_rows = rows
        if self._unit_sel is not None:
            row_index, col_index = self._unit_sel
            if row_index >= len(rows) or col_index > 2:
                self._unit_sel = None
        controls: list[ft.Control] = []

        def header_cell(text: str, *, width=None, expand=None, align=None) -> ft.Control:
            return ft.Container(
                padding=ft.Padding.symmetric(horizontal=4, vertical=6),
                width=width,
                expand=expand,
                alignment=align,
                content=ft.Text(
                    text,
                    size=12,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                    text_align=ft.TextAlign.RIGHT if align == ft.Alignment.CENTER_RIGHT else None,
                ),
            )

        controls.append(
            ft.Row(
                spacing=4,
                controls=[
                    header_cell("单位", width=68),
                    header_cell("该数值", width=92, align=ft.Alignment.CENTER_RIGHT),
                    header_cell("换算关系", expand=True),
                ],
            )
        )
        controls.append(self._divider())
        if not rows:
            controls.append(
                ft.Container(
                    padding=ft.Padding.symmetric(vertical=24),
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text("暂无单位", size=13, color=ft.Colors.ON_SURFACE_VARIANT),
                )
            )
        for row_index, (unit, value_text, relation) in enumerate(rows):
            cells: list[ft.Control] = []
            for col_index in range(3):
                selected = self._unit_sel == (row_index, col_index)
                if col_index == 0:
                    cell = ft.Container(
                        width=68,
                        padding=ft.Padding.symmetric(horizontal=6, vertical=9),
                        border_radius=8,
                        alignment=ft.Alignment.CENTER_LEFT,
                        content=ft.Text(
                            unit,
                            size=13,
                            font_family=MONO,
                            color=ft.Colors.PRIMARY
                            if unit == self._unit_name
                            else ft.Colors.ON_SURFACE,
                        ),
                    )
                elif col_index == 1:
                    cell = ft.Container(
                        width=92,
                        padding=ft.Padding.symmetric(horizontal=6, vertical=9),
                        border_radius=8,
                        alignment=ft.Alignment.CENTER_RIGHT,
                        content=ft.Text(
                            value_text,
                            size=13,
                            font_family=MONO,
                            text_align=ft.TextAlign.RIGHT,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    )
                else:
                    cell = ft.Container(
                        expand=True,
                        padding=ft.Padding.symmetric(horizontal=6, vertical=9),
                        border_radius=8,
                        alignment=ft.Alignment.CENTER_LEFT,
                        content=ft.Text(
                            relation,
                            size=13,
                            max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    )
                cell.bgcolor = ft.Colors.SECONDARY_CONTAINER if selected else ft.Colors.TRANSPARENT
                cell.ink = True
                cell.on_click = lambda _event, r=row_index, c=col_index: self._select_unit_cell(r, c)
                cells.append(cell)
            controls.append(ft.Row(spacing=4, controls=cells))
        self._unit_list.controls = controls

    def _select_unit_cell(self, row: int, column: int) -> None:
        self._unit_sel = (row, column)
        self._render_units()
        self.page.update()

    def _selected_unit_symbol(self) -> str | None:
        if self._unit_sel is None:
            return None
        row, _col = self._unit_sel
        if row >= len(self._unit_rows):
            return None
        return self._unit_rows[row][0]

    def _selected_unit_cell_text(self) -> str:
        if self._unit_sel is None:
            if not self._unit_rows:
                return ""
            return self._unit_rows[0][0]
        row, col = self._unit_sel
        if row >= len(self._unit_rows):
            return ""
        unit, value_text, relation = self._unit_rows[row]
        return (unit, value_text, relation)[col]

    def _insert_selected_unit(self, _event=None) -> None:
        symbol = self._selected_unit_symbol() or self._unit_name
        if not symbol:
            return
        self._insert_at_cursor(symbol)
        self._reset_input_choices()
        self._snack(f"已插入单位 {symbol}。")
        self.page.update()

    def _copy_selected_unit(self, _event=None) -> None:
        text = self._selected_unit_cell_text()
        if text:
            self._copy(text)

    def _open_add_unit_dialog(self, _event=None) -> None:
        symbol_field = ft.TextField(
            label="单位",
            hint_text="例如：mm/s",
            border_radius=10,
            dense=True,
            text_size=14,
            text_style=ft.TextStyle(font_family=MONO, size=14),
            keyboard_type=ft.KeyboardType.URL,
            capitalization=ft.TextCapitalization.NONE,
        )
        dims = self.controller.dimension_items()
        default_name = self.controller.dimension_name(self._unit_dim) if self._unit_dim else (dims[0][1] if dims else "")
        dim_dropdown = ft.Dropdown(
            label="量纲",
            value=default_name,
            options=[ft.DropdownOption(text=name) for _key, name in dims],
            dense=True,
            text_size=14,
            text_style=ft.TextStyle(size=14, weight=ft.FontWeight.NORMAL),
            label_style=ft.TextStyle(size=14, weight=ft.FontWeight.NORMAL),
            border_radius=10,
        )
        factor_field = ft.TextField(
            value="1",
            label="换算系数",
            border_radius=10,
            dense=True,
            text_size=14,
            text_style=ft.TextStyle(font_family=MONO, size=14),
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        tip_text = ft.Text("", size=13)
        error_text = ft.Text("", size=12, color=ft.Colors.ERROR, visible=False)

        def update_tip(_event=None) -> None:
            key = self.controller.dimension_key(dim_dropdown.value or default_name)
            base = self.controller.default_unit(key)
            symbol = (symbol_field.value or "").strip() or "新单位"
            factor = (factor_field.value or "").strip() or "1"
            tip_text.value = f"1 {symbol} = {factor} {base}"

        def on_dropdown(_event) -> None:
            update_tip()
            self.page.update()

        symbol_field.on_change = lambda _event: (update_tip(), self.page.update())
        factor_field.on_change = lambda _event: (update_tip(), self.page.update())
        dim_dropdown.on_select = on_dropdown
        update_tip()

        def save(_event) -> None:
            key = self.controller.dimension_key(dim_dropdown.value or default_name)
            ok, message = self.controller.add_unit(
                {
                    "symbol": symbol_field.value or "",
                    "dimension": key,
                    "factor": factor_field.value or "",
                }
            )
            if not ok:
                error_text.value = message
                error_text.visible = True
                self.page.update()
                return
            self.page.pop_dialog()
            self._unit_sel = None
            self._reload_unit_dimensions(render=False)
            self._invalidate("unit")
            self._snack(message)
            self.page.update()

        def cancel(_event) -> None:
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            scrollable=True,
            title=ft.Text("新增单位", size=17),
            content=ft.Column(
                tight=True,
                spacing=8,
                controls=[symbol_field, dim_dropdown, factor_field, tip_text, error_text],
            ),
            actions=[
                ft.TextButton(content="取消", on_click=cancel),
                ft.FilledButton(content="保存", on_click=save),
            ],
        )
        self.page.show_dialog(dialog)

    def _delete_selected_unit(self, _event=None) -> None:
        symbol = self._selected_unit_symbol()
        if not symbol:
            self._snack("请先选择要删除的单位。")
            self.page.update()
            return
        allowed, message = self.controller.unit_delete_warning(symbol)
        if not allowed:
            if message.startswith("该量纲"):
                self._snack(message)
                self.page.update()
            else:
                self._confirm("无法删除", message, lambda: None)
            return

        def do_delete() -> None:
            ok, result_message = self.controller.delete_unit(symbol)
            if not ok:
                self._snack(result_message)
                self.page.update()
                return
            self._unit_sel = None
            self._reload_unit_dimensions(render=False)
            self._invalidate("unit")
            self._snack(result_message)
            self.page.update()

        self._confirm("删除单位", message, do_delete, "删除")

    # ==================================================================
    # 设置页（整屏视图）
    # ==================================================================
    def _page_header(self, title: str, on_back) -> ft.Control:
        return ft.Container(
            padding=ft.Padding.only(left=4, right=4, top=4, bottom=4),
            content=ft.Row(
                spacing=0,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.IconButton(
                        icon=ft.Icons.ARROW_BACK,
                        tooltip="返回",
                        on_click=on_back,
                    ),
                    ft.Text(
                        title,
                        size=18,
                        expand=True,
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Container(width=48),
                ],
            ),
        )

    def _info_text(self, name: str, value: str, *, link: bool = False) -> ft.Control:
        if link:
            # Text.on_tap 只在 selectable=True 时生效，这里用可点击容器包一层
            value_control: ft.Control = ft.Container(
                content=ft.Text(
                    value,
                    size=13,
                    color=ft.Colors.PRIMARY,
                    selectable=False,
                ),
                expand=True,
                padding=ft.Padding.symmetric(vertical=4),
                border_radius=6,
                ink=True,
                on_click=lambda _event, url=value: self._open_url(url),
            )
        else:
            value_control = ft.Container(
                content=ft.Text(value, size=13, color=ft.Colors.ON_SURFACE),
                expand=True,
            )
        return ft.Row(
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(name, size=13, color=ft.Colors.ON_SURFACE_VARIANT),
                value_control,
            ],
        )

    def _section_title(self, text: str) -> ft.Control:
        return ft.Text(text, size=13, color=ft.Colors.PRIMARY)

    def _build_settings_view(self) -> ft.View:
        self._update_hint = ft.Text(
            self._update_message,
            size=12,
            color=ft.Colors.ON_SURFACE_VARIANT,
            visible=bool(self._update_message),
        )
        self._update_progress_bar = ft.ProgressBar(
            value=0,
            bar_height=6,
            border_radius=3,
            color=ft.Colors.PRIMARY,
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            expand=True,
        )
        self._update_progress_text = ft.Text(
            "", size=12, color=ft.Colors.ON_SURFACE_VARIANT
        )
        self._update_cancel_text = ft.Text("取消下载", size=12)
        self._update_cancel_button = ft.OutlinedButton(
            content=self._update_cancel_text,
            height=32,
            visible=False,
            on_click=self._on_cancel_update_click,
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=8),
                padding=ft.Padding.symmetric(horizontal=10, vertical=0),
            ),
        )
        self._update_progress_box = ft.Container(
            visible=False,
            content=ft.Column(
                spacing=4,
                tight=True,
                controls=[
                    ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            self._update_progress_bar,
                            self._update_cancel_button,
                        ],
                    ),
                    self._update_progress_text,
                ],
            ),
        )
        auto_switch = ft.Switch(
            label="自动更新",
            value=bool(self.controller.setting("auto_update", True)),
            on_change=self._on_auto_update_change,
        )

        def check_update(_event) -> None:
            self.page.run_task(self._check_update_task, True)

        content_controls: list[ft.Control] = []
        for name, value in (
            ("问题反馈到", FEEDBACK_EMAIL),
            ("项目网址", PROJECT_URL),
            ("Github 项目", GITHUB_URL),
        ):
            if value:
                content_controls.append(
                    self._info_text(name + "：", value, link=value.startswith(("http://", "https://")))
                )
        if content_controls:
            content_controls.append(self._divider())

        content_controls.extend(
            [
                self._section_title("版本与更新"),
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"Physics Calculation 版本：{__version__}",
                            size=13,
                            expand=True,
                        ),
                        ft.FilledTonalButton(
                            content=ft.Text("检查更新", size=13),
                            height=38,
                            on_click=check_update,
                            style=ft.ButtonStyle(
                                shape=ft.RoundedRectangleBorder(radius=10),
                                padding=ft.Padding.symmetric(horizontal=12, vertical=0),
                            ),
                        ),
                    ],
                ),
                auto_switch,
                self._update_hint,
                self._update_progress_box,
                self._divider(),
                self._section_title("数据目录"),
                ft.Text(
                    str(storage.user_dir()),
                    size=12,
                    font_family=MONO,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                    selectable=True,
                ),
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.OutlinedButton(
                            content=ft.Text("重新加载", size=13),
                            height=40,
                            expand=True,
                            on_click=self._on_reload_data,
                            style=ft.ButtonStyle(
                                shape=ft.RoundedRectangleBorder(radius=10),
                                padding=ft.Padding.symmetric(horizontal=6, vertical=0),
                            ),
                        ),
                        ft.OutlinedButton(
                            content=ft.Text("恢复默认数据", size=13),
                            height=40,
                            expand=True,
                            on_click=self._on_reset_data,
                            style=ft.ButtonStyle(
                                shape=ft.RoundedRectangleBorder(radius=10),
                                padding=ft.Padding.symmetric(horizontal=6, vertical=0),
                            ),
                        ),
                    ],
                ),
                self._divider(),
                self._section_title("编辑数据"),
            ]
        )
        for key in ("formulas", "units", "variables", "elements"):
            filename = storage.FILES[key]
            content_controls.append(
                ft.Row(
                    controls=[
                        ft.OutlinedButton(
                            content=ft.Text(f"编辑 {filename}", size=13),
                            height=42,
                            expand=True,
                            on_click=lambda _event, name=key: self._navigate(f"/edit/{name}"),
                            style=ft.ButtonStyle(
                                shape=ft.RoundedRectangleBorder(radius=10),
                                padding=ft.Padding.symmetric(horizontal=10, vertical=0),
                            ),
                        )
                    ]
                )
            )
        if CREDITS:
            content_controls.extend([self._divider(), self._info_text("Code by", CREDITS)])
        content_controls.append(ft.Container(height=16))
        view = ft.View(
            route="/settings",
            padding=0,
            spacing=0,
            bgcolor=ft.Colors.SURFACE,
            controls=[
                ft.SafeArea(
                    expand=True,
                    avoid_intrusions_top=True,
                    avoid_intrusions_bottom=True,
                    avoid_intrusions_left=False,
                    avoid_intrusions_right=False,
                    content=ft.Column(
                        expand=True,
                        spacing=0,
                        controls=[
                            self._page_header("设置", self._go_back),
                            self._divider(),
                            ft.Container(
                                expand=True,
                                padding=ft.Padding.symmetric(horizontal=16, vertical=12),
                                content=ft.Column(
                                    expand=True,
                                    scroll=ft.ScrollMode.AUTO,
                                    spacing=10,
                                    controls=content_controls,
                                ),
                            ),
                        ],
                    ),
                )
            ],
        )
        # 后台下载期间进入设置页时直接恢复进度显示
        self._sync_update_progress(update_page=False)
        return view

    def _on_auto_update_change(self, event) -> None:
        self.controller.set_setting("auto_update", bool(event.control.value))

    # ==================================================================
    # 在线更新
    # ==================================================================
    async def _auto_check_update_task(self) -> None:
        await asyncio.sleep(1.5)
        await self._check_update_task(False)

    def _set_update_message(self, text: str) -> None:
        self._update_message = text
        if self._update_hint is not None:
            self._update_hint.value = text
            self._update_hint.visible = bool(text)
        try:
            self.page.update()
        except Exception:  # noqa: BLE001
            pass

    def _sync_update_progress(self, *, update_page: bool = True) -> None:
        """把下载进度同步到设置页：只有正在下载时才显示进度条和取消按钮。"""
        if self._update_progress_box is None:
            return
        active = self._update_busy
        self._update_progress_box.visible = active
        cancel_button = self._update_cancel_button
        cancel_text = self._update_cancel_text
        if not active:
            if cancel_button is not None:
                cancel_button.visible = False
                cancel_button.disabled = False
            if cancel_text is not None:
                cancel_text.value = "取消下载"
            if update_page:
                self.page.update()
            return
        if cancel_button is not None:
            cancel_button.visible = True
            cancel_button.disabled = self._update_cancelling
        if cancel_text is not None:
            cancel_text.value = "取消中…" if self._update_cancelling else "取消下载"
        bar = self._update_progress_bar
        text = self._update_progress_text
        if bar is None or text is None:
            if update_page:
                self.page.update()
            return
        if self._dl_total > 0:
            percent = max(0, min(100, int(self._dl_done * 100 / self._dl_total)))
            bar.value = percent / 100
            text.value = (
                f"已下载 {self._dl_done / 1048576:.1f} MB / 共 "
                f"{self._dl_total / 1048576:.1f} MB（{percent}%）"
            )
        else:
            bar.value = None  # 还在探测下载源：不确定进度动画
            text.value = (
                "正在取消下载…" if self._update_cancelling else "正在连接下载源…"
            )
        if update_page:
            self.page.update()

    def _on_cancel_update_click(self, _event=None) -> None:
        """取消手机端当前下载：后台线程检测到后停止并清理临时文件。"""
        cancel = self._update_cancel
        if not self._update_busy or cancel is None or cancel.is_set():
            return
        cancel.set()
        self._update_cancelling = True
        self._update_message = "正在取消下载…"
        if self._update_hint is not None:
            self._update_hint.value = self._update_message
            self._update_hint.visible = True
        self._sync_update_progress()

    def _show_update_available_dialog(self, update: ReleaseInfo) -> None:
        notes = update.notes.strip() or (
            "下载会在后台进行，可在设置页查看进度，期间可以继续计算。"
        )

        def start_download(_event) -> None:
            self.page.pop_dialog()
            self.page.run_task(self._download_update_task, update)

        def later(_event) -> None:
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(f"发现新版本 {update.version}", size=17),
            content=ft.Column(
                tight=True,
                spacing=8,
                controls=[
                    ft.Text(
                        f"当前版本 {__version__}，是否现在下载更新？", size=14
                    ),
                    ft.Container(
                        height=200,
                        content=ft.Column(
                            scroll=ft.ScrollMode.AUTO,
                            controls=[
                                ft.Markdown(
                                    notes,
                                    selectable=True,
                                    extension_set=ft.MarkdownExtensionSet.GITHUB_FLAVORED,
                                )
                            ],
                        ),
                    ),
                ],
            ),
            actions=[
                ft.TextButton(content="稍后", on_click=later),
                ft.FilledButton(content="下载更新", on_click=start_download),
            ],
        )
        self.page.show_dialog(dialog)

    async def _check_update_task(self, manual: bool) -> None:
        if self._update_busy:
            return
        if manual:
            self._set_update_message("正在检查更新…")
        try:
            update, _latest = await asyncio.to_thread(
                updater.check_latest_release, __version__
            )
        except UpdateError as exc:
            if manual:
                self._set_update_message(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            if manual:
                self._set_update_message(f"检查更新失败：{exc}")
            return
        if update is None:
            if manual:
                self._set_update_message(f"当前版本 {__version__} 已是最新版本。")
            return
        self._pending_update = update
        self._set_update_message(f"发现新版本 {update.version}")
        self._show_update_available_dialog(update)

    def _update_dest_dir(self) -> Path:
        for key in ("FLET_APP_STORAGE_CACHE", "FLET_APP_STORAGE_DATA"):
            value = os.environ.get(key)
            if value:
                return Path(value) / "updates"
        return Path(tempfile.gettempdir()) / "PhysicsCalculation" / "updates"

    def _platform_for_asset(self) -> str:
        try:
            if self.page.platform == ft.PagePlatform.ANDROID:
                return "android"
        except Exception:  # noqa: BLE001
            pass
        return updater.current_platform()

    async def _download_update_task(self, update: ReleaseInfo) -> None:
        if self._update_busy:
            return
        asset = update.asset_for(self._platform_for_asset())
        if asset is None:
            self._set_update_message("当前平台没有可用的安装包。")
            return
        dest = self._update_dest_dir() / asset.name
        existing = updater.find_existing_installer(
            dest.parent, asset.name, int(asset.size or 0)
        )
        if existing is not None:
            # 更新缓存目录里已有同名且完整的安装包：不再重复下载，直接进入安装确认
            self._downloaded_update = str(existing)
            self._dl_done = self._dl_total = int(asset.size or 0)
            if not self._dl_total:
                try:
                    self._dl_done = self._dl_total = existing.stat().st_size
                except OSError:
                    self._dl_done = self._dl_total = 0
            self._dl_version = update.version
            self._set_update_message(f"已找到已下载的新版本 {update.version}，直接安装。")
            self._sync_update_progress()
            self._show_install_dialog(update, reused=True)
            return
        self._update_busy = True
        self._update_cancelling = False
        cancel = threading.Event()
        self._update_cancel = cancel
        self._downloaded_update = None
        self._dl_done = 0
        self._dl_total = asset.size or 0
        self._dl_version = update.version
        self._set_update_message(f"正在下载新版本 {update.version}…")
        self._sync_update_progress()

        state = {"done": 0, "total": asset.size or 0}
        result: dict[str, object] = {}

        def on_progress(done: int, total: int) -> None:
            state["done"] = done
            state["total"] = total

        def work() -> None:
            try:
                result["path"] = updater.download_file(
                    asset.url,
                    dest,
                    progress=on_progress,
                    threads=16,
                    cancel=cancel,
                )
            except UpdateError as exc:
                result["error"] = str(exc)
            except Exception as exc:  # noqa: BLE001
                result["error"] = f"下载失败：{exc}"

        thread = threading.Thread(target=work, name="mobile-update-dl", daemon=True)
        thread.start()
        while thread.is_alive():
            self._dl_done = int(state["done"])
            self._dl_total = int(state["total"] or self._dl_total)
            if not self._update_cancelling:
                if self._dl_total > 0:
                    # 顶部只写「正在下载新版本 X…」，百分比与 MB 数在下方进度文字里
                    self._update_message = f"正在下载新版本 {update.version}…"
                    if self._update_hint is not None:
                        self._update_hint.value = self._update_message
                        self._update_hint.visible = True
            self._sync_update_progress()
            await asyncio.sleep(0.2)
        thread.join()

        self._update_busy = False
        self._update_cancel = None
        self._update_cancelling = False
        error = result.get("error")
        cancelled = cancel.is_set() or str(error or "") == "已取消下载"
        if cancelled:
            self._downloaded_update = None
            self._dl_done = self._dl_total = 0
            self._set_update_message("已取消下载更新。")
            self._sync_update_progress()
            return
        if error or not result.get("path"):
            self._set_update_message(str(error or "下载失败"))
            self._sync_update_progress()
            self._snack(str(error or "下载失败"))
            return
        self._downloaded_update = str(result["path"])
        self._dl_done = self._dl_total or self._dl_done
        self._set_update_message(f"新版本 {update.version} 已下载完成。")
        self._sync_update_progress()
        self._show_install_dialog(update)

    def _show_install_dialog(self, update: ReleaseInfo, *, reused: bool = False) -> None:
        """下载完成或复用已有安装包后询问是否立即安装。"""
        def install(_event) -> None:
            self.page.pop_dialog()
            self.page.run_task(self._install_downloaded_task)

        def later(_event) -> None:
            self.page.pop_dialog()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("安装包已存在" if reused else "下载完成", size=17),
            content=ft.Text(
                (
                    f"新版本 {update.version} 的安装包已下载过，无需重复下载。是否现在安装？"
                    if reused
                    else f"新版本 {update.version} 已下载完成，是否现在安装？"
                ),
                size=14,
            ),
            actions=[
                ft.TextButton(content="稍后", on_click=later),
                ft.FilledButton(content="立即安装", on_click=install),
            ],
        )
        self.page.show_dialog(dialog)

    async def _install_downloaded_task(self) -> None:
        path = self._downloaded_update
        if not path:
            return
        platform = self._platform_for_asset()
        file_path = Path(path)
        if platform == "android":
            ok = await self._launch_apk_android(file_path)
            if not ok:
                # 无法直接拉起安装器时，用系统分享面板把安装包交给「软件包安装程序」
                await self._share_apk(file_path)
            return
        if platform == "windows":
            try:
                os.startfile(str(file_path))  # type: ignore[attr-defined]
                return
            except OSError as exc:
                self._snack(f"无法启动安装程序：{exc}")
                return
        try:
            await self._launcher.launch_url(file_path.as_uri())
        except Exception as exc:  # noqa: BLE001
            self._snack(f"无法启动安装程序：{exc}")

    async def _launch_apk_android(self, path: Path) -> bool:
        """尝试直接拉起 Android 安装器；失败返回 False 走分享兜底。"""
        try:
            from jnius import autoclass  # type: ignore[import-not-found]

            Intent = autoclass("android.content.Intent")
            FileProvider = autoclass("androidx.core.content.FileProvider")
            File = autoclass("java.io.File")
            ActivityThread = autoclass("android.app.ActivityThread")
            context = ActivityThread.currentActivityThread().getApplication()
            if context is None:
                return False
            apk = File(str(path))
            uri = FileProvider.getUriForFile(
                context, context.getPackageName() + ".fileprovider", apk
            )
            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(uri, "application/vnd.android.package-archive")
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
            return True
        except Exception:  # noqa: BLE001
            pass
        # 再试系统 URL 启动器（部分 Android 版本 / Flet 版本可直接处理 file://）
        try:
            await self._launcher.launch_url(
                path.as_uri(), mode=ft.LaunchMode.EXTERNAL_APPLICATION
            )
        except Exception:  # noqa: BLE001
            return False
        return True

    async def _share_apk(self, path: Path) -> None:
        try:
            if self._share is None:
                self._share = ft.Share()
                self.page.services.append(self._share)
            await self._share.share_files(
                [ft.ShareFile(path=str(path))],
                title="安装 Physics Calculation",
            )
        except Exception as exc:  # noqa: BLE001
            self._snack(f"请手动打开安装包：{path}（{exc}）")

    def _on_reload_data(self, _event) -> None:
        ok, message = self.controller.reload_data()
        if not ok:
            self._snack(f"数据有误：{message}")
            self.page.update()
            return
        self._after_data_changed()
        self._snack(message)
        self.page.update()

    def _on_reset_data(self, _event) -> None:
        def do_reset() -> None:
            ok, message = self.controller.reset_data()
            if not ok:
                self._snack(f"恢复失败：{message}")
                self.page.update()
                return
            self._after_data_changed()
            self._snack(message)
            self.page.update()

        self._confirm(
            "恢复默认数据",
            "恢复默认数据？界面修改将丢失。",
            do_reset,
            "覆盖",
        )

    def _after_data_changed(self) -> None:
        self._formula_selected = None
        self._reload_unit_dimensions(render=False)
        self._render_formulas()
        self._render_units()
        self._render_assign()
        self._tab_dirty.clear()
        self._render_history()

    # ==================================================================
    # 更多功能（整屏视图）与化学方程式计算
    # ==================================================================
    def _build_more_view(self) -> ft.View:
        """「更多」入口：独立的整屏功能列表页，与主界面不共用布局。"""
        return ft.View(
            route="/more",
            padding=0,
            spacing=0,
            bgcolor=ft.Colors.SURFACE,
            controls=[
                ft.SafeArea(
                    expand=True,
                    avoid_intrusions_top=True,
                    avoid_intrusions_bottom=True,
                    avoid_intrusions_left=False,
                    avoid_intrusions_right=False,
                    content=ft.Column(
                        expand=True,
                        spacing=0,
                        controls=[
                            self._page_header("更多功能", self._go_back),
                            self._divider(),
                            ft.Container(
                                expand=True,
                                padding=ft.Padding.symmetric(horizontal=8, vertical=8),
                                content=ft.Column(
                                    expand=True,
                                    scroll=ft.ScrollMode.AUTO,
                                    spacing=4,
                                    controls=[
                                        ft.ListTile(
                                            leading=ft.Icon(ft.Icons.SCIENCE),
                                            title=ft.Text("化学方程式计算", size=15),
                                            subtitle=ft.Text(
                                                "方程式配平、相对分子质量与质量计算",
                                                size=12,
                                                color=ft.Colors.ON_SURFACE_VARIANT,
                                            ),
                                            trailing=ft.Icon(ft.Icons.CHEVRON_RIGHT),
                                            on_click=lambda _event: self._navigate(
                                                "/chemistry"
                                            ),
                                        ),
                                    ],
                                ),
                            ),
                        ],
                    ),
                )
            ],
        )

    @staticmethod
    def _chem_mr_text(formula: str) -> str:
        text = (formula or "").strip()
        if not text:
            return ""
        try:
            return f"相对分子质量：{format_exact(formula_mass(text))}"
        except (ChemistryError, storage.DataError):
            return ""

    @staticmethod
    def _chem_value_text(item: dict[str, str]) -> str:
        return f"{item.get('decimal', '')} {item.get('unit', '')}".strip()

    @classmethod
    def _chem_result_text(cls, item: dict[str, str]) -> str:
        value = cls._chem_value_text(item)
        label = (item.get("label") or "").strip()
        return f"{label}={value}" if label else value

    @classmethod
    def _chem_steps_text(cls, item: dict[str, str]) -> str:
        label = (item.get("label") or "").strip()
        steps = (item.get("steps") or "").strip()
        value = cls._chem_value_text(item)
        if steps:
            return f"{label} = {steps} = {value}".strip()
        return cls._chem_result_text(item)

    def _open_chem_result_menu(self, item: dict[str, str]) -> None:
        """长按化学方程式质量结果：复制数值、复制结果或复制完整计算过程。"""
        value = self._chem_value_text(item)
        result = self._chem_result_text(item)
        steps = self._chem_steps_text(item)
        label = (item.get("label") or "").strip()
        items: list[tuple[str, object, object]] = [
            ("复制数值", ft.Icons.CONTENT_COPY, lambda: self._copy(value)),
            (f"复制「{result}」", ft.Icons.CONTENT_COPY, lambda: self._copy(result)),
        ]
        if steps and steps != result:
            items.append(("复制计算过程", ft.Icons.COPY_ALL, lambda: self._copy(steps)))
        self._show_sheet(f"{label} = {value}" if label else value, items)

    def _build_chemistry_view(self) -> ft.View:
        """化学方程式计算整屏页：上方配平，下方质量计算（固定两行）。"""
        page = self.page

        def card(title: str, controls: list[ft.Control]) -> ft.Control:
            return ft.Container(
                bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
                border_radius=12,
                padding=12,
                content=ft.Column(
                    tight=True,
                    spacing=8,
                    controls=[
                        ft.Text(title, size=14, color=ft.Colors.PRIMARY),
                        *controls,
                    ],
                ),
            )

        arrow_ref = ft.Text("→", size=18, color=ft.Colors.ON_SURFACE)
        balance_msg = ft.Text(
            "",
            size=13,
            color=ft.Colors.ERROR,
            selectable=True,
            visible=False,
        )
        equation_ref = ft.Text("", size=14, color=ft.Colors.ON_SURFACE, selectable=True, visible=False)
        mass_msg = ft.Text(
            "",
            size=13,
            color=ft.Colors.ERROR,
            selectable=True,
            visible=False,
        )
        compounds_host = ft.Column(tight=True, spacing=10)
        result_host = ft.Column(tight=True, spacing=0, visible=False)

        def render_result() -> None:
            """质量计算结果：表头 + 一行（小数、分数、单位、过程），不回填输入框。"""
            item = self._chem_result
            if not item:
                result_host.controls = []
                result_host.visible = False
                return

            def head(
                text: str, flex: int, align=ft.TextAlign.LEFT
            ) -> ft.Control:
                return ft.Container(
                    expand=flex,
                    padding=ft.Padding.symmetric(horizontal=4, vertical=5),
                    alignment=ft.Alignment.CENTER_RIGHT
                    if align == ft.TextAlign.RIGHT
                    else ft.Alignment.CENTER_LEFT,
                    content=ft.Text(
                        text,
                        size=12,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                        text_align=align,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                )

            def cell(
                text: str,
                *,
                flex: int,
                align=ft.TextAlign.LEFT,
                color=None,
                mono: bool = False,
                size: int = 13,
            ) -> ft.Control:
                return ft.Container(
                    expand=flex,
                    padding=ft.Padding.symmetric(horizontal=4, vertical=7),
                    alignment=ft.Alignment.CENTER_RIGHT
                    if align == ft.TextAlign.RIGHT
                    else ft.Alignment.CENTER_LEFT,
                    content=ft.Text(
                        text,
                        size=size,
                        color=color,
                        font_family=MONO if mono else None,
                        text_align=align,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                )

            result_host.controls = [
                ft.Row(
                    spacing=0,
                    controls=[
                        head("量", 4),
                        head("数值", 3, ft.TextAlign.RIGHT),
                        head("分数", 2, ft.TextAlign.RIGHT),
                        head("单位", 2),
                        head("过程", 5),
                    ],
                ),
                self._divider(),
                ft.Container(
                    border_radius=6,
                    ink=True,
                    on_long_press=lambda _event, data=dict(item): self._open_chem_result_menu(data),
                    content=ft.Row(
                        spacing=0,
                        controls=[
                            cell(item["label"], flex=4, color=ft.Colors.PRIMARY),
                            cell(
                                item["decimal"],
                                flex=3,
                                align=ft.TextAlign.RIGHT,
                                mono=True,
                            ),
                            cell(
                                item["fraction"],
                                flex=2,
                                align=ft.TextAlign.RIGHT,
                                mono=True,
                            ),
                            cell(item["unit"], flex=2),
                            cell(item["steps"], flex=5, size=12),
                        ],
                    ),
                ),
                self._divider(),
            ]
            result_host.visible = True

        def refresh_messages() -> None:
            has_balance_error = bool(self._chem_balance_msg) and self._chem_balance_error
            balance_msg.value = self._chem_balance_msg
            balance_msg.visible = has_balance_error
            arrow_ref.value = "=" if self._chem_balanced is not None else "→"
            if self._chem_balanced is not None:
                equation_ref.value = self._chem_balanced.text()
                equation_ref.visible = True
            else:
                equation_ref.value = ""
                equation_ref.visible = False
            mass_msg.value = self._chem_mass_msg
            mass_msg.visible = bool(self._chem_mass_msg)
            mass_msg.color = (
                ft.Colors.ERROR if self._chem_mass_error else ft.Colors.PRIMARY
            )

        def render_compounds() -> None:
            species = (
                self._chem_balanced.species()
                if self._chem_balanced is not None
                else []
            )
            options = [
                ft.DropdownOption(key=item, text=pretty_formula(item))
                for item in species
            ]
            rows: list[ft.Control] = []
            for index, item in enumerate(self._chem_compounds):
                mr_value = self._chem_mr_text(item["formula"])
                mr_text = ft.Text(
                    mr_value,
                    size=12,
                    color=ft.Colors.ON_SURFACE,
                    visible=bool(mr_value),
                )

                def update_formula(idx, label, value) -> None:
                    value = (value or "").strip()
                    self._chem_compounds[idx]["formula"] = value
                    mr = self._chem_mr_text(value)
                    label.value = mr
                    label.visible = bool(mr)
                    if self._chem_result is not None:
                        self._chem_result = None
                        render_result()
                        page.update()
                    else:
                        page.update(label)

                def on_formula_select(event, idx=index, label=mr_text) -> None:
                    update_formula(idx, label, event.control.value)

                def on_formula_text(event, idx=index, label=mr_text) -> None:
                    value = getattr(event.control, "text", "") or getattr(
                        event.control, "value", ""
                    )
                    update_formula(idx, label, value)

                def on_mass(event, idx=index) -> None:
                    self._chem_compounds[idx]["mass"] = (
                        event.control.value or ""
                    ).strip()
                    if self._chem_result is not None:
                        self._chem_result = None
                        render_result()
                        page.update()

                rows.append(
                    ft.Column(
                        tight=True,
                        spacing=6,
                        controls=[
                            mr_text,
                            ft.Row(
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Dropdown(
                                        label="化学式",
                                        value=item["formula"],
                                        text=pretty_formula(item["formula"]),
                                        options=options,
                                        editable=True,
                                        enable_filter=True,
                                        enable_search=True,
                                        dense=True,
                                        height=48,
                                        text_size=14,
                                        border_radius=10,
                                        expand=True,
                                        on_select=on_formula_select,
                                        on_text_change=on_formula_text,
                                    ),
                                    ft.TextField(
                                        label="质量",
                                        value=item["mass"],
                                        dense=True,
                                        height=48,
                                        text_size=14,
                                        border_radius=10,
                                        expand=True,
                                        on_change=on_mass,
                                    ),
                                ],
                            ),
                        ],
                    )
                )
            compounds_host.controls = rows

        def on_reactants(event) -> None:
            self._chem_reactants = (event.control.value or "").strip()
            self._chem_balance_msg = ""
            self._chem_balance_error = False
            if self._chem_balanced is not None:
                self._chem_balanced = None
            self._chem_result = None
            refresh_messages()
            render_result()
            page.update()

        def on_products(event) -> None:
            self._chem_products = (event.control.value or "").strip()
            self._chem_balance_msg = ""
            self._chem_balance_error = False
            if self._chem_balanced is not None:
                self._chem_balanced = None
            self._chem_result = None
            refresh_messages()
            render_result()
            page.update()

        def on_balance(_event) -> None:
            try:
                equation = balance_equation(self._chem_reactants, self._chem_products)
            except (ChemistryError, storage.DataError) as exc:
                self._chem_balanced = None
                self._chem_balance_msg = str(exc)
                self._chem_balance_error = True
            else:
                self._chem_balanced = equation
                self._chem_balance_msg = ""
                self._chem_balance_error = False
            self._chem_result = None
            render_compounds()
            refresh_messages()
            render_result()
            page.update()

        def on_calculate(_event) -> None:
            first, second = self._chem_compounds[0], self._chem_compounds[1]
            try:
                result = calculate_mass(
                    first["formula"],
                    first["mass"],
                    second["formula"],
                    second["mass"],
                    self._chem_balanced,
                )
            except (ChemistryError, storage.DataError) as exc:
                self._chem_result = None
                self._chem_mass_msg = str(exc)
                self._chem_mass_error = True
            else:
                self._chem_result = {
                    "label": f"m({pretty_formula(result.unknown_formula)})",
                    "decimal": result.decimal_text(),
                    "fraction": result.exact_fraction_text(),
                    "unit": result.unit,
                    "steps": result.expression_text(),
                }
                self._chem_mass_msg = ""
                self._chem_mass_error = False
            refresh_messages()
            render_result()
            page.update()

        render_compounds()
        refresh_messages()
        render_result()

        balance_card = card(
            "方程式配平",
            [
                ft.Row(
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.TextField(
                            value=self._chem_reactants,
                            hint_text="反应物",
                            dense=True,
                            text_size=14,
                            border_radius=10,
                            expand=True,
                            on_change=on_reactants,
                        ),
                        arrow_ref,
                        ft.TextField(
                            value=self._chem_products,
                            hint_text="生成物",
                            dense=True,
                            text_size=14,
                            border_radius=10,
                            expand=True,
                            on_change=on_products,
                        ),
                    ],
                ),
                ft.Row(
                    controls=[
                        ft.FilledButton(
                            content=ft.Text("配平", size=14),
                            height=44,
                            expand=True,
                            on_click=on_balance,
                        )
                    ]
                ),
                balance_msg,
            ],
        )
        mass_card = card(
            "质量计算",
            [
                equation_ref,
                compounds_host,
                ft.Row(
                    controls=[
                        ft.FilledButton(
                            content=ft.Text("计算", size=14),
                            height=44,
                            expand=True,
                            on_click=on_calculate,
                        )
                    ]
                ),
                result_host,
                mass_msg,
            ],
        )
        return ft.View(
            route="/chemistry",
            padding=0,
            spacing=0,
            bgcolor=ft.Colors.SURFACE,
            controls=[
                ft.SafeArea(
                    expand=True,
                    avoid_intrusions_top=True,
                    avoid_intrusions_bottom=True,
                    avoid_intrusions_left=False,
                    avoid_intrusions_right=False,
                    content=ft.Column(
                        expand=True,
                        spacing=0,
                        controls=[
                            self._page_header("化学方程式计算", self._go_back),
                            self._divider(),
                            ft.Container(
                                expand=True,
                                padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                                content=ft.Column(
                                    expand=True,
                                    scroll=ft.ScrollMode.AUTO,
                                    spacing=12,
                                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                                    controls=[balance_card, mass_card],
                                ),
                            ),
                        ],
                    ),
                )
            ],
        )

    # ==================================================================
    # JSON 编辑页（整屏视图）
    # ==================================================================
    def _build_editor_view(self, name: str) -> ft.View:
        self._editor_name = name
        filename = storage.FILES.get(name, name)
        content, error = self.controller.json_text(name)
        self._editor_field = ft.TextField(
            value=content or "",
            multiline=True,
            min_lines=12,
            max_lines=None,
            expand=True,
            text_style=ft.TextStyle(font_family=MONO, size=13, color=ft.Colors.ON_SURFACE),
            border=ft.InputBorder.NONE,
            filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_LOW,
            border_radius=10,
            content_padding=ft.Padding.all(12),
            capitalization=ft.TextCapitalization.NONE,
            keyboard_type=ft.KeyboardType.MULTILINE,
            on_change=self._on_editor_change,
        )
        self._editor_message = ft.Text(
            error or "",
            size=12,
            color=ft.Colors.ERROR if error else ft.Colors.ON_SURFACE_VARIANT,
            visible=bool(error),
        )

        def save(_event) -> None:
            if self._editor_field is None or self._editor_message is None or self._editor_name is None:
                return
            ok, message = self.controller.save_json_text(
                self._editor_name, self._editor_field.value or ""
            )
            self._editor_message.value = message
            self._editor_message.color = ft.Colors.PRIMARY if ok else ft.Colors.ERROR
            self._editor_message.visible = True
            if ok:
                self._after_data_changed()
            self.page.update()
            # 保存结果只显示在按钮左侧的提示文字里，成功不再弹飘出的 SnackBar

        return ft.View(
            route=f"/edit/{name}",
            padding=0,
            spacing=0,
            bgcolor=ft.Colors.SURFACE,
            controls=[
                ft.SafeArea(
                    expand=True,
                    avoid_intrusions_top=True,
                    avoid_intrusions_bottom=True,
                    avoid_intrusions_left=False,
                    avoid_intrusions_right=False,
                    content=ft.Column(
                        expand=True,
                        spacing=0,
                        controls=[
                            self._page_header(f"编辑 {filename}", self._go_back),
                            self._divider(),
                            ft.Container(
                                expand=True,
                                padding=ft.Padding.only(left=8, right=8, top=8),
                                content=self._editor_field,
                            ),
                            ft.Container(
                                padding=ft.Padding.only(left=12, right=8, top=6, bottom=8),
                                content=ft.Row(
                                    spacing=8,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        # 占满剩余宽度，保证「保存」按钮始终贴在右端
                                        # （消息为空/隐藏时也不跑回左边）
                                        ft.Container(
                                            expand=True,
                                            content=self._editor_message,
                                        ),
                                        ft.FilledButton(
                                            content=ft.Text("保存", size=14),
                                            height=44,
                                            on_click=save,
                                        ),
                                    ],
                                ),
                            ),
                        ],
                    ),
                )
            ],
        )

    def _on_editor_change(self, _event) -> None:
        if self._editor_message is not None and self._editor_message.visible:
            self._editor_message.visible = False

    # ==================================================================
    # 语法说明页（整屏视图）
    # ==================================================================
    def _build_help_view(self) -> ft.View:
        return ft.View(
            route="/help",
            padding=0,
            spacing=0,
            bgcolor=ft.Colors.SURFACE,
            controls=[
                ft.SafeArea(
                    expand=True,
                    avoid_intrusions_top=True,
                    avoid_intrusions_bottom=True,
                    avoid_intrusions_left=False,
                    avoid_intrusions_right=False,
                    content=ft.Column(
                        expand=True,
                        spacing=0,
                        controls=[
                            self._page_header("语法说明", self._go_back),
                            self._divider(),
                            ft.Container(
                                expand=True,
                                padding=ft.Padding.symmetric(horizontal=16, vertical=8),
                                content=ft.Column(
                                    expand=True,
                                    scroll=ft.ScrollMode.AUTO,
                                    controls=[
                                        ft.Markdown(
                                            value=HELP_MARKDOWN,
                                            selectable=False,
                                            extension_set=ft.MarkdownExtensionSet.GITHUB_FLAVORED,
                                        ),
                                        ft.Container(height=12),
                                    ],
                                ),
                            ),
                            ft.Container(
                                padding=ft.Padding.only(left=16, right=16, top=6, bottom=10),
                                content=ft.Row(
                                    controls=[
                                        ft.FilledButton(
                                            content=ft.Text("知道了", size=14),
                                            height=46,
                                            expand=True,
                                            on_click=self._go_back,
                                        )
                                    ]
                                ),
                            ),
                        ],
                    ),
                )
            ],
        )


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def main(page: ft.Page | None = None) -> None:
    """``flet run`` / ``python run_mobile.py`` / Android 打包共用的入口。"""
    configure_data_dir()

    def _start(target: ft.Page) -> None:
        MobileApp(target).start()

    if page is None:
        ft.run(_start)
    else:
        _start(page)


if __name__ == "__main__":
    main()
