# -*- coding: utf-8 -*-
"""把教程 Markdown 转成 Word（标题/代码块/表格/列表）。"""
import io
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

SRC = r"D:\浏览器\知耘智农_数据上云教程.md"
OUT = r"D:\浏览器\知耘智农_数据上云教程.docx"

doc = Document()
# 正文中文用微软雅黑
style = doc.styles["Normal"]
style.font.name = "微软雅黑"
style.font.size = Pt(10.5)
style.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")


def add_code(text):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Pt(12)
    p.paragraph_format.space_after = Pt(6)
    run = p.add_run(text)
    run.font.name = "Consolas"
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x1B, 0x5E, 0x20)
    # 浅灰底
    from docx.oxml import OxmlElement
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
    cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
    ncol = max(len(r) for r in cells)
    t = doc.add_table(rows=0, cols=ncol)
    t.style = "Light Grid Accent 1"
    for r in cells:
        row = t.add_row().cells
        for j in range(ncol):
            row[j].text = r[j] if j < len(r) else ""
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
        h = doc.add_heading(line[2:].strip(), level=0)
    elif line.startswith("## "):
        doc.add_heading(line[3:].strip(), level=1)
    elif line.startswith("### "):
        doc.add_heading(line[4:].strip(), level=2)
    elif line.startswith("> "):
        p = doc.add_paragraph()
        r = p.add_run(line[2:].strip())
        r.italic = True
        r.font.color.rgb = RGBColor(0x6B, 0x7F, 0x73)
    elif re.match(r"^\s*[-*] ", line):
        doc.add_paragraph(re.sub(r"^\s*[-*] ", "", line), style="List Bullet")
    elif re.match(r"^\s*\d+\. ", line):
        doc.add_paragraph(re.sub(r"^\s*\d+\.\s*", "", line), style="List Number")
    else:
        doc.add_paragraph(line.strip())
    i += 1

if code_buf:
    add_code("\n".join(code_buf))
flush_table()

doc.save(OUT)
print("已生成:", OUT)
