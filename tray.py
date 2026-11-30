"""系统托盘 + 程序化应用图标。

图标无外部资源文件，运行时画一个"蓝底圆角 + 白'读'字"的多尺寸 QIcon，
供托盘、任务栏、窗口标题统一使用（此前用系统占位图标，Win11 下常渲染为空白）。

DESKREADER_NO_TRAY=1 或系统无托盘时 create_tray 返回 None（测试隔离）。
"""
import os

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon


def app_icon() -> QIcon:
    """程序化生成应用图标：蓝底圆角方块 + 白色"读"字，16..256 多尺寸。"""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.0, 1.0, size - 2.0, size - 2.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2f6fdb"))
        p.drawRoundedRect(r, size * 0.22, size * 0.22)
        p.setPen(QColor("#ffffff"))
        f = QFont("Microsoft YaHei")
        f.setPixelSize(int(size * 0.62))
        p.setFont(f)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, "读")
        p.end()
        icon.addPixmap(pm)
    return icon


def create_tray(window, parent=None):
    if os.environ.get("DESKREADER_NO_TRAY") == "1":
        return None
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return None
    tray = QSystemTrayIcon(app_icon(), parent)
    tray.setToolTip("DeskReader — 双击小说文字透明化")

    menu = QMenu()
    act_shelf = menu.addAction("书架窗口")
    act_shelf.triggered.connect(window.show_bookshelf)
    menu.addSeparator()
    act_quit = menu.addAction("退出")
    act_quit.triggered.connect(QApplication.quit)
    tray.setContextMenu(menu)

    def _on_activated(reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            window.show_bookshelf()

    tray.activated.connect(_on_activated)
    tray.show()
    return tray
