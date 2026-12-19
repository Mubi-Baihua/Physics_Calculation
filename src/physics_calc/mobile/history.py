"""计算历史的序列化与本地持久化（不依赖 Qt，供 Flet 手机端使用）。

JSON 结构与桌面端 ``physics_calc.ui.panels.HistoryEntry`` 完全一致：
同一份 ``history.json`` 在电脑预览和手机真机之间可以互通，
只是这里不引入任何 PySide6 依赖，方便打进 Android 安装包。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from ..core import storage
from ..core.command import Command, Outcome, ResultRow

LIMIT = 200


# ---------------------------------------------------------------------------
# 结果快照的 JSON 互转（字段与桌面端一致）
# ---------------------------------------------------------------------------
def _fraction_to_json(value: Fraction | None):
    return None if value is None else str(value)


def _fraction_from_json(value) -> Fraction | None:
    if value is None:
        return None
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        return None


def row_to_json(row: ResultRow) -> dict:
    return {
        "symbol": row.symbol,
        "name": row.name,
        "value": str(row.value),
        "unit": row.unit,
        "dimension": row.dimension,
        "source": row.source,
        "detail": row.detail,
        "exact": row.exact,
        "is_known": row.is_known,
        "is_target": row.is_target,
        "value_si": _fraction_to_json(row.value_si),
        "text": row.text,
        "exact_text": row.exact_text,
    }


def row_from_json(data) -> ResultRow | None:
    if not isinstance(data, dict):
        return None
    value = _fraction_from_json(data.get("value"))
    if value is None:
        return None

    def text(key: str) -> str:
        item = data.get(key)
        return str(item) if item is not None else ""

    return ResultRow(
        symbol=text("symbol"),
        name=text("name"),
        value=value,
        unit=text("unit"),
        dimension=text("dimension"),
        source=text("source"),
        detail=text("detail"),
        exact=bool(data.get("exact", True)),
        is_known=bool(data.get("is_known", False)),
        is_target=bool(data.get("is_target", False)),
        value_si=_fraction_from_json(data.get("value_si")),
        text=text("text"),
        exact_text=text("exact_text"),
    )


def outcome_to_json(outcome: Outcome | None):
    if outcome is None:
        return None
    return {
        "kind": outcome.kind,
        "rows": [row_to_json(row) for row in outcome.rows],
        "notes": list(outcome.notes),
        "warnings": list(outcome.warnings),
        "error": outcome.error,
        "env": {key: str(value) for key, value in outcome.env.items()},
        "choices": {
            key: [[equation, pretty, str(value)] for equation, pretty, value in options]
            for key, options in outcome.choices.items()
        },
        "picks": dict(outcome.picks),
    }


def outcome_from_json(data, text: str) -> Outcome | None:
    if not isinstance(data, dict):
        return None
    rows = []
    for item in data.get("rows") or []:
        row = row_from_json(item)
        if row is not None:
            rows.append(row)
    env: dict[str, Fraction] = {}
    for key, raw in (data.get("env") or {}).items():
        value = _fraction_from_json(raw)
        if value is not None:
            env[str(key)] = value
    choices: dict[str, list[tuple[str, str, Fraction]]] = {}
    for key, options in (data.get("choices") or {}).items():
        parsed: list[tuple[str, str, Fraction]] = []
        for item in options or []:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            value = _fraction_from_json(item[2])
            if value is not None:
                parsed.append((str(item[0]), str(item[1]), value))
        if parsed:
            choices[str(key)] = parsed
    error = data.get("error")
    return Outcome(
        kind=str(data.get("kind") or "calc"),
        command=Command(raw=text),
        rows=rows,
        notes=[str(item) for item in (data.get("notes") or [])],
        warnings=[str(item) for item in (data.get("warnings") or [])],
        error=str(error) if error else None,
        env=env,
        choices=choices,
        picks={str(key): str(value) for key, value in (data.get("picks") or {}).items()},
    )


# ---------------------------------------------------------------------------
# 单条历史
# ---------------------------------------------------------------------------
@dataclass
class HistoryEntry:
    """一条历史：原始输入、结果摘要、时间，以及当时算出来的结果快照。"""

    text: str
    summary: str
    ok: bool = True
    stamp: str = ""
    outcome: Outcome | None = None

    def to_json(self) -> dict:
        return {
            "text": self.text,
            "summary": self.summary,
            "ok": self.ok,
            "stamp": self.stamp,
            "outcome": outcome_to_json(self.outcome),
        }

    @classmethod
    def from_json(cls, data) -> "HistoryEntry | None":
        if not isinstance(data, dict):
            return None
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            return None
        return cls(
            text=text,
            summary=str(data.get("summary") or ""),
            ok=bool(data.get("ok", True)),
            stamp=str(data.get("stamp") or ""),
            outcome=outcome_from_json(data.get("outcome"), text),
        )


# ---------------------------------------------------------------------------
# 历史列表（最多 LIMIT 条，重复算式挪到最前）
# ---------------------------------------------------------------------------
class HistoryLog:
    def __init__(self) -> None:
        self.entries: list[HistoryEntry] = []
        self.load()

    @property
    def texts(self) -> list[str]:
        return [entry.text for entry in self.entries]

    def load(self) -> None:
        for data in storage.load_history():
            entry = HistoryEntry.from_json(data)
            if entry is not None:
                self.entries.append(entry)
        del self.entries[LIMIT:]

    def save(self) -> None:
        storage.save_history([entry.to_json() for entry in self.entries])

    def add(self, text: str, summary: str, *, ok: bool = True, outcome: Outcome | None = None) -> HistoryEntry:
        text = text.strip()
        if not text:
            raise ValueError("history text must not be empty")
        self.entries = [entry for entry in self.entries if entry.text != text]
        entry = HistoryEntry(
            text=text,
            summary=summary,
            ok=ok,
            stamp=datetime.now().strftime("%H:%M"),
            outcome=copy.deepcopy(outcome) if outcome is not None else None,
        )
        self.entries.insert(0, entry)
        del self.entries[LIMIT:]
        self.save()
        return entry

    def remove(self, entry: HistoryEntry) -> bool:
        for index, item in enumerate(self.entries):
            if item is entry:
                del self.entries[index]
                self.save()
                return True
        return False

    def clear(self) -> None:
        self.entries.clear()
        self.save()
