"""手机端状态与业务逻辑（纯 Python，不依赖任何 GUI 框架）。

把原来散在 ``MainWindow`` 里的计算、变量、常量、公式/单位增删和 JSON 校验
逻辑收拢到这里，Flet 界面只负责渲染和转发事件，测试也能直接驱动。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from fractions import Fraction

from ..core import storage
from ..core.assignments import load_assignments, save_assignments
from ..core.chemistry import (
    ChemistryError,
    parse_elements,
    reload_elements,
    set_elements,
)
from ..core.command import (
    Ambiguity,
    Assignment,
    Outcome,
    parse_command,
    run_command,
)
from ..core.library import (
    Formula,
    Library,
    LibraryError,
    ensure_circuit_formulas,
    from_si,
    get_library,
    reload_library,
    resolve_unit,
    save_library,
    set_library,
    to_si,
    var_name,
)
from ..core.numbers import format_decimal, fraction_text, parse_number
from .history import HistoryEntry, HistoryLog

SETTINGS_FILE = "settings.json"


def normalize_variable_name(value: str) -> str | None:
    """只接受单个英文字母（统一小写）。"""
    letter = (value or "").strip().lower()
    if len(letter) == 1 and letter.isascii() and letter.isalpha():
        return letter
    return None


def preview_text(
    text: str,
    values: dict[str, Fraction],
    units: dict[str, str],
) -> str:
    """输入过程中在输入框上方给出的「已知量 / 求解目标」提示。"""
    text = (text or "").strip()
    if not text:
        return ""
    try:
        command = parse_command(text, values, None, units)
    except Exception:  # noqa: BLE001  输入过程中不打扰，回车时再报错
        return ""
    if command.error:
        return ""
    if command.equations:
        if len(command.equations) > 1 or command.system:
            names = "；".join(command.equations)
            return f"联立求解（{len(command.equations)} 个方程）：{names}"
        return f"方程求解：{text}"
    if command.conversion is not None:
        value, unit, targets = command.conversion
        return f"单位换算：{format_decimal(value)} {unit} 换算为 {'、'.join(targets)}"
    parts: list[str] = []
    if command.known:
        parts.append("已知量：" + "、".join(command.labels))
    if command.variables:
        parts.append("变量：" + "、".join(item.letter for item in command.variables.values()))
    if command.sums:
        parts.append("算式：" + "、".join(item[0] for item in command.sums))
    if command.targets:
        parts.append("求解目标：" + "、".join(command.targets))
    return "　　".join(parts)


def result_text(row, *, spaced: bool = False) -> str:
    """把一行结果写成可复制的文本（与桌面端一致）。"""
    unit = f" {row.unit}" if row.unit else ""
    value = f"{row.decimal}{unit}"
    if not row.symbol:
        return value
    return f"{row.symbol} = {value}" if spaced else f"{row.symbol}={value}"


@dataclass
class SubmitResult:
    """一次提交（回车 / 计算 / 选项变化）之后界面需要知道的东西。"""

    outcome: Outcome | None
    status: str
    error: bool = False
    ambiguities: list[Ambiguity] = field(default_factory=list)
    assignments_changed: bool = False
    history_changed: bool = False


class MobileController:
    def __init__(self) -> None:
        # 与计算历史一样从本地恢复上次的字母变量，重启后仍可直接引用
        self.assigned: dict[str, Assignment] = load_assignments()
        self.choices: dict[int, str] = {}
        self.preferred: dict[str, str] = {}
        self.last_text = ""
        self.ambiguities: list[Ambiguity] = []
        self.history = HistoryLog()
        self._settings = self._load_settings()
        # 启动时检查公式列表，缺失的串并联电路电压/电流公式自动补上
        self.added_formulas = ensure_circuit_formulas()

    # -- 设置 -------------------------------------------------------------
    def _settings_path(self):
        return storage.user_dir() / SETTINGS_FILE

    def _load_settings(self) -> dict:
        path = self._settings_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def setting(self, key: str, default=None):
        return self._settings.get(key, default)

    def set_setting(self, key: str, value) -> None:
        self._settings[key] = value
        path = self._settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(self._settings, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass

    # -- 输入与提交 -------------------------------------------------------
    def assigned_values(self) -> dict[str, Fraction]:
        return {letter: item.value_si for letter, item in self.assigned.items()}

    def assigned_units(self) -> dict[str, str]:
        return {letter: item.unit for letter, item in self.assigned.items() if item.unit}

    def preview(self, text: str) -> str:
        return preview_text(text, self.assigned_values(), self.assigned_units())

    def submit(self, text: str, *, remember: bool = True) -> SubmitResult:
        raw = (text or "").strip()
        try:
            command = parse_command(
                raw, self.assigned_values(), self.choices, self.assigned_units()
            )
        except Exception as exc:  # noqa: BLE001
            return SubmitResult(None, f"解析失败：{exc}", error=True)
        self.last_text = raw
        self.ambiguities = list(command.ambiguities)
        outcome = run_command(command, self.assigned_values(), self.preferred)
        assignments_changed = False
        if command.variables and not outcome.error:
            self.assigned.update(command.variables)
            save_assignments(self.assigned)
            assignments_changed = True
        history_changed = False
        if not outcome.error and remember and raw:
            self.history.add(raw, outcome.summary(), outcome=outcome)
            history_changed = True
        status = outcome.error or outcome.summary()
        return SubmitResult(
            outcome=outcome,
            status=status,
            error=bool(outcome.error),
            ambiguities=self.ambiguities,
            assignments_changed=assignments_changed,
            history_changed=history_changed,
        )

    def choose_ambiguity(self, index: int, symbol: str, text: str) -> SubmitResult | None:
        if not symbol:
            return None
        self.choices[index] = symbol
        raw = (text or "").strip()
        if not raw:
            return None
        return self.submit(raw, remember=False)

    def choose_formula(self, symbol: str, equation: str) -> SubmitResult | None:
        self.preferred[symbol] = equation
        if self.last_text:
            return self.submit(self.last_text, remember=False)
        return None

    def show_history_entry(self, entry: HistoryEntry) -> Outcome | None:
        """单击历史：原样展示当时的快照，不重算。"""
        if not entry.text:
            return None
        self.last_text = entry.text
        return entry.outcome

    def replay(self, text: str) -> SubmitResult:
        return self.submit(text)

    # -- 结果行操作 -------------------------------------------------------
    def edit_row_unit(self, row, unit: str) -> bool:
        if row.value_si is None or unit == row.unit or unit not in get_library().units:
            return False
        row.unit = unit
        row.value = from_si(row.value_si, unit)
        return True

    def assign_letter(self, row, letter: str) -> tuple[bool, str]:
        normalized = normalize_variable_name(letter)
        if normalized is None:
            return False, "名称只能是一个英文字母（统一用小写）。"
        if row.value_si is None:
            return False, "这行结果没有可赋值的数值。"
        self.assigned[normalized] = Assignment(
            normalized, row.value_si, unit=row.unit, dimension=row.dimension
        )
        save_assignments(self.assigned)
        unit = f" {row.unit}" if row.unit else ""
        return True, f"已将 {normalized} 设为 {row.decimal}{unit}；在输入中引用该字母时生效。"

    # -- 变量与常量 -------------------------------------------------------
    def constants(self) -> list[tuple[str, str, str, str]]:
        """(符号, 名称, 数值文本, 单位)"""
        library = get_library()
        rows = []
        for item in library.constant_items():
            if item.value is None:
                continue
            unit = library.default_unit(item.dimension)
            rows.append(
                (item.symbol, item.name, format_decimal(from_si(item.value, unit)), unit)
            )
        return rows

    def variables(self) -> list[Assignment]:
        return [self.assigned[key] for key in sorted(self.assigned)]

    def add_variable(self, letter: str, value_text: str, unit_text: str) -> tuple[bool, str]:
        normalized = normalize_variable_name(letter)
        if normalized is None:
            return False, "变量名只能是一个英文字母（统一用小写）。"
        if normalized in get_library().constants():
            return False, f"{normalized} 是常量，请直接修改常量表中的数值。"
        raw_value = (value_text or "").strip()
        try:
            value = parse_number(raw_value)
        except ValueError:
            return False, f"「{raw_value}」不是有效数值。"
        unit = (unit_text or "").strip()
        if unit:
            matched = resolve_unit(unit, list(get_library().units))
            if not matched:
                return False, f"单位「{unit}」不存在。"
            unit = matched[0]
        dimension = get_library().units[unit].dimension if unit else ""
        self.assigned[normalized] = Assignment(
            normalized,
            to_si(value, unit) if unit else value,
            unit=unit,
            dimension=dimension,
        )
        save_assignments(self.assigned)
        suffix = f" {unit}" if unit else ""
        return True, f"已设 {normalized} = {format_decimal(value)}{suffix}。"

    def edit_constant(self, symbol: str, text: str) -> tuple[bool, str]:
        variable = get_library().variables.get(symbol)
        if variable is None:
            return False, f"没有名为 {symbol} 的常量。"
        raw = (text or "").strip()
        try:
            value = parse_number(raw)
        except ValueError:
            return False, f"「{raw}」不是有效数值。"
        if value <= 0:
            return False, "常量的数值必须大于 0。"

        def mutate(_units, variables, _formulas):
            for item in variables.get("variables", []):
                if item.get("symbol") == symbol:
                    item["value"] = format_decimal(value)

        ok, message = self._apply_change(mutate)
        if not ok:
            return False, message
        unit = get_library().default_unit(variable.dimension)
        return True, f"常量已设为 {symbol} = {format_decimal(value)} {unit}。"

    def remove_assignment(self, letter: str) -> str:
        if self.assigned.pop(letter, None) is not None:
            save_assignments(self.assigned)
            return f"已删除赋值 {letter}。"
        return ""

    def clear_assignments(self) -> str:
        if not self.assigned:
            return ""
        self.assigned.clear()
        save_assignments(self.assigned)
        return "已清空全部赋值。"

    # -- 输入框插入：光标位置 -------------------------------------------------
    @staticmethod
    def parse_selection(
        base: int | None, extent: int | None
    ) -> tuple[int, int] | None:
        """把 Flet 上报的选区偏移整理成升序的非负整数，不按当前文本长度截断。

        Flutter 输入时 selection_change 事件可能比新的 value 先到服务端，
        这时按旧文本长度截断会把光标卡在前一个位置（之后插入就落在前一个空里）；
        越界偏移留到插入时由 normalize_selection 按最新文本钳制。
        """
        if base is None and extent is None:
            return None

        def offset(value, fallback: int) -> int:
            if value is None:
                return fallback
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                return fallback

        start = offset(base, 0) if base is not None else offset(extent, 0)
        end = offset(extent, start) if extent is not None else start
        return (start, end) if start <= end else (end, start)

    @staticmethod
    def normalize_selection(
        text: str, base: int | None, extent: int | None
    ) -> tuple[int, int]:
        """把 Flet 的选区偏移限制在当前文本范围内，并归一化成 (start, end)。"""
        length = len(text or "")

        def clamp(value, fallback: int) -> int:
            if value is None:
                return fallback
            try:
                number = int(value)
            except (TypeError, ValueError):
                return fallback
            return max(0, min(number, length))

        start = clamp(base, length)
        end = clamp(extent, start)
        return (start, end) if start <= end else (end, start)

    @staticmethod
    def insert_text_at(
        text: str, token: str, selection: tuple[int, int] | None = None
    ) -> tuple[str, int]:
        """像输入法一样在光标处插入 token：有选中文字则替换，返回新文本与插入后的光标。"""
        content = text or ""
        if selection is None:
            start = end = len(content)
        else:
            start, end = MobileController.normalize_selection(content, *selection)
        new_text = content[:start] + token + content[end:]
        return new_text, start + len(token)

    # -- 查询：公式表 / 单位表 --------------------------------------------
    def formula_groups(self, keyword: str = "") -> list[tuple[str, list[Formula]]]:
        keyword = (keyword or "").strip().lower()
        groups: list[tuple[str, list[Formula]]] = []
        for category, formulas in get_library().formulas_by_category():
            if not keyword:
                groups.append((category, list(formulas)))
                continue
            found = []
            for formula in formulas:
                haystack = (
                    f"{formula.pretty} {formula.name} {category} "
                    f"{' '.join(formula.symbols)}"
                ).lower()
                if keyword in haystack:
                    found.append(formula)
            if found:
                groups.append((category, found))
        return groups

    def dimension_items(self) -> list[tuple[str, str]]:
        """(key, 名称)"""
        return [(dim.key, dim.name) for dim in get_library().dimension_items()]

    def dimension_name(self, key: str) -> str:
        return get_library().dim_name(key)

    def dimension_key(self, name: str) -> str:
        for key, label in self.dimension_items():
            if label == name:
                return key
        return name

    def units_for(self, dimension_key: str) -> list[str]:
        return get_library().units_of(dimension_key)

    def default_unit(self, dimension_key: str) -> str:
        return get_library().default_unit(dimension_key)

    def unit_rows(
        self, dimension_key: str, value_text: str, unit: str
    ) -> list[tuple[str, str, str]]:
        """换算表：(单位符号, 该数值文本, 换算关系文本)。"""
        if not dimension_key or not unit:
            return []
        library = get_library()
        try:
            value = parse_number((value_text or "").strip() or "1")
        except ValueError:
            value = Fraction(1)
        base_unit = library.default_unit(dimension_key) or unit
        base = to_si(value, unit)
        units = library.units_of(dimension_key)
        base_offset = (
            library.units[base_unit].offset if base_unit in library.units else Fraction(0)
        )
        rows: list[tuple[str, str, str]] = []
        for item_unit in units:
            converted = from_si(base, item_unit)
            item_offset = (
                library.units[item_unit].offset
                if item_unit in library.units
                else Fraction(0)
            )
            if item_unit == base_unit:
                relation = "基准单位"
            elif item_offset or base_offset:
                relation = (
                    f"0 {base_unit} = "
                    f"{format_decimal(from_si(to_si(Fraction(0), base_unit), item_unit))} {item_unit}"
                )
            else:
                relation = (
                    f"1 {item_unit} = "
                    f"{format_decimal(to_si(Fraction(1), item_unit) / to_si(Fraction(1), base_unit))} {base_unit}"
                )
            rows.append((item_unit, format_decimal(converted), relation))
        return rows

    # -- 数据修改 ---------------------------------------------------------
    def _apply_change(self, mutate) -> tuple[bool, str]:
        units_data, variables_data, formulas_data = get_library().to_dicts()
        mutate(units_data, variables_data, formulas_data)
        try:
            library = Library.from_dicts(units_data, variables_data, formulas_data)
        except LibraryError as exc:
            return False, "\n".join(exc.errors[:8])
        save_library(library)
        return True, ""

    def add_formula(self, data: dict) -> tuple[bool, str]:
        name = (data.get("name") or "").strip()
        equation = (data.get("equation") or "").strip()
        if not name or not equation:
            return False, "请填写名称与等式。"
        category = (data.get("category") or "").strip() or "自定义"
        note = (data.get("note") or "").strip()

        def mutate(_units, _variables, formulas):
            formulas.setdefault("formulas", []).append(
                {"name": name, "category": category, "equation": equation, "note": note}
            )
            categories = formulas.setdefault("categories", [])
            if category not in categories:
                categories.append(category)

        ok, message = self._apply_change(mutate)
        return (True, f"已保存公式「{name}」。") if ok else (False, message)

    def delete_formula(self, formula: Formula) -> tuple[bool, str]:
        def mutate(_units, _variables, formulas):
            formulas["formulas"] = [
                item
                for item in formulas.get("formulas", [])
                if item.get("name") != formula.name
            ]

        ok, message = self._apply_change(mutate)
        return (True, f"已删除公式「{formula.name}」。") if ok else (False, message)

    def unit_delete_warning(self, symbol: str) -> tuple[bool, str]:
        """删除前检查：返回 (是否可删, 确认文案)。"""
        library = get_library()
        if symbol not in library.units:
            return False, f"单位「{symbol}」不存在。"
        in_use = [
            v.symbol
            for v in library.variables.values()
            if v.dimension == library.units[symbol].dimension
        ]
        units = library.units_of(library.units[symbol].dimension)
        if len(units) <= 1:
            return False, "该量纲至少需要保留一个单位。"
        return (
            True,
            f"删除单位「{symbol}」？使用该量纲的物理量（{('、'.join(in_use)) or '无'}）将改用默认单位。",
        )

    def add_unit(self, data: dict) -> tuple[bool, str]:
        symbol = (data.get("symbol") or "").strip()
        if not symbol:
            return False, "请填写单位符号。"
        dimension = (data.get("dimension") or "").strip()
        factor = (data.get("factor") or "").strip() or "1"

        def mutate(units, _variables, _formulas):
            units.setdefault("units", []).append(
                {"symbol": symbol, "dimension": dimension, "factor": factor}
            )
            for item in units.get("dimensions", []):
                if item.get("key") == dimension:
                    item.setdefault("units", []).append(symbol)

        ok, message = self._apply_change(mutate)
        return (True, f"已保存单位「{symbol}」。") if ok else (False, message)

    def delete_unit(self, symbol: str) -> tuple[bool, str]:
        def mutate(units, _variables, _formulas):
            units["units"] = [
                item for item in units.get("units", []) if item.get("symbol") != symbol
            ]
            for dimension in units.get("dimensions", []):
                if isinstance(dimension.get("units"), list):
                    dimension["units"] = [u for u in dimension["units"] if u != symbol]

        ok, message = self._apply_change(mutate)
        return (True, f"已删除单位「{symbol}」。") if ok else (False, message)

    def reload_data(self) -> tuple[bool, str]:
        try:
            reload_library()
            reload_elements()
        except (LibraryError, ChemistryError, storage.DataError) as exc:
            return False, str(exc)
        return True, "已重新加载数据。"

    def reset_data(self) -> tuple[bool, str]:
        try:
            storage.reset_to_defaults()
            reload_library()
            reload_elements()
        except (LibraryError, ChemistryError, storage.DataError) as exc:
            return False, str(exc)
        return True, "已恢复默认数据。"

    # -- JSON 编辑 --------------------------------------------------------
    def json_text(self, name: str) -> tuple[str | None, str]:
        if name not in storage.FILES:
            return None, f"不支持编辑的数据文件：{name}"
        try:
            return storage.read_user_text(name), ""
        except storage.DataError as exc:
            return None, str(exc)

    def save_json_text(self, name: str, content: str) -> tuple[bool, str]:
        if name not in storage.FILES:
            return False, "当前没有打开的 JSON 文件"
        try:
            data = json.loads(content)
        except json.JSONDecodeError as exc:
            return False, f"JSON 格式错误（第 {exc.lineno} 行）：{exc.msg}"
        if not isinstance(data, dict):
            return False, "JSON 顶层必须是对象。"
        try:
            payloads = {
                key: storage.read_user(key) for key in storage.FILES if key != name
            }
            payloads[name] = data
            library = Library.from_dicts(
                payloads["units"], payloads["variables"], payloads["formulas"]
            )
            elements = parse_elements(payloads["elements"])
        except (LibraryError, ChemistryError, storage.DataError) as exc:
            return False, str(exc)
        try:
            storage.write_user(name, data)
        except storage.DataError as exc:
            return False, str(exc)
        set_library(library)
        set_elements(elements)
        return True, f"{storage.FILES[name]} 已保存。"

    def reset_json_text(self, name: str) -> str:
        """回到编辑页时重新读取文件内容（数据被覆盖后刷新用）。"""
        content, _message = self.json_text(name)
        return content or ""

    # -- 小工具 -----------------------------------------------------------
    def unit_symbols(self) -> list[str]:
        return list(get_library().units)

    def symbol_name(self, symbol: str) -> str:
        return var_name(symbol)

    def fraction_of(self, value: Fraction) -> str:
        return fraction_text(value) or "—"
