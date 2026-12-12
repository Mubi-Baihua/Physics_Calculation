"""物理量、单位与公式的注册表（由 JSON 数据驱动，支持用户自定义）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from . import storage
from .expr import node_text, parse_equation, variables
from .numbers import parse_number

#: 早期数据里的量纲名，读入时自动换成新名字
LEGACY_DIMENSIONS = {"temp_diff": "temperature"}

# 选中公式时自动填入的常见取值
DEFAULT_FILL: dict[str, tuple[str, str]] = {
    "g": ("10", "N/kg"),
    "ρ液": ("1×10³", "kg/m³"),
    "c": ("4.2×10³", "J/(kg·℃)"),
}


class LibraryError(Exception):
    """数据表存在错误。"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


@dataclass(frozen=True)
class Dimension:
    key: str
    name: str
    default: str
    units: tuple[str, ...] = ()


@dataclass(frozen=True)
class Unit:
    symbol: str
    dimension: str
    factor: Fraction
    #: 零点偏移：SI 基准值 = (数值 + offset) * factor，温度这类有绝对零点的量纲才用到
    offset: Fraction = Fraction(0)


@dataclass(frozen=True)
class Variable:
    symbol: str
    name: str
    dimension: str
    #: 内置默认值（国际单位下的数值），例如重力系数 g = 10 N/kg
    value: Fraction | None = None


class Formula:
    """一条物理公式（一个等式，可对任意一个符号求解）。"""

    __slots__ = ("name", "equation", "category", "note", "lhs", "rhs", "symbols", "pretty")

    def __init__(self, name: str, equation: str, category: str, note: str = ""):
        self.name = name
        self.equation = equation
        self.category = category
        self.note = note
        self.lhs, self.rhs = parse_equation(equation)
        symbols: list[str] = []
        for node in (self.lhs, self.rhs):
            for symbol in variables(node):
                if symbol not in symbols:
                    symbols.append(symbol)
        self.symbols = symbols
        self.pretty = f"{node_text(self.lhs)} = {node_text(self.rhs)}"

    def describe_symbols(self) -> str:
        library = get_library()
        return "、".join(f"{s}（{library.var_name(s)}）" for s in self.symbols)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "category": self.category,
            "equation": self.equation,
            "note": self.note,
        }

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Formula {self.name}: {self.pretty}>"


@dataclass
class Library:
    dimensions: dict[str, Dimension] = field(default_factory=dict)
    units: dict[str, Unit] = field(default_factory=dict)
    variables: dict[str, Variable] = field(default_factory=dict)
    categories: list[str] = field(default_factory=list)
    formulas: list[Formula] = field(default_factory=list)

    # -- 构建 -------------------------------------------------------------
    @classmethod
    def from_dicts(cls, units_data: dict, variables_data: dict, formulas_data: dict) -> "Library":
        errors: list[str] = []

        raw_dimensions = units_data.get("dimensions")
        raw_units = units_data.get("units")
        if not isinstance(raw_dimensions, list) or not isinstance(raw_units, list):
            raise LibraryError(["units.json 需要 dimensions 和 units 两个数组"])

        # 单位
        units: dict[str, Unit] = {}
        for index, item in enumerate(raw_units, start=1):
            if not isinstance(item, dict):
                errors.append(f"单位表第 {index} 行不是对象")
                continue
            symbol = str(item.get("symbol", "")).strip()
            dimension = str(item.get("dimension", "")).strip()
            dimension = LEGACY_DIMENSIONS.get(dimension, dimension)
            factor_text = str(item.get("factor", "1")).strip() or "1"
            if not dimension:
                errors.append(f"单位「{symbol or index}」缺少 dimension")
                continue
            try:
                factor = parse_number(factor_text)
            except ValueError as exc:
                errors.append(f"单位「{symbol}」的换算系数 {factor_text} 无法识别")
                continue
            if factor <= 0:
                errors.append(f"单位「{symbol}」的换算系数必须大于 0")
                continue
            offset_text = str(item.get("offset", "0")).strip() or "0"
            try:
                offset = parse_number(offset_text)
            except ValueError:
                errors.append(f"单位「{symbol}」的偏移量 {offset_text} 无法识别")
                continue
            if symbol in units:
                errors.append(f"单位「{symbol}」重复定义")
                continue
            units[symbol] = Unit(symbol, dimension, factor, offset)

        # 量纲
        dimensions: dict[str, Dimension] = {}
        for item in raw_dimensions:
            if not isinstance(item, dict):
                errors.append("量纲表中存在非对象项")
                continue
            key = str(item.get("key", "")).strip()
            key = LEGACY_DIMENSIONS.get(key, key)
            name = str(item.get("name", key)).strip()
            if not key:
                errors.append("量纲缺少 key")
                continue
            if key in dimensions:
                errors.append(f"量纲「{key}」重复定义")
                continue
            raw_list = item.get("units") or []
            ordered = [
                str(u) for u in raw_list if str(u) in units and units[str(u)].dimension == key
            ]
            for symbol, unit in units.items():
                if unit.dimension == key and symbol not in ordered:
                    ordered.append(symbol)
            default = str(item.get("default", "")).strip()
            if default not in ordered:
                default = ordered[0] if ordered else ""
            dimensions[key] = Dimension(key, name, default, tuple(ordered))

        for symbol, unit in units.items():
            if unit.dimension not in dimensions:
                errors.append(f"单位「{symbol}」引用了不存在的量纲「{unit.dimension}」")

        # 物理量
        raw_variables = variables_data.get("variables")
        if not isinstance(raw_variables, list):
            raise LibraryError(["variables.json 需要 variables 数组"])
        variable_map: dict[str, Variable] = {}
        for item in raw_variables:
            if not isinstance(item, dict):
                errors.append("物理量表存在非对象项")
                continue
            symbol = str(item.get("symbol", "")).strip()
            name = str(item.get("name", symbol)).strip()
            dimension = str(item.get("dimension", "")).strip()
            dimension = LEGACY_DIMENSIONS.get(dimension, dimension)
            if not symbol:
                errors.append("物理量缺少 symbol")
                continue
            if symbol in variable_map:
                errors.append(f"物理量「{symbol}」重复定义")
                continue
            if dimension not in dimensions:
                errors.append(f"物理量「{symbol}」的量纲「{dimension}」不存在")
                continue
            raw_value = item.get("value")
            value: Fraction | None = None
            if raw_value not in (None, ""):
                try:
                    value = parse_number(str(raw_value))
                except ValueError:
                    errors.append(f"物理量「{symbol}」的默认值 {raw_value} 无法识别")
                    continue
            variable_map[symbol] = Variable(symbol, name, dimension, value)

        # 公式
        raw_formulas = formulas_data.get("formulas")
        if not isinstance(raw_formulas, list):
            raise LibraryError(["formulas.json 需要 formulas 数组"])
        categories = [str(c) for c in formulas_data.get("categories", [])]
        formulas: list[Formula] = []
        for item in raw_formulas:
            if not isinstance(item, dict):
                errors.append("公式表存在非对象项")
                continue
            name = str(item.get("name", "")).strip() or "未命名公式"
            equation = str(item.get("equation", "")).strip()
            category = str(item.get("category", "")).strip() or "自定义"
            note = str(item.get("note", "")).strip()
            if not equation:
                errors.append(f"公式「{name}」缺少 equation")
                continue
            try:
                formula = Formula(name, equation, category, note)
            except Exception as exc:  # noqa: BLE001  解析失败就跳过这条公式
                errors.append(f"公式「{name}」无法解析（{equation}）：{exc}")
                continue
            unknown = [s for s in formula.symbols if s not in variable_map]
            if unknown:
                errors.append(f"公式「{name}」用到未定义的物理量：{'、'.join(unknown)}")
                continue
            formulas.append(formula)
            if category not in categories:
                categories.append(category)

        if errors:
            raise LibraryError(errors)
        return cls(dimensions, units, variable_map, categories, formulas)

    def to_dicts(self) -> tuple[dict, dict, dict]:
        units_data = {
            "version": 1,
            "dimensions": [
                {
                    "key": dim.key,
                    "name": dim.name,
                    "default": dim.default,
                    "units": list(dim.units),
                }
                for dim in self.dimensions.values()
            ],
            "units": [
                {
                    "symbol": u.symbol,
                    "dimension": u.dimension,
                    "factor": _fraction_text(u.factor),
                    "offset": _fraction_text(u.offset),
                }
                for u in self.units.values()
            ],
        }
        variables_data = {
            "version": 1,
            "variables": [
                (
                    {
                        "symbol": v.symbol,
                        "name": v.name,
                        "dimension": v.dimension,
                    }
                    if v.value is None
                    else {
                        "symbol": v.symbol,
                        "name": v.name,
                        "dimension": v.dimension,
                        "value": _fraction_text(v.value),
                    }
                )
                for v in self.variables.values()
            ],
        }
        formulas_data = {
            "version": 1,
            "categories": list(self.categories),
            "formulas": [f.to_dict() for f in self.formulas],
        }
        return units_data, variables_data, formulas_data

    # -- 查询 -------------------------------------------------------------
    def dimension(self, key: str) -> Dimension | None:
        return self.dimensions.get(key)

    def units_of(self, dimension: str) -> list[str]:
        dim = self.dimensions.get(dimension)
        return list(dim.units) if dim else []

    def default_unit(self, dimension: str) -> str:
        dim = self.dimensions.get(dimension)
        return dim.default if dim else ""

    def unit_factor(self, unit: str) -> Fraction:
        if unit not in self.units:
            raise KeyError(f"未知单位：{unit}")
        return self.units[unit].factor

    def var_name(self, symbol: str) -> str:
        variable = self.variables.get(symbol)
        return variable.name if variable else symbol

    def var_dimension(self, symbol: str) -> str:
        variable = self.variables.get(symbol)
        return variable.dimension if variable else "ratio"

    def dim_name(self, key: str) -> str:
        dim = self.dimensions.get(key)
        return dim.name if dim else key

    def dimension_items(self) -> list[Dimension]:
        return list(self.dimensions.values())

    def constants(self) -> dict[str, Fraction]:
        """带有内置默认值的物理量，例如重力系数 g = 10 N/kg。"""
        return {v.symbol: v.value for v in self.variables.values() if v.value is not None}

    def constant_items(self) -> list[Variable]:
        """同 constants()，但保留名称与量纲，供界面显示。"""
        return [v for v in self.variables.values() if v.value is not None]

    def formulas_by_category(self) -> list[tuple[str, list[Formula]]]:
        result: list[tuple[str, list[Formula]]] = []
        for category in self.categories:
            items = [f for f in self.formulas if f.category == category]
            if items:
                result.append((category, items))
        extra = [f for f in self.formulas if f.category not in self.categories]
        if extra:
            result.append(("其他", extra))
        return result


_SUPERSCRIPT_INPUT = {"2": "²", "3": "³"}


def normalize_unit_text(text: str) -> str:
    """把用户随手输入的 unit 文本规整一下：``m3`` -> ``m³``、``kW.h`` -> ``kW·h``。"""
    s = str(text if text is not None else "").strip()
    if s in {"（无单位）", "无单位", "None", "none"}:
        return ""
    s = s.replace(" ", "").replace("^", "")
    s = s.replace("．", "·").replace(".", "·").replace("*", "·")
    for digit, superscript_char in _SUPERSCRIPT_INPUT.items():
        s = s.replace(digit, superscript_char)
    return s


def _loose_unit_key(text: str) -> str:
    return normalize_unit_text(text).replace("·", "").replace("/", "").lower()


def resolve_unit(text: str, candidates: list[str]) -> list[str]:
    """在 ``candidates`` 中查找用户输入的单位，忽略大小写与分隔符差异。

    返回所有匹配项（可能为空，也可能多于一个，交给界面询问用户）。
    """
    raw = normalize_unit_text(text)
    if raw in candidates:
        return [raw]
    lowered = [u for u in candidates if u.lower() == raw.lower()]
    if lowered:
        return lowered
    key = _loose_unit_key(raw)
    return [u for u in candidates if _loose_unit_key(u) == key]


def _fraction_text(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


# ---------------------------------------------------------------------------
# 当前注册表
# ---------------------------------------------------------------------------
_CURRENT: Library | None = None


def load_library() -> Library:
    units_data = storage.read_user("units")
    variables_data = storage.read_user("variables")
    formulas_data = storage.read_user("formulas")
    return Library.from_dicts(units_data, variables_data, formulas_data)


def get_library() -> Library:
    global _CURRENT
    if _CURRENT is None:
        _CURRENT = load_library()
    return _CURRENT


def set_library(library: Library) -> None:
    global _CURRENT
    _CURRENT = library


def reload_library() -> Library:
    library = load_library()
    set_library(library)
    return library


def save_library(library: Library) -> None:
    units_data, variables_data, formulas_data = library.to_dicts()
    storage.write_user("units", units_data)
    storage.write_user("variables", variables_data)
    storage.write_user("formulas", formulas_data)
    set_library(library)


# 便捷函数：界面层直接调用
def units_of(dimension: str) -> list[str]:
    return get_library().units_of(dimension)


def default_unit(dimension: str) -> str:
    return get_library().default_unit(dimension)


def unit_factor(unit: str) -> Fraction:
    return get_library().unit_factor(unit)


def var_name(symbol: str) -> str:
    return get_library().var_name(symbol)


def var_dim(symbol: str) -> str:
    return get_library().var_dimension(symbol)


def dim_name(key: str) -> str:
    return get_library().dim_name(key)


def to_si(value: Fraction, unit: str) -> Fraction:
    library = get_library()
    item = library.units[unit]
    return (value + item.offset) * item.factor


def from_si(value: Fraction, unit: str) -> Fraction:
    library = get_library()
    item = library.units[unit]
    if item.factor == 0:
        return value
    return value / item.factor - item.offset


def quantity_label(symbol: str) -> str:
    return f"{var_name(symbol)}（{symbol}）"


def formula_list() -> list[Formula]:
    return get_library().formulas
