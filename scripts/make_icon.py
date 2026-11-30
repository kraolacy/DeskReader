"""生成 icon.ico（PNG-in-ICO 多尺寸），供 PyInstaller --icon 使用。

图标绘制复用 tray.app_icon()（蓝底圆角 + 白"读"字），保证 exe/窗口/托盘同款。
用法：python scripts/make_icon.py [输出路径，默认 icon.ico]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QGuiApplication

SIZES = (16, 24, 32, 48, 64, 128, 256)


def main(out="icon.ico"):
    app = QGuiApplication(sys.argv) if not QGuiApplication.instance() \
        else None
    from tray import app_icon
    icon = app_icon()
    blobs = []
    for s in SIZES:
        pm = icon.pixmap(s, s)
        if pm.isNull() or pm.width() != s:
            pm = pm.scaled(s, s, Qt.AspectRatioMode.IgnoreAspectRatio)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not pm.save(buf, "PNG"):
            raise RuntimeError(f"尺寸 {s} 转 PNG 失败")
        blobs.append(bytes(ba))
    header = struct.pack("<HHH", 0, 1, len(SIZES))
    entries = b""
    offset = 6 + 16 * len(SIZES)
    for s, blob in zip(SIZES, blobs):
        w = 0 if s >= 256 else s  # ICO 用 0 表示 256
        entries += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32,
                               len(blob), offset)
        offset += len(blob)
    with open(out, "wb") as f:
        f.write(header + entries + b"".join(blobs))
    print(f"已生成 {out}（{os.path.getsize(out)} 字节，{len(SIZES)} 个尺寸）")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "icon.ico")
