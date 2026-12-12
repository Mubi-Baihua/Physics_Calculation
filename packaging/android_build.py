"""在 CI 里离线运行 buildozer。

buildozer 在「Updating SDK build tools if necessary」这一步会调用
`sdkmanager --list`，把 Google 的远端包索引完整拉一遍。这个过程在
GitHub Actions 里通常要一两分钟，网络抖动时还会直接退出，而我们的
buildozer.spec 里设了 android.skip_update = True，只用运行器自带的
SDK 组件，远端列表完全用不上。

所以这里把「查远端有哪些 build-tools」换成「读本地 build-tools 目录」，
语义等价（可用版本 = 已装版本）、零网络请求，其余流程原样交给 buildozer。

用法与 `python -m buildozer` 完全一致：
    python packaging/android_build.py -v android debug
"""

import os
import sys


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


def main() -> None:
    if _patch_offline_build_tools():
        print("[android_build] 已禁用 sdkmanager 远端索引查询", flush=True)
    from buildozer.scripts.client import main as buildozer_main

    buildozer_main()


if __name__ == "__main__":
    main()
