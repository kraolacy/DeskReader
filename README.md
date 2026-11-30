# DeskReader

Windows 桌面透明小说阅读器。单窗口两状态：普通书架窗口 ⇄ 双击正文整窗透明化
（无边框、置顶、只显示文字、无底色）。

**特性**

- 书架管理：批量导入、按书名/作者/文件名搜索、阅读进度自动记忆
- 双击正文即刻"印"在桌面上：文字颜色每 1.5s 随桌面背景明暗自适应
- 章节自动切分（第X章/节/回/卷…、序章/楔子/番外…）、字号字体行距可调
- 编码确定性探测（BOM → UTF-8-SIG → UTF-8 → GB18030 → UTF-16），乱码书也能读
- 全局热键 + 系统托盘，透明态左键拖动移窗

## 启动

```
pip install PySide6 keyboard
python main.py
```

依赖：Python 3.10+、PySide6 6.x、keyboard（全局热键）。

## 支持格式

| 格式 | 说明 |
|---|---|
| TXT | 编码确定性探测：BOM → UTF-8-SIG → UTF-8 → GB18030 → UTF-16，乱码书也能读 |
| EPUB | 标准库解析（zipfile + OPF spine），每个 spine 文档一章 |
| DOCX | 标准库解析（word/document.xml 逐段提取） |
| PDF | 需安装 PyMuPDF：`pip install pymupdf`（可选依赖） |
| MOBI | 标准库自研解析（PDB + MOBI6 + PalmDOC LZ77）；HUFF/CDIC 压缩暂不支持 |

章节自动切分（第X章/节/回/卷…、序章/楔子/番外…、Chapter N）适用于全部格式。

## 用法

- **书架**：启动即弹普通窗口；上次读过书则直入该书阅读页。支持搜索（书名/
  作者/文件名）、双击或"打开"阅读、导入文件夹、移除选中。
- **阅读页**：当前窗口原地切换（返回书架 / 上一章 / 下一章 / 目录 / 透明化）。
- **透明化**：双击小说正文 → 整窗透明化，文字颜色每 1.5s 随桌面背景明暗自适应；
  透明态可左键拖动移窗。再双击 / Ctrl+Alt+S / 托盘"书架窗口"复原。

## 热键（默认，可在数据目录 config.json 改）

| 动作 | 组合键 |
|---|---|
| 透明化 ⇄ 书架窗口（同双击） | Ctrl+Alt+S / Ctrl+Alt+M |
| 翻页 | Ctrl+Alt+↑/↓（鼠标滚轮也可） |
| 上下章 | Ctrl+Alt+←/→ |
| 字号 ±1 | Ctrl+Alt+= / Ctrl+Alt+-（工具栏 A+ / A− 同效） |
| 不透明度 | Ctrl+Alt+Shift+↑/↓（0.3–1.0） |
| 隐藏/显示窗口 | Ctrl+Alt+H |
| 点击穿透 | Ctrl+Alt+P（仅透明态） |
| 重新取色 | Ctrl+Alt+R |
| 退出 | Ctrl+Alt+Q |

**字体调节**：阅读页工具栏 `A+` / `A−` 调字号（9–32pt），`字体…` 打开系统字体
对话框选字体和字号；设置即时生效并写入 config.json。透明态下用上表热键调字号。

## 数据

`%LOCALAPPDATA%\DeskReader\`：`books.json`（书架+阅读进度）、`config.json`
（几何/外观/热键）。环境变量 `DESKREADER_DATA_DIR` 可覆盖（测试隔离用）。

## 测试

```
python -m pytest tests/ -q
```

`tests/test_units.py` 纯逻辑单测；`tests/test_smoke.py` 真实 Windows 冒烟
（隔离数据目录，覆盖三条用户规格：启动弹窗 / 点开原地切页 / 双击透明化+位置不跳）。

## 批量导入

```
python scripts/import_books.py <小说目录>
```

按绝对路径去重，已存在的跳过且不重读正文。

## 已知平台事实（改代码前必读）

- PySide6 6.11.1 未导出 `QTextOption.setLineHeight` 与 LineHeightType 枚举，
  行距用 `QTextBlockFormat.setLineHeight(percent, 1)`（type 1 = ProportionalHeight，
  本机探针实证）。
- Python 3.14 `re` 禁止 `\b?`（量词修饰零宽断言），章头正则已相应修掉。
- 有/无边框切换 Qt 重建窗口，y 漂 31px：切换前 `ClientToScreen` 捕获客户区原点，
  flags+show 后一拍 `singleShot(0)` 原生 `SetWindowPos` pin 回锚点。
- 未布局的 `QTextLayout.lineAt()` 会段错误，须先 `documentLayout().documentSize()`。

## 打包 exe

```
pip install pyinstaller
python scripts/make_icon.py          # 生成 icon.ico（7 尺寸 PNG-in-ICO）
pyinstaller --onefile --windowed --name DeskReader --icon icon.ico main.py
```

产物为 `dist/DeskReader.exe`（免安装，双击即用；首次启动数据写入
`%LOCALAPPDATA%\DeskReader`）。

## 许可

[MIT](LICENSE)
