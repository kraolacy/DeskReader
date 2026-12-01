"""冒烟测试：真实 Windows 平台、隔离数据目录，验证三条用户规格可见结果。

- 规格1：启动弹普通窗口（书架或最近阅读直入，带边框不透明）
- 规格2：书架点开 -> 当前窗口原地切阅读页（不开新窗）
- 规格3：双击正文 -> 整窗透明化（无边框+置顶+纯文字+位置不跳）；再双击复原
"""
import json
import os
import sys

import ctypes
import json
import os
import sys
from ctypes import wintypes

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32",
                                reason="仅 Windows 实机验证")

user32 = ctypes.windll.user32

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from book import Library
from config import load_config
from main_window import MainWindow
from wallpaper import client_origin, is_layered


@pytest.fixture(scope="module")
def qapp():
    os.environ["DESKREADER_NO_HOTKEYS"] = "1"
    os.environ["DESKREADER_NO_TRAY"] = "1"
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def env(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("DESKREADER_DATA_DIR", str(tmp_path))
    yield tmp_path
    for w in QApplication.topLevelWidgets():
        w.close()
        w.deleteLater()
    QTest.qWait(50)


def _make_window(tmp_path, book_text=None):
    p = tmp_path / "测试书_测试作者.txt"
    if book_text is None:
        book_text = "第一章 开始\n" + "正文内容一行。\n" * 400 + \
                    "第二章 转折\n" + "后续内容一行。\n" * 400
    p.write_text(book_text, encoding="utf-8")
    lib = Library()
    lib.add_file(str(p))
    lib.save()
    win = MainWindow(load_config(), lib)
    win.show()
    QTest.qWait(100)
    return win, p


def _is_framed(win):
    return (not (win.windowFlags() & Qt.WindowType.FramelessWindowHint)
            and not win.testAttribute(
                Qt.WidgetAttribute.WA_TranslucentBackground))


# ---- 规格 1：启动必弹普通窗口 ----

def test_startup_shelf_framed(env):
    win, _p = _make_window(env)
    assert win.isVisible()
    assert _is_framed(win)
    assert win.stack.currentWidget() is win.shelf
    assert not win._transparent
    assert win.windowTitle() == "DeskReader 书架"


def test_startup_direct_open_framed_not_transparent(env):
    # 有最近阅读且文件在 -> 直入阅读页，但仍是普通窗口（不恢复透明态）
    win, p = _make_window(env)
    win.open_book(str(p))
    assert win.stack.currentWidget() is win.reader
    assert _is_framed(win)


def test_geometry_offscreen_clamped_back(env):
    cfg = load_config()
    cfg["geometry"] = [-9000, -9000, 700, 500]
    lib = Library()
    win = MainWindow(cfg, lib)
    win.show()
    QTest.qWait(50)
    assert win.geometry().intersects(
        QGuiApplication.primaryScreen().geometry())


# ---- 规格 2：点开原地切阅读页，不开新窗 ----

def test_open_book_inplace_same_window(env):
    win, p = _make_window(env)
    mains_before = [w for w in QApplication.topLevelWidgets()
                    if isinstance(w, MainWindow)]
    assert win.open_book(str(p)) is True
    QTest.qWait(50)
    assert win.stack.currentWidget() is win.reader
    # 没有新窗口被创建
    mains_after = [w for w in QApplication.topLevelWidgets()
                   if isinstance(w, MainWindow)]
    assert mains_after == mains_before
    assert "测试书" in win.windowTitle()
    assert "1/2" in win.windowTitle()


def test_shelf_search_filters(env):
    win, p = _make_window(env)
    QTest.qWait(50)
    win.shelf.reload_books()
    assert win.shelf.list.count() == 1
    win.shelf.search.setText("不存在的书名")
    assert win.shelf.list.count() == 0
    win.shelf.search.setText("测试书")
    assert win.shelf.list.count() == 1


def test_chapter_navigation(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(50)
    win.handle_hotkey("next_chapter")
    assert "2/2" in win.windowTitle() and "第二章 转折" in win.windowTitle()
    assert "第二章 转折" in win.reader.text.toPlainText()
    win.handle_hotkey("prev_chapter")
    assert "1/2" in win.windowTitle()


# ---- 规格 3：双击透明化 / 再双击复原 ----

def _double_click_text(win):
    vp = win.reader.text.viewport()
    QTest.mouseDClick(vp, Qt.MouseButton.LeftButton,
                      pos=vp.rect().center())


def test_double_click_transparent_pinned(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    before = client_origin(int(win.winId()))
    _double_click_text(win)
    QTest.qWait(300)  # 等 singleShot(0) 的原生 pin
    assert win._transparent
    assert win.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert not win.reader.toolbar.isVisible()  # 只留文字
    # 11-30 白板事故：Qt 6.11 中途切透明必须 destroy() 重建原生窗口，
    # 否则无 WS_EX_LAYERED，屏幕上是不透明白板 + 滚动残留旧字。
    # widget grab 的 alpha 断言抓不住这一层，必须查原生窗口样式。
    assert is_layered(int(win.winId()))
    after = client_origin(int(win.winId()))
    # 原地：客户区原点漂移不超过 2px
    assert abs(after[0] - before[0]) <= 2 and abs(after[1] - before[1]) <= 2


def _screen_band_lum(win, y0, y1):
    """客户区 y0..y1 屏幕带平均亮度（窗口自身区域，与桌面内容无关）。"""
    from PySide6.QtGui import QGuiApplication
    hwnd = int(win.winId())
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    cx, cy = client_origin(hwnd)
    screen = QGuiApplication.primaryScreen()
    pm = screen.grabWindow(0, cx, cy + y0, max(1, rect.right - cx), y1 - y0)
    img = pm.toImage()
    s = n = 0
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 4):
            c = img.pixelColor(x, y)
            s += (c.red() * 299 + c.green() * 587 + c.blue() * 114) // 1000
            n += 1
    return s // max(n, 1)


def test_double_click_back_to_framed(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    geo_before = win.geometry()
    _double_click_text(win)
    QTest.qWait(200)
    assert win._transparent
    _double_click_text(win)
    QTest.qWait(200)
    assert not win._transparent
    assert _is_framed(win)
    assert not is_layered(int(win.winId()))  # 返回普通态：LAYERED 应随重建清除
    assert win.reader.toolbar.isVisible()
    # 12-01 黑条回归：透明往返后工具栏屏幕亮度必须正常（修复前纯黑 ~13）
    assert _screen_band_lum(win, 0, 24) > 100, "透明往返后工具栏成黑条"
    # 几何恢复为进入前的普通态（±2px 容差）
    g = win.geometry()
    assert abs(g.x() - geo_before.x()) <= 2
    assert abs(g.y() - geo_before.y()) <= 2
    assert abs(g.width() - geo_before.width()) <= 2


def test_hotkey_toggle_and_opacity_and_page(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    sb = win.reader.text.verticalScrollBar()
    v0 = sb.value()
    # 热键翻页（与双击等效的 toggle_panel 单独测）
    win.handle_hotkey("next_page")
    assert sb.value() > v0
    win.handle_hotkey("prev_page")
    assert sb.value() == v0
    # 热键透明化（Ctrl+Alt+S 同路径）
    win.handle_hotkey("toggle_panel")
    QTest.qWait(300)
    assert win._transparent
    win.handle_hotkey("toggle_mode")
    QTest.qWait(200)
    assert not win._transparent
    # 不透明度上下限
    for _ in range(30):
        win.handle_hotkey("opacity_up")
    assert win.windowOpacity() == 1.0
    for _ in range(30):
        win.handle_hotkey("opacity_down")
    # Windows 上 windowOpacity 量化到 8bit（0.3*255 取整），容差放宽
    assert win.windowOpacity() == pytest.approx(0.3, abs=0.01)


def test_tray_bookshelf_path_returns_from_transparent(env):
    # 托盘"书架窗口"走 show_bookshelf：透明态下应先还原再回书架
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    win.enter_transparent()
    QTest.qWait(200)
    assert win._transparent
    win.show_bookshelf()
    QTest.qWait(100)
    assert not win._transparent
    assert win.stack.currentWidget() is win.shelf
    assert _is_framed(win)


# ---- 进度持久化 ----

def test_progress_persisted(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    win.handle_hotkey("next_chapter")
    sb = win.reader.text.verticalScrollBar()
    sb.setValue(sb.maximum())
    win._save_progress()   # 只更新内存标脏
    win.flush_progress()   # 显式落盘
    with open(os.path.join(str(env), "books.json"), encoding="utf-8") as f:
        data = json.load(f)
    b = data["books"][0]
    assert b["chapter_index"] == 1
    assert b["scroll_frac"] > 0.9
    assert b["chapters"] == 2


# ---- 字体调节 ----

def test_font_size_hotkeys(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    base = win.reader.text.font().pointSize()
    win.handle_hotkey("font_up")
    assert win.reader.text.font().pointSize() == base + 1
    win.handle_hotkey("font_down")
    win.handle_hotkey("font_down")
    assert win.reader.text.font().pointSize() == base - 1
    # 配置已写回
    with open(os.path.join(str(env), "config.json"), encoding="utf-8") as f:
        cfg_disk = json.load(f)
    assert cfg_disk["appearance"]["font_size"] == base - 1
    # 上下限夹紧
    for _ in range(40):
        win.handle_hotkey("font_down")
    assert win.reader.text.font().pointSize() == 9
    for _ in range(40):
        win.handle_hotkey("font_up")
    assert win.reader.text.font().pointSize() == 32


# ---- 窄窗口（工具栏不得撑死最小宽度） ----

def test_narrow_window_resizable(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    win.resize(300, 400)
    QTest.qWait(50)
    assert win.width() <= 320, f"阅读页最小宽度被撑住：{win.width()}"
    win.show_bookshelf()
    QTest.qWait(50)
    win.resize(280, 380)
    QTest.qWait(50)
    # 书架页保留搜索框+按钮行，318px 是合理下限；阅读页才是要能收窄的主体
    assert win.width() <= 340, f"书架页最小宽度被撑住：{win.width()}"


# ---- 单实例 ----

def test_single_instance_mutex(monkeypatch):
    import main as main_mod
    monkeypatch.setattr(main_mod, "MUTEX_NAME",
                        "DeskReader_TestMutex_9f3a")
    assert main_mod.acquire_single_instance() is True
    assert main_mod.acquire_single_instance() is False


def test_activate_existing_finds_window(env):
    # 二次启动应唤起现有窗口而不是弹"已在运行"死胡同
    import main as main_mod
    win, p = _make_window(env)
    win.show_bookshelf()
    QTest.qWait(50)
    assert main_mod._activate_existing() is True


# ---- 2026-11-30 用户实测穿补充的回归 ----
# （按钮漏接 emit；子控件白底样式残留 -> 透明态白面板。程序化 flags 断言抓不住，
#   必须断言用户看得见的东西：渲染像素透明占比 + 按钮真实点击）

def _alpha_profile(win):
    """抓阅读页渲染图，返回 (alpha==0 占比, alpha<=1 占比)。

    透明态背景必须画 alpha=1 的不可见衬底：真 LAYERED 窗口上 alpha=0
    像素不参与命中测试（滚轮/点击穿透=卡死观感），衬底保证整窗可命中。
    所以：alpha==0 占比要低（衬底铺满），alpha<=1 占比要高（视觉仍近全透明）。
    """
    img = win.reader.grab().toImage()
    w, h = img.width(), img.height()
    total = a0 = a_le1 = 0
    for y in range(0, h, 4):
        for x in range(0, w, 4):
            total += 1
            a = img.pixelColor(x, y).alpha()
            if a == 0:
                a0 += 1
            if a <= 1:
                a_le1 += 1
    return a0 / max(total, 1), a_le1 / max(total, 1)


def test_transparent_visual_and_buttons(env):
    win, p = _make_window(env)
    win.open_book(str(p))
    QTest.qWait(100)
    a0, a_le1 = _alpha_profile(win)
    assert a_le1 < 0.5  # 普通态：白底不透明
    # "透明化"工具栏动作（QToolBar 方案，trigger 走完整接线）
    win.reader.act_ghost.trigger()
    QTest.qWait(300)
    assert win._transparent
    a0, a_le1 = _alpha_profile(win)
    assert a0 < 0.1, "alpha=0 像素会穿透鼠标命中（滚动卡死观感），衬底必须铺满"
    assert a_le1 > 0.5, "衬底视觉上必须仍近全透明"
    # 复原后 "返回书架" 按钮真实点击
    _double_click_text(win)
    QTest.qWait(200)
    assert not win._transparent
    a0, a_le1 = _alpha_profile(win)
    assert a_le1 < 0.5
    win.reader.act_back.trigger()
    QTest.qWait(100)
    assert win.stack.currentWidget() is win.shelf
