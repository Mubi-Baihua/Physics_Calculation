"""核心逻辑测试：python -m tests.test_core"""

from __future__ import annotations

import os
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

os.environ.setdefault("PHYSICS_CALC_DATA", tempfile.mkdtemp(prefix="physcalc-test-"))

from physics_calc.core.command import parse_command, run_command  # noqa: E402
from physics_calc.core.expr import SolveError, parse_equation, solve_equation  # noqa: E402
from physics_calc.core.library import Library, LibraryError, get_library, resolve_unit  # noqa: E402
from physics_calc.core.numbers import format_decimal, parse_number  # noqa: E402
from physics_calc.core.solver import solve_chain  # noqa: E402

F = Fraction
CHECKS = 0


def check(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(message)


def test_numbers() -> None:
    check(parse_number("0.5") == F(1, 2), "0.5 -> 1/2")
    check(parse_number("1/3") == F(1, 3), "1/3")
    check(parse_number("1×10³") == 1000, "1×10³")
    check(parse_number("1.2e3") == 1200, "1.2e3")
    check(format_decimal(F(1, 3)) == "0.33333333", "1/3 小数")
    check(format_decimal(F(1000)) == "1000", "整数格式")
    check("×10" in format_decimal(F(123456789123)), "科学计数法")


def test_units() -> None:
    library = get_library()
    check(library.unit_factor("km/h") == F(5, 18), "km/h 系数")
    check(library.unit_factor("g/cm³") == 1000, "g/cm³ 系数")
    check(resolve_unit("MA", ["A", "mA"]) == ["mA"], "MA -> mA")
    check(resolve_unit("ma", ["A", "mA"]) == ["mA"], "ma -> mA")
    check(resolve_unit("m3", ["m³", "cm³"]) == ["m³"], "m3 -> m³")
    check(resolve_unit("kW.h", ["kW·h"]) == ["kW·h"], "kW.h -> kW·h")
    check(resolve_unit("N/KG", ["N/kg"]) == ["N/kg"], "N/KG -> N/kg")
    check(resolve_unit("qq", ["A", "mA"]) == [], "无效单位")
    check(len(resolve_unit("ma", ["mA", "MA"])) == 2, "歧义单位返回多个")


def test_equations() -> None:
    lhs, rhs = parse_equation("v = s / t")
    check(solve_equation(lhs, rhs, "v", {"s": F(20), "t": F(2)}).roots[0].value == 10, "v = s/t")

    lhs, rhs = parse_equation("1/R = 1/R1 + 1/R2")
    check(
        solve_equation(lhs, rhs, "R", {"R1": F(4), "R2": F(6)}).roots[0].value == F(12, 5),
        "并联电阻 2.4",
    )

    lhs, rhs = parse_equation("x^2 - 5x + 6 = 0")
    check(sorted(r.value for r in solve_equation(lhs, rhs, "x", {}).roots) == [2, 3], "二次方程")

    lhs, rhs = parse_equation("2(x - 1) = x + 3")
    check(solve_equation(lhs, rhs, "x", {}).roots[0].value == 5, "隐式乘法")

    lhs, rhs = parse_equation("P = U^2 / R")
    check(
        solve_equation(lhs, rhs, "R", {"P": F(2), "U": F(6)}).roots[0].value == 18,
        "分母含未知量",
    )

    try:
        lhs, rhs = parse_equation("x + 1 = x + 1")
        solve_equation(lhs, rhs, "x", {})
    except SolveError:
        pass
    else:
        raise AssertionError("恒等式应报错")


def test_chain() -> None:
    check(solve_chain({"s": F(20), "t": F(2)}).env["v"] == 10, "推出速度")
    check(solve_chain({"U": F(6), "R1": F(4), "R2": F(6)}).env["I"] == F(3, 5), "串联后推出电流")
    check(solve_chain({"m": F(2), "g": F(10)}).env["G"] == 20, "重力")


def test_circuit_formulas() -> None:
    names = {formula.name for formula in get_library().formulas}
    for name in ("串联电压", "并联电压", "串联电流", "并联电流"):
        check(name in names, f"公式库包含{name}")

    series_voltage = {
        row.symbol: row.value
        for row in run_command(parse_command("U1=2V,U2=3V,=U")).rows
    }
    check(series_voltage.get("U") == F(5), "串联电压 U = U1 + U2")

    parallel_voltage = {
        row.symbol: row.value
        for row in run_command(parse_command("U1=3V,=U")).rows
    }
    check(
        parallel_voltage.get("U") == 3 and parallel_voltage.get("U2") == 3,
        "并联电压 U = U1 = U2",
    )

    series_current = {
        row.symbol: row.value
        for row in run_command(parse_command("I1=0.2A,=I")).rows
    }
    check(
        series_current.get("I") == F(1, 5) and series_current.get("I2") == F(1, 5),
        "串联电流 I = I1 = I2",
    )

    parallel_current = {
        row.symbol: row.value
        for row in run_command(parse_command("I1=0.2A,I2=0.3A,=I")).rows
    }
    check(parallel_current.get("I") == F(1, 2), "并联电流 I = I1 + I2")

    simple = {row.symbol for row in run_command(parse_command("U=6V,R=4Ω")).rows}
    check(not ({"U1", "U2", "I1", "I2"} & simple), "单个电阻题不会推出支路量")


def test_library_roundtrip() -> None:
    library = get_library()
    again = Library.from_dicts(*library.to_dicts())
    check(len(again.formulas) == len(library.formulas), "公式数量一致")
    check(again.formulas[0].pretty == library.formulas[0].pretty, "公式渲染一致")
    check(again.formulas_by_category()[0][0] == library.formulas_by_category()[0][0], "分类一致")

    broken = {
        "dimensions": [{"key": "length", "name": "长度", "default": "m", "units": ["m"]}],
        "units": [
            {"symbol": "m", "dimension": "length", "factor": "1"},
            {"symbol": "cm", "dimension": "nope", "factor": "1/100"},
        ],
    }
    try:
        Library.from_dicts(broken, {"variables": []}, {"formulas": []})
    except LibraryError as exc:
        check("nope" in str(exc), "错误提示包含出错量纲")
    else:
        raise AssertionError("引用了不存在的量纲应报错")


def test_command() -> None:
    command = parse_command("U=6V,R=4Ω")
    check(command.error is None, "逗号分隔解析成功")
    check(command.known.get("R") == F(4), "已知量换算为基准单位")

    outcome = run_command(command)
    values = {row.symbol: row.value for row in outcome.rows}
    check(values.get("I") == F(3, 2), "推出电流 3/2 A")
    check(values.get("P") == F(9), "推出功率 9 W")

    fullwidth = parse_command("Ｕ＝６Ｖ，Ｒ＝４Ω")
    check(fullwidth.error is None and fullwidth.known.get("U") == F(6), "全角输入等价")

    system = run_command(parse_command("x+y=3;x-y=1"))
    solved = {row.symbol: row.value for row in system.rows}
    check(solved.get("x") == F(2) and solved.get("y") == F(1), "联立方程求解")

    convert = run_command(parse_command("36km/h>m/s"))
    check(convert.rows and convert.rows[0].value == F(10), "单位换算 36km/h = 10m/s")

    ambiguous = parse_command("123j")
    check(len(ambiguous.ambiguities) == 1, "数值+单位存在多解时给出候选")
    check(ambiguous.ambiguities[0].chosen == "W", "默认取第一个候选")
    picked = parse_command("123j", None, {0: "Q"})
    check(picked.known.get("Q") == F(123), "用户改选后按所选物理量计算")

    target = run_command(parse_command("U=6V,R=4Ω,=I"))
    check(any(row.symbol == "I" and row.is_target for row in target.rows), "指定求解目标")

    plain = run_command(parse_command("1+1"))
    check(plain.error is None and plain.rows[0].value == F(2), "普通算式 1+1 = 2")
    check(plain.rows[0].unit == "" and plain.rows[0].name == "结果", "普通算式无单位")
    power = run_command(parse_command("2^10"))
    check(power.rows[0].value == F(1024), "普通算式支持乘方")
    third = run_command(parse_command("1/3"))
    check(third.rows[0].fraction == "1/3", "普通算式保留分数")
    trailing = run_command(parse_command("1+1="))
    check(trailing.rows[0].value == F(2), "算式后带等号也计算")

    summed = run_command(parse_command("123a+2a"))
    check(summed.rows[0].value == F(125) and summed.rows[0].unit == "A", "同量纲相加 123a+2a")
    mixed = run_command(parse_command("6V+2A"))
    check(mixed.error is not None, "不同量纲不能相加")
    assigned = run_command(parse_command("2*x*q=0", {"q": F(484)}), {"q": F(484)})
    check(assigned.rows and assigned.rows[0].value == F(0), "赋值参与方程求解")

    work = {row.symbol: row.source for row in outcome.rows if not row.is_known}
    check("欧姆" not in work.get("I", ""), "依据列不写中文公式名")
    check(work.get("I", "").replace(" ", "") == "I=U/R", "依据列写字母算式 I = U / R")

    gravity = run_command(parse_command("m=2kg"))
    check(
        any(row.symbol == "G" and row.value == F(20) for row in gravity.rows),
        "重力系数默认 10 N/kg，m=2kg 推出 G=20N",
    )
    custom = run_command(parse_command("m=2kg,g=9.8N/kg"))
    check(
        any(row.symbol == "G" and row.value == F(98, 5) for row in custom.rows),
        "输入 g=9.8N/kg 时按 9.8 计算",
    )
    check(get_library().constants().get("g") == F(10), "常量表里有 g = 10")

    # 字母变量：定值后直接参与加减，不用自己代入
    variables = run_command(parse_command("x=1A,b=2A,x+b"))
    check(variables.error is None, "定义字母变量后可以引用")
    check(variables.rows[0].value == F(3) and variables.rows[0].unit == "A", "x+b = 3 A")
    check(set(variables.command.variables) == {"x", "b"}, "字母变量记在 command.variables")

    summed_vars = run_command(
        parse_command("x+b", {"x": F(1), "b": F(2)}, None, {"x": "A", "b": "A"})
    )
    check(summed_vars.rows[0].unit == "A", "已赋值的字母相加保留单位")
    scaled = run_command(parse_command("x*2", {"x": F(1, 10)}, None, {"x": "mA"}))
    check(scaled.rows[0].value == F(200) and scaled.rows[0].unit == "mA", "x*2 沿用单位")

    # 单独输入已赋值的字母，等价于把「数值 + 单位」敲进去（a=3A 时输入 a 就是输入 3A），
    # 应识别成已知量参与公式推导，而不是一个没有物理量符号的算式结果
    a_env = {"a": F(3)}
    a_units = {"a": "A"}
    bare = run_command(parse_command("a", a_env, None, a_units), a_env)
    check(bare.error is None, "单独输入已赋值的 a 不报错")
    check(
        any(row.symbol == "I" and row.value == F(3) and row.unit == "A" for row in bare.rows),
        "输入 a 等价于输入 3A，识别为 I=3A",
    )
    chained = run_command(parse_command("a,R=4Ω,=U", a_env, None, a_units), a_env)
    check(
        any(row.symbol == "U" and row.value == F(12) for row in chained.rows),
        "已赋值的 a 参与公式推导：I=3A、R=4Ω 得 U=12V",
    )
    scaled_a = run_command(parse_command("2a", a_env, None, a_units), a_env)
    check(
        any(row.value == F(6) and row.unit == "A" for row in scaled_a.rows),
        "带系数时仍按乘法处理：2a = 6A",
    )

    # 只写数值和单位时，按同行的已知量收窄候选
    narrowed = parse_command("2m,n=3")
    check(narrowed.ambiguities, "2m,n=3 仍有多个可能")
    check(
        set(narrowed.ambiguities[0].candidates) == {"h", "s绳"},
        "已知 n 时只保留与滑轮组相关的长度",
    )
    only = parse_command("2m,G=20N")
    check(
        not only.ambiguities or only.ambiguities[0].candidates == ["h"],
        "上下文只指向一个量时不再询问",
    )

    mixed_formula = run_command(parse_command("R1=10Ω,R2=20Ω,=R"))
    resistor = {row.symbol: row.value for row in mixed_formula.rows}
    check(resistor.get("R") == F(30), "默认按串联算 R = R1 + R2")
    check(len(mixed_formula.choices.get("R", [])) == 2, "串联与并联都列为可选算式")
    order = [item[0] for item in mixed_formula.choices["R"]]
    check(mixed_formula.picks.get("R") == order[0], "默认采用串联算式")
    parallel = run_command(parse_command("R1=10Ω,R2=20Ω,=R"), {}, {"R": order[1]})
    check(
        [item[0] for item in parallel.choices["R"]] == order,
        "改选并联后选项顺序不变（不会把选中项挪到最上面）",
    )
    check(parallel.picks.get("R") == order[1], "改选后勾选的是并联算式")
    check(
        {row.symbol: row.value for row in parallel.rows}.get("R") == F(20, 3),
        "改选并联后按并联计算",
    )


def test_inequality() -> None:
    def solve(text: str) -> str:
        outcome = run_command(parse_command(text))
        check(outcome.error is None, f"不等式可解：{text}")
        return outcome.rows[0].text if outcome.rows else (outcome.notes[0] if outcome.notes else "")

    check(solve("2x+3>7").endswith("x > 2"), "一次不等式")
    check("x < 2" in solve("x^2-5x+6>0") and "x > 3" in solve("x^2-5x+6>0"), "二次不等式两段解")
    check(solve("x^2-5x+6>=0").startswith("x ≤ 2"), "含等号端点取到")
    check(solve("2 < x") == "x > 2", "反向写法")
    check(solve("x^2-2x+1>0") == "x ≠ 1", "重根写成不等于")
    check(solve("x^2+1>0") == "任意实数", "恒成立")
    check(solve("x^2<-1") == "无解", "无解")

    known = run_command(parse_command("U>6V,U=4V"))
    check(known.error is None and not known.rows, "不等式两边都已知时只判断真假")

    # 多个不等式联立：先各自求解，再取解集的公共部分
    check(solve("x>2;x<5") == "2 < x < 5", "联立取交集")
    check(solve("x>2;x<5;x>3") == "3 < x < 5", "三个不等式联立")
    check(solve("2x+3>7;x<10") == "2 < x < 10", "一次不等式联立前先求解")
    check(solve("x^2-5x+6>0;x<4") == "x < 2 或 3 < x < 4", "二次与一次不等式联立")
    check(solve("x>2;x<1") == "无解", "交集为空时给无解")
    check(solve("x>=2;x<=2") == "x = 2", "单点交集")
    check(solve("x>=2;x<2") == "无解", "一端开区间时不产生空单点")
    check(solve("2<3;x>1") == "x > 1", "恒成立的常量不等式视作全集")
    check(solve("2>3;x>1") == "无解", "不成立的常量不等式视作空集")
    mixed_unknown = run_command(parse_command("x>2;y<5"))
    check(
        mixed_unknown.error is not None and "同一个未知量" in mixed_unknown.error,
        "联立的不等式必须同未知量",
    )


def test_functions() -> None:
    """根号与三角函数：√ 与 sqrt 等价，三角函数默认按度。"""

    def value(text: str) -> str:
        outcome = run_command(parse_command(text))
        check(outcome.error is None, f"能算：{text}（{outcome.error}）")
        return outcome.rows[0].decimal if outcome.rows else ""

    check(value("√9") == "3", "√9 = 3")
    check(value("sqrt(16)") == "4", "sqrt(16) = 4")
    check(value("√(3+4)") == value("sqrt(3+4)"), "√ 与 sqrt 等价")
    check(value("2√3").startswith("1.259"), "2√3 = 2 的立方根")
    check(value("8√3") == "2", "8√3 = ∛8 = 2")
    check(value("3(√9)") == "9", "括号表示 3 倍根号 9")
    check(value("2(√3)").startswith("3.46"), "括号里的根号走隐式乘法")
    check(value("sin30") == "0.5", "sin30 按度算")
    check(value("sin(30°)") == "0.5", "sin(30°)")
    check(value("cos60") == "0.5", "cos60")
    check(value("tan45") == "1", "tan45")
    check(value("sin 30") == "0.5", "空格被忽略")
    check(value("sin(0.5rad)").startswith("0.479"), "rad 标记按弧度")

    bad = run_command(parse_command("tan(90)"))
    check(bad.error is not None and "tan 90" in bad.error, "tan90 给出明确错误")

    # 化简前/计算前的根式写法统一放在「分数」列
    def exact(text: str) -> str:
        rows = run_command(parse_command(text)).rows
        return rows[0].fraction if rows else ""

    check(exact("√8") == "2√2", "√8 的精确形式 2√2")
    check(exact("sin45") == "√2/2", "sin45 的精确形式 √2/2")
    check(exact("9√3") == "³√9", "立方根写成 ³√9")
    check(exact("cos30") == "√3/2", "cos30 的精确形式 √3/2")

    # 三角函数进方程也一样：sin30 是常数
    lhs, rhs = parse_equation("F = m*sin30")
    solution = solve_equation(lhs, rhs, "F", {"m": F(4)})
    check(solution.roots[0].value == 2, "F = m·sin30")


def test_chemistry() -> None:
    from physics_calc.core import chemistry, storage

    storage.ensure_user_files()
    table = chemistry.reload_elements()
    check(len(table) == 118, f"内置元素表含 118 种元素：{len(table)}")
    check(table["H"].atomic_number == 1 and table["H"].mass == 1, "氢：1，相对原子质量 1")
    check(table["Cl"].mass == F(71, 2), "氯相对原子质量 35.5")
    check(table["Fe"].name == "铁" and table["Fe"].mass == 56, "铁：铁，56")

    check(chemistry.formula_mass("H2O") == 18, "H2O 相对分子质量 18")
    check(chemistry.formula_mass("O2") == 32, "O2 相对分子质量 32")
    check(chemistry.formula_mass("Ca(OH)2") == 74, "Ca(OH)2 相对分子质量 74")
    check(chemistry.formula_mass("CuSO4·5H2O") == 250, "CuSO4·5H2O 相对分子质量 250")
    check(chemistry.formula_mass("H₂O") == 18, "下标数字也识别")
    check(chemistry.formula_mass("2H2O") == 18, "带系数的化学式仍按该物质计算")
    check(chemistry.parse_formula("Ca(OH)2") == {"Ca": 1, "O": 2, "H": 2}, "括号展开")
    check(chemistry.pretty_formula("H2O") == "H₂O", "显示时下标写在右下角")
    check(chemistry.pretty_formula("Ca(OH)2") == "Ca(OH)₂", "括号后的下标也写下标")
    check(
        chemistry.pretty_formula("CuSO4·5H2O") == "CuSO₄·5H₂O",
        "结晶水系数保持正常大小",
    )

    for bad, keyword in (
        ("", "不能为空"),
        ("H2O)", "括号不匹配"),
        ("Xx2", "未知元素"),
        ("h2o", "首字母"),
    ):
        try:
            chemistry.formula_mass(bad)
        except chemistry.ChemistryError as exc:
            check(keyword in str(exc), f"非法化学式 {bad!r} 提示：{exc}")
        else:
            raise AssertionError(f"非法化学式应报错：{bad!r}")
    try:
        chemistry.parse_formula("2H2O")
    except chemistry.ChemistryError as exc:
        check("不能带系数" in str(exc), f"parse_formula 拒绝系数：{exc}")
    else:
        raise AssertionError("parse_formula 应拒绝前导系数")

    cases = (
        (("H2 + O2", "H2O"), "2H₂ + O₂ = 2H₂O"),
        (("Fe + O2", "Fe3O4"), "3Fe + 2O₂ = Fe₃O₄"),
        (("KClO3", "KCl + O2"), "2KClO₃ = 2KCl + 3O₂"),
        (("CH4 + O2", "CO2 + H2O"), "CH₄ + 2O₂ = CO₂ + 2H₂O"),
        (("Al + HCl", "AlCl3 + H2"), "2Al + 6HCl = 2AlCl₃ + 3H₂"),
        (("C2H5OH + O2", "CO2 + H2O"), "C₂H₅OH + 3O₂ = 2CO₂ + 3H₂O"),
        (("CuSO4 + NaOH", "Cu(OH)2 + Na2SO4"), "CuSO₄ + 2NaOH = Cu(OH)₂ + Na₂SO₄"),
        (("Fe2O3 + CO", "Fe + CO2"), "Fe₂O₃ + 3CO = 2Fe + 3CO₂"),
        (("H2O2", "H2O + O2"), "2H₂O₂ = 2H₂O + O₂"),
    )
    for (left, right), expected in cases:
        got = chemistry.balance_equation(left, right).text()
        check(got == expected, f"配平 {left} = {right}：{got}")

    check(
        chemistry.balance_equation("Fe + O2 = Fe3O4").text() == "3Fe + 2O₂ = Fe₃O₄",
        "整条方程式写在单个输入里也能配平",
    )
    for args, keyword in (
        (("H2 + O2", ""), "生成物不能为空"),
        (("H2O", "H2 + O2 + N2"), "没有参与反应"),
        (("H2 + O2", "H2O2 + H2O"), "无法唯一配平"),
    ):
        try:
            chemistry.balance_equation(*args)
        except chemistry.ChemistryError as exc:
            check(keyword in str(exc), f"配平失败提示 {args}：{exc}")
        else:
            raise AssertionError(f"应配平失败：{args}")

    equation = chemistry.balance_equation("H2 + O2", "H2O")
    check(equation.coefficient_for("H2") == 2, "H2 系数 2")
    check(equation.coefficient_for("H2O") == 2, "H2O 系数 2")

    result = chemistry.calculate_mass("H2", "4g", "H2O", "", equation)
    check(result.result_text() == "36 g", f"H2 4g 生成 H2O 36g：{result.result_text()}")
    check("2×18" in result.steps_text(), "计算过程含系数与相对分子质量")
    result = chemistry.calculate_mass("H2O", "36g", "O2", "", equation)
    check(result.result_text() == "32 g", f"H2O 36g 对应 O2 32g：{result.result_text()}")
    result = chemistry.calculate_mass("H2", "", "O2", "0.032kg", equation)
    check(result.result_text() == "0.004 kg", f"保留 kg 单位：{result.result_text()}")
    result = chemistry.calculate_mass("H2", "4克", "H2O", "", equation)
    check(result.result_text() == "36 g", "中文单位「克」")
    check(chemistry.format_exact(F(1, 3)) == "1/3", "除不尽写成最简分数")
    check(chemistry.format_exact(F(1, 2)) == "0.5", "有限小数保留小数")
    frac_equation = chemistry.balance_equation("CH4 + O2", "CO2 + H2O")
    frac = chemistry.calculate_mass("H2O", "1g", "CH4", "", frac_equation)
    check(frac.result_text() == "4/9 g", f"分数结果：{frac.result_text()}")
    check("4/9" in frac.steps_text(), f"过程也写分数：{frac.steps_text()}")

    for args, keyword in (
        (("H2", "4g", "H2O", "18g"), "只能填写其中一个质量"),
        (("H2", "", "H2O", ""), "其中一个质量框"),
        (("H2", "0g", "H2O", ""), "大于 0"),
        (("H2", "4ml", "H2O", ""), "不支持的质量单位"),
        (("H2", "4g", "CO2", ""), "不在已配平的方程式"),
        (("H2", "4g", "H2O", ""), None),
    ):
        if keyword is None:
            continue
        try:
            chemistry.calculate_mass(*args, equation)
        except chemistry.ChemistryError as exc:
            check(keyword in str(exc), f"质量计算错误提示 {args}：{exc}")
        else:
            raise AssertionError(f"应计算失败：{args}")
    try:
        chemistry.calculate_mass("H2", "4g", "H2O", "", None)
    except chemistry.ChemistryError as exc:
        check("先在上方配平" in str(exc), f"未配平提示：{exc}")
    else:
        raise AssertionError("未配平时应提示先配平")

    # elements.json 校验
    try:
        chemistry.parse_elements({"elements": [{"symbol": "H", "name": "氢", "atomic_number": 1, "mass": "1"}, {"symbol": "H", "name": "氢", "atomic_number": 1, "mass": "1"}]})
    except chemistry.ChemistryError as exc:
        check("重复" in str(exc), f"重复元素被拒绝：{exc}")
    else:
        raise AssertionError("重复元素应校验失败")
    try:
        chemistry.parse_elements({"elements": [{"symbol": "Na", "name": "钠", "atomic_number": 0, "mass": "-1"}]})
    except chemistry.ChemistryError as exc:
        check("atomic_number" in str(exc) and "大于 0" in str(exc), f"元素字段校验：{exc}")
    else:
        raise AssertionError("非法元素字段应校验失败")


def main() -> int:
    for function in (
        test_numbers,
        test_units,
        test_equations,
        test_chain,
        test_circuit_formulas,
        test_library_roundtrip,
        test_command,
        test_inequality,
        test_functions,
        test_chemistry,
    ):
        function()
        print(f"  ok  {function.__name__}")
    print(f"全部 {CHECKS} 项断言通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
