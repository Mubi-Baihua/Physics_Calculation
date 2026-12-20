"""在线更新模块测试：``python -m tests.test_updater``

覆盖版本比较、Release 解析与资源选择、镜像源生成、版本号规则，以及
本地 HTTP Range 服务器上的多线程分片下载。
"""

from __future__ import annotations

import datetime as dt
import http.server
import io
import json
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(ROOT))

from physics_calc.core import updater  # noqa: E402
from physics_calc.core.updater import (  # noqa: E402
    ReleaseAsset,
    ReleaseInfo,
    UpdateError,
    candidate_urls,
    check_latest_release,
    download_file,
    fetch_latest_release,
    is_newer,
    parse_version,
)
from tools import next_version  # noqa: E402

CHECKS = 0


def check(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        raise AssertionError(message)


class _FakeResponse(io.BytesIO):
    def __init__(self, payload: bytes, status: int = 200, headers: dict | None = None) -> None:
        super().__init__(payload)
        self.status = status
        self.headers = headers or {}

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def test_versions() -> None:
    check(parse_version("v1.0.2651.1") == (1, 0, 2651, 1), "解析 v 前缀版本号")
    check(is_newer("1.0.2651.1", "1.0.0"), "新规则版本比旧版新")
    check(not is_newer("1.0.0", "1.0.0"), "相同版本不算新")
    check(is_newer("1.0.2651.2", "1.0.2651.1"), "同周序号递增")
    check(is_newer("1.1.0", "1.0.9999.9"), "次版本优先")
    check(not is_newer("1.0.2651.1", "1.0.2651.2"), "旧版本不提示更新")
    check(not is_newer("乱写", "1.0.0"), "非法版本号不崩溃")


def test_assets() -> None:
    assets = (
        ReleaseAsset("Physics Calculation 1.0.2651.1 setup.exe", "https://example/setup.exe", 100),
        ReleaseAsset("PhysicsCalculation-1.0.2651.1-arm64-v8a.apk", "https://example/a.apk", 200),
        ReleaseAsset("PhysicsCalculation-1.0.2651.1-x86_64.apk", "https://example/b.apk", 150),
    )
    info = ReleaseInfo("1.0.2651.1", "v1.0.2651.1", "", "", "", "", assets)
    check(info.asset_for("windows") == assets[0], "Windows 选 setup.exe")
    check(info.asset_for("android") == assets[1], "Android 优先 arm64 APK")
    check(info.asset_for("linux") is None, "其他平台不选包")
    only_x86 = ReleaseInfo("1", "v1", "", "", "", "", (assets[2],))
    check(only_x86.asset_for("android") == assets[2], "没有 arm64 时退回任意 APK")


def test_urls() -> None:
    url = "https://github.com/o/r/releases/download/v1/a.apk"
    urls = candidate_urls(url, mirrors=("https://mirror.example/",))
    check(urls[0] == url, "官方地址排第一")
    check(urls[1] == "https://mirror.example/" + url, "镜像地址拼接")
    check(len(candidate_urls(url)) > 1, "默认带镜像源")


def test_release_api() -> None:
    global CHECKS
    stable_payload = {
        "tag_name": "v1.0.2651.3",
        "name": "Physics Calculation 1.0.2651.3",
        "body": "- 修复问题（提交人：张三）",
        "html_url": "https://github.com/o/r/releases/tag/v1.0.2651.3",
        "published_at": "2026-12-20T00:00:00Z",
        "assets": [
            {
                "name": "Physics Calculation 1.0.2651.3 setup.exe",
                "browser_download_url": "https://example.com/setup.exe",
                "size": 123,
            }
        ],
    }
    preview_payload = {
        "tag_name": "Preview-v1.0.2612201418",
        "name": "Physics Calculation Preview 1.0.2612201418",
        "body": "- Preview 改动（提交人：李四）",
        "html_url": "https://github.com/o/r/releases/tag/Preview-v1.0.2612201418",
        "published_at": "2026-12-20T06:18:00Z",
        "prerelease": True,
        "assets": [
            {
                "name": "Physics Calculation Preview 1.0.2612201418 setup.exe",
                "browser_download_url": "https://example.com/preview-setup.exe",
                "size": 456,
            }
        ],
    }
    # GitHub /releases 按时间倒序：Preview 排在正式版前面
    releases = [preview_payload, stable_payload]

    def opener(request, timeout=0):
        check(
            "api.github.com" in request.full_url and "/releases" in request.full_url,
            "请求 GitHub Releases API",
        )
        return _FakeResponse(json.dumps(releases).encode("utf-8"))

    latest = fetch_latest_release("o/r", opener=opener)
    check(latest.version == "1.0.2651.3", "正式版忽略 Preview 标签，读取 tag 作为版本")
    check("提交人：张三" in latest.notes, "读取更新说明")
    check(latest.assets[0].size == 123, "读取资源大小")
    preview = fetch_latest_release("o/r", preview=True, opener=opener)
    check(preview.version == "Preview 1.0.2612201418", "Preview 版读取 Preview 标签的版本")
    check(preview.tag == "Preview-v1.0.2612201418", "保留 Preview 标签")
    check("李四" in preview.notes, "Preview 读取自己的更新说明")

    update, current = check_latest_release("1.0.2651.2", repo="o/r", platform="windows", opener=opener)
    check(update is not None and update.version == "1.0.2651.3", "正式版更新不会拿到 Preview 包")
    check("preview" not in update.asset_for("windows").url.lower(), "正式版不下载 Preview 资产")
    check(current.version == "1.0.2651.3", "同时返回最新正式 Release")
    update, _ = check_latest_release("1.0.2651.3", repo="o/r", platform="windows", opener=opener)
    check(update is None, "正式版已是最新时不提示")

    update, _ = check_latest_release("Preview 1.0.2612201417", repo="o/r", platform="windows", opener=opener)
    check(update is not None and update.version == "Preview 1.0.2612201418", "带 Preview 的版本只检查 Preview 标签")
    update, _ = check_latest_release("Preview 1.0.2612201418", repo="o/r", platform="windows", opener=opener)
    check(update is None, "Preview 已是最新时不提示")

    def only_windows(request, timeout=0):
        stable = dict(stable_payload, assets=[])
        return _FakeResponse(json.dumps([stable]).encode("utf-8"))

    def broken(request, timeout=0):
        raise OSError("offline")

    try:
        fetch_latest_release("o/r", opener=broken)
        raise AssertionError("网络失败应抛 UpdateError")
    except UpdateError:
        CHECKS += 1

    try:
        fetch_latest_release("o/r", preview=True, opener=lambda r, timeout=0: _FakeResponse(json.dumps([stable_payload]).encode("utf-8")))
        raise AssertionError("没有 Preview Release 应抛 UpdateError")
    except UpdateError:
        CHECKS += 1


def test_next_version() -> None:
    # 2026-12-20 属于 ISO 2026 年第 51 周
    check(
        next_version.next_version("1.0.0", today=dt.date(2026, 12, 20)) == "1.0.2651.1",
        "主.次取自源码，第三段是年份+周数，第四段从 1 开始",
    )
    check(
        next_version.next_version("2.3.7", today=dt.date(2027, 1, 4)) == "2.3.2701.1",
        "跨年第一周从 1 开始",
    )
    check(
        next_version.next_version(
            "1.0.2651.1",
            today=dt.date(2026, 12, 20),
            existing=["v1.0.2651.1", "v1.0.2651.2", "v1.0.2650.9"],
        )
        == "1.0.2651.3",
        "同周已有版本时序号递增",
    )
    check(
        next_version.next_version(
            "1.0.0", today=dt.date(2026, 12, 20), existing=["v1.0.2625.4"]
        )
        == "1.0.2651.1",
        "不同周重新从 1 计数",
    )
    check(
        next_version.preview_version(
            "1.0.2651.3", now=dt.datetime(2026, 12, 20, 14, 18)
        )
        == "Preview 1.0.2612201418",
        "Preview 版本号直接使用年月日时分",
    )
    check(
        next_version.preview_version(
            "1.0.2651.3",
            now=dt.datetime(2026, 12, 20, 6, 18, tzinfo=dt.timezone.utc),
        )
        == "Preview 1.0.2612201418",
        "Preview 时间统一换算为北京时间",
    )
    check(
        next_version.next_version(
            "Preview 1.0.2612201418",
            today=dt.date(2026, 12, 20),
            existing=["v1.0.2651.3"],
        )
        == "1.0.2651.4",
        "正式版不写回时仍正常顺延，并忽略 Preview 版本",
    )
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "__init__.py"
        target.write_text('"""x"""\n\n__version__ = "1.0.0"\nGITHUB_URL = "x"\n', encoding="utf-8")
        next_version.write_version("1.0.2651.1", target)
        check(next_version.read_version(target) == "1.0.2651.1", "写回 __version__")
        check('GITHUB_URL = "x"' in target.read_text(encoding="utf-8"), "不改动其他内容")
        next_version.write_version("Preview 1.0.2612201418", target)
        check(next_version.read_version(target) == "Preview 1.0.2612201418", "可写入 Preview 版本号")


class _RangeHandler(http.server.BaseHTTPRequestHandler):
    payload = b""
    fail_first = False

    def log_message(self, *args) -> None:  # noqa: D401
        pass

    def do_GET(self) -> None:  # noqa: N802
        data = self.payload
        header = self.headers.get("Range")
        if header and header.startswith("bytes="):
            try:
                start_s, end_s = header[6:].split("-", 1)
                start = int(start_s)
                end = int(end_s) if end_s else len(data) - 1
            except ValueError:
                self.send_error(400)
                return
            end = min(end, len(data) - 1)
            if start > end:
                self.send_error(416)
                return
            chunk = data[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_multithread_download() -> None:
    payload = bytes(range(256)) * 3000  # 约 768 KB，会拆成多个分片
    handler = type("Handler", (_RangeHandler,), {"payload": payload})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}/app.apk"
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "app.apk"
            progress: list[tuple[int, int]] = []
            # 用同一个本地服务器充当「官方 + 镜像」两个源，mirrors=[] 避免尝试外网镜像
            result = download_file(
                [url, url + "?mirror=1"],
                dest,
                progress=lambda done, total: progress.append((done, total)),
                threads=4,
                mirrors=(),
                probe_timeout=3,
            )
            check(result == dest, "返回最终路径")
            check(dest.read_bytes() == payload, "多线程分片拼接后的内容与源文件一致")
            check(not dest.with_name(dest.name + ".part").exists(), "临时分片文件已清理")
            check(progress and progress[-1] == (len(payload), len(payload)), "进度最终到达 100%")
    finally:
        server.shutdown()
        server.server_close()


def test_range_task_reassignment() -> None:
    """多线程下载的空闲线程可从慢任务尾部切走一半继续下。"""
    task = updater._RangeTask(0, 1024 * 1024 - 1)
    tail = updater._split_for_steal(task)
    check(tail is not None, "大分片可切尾分配")
    check(tail.start == task.end + 1, "切出的尾部紧接原任务剩余部分")
    check(tail.pos == tail.start, "新任务从自己的起点开始")
    check(tail.end == 1024 * 1024 - 1, "新任务覆盖原分片末尾")
    check(task.end - task.pos + 1 >= updater.STEAL_MIN, "原任务保留至少一个最小分片")

    progress_task = updater._RangeTask(0, 1024 * 1024 - 1)
    progress_task.pos = 300 * 1024
    tail2 = updater._split_for_steal(progress_task)
    check(tail2 is not None and tail2.start > progress_task.pos, "只切尚未处理的部分")
    check(tail2.start == progress_task.end + 1, "切分后区间首尾相接没有空洞")
    check(progress_task.end + 1 == tail2.start, "原任务尾部缩短")

    tiny = updater._RangeTask(0, updater.STEAL_MIN * 2 - 2)
    check(updater._split_for_steal(tiny) is None, "不足最小粒度时不再切分")


def test_download_cancel_cleans_partial_file() -> None:
    payload = bytes(range(256)) * 8000  # 约 2 MB，保证取消时还在下载
    handler = type("Handler", (_RangeHandler,), {"payload": payload})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}/app.apk"
        cancel = threading.Event()

        def on_progress(done: int, total: int) -> None:
            if done > 0:
                cancel.set()

        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "app.apk"
            try:
                download_file(
                    [url],
                    dest,
                    progress=on_progress,
                    threads=4,
                    mirrors=(),
                    cancel=cancel,
                    probe_timeout=3,
                )
                raise AssertionError("取消后应抛 UpdateError")
            except UpdateError as exc:
                check(str(exc) == "已取消下载", f"取消下载提示：{exc}")
            check(not dest.exists(), "取消后不留下目标文件")
            check(
                not dest.with_name(dest.name + ".part").exists(),
                "取消后清理 .part 临时文件",
            )
    finally:
        server.shutdown()
        server.server_close()


def test_installer_cleanup() -> None:
    """启动清理：只删当前渠道、版本 <= 当前版本的本程序安装包（含 .part 残留）。"""
    check(
        updater.parse_installer_name("Physics Calculation 1.0.2651.3 setup.exe")
        == ("1.0.2651.3", "release"),
        "识别正式版 Windows 安装包（空格）",
    )
    check(
        updater.parse_installer_name("Physics.Calculation.1.0.2651.3.setup.exe")
        == ("1.0.2651.3", "release"),
        "识别浏览器下载后的点分文件名",
    )
    check(
        updater.parse_installer_name("Physics Calculation Preview 1.0.2612201424 setup.exe")
        == ("1.0.2612201424", "preview"),
        "识别 Preview 版 Windows 安装包",
    )
    check(
        updater.parse_installer_name("PhysicsCalculation-1.0.2651.1-arm64-v8a.apk")
        == ("1.0.2651.1", "release"),
        "识别正式版 APK",
    )
    check(
        updater.parse_installer_name("PhysicsCalculation-Preview-1.0.2612201424-arm64-v8a.apk")
        == ("1.0.2612201424", "preview"),
        "识别 Preview 版 APK",
    )
    check(
        updater.parse_installer_name("PhysicsCalculation-Preview-1.0.2612201424-arm64-v8a.apk.part")
        == ("1.0.2612201424", "preview"),
        "识别未下载完的 .part 安装包",
    )
    check(updater.parse_installer_name("PhysicsCalculation-Android-APK.zip") is None, "zip 不算安装包")
    check(updater.parse_installer_name("notes.txt") is None, "无关文件不匹配")

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        removed_names = [
            "Physics Calculation 1.0.2651.1 setup.exe",
            "Physics.Calculation.1.0.2651.3.setup.exe",  # 当前版本也要删
            "PhysicsCalculation-1.0.2651.2-arm64-v8a.apk",
            "Physics Calculation 1.0.2651.2 setup.exe.part",  # 中断的下载残留
        ]
        kept_names = [
            "Physics Calculation 1.0.2651.4 setup.exe",  # 比当前版本新，保留
            "PhysicsCalculation-1.0.2651.4-arm64-v8a.apk",
            "Physics Calculation Preview 1.0.2612201418 setup.exe",  # 另一渠道
            "PhysicsCalculation-Preview-1.0.2612201418-arm64-v8a.apk",
            "PhysicsCalculation-Android-APK.zip",
            "未确认 750135.crdownload",
        ]
        for name in removed_names + kept_names:
            (folder / name).write_bytes(b"x")
        (folder / "Physics Calculation 1.0.2651.1 setup.exe.dir").mkdir()
        removed = updater.cleanup_installers(folder, "1.0.2651.3")
        check(
            sorted(path.name for path in removed) == sorted(removed_names),
            f"删除当前及之前版本的安装包：{[p.name for p in removed]}",
        )
        for name in kept_names:
            check((folder / name).exists(), f"保留 {name}")
        check(
            (folder / "Physics Calculation 1.0.2651.1 setup.exe.dir").is_dir(),
            "同名文件夹不删除",
        )
        check(updater.cleanup_installers(folder, "1.0.2651.3") == [], "再次清理没有可删文件")

        # Preview 渠道：只清 Preview 安装包，且只删不高于当前 Preview 版本
        preview_older = "PhysicsCalculation-Preview-1.0.2612201418-arm64-v8a.apk"
        preview_newer = "PhysicsCalculation-Preview-1.0.2612201424-arm64-v8a.apk"
        (folder / preview_older).write_bytes(b"x")
        (folder / preview_newer).write_bytes(b"x")
        preview_setup = "Physics Calculation Preview 1.0.2612201418 setup.exe"
        removed = updater.cleanup_installers(folder, "Preview 1.0.2612201420")
        check(
            sorted(path.name for path in removed) == sorted([preview_older, preview_setup]),
            f"Preview 版只清旧 Preview 包：{[path.name for path in removed]}",
        )
        check(not (folder / preview_setup).exists(), "旧 Preview 安装包被删除")
        check((folder / preview_newer).exists(), "更新版本的 Preview 包保留")
        check(
            (folder / "Physics Calculation 1.0.2651.4 setup.exe").exists(),
            "Preview 清理不碰正式版安装包",
        )

    check(updater.cleanup_installers(Path(directory) / "missing", "1.0.2651.3") == [], "目录不存在时静默返回")
    check(updater.cleanup_installers(Path(directory), "not-a-version") == [], "当前版本非法时不清理")


def test_existing_installer_lookup() -> None:
    """下载前复用检测：同名且大小一致的安装包才算已下载，否则重新下载。"""
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        name = "Physics Calculation 1.0.2651.9 setup.exe"
        target = folder / name
        check(updater.find_existing_installer(folder, name, 5) is None, "文件不存在返回 None")
        target.write_bytes(b"12345")
        check(
            updater.find_existing_installer(folder, name, 5) == target,
            "同名且大小一致视为已下载",
        )
        check(
            updater.find_existing_installer(folder, name, 0) == target,
            "大小未知时同名文件即可复用",
        )
        check(updater.find_existing_installer(folder, name, 99) is None, "大小不符视为未下完")
        check(updater.find_existing_installer(folder, "", 5) is None, "空文件名返回 None")
        (folder / "same-name-dir").mkdir()
        check(
            updater.find_existing_installer(folder, "same-name-dir", 0) is None,
            "同名目录不算安装包",
        )
        check(
            updater.find_existing_installer(folder / "missing", name, 5) is None,
            "目录不存在返回 None",
        )


def main() -> int:
    for function in (
        test_versions,
        test_assets,
        test_urls,
        test_release_api,
        test_next_version,
        test_multithread_download,
        test_range_task_reassignment,
        test_download_cancel_cleans_partial_file,
        test_installer_cleanup,
        test_existing_installer_lookup,
    ):
        function()
        print(f"  ok  {function.__name__}")
    print(f"全部 {CHECKS} 项断言通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
