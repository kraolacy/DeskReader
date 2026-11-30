"""多格式书籍文本提取：TXT / EPUB / DOCX / PDF / MOBI。

- TXT:  编码确定性探测（BOM → utf-8-sig → utf-8 → gb18030 → utf-16），禁启发式
- EPUB: 标准库 zipfile + container.xml → OPF spine，每个 spine 文档一章
- DOCX: 标准库 zipfile + word/document.xml 逐段提取
- PDF:  依赖 PyMuPDF（fitz），未安装抛可操作的 BookLoadError
- MOBI: 标准库自研解析（PDB 容器 + MOBI6 头 + PalmDOC LZ77 解压）；
        HUFF/CDIC 压缩（0x4448）不支持，明确报错
"""
import os
import posixpath
import re
import struct
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

SUPPORTED_EXTS = (".txt", ".epub", ".docx", ".pdf", ".mobi")

_CHAPTER_RE = re.compile(
    r"^(?:第\s*[0-9０-９零〇一二三四五六七八九十百千万两]+\s*[章节回卷部集篇][上中下]?.*"
    r"|序章|序言|楔子|引子|前言|后记|尾声|终章|番外.*"
    r"|Chapter\s+\d+.*)$",
    re.IGNORECASE,
)
_MAX_HEAD_LEN = 40
_MAX_CHAPTER_TITLE = 80


class BookLoadError(Exception):
    """格式不支持或解析失败；message 面向用户展示。"""


# ---------- TXT ----------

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


# ---------- HTML → 纯文本 ----------

_BLOCK_TAGS = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6",
               "li", "tr", "blockquote", "section", "article", "hr"}


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._lines = []
        self._cur = []
        self.title = ""
        self._cap_title = False

    def _flush(self):
        line = " ".join("".join(self._cur).split())
        self._cur = []
        if line:
            self._lines.append(line)

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._cap_title = True
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag):
        if tag == "title":
            self._cap_title = False
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._cap_title:
            self.title += data
        elif data:
            self._cur.append(data)


def html_to_text(html: str) -> tuple:
    """HTML → (文档标题, 纯文本)；对畸形 HTML 尽力而为。"""
    p = _HTMLText()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass  # HTMLParser 本身宽容，这里再兜一层
    p._flush()
    title = " ".join(p.title.split())
    return title, "\n".join(p._lines)


# ---------- EPUB ----------

_OPF_NS = {"opf": "http://www.idpf.org/2007/opf"}
_CN_NS = {"cn": "urn:oasis:names:tc:opendocument:xmlns:container"}


def _epub_chapters(path: str) -> list:
    with zipfile.ZipFile(path) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        rootfile = container.find(".//cn:rootfile", _CN_NS)
        if rootfile is None or not rootfile.get("full-path"):
            raise BookLoadError("EPUB 缺少 container.xml 的 rootfile 声明")
        opf_path = rootfile.get("full-path")
        opf_dir = posixpath.dirname(opf_path)
        opf = ET.fromstring(z.read(opf_path))
        manifest = {}
        for item in opf.findall("opf:manifest/opf:item", _OPF_NS):
            manifest[item.get("id")] = (item.get("href") or "",
                                        item.get("media-type") or "")
        chapters = []
        for ref in opf.findall("opf:spine/opf:itemref", _OPF_NS):
            href, mtype = manifest.get(ref.get("idref"), ("", ""))
            if not href:
                continue
            if mtype and "html" not in mtype and "xml" not in mtype:
                continue
            full = posixpath.normpath(posixpath.join(opf_dir, href))
            try:
                raw = z.read(full)
            except KeyError:
                continue
            doc_title, body = html_to_text(decode_bytes(raw))
            if not body.strip():
                continue
            title = doc_title or body.split("\n", 1)[0]
            chapters.append((title[:_MAX_CHAPTER_TITLE], body))
    if not chapters:
        raise BookLoadError("EPUB 内没有可读的文本文档")
    return chapters


# ---------- DOCX ----------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_text(path: str) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml")
    except KeyError:
        raise BookLoadError("DOCX 结构异常：缺少 word/document.xml")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise BookLoadError(f"DOCX 解析失败：{e}")
    paras = []
    for p in root.iter(_W + "p"):
        runs = [(t.text or "") for t in p.iter(_W + "t")]
        paras.append("".join(runs))
    return "\n".join(paras)


# ---------- PDF ----------

def _pdf_text(path: str) -> str:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise BookLoadError("PDF 支持需要安装 PyMuPDF：pip install pymupdf")
    doc = fitz.open(path)
    try:
        return "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


# ---------- MOBI ----------

def _pdb_records(raw: bytes) -> list:
    """PalmDB 记录表 → [bytes, ...]。"""
    if len(raw) < 78:
        raise BookLoadError("MOBI 文件过小，不是合法 PDB")
    n = struct.unpack_from(">H", raw, 76)[0]
    if n == 0 or 78 + n * 8 > len(raw):
        raise BookLoadError("MOBI 记录表损坏")
    recs = []
    for i in range(n):
        off = struct.unpack_from(">I", raw, 78 + i * 8)[0]
        end = struct.unpack_from(">I", raw, 78 + (i + 1) * 8)[0] \
            if i + 1 < n else len(raw)
        recs.append(raw[off:end])
    return recs


def _palmdoc_decompress(data: bytes) -> bytes:
    """PalmDOC LZ77 解压（MOBI compression=2）。"""
    out = bytearray()
    i, n = 0, len(data)
    while i < n:
        b = data[i]
        i += 1
        if b == 0:
            out.append(0)
        elif b <= 8:                      # 字面量短串
            out += data[i:i + b]
            i += b
        elif b <= 0x7F:                   # 单字节字面量
            out.append(b)
        elif b <= 0xBF:                   # LZ77 回溯对
            if i >= n:
                break
            b2 = data[i]
            i += 1
            dist = (((b << 8) | b2) >> 3) & 0x7FF
            length = (b2 & 0x7) + 3
            if dist == 0 or dist > len(out):
                break  # 损坏数据截断保护
            for _ in range(length):
                out.append(out[-dist])
        else:                             # 0xC0..0xFF：空格 + b^0x80
            out.append(32)
            out.append(b ^ 0x80)
    return bytes(out)


def _mobi_text(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < 68 or raw[60:68] != b"BOOKMOBI":
        raise BookLoadError("不是合法的 MOBI 文件（PDB 类型不符）")
    recs = _pdb_records(raw)
    rec0 = recs[0]
    if len(rec0) < 32 or rec0[16:20] != b"MOBI":
        raise BookLoadError("MOBI 缺少 MOBI 头，暂不支持")
    compression = struct.unpack_from(">H", rec0, 0)[0]
    if compression == 17480:
        raise BookLoadError("此 MOBI 使用 HUFF/CDIC 压缩，暂不支持")
    if compression not in (1, 2):
        raise BookLoadError(f"MOBI 压缩类型未知：{compression}")
    text_record_count = struct.unpack_from(">H", rec0, 8)[0]
    if text_record_count == 0 or len(recs) <= text_record_count:
        raise BookLoadError("MOBI 文本记录缺失")
    header_len = struct.unpack_from(">I", rec0, 20)[0]
    encoding = struct.unpack_from(">I", rec0, 28)[0]
    extra_flags = 0
    if header_len >= 0xE4 and len(rec0) >= 0xF4:
        extra_flags = struct.unpack_from(">H", rec0, 0xF2)[0]
    parts = []
    for i in range(1, text_record_count + 1):
        data = recs[i]
        # 尾部附加数据先于解压剥离：多字节标识（flag&1）以原始末字节计数，
        # 索引项（flag&2）固定 4 字节
        strip = 0
        if extra_flags & 1 and data:
            strip += (data[-1] & 0x3) + 1
        if extra_flags & 2 and len(data) >= 4:
            strip += 4
        if strip:
            data = data[:len(data) - strip]
        parts.append(data if compression == 1 else _palmdoc_decompress(data))
    text_bytes = b"".join(parts)
    enc = "utf-8" if encoding == 65001 else "cp1252"
    _title, body = html_to_text(text_bytes.decode(enc, errors="replace"))
    return body


# ---------- 分发 ----------

def load_book_chapters(path: str) -> list:
    """按扩展名分发提取，返回 [(章名, 正文)]。失败抛 BookLoadError / OSError。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ""):
        return split_chapters(load_book_text(path))
    if ext == ".epub":
        return _epub_chapters(path)
    if ext == ".docx":
        return split_chapters(_docx_text(path))
    if ext == ".pdf":
        return split_chapters(_pdf_text(path))
    if ext == ".mobi":
        return split_chapters(_mobi_text(path))
    raise BookLoadError(
        f"不支持的格式：{ext or '(无扩展名)'}"
        f"（支持 {' / '.join(SUPPORTED_EXTS)}）")
