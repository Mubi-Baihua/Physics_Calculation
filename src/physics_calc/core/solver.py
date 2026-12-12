"""求解器：单公式求解 + 已知量正向推理（自动匹配公式）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from .expr import Root, SolveError, solve_equation
from .library import Formula, get_library, var_name


@dataclass
class Step:
    """一步推导：用哪条公式求出了哪个量。"""

    symbol: str
    root: Root
    formula: Formula
    givens: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return var_name(self.symbol)

    def reason(self, work: str = "") -> str:
        """推导说明：只讲算式与代入的量，不写公式本身。"""
        given = "、".join(self.givens)
        if work and given:
            return f"算式 {work}，其中 {given} 为代入的量"
        if work:
            return f"算式 {work}"
        if given:
            return f"代入 {given} 推得"
        return ""


@dataclass
class ChainResult:
    known: dict[str, Fraction]
    env: dict[str, Fraction]
    steps: list[Step]
    #: 同一个量能用多条公式算出不同结果时记在这里：symbol -> [(公式, 值), ...]
    conflicts: dict[str, list[tuple[str, Fraction]]] = field(default_factory=dict)

    def results(self) -> list[Step]:
        return [s for s in self.steps if s.symbol not in self.known]


def solve_formula(formula: Formula, target: str, env: dict[str, Fraction]) -> Root:
    """在 ``env`` 提供的已知量下，用公式解出 ``target``。"""
    solution = solve_equation(formula.lhs, formula.rhs, target, env)
    roots = solution.roots
    if len(roots) == 1:
        return roots[0]
    # 二次方程出现两个根时，优先取唯一的正根（多数物理量为正）
    positives = [r for r in roots if float(r.value) > 0]
    if len(positives) == 1:
        return positives[0]
    raise SolveError("该公式得到多个可能的结果")


def solve_chain(
    known: dict[str, Fraction],
    formulas: list[Formula] | None = None,
    max_rounds: int = 64,
    preferred: dict[str, str] | None = None,
) -> ChainResult:
    """由已知量出发，反复套用「只差一个未知量」的公式，逐步推出更多量。

    ``preferred`` 记录用户为某个量选定的算式（symbol -> equation），
    同一量有多条公式可用时优先采用它。
    """
    formulas = formulas if formulas is not None else get_library().formulas
    preferred = preferred or {}
    env: dict[str, Fraction] = dict(known)
    steps: list[Step] = []
    conflicts: dict[str, list[tuple[str, str, Fraction]]] = {}

    for _ in range(max_rounds):
        advanced = False
        for formula in formulas:
            missing = [s for s in formula.symbols if s not in env]
            if len(missing) != 1:
                continue
            target = missing[0]
            chosen = preferred.get(target)
            if chosen and formula.equation != chosen:
                continue
            try:
                root = solve_formula(formula, target, env)
            except SolveError:
                continue
            others = _alternatives(target, formula, root.value, env, formulas)
            if others:
                conflicts[target] = [(formula.equation, formula.pretty, root.value)] + others
            env[target] = root.value
            givens = [s for s in formula.symbols if s != target]
            steps.append(Step(target, root, formula, givens))
            advanced = True
            break
        if not advanced:
            break

    return ChainResult(known=dict(known), env=env, steps=steps, conflicts=conflicts)


def _alternatives(target: str, used: Formula, value: Fraction, env, formulas) -> list:
    """别的公式也能算出 target，但结果不同 —— 说明物理模型有歧义。"""
    others: list[tuple[str, str, Fraction]] = []
    for formula in formulas:
        if formula is used or formula.equation == used.equation:
            continue
        missing = [s for s in formula.symbols if s not in env]
        if missing != [target]:
            continue
        try:
            root = solve_formula(formula, target, env)
        except SolveError:
            continue
        if root.value != value:
            others.append((formula.equation, formula.pretty, root.value))
    return others


def possible_next(known: dict[str, Fraction]) -> list[tuple[Formula, str]]:
    """列出当前已知量下所有「只差一个未知量」的公式，便于给用户提示。"""
    env = dict(known)
    result: list[tuple[Formula, str]] = []
    for formula in get_library().formulas:
        missing = [s for s in formula.symbols if s not in env]
        if len(missing) == 1:
            result.append((formula, missing[0]))
    return result
