"""数值解析与格式化。

内部一律使用 :class:`fractions.Fraction` 做精确有理数运算，
只有在开方等无法精确表示时才退化为浮点数。
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from typing import Union

Number = Union[Fraction, int, float]

_SUPERSCRIPT = str.maketrans("0123456789-+", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺")

# 输入中常见的非 ASCII 符号 -> ASCII
_CHAR_FIX = {
    "，": ",",
    "−": "-",
    "–": "-",
    "—": "-",
    "＋": "+",
    "（": "(",
    "）": ")",
    "＝": "=",
    "×": "*",
    "·": "*",
    "÷": "/",
    "√": "sqrt",  # √2 / √(3+4) 都当成 sqrt(...)
    "²": "^2",
    "³": "^3",
    "⁴": "^4",
}


def superscript(n: int) -> str:
    """把整数指数写成上标字符（如 ``6`` -> ``⁶``）。"""
    return str(n).translate(_SUPERSCRIPT)


def normalize(text: str) -> str:
    """把用户输入统一成 ASCII 表达式文本。"""
    s = str(text if text is not None else "").strip()
    for src, dst in _CHAR_FIX.items():
        s = s.replace(src, dst)
    # 1*10^3 -> 1e3
    for src in ("*10**", "*10^"):
        s = s.replace(src, "e")
    return s.replace(" ", "").replace("_", "").replace(",", "")


def parse_number(text: str) -> Fraction:
    """解析一个有理数，支持 ``3``、``-1.5``、``1/3``、``1.2e3``、``1×10³``。"""
    s = normalize(text)
    if not s:
        raise ValueError("数值不能为空")
    if "/" in s:
        head, _, tail = s.partition("/")
        if not head or not tail:
            raise ValueError(f"无法识别数值：{text}")
        return parse_number(head) / parse_number(tail)
    try:
        return Fraction(Decimal(s))
    except (InvalidOperation, ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"无法识别数值：{text}") from exc


def to_fraction(value: Number) -> Fraction:
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(Decimal(str(value)))


def format_decimal(value: Number, sig: int = 8) -> str:
    """格式化为十进制字符串，保留 ``sig`` 位有效数字，极大/极小时用 ×10ⁿ。"""
    f = to_fraction(value)
    if f == 0:
        return "0"
    negative = f < 0
    f = -f if negative else f
    with localcontext() as ctx:
        ctx.prec = 40
        d = Decimal(f.numerator) / Decimal(f.denominator)
    exponent = d.adjusted()
    if -4 <= exponent < sig:
        text = format(d, f".{max(sig - 1 - exponent, 0)}f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return ("-" if negative else "") + text
    text = format(d, f".{sig - 1}e")
    mantissa, _, power = text.partition("e")
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
    return f"{'-' if negative else ''}{mantissa}×10{superscript(int(power))}"


def fraction_parts(value: Number, max_denominator: int = 10000):
    """返回 (分子, 分母)，整数或分母过大时返回 ``None``。"""
    if isinstance(value, float):
        return None
    f = to_fraction(value)
    if f.denominator <= 1 or f.denominator > max_denominator:
        return None
    return f.numerator, f.denominator


def fraction_text(value: Number, max_denominator: int = 10000) -> str | None:
    parts = fraction_parts(value, max_denominator)
    if parts is None:
        return None
    return f"{parts[0]}/{parts[1]}"


def exact_sqrt(value: Fraction):
    """能开出有理数就返回 Fraction，否则返回 ``None``。"""
    if value < 0:
        return None
    numerator, denominator = value.numerator, value.denominator
    root_num = _isqrt_exact(numerator)
    root_den = _isqrt_exact(denominator)
    if root_num is None or root_den is None:
        return None
    return Fraction(root_num, root_den)


def _isqrt_exact(n: int):
    if n < 0:
        return None
    from math import isqrt

    r = isqrt(n)
    return r if r * r == n else None
