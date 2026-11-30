"""透明态背景亮度采样与文字颜色自适应。

每 1.5s 截窗口所占屏幕区域 -> 缩样 -> 截尾均值（上下各剔 12.5%，把文字像素
当离群值剔除）-> 得到背景亮度；带迟滞阈值决定亮/暗文字，避免边界抖动。
无衬底是用户明确选择，不画任何底色/阴影。
"""
from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QColor, QImage

SAMPLE_INTERVAL_MS = 1500
# 2026-11-30 调整：旧阈值 110/150 会让中暗背景（110-150）保持暗字，
# 暗字压暗桌面=用户眼里的"全黑"。放宽为 140/165：中暗背景直接给亮字。
_LIGHT_TEXT_BELOW = 140   # 亮度低于此值 -> 亮文字
_DARK_TEXT_ABOVE = 165    # 亮度高于此值 -> 暗文字

LIGHT_TEXT = QColor("#f2f2f2")
DARK_TEXT = QColor("#1c1c1c")


def sample_brightness(img: QImage) -> float:
    """QImage -> 背景亮度 0..255（缩样 + 截尾 25% 均值）。"""
    if img.isNull():
        return 255.0
    img = img.convertToFormat(QImage.Format.Format_RGB32).scaled(
        48, 48, Qt.AspectRatioMode.IgnoreAspectRatio)
    vals = []
    w, h = img.width(), img.height()
    for y in range(h):
        for x in range(w):
            v = img.pixel(x, y)  # 0xAARRGGBB 整数，比 pixelColor 快数倍
            vals.append((((v >> 16) & 0xFF) * 299
                         + ((v >> 8) & 0xFF) * 587
                         + (v & 0xFF) * 114) // 1000)
    if not vals:
        return 255.0
    vals.sort()
    k = max(1, len(vals) // 8)  # 上下各剔 12.5%
    core = vals[k:-k] if len(vals) > 2 * k else vals
    return sum(core) / len(core)


def want_light_text(brightness: float, current_light: bool) -> bool:
    """带迟滞：暗背景(<140)要亮字；亮背景(>165)要暗字；中间保持现状。"""
    if brightness < _LIGHT_TEXT_BELOW:
        return True
    if brightness > _DARK_TEXT_ABOVE:
        return False
    return current_light


class AutoColor(QObject):
    """透明态下周期性采样窗口所占屏幕，按背景明暗切换文字颜色。"""

    def __init__(self, geom_provider, set_light_text, parent=None):
        """
        geom_provider: () -> QRect（窗口屏幕几何，逻辑像素）
        set_light_text: (bool) -> None
        """
        super().__init__(parent)
        self._geom = geom_provider
        self._set = set_light_text
        self._timer = QTimer(self)
        self._timer.setInterval(SAMPLE_INTERVAL_MS)
        self._timer.timeout.connect(self.tick)
        self.current_light = False

    def start(self) -> None:
        self.tick()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def defer(self) -> None:
        """顺延采样：滚动等高频操作期间被反复调用，计时器重新倒数，
        操作静默满一个采样间隔后才真正抓屏。仅运行中有效。"""
        if self._timer.isActive():
            self._timer.start()

    def tick(self) -> None:
        rect = self._geom()
        if rect.isEmpty():
            return
        screen = QGuiApplication.screenAt(rect.center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        # grabWindow 使用屏幕物理像素坐标
        dpr = screen.devicePixelRatio()
        pm = screen.grabWindow(0,
                               int(rect.x() * dpr), int(rect.y() * dpr),
                               max(1, int(rect.width() * dpr)),
                               max(1, int(rect.height() * dpr)))
        b = sample_brightness(pm.toImage())
        light = want_light_text(b, self.current_light)
        if light != self.current_light:
            self.current_light = light
            self._set(light)
