"""打印版本号。

版本号唯一来源是 ``src/physics_calc/__init__.py`` 里的 ``__version__``：
安装包文件名、程序「关于」对话框都从这里取，避免两处版本不一致。

用法：``python tools/version.py`` → ``1.0.0``
"""

from __future__ import annotations

import pathlib
import re
import sys


def read_version() -> str:
    path = pathlib.Path(__file__).resolve().parents[1] / "src" / "physics_calc" / "__init__.py"
    text = path.read_text(encoding="utf-8")
    match = re.search(r"__version__\s*=\s*[\"']([^\"']+)[\"']", text)
    if match is None:
        raise SystemExit(f"无法从 {path} 读取 __version__")
    return match.group(1)


def main() -> int:
    sys.stdout.write(read_version() + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
