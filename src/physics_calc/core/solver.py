"""求解器：单公式求解 + 已知量正向推理（自动匹配公式）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from .expr import Root, SolveError, evaluate, solve_equation, variables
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


def _pair_symbols(lhs, rhs) -> list[str]:
    """一条等式两侧出现的未知量（按出现顺序）。"""
    result: list[str] = []
    for node in (lhs, rhs):
        for symbol in variables(node):
            if symbol not in result:
                result.append(symbol)
    return result


def _chain_allowed(
    formula: Formula, env: dict[str, Fraction], targets: tuple[str, ...] = ()
) -> bool:
    """连等式（如 U = U1 = U2）的启用条件。

    必须至少已知一个支路量（等号右侧的 U1/U2、I1/I2），或用户明确要求解某个支路量；
    且已代入的各边相等。否则像 U=6V、R=4Ω 这种单个电阻的题也会被推出
    U1=U2=6V 这类无关结果。
    """
    if len(formula.pairs) < 2:
        return True
    branch: list[str] = []
    for side in formula.sides[1:]:
        for symbol in variables(side):
            if symbol not in branch:
                branch.append(symbol)
    if not any(symbol in env for symbol in branch) and not any(
        symbol in targets for symbol in branch
    ):
        return False
    values: list[Fraction] = []
    for side in formula.sides:
        try:
            values.append(evaluate(side, env))
        except SolveError:
            continue
    return len(set(values)) <= 1


def solve_formula(
    formula: Formula, target: str, env: dict[str, Fraction], lhs=None, rhs=None
) -> Root:
    """在 ``env`` 提供的已知量下，用公式（或其中一条等式）解出 ``target``。"""
    lhs = formula.lhs if lhs is None else lhs
    rhs = formula.rhs if rhs is None else rhs
    solution = solve_equation(lhs, rhs, target, env)
    roots = solution.roots
    if len(roots) == 1:
        return roots[0]
    # 二次方程出现两个根时，优先取唯一的正根（多数物理量为正）
    positives = [r for r in roots if float(r.value) > 0]
    if len(positives) == 1:
        return positives[0]
    raise SolveError("该公式得到多个可能的结果")


def _candidate_root(
    formula: Formula,
    target: str,
    env: dict[str, Fraction],
    targets: tuple[str, ...] = (),
) -> Root | None:
    """公式里是否有某条等式只差 ``target`` 一个未知量；有就返回解出的值。"""
    if not _chain_allowed(formula, env, targets):
        return None
    for lhs, rhs in formula.pairs:
        missing = [s for s in _pair_symbols(lhs, rhs) if s not in env]
        if missing != [target]:
            continue
        try:
            return solve_formula(formula, target, env, lhs, rhs)
        except SolveError:
            continue
    return None


def solve_chain(
    known: dict[str, Fraction],
    formulas: list[Formula] | None = None,
    max_rounds: int = 64,
    preferred: dict[str, str] | None = None,
    targets: list[str] | tuple[str, ...] | None = None,
) -> ChainResult:
    """由已知量出发，反复套用「只差一个未知量」的公式，逐步推出更多量。

    ``preferred`` 记录用户为某个量选定的算式（symbol -> equation），
    同一量有多条公式可用时优先采用它；``targets`` 是用户明确要求解的量，
    连等式据此允许从总量反推被指定的支路量。
    """
    formulas = formulas if formulas is not None else get_library().formulas
    preferred = preferred or {}
    target_set = tuple(targets or ())
    env: dict[str, Fraction] = dict(known)
    steps: list[Step] = []
    conflicts: dict[str, list[tuple[str, str, Fraction]]] = {}

    for _ in range(max_rounds):
        advanced = False
        for formula in formulas:
            if not _chain_allowed(formula, env, target_set):
                continue
            for lhs, rhs in formula.pairs:
                pair_symbols = _pair_symbols(lhs, rhs)
                missing = [s for s in pair_symbols if s not in env]
                if len(missing) != 1:
                    continue
                target = missing[0]
                chosen = preferred.get(target)
                if chosen and formula.equation != chosen:
                    continue
                try:
                    root = solve_formula(formula, target, env, lhs, rhs)
                except SolveError:
                    continue
                options = _conflict_options(
                    target, formula, root.value, env, formulas, target_set
                )
                if len(options) > 1:
                    conflicts[target] = options
                env[target] = root.value
                givens = [s for s in pair_symbols if s != target]
                steps.append(Step(target, root, formula, givens))
                advanced = True
                break
            if advanced:
                break
        if not advanced:
            break

    return ChainResult(known=dict(known), env=env, steps=steps, conflicts=conflicts)


def _conflict_options(
    target: str,
    used: Formula,
    value: Fraction,
    env,
    formulas,
    targets: tuple[str, ...] = (),
) -> list:
    """列出能算出 target 的候选算式，顺序固定为公式库里的顺序。

    这里刻意不把「当前采用」的那条排到第一位：用户每点一次选项界面都会重算，
    如果顺序随选择变化，选项就会在列表里跳来跳去。
    """
    options: list[tuple[str, str, Fraction]] = []
    seen = {used.equation}
    placed = False
    for formula in formulas:
        if formula.equation == used.equation:
            # 用到的这条按它在公式库中的位置插入，值直接用刚解出来的
            if not placed:
                options.append((used.equation, used.pretty, value))
                placed = True
            continue
        if formula.equation in seen:
            continue
        root = _candidate_root(formula, target, env, targets)
        if root is None or root.value == value:
            continue  # 算不出来，或结果一样就不算另一种算法
        seen.add(formula.equation)
        options.append((formula.equation, formula.pretty, root.value))
    if not placed:
        options.insert(0, (used.equation, used.pretty, value))
    return options


def possible_next(known: dict[str, Fraction]) -> list[tuple[Formula, str]]:
    """列出当前已知量下所有「只差一个未知量」的公式，便于给用户提示。"""
    env = dict(known)
    result: list[tuple[Formula, str]] = []
    for formula in get_library().formulas:
        missing = [s for s in formula.symbols if s not in env]
        if len(missing) == 1:
            result.append((formula, missing[0]))
    return result
