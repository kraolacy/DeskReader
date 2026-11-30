"""DeskReader 入口：单实例守护 + 装配启动。

启动行为（用户规格第 1 条）：必弹普通窗口——上次读过书则直入该书阅读页
（普通窗口，不恢复透明态），否则书架页。
"""
import ctypes
import os
import signal
import sys
from ctypes import wintypes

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


def _activate_existing() -> bool:
    """把已运行的 DeskReader 主窗带到前台（隐藏/最小化也拉起）。

    替代旧的"已在运行"死胡同弹窗：再点图标=唤起现有窗口，标准单实例体验。
    """
    user32 = ctypes.windll.user32
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    found = []

    def _cb(hwnd, _lp):
        buf = ctypes.create_unicode_buffer(64)
        if user32.GetWindowTextW(hwnd, buf, 64) \
                and buf.value.startswith("DeskReader"):
            found.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(_cb), 0)
    for hwnd in found:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE：隐藏/最小化都拉起
        user32.SetForegroundWindow(hwnd)
    return bool(found)


def main():
    if not acquire_single_instance():
        if _activate_existing():
            sys.exit(0)
        ctypes.windll.user32.MessageBoxW(
            None, "DeskReader 已在运行，但未能定位其窗口"
            "（请检查任务管理器中的 python.exe）。", "DeskReader", 0x30)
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
