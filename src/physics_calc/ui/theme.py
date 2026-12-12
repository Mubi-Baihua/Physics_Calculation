"""界面样式：配色全部交给 Qt 原生的 Fusion 风格，这里只补充几处必要的文字样式。"""

from __future__ import annotations

#: 错误提示用的红色（其余颜色一律取自系统调色板）
WARN = "#c0392b"

QSS = f"""
QLabel#Error {{
    color: {WARN};
    font-weight: 700;
}}
QLabel#Section {{
    font-weight: 600;
}}
QLineEdit#CommandEdit {{
    font-size: 15px;
}}
"""
