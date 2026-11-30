"""DeskReader 配置持久化。

数据目录：%LOCALAPPDATA%\\DeskReader（可用环境变量 DESKREADER_DATA_DIR 覆盖，供测试隔离）。
"""
import copy
import json
import os
import sys

APP_NAME = "DeskReader"

DEFAULT_APPEARANCE = {
    "font_family": "Microsoft YaHei",
    "font_size": 16,
    "line_spacing": 1.7,
    "auto_adapt": True,        # 透明态文字颜色随背景明暗自动切换
    "text_color": "#1c1c1c",   # 普通窗口态文字颜色
}

DEFAULT_HOTKEYS = {
    # 2026-11-30 事故重排：用户透明态按 ↓ 想翻页，旧表把 ↓ 绑给透明度，
    # 窗口淡到 0.2 像"全黑"。↑/↓=翻页（阅读器惯例），章节给 ←/→，
    # 透明度退到 shift+↑/↓ 防误触。
    "next_page": "ctrl+alt+down",
    "prev_page": "ctrl+alt+up",
    "next_chapter": "ctrl+alt+right",
    "prev_chapter": "ctrl+alt+left",
    "opacity_up": "ctrl+alt+shift+up",
    "opacity_down": "ctrl+alt+shift+down",
    "toggle_visible": "ctrl+alt+h",
    "toggle_mode": "ctrl+alt+m",
    "toggle_click_through": "ctrl+alt+p",
    "readapt": "ctrl+alt+r",
    "toggle_panel": "ctrl+alt+s",   # 与双击等效：书架窗口⇄透明态
    "font_up": "ctrl+alt+=",        # 字号 +1（透明态工具栏隐藏时用）
    "font_down": "ctrl+alt+-",      # 字号 -1
    "quit": "ctrl+alt+q",
}

DEFAULTS = {
    "geometry": None,          # [x, y, w, h]，仅普通窗口态的几何
    "appearance": DEFAULT_APPEARANCE,
    "hotkeys": DEFAULT_HOTKEYS,
}


def data_dir() -> str:
    override = os.environ.get("DESKREADER_DATA_DIR")
    if override:
        d = override
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Local")
        d = os.path.join(base, APP_NAME)
    else:
        d = os.path.join(os.path.expanduser("~"), ".deskreader")
    os.makedirs(d, exist_ok=True)
    return d


def config_path() -> str:
    return os.path.join(data_dir(), "config.json")


def books_path() -> str:
    return os.path.join(data_dir(), "books.json")


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    p = config_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                cfg = _deep_merge(cfg, json.load(f))
        except (OSError, json.JSONDecodeError) as e:
            print(f"[DeskReader] config.json 读取失败，使用默认配置：{e}", file=sys.stderr)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print(f"[DeskReader] config.json 写入失败：{e}", file=sys.stderr)
