"""字母变量的本地持久化：与计算历史一样存到用户目录，重启后继续生效。

``assignments.json`` 是一组对象：

    {"letter": "x", "value_si": "2", "unit": "A", "dimension": "current"}

数值按国际单位存成最简分数字符串，避免小数精度丢失；桌面端和手机端
共用同一份格式，在电脑上设的变量手机也能直接用。
"""

from __future__ import annotations

from fractions import Fraction

from . import storage
from .command import Assignment
from .library import get_library


def assignment_to_json(item: Assignment) -> dict:
    return {
        "letter": item.letter,
        "value_si": str(item.value_si),
        "unit": item.unit,
        "dimension": item.dimension,
    }


def assignment_from_json(data) -> Assignment | None:
    """把一条保存记录还原成 Assignment；字母 / 数值不合法就返回 None。"""
    if not isinstance(data, dict):
        return None
    raw_letter = data.get("letter")
    if not isinstance(raw_letter, str):
        return None
    letter = raw_letter.strip().lower()
    if len(letter) != 1 or not letter.isascii() or not letter.isalpha():
        return None
    raw_value = data.get("value_si")
    if raw_value is None:
        return None
    try:
        value_si = Fraction(str(raw_value))
    except (ValueError, ZeroDivisionError):
        return None
    library = get_library()
    # 常量符号（如 g）归常量表管理，不当作字母变量恢复
    if letter in library.constants():
        return None
    raw_unit = data.get("unit")
    unit = raw_unit.strip() if isinstance(raw_unit, str) else ""
    if unit not in library.units:
        unit = ""
    raw_dimension = data.get("dimension")
    if unit:
        dimension = library.units[unit].dimension
    elif isinstance(raw_dimension, str) and raw_dimension in library.dimensions:
        dimension = raw_dimension
    else:
        dimension = ""
    return Assignment(letter, value_si, unit=unit, dimension=dimension)


def load_assignments() -> dict[str, Assignment]:
    """读取上次保存的字母变量；文件缺失或某条损坏都只是跳过。"""
    result: dict[str, Assignment] = {}
    for data in storage.load_assignments():
        item = assignment_from_json(data)
        if item is not None:
            result[item.letter] = item
    return result


def save_assignments(assigned: dict[str, Assignment]) -> None:
    """按字母顺序写入用户目录；写盘失败不打断当前计算。"""
    storage.save_assignments(
        [assignment_to_json(assigned[key]) for key in sorted(assigned)]
    )
