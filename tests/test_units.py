"""纯逻辑单测：编码 / 章节切分 / 书名作者 / Library / 配置 / 几何 / 颜色。"""
import json
import os

from book import Library, book_title_author
from formats import decode_bytes, split_chapters
from config import DEFAULTS, load_config, save_config
from wallpaper import clamp_rect_on_monitors, rect_intersects


# ---- 编码 ----

def test_decode_utf8():
    assert decode_bytes("你好世界".encode("utf-8")) == "你好世界"


def test_decode_utf8_sig_bom():
    raw = b"\xef\xbb\xbf" + "第一章 试".encode("utf-8")
    assert decode_bytes(raw) == "第一章 试"


def test_decode_gb18030():
    s = "斗破苍穹，第一章 测试"
    assert decode_bytes(s.encode("gb18030")) == s


def test_decode_utf16_bom():
    s = "凡人修仙传"
    assert decode_bytes(s.encode("utf-16")) == s


# ---- 章节切分 ----

def test_chapters_no_heads_single():
    assert split_chapters("随便一段文字\n没有章头") == [("全文", "随便一段文字\n没有章头")]


def test_chapters_split_basic():
    text = "第一章 起点\n内容A\n第二章 转折\n内容B\n第三章 终局\n内容C"
    chs = split_chapters(text)
    assert [t for t, _ in chs] == ["第一章 起点", "第二章 转折", "第三章 终局"]
    assert "内容A" in chs[0][1] and "内容B" not in chs[0][1]
    assert "内容C" in chs[2][1]


def test_chapters_xuzi_and_fanwai():
    chs = split_chapters("楔子\nxx\n第一章 开始\nyy\n番外一 彩蛋\nzz")
    assert [t for t, _ in chs] == ["楔子", "第一章 开始", "番外一 彩蛋"]


def test_chapters_chinese_numbers():
    chs = split_chapters("第十二章 夜\nA\n第一百零三章 昼\nB")
    assert len(chs) == 2


def test_chapters_long_line_not_head():
    # 超长行（>40 字符）不是章头
    line = "第一章" + "很长的废话" * 10
    chs = split_chapters(line)
    assert chs[0][0] == "全文"


# ---- 书名作者 ----

def test_title_author_basic():
    t, a = book_title_author(r"D:\x\斗破苍穹_天蚕土豆.txt")
    assert (t, a) == ("斗破苍穹", "天蚕土豆")


def test_title_author_site_tag_stripped():
    t, a = book_title_author("遮天_辰东_精校.txt")
    assert (t, a) == ("遮天", "辰东")


def test_title_author_no_author():
    t, a = book_title_author("无名之书.txt")
    assert t == "无名之书" and a == ""


# ---- Library ----

def _make_book(path, content="第一章 一\n正文"):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def test_library_roundtrip_and_dedup(tmp_path):
    f1 = tmp_path / "书A_作者甲.txt"
    _make_book(str(f1))
    lib = Library(str(tmp_path / "books.json"))
    assert lib.add_file(str(f1)) is not None
    assert lib.add_file(str(f1)) is None  # 去重
    assert lib.find(str(f1)) is not None
    lib.save()
    lib2 = Library(str(tmp_path / "books.json"))
    assert len(lib2.books) == 1
    assert lib2.books[0].path == os.path.abspath(str(f1))
    assert lib2.books[0].chapters >= 1


def test_library_import_dir_only_new(tmp_path):
    d = tmp_path / "novels"
    d.mkdir()
    _make_book(str(d / "a_甲.txt"))
    _make_book(str(d / "b_乙.txt"))
    lib = Library(str(tmp_path / "books.json"))
    assert lib.import_dir(str(d)) == (2, 0)
    _make_book(str(d / "c_丙.txt"))
    assert lib.import_dir(str(d)) == (1, 2)  # 只读新增，旧的按路径去重跳过


def test_library_update_progress_clamp(tmp_path):
    f = tmp_path / "a_甲.txt"
    _make_book(str(f))
    lib = Library(str(tmp_path / "books.json"))
    lib.add_file(str(f))
    lib.update_progress(str(f), 3, 1.7, 9)
    b = lib.find(str(f))
    assert b.chapter_index == 3 and b.scroll_frac == 1.0 and b.chapters == 9
    lib.update_progress(str(f), 1, -0.5)
    assert lib.find(str(f)).scroll_frac == 0.0


def test_library_most_recent_and_sort(tmp_path):
    lib = Library(str(tmp_path / "books.json"))
    fa = tmp_path / "甲书_作者a.txt"
    fb = tmp_path / "乙书_作者b.txt"
    _make_book(str(fa))
    _make_book(str(fb))
    lib.add_file(str(fa))
    lib.add_file(str(fb))
    assert lib.most_recent() is None  # 都没读过
    lib.touch(str(fb))
    assert lib.most_recent().path == os.path.abspath(str(fb))
    shelf = lib.sorted_for_shelf()
    assert shelf[0].path == os.path.abspath(str(fb))  # 最近读的排最前


# ---- 配置 ----

def test_config_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKREADER_DATA_DIR", str(tmp_path))
    cfg = load_config()
    assert cfg["appearance"]["font_size"] == DEFAULTS["appearance"]["font_size"]
    cfg["geometry"] = [10, 20, 800, 600]
    save_config(cfg)
    with open(os.path.join(str(tmp_path), "config.json"), encoding="utf-8") as f:
        on_disk = json.load(f)
    assert on_disk["geometry"] == [10, 20, 800, 600]


def test_config_merge_keeps_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("DESKREADER_DATA_DIR", str(tmp_path))
    # 磁盘上只有部分键
    with open(os.path.join(str(tmp_path), "config.json"), "w",
              encoding="utf-8") as f:
        json.dump({"appearance": {"font_size": 20}}, f)
    cfg = load_config()
    assert cfg["appearance"]["font_size"] == 20        # 覆盖生效
    assert cfg["appearance"]["line_spacing"] == \
        DEFAULTS["appearance"]["line_spacing"]         # 缺键回默认


# ---- 几何 ----

MON = [(0, 0, 1920, 1080), (1920, 0, 3840, 1080)]


def test_rect_intersects():
    assert rect_intersects((0, 0, 10, 10), (5, 5, 20, 20))
    assert not rect_intersects((0, 0, 10, 10), (20, 20, 30, 30))


def test_clamp_partial_offscreen_allowed():
    rect = (1900, 100, 2100, 500)  # 半出主屏跨到副屏
    assert clamp_rect_on_monitors(rect, MON) == rect


def test_clamp_fully_offscreen_recenters():
    rect = (-5000, -5000, -4100, -4400)
    out = clamp_rect_on_monitors(rect, MON)
    assert rect_intersects(out, MON[0])


# ---- 颜色 ----

def test_want_light_text_hysteresis():
    from background import want_light_text
    assert want_light_text(50, False) is True   # 暗背景 -> 亮字
    assert want_light_text(130, False) is True  # 中暗背景也要亮字（11-30"全黑"事故）
    assert want_light_text(152, True) is True   # 迟滞带（140-165）保持现状
    assert want_light_text(152, False) is False
    assert want_light_text(200, True) is False  # 亮背景 -> 暗字


def test_hotkey_semantics_guard():
    # 2026-11-30 事故回归：↑/↓ 必须是翻页（用户本能按键），
    # 透明度必须带 shift 前缀防误触
    from config import DEFAULT_HOTKEYS
    assert DEFAULT_HOTKEYS["next_page"] == "ctrl+alt+down"
    assert DEFAULT_HOTKEYS["prev_page"] == "ctrl+alt+up"
    assert DEFAULT_HOTKEYS["next_chapter"] == "ctrl+alt+right"
    assert DEFAULT_HOTKEYS["prev_chapter"] == "ctrl+alt+left"
    assert DEFAULT_HOTKEYS["opacity_up"] == "ctrl+alt+shift+up"
    assert DEFAULT_HOTKEYS["opacity_down"] == "ctrl+alt+shift+down"


def test_hotkeys_font_and_icon_defaults():
    from config import DEFAULT_HOTKEYS
    assert DEFAULT_HOTKEYS["font_up"] == "ctrl+alt+="
    assert DEFAULT_HOTKEYS["font_down"] == "ctrl+alt+-"


def test_sample_brightness():
    from PySide6.QtGui import QColor, QImage
    from background import sample_brightness
    img = QImage(64, 64, QImage.Format.Format_RGB32)
    img.fill(QColor("#101010"))
    assert sample_brightness(img) < 30
    img.fill(QColor("#f0f0f0"))
    assert sample_brightness(img) > 200
