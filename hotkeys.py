"""全局热键（keyboard 库）。

回调在 keyboard 自己的子线程里执行，triggered 信号经 Qt 自动排队回主线程，
槽（MainWindow.handle_hotkey）一律在主线程跑。
DESKREADER_NO_HOTKEYS=1 时全部跳过（测试隔离）。
"""
import os
import sys

from PySide6.QtCore import QObject, Signal


class Hotkeys(QObject):
    triggered = Signal(str)

    def __init__(self, mapping=None, parent=None):
        super().__init__(parent)
        self._kb = None
        self._names = []
        if os.environ.get("DESKREADER_NO_HOTKEYS") == "1":
            return
        try:
            import keyboard
        except ImportError:
            print("[DeskReader] 未安装 keyboard 库，全局热键不可用",
                  file=sys.stderr)
            return
        self._kb = keyboard
        for name, combo in (mapping or {}).items():
            if not combo:
                continue
            try:
                keyboard.add_hotkey(combo, lambda n=name: self.triggered.emit(n))
                self._names.append(name)
            except Exception as e:  # keyboard 解析失败抛 ValueError 等
                print(f"[DeskReader] 热键注册失败 {name}={combo}: {e}",
                      file=sys.stderr)

    def stop(self):
        if self._kb is not None:
            try:
                self._kb.unhook_all_hotkeys()
            except Exception:
                pass
            self._kb = None
            self._names = []
