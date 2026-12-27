"""手机端（Flet）业务层测试：``python -m tests.test_mobile``

只依赖 ``physics_calc.mobile.controller`` / ``history``（纯 Python，不导入 flet），
覆盖计算与历史兼容、歧义选择、变量常量、公式/单位表、JSON 编辑校验。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

os.environ.setdefault("PHYSICS_CALC_DATA", tempfile.mkdtemp(prefix="physcalc-mobile-test-"))

from physics_calc.core import storage  # noqa: E402
from physics_calc.mobile.controller import (  # noqa: E402
    MobileController,
    normalize_variable_name,
    result_text,
)
from physics_calc.mobile.history import HistoryEntry, HistoryLog  # noqa: E402

CHECKS = 0


def check(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(message)


def test_normalize_name() -> None:
    check(normalize_variable_name(" X ") == "x", "字母统一小写并去空格")
    check(normalize_variable_name("xy") is None, "两个字母不合法")
    check(normalize_variable_name("") is None, "空名不合法")


def test_submit_and_history() -> None:
    controller = MobileController()
    controller.history.clear()
    controller.reset_data()

    result = controller.submit("U=6V,R=4Ω")
    check(not result.error, "正常算式不报错")
    check(result.history_changed, "成功计算写入历史")
    rows = {row.symbol: row for row in result.outcome.rows}
    check("I" in rows and result_text(rows["I"]) == "I=1.5 A", "推出 I=1.5 A")
    check("P" in rows and result_text(rows["P"]) == "P=9 W", "推出 P=9 W")
    check(result.status == "I = 1.5 A、P = 9 W", f"状态摘要：{result.status}")
    check(controller.history.entries[0].text == "U=6V,R=4Ω", "历史记录原文")

    # 历史文件与桌面端字段一致：value 是分数字符串，choices/picks 等都在
    raw = json.loads((storage.user_dir() / "history.json").read_text(encoding="utf-8"))
    entry = raw[0]
    check(entry["text"] == "U=6V,R=4Ω" and entry["ok"] is True, "历史条目字段")
    outcome = entry["outcome"]
    for key in ("kind", "rows", "notes", "warnings", "error", "env", "choices", "picks"):
        check(key in outcome, f"结果快照包含 {key}")
    check(any(row["value"] == "3/2" for row in outcome["rows"]), "分数原样存成字符串 3/2")

    # 重新加载后仍能显示历史快照（不重算）
    reloaded = MobileController()
    check(reloaded.history.entries[0].text == "U=6V,R=4Ω", "重新加载历史")
    snapshot = reloaded.show_history_entry(reloaded.history.entries[0])
    check(snapshot is not None and len(snapshot.rows) == 4, "历史快照可原样展示")
    check(reloaded.last_text == "U=6V,R=4Ω", "单击历史回填原文")

    # 重复输入挪到最前且不重复
    reloaded.submit("1+1")
    reloaded.submit("U=6V,R=4Ω")
    texts = reloaded.history.texts
    check(texts[0] == "U=6V,R=4Ω" and texts.count("U=6V,R=4Ω") == 1, "历史去重置顶")

    # 失败输入不进历史
    before = len(reloaded.history.entries)
    bad = reloaded.submit("1+")
    check(bad.error and not bad.history_changed, "失败输入报错且不记历史")
    check(len(reloaded.history.entries) == before, "历史条数不变")

    # 回放与删除 / 清空
    replay = reloaded.replay("1+1")
    check(not replay.error and replay.status == "2", "回放普通算式")
    entry0 = reloaded.history.entries[0]
    check(reloaded.history.remove(entry0), "删除单条历史")
    reloaded.history.clear()
    check(not reloaded.history.entries, "清空历史")
    check(HistoryLog().entries == [], "清空后写盘")


def test_ambiguity_and_formula_choice() -> None:
    controller = MobileController()
    controller.reset_data()
    controller.assigned.clear()
    controller.choices.clear()

    result = controller.submit("2m")
    check(not result.error, "只写数值和单位不报错")
    check(len(result.ambiguities) == 1, "产生一个歧义量")
    ambiguity = result.ambiguities[0]
    check(ambiguity.candidates[:2] == ["s", "h"], f"候选顺序：{ambiguity.candidates}")

    chosen = controller.choose_ambiguity(ambiguity.index, "h", "2m")
    check(chosen is not None, "选择歧义候选")
    check(controller.choices[ambiguity.index] == "h", "记录歧义选择")
    row = chosen.outcome.rows[0]
    check(row.symbol == "h" and result_text(row) == "h=2 m", "选定后得到 h=2 m")

    # 同一量有多条算式时可切换采用的公式
    controller.preferred.clear()
    controller.submit("R1=2Ω,R2=3Ω,=R")
    formulas = [
        item
        for category, items in controller.formula_groups("")
        for item in items
        if item.equation.strip().startswith("R")
    ]
    check(bool(formulas), "公式库里有 R 相关公式")

    groups = controller.formula_groups("速度")
    check(groups and groups[0][0] == "运动", "公式搜索命中「运动」分类")
    formula = groups[0][1][0]
    addition = formula.equation.replace(" ", "")
    new_text, cursor = MobileController.insert_text_at("U=6V,A=1", addition, (4, 4))
    check(new_text == "U=6V" + addition + ",A=1", f"公式插在光标处：{new_text}")
    check(cursor == 4 + len(addition), "插入公式后光标位于公式之后")
    target = formula.symbols[0] if formula.symbols else ""
    new_text, cursor = MobileController.insert_text_at("U=6V,A=1", f"={target}", (4, 4))
    check(new_text == "U=6V=" + target + ",A=1", f"求解目标插在光标处：{new_text}")


def test_cursor_insertion() -> None:
    insert = MobileController.insert_text_at

    new_text, cursor = insert("U=6V", "+", None)
    check(new_text == "U=6V+" and cursor == 5, "未记录选区时插到末尾")
    new_text, cursor = insert("12", "+", (1, 1))
    check(new_text == "1+2" and cursor == 2, "光标在中间时插在光标前")
    new_text, cursor = insert("U=6V,R=4Ω", "9V", (2, 5))
    check(new_text == "U=9VR=4Ω" and cursor == 4, "选中文字时替换选中内容")
    new_text, cursor = insert("abcdef", "X", (4, 1))
    check(new_text == "aXef" and cursor == 2, "反向选区同样按范围替换")
    new_text, cursor = insert("ABC", "X", (-5, 99))
    check(new_text == "X" and cursor == 1, "越界选区被限制在文本内")
    new_text, cursor = insert("ABC", "X", (99, 99))
    check(new_text == "ABCX" and cursor == 4, "光标超过长度时按末尾处理")
    new_text, cursor = insert("", "=", (2, 2))
    check(new_text == "=" and cursor == 1, "空输入框插入后光标在符号后")

    check(MobileController.normalize_selection("abcdef", 4, 1) == (1, 4), "选区归一化为升序")
    check(MobileController.normalize_selection("abcdef", None, None) == (6, 6), "空选区默认在末尾")
    check(MobileController.normalize_selection("", 3, -2) == (0, 0), "空文本选区归零")
    check(MobileController.parse_selection(3, 3) == (3, 3), "选区偏移原样保留，不按旧文本截断")
    check(MobileController.parse_selection(5, 2) == (2, 5), "选区偏移整理为升序")
    check(MobileController.parse_selection(-1, None) == (0, 0), "选区偏移不保留负数")
    check(MobileController.parse_selection(None, None) is None, "缺少选区偏移时视为无效")


def test_variables_and_constants() -> None:
    controller = MobileController()
    controller.reset_data()
    controller.assigned.clear()

    ok, message = controller.add_variable(" X ", "2", "A")
    check(ok and message == "已设 x = 2 A。", f"添加变量：{message}")
    check(not controller.add_variable("xy", "1", "")[0], "非法变量名被拒绝")
    check(not controller.add_variable("x", "abc", "")[0], "非法数值被拒绝")
    check(not controller.add_variable("x", "1", "zz")[0], "未知单位被拒绝")
    check(not controller.add_variable("g", "9", "N/kg")[0], "常量名不能当变量")

    result = controller.submit("x*2")
    check(result.status == "4 A", f"变量参与计算：{result.status}")

    ok, message = controller.assign_letter(
        controller.submit("U=6V,R=4Ω").outcome.rows[2], "Y"
    )
    check(ok and controller.assigned["y"].value_si == Fraction(3, 2), "结果赋给字母变量")
    check(controller.assigned["y"].unit == "A", "赋值保留单位")
    check(not controller.assign_letter(result.outcome.rows[0], "ab")[0], "赋值名非法")
    check("y" in [item.letter for item in controller.variables()], "变量列表包含 y")
    controller.remove_assignment("y")
    check("y" not in controller.assigned, "删除赋值")
    check(controller.clear_assignments() == "已清空全部赋值。", "清空赋值")

    constants = controller.constants()
    check(constants[0][0] == "g" and constants[0][2] == "10", "内置常量 g = 10")
    ok, message = controller.edit_constant("g", "9.8")
    check(ok and "g = 9.8" in message, f"修改常量：{message}")
    check(controller.constants()[0][2] == "9.8", "常量写回并生效")
    check(not controller.edit_constant("g", "0")[0], "常量必须大于 0")
    check(not controller.edit_constant("nope", "1")[0], "不存在的常量报错")
    controller.reset_data()
    check(controller.constants()[0][2] == "10", "恢复默认数据后 g = 10")


def test_variable_persistence() -> None:
    controller = MobileController()
    controller.reset_data()
    controller.clear_assignments()
    check(not controller.assigned, "初始没有字母变量")

    ok, _message = controller.add_variable(" X ", "2", "A")
    check(ok, "添加变量 x = 2 A")
    saved = json.loads(
        (storage.user_dir() / storage.ASSIGNMENTS_FILE).read_text(encoding="utf-8")
    )
    check(
        saved == [{"letter": "x", "value_si": "2", "unit": "A", "dimension": "current"}],
        f"变量写入 assignments.json：{saved}",
    )

    restored = MobileController()
    check("x" in restored.assigned, "重新打开后恢复变量 x")
    check(restored.assigned["x"].value_si == Fraction(2), "恢复国际单位数值")
    check(restored.assigned["x"].unit == "A", "恢复单位")
    check(restored.submit("x*2").status == "4 A", "恢复的变量可直接参与计算")

    # 在输入里直接定义变量也会保存
    restored.submit("y=1/2A", remember=False)
    reopened = MobileController()
    check(reopened.assigned["y"].value_si == Fraction(1, 2), "输入定义的变量也保存")
    check(reopened.assigned["y"].unit == "A", "输入定义的变量保留单位")

    # 删除、清空都同步写盘
    reopened.remove_assignment("x")
    check("x" not in MobileController().assigned, "删除变量后重启不再出现")
    check("y" in MobileController().assigned, "删除单个不影响其它变量")
    reopened.clear_assignments()
    check(not MobileController().assigned, "清空变量后重启为空")

    # 损坏或不合规的记录逐条跳过
    (storage.user_dir() / storage.ASSIGNMENTS_FILE).write_text(
        json.dumps(
            [
                {"letter": "z", "value_si": "3", "unit": "V"},
                {"letter": "xy", "value_si": "1"},
                {"letter": "q", "value_si": "not-a-number"},
                {"letter": "g", "value_si": "9"},
            ]
        ),
        encoding="utf-8",
    )
    loaded = MobileController()
    check(list(loaded.assigned) == ["z"], f"坏记录被跳过：{list(loaded.assigned)}")
    check(loaded.assigned["z"].dimension == "voltage", "量纲由单位推出")
    MobileController().clear_assignments()


def test_app_cursor_insertion_if_flet_available() -> None:
    """守卫测试：真实 Flet 控件下，手机端快捷符号/公式/单位都在光标处插入。"""
    try:
        import asyncio
        import types

        import flet as ft
    except ImportError:
        print("  skip test_app_cursor_insertion_if_flet_available（未安装 flet）")
        return

    from physics_calc.mobile.app import MobileApp

    class FakePage:
        height = 800
        width = 400

        def __init__(self) -> None:
            self.updates: list[tuple] = []
            self.tasks: list[tuple] = []
            self.dialogs: list = []
            self.controls: list = []

        def update(self, *controls) -> None:
            self.updates.append(controls)

        def run_task(self, handler, *args, **kwargs):
            self.tasks.append((handler, args, kwargs))

        def show_dialog(self, dialog) -> None:
            self.dialogs.append(dialog)

        def pop_dialog(self) -> None:
            if self.dialogs:
                self.dialogs.pop()

    page = FakePage()
    app = MobileApp(page)

    def select(base: int, extent: int) -> None:
        app._on_input_selection_change(
            types.SimpleNamespace(
                selection=ft.TextSelection(base_offset=base, extent_offset=extent)
            )
        )

    def run_last_task() -> None:
        handler, args, kwargs = page.tasks[-1]
        asyncio.run(handler(*args, **kwargs))

    # 光标在 12 中间：点 + 得到 1+2，并把光标停在 + 后面
    app._input.value = "12"
    select(1, 1)
    check(app._input_selection == (1, 1), "记录输入框光标位置")
    app._insert_text("+")
    check(app._input.value == "1+2", f"快捷符号插在光标处：{app._input.value}")
    check(app._input_selection == (2, 2), "立即记录插入后的光标")
    check(len(page.tasks) == 1, "安排一次光标同步任务")
    # 写 value 时 Flutter 会把光标重置到末尾并回发事件，应被忽略
    select(3, 3)
    check(app._input_selection == (2, 2), "忽略程序改 value 引起的末尾光标事件")
    run_last_task()
    check(app._input.selection.base_offset == 2, "同步后客户端光标位于 + 之后")
    check(app._input.selection.extent_offset == 2, "插入后不保留选区")
    check(app._pending_cursor is None, "同步完成后清除待处理状态")

    # 选中一段时，插入会替换选中文字
    app._input.value = "U=6V,R=4Ω"
    select(2, 5)  # "6V,"
    app._insert_text("9V")
    check(app._input.value == "U=9VR=4Ω", f"插入替换选中文字：{app._input.value}")
    check(app._input_selection == (4, 4), "替换后光标在插入内容之后")
    run_last_task()
    check(app._input.selection.base_offset == 4, "客户端光标与替换结果一致")

    # 连续快速点两个符号：使用最新光标，旧同步任务不覆盖新位置
    app._input.value = "12"
    select(1, 1)
    app._insert_text("+")
    app._insert_text("(")
    check(app._input.value == "1+(2", f"连续插入按最新光标追加：{app._input.value}")
    check(app._input_selection == (3, 3), "连续插入后光标继续前进")
    first_handler, first_args, first_kwargs = page.tasks[-2]
    asyncio.run(first_handler(*first_args, **first_kwargs))
    check(app._input.value == "1+(2", "旧任务不改变文本")
    check(app._pending_cursor == 3, "旧同步任务被丢弃，仍等待最新任务")
    run_last_task()
    check(app._input.selection.base_offset == 3, "最终光标位于最后一个符号之后")

    # 公式与求解目标同样插在光标处
    groups = app.controller.formula_groups("速度")
    formula = groups[0][1][0] if groups and groups[0][1] else None
    if formula is not None:
        equation = formula.equation.replace(" ", "")
        app._input.value = "A=1,B=2"
        select(3, 3)
        app._insert_formula(formula)
        check(
            app._input.value == "A=1" + equation + ",B=2",
            f"公式插在光标处：{app._input.value}",
        )
        check(app._input_selection == (3 + len(equation), 3 + len(equation)), "公式后光标位置")
        run_last_task()
        check(app._input.selection.base_offset == 3 + len(equation), "公式同步后的客户端光标")

        target = formula.symbols[0] if formula.symbols else ""
        app._input.value = "A=1,B=2"
        select(3, 3)
        app._use_formula(formula)
        check(
            app._input.value == "A=1=" + target + ",B=2",
            f"求解目标插在光标处：{app._input.value}",
        )
        run_last_task()
        check(app._input.selection.base_offset == 4 + len(target), "求解目标同步后的客户端光标")

    # 单位同样插在光标处
    app._input.value = "U=6,R=4Ω"
    select(3, 3)
    app._unit_rows = [("V", "6", "基准单位")]
    app._unit_sel = (0, 0)
    app._insert_selected_unit()
    check(app._input.value == "U=6V,R=4Ω", f"单位插在光标处：{app._input.value}")
    check(app._input_selection == (4, 4), "单位插入后的光标位置")
    run_last_task()
    check(app._input.selection.base_offset == 4, "单位同步后的客户端光标")

    # 找不到光标（从未收到选区 / 选区事件丢失）：自动插到最后面
    fresh_page = FakePage()
    fresh = MobileApp(fresh_page)
    check(fresh._input_selection is None, "初始不知道光标位置")
    fresh._input.value = "12"
    fresh._insert_text("+")
    check(fresh._input.value == "12+", f"找不到光标时插到末尾：{fresh._input.value}")
    check(fresh._input_selection == (3, 3), "末尾插入后光标在符号之后")
    handler, args, kwargs = fresh_page.tasks[-1]
    asyncio.run(handler(*args, **kwargs))
    fresh._on_input_selection_change(types.SimpleNamespace(selection=None))
    check(fresh._input_selection is None, "选区为空时视为找不到光标")
    fresh._insert_text("−")
    check(fresh._input.value == "12+−", "选区丢失后继续插到末尾")

    # 重新聚焦时客户端会回发“全选”事件，不能覆盖插入后的光标
    app._input.value = "12"
    select(1, 1)
    app._insert_text("+")
    check(app._input.value == "1+2", "光标在中间时插入")
    select(0, 3)
    check(app._input_selection == (2, 2), "同步期间忽略聚焦引起的全选事件")
    run_last_task()
    check(app._input.selection.base_offset == 2, "聚焦后光标仍位于插入符号之后")
    select(0, 3)
    check(app._input_selection == (0, 3), "同步完成后用户自己的选区照常记录")

    # 输入时选区事件比新的 value 先到（Flutter 先触发 controller 监听）：
    # 光标按新文本保留在末尾，不能按旧文本长度截断成前一位
    app._input.value = "1+"
    select(3, 3)
    check(app._input_selection == (3, 3), "选区先于文本更新时保留真实光标")
    app._input.value = "1+2"
    app._insert_text("−")
    check(app._input.value == "1+2−", f"文本更新后插在光标处：{app._input.value}")
    check(app._input_selection == (4, 4), "插入后光标位于 − 之后")
    run_last_task()

    # 偏移真的超出文本时，仍在插入那一刻按最新文本钳制
    app._input.value = "12"
    select(99, 99)
    app._insert_text("+")
    check(app._input.value == "12+", f"越界选区按最新文本末尾插入：{app._input.value}")


def test_formula_and_unit_tables() -> None:
    controller = MobileController()
    controller.reset_data()

    ok, message = controller.add_formula(
        {"name": "测试公式", "category": "测试分类", "equation": "P = F * v", "note": "测试"}
    )
    check(ok and "测试公式" in message, f"新增公式：{message}")
    found = [f for cat, fs in controller.formula_groups("测试分类") for f in fs]
    check(any(f.name == "测试公式" for f in found), "新公式可搜索")
    check(not controller.add_formula({"name": "", "equation": "a=b"})[0], "缺名称拒绝")
    check(not controller.add_formula({"name": "坏公式", "equation": "w = ?? s"})[0], "非法等式拒绝")
    bad_formula = [f for cat, fs in controller.formula_groups("测试分类") for f in fs if f.name == "测试公式"][0]
    ok, message = controller.delete_formula(bad_formula)
    check(ok and "已删除公式" in message, f"删除公式：{message}")

    dims = controller.dimension_items()
    check(dims[0][0] == "length" and controller.dimension_key(dims[0][1]) == "length", "量纲中文名映射")
    check(controller.units_for("length")[:2] == ["m", "dm"], "长度单位列表")
    rows = controller.unit_rows("length", "2", "m")
    check(rows[0] == ("m", "2", "基准单位"), "换算表基准行")
    check(("cm", "200", "1 cm = 0.01 m") in rows, "换算表米→厘米")
    temp = controller.unit_rows("temperature", "60", "℃")
    check(("K", "333.15", "0 ℃ = 273.15 K") in temp, "温度偏移换算")

    ok, message = controller.add_unit({"symbol": "hh", "dimension": "length", "factor": "1/10"})
    check(ok and "已保存单位" in message, f"新增单位：{message}")
    check("hh" in controller.units_for("length"), "新单位进入量纲列表")
    check(not controller.add_unit({"symbol": "", "dimension": "length"})[0], "缺符号拒绝")
    check(not controller.add_unit({"symbol": "zz", "dimension": "nope", "factor": "1"})[0], "未知量纲拒绝")
    allow, warning = controller.unit_delete_warning("hh")
    check(allow and "删除单位" in warning, "删除单位前确认")
    ok, _ = controller.delete_unit("hh")
    check(ok and "hh" not in controller.units_for("length"), "删除单位")
    check(not controller.unit_delete_warning("段")[0], "只剩一个单位时禁止删除")
    check(not controller.unit_delete_warning("nope")[0], "不存在的单位不可删")
    controller.reset_data()


def test_json_editing() -> None:
    controller = MobileController()
    controller.reset_data()

    content, error = controller.json_text("formulas")
    check(error == "" and '"formulas"' in content, "读取 formulas.json 原文")
    check(controller.json_text("nope")[0] is None, "不支持的文件名")

    # 格式错误 / 顶层不是对象：报错且不覆盖原文件
    ok, message = controller.save_json_text("formulas", "{bad json")
    check(not ok and "JSON 格式错误" in message, f"语法错误提示：{message}")
    ok, message = controller.save_json_text("formulas", "[1, 2]")
    check(not ok and "顶层必须是对象" in message, f"顶层校验：{message}")
    check(controller.json_text("formulas")[0] == content, "失败时不改动原文件")

    # 结构与另外两份数据联合校验（引用不存在的符号会失败）
    data = json.loads(content)
    data["formulas"].append(
        {"name": "坏引用", "category": "测试", "equation": "q = 不存在的量", "note": ""}
    )
    ok, message = controller.save_json_text("formulas", json.dumps(data, ensure_ascii=False))
    check(not ok, "未知符号的公式被拒绝")
    check(controller.json_text("formulas")[0] == content, "结构校验失败不改文件")

    # 合法修改：写盘、更新内存中的库、可被搜索
    data = json.loads(content)
    data["formulas"].append(
        {"name": "自定义功率", "category": "自定义", "equation": "P = F * v", "note": ""}
    )
    ok, message = controller.save_json_text("formulas", json.dumps(data, ensure_ascii=False))
    check(ok and "已保存" in message, f"合法 JSON 保存：{message}")
    check(any(f.name == "自定义功率" for _, fs in controller.formula_groups("自定义") for f in fs), "保存后立即生效")
    saved = json.loads((storage.user_dir() / "formulas.json").read_text(encoding="utf-8"))
    check(any(item["name"] == "自定义功率" for item in saved["formulas"]), "已写回磁盘")
    controller.reset_data()
    check(controller.json_text("formulas")[0] == content, "恢复默认数据后原文恢复")

    # 元素周期表 JSON（elements.json）同样可读取、校验、保存并立即生效
    from physics_calc.core.chemistry import formula_mass

    elements_content, elements_error = controller.json_text("elements")
    check(elements_error == "" and '"elements"' in elements_content, "读取 elements.json 原文")
    elements = json.loads(elements_content)
    check(len(elements["elements"]) == 118, "elements.json 含 118 种元素")
    elements["elements"].append(
        {"symbol": "Xx", "name": "测试元素", "atomic_number": 200, "mass": "2"}
    )
    ok, message = controller.save_json_text("elements", json.dumps(elements, ensure_ascii=False))
    check(ok and "elements.json 已保存" in message, f"合法 elements.json 保存：{message}")
    check(formula_mass("Xx2O") == 20, "保存后新的相对原子质量立即生效")

    broken = json.loads(controller.json_text("elements")[0])
    broken["elements"].append(dict(broken["elements"][0]))
    ok, message = controller.save_json_text("elements", json.dumps(broken, ensure_ascii=False))
    check(not ok and "重复" in message, f"重复元素被拒绝：{message}")
    check("Xx" in controller.json_text("elements")[0], "校验失败不改文件")

    controller.reset_data()
    check(controller.json_text("elements")[0] == elements_content, "恢复默认数据后 elements.json 还原")
    check(formula_mass("H2O") == 18, "恢复默认后元素表重新加载")


def test_app_reuses_existing_update_installer_if_flet_available() -> None:
    """守卫测试：更新目录已有同名完整安装包时不再下载，直接进入安装确认。"""
    try:
        import asyncio
        from unittest.mock import patch

        import flet as ft  # noqa: F401
    except ImportError:
        print("  skip test_app_reuses_existing_update_installer_if_flet_available（未安装 flet）")
        return

    from physics_calc.core import updater
    from physics_calc.core.updater import ReleaseAsset, ReleaseInfo
    from physics_calc.mobile.app import MobileApp

    class FakePage:
        height = 800
        width = 400

        def __init__(self) -> None:
            self.tasks: list[tuple] = []
            self.dialogs: list = []

        def update(self, *controls) -> None:
            pass

        def run_task(self, handler, *args, **kwargs):
            self.tasks.append((handler, args, kwargs))

        def show_dialog(self, dialog) -> None:
            self.dialogs.append(dialog)

        def pop_dialog(self) -> None:
            if self.dialogs:
                self.dialogs.pop()

    name = "Physics Calculation 1.0.2651.9 setup.exe"
    asset = ReleaseAsset(name, "https://example.com/setup.exe", 5)
    update = ReleaseInfo("1.0.2651.9", "v1.0.2651.9", "", "", "", "", (asset,))

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        existing = folder / name
        existing.write_bytes(b"12345")

        page = FakePage()
        app = MobileApp(page)
        app._platform_for_asset = lambda: "windows"
        app._update_dest_dir = lambda: folder
        shown: list[tuple[str, bool]] = []
        app._show_install_dialog = lambda update, reused=False: shown.append(
            (update.version, reused)
        )
        with patch.object(updater, "download_file", side_effect=AssertionError("不应再下载")):
            asyncio.run(app._download_update_task(update))
        check(shown == [("1.0.2651.9", True)], f"已有安装包直接进入安装确认：{shown}")
        check(app._downloaded_update == str(existing), "使用已有的安装包路径")
        check((app._dl_done, app._dl_total) == (5, 5), "进度直接记满")
        check(not app._update_busy, "不进入下载状态")
        check("已找到" in app._update_message, f"提示复用已有安装包：{app._update_message}")

        # 同名但大小不符（未下完 / 损坏）仍要重新下载
        existing.write_bytes(b"12")
        page2 = FakePage()
        app2 = MobileApp(page2)
        app2._platform_for_asset = lambda: "windows"
        app2._update_dest_dir = lambda: folder
        shown2: list[tuple[str, bool]] = []
        app2._show_install_dialog = lambda update, reused=False: shown2.append(
            (update.version, reused)
        )
        calls: list[object] = []

        def fake_download(url, dest, **kwargs):
            calls.append(dest)
            Path(dest).write_bytes(b"12345")
            return Path(dest)

        with patch.object(updater, "download_file", side_effect=fake_download):
            asyncio.run(app2._download_update_task(update))
        check(len(calls) == 1, "大小不符时重新下载")
        check(shown2 == [("1.0.2651.9", False)], "重新下载完成后再弹安装确认")
        check(app2._downloaded_update == str(existing), "下载后的路径")


def test_app_mobile_progress_and_cancel_if_flet_available() -> None:
    """手机端：无下载时隐藏进度条/取消按钮；下载中可取消并清理临时文件。"""
    try:
        import asyncio
        import threading
        from unittest.mock import patch

        import flet as ft  # noqa: F401
    except ImportError:
        print("  skip test_app_mobile_progress_and_cancel_if_flet_available（未安装 flet）")
        return

    from physics_calc.core import updater
    from physics_calc.core.updater import ReleaseAsset, ReleaseInfo, UpdateError
    from physics_calc.mobile.app import MobileApp

    class FakePage:
        height = 800
        width = 400

        def __init__(self) -> None:
            self.tasks: list[tuple] = []
            self.dialogs: list = []

        def update(self, *controls) -> None:
            pass

        def run_task(self, handler, *args, **kwargs):
            self.tasks.append((handler, args, kwargs))

        def show_dialog(self, dialog) -> None:
            self.dialogs.append(dialog)

        def pop_dialog(self) -> None:
            if self.dialogs:
                self.dialogs.pop()

    page = FakePage()
    app = MobileApp(page)
    app._build_settings_view()

    check(app._update_progress_box.visible is False, "没有下载时不显示进度条")
    check(app._update_cancel_button.visible is False, "没有下载时不显示取消按钮")
    app._downloaded_update = "already.apk"
    app._sync_update_progress(update_page=False)
    check(
        app._update_progress_box.visible is False,
        "已有安装包但没有在下载时不显示进度条",
    )
    check(app._update_cancel_button.visible is False, "没有在下载时不显示取消按钮")
    app._downloaded_update = None

    # 下载中：进度条右边出现取消按钮，点击后进入取消中状态
    app._update_busy = True
    app._dl_done = 1
    app._dl_total = 4
    app._update_cancel = threading.Event()
    app._sync_update_progress(update_page=False)
    check(app._update_progress_box.visible is True, "下载中显示进度条")
    check(app._update_cancel_button.visible is True, "下载中显示取消按钮")
    check(app._update_cancel_text.value == "取消下载", "取消按钮文案")
    app._on_cancel_update_click()
    check(app._update_cancel.is_set(), "点击取消后设置取消事件")
    check(app._update_cancelling is True, "进入取消中状态")
    check(app._update_cancel_button.disabled is True, "取消按钮置灰")
    check(app._update_cancel_text.value == "取消中…", "取消中按钮文案")
    check("正在取消下载" in app._update_message, "顶部提示正在取消")

    # 取消后隐藏进度条，下次下载恢复按钮状态
    app._update_busy = False
    app._update_cancelling = False
    app._update_cancel = None
    app._sync_update_progress(update_page=False)
    check(app._update_progress_box.visible is False, "取消后隐藏进度条")
    check(app._update_cancel_button.visible is False, "取消后隐藏取消按钮")
    check(app._update_cancel_button.disabled is False, "下次下载前取消按钮恢复可用")
    check(app._update_cancel_text.value == "取消下载", "取消按钮文案恢复")

    # 下载任务把取消事件传给 updater，取消后不弹错误也不保留半成品
    name = "Physics Calculation 1.0.2651.9 setup.exe"
    asset = ReleaseAsset(name, "https://example.com/setup.exe", 4)
    update = ReleaseInfo("1.0.2651.9", "v1.0.2651.9", "", "", "", "", (asset,))
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        page2 = FakePage()
        app2 = MobileApp(page2)
        app2._build_settings_view()
        app2._platform_for_asset = lambda: "windows"
        app2._update_dest_dir = lambda: folder

        def fake_download(url, dest, **kwargs):
            cancel = kwargs.get("cancel")
            check(cancel is not None, "手机端下载把取消事件传给 updater")
            cancel.set()
            raise UpdateError("已取消下载")

        with patch.object(updater, "download_file", side_effect=fake_download):
            asyncio.run(app2._download_update_task(update))
        check(not app2._update_busy, "取消后退出下载状态")
        check(app2._downloaded_update is None, "取消后不当作已下载")
        check(app2._dl_done == 0 and app2._dl_total == 0, "取消后清零进度")
        check(app2._update_message == "已取消下载更新。", f"取消提示：{app2._update_message}")
        check(app2._update_progress_box.visible is False, "取消后设置页不显示进度条")
        check(len(page2.dialogs) == 0, "取消后不弹安装确认")


def test_app_editor_save_button_pinned_right_if_flet_available() -> None:
    """JSON 编辑页：消息区用可扩展的占位容器，保存按钮无论有没有提示都在右端。"""
    try:
        import flet as ft
    except ImportError:
        print("  skip test_app_editor_save_button_pinned_right_if_flet_available（未安装 flet）")
        return

    from physics_calc.mobile.app import MobileApp

    class FakePage:
        height = 800
        width = 400

        def update(self, *controls) -> None:
            pass

    app = MobileApp(FakePage())
    view = app._build_editor_view("units")
    column = view.controls[0].content
    footer = column.controls[3].content
    check(isinstance(footer, ft.Row), "编辑页底部是横排布局")
    check(len(footer.controls) == 2, "底部只有消息占位与保存按钮")
    slot, button = footer.controls
    check(isinstance(slot, ft.Container) and slot.expand is True, "消息放在可扩展容器里占满剩余宽度")
    check(slot.content is app._editor_message, "占位容器里是编辑提示文本")
    check(app._editor_message.visible is False, "没有提示时消息隐藏")
    check(isinstance(button, ft.FilledButton) and button.content.value == "保存", "保存按钮始终是右端第二项")
    check(button.on_click is not None, "保存按钮绑定保存回调")

    # 点击保存：结果只显示在左侧提示文字，不再弹出 SnackBar
    snacks: list[str] = []
    app._snack = lambda message: snacks.append(message)  # type: ignore[method-assign]
    app._after_data_changed = lambda: None  # type: ignore[method-assign]
    app.controller.save_json_text = lambda name, content: (True, "units.json 已保存。")  # type: ignore[method-assign]
    app._editor_field.value = app._editor_field.value or ""
    button.on_click(None)
    check(snacks == [], f"保存成功不弹提示：{snacks}")
    check(app._editor_message.visible is True and "已保存" in app._editor_message.value, "成功信息留在原位")
    check(app._editor_message.color == ft.Colors.PRIMARY, "成功信息用主色显示")


def main() -> int:
    for function in (
        test_normalize_name,
        test_submit_and_history,
        test_ambiguity_and_formula_choice,
        test_cursor_insertion,
        test_variables_and_constants,
        test_variable_persistence,
        test_app_cursor_insertion_if_flet_available,
        test_app_reuses_existing_update_installer_if_flet_available,
        test_app_editor_save_button_pinned_right_if_flet_available,
        test_app_mobile_progress_and_cancel_if_flet_available,
        test_formula_and_unit_tables,
        test_json_editing,
    ):
        function()
        print(f"  ok  {function.__name__}")
    print(f"全部 {CHECKS} 项断言通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
