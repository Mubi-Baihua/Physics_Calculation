"""在 CI 里离线运行 buildozer，并做两处修正。

1. **跳过 sdkmanager 远端索引**

   buildozer 在「Updating SDK build tools if necessary」这一步会调用
   `sdkmanager --list`，把 Google 的远端包索引完整拉一遍。这个过程在
   GitHub Actions 里通常要一两分钟，网络抖动时还会直接退出，而我们的
   buildozer.spec 里设了 android.skip_update = True，只用运行器自带的
   SDK 组件，远端列表完全用不上。
   所以把「查远端有哪些 build-tools」换成「读本地 build-tools 目录」，
   语义等价（可用版本 = 已装版本）、零网络请求。

2. **对齐 libc++_shared.so**

   PySide6 6.12 的 Android 轮子里 `libshiboken6.abi3.so` 引用了
   `std::__ndk1::__hash_memory(void const*, unsigned long)`
   （`_ZNSt6__ndk113__hash_memoryEPKvm`）。这个符号只有 NDK r30 及更新版本的
   libc++ 才导出，r27 / r28 的 libc++_shared.so 里没有，于是 App 一启动就：

       UnsatisfiedLinkError: dlopen failed: cannot locate symbol
       "_ZNSt6__ndk113__hash_memoryEPKvm" referenced by libshiboken6.abi3.so

   PySide6 的部署配方会在编译时把「部署工具下载的 NDK」里的
   libc++_shared.so 拷进 APK，所以这里在 buildozer 动手之前，先用运行器上
   更新的 NDK（r30+）里的那份覆盖掉，libc++ 向下兼容，r28 编出来的
   Qt / shiboken 照样能用。

用法与 `python -m buildozer` 完全一致：
    python packaging/android_build.py -v android debug
"""

import configparser
import glob
import os
import shutil
import subprocess
import sys

#: shiboken6 需要、而 NDK r27/r28 的 libc++ 不导出的符号
REQUIRED_SYMBOL = "__hash_memory"
TARGET_ABI = "aarch64-linux-android"


def _patch_offline_build_tools() -> bool:
    """让 buildozer 不再执行 `sdkmanager --list`。"""
    try:
        from packaging.version import parse
        from buildozer.targets.android import TargetAndroid
    except Exception as error:  # 补丁失败也不能挡住构建
        print(f"[android_build] 跳过离线补丁：{error}", flush=True)
        return False

    def _installed_build_tools_versions(self):
        root = os.path.join(self.android_sdk_dir, "build-tools")
        versions = []
        if os.path.isdir(root):
            for name in sorted(os.listdir(root)):
                try:
                    versions.append(parse(name))
                except Exception:
                    pass
        if not versions:
            versions = [parse("0")]
        joined = ", ".join(str(version) for version in sorted(versions))
        self.logger.info(
            f"[android_build] 使用本地已装 build-tools（跳过 sdkmanager --list）：{joined}"
        )
        return versions

    TargetAndroid._android_list_build_tools_versions = _installed_build_tools_versions
    return True


def _read_spec(path: str = "buildozer.spec") -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    parser.read(path, encoding="utf-8")
    return parser


def _libcxx_in_ndk(ndk_dir: str) -> str | None:
    """某个 NDK 里 arm64 用的 libc++_shared.so 路径。"""
    pattern = os.path.join(
        ndk_dir,
        "toolchains",
        "llvm",
        "prebuilt",
        "*",
        "sysroot",
        "usr",
        "lib",
        TARGET_ABI,
        "libc++_shared.so",
    )
    hits = glob.glob(pattern)
    return hits[0] if hits else None


def _defined_symbols(so_path: str) -> str | None:
    """用 llvm-nm 列出动态符号表中的已定义符号。"""
    # .../sysroot/usr/lib/<abi>/libc++_shared.so -> .../prebuilt/<host>/bin/llvm-nm
    prebuilt = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(so_path)))))
    for nm in ("llvm-nm", "llvm-nm.exe"):
        candidate = os.path.join(prebuilt, "bin", nm)
        if os.path.isfile(candidate):
            try:
                out = subprocess.run(
                    [candidate, "-D", "--defined-only", so_path],
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if out.returncode == 0:
                    return out.stdout
            except (OSError, subprocess.SubprocessError):
                pass
    # 兜底：直接看字节（符号名出现在动态字符串表里即认为有）
    try:
        with open(so_path, "rb") as fp:
            return fp.read().decode("latin-1")
    except OSError:
        return None


def _align_libcxx() -> bool:
    """把部署工具用的 NDK 里的 libc++_shared.so 换成导出所需符号的版本。"""
    parser = _read_spec()
    ndk_path = parser.get("app", "android.ndk_path", fallback="").strip()
    sdk_path = parser.get("app", "android.sdk_path", fallback="").strip()
    if not sdk_path:
        sdk_path = os.environ.get("ANDROID_SDK", "")

    if not ndk_path or not os.path.isdir(ndk_path):
        print(f"[android_build] 找不到部署用 NDK（{ndk_path!r}），跳过 libc++ 对齐", flush=True)
        return True

    target = _libcxx_in_ndk(ndk_path)
    if not target:
        print(f"[android_build] {ndk_path} 里没有 libc++_shared.so，跳过对齐", flush=True)
        return True

    if REQUIRED_SYMBOL in (_defined_symbols(target) or ""):
        print(f"[android_build] 当前 libc++ 已导出 {REQUIRED_SYMBOL}，无需替换", flush=True)
        return True

    candidates: list[str] = []
    if sdk_path and os.path.isdir(os.path.join(sdk_path, "ndk")):
        candidates.extend(
            sorted(
                (os.path.join(sdk_path, "ndk", name) for name in os.listdir(os.path.join(sdk_path, "ndk"))),
                reverse=True,
            )
        )
    # 运行器自带的独立 NDK 也一并试
    candidates.extend(sorted(glob.glob(os.path.expanduser("~/.pyside6_android_deploy/android-ndk/*")), reverse=True))

    for ndk_dir in candidates:
        if os.path.abspath(ndk_dir) == os.path.abspath(ndk_path):
            continue
        source = _libcxx_in_ndk(ndk_dir)
        if not source:
            continue
        symbols = _defined_symbols(source)
        if not symbols or REQUIRED_SYMBOL not in symbols:
            continue
        try:
            shutil.copyfile(source, target)
        except OSError as error:
            print(f"[android_build] 替换 libc++_shared.so 失败：{error}", flush=True)
            return False
        print(
            f"[android_build] 已用 {os.path.basename(ndk_dir)} 的 libc++_shared.so 覆盖 "
            f"{os.path.basename(ndk_path)} 里的那份（提供 {REQUIRED_SYMBOL}）",
            flush=True,
        )
        return True

    print(
        f"[android_build] ::error::没有任何 NDK 的 libc++_shared.so 导出 {REQUIRED_SYMBOL}，"
        "打出来的 APK 会一启动就闪退",
        flush=True,
    )
    return False


def main() -> None:
    if _patch_offline_build_tools():
        print("[android_build] 已禁用 sdkmanager 远端索引查询", flush=True)
    if not _align_libcxx():
        raise SystemExit(1)

    from buildozer.scripts.client import main as buildozer_main

    buildozer_main()


if __name__ == "__main__":
    main()
