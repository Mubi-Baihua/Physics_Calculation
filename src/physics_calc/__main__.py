"""入口：既支持 ``python -m physics_calc``，也支持直接运行本文件。"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    # 直接 `python src/physics_calc/__main__.py` 时没有包上下文，手动把 src 加进搜索路径
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from physics_calc.app import main as _main
else:
    from .app import main as _main

if __name__ == "__main__":
    raise SystemExit(_main())
