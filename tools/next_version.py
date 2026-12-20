"""计算/写入下一个版本号（供 Release Action 与测试使用）。

版本号规则（四段）：``主版本.次版本.年份周数.周内序号``

* 前两段 ``主版本.次版本`` 直接取自 ``src/physics_calc/__init__.py`` 里当前的
  ``__version__``（例如当前 ``1.0.0`` → 固定 ``1.0``）；
* 第三段是「两位年份 + 两位 ISO 周数」：``26`` 表示 2026 年，``51`` 表示当年
  第 51 周，合起来是 ``2651``；
* 第四段是这一周里的第几个版本：本周第一次发布为 ``1``，之后依次 ``2``、``3``…
  已发布过的版本从 Git 标签（``v1.0.2651.1`` 这类）里读取。

所以 2026 年第 51 周的第一个版本号形如 ``1.0.2651.1``。

Preview 版本规则独立：``Preview 主版本.次版本.两位年份两位月份两位日期两位时两位分``，
直接取北京时间（UTC+8）的精确年月日时分，例如 ``Preview 1.0.2612201418``；
Preview 发布不把版本号写回分支，只在构建时临时注入。

用法::

    python tools/next_version.py             # 只打印下一个正式版版本号
    python tools/next_version.py --apply     # 同时写回 __init__.py
    python tools/next_version.py --preview   # 打印 Preview 版本号（不写回）
    python tools/next_version.py --set "Preview 1.0.2612201418"  # 写入指定版本号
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
#: Preview 版本统一使用北京时间（UTC+8），与运行环境时区无关
PREVIEW_TZ = _dt.timezone(_dt.timedelta(hours=8))


def is_preview_version(version: str) -> bool:
    """版本号是否带有 Preview 前缀。"""
    return (version or "").strip().startswith(PREVIEW_PREFIX)


def strip_preview_prefix(version: str) -> str:
    text = (version or "").strip()
    if is_preview_version(text):
        return text[len(PREVIEW_PREFIX):].strip()
    return text


def preview_version(
    current: str,
    *,
    now: _dt.datetime | None = None,
) -> str:
    """按精确年月日时分（北京时间）生成 Preview 版本号。"""
    numbers = re.findall(r"\d+", strip_preview_prefix(current))
    major = int(numbers[0]) if numbers else 1
    minor = int(numbers[1]) if len(numbers) > 1 else 0
    moment = now or _dt.datetime.now(PREVIEW_TZ)
    if moment.tzinfo is not None:
        moment = moment.astimezone(PREVIEW_TZ)
    stamp = (
        f"{moment.year % 100:02d}{moment.month:02d}{moment.day:02d}"
        f"{moment.hour:02d}{moment.minute:02d}"
    )
    return f"{PREVIEW_PREFIX} {major}.{minor}.{stamp}"


def next_version(
    current: str,
    *,
    today: _dt.date | None = None,
    existing: list[str] | tuple[str, ...] = (),
    preview: bool = False,
    now: _dt.datetime | None = None,
) -> str:
    """按规则算出下一个版本号。

    ``preview=True`` 时返回按年月日时分生成的 Preview 版本号；
    正式版仍按 ``主.次.年周.序号`` 递增（忽略 Preview 标签）。
    """
    numbers = re.findall(r"\d+", strip_preview_prefix(current))
    major = int(numbers[0]) if numbers else 1
    minor = int(numbers[1]) if len(numbers) > 1 else 0
    if preview:
        return preview_version(current, now=now)
    day = today or _dt.date.today()
    iso = day.isocalendar()
    yy = iso.year % 100
    week = iso.week
    prefix = f"{major}.{minor}.{yy:02d}{week:02d}"
    pattern = re.compile(rf"^v?{re.escape(prefix)}\.(\d+)$")
    seqs = [0]
    for tag in existing:
        match = pattern.match(tag.strip())
        if match:
            seqs.append(int(match.group(1)))
    # 当前源码里的版本若已经是本周版本（即使还没打 tag），也要往后顺延
    match = pattern.match(strip_preview_prefix(current))
    if match:
        seqs.append(int(match.group(1)))
    return f"{prefix}.{max(seqs) + 1}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="计算下一个版本号")
    parser.add_argument("--apply", action="store_true", help="把新版本号写回 __init__.py")
    parser.add_argument("--preview", action="store_true", help="生成 Preview 版本号（年月日时分）")
    parser.add_argument("--today", help="指定日期 YYYY-MM-DD（调试用）")
    parser.add_argument("--now", help="指定 Preview 时间 YYYY-MM-DDTHH:MM（调试用，按北京时间解释）")
    parser.add_argument("--set", dest="set_version", help="直接把指定版本号写入 __init__.py")
    parser.add_argument(
        "--existing",
        default=None,
        help="用逗号分隔的已有版本列表（默认读取 git tag）",
    )
    args = parser.parse_args(argv)
    if args.set_version:
        version = args.set_version.strip()
        if not version:
            parser.error("--set 的版本号不能为空")
        write_version(version)
        sys.stdout.write(version + "\n")
        return 0
    day = _dt.date.fromisoformat(args.today) if args.today else None
    now = _dt.datetime.fromisoformat(args.now) if args.now else None
    existing = (
        [item.strip() for item in args.existing.split(",") if item.strip()]
        if args.existing is not None
        else _git_tags()
    )
    current = read_version()
    version = next_version(
        current, today=day, existing=existing, preview=args.preview, now=now
    )
    if args.apply:
        write_version(version)
    sys.stdout.write(version + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
