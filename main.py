"""DeskReader 入口：单实例守护 + 装配启动。

启动行为（用户规格第 1 条）：必弹普通窗口——上次读过书则直入该书阅读页
（普通窗口，不恢复透明态），否则书架页。
"""
import ctypes
import os
import signal
import sys

MUTEX_NAME = "DeskReader_SingleInstance"
ERROR_ALREADY_EXISTS = 183

_single_mutex = None


def acquire_single_instance() -> bool:
    """取单实例锁；已在运行（含本进程重复调用）返回 False。非 Windows 恒 True。"""
    global _single_mutex
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _single_mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return bool(_single_mutex) and ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def main():
    if not acquire_single_instance():
        ctypes.windll.user32.MessageBoxW(
            None, "DeskReader 已在运行（请查看任务栏/托盘）。", "DeskReader", 0x40)
        sys.exit(2)

    from PySide6.QtWidgets import QApplication

    from book import Library
    from config import load_config
    from hotkeys import Hotkeys
    from main_window import MainWindow
    import tray as tray_mod

    app = QApplication(sys.argv)
    app.setApplicationName("DeskReader")
    app.setWindowIcon(tray_mod.app_icon())  # 任务栏/标题栏图标（托盘也用同款）

    cfg = load_config()
    lib = Library()
    win = MainWindow(cfg, lib)
    win.show()

    recent = lib.most_recent()
    if recent and os.path.isfile(recent.path):
        win.open_book(recent.path)  # 普通窗口直入阅读页，不恢复透明态
    else:
        win.show_bookshelf()

    hk = Hotkeys(cfg.get("hotkeys"))
    hk.triggered.connect(win.handle_hotkey)
    tray_mod.create_tray(win)

    def _shutdown():
        hk.stop()
        win.save_all()

    app.aboutToQuit.connect(_shutdown)
    # Ctrl+C 优雅退出（try/except KeyboardInterrupt 会打 traceback，不可用）
    signal.signal(signal.SIGINT, lambda *_a: app.quit())

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
