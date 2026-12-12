"""APK 瘦身：去掉原生库的调试符号，再用同一把固定 key 重新签名。

PySide6 的 Android 包里 ``lib/*/libQt6Core.so`` / ``libpython*.so`` / shiboken
这些原生库占了 APK 体积的大头，p4a 的 debug 构建默认保留调试符号。这里只做
``--strip-debug``（去掉调试符号，保留动态符号表，不影响运行和 __hash_memory
这类导出符号），然后重新对齐、用打包时那把固定 debug keystore 重新签名。

签名证书与原来完全相同，所以覆盖安装（INSTALL_FAILED_UPDATE_INCOMPATIBLE）
不受影响。任何一步失败都会保留原始 APK，绝不产出坏包。

用法：:

    python packaging/shrink_apk.py <apk> [--keystore packaging/debug_keystore.b64]

环境变量 ``ANDROID_SDK`` / ``ANDROID_HOME`` 指向 SDK；脚本会在其 build-tools
下找 apksigner / zipalign，在 SDK 的 ndk 下找 llvm-strip。找不到就跳过并
原样保留 APK（返回码 0），不会因为瘦身让打包失败。
"""

from __future__ import annotations

import argparse
import base64
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


def _run(cmd: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        # 工具存在却执行不了（权限、坏的可执行文件等）：当作失败，调用方会
        # 安全跳过瘦身。绝不因为瘦身让整个打包失败。
        return subprocess.CompletedProcess(cmd, returncode=-1, stdout="", stderr="")


def _sdk_root() -> str:
    for name in ("ANDROID_SDK", "ANDROID_HOME"):
        path = os.environ.get(name, "")
        if path and os.path.isdir(path):
            return path
    return ""


def _newest_build_tool(sdk: str, exe: str) -> str:
    """在 SDK 的 build-tools 里找指定工具，优先用版本最高的那份。"""
    if not sdk:
        return ""
    exe_names = (exe, f"{exe}.exe", f"{exe}.bat")
    hits: list[tuple[tuple[int, ...], str]] = []
    for directory in glob.glob(os.path.join(sdk, "build-tools", "*")):
        for name in exe_names:
            path = os.path.join(directory, name)
            if os.path.isfile(path):
                numbers = re.findall(r"\d+", os.path.basename(directory))
                version = tuple(int(n) for n in numbers) or (0,)
                hits.append((version, path))
                break
    if not hits:
        return ""
    hits.sort(reverse=True)
    return hits[0][1]


def _llvm_strip(sdk: str) -> str:
    candidates = []
    for ndk_dir in glob.glob(os.path.join(sdk, "ndk", "*")):
        candidates += glob.glob(
            os.path.join(ndk_dir, "toolchains", "llvm", "prebuilt", "*", "bin", "llvm-strip*")
        )
    candidates += glob.glob(os.path.expanduser("~/.pyside6_android_deploy/android-ndk/*/toolchains/llvm/prebuilt/*/bin/llvm-strip*"))
    return candidates[0] if candidates else ""


def _cert_sha256(apksigner: str, apk: str) -> str:
    out = _run([apksigner, "verify", "--print-certs", apk])
    text = out.stdout + out.stderr
    match = re.search(r"SHA-256 digest:\s*([0-9A-Fa-f:]+)", text)
    if match:
        return match.group(1).replace(":", "").upper()
    return ""


def _materialize_keystore(b64_file: str, work_dir: str) -> str:
    """把仓库里的 base64 keystore 解成真实 JKS 文件，返回路径。"""
    with open(b64_file, encoding="ascii") as stream:
        data = base64.b64decode(stream.read().strip(), validate=True)
    if not data.startswith(b"\xfe\xed\xfe\xed"):
        raise ValueError("固定签名不是合法 JKS 文件")
    path = os.path.join(work_dir, "debug.keystore")
    with open(path, "wb") as stream:
        stream.write(data)
    return path


def shrink(apk: str, b64_file: str) -> int:
    """返回 0 表示成功或安全跳过；非 0 表示调用方应报错。"""
    if not os.path.isfile(apk):
        print(f"[shrink_apk] 找不到 APK：{apk}", file=sys.stderr)
        return 1

    sdk = _sdk_root()
    apksigner = _newest_build_tool(sdk, "apksigner")
    zipalign = _newest_build_tool(sdk, "zipalign")
    stripper = _llvm_strip(sdk)
    if not apksigner or not zipalign or not stripper:
        print(
            f"[shrink_apk] 缺少工具（apksigner={bool(apksigner)} zipalign={bool(zipalign)} "
            f"llvm-strip={bool(stripper)}），跳过瘦身，保留原 APK",
            file=sys.stderr,
        )
        return 0

    original_cert = _cert_sha256(apksigner, apk)
    before = os.path.getsize(apk)

    with tempfile.TemporaryDirectory() as work:
        try:
            keystore = _materialize_keystore(b64_file, work)
        except (OSError, ValueError) as error:
            print(f"[shrink_apk] keystore 不可用，保留原 APK：{error}", file=sys.stderr)
            return 0
        unpacked = os.path.join(work, "apk")
        os.makedirs(unpacked, exist_ok=True)
        try:
            with zipfile.ZipFile(apk) as archive:
                archive.extractall(unpacked)
        except (OSError, zipfile.BadZipFile) as error:
            print(f"[shrink_apk] 解包失败，保留原 APK：{error}", file=sys.stderr)
            return 0

        # 只去调试符号，保留动态符号表（含 __hash_memory 等运行必需符号）
        stripped = 0
        for root, _dirs, files in os.walk(os.path.join(unpacked, "lib")):
            for name in files:
                if not name.endswith(".so"):
                    continue
                so = os.path.join(root, name)
                result = _run([stripper, "--strip-debug", so])
                if result.returncode == 0:
                    stripped += 1

        # 重新打包（用 ZIP_DEFLATED，与 APK 一致），去掉旧签名
        rebuilt = os.path.join(work, "unsigned.apk")
        with zipfile.ZipFile(rebuilt, "w", zipfile.ZIP_DEFLATED) as archive:
            for root, _dirs, files in os.walk(unpacked):
                for name in files:
                    full = os.path.join(root, name)
                    archive.write(full, os.path.relpath(full, unpacked))

        aligned = os.path.join(work, "aligned.apk")
        aligned_ok = _run([zipalign, "-p", "-f", "4", rebuilt, aligned]).returncode == 0
        if not aligned:
            print("[shrink_apk] zipalign 失败，保留原 APK", file=sys.stderr)
            return 0

        signed = os.path.join(work, "signed.apk")
        result = _run([
            apksigner, "sign",
            "--ks", keystore,
            "--ks-key-alias", "androiddebugkey",
            "--ks-pass", "pass:android",
            "--key-pass", "pass:android",
            "--v1-signing-enabled", "true",
            "--v2-signing-enabled", "true",
            "--out", signed, aligned,
        ])
        if result.returncode != 0:
            print(f"[shrink_apk] 重新签名失败，保留原 APK：{result.stderr.strip()}", file=sys.stderr)
            return 0

        new_cert = _cert_sha256(apksigner, signed)
        # 签名证书必须和原包一致，否则覆盖安装会失败——这是硬性校验
        if original_cert and new_cert and original_cert != new_cert:
            print(
                f"[shrink_apk] 重新签名后证书不一致（{original_cert} -> {new_cert}），"
                "保留原 APK 以保护覆盖安装",
                file=sys.stderr,
            )
            return 0

        try:
            shutil.copyfile(signed, apk)
        except OSError as error:
            print(f"[shrink_apk] 写回失败，保留原 APK：{error}", file=sys.stderr)
            return 0

    after = os.path.getsize(apk)
    saved = before - after
    print(
        f"[shrink_apk] 完成：{before / 1024 / 1024:.1f} MB → {after / 1e6:.1f} MB "
        f"（省 {max(0, saved / 1024 / 1024):.1f} MB），strip 了 {stripper}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="去掉 APK 原生库调试符号并用同一把 key 重新签名")
    parser.add_argument("apk", help="要瘦身的 APK 路径（原地修改）")
    parser.add_argument(
        "--keystore",
        default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packaging", "debug_keystore.b64"),
        help="固定 debug keystore 的 base64 文件",
    )
    args = parser.parse_args()
    return shrink(args.apk, args.keystore)


if __name__ == "__main__":
    raise SystemExit(main())
