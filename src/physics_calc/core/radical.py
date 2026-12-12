"""把「根式」写成能放进结果表「分数」列的精确形式。

数值计算内部一律用 ``Fraction``（开不尽时退化为小数近似），但界面上
``√8``、``sin45``、``9√3`` 这类式子应该保留计算前的根式样子：

* ``√8``   -> ``2√2``
* ``sin45`` -> ``√2/2``   （交给 MathDelegate 就画成分子带根号的分数）
* ``9√3``  -> ``³√9``

这里用一个极小的符号数 ``Surd``（``系数 · radicand^(1/index)``）做有限化简，
只负责生成展示文本，不参与求值；算不出来的式子就回退到普通分数。
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from .expr import parse_expression
from .numbers import superscript

ZERO = Fraction(0)
ONE = Fraction(1)


@dataclass
class Surd:
    coeff: Fraction
    radicand: int = 1
    index: int = 1  # 1 表示纯有理数

    @property
    def is_rational(self) -> bool:
        return self.index == 1 or self.radicand == 1

    def neg(self) -> "Surd":
        return Surd(-self.coeff, self.radicand, self.index)

    def add(self, other: "Surd") -> "Surd | None":
        if self.is_rational and other.is_rational:
            return Surd(self.coeff + other.coeff)
        if self.index == other.index and self.radicand == other.radicand:
            return Surd(self.coeff + other.coeff, self.radicand, self.index)
        return None

    def mul(self, other: "Surd") -> "Surd | None":
        if self.is_rational and other.is_rational:
            return Surd(self.coeff * other.coeff)
        n = self.index if not self.is_rational else other.index
        if (self.index not in (1, n)) or (other.index not in (1, n)):
            return None
        ra = self.radicand if not self.is_rational else 1
        rb = other.radicand if not other.is_rational else 1
        return _radical(self.coeff * other.coeff, Fraction(ra * rb), n)

    def div(self, other: "Surd") -> "Surd | None":
        if other.coeff == 0:
            return None
        if other.is_rational:
            return self.mul(Surd(ONE / other.coeff))
        if self.index == other.index and self.radicand == other.radicand:
            return Surd(self.coeff / other.coeff)
        return None

    def power(self, exponent: int) -> "Surd | None":
        if exponent < 0 or exponent > 12:
            return None
        result: Surd = Surd(ONE)
        for _ in range(exponent):
            nxt = result.mul(self)
            if nxt is None:
                return None
            result = nxt
        return result

    def to_text(self) -> str:
        if self.is_rational:
            c = self.coeff
            return str(c.numerator) if c.denominator == 1 else f"{c.numerator}/{c.denominator}"
        prefix = "√" if self.index == 2 else superscript(self.index) + "√"
        radical = f"{prefix}{self.radicand}"
        c = self.coeff
        if c == 1:
            return radical
        if c == -1:
            return "-" + radical
        numerator = "" if abs(c.numerator) == 1 else str(abs(c.numerator))
        core = ("-" if c < 0 else "") + numerator + radical
        return core if c.denominator == 1 else f"{core}/{c.denominator}"


def _extract_power(value: int, index: int) -> tuple[int, int]:
    """把 ``value`` 拆成 ``m^index * r``，其中 r 不再含 index 次幂因子。"""
    m, r = 1, value
    if r > 10**9:
        return 1, r
    p = 2
    while p**index <= r:
        block = p**index
        while r % block == 0:
            r //= block
            m *= p
        p += 1
    return m, r


def _radical(coeff: Fraction, value: Fraction, index: int) -> Surd | None:
    """``coeff · value^(1/index)``，把开得出来的因子提到系数里。"""
    if index < 2 or value == 0:
        return Surd(ZERO) if value == 0 else None
    if value < 0:
        if index % 2 == 0:
            return None
        inner = _radical(coeff, -value, index)
        return inner.neg() if inner is not None else None
    a, b = value.numerator, value.denominator
    # value^(1/n) = (a * b^(n-1))^(1/n) / b
    number = a * b ** (index - 1)
    m, r = _extract_power(number, index)
    result = Surd(coeff * Fraction(m, b), r, index)
    return Surd(result.coeff) if r == 1 else result


#: 特殊角的精确值：度数 -> (系数, 被开方数)，表示 系数·√被开方数
_TRIG_VALUES: dict[str, dict[int, tuple[Fraction, int]]] = {
    "sin": {
        0: (ZERO, 1), 30: (Fraction(1, 2), 1), 45: (Fraction(1, 2), 2),
        60: (Fraction(1, 2), 3), 90: (ONE, 1), 120: (Fraction(1, 2), 3),
        135: (Fraction(1, 2), 2), 150: (Fraction(1, 2), 1), 180: (ZERO, 1),
        270: (Fraction(-1), 1), 360: (ZERO, 1),
    },
    "cos": {
        0: (ONE, 1), 30: (Fraction(1, 2), 3), 45: (Fraction(1, 2), 2),
        60: (Fraction(1, 2), 1), 90: (ZERO, 1), 120: (Fraction(-1, 2), 1),
        135: (Fraction(-1, 2), 2), 150: (Fraction(-1, 2), 3),
        180: (Fraction(-1), 1), 270: (ZERO, 1), 360: (ONE, 1),
    },
    "tan": {
        0: (ZERO, 1), 30: (Fraction(1, 3), 3), 45: (ONE, 1),
        60: (ONE, 3), 180: (ZERO, 1),
    },
}


def _surd(node, env: dict[str, Fraction]) -> Surd | None:
    kind = node[0]
    if kind == "num":
        return Surd(Fraction(node[1]))
    if kind == "var":
        value = env.get(node[1])
        return Surd(Fraction(value)) if value is not None else None
    if kind == "neg":
        inner = _surd(node[1], env)
        return inner.neg() if inner is not None else None
    if kind == "root":
        base = _surd(node[1], env)
        index = _surd(node[2], env)
        if base is None or index is None or not base.is_rational or not index.is_rational:
            return None
        if index.coeff.denominator != 1 or not 2 <= index.coeff <= 12:
            return None
        return _radical(ONE, base.coeff, int(index.coeff))
    if kind == "call":
        name = node[1]
        arg = _surd(node[2], env)
        if arg is None or not arg.is_rational:
            return None
        mode = node[3] if len(node) > 3 else ""
        if name == "sqrt":
            return _radical(ONE, arg.coeff, 2)
        if name == "abs":
            return Surd(abs(arg.coeff))
        if name in _TRIG_VALUES and mode != "rad":
            angle = arg.coeff
            if angle.denominator != 1:
                return None
            degree = int(angle) % 360
            entry = _TRIG_VALUES[name].get(degree)
            if entry is None:
                return None
            coeff, radicand = entry
            return _radical(coeff, Fraction(radicand), 2) if radicand > 1 else Surd(coeff)
        return None
    if kind == "bin":
        op = node[1]
        left = _surd(node[2], env)
        right = _surd(node[3], env)
        if left is None or right is None:
            return None
        if op == "+":
            return left.add(right)
        if op == "-":
            neg = right.neg()
            return left.add(neg) if neg is not None else None
        if op == "*":
            return left.mul(right)
        if op == "/":
            return left.div(right)
        if op == "^" and right.is_rational and right.coeff.denominator == 1:
            return left.power(int(right.coeff))
        return None
    return None


def radical_text(text: str, env: dict[str, Fraction] | None = None) -> str | None:
    """返回算式的精确根式文本；无法精确表示时返回 ``None``。"""
    try:
        node = parse_expression(text)
        result = _surd(node, env or {})
        return result.to_text() if result is not None else None
    except Exception:  # noqa: BLE001 - 只是展示用的降级
        return None
