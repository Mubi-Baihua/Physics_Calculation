"""在 CI 里离线运行 buildozer，并做四处修正。

1. **跳过 sdkmanager 远端索引**

   buildozer 在「Updating SDK build tools if necessary」这一步会调用
   `sdkmanager --list`，把 Google 的远端包索引完整拉一遍。这个过程在
   GitHub Actions 里通常要一两分钟，网络抖动时还会直接退出，而我们的
   buildozer.spec 里设了 android.skip_update = True，只用运行器自带的
   SDK 组件，远端列表完全用不上。
   所以把「查远端有哪些 build-tools」换成「读本地 build-tools 目录」，
   语义等价（可用版本 = 已装版本）、零网络请求。

2. **去掉启动类的「双击返回退出」提示**

   python-for-android 的 qt 引导里，`PythonActivity.onKeyDown` 对返回键做了
   「两秒内再按一次才退出」的处理：第一次按一定弹一句
   `Click again to close the app`。于是每次想收键盘、想关右键菜单，
   都会先挨一句提示。这里把该方法换成直接交给 Qt，返回键的行为由应用层
   （MainWindow 的事件过滤器）自己决定。

3. **对齐 libc++_shared.so**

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

4. **状态栏配色、深浅色与键盘适配**

   Android 默认状态栏是纯黑，浅色界面上方会出现一条黑带；同时窗口若用
   `adjustPan`，软键盘会直接盖住底部输入区。补丁按系统 UiMode 把状态栏设成
   与界面同色的浅色或深色（图标反色），同时设 `SOFT_INPUT_ADJUST_RESIZE`，
   键盘弹出时窗口会真正变矮，Qt 侧的「紧凑布局」才有机会把标签区收起来、
   保住快捷键。

用法与 `python -m buildozer` 完全一致：
    python packaging/android_build.py -v android debug
"""

import configparser
import base64
import glob
import os
import re
import shutil
import subprocess
import sys

#: 仓库里自带的固定 debug key（base64 文本），不依赖 GitHub Secret
KEYSTORE_B64_FILE = "debug_keystore.b64"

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


#: p4a 启动类里写死的双击退出提示
BACK_TOAST_TEXT = "Click again to close the app"

#: 用来替换 PythonActivity.onKeyDown 的实现
BACK_KEY_OVERRIDE = """    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        // 返回键一律交给 Qt：由应用自己决定（关弹窗 / 收键盘 / 回上一页 / 切后台）。
        // 去掉 p4a 原本的「Click again to close the app」双击退出提示。
        return super.onKeyDown(keyCode, event);
    }
"""


def _patch_back_key_toast() -> bool:
    """把 p4a 启动类里写死的双击退出提示去掉。"""
    try:
        import pythonforandroid
    except Exception as error:  # 补丁失败不能挡住构建
        print(f"[android_build] 找不到 python-for-android，跳过返回键补丁：{error}", flush=True)
        return False

    path = os.path.join(
        os.path.dirname(pythonforandroid.__file__),
        "bootstraps",
        "qt",
        "build",
        "src",
        "main",
        "java",
        "org",
        "kivy",
        "android",
        "PythonActivity.java",
    )
    if not os.path.isfile(path):
        print(f"[android_build] 没有找到 {path}，跳过返回键补丁", flush=True)
        return False

    with open(path, encoding="utf-8") as stream:
        source = stream.read()
    if BACK_TOAST_TEXT not in source:
        print("[android_build] 启动类里已无双击退出提示，跳过补丁", flush=True)
        return False

    pattern = re.compile(
        r"(?:    @Override\n)?    public boolean onKeyDown\(int keyCode, KeyEvent event\) \{.*?\n    \}\n",
        re.DOTALL,
    )
    patched, count = pattern.subn(BACK_KEY_OVERRIDE, source, count=1)
    if count != 1:
        print(
            "[android_build] ::warning::启动类 onKeyDown 结构与预期不符，未打补丁；"
            "真机上仍可能出现双击退出提示",
            flush=True,
        )
        return False

    with open(path, "w", encoding="utf-8") as stream:
        stream.write(patched)
    print("[android_build] 已去掉启动类的「Click again to close the app」双击退出提示", flush=True)
    return True


#: 状态栏配色、深浅色与键盘适配；全限定名，避免依赖启动类里已有的 import
STATUS_BAR_CODE = """        // 状态栏跟随系统深浅色：与内容同色，不出现黑带；键盘弹出时压缩窗口而不是盖住内容
        if (android.os.Build.VERSION.SDK_INT >= 21) {
            boolean darkStatusBar = (getResources().getConfiguration().uiMode
                    & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
                    == android.content.res.Configuration.UI_MODE_NIGHT_YES;
            getWindow().setStatusBarColor(darkStatusBar ? 0xFF1B1B1B : 0xFFF3F3F3);
            if (android.os.Build.VERSION.SDK_INT >= 23) {
                int flags = getWindow().getDecorView().getSystemUiVisibility();
                int lightIcons = android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
                flags = darkStatusBar ? (flags & ~lightIcons) : (flags | lightIcons);
                getWindow().getDecorView().setSystemUiVisibility(flags);
            }
        }
        getWindow().setSoftInputMode(
            android.view.WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
"""
STATUS_BAR_MARK = "状态栏跟随系统深浅色"
OLD_STATUS_BAR_MARK = "状态栏与内容同色"


def _restore_debug_keystore() -> bool:
    """把仓库里那把固定 debug key 放到 AGP 会去找的所有位置。

    AGP 的 debug 签名默认读 ``~/.android/debug.keystore``；CI 的 runner 每次全新，
    文件不存在就随机生成一把，于是新包与手机上旧包签名不一致，只能先卸载。
    这里无条件还原仓库自带的那一把，不再需要配置任何 Secret。
    """
    b64 = os.environ.get("ANDROID_DEBUG_KEYSTORE_B64", "").strip()
    if not b64:
        source = os.path.join(os.path.dirname(os.path.abspath(__file__)), KEYSTORE_B64_FILE)
        if not os.path.isfile(source):
            print(f"[android_build] ::error::找不到固定签名文件 {source}", flush=True)
            return False
        with open(source, encoding="ascii") as stream:
            b64 = stream.read().strip()
    try:
        data = base64.b64decode(b64, validate=True)
    except (ValueError, TypeError) as error:
        print(f"[android_build] ::error::固定签名不是合法 base64：{error}", flush=True)
        return False
    if not data.startswith(b"\xfe\xed\xfe\xed"):  # JKS 文件头
        print("[android_build] ::error::固定签名文件不是 JKS keystore", flush=True)
        return False

    # AndroidLocation 依次可能查这几个 .android 目录，都放一份最保险
    android_dirs = [os.path.join(os.path.expanduser("~"), ".android")]
    user_home = os.environ.get("ANDROID_USER_HOME")
    sdk_home = os.environ.get("ANDROID_SDK_HOME")
    if user_home:
        android_dirs.append(user_home if user_home.endswith(".android") else os.path.join(user_home, ".android"))
    if sdk_home:
        android_dirs.append(os.path.join(sdk_home, ".android"))

    written = []
    for home in dict.fromkeys(android_dirs):
        try:
            os.makedirs(home, exist_ok=True)
            path = os.path.join(home, "debug.keystore")
            if os.path.isfile(path):
                with open(path, "rb") as stream:
                    if stream.read() == data:
                        continue
            with open(path, "wb") as stream:
                stream.write(data)
            os.chmod(path, 0o600)
            written.append(path)
        except OSError as error:
            print(f"[android_build] ::warning::写 {home} 的 debug.keystore 失败：{error}", flush=True)
    for path in written:
        print(f"[android_build] 已还原固定 debug keystore：{path}", flush=True)
    if not written:
        print("[android_build] 固定 debug keystore 已就位，无需改动", flush=True)

    # 打印指纹，方便和 adb / apksigner 的结果核对
    path = os.path.join(android_dirs[0], "debug.keystore")
    try:
        output = subprocess.run(
            ["keytool", "-list", "-v", "-keystore", path, "-storepass", "android",
             "-alias", "androiddebugkey"],
            capture_output=True, timeout=30,
        ).stdout.decode("utf-8", errors="replace")
        for line in output.splitlines():
            if "SHA1" in line or "SHA-1" in line:
                print(f"[android_build] 固定签名指纹 {line.strip()}", flush=True)
                break
    except (OSError, subprocess.SubprocessError):
        pass  # 没装 keytool 不影响签名本身
    return True


def _patch_status_bar() -> bool:
    """按系统深浅色设置状态栏，并强制键盘用 adjustResize。"""
    try:
        import pythonforandroid
    except Exception as error:  # 补丁失败不能挡住构建
        print(f"[android_build] 找不到 python-for-android，跳过状态栏补丁：{error}", flush=True)
        return False

    path = os.path.join(
        os.path.dirname(pythonforandroid.__file__),
        "bootstraps",
        "qt",
        "build",
        "src",
        "main",
        "java",
        "org",
        "kivy",
        "android",
        "PythonActivity.java",
    )
    if not os.path.isfile(path):
        print(f"[android_build] 没有找到 {path}，跳过状态栏补丁", flush=True)
        return False

    with open(path, encoding="utf-8") as stream:
        source = stream.read()
    if STATUS_BAR_MARK in source:
        print("[android_build] 状态栏补丁已打过，跳过", flush=True)
        return True

    if OLD_STATUS_BAR_MARK in source:
        # 本地之前打过只适配浅色的旧补丁：原位替换成跟随深浅色的版本
        old_block = re.compile(
            r"        // " + re.escape(OLD_STATUS_BAR_MARK) + r".*?"
            r"android\.view\.WindowManager\.LayoutParams\.SOFT_INPUT_ADJUST_RESIZE\);\n",
            re.DOTALL,
        )
        patched, count = old_block.subn(STATUS_BAR_CODE, source, count=1)
        if count != 1:
            print("[android_build] ::warning::旧状态栏补丁结构不符，无法升级为深浅色版本", flush=True)
            return False
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(patched)
        print("[android_build] 已把状态栏升级为跟随系统深浅色", flush=True)
        return True

    # 插在 super.onCreate(...) 之后，此时 getWindow() 已经可用
    pattern = re.compile(r"(    public void onCreate\(Bundle savedInstanceState\) \{.*?super\.onCreate\([^;]*\);\n)", re.DOTALL)
    patched, count = pattern.subn(lambda m: m.group(1) + STATUS_BAR_CODE, source, count=1)
    if count != 1:
        print("[android_build] ::warning::启动类 onCreate 结构与预期不符，未打状态栏补丁", flush=True)
        return False

    with open(path, "w", encoding="utf-8") as stream:
        stream.write(patched)
    print("[android_build] 已按系统深浅色设置状态栏，并启用 adjustResize", flush=True)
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
    # 签名必须最先还原：buildozer / AGP 一旦先生成随机 key，后面再覆盖就晚了
    if not _restore_debug_keystore():
        print("[android_build] ::warning::固定签名没还原，这次的包可能无法覆盖安装", flush=True)
    if _patch_offline_build_tools():
        print("[android_build] 已禁用 sdkmanager 远端索引查询", flush=True)
    if not _patch_back_key_toast():
        print("[android_build] 返回键补丁没生效，应用层仍有兜底处理", flush=True)
    if not _patch_status_bar():
        print("[android_build] 状态栏补丁没生效，界面上方可能仍有黑条", flush=True)
    if not _align_libcxx():
        raise SystemExit(1)

    from buildozer.scripts.client import main as buildozer_main

    buildozer_main()


if __name__ == "__main__":
    main()
