"""DeskReader 主窗口：唯一窗口，书架页 ⇄ 阅读页（QStackedWidget 原地切换），
普通带边框态 ⇄ 双击透明化态（原地锚点 pin，31px 坑见 wallpaper.py 模块注释）。

行距说明：PySide6 6.11.1 未导出 QTextOption.setLineHeight 与 LineHeightType 枚举，
本文件改用 QTextBlockFormat.setLineHeight(percent, 1)，type 1 = Qt::ProportionalHeight
（本机探针实证：100%→28px、170%→47.6px、300%→84px，严格比例）。
"""
import os

from PySide6.QtCore import QEvent, QRect, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QGuiApplication, QFont, QPainter,
                           QTextBlockFormat, QTextCursor)
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QFontDialog,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPushButton, QStackedWidget, QTextBrowser,
    QToolBar, QVBoxLayout, QWidget,
)

from background import AutoColor, DARK_TEXT, LIGHT_TEXT
from formats import BookLoadError, load_book_chapters
from config import save_config
from wallpaper import (
    client_origin, clamp_rect_on_monitors, pin_to, rect_intersects,
    set_click_through,
)

GEOM_SAVE_DEBOUNCE_MS = 600
PROGRESS_SAVE_DEBOUNCE_MS = 500
PROGRESS_FLUSH_MS = 10000  # 进度标脏后的静默落盘间隔
OPACITY_MIN, OPACITY_MAX, OPACITY_STEP = 0.3, 1.0, 0.05


class ReaderText(QTextBrowser):
    """正文视图。双击 = 整窗透明化 / 还原（用户规格第 3 条）。"""

    def mouseDoubleClickEvent(self, ev):
        super().mouseDoubleClickEvent(ev)
        win = self.window()
        if isinstance(win, MainWindow):
            win.toggle_transparent()

    def paintEvent(self, ev):
        win = self.window()
        if isinstance(win, MainWindow) and win._transparent:
            # 不可见衬底 alpha=1/255：真 LAYERED 窗口上 alpha=0 像素不参与
            # 命中测试，滚轮/点击会直接穿到下层（用户眼里的"卡死"）。
            # QSS rgba 的 alpha 控制不了这个值（实测被画成 255），
            # 必须 QPainter 精确填。视觉上 0.4% 不可见。
            p = QPainter(self.viewport())
            p.fillRect(self.viewport().rect(), QColor(0, 0, 0, 1))
            p.end()
        super().paintEvent(ev)


class ShelfPage(QWidget):
    """书架页：搜索 + 列表 + 打开/导入/移除。"""

    open_requested = Signal(str)
    remove_requested = Signal(str)
    import_requested = Signal()

    def __init__(self, library, parent=None):
        super().__init__(parent)
        self.lib = library

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索书名 / 作者 / 文件名…")
        self.search.setClearButtonEnabled(True)

        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.setAlternatingRowColors(True)

        # 短文字防最小宽度被撑死，完整含义放 tooltip
        self.btn_open = QPushButton("打开")
        self.btn_import = QPushButton("导入…")
        self.btn_import.setToolTip("导入文件夹")
        self.btn_remove = QPushButton("移除")
        self.btn_remove.setToolTip("移除选中的书（不删文件）")
        self.lbl_count = QLabel("共 0 本")

        lay = QVBoxLayout(self)
        lay.addWidget(self.search)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        for b in (self.btn_open, self.btn_import, self.btn_remove):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.lbl_count)
        lay.addLayout(row)

        self.search.textChanged.connect(self.reload_books)
        self.btn_open.clicked.connect(self._open_current)
        self.btn_import.clicked.connect(self.import_requested.emit)
        self.btn_remove.clicked.connect(self._remove_current)
        self.list.itemDoubleClicked.connect(self._open_current)

    def _open_current(self, *_):
        path = self.current_path()
        if path:
            self.open_requested.emit(path)

    def _remove_current(self, *_):
        path = self.current_path()
        if path:
            self.remove_requested.emit(path)

    def current_path(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def reload_books(self):
        # 坑：选中恢复必须在 clear() 之前捕获，否则连点打开静默无效
        selected = self.current_path()
        query = self.search.text().strip().lower()
        self.list.clear()
        shown = 0
        for b in self.lib.sorted_for_shelf():
            stem = os.path.splitext(os.path.basename(b.path))[0]
            hay = f"{stem}\n{b.title}\n{b.author}".lower()
            if query and query not in hay:
                continue
            label = f"{b.title} — {b.author}" if b.author else b.title
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, b.path)
            item.setToolTip(b.path)
            self.list.addItem(item)
            if selected == b.path:
                self.list.setCurrentItem(item)
            shown += 1
        self.lbl_count.setText(f"共 {shown} 本")


class ReaderPage(QWidget):
    """阅读页：QToolBar + 正文。

    用 QToolBar 而非按钮行：空间不够时自动收进"»"扩展菜单，窗口最小宽度
    不再被一排按钮的 sizeHint 撑死（按钮行方案实测最小 ~714px，且
    setMinimumSize(0,0)/sizePolicy Maximum 均无效）。
    章节进度并入窗口标题（长标签同样会撑死最小宽度）。
    """

    back_requested = Signal()
    transparent_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("readerRoot")

        self.toolbar = QToolBar(self)
        self.toolbar.setMovable(False)
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.act_back = self._act("书架", "返回书架")
        self.act_prev = self._act("◀", "上一章")
        self.act_next = self._act("▶", "下一章")
        self.act_toc = self._act("目录", "目录")
        self.act_font_up = self._act("A+", "字号 +1（Ctrl+Alt+=）")
        self.act_font_down = self._act("A−", "字号 -1（Ctrl+Alt+-）")
        self.act_font = self._act("字体", "选择字体与字号")
        self.act_ghost = self._act("透明", "透明化（双击正文同效）")
        self.act_back.triggered.connect(self.back_requested.emit)
        self.act_ghost.triggered.connect(self.transparent_requested.emit)

        self.text = ReaderText(self)
        self.text.setReadOnly(True)
        self.text.setOpenExternalLinks(False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.toolbar)
        lay.addWidget(self.text, 1)

    def _act(self, text, tip):
        a = self.toolbar.addAction(text)
        a.setToolTip(tip)
        return a


class MainWindow(QMainWindow):
    def __init__(self, cfg, lib, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.lib = lib
        self._transparent = False
        self._click_through = False
        self._light_text = False
        self._framed_geo = None      # (x, y, w, h)：进入透明态前的普通态几何
        self._pending_geo = None
        self._drag_press = None      # 透明态拖窗：按下全局坐标
        self._drag_offset = None
        self._dragging = False
        self._current = None         # 当前打开的 BookEntry
        self._chapters = []          # [(章名, 正文)]
        self._chapter_index = 0

        self.setWindowTitle("DeskReader 书架")
        self.stack = QStackedWidget(self)
        self.shelf = ShelfPage(self.lib, self)
        self.reader = ReaderPage(self)
        self.stack.addWidget(self.shelf)
        self.stack.addWidget(self.reader)
        self.setCentralWidget(self.stack)

        # 透明态文字颜色自适应（背景采样见 background.py）
        self.autocolor = AutoColor(self._screen_rect, self._set_light_text, self)

        # 防抖落盘
        self._geo_timer = QTimer(self)
        self._geo_timer.setSingleShot(True)
        self._geo_timer.setInterval(GEOM_SAVE_DEBOUNCE_MS)
        self._geo_timer.timeout.connect(self._save_geometry_now)
        self._progress_timer = QTimer(self)
        self._progress_timer.setSingleShot(True)
        self._progress_timer.setInterval(PROGRESS_SAVE_DEBOUNCE_MS)
        self._progress_timer.timeout.connect(self._save_progress)
        # 进度标脏后的静默落盘：滚动路径上零磁盘 IO（真实书架 1570 本
        # 全量 json 写盘 15-27ms，滚动中每 500ms 一次=周期性卡顿）
        self._progress_dirty = False
        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(PROGRESS_FLUSH_MS)
        self._flush_timer.timeout.connect(self.flush_progress)

        self._apply_font()
        self._apply_mode_style()
        self._restore_geometry()

        # 信号接线
        self.shelf.open_requested.connect(self.open_book)
        self.shelf.remove_requested.connect(self._remove_book)
        self.shelf.import_requested.connect(self._import_folder)
        self.reader.back_requested.connect(self.show_bookshelf)
        self.reader.transparent_requested.connect(self.toggle_transparent)
        self.reader.act_prev.triggered.connect(
            lambda: self._goto_chapter(self._chapter_index - 1))
        self.reader.act_next.triggered.connect(
            lambda: self._goto_chapter(self._chapter_index + 1))
        self.reader.act_toc.triggered.connect(self.show_toc)
        self.reader.act_font_up.triggered.connect(
            lambda: self._change_font_size(+1))
        self.reader.act_font_down.triggered.connect(
            lambda: self._change_font_size(-1))
        self.reader.act_font.triggered.connect(self._choose_font)
        self.reader.text.verticalScrollBar().valueChanged.connect(
            self._on_scrolled)
        # 透明态左键拖动移窗
        self.reader.text.viewport().installEventFilter(self)

    # ---- 几何 ----
    def _monitors(self):
        prim = QGuiApplication.primaryScreen()
        screens = ([prim] if prim else []) + [
            s for s in QGuiApplication.screens() if s is not prim]
        out = []
        for s in screens:
            g = s.geometry()
            out.append((g.x(), g.y(), g.x() + g.width(), g.y() + g.height()))
        return out

    def _screen_rect(self):
        g = self.geometry()
        return QRect(g.x(), g.y(), g.width(), g.height())

    def _restore_geometry(self):
        g = self.cfg.get("geometry")
        if g and len(g) == 4:
            l, t, w, h = int(g[0]), int(g[1]), int(g[2]), int(g[3])
            cl, ct, cr, cb = clamp_rect_on_monitors(
                (l, t, l + w, t + h), self._monitors())
            self.setGeometry(cl, ct, cr - cl, cb - ct)
        else:
            self.resize(900, 680)

    def moveEvent(self, ev):
        self._note_geometry()
        super().moveEvent(ev)

    def resizeEvent(self, ev):
        self._note_geometry()
        super().resizeEvent(ev)

    def _note_geometry(self):
        if self._transparent or not self.isVisible():
            return
        g = self.geometry()
        self._pending_geo = (g.x(), g.y(), g.width(), g.height())
        self._geo_timer.start()

    def _save_geometry_now(self):
        if self._transparent or self._pending_geo is None:
            return
        self.cfg["geometry"] = list(self._pending_geo)
        self._pending_geo = None
        save_config(self.cfg)

    # ---- 外观 ----
    def _apply_font(self):
        ap = self.cfg["appearance"]
        f = QFont(str(ap.get("font_family", "Microsoft YaHei")))
        f.setPointSize(int(ap.get("font_size", 16)))
        self.reader.text.setFont(f)
        ls = int(float(ap.get("line_spacing", 1.7)) * 100)
        cur = QTextCursor(self.reader.text.document())
        cur.select(QTextCursor.SelectionType.Document)
        bf = QTextBlockFormat()
        # 1 = Qt::ProportionalHeight（PySide6 6.11 未导出枚举，本机探针实证）
        bf.setLineHeight(ls, 1)
        cur.mergeBlockFormat(bf)

    def _apply_mode_style(self):
        ap = self.cfg["appearance"]
        if self._transparent:
            self.reader.toolbar.hide()
            # 子控件自身的样式表优先级高于父级，普通态设在 text 上的白底
            # 必须先清掉，否则透明态白面板残留（用户实测穿帮）
            self.reader.text.setStyleSheet("")
            # 背景 alpha=1 的不可见衬底由 ReaderText.paintEvent 用 QPainter
            # 精确填充（QSS rgba 实测画成 255，不可用）
            color = LIGHT_TEXT if self._light_text else DARK_TEXT
            self.setStyleSheet(
                "QMainWindow, QStackedWidget, QWidget#readerRoot {"
                " background: transparent; }"
                "QToolBar { background: transparent; border: none; }"
                "QTextBrowser { background: transparent; border: none;"
                f" color: {color.name()}; }}")
        else:
            self.reader.toolbar.show()
            # QToolBar 显式 QSS 背景：透明往返 destroy 重建窗口后，原生样式
            # 的主题面板绘制失效，工具栏画成 RGB(0,0,0) 透明底=屏幕黑条
            # （grab() 会垫调色板色所以离屏测试发现不了，必须屏幕级验证）
            self.setStyleSheet(
                "QToolBar { background: palette(window); border: none; }")
            self.reader.text.setStyleSheet(
                "QTextBrowser { background: #ffffff;"
                f" color: {ap.get('text_color', '#1c1c1c')}; }}")

    def _change_font_size(self, delta):
        """调字号（+1/-1），夹在 9..32，即时生效并写回 config。"""
        ap = self.cfg["appearance"]
        cur = int(ap.get("font_size", 16))
        size = max(9, min(32, cur + delta))
        if size == cur:
            return
        ap["font_size"] = size
        save_config(self.cfg)
        self._apply_font()

    def _choose_font(self):
        """系统字体对话框选字体与字号。"""
        ap = self.cfg["appearance"]
        cur = QFont(str(ap.get("font_family", "Microsoft YaHei")))
        cur.setPointSize(int(ap.get("font_size", 16)))
        font, ok = QFontDialog.getFont(cur, self)
        if ok:
            ap["font_family"] = font.family()
            ap["font_size"] = max(9, min(32, font.pointSize()))
            save_config(self.cfg)
            self._apply_font()

    def _set_light_text(self, light):
        self._light_text = light
        if self._transparent:
            self._apply_mode_style()

    # ---- 透明化（规格第 3 条核心）----
    def toggle_transparent(self):
        if self._transparent:
            self.leave_transparent()
        elif self.stack.currentWidget() is self.reader and self._chapters:
            self.enter_transparent()

    def enter_transparent(self):
        if self._transparent:
            return
        self._transparent = True
        g = self.geometry()
        self._framed_geo = (g.x(), g.y(), g.width(), g.height())
        self._geo_timer.stop()
        self._pending_geo = None
        self.cfg["geometry"] = list(self._framed_geo)
        save_config(self.cfg)
        self._drag_press = self._drag_offset = None
        self._dragging = False
        # 31px 坑：切换前捕获客户区原点，show 后一拍原生 pin 回锚点
        anchor = client_origin(int(self.winId()))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        # Qt 6.11 切 flags 不重建原生窗口：已出生的普通窗口中途开
        # WA_TranslucentBackground 不会补 WS_EX_LAYERED，DWM 按不透明合成
        # → 屏幕上是一块白板（探针 S1 复现，滚动 bitblt 还会残留旧字=文本重叠）。
        # 必须 destroy() 强制重建原生窗口，让新窗口带 LAYERED 出生（S3 实证）。
        self.destroy()
        self._apply_mode_style()
        self.show()
        QTimer.singleShot(
            0, lambda: pin_to(int(self.winId()), anchor[0], anchor[1]))
        if self.cfg["appearance"].get("auto_adapt", True):
            self.autocolor.start()

    def leave_transparent(self):
        if not self._transparent:
            return
        self._transparent = False
        self.autocolor.stop()
        if self._click_through:
            self._click_through = False
            set_click_through(int(self.winId()), False)
        self._drag_press = self._drag_offset = None
        self._dragging = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setWindowFlags(Qt.WindowType.Window)
        # 与 enter 对称：destroy() 重建原生窗口，清掉 LAYERED/TOOL 样式
        self.destroy()
        self._apply_mode_style()
        self.show()
        if self._framed_geo:
            self.setGeometry(*self._framed_geo)  # 返回带边框态不 pin

    # ---- 透明态拖动 ----
    def eventFilter(self, obj, ev):
        if obj is self.reader.text.viewport() and self._transparent:
            t = ev.type()
            if (t == QEvent.Type.MouseButtonPress
                    and ev.button() == Qt.MouseButton.LeftButton):
                self._drag_press = ev.globalPosition().toPoint()
                self._drag_offset = (self._drag_press
                                     - self.frameGeometry().topLeft())
                self._dragging = False
            elif (t == QEvent.Type.MouseMove and self._drag_press is not None
                    and ev.buttons() & Qt.MouseButton.LeftButton):
                gp = ev.globalPosition().toPoint()
                if not self._dragging:
                    if ((gp - self._drag_press).manhattanLength()
                            < QApplication.startDragDistance()):
                        return False
                    self._dragging = True
                new_top = gp - self._drag_offset
                g = self.frameGeometry()
                rect = (new_top.x(), new_top.y(),
                        new_top.x() + g.width(), new_top.y() + g.height())
                if any(rect_intersects(rect, m) for m in self._monitors()):
                    self.move(new_top)
                return True
            elif t == QEvent.Type.MouseButtonRelease:
                self._drag_press = self._drag_offset = None
                self._dragging = False
        return super().eventFilter(obj, ev)

    # ---- 滚动与进度 ----
    def _on_scrolled(self, _v):
        self._progress_timer.start()
        if self._transparent:
            # 滚动期间顺延背景采样（整屏抓取 30ms+ 会造成滚动顿挫）
            self.autocolor.defer()

    def _save_progress(self):
        """滚动防抖落点：只更新内存并标脏，不写盘。"""
        self._progress_timer.stop()
        if self._current is None or not self._chapters:
            return
        sb = self.reader.text.verticalScrollBar()
        frac = sb.value() / sb.maximum() if sb.maximum() > 0 else 0.0
        self.lib.update_progress(self._current.path, self._chapter_index,
                                 frac, len(self._chapters))
        self._progress_dirty = True
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    def flush_progress(self):
        """脏进度落盘；切章/切书/切态/退出时调用，滚动路径不经过这里。"""
        self._flush_timer.stop()
        if self._progress_dirty:
            self.lib.save()
            self._progress_dirty = False

    # ---- 阅读与进度 ----
    def open_book(self, path):
        self.flush_progress()  # 先落上一本的脏进度
        if not os.path.isfile(path):
            QMessageBox.warning(
                self, "文件不存在",
                f"找不到文件：\n{path}\n\n可从书架中移除该条目。")
            return False
        entry = self.lib.find(path)
        if entry is None:
            entry = self.lib.add_file(path)
            if entry is None:
                return False
            self.lib.save()
        try:
            chapters = load_book_chapters(path)
        except (OSError, BookLoadError) as e:
            QMessageBox.warning(self, "读取失败", str(e))
            return False
        self.lib.touch(path)
        self.lib.save()
        self._progress_dirty = False  # 刚全量落盘，脏标记清零
        entry = self.lib.find(path)
        self._chapters = chapters if chapters else [("全文", "")]
        self._current = entry
        idx = max(0, min(entry.chapter_index, len(self._chapters) - 1))
        self._load_chapter(idx, entry.scroll_frac)  # 章节号并入标题在 _load_chapter 里
        self.stack.setCurrentWidget(self.reader)  # 原地切换，不开新窗
        return True

    def _load_chapter(self, idx, frac=0.0):
        if not (0 <= idx < len(self._chapters)):
            return False
        self._chapter_index = idx
        title, body = self._chapters[idx]
        self.reader.text.setPlainText(body)
        self._apply_font()
        if self._current is not None:
            self.setWindowTitle(
                f"DeskReader — {self._current.title}"
                f" · {idx + 1}/{len(self._chapters)} {title}")
        sb = self.reader.text.verticalScrollBar()
        if frac:
            def _restore():
                m = sb.maximum()
                if m > 0:
                    sb.setValue(int(m * frac))
            QTimer.singleShot(0, _restore)
        else:
            sb.setValue(0)
        return True

    def _goto_chapter(self, idx):
        if self.stack.currentWidget() is not self.reader:
            return
        if self._load_chapter(idx):
            self._save_progress()
            self.flush_progress()

    def show_toc(self):
        if not self._chapters:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("目录")
        dlg.resize(420, 560)
        lst = QListWidget(dlg)
        for i, (title, _body) in enumerate(self._chapters):
            lst.addItem(f"{i + 1}  {title}")
        lst.setCurrentRow(self._chapter_index)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addWidget(lst, 1)
        lay.addWidget(btns)
        lst.itemActivated.connect(
            lambda it: (self._goto_chapter(lst.row(it)), dlg.accept()))
        dlg.exec()

    def show_bookshelf(self):
        if self._transparent:
            self.leave_transparent()
        self._save_progress()
        self.flush_progress()
        self.stack.setCurrentWidget(self.shelf)
        self.setWindowTitle("DeskReader 书架")
        self.shelf.reload_books()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ---- 书架操作 ----
    def _remove_book(self, path):
        b = self.lib.find(path)
        name = b.title if b else os.path.basename(path)
        ret = QMessageBox.question(
            self, "移除书籍",
            f"从书架移除「{name}」？\n（不会删除磁盘上的文件）")
        if ret != QMessageBox.StandardButton.Yes:
            return
        self.lib.remove(path)
        self.lib.save()
        if (self._current is not None
                and os.path.normcase(os.path.abspath(self._current.path))
                == os.path.normcase(os.path.abspath(path))):
            self._current = None
            self._chapters = []
        self.shelf.reload_books()

    def _import_folder(self):
        root = QFileDialog.getExistingDirectory(self, "选择小说文件夹")
        if not root:
            return
        added, skipped = self.lib.import_dir(root)
        self.lib.save()
        self.shelf.reload_books()
        QMessageBox.information(
            self, "导入完成",
            f"新增 {added} 本，已存在跳过 {skipped} 本。\n"
            f"书架共 {len(self.lib.books)} 本。")

    # ---- 热键 ----
    def handle_hotkey(self, name):
        if name == "quit":
            QApplication.quit()
        elif name == "toggle_visible":
            if self.isVisible():
                self.hide()
            else:
                self.showNormal()
        elif name in ("toggle_mode", "toggle_panel"):
            self.toggle_transparent()
        elif name == "toggle_click_through":
            if self._transparent:
                self._click_through = not self._click_through
                set_click_through(int(self.winId()), self._click_through)
        elif name == "readapt":
            if self._transparent:
                self.autocolor.tick()
        elif name == "opacity_up":
            self.setWindowOpacity(
                min(OPACITY_MAX, self.windowOpacity() + OPACITY_STEP))
        elif name == "opacity_down":
            self.setWindowOpacity(
                max(OPACITY_MIN, self.windowOpacity() - OPACITY_STEP))
        elif name == "next_page":
            self._scroll_page(+1)
        elif name == "prev_page":
            self._scroll_page(-1)
        elif name == "next_chapter":
            self._goto_chapter(self._chapter_index + 1)
        elif name == "prev_chapter":
            self._goto_chapter(self._chapter_index - 1)
        elif name == "font_up":
            self._change_font_size(+1)
        elif name == "font_down":
            self._change_font_size(-1)

    def _scroll_page(self, direction):
        if self.stack.currentWidget() is not self.reader:
            return
        sb = self.reader.text.verticalScrollBar()
        step = int(self.reader.text.viewport().height() * 0.9) * direction
        sb.setValue(sb.value() + step)

    # ---- 收尾 ----
    def save_all(self):
        if self._transparent and self._framed_geo:
            self.cfg["geometry"] = list(self._framed_geo)
        elif self._pending_geo is not None:
            self.cfg["geometry"] = list(self._pending_geo)
            self._pending_geo = None
        self._save_progress()
        self.flush_progress()
        save_config(self.cfg)

    def closeEvent(self, ev):
        self.save_all()
        super().closeEvent(ev)
