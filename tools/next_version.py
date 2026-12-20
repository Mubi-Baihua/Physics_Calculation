"""计算/写入下一个版本号（供 Release Action 与测试使用）。

版本号规则（四段）：``主版本.次版本.年份周数.周内序号``

* 前两段 ``主版本.次版本`` 直接取自 ``src/physics_calc/__init__.py`` 里当前的
  ``__version__``（例如当前 ``1.0.0`` → 固定 ``1.0``）；
* 第三段是「两位年份 + 两位 ISO 周数」：``26`` 表示 2026 年，``51`` 表示当年
  第 51 周，合起来是 ``2651``；
* 第四段是这一周里的第几个版本：本周第一次发布为 ``1``，之后依次 ``2``、``3``…
  已发布过的版本从 Git 标签（``v1.0.2651.1`` 这类）里读取。

所以 2026 年第 51 周的第一个版本号形如 ``1.0.2651.1``。

用法::

    python tools/next_version.py             # 只打印下一个正式版版本号
    python tools/next_version.py --apply     # 同时写回 __init__.py
    python tools/next_version.py --preview   # 打印 / 写入 Preview 版本号

Preview 版本与正式版共用同一套递增序号，只在版本号前加 ``Preview``
（例如 ``Preview1.0.2651.4``），对应的 Git 标签为 ``Preview-v1.0.2651.4``。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
INIT_PATH = ROOT / "src" / "physics_calc" / "__init__.py"


def read_version(path: pathlib.Path = INIT_PATH) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"__version__\s*=\s*[\"']([^\"']+)[\"']", text)
    if match is None:
        raise SystemExit(f"无法从 {path} 读取 __version__")
    return match.group(1)


def write_version(version: str, path: pathlib.Path = INIT_PATH) -> None:
    text = path.read_text(encoding="utf-8")
    new_text, count = re.subn(
        r"(__version__\s*=\s*[\"'])([^\"']+)([\"'])",
        lambda m: f"{m.group(1)}{version}{m.group(3)}",
        text,
        count=1,
    )
    if count != 1:
        raise SystemExit(f"无法写入 {path} 的 __version__")
    path.write_text(new_text, encoding="utf-8")


def _git_tags() -> list[str]:
    try:
        output = subprocess.run(
            ["git", "tag", "--list"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        ).stdout
    except OSError:
        return []
    return [line.strip() for line in output.splitlines() if line.strip()]


PREVIEW_PREFIX = "Preview"


def is_preview_version(version: str) -> bool:
    """版本号是否带有 Preview 前缀。"""
    return (version or "").strip().startswith(PREVIEW_PREFIX)


def strip_preview_prefix(version: str) -> str:
    text = (version or "").strip()
    if is_preview_version(text):
        return text[len(PREVIEW_PREFIX):]
    return text


def next_version(
    current: str,
    *,
    today: _dt.date | None = None,
    existing: list[str] | tuple[str, ...] = (),
    preview: bool = False,
) -> str:
    """按规则算出下一个版本号（``preview=True`` 时带 ``Preview`` 前缀）。"""
    numbers = re.findall(r"\d+", current or "")
    major = int(numbers[0]) if numbers else 1
    minor = int(numbers[1]) if len(numbers) > 1 else 0
    day = today or _dt.date.today()
    iso = day.isocalendar()
    yy = iso.year % 100
    week = iso.week
    prefix = f"{major}.{minor}.{yy:02d}{week:02d}"
    # 正式标签 v1.0.2651.1 与 Preview 标签 Preview-v1.0.2651.2 共用序号
    pattern = re.compile(rf"^(?:Preview-)?v?{re.escape(prefix)}\.(\d+)$", re.IGNORECASE)
    seqs = [0]
    for tag in existing:
        match = pattern.match(tag.strip())
        if match:
            seqs.append(int(match.group(1)))
    # 当前源码里的版本若已经是本周版本（即使还没打 tag），也要往后顺延
    match = pattern.match(strip_preview_prefix(current))
    if match:
        seqs.append(int(match.group(1)))
    version = f"{prefix}.{max(seqs) + 1}"
    return f"{PREVIEW_PREFIX}{version}" if preview else version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="计算下一个版本号")
    parser.add_argument("--apply", action="store_true", help="把新版本号写回 __init__.py")
    parser.add_argument("--preview", action="store_true", help="生成带 Preview 前缀的预览版版本号")
    parser.add_argument("--today", help="指定日期 YYYY-MM-DD（调试用）")
    parser.add_argument(
        "--existing",
        default=None,
        help="用逗号分隔的已有版本列表（默认读取 git tag）",
    )
    args = parser.parse_args(argv)
    day = _dt.date.fromisoformat(args.today) if args.today else None
    existing = (
        [item.strip() for item in args.existing.split(",") if item.strip()]
        if args.existing is not None
        else _git_tags()
    )
    current = read_version()
    version = next_version(current, today=day, existing=existing, preview=args.preview)
    if args.apply:
        write_version(version)
    sys.stdout.write(version + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
