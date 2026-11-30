"""多格式提取测试：EPUB / DOCX / MOBI（标准库构造样例）+ PDF（PyMuPDF）。"""
import struct
import zipfile

import pytest

from formats import (BookLoadError, SUPPORTED_EXTS, load_book_chapters,
                     _palmdoc_decompress)


# ---------- 构造样例 ----------

def make_epub(tmp_path):
    path = tmp_path / "测书_某人.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?>'
                   '<container version="1.0"'
                   ' xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf"'
                   ' media-type="application/oebps-package+xml"/></rootfiles>'
                   '</container>')
        z.writestr("OEBPS/content.opf",
                   '<?xml version="1.0"?>'
                   '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
                   '<manifest>'
                   '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
                   '<item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
                   '<item id="css" href="style.css" media-type="text/css"/>'
                   '</manifest>'
                   '<spine><itemref idref="c1"/><itemref idref="c2"/></spine>'
                   '</package>')
        z.writestr("OEBPS/style.css", "body { color: red; }")
        z.writestr("OEBPS/ch1.xhtml",
                   "<html><head><title>第一章 起</title></head>"
                   "<body><p>EPUB 第一章正文。</p></body></html>")
        z.writestr("OEBPS/ch2.xhtml",
                   "<html><head><title>第二章 终</title></head>"
                   "<body><p>EPUB 第二章正文。</p></body></html>")
    return str(path)


def make_docx(tmp_path):
    path = tmp_path / "测书_某人.docx"
    xml = ('<?xml version="1.0"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body>'
           '<w:p><w:r><w:t>第一章 起</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>DOCX 正文第一段。</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>第二章 终</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>DOCX 正文第二段。</w:t></w:r></w:p>'
           '</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    return str(path)


def _palmdoc_compress_literals(data: bytes) -> bytes:
    """测试辅助：全部按字面量编码的合法 PalmDOC 流。"""
    out = bytearray()
    i = 0
    while i < len(data):
        if 9 <= data[i] <= 0x7F:
            out.append(data[i])
            i += 1
            continue
        run = bytearray()
        while i < len(data) and len(run) < 8 and not (9 <= data[i] <= 0x7F):
            run.append(data[i])
            i += 1
        out.append(len(run))
        out += run
    return bytes(out)


def make_mobi(tmp_path, compressed=False):
    path = tmp_path / ("测书_某人.mobi" if not compressed else "测书压缩_某人.mobi")
    html = ("<html><body><p>第一章 起</p><p>MOBI 正文测试。</p>"
            "<p>第二章 终</p><p>收尾内容。</p></body></html>")
    text = html.encode("utf-8")
    palmdoc = struct.pack(">HHIHHHH", 2 if compressed else 1, 0,
                          len(text), 1, 4096, 0, 0)
    mobi_head = b"MOBI" + struct.pack(">IIII", 0xE8, 2, 65001, 0)
    rec0 = palmdoc + mobi_head
    rec0 += b"\x00" * (0x100 - len(rec0))
    recs = [rec0, _palmdoc_compress_literals(text) if compressed else text]

    # PDB 容器
    head = b"TestBook".ljust(32, b"\x00")[:32]
    head += struct.pack(">HHIIIIII", 0, 0, 0, 0, 0, 0, 0, 0)
    head += b"BOOKMOBI"
    head += struct.pack(">IIH", 0, 0, len(recs))
    data_start = len(head) + len(recs) * 8 + 2
    rlist = b""
    off = data_start
    offsets = []
    for r in recs:
        offsets.append(off)
        off += len(r)
    for i, r in enumerate(recs):
        rlist += struct.pack(">I", offsets[i]) + bytes([0]) \
            + struct.pack(">I", i)[1:]
    raw = head + rlist + b"\x00\x00" + b"".join(recs)
    path.write_bytes(raw)
    return str(path)


# ---------- 测试 ----------

def test_supported_exts():
    assert SUPPORTED_EXTS == (".txt", ".epub", ".docx", ".pdf", ".mobi")


def test_epub_chapters(tmp_path):
    chs = load_book_chapters(make_epub(tmp_path))
    assert [t for t, _ in chs] == ["第一章 起", "第二章 终"]
    assert "EPUB 第一章正文。" in chs[0][1]


def test_docx_chapters(tmp_path):
    chs = load_book_chapters(make_docx(tmp_path))
    assert [t for t, _ in chs] == ["第一章 起", "第二章 终"]
    assert "DOCX 正文第一段。" in chs[0][1]


def test_mobi_uncompressed(tmp_path):
    chs = load_book_chapters(make_mobi(tmp_path))
    assert [t for t, _ in chs] == ["第一章 起", "第二章 终"]
    assert "MOBI 正文测试。" in chs[0][1]


def test_mobi_palmdoc_compressed(tmp_path):
    chs = load_book_chapters(make_mobi(tmp_path, compressed=True))
    assert "MOBI 正文测试。" in chs[0][1]
    assert "收尾内容。" in chs[1][1]


def test_palmdoc_roundtrip():
    # 覆盖全部 token 分支：短串/单字节/回溯对所需字面量/高位字节
    sample = bytes(range(256)) * 4
    assert _palmdoc_decompress(_palmdoc_compress_literals(sample)) == sample


def test_pdf_chapters(tmp_path):
    fitz = pytest.importorskip("fitz")
    path = tmp_path / "测书_某人.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_textbox(fitz.Rect(50, 50, 500, 300),
                        "Chapter 1\nPDF body text line.\n"
                        "Chapter 2\nPDF second part.")
    doc.save(str(path))
    doc.close()
    chs = load_book_chapters(str(path))
    assert [t for t, _ in chs] == ["Chapter 1", "Chapter 2"]
    assert "PDF body text line." in chs[0][1]


def test_unsupported_format(tmp_path):
    p = tmp_path / "测书.zip"
    p.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    with pytest.raises(BookLoadError):
        load_book_chapters(str(p))


def test_import_dir_takes_new_formats(tmp_path):
    from book import Library
    d = tmp_path / "novels"
    d.mkdir()
    make_epub(d)
    make_docx(d)
    make_mobi(d)
    lib = Library(str(tmp_path / "books.json"))
    added, skipped = lib.import_dir(str(d))
    assert (added, skipped) == (3, 0)
    for b in lib.books:
        assert b.chapters == 2
