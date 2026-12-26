"""输入行解析与执行。

分隔符一律用半角标点（全角会自动转换）：

    ,    分隔已知量           U=6V,R=4Ω
    ;    联立求解             x+y=3;x-y=1
    =    赋值或方程           I=U/R    2x+3=7
    =I   指定要求解的量       U=6V,R=4Ω,=I
    >    单位换算             6V > mV

空格只作视觉分隔，可随便打；``²``/``³`` 也能直接写。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from fractions import Fraction

from .expr import (
    SolveError,
    evaluate,
    node_text,
    parse_equation,
    parse_expression,
    solve_equation,
    variables,
)
from .radical import radical_text
from .library import (
    Formula,
    from_si,
    get_library,
    resolve_unit,
    to_si,
    var_name,
)
from .inequality import (
    Interval,
    describe_intervals,
    find_operator,
    intersect_intervals,
    solve_inequality_intervals,
    solve_inequality_nodes,
)
from .numbers import format_decimal, fraction_text, parse_number
from .solver import possible_next, solve_chain

_SUBSCRIPT = "₀₁₂₃₄₅₆₇₈₉"
_SYMBOL_RE = re.compile(r"^[A-Za-zΔ][A-Za-z0-9_]{0,4}$")
_ARROWS = ("->", "→", ">")
_FULLWIDTH_MAP = {
    "。": ".",
    "、": ",",
    "−": "-",
    "–": "-",
    "—": "-",
    "：": ":",
    "（": "(",
    "）": ")",
    "＜": "<",
    "＞": ">",
    "～": "~",
    "×": "×",
}


def subscript(number: int) -> str:
    return "".join(_SUBSCRIPT[int(char)] for char in str(number))


def normalize_input(text: str) -> str:
    """全角转半角，中文标点转成对应半角符号。"""
    chars: list[str] = []
    for char in text or "":
        code = ord(char)
        if code == 0x3000:  # 全角空格
            chars.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:  # ！ 到 ～
            chars.append(chr(code - 0xFEE0))
        else:
            chars.append(char)
    result = "".join(chars)
    for source, target in _FULLWIDTH_MAP.items():
        result = result.replace(source, target)
    return result


# ---------------------------------------------------------------------------
# 结果行
# ---------------------------------------------------------------------------
@dataclass
class ResultRow:
    """表格里的一行：一个物理量（或一个解）的数值。"""

    symbol: str
    name: str
    value: Fraction
    unit: str = ""
    dimension: str = ""
    source: str = ""
    detail: str = ""
    exact: bool = True
    is_known: bool = False
    is_target: bool = False
    value_si: Fraction | None = None
    text: str = ""
    #: 精确的根式写法（√8 -> 2√2、sin45 -> √2/2），显示在「分数」列
    exact_text: str = ""

    @property
    def decimal(self) -> str:
        if self.text:
            return self.text
        text = format_decimal(self.value)
        return text if self.exact else f"≈{text}"

    @property
    def fraction(self) -> str:
        return self.exact_text or fraction_text(self.value) or ""

    def line(self) -> str:
        unit = f" {self.unit}" if self.unit else ""
        if not self.symbol:  # 纯算式（√2、sin30）没有物理量符号，别写成「 = 4」
            return f"{self.decimal}{unit}"
        return f"{self.symbol} = {self.decimal}{unit}"


@dataclass
class Assignment:
    """给一个字母定的值：值为国际单位下的数值，单位只用于显示与求和。"""

    letter: str
    value_si: Fraction
    unit: str = ""
    dimension: str = ""

    def __post_init__(self) -> None:
        # 兼容旧写法：第三位曾传量纲，这里纠正成单位，避免按量纲名换算时报错
        library = get_library()
        if self.unit and self.unit not in library.units:
            self.unit = ""
        if self.unit and not self.dimension:
            self.dimension = library.units[self.unit].dimension

    def display_value(self) -> Fraction:
        return from_si(self.value_si, self.unit) if self.unit else self.value_si


@dataclass
class Ambiguity:
    """只写了数值和单位（或字母），但对应的物理量不唯一。"""

    index: int
    token: str
    value: Fraction
    unit: str
    dimension: str
    candidates: list[str]
    chosen: str

    def describe(self) -> str:
        return f"{self.token} 对应"


@dataclass
class Pending:
    """等待上下文确定归属的「数值 + 单位」，等整行解析完再决定。"""

    index: int
    token: str
    value: Fraction
    unit: str
    dimension: str
    candidates: list[str]


@dataclass
class Command:
    raw: str
    known: dict[str, Fraction] = field(default_factory=dict)
    known_source: dict[str, str] = field(default_factory=dict)
    labels: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)
    equations: list[str] = field(default_factory=list)
    inequalities: list[str] = field(default_factory=list)
    expressions: list[str] = field(default_factory=list)
    sums: list[tuple[str, Fraction, str]] = field(default_factory=list)
    ambiguities: list[Ambiguity] = field(default_factory=list)
    #: 整行里自己定义的字母变量，例如 x=1A
    variables: dict[str, Assignment] = field(default_factory=dict)
    #: 等待上下文确定的「数值 + 单位」
    pending: list[Pending] = field(default_factory=list)
    #: 已赋值符号各自的单位（来自「赋给字母」或变量面板），显示时优先于库里的默认单位
    scope_units: dict[str, str] = field(default_factory=dict)
    system: bool = False
    conversion: tuple[Fraction, str, list[str]] | None = None
    error: str | None = None

    @property
    def equation(self) -> bool:
        return bool(self.equations)

    @property
    def empty(self) -> bool:
        return (
            not self.known
            and not self.targets
            and not self.equations
            and not self.inequalities
            and not self.expressions
            and not self.sums
            and not self.ambiguities
            and not self.variables
            and not self.pending
            and self.conversion is None
            and not self.error
        )


@dataclass
class Outcome:
    kind: str
    command: Command
    rows: list[ResultRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    env: dict[str, Fraction] = field(default_factory=dict)
    #: 同一个量有多条算式可算时列在这里：symbol -> [(equation, pretty, 值), ...]
    #: 顺序固定为公式库里的顺序，不随用户选择变化
    choices: dict[str, list[tuple[str, str, Fraction]]] = field(default_factory=dict)
    #: 每个多算法量当前实际采用的是哪条算式：symbol -> equation
    picks: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        if self.error:
            return self.error
        if self.kind == "convert":
            return "、".join(row_line(row) for row in self.rows[:4])
        derived = [row for row in self.rows if not row.is_known]
        if not derived:
            return "未推出新的物理量"
        text = "、".join(row.line() for row in derived[:3])
        return text + (" 等" if len(derived) > 3 else "")


def row_line(row: ResultRow) -> str:
    unit = f" {row.unit}" if row.unit else ""
    return f"{row.decimal}{unit}"


# ---------------------------------------------------------------------------
# 词法小工具
# ---------------------------------------------------------------------------
def is_symbol(text: str) -> bool:
    if not text:
        return False
    library = get_library()
    if text in library.variables:
        return True
    if text in library.units:
        return False
    return bool(_SYMBOL_RE.match(text))


def match_unit(text: str) -> str | None:
    found = resolve_unit(text, list(get_library().units))
    return found[0] if found else None


def _as_fraction(value) -> Fraction:
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(str(value))


def _number(text: str, env: dict[str, Fraction] | None):
    if not text:
        return None
    try:
        return parse_number(text)
    except Exception:  # noqa: BLE001
        pass
    if env:
        try:
            return _as_fraction(evaluate(parse_expression(text), env))
        except Exception:  # noqa: BLE001
            return None
    return None


def _literal(text: str, env: dict[str, Fraction] | None) -> Fraction | None:
    """把一段纯数值算式算出来；不成立时返回 None。"""
    try:
        return _as_fraction(evaluate(parse_expression(text), env or {}))
    except Exception:  # noqa: BLE001
        return None


def _why_not_expression(text: str, env: dict[str, Fraction] | None) -> str | None:
    """算式算不出来时，把真正的理由（比如 tan 90° 没有定义）捞出来。"""
    try:
        evaluate(parse_expression(text), env or {})
    except SolveError as exc:
        return str(exc)
    except Exception:  # noqa: BLE001
        return None
    return None


def _split_terms(text: str) -> list[tuple[int, str]]:
    """按最外层 + - 切分，例如 123a+2a -> [(1,'123a'), (1,'2a')]。"""
    terms: list[tuple[int, str]] = []
    depth = 0
    sign = 1
    start = 0
    for index, char in enumerate(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char in "+-" and depth == 0:
            if index == 0 or text[index - 1] in "+-*/^(":
                # 前导或连续符号，只影响符号位
                if index == 0:
                    sign = -1 if char == "-" else 1
                    start = 1
                elif char == "-":
                    sign = -sign
                continue
            if char == "-" and text[index - 1] in "eE":
                continue  # 科学计数法 1e-3
            terms.append((sign, text[start:index]))
            sign = -1 if char == "-" else 1
            start = index + 1
    terms.append((sign, text[start:]))
    return [(s, term) for s, term in terms if term.strip()]


def _term_with_unit(token: str, env, units) -> tuple[Fraction, str, str] | None:
    """把一项解析成 ``(国际单位值, 单位, 量纲)``：``2m``、已赋值的 ``x`` 都认。"""
    library = get_library()
    token = token.strip()
    if not token:
        return None
    if units and token in units and env and token in env:
        unit = units[token]
        if unit in library.units:
            return _as_fraction(env[token]), unit, library.units[unit].dimension
    parsed = split_value_unit(token, env)
    if parsed is None or not parsed[1]:
        return None
    value, unit = parsed
    return to_si(value, unit), unit, library.units[unit].dimension


def _sum_with_units(text: str, env, units=None):
    """同量纲的加减：``123a+2a`` -> 125 A，``x+b`` 也按各自单位相加。"""
    terms = _split_terms(text)
    if len(terms) < 2:
        return None
    library = get_library()
    total = Fraction(0)
    dimension: str | None = None
    display_unit = ""
    for sign, term in terms:
        item = _term_with_unit(term, env, units)
        if item is None:
            return None
        value_si, unit, found = item
        if dimension is None:
            dimension, display_unit = found, unit
        elif found != dimension:
            return (
                f"不同物理量不能相加减："
                f"{library.units[display_unit].symbol} 与 {library.units[unit].symbol}。"
            )
        total += sign * value_si
    return total, display_unit


def _expression_unit(clause: str, env, units) -> str:
    """算式中只引用了一个带单位的字母时，结果沿用它单位，例如 x*2。"""
    if not units or not env:
        return ""
    try:
        node = parse_expression(clause)
    except SolveError:
        return ""
    used = [symbol for symbol in variables(node) if symbol in units]
    if len(used) != 1:
        return ""
    letter = used[0]
    # 只对线性用法成立：同一个字母只出现一次，且没有乘方
    if "^" in clause or clause.count(letter) != 1:
        return ""
    return units[letter]


def split_value_unit(text: str, env: dict[str, Fraction] | None = None):
    """``6V`` -> ``(6, "V")``；``1×10³kg/m³`` 也认；纯数字返回空单位。"""
    raw = (text or "").replace(",", "").strip()
    if not raw:
        return None
    for cut in range(len(raw), 0, -1):
        head, tail = raw[:cut], raw[cut:]
        value = _number(head, env)
        if value is None:
            continue
        if not tail:
            return value, ""
        unit = match_unit(tail)
        if unit:
            return value, unit
    return None


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
def parse_command(
    text: str,
    env: dict[str, Fraction] | None = None,
    choices: dict[int, str] | None = None,
    units: dict[str, str] | None = None,
) -> Command:
    raw = normalize_input(text).strip()
    command = Command(raw=raw)
    if not raw:
        return command

    if "->" in raw or "→" in raw:
        return _parse_conversion(raw, "->" if "->" in raw else "→", env)
    if ">" in raw or "<" in raw:
        if ">" in raw and "<" not in raw and ">=" not in raw:
            converted = _parse_conversion(raw, ">", env)
            if converted.conversion is not None:
                return converted
        # 剩下的当不等式处理

    compact = re.sub(r"\s+", "", raw)
    if not compact:
        return command

    # 本行里定义的字母变量对后面的分句立刻生效，例如 x=1A,b=2A,x+b
    scope: dict[str, Fraction] = dict(env or {})
    scope_units: dict[str, str] = dict(units or {})
    groups = [group for group in compact.split(";") if group]
    command.system = len(groups) > 1
    index = 0
    for group in groups:
        for clause in group.split(","):
            if not clause:
                continue
            if not _parse_clause(command, clause, scope, index, choices, scope_units):
                return command
            for letter, item in command.variables.items():
                scope[letter] = item.value_si
                if item.unit:
                    scope_units[letter] = item.unit
            index += 1
    _resolve_pending(command, choices)
    command.scope_units = dict(scope_units)
    # 字母变量统一小写；若用户按大写物理量符号输入，也让它沿用赋值时的单位
    for key, unit in list(command.scope_units.items()):
        if len(key) == 1 and key.islower():
            upper = key.upper()
            if upper in get_library().variables:
                command.scope_units.setdefault(upper, unit)
    return command


def _related_candidates(candidates: list[str], known: dict[str, Fraction]) -> list[str]:
    """只留下与本行已知量出现在同一条公式里的候选。

    例如已知 ``n`` 时，``2m`` 只可能是绳端距离或物体上升高度，
    不会再把路程、力臂这些不相干的量列出来。
    """
    if not known:
        return list(candidates)
    library = get_library()
    related: list[str] = []
    for symbol in candidates:
        for formula in library.formulas:
            if symbol not in formula.symbols:
                continue
            if any(item in known for item in formula.symbols if item != symbol):
                related.append(symbol)
                break
    return related or list(candidates)


def _resolve_pending(command: Command, choices: dict[int, str] | None) -> None:
    """整行解析完后，再决定每个「数值 + 单位」属于哪个物理量。"""
    for item in command.pending:
        candidates = _related_candidates(item.candidates, command.known)
        chosen = (choices or {}).get(item.index)
        if chosen not in candidates:
            chosen = candidates[0]
        if len(candidates) > 1:
            command.ambiguities.append(
                Ambiguity(
                    index=item.index,
                    token=item.token,
                    value=item.value,
                    unit=item.unit,
                    dimension=item.dimension,
                    candidates=candidates,
                    chosen=chosen,
                )
            )
        _assign(command, chosen, item.value, item.unit)
        if item.token != chosen:
            command.known_source[chosen] = f"输入（{item.token}）"
    command.pending.clear()


def _parse_clause(
    command: Command, clause: str, env, index: int = 0, choices=None, units=None
) -> bool:
    library = get_library()

    if any(operator in clause for operator in ("<=", ">=", "<", ">")):
        command.inequalities.append(clause)
        return True

    if "=" in clause:
        if clause.count("=") > 1:
            command.error = "一个表达式中只能包含一个等号。"
            return False
        left, right = clause.split("=")
        if left and right and is_symbol(left):
            parsed = split_value_unit(right, env)
            if parsed is not None:
                value, unit = parsed
                _assign(command, left, value, unit)
                return command.error is None
            if not is_symbol(right):
                command.equations.append(clause)
                return True
        if left and not right:
            if not is_symbol(left) and _literal(left, env) is not None:
                command.expressions.append(left)
            else:
                command.targets.append(left)
            return True
        if right and not left:
            command.targets.append(right)
            return True
        command.equations.append(clause)
        return True

    # 只写一个符号：有赋值就代入，没有就报未知语法
    if clause in (env or {}):
        if clause in command.variables:
            return True  # 本行刚定义过，面板与结果里都有了
        if clause in get_library().variables:
            command.known[clause] = env[clause]
            command.known_source[clause] = "赋值"
            command.labels.append(f"{clause} = {format_decimal(env[clause])}（赋值）")
        else:
            unit = (units or {}).get(clause, "")
            if unit in library.units:
                # 单独输入一个已赋值的字母，等价于把它的「数值 + 单位」敲进去：
                # a=3A 时输入 a 就当作输入 3A，识别成物理量 I=3A 参与公式推导，
                # 不再需要一个没有物理符号的「结果 3 A」，也无需改写成 a a。
                value = from_si(_as_fraction(env[clause]), unit)
                token = f"{format_decimal(value)}{unit}"
                dimension = library.units[unit].dimension
                candidates = [
                    symbol
                    for symbol, variable in library.variables.items()
                    if variable.dimension == dimension
                ]
                if candidates:
                    command.pending.append(
                        Pending(index, token, value, unit, dimension, candidates)
                    )
                    return True
            item = _term_with_unit(clause, env, units)
            if item is not None:
                value_si, unit, _dim = item
                command.sums.append((clause, value_si, unit))
            else:
                command.expressions.append(clause)
        return True

    # 逗号之后仍留空的写法：`U6V`（空格被吃掉）也尽量认
    paired = _split_symbol_value(clause, env)
    if paired is not None:
        symbol, value, unit = paired
        _assign(command, symbol, value, unit)
        return command.error is None

    parsed = split_value_unit(clause, env)
    if parsed is None or not parsed[1]:
        summed = _sum_with_units(clause, env, units)
        if isinstance(summed, tuple):
            total, unit = summed
            command.sums.append((clause, total, unit))
            return True
        if isinstance(summed, str):
            command.error = summed
            return False
        # 没有单位：当作普通算式直接算，例如 1+1、2^10、3/4
        literal = _literal(clause, env)
        if literal is not None:
            unit = _expression_unit(clause, env, units)
            if unit:
                command.sums.append((clause, literal, unit))
            else:
                command.expressions.append(clause)
            return True
        command.error = _why_not_expression(clause, env) or f"未知的语法：「{clause}」。"
        return False
    value, unit = parsed
    dimension = library.units[unit].dimension
    candidates = [
        symbol for symbol, variable in library.variables.items() if variable.dimension == dimension
    ]
    if not candidates:
        command.error = f"没有物理量采用单位「{unit}」。"
        return False
    # 归属要等整行都解析完再定：同行的其它已知量才是判断依据
    command.pending.append(
        Pending(
            index=index,
            token=clause,
            value=value,
            unit=unit,
            dimension=dimension,
            candidates=candidates,
        )
    )
    return True


def _split_symbol_value(clause: str, env):
    """``U6V`` / ``m2kg`` -> (符号, 数值, 单位)。"""
    library = get_library()
    for symbol in sorted(library.variables, key=len, reverse=True):
        if not clause.startswith(symbol) or len(clause) == len(symbol):
            continue
        parsed = split_value_unit(clause[len(symbol) :], env)
        if parsed is None:
            continue
        value, unit = parsed
        if unit and library.units[unit].dimension != library.variables[symbol].dimension:
            continue
        return symbol, value, unit
    return None


def _assign(command: Command, symbol: str, value: Fraction, unit: str) -> None:
    library = get_library()
    variable = library.variables.get(symbol)
    if variable is None:
        # 不是物理量符号：当作自定义字母变量，值按国际单位存
        dimension = library.units[unit].dimension if unit else ""
        command.variables[symbol] = Assignment(
            symbol,
            to_si(value, unit) if unit else value,
            unit,
            dimension,
        )
        suffix = f" {unit}" if unit else ""
        command.labels.append(f"{symbol} = {format_decimal(value)}{suffix}")
        return
    if unit and library.units[unit].dimension != variable.dimension:
        command.error = (
            f"物理量「{symbol}」的量纲为{library.dim_name(variable.dimension)}，"
            f"不能使用单位「{unit}」。"
        )
        return
    unit = unit or library.default_unit(variable.dimension)
    command.known[symbol] = to_si(value, unit) if unit else value
    command.known_source[symbol] = "输入"
    suffix = f" {unit}" if unit else ""
    command.labels.append(f"{symbol} = {format_decimal(value)}{suffix}")


def _parse_conversion(raw: str, arrow: str, env) -> Command:
    command = Command(raw=raw)
    left, _, right = raw.partition(arrow)
    parsed = split_value_unit(left.strip(), env)
    if parsed is None:
        command.error = f"未知的语法：「{left.strip()}」。单位换算请写作 6V > mV。"
        return command
    value, unit = parsed
    if not unit:
        command.error = "单位换算的左侧必须带单位，例如 6V > mV。"
        return command
    library = get_library()
    dimension = library.units[unit].dimension
    targets = [token for token in re.split(r"[\s,]+", right.strip()) if token]
    if targets:
        for index, text in enumerate(targets):
            matched = match_unit(text)
            if not matched:
                command.error = f"单位「{text}」不存在。"
                return command
            if library.units[matched].dimension != dimension:
                command.error = (
                    f"单位「{matched}」属于{library.dim_name(library.units[matched].dimension)}，"
                    f"不能与{library.dim_name(dimension)}换算。"
                )
                return command
            targets[index] = matched
    else:
        targets = library.units_of(dimension)
    command.conversion = (value, unit, targets)
    return command


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------
def make_row(
    symbol: str,
    value_si,
    *,
    source: str = "",
    detail: str = "",
    exact: bool = True,
    is_known: bool = False,
    is_target: bool = False,
    name: str | None = None,
) -> ResultRow:
    library = get_library()
    variable = library.variables.get(symbol)
    dimension = variable.dimension if variable else ""
    unit = library.default_unit(dimension) if dimension else ""
    value = from_si(value_si, unit) if unit else value_si
    return ResultRow(
        symbol=symbol,
        name=name if name is not None else (variable.name if variable else symbol),
        value=value,
        unit=unit,
        dimension=dimension,
        source=source,
        detail=detail,
        exact=exact,
        is_known=is_known,
        is_target=is_target,
        value_si=value_si,
    )


def run_command(
    command: Command,
    assigned: dict[str, Fraction] | None = None,
    preferred: dict[str, str] | None = None,
) -> Outcome:
    if command.error:
        return Outcome(kind="error", command=command, error=command.error)
    if command.empty:
        return Outcome(kind="empty", command=command)
    # 本行里定义的字母变量（x=1A）与已赋值的字母一起，作为后续计算的代入值
    scope: dict[str, Fraction] = dict(assigned or {})
    scope.update({letter: item.value_si for letter, item in command.variables.items()})
    if command.conversion is not None:
        return _run_conversion(command)
    if command.inequalities:
        return _run_inequality(command, scope)
    if command.equations:
        return _run_equations(command, scope)
    return _run_calc(command, scope, preferred)


def _run_conversion(command: Command) -> Outcome:
    value, unit, targets = command.conversion  # type: ignore[misc]
    library = get_library()
    dimension = library.units[unit].dimension
    base = to_si(value, unit)
    rows: list[ResultRow] = []
    for target in targets:
        converted = from_si(base, target)
        rows.append(
            ResultRow(
                symbol="",
                name=library.dim_name(dimension),
                value=converted,
                unit=target,
                source="单位换算",
                value_si=converted,
            )
        )
    notes = [f"{format_decimal(value)} {unit} = {row_line(row)}" for row in rows]
    return Outcome(kind="convert", command=command, rows=rows, notes=notes)


# -- 方程 -------------------------------------------------------------------
def _run_equations(command: Command, assigned: dict[str, Fraction]) -> Outcome:
    env: dict[str, Fraction] = dict(assigned)
    env.update(command.known)
    if len(command.equations) == 1 and not command.system:
        return _run_single_equation(command, env)
    return _run_system(command, env, command.equations)


def _equation_symbols(texts: list[str]) -> list[str]:
    symbols: list[str] = []
    for text in texts:
        try:
            lhs, rhs = parse_equation(text)
        except SolveError as exc:
            raise SolveError(str(exc)) from exc
        for node in (lhs, rhs):
            for symbol in variables(node):
                if symbol not in symbols:
                    symbols.append(symbol)
    return symbols


def _run_single_equation(command: Command, env: dict[str, Fraction]) -> Outcome:
    text = command.equations[0]
    try:
        lhs, rhs = parse_equation(text)
    except SolveError as exc:
        return Outcome(kind="equation", command=command, error=str(exc))

    symbols: list[str] = []
    for node in (lhs, rhs):
        for symbol in variables(node):
            if symbol not in symbols:
                symbols.append(symbol)
    unknown = [symbol for symbol in symbols if symbol not in env]
    if not unknown:
        try:
            left = _as_fraction(evaluate(lhs, env))
            right = _as_fraction(evaluate(rhs, env))
        except SolveError as exc:
            return Outcome(kind="equation", command=command, error=str(exc))
        same = left == right
        return Outcome(
            kind="equation",
            command=command,
            notes=[
                f"式子里没有未知量：左边 = {format_decimal(left)}，右边 = {format_decimal(right)}"
                + ("，成立" if same else "，不成立")
            ],
        )
    if len(unknown) > 1:
        names = "、".join(f"{var_name(s)}（{s}）" for s in unknown)
        return Outcome(
            kind="equation",
            command=command,
            error=f"表达式包含多个未知量：{names}。请先为其赋值，或使用分号联立求解。",
        )

    target = unknown[0]
    try:
        solution = solve_equation(lhs, rhs, target, env)
    except SolveError as exc:
        return Outcome(kind="equation", command=command, error=str(exc))

    multiple = len(solution.roots) > 1
    rows: list[ResultRow] = []
    for index, root in enumerate(solution.roots, start=1):
        suffix = subscript(index) if multiple else ""
        row = make_row(
            target,
            root.value,
            source=f"{node_text(lhs)} = {node_text(rhs)}",
            detail=f"化简后：{solution.reduced_text()}",
            exact=root.exact,
            is_target=True,
            name=var_name(target) + suffix,
        )
        row.symbol = target + suffix
        rows.append(row)

    notes = [f"化简后：{solution.reduced_text()}"]
    warnings: list[str] = []
    for row in rows:
        try:
            left = _as_fraction(evaluate(lhs, {target: row.value_si}))
            right = _as_fraction(evaluate(rhs, {target: row.value_si}))
        except SolveError:
            continue
        line = f"验证 {row.symbol}：左边 = {format_decimal(left)}，右边 = {format_decimal(right)}"
        if left == right:
            notes.append(line)
        else:
            warnings.append(line)
    return Outcome(
        kind="equation", command=command, rows=rows, notes=notes, warnings=warnings, env=env
    )


def _run_system(
    command: Command, env: dict[str, Fraction], equations: list[str]
) -> Outcome:
    library = get_library()
    try:
        symbols = _equation_symbols(equations)
    except SolveError as exc:
        return Outcome(kind="system", command=command, error=str(exc))
    unknown = [symbol for symbol in symbols if symbol not in env]

    if not unknown:
        notes = []
        for text in equations:
            try:
                lhs, rhs = parse_equation(text)
                left = _as_fraction(evaluate(lhs, env))
                right = _as_fraction(evaluate(rhs, env))
            except SolveError as exc:
                return Outcome(kind="system", command=command, error=str(exc))
            notes.append(
                f"{text}：{format_decimal(left)} = {format_decimal(right)}"
                + ("，成立" if left == right else "，不成立")
            )
        return Outcome(kind="system", command=command, notes=notes)

    try:
        solution = _solve_linear(equations, unknown, env)
    except SolveError as exc:
        return Outcome(kind="system", command=command, error=str(exc))

    rows: list[ResultRow] = []
    for symbol, value in solution.items():
        rows.append(
            make_row(
                symbol,
                value,
                source="；".join(equations),
                detail="联立求解：" + "；".join(equations),
                is_target=True,
            )
        )
    notes = [f"联立 {len(equations)} 个方程：" + "；".join(equations)]
    for row in rows:
        notes.append(f"{row.symbol} = {row.decimal} {row.unit}".strip())

    merged = dict(env)
    merged.update(solution)
    warnings = []
    for text in equations:
        try:
            lhs, rhs = parse_equation(text)
            left = _as_fraction(evaluate(lhs, merged))
            right = _as_fraction(evaluate(rhs, merged))
        except (SolveError, ZeroDivisionError):
            continue
        line = f"验算 {text}：{format_decimal(left)} = {format_decimal(right)}"
        if left == right:
            notes.append(line)
        else:
            warnings.append(line + "，不成立")

    if unknown and not rows:
        notes.append("没有解出结果")
    return Outcome(
        kind="system", command=command, rows=rows, notes=notes, warnings=warnings, env=merged
    )


def _solve_linear(
    equations: list[str], unknown: list[str], env: dict[str, Fraction]
) -> dict[str, Fraction]:
    """用有理数高斯消元解一次方程组。"""
    matrix: list[list[Fraction]] = []
    zeros = {symbol: Fraction(0) for symbol in unknown}
    for text in equations:
        try:
            lhs, rhs = parse_equation(text)
        except SolveError as exc:
            raise SolveError(str(exc)) from exc

        def value_at(probe: dict[str, Fraction]) -> Fraction:
            scope = dict(env)
            scope.update(probe)
            return _as_fraction(evaluate(lhs, scope)) - _as_fraction(evaluate(rhs, scope))

        try:
            constant = value_at(zeros)
            coeffs = {}
            for symbol in unknown:
                probe = dict(zeros)
                probe[symbol] = Fraction(1)
                coeffs[symbol] = value_at(probe) - constant
            probe = {symbol: Fraction(index + 2) for index, symbol in enumerate(unknown)}
            expected = constant + sum(coeffs[s] * probe[s] for s in unknown)
            if value_at(probe) != expected:
                raise SolveError("联立求解只支持一次方程（未知量不能做分母或平方）")
        except ZeroDivisionError as exc:
            names = "、".join(f"{var_name(s)}（{s}）" for s in unknown)
            raise SolveError(
                f"表达式「{text}」中的未知量出现在分母：{names}。请先用逗号为其赋值，例如 R=4Ω。"
            ) from exc
        matrix.append([coeffs[s] for s in unknown] + [-constant])

    rows = len(matrix)
    cols = len(unknown)
    pivot_columns: list[int] = []
    row = 0
    for column in range(cols):
        pivot = next((i for i in range(row, rows) if matrix[i][column] != 0), None)
        if pivot is None:
            continue
        matrix[row], matrix[pivot] = matrix[pivot], matrix[row]
        factor = matrix[row][column]
        matrix[row] = [value / factor for value in matrix[row]]
        for index in range(rows):
            if index != row and matrix[index][column] != 0:
                multiplier = matrix[index][column]
                matrix[index] = [
                    a - multiplier * b for a, b in zip(matrix[index], matrix[row])
                ]
        pivot_columns.append(column)
        row += 1
        if row == rows:
            break

    for index in range(row, rows):
        if all(matrix[index][column] == 0 for column in range(cols)) and matrix[index][cols] != 0:
            raise SolveError("方程组无解（条件互相矛盾）")
    if len(pivot_columns) < cols:
        missing = [unknown[c] for c in range(cols) if c not in pivot_columns]
        names = "、".join(f"{var_name(s)}（{s}）" for s in missing)
        raise SolveError(f"条件不足，缺少：{names}。")

    solution: dict[str, Fraction] = {}
    for index, column in enumerate(pivot_columns):
        solution[unknown[column]] = matrix[index][cols]
    return solution


# -- 不等式 -----------------------------------------------------------------
def _run_inequality(command: Command, assigned: dict[str, Fraction]) -> Outcome:
    env: dict[str, Fraction] = dict(assigned)
    env.update(command.known)
    sets: list[list[Interval]] = []
    summaries: list[str] = []
    sources: list[str] = []
    targets: list[str] = []

    # 先用分号把每个不等式单独解出来，最后再取所有解集的公共部分
    for text in command.inequalities:
        parsed = find_operator(text)
        if parsed is None:
            return Outcome(kind="inequality", command=command, error=f"看不懂「{text}」")
        left, operator, right = parsed

        symbols: list[str] = []
        try:
            left_node = parse_expression(left)
            right_node = parse_expression(right)
        except SolveError as exc:
            return Outcome(kind="inequality", command=command, error=str(exc))
        left_node, right_node = _apply_units(left_node, right_node, left, right, env)
        for node in (left_node, right_node):
            for symbol in variables(node):
                if symbol not in symbols:
                    symbols.append(symbol)

        shown = f"{node_text(left_node)} {operator} {node_text(right_node)}"
        sources.append(shown)
        unknown = [symbol for symbol in symbols if symbol not in env]
        if not unknown:
            try:
                left_value = _as_fraction(evaluate(left_node, env))
                right_value = _as_fraction(evaluate(right_node, env))
            except SolveError as exc:
                return Outcome(kind="inequality", command=command, error=str(exc))
            holds = _compare_values(left_value, operator, right_value)
            summaries.append(
                f"{text}：左边 = {format_decimal(left_value)}，右边 = {format_decimal(right_value)}"
                + ("，成立" if holds else "，不成立")
            )
            # 不含未知量的不等式：成立相当于全集，不成立相当于空集，照常参与求交
            sets.append([Interval(None, None)] if holds else [])
            continue
        if len(unknown) > 1:
            names = "、".join(f"{var_name(s)}（{s}）" for s in unknown)
            return Outcome(
                kind="inequality", command=command, error=f"不等式里有多个未知量：{names}"
            )
        target = unknown[0]
        targets.append(target)
        try:
            intervals = solve_inequality_intervals(left_node, right_node, operator, target, env)
        except SolveError as exc:
            return Outcome(kind="inequality", command=command, error=str(exc))
        sets.append(intervals)
        summaries.append(f"{shown} 的解集：{describe_intervals(intervals, target)}")

    if not targets:
        # 全是常量判断，沿用旧行为：只给一句说明，不出解集行
        return Outcome(kind="inequality", command=command, notes=summaries)
    if len(set(targets)) > 1:
        names = "、".join(dict.fromkeys(targets))
        return Outcome(
            kind="inequality",
            command=command,
            error=f"联立的不等式必须针对同一个未知量：{names}",
        )

    target = targets[0]
    combined = intersect_intervals(sets)
    answer = describe_intervals(combined, target)
    row = ResultRow(
        symbol=target,
        name="解集",
        value=Fraction(0),
        source="；".join(sources),
        detail=(
            f"{sources[0]} 的解集：{answer}"
            if len(sets) == 1
            else f"公共解集：{answer}"
        ),
        text=answer,
        is_target=True,
    )
    notes = list(summaries)
    if len(sets) > 1:
        notes.append(f"公共解集：{answer}")
    return Outcome(kind="inequality", command=command, rows=[row], notes=notes)


def _apply_units(lhs, rhs, left_text: str, right_text: str, env) -> tuple:
    """``U > 6V`` 里的 ``6V`` 按电压解释成 6（而不是 6×体积 V）。"""
    library = get_library()

    def convert(node, text: str, other) -> object:
        if other[0] != "var":
            return node
        variable = library.variables.get(other[1])
        if variable is None:
            return node
        parsed = split_value_unit(text, env)
        if parsed is None or not parsed[1]:
            return node
        value, unit = parsed
        if library.units[unit].dimension != variable.dimension:
            return node
        return ("num", to_si(value, unit))

    return convert(lhs, left_text, rhs), convert(rhs, right_text, lhs)


def _compare_values(left: Fraction, operator: str, right: Fraction) -> bool:
    if operator == ">":
        return left > right
    if operator == ">=":
        return left >= right
    if operator == "<":
        return left < right
    if operator == "<=":
        return left <= right
    raise SolveError(f"不认识的运算符：{operator}")


# -- 已知量推理 -------------------------------------------------------------
def _run_calc(
    command: Command,
    assigned: dict[str, Fraction],
    preferred: dict[str, str] | None = None,
) -> Outcome:
    known: dict[str, Fraction] = dict(command.known)

    # 带默认值的物理量（如重力系数 g = 10 N/kg）直接当作已知，输入或目标可覆盖
    for symbol, value in get_library().constants().items():
        if symbol in known or symbol in command.targets:
            continue
        known[symbol] = value

    chain = solve_chain(known, preferred=preferred, targets=command.targets)
    rows: list[ResultRow] = []
    warnings: list[str] = []
    library = get_library()
    literal_env: dict[str, Fraction] = dict(assigned)
    literal_env.update(command.known)

    # 普通算式：直接给出结果，不带单位
    if command.expressions:
        for text in command.expressions:
            value = _literal(text, literal_env)
            if value is None:
                warnings.append(f"无法计算「{text}」。")
                continue
            rows.append(
                ResultRow(
                    symbol="", name="结果", value=value, source=text,
                    exact_text=radical_text(text, literal_env) or "",
                )
            )

    # 同量纲加减：123a+2a -> 125 A；x+b 按各自单位相加
    for text, total_si, unit in command.sums:
        library = get_library()
        rows.append(
            ResultRow(
                symbol="",
                name="结果",
                value=from_si(total_si, unit),
                unit=unit,
                dimension=library.units[unit].dimension,
                source=text,
                value_si=total_si,
                exact_text=radical_text(text, literal_env) or "",
            )
        )

    # 本行定义的字母变量
    for letter, item in command.variables.items():
        rows.append(
            ResultRow(
                symbol=letter,
                name=letter,
                value=item.display_value(),
                unit=item.unit,
                dimension=item.dimension,
                source="赋值",
                is_known=True,
                value_si=item.value_si,
            )
        )

    for symbol, value in command.known.items():
        row = make_row(
            symbol, value, source=command.known_source.get(symbol, "输入"), is_known=True
        )
        # 「赋给字母 / 变量面板」里指定的单位优先：把 Q 定成 125 A 时，
        # 结果行就该显示 A（及电流量纲），而不是库里 Q 默认的「热量 J」
        unit = command.scope_units.get(symbol, "")
        if command.known_source.get(symbol) == "赋值" and unit in library.units:
            dimension = library.units[unit].dimension
            row.unit = unit
            row.dimension = dimension
            row.value = from_si(value, unit)
            dim = library.dimensions.get(dimension)
            row.name = dim.name if dim else symbol
        rows.append(row)
    for step in chain.steps:
        rows.append(
            make_row(
                step.symbol,
                step.root.value,
                source=step.formula.pretty,
                detail=step.reason(),
                exact=step.root.exact,
                is_target=step.symbol in command.targets,
            )
        )

    notes: list[str] = []
    for target in command.targets:
        if target in chain.env:
            continue
        hints = _target_hints(target, known)
        warnings.append(
            f"无法求出 {target}：{hints}。" if hints else f"无法求出 {target}，条件不足。"
        )
    if command.targets and not notes:
        notes.append("已求出：" + "、".join(command.targets))
    choices: dict[str, list[tuple[str, str, Fraction]]] = {}
    picks: dict[str, str] = {}
    used_equations = {step.symbol: step.formula.equation for step in chain.steps}
    for symbol, options in chain.conflicts.items():
        if len(options) < 2:
            continue
        detail = "，".join(
            f"{pretty} 得 {format_decimal(value)}" for _eq, pretty, value in options
        )
        # 当前采用的是推导时真正用上的那条，选项本身仍是固定顺序
        current_eq = used_equations.get(symbol) or (preferred or {}).get(symbol) or options[0][0]
        current = next((item for item in options if item[0] == current_eq), options[0])
        warnings.append(
            f"物理量 {symbol} 有多种算法：{detail}。当前采用 {current[1]}，可在上方选择。"
        )
        for row in rows:
            if row.symbol == symbol:
                row.detail = (row.detail + "\n" if row.detail else "") + "其他算法：" + detail
        choices[symbol] = list(options)
        picks[symbol] = current[0]
    if not chain.steps and not notes and not command.expressions:
        notes.append("当前已知量不足以推导出其他物理量。")
    return Outcome(
        kind="calc",
        command=command,
        rows=rows,
        notes=notes,
        warnings=warnings,
        env=chain.env,
        choices=choices,
        picks=picks,
    )


def _target_hints(target: str, known: dict[str, Fraction]) -> str:
    missing: list[str] = []
    for formula, symbol in possible_next(known):
        if symbol != target:
            continue
        for item in formula.symbols:
            if item == target or item in known:
                continue
            label = f"{var_name(item)}（{item}）"
            if label not in missing:
                missing.append(label)
    if not missing:
        return ""
    return "还需要 " + "、".join(missing[:3])
