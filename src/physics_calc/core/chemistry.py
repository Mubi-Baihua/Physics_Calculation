"""化学方程式相关计算：元素表、化学式解析、方程式配平与质量计算。

数据来自 ``elements.json``（与公式/单位/变量一样保存在用户数据目录，可在界面里
编辑）。本模块不依赖任何 GUI 框架，桌面端与手机端共用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from math import gcd

from . import storage
from .numbers import format_decimal, fraction_text, parse_number


class ChemistryError(Exception):
    """化学数据或计算错误；``details`` 逐条列出所有问题。"""

    def __init__(self, message: str, details: list[str] | None = None):
        super().__init__(message)
        self.details = list(details) if details else [message]


# ---------------------------------------------------------------------------
# 元素表（elements.json）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Element:
    symbol: str
    name: str
    atomic_number: int
    mass: Fraction


_SYMBOL_RE = re.compile(r"^[A-Z][a-z]{0,2}$")


def parse_elements(data: dict) -> dict[str, Element]:
    """校验 elements.json 并返回 ``symbol -> Element``。"""
    if not isinstance(data, dict):
        raise ChemistryError("elements.json 的顶层必须是对象")
    raw = data.get("elements")
    if not isinstance(raw, list):
        raise ChemistryError("elements.json 需要 elements 数组")
    errors: list[str] = []
    table: dict[str, Element] = {}
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            errors.append(f"元素表第 {index} 行不是对象")
            continue
        symbol = str(item.get("symbol", "")).strip()
        name = str(item.get("name", "")).strip()
        if not symbol:
            errors.append(f"元素表第 {index} 行缺少 symbol")
            continue
        if not _SYMBOL_RE.match(symbol):
            errors.append(f"元素符号「{symbol}」格式不正确（如 H、Na）")
            continue
        if symbol in table:
            errors.append(f"元素「{symbol}」重复定义")
            continue
        if not name:
            errors.append(f"元素「{symbol}」缺少 name")
            continue
        raw_number = item.get("atomic_number")
        if isinstance(raw_number, bool) or not isinstance(raw_number, (int, str)):
            errors.append(f"元素「{symbol}」的 atomic_number 必须是正整数")
            continue
        try:
            atomic_number = int(str(raw_number).strip())
        except ValueError:
            errors.append(f"元素「{symbol}」的 atomic_number 必须是正整数")
            continue
        if atomic_number <= 0:
            errors.append(f"元素「{symbol}」的 atomic_number 必须大于 0")
            continue
        raw_mass = item.get("mass")
        if raw_mass in (None, ""):
            errors.append(f"元素「{symbol}」缺少 mass")
            continue
        try:
            mass = parse_number(str(raw_mass))
        except ValueError:
            errors.append(f"元素「{symbol}」的相对原子质量 {raw_mass} 无法识别")
            continue
        if mass <= 0:
            errors.append(f"元素「{symbol}」的相对原子质量必须大于 0")
            continue
        table[symbol] = Element(symbol, name, atomic_number, mass)
    if errors:
        raise ChemistryError("\n".join(errors), errors)
    if not table:
        raise ChemistryError("elements.json 里没有任何元素")
    return table


_CURRENT_ELEMENTS: dict[str, Element] | None = None


def load_elements() -> dict[str, Element]:
    return parse_elements(storage.read_user("elements"))


def get_elements() -> dict[str, Element]:
    global _CURRENT_ELEMENTS
    if _CURRENT_ELEMENTS is None:
        _CURRENT_ELEMENTS = load_elements()
    return _CURRENT_ELEMENTS


def set_elements(elements: dict[str, Element]) -> None:
    global _CURRENT_ELEMENTS
    _CURRENT_ELEMENTS = elements


def reload_elements() -> dict[str, Element]:
    elements = load_elements()
    set_elements(elements)
    return elements


# ---------------------------------------------------------------------------
# 化学式解析
# ---------------------------------------------------------------------------
_FULLWIDTH = {
    "（": "(",
    "）": ")",
    "［": "[",
    "］": "]",
    "＋": "+",
    "＝": "=",
    "　": "",
    "•": "·",
    "．": "·",
    "⋅": "·",
    "*": "·",
    "×": "·",
}
_TRANSLATE = str.maketrans(
    {
        **{chr(0xFF10 + i): str(i) for i in range(10)},  # ０-９
        **{chr(0x2080 + i): str(i) for i in range(10)},  # ₀-₉
        **_FULLWIDTH,
    }
)


def normalize_formula_text(text: str) -> str:
    """去掉空白、统一全角字符/下标/括号/结晶水圆点。"""
    return "".join(str(text or "").translate(_TRANSLATE).split())


_SUBSCRIPT = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def pretty_formula(formula: str) -> str:
    """显示用化学式：把下标数字写到右下角（如 H₂O、Fe₃O₄、CuSO₄·5H₂O）。

    化学式前的系数、结晶水圆点后的系数保持正常大小，不写成下标。
    """
    text = normalize_formula_text(formula)
    if not text:
        return ""
    match = re.match(r"^(\d+)(.*)$", text)
    coefficient, body = (match.group(1), match.group(2)) if match else ("", text)
    out: list[str] = [coefficient]
    after_dot = False
    for char in body:
        if char == "·":
            after_dot = True
            out.append(char)
        elif char.isdigit():
            out.append(char if after_dot else char.translate(_SUBSCRIPT))
        else:
            after_dot = False
            out.append(char)
    return "".join(out)


def pretty_term(coefficient: int, formula: str) -> str:
    """显示用「系数 + 化学式」：系数正常写，化学式下标写到右下角。"""
    return f"{coefficient if coefficient != 1 else ''}{pretty_formula(formula)}"


class _FormulaParser:
    def __init__(self, text: str, elements: dict[str, Element], original: str):
        self.s = text
        self.pos = 0
        self.elements = elements
        self.original = original

    def parse(self) -> dict[str, int]:
        counts = self._sequence(stop=None)
        if self.pos != len(self.s):
            raise ChemistryError(f"化学式「{self.original}」无法识别")
        if not counts:
            raise ChemistryError(f"化学式「{self.original}」里没有元素")
        return counts

    def _sequence(self, stop: str | None) -> dict[str, int]:
        counts: dict[str, int] = {}
        while self.pos < len(self.s):
            ch = self.s[self.pos]
            if stop is not None and ch == stop:
                return counts
            if ch in ")]":
                raise ChemistryError(f"化学式「{self.original}」的括号不匹配")
            if ch in "([":
                close = ")" if ch == "(" else "]"
                self.pos += 1
                inner = self._sequence(stop=close)
                if self.pos >= len(self.s) or self.s[self.pos] != close:
                    raise ChemistryError(f"化学式「{self.original}」的括号不匹配")
                self.pos += 1
                if not inner:
                    raise ChemistryError(f"化学式「{self.original}」的括号里没有元素")
                multiplier = self._number()
                for symbol, count in inner.items():
                    counts[symbol] = counts.get(symbol, 0) + count * multiplier
                continue
            if ch.isupper():
                start = self.pos
                self.pos += 1
                while self.pos < len(self.s) and self.s[self.pos].islower():
                    self.pos += 1
                symbol = self.s[start : self.pos]
                if symbol not in self.elements:
                    raise ChemistryError(
                        f"未知元素「{symbol}」（化学式「{self.original}」），"
                        "可在 elements.json 中补充"
                    )
                count = self._number()
                counts[symbol] = counts.get(symbol, 0) + count
                continue
            if ch.isdigit():
                raise ChemistryError(f"化学式「{self.original}」里的数字位置不正确")
            hint = ""
            if ch.islower():
                hint = "；元素符号首字母需要大写（如 Na、Cl）"
            raise ChemistryError(f"化学式「{self.original}」无法识别字符「{ch}」{hint}")
        if stop is not None:
            raise ChemistryError(f"化学式「{self.original}」的括号不匹配")
        return counts

    def _number(self) -> int:
        start = self.pos
        while self.pos < len(self.s) and self.s[self.pos].isdigit():
            self.pos += 1
        if start == self.pos:
            return 1
        value = int(self.s[start : self.pos])
        if value <= 0:
            raise ChemistryError(f"化学式「{self.original}」里的个数必须大于 0")
        return value


def parse_formula(formula: str, elements: dict[str, Element] | None = None) -> dict[str, int]:
    """解析化学式，返回 ``元素符号 -> 原子个数``（支持括号与结晶水）。"""
    table = elements if elements is not None else get_elements()
    original = (formula or "").strip()
    s = normalize_formula_text(original)
    if not s:
        raise ChemistryError("化学式不能为空")
    if s[0].isdigit():
        raise ChemistryError(f"化学式「{original}」前面不能带系数，请只填写化学式")
    parts = s.split("·")
    total: dict[str, int] = {}
    for index, part in enumerate(parts):
        if not part:
            raise ChemistryError(f"化学式「{original}」的结晶水写法不完整")
        multiplier = 1
        if index > 0:
            match = re.match(r"(\d+)(.*)$", part)
            if match:
                multiplier = int(match.group(1))
                if multiplier <= 0:
                    raise ChemistryError(f"化学式「{original}」里的系数必须大于 0")
                part = match.group(2)
                if not part:
                    raise ChemistryError(f"化学式「{original}」的结晶水写法不完整")
        counts = _FormulaParser(part, table, original).parse()
        for symbol, count in counts.items():
            total[symbol] = total.get(symbol, 0) + count * multiplier
    return total


def split_coefficient(term: str) -> tuple[int, str]:
    """把「2H2O」拆成 ``(2, "H2O")``；没有系数时返回 ``(1, 化学式)``。"""
    s = normalize_formula_text(term)
    if not s:
        raise ChemistryError("化学式不能为空")
    match = re.match(r"^(\d+)(.*)$", s)
    if not match:
        return 1, s
    coefficient = int(match.group(1))
    rest = match.group(2)
    if coefficient <= 0:
        raise ChemistryError(f"系数必须大于 0：{term}")
    if not rest:
        raise ChemistryError(f"「{term}」缺少化学式")
    return coefficient, rest


def formula_mass(formula: str, elements: dict[str, Element] | None = None) -> Fraction:
    """相对分子质量（单质同样适用）：各元素相对原子质量 × 原子个数之和。"""
    table = elements if elements is not None else get_elements()
    _, pure = split_coefficient(formula)
    counts = parse_formula(pure, table)
    total = Fraction(0)
    for symbol, count in counts.items():
        total += table[symbol].mass * count
    return total


def format_number(value: Fraction) -> str:
    return format_decimal(value, 8)


def format_exact(value: Fraction) -> str:
    """按主程序习惯显示数值：整数/有限小数写十进制，除不尽时写最简分数。

    与主程序的「分数」列一致，括号、根号等符号（若出现在输入里）原样保留。
    """
    f = value if isinstance(value, Fraction) else Fraction(value)
    denominator = f.denominator
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    if denominator == 1:
        return format_number(f)
    return fraction_text(f) or format_number(f)


# ---------------------------------------------------------------------------
# 方程式配平
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class BalancedEquation:
    """配平结果：两边各物质的系数与化学式。"""

    reactants: tuple[tuple[int, str], ...]
    products: tuple[tuple[int, str], ...]

    def side_text(self, items: tuple[tuple[int, str], ...]) -> str:
        return " + ".join(
            pretty_term(coefficient, formula) for coefficient, formula in items
        )

    def text(self) -> str:
        return f"{self.side_text(self.reactants)} = {self.side_text(self.products)}"

    def coefficient_for(self, formula: str) -> int | None:
        wanted = normalize_formula_text(split_coefficient(formula)[1])
        for coefficient, item in (*self.reactants, *self.products):
            if item == wanted:
                return coefficient
        return None

    def species(self) -> list[str]:
        result: list[str] = []
        for _, item in (*self.reactants, *self.products):
            if item not in result:
                result.append(item)
        return result


_ARROW_RE = re.compile(r"→|->|=>|＝|=")


def split_equation(text: str) -> tuple[str, str]:
    """按箭头（→、=、->、=>）把方程式拆成反应物与生成物。"""
    s = str(text or "").strip()
    arrows = list(_ARROW_RE.finditer(s))
    if not arrows:
        raise ChemistryError("化学方程式需要用箭头（→、= 或 ->）分隔反应物和生成物")
    if len(arrows) > 1:
        raise ChemistryError("化学方程式里只能有一个箭头")
    arrow = arrows[0]
    left = s[: arrow.start()].strip()
    right = s[arrow.end() :].strip()
    if not left or not right:
        raise ChemistryError("箭头两边都需要填写物质")
    return left, right


def _parse_terms(side: str, elements: dict[str, Element], label: str) -> list[tuple[str, dict[str, int]]]:
    """解析一边的物质（+ 分隔）；返回 [(化学式, 原子个数)]，相同化学式合并。"""
    text = normalize_formula_text(side)
    if not text:
        raise ChemistryError(f"{label}不能为空")
    raw_terms = [part for part in text.split("+")]
    if any(not part for part in raw_terms):
        raise ChemistryError(f"{label}里有空的物质，请检查「+」的位置")
    result: list[tuple[str, dict[str, int]]] = []
    index_of: dict[str, int] = {}
    for term in raw_terms:
        _, formula = split_coefficient(term)
        counts = parse_formula(formula, elements)
        if formula in index_of:
            merged = result[index_of[formula]][1]
            for symbol, count in counts.items():
                merged[symbol] = merged.get(symbol, 0) + count
            continue
        index_of[formula] = len(result)
        result.append((formula, counts))
    return result


def _null_vector(matrix: list[list[Fraction]], ncols: int) -> list[Fraction]:
    """求齐次线性方程组的 1 维解空间；返回一个非零解向量，无解/多解时抛错。"""
    rows = [list(map(Fraction, row)) for row in matrix]
    pivot_columns: list[int] = []
    pivot_row = 0
    for column in range(ncols):
        found = None
        for r in range(pivot_row, len(rows)):
            if rows[r][column] != 0:
                found = r
                break
        if found is None:
            continue
        rows[pivot_row], rows[found] = rows[found], rows[pivot_row]
        divisor = rows[pivot_row][column]
        rows[pivot_row] = [value / divisor for value in rows[pivot_row]]
        for r in range(len(rows)):
            if r == pivot_row or rows[r][column] == 0:
                continue
            factor = rows[r][column]
            rows[r] = [
                value - factor * base
                for value, base in zip(rows[r], rows[pivot_row])
            ]
        pivot_columns.append(column)
        pivot_row += 1
        if pivot_row == len(rows):
            break
    free_columns = [c for c in range(ncols) if c not in pivot_columns]
    if not free_columns:
        raise ChemistryError("无法配平：反应前后元素不守恒，没有配平解")
    if len(free_columns) > 1:
        raise ChemistryError("无法唯一配平：这些物质之间存在多组独立反应")
    free = free_columns[0]
    vector = [Fraction(0)] * ncols
    vector[free] = Fraction(1)
    for r, column in enumerate(pivot_columns):
        vector[column] = -rows[r][free]
    return vector


def _lcm(a: int, b: int) -> int:
    return abs(a * b) // gcd(a, b) if a and b else 0


def balance_equation(
    reactants: str,
    products: str = "",
    elements: dict[str, Element] | None = None,
) -> BalancedEquation:
    """配平化学方程式：反应物/生成物各自用 ``+`` 分隔。

    第二个参数留空时也可以把整条式子（含 →、= 或 ->）写在第一个参数里。
    """
    table = elements if elements is not None else get_elements()
    left_text = (reactants or "").strip()
    right_text = (products or "").strip()
    if not left_text and not right_text:
        raise ChemistryError("请填写化学方程式")
    if not right_text and _ARROW_RE.search(left_text):
        left_text, right_text = split_equation(left_text)
    else:
        if _ARROW_RE.search(left_text) or _ARROW_RE.search(right_text):
            raise ChemistryError("箭头请只用来分隔两侧，不要写进反应物或生成物框")
    if not left_text:
        raise ChemistryError("反应物不能为空")
    if not right_text:
        raise ChemistryError("生成物不能为空")

    left_terms = _parse_terms(left_text, table, "反应物")
    right_terms = _parse_terms(right_text, table, "生成物")
    species = left_terms + right_terms
    ncols = len(species)
    signs = [1] * len(left_terms) + [-1] * len(right_terms)

    element_order: list[str] = []
    for _, counts in species:
        for symbol in counts:
            if symbol not in element_order:
                element_order.append(symbol)
    matrix = [
        [
            Fraction(signs[col] * species[col][1].get(symbol, 0))
            for col in range(ncols)
        ]
        for symbol in element_order
    ]
    vector = _null_vector(matrix, ncols)
    if any(value == 0 for value in vector):
        zero = [species[i][0] for i, value in enumerate(vector) if value == 0]
        raise ChemistryError(f"无法配平：{'、'.join(zero)} 没有参与反应（元素不守恒）")
    positive = [value > 0 for value in vector]
    if not (all(positive) or not any(positive)):
        raise ChemistryError("无法配平：找不到各项系数均为正整数的方案")
    if not any(positive):
        vector = [-value for value in vector]

    common_denominator = 1
    for value in vector:
        common_denominator = _lcm(common_denominator, value.denominator)
    integers = [int(value * common_denominator) for value in vector]
    common_gcd = 0
    for value in integers:
        common_gcd = gcd(common_gcd, abs(value))
    if common_gcd > 1:
        integers = [value // common_gcd for value in integers]

    count_left = len(left_terms)
    balanced_reactants = tuple(
        (integers[i], left_terms[i][0]) for i in range(count_left)
    )
    balanced_products = tuple(
        (integers[count_left + i], right_terms[i][0]) for i in range(len(right_terms))
    )
    return BalancedEquation(balanced_reactants, balanced_products)


# ---------------------------------------------------------------------------
# 质量计算（化学方程式计算）
# ---------------------------------------------------------------------------
_MASS_UNITS = {
    "": "g",
    "g": "g",
    "kg": "kg",
    "mg": "mg",
    "t": "t",
    "克": "g",
    "千克": "kg",
    "公斤": "kg",
    "毫克": "mg",
    "吨": "t",
}
_MASS_RE = re.compile(
    r"^([0-9]+(?:\.[0-9]+)?(?:/[0-9]+(?:\.[0-9]+)?)?)([A-Za-z\u4e00-\u9fff]*)$"
)


def parse_mass_text(text: str) -> tuple[Fraction, str]:
    """解析「36g」「0.036 kg」「18克」这类带单位（可省略，默认 g）的质量。"""
    original = (text or "").strip()
    s = "".join(original.split())
    if not s:
        raise ChemistryError("质量不能为空")
    match = _MASS_RE.match(s)
    if not match:
        raise ChemistryError(f"无法识别质量「{original}」，请写成「36g」或「36 g」")
    value = parse_number(match.group(1))
    if value <= 0:
        raise ChemistryError("质量必须大于 0")
    unit_text = match.group(2)
    unit = _MASS_UNITS.get(unit_text.lower())
    if unit is None:
        raise ChemistryError(
            f"不支持的质量单位「{unit_text}」，可用 g、kg、mg、t"
        )
    return value, unit


@dataclass(frozen=True)
class MassCalculation:
    """已知一种物质的质量，按配平后的系数求另一种物质的质量。"""

    equation: BalancedEquation
    known_formula: str
    known_coefficient: int
    known_mr: Fraction
    known_mass: Fraction
    unknown_formula: str
    unknown_coefficient: int
    unknown_mr: Fraction
    unknown_mass: Fraction
    unit: str

    def result_text(self) -> str:
        return f"{format_exact(self.unknown_mass)} {self.unit}"

    def decimal_text(self) -> str:
        """结果的小数形式（与主程序「数值」列一致）。"""
        return format_decimal(self.unknown_mass)

    def exact_fraction_text(self) -> str:
        """结果的最简分数形式；整数时为占位符「—」（与主程序「分数」列一致）。"""
        return fraction_text(self.unknown_mass) or "—"

    def expression_text(self) -> str:
        """只写换算算式本身（不含「m(…) =」和最终结果），适合放进表格单元格。"""
        return (
            f"{format_exact(self.known_mass)} {self.unit} × "
            f"({self.unknown_coefficient}×{format_exact(self.unknown_mr)}) ÷ "
            f"({self.known_coefficient}×{format_exact(self.known_mr)})"
        )

    def steps_text(self) -> str:
        return (
            f"m({pretty_formula(self.unknown_formula)}) = "
            f"{self.expression_text()} = {self.result_text()}"
        )


def _formula_for_mass(text: str, elements: dict[str, Element]) -> tuple[str, Fraction]:
    original = (text or "").strip()
    if not original:
        raise ChemistryError("请填写化学式")
    _, formula = split_coefficient(original)
    counts = parse_formula(formula, elements)
    mass = Fraction(0)
    for symbol, count in counts.items():
        mass += elements[symbol].mass * count
    return formula, mass


def calculate_mass(
    formula_a: str,
    mass_a_text: str,
    formula_b: str,
    mass_b_text: str,
    balanced: BalancedEquation | None,
    elements: dict[str, Element] | None = None,
) -> MassCalculation:
    """根据已配平的方程式，由一种物质的质量求另一种物质的质量。

    两个化学式都要填写，质量只填其中一个（另一个留空）。
    """
    if balanced is None:
        raise ChemistryError("请先在上方配平化学方程式")
    table = elements if elements is not None else get_elements()
    if not (formula_a or "").strip() or not (formula_b or "").strip():
        raise ChemistryError("请填写两个化合物的化学式")
    pure_a, mr_a = _formula_for_mass(formula_a, table)
    pure_b, mr_b = _formula_for_mass(formula_b, table)
    coef_a = balanced.coefficient_for(pure_a)
    if coef_a is None:
        raise ChemistryError(f"「{pure_a}」不在已配平的方程式（{balanced.text()}）中")
    coef_b = balanced.coefficient_for(pure_b)
    if coef_b is None:
        raise ChemistryError(f"「{pure_b}」不在已配平的方程式（{balanced.text()}）中")

    has_a = bool((mass_a_text or "").strip())
    has_b = bool((mass_b_text or "").strip())
    if not has_a and not has_b:
        raise ChemistryError("请在其中一个质量框里填写质量（如 36g），另一个留空")
    if has_a and has_b:
        raise ChemistryError("只能填写其中一个质量，另一个请留空")

    if has_a:
        known_mass, unit = parse_mass_text(mass_a_text)
        known = (pure_a, coef_a, mr_a)
        unknown = (pure_b, coef_b, mr_b)
    else:
        known_mass, unit = parse_mass_text(mass_b_text)
        known = (pure_b, coef_b, mr_b)
        unknown = (pure_a, coef_a, mr_a)

    unknown_mass = (
        known_mass
        * Fraction(unknown[1] * unknown[2])
        / Fraction(known[1] * known[2])
    )
    return MassCalculation(
        equation=balanced,
        known_formula=known[0],
        known_coefficient=known[1],
        known_mr=known[2],
        known_mass=known_mass,
        unknown_formula=unknown[0],
        unknown_coefficient=unknown[1],
        unknown_mr=unknown[2],
        unknown_mass=unknown_mass,
        unit=unit,
    )
