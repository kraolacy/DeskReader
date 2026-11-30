"""把目录下全部 .txt 顶灌进书架（按路径去重，已存在的跳过且不重读正文）。

用法：python scripts/import_books.py <小说目录>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from book import Library  # noqa: E402


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    root = sys.argv[1]
    if not os.path.isdir(root):
        print(f"目录不存在：{root}")
        sys.exit(2)
    lib = Library()
    before = len(lib.books)
    added, skipped = lib.import_dir(root)
    lib.save()
    print(f"新增 {added} 本，跳过（已存在）{skipped} 本；"
          f"书架 {before} -> {len(lib.books)} 本")


if __name__ == "__main__":
    main()
