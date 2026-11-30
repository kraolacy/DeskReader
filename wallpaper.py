"""Win32 原生窗口工具 + 纯几何函数。

历史命名：早期版本曾含壁纸层嵌入（WorkerW/Progman），已从产品中移除，
本模块现在只保留坐标/点击穿透/出屏保护工具。

关键坑（本机实测，勿回退）：
- 带标题栏窗口 ⇄ 无边框窗口切换时 Qt 会重建窗口，move()/缓存几何带旧 frame
  边距换算会让 y 漂约 31px 且时序不定。解法：切换前用 ClientToScreen 捕获
  客户区原点做锚点，flags 变更 + show() 之后一拍 singleShot(0) 用原生
  SetWindowPos pin 回锚点（隐藏态 Qt 不吸收外部位置变化，pin 必须在 show 后）。
"""
import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020

user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowLongW.restype = ctypes.c_long


def client_origin(hwnd: int) -> tuple:
    """窗口客户区 (0,0) 的屏幕坐标——跨有边框/无边框的稳定锚点。"""
    pt = wintypes.POINT(0, 0)
    if hwnd and user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt)):
        return pt.x, pt.y
    return 0, 0


def pin_to(hwnd: int, x: int, y: int) -> None:
    """把窗口 pin 到指定屏幕坐标（不动尺寸/Z序/焦点）。"""
    if hwnd:
        user32.SetWindowPos(wintypes.HWND(hwnd), None,
                            int(x), int(y), 0, 0,
                            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)


def set_click_through(hwnd: int, on: bool) -> bool:
    """切换鼠标点击穿透（WS_EX_TRANSPARENT）。仅透明态有意义。"""
    if not hwnd:
        return False
    ex = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    if on:
        ex |= WS_EX_LAYERED | WS_EX_TRANSPARENT
    else:
        ex &= ~WS_EX_TRANSPARENT
    user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, ex)
    return True


def is_layered(hwnd: int) -> bool:
    """窗口是否带 WS_EX_LAYERED——Qt 6.11 中途切透明必须 destroy() 重建
    才会有此位（探针 S1/S3 实证），测试用它当屏幕真透明的确定性判据。"""
    if not hwnd:
        return False
    ex = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    return bool(ex & WS_EX_LAYERED)


# ---- 纯几何（可单测）----

def rect_intersects(a: tuple, b: tuple) -> bool:
    """rect = (l, t, r, b)。"""
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def clamp_rect_on_monitors(rect: tuple, monitors: list) -> tuple:
    """rect 与任一显示器有交集即可（允许半出屏）；完全出屏则拉回主屏中央。

    monitors: [(l, t, r, b), ...]，约定 [0] 为主屏。逻辑像素，与 Qt 坐标同口径。
    """
    if not monitors:
        return rect
    for m in monitors:
        if rect_intersects(rect, m):
            return rect
    l, t, r, b = monitors[0]
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    nl = l + max(0, (r - l - w) // 2)
    nt = t + max(0, (b - t - h) // 2)
    return (nl, nt, nl + w, nt + h)
