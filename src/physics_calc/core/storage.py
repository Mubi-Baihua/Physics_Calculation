"""数据文件（JSON）的定位、读写与升级同步。

自带一份默认数据（``physics_calc/data/*.json``），首次运行时复制到用户数据目录，
之后界面上做的修改都写回用户目录。

升级时会比对内置文件：只有用户目录里那份**没被改过**的情况下才用新的内置数据覆盖，
所以既能吃到内置数据的更新，也不会冲掉用户自己的改动。
"""

from __future__ import annotations

import hashlib
import json
import os
import pkgutil
from pathlib import Path

APP_DIR_NAME = "PhysicsCalculation"
FILES = {
    "units": "units.json",
    "variables": "variables.json",
    "formulas": "formulas.json",
    "elements": "elements.json",
}
ENV_OVERRIDE = "PHYSICS_CALC_DATA"
STAMP_FILE = ".bundled.json"
#: 计算历史是运行时数据，不属于可同步的内置 JSON：单独存一份，不参与覆盖/导入
HISTORY_FILE = "history.json"
#: 字母变量的赋值（如 x = 1 A）同样单独存一份，重启后继续可用，不参与覆盖/导入
ASSIGNMENTS_FILE = "assignments.json"

#: 最近一次 ensure_user_files() 里被内置数据替换过的文件（供界面提示）
SYNCED: list[str] = []


class DataError(Exception):
    """数据文件读写或格式错误。"""


def bundled_dir() -> Path:
    """内置数据目录（桌面端直接访问用；Android 上请用 bundled_bytes 读取）。"""
    return Path(__file__).resolve().parent.parent / "data"


def bundled_bytes(filename: str) -> bytes:
    """读取内置数据文件的原始字节。

    通过 ``pkgutil`` 走包加载器：桌面端从源码目录读，Android（Flet /
    serious_python）把 Python 代码打进 APK 内的 zip 时也能直接读，
    不依赖 ``__file__`` 是真实文件系统路径。
    """
    try:
        data = pkgutil.get_data("physics_calc", f"data/{filename}")
    except (OSError, ImportError) as exc:
        raise DataError(f"缺少内置数据文件：{filename}（{exc}）") from exc
    if data is None:
        raise DataError(f"缺少内置数据文件：data/{filename}")
    return data


def _digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _digest_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def user_dir() -> Path:
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        return Path(override).expanduser()
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path.home() / ".config" / APP_DIR_NAME


def _load_stamps(directory: Path) -> dict:
    path = directory / STAMP_FILE
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_stamps(directory: Path, stamps: dict) -> None:
    try:
        (directory / STAMP_FILE).write_text(
            json.dumps(stamps, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        pass


def ensure_user_files() -> Path:
    """确保用户目录里有内置的几份 JSON；内置数据更新过就顺手同步。"""
    directory = user_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamps = _load_stamps(directory)
    changed = False
    SYNCED.clear()

    for name, filename in FILES.items():
        target = directory / filename
        bundled = bundled_bytes(filename)
        bundled_digest = _digest_bytes(bundled)
        if not target.exists():
            target.write_bytes(bundled)
            stamps[name] = bundled_digest
            changed = True
            continue

        user_digest = _digest(target)
        known = stamps.get(name)
        if known is None:
            # 没有记录（老版本升级）：把现状当基准，不贸然覆盖
            stamps[name] = user_digest
            changed = True
            continue
        if user_digest == known and bundled_digest != user_digest:
            target.write_bytes(bundled)
            stamps[name] = bundled_digest
            changed = True
            SYNCED.append(filename)

    if changed:
        _save_stamps(directory, stamps)
    return directory


def _read(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as fp:
            data = json.load(fp)
    except FileNotFoundError as exc:
        raise DataError(f"数据文件不存在：{path}") from exc
    except json.JSONDecodeError as exc:
        raise DataError(f"JSON 格式错误（{path.name} 第 {exc.lineno} 行）：{exc.msg}") from exc
    if not isinstance(data, dict):
        raise DataError(f"{path.name} 的顶层必须是对象")
    return data


def read_user(name: str) -> dict:
    ensure_user_files()
    return _read(user_dir() / FILES[name])


def read_user_text(name: str) -> str:
    """读取用户 JSON 原文，允许编辑器打开尚未通过 JSON 解析的文件。"""
    ensure_user_files()
    path = user_dir() / FILES[name]
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise DataError(f"读取失败：{path}（{exc}）") from exc


def read_bundled(name: str) -> dict:
    filename = FILES[name]
    data = bundled_bytes(filename)
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataError(f"内置数据格式错误：{filename}（{exc}）") from exc
    if not isinstance(payload, dict):
        raise DataError(f"{filename} 的顶层必须是对象")
    return payload


def write_user(name: str, data: dict) -> Path:
    ensure_user_files()
    path = user_dir() / FILES[name]
    tmp = path.with_suffix(".json.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
            fp.write("\n")
        tmp.replace(path)
    except OSError as exc:
        raise DataError(f"写入失败：{path}（{exc}）") from exc
    return path


def reset_to_defaults() -> Path:
    """用内置默认覆盖用户数据（会把基准记录一起更新）。"""
    directory = user_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamps = _load_stamps(directory)
    for name, filename in FILES.items():
        bundled = bundled_bytes(filename)
        (directory / filename).write_bytes(bundled)
        stamps[name] = _digest_bytes(bundled)
    _save_stamps(directory, stamps)
    return directory


def read_external(path: str | Path) -> dict:
    """读取一份待导入的外部 JSON（只解析，不写盘）。

    界面层会先拿这份数据做结构校验，确认无误后再调用 :func:`write_imported`。
    """
    source = Path(path)
    try:
        with source.open("r", encoding="utf-8") as fp:
            data = json.load(fp)
    except OSError as exc:
        raise DataError(f"读取失败：{source}（{exc}）") from exc
    except json.JSONDecodeError as exc:
        raise DataError(f"JSON 格式错误（{source.name} 第 {exc.lineno} 行）：{exc.msg}") from exc
    if not isinstance(data, dict):
        raise DataError(f"{source.name} 的顶层必须是对象")
    return data


def write_imported(name: str, data: dict) -> Path:
    """把校验过的外部数据写进用户目录，并标记为「自定义」。

    戳记写成一个绝不会等于文件摘要的字符串：``ensure_user_files()`` 只在
    ``用户文件摘要 == 戳记`` 时用新版内置数据覆盖，导入的内容因此永远不会被
    升级时的内置数据悄悄换掉（和界面上手工编辑的行为一致）。
    """
    path = write_user(name, data)
    stamps = _load_stamps(user_dir())
    stamps[name] = "imported"
    _save_stamps(user_dir(), stamps)
    return path


# ---------------------------------------------------------------------------
# 运行时状态：计算历史 / 字母变量
# ---------------------------------------------------------------------------
def _list_path(filename: str) -> Path:
    directory = user_dir()
    directory.mkdir(parents=True, exist_ok=True)
    return directory / filename


def _load_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def _save_list(path: Path, entries: list[dict]) -> None:
    """原子写入列表文件；保存失败只影响「下次能否恢复」，不打断当前操作。"""
    tmp = path.with_suffix(".json.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fp:
            json.dump(entries, fp, ensure_ascii=False, indent=2)
            fp.write("\n")
        tmp.replace(path)
    except OSError:
        pass


def history_path() -> Path:
    """历史文件的位置；目录不存在就建好。"""
    return _list_path(HISTORY_FILE)


def load_history() -> list[dict]:
    """读取历史记录；文件缺失或损坏时当作空历史，绝不因此拖垮启动。"""
    return _load_list(history_path())


def save_history(entries: list[dict]) -> None:
    """原子写入历史记录。"""
    _save_list(history_path(), entries)


def assignments_path() -> Path:
    """字母变量文件的位置；目录不存在就建好。"""
    return _list_path(ASSIGNMENTS_FILE)


def load_assignments() -> list[dict]:
    """读取上次保存的字母变量；缺失或损坏时当作空，不影响启动。"""
    return _load_list(assignments_path())


def save_assignments(entries: list[dict]) -> None:
    """原子写入字母变量。"""
    _save_list(assignments_path(), entries)
