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
    check(controller.formula_input("U=6V", formula) == "U=6V,v=s/t", "插入公式接在已有输入后")
    check(controller.formula_target_input("U=6V", formula) == "U=6V,=v", "只填求解目标")
    check(controller.formula_input("U=6V,", formula) == "U=6V,v=s/t", "不会重复逗号")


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


def main() -> int:
    for function in (
        test_normalize_name,
        test_submit_and_history,
        test_ambiguity_and_formula_choice,
        test_variables_and_constants,
        test_variable_persistence,
        test_formula_and_unit_tables,
        test_json_editing,
    ):
        function()
        print(f"  ok  {function.__name__}")
    print(f"全部 {CHECKS} 项断言通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
