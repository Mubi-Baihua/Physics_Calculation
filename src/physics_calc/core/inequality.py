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
        return "任意实数" if holds else "无解"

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
        return "任意实数" if _compare(value, operator, Fraction(0)) else "无解"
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

    merged = _merge(intervals)
    return _describe(merged, variable)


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
    if not intervals:
        return []
    merged = [intervals[0]]
    for item in intervals[1:]:
        last = merged[-1]
        if last.high is not None and item.low is not None and last.high == item.low:
            if last.high_closed and item.low_closed:
                merged[-1] = Interval(
                    last.low, item.high, last.low_closed, item.high_closed
                )
                continue
        merged.append(item)
    return merged


def _describe(intervals: list[Interval], variable: str) -> str:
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
