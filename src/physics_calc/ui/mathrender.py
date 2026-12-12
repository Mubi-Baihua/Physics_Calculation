"""把 ``U/R`` 画成上下两层的分数线（表格单元格用）。"""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QFontMetricsF, QPalette, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate


PADDING = 6
GAP = 3
SIDE = 2


@dataclass
class Box:
    kind: str  # "text" | "frac"
    text: str = ""
    num: list["Box"] = field(default_factory=list)
    den: list["Box"] = field(default_factory=list)
    # 布局缓存
    num_layout: tuple = ()
    den_layout: tuple = ()


class _Layout:
    def __init__(self, items: list, width: float, ascent: float, descent: float):
        self.items = items
        self.width = width
        self.ascent = ascent
        self.descent = descent

    @property
    def height(self) -> float:
        return self.ascent + self.descent


def _balanced(text: str) -> bool:
    depth = 0
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _split_top(text: str, operators: str) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    buffer = ""
    operator = ""
    depth = 0
    for char in text:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        if depth == 0 and char in operators and buffer.strip():
            parts.append((operator, buffer))
            buffer = ""
            operator = char
            continue
        buffer += char
    parts.append((operator, buffer))
    return parts


def parse_boxes(text: str) -> list[Box]:
    text = text.strip()
    if not text:
        return []

    parts = _split_top(text, "=")
    if len(parts) > 1:
        boxes: list[Box] = []
        for operator, segment in parts:
            if operator:
                boxes.append(Box("text", " = "))
            boxes.extend(parse_boxes(segment))
        return boxes

    parts = _split_top(text, "+-")
    if len(parts) > 1:
        boxes = []
        for operator, segment in parts:
            if operator:
                boxes.append(Box("text", f" {operator} "))
            boxes.extend(parse_boxes(segment))
        return boxes

    parts = _split_top(text, "/")
    if len(parts) > 1:
        boxes: list[Box] = _operand(parts[0][1])
        for _operator, segment in parts[1:]:
            boxes = [Box("frac", num=boxes, den=_operand(segment))]
        return boxes

    return [Box("text", text)]


def _operand(segment: str) -> list[Box]:
    segment = segment.strip()
    if not segment:
        return []
    if len(segment) >= 2 and segment[0] == "(" and segment[-1] == ")" and _balanced(segment):
        return parse_boxes(segment[1:-1])
    return parse_boxes(segment)


def _measure(boxes: list[Box], metrics: QFontMetricsF) -> _Layout:
    items = []
    x = 0.0
    max_ascent = metrics.ascent()
    max_descent = metrics.descent()
    for box in boxes:
        if box.kind == "text":
            width = metrics.horizontalAdvance(box.text)
            ascent = metrics.ascent()
            descent = metrics.descent()
        else:
            num = _measure(box.num, metrics)
            den = _measure(box.den, metrics)
            box.num_layout = num
            box.den_layout = den
            width = max(num.width, den.width) + SIDE * 2
            ascent = num.height + GAP
            descent = den.height + 1
        items.append((box, x, width, ascent, descent))
        x += width
        max_ascent = max(max_ascent, ascent)
        max_descent = max(max_descent, descent)
    return _Layout(items, x, max_ascent, max_descent)


def _paint(painter, layout: _Layout, left: float, baseline: float) -> None:
    for box, x, width, ascent, _descent in layout.items:
        if box.kind == "text":
            painter.drawText(QPointF(left + x, baseline), box.text)
            continue
        num: _Layout = box.num_layout
        den: _Layout = box.den_layout
        num_baseline = baseline - GAP - num.descent + 0
        _paint(painter, num, left + x + (width - num.width) / 2, num_baseline)
        painter.drawLine(
            QPointF(left + x + 1, baseline - 1), QPointF(left + x + width - 1, baseline - 1)
        )
        den_baseline = baseline + 1 + den.ascent
        _paint(painter, den, left + x + (width - den.width) / 2, den_baseline)


class MathDelegate(QStyledItemDelegate):
    """用分数线显示除法的单元格渲染器。"""

    def paint(self, painter, option, index) -> None:
        text = index.data(Qt.DisplayRole)
        if not isinstance(text, str) or not text:
            return super().paint(painter, option, index)

        painter.save()
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.brush(QPalette.Highlight))
            color = option.palette.color(QPalette.HighlightedText)
        else:
            color = option.palette.color(QPalette.Text)
        painter.setPen(QPen(color))

        metrics = QFontMetricsF(option.font)
        layout = _measure(parse_boxes(text), metrics)
        rect = option.rect.adjusted(0, 4, 0, -4)
        baseline = rect.top() + (rect.height() - layout.height) / 2 + layout.ascent
        _paint(painter, layout, rect.left() + PADDING, baseline)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        text = index.data(Qt.DisplayRole)
        base = super().sizeHint(option, index)
        if not isinstance(text, str) or not text:
            return base
        metrics = QFontMetricsF(option.font)
        layout = _measure(parse_boxes(text), metrics)
        return QSize(int(layout.width) + PADDING * 2 + 4, int(layout.height) + 12)
