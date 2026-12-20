"""在线更新：检查 GitHub Release、多镜像源 + 多线程分片下载。

只依赖标准库，电脑端（PySide6）与手机端（Flet）共用：

* :func:`check_latest_release` 读取仓库最新 Release（版本、更新说明、安装包）；
* :func:`is_newer` 比较版本号（``1.0.2651.1`` 按数字分段比较）；
* :func:`download_file` 同时尝试 GitHub 官方与多个镜像源，按 Range 分片
  多线程并发下载，单源失败自动切换，适合手机端提速。
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .. import GITHUB_URL

USER_AGENT = "PhysicsCalculation-Updater"
API_TIMEOUT = 12.0
PROBE_TIMEOUT = 8.0
READ_TIMEOUT = 20.0
CHUNK_MIN = 256 * 1024
#: 分片尾部重新分配的最小粒度：空闲线程从慢线程剩余区间里切走一半
STEAL_MIN = 64 * 1024

#: GitHub 下载加速镜像（前缀 + 原始 GitHub URL）。官方地址始终排在最前，
#: 镜像只是额外尝试；探测失败或被限流的会自动跳过。
MIRROR_PREFIXES: tuple[str, ...] = (
    "https://ghproxy.net/",
    "https://gh-proxy.com/",
    "https://ghfast.top/",
    "https://github.moeyy.xyz/",
)

ProgressCallback = Callable[[int, int], None]


class UpdateError(Exception):
    """检查更新或下载失败（消息可直接展示给用户）。"""


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    url: str
    size: int = 0


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag: str
    name: str
    notes: str
    html_url: str
    published_at: str
    assets: tuple[ReleaseAsset, ...] = ()

    def asset_for(self, platform: str | None = None) -> ReleaseAsset | None:
        """按当前平台挑安装包：Windows 找 setup.exe，Android 找 arm64 APK。"""
        platform = platform or current_platform()
        assets = list(self.assets)
        if not assets:
            return None
        if platform == "android":
            apks = [a for a in assets if a.name.lower().endswith(".apk")]
            arm64 = [a for a in apks if "arm64" in a.name.lower()]
            return (arm64 or apks or [None])[0]
        if platform == "windows":
            exes = [a for a in assets if a.name.lower().endswith(".exe")]
            setups = [a for a in exes if "setup" in a.name.lower()]
            return (setups or exes or [None])[0]
        return None


# ---------------------------------------------------------------------------
# 版本号
# ---------------------------------------------------------------------------
def parse_version(text: str) -> tuple[int, ...]:
    """把 ``v1.0.2651.1`` / ``1.0.2651.1`` 拆成整数元组；解析失败抛 ValueError。"""
    raw = (text or "").strip().lstrip("vV")
    parts = re.findall(r"\d+", raw)
    if not parts:
        raise ValueError(f"无法解析版本号：{text!r}")
    return tuple(int(p) for p in parts)


def is_newer(remote: str, current: str) -> bool:
    """远端版本是否比当前版本新（按分段数字比较，缺的段按 0 补）。"""
    try:
        a = parse_version(remote)
        b = parse_version(current)
    except ValueError:
        return False
    length = max(len(a), len(b))
    a = a + (0,) * (length - len(a))
    b = b + (0,) * (length - len(b))
    return a > b


def current_platform() -> str:
    if sys.platform.startswith("android"):
        return "android"
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def repo_slug(url: str = GITHUB_URL) -> str:
    """从 GitHub 网址取出 ``owner/repo``。"""
    path = urllib.parse.urlparse(url).path.strip("/")
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        raise UpdateError(f"无法从 {url!r} 解析仓库地址")
    return f"{parts[0]}/{parts[1]}"


# ---------------------------------------------------------------------------
# 检查 Release
# ---------------------------------------------------------------------------
PREVIEW_MARK = "preview"


def is_preview_version(version: str) -> bool:
    """版本号中是否带有 ``Preview`` 标记（不区分大小写）。"""
    return PREVIEW_MARK in (version or "").lower()


def _is_preview_release(payload: dict) -> bool:
    """Release 的标签是否带有 Preview 标记。"""
    tag = str(payload.get("tag_name") or "").strip()
    return PREVIEW_MARK in tag.lower()


def _parse_release(payload: dict) -> ReleaseInfo:
    tag = str(payload.get("tag_name") or "").strip()
    if tag.lower().startswith("preview-"):
        # Preview 标签形如 Preview-v1.0.2612201418，对应版本号 Preview 1.0.2612201418
        version = "Preview " + tag[len("preview-"):].lstrip("vV")
    else:
        version = tag.lstrip("vV")
    version = version or str(payload.get("name") or "").strip()
    if not version:
        raise UpdateError("Release 缺少版本号")
    assets = []
    for item in payload.get("assets") or ():
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("browser_download_url") or "").strip()
        if name and url:
            assets.append(
                ReleaseAsset(
                    name=name,
                    url=url,
                    size=int(item.get("size") or 0),
                )
            )
    return ReleaseInfo(
        version=version,
        tag=tag or f"v{version}",
        name=str(payload.get("name") or "").strip(),
        notes=str(payload.get("body") or "").strip(),
        html_url=str(payload.get("html_url") or "").strip(),
        published_at=str(payload.get("published_at") or "").strip(),
        assets=tuple(assets),
    )


def fetch_latest_release(
    repo: str | None = None,
    *,
    preview: bool = False,
    timeout: float = API_TIMEOUT,
    opener: Callable[..., object] | None = None,
) -> ReleaseInfo:
    """请求 GitHub API 获取最新 Release。

    * ``preview=False``（正式版）：只看不带 Preview 标记、也未标为预发布的 Release；
    * ``preview=True``（Preview 版）：只看标签带有 Preview 标记的 Release。
    """
    slug = repo or repo_slug()
    api = f"https://api.github.com/repos/{slug}/releases?per_page=100"
    request = urllib.request.Request(
        api,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("仓库还没有发布任何 Release") from exc
        raise UpdateError(f"检查更新失败：服务器返回 {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError(f"检查更新失败：无法连接更新服务器（{exc}）") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise UpdateError("检查更新失败：服务器返回了无法解析的内容") from exc

    items = payload if isinstance(payload, list) else [payload]
    chosen: dict | None = None
    for item in items:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        marked_preview = _is_preview_release(item)
        if preview:
            if marked_preview:
                chosen = item
                break
        else:
            # 正式版忽略所有带 Preview 标签（以及被 GitHub 标为预发布）的 Release
            if not marked_preview and not item.get("prerelease"):
                chosen = item
                break
    if chosen is None:
        if preview:
            raise UpdateError("仓库还没有发布任何 Preview Release")
        raise UpdateError("仓库还没有发布任何 Release")
    return _parse_release(chosen)


def check_latest_release(
    current: str,
    *,
    repo: str | None = None,
    platform: str | None = None,
    opener: Callable[..., object] | None = None,
    preview: bool | None = None,
) -> tuple[ReleaseInfo | None, ReleaseInfo]:
    """返回 ``(有更新时的 Release, 最新 Release)``；已是最新时第一项为 None。

    当前版本号带 ``Preview`` 时只检查 Preview 标签的 Release；
    正式版本会忽略 Preview 标签，绝不下载 Preview 包。
    """
    if preview is None:
        preview = is_preview_version(current)
    latest = fetch_latest_release(repo, preview=preview, opener=opener)
    if not is_newer(latest.version, current):
        return None, latest
    if latest.asset_for(platform) is None:
        raise UpdateError(
            f"发现新版本 {latest.version}，但没有适用于当前平台的安装包"
        )
    return latest, latest


# ---------------------------------------------------------------------------
# 下载：多镜像 + 多线程分片
# ---------------------------------------------------------------------------
def candidate_urls(url: str, mirrors: Iterable[str] | None = None) -> list[str]:
    """官方地址在前，镜像地址在后（去重）。"""
    result = [url]
    prefixes = MIRROR_PREFIXES if mirrors is None else tuple(mirrors)
    for prefix in prefixes:
        mirror = f"{prefix.rstrip('/')}/{url}"
        if mirror not in result:
            result.append(mirror)
    return result


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "identity",
        "Accept": "*/*",
    }
    if extra:
        headers.update(extra)
    return headers


@dataclass
class _Source:
    url: str
    size: int
    ranges: bool


@dataclass(eq=False)
class _RangeTask:
    """一个待下载/正在下载的字节区间；``end`` 会在运行中被偷尾线程缩短。"""

    start: int
    end: int
    pos: int = 0

    def __post_init__(self) -> None:
        self.pos = self.start


def _split_for_steal(task: _RangeTask) -> _RangeTask | None:
    """从任务尚未处理的尾部切一半给空闲线程；剩余不足最小粒度时返回 None。

    调用方需持有下载锁。切走的是 ``task.pos`` 之后的尾部，本线程已预留的
    区间不会被覆盖，也不会出现空洞。
    """
    remaining = task.end - task.pos + 1
    if remaining < STEAL_MIN * 2:
        return None
    mid = task.pos + remaining // 2
    tail = _RangeTask(mid, task.end)
    task.end = mid - 1
    return tail


def _parse_content_range(value: str | None) -> tuple[int, int, int] | None:
    """解析 ``bytes 0-0/12345`` → (total, start, end)。"""
    if not value:
        return None
    match = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", value.strip())
    if not match:
        return None
    start, end, total = match.groups()
    if total == "*":
        return None
    return int(total), int(start), int(end)


def _probe(url: str, timeout: float = PROBE_TIMEOUT) -> _Source:
    """探测单源：支持 Range 与否、文件大小。"""
    # 先发一个 1 字节的 Range GET：既能拿到总大小，也验证是否支持分片。
    request = urllib.request.Request(
        url, headers=_headers({"Range": "bytes=0-0"}), method="GET"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            content_range = response.headers.get("Content-Range")
            if status == 206:
                parsed = _parse_content_range(content_range)
                if parsed is not None:
                    total, _start, _end = parsed
                    response.read(1)
                    return _Source(url=url, size=total, ranges=True)
            elif status == 200:
                length = int(response.headers.get("Content-Length") or 0)
                # 整文件返回：仅记录大小，不能分片（立刻关闭，不读完响应体）
                return _Source(url=url, size=length, ranges=False)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        pass
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        pass
    # 部分镜像不支持 Range 或用 HEAD 更便宜，再试一次 HEAD 拿大小
    try:
        request = urllib.request.Request(url, headers=_headers(), method="HEAD")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            length = int(response.headers.get("Content-Length") or 0)
            accept = (response.headers.get("Accept-Ranges") or "").lower()
            return _Source(url=url, size=length, ranges=("bytes" in accept) and length > 0)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise UpdateError(str(exc)) from exc


def _probe_all(urls: list[str], timeout: float) -> list[_Source]:
    results: list[_Source] = []
    with ThreadPoolExecutor(max_workers=min(len(urls), 6)) as pool:
        futures = [pool.submit(_probe, u, timeout) for u in urls]
        for index, future in enumerate(futures):
            try:
                results.append(future.result())
            except UpdateError:
                continue
    # 保持官方优先顺序
    order = {u: i for i, u in enumerate(urls)}
    results.sort(key=lambda s: order.get(s.url, 999))
    return results


def _download_stream(
    source: _Source,
    tmp: Path,
    progress: ProgressCallback | None,
    cancel: threading.Event | None,
) -> None:
    """单线程整文件下载（源不支持 Range 时的回退）。"""
    request = urllib.request.Request(source.url, headers=_headers())
    done = 0
    with urllib.request.urlopen(request, timeout=READ_TIMEOUT) as response, open(tmp, "wb") as fp:
        total = int(response.headers.get("Content-Length") or source.size or 0)
        while True:
            if cancel is not None and cancel.is_set():
                raise UpdateError("已取消下载")
            block = response.read(64 * 1024)
            if not block:
                break
            fp.write(block)
            done += len(block)
            if progress is not None:
                progress(done, total or done)
    if source.size and done != source.size:
        raise UpdateError(f"下载不完整：{done}/{source.size} 字节")


def _download_task_range(
    source: _Source,
    task: _RangeTask,
    path: Path,
    cancel: threading.Event | None,
    lock: threading.Lock,
    on_written: Callable[[int], None],
) -> None:
    """从指定源下载任务当前未完成的区间并写入临时文件对应位置。

    每次读取前在锁内预留一小块，被空闲线程切走的尾部不会与本线程重叠；
    中途断流时已经写入的进度保留在 ``task.pos``，下次重试从断点续传。
    """
    with lock:
        start = task.pos
        end = task.end
    if start > end:
        return
    request = urllib.request.Request(
        source.url,
        headers=_headers({"Range": f"bytes={start}-{end}"}),
    )
    with urllib.request.urlopen(request, timeout=READ_TIMEOUT) as response:
        status = getattr(response, "status", 200)
        if status != 206:
            raise UpdateError("源不支持分片下载")
        with open(path, "r+b") as fp:
            fp.seek(start)
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateError("已取消下载")
                with lock:
                    remaining = task.end - task.pos + 1
                    if remaining <= 0:
                        return
                    read_start = task.pos
                    want = min(128 * 1024, remaining)
                    task.pos += want
                try:
                    block = response.read(want)
                except Exception:
                    with lock:
                        task.pos = read_start
                    raise
                if not block:
                    with lock:
                        task.pos = read_start
                    break
                fp.write(block)
                got = len(block)
                if got < want:
                    with lock:
                        task.pos = read_start + got
                    on_written(got)
                    break
                on_written(got)
            with lock:
                if task.pos <= task.end:
                    raise UpdateError(f"分片不完整：缺少 {task.end - task.pos + 1} 字节")


def download_file(
    urls: str | list[str] | tuple[str, ...],
    dest: str | os.PathLike[str],
    *,
    progress: ProgressCallback | None = None,
    threads: int = 16,
    mirrors: Iterable[str] | None = None,
    cancel: threading.Event | None = None,
    probe_timeout: float = PROBE_TIMEOUT,
) -> Path:
    """多源多线程下载到 ``dest``，返回最终路径。

    * ``urls`` 可以是单个原始 GitHub 地址，也可以是多地址里的任意一个；
      会自动补上镜像前缀，并探测各源可用性与 Range 支持。
    * 支持 Range 的源会被多个线程并行分片下载，各分片自动在可用源之间
      轮换与重试；全部源都不支持 Range 时退回单线程。
    * ``progress(done, total)`` 会在多个线程中被调用，UI 侧需自行转到主线程。
    """
    raw = [urls] if isinstance(urls, str) else list(urls)
    candidates: list[str] = []
    seen: set[str] = set()
    for url in raw:
        for candidate in candidate_urls(url, mirrors):
            if candidate not in seen:
                seen.add(candidate)
                candidates.append(candidate)
    if not candidates:
        raise UpdateError("没有可用的下载地址")

    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest_path.with_name(dest_path.name + ".part")

    if progress is not None:
        progress(0, 0)

    if cancel is not None and cancel.is_set():
        raise UpdateError("已取消下载")
    sources = _probe_all(candidates, probe_timeout)
    if cancel is not None and cancel.is_set():
        raise UpdateError("已取消下载")
    if not sources:
        raise UpdateError("所有下载源都无法连接，请检查网络后重试")

    # 优先使用支持 Range 的源做分片；只有不支持 Range 的源时整文件下载。
    range_sources = [s for s in sources if s.ranges and s.size > 0]
    if not range_sources or threads <= 1:
        errors: list[str] = []
        for source in sources:
            if cancel is not None and cancel.is_set():
                raise UpdateError("已取消下载")
            try:
                _download_stream(source, tmp, progress, cancel)
                os.replace(tmp, dest_path)
                return dest_path
            except UpdateError:
                raise
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
                continue
        _cleanup(tmp)
        raise UpdateError("下载失败：" + (errors[0] if errors else "没有可用下载源"))

    total = max(s.size for s in range_sources)
    # 以最大且一致的大小为准；不同源大小不一致的源丢弃，避免拼坏文件
    sources_ranges = [s for s in range_sources if s.size == total]
    if not sources_ranges:
        sources_ranges = range_sources
        total = sources_ranges[0].size

    with open(tmp, "wb") as fp:
        fp.truncate(total)

    # 初始分片：每片至少 256KB、片数约为线程数的 4 倍；空闲线程会从慢线程
    # 剩余区间尾部切走一半继续下载（_split_for_steal），避免收尾阶段只剩少数线程在跑。
    max_threads = max(1, min(int(threads), 16))
    piece_count = max_threads * 4
    ideal = max(CHUNK_MIN, (total + piece_count - 1) // piece_count)
    pending: deque[_RangeTask] = deque()
    offset = 0
    while offset < total:
        end = min(total - 1, offset + ideal - 1)
        pending.append(_RangeTask(offset, end))
        offset = end + 1

    lock = threading.Lock()
    done_bytes = 0
    failures: list[str] = []
    active: list[_RangeTask] = []
    last_emit = 0.0

    if progress is not None:
        progress(0, total)

    def report(delta: int) -> None:
        nonlocal done_bytes, last_emit
        with lock:
            done_bytes += delta
            snapshot = done_bytes
            now = time.monotonic()
            emit = progress is not None and (
                snapshot >= total or now - last_emit >= 0.08
            )
            if emit:
                last_emit = now
        if emit:
            progress(min(snapshot, total), total)

    def claim_task() -> _RangeTask | None:
        """领取一个待下载任务；队列空了就从最慢任务的尾部切一半来帮忙。"""
        with lock:
            if pending:
                task = pending.popleft()
                active.append(task)
                return task
            if not active:
                return None
            largest = max(active, key=lambda item: item.end - item.pos)
            tail = _split_for_steal(largest)
            if tail is None:
                return None
            active.append(tail)
            return tail

    def run_task(task: _RangeTask, worker_index: int) -> None:
        offset_index = (worker_index + task.start // CHUNK_MIN) % len(sources_ranges)
        ordered = (
            sources_ranges[offset_index:] + sources_ranges[:offset_index]
        )
        max_attempts = max(2, len(ordered)) * 2
        attempts = 0
        last_error = ""
        while True:
            with lock:
                if task.pos > task.end:
                    return
                if failures:
                    return
            if cancel is not None and cancel.is_set():
                raise UpdateError("已取消下载")
            source = ordered[attempts % len(ordered)]
            try:
                _download_task_range(source, task, tmp, cancel, lock, report)
                return
            except UpdateError as exc:
                if str(exc) == "已取消下载":
                    raise
                last_error = str(exc)
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
            attempts += 1
            if attempts >= max_attempts:
                raise UpdateError(last_error or "下载失败")
            if attempts % len(ordered) == 0:
                time.sleep(0.2)

    def worker(worker_index: int) -> None:
        while True:
            if cancel is not None and cancel.is_set():
                return
            with lock:
                if failures:
                    return
            task = claim_task()
            if task is None:
                return
            try:
                run_task(task, worker_index)
            except UpdateError as exc:
                if str(exc) == "已取消下载":
                    return
                with lock:
                    failures.append(str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                with lock:
                    failures.append(str(exc))
                return
            finally:
                with lock:
                    if task in active:
                        active.remove(task)

    workers = []
    for index in range(max_threads):
        thread = threading.Thread(
            target=worker, args=(index,), name=f"update-dl-{index}", daemon=True
        )
        thread.start()
        workers.append(thread)
    for thread in workers:
        thread.join()

    if cancel is not None and cancel.is_set():
        _cleanup(tmp)
        raise UpdateError("已取消下载")
    if failures:
        _cleanup(tmp)
        raise UpdateError(f"下载失败：{failures[0]}")
    if done_bytes != total or tmp.stat().st_size != total:
        _cleanup(tmp)
        raise UpdateError("下载不完整，请重试")
    if progress is not None:
        progress(total, total)
    os.replace(tmp, dest_path)
    return dest_path


def _cleanup(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def find_existing_installer(
    directory: str | os.PathLike[str],
    name: str,
    expected_size: int = 0,
) -> Path | None:
    """在 ``directory`` 里查找已下载完整的同名安装包。

    * 文件不存在、不是普通文件或无法访问时返回 None；
    * 已知安装包大小（``expected_size > 0``）时要求文件大小完全一致，
      大小不符视为未下完 / 损坏，返回 None 让调用方重新下载；
    * 大小未知（``expected_size <= 0``）时同名文件即视为已下载。
    """
    if not name:
        return None
    try:
        path = Path(directory) / name
        if not path.is_file():
            return None
        if expected_size > 0 and path.stat().st_size != int(expected_size):
            return None
        return path
    except OSError:
        return None


# ---------------------------------------------------------------------------
# 安装包清理：启动时删除当前版本及更早版本的本程序安装包
# ---------------------------------------------------------------------------
#: 安装包命名（Windows / Android、正式版 / Preview），兼容浏览器下载时把空格换成点的文件名；
#: 末尾允许 ``.part``（下载中断残留）。
_INSTALLER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "preview",
        re.compile(
            r"^Physics[\s._-]*Calculation[\s._-]+Preview[\s._-]+"
            r"(\d+(?:\.\d+)*)[\s._-]+setup\.exe(?:\.part)?$",
            re.I,
        ),
    ),
    (
        "release",
        re.compile(
            r"^Physics[\s._-]*Calculation[\s._-]+"
            r"v?(\d+(?:\.\d+)*)[\s._-]+setup\.exe(?:\.part)?$",
            re.I,
        ),
    ),
    (
        "preview",
        re.compile(
            r"^PhysicsCalculation-Preview-(\d+(?:\.\d+)*)-arm64-v8a\.apk(?:\.part)?$",
            re.I,
        ),
    ),
    (
        "release",
        re.compile(
            r"^PhysicsCalculation-(\d+(?:\.\d+)*)-arm64-v8a\.apk(?:\.part)?$",
            re.I,
        ),
    ),
)


def parse_installer_name(name: str) -> tuple[str, str] | None:
    """识别本程序安装包文件名，返回 ``(版本号, 渠道)``（渠道为 release/preview）。

    只认打包工作流产出的固定命名，不匹配则返回 None。
    """
    for channel, pattern in _INSTALLER_PATTERNS:
        match = pattern.match(name or "")
        if match:
            return match.group(1), channel
    return None


def cleanup_installers(
    directory: str | os.PathLike[str], current_version: str
) -> list[Path]:
    """删除目录里当前渠道、版本不高于 ``current_version`` 的本程序安装包。

    只扫描给定目录（不递归），仅匹配本程序安装包的固定命名，并忽略删除失败
    （例如安装包仍被系统占用）；返回实际删除的文件路径。
    """
    try:
        current = parse_version(current_version)
    except ValueError:
        return []
    channel = "preview" if is_preview_version(current_version) else "release"
    try:
        entries = sorted(Path(directory).iterdir(), key=lambda path: path.name.lower())
    except OSError:
        return []

    removed: list[Path] = []
    for path in entries:
        parsed = parse_installer_name(path.name)
        if parsed is None:
            continue
        version_text, file_channel = parsed
        if file_channel != channel:
            continue
        try:
            version = parse_version(version_text)
        except ValueError:
            continue
        length = max(len(version), len(current))
        padded = version + (0,) * (length - len(version))
        target = current + (0,) * (length - len(current))
        if padded > target:
            continue
        try:
            if not path.is_file():
                continue
            path.unlink()
        except OSError:
            continue
        removed.append(path)
    return removed
