# -*- coding: utf-8 -*-
"""把教程 Markdown 转成 Word（标题/代码块/表格/列表/行内加粗）。"""
import io
import re
import sys

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

SRC = sys.argv[1]
OUT = sys.argv[2]

doc = Document()
# 正文中文用微软雅黑
style = doc.styles["Normal"]
style.font.name = "微软雅黑"
style.font.size = Pt(10.5)
style.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")


def add_rich(paragraph, text, base_italic=False, base_bold=False):
    """解析 **加粗** 与 `行内代码`（支持加粗里套代码），其余按普通文字。"""
    parts = re.split(r"(\*\*.+?\*\*|`[^`]+`)", text)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            add_rich(paragraph, part[2:-2], base_italic, True)
            continue
        if part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(0x15, 0x6B, 0x3C)
        else:
            run = paragraph.add_run(part.replace("`", ""))
        if base_italic:
            run.italic = True
        if base_bold:
            run.bold = True
    return paragraph


def add_code(text):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(12)
    p.paragraph_format.space_after = Pt(6)
    lines = text.split("\n")
    for idx, line in enumerate(lines):
        run = p.add_run(line)
        run.font.name = "Consolas"
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x1B, 0x5E, 0x20)
        if idx < len(lines) - 1:
            run.add_break()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "F2F7F4")
    p._p.get_or_add_pPr().append(shd)


with io.open(SRC, encoding="utf-8") as f:
    lines = f.read().splitlines()

i = 0
in_code = False
code_buf = []
table_buf = []


def flush_table():
    global table_buf
    if not table_buf:
        return
    rows = [r for r in table_buf if not re.match(r"^\|[\s\-:|]+\|$", r)]
    cells = [[c.strip().replace("\\|", "|") for c in r.strip("|").split("|")] for r in rows]
    if not cells:
        table_buf = []
        return
    ncol = max(len(r) for r in cells)
    t = doc.add_table(rows=0, cols=ncol)
    t.style = "Light Grid Accent 1"
    for ri, r in enumerate(cells):
        row = t.add_row().cells
        for j in range(ncol):
            row[j].text = ""
            para = row[j].paragraphs[0]
            add_rich(para, r[j] if j < len(r) else "")
            if ri == 0:
                for run in para.runs:
                    run.bold = True
    table_buf = []


while i < len(lines):
    line = lines[i]
    if line.strip().startswith("```"):
        if in_code:
            add_code("\n".join(code_buf))
            code_buf = []
            in_code = False
        else:
            flush_table()
            in_code = True
        i += 1
        continue
    if in_code:
        code_buf.append(line)
        i += 1
        continue

    if line.strip().startswith("|"):
        table_buf.append(line)
        i += 1
        continue
    flush_table()

    if not line.strip():
        i += 1
        continue
    if line.startswith("# "):
        doc.add_heading(re.sub(r"[*`]", "", line[2:]).strip(), level=0)
    elif line.startswith("## "):
        doc.add_heading(re.sub(r"[*`]", "", line[3:]).strip(), level=1)
    elif line.startswith("### "):
        doc.add_heading(re.sub(r"[*`]", "", line[4:]).strip(), level=2)
    elif line.startswith("> "):
        p = doc.add_paragraph()
        add_rich(p, line[2:].strip(), base_italic=True)
        for run in p.runs:
            run.font.color.rgb = RGBColor(0x6B, 0x7F, 0x73)
    elif re.match(r"^\s*[-*] ", line):
        p = doc.add_paragraph(style="List Bullet")
        add_rich(p, re.sub(r"^\s*[-*] ", "", line))
    elif re.match(r"^\s*\d+\. ", line):
        p = doc.add_paragraph(style="List Number")
        add_rich(p, re.sub(r"^\s*\d+\.\s*", "", line))
    elif line.strip() in ("---", "***", "___"):
        p = doc.add_paragraph()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), "E8F0EB")
        p._p.get_or_add_pPr().append(shd)
    else:
        p = doc.add_paragraph()
        add_rich(p, line.strip())
    i += 1

if code_buf:
    add_code("\n".join(code_buf))
flush_table()

# 兜底：去掉任何残留的 markdown 反引号
bt = chr(96)
for p in doc.paragraphs:
    for r in p.runs:
        if bt in r.text:
            r.text = r.text.replace(bt, "")
for t in doc.tables:
    for row in t.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                for r in p.runs:
                    if bt in r.text:
                        r.text = r.text.replace(bt, "")

doc.save(OUT)
print("已生成:", OUT)
