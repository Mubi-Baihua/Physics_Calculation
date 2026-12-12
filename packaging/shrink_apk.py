"""APK 收尾：正确压缩并对齐资源后，用固定 key 重签和尽量 strip 调试符号。

签名是**硬性要求**：无论上游 p4a/AGP 用哪把 key 产出这个包，这里都用仓库里
那把固定 debug keystore 重新签一遍，保证打出来的每个包签名完全一致、可覆盖
安装。历史上这里曾拿「原包签名」和「固定 key 签名」比较，不一致就跳过重签，
结果上游随机签名时反而把随机签名包原样留下，导致每次打包签名都变、覆盖安装
失败。现在改成无条件重签，校验目标也变成「产出确实是固定 key 签的」。

``resources.arsc`` 必须保持未压缩，并用 ``zipalign`` 对齐，否则 Android 11+
会拒绝安装。strip 调试符号是 best-effort 体积优化；固定签名和 zipalign
是硬性要求，缺少工具或操作失败时返回非零。

用法：:

    python packaging/shrink_apk.py <apk> [--keystore packaging/debug_keystore.b64]

环境变量 ``ANDROID_SDK`` / ``ANDROID_HOME`` 指向 SDK；脚本在其 build-tools
下找 apksigner / zipalign，在 SDK 的 ndk 下找 llvm-strip。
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


def _keystore_cert_sha256(keystore: str) -> str:
    """用 keytool 读固定 keystore 自身的证书指纹，作为期望签名的基准。"""
    keytool = shutil.which("keytool") or ""
    if not keytool:
        return ""
    out = _run([
        keytool, "-list", "-v", "-keystore", keystore,
        "-storepass", "android", "-alias", "androiddebugkey",
    ])
    text = out.stdout + out.stderr
    # keytool 输出形如：SHA256: 0D:18:3F:...
    match = re.search(r"SHA256:\s*([0-9A-Fa-f:]+)", text)
    if match:
        return match.group(1).replace(":", "").upper()
    return ""


def _materialize_apk(apk: str, work: str) -> str:
    """把 APK 解包、去掉旧签名目录，重新打包成未签名 APK。"""
    unpacked = os.path.join(work, "apk")
    os.makedirs(unpacked, exist_ok=True)
    with zipfile.ZipFile(apk) as archive:
        archive.extractall(unpacked)
    # 去掉上一手签名，避免和新签名混在一起
    meta_inf = os.path.join(unpacked, "META-INF")
    if os.path.isdir(meta_inf):
        for name in os.listdir(meta_inf):
            if name.upper().endswith((".SF", ".RSA", ".DSA", ".EC", "MANIFEST.MF", ".SIG")):
                try:
                    os.remove(os.path.join(meta_inf, name))
                except OSError:
                    pass
    rebuilt = os.path.join(work, "unsigned.apk")
    with zipfile.ZipFile(rebuilt, "w", zipfile.ZIP_DEFLATED) as archive:
        for root, _dirs, files in os.walk(unpacked):
            for name in files:
                full = os.path.join(root, name)
                relative = os.path.relpath(full, unpacked)
                compression = (
                    zipfile.ZIP_STORED
                    if relative.replace("\\", "/") == "resources.arsc"
                    else zipfile.ZIP_DEFLATED
                )
                archive.write(full, relative, compress_type=compression)
    return rebuilt


def shrink(apk: str, b64_file: str) -> int:
    """无条件用固定 key 重签 APK（签名归一化），顺带 strip 调试符号。

    返回 0 表示这个包已被确定性地用固定 key 签好；非 0 表示签名无法保证，
    调用方必须让构建失败，绝不能把签名不定的包当产物。
    """
    if not os.path.isfile(apk):
        print(f"[shrink_apk] 找不到 APK：{apk}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as work:
        # 1. 固定 keystore 必须可用——这是签名的源头，缺了就没法保证覆盖安装
        try:
            keystore = _materialize_keystore(b64_file, work)
        except (OSError, ValueError) as error:
            print(f"[shrink_apk] 固定 keystore 不可用（签名无法保证）：{error}", file=sys.stderr)
            return 1

        # 2. 签名和对齐工具是必需的；strip 工具只是可选优化
        sdk = _sdk_root()
        apksigner = _newest_build_tool(sdk, "apksigner")
        if not apksigner:
            print("[shrink_apk] 找不到 apksigner，无法重签，构建应失败", file=sys.stderr)
            return 1
        zipalign = _newest_build_tool(sdk, "zipalign")
        if not zipalign:
            print("[shrink_apk] 找不到 zipalign，无法保证 resources.arsc 对齐", file=sys.stderr)
            return 1
        stripper = _llvm_strip(sdk)

        before = os.path.getsize(apk)
        try:
            unsigned = _materialize_apk(apk, work)
        except (OSError, zipfile.BadZipFile) as error:
            print(f"[shrink_apk] 解包/重打包失败：{error}", file=sys.stderr)
            return 1

        # 3. strip 调试符号（best-effort），保留动态符号表（含 __hash_memory）
        stripped = 0
        if stripper:
            unpacked = os.path.join(work, "apk")
            for root, _dirs, files in os.walk(os.path.join(unpacked, "lib")):
                for name in files:
                    if not name.endswith(".so"):
                        continue
                    so = os.path.join(root, name)
                    if _run([stripper, "--strip-debug", so]).returncode == 0:
                        stripped += 1

        aligned = os.path.join(work, "aligned.apk")
        result = _run([zipalign, "-p", "-f", "4", unsigned, aligned])
        if result.returncode != 0:
            print(f"[shrink_apk] APK 对齐失败：{result.stderr.strip()}", file=sys.stderr)
            return 1
        checked = _run([zipalign, "-c", "-p", "4", aligned])
        if checked.returncode != 0:
            print(f"[shrink_apk] APK 对齐校验失败：{checked.stderr.strip()}", file=sys.stderr)
            return 1

        # 4. 无条件用固定 key 重签（v1 + v2）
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
            print(f"[shrink_apk] 用固定 key 重签失败：{result.stderr.strip()}", file=sys.stderr)
            return 1

        # 5. 校验：产出必须确实由固定 key 签出。keytool 能读到基准就对比，
        #    读不到也至少确认产物有有效证书（apksigner verify 能读出）。
        new_cert = _cert_sha256(apksigner, signed)
        expected = _keystore_cert_sha256(keystore)
        verified = _run([apksigner, "verify", signed])
        if verified.returncode != 0 or not new_cert:
            print(f"[shrink_apk] 重签后的包校验失败（证书={new_cert or '无'}）", file=sys.stderr)
            return 1
        if expected and new_cert != expected:
            print(
                f"[shrink_apk] 重签证书与固定 key 不符（期望 {expected}，实得 {new_cert}）",
                file=sys.stderr,
            )
            return 1

        try:
            shutil.copyfile(signed, apk)
        except OSError as error:
            print(f"[shrink_apk] 写回 APK 失败：{error}", file=sys.stderr)
            return 1

    after = os.path.getsize(apk)
    saved = before - after
    print(
        f"[shrink_apk] 完成：已用固定 key 重签，证书 {new_cert[:16]}…；"
        f"{before / 1024 / 1024:.1f} MB → {after / 1e6:.1f} MB"
        f"（省 {max(0, saved / 1024 / 1024):.1f} MB，strip {stripped} 个 .so）"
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
