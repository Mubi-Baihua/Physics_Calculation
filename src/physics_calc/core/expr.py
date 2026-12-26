"""表达式解析与一元方程求解。

设计要点
--------
* 表达式被解析成简单 AST（元组形式）。
* 化简时把表达式看成「有理函数」：分子多项式 / 分母多项式，
  因此 ``1/R = 1/R₁ + 1/R₂`` 这种分母含未知量的方程也能求解。
* 只支持一次、二次方程，但系数全程使用 Fraction，可给出精确分数解。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from math import sqrt
from typing import Iterable

from .numbers import exact_sqrt, format_decimal, normalize, parse_number, superscript

F0 = Fraction(0)
F1 = Fraction(1)


class SolveError(Exception):
    """求解失败（无法解析 / 无解 / 解不唯一）。"""


class ParseError(SolveError):
    pass


class UnknownSymbol(SolveError):
    pass


# ---------------------------------------------------------------------------
# 词法 / 语法
# ---------------------------------------------------------------------------
Token = tuple[str, object]

#: 函数名。三角函数默认按「度」算，写 ``rad`` 才按弧度
_FUNCTIONS = {"sqrt", "abs", "sin", "cos", "tan"}
_TRIG = {"sin", "cos", "tan"}
_RAD_WORDS = {"rad", "radian", "radians"}
_DEG_WORDS = {"deg", "degree", "degrees"}


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or ch == ".":
            j = i
            while j < n and (text[j].isdigit() or text[j] == "."):
                j += 1
            if j < n and text[j] in "eE":
                k = j + 1
                if k < n and text[k] in "+-":
                    k += 1
                if k < n and text[k].isdigit():
                    while k < n and text[k].isdigit():
                        k += 1
                    j = k
            tokens.append(("num", parse_number(text[i:j])))
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (text[j].isalpha() or text[j].isdigit() or text[j] == "_"):
                j += 1
            word = text[i:j]
            # sqrt9 / sin30 这种「函数名紧贴数字」的写法，把函数名单独切出来
            split = next(
                (
                    name
                    for name in _FUNCTIONS
                    if word.lower().startswith(name) and len(word) > len(name)
                ),
                None,
            )
            if split is not None:
                tokens.append(("id", word[: len(split)]))
                i += len(split)
                continue
            lowered = word.lower()
            if lowered in _RAD_WORDS:  # 角度标记，不是变量
                tokens.append(("rad", word))
                i = j
                continue
            if lowered in _DEG_WORDS:
                tokens.append(("deg", word))
                i = j
                continue
            tokens.append(("id", word))
            i = j
            continue
        if ch == "°":  # 角度符号，等价于「度」
            tokens.append(("deg", ch))
            i += 1
            continue
        if ch in "+-*/^()":
            tokens.append((ch, ch))
            i += 1
            continue
        raise ParseError(f"无法识别的字符：{ch}")
    return tokens


def _snap(value: float) -> Fraction:
    """把浮点结果收敛回有理数，0.4999999999 这种要认成 1/2。"""
    rounded = round(value, 10)
    for target in (0, 1, -1):
        if abs(rounded - target) < 1e-9:
            return Fraction(target)
    return Fraction(str(rounded))


def call_value(name: str, value: Fraction, mode: str = "") -> Fraction:
    """函数求值：``sqrt``、``abs``、``sin``/``cos``/``tan``。

    三角函数默认按度算（``sin30`` 就是 sin 30°），
    参数后面写 ``rad`` 才按弧度；``°`` 与 ``deg`` 都是「度」的显式写法。
    """
    if name == "abs":
        return abs(value)
    if name == "sqrt":
        if value < 0:
            raise SolveError("负数不能开平方")
        exact = exact_sqrt(value)
        if exact is not None:
            return exact
        return Fraction(str(sqrt(float(value))))
    if name in _TRIG:
        if mode == "rad":
            angle = float(value)
        else:
            if name == "tan" and value % 180 == 90:
                raise SolveError("tan 90° 没有定义")
            angle = math.radians(float(value))
        if name == "sin":
            return _snap(math.sin(angle))
        if name == "cos":
            return _snap(math.cos(angle))
        return _snap(math.tan(angle))
    raise SolveError(f"不支持的函数 {name}")


def root_value(base: Fraction, index: Fraction) -> Fraction:
    """n 次根：``9√3`` 就是 9 的立方根，``√8`` 仍是平方根。"""
    if index.denominator != 1 or index < 2 or index > 12:
        raise SolveError("根指数必须是 2~12 的整数")
    n = int(index)
    if base < 0:
        if n % 2 == 0:
            raise SolveError("负数不能开偶次方根")
        return -_snap((-float(base)) ** (1.0 / n))
    if n == 2:
        exact = exact_sqrt(base)
        if exact is not None:
            return exact
    return _snap(float(base) ** (1.0 / n))


class _Parser:
    def __init__(self, tokens: list[Token], source: str):
        self.tokens = tokens
        self.source = source
        self.pos = 0

    # -- 基础工具 ---------------------------------------------------------
    def peek(self) -> Token | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def peek_kind(self) -> str | None:
        tok = self.peek()
        return tok[0] if tok else None

    @staticmethod
    def _is_op(tok: Token | None, ops: str) -> bool:
        return tok is not None and tok[0] in tuple(ops)

    def take(self) -> Token:
        tok = self.peek()
        assert tok is not None
        self.pos += 1
        return tok

    def expect(self, kind: str) -> None:
        tok = self.peek()
        if tok is None or tok[0] != kind:
            raise ParseError(f"表达式不完整：缺少 {kind}")
        self.pos += 1

    def starts_atom(self) -> bool:
        kind = self.peek_kind()
        return kind in {"num", "id", "("}

    def take_angle_mode(self) -> str:
        """吃掉紧跟的角度标记：``°``/``deg`` 是度，``rad`` 是弧度。"""
        tok = self.peek()
        if tok is None:
            return ""
        if tok[0] == "deg":
            self.pos += 1
            return "deg"
        if tok[0] == "rad":
            self.pos += 1
            return "rad"
        return ""

    # -- 递归下降 ---------------------------------------------------------
    def parse(self):
        node = self.parse_sum()
        if self.pos != len(self.tokens):
            raise ParseError(f"多余的符号：{self.peek()[1]}")
        return node

    def parse_sum(self):
        node = self.parse_term()
        while self._is_op(self.peek(), "+-"):
            op = self.take()[0]
            node = ("bin", op, node, self.parse_term())
        return node

    def parse_term(self):
        node = self.parse_unary()
        while True:
            tok = self.peek()
            if self._is_op(tok, "*/"):
                op = self.take()[0]
                node = ("bin", op, node, self.parse_unary())
            elif self.starts_atom():  # 隐式乘法：2x、3(x+1)
                node = ("bin", "*", node, self.parse_unary())
            else:
                return node

    def parse_unary(self):
        tok = self.peek()
        if self._is_op(tok, "+-"):
            op = self.take()[0]
            operand = self.parse_unary()
            return ("neg", operand) if op == "-" else operand
        return self.parse_power()

    def parse_power(self):
        base = self.parse_atom()
        if self._is_op(self.peek(), "^"):
            self.take()
            exponent = self.parse_unary()
            return ("bin", "^", base, exponent)
        return base

    def parse_atom(self):
        tok = self.peek()
        if tok is None:
            raise ParseError("表达式不完整")
        kind, value = tok
        if kind == "num":
            self.pos += 1
            node = ("num", value)
            # 后缀根号：9√3 表示 9 的立方根（根指数紧跟在 √ 后面，默认 2）。
            # 括号包住根号时（3(√9)）走的是隐式乘法，不会被这里吃掉。
            tok2 = self.peek()
            if tok2 is not None and tok2[0] == "id" and str(tok2[1]).lower() in ("sqrt", "root"):
                self.pos += 1
                if self.starts_atom() or self.peek_kind() == "(":
                    index = self.parse_power()
                else:
                    index = ("num", Fraction(2))
                return ("root", node, index)
            return node
        if kind == "id":
            self.pos += 1
            name = str(value).lower()
            if name in _FUNCTIONS:
                # 写了括号就按括号里的算；没写括号（sin30、√2）就把紧跟的一项当参数
                if self.peek_kind() == "(":
                    self.pos += 1
                    arg = self.parse_sum()
                    mode = self.take_angle_mode()
                    self.expect(")")
                else:
                    arg = self.parse_power()
                    mode = self.take_angle_mode()
                return ("call", name, arg, mode)
            return ("var", value)
        if kind == "(":
            self.pos += 1
            node = self.parse_sum()
            self.expect(")")
            return node
        raise ParseError(f"意外的符号：{value}")


def parse_expression(text: str):
    tokens = tokenize(normalize(text))
    if not tokens:
        raise ParseError("表达式为空")
    return _Parser(tokens, text).parse()


def parse_equation_sides(text: str) -> list:
    """把 ``A = B = C`` 拆成等号连接的各个表达式节点。"""
    source = normalize(text)
    if "=" not in source:
        raise ParseError("方程需要且只能包含一个等号")
    parts = source.split("=")
    if any(not part for part in parts):
        raise ParseError("等号两侧都不能为空")
    return [_Parser(tokenize(part), text).parse() for part in parts]


def parse_equation(text: str) -> tuple[object, object]:
    sides = parse_equation_sides(text)
    if len(sides) != 2:
        raise ParseError("方程需要且只能包含一个等号")
    return sides[0], sides[1]


def variables(node) -> list[str]:
    """按出现顺序返回未知量（字母）。"""
    result: list[str] = []

    def walk(n):
        kind = n[0]
        if kind == "var":
            if n[1] not in result:
                result.append(n[1])
        elif kind == "neg":
            walk(n[1])
        elif kind == "bin":
            walk(n[2])
            walk(n[3])
        elif kind == "call":
            walk(n[2])
        elif kind == "root":
            walk(n[1])
            walk(n[2])

    walk(node)
    return result


# ---------------------------------------------------------------------------
# 多项式与有理函数
# ---------------------------------------------------------------------------
Poly = dict[int, Fraction]


def p_zero() -> Poly:
    return {0: F0}


def p_const(value) -> Poly:
    value = Fraction(value)
    return {0: value} if value else {0: F0}


def p_trim(p: Poly) -> Poly:
    trimmed = {deg: c for deg, c in p.items() if c}
    return trimmed or {0: F0}


def p_is_zero(p: Poly) -> bool:
    return all(c == 0 for c in p.values())


def p_degree(p: Poly) -> int:
    return -1 if p_is_zero(p) else max(p)


def p_add(a: Poly, b: Poly) -> Poly:
    result = dict(a)
    for deg, c in b.items():
        result[deg] = result.get(deg, F0) + c
    return p_trim(result)


def p_neg(a: Poly) -> Poly:
    return {deg: -c for deg, c in a.items()}


def p_sub(a: Poly, b: Poly) -> Poly:
    return p_add(a, p_neg(b))


def p_mul(a: Poly, b: Poly) -> Poly:
    if p_is_zero(a) or p_is_zero(b):
        return p_zero()
    result: Poly = {}
    for deg_a, c_a in a.items():
        for deg_b, c_b in b.items():
            deg = deg_a + deg_b
            result[deg] = result.get(deg, F0) + c_a * c_b
    return p_trim(result)


def p_pow(a: Poly, n: int) -> Poly:
    if n < 0:
        raise SolveError("多项式不支持负指数")
    result = p_const(1)
    base = a
    while n:
        if n & 1:
            result = p_mul(result, base)
        n >>= 1
        if n:
            base = p_mul(base, base)
    return result


def p_eval(p: Poly, x: Fraction) -> Fraction:
    total = F0
    for deg, c in p.items():
        total += c * (x ** deg)
    return total


@dataclass
class Rat:
    """有理函数 num/den。"""

    num: Poly
    den: Poly

    # -- 构造 ------------------------------------------------------------
    @staticmethod
    def const(value) -> "Rat":
        return Rat(p_const(value), p_const(1))

    # -- 运算 ------------------------------------------------------------
    def __add__(self, other: "Rat") -> "Rat":
        return Rat(
            p_add(p_mul(self.num, other.den), p_mul(other.num, self.den)),
            p_mul(self.den, other.den),
        )

    def __sub__(self, other: "Rat") -> "Rat":
        return self + other.neg()

    def __mul__(self, other: "Rat") -> "Rat":
        return Rat(p_mul(self.num, other.num), p_mul(self.den, other.den))

    def __truediv__(self, other: "Rat") -> "Rat":
        if p_is_zero(other.num):
            raise SolveError("除数为 0")
        return Rat(p_mul(self.num, other.den), p_mul(self.den, other.num))

    def neg(self) -> "Rat":
        return Rat(p_neg(self.num), self.den)

    def power(self, n: int) -> "Rat":
        if n < 0:
            return Rat(p_pow(self.den, -n), p_pow(self.num, n))._guard()
        result = Rat(p_pow(self.num, n), p_pow(self.den, n))
        return result._guard()

    def _guard(self) -> "Rat":
        if p_is_zero(self.den):
            raise SolveError("除数为 0")
        return self

    def is_const(self) -> bool:
        return p_degree(self.num) <= 0 and p_degree(self.den) <= 0

    def const_value(self) -> Fraction:
        if not self.is_const():
            raise SolveError("表达式不是常数")
        denominator = p_eval(self.den, F0)
        if denominator == 0:
            raise SolveError("除数为 0")
        return p_eval(self.num, F0) / denominator


def to_rat(node, target: str, env: dict[str, Fraction]) -> Rat:
    """把 AST 化简为关于 ``target`` 的有理函数，其他符号必须已在 ``env`` 中。"""
    kind = node[0]
    if kind == "num":
        return Rat.const(node[1])
    if kind == "var":
        name = node[1]
        if name == target:
            return Rat({1: F1}, p_const(1))
        if name in env:
            return Rat.const(env[name])
        raise UnknownSymbol(f"未知量 {name}")
    if kind == "neg":
        return to_rat(node[1], target, env).neg()
    if kind == "bin":
        op = node[1]
        left = to_rat(node[2], target, env)
        right = to_rat(node[3], target, env)
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            return left / right
        if op == "^":
            if not right.is_const():
                raise SolveError("指数必须是常数")
            exponent = right.const_value()
            if exponent.denominator != 1:
                raise SolveError("暂不支持分数指数")
            return left.power(int(exponent))
        raise SolveError(f"不支持的运算符 {op}")
    if kind == "call":
        name, arg = node[1], to_rat(node[2], target, env)
        if not arg.is_const():
            raise SolveError(f"{name}() 的参数必须是常数")
        mode = node[3] if len(node) > 3 else ""
        return Rat.const(call_value(name, arg.const_value(), mode))
    if kind == "root":
        base = to_rat(node[1], target, env)
        index = to_rat(node[2], target, env)
        if not base.is_const() or not index.is_const():
            raise SolveError("n 次根号里的数必须是常数")
        return Rat.const(root_value(base.const_value(), index.const_value()))
    raise SolveError("无法处理的表达式")


# ---------------------------------------------------------------------------
# 求解
# ---------------------------------------------------------------------------
@dataclass
class Root:
    value: Fraction | float
    exact: bool = True

    @property
    def text(self) -> str:
        prefix = "" if self.exact else "≈"
        return prefix + format_decimal(self.value)


@dataclass
class Solution:
    numerator: Poly
    denominator: Poly
    variable: str
    roots: list[Root]

    def reduced_text(self) -> str:
        return poly_text(self.numerator, self.variable) + " = 0"


def solve_equation(lhs, rhs, variable: str, env: dict[str, Fraction] | None = None) -> Solution:
    env = env or {}
    diff = to_rat(lhs, variable, env) - to_rat(rhs, variable, env)
    numerator, denominator = diff.num, diff.den
    degree = p_degree(numerator)
    if degree < 0:
        raise SolveError("方程恒成立，解不唯一")
    if degree > 2:
        raise SolveError("目前只支持一次、二次方程")
    roots = _poly_roots(numerator)
    if not p_is_zero(denominator):
        roots = [r for r in roots if p_eval(denominator, _as_fraction(r.value)) != 0]
    if not roots:
        raise SolveError("方程无实数解")
    return Solution(numerator, denominator, variable, roots)


def _as_fraction(value) -> Fraction:
    if isinstance(value, Fraction):
        return value
    return Fraction(str(value))


def _poly_roots(p: Poly) -> list[Root]:
    degree = p_degree(p)
    if degree == 0:
        raise SolveError("方程无解")
    a = p.get(degree, F0)
    if degree == 1:
        b = p.get(0, F0)
        return [Root(-b / a)]
    c = p.get(0, F0)
    b = p.get(1, F0)
    discriminant = b * b - 4 * a * c
    if discriminant < 0:
        return []
    exact = exact_sqrt(discriminant)
    if exact is not None:
        x1 = (-b + exact) / (2 * a)
        x2 = (-b - exact) / (2 * a)
        return [Root(x1)] if x1 == x2 else [Root(x1), Root(x2)]
    root = sqrt(float(discriminant))
    x1 = (-float(b) + root) / (2 * float(a))
    x2 = (-float(b) - root) / (2 * float(a))
    return [Root(x1, exact=False), Root(x2, exact=False)]


def p_roots(p: Poly) -> list[Root]:
    """多项式（一次 / 二次）的全部实根。"""
    return _poly_roots(p)


def evaluate(node, env: dict[str, Fraction]):
    """把 AST 求值（环境中的量必须都已知）。"""
    kind = node[0]
    if kind == "num":
        return Fraction(node[1])
    if kind == "var":
        if node[1] not in env:
            raise UnknownSymbol(f"未知量 {node[1]}")
        return env[node[1]]
    if kind == "neg":
        return -evaluate(node[1], env)
    if kind == "bin":
        op = node[1]
        left = evaluate(node[2], env)
        right = evaluate(node[3], env)
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            if right == 0:
                raise SolveError("除数为 0")
            return left / right
        if op == "^":
            return left ** int(right)
        raise SolveError(f"不支持的运算符 {op}")
    if kind == "call":
        name = node[1]
        value = evaluate(node[2], env)
        mode = node[3] if len(node) > 3 else ""
        return call_value(name, Fraction(value), mode)
    if kind == "root":
        return root_value(Fraction(evaluate(node[1], env)), Fraction(evaluate(node[2], env)))
    raise SolveError("无法处理的表达式")


# ---------------------------------------------------------------------------
# 文本渲染
# ---------------------------------------------------------------------------
def _number_literal(node) -> str:
    value = Fraction(node[1])
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


_PRECEDENCE = {"+": 1, "-": 1, "*": 2, "/": 2, "^": 4}


def node_text(node, parent_op: str | None = None, is_right: bool = False) -> str:
    kind = node[0]
    if kind == "num":
        return _number_literal(node)
    if kind == "var":
        return node[1]
    if kind == "neg":
        inner = node_text(node[1])
        return f"(-{inner})" if parent_op else f"-{inner}"
    if kind == "call":
        return f"{node[1]}({node_text(node[2])})"
    if kind == "root":
        index = node[2]
        power = int(Fraction(index[1])) if index[0] == "num" else 0
        prefix = superscript(power) + "√" if 3 <= power <= 9 else "√"
        return f"{prefix}({node_text(node[1])})"
    op = node[1]
    if op == "^":
        exponent = node[3]
        if exponent[0] == "num" and Fraction(exponent[1]).denominator == 1:
            power = int(Fraction(exponent[1]))
            if 0 <= power <= 9:
                return f"{node_text(node[2])}{superscript(power)}"
        return f"{node_text(node[2])}^({node_text(exponent)})"
    left = node_text(node[2], op, False)
    right = node_text(node[3], op, True)
    if op == "*":
        text = f"{left}·{right}"
    elif op == "/":
        text = f"{left}/{right}"
    else:
        text = f"{left} {op} {right}"
    if parent_op is not None:
        parent_prec = _PRECEDENCE.get(parent_op, 0)
        own_prec = _PRECEDENCE.get(op, 0)
        needs = own_prec < parent_prec or (
            own_prec == parent_prec and is_right and parent_op in {"-", "/"}
        )
        if needs:
            return f"({text})"
    return text


def poly_text(p: Poly, variable: str) -> str:
    """把多项式渲染成 ``ax² + bx + c`` 形式。"""
    terms: list[str] = []
    for degree in sorted(p, reverse=True):
        coefficient = p[degree]
        if coefficient == 0:
            continue
        magnitude = abs(coefficient)
        if degree == 0:
            body = format_decimal(magnitude, 6)
        else:
            var = variable if degree == 1 else f"{variable}{superscript(degree)}"
            body = var if magnitude == 1 else f"{format_decimal(magnitude, 6)}{var}"
        if not terms:
            terms.append(("-" if coefficient < 0 else "") + body)
        else:
            terms.append(f" {'-' if coefficient < 0 else '+'} {body}")
    return "".join(terms) or "0"


def describe_roots(roots: Iterable[Root]) -> str:
    return "，".join(root.text for root in roots)
