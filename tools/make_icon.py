"""从一张方形 PNG 生成多尺寸 Windows 图标（.ico）。

Qt 的 ICO 写入插件只能存单张图，Windows 在小尺寸下会直接缩放 256px 那张，
任务栏 / 资源管理器的 16–32px 就会糊。这里按 ICO 容器格式把多张 PNG 拼进
同一个文件（PNG 压缩的 ICO 从 Vista 起就支持），每个尺寸单独降采样。

用法：
    python tools/make_icon.py LOGO/Physics_Calculation.png packaging/app.ico
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

#: Windows 常用的几档，缺了小尺寸时列表视图会明显发虚
SIZES = (16, 24, 32, 48, 64, 128, 256)


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(data)


def build_ico(source: Path, target: Path, sizes=SIZES) -> Path:
    original = QImage(str(source))
    if original.isNull():
        raise SystemExit(f"无法读取图片：{source}")
    if original.width() != original.height():
        raise SystemExit(f"图标需要正方形，当前是 {original.width()}×{original.height()}")

    frames: list[tuple[int, bytes]] = []
    for size in sizes:
        scaled = original.scaled(
            size,
            size,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        frames.append((size, png_bytes(scaled)))

    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = b""
    for size, blob in frames:
        # 宽高字节 0 表示 256
        dimension = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII",
            dimension,
            dimension,
            0,
            0,
            1,
            32,
            len(blob),
            offset,
        )
        offset += len(blob)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(header + entries + b"".join(blob for _size, blob in frames))
    return target


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    source = Path(argv[1])
    target = build_ico(source, Path(argv[2]))
    print(f"已生成 {target}（{target.stat().st_size} 字节，{len(SIZES)} 档尺寸）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
