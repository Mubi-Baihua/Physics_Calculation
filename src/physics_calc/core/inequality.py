"""解一元一次 / 二次不等式，运算符与 Python 一致：``<`` ``<=`` ``>`` ``>=``。"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from .expr import SolveError, p_degree, p_eval, p_is_zero, p_roots, parse_expression, to_rat
from .numbers import format_decimal

OPERATORS = ("<=", ">=", "<", ">")
STRICT = {"<": True, ">": True, "<=": False, ">=": False}
GREATER = {">": True, ">=": True, "<": False, "<=": False}


def find_operator(text: str) -> tuple[str, str, str] | None:
    """把 ``2x+3>7`` 拆成 (左边, 运算符, 右边)。"""
    for operator in OPERATORS:
        if operator in text:
            left, _, right = text.partition(operator)
            if left.strip() and right.strip():
                return left, operator, right
    return None


@dataclass
class Interval:
    low: Fraction | None
    high: Fraction | None
    low_closed: bool = False
    high_closed: bool = False

    def contains(self, value: Fraction) -> bool:
        if self.low is not None and (value < self.low or (value == self.low and not self.low_closed)):
            return False
        if self.high is not None and (value > self.high or (value == self.high and not self.high_closed)):
            return False
        return True


def solve_inequality(
    left_text: str, operator: str, right_text: str, variable: str, env: dict[str, Fraction]
) -> str:
    """返回解集文字，例如 ``x > 2``、``x < 2 或 x > 3``、``2 ≤ x < 5``。"""
    try:
        lhs = parse_expression(left_text)
        rhs = parse_expression(right_text)
    except SolveError as exc:
        raise SolveError(str(exc)) from exc
    return solve_inequality_nodes(lhs, rhs, operator, variable, env)


def solve_inequality_nodes(lhs, rhs, operator: str, variable: str, env: dict[str, Fraction]) -> str:
    """求解集文字；联立时改用 :func:`solve_inequality_intervals` 拿区间再求交。"""
    return describe_intervals(solve_inequality_intervals(lhs, rhs, operator, variable, env), variable)


def solve_inequality_intervals(
    lhs, rhs, operator: str, variable: str, env: dict[str, Fraction]
) -> list[Interval]:
    """返回解集的区间列表；``[]`` 表示无解，``[Interval(None, None)]`` 表示任意实数。"""
    if operator not in STRICT:
        raise SolveError(f"不认识的运算符：{operator}")

    diff = to_rat(lhs, variable, env) - to_rat(rhs, variable, env)
    numerator, denominator = diff.num, diff.den

    if p_degree(numerator) == 0:
        value = p_eval(numerator, Fraction(0))
        if p_is_zero(denominator):
            raise SolveError("分母为 0")
        divisor = p_eval(denominator, Fraction(0))
        if divisor == 0:
            raise SolveError("分母为 0")
        holds = _compare(value / divisor, operator, Fraction(0))
        return [Interval(None, None)] if holds else []

    try:
        num_roots = _root_values(numerator) if p_degree(numerator) >= 1 else []
        den_roots = (
            _root_values(denominator)
            if p_degree(denominator) >= 1 and not p_is_zero(denominator)
            else []
        )
    except SolveError as exc:
        raise SolveError(f"目前只支持一次、二次不等式（{exc}）") from exc

    strict = STRICT[operator]
    points = sorted(set(num_roots) | set(den_roots))
    if not points:
        value = _sign_at(numerator, denominator, Fraction(0))
        return [Interval(None, None)] if _compare(value, operator, Fraction(0)) else []
    intervals: list[Interval] = []
    probes: list[Fraction] = [points[0] - 1]
    for left, right in zip(points, points[1:]):
        probes.append((left + right) / 2)
    probes.append(points[-1] + 1)

    for index, probe in enumerate(probes):
        low = None if index == 0 else points[index - 1]
        high = None if index == len(points) else points[index]
        value = _sign_at(numerator, denominator, probe)
        if not _compare(value, operator, Fraction(0)):
            continue
        low_closed = low is not None and not strict and low in num_roots and low not in den_roots
        high_closed = high is not None and not strict and high in num_roots and high not in den_roots
        intervals.append(Interval(low, high, low_closed, high_closed))

    return _merge(intervals)


def _root_values(poly) -> list[Fraction]:
    roots: list[Fraction] = []
    for root in p_roots(poly):
        value = root.value if isinstance(root.value, Fraction) else Fraction(str(root.value))
        roots.append(value)
    return roots


def _sign_at(numerator, denominator, point: Fraction) -> Fraction:
    top = p_eval(numerator, point)
    if p_is_zero(denominator):
        return top
    bottom = p_eval(denominator, point)
    if bottom == 0:
        raise SolveError("解集边界落在分母的零点上")
    return top / bottom


def _compare(value: Fraction, operator: str, zero: Fraction) -> bool:
    if GREATER[operator]:
        return value >= zero if not STRICT[operator] else value > zero
    return value <= zero if not STRICT[operator] else value < zero


def _merge(intervals: list[Interval]) -> list[Interval]:
    """合并重叠或首尾相接的区间，保持按左端点排序。"""
    if not intervals:
        return []
    ordered = sorted(
        intervals,
        key=lambda item: (
            item.low is not None,
            item.low if item.low is not None else Fraction(0),
            not item.low_closed,
        ),
    )
    merged: list[Interval] = []
    for item in ordered:
        if not merged:
            merged.append(item)
            continue
        last = merged[-1]
        if last.high is not None:
            if last.high < item.low or (
                last.high == item.low and not (last.high_closed or item.low_closed)
            ):
                merged.append(item)
                continue
        if last.high is None:
            high, high_closed = None, False
        elif item.high is None or item.high > last.high:
            high, high_closed = item.high, item.high_closed
        elif item.high < last.high:
            high, high_closed = last.high, last.high_closed
        else:
            high, high_closed = last.high, last.high_closed or item.high_closed
        merged[-1] = Interval(last.low, high, last.low_closed, high_closed)
    return merged


def _max_low(a: Interval, b: Interval) -> tuple[Fraction | None, bool]:
    if a.low is None and b.low is None:
        return None, False
    if a.low is None:
        return b.low, b.low_closed
    if b.low is None:
        return a.low, a.low_closed
    if a.low > b.low:
        return a.low, a.low_closed
    if b.low > a.low:
        return b.low, b.low_closed
    return a.low, a.low_closed and b.low_closed


def _min_high(a: Interval, b: Interval) -> tuple[Fraction | None, bool]:
    if a.high is None and b.high is None:
        return None, False
    if a.high is None:
        return b.high, b.high_closed
    if b.high is None:
        return a.high, a.high_closed
    if a.high < b.high:
        return a.high, a.high_closed
    if b.high < a.high:
        return b.high, b.high_closed
    return a.high, a.high_closed and b.high_closed


def _intersect_pair(a: Interval, b: Interval) -> Interval | None:
    low, low_closed = _max_low(a, b)
    high, high_closed = _min_high(a, b)
    if low is not None and high is not None:
        if low > high:
            return None
        if low == high:
            # 退化的单点必须两端都闭合，否则交集为空（如 x≥2 与 x<2）
            if not (low_closed and high_closed):
                return None
            return Interval(low, high, True, True)
    return Interval(low, high, low_closed, high_closed)


def intersect_intervals(sets: list[list[Interval]]) -> list[Interval]:
    """求多个解集的公共部分（交集）；任一个无解则整体无解。"""
    if not sets:
        return []
    result = list(sets[0])
    for other in sets[1:]:
        pieces: list[Interval] = []
        for left in result:
            for right in other:
                piece = _intersect_pair(left, right)
                if piece is not None:
                    pieces.append(piece)
        result = _merge(pieces)
        if not result:
            break
    return result


def describe_intervals(intervals: list[Interval], variable: str) -> str:
    if not intervals:
        return "无解"
    if len(intervals) == 1:
        item = intervals[0]
        if item.low is None and item.high is None:
            return "任意实数"
        if item.low is None:
            sign = "≤" if item.high_closed else "<"
            return f"{variable} {sign} {format_decimal(item.high)}"
        if item.high is None:
            sign = "≥" if item.low_closed else ">"
            return f"{variable} {sign} {format_decimal(item.low)}"
        if item.low == item.high and item.low_closed and item.high_closed:
            return f"{variable} = {format_decimal(item.low)}"
        left = "≤" if item.low_closed else "<"
        right = "≤" if item.high_closed else "<"
        return f"{format_decimal(item.low)} {left} {variable} {right} {format_decimal(item.high)}"
    if len(intervals) == 2:
        first, second = intervals
        if (
            first.high is not None
            and first.high == second.low
            and not first.high_closed
            and not second.low_closed
        ):
            return f"{variable} ≠ {format_decimal(first.high)}"

    parts: list[str] = []
    for item in intervals:
        if item.low is None:
            parts.append(f"{variable} {'≤' if item.high_closed else '<'} {format_decimal(item.high)}")
        elif item.high is None:
            parts.append(f"{variable} {'≥' if item.low_closed else '>'} {format_decimal(item.low)}")
        else:
            left = "≤" if item.low_closed else "<"
            right = "≤" if item.high_closed else "<"
            parts.append(
                f"{format_decimal(item.low)} {left} {variable} {right} {format_decimal(item.high)}"
            )
    return " 或 ".join(parts)
