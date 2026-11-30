"""TXT 书籍解析与书架库。

- 编码探测：BOM 优先，其后 utf-8-sig / utf-8 / gb18030 / utf-16 顺序尝试。
- 章节切分：行级正则命中"第X章/节/回/卷/部/集/篇"、序章/楔子/前言/后记/尾声/番外等。
- 书架库：books.json 纯 JSON 持久化，按路径去重。
"""
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field

_CHAPTER_RE = re.compile(
    r"^(?:第\s*[0-9０-９零〇一二三四五六七八九十百千万两]+\s*[章节回卷部集篇][上中下]?.*"
    r"|序章|序言|楔子|引子|前言|后记|尾声|终章|番外.*"
    r"|Chapter\s+\d+.*)$",
    re.IGNORECASE,
)
_MAX_HEAD_LEN = 40
_SITE_TAG_RE = re.compile(r"(txt|小说|天堂|精校|校对|整理|全本)", re.IGNORECASE)


def decode_bytes(raw: bytes) -> str:
    """按确定性顺序探测编码；全部失败时 gb18030 替换解码兜底。"""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("gb18030", errors="replace")


def load_book_text(path: str) -> str:
    with open(path, "rb") as f:
        return decode_bytes(f.read())


def split_chapters(text: str) -> list:
    """返回 [(章名, 正文)]；无章节头时返回单章 [("全文", text)]。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    heads = []  # (行号, 章名)
    for i, raw in enumerate(lines):
        line = raw.strip()
        if line and len(line) <= _MAX_HEAD_LEN and _CHAPTER_RE.match(line):
            heads.append((i, line))
    if not heads:
        return [("全文", text)]
    offsets = []
    pos = 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln) + 1
    chapters = []
    for idx, (ln_no, title) in enumerate(heads):
        start = offsets[ln_no]
        end = offsets[heads[idx + 1][0]] if idx + 1 < len(heads) else len(text)
        body = text[start:end].strip("\n")
        chapters.append((title, body))
    return chapters


def book_title_author(path: str) -> tuple:
    """从文件名解析（书名_作者[_站点标签]）；解析不出作者时为空串。"""
    stem = os.path.splitext(os.path.basename(path))[0].strip()
    parts = [p.strip() for p in stem.split("_") if p.strip()]
    if parts and _SITE_TAG_RE.search(parts[-1]):
        parts = parts[:-1]
    title = parts[0] if parts else stem
    author = parts[1] if len(parts) > 1 else ""
    return title, author


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


@dataclass
class BookEntry:
    path: str
    chapter_index: int = 0
    scroll_frac: float = 0.0
    chapters: int = 1
    added_at: float = field(default_factory=time.time)
    last_read: float = 0.0

    def __post_init__(self):
        # 归一化路径缓存：1570 本规模下 find() 若每次对每本做
        # abspath+normcase 会拖慢滚动防抖（实测 15ms+），缓存后纯字符串比较
        self._npath = _norm(self.path)

    @property
    def title(self) -> str:
        return book_title_author(self.path)[0]

    @property
    def author(self) -> str:
        return book_title_author(self.path)[1]


class Library:
    """书架库：路径去重、进度持久化。JSON 结构与既有 books.json 兼容。"""

    def __init__(self, path: str = None):
        from config import books_path
        self._path = path or books_path()
        self.books: list = []
        self.load()

    def load(self) -> None:
        self.books = []
        if not os.path.isfile(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for b in data.get("books", []):
                self.books.append(BookEntry(
                    path=b["path"],
                    chapter_index=int(b.get("chapter_index", 0)),
                    scroll_frac=float(b.get("scroll_frac", 0.0)),
                    chapters=int(b.get("chapters", 1)),
                    added_at=float(b.get("added_at", 0.0)),
                    last_read=float(b.get("last_read", 0.0)),
                ))
        except (OSError, json.JSONDecodeError, KeyError, ValueError) as e:
            print(f"[DeskReader] books.json 读取失败，视为空书架：{e}", file=sys.stderr)
            self.books = []

    def save(self) -> None:
        data = {"books": [asdict(b) for b in self.books]}
        try:
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as e:
            print(f"[DeskReader] books.json 写入失败：{e}", file=sys.stderr)

    # ---- 查询 ----
    def find(self, path: str):
        n = _norm(path)
        for b in self.books:
            if b._npath == n:
                return b
        return None

    def most_recent(self):
        read = [b for b in self.books if b.last_read > 0]
        return max(read, key=lambda b: b.last_read) if read else None

    def sorted_for_shelf(self) -> list:
        return sorted(self.books, key=lambda b: (-b.last_read, b.title.lower()))

    # ---- 变更 ----
    def add_file(self, path: str):
        """加入一本书（解析章节数）；已存在则返回 None。"""
        if self.find(path):
            return None
        try:
            chapters = len(split_chapters(load_book_text(path)))
        except OSError as e:
            print(f"[DeskReader] 读取失败，跳过：{path}（{e}）", file=sys.stderr)
            return None
        entry = BookEntry(path=os.path.abspath(path), chapters=max(chapters, 1),
                          added_at=time.time())
        self.books.append(entry)
        return entry

    def import_dir(self, root: str) -> tuple:
        """递归导入目录下全部 .txt，返回 (新增数, 已存在跳过数)。只读取新书的正文。"""
        added = skipped = 0
        for dirpath, _dirs, files in os.walk(root):
            for name in sorted(files):
                if not name.lower().endswith(".txt"):
                    continue
                full = os.path.join(dirpath, name)
                if self.find(full):
                    skipped += 1
                    continue
                if self.add_file(full) is not None:
                    added += 1
        return added, skipped

    def remove(self, path: str) -> bool:
        b = self.find(path)
        if not b:
            return False
        self.books.remove(b)
        return True

    def touch(self, path: str) -> None:
        b = self.find(path)
        if b:
            b.last_read = time.time()

    def update_progress(self, path: str, chapter_index: int, scroll_frac: float,
                        chapters: int = None) -> None:
        b = self.find(path)
        if not b:
            return
        b.chapter_index = chapter_index
        b.scroll_frac = max(0.0, min(1.0, scroll_frac))
        if chapters:
            b.chapters = chapters
        b.last_read = time.time()
